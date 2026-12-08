"""Public Testnet observations. Never loads a wallet or submits transactions."""
import concurrent.futures
import datetime as dt
from html.parser import HTMLParser
import json
import math
from pathlib import Path
import re
import threading
import time
import urllib.request
import rpc_config

GENESIS = '0x918abd58fb16306b30ef3886514cfaebffecb4de43e82b6f8ec4795c43cfd800'
RPC = rpc_config.HTTP_RPC
EXPLORER_STATS = 'https://testnet.flopscan.io/api/stats'
# Substrate Timestamp.Now: two Twox128 storage prefixes; SCALE u64 milliseconds.
TIMESTAMP_NOW = '0xf0c365c3cf59d671eb72da0e7a4113c49f1f0515f462cdcf84e0f1d6045dfcbb'
EXPLORER_CACHE = {'reference': None}
EXPLORER_LOCK = threading.Lock()
WATCHDOG_STATUS = Path('/var/lib/flop-rpc-watchdog/public-status.json')
PROFILE = {
    'network': 'testnet', 'genesis': GENESIS,
    'rpc': RPC, 'rpc_label': 'Eigener privater Testnet-RPC',
    'explorer': 'https://testnet.flopscan.io/',
    'operators': 'https://docs.flop.network/operators?network=testnet',
    'miner_guide': 'https://docs.flop.network/docs/run-miner#mine-on-testnet',
    'announcement': 'https://flop.finance/testnet/',
    'releases': 'https://github.com/flop-labs/network/releases',
    'reviewed_at': '2026-11-30',
    'phase': 'Voucher-Kampagne ab Block 448.897',
    'miner_release_verified': True,
    'blocker': 'This console targets the reviewed Qwen3-1.7B testnet profile. Verify the installed package locally. Sponsorship, registration and calibration are checked separately for each host.',
}
DOCS = {'checked': 0}


