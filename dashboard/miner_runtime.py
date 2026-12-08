"""Fixed operations and public observations for this host's isolated Testnet miner."""
import datetime as dt
try:
    import fcntl
except ImportError:  # Windows development checks; runtime operations run under Linux.
    fcntl = None
import json
from pathlib import Path
import platform
import re
import subprocess
import threading
import tempfile
import time
import urllib.request
import rpc_config

ROOT = Path('/opt/flop-testnet')
GENESIS = '0x918abd58fb16306b30ef3886514cfaebffecb4de43e82b6f8ec4795c43cfd800'
MODEL = '0x263622e42364eb7f21c7442027822c67cb37bb424232eff0803a0e9394e7d087'
POLICY = '0x863c99fbfccf08487842655a10f1994e3c5f1f6f70f0fc9370285d7f912d8d9f'
LOCK = threading.Lock()
CHAIN = {'checked': 0, 'data': None}
MEMBERSHIP_LOCK = threading.Lock()
MEMBERSHIP_TTL = 60
MEMBERSHIP_RETRY = 15
BACKEND = {'checked': 0, 'data': None}
OPERATION = {'running': False, 'phase': 'Ready', 'ok': None}


def utc():
    return dt.datetime.now(dt.timezone.utc).isoformat()


def read_json(name, fallback=None):
    try:
        return json.loads((ROOT / name).read_text())
    except (OSError, ValueError):
        return fallback


def persist(name, data):
    with tempfile.NamedTemporaryFile(mode='w',encoding='utf-8',dir=ROOT,prefix=name+'.',suffix='.tmp',delete=False) as handle:
        temporary=Path(handle.name)
        json.dump(data,handle,ensure_ascii=False)
    try:
        temporary.chmod(0o600)
        temporary.replace(ROOT / name)
    finally:
        temporary.unlink(missing_ok=True)


def env():
    values = {}
    for line in (ROOT / 'miner.env').read_text().splitlines():
        if re.match(r'^[A-Z][A-Z0-9_]*=', line):
            key, value = line.split('=', 1)
            values[key] = value.strip().strip("'")
    return values


def command(args, timeout=30, input_text=None):
    return subprocess.run(args, capture_output=True, text=True, input=input_text,
                          timeout=timeout, cwd=ROOT)


def compose(*args):
    import model_offload
    return ['docker', 'compose', '--env-file', str(ROOT / 'miner.env'),
            '-f', str(ROOT / 'docker-compose.miner.yml'),
            '-f', str(ROOT / 'docker-compose.backend.yml'),
            *(['-f', str(ROOT / 'docker-compose.activity.yml')] if (ROOT / 'docker-compose.activity.yml').exists() else []),
            *(['-f', str(ROOT / 'docker-compose.fee-guard.yml')] if (ROOT / 'docker-compose.fee-guard.yml').exists() else []),
            *model_offload.compose_files(env() if (ROOT / 'miner.env').is_file() else {}), *args]


def configuration():
    values = env()
    pins = read_json('reviewed-pins.json', {})
    if (values.get('FLOP_NETWORK') != 'testnet'
            or values.get('FLOP_RPC', '').rstrip('/') != rpc_config.WORKER_WS_RPC
            or values.get('COMPOSE_PROJECT_NAME') != 'flop-testnet-01'
            or values.get('SESSION_BIND_IP') != '127.0.0.1'
            or values.get('DA_URL')):
        raise RuntimeError('Testnet configuration does not match the reviewed installation.')
    from model_switch import approved_profile
    approved_profile(values)
    for field, component in [('FLOP_CLI', 'cli'), ('FLOP_WORKER_IMAGE', 'miner-worker'),
                             ('FLOP_BACKEND_IMAGE', 'miner-vllm-toploc')]:
        image = values.get(field, '')
        if not re.fullmatch(r'ghcr.io/flop-labs/flop-core/[a-z-]+:v[\d.]+@sha256:[a-f0-9]{64}', image) or image != pins.get(component):
            raise RuntimeError('Image pin unconfirmed.')
    for name in ['signer', 'session-keys/enclave.seed', 'audit-keys/evidence.key']:
        key = ROOT / name
        if not key.is_file() or key.stat().st_mode & 0o077 or key.stat().st_uid != 0:
            raise RuntimeError('Private miner file is missing or has inappropriate permissions.')
    return values



