#!/usr/bin/env python3
"""Recover a stuck private observer only while verified official finality advances.

No signer, transactions, RPC failover, database edits or container creation.
An official RPC outage or a shared finality pause never triggers a restart.
"""
import concurrent.futures
import json
from pathlib import Path
import re
import subprocess
import time
import urllib.request

GENESIS = '0x918abd58fb16306b30ef3886514cfaebffecb4de43e82b6f8ec4795c43cfd800'
TIMESTAMP_NOW = '0xf0c365c3cf59d671eb72da0e7a4113c49f1f0515f462cdcf84e0f1d6045dfcbb'
PRIVATE_RPC = 'http://127.0.0.1:19944'
OFFICIAL_RPC = 'https://testnet.flop.network'
CONTAINER = 'flop-testnet-rpc-observer-1'
STATE_DIR = Path('/var/lib/flop-rpc-watchdog')
HASH = re.compile(r'0x[0-9a-fA-F]{64}')


def rpc(url, method, params=None):
    request = urllib.request.Request(url, data=json.dumps({
        'jsonrpc': '2.0', 'id': 1, 'method': method, 'params': params or []
    }).encode(), headers={'Content-Type': 'application/json', 'User-Agent': 'FLOP-Control/2.0'})
    with urllib.request.urlopen(request, timeout=4) as response:
        raw = response.read(2_000_001)
    if len(raw) > 2_000_000:
        raise ValueError('Oversized RPC response')
    data = json.loads(raw)
    if not isinstance(data, dict) or data.get('error') or 'result' not in data:
        raise ValueError('Invalid RPC response')
    return data['result']


def snapshot(url):
    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
        genesis_job = pool.submit(rpc, url, 'chain_getBlockHash', [0])
        head_job = pool.submit(rpc, url, 'chain_getFinalizedHead')
        health_job = pool.submit(rpc, url, 'system_health')
        genesis, head, health = genesis_job.result(), head_job.result(), health_job.result()
    if genesis != GENESIS or not isinstance(head, str) or not HASH.fullmatch(head):
        raise ValueError('Unverified chain identity')
    header = rpc(url, 'chain_getHeader', [head])
    stamp = rpc(url, 'state_getStorage', [TIMESTAMP_NOW, head])
    number = header.get('number') if isinstance(header, dict) else None
    if (not isinstance(number, str) or not re.fullmatch(r'0x[0-9a-fA-F]+', number)
            or not isinstance(stamp, str) or not re.fullmatch(r'0x[0-9a-fA-F]{16}', stamp)
            or not isinstance(health, dict) or type(health.get('peers')) is not int
            or type(health.get('isSyncing')) is not bool):
        raise ValueError('Invalid finality observation')
    return {'block': int(number, 16), 'hash': head,
            'chain_time': int.from_bytes(bytes.fromhex(stamp[2:]), 'little') / 1000,
            'peers': health['peers'], 'syncing': health['isSyncing'], 'observed_at': time.time()}


def assess(state, local, reference, now, identity, common_hash=None):
    """Pure decision; restarting requires two advancing, canonical reference reads."""
    state = dict(state)
    if (state.get('identity') != identity or state.get('hash') != local['hash']
            or not 0 <= now - state.get('unchanged_since', now) <= 86400):
        state.update(identity=identity, hash=local['hash'], unchanged_since=now)
        state.pop('candidate', None)
    age = now - local['chain_time']
    result = 'healthy' if -15 <= age <= 90 and not local['syncing'] and local['peers'] > 0 else 'observing'
    delayed = age > 90
    reference_fresh = reference and 0 <= now - reference['observed_at'] <= 30
    if delayed:
        result = 'reference_unavailable'
        if reference_fresh:
            if (reference['hash'] == local['hash'] and reference['block'] == local['block']
                    and reference['chain_time'] == local['chain_time']):
                result = 'shared_finality_delay'
            elif reference['block'] > local['block']:
                result = 'local_finality_delay'
            else:
                result = 'reference_not_ahead'
    eligible = bool(delayed and age > 180 and now - state['unchanged_since'] >= 180
                    and reference_fresh and reference['peers'] > 0 and not reference['syncing']
                    and -15 <= now - reference['chain_time'] <= 30
                    and reference['block'] - local['block'] >= 30
                    and common_hash == local['hash'])
    if not eligible:
        state.pop('candidate', None)
        return state, result, False
    attempts = [stamp for stamp in state.get('restart_attempts', []) if 0 <= now - stamp < 21600]
    state['restart_attempts'] = attempts
    if attempts and (now - attempts[-1] < 1800 or len(attempts) >= 3):
        state.pop('candidate', None)
        return state, 'restart_rate_limited', False
    candidate = state.get('candidate')
    if not candidate or not 0 <= now - candidate['at'] <= 120:
        state['candidate'] = {'at': now, 'reference_block': reference['block']}
        return state, 'confirming_local_stall', False
    if now - candidate['at'] < 20 or reference['block'] <= candidate['reference_block']:
        return state, 'confirming_local_stall', False
    return state, 'restart_verified_local_stall', True


