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

    def test_control_read_retries_transient_failure_without_weakening_guards(self):
        evidence={'genesis':runtime.GENESIS,'obligations':0}
        with patch.object(runtime,'chain_read',side_effect=[None,evidence]) as read,patch.object(runtime.time,'sleep') as sleep:
            self.assertIs(runtime.control_chain_read(),evidence)
            self.assertEqual(read.call_count,2)
            read.assert_called_with(force=True)
            sleep.assert_called_once_with(2)
        with patch.object(runtime,'chain_read',return_value=None) as read,patch.object(runtime.time,'sleep'):
            self.assertIsNone(runtime.control_chain_read())
            self.assertEqual(read.call_count,3)
        # A confirmed refusal (e.g. not registered) must not trigger another try.
        with patch.object(runtime,'chain_read',return_value={'miner':None}) as read,patch.object(runtime.time,'sleep') as sleep:
            self.assertEqual(runtime.control_chain_read(),{'miner':None})
            read.assert_called_once_with(force=True);sleep.assert_not_called()

    def test_chain_free_balance_handles_real_u128_formats_exactly(self):
        real='0x000000000000000d8d726b7177a80000'
        for value,expected in [(real,int(real,16)),(str(2**128-1),2**128-1),(7,7),('0007',7),('0x00',0),(0,0)]:
            with self.subTest(value=value):
                self.assertEqual(runtime.free_balance({'balance':{'data':{'free':value}}}),expected)
        for value in [True,-1,1.5,None,'-1','garbage','0x']:
            with self.subTest(invalid=value),self.assertRaises(ValueError):
                runtime.free_balance({'balance':{'data':{'free':value}}})

    @unittest.skipIf(os.name=='nt','Linux agent file lock')
    def test_paused_automatic_recovery_never_starts_a_backend(self):
        with tempfile.TemporaryDirectory() as directory,patch.object(runtime,'ROOT',Path(directory)),patch.object(runtime,'command') as command,patch('model_recovery.recover_pending') as recover:
            runtime.persist('admission-control.json',{'enabled':False})
            runtime.LOCK.acquire();runtime.execute('model-recover')
            recover.assert_not_called();command.assert_not_called()
            self.assertFalse(runtime.OPERATION['ok'])

    def test_cache_release_is_wsl_only_and_flushes_before_release(self):
        from types import SimpleNamespace
        with patch.object(runtime.platform,'release',return_value='native-linux'), patch.object(runtime,'command') as command:
            self.assertIsNone(runtime.release_idle_memory())
            command.assert_not_called()
        with patch.object(runtime.platform,'release',return_value='6.6-microsoft-standard-WSL2'), patch.object(runtime,'command',return_value=SimpleNamespace(returncode=0)) as command:
            self.assertTrue(runtime.release_idle_memory())
            self.assertEqual([c.args[0] for c in command.call_args_list],[['sync'],['sysctl','-w','vm.drop_caches=3']])

    def test_failed_flush_does_not_drop_caches(self):
        from types import SimpleNamespace
        with patch.object(runtime.platform,'release',return_value='microsoft'), patch.object(runtime,'command',return_value=SimpleNamespace(returncode=1)) as command:
            self.assertFalse(runtime.release_idle_memory())
            command.assert_called_once_with(['sync'],15)
        with patch.object(runtime.platform,'release',return_value='microsoft'), patch.object(runtime,'command',side_effect=OSError):
            self.assertFalse(runtime.release_idle_memory())

    @unittest.skipIf(os.name=='nt','Linux agent file lock')
    def test_stop_releases_memory_only_after_confirmed_container_stop(self):
        from types import SimpleNamespace
        for chain,exitcode,expected_release in [(None,0,False),({'obligations':1},0,False),({'obligations':0,'activeReservations':0,'forwardChannels':0},1,False),({'obligations':0,'activeReservations':0,'forwardChannels':0},0,True)]:
            with self.subTest(chain=chain,exitcode=exitcode), tempfile.TemporaryDirectory() as directory, patch.object(runtime,'ROOT',Path(directory)), patch.object(runtime,'configuration',return_value={}), patch.object(runtime,'chain_read',return_value=chain), patch.object(runtime,'command',return_value=SimpleNamespace(returncode=exitcode,stdout='{"Service":"worker","State":"exited"}\n')) as command, patch.object(runtime,'release_idle_memory',return_value=True) as release:
                release.side_effect=lambda: self.assertTrue(command.called) or True
                runtime.LOCK.acquire();runtime.execute('stop')
                self.assertEqual(release.call_count,int(expected_release))
                self.assertEqual(runtime.OPERATION['ok'],expected_release)
                self.assertFalse(runtime.read_json('admission-control.json')['enabled'])

    @unittest.skipIf(os.name=='nt','Linux agent file lock')
    def test_failed_memory_release_preserves_confirmed_stop_with_visible_notice(self):
        from types import SimpleNamespace
        with tempfile.TemporaryDirectory() as directory, patch.object(runtime,'ROOT',Path(directory)), patch.object(runtime,'configuration',return_value={}), patch.object(runtime,'chain_read',return_value={'obligations':0,'activeReservations':0,'forwardChannels':0}), patch.object(runtime,'command',return_value=SimpleNamespace(returncode=0,stdout='')), patch.object(runtime,'release_idle_memory',return_value=False):
            runtime.LOCK.acquire();runtime.execute('stop')
            self.assertTrue(runtime.OPERATION['ok'])
            self.assertIn('memory release unconfirmed',runtime.OPERATION['phase'])
            self.assertFalse(runtime.read_json('memory-release.json')['released'])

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
            with tempfile.TemporaryDirectory() as directory, patch.object(runtime,'ROOT',Path(directory)), patch.object(runtime,'configuration',return_value={}), patch.object(runtime,'membership_read',return_value={'miner':{'active':True},'balance':{'data':{'free':1}}}), patch.object(runtime,'wait_backend',return_value=ready) as health, patch.object(runtime,'command',return_value=SimpleNamespace(returncode=0)) as command:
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
        with tempfile.TemporaryDirectory() as directory, patch.object(runtime, 'ROOT', Path(directory)), patch.object(runtime, 'configuration', return_value={}), patch.object(runtime, 'membership_read', return_value={'miner': None, 'balance': {'data': {'free': 0}}}), patch.object(runtime, 'command', return_value=SimpleNamespace(returncode=0)) as command, patch.object(runtime,'wait_backend',return_value=True):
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
            values = {'FLOP_NETWORK': 'testnet', 'FLOP_RPC': runtime.rpc_config.WORKER_WS_RPC,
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
            values['FLOP_RPC'] = 'wss://testnet.flop.network'
            write()
            with self.assertRaises(RuntimeError):
                runtime.configuration()
            values['FLOP_RPC'] = runtime.rpc_config.WORKER_WS_RPC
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