def free_balance(chain):
    """Decode exact unsigned chain amounts, including Polkadot JSON u128 hex."""
    value = ((chain or {}).get('balance') or {}).get('data', {}).get('free', 0)
    if type(value) is int and value >= 0:
        return value
    if isinstance(value, str) and re.fullmatch(r'(?:0[xX][0-9a-fA-F]+|[0-9]+)', value):
        return int(value, 16 if value.lower().startswith('0x') else 10)
    raise ValueError('Invalid unsigned chain balance')


def chain_read(force=False):
    global CHAIN
    if not force and time.monotonic() - CHAIN['checked'] < 60:
        return CHAIN['data']
    try:
        values = configuration()
        address = read_json('public-account.json', {})['address']
        result = command(['docker', 'run', '--rm', '--network', 'host',
                          '--label', 'flop.control=testnet-reader', '--label', 'flop.genesis='+GENESIS,
                          '-e', 'FLOP_READ_RPC='+rpc_config.DOCKER_HTTP_RPC,
                          '-v', str(ROOT / 'rpc-readiness.mjs') + ':/app/rpc-readiness.mjs:ro',
                          '-v', str(ROOT / 'chain-read.mjs') + ':/app/chain-read.mjs:ro',
                          '--entrypoint', 'node', values['FLOP_CLI'], '/app/chain-read.mjs', address, values['MODEL_HASH']], 50)
        data = json.loads(result.stdout) if result.returncode == 0 else None
        if not isinstance(data, dict) or data.get('genesis') != GENESIS or data.get('address') != address:
            data = None
        if data:
            data['checked_at'] = utc()
            persist('chain-status.json', data)
    except (OSError, ValueError, KeyError, RuntimeError, subprocess.TimeoutExpired):
        data = None
    CHAIN = {'checked': time.monotonic(), 'data': data}
    return data


def membership_matches(data, address, model):
    return (isinstance(data, dict) and data.get('genesis') == GENESIS
            and data.get('address') == address and data.get('modelHash') == model
            and data.get('channel_scan_complete') is False
            and all(data.get(key) is None for key in ('channels','obligations','activeReservations','forwardChannels')))


def membership_read(force=False):
    """Share finalized observations across services. Control actions query the RPC directly."""
    try:
        with MEMBERSHIP_LOCK, (ROOT / 'membership-read.lock').open('a') as lock:
            if fcntl is not None:
                fcntl.flock(lock, fcntl.LOCK_EX)
            values = configuration()
            address = read_json('public-account.json', {})['address']
            model = values['MODEL_HASH']
            identity = [GENESIS, address, model]
            if not force:
                cache = read_json('membership-read-cache.json', {})
                if isinstance(cache, dict) and cache.get('identity') == identity:
                    now = time.time()
                    checked = cache.get('checked')
                    age = now-checked if type(checked) in (int,float) else -1
                    data = cache.get('data')
                    if data is None and 0 <= age < MEMBERSHIP_RETRY:
                        return None
                    if 0 <= age < MEMBERSHIP_TTL and membership_matches(data, address, model):
                        chain_time = data.get('chain_time')
                        if type(chain_time) is int and -15 <= now-chain_time/1000 <= 90:
                            return data
            try:
                result = command(['docker', 'run', '--rm', '--network', 'host',
                                  '--label', 'flop.control=testnet-reader', '--label', 'flop.genesis='+GENESIS,
                                  '-e', 'FLOP_READ_RPC='+rpc_config.DOCKER_HTTP_RPC,
                                  '-v', str(ROOT / 'rpc-readiness.mjs') + ':/app/rpc-readiness.mjs:ro',
                                  '-v', str(ROOT / 'membership-read.mjs') + ':/app/membership-read.mjs:ro',
                                  '--entrypoint', 'node', values['FLOP_CLI'], '/app/membership-read.mjs', address, model], 20)
                data = json.loads(result.stdout) if result.returncode == 0 else None
            except (OSError, ValueError, subprocess.TimeoutExpired):
                data = None
            if not membership_matches(data, address, model):
                data = None
            if data is not None:
                data['checked_at'] = utc()
                persist('membership-status.json', data)
            persist('membership-read-cache.json', {'identity':identity,'checked':time.time(),'data':data})
            return data
    except (OSError, ValueError, KeyError, RuntimeError):
        return None


