#!/usr/bin/env python3
"""Local UI preview with synthetic data. Never contacts a miner or a network."""
import argparse
import datetime as dt
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import time
from urllib.parse import parse_qs, urlsplit

ROOT = Path(__file__).resolve().parent
GENESIS = '0x918abd58fb16306b30ef3886514cfaebffecb4de43e82b6f8ec4795c43cfd800'
CHANNEL, EXPIRED, TX = ('0x' + digit * 64 for digit in 'abc')
ADDRESS = 'Synthetic preview wallet'


def amount(units):
    return str(units * 10**18)


def snapshot():
    current = dt.datetime.now(dt.timezone.utc)
    now = current.isoformat()
    turn_at = (current - dt.timedelta(minutes=17)).isoformat()
    opened_at = (current - dt.timedelta(minutes=18)).isoformat()
    window_start = (current - dt.timedelta(days=7)).isoformat()
    model_hash = '0x263622e42364eb7f21c7442027822c67cb37bb424232eff0803a0e9394e7d087'
    totals = {'settlements': 22, 'gn': '108214', 'paid_raw': amount(156), 'paid_flop': '156'}
    live = {'network': 'testnet', 'genesis': GENESIS, 'checked_at': now,
            'available': True, 'worker_running': True,
            'activity': {'running': 0, 'completed': 8, 'failed': 0},
            'gn_calendar': {'totals': dict(zip(['hour', 'day', 'week', 'month'], ['1120', '8240', '45112', '92530']))}}
    data = {'network': 'testnet', 'updated': now, 'preview': True, 'csrf': 'preview-actions-disabled',
            'vouchers': {'network': 'testnet', 'genesis': GENESIS, 'checked_at': now, 'complete': True, 'stale': False, 'active': True, 'cutoff': 448897, 'through_block': 450000, 'head': 450000, 'remaining_blocks': 0, 'total_earned_raw': '1250000000000000000', 'total_held_raw': '1250000000000000000', 'instruments': [{'source': 'Agent', 'earned_raw': '0'}, {'source': 'MinerBlockReward', 'earned_raw': '1000000000000000000'}, {'source': 'MinerInferenceFee', 'earned_raw': '250000000000000000'}]},
            'testnet': {'checked_at': now, 'genesis_ok': True, 'rpc_ok': True,
                        'chain': 'Synthetic preview · no live connection', 'block': 450000, 'rpc_state': 'healthy', 'health': {'peers': 5, 'isSyncing': False}, 'chain_time': time.time(), 'local_finalized_lag': 2, 'sync_lag': 0,
                        'last_advance': now, 'reviewed_at': '2026-11-30',
                        'runtime': {'specName': 'flop', 'specVersion': 1014049},
                        'operator_status': {'checked_at': now, 'state': 'published', 'onboarding_documented': True}},
            'onboarding': {'checked_at': now, 'sponsor': {'state': 'unknown', 'as_of': now}, 'models': []},
            'host': {'checked_at': now, 'docker': True, 'docker_version': 'example',
                     'disk_free_gb': 256, 'containers': [], 'history': [],
                     'gpus': [{'name': 'NVIDIA GPU · example data', 'memory_total': 16384,
                               'memory_used': 6144, 'utilization': 12, 'temperature': 43, 'power': 68}],
                     'miner': {'installed': True, 'model_name': 'Qwen/Qwen3-1.7B', 'context': 40960,
                               'registered': False, 'worker_running': False, 'backend_running': True,
                               'preflight': {'passed': True}, 'controls': {},
                               'operation': {'running': False, 'phase': 'Preview only · actions disabled'}},
                     'statistics': {'network': 'testnet', 'genesis': GENESIS, 'started_at': now,
                                    'totals': {'turns': 0, 'gn': '0', 'settlements': 0, 'paid_flop': '0',
                                               'observed_worker_seconds': 0, 'gpu_avg': 12, 'gpu_peak': 22,
                                               'gpu_energy_kwh': 0.04, 'errors': 0, 'observed_seconds': 3600},
                                    'sampling_seconds': 60, 'retention_days': 30, 'events_total': 0,
                                    'events': [], 'series': [{'minute': time.time()-i*60, 'avg': 12+i%9,
                                                            'peak': 22+i%9} for i in range(60, -1, -1)],
                                    'services': {'worker': {'running': True, 'restarts': 0}}, 'live': live},
                     'model_market': {'network': 'testnet', 'genesis': GENESIS, 'stale': False,
                                      'checked_epoch': time.time(), 'checked_at': now, 'block': 200000,
                                      'complete_24h': True, 'models': [
                                          {'name': 'Qwen/Qwen3-1.7B', 'hash': model_hash, 'active': True,
                                           'precision': ['BF16'], 'first_seen': time.time(), 'providers': 0,
                                           'gpu_support': 'qualified', 'gpu_reason': 'Synthetic qualification example',
                                           'policy_published': True,
                                           'demand': {'1h': totals, '24h': totals, 'buyers': 0, 'sellers': 0}}]},
                     'model_strategy': {'config': {'enabled': False},
                                        'status': {'state': 'off', 'detail': 'Synthetic preview · automation disabled'}}}}
    data['vouchers']['earnings_24h'] = {
        'as_of_ms': int(current.timestamp() * 1000), 'complete': True,
        'flop_raw': amount(12), 'voucher_raw': '62500000000000000',
    }
    host = data['host']
    host['gpus'][0].update(name='GeForce RTX 5080 · synthetic', memory_used=13820)
    host['miner'].update(
        address=ADDRESS, model_name='Qwen/Qwen3-4B', model_hash=model_hash,
        registered=True, calibrated=True, identity_verified=True, signer_fenced=False,
        session_ready=True, worker_running=True, chain={'block': 450000, 'balance': {'data': {'free': amount(640)}}},
        fee_policy={
            'genesis': GENESIS, 'address': ADDRESS, 'checked_at': now, 'fresh': True,
            'policy_version': 16, 'policy_mode': 'balance_first', 'config_valid': True, 'accepting': True,
            'available_raw': amount(640), 'reserve_raw': amount(525), 'min_escrow_raw': amount(12),
            'normal_fees_raw': '9800000000000000000', 'estimated_payment_raw': amount(12),
            'estimated_loss_raw': '0', 'loss_limit_raw': '0', 'idle_loss_limit_raw': '0',
            'min_session_blocks': 320, 'max_new_turns': 1, 'max_direct_turns': 4,
            'market_pricing': 'refund_adjusted', 'pending_requests': 0,
            'model': '0x' + 'd' * 64, 'miner_share_ppt': 850, 'surplus_ready': True,
            'surplus_net_raw': '13250000000000000000', 'surplus_available_raw': '13250000000000000000',
            'surplus_reserved_raw': '0',
            'last_channel_decision': {
                'channel': EXPIRED, 'block': 449987, 'checked_at': turn_at,
                'turns': 1, 'accepting': False, 'reason': 'session_deadline',
                'escrow_raw': amount(12), 'remaining_blocks': 96, 'required_blocks': 320,
            },
        },
    )
    stats = host['statistics']
    stats['totals'].update(opened=9, turns=8, gn='8240', settlements=6, paid_flop='31.75',
                           observed_worker_seconds=3600)
    stats['session_evidence'] = {
        'schema': 1, 'network': 'testnet', 'genesis': GENESIS, 'address': ADDRESS,
        'source': 'authenticated_local_session_records', 'checked_at': now,
        'sessions': [{'channel': CHANNEL, 'opened_at': opened_at,
                      'turns': [{'turn': 0, 'gn': '1120', 'recorded_at': turn_at}],
                      'checkpoint': {'through_turn': 0, 'gn': '1120', 'recorded_at': turn_at}}],
    }
    receipt = {'channel': CHANNEL, 'association_schema': 1, 'call': 'computeChannel.settle',
               'tx': TX, 'time': turn_at, 'block': 449986, 'success': True, 'fee_raw': amount(3),
               'settlement': {'paid_raw': amount(12), 'gn': '1120'}}
    data['miner_fees'] = {
        'schema': 1, 'network': 'testnet', 'genesis': GENESIS, 'address': ADDRESS, 'head': 450000,
        'source': 'transactionPayment.TransactionFeePaid', 'scope': 'finalized_miner_signed_current_nonce_sequence',
        'decimals': 18, 'complete': True, 'records_complete': True, 'associations_complete': True,
        'remaining_transactions': 0, 'checked_at': now, 'records': [receipt],
        'reporting_period': {'address': ADDRESS, 'genesis': GENESIS, 'head': 450000, 'start_at': window_start,
                             'total_raw': '18500000000000000000', 'gross_raw': '31750000000000000000',
                             'transactions': 18, 'failed_transactions': 1, 'recent': [receipt]},
        'order_progress': {'head': 450000, 'checked_at': now, 'channels': [
            {'id': CHANNEL, 'state': 'Closed', 'opened': 449838, 'deadline': 450158,
             'opened_at_ms': int(dt.datetime.fromisoformat(opened_at).timestamp() * 1000), 'escrow_raw': amount(12)},
            {'id': EXPIRED, 'state': 'PendingAck', 'opened': 449990, 'deadline': 450083,
             'opened_at_ms': int(dt.datetime.fromisoformat(turn_at).timestamp() * 1000), 'escrow_raw': amount(12)},
        ]},
    }
    market = host['model_market']
    market['models'][0].update(providers=4)
    market['models'][0]['demand'].update(own_1h=0, buyers=4, sellers=3)
    for name, digit, providers, support, reason in [
        ('Qwen/Qwen3-4B', 'd', 7, 'qualified', 'Full-context GPU and TOPLOC checks passed'),
        ('Qwen/Qwen3-8B', 'e', 14, 'incompatible', 'The published profile exceeds this GPU’s VRAM'),
    ]:
        market['models'].append({
            'name': name, 'hash': '0x' + digit * 64, 'active': True, 'precision': ['BF16'],
            'first_seen': time.time(), 'providers': providers, 'gpu_support': support,
            'gpu_reason': reason, 'policy_published': True,
            'demand': {'1h': {**totals, 'settlements': providers}, '24h': {
                **totals, 'settlements': providers * 12, 'gn': str(providers * 9003)},
                'buyers': 6, 'sellers': providers, 'own_1h': 1 if digit == 'd' else 0},
        })
    market['models'][1]['demand']['competition_1h'] = {
        'p50_raw': amount(12), 'settlements': 7, 'histogram': [[amount(9), 2], [amount(12), 5]],
        'discount_settlements': 2, 'discount_buyers': 2,
    }
    host['miner']['model_hash'] = '0x' + 'd' * 64
    return data


