"""Read private content on demand only; never persist it in status/history caches."""
import json
import subprocess
import threading
import time
import miner_runtime

LOCK = threading.Lock()
CACHE = {}


def snapshot(entry_id=None):
    if entry_id is not None:
        return read(entry_id)
    with LOCK:
        if CACHE and time.monotonic() - CACHE['at'] < 2:
            return CACHE['data']
        data = read()
        CACHE.update(at=time.monotonic(), data=data)
        return data


def read(entry_id=None):
    data = {'network': 'testnet', 'genesis': miner_runtime.GENESIS,
            'checked_at': miner_runtime.utc(), 'available': False, 'entries': []}
    script = """import json,os,sys,urllib.request,urllib.error,urllib.parse
path='/internal/flop-requests'+('?' + urllib.parse.urlencode({'id':sys.argv[1]}) if len(sys.argv)>1 else '')
r=urllib.request.Request('http://127.0.0.1:8000'+path,headers={'Authorization':'Bearer '+os.environ['INFERENCE_API_KEY']})
try:
 with urllib.request.urlopen(r,timeout=4) as response:
  limit=12*1024*1024 if len(sys.argv)>1 else 2000000
  raw=response.read(limit+1)
 if len(raw)>limit: raise ValueError('snapshot too large')
 print(raw.decode())
except urllib.error.HTTPError as error:
 print(json.dumps({'pending_restart':error.code==404}))
"""
    try:
        p = miner_runtime.command(['docker', 'exec', 'flop-testnet-01-backend-1', 'python3', '-c', script]+([entry_id] if entry_id else []), 8)
        value = json.loads(p.stdout) if p.returncode == 0 else {}
        if (value.get('schema') == 'flop.request-previews.v1' and value.get('available') is True
                and isinstance(value.get('entries'), list) and len(value['entries']) <= 20):
            if entry_id:
                value['entries'] = [row for row in value['entries'] if row.get('id') == entry_id]
            data.update(value)
        elif value.get('pending_restart'):
            data['pending_restart'] = True
        else:
            data['error'] = 'Request content is currently unavailable.'
    except (OSError, ValueError, subprocess.TimeoutExpired):
        data['error'] = 'Request content is currently unavailable.'
    return data