def control_chain_read(membership=False):
    """Retry transient RPC sync/read failures; every attempt keeps all guards."""
    for attempt in range(3):
        value = membership_read(force=True) if membership else chain_read(force=True)
        if value is not None:
            return value
        if attempt < 2:
            time.sleep(2)
    return None


def backend_read():
    import model_offload
    global BACKEND
    try:values=configuration()
    except (OSError,RuntimeError):return {'available':False}
    identity=(values['MODEL_HASH'],values['DECODE_POLICY_HASH'],values['MAX_MODEL_LEN'],
              values.get('CPU_OFFLOAD_GB',''),values.get('CPU_OFFLOAD_SERVICE_SHA256',''))
    if time.monotonic() - BACKEND['checked'] < 30 and BACKEND.get('identity')==identity:
        return BACKEND['data']
    script = "import os,json,urllib.request; r=urllib.request.Request('http://127.0.0.1:8000/health',headers={'Authorization':'Bearer '+os.environ['INFERENCE_API_KEY']});print(json.dumps(json.load(urllib.request.urlopen(r,timeout=3))))"
    try:
        result = command(['docker', 'exec', 'flop-testnet-01-backend-1', 'python3', '-c', script], 7)
        raw = json.loads(result.stdout) if result.returncode == 0 else {}
        # Backend health is public evidence; only the fields used by this console leave the host.
        data = {k: raw.get(k) for k in ['status', 'model', 'model_hash', 'model_identity',
                'decode_policy_hash', 'max_model_len', 'version', 'serving_profile',
                'cpu_offload_gb','offload_service_sha256','weight_offloading_disable_uva'] if k in raw}
        data['available'] = bool(raw.get('ok') is True and raw.get('model_hash', '').removeprefix('0x') == values['MODEL_HASH'].removeprefix('0x')
                                 and raw.get('decode_policy_hash','').removeprefix('0x')==values['DECODE_POLICY_HASH'].removeprefix('0x')
                                 and raw.get('model_identity')=='measured'
                                 and raw.get('precision')==(values.get('TOPLOC_PRECISION') or 'bf16')
                                 and (raw.get('serving_profile') or {}).get('max_model_len')==int(values['MAX_MODEL_LEN'])
                                 and model_offload.health_matches(raw,values))
    except (OSError, ValueError, RuntimeError, subprocess.TimeoutExpired):
        data = {'available': False}
    BACKEND = {'checked': time.monotonic(), 'identity':identity, 'data': data}
    return data


def wait_backend(timeout=180):
    global BACKEND
    deadline=time.monotonic()+timeout
    while time.monotonic()<deadline:
        BACKEND={'checked':0,'data':None}
        if backend_read().get('available'):return True
        time.sleep(2)
    return False


def safe_logs(values, lines=60):
    try:
        result = command(compose('logs', '--no-color', '--tail', str(lines), 'worker', 'backend'), 8)
        output = result.stdout[-20000:]
        for key in ['INFERENCE_API_KEY', 'SESSION_AUTH_TOKEN']:
            if values.get(key):
                output = output.replace(values[key], '[privat]')
        return output
    except (OSError, subprocess.TimeoutExpired):
        return ''


