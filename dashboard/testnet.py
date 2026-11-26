"""Public Testnet observations. Never loads a wallet or submits transactions."""
import concurrent.futures
import datetime as dt
from html.parser import HTMLParser
import re
import time
import urllib.request

GENESIS = '0x918abd58fb16306b30ef3886514cfaebffecb4de43e82b6f8ec4795c43cfd800'
RPC = 'https://testnet.flop.network/'
PROFILE = {
    'network': 'testnet', 'genesis': GENESIS,
    'rpc': 'wss://testnet.flop.network/',
    'explorer': 'https://testnet.flopscan.io/',
    'operators': 'https://docs.flop.network/operators?network=testnet',
    'miner_guide': 'https://docs.flop.network/docs/run-miner#mine-on-testnet',
    'announcement': 'https://flop.finance/testnet/',
    'releases': 'https://github.com/flop-labs/network/releases',
    'reviewed_at': '2026-11-26',
    'phase': 'Unscored launch',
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


def collect(curl_json):
    methods = {'genesis': ('chain_getBlockHash', [0]),
               'finalized': ('chain_getFinalizedHead', []),
               'health': ('system_health', []),
               'chain': ('system_chain', [])}

    def rpc(method, params):
        response = curl_json(RPC, {'jsonrpc': '2.0', 'id': 1, 'method': method, 'params': params})
        data = response.get('data') or {}
        if not response.get('ok') or data.get('error') or 'result' not in data:
            return None
        return data['result']

    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        jobs = {name: pool.submit(rpc, *args) for name, args in methods.items()}
        docs_job = pool.submit(operator_status)
        observations = {name: job.result() for name, job in jobs.items()}
        docs = docs_job.result()
    genesis_ok = observations['genesis'] == GENESIS
    finalized = observations['finalized']
    valid_hash = isinstance(finalized, str) and re.fullmatch(r'0x[0-9a-fA-F]{64}', finalized)
    header = runtime = None
    if genesis_ok and valid_hash:
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            header_job = pool.submit(rpc, 'chain_getHeader', [finalized])
            runtime_job = pool.submit(rpc, 'state_getRuntimeVersion', [finalized])
            header, runtime = header_job.result(), runtime_job.result()
    number = header.get('number') if isinstance(header, dict) else None
    block = int(number, 16) if isinstance(number, str) and re.fullmatch(r'0x[0-9a-fA-F]+', number) else None
    return {**PROFILE, 'checked_at': dt.datetime.now(dt.timezone.utc).isoformat(),
            'genesis_ok': genesis_ok, 'observed_genesis': observations['genesis'],
            'chain': observations['chain'], 'health': observations['health'],
            'block': block, 'finalized_hash': finalized if genesis_ok and valid_hash else None,
            'runtime': runtime if isinstance(runtime, dict) else None,
            'rpc_ok': genesis_ok and block is not None,
            'operator_status': docs,
            'registered': None, 'calibrated': None, 'scored_work': None}
