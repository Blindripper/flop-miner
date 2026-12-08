"""Testnet control on Windows, independent of Docker and WSL lifetime."""
import argparse,csv,datetime as dt,hmac,io,json,os,subprocess,threading,time
from pathlib import Path
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
GENESIS='0x918abd58fb16306b30ef3886514cfaebffecb4de43e82b6f8ec4795c43cfd800'
CONFIG={};ROOT=None;LOCK=threading.Lock();ACTION_LOCK=threading.Lock();KEEPER=None
STATE={'network':'testnet','genesis':GENESIS,'enabled':True,'running':False,'runtime_state':'unknown','full_stop_verified':False,'phase':'Checking Windows control'}
SYSTEM32=Path(os.environ.get('SystemRoot','C:/Windows'))/'System32'
NO_WINDOW=getattr(subprocess,'CREATE_NO_WINDOW',0)
UNITS=['flop-agent','flop-testnet-admission','flop-model-discovery','flop-model-qualification','flop-tunnel','flop-rpc-tunnel']
def utc():return dt.datetime.now(dt.timezone.utc).isoformat()
def run(args,timeout=30):
 return subprocess.run([str(a) for a in args],capture_output=True,text=True,encoding='utf-8',errors='replace',timeout=timeout,creationflags=NO_WINDOW)
def snapshot():
 with LOCK:return dict(STATE)
def update(_idle_state=False,**fields):
 with LOCK:
  if _idle_state and STATE.get('running'):
   fields={k:v for k,v in fields.items() if k not in ('runtime_state','full_stop_verified','phase')}
  STATE.update(fields,updated_at=utc())
  if ROOT:
   p=ROOT/'controller-state.tmp';p.write_text(json.dumps(STATE,ensure_ascii=False),encoding='utf-8');p.replace(ROOT/'controller-state.json')
def pause_marker(paused):
 p=Path(CONFIG.get('pause_marker',ROOT/'runtime-paused.json'))
 try:d=json.loads(p.read_text(encoding='utf-8-sig'))
 except (OSError,ValueError):d={}
 d.update(paused=paused,resume_requires_user_request=paused,updated_at=utc(),stage='full_stop_requested' if paused else 'runtime_started',monitor_rule='When paused, monitoring must not start WSL, Docker, GPU probes or local miner services. Explicit lifecycle requests use the independent Windows controller.')
 t=p.with_suffix('.tmp');t.write_text(json.dumps(d,ensure_ascii=False,indent=2),encoding='utf-8');t.replace(p)
def processes():
 p=run([SYSTEM32/'tasklist.exe','/FO','CSV','/NH'],8)
 if p.returncode:raise RuntimeError('Windows process check failed; full stop unconfirmed.')
 return {r[0].lower() for r in csv.reader(io.StringIO(p.stdout)) if r}
def runtime_processes(names):return names & {'vmmemwsl','vmmemwsl.exe','com.docker.backend.exe','docker desktop.exe'}
def engine_running():
 if 'com.docker.backend.exe' not in processes():return False
 return run([CONFIG['docker'],'info','--format','{{.ServerVersion}}'],8).returncode==0
def docker(*args,timeout=30):
 p=run([CONFIG['docker'],*args],timeout)
 if p.returncode:raise RuntimeError('Docker action unconfirmed. Check operating status.')
 return p.stdout
def container_roles(rows):
 other=[];readers=[]
 for r in rows:
  labels=dict(x.split('=',1) for x in r.get('Labels','').split(',') if '=' in x)
  if labels.get('com.docker.compose.project')=='flop-testnet-01':continue
  if labels.get('flop.control')=='testnet-reader' and labels.get('flop.genesis')==GENESIS:readers.append(r['ID'])
  else:other.append(r.get('Names','unbekannt'))
 return other,readers
def container_inventory():return container_roles([json.loads(x) for x in docker('ps','--format','{{json .}}',timeout=10).splitlines() if x.strip()])
def wsl(*args,timeout=90):
 p=run([SYSTEM32/'wsl.exe','-d','Ubuntu-24.04','-u','root','--',*args],timeout)
 if p.returncode:raise RuntimeError('Local Testnet control could not confirm the action.')
 return p
def wsl_action(action):
 if action not in ('start','stop'):raise ValueError('Unknown Testnet action')
 ensure_rpc()
 p=wsl('python3','-u','/opt/flop-control/windows-command.py',action,timeout=2520 if action=='stop' else 600);rows=[]
 for line in p.stdout.splitlines():
  try:rows.append(json.loads(line))
  except ValueError:pass
 proof=rows[-1] if rows else {}
 if proof.get('network')!='testnet' or proof.get('genesis')!=GENESIS or proof.get('action')!=action or proof.get('ok') is not True:
  raise RuntimeError(str(proof.get('phase') or 'Miner action was not confirmed successful.')[:600])
 return proof