def identity():
    value = subprocess.run(['docker', 'inspect', '--format',
                            '{{.Id}}|{{.State.Running}}|{{.State.StartedAt}}', CONTAINER],
                           capture_output=True, text=True, timeout=8, check=True).stdout.strip()
    fields = value.split('|')
    return value if len(fields) == 3 and fields[1] == 'true' else None


def write_json(name, data):
    target = STATE_DIR / name
    staging = target.with_suffix('.tmp')
    staging.write_text(json.dumps(data, sort_keys=True) + '\n', encoding='utf-8')
    staging.chmod(0o644)
    staging.replace(target)


def main():
    try:
        state = json.loads((STATE_DIR / 'state.json').read_text())
        if not isinstance(state, dict):
            state = {}
    except (OSError, ValueError):
        state = {}
    reference = None
    status = {'schema': 'flop-rpc-watchdog/v1', 'genesis': GENESIS, 'checked_at': time.time()}
    try:
        current_identity = identity()
        if current_identity is None:
            state.pop('candidate', None)
            state.pop('identity', None)
            status['assessment'] = 'container_stopped'
        else:
            local = snapshot(PRIVATE_RPC)
            status['local'] = local
            common_hash = None
            # Healthy operation adds no public RPC traffic. Never use its state for miner reads.
            if time.time() - local['chain_time'] > 90:
                try:
                    reference = snapshot(OFFICIAL_RPC)
                    if reference['block'] - local['block'] >= 30:
                        common_hash = rpc(OFFICIAL_RPC, 'chain_getBlockHash', [local['block']])
                except (OSError, ValueError, TimeoutError):
                    reference = None
            now = time.time()
            state, assessment, restart = assess(state, local, reference, now, current_identity, common_hash)
            status.update(assessment=assessment, reference=reference, checked_at=now)
            if restart:
                # Recheck immediately; finality may have recovered during the external comparison.
                if (identity() == current_identity
                        and rpc(PRIVATE_RPC, 'chain_getFinalizedHead') == local['hash']):
                    state.setdefault('restart_attempts', []).append(now)
                    state.pop('candidate', None)
                    write_json('state.json', state)  # Persist cooldown even if restart fails.
                    print(json.dumps({'action': 'restart', 'local_block': local['block'],
                                      'reference_block': reference['block']}), flush=True)
                    subprocess.run(['docker', 'restart', '--time', '90', CONTAINER],
                                   capture_output=True, text=True, timeout=150, check=True)
                    status['assessment'] = 'observer_restarted'
                else:
                    state.pop('candidate', None)
                    status['assessment'] = 'recovered_before_restart'
    except (OSError, ValueError, TimeoutError, subprocess.SubprocessError):
        state.pop('candidate', None)
        state.pop('identity', None)  # A lost observation must restart the stall observation window.
        status['assessment'] = 'observation_failed'
    write_json('state.json', state)
    write_json('public-status.json', status)
    print(json.dumps({'assessment': status['assessment'],
                      'local_block': (status.get('local') or {}).get('block'),
                      'reference_block': (status.get('reference') or {}).get('block')}), flush=True)


if __name__ == '__main__':
    main()
