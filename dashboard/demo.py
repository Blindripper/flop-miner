#!/usr/bin/env python3
"""Local UI preview with synthetic data. Never contacts a miner or a network."""
import argparse
import datetime as dt
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import time

ROOT = Path(__file__).resolve().parent
GENESIS = '0x918abd58fb16306b30ef3886514cfaebffecb4de43e82b6f8ec4795c43cfd800'


def snapshot():
    now = dt.datetime.now(dt.timezone.utc).isoformat()
    model_hash = '0x263622e42364eb7f21c7442027822c67cb37bb424232eff0803a0e9394e7d087'
    totals = {'settlements': 0, 'gn': '0', 'paid_raw': '0', 'paid_flop': '0'}
    live = {'network': 'testnet', 'genesis': GENESIS, 'checked_at': now,
            'available': True, 'worker_running': False,
            'activity': {'running': 0, 'completed': 8, 'failed': 0},
            'gn_calendar': {'totals': dict.fromkeys(['hour', 'day', 'week', 'month'], '0')}}
    return {'network': 'testnet', 'updated': now, 'csrf': 'preview-actions-disabled',
            'vouchers': {'network': 'testnet', 'genesis': GENESIS, 'checked_at': now, 'complete': True, 'stale': False, 'active': True, 'cutoff': 448897, 'through_block': 450000, 'head': 450000, 'remaining_blocks': 0, 'total_earned_raw': '1250000000000000000', 'total_held_raw': '1250000000000000000', 'instruments': [{'source': 'Agent', 'earned_raw': '0'}, {'source': 'MinerBlockReward', 'earned_raw': '1000000000000000000'}, {'source': 'MinerInferenceFee', 'earned_raw': '250000000000000000'}]},
            'testnet': {'checked_at': now, 'genesis_ok': True, 'rpc_ok': True,
                        'chain': 'Synthetic preview · no live connection', 'block': 450000, 'rpc_state': 'healthy', 'health': {'peers': 5, 'isSyncing': False}, 'chain_time': time.time(), 'local_finalized_lag': 2, 'sync_lag': 0,
                        'last_advance': now, 'reviewed_at': '2026-11-30',
                        'runtime': {'specName': 'flop', 'specVersion': 1014042},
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
                                    'services': {'worker': {'running': False, 'restarts': 0}}, 'live': live},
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


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        path = self.path.split('?', 1)[0]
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
            data = data.replace(b'TESTNET LIVE', b'SYNTHETIC PREVIEW')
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


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port', type=int, default=8765)
    args = parser.parse_args()
    print(f'Synthetic preview: http://127.0.0.1:{args.port}', flush=True)
    ThreadingHTTPServer(('127.0.0.1', args.port), Handler).serve_forever()
