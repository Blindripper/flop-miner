#!/usr/bin/env python3
"""Private Testnet console and hardware agent. No legacy miner commands or history."""
import argparse
import concurrent.futures
import datetime as dt
import hmac
import json
import re
from pathlib import Path
import secrets
import shutil
import subprocess
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit, parse_qs
import testnet
import vouchers
import miner_fees
import onboarding
import miner_runtime
import statistics_store
import miner_log
import model_market
import model_strategy
import request_previews

ROOT = Path(__file__).resolve().parent
CONFIG = {}
LOCK = threading.Lock()
CSRF = secrets.token_urlsafe(32)
CACHE = {'updated': None, 'loading': True, 'network': 'testnet'}


def utc():
    return dt.datetime.now(dt.timezone.utc).isoformat()


def run(args, timeout=8):
    try:
        p = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
        return {'ok': p.returncode == 0, 'output': p.stdout.strip()}
    except (OSError, subprocess.TimeoutExpired):
        return {'ok': False, 'output': ''}


def curl_json(url, data=None, token=None, timeout=12, max_bytes=2000000):
    args = ['curl', '--fail-with-body', '--silent', '--show-error', '--max-time', str(timeout),
            '--max-filesize', str(max_bytes), '-A', 'FLOP-Control/2.0']
    if data is not None:
        args += ['-H', 'Content-Type: application/json', '--data-binary', json.dumps(data)]
    if token:
        args += ['--config', '-']
    args += [url]
    try:
        p = subprocess.run(args, input=('header = "Authorization: Bearer '+token+'"\n') if token else None,
                           capture_output=True, text=True, timeout=timeout+3)
        if p.returncode:
            return {'ok': False, 'error': 'Data source unavailable'}
        return {'ok': True, 'data': json.loads(p.stdout)}
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return {'ok': False, 'error': 'Data source unavailable'}


def local_status():
    miner = miner_runtime.observe(curl_json)
    gpu_paused = (miner_runtime.read_json('admission-control.json', {}).get('enabled') is False
                  and miner.get('installed') and not miner.get('error')
                  and miner.get('worker_running') is False and miner.get('backend_running') is False)
    gpu_bin = shutil.which('nvidia-smi') or '/usr/lib/wsl/lib/nvidia-smi'
    gpu = ({'ok': False, 'output': ''} if gpu_paused else
           run([gpu_bin, '--query-gpu=name,memory.total,memory.used,utilization.gpu,temperature.gpu,power.draw',
                '--format=csv,noheader,nounits']))
    gpus = []
    for line in gpu['output'].splitlines() if gpu['ok'] else []:
        fields = [x.strip() for x in line.split(',')]
        if len(fields) == 6:
            gpus.append(dict(zip(['name', 'memory_total', 'memory_used', 'utilization', 'temperature', 'power'], fields)))
    if gpu_paused:
        known = miner_runtime.read_json('model-market.json', {}).get('gpu', {})
        if known.get('name'):
            gpus = [{'name': known['name'], 'memory_total': known.get('memory_mib')}]
    docker = run(['docker', 'info', '--format', '{{.ServerVersion}}'], timeout=5)
    # Only this network's future stack can ever appear in the Testnet console.
    ps = run(['docker', 'ps', '-a', '--filter', 'label=com.docker.compose.project=flop-testnet-01',
              '--format', '{{json .}}']) if docker['ok'] else {'output': ''}
    containers = []
    for line in ps['output'].splitlines():
        try:
            c = json.loads(line)
            containers.append({k: c.get(k) for k in ['Names', 'State', 'Status', 'Image']})
        except ValueError:
            pass
    disk = shutil.disk_usage('/opt')
    return {'network': 'testnet', 'checked_at': utc(), 'gpus': gpus,
            'gpu_monitoring_paused': bool(gpu_paused),
            'docker': docker['ok'], 'docker_version': docker['output'] if docker['ok'] else None,
            'disk_free_gb': round(disk.free / 1024**3, 1), 'containers': containers,
            'miner': miner,
            'wallet': {'address': miner.get('address'), 'status': 'configured' if miner.get('address') else 'missing'},
            'history': (miner.get('chain') or {}).get('channels', []),
            'statistics': statistics_store.summary(miner.get('address')),
            'model_market': model_market.public_snapshot(),
            'network_observations': miner_runtime.read_json('network-observations.json', {}),
            'session_fee_audit': miner_runtime.read_json('own-session-fee-audit.json', {}),
            'model_strategy': model_strategy.public_snapshot(),
            'controls': miner.get('controls', {})}