class PageText(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = []

    def handle_data(self, data):
        self.parts.append(data)


def operator_status():
    global DOCS
    if time.monotonic() - DOCS['checked'] < 300 and DOCS['checked']:
        return dict(DOCS)
    status = {'checked': time.monotonic(),
              'checked_at': dt.datetime.now(dt.timezone.utc).isoformat(), 'state': 'unknown'}
    try:
        request = urllib.request.Request(PROFILE['miner_guide'], headers={'User-Agent': 'FLOP-Control/2.1'})
        with urllib.request.urlopen(request, timeout=8) as response:
            raw = response.read(1_000_001)
        if len(raw) > 1_000_000:
            raise ValueError('Operator page too large')
        parser = PageText()
        parser.feed(raw.decode('utf-8'))
        text = ' '.join(' '.join(parser.parts).split())
        start = text.find('### Mine on Testnet')
        if start < 0:
            start = text.find('Mine on Testnet', text.find('Sponsor refusal codes'))
        section = text[start:] if start >= 0 else ''
        status['onboarding_documented'] = bool(section and 'GHOST_MAILBOX_URL' in section)
        status['pack_published'] = (True if 'miner-pack-testnet-20261126' in section and '2d9a2046286fe84ad75f33cb1a9586c8c1977efec7c50e3a9a31aa7167e41b8b' in section else False if 'No Testnet pack is published yet' in section else None)
        status['sponsorship_reviewed'] = 'Testnet sponsorship is reviewed' in section
        status['state'] = ('pack_unpublished' if status['pack_published'] is False
                           else 'published' if status['pack_published'] is True else 'review_required')
    except (OSError, ValueError):
        pass
    DOCS = status
    return dict(status)


def explorer_status(curl_json):
    """Independent display-only reference; never authorizes miner actions."""
    # A short upstream 503 must not erase a still-fresh independent observation.
    # Retry once without reusing an intermediary's response for the same URL.
    for url in (EXPLORER_STATS, EXPLORER_STATS + '?_flop_control=' + str(time.time_ns())):
        response = curl_json(url)
        data = response.get('data')
        if not response.get('ok') or not isinstance(data, dict):
            continue
        finality = data.get('finality')
        if not isinstance(finality, dict):
            continue
        block, observed = finality.get('finalizedBlock'), data.get('liveUpdatedAt')
        if (type(block) is not int or block < 0 or type(observed) not in (int, float)
                or not math.isfinite(observed) or not -15 <= time.time() - observed / 1000 <= 60):
            continue
        reference = {'finalized_block': block, 'observed_at': observed / 1000,
                     'source': EXPLORER_STATS, 'cached': False}
        with EXPLORER_LOCK:
            EXPLORER_CACHE['reference'] = reference
        return dict(reference)
    with EXPLORER_LOCK:
        reference = EXPLORER_CACHE['reference']
        if reference and -15 <= time.time() - reference['observed_at'] <= 60:
            return {**reference, 'cached': True}
    return None


def header_number(header):
    number = header.get('number') if isinstance(header, dict) else None
    return int(number, 16) if isinstance(number, str) and re.fullmatch(r'0x[0-9a-fA-F]+', number) else None


def shared_finality_reference(finalized, block, chain_time):
    """Optional display evidence from the server watchdog, never miner readiness."""
    try:
        if WATCHDOG_STATUS.stat().st_size > 65536:
            return None
        status = json.loads(WATCHDOG_STATUS.read_text(encoding='utf-8'))
        reference = status.get('reference')
        if (status.get('schema') != 'flop-rpc-watchdog/v1' or status.get('genesis') != GENESIS
                or status.get('assessment') != 'shared_finality_delay'
                or not isinstance(reference, dict)):
            return None
        for observed in (status.get('checked_at'), reference.get('observed_at')):
            if type(observed) not in (float, int) or not math.isfinite(observed) or not 0 <= time.time() - observed <= 60:
                return None
        if (reference.get('hash') != finalized or type(reference.get('block')) is not int
                or reference['block'] != block or reference.get('chain_time') != chain_time):
            return None
        return {**reference, 'source': 'https://testnet.flop.network'}
    except (OSError, ValueError, TypeError, AttributeError):
        return None


def collect(curl_json):
    methods = {'genesis': ('chain_getBlockHash', [0]),
               'finalized': ('chain_getFinalizedHead', []),
               'health': ('system_health', []),
               'sync': ('system_syncState', []),
               'chain': ('system_chain', [])}

    def rpc(method, params):
        response = curl_json(RPC, {'jsonrpc': '2.0', 'id': 1, 'method': method, 'params': params})
        data = response.get('data') or {}
        if not response.get('ok') or not isinstance(data, dict) or data.get('error') or 'result' not in data:
            return None
        return data['result']

    with concurrent.futures.ThreadPoolExecutor(max_workers=7) as pool:
        jobs = {name: pool.submit(rpc, *args) for name, args in methods.items()}
        docs_job = pool.submit(operator_status)
        explorer_job = pool.submit(explorer_status, lambda url: curl_json(url, timeout=4))
        observations = {name: job.result() for name, job in jobs.items()}
        docs = docs_job.result()
        explorer = explorer_job.result()
    genesis_ok = observations['genesis'] == GENESIS
    finalized = observations['finalized']
    valid_hash = isinstance(finalized, str) and re.fullmatch(r'0x[0-9a-fA-F]{64}', finalized)
    header = runtime = best = stamp = None
    if genesis_ok and valid_hash:
        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
            header_job = pool.submit(rpc, 'chain_getHeader', [finalized])
            runtime_job = pool.submit(rpc, 'state_getRuntimeVersion', [finalized])
            best_job = pool.submit(rpc, 'chain_getHeader', [])
            stamp_job = pool.submit(rpc, 'state_getStorage', [TIMESTAMP_NOW, finalized])
            header, runtime = header_job.result(), runtime_job.result()
            best, stamp = best_job.result(), stamp_job.result()
    block, best_block = header_number(header), header_number(best)
    chain_time = (int.from_bytes(bytes.fromhex(stamp[2:]), 'little') / 1000
                  if isinstance(stamp, str) and re.fullmatch(r'0x[0-9a-fA-F]{16}', stamp) else None)
    head_age = time.time() - chain_time if chain_time is not None else None
    local_lag = best_block - block if best_block is not None and block is not None else None
    sync = observations['sync']
    current = sync.get('currentBlock') if isinstance(sync, dict) else None
    target = sync.get('highestBlock') if isinstance(sync, dict) else None
    sync_lag = (max(0, target - current) if type(current) is int and type(target) is int
                and current >= 0 and target >= 0 else None)
    lag = max(0, explorer['finalized_block'] - block) if explorer and block is not None else None
    health = observations['health']
    syncing = health.get('isSyncing') if isinstance(health, dict) else None
    peers = health.get('peers') if isinstance(health, dict) else None
    rpc_state = ('unavailable' if not genesis_ok or block is None else
                 'behind' if any(value is not None and value > 30 for value in (lag, local_lag, sync_lag)) else
                 'stale' if head_age is not None and not -15 <= head_age <= 90 else
                 'no_peers' if type(peers) is int and peers == 0 else
                 'syncing' if syncing is True else
                 'healthy' if syncing is False and type(peers) is int and peers > 0
                    and head_age is not None and local_lag is not None and local_lag >= 0 else 'unconfirmed')
    return {**PROFILE, 'checked_at': dt.datetime.now(dt.timezone.utc).isoformat(),
            'genesis_ok': genesis_ok, 'observed_genesis': observations['genesis'],
            'chain': observations['chain'], 'health': observations['health'],
            'block': block, 'finalized_hash': finalized if genesis_ok and valid_hash else None,
            'runtime': runtime if isinstance(runtime, dict) else None,
            'rpc_ok': genesis_ok and block is not None,
            'rpc_state': rpc_state, 'explorer_reference': explorer, 'finalized_lag': lag,
            'shared_finality_reference': shared_finality_reference(finalized, block, chain_time),
            'best_block': best_block, 'local_finalized_lag': local_lag,
            'chain_time': chain_time, 'head_age_seconds': head_age,
            'sync_target': target if type(target) is int and target >= 0 else None, 'sync_lag': sync_lag,
            'operator_status': docs,
            'registered': None, 'calibrated': None, 'scored_work': None}
