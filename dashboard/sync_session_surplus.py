"""Publish the dashboard's finalized session ledger inside the active worker."""
import json
import os
import subprocess
from pathlib import Path
import miner_runtime as runtime

def main():
    if not runtime.read_json('admission-control.json',{}).get('enabled'):return
    if controller_path := os.environ.get('FLOP_WINDOWS_CONTROLLER_STATE'):
        controller = Path(controller_path)
        if json.loads(controller.read_text(encoding='utf-8-sig')).get('enabled') is not True:
            return
    worker='flop-testnet-01-worker-1'
    if subprocess.run(['docker','inspect','--format','{{.State.Running}}',worker],capture_output=True,text=True,timeout=8).stdout.strip()!='true':return
    target = os.environ.get('FLOP_SURPLUS_SSH_TARGET')
    identity = os.environ.get('FLOP_SURPLUS_SSH_IDENTITY')
    known_hosts = os.environ.get('FLOP_SURPLUS_SSH_KNOWN_HOSTS')
    if not target or target.startswith('-') or not identity or not known_hosts:
        raise ValueError('Configure the private surplus tunnel target, identity and known hosts.')
    ssh = ['ssh', '-i', identity, '-o', 'UserKnownHostsFile=' + known_hosts,
           '-o', 'StrictHostKeyChecking=yes', '-o', 'BatchMode=yes',
           '-o', 'ConnectTimeout=8', '--', target]
    result=subprocess.run(ssh+['sudo -n python3 /opt/flop-control/miner_fees.py --session-surplus'],capture_output=True,text=True,timeout=15,check=True)
    ledger=json.loads(result.stdout)
    if ledger['genesis']!=runtime.GENESIS or ledger['address']!=runtime.read_json('public-account.json')['address']:raise ValueError('Wrong surplus ledger')
    write="""import fs from 'node:fs';let body='';for await(const c of process.stdin)body+=c;
const path='/data/audit-evidence/fee-policy-ledger.json';JSON.parse(body);
fs.writeFileSync(path+'.new',body,{mode:0o600});fs.renameSync(path+'.new',path);"""
    subprocess.run(['docker','exec','-i',worker,'node','--input-type=module','-e',write],input=result.stdout,text=True,check=True,timeout=10)

if __name__=='__main__':main()
