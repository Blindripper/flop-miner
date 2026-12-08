"""Drain signed testnet offers, then prove this worker has no unfinished work."""
import json
import re
import secrets
import subprocess
import time

import miner_runtime as runtime
import session_evidence

WORKER = 'flop-testnet-01-worker-1'
BACKEND = 'flop-testnet-01-backend-1'
WORKER_DATA = '/data/audit-evidence'
STOP_TIMEOUT = 1650
FULL_SCAN_TIMEOUT = 900
RECHECK_TIMEOUT = 260
READER_EXIT_GRACE = 20
BLOCK_POLL = 6
IDENTITY = re.compile('[0-9a-f]{32}')


def docker_json(args, timeout=12, payload=None):
    p = runtime.command(['docker', *args], timeout, input_text=payload)
    if p.returncode:
        raise RuntimeError('Stop blocked. Worker evidence is unavailable.')
    return json.loads(p.stdout)


def stop_read(values, address, *, deadline=None, **request):
    full_scan = not request.get('headOnly') and 'ids' not in request
    timeout = FULL_SCAN_TIMEOUT if full_scan else RECHECK_TIMEOUT
    if deadline is not None:
        timeout = min(timeout, int(deadline - time.monotonic()) - READER_EXIT_GRACE)
    timeout_error = 'Stop blocked. The finalized channel scan timed out.'
    if timeout <= 0:
        raise RuntimeError(timeout_error)
    args = ['docker', 'run', '--rm', '-i', '--read-only', '--network', 'host',
            '--cap-drop=ALL', '--security-opt=no-new-privileges',
            '--label', 'flop.control=testnet-reader', '--label', 'flop.genesis='+runtime.GENESIS,
            '-e', 'FLOP_READ_RPC='+runtime.rpc_config.DOCKER_HTTP_RPC,
            '-e', f'FLOP_STOP_READ_TIMEOUT_SECONDS={timeout}',
            '-v', str(runtime.ROOT/'stop-read.mjs')+':/app/stop-read.mjs:ro',
            '-v', str(runtime.ROOT/'rpc-readiness.mjs')+':/app/rpc-readiness.mjs:ro',
            '--entrypoint', 'node', values['FLOP_CLI'], '/app/stop-read.mjs']
    try:
        p = runtime.command(args, timeout + READER_EXIT_GRACE,
                            input_text=json.dumps({'address': address, 'localWork': [], **request}))
    except subprocess.TimeoutExpired as error:
        raise RuntimeError(timeout_error) from error
    if p.returncode == 124:
        raise RuntimeError(timeout_error)
    if p.returncode:
        raise RuntimeError('Stop blocked. The finalized channel scan is incomplete.')
    proof = json.loads(p.stdout)
    if (proof.get('genesis')!=runtime.GENESIS or type(proof.get('block')) is not int
            or not 0<=time.time()*1000-proof.get('chainTime',0)<90000
            or not request.get('headOnly') and proof.get('address')!=address):
        raise RuntimeError('Stop blocked. Chain evidence is unknown or stale.')
    return proof


def worker_http(values, path):
    p = runtime.command(['curl', '--fail', '--silent', '--max-time', '5', '--config', '-',
                         'http://127.0.0.1:8645'+path],8,
                        input_text='header = "Authorization: Bearer '+values['SESSION_AUTH_TOKEN']+'"\n')
    return json.loads(p.stdout) if not p.returncode else {}


def worker_status(address, values):
    drain=worker_http(values,'/internal/session-diagnostics').get('stop_drain') or {}
    if (drain.get('genesis')!=runtime.GENESIS or drain.get('address')!=address
            or not IDENTITY.fullmatch(str(drain.get('boot')))
            or not -15000<=time.time()*1000-drain.get('checked_at_ms',0)<=15000):
        raise RuntimeError('Stop blocked. Worker offer status is unavailable.')
    return drain


def write_marker(marker):
    script = """import fs from 'node:fs';let raw='';for await(const s of process.stdin)raw+=s;
const path='/data/audit-evidence/stop-drain.json';
fs.writeFileSync(path+'.new',raw,{mode:0o600,flush:true});fs.renameSync(path+'.new',path);
console.log('{}');"""
    docker_json(['exec', '-i', WORKER, 'node', '--input-type=module', '-e', script], payload=json.dumps(marker))


def local_work(address):
    packet = docker_json(['exec', WORKER, 'node', '-e', session_evidence.SCRIPT, runtime.GENESIS, address], timeout=30)
    if (packet.get('genesis')!=runtime.GENESIS or packet.get('address')!=address
            or packet.get('available') is not True or not isinstance(packet.get('sessions'),list)):
        raise RuntimeError('Stop blocked. Local session evidence is unavailable.')
    return [s['channel'] for s in packet['sessions'] if s.get('turns') or s.get('checkpoint') or s.get('retired')]


