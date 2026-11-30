import json,tempfile,unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import windows_supervisor as control

class TestWindowsLifecycle(unittest.TestCase):
 def test_snapd_only_allows_shutdown_after_confirmed_empty_changes(self):
  self.assertFalse(control.distro_idle(['systemd','snapd','ps']))
  self.assertTrue(control.distro_idle(['systemd','snapd','systemd-timedat','ps'],snapd_idle=True))
  for reply,code,allowed in [('fail',0,False),(json.dumps({'type':'sync','status-code':200,'result':[]}),0,True),(json.dumps({'type':'sync','status-code':200,'result':[{'id':'42'}]}),0,False),(json.dumps({'type':'sync','status-code':200,'result':[]}),1,False)]:
   with self.subTest(reply=reply),patch.object(control,'running_distros',return_value=['Ubuntu-24.04']),patch.object(control,'run',side_effect=[SimpleNamespace(returncode=0,stdout='systemd\nsnapd\nps\n'),SimpleNamespace(returncode=code,stdout=reply)]):
    if allowed:control.check_other_wsl()
    else:
     with self.assertRaises(RuntimeError):control.check_other_wsl()

 def test_packagekit_only_allows_shutdown_after_confirmed_empty_transaction_list(self):
  self.assertFalse(control.distro_idle(['systemd','packagekitd','ps']))
  self.assertTrue(control.distro_idle(['systemd','packagekitd','ps'],packagekit_idle=True))
  for code,reply,allowed in [(0,'ao 0\n',True),(0,'ao 1 "/transaction/42"',False),(1,'',False),(0,'invalid',False)]:
   with self.subTest(reply=reply),patch.object(control,'running_distros',return_value=['Ubuntu-24.04']),patch.object(control,'run',side_effect=[SimpleNamespace(returncode=0,stdout='systemd\npackagekitd\nps\n'),SimpleNamespace(returncode=code,stdout=reply)]):
    if allowed:control.check_other_wsl()
    else:
     with self.assertRaises(RuntimeError):control.check_other_wsl()

 def test_rng_pause_requires_explicit_configuration_and_persists_restore_intent(self):
  with patch.dict(control.CONFIG,{},clear=True),patch.object(control,'run') as run:
   control.pause_rng();run.assert_not_called()
  with tempfile.TemporaryDirectory() as d,patch.object(control,'ROOT',Path(d)),patch.dict(control.CONFIG,{'allow_pause_rng_tunnel':True},clear=True),patch.object(control,'run',return_value=SimpleNamespace(returncode=0)),patch.object(control,'wsl') as wsl:
   control.pause_rng();self.assertTrue(json.loads((Path(d)/'rng-resume.json').read_text())['restart_on_start'])
   wsl.assert_called_once_with('systemctl','stop','cdeterministicrng-tunnel')
   control.restore_rng();self.assertFalse(json.loads((Path(d)/'rng-resume.json').read_text())['restart_on_start'])
   self.assertEqual(wsl.call_args.args,('systemctl','start','cdeterministicrng-tunnel'))
 def test_idle_login_shells_are_allowed_but_active_work_and_rng_are_not(self):
  self.assertTrue(control.distro_idle(['systemd','systemd-timesyn','sh','bash','sshd','ps']))
  for commands in [['systemd','bash','python3'],['systemd','bash','sleep'],['systemd','autossh','ssh'],['sshd','sshd'],[]]:
   self.assertFalse(control.distro_idle(commands))
 def test_status_poll_cannot_overwrite_start_stop_transition(self):
  with patch.object(control,'ROOT',None),patch.object(control,'STATE',dict(control.STATE,running=True,runtime_state='starting',full_stop_verified=False,phase='Starting')):
   control.update(_idle_state=True,runtime_state='stopped',full_stop_verified=True,phase='Stopped',desktop_running=False)
   self.assertEqual(control.snapshot()['runtime_state'],'starting')
   self.assertFalse(control.snapshot()['full_stop_verified'])
 def test_wsl_docker_readiness_is_separate_from_windows_engine_readiness(self):
  with patch.object(control,'ROOT',None),patch.object(control,'wsl',side_effect=[RuntimeError('Not ready'),SimpleNamespace(returncode=0)]) as wsl,patch.object(control.time,'sleep') as sleep:
   control.wait_wsl_engine();self.assertEqual(wsl.call_count,2);sleep.assert_called_once_with(2)
 def test_closed_controller_status_never_starts_docker_or_wsl(self):
  with patch.object(control,'processes',return_value=set()),patch.object(control,'ROOT',None),patch.object(control,'STATE',dict(control.STATE,running=False,runtime_state='unknown')),patch.object(control,'run') as run,patch.object(control.time,'sleep',side_effect=KeyboardInterrupt):
   with self.assertRaises(KeyboardInterrupt):control.status_loop()
   run.assert_not_called();self.assertTrue(control.snapshot()['full_stop_verified'])
 def test_no_engine_probe_when_docker_is_off(self):
  with patch.object(control,'processes',return_value=set()),patch.object(control,'run') as run:
   self.assertFalse(control.engine_running());run.assert_not_called()
 def test_reader_ownership_requires_genesis_and_label(self):
  rows=[{'ID':'own','Labels':'com.docker.compose.project=flop-testnet-01'},
        {'ID':'reader','Labels':'flop.control=testnet-reader,flop.genesis='+control.GENESIS},
        {'ID':'foreign','Names':'other','Labels':'flop.control=testnet-reader,flop.genesis=foreign'}]
  self.assertEqual(control.container_roles(rows),(['other'],['reader']))
 def test_other_work_in_either_ubuntu_blocks_global_shutdown(self):
  for name in ['Ubuntu','Ubuntu-24.04']:
   with self.subTest(name=name),patch.object(control,'running_distros',return_value=[name]),patch.object(control,'run',return_value=SimpleNamespace(returncode=0,stdout='systemd\npython3\nps\n')):
    with self.assertRaises(RuntimeError):control.check_other_wsl()
  with patch.object(control,'running_distros',return_value=['Ubuntu']),patch.object(control,'run',return_value=SimpleNamespace(returncode=0,stdout='systemd\nps\n')):control.check_other_wsl()
 def test_unconfirmed_wsl_stop_never_allows_desktop_shutdown(self):
  for proof in [{},{'network':'devnet','genesis':control.GENESIS,'action':'stop','ok':True},{'network':'testnet','genesis':control.GENESIS,'action':'stop','ok':False}]:
   with patch.object(control,'wsl',return_value=SimpleNamespace(stdout=json.dumps(proof))):
    with self.assertRaises(RuntimeError):control.wsl_action('stop')
 def test_stop_order_and_failed_guard(self):
  for blocked in [False,True]:
   events=[]
   def stop(action):
    events.append('miner')
    if blocked:raise RuntimeError('Offene Verpflichtung')
   def wsl(*args,**kwargs):events.append('services');return SimpleNamespace(returncode=0)
   def docker(*args,**kwargs):events.append('docker');return ''
   def run(*args,**kwargs):events.append('vm');return SimpleNamespace(returncode=0)
   with self.subTest(blocked=blocked),patch.object(control,'ROOT',None),patch.object(control,'STATE',dict(control.STATE)),patch.object(control,'pause_marker'),patch.object(control,'processes',side_effect=[{'com.docker.backend.exe'},set()]),patch.object(control,'running_distros',side_effect=[['Ubuntu-24.04'],[]]),patch.object(control,'pause_rng'),patch.object(control,'engine_running',return_value=True),patch.object(control,'wsl_action',side_effect=stop),patch.object(control,'wsl',side_effect=wsl),patch.object(control,'container_inventory',return_value=([],[])),patch.object(control,'check_other_wsl'),patch.object(control,'stop_keeper'),patch.object(control,'docker',side_effect=docker),patch.object(control,'run',side_effect=run):
    control.ACTION_LOCK.acquire();control.execute('stop')
    self.assertEqual(events,['miner'] if blocked else ['miner','services','docker','vm'])
    self.assertEqual(control.snapshot()['full_stop_verified'],not blocked)
 def test_other_container_keeps_desktop_and_vm_alive(self):
  with patch.object(control,'ROOT',None),patch.object(control,'STATE',dict(control.STATE)),patch.object(control,'pause_marker'),patch.object(control,'processes',return_value={'com.docker.backend.exe'}),patch.object(control,'running_distros',return_value=['Ubuntu-24.04']),patch.object(control,'pause_rng'),patch.object(control,'engine_running',return_value=True),patch.object(control,'wsl_action'),patch.object(control,'wsl'),patch.object(control,'container_inventory',return_value=(['unrelated'],[])),patch.object(control,'docker') as docker,patch.object(control,'run') as run:
   control.ACTION_LOCK.acquire();control.execute('stop')
   docker.assert_not_called();run.assert_not_called();self.assertFalse(control.snapshot()['full_stop_verified'])
 def test_unknown_actions_and_busy_control_fail_closed(self):
  for action in ['stack-start','retire','start; whoami',None]:self.assertEqual(control.submit(action)[1],400)
  control.ACTION_LOCK.acquire()
  try:self.assertEqual(control.submit('start')[1],409)
  finally:control.ACTION_LOCK.release()
 def test_pause_marker_preserves_other_monitor_fields(self):
  with tempfile.TemporaryDirectory() as d,patch.object(control,'ROOT',Path(d)),patch.dict(control.CONFIG,{},clear=True):
   p=Path(d)/'runtime-paused.json';p.write_text(json.dumps({'old_evidence':'keep'}))
   control.pause_marker(True);self.assertTrue(json.loads(p.read_text())['paused'])
   control.pause_marker(False);self.assertFalse(json.loads(p.read_text())['paused'])
   self.assertEqual(json.loads(p.read_text())['old_evidence'],'keep')
if __name__=='__main__':unittest.main()
