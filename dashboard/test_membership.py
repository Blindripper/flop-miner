import json,tempfile,time,unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import miner_runtime as r
import model_switch

class TestMembership(unittest.TestCase):
 def fixture(self):
  return {'genesis':r.GENESIS,'address':'fixture','modelHash':r.MODEL,'chain_time':int(time.time()*1000),'miner':{'isActive':True},'models':{},'cap':{},'balance':{'data':{'free':'0x10'}},'channel_scan_complete':False,'channels':None,'obligations':None,'activeReservations':None,'forwardChannels':None}
 def test_status_never_supplies_stop_clearance_and_preserves_full_history_cache(self):
  with tempfile.TemporaryDirectory() as directory,patch.object(r,'ROOT',Path(directory)),patch.object(r,'configuration',return_value={'FLOP_CLI':'image','MODEL_HASH':r.MODEL}),patch.object(r,'command',return_value=SimpleNamespace(returncode=0,stdout=json.dumps(self.fixture()))):
   r.persist('public-account.json',{'address':'fixture'});r.persist('chain-status.json',{'preserve':'full-history'})
   value=r.membership_read();self.assertTrue(value['miner']);self.assertEqual(r.read_json('chain-status.json'),{'preserve':'full-history'})
   self.assertIsNone(value['obligations']);self.assertFalse(model_switch.safe_window(value,{'Running':False})[0])
 def test_foreign_identity_or_fake_channel_clearance_is_rejected(self):
  changes=[{'genesis':'foreign'},{'address':'other'},{'modelHash':'other'},{'channel_scan_complete':True},{'obligations':0},{'channels':[]},{'activeReservations':0},{'forwardChannels':0}]
  for change in changes:
   with self.subTest(change=change),tempfile.TemporaryDirectory() as directory,patch.object(r,'ROOT',Path(directory)),patch.object(r,'configuration',return_value={'FLOP_CLI':'image','MODEL_HASH':r.MODEL}),patch.object(r,'command',return_value=SimpleNamespace(returncode=0,stdout=json.dumps({**self.fixture(),**change}))) as command:
    r.persist('public-account.json',{'address':'fixture'})
    self.assertIsNone(r.membership_read(force=True))
    command.assert_called_once()
 def test_status_cache_is_bound_to_model_and_does_not_read_whole_channel_map(self):
  with tempfile.TemporaryDirectory() as directory,patch.object(r,'ROOT',Path(directory)),patch.object(r,'configuration',return_value={'FLOP_CLI':'image','MODEL_HASH':r.MODEL}) as config,patch.object(r,'command',return_value=SimpleNamespace(returncode=0,stdout=json.dumps(self.fixture()))) as command:
   r.persist('public-account.json',{'address':'fixture'});self.assertTrue(r.membership_read());self.assertTrue(r.membership_read());self.assertEqual(command.call_count,1)
   self.assertIn('/app/membership-read.mjs',command.call_args.args[0]);self.assertNotIn('/app/chain-read.mjs',command.call_args.args[0])
   config.return_value={'FLOP_CLI':'image','MODEL_HASH':'other'};self.assertIsNone(r.membership_read());self.assertEqual(command.call_count,2)
 def test_status_shares_failure_cooldown_without_using_it_for_control(self):
  with tempfile.TemporaryDirectory() as directory,patch.object(r,'ROOT',Path(directory)),patch.object(r,'configuration',return_value={'FLOP_CLI':'image','MODEL_HASH':r.MODEL}),patch.object(r,'command',side_effect=[SimpleNamespace(returncode=1,stdout=''),SimpleNamespace(returncode=0,stdout=json.dumps(self.fixture()))]) as command:
   r.persist('public-account.json',{'address':'fixture'})
   self.assertIsNone(r.membership_read())
   self.assertIsNone(r.membership_read())
   self.assertEqual(command.call_count,1)
   self.assertTrue(r.membership_read(force=True)['miner'])
   self.assertTrue(r.membership_read()['miner'])
   self.assertEqual(command.call_count,2)
 def test_recent_cache_does_not_extend_age_of_finalized_block(self):
  with tempfile.TemporaryDirectory() as directory,patch.object(r,'ROOT',Path(directory)),patch.object(r,'configuration',return_value={'FLOP_CLI':'image','MODEL_HASH':r.MODEL}),patch.object(r,'command',return_value=SimpleNamespace(returncode=1,stdout='')) as command:
   r.persist('public-account.json',{'address':'fixture'})
   stale={**self.fixture(),'chain_time':int(time.time()*1000)-91_000}
   r.persist('membership-read-cache.json',{'identity':[r.GENESIS,'fixture',r.MODEL],'checked':time.time(),'data':stale})
   self.assertIsNone(r.membership_read())
   command.assert_called_once()
 def test_control_start_uses_small_reader_while_default_stop_keeps_full_reader(self):
  value=self.fixture()
  with patch.object(r,'membership_read',return_value=value) as membership,patch.object(r,'chain_read',return_value={'obligations':0}) as full:
   self.assertIs(r.control_chain_read(membership=True),value);full.assert_not_called();membership.assert_called_once_with(force=True)
   self.assertEqual(r.control_chain_read(),{'obligations':0});full.assert_called_once_with(force=True)