def ensure_rpc():
 wsl('systemctl','start','flop-rpc-tunnel')
 code="import json,urllib.request; q=urllib.request.Request('http://127.0.0.1:19944',data=json.dumps({'jsonrpc':'2.0','id':1,'method':'chain_getBlockHash','params':[0]}).encode(),headers={'Content-Type':'application/json'}); d=json.load(urllib.request.urlopen(q,timeout=2)); assert d.get('result')=="+repr(GENESIS)
 deadline=time.monotonic()+30
 while True:
  try:wsl('python3','-c',code,timeout=5);return
  except (RuntimeError,OSError,subprocess.TimeoutExpired):
   if time.monotonic()>deadline:raise RuntimeError('Private Testnet RPC is not ready; refusing an unverified miner action.')
   time.sleep(1)
def running_distros():
 p=subprocess.run([str(SYSTEM32/'wsl.exe'),'--list','--running','--quiet'],capture_output=True,timeout=12,creationflags=NO_WINDOW)
 if p.returncode:raise RuntimeError('Could not safely inspect running WSL distributions.')
 text=p.stdout.decode('utf-16-le' if b'\x00' in p.stdout[:40] else 'utf-8',errors='replace')
 return [x.strip().lstrip('\ufeff') for x in text.splitlines() if x.strip()]
def distro_idle(commands,*,packagekit_idle=False,snapd_idle=False):
 allowed={'systemd','systemd-journal','systemd-udevd','systemd-resolve','systemd-network','systemd-logind','systemd-timesyn','dbus-daemon','rsyslogd','cron','unattended-upgr','networkd-dispat','chronyd','chronyd-starter','polkitd','agetty','(agetty)','(sd-pam)','init','ps','docker-desktop-','wsl-pro-service','wsl-pro-status','login','(udev-worker)','plan9','sh','bash','sshd'}
 if packagekit_idle:allowed.add('packagekitd')
 if snapd_idle:allowed.add('snapd')
 allowed.add('systemd-timedat')  # Standard idle systemd clock service.
 # Idle login shells are created by WSL/systemd and Docker integration. Any active
 # command/editor/server remains a separate process and is rejected below.
 return bool(commands) and commands.count('sshd')<=1 and all(x in allowed or x.startswith(('Relay(','SessionLeader','init')) for x in commands)
def check_other_wsl():
 for name in running_distros():
  if name=='docker-desktop':continue
  if name not in ('Ubuntu','Ubuntu-24.04'):raise RuntimeError('Miner stopped; another WSL distribution is active. Full memory release is blocked.')
  p=run([SYSTEM32/'wsl.exe','-d',name,'-u','root','--','ps','-eo','comm='],12)
  rows=[x.strip() for x in p.stdout.splitlines() if x.strip()]
  packagekit_idle=False
  if p.returncode==0 and 'packagekitd' in rows:
   probe=run([SYSTEM32/'wsl.exe','-d',name,'-u','root','--','busctl','--system','call','org.freedesktop.PackageKit','/org/freedesktop/PackageKit','org.freedesktop.PackageKit','GetTransactionList'],8)
   packagekit_idle=probe.returncode==0 and probe.stdout.strip()=='ao 0'
  snapd_idle=False
  if p.returncode==0 and 'snapd' in rows:
   probe=run([SYSTEM32/'wsl.exe','-d',name,'-u','root','--','curl','--silent','--show-error','--max-time','3','--unix-socket','/run/snapd.socket','http://localhost/v2/changes?select=in-progress'],6)
   try:
    result=json.loads(probe.stdout);snapd_idle=probe.returncode==0 and result.get('type')=='sync' and result.get('status-code')==200 and result.get('result')==[]
   except (ValueError,AttributeError):pass
  if p.returncode or not distro_idle(rows,packagekit_idle=packagekit_idle,snapd_idle=snapd_idle):
   raise RuntimeError('Miner stopped; other work detected in Ubuntu ('+', '.join(sorted(set(rows)))+'). Full memory release is blocked.')
def pause_rng():
 if CONFIG.get('allow_pause_rng_tunnel') is not True:return
 args=[SYSTEM32/'wsl.exe','-d','Ubuntu-24.04','-u','root','--','systemctl','is-active','--quiet','cdeterministicrng-tunnel']
 p=run(args,12)
 if p.returncode==0:
  target=ROOT/'rng-resume.json';temporary=target.with_suffix('.tmp')
  temporary.write_text(json.dumps({'restart_on_start':True,'updated_at':utc()}));temporary.replace(target)
  wsl('systemctl','stop','cdeterministicrng-tunnel')
 elif p.returncode not in (3,4):raise RuntimeError('Could not safely inspect the explicitly authorized optional tunnel.')
