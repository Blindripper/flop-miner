"""Read or atomically apply validated admission settings; never sign or restart."""
import argparse,datetime,fcntl,json,sys
from pathlib import Path
def main():
 parser=argparse.ArgumentParser(description=__doc__)
 group=parser.add_mutually_exclusive_group(required=True)
 group.add_argument('--show',action='store_true');group.add_argument('--check',type=Path);group.add_argument('--apply',type=Path)
 args=parser.parse_args()
 sys.path.insert(0,'/opt/flop-control')
 import miner_runtime as rt
 v=rt.configuration()
 def run(cmd,input_text=None):
  p=rt.command(cmd,20,input_text=input_text)
  if p.returncode:raise RuntimeError('Fee policy operation failed; no signing or restart requested')
  return p.stdout
 read=['docker','exec','flop-testnet-01-worker-1','node','-e',"process.stdout.write(require('fs').readFileSync('/data/audit-evidence/fee-policy-config.json','utf8'))"]
 if args.show:print(run(read));return
 path=args.check or args.apply
 raw=path.read_text();assert len(raw.encode())<=4096,'Policy file too large'
 validate="import {validatePolicy} from '/stage/fee-guard.mjs';let s='';for await(const c of process.stdin)s+=c;console.log(JSON.stringify(validatePolicy(JSON.parse(s))));"
 normalized=run(['docker','run','--rm','-i','--read-only','--network','none','--cap-drop=ALL','--security-opt=no-new-privileges',
  '--mount','type=bind,src='+str(rt.ROOT/'fee-guard')+',dst=/stage,readonly','--entrypoint','node',v['FLOP_CLI'],'--input-type=module','-e',validate],raw)
 if args.check:print(normalized);return
 with (rt.ROOT/'operation.lock').open('a') as lock:
  fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
  previous=run(read)
  stamp=datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%dT%H%M%SZ')
  backup=rt.ROOT/('fee-policy-config-backup-'+stamp+'.json');backup.write_text(previous);backup.chmod(0o600)
  write="const fs=require('fs');let s='';process.stdin.on('data',c=>s+=c);process.stdin.on('end',()=>{JSON.parse(s);const p='/data/audit-evidence/fee-policy-config.json';fs.writeFileSync(p+'.tmp',s,{mode:0o600});fs.renameSync(p+'.tmp',p);});"
  run(['docker','exec','-i','flop-testnet-01-worker-1','node','-e',write],normalized)
  assert json.loads(run(read))==json.loads(normalized),'Applied policy readback differs'
  print(json.dumps({'applied':True,'takes_effect_within_seconds':15,'backup':backup.name,'policy':json.loads(normalized)}))
if __name__=='__main__':main()