def controller_status():
    if CONFIG.get('windows_url')!='http://127.0.0.1:18768' or not CONFIG.get('windows_token_file'):return None
    response=curl_json(CONFIG['windows_url']+'/api/operation',token=Path(CONFIG['windows_token_file']).read_text().strip(),timeout=4)
    value=response.get('data') or {}
    try:age=dt.datetime.now(dt.timezone.utc).timestamp()-dt.datetime.fromisoformat(value['updated_at']).timestamp()
    except (KeyError,TypeError,ValueError):return None
    if not response.get('ok') or value.get('network')!='testnet' or value.get('genesis')!=testnet.GENESIS or not -15<=age<=60:return None
    return value


def remember_host(host):
    target=Path(CONFIG.get('host_cache_file',ROOT/'last-host.json'))
    with tempfile.NamedTemporaryFile(mode='w',encoding='utf-8',dir=target.parent,prefix='last-host.',delete=False) as f:
        path=Path(f.name);json.dump(host,f,ensure_ascii=False)
    try:path.chmod(0o600);path.replace(target)
    finally:path.unlink(missing_ok=True)


def previous_host():
    try:host=json.loads(Path(CONFIG.get('host_cache_file',ROOT/'last-host.json')).read_text())
    except (OSError,ValueError):return None
    if not isinstance(host,dict) or host.get('network')!='testnet':return None
    return host


def collect():
    if CONFIG['mode'] == 'agent':
        return {'updated': utc(), 'loading': False, 'network': 'testnet', 'host': local_status()}
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        network_job = pool.submit(testnet.collect, curl_json)
        onboarding_job = pool.submit(onboarding.collect, curl_json)
        controller_job = pool.submit(controller_status)
        host_job = pool.submit(curl_json, CONFIG['agent_url']+'/api/status',
            token=Path(CONFIG['agent_token_file']).read_text().strip())
        network, agent = network_job.result(), host_job.result()
        participation = onboarding_job.result()
        controller=controller_job.result()
    host = agent.get('data', {}).get('host') if agent.get('ok') else None
    # An old agent cannot leak its wallet, GN or registration into this console.
    if not isinstance(host, dict) or host.get('network') != 'testnet':
        host = None
    cached=False;cache_error=None
    if host:
        try:remember_host(host)
        except OSError:cache_error='The last host snapshot could not be persisted.'
    else:
        host=previous_host();cached=bool(host)
        if host and host.get('model_market'):
            host['model_market']={**host['model_market'],'stale':True,'complete_24h':False}
    stopped=bool(controller and controller.get('runtime_state')=='stopped' and controller.get('full_stop_verified'))
    return {'updated': utc(), 'loading': False, 'network': 'testnet', 'testnet': network,
            'onboarding': participation, 'host': host,
            'vouchers': vouchers.snapshot((host.get('wallet') or {}).get('address')) if host else {'complete':False,'error':'Miner address unavailable.'},
            'miner_fees': miner_fees.snapshot((host.get('wallet') or {}).get('address')) if host else {'complete':False,'error':'Miner address unavailable.'},
            'host_cached':cached,'host_cache_error':cache_error,'controller':controller,
            'agent_error':None if stopped or (host and not cached) else 'Hardware agent disconnected',
            'controller_error':None if controller else 'Hardware agent disconnected'}


def poll():
    global CACHE
    while True:
        try:
            new = collect()
            with LOCK:
                current, before = new.get('testnet'), CACHE.get('testnet') or {}
                if current:
                    current['first_observed_at'] = before.get('first_observed_at') or utc()
                    current['last_advance'] = (utc() if current.get('block') is not None and
                        before.get('block') is not None and current['block'] > before['block']
                        else before.get('last_advance'))
                CACHE = new
        except Exception:
            with LOCK:
                CACHE = {**CACHE, 'loading': False, 'poll_error': 'Current measurement unavailable', 'failed_at': utc()}
        time.sleep(15)