def restore_rng():
 if CONFIG.get('allow_pause_rng_tunnel') is not True:return
 target=ROOT/'rng-resume.json'
 try:pending=json.loads(target.read_text()).get('restart_on_start') is True
 except (OSError,ValueError):pending=False
 if pending:
  wsl('systemctl','start','cdeterministicrng-tunnel')
  temporary=target.with_suffix('.tmp');temporary.write_text(json.dumps({'restart_on_start':False,'updated_at':utc()}));temporary.replace(target)
def stop_keeper():
 global KEEPER
 if KEEPER and KEEPER.poll() is None:
  KEEPER.terminate()
  try:KEEPER.wait(timeout=5)
  except subprocess.TimeoutExpired:KEEPER.kill()
 KEEPER=None
def start_keeper():
 global KEEPER
 if KEEPER is None or KEEPER.poll() is not None:
  KEEPER=subprocess.Popen([str(SYSTEM32/'wsl.exe'),'-d','Ubuntu-24.04','-u','root','--','sleep','infinity'],stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,creationflags=NO_WINDOW)
def wait_wsl_engine():
 deadline=time.monotonic()+120
 update(phase='Checking Docker connectivity inside Ubuntu')
 while True:
  try:
   wsl('docker','info','--format','{{.ServerVersion}}',timeout=8)
   return
  except (RuntimeError,OSError,subprocess.TimeoutExpired):
   if time.monotonic()>deadline:raise RuntimeError('Docker is running on Windows but its Ubuntu connection did not become ready.')
   time.sleep(2)
def execute(action):
 try:
  if action=='start':
   update(runtime_state='starting',full_stop_verified=False,phase='Starting Docker and local Testnet control')
   if not engine_running():docker('desktop','start','--timeout','180',timeout=190)
   deadline=time.monotonic()+120
   while not engine_running():
    if time.monotonic()>deadline:raise RuntimeError('Docker engine is not ready.')
    time.sleep(2)
   start_keeper();wait_wsl_engine();restore_rng();wsl('systemctl','start',*UNITS)
   update(phase='Starting the verified model; registration and fee funding remain prerequisites for the worker')
   proof=wsl_action('start');pause_marker(False)
   update(runtime_state='running',running=False,ok=True,phase=proof['phase'])
  else:
   pause_marker(True)
   update(runtime_state='stopping',full_stop_verified=False,phase='Checking commitments, then fully stopping the miner, Docker and WSL')
   names=processes()
   distros=running_distros()
   if 'com.docker.backend.exe' in names:
    if not engine_running():raise RuntimeError('Docker is not responding; commitments and orderly miner shutdown are unconfirmed.')
    wsl_action('stop')
   if 'Ubuntu-24.04' in distros or 'com.docker.backend.exe' in names:
    update(phase='Miner stop confirmed; stopping helper services and automatic model checks')
    wsl('systemctl','stop',*UNITS,timeout=120)
    pause_rng()
   if 'com.docker.backend.exe' in names:
    other,readers=container_inventory()
    if other:raise RuntimeError('Miner stopped; other Docker projects are active. Docker/WSL shutdown is blocked.')
    if readers:docker('stop','--time','5',*readers,timeout=20)
   stop_keeper()
   check_other_wsl()
   update(phase='Stopping Docker and WSL; verifying memory release on Windows')
   if 'com.docker.backend.exe' in names or 'docker desktop.exe' in names:docker('desktop','stop','--timeout','120',timeout=130)
   p=run([SYSTEM32/'wsl.exe','--shutdown'],40)
   if p.returncode:raise RuntimeError('Miner stopped; WSL shutdown unconfirmed.')
   deadline=time.monotonic()+30
   while runtime_processes(processes()) or running_distros():
    if time.monotonic()>deadline:raise RuntimeError('Miner stopped; Docker/WSL memory has not yet been fully released.')
    time.sleep(1)
   update(runtime_state='stopped',running=False,ok=True,full_stop_verified=True,desktop_running=False,runtime_processes_present=False,phase='Miner, Docker and WSL fully stopped. Windows control and dashboard remain available.')
 except Exception as error:
  message=str(error)[:600] if isinstance(error,RuntimeError) else ('Operating action timed out; retry Stop and check the status.' if isinstance(error,subprocess.TimeoutExpired) else 'Operating action unconfirmed; check controlled runtime status.')
  update(runtime_state='failed',running=False,ok=False,full_stop_verified=False,phase=message)
 finally:ACTION_LOCK.release()