def request_previews(request_id=None):
    current = dt.datetime.now(dt.timezone.utc)
    rows = []
    for entry_id, offset, task, prompt, answer in [
        ('example-session-request', 17, CHANNEL, 'Explain how a GPU batches inference requests.',
         'A GPU can process multiple inputs together so operations share the same model weights.'),
        ('example-preflight-request', 28, None, 'Reply with a short health-check message.',
         'The synthetic inference service is ready.'),
    ]:
        if request_id is not None and request_id != entry_id:
            continue
        row = {'id': entry_id, 'time': (current - dt.timedelta(minutes=offset)).isoformat(),
               'task_hash': task, 'turn': 0 if task else None, 'model': 'Qwen/Qwen3-4B',
               'http_status': 200, 'ok': True, 'duration_seconds': 1.8}
        if request_id is not None:
            row.update(prompt=prompt, answer=answer, finish_reason='stop',
                       usage={'prompt_tokens': 10, 'completion_tokens': 21})
        rows.append(row)
    return {'available': True, 'network': 'testnet', 'genesis': GENESIS,
            'checked_at': current.isoformat(), 'entries': rows}


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        url = urlsplit(self.path)
        path = url.path
        if path == '/api/request-previews':
            return self.json(request_previews(parse_qs(url.query).get('id', [None])[0]))
        state = snapshot()
        if path == '/api/status':
            return self.json(state)
        if path == '/api/live':
            return self.json(state['host']['statistics']['live'])
        if path == '/api/testnet-log':
            source = self.path.split('source=')[-1] if 'source=' in self.path else 'worker'
            return self.json({'network': 'testnet', 'genesis': GENESIS, 'source': source,
                              'available': True, 'state': 'exited', 'checked_at': state['updated'],
                              'text': 'SYNTHETIC PREVIEW — no miner connection\nBackend preflight example passed.\nWorker paused; admission pending.\nNo private logs, wallets or keys are loaded.'})
        files = {'/': ('index.html', 'text/html'), '/style.css': ('style.css', 'text/css')}
        files.update({'/'+p.name: (p.name, 'text/javascript') for p in ROOT.glob('*.js')})
        if path not in files:
            return self.send_error(404)
        name, mime = files[path]
        data = (ROOT / name).read_bytes()
        if name == 'index.html':
            data = data.replace(b'Private access</span>', b'Synthetic preview</span>')
        self.send_response(200)
        self.send_header('Content-Type', mime+'; charset=utf-8')
        self.send_header('Content-Length', str(len(data)))
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        self.wfile.write(data)

    def json(self, data):
        body = json.dumps(data).encode()
        self.send_response(200)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        self.send_error(405, 'Miner controls are disabled in the synthetic preview')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port', type=int, default=8765)
    args = parser.parse_args()
    print(f'Synthetic preview: http://127.0.0.1:{args.port}', flush=True)
    ThreadingHTTPServer(('127.0.0.1', args.port), Handler).serve_forever()
