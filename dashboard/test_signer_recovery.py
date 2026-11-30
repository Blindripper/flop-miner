from contextlib import ExitStack
import hashlib
import json
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
import signer_recovery as recovery
import miner_runtime as runtime

DIGEST='a'*64
HASH='0x'+'b'*64
SELECTOR={'genesis':runtime.GENESIS,'address':'own-public-address','signerAccountId':'0x'+'1'*64,
          'txHash':'0x'+'2'*64,'callHash':'0x'+'3'*64,'checkpointHash':'0x'+'4'*64,
          'nonce':'66','birth':'100','death':'164'}
FENCE={'ok':True,'data':{'fenced':True,'fencePresent':True,'fenceSha256':DIGEST}}


class TestSignerRecovery(unittest.TestCase):
    def fixture(self, stack, outcome='finalized_success'):
        root=Path(stack.enter_context(tempfile.TemporaryDirectory()))
        stack.enter_context(patch.object(runtime,'ROOT',root))
        runtime.persist('admission-control.json',{'enabled':True,'address':SELECTOR['address']})
        runtime.persist('public-account.json',{'address':SELECTOR['address']})
        read=stack.enter_context(patch.object(recovery,'read_attempt',return_value=('attempt',SELECTOR)))
        prove=stack.enter_context(patch.object(recovery,'prove',return_value={**SELECTOR,'outcome':outcome,'block':'105','blockHash':HASH}))
        responses=[FENCE,FENCE,{'ok':True,'data':{'ok':True,'resolution':{'outcome':'finalized_success',
                   'txHash':SELECTOR['txHash'],'blockHash':HASH,'attemptId':'attempt'}}},
                   {'ok':True,'data':{'fenced':False,'fencePresent':False}}]
        http=Mock(side_effect=responses)
        return root,read,prove,http

    def test_exact_success_posts_only_reconciliation_and_confirms_release(self):
        with ExitStack() as stack:
            root,read,prove,http=self.fixture(stack)
            result=recovery.attempt_recovery(http,{'SESSION_AUTH_TOKEN':'private-fixture'})
            self.assertEqual(result['state'],'recovered')
            posts=[c for c in http.call_args_list if c.kwargs.get('data')]
            self.assertEqual(len(posts),1)
            self.assertEqual(posts[0].kwargs['data'],{'mode':'reconcile','expectedFenceSha256':DIGEST,'finalizedBlockHash':HASH})
            self.assertNotIn('private-fixture',(root/'signer-recovery.json').read_text())

    def test_failure_pending_absence_or_ambiguous_proof_never_posts(self):
        for outcome in ['finalized_failure','pending','not_found',None]:
            with self.subTest(outcome=outcome),ExitStack() as stack:
                root,read,prove,http=self.fixture(stack,outcome)
                result=recovery.attempt_recovery(http,{'SESSION_AUTH_TOKEN':'fixture'})
                self.assertEqual(result['state'],'manual_review')
                self.assertEqual(http.call_count,1)

    def test_changed_fence_or_paused_miner_never_posts(self):
        for pause in [False,True]:
            with ExitStack() as stack:
                root,read,prove,http=self.fixture(stack)
                if pause:
                    prove.side_effect=lambda *a: runtime.persist('admission-control.json',{'enabled':False}) or {**SELECTOR,'outcome':'finalized_success','blockHash':HASH}
                else:
                    http.side_effect=[FENCE,{'ok':True,'data':{'fenced':True,'fenceSha256':'c'*64}}]
                recovery.attempt_recovery(http,{'SESSION_AUTH_TOKEN':'fixture'})
                self.assertFalse(any(c.kwargs.get('data') for c in http.call_args_list))

    def test_failed_release_response_is_not_reported_as_recovered(self):
        with ExitStack() as stack:
            root,read,prove,http=self.fixture(stack)
            http.side_effect=[FENCE,FENCE,{'ok':False,'error':'private-error'}]
            result=recovery.attempt_recovery(http,{'SESSION_AUTH_TOKEN':'fixture'})
            self.assertEqual(result['state'],'unconfirmed')
            self.assertNotIn('private-error',(root/'signer-recovery.json').read_text())

    def test_backoff_is_bound_to_exact_fence(self):
        with ExitStack() as stack:
            root,read,prove,http=self.fixture(stack,'pending')
            recovery.attempt_recovery(http,{'SESSION_AUTH_TOKEN':'fixture'})
            prove.reset_mock();http.reset_mock(side_effect=True);http.return_value=FENCE
            recovery.attempt_recovery(http,{'SESSION_AUTH_TOKEN':'fixture'})
            prove.assert_not_called()
            runtime.persist('signer-recovery.json',{'fence_sha256':'d'*64,'retry_at':10**12})
            recovery.attempt_recovery(http,{'SESSION_AUTH_TOKEN':'fixture'})
            prove.assert_called_once()

    def test_unfenced_worker_does_not_read_volume_or_probe(self):
        with ExitStack() as stack:
            root,read,prove,http=self.fixture(stack)
            http.side_effect=None;http.return_value={'ok':True,'data':{'fenced':False}}
            self.assertIsNone(recovery.attempt_recovery(http,{'SESSION_AUTH_TOKEN':'fixture'}))
            read.assert_not_called();prove.assert_not_called()

    def test_selector_is_bound_to_original_fence_and_bounded(self):
        signed={k:SELECTOR[k] for k in ('txHash','callHash','checkpointHash','nonce','birth','death')}
        fence={'version':3,'attemptId':'12345678-1234-1234-1234-123456789abc','genesisHash':runtime.GENESIS,
               'signerAccountId':SELECTOR['signerAccountId'],'signed':{**signed,'txHex':'private-signed-bytes'}}
        raw=json.dumps(fence)
        digest=hashlib.sha256(raw.encode()).hexdigest()
        with patch.object(runtime,'command',return_value=SimpleNamespace(returncode=0,stdout=raw)),patch.object(runtime,'read_json',return_value={'address':SELECTOR['address']}):
            _,selector=recovery.read_attempt(digest,{})
            self.assertEqual(selector,SELECTOR);self.assertNotIn('txHex',selector)
            with self.assertRaises(ValueError):recovery.read_attempt(DIGEST,{})
        for change in [{'version':2},{'genesisHash':'0x'+'9'*64},{'signed':{**signed,'death':'1000'}}]:
            raw=json.dumps({**fence,**change});digest=hashlib.sha256(raw.encode()).hexdigest()
            with patch.object(runtime,'command',return_value=SimpleNamespace(returncode=0,stdout=raw)),self.assertRaises(ValueError):
                recovery.read_attempt(digest,{})

    def test_probe_cannot_return_a_different_identity(self):
        for change in [{'txHash':'0x'+'9'*64},{'genesis':'0x'+'9'*64},{'nonce':'67'},{'address':'other'}]:
            with patch.object(runtime,'command',return_value=SimpleNamespace(returncode=0,stdout=json.dumps({**SELECTOR,**change}))),self.assertRaises(ValueError):
                recovery.prove(SELECTOR,{'FLOP_CLI':'pinned-cli'})

    def test_paused_or_busy_control_never_attempts_recovery(self):
        with ExitStack() as stack:
            root,read,prove,http=self.fixture(stack)
            runtime.persist('admission-control.json',{'enabled':False})
            self.assertIsNone(recovery.tick(http));http.assert_not_called()
            runtime.persist('admission-control.json',{'enabled':True,'address':SELECTOR['address']})
            runtime.LOCK.acquire()
            try:self.assertIsNone(recovery.tick(http))
            finally:runtime.LOCK.release()
            http.assert_not_called()

    def test_missing_or_changed_identity_approval_blocks_automatic_recovery(self):
        for address in (None,'another-installation'):
            with self.subTest(address=address),ExitStack() as stack:
                root,read,prove,http=self.fixture(stack)
                runtime.persist('admission-control.json',{'enabled':True,'address':address})
                self.assertIsNone(recovery.tick(http))
                read.assert_not_called();prove.assert_not_called();http.assert_not_called()

    def test_identity_change_during_proof_never_posts(self):
        with ExitStack() as stack:
            root,read,prove,http=self.fixture(stack)
            prove.side_effect=lambda *a: runtime.persist('public-account.json',{'address':'changed'}) or {**SELECTOR,'outcome':'finalized_success','blockHash':HASH}
            result=recovery.attempt_recovery(http,{'SESSION_AUTH_TOKEN':'fixture'})
            self.assertEqual(result['state'],'paused')
            self.assertFalse(any(c.kwargs.get('data') for c in http.call_args_list))

    @unittest.skipIf(os.name=='nt','Linux controller file lock')
    def test_approved_tick_uses_the_live_control_lock(self):
        with ExitStack() as stack:
            root,read,prove,http=self.fixture(stack)
            stack.enter_context(patch.object(runtime,'configuration',return_value={'SESSION_AUTH_TOKEN':'fixture'}))
            result=recovery.tick(http)
            self.assertEqual(result['state'],'recovered')
            self.assertFalse(runtime.LOCK.locked())

    @unittest.skipIf(os.name=='nt','Linux controller file lock')
    def test_other_process_file_lock_prevents_any_recovery_request(self):
        with ExitStack() as stack:
            root,read,prove,http=self.fixture(stack)
            with (root/'operation.lock').open('a') as owner:
                runtime.fcntl.flock(owner,runtime.fcntl.LOCK_EX|runtime.fcntl.LOCK_NB)
                self.assertIsNone(recovery.tick(http))
            self.assertFalse(runtime.LOCK.locked())
            http.assert_not_called();read.assert_not_called();prove.assert_not_called()