def observe(curl_json):
    installed = (ROOT / 'miner.env').is_file()
    if not installed:
        return {'installed': False, 'operation': dict(OPERATION)}
    try:
        values = configuration()
    except (OSError, RuntimeError) as error:
        return {'installed': True, 'error': str(error), 'operation': dict(OPERATION)}
    account = read_json('public-account.json', {})
    containers = []
    try:
        result = command(compose('ps', '--all', '--format', 'json'), 8)
        for line in result.stdout.splitlines():
            item = json.loads(line)
            containers.extend(item if isinstance(item, list) else [item])
    except (ValueError, OSError, subprocess.TimeoutExpired):
        pass
    running = any(c.get('Service') == 'worker' and c.get('State') == 'running' for c in containers)
    backend_running = any(c.get('Service') == 'backend' and c.get('State') == 'running' for c in containers)
    chain = membership_read()
    response = curl_json('http://127.0.0.1:8645/session/info', token=values['SESSION_AUTH_TOKEN'], timeout=4) if running else {}
    info = response.get('data', {}) if response.get('ok') else {}
    identity = info.get('modelIdentity') or {}
    calibration = info.get('calibration') or {}
    calibration_reason = str(calibration.get('reason') or '')
    calibration_recovering = calibration_reason.startswith((
        'calibration renewal required after downtime', 'calibration recovery requested at finalized block',
        'waiting for finalized calibration recovery request'))
    identity_ok = (info.get('minerAddress') == account.get('address')
                   and info.get('modelHash') == values['MODEL_HASH'] and identity.get('measuredRoot') == values['MODEL_HASH']
                   and identity.get('decodePolicyHash') == values['DECODE_POLICY_HASH'])
    signer_fenced = None
    fee_policy = {}
    if running and identity_ok:
        fence_response = curl_json('http://127.0.0.1:8645/internal/signer-fence',
                                   token=values['SESSION_AUTH_TOKEN'], timeout=4)
        fence = fence_response.get('data') or {}
        if fence_response.get('ok') and type(fence.get('fenced')) is bool:
            signer_fenced = fence['fenced']
        if 'signer is fenced' in calibration_reason:
            signer_fenced = True
        try:
            result = command(['docker', 'exec', 'flop-testnet-01-worker-1', 'node', '-e',
                "process.stdout.write(require('fs').readFileSync('/data/audit-evidence/fee-policy-status.json','utf8'))"], 4)
            policy = json.loads(result.stdout) if result.returncode == 0 else {}
            if (policy.get('schema') == 'flop.fee-policy.v1' and policy.get('genesis') == GENESIS
                    and policy.get('address') == account.get('address') and policy.get('model') == values['MODEL_HASH']):
                fee_policy = policy
                fee_policy['fresh'] = 0 <= time.time()*1000-policy.get('checked_at_ms', 0) <= 90000
        except (OSError, ValueError, TypeError, subprocess.TimeoutExpired):
            pass
    registered = bool(chain['miner']) if chain else None
    session_ready = bool(identity_ok and info.get('is_ready') is True and registered and signer_fenced is False)
    model = ((chain or {}).get('models') or {}).get('models') or {}
    preflight = read_json('backend-preflight.json', {})
    last_sponsor = read_json('sponsor-result.json', {})
    chain_public = None
    if chain:
        chain_public = {k: chain.get(k) for k in ['block', 'checked_at', 'miner', 'cap', 'balance', 'channels', 'obligations']}
        # Display the last complete own-channel history, explicitly dated. Never use it as a stop/switch guard.
        history = read_json('chain-status.json', {})
        if history.get('genesis') == GENESIS and history.get('address') == account.get('address') and isinstance(history.get('channels'), list):
            chain_public.update(channels=history['channels'],channels_checked_at=history.get('checked_at'))
        else:
            chain_public['channels'] = []
        chain_public['channel_scan_complete'] = False
    return {'installed': True, 'address': account.get('address'), 'registered': registered,
            'calibrated': bool(identity_ok and calibration.get('ready') is True and registered) if info and registered is not None else None,
            'calibration_recovering': bool(identity_ok and calibration_recovering),
            'session_ready': session_ready, 'identity_verified': bool(identity_ok), 'worker_running': running,
            'signer_fenced': signer_fenced,
            'session_blocker': 'signer_fenced' if signer_fenced is True else 'fee_policy' if fee_policy and fee_policy.get('accepting') is not True else None,
            'fee_policy': fee_policy,
            'stop_check': read_json('stop-check.json',{}),
            'signer_recovery': read_json('signer-recovery.json', {}),
            'backend_running': backend_running,
            'backend': backend_read(), 'preflight': preflight, 'model_name': values['MODEL_NAME'],
            'worker_software': {'configured_version': values['FLOP_WORKER_IMAGE'].split(':v', 1)[1].split('@', 1)[0],
                                'starts_after_funding': not running and registered is False},
            'model_verified': model.get('status') == 'Verified' if chain else None,
            'model_hash': values['MODEL_HASH'], 'model_policy': values['DECODE_POLICY_HASH'], 'context': int(values['MAX_MODEL_LEN']),
            'endpoint': 'https://' + values['SESSION_PUBLIC_HOST'], 'chain': chain_public,
            'operation': read_json('gui-operation.json', dict(OPERATION)), 'sponsor': last_sponsor,
            'admission': read_json('admission-watch.json', {}),
            'logs': safe_logs(values),
            'controls': {'start': True, 'stop': running or backend_running, 'sponsor': bool(preflight.get('passed') and registered is False)}}


