"""Bounded, authenticated Testnet log snapshots. Never accepts command arguments."""
import re
import subprocess
import threading
import time
import miner_runtime

SOURCES = {'worker': 'flop-testnet-01-worker-1', 'backend': 'flop-testnet-01-backend-1',
           'admission': None,'discovery': None}
LOCK = threading.Lock()
CACHE = {}


def redact(output, values):
    # Scrub before truncation so a clipped credential cannot leak its remaining suffix.
    secrets = [value for key, value in values.items() if value and
               any(part in key for part in ('TOKEN', 'PASSWORD', 'API_KEY', 'SECRET'))]
    for value in sorted(secrets, key=len, reverse=True):
        output = output.replace(value, '[private]')
    output = re.sub(r'(?i)(bearer\s+)[^\s"\',;]+', r'\1[private]', output)
    output = re.sub(r'\x1b\[[0-?]*[ -/]*[@-~]', '', output)
    output = re.sub(r'[\x00-\x08\x0b-\x1f\x7f]', '', output)
    return output[-32000:]


def run(args):
    return subprocess.run(args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                          text=True, encoding='utf-8', errors='replace', timeout=6)


def snapshot(source='worker'):
    if source not in SOURCES:
        raise ValueError('Unknown testnet log source')
    with LOCK:
        cached = CACHE.get(source)
        if cached and time.monotonic()-cached['at'] < 2:
            return dict(cached['data'])
        data = {'network': 'testnet', 'genesis': miner_runtime.GENESIS, 'source': source,
                'checked_at': miner_runtime.utc(), 'available': False, 'state': 'unknown', 'text': ''}
        try:
            values = miner_runtime.configuration()
            if source in ('admission','discovery'):
                unit='flop-testnet-admission' if source=='admission' else 'flop-model-discovery'
                result = run(['journalctl', '-u', unit, *(['-u','flop-model-qualification'] if source=='discovery' else []),'--no-pager',
                              '--output=short-iso', '--lines=160'])
                status = run(['systemctl', 'is-active', unit])
                data['state'] = status.stdout.strip() if status.returncode == 0 else 'inactive'
            else:
                container = SOURCES[source]
                result = run(['docker', 'logs', '--timestamps', '--tail', '200', container])
                status = run(['docker', 'inspect', '--format', '{{.State.Status}}', container])
                data['state'] = status.stdout.strip() if status.returncode == 0 else 'unknown'
            if result.returncode == 0:
                data.update(available=True, text=redact(result.stdout, values))
            else:
                data['error'] = 'Log source temporarily unavailable.'
        except (OSError, RuntimeError, subprocess.TimeoutExpired):
            data['error'] = 'Current testnet logs temporarily unavailable.'
        data['checked_at'] = miner_runtime.utc()
        CACHE[source] = {'at': time.monotonic(), 'data': data}
        return dict(data)