def submit(action):
 if action not in ('start','stop'):return {'ok':False,'error':'Unbekannte Testnet-Aktion'},400
 if not ACTION_LOCK.acquire(blocking=False):return {'ok':False,'error':'An operating action is already running'},409
 update(running=True,action=action,ok=None,phase='Aktion angenommen')
 threading.Thread(target=execute,args=(action,),daemon=True).start()
 return {'ok':True,'operation':snapshot()},202
def tunnel_loop():
 while True:
  try:
   p=subprocess.Popen([str(SYSTEM32/'OpenSSH/ssh.exe'),'-N','-T','-i',CONFIG['ssh_key'],'-o','UserKnownHostsFile='+CONFIG['known_hosts'],'-o','StrictHostKeyChecking=yes','-o','BatchMode=yes','-o','IdentitiesOnly=yes','-o','ConnectTimeout=8','-o','ExitOnForwardFailure=yes','-o','ServerAliveInterval=20','-o','ServerAliveCountMax=3','-R','127.0.0.1:18768:127.0.0.1:8768',CONFIG['ssh_target']],stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,creationflags=NO_WINDOW)
   p.wait()
  except OSError:pass
  time.sleep(5)
def status_loop():
 while True:
  try:
   names=processes();fields={'desktop_running':'com.docker.backend.exe' in names,'runtime_processes_present':bool(runtime_processes(names))};state=snapshot()
   if not state.get('running') and state.get('runtime_state') in ('unknown','stopped'):
    stopped=not runtime_processes(names)
    fields.update(runtime_state='stopped' if stopped else 'unknown',full_stop_verified=stopped,phase='Miner fully stopped; start control available.' if stopped else 'Local runtime active; status will be checked safely during start/stop.')
   update(_idle_state=True,**fields)
  except (OSError,RuntimeError,subprocess.TimeoutExpired):update(full_stop_verified=False)
  time.sleep(10)
class Handler(BaseHTTPRequestHandler):
 def log_message(self,*args):pass
 def reply(self,data,code=200):
  body=json.dumps(data,ensure_ascii=False).encode();self.send_response(code)
  for k,v in {'Content-Type':'application/json; charset=utf-8','Content-Length':str(len(body)),'Cache-Control':'no-store','X-Content-Type-Options':'nosniff'}.items():self.send_header(k,v)
  self.end_headers();self.wfile.write(body)
 def authorized(self):return hmac.compare_digest(self.headers.get('Authorization',''),'Bearer '+Path(CONFIG['token_file']).read_text().strip())
 def do_GET(self):
  if not self.authorized():return self.reply({'error':'Unauthorized'},401)
  if self.path!='/api/operation':return self.reply({'error':'Not found'},404)
  self.reply(snapshot())
 def do_POST(self):
  if not self.authorized():return self.reply({'error':'Unauthorized'},401)
  if self.path!='/api/action':return self.reply({'error':'Not found'},404)
  try:
   size=int(self.headers.get('Content-Length','0'))
   if not 0<size<=1024:raise ValueError()
   body=json.loads(self.rfile.read(size))
   if not isinstance(body,dict):raise ValueError()
  except (ValueError,TypeError):return self.reply({'error':'Invalid request'},400)
  data,code=submit(body.get('action'));self.reply(data,code)
def restore_live_state():
 try:
  prior=json.loads((ROOT/'controller-state.json').read_text(encoding='utf-8-sig'))
  age=(dt.datetime.now(dt.timezone.utc)-dt.datetime.fromisoformat(prior['updated_at'])).total_seconds()
  if (prior.get('network')!='testnet' or prior.get('genesis')!=GENESIS or not -5<=age<=45 or
      prior.get('runtime_state') not in ('running','unknown') or prior.get('running') is not False or not engine_running()):
   return
  states=docker('inspect','--format','{{.State.Running}}','flop-testnet-01-worker-1','flop-testnet-01-backend-1',timeout=6)
  if states.split()==['true','true']:
   update(runtime_state='running',running=False,ok=True,full_stop_verified=False,
          phase='Miner services are running. Stop control is available.')
 except (OSError,RuntimeError,ValueError,TypeError,KeyError,subprocess.TimeoutExpired):
  return

def main():
 global ROOT
 parser=argparse.ArgumentParser();parser.add_argument('--config',required=True);parser.add_argument('--restore-live-state',action='store_true')
 args=parser.parse_args();p=Path(args.config);ROOT=p.parent;CONFIG.update(json.loads(p.read_text(encoding='utf-8')))
 # No WSL/Docker/GPU start on login; bind first so duplicate autostarts fail safely.
 server=ThreadingHTTPServer(('127.0.0.1',8768),Handler)
 if args.restore_live_state:restore_live_state()
 threading.Thread(target=tunnel_loop,daemon=True).start();threading.Thread(target=status_loop,daemon=True).start();server.serve_forever()
if __name__=='__main__':main()
