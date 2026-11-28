import datetime as dt
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import miner_runtime as runtime
import model_switch as switch

NOW=1795722000
FINISHED=dt.datetime.fromtimestamp(NOW-1000,dt.timezone.utc).isoformat()


class TestModelSwitch(unittest.TestCase):
    def setUp(self):
        from test_support import root_owned_fixtures
        root_owned_fixtures(self)

    @unittest.skipIf(os.name=='nt','Linux certificate owner and permissions')
    def test_qualified_profile_cannot_change_context_or_escape_models_directory(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(runtime,'ROOT',Path(directory)):
            root=Path(directory);checkpoint=root/'models'/'new';checkpoint.mkdir(parents=True)
            h='0x'+'a'*64;p='0x'+'b'*64
            env={key:'' for key in switch.FIELDS}
            env.update(MODEL_HASH=h,MODEL_NAME='New/Model',MODEL_CHECKPOINT_DIR=str(checkpoint),DECODE_POLICY_HASH=p,MAX_MODEL_LEN='40960')
            q={'model_hash':h,'policy_hash':p,'preflight':{'passed':True,'model_hash':h,'decode_policy_hash':p},'image_pins':{'cli':'pin'},'env':env}
            runtime.persist('reviewed-pins.json',{'cli':'pin'})
            runtime.persist('qualified-models.json',{'genesis':runtime.GENESIS,'models':{h:q}})
            self.assertEqual(switch.approved_profile(env),q)
            with self.assertRaises(RuntimeError):switch.approved_profile({**env,'MAX_MODEL_LEN':'8192'})
            outside=root/'outside';outside.mkdir();env={**env,'MODEL_CHECKPOINT_DIR':str(outside)}
            q['env']=env;runtime.persist('qualified-models.json',{'genesis':runtime.GENESIS,'models':{h:q}})
            with self.assertRaises(RuntimeError):switch.approved_profile(env)

    def test_open_work_reservations_and_live_worker_block_switch(self):
        base={'genesis':runtime.GENESIS,'obligations':0,'activeReservations':0,'forwardChannels':0,'block':500}
        for changed in [{'obligations':1},{'activeReservations':1},{'forwardChannels':1}]:
            self.assertFalse(switch.safe_window({**base,**changed},{'Running':False,'FinishedAt':FINISHED},NOW)[0])
        self.assertFalse(switch.safe_window(base,{'Running':True},NOW)[0])
        self.assertFalse(switch.safe_window(None,{'Running':False},NOW)[0])

    def test_stopped_worker_requires_finalized_offer_expiry(self):
        chain={'genesis':runtime.GENESIS,'obligations':0,'activeReservations':0,'forwardChannels':0,'block':500}
        worker={'Running':False,'FinishedAt':FINISHED}
        with tempfile.TemporaryDirectory() as directory, patch.object(runtime,'ROOT',Path(directory)):
            self.assertFalse(switch.safe_window(chain,worker,NOW)[0])
            self.assertFalse(switch.safe_window({**chain,'block':595},worker,NOW)[0])
            self.assertTrue(switch.safe_window({**chain,'block':596},worker,NOW)[0])
            self.assertFalse(switch.safe_window({**chain,'block':700},{**worker,'Running':True},NOW)[0])

    def test_environment_edit_preserves_all_private_keys_and_rejects_duplicates(self):
        original='SESSION_AUTH_TOKEN=secret\nMODEL_NAME=Old\nMINER_SIGNER_FILE=/private/signer\n'
        changed=switch.replace_fields(original,{'MODEL_NAME':'New','MODEL_HASH':'0xmodel'})
        self.assertIn('SESSION_AUTH_TOKEN=secret\n',changed)
        self.assertIn('MINER_SIGNER_FILE=/private/signer\n',changed)
        self.assertIn('MODEL_NAME=New\n',changed)
        with self.assertRaises(RuntimeError):switch.replace_fields('MODEL_NAME=A\nMODEL_NAME=B\n',{'MODEL_NAME':'C'})

    def test_unqualified_identity_cannot_replace_active_model(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(runtime,'ROOT',Path(directory)):
            with self.assertRaises(RuntimeError):switch.approved_profile({'MODEL_HASH':'0x'+'a'*64,'DECODE_POLICY_HASH':'0x'+'b'*64})

    def test_failed_new_backend_restores_old_environment_and_proof(self):
        import model_market,model_strategy,model_recovery,hashlib
        with tempfile.TemporaryDirectory() as directory, patch.object(runtime,'ROOT',Path(directory)):
            root=Path(directory);original='MODEL_HASH=old\nSESSION_AUTH_TOKEN=keep-this-secret\n'
            (root/'miner.env').write_text(original,encoding='utf-8')
            proof={'passed':True,'model_hash':'old','decode_policy_hash':'old-policy'}
            runtime.persist('backend-preflight.json',proof);runtime.persist('admission-control.json',{'enabled':True})
            backup=root/'model-good-1.env';backup.write_text(original,encoding='utf-8');backup.chmod(0o600)
            runtime.persist('reviewed-pins.json',{'cli':'pin'})
            fallback={'network':'testnet','genesis':runtime.GENESIS,'model_hash':'old','policy_hash':'old-policy','name':'Old',
                'env_file':backup.name,'env_sha256':hashlib.sha256(original.encode()).hexdigest(),'preflight':proof,'image_pins':{'cli':'pin'}}
            market={'models':[{'hash':'new','gpu_support':'qualified','policies':['policy'],'name':'New'}]}
            q={'new':{'env':{'MODEL_HASH':'new','DECODE_POLICY_HASH':'policy'},'preflight':{'passed':True,'model_hash':'new'}}}
            with patch.object(model_market,'public_snapshot',return_value=market), patch.object(model_strategy,'assess',return_value={'state':'eligible','candidate':'new'}), patch.object(model_market,'qualifications',return_value=q), patch.object(runtime,'configuration',return_value={'MODEL_HASH':'old','DECODE_POLICY_HASH':'old-policy','FLOP_RPC':'testnet','FLOP_CLI':'pinned'}), patch.object(switch,'approved_profile'), patch.object(runtime,'chain_read',return_value={}), patch.object(switch,'container_state',return_value={'Running':False}), patch.object(switch,'safe_window',return_value=(True,'safe')), patch.object(runtime,'env',return_value={}), patch.object(runtime,'phase'), patch.object(model_recovery,'capture',return_value=fallback), patch.object(runtime,'wait_backend',return_value=True), patch.object(runtime,'command',side_effect=[SimpleNamespace(returncode=0,stdout=''),SimpleNamespace(returncode=1,stdout=''),SimpleNamespace(returncode=1,stdout=''),SimpleNamespace(returncode=0,stdout='')]) as command:
                with self.assertRaisesRegex(RuntimeError,'restored'):switch.perform()
                self.assertEqual((root/'miner.env').read_text(encoding='utf-8'),switch.replace_fields(original,{'FLOP_RPC':runtime.rpc_config.WORKER_WS_RPC}))
                self.assertEqual(runtime.read_json('backend-preflight.json'),proof)
                self.assertEqual(runtime.read_json('model-last-switch.json')['state'],'fallback_verified')
                self.assertTrue(all('worker' not in call.args[0] for call in command.call_args_list))


if __name__=='__main__':unittest.main()
