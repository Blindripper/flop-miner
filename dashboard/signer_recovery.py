"""Reconcile only an exactly proven successful signed attempt; never replay work."""
import hashlib
import json
import re
import subprocess
import time
import miner_runtime as runtime

WORKER = 'flop-testnet-01-worker-1'
HEX = re.compile(r'^0x[0-9a-f]{64}$')
DIGEST = re.compile(r'^[0-9a-f]{64}$')
DETAIL = 'Signer fenced – transaction reconciliation required.'
READ_FENCE = r"""const fs=require('fs');
const root='/data/audit-evidence',prefix=process.argv[1]+'-';
const paths=fs.readdirSync(root).filter(n=>n.startsWith(prefix)&&n.endsWith('.signer-fence.json'));
if(paths.length!==1)throw Error('expected exactly one signer fence');
const path=root+'/'+paths[0],fd=fs.openSync(path,fs.constants.O_RDONLY|fs.constants.O_NOFOLLOW);
try{const st=fs.fstatSync(fd);if(!st.isFile()||st.uid!==process.getuid()||(st.mode&63)!==0||st.size>131072)throw Error('unsafe fence');process.stdout.write(fs.readFileSync(fd));}finally{fs.closeSync(fd);}
"""


def note(state, detail, **fields):
    result = {'state': state, 'detail': detail, 'checked_at': runtime.utc(), **fields}
    previous = runtime.read_json('signer-recovery.json', {})
    runtime.persist('signer-recovery.json', result)
    if any(previous.get(k) != result.get(k) for k in ('state', 'detail', 'fence_sha256')):
        print(json.dumps(result, ensure_ascii=False), flush=True)
    return result


def approved():
    control = runtime.read_json('admission-control.json', {})
    address = runtime.read_json('public-account.json', {}).get('address')
    return control.get('enabled') is True and bool(address) and control.get('address') == address


def read_attempt(digest, values):
    result = runtime.command(['docker', 'exec', WORKER, 'node', '-e', READ_FENCE, runtime.GENESIS], 8)
    if result.returncode or hashlib.sha256(result.stdout.encode()).hexdigest() != digest:
        raise ValueError('fence unavailable or changed')
    attempt = json.loads(result.stdout)
    signed = attempt.get('signed') or {}
    if (attempt.get('version') != 3 or attempt.get('genesisHash') != runtime.GENESIS
            or not HEX.fullmatch(attempt.get('signerAccountId', ''))
            or not re.fullmatch(r'[0-9a-f-]{36}', attempt.get('attemptId', ''))):
        raise ValueError('unsupported fence identity')
    for key in ('txHash', 'callHash', 'checkpointHash'):
        if not HEX.fullmatch(signed.get(key, '')):
            raise ValueError('invalid signed selector')
    for key in ('birth', 'death', 'nonce'):
        if not re.fullmatch(r'0|[1-9][0-9]*', signed.get(key, '')):
            raise ValueError('invalid signed number')
    if not 0 < int(signed['death']) - int(signed['birth']) <= 256:
        raise ValueError('unsupported mortality; manual review required')
    address = runtime.read_json('public-account.json', {}).get('address')
    if not isinstance(address, str) or not address:
        raise ValueError('missing public identity')
    # Original bytes are used in memory for the digest, never sent to the chain reader or persisted here.
    # The worker independently verifies its original signed bytes again during POST.
    selector = {k: signed[k] for k in ('txHash', 'callHash', 'checkpointHash', 'birth', 'death', 'nonce')}
    selector.update(genesis=runtime.GENESIS, address=address, signerAccountId=attempt['signerAccountId'])
    return attempt['attemptId'], selector


def prove(selector, values):
    # The existing pinned CLI has the chain decoder. No signer, env file or keys are mounted.
    result = runtime.command(['docker', 'run', '--rm', '-i', '--network', 'host',
        '--read-only', '--cap-drop=ALL', '--security-opt=no-new-privileges',
        '--label', 'flop.control=signer-proof', '--label', 'flop.genesis=' + runtime.GENESIS,
        '-e', 'FLOP_READ_RPC=' + runtime.rpc_config.DOCKER_HTTP_RPC,
        '-v', str(runtime.ROOT / 'rpc-readiness.mjs') + ':/app/rpc-readiness.mjs:ro',
        '-v', str(runtime.ROOT / 'signer-proof.mjs') + ':/app/signer-proof.mjs:ro',
        '--entrypoint', 'node', values['FLOP_CLI'], '/app/signer-proof.mjs'],
        55, input_text=json.dumps(selector))
    if result.returncode:
        raise RuntimeError('chain proof unavailable')
    proof = json.loads(result.stdout)
    if any(proof.get(k) != v for k, v in selector.items()):
        raise ValueError('chain proof identity differs')
    return proof