class Handler(BaseHTTPRequestHandler):
    server_version = 'FLOP-Testnet-Control/2.0'

    def log_message(self, fmt, *args):
        print(utc(), self.command, str(args[1]) if len(args)>1 else '', flush=True)

    def reply(self, value, status=200, content_type='application/json; charset=utf-8'):
        body = value if isinstance(value, bytes) else json.dumps(value, ensure_ascii=False).encode()
        self.send_response(status)
        for k, v in {'Content-Type': content_type, 'Content-Length': str(len(body)), 'Cache-Control': 'no-store',
                     'X-Content-Type-Options': 'nosniff', 'X-Frame-Options': 'DENY',
                     'Referrer-Policy': 'no-referrer',
                     'Content-Security-Policy': "default-src 'self'; script-src 'self'; style-src 'self'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"}.items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def authorized(self):
        if CONFIG['mode'] == 'agent':
            expected = 'Bearer '+Path(CONFIG['agent_token_file']).read_text().strip()
            return hmac.compare_digest(self.headers.get('Authorization', ''), expected)
        login = self.headers.get('Tailscale-User-Login')
        return bool(login) and login in CONFIG.get('allowed_logins', [])

    def do_GET(self):
        if not self.authorized():
            return self.reply({'error': 'Access only through the private Tailscale URL.'}, 401)
        path = urlsplit(self.path).path
        if path == '/api/status':
            with LOCK:
                data = dict(CACHE)
            if CONFIG['mode'] == 'dashboard':
                data.update(csrf=CSRF, user=self.headers.get('Tailscale-User-Login'))
            return self.reply(data)
        if path == '/api/live':
            if CONFIG['mode'] == 'agent':
                return self.reply({**statistics_store.live_snapshot(), 'network': 'testnet', 'genesis': testnet.GENESIS})
            with LOCK:controller=CACHE.get('controller') or {}
            if controller.get('runtime_state')=='stopped' and controller.get('full_stop_verified'):
                return self.reply({'network':'testnet','genesis':testnet.GENESIS,'available':False,'paused':True,'checked_at':utc()})
            result = curl_json(CONFIG['agent_url'] + '/api/live', token=Path(CONFIG['agent_token_file']).read_text().strip(), timeout=5)
            data = result.get('data') or {}
            if result.get('ok') and data.get('network') == 'testnet' and data.get('genesis') == testnet.GENESIS:
                return self.reply(data)
            return self.reply({'error': 'Current testnet activity unavailable'}, 502)
        if path == '/api/testnet-log':
            source = parse_qs(urlsplit(self.path).query).get('source', ['worker'])[0]
            if source not in miner_log.SOURCES:
                return self.reply({'error': 'Unbekannte Testnet-Logquelle'}, 400)
            if CONFIG['mode'] == 'agent':
                return self.reply(miner_log.snapshot(source))
            result = curl_json(CONFIG['agent_url'] + '/api/testnet-log?source=' + source,
                token=Path(CONFIG['agent_token_file']).read_text().strip(), timeout=15)
            data = result.get('data') or {}
            if (result.get('ok') and data.get('network') == 'testnet'
                    and data.get('genesis') == testnet.GENESIS and data.get('source') == source):
                return self.reply(data)
            return self.reply({'error': 'Current testnet log unavailable'}, 502)
        if path == '/api/request-previews':
            entry_id = parse_qs(urlsplit(self.path).query).get('id', [None])[0]
            if entry_id is not None and not re.fullmatch(r'[0-9a-f]{32}:[0-9a-f]{32}', entry_id):
                return self.reply({'error': 'Invalid request ID'}, 400)
            if CONFIG['mode'] == 'agent':
                return self.reply(request_previews.snapshot(entry_id))
            with LOCK:
                controller = CACHE.get('controller') or {}
            if controller.get('runtime_state') == 'stopped' and controller.get('full_stop_verified'):
                return self.reply({'network': 'testnet', 'genesis': testnet.GENESIS,
                                   'available': False, 'paused': True, 'entries': [], 'checked_at': utc()})
            route = '/api/request-previews'+('?id='+entry_id if entry_id else '')
            result = curl_json(CONFIG['agent_url'] + route,
                token=Path(CONFIG['agent_token_file']).read_text().strip(), timeout=12,
                max_bytes=12*1024*1024 if entry_id else 2000000)
            data = result.get('data') or {}
            if (result.get('ok') and data.get('network') == 'testnet'
                    and data.get('genesis') == testnet.GENESIS):
                return self.reply(data)
            return self.reply({'error': 'Request content currently unavailable'}, 502)
        static = {'/': ('index.html', 'text/html'), '/app.js': ('app.js', 'text/javascript'),
                  '/testnet.js': ('testnet.js', 'text/javascript'), '/testnet-statistics.js': ('testnet-statistics.js', 'text/javascript'),
                  '/testnet-log.js': ('testnet-log.js', 'text/javascript'), '/style.css': ('style.css', 'text/css')}
        static['/model-market.js'] = ('model-market.js', 'text/javascript')
        static['/vouchers.js'] = ('vouchers.js', 'text/javascript')
        if CONFIG['mode'] == 'dashboard' and path in static:
            filename, kind = static[path]
            return self.reply((ROOT/filename).read_bytes(), content_type=kind+'; charset=utf-8')
        return self.reply({'error': 'Not found'}, 404)

    def do_POST(self):
        if not self.authorized():
            return self.reply({'error': 'Unauthorized'}, 401)
        if CONFIG['mode'] == 'dashboard':
            if self.headers.get('Origin') != CONFIG['public_origin'] or not hmac.compare_digest(self.headers.get('X-CSRF-Token', ''), CSRF):
                return self.reply({'error': 'Invalid origin or session; reload the page.'}, 403)
        if urlsplit(self.path).path != '/api/action':
            return self.reply({'error': 'Not found'}, 404)
        try:
            length = int(self.headers.get('Content-Length', '0'))
            if not 0 < length <= 4096:
                return self.reply({'ok': False, 'error': 'Invalid request size'}, 400)
            body = json.loads(self.rfile.read(length))
            action = body.get('action') if isinstance(body, dict) else None
        except (ValueError, OSError):
            return self.reply({'ok': False, 'error': 'Invalid request'}, 400)
        if action not in ('start', 'stop', 'sponsor','model-auto-on','model-auto-off','model-switch-best'):
            return self.reply({'ok': False, 'error': 'Unbekannte Testnet-Aktion'}, 400)
        if CONFIG['mode'] == 'agent':
            result, code = miner_runtime.submit(action)
            return self.reply(result, code)
        import urllib.request
        import urllib.error
        if action in ('start','stop'):
            if CONFIG.get('windows_url')!='http://127.0.0.1:18768' or not CONFIG.get('windows_token_file'):
                return self.reply({'ok':False,'error':'Independent Windows control is not configured.'},503)
            target=CONFIG['windows_url'];token_file=CONFIG['windows_token_file']
        else:target=CONFIG['agent_url'];token_file=CONFIG['agent_token_file']
        token = Path(token_file).read_text().strip()
        request = urllib.request.Request(target + '/api/action',
            data=json.dumps({'action': action}).encode(), headers={
            'Authorization': 'Bearer ' + token, 'Content-Type': 'application/json'})
        try:
            with urllib.request.urlopen(request, timeout=15) as response:
                return self.reply(json.load(response), response.status)
        except urllib.error.HTTPError as error:
            try:
                return self.reply(json.load(error), error.code)
            except ValueError:
                pass
        except (OSError, ValueError):
            pass
        return self.reply({'ok': False, 'error': 'Hardware agent unavailable. Check status before retrying.'}, 502)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--config', required=True)
    args = parser.parse_args()
    CONFIG.update(json.loads(Path(args.config).read_text()))
    if CONFIG.get('mode') not in ('agent', 'dashboard'):
        raise SystemExit('mode must be agent or dashboard')
    if not Path(CONFIG['agent_token_file']).is_file():
        raise SystemExit('agent token file missing')
    if CONFIG['mode'] == 'agent':
        statistics_store.init(ROOT / 'testnet-statistics.sqlite3')
    threading.Thread(target=poll, daemon=True).start()
    port = CONFIG.get('port', 8765 if CONFIG['mode'] == 'dashboard' else 8766)
    print('FLOP Testnet Control listening on loopback port', port, flush=True)
    ThreadingHTTPServer(('127.0.0.1', port), Handler).serve_forever()


if __name__ == '__main__':
    main()