def phase(text, **values):
    OPERATION.update(phase=text, updated_at=utc(), **values)
    persist('gui-operation.json', OPERATION)


def release_idle_memory():
    """Release clean WSL caches after a confirmed stop; leave native hosts alone."""
    if 'microsoft' not in platform.release().lower():
        return None
    try:
        if command(['sync'], 15).returncode:
            return False
        return command(['sysctl', '-w', 'vm.drop_caches=3'], 5).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def stop_containers():
    # Compose can stop dependencies sequentially: allow 45 seconds per service,
    # plus Docker overhead, rather than timing out midway through the backend.
    timed_out = False
    try:
        result = command(compose('stop', '--timeout', '45', 'worker', 'backend', 'gpu-inventory'), 165)
        failed = result.returncode != 0
    except subprocess.TimeoutExpired:
        timed_out = True
        failed = True
    try:
        result = command(compose('ps', '--all', '--format', 'json'), 15)
        if result.returncode:
            raise ValueError('Container inventory unavailable')
        containers = []
        for line in result.stdout.splitlines():
            item = json.loads(line)
            containers.extend(item if isinstance(item, list) else [item])
        if any(c.get('State') not in ('exited', 'dead') for c in containers):
            raise ValueError('Containers still active')
    except (OSError, ValueError, subprocess.TimeoutExpired):
        detail = 'Container shutdown timed out.' if timed_out else 'Container shutdown unconfirmed.'
        raise RuntimeError(detail + ' Docker/WSL remain active until shutdown is confirmed.') from None
    # A CLI timeout/error may arrive after Docker completed the operation. Only
    # the independent inventory permits the Windows shutdown to continue.
    return failed