def attempt_recovery(curl_json, values):
    base = 'http://127.0.0.1:8645'
    def request(path, **kwargs):
        return curl_json(base + path, token=values['SESSION_AUTH_TOKEN'], **kwargs)
    response = request('/internal/signer-fence', timeout=5)
    status = response.get('data') or {}
    if not response.get('ok') or type(status.get('fenced')) is not bool:
        return note('unavailable', DETAIL + ' Current fence status unavailable.', retry_at=time.time()+60)
    if not status['fenced']:
        return None
    digest = status.get('fenceSha256')
    if not isinstance(digest, str) or not DIGEST.fullmatch(digest) or status.get('fencePresent') is not True:
        return note('manual_review', DETAIL + ' No uniquely bound attempt record.', retry_at=time.time()+300)
    previous = runtime.read_json('signer-recovery.json', {})
    if previous.get('fence_sha256') == digest and previous.get('retry_at', 0) > time.time():
        return previous
    note('checking', DETAIL + ' Checking finalized chain state.', fence_sha256=digest)
    try:
        attempt_id, selector = read_attempt(digest, values)
        proof = prove(selector, values)
        if proof.get('outcome') != 'finalized_success':
            return note('manual_review', DETAIL + ' No successful outcome proven; signer remains fenced.',
                        fence_sha256=digest, retry_at=time.time()+300)
        block_hash = proof.get('blockHash')
        if not isinstance(block_hash, str) or not HEX.fullmatch(block_hash):
            raise ValueError('invalid proof block')
        # A concurrent operation or changed marker invalidates this exact request.
        if not approved() or runtime.read_json('public-account.json', {}).get('address') != selector['address']:
            return note('paused', 'Transaction reconciliation paused; current identity approval is required.')
        fresh = request('/internal/signer-fence', timeout=5)
        if (not fresh.get('ok') or (fresh.get('data') or {}).get('fenced') is not True
                or (fresh.get('data') or {}).get('fenceSha256') != digest):
            raise ValueError('fence changed during proof')
        result = request('/internal/signer-fence', data={'mode':'reconcile',
            'expectedFenceSha256':digest, 'finalizedBlockHash':block_hash}, timeout=25)
        data = result.get('data') or {}
        resolution = data.get('resolution') or {}
        if (not result.get('ok') or data.get('ok') is not True
                or resolution.get('outcome') != 'finalized_success'
                or resolution.get('txHash') != selector['txHash']
                or resolution.get('blockHash') != block_hash or resolution.get('attemptId') != attempt_id):
            raise RuntimeError('worker did not confirm exact recovery')
        final = request('/internal/signer-fence', timeout=5)
        state = final.get('data') or {}
        if (not final.get('ok') or state.get('fenced') is not False
                or state.get('fenceSha256') == digest):
            raise RuntimeError('unfenced state not confirmed')
        return note('recovered', 'Successful transaction confirmed at finality; signer released.',
                    fence_sha256=digest, tx_hash=selector['txHash'], block_hash=block_hash,
                    block=proof.get('block'), outcome='finalized_success')
    except (OSError, ValueError, KeyError, TypeError, RuntimeError, subprocess.TimeoutExpired):
        # Never emit raw process output, signed bytes, request headers or exception payloads.
        return note('unconfirmed', DETAIL + ' Proof or release unconfirmed; another check will follow.',
                    fence_sha256=digest, retry_at=time.time()+60)


def tick(curl_json):
    if not approved():
        return None
    if not runtime.LOCK.acquire(blocking=False):
        return None
    try:
        with (runtime.ROOT / 'operation.lock').open('a') as lock:
            try:
                runtime.fcntl.flock(lock, runtime.fcntl.LOCK_EX | runtime.fcntl.LOCK_NB)
            except BlockingIOError:
                return None
            if not approved():
                return None
            return attempt_recovery(curl_json, runtime.configuration())
    finally:
        runtime.LOCK.release()
