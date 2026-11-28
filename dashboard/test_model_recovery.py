import hashlib
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import miner_runtime as runtime
import model_recovery as recovery
import model_switch


class TestModelRecovery(unittest.TestCase):
    def setUp(self):
        from test_support import root_owned_fixtures
        root_owned_fixtures(self)

    def snapshot(self,root):
        original='MODEL_HASH=old\nSESSION_AUTH_TOKEN=preserved-secret\nFLOP_RPC=wss://testnet.flop.network\n'
        p=root/'model-good-1.env';p.write_text(original,encoding='utf-8');p.chmod(0o600)
        proof={'passed':True,'model_hash':'old','decode_policy_hash':'policy'}
        snapshot={'network':'testnet','genesis':runtime.GENESIS,'model_hash':'old','policy_hash':'policy','name':'Working',
                  'env_file':p.name,'env_sha256':hashlib.sha256(original.encode()).hexdigest(),'image_pins':{},'preflight':proof}
        runtime.persist('reviewed-pins.json',{});runtime.persist('model-last-good.json',snapshot)
        recovery.start_transaction(snapshot,'new')
        (root/'miner.env').write_text('MODEL_HASH=failed\n',encoding='utf-8')
        return original,snapshot

    def test_corrupt_fallback_is_refused(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(runtime,'ROOT',Path(directory)):
            _,snapshot=self.snapshot(Path(directory))
            (Path(directory)/snapshot['env_file']).write_text('corrupt',encoding='utf-8')
            with self.assertRaisesRegex(RuntimeError,'checksum'):recovery.validate(snapshot)

    def test_crash_recovery_verifies_restored_backend(self):
        for healthy in [False,True]:
            with tempfile.TemporaryDirectory() as directory, patch.object(runtime,'ROOT',Path(directory)), patch.object(model_switch,'container_state',return_value={'Running':False}), patch.object(recovery,'remove_probe'), patch.object(runtime,'configuration',return_value={'MODEL_HASH':'old','DECODE_POLICY_HASH':'policy'}), patch.object(runtime,'command',return_value=SimpleNamespace(returncode=0)), patch.object(runtime,'wait_backend',return_value=healthy):
                root=Path(directory);original,snapshot=self.snapshot(root)
                runtime.persist('model-strategy.json',{'enabled':True})
                if healthy:
                    recovery.recover_pending();self.assertFalse(recovery.pending())
                    self.assertEqual(runtime.read_json('model-last-switch.json')['state'],'fallback_verified')
                else:
                    with self.assertRaises(RuntimeError):recovery.recover_pending()
                    self.assertTrue(recovery.pending())
                    self.assertFalse(runtime.read_json('model-strategy.json')['enabled'])
                self.assertEqual((root/'miner.env').read_text(encoding='utf-8'),model_switch.replace_fields(original,{'FLOP_RPC':runtime.rpc_config.WORKER_WS_RPC}))

    def test_serving_worker_is_never_torn_down_by_recovery(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(runtime,'ROOT',Path(directory)), patch.object(model_switch,'container_state',return_value={'Running':True}), patch.object(runtime,'command') as command:
            self.snapshot(Path(directory))
            with self.assertRaisesRegex(RuntimeError,'worker is active'):recovery.restore()
            command.assert_not_called()

    def test_unhealthy_current_model_does_not_overwrite_last_good(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(runtime,'ROOT',Path(directory)), patch.object(runtime,'configuration',return_value={}), patch.object(runtime,'backend_read',return_value={'available':False}):
            runtime.persist('model-last-good.json',{'name':'Keep'})
            with self.assertRaises(RuntimeError):recovery.capture()
            self.assertEqual(runtime.read_json('model-last-good.json'),{'name':'Keep'})


if __name__=='__main__':unittest.main()