def execute(action):
    global CHAIN, BACKEND
    file_lock = None
    try:
        file_lock = (ROOT / 'operation.lock').open('a')
        fcntl.flock(file_lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if action=='model-auto-off':
            import model_strategy
            model_strategy.set_enabled(False)
            phase('Automatic model selection disabled.',ok=True)
            return
        if action!='stop':
            import model_recovery
            enabled=read_json('admission-control.json',{}).get('enabled') is True
            if action=='model-recover' and not enabled:
                raise RuntimeError('Miner is paused; automatic recovery will not start a backend.')
            if enabled or action=='start':model_recovery.recover_pending()
        values = configuration()
        if action == 'start':
            import stop_guard
            if not read_json('backend-preflight.json', {}).get('passed'):
                raise RuntimeError('GPU and TOPLOC checks must pass first.')
            stop_guard.clear()
            persist('admission-control.json', {'enabled': True, 'address': read_json('public-account.json', {}).get('address'), 'updated_at': utc()})
            # Apply an already-qualified queued choice during an operator-created
            # quiet restart window; never stop a running Mode-A worker for it.
            import model_strategy,model_market
            decision=model_strategy.assess(model_market.public_snapshot(),previous=read_json('model-strategy-state.json',{}))
            if decision['state']=='eligible':
                import model_switch
                try:model_switch.perform()
                except RuntimeError:pass  # Existing verified model remains usable; strategy explains the blocker.
            phase('Starting testnet services')
            chain = control_chain_read(membership=True)
            funded = bool(chain and chain.get('miner') and free_balance(chain) > 0)
            result = command(compose('up', '-d', 'backend','gpu-inventory'), 90)
            if result.returncode:
                raise RuntimeError('Container startup failed. Check Docker and operating log.')
            phase('Checking measured backend identity and full profile before starting worker')
            if not wait_backend():raise RuntimeError('Matching backend not ready. Worker was not started.')
            if funded:
                result=command(compose('up','-d','worker'),90)
                if result.returncode:raise RuntimeError('Worker startup unconfirmed. Check operating log.')
            phase('Services started; checking registration and calibration live.' if funded else
                  'Backend ready; current chain confirmation is pending. Automatic worker startup will be checked again.' if chain is None else
                  'Backend ready. Worker startup awaits registration and fee funding.', ok=True)
        elif action == 'stop':
            import stop_guard
            persist('admission-control.json', {'enabled': False, 'updated_at': utc()})
            phase('Checking open testnet commitments')
            stop_guard.prepare(values,phase)
            stop_containers()
            phase('Miner stopped; releasing unused WSL file cache')
            released = release_idle_memory()
            persist('memory-release.json', {'checked_at': utc(), 'released': released})
            detail = (' WSL-Dateicache freigegeben.' if released else
                      ' WSL memory release unconfirmed.' if released is False else '')
            phase('Miner stopped.' + detail + ' Unanswered calibration jobs can affect admission.', ok=True)
        elif action in ('model-auto-on','model-auto-off'):
            import model_strategy
            model_strategy.set_enabled(action=='model-auto-on')
            phase('Model automation enabled; checking safe conditions.' if action=='model-auto-on'
                  else 'Automatic model selection disabled.',ok=True)
        elif action == 'model-switch-best':
            import model_switch
            model_switch.perform()
        elif action=='model-recover':
            phase('Last working model restored and verified.',ok=True)
        elif action == 'sponsor':
            if not read_json('backend-preflight.json', {}).get('passed'):
                raise RuntimeError('Sponsorship requires successful GPU and TOPLOC checks.')
            previous = read_json('sponsor-result.json', {})
            if previous.get('retry_at', 0) > time.time():
                raise RuntimeError('The last sponsor response cooldown is still active.')
            if not backend_read().get('available'):
                raise RuntimeError('The verified backend is not ready. No sponsorship request sent.')
            chain = chain_read(force=True)
            if not chain or chain.get('miner'):
                raise RuntimeError('Registration status unknown or miner already registered. No new request sent.')
            request = urllib.request.Request('https://faucet.flop.network/limits', headers={'User-Agent': 'FLOP-Control/2.0'})
            with urllib.request.urlopen(request, timeout=10) as response:
                limits = json.load(response)
            import onboarding
            sponsor = onboarding.summarize_limits(limits)
            # Capacity is a cached advisory snapshot. The official endpoint arbitrates
            # a slot; a previous HTTP refusal's retry deadline still takes precedence.
            if sponsor.get('state') not in ('open', 'automatic_full'):
                raise RuntimeError('Sponsor currently closed: ' + sponsor.get('state', 'unknown'))
            phase('One sponsorship request using the existing testnet address')
            import os
            process_env = {**os.environ, 'FLOP_NETWORK': 'testnet', 'FLOP_RPC': values['FLOP_RPC'], 'FLOP_CLI': values['FLOP_CLI']}
            try:
                result = subprocess.run(['bash', str(ROOT / 'sponsor.sh'), str(ROOT / 'signer')],
                                        capture_output=True, text=True, timeout=90, cwd=ROOT, env=process_env)
            except subprocess.TimeoutExpired:
                persist('sponsor-result.json', {'checked_at': utc(), 'state': 'outcome_unknown', 'retry_at': time.time() + 600})
                raise RuntimeError('Sponsorship outcome unknown. Retain the same address; check status before retrying.')
            output = result.stdout[-14000:]
            # The official script prints address + HTTP status + a multiline JSON response.
            match = re.search(r'\b([1-5]\d\d)\s+(\{[\s\S]*?\})\s*(?:\n|$)', output)
            data = {}
            if match:
                try:
                    data = json.loads(match.group(2))
                except ValueError:
                    pass
            wait = data.get('retryAfterSeconds', 600)
            wait = wait if isinstance(wait, (int, float)) and wait >= 0 else 600
            public = {k: data.get(k) for k in ['reason', 'action', 'error', 'retryAfterSeconds', 'success'] if k in data}
            public.update(checked_at=utc(), http_status=int(match.group(1)) if match else None,
                          state='submitted' if result.returncode == 0 else 'refused_or_unknown',
                          attempts=int(previous.get('attempts', 0))+1,
                          retry_at=time.time() + max(600, wait))
            persist('sponsor-result.json', public)
            if result.returncode == 0:
                registered = chain_read(force=True)
                if registered and registered.get('miner') and free_balance(registered) > 0:
                    started = command(compose('up', '-d', 'worker'), 90)
                    if started.returncode:
                        raise RuntimeError('Registered, but worker startup unconfirmed. Check operating log.')
            phase('Sponsorship request processed; checking finalized registration.' if result.returncode == 0
                  else 'Sponsor has not committed yet: ' + str(data.get('reason', 'outcome unknown')), ok=result.returncode == 0)
        CHAIN = {'checked': 0, 'data': None}
        BACKEND = {'checked': 0, 'data': None}
    except BlockingIOError:
        phase('Another miner action is already running.', ok=False)
    except (RuntimeError, OSError, ValueError, subprocess.TimeoutExpired) as error:
        phase(str(error) if isinstance(error, RuntimeError) else 'Action not confirmed. Check operating status.', ok=False)
    finally:
        phase(OPERATION.get('phase', 'Ready'), running=False)
        if file_lock:
            file_lock.close()
        LOCK.release()


def submit(action):
    if action not in ('start', 'stop', 'sponsor','model-auto-on','model-auto-off','model-switch-best','model-recover'):
        return {'ok': False, 'error': 'Unbekannte Testnet-Aktion'}, 400
    if not (ROOT / 'miner.env').is_file():
        return {'ok': False, 'error': 'Testnet miner not configured yet'}, 409
    if not LOCK.acquire(blocking=False):
        return {'ok': False, 'error': 'A miner action is already running'}, 409
    phase('Aktion angenommen', action=action, running=True, ok=None)
    threading.Thread(target=execute, args=(action,), daemon=True).start()
    return {'ok': True, 'operation': dict(OPERATION)}, 202
