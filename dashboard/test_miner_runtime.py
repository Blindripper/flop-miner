import os
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch
import miner_runtime as runtime


class TestMinerControls(unittest.TestCase):
    def setUp(self):
        from test_support import root_owned_fixtures
        root_owned_fixtures(self)

    def test_backend_requires_measured_policy_precision_and_full_profile(self):
        import json
        from types import SimpleNamespace
        values={'MODEL_HASH':runtime.MODEL,'DECODE_POLICY_HASH':runtime.POLICY,'MAX_MODEL_LEN':'40960','TOPLOC_PRECISION':'bf16'}
        health={'ok':True,'model_hash':runtime.MODEL,'decode_policy_hash':runtime.POLICY,'model_identity':'measured','precision':'bf16','serving_profile':{'max_model_len':40960}}
        variants=[({},True),({'model_identity':'name'},False),({'precision':'int4'},False),({'decode_policy_hash':'0xwrong'},False),({'serving_profile':{'max_model_len':8192}},False)]
        for changed,expected in variants:
            with patch.object(runtime,'configuration',return_value=values), patch.object(runtime,'BACKEND',{'checked':0,'data':None}), patch.object(runtime,'command',return_value=SimpleNamespace(returncode=0,stdout=json.dumps({**health,**changed}))):
                self.assertEqual(runtime.backend_read()['available'],expected)

    def test_backend_cache_is_bound_to_model_identity(self):
        import json
        from types import SimpleNamespace
        values={'MODEL_HASH':runtime.MODEL,'DECODE_POLICY_HASH':runtime.POLICY,'MAX_MODEL_LEN':'40960','TOPLOC_PRECISION':'bf16'}
        new={**values,'MODEL_HASH':'0x'+'a'*64}
        def output(h):return SimpleNamespace(returncode=0,stdout=json.dumps({'ok':True,'model_hash':h,'decode_policy_hash':runtime.POLICY,'model_identity':'measured','precision':'bf16','serving_profile':{'max_model_len':40960}}))
        with patch.object(runtime,'configuration',side_effect=[values,new]), patch.object(runtime,'BACKEND',{'checked':0,'data':None}), patch.object(runtime,'command',side_effect=[output(runtime.MODEL),output(new['MODEL_HASH'])]) as command:
            self.assertTrue(runtime.backend_read()['available'])
            self.assertTrue(runtime.backend_read()['available'])
            self.assertEqual(command.call_count,2)

    @unittest.skipIf(os.name=='nt','Linux agent file lock')
    def test_funded_start_waits_for_correct_backend_before_signing_worker(self):
        from types import SimpleNamespace
        for ready in [False,True]:
            with tempfile.TemporaryDirectory() as directory, patch.object(runtime,'ROOT',Path(directory)), patch.object(runtime,'configuration',return_value={}), patch.object(runtime,'chain_read',return_value={'miner':{'active':True},'balance':{'data':{'free':1}}}), patch.object(runtime,'wait_backend',return_value=ready) as health, patch.object(runtime,'command',return_value=SimpleNamespace(returncode=0)) as command:
                runtime.persist('backend-preflight.json',{'passed':True})
                runtime.LOCK.acquire();runtime.execute('start')
                health.assert_called_once()
                worker_calls=[call for call in command.call_args_list if 'worker' in call.args[0]]
                self.assertEqual(len(worker_calls),int(ready))

    def test_command_injection_and_old_actions_are_rejected(self):
        for action in ['stack-start', 'start; rm -rf /', 'retire', None, 'docker-stop']:
            result, status = runtime.submit(action)
            self.assertEqual(status, 400)
            self.assertFalse(result['ok'])

    @unittest.skipIf(os.name == 'nt', 'Linux agent file lock')
    def test_start_without_registration_never_launches_signing_worker(self):
        from types import SimpleNamespace
        with tempfile.TemporaryDirectory() as directory, patch.object(runtime, 'ROOT', Path(directory)), patch.object(runtime, 'configuration', return_value={}), patch.object(runtime, 'chain_read', return_value={'miner': None, 'balance': {'data': {'free': 0}}}), patch.object(runtime, 'command', return_value=SimpleNamespace(returncode=0)) as command:
            runtime.persist('backend-preflight.json', {'passed': True})
            runtime.LOCK.acquire()
            runtime.execute('start')
            self.assertNotIn('worker', command.call_args.args[0])
            self.assertIn('backend', command.call_args.args[0])
            self.assertIn('fee funding', runtime.OPERATION['phase'])

    @unittest.skipIf(os.name == 'nt', 'Linux agent file lock')
    def test_unknown_channels_prevent_stop(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(runtime, 'ROOT', Path(directory)), patch.object(runtime, 'configuration', return_value={}), patch.object(runtime, 'chain_read', return_value=None), patch.object(runtime, 'command') as command:
            runtime.LOCK.acquire()
            runtime.execute('stop')
            command.assert_not_called()
            self.assertFalse(runtime.OPERATION['ok'])
            self.assertIn('Stop blocked', runtime.OPERATION['phase'])

    @unittest.skipIf(os.name == 'nt', 'Linux agent file lock')
    def test_sponsor_cooldown_prevents_new_chain_or_http_request(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(runtime, 'ROOT', Path(directory)), patch.object(runtime, 'configuration', return_value={}), patch.object(runtime, 'chain_read') as chain, patch.object(runtime.urllib.request, 'urlopen') as http:
            runtime.persist('backend-preflight.json', {'passed': True})
            runtime.persist('sponsor-result.json', {'retry_at': time.time() + 3600})
            runtime.LOCK.acquire()
            runtime.execute('sponsor')
            chain.assert_not_called()
            http.assert_not_called()
            self.assertIn('cooldown', runtime.OPERATION['phase'])

    @unittest.skipIf(os.name == 'nt', 'Linux key permissions')
    def test_changed_network_or_image_pin_refuses_configuration(self):
        import json
        with tempfile.TemporaryDirectory() as directory, patch.object(runtime, 'ROOT', Path(directory)):
            root = Path(directory)
            image = 'ghcr.io/flop-labs/flop-core/cli:v0.1.505@sha256:' + 'a' * 64
            values = {'FLOP_NETWORK': 'testnet', 'FLOP_RPC': 'wss://testnet.flop.network',
                      'MODEL_HASH': runtime.MODEL, 'DECODE_POLICY_HASH': runtime.POLICY,
                      'COMPOSE_PROJECT_NAME': 'flop-testnet-01', 'SESSION_BIND_IP': '127.0.0.1',
                      'MAX_MODEL_LEN': '40960', 'DA_URL': '', 'FLOP_CLI': image,
                      'FLOP_WORKER_IMAGE': image, 'FLOP_BACKEND_IMAGE': image}
            (root/'reviewed-pins.json').write_text(json.dumps({k: image for k in ['cli', 'miner-worker', 'miner-vllm-toploc']}))
            for filename in ['signer', 'session-keys/enclave.seed', 'audit-keys/evidence.key']:
                path = root/filename
                path.parent.mkdir(exist_ok=True)
                path.write_text('fixture')
                path.chmod(0o600)
            def write():
                (root/'miner.env').write_text('\n'.join(k + '=' + v for k, v in values.items()))
            write()
            runtime.configuration()
            values['FLOP_NETWORK'] = 'devnet'
            write()
            with self.assertRaises(RuntimeError):
                runtime.configuration()
            values['FLOP_NETWORK'] = 'testnet'
            values['FLOP_CLI'] = image.replace('a' * 64, 'b' * 64)
            write()
            with self.assertRaises(RuntimeError):
                runtime.configuration()

    @unittest.skipIf(os.name == 'nt', 'Linux agent file lock')
    def test_official_nested_refusal_preserves_one_hour_cooldown(self):
        import json
        from types import SimpleNamespace
        refusal={'reason':'auto_miner_cap_full','action':'retry_later','retryAfterSeconds':3600,
                 'automatic':{'uncalibrated':100,'max':100},'success':False}
        output='address 429 '+json.dumps(refusal,indent=2)+'\nsponsor refused: full\n'
        with tempfile.TemporaryDirectory() as directory, patch.object(runtime,'ROOT',Path(directory)), patch.object(runtime,'configuration',return_value={'FLOP_RPC':'wss://testnet.flop.network','FLOP_CLI':'pinned'}), patch.object(runtime,'backend_read',return_value={'available':True}), patch.object(runtime,'chain_read',return_value={'miner':None}), patch.object(runtime.urllib.request,'urlopen'), patch.object(runtime.json,'load',return_value={}), patch('onboarding.summarize_limits',return_value={'state':'automatic_full'}), patch.object(runtime.subprocess,'run',return_value=SimpleNamespace(returncode=1,stdout=output)) as run:
            runtime.persist('backend-preflight.json',{'passed':True})
            before=time.time()
            runtime.LOCK.acquire()
            runtime.execute('sponsor')
            result=runtime.read_json('sponsor-result.json',{})
            self.assertEqual(result['http_status'],429)
            self.assertEqual(result['reason'],'auto_miner_cap_full')
            self.assertGreaterEqual(result['retry_at'],before+3600)
            self.assertEqual(result['attempts'],1)
            run.assert_called_once()


if __name__ == '__main__':
    unittest.main()