def idle_worker(values):
    # Keep the bearer out of command-line arguments and public stop evidence.
    fence=worker_http(values,'/internal/signer-fence')
    if fence.get('fenced') is not False or fence.get('fencePresent') is not False:
        return False
    script = """import json,os,urllib.request
r=urllib.request.Request('http://127.0.0.1:8000/internal/flop-activity',
headers={'Authorization':'Bearer '+os.environ['INFERENCE_API_KEY']})
with urllib.request.urlopen(r,timeout=5) as f: print(json.dumps({'running':json.load(f).get('running')}))"""
    activity=docker_json(['exec', BACKEND, 'python3', '-c', script])
    return type(activity.get('running')) is int and activity['running']==0


def blocking(proof):
    return (any(type(proof.get(key)) is not int or proof[key]!=0 for key in ('activeReservations','forwardChannels'))
            or not isinstance(proof.get('channels'),list)
            or any(row.get('reason')!='expired_without_work' for row in proof['channels']))


def clear():
    pending=runtime.read_json('stop-request.json',{})
    if pending.get('genesis')!=runtime.GENESIS:
        return
    state=docker_json(['inspect','--format','{{json .State}}',WORKER])
    if state.get('Running') is True:
        script="require('node:fs').rmSync('/data/audit-evidence/stop-drain.json',{force:true});console.log('{}');"
        docker_json(['exec',WORKER,'node','-e',script])
    (runtime.ROOT/'stop-request.json').unlink(missing_ok=True)


def prepare(values, phase):
    address=runtime.read_json('public-account.json',{})['address']
    state=docker_json(['inspect','--format','{{json .State}}',WORKER])
    if state.get('Running') is not True:
        if state.get('Running') is not False:
            raise RuntimeError('Stop blocked. Worker state is unknown.')
        prior=runtime.read_json('stop-check.json',{})
        if (prior.get('genesis')==runtime.GENESIS and prior.get('address')==address
                and prior.get('worker_started_at')==state.get('StartedAt')
                and prior.get('safe') is True and not blocking(prior)):
            proof=stop_read(values,address,ids=[r['id'] for r in prior['channels']])
            if not blocking(proof):
                return
        # An independently stopped worker can still own outstanding work.
        phase('Stop pending. Scanning all open testnet channels.')
        proof=stop_read(values,address)
        if blocking(proof) or proof['channels']:
            raise RuntimeError('Stop blocked. Compute channels are open or unconfirmed.')
        return
    if state.get('Paused') is not False:
        raise RuntimeError('Stop blocked. Worker state is unknown.')

    marker={'genesis':runtime.GENESIS,'address':address,'boot':worker_status(address,values)['boot'],
            'id':secrets.token_hex(16),'phase':'draining'}
    runtime.persist('stop-request.json',marker)
    write_marker(marker)
    until=time.monotonic()+STOP_TIMEOUT
    ids=None
    while time.monotonic()<until:
        status=worker_status(address,values)
        if status['boot']!=marker['boot']:
            raise RuntimeError('Stop blocked. The worker restarted during the check.')
        notified=status.get('id')==marker['id'] and status.get('phase')==marker['phase']
        expiry=status.get('offer_expiry')
        if not notified or not isinstance(expiry,str) or not expiry.isdecimal():
            phase('Stop pending. Closing admission to new work.')
        elif marker['phase']=='draining':
            head=stop_read(values,address,deadline=until,headOnly=True)['block']
            if head>int(expiry) and status.get('sessions')==0 and idle_worker(values):
                marker['phase']='sealed'
                write_marker(marker)
                phase('New sessions paused. Checking finalized commitments.')
            else:
                phase('Stop pending. Waiting for current sessions and offers to finish.'
                      + (f' Last offer valid through block {int(expiry)}.' if head<=int(expiry) else ''))
        else:
            work=local_work(address)
            kwargs={'ids':ids} if ids is not None else {}
            if ids is None:
                phase('Stop pending. Scanning all open testnet channels.')
            proof=stop_read(values,address,deadline=until,localWork=work,**kwargs)
            # Keep all still-open IDs from the complete scan when rechecking.
            ids=[row['id'] for row in proof['channels']]
            status=worker_status(address,values)
            idle=(status['boot']==marker['boot'] and status.get('id')==marker['id'] and status.get('phase')=='sealed'
                  and status.get('sessions')==0 and proof['block']>int(status.get('offer_expiry') or 0) and idle_worker(values))
            safe=idle and not blocking(proof) and 0<=time.time()*1000-proof['chainTime']<60000
            runtime.persist('stop-check.json',{**proof,'safe':safe,'worker_started_at':state.get('StartedAt')})
            if safe:
                return
            phase('Stop waits for active work, reservations or settlements. See each channel for details.')
        time.sleep(BLOCK_POLL)
    raise RuntimeError('Stop blocked. Offers, work or settlements are still open. Admission remains paused.')