class TestObservedSignerState(unittest.TestCase):
    def test_exact_worker_identity_is_required_and_fence_overrides_readiness(self):
        for identity_ok,fenced in [(True,True),(True,False),(False,True)]:
            with self.subTest(identity_ok=identity_ok,fenced=fenced),tempfile.TemporaryDirectory() as directory:
                root=Path(directory);(root/'miner.env').touch()
                info={'minerAddress':'own' if identity_ok else 'other','modelHash':runtime.MODEL,
                      'modelIdentity':{'measuredRoot':runtime.MODEL,'decodePolicyHash':runtime.POLICY},
                      'calibration':{'ready':True},'is_ready':True}
                values={'SESSION_AUTH_TOKEN':'fixture','MODEL_HASH':runtime.MODEL,'DECODE_POLICY_HASH':runtime.POLICY,
                        'MODEL_NAME':'fixture','MAX_MODEL_LEN':'40960','SESSION_PUBLIC_HOST':'fixture.invalid','FLOP_WORKER_IMAGE':'image:v0.1.557@sha256:fixture'}
                def http(url,**kwargs):
                    return {'ok':True,'data':info if url.endswith('/session/info') else {'fenced':fenced}}
                with patch.object(runtime,'ROOT',root),patch.object(runtime,'configuration',return_value=values),patch.object(runtime,'read_json',side_effect=lambda name,fallback=None:{'address':'own'} if name=='public-account.json' else fallback),patch.object(runtime,'command',return_value=SimpleNamespace(stdout='{"Service":"worker","State":"running"}')),patch.object(runtime,'membership_read',return_value={'miner':{'active':True}}),patch.object(runtime,'backend_read',return_value={}),patch.object(runtime,'safe_logs',return_value=''):
                    result=runtime.observe(http)
                self.assertEqual(result['signer_fenced'],fenced if identity_ok else None)
                self.assertEqual(result['session_ready'],identity_ok and not fenced)


if __name__=='__main__':unittest.main()
