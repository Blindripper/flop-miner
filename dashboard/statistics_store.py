"""Persistent, allowlisted public activity and GPU measurements. No prompts or keys."""
import datetime as dt
from contextlib import contextmanager
import hashlib
import json
from pathlib import Path
import re
import sqlite3
import subprocess
import threading
import time
import session_evidence
from zoneinfo import ZoneInfo

GENESIS = '0x918abd58fb16306b30ef3886514cfaebffecb4de43e82b6f8ec4795c43cfd800'
DB = None
SERVICE = {}
ERROR = None
LIVE_LOCK = threading.Lock()
LIVE = {'checked_at': None, 'available': False}


@contextmanager
def connection():
    db = sqlite3.connect(DB, timeout=5)
    db.row_factory = sqlite3.Row
    try:
        with db:
            yield db
    finally:
        db.close()


def init(path):
    global DB
    DB = str(path)
    with connection() as db:
        db.executescript('''PRAGMA journal_mode=WAL;
          CREATE TABLE IF NOT EXISTS meta(k TEXT PRIMARY KEY,v TEXT);
          CREATE TABLE IF NOT EXISTS events(id TEXT PRIMARY KEY,ts REAL,kind TEXT,data TEXT);
          CREATE INDEX IF NOT EXISTS event_time ON events(ts);
          CREATE TABLE IF NOT EXISTS gpu(minute INTEGER PRIMARY KEY,n INTEGER,total REAL,peak REAL,temp REAL,power REAL,energy REAL,worker REAL,observed REAL);
        ''')
        existing = db.execute("SELECT v FROM meta WHERE k='genesis'").fetchone()
        if existing and existing['v'] != GENESIS:
            raise ValueError('Statistics database belongs to another network')
        if not existing and (db.execute('SELECT COUNT(*) FROM events').fetchone()[0] or db.execute('SELECT COUNT(*) FROM gpu').fetchone()[0]):
            raise ValueError('Refusing legacy statistics without Testnet identity')
        db.execute('INSERT OR IGNORE INTO meta VALUES (?,?)', ('genesis', GENESIS))
        db.execute('INSERT OR IGNORE INTO meta VALUES (?,?)', ('started', str(time.time())))
    threading.Thread(target=sample_loop, daemon=True).start()
    threading.Thread(target=service_loop, daemon=True).start()
    threading.Thread(target=activity_loop, daemon=True).start()


def basic_run(args, timeout=15):
    try:
        p=subprocess.run(args,capture_output=True,text=True,timeout=timeout)
        return {'ok':p.returncode==0,'output':p.stdout.strip(),'error':p.stderr.strip()[-1000:]}
    except (OSError,subprocess.TimeoutExpired):
        return {'ok':False,'output':'','error':'Service status unavailable'}


def service_loop():
    global ERROR
    while True:
        try:
            refresh_services(basic_run)
            if SERVICE.get('worker',{}).get('running'):
                import miner_runtime
                address=miner_runtime.read_json('public-account.json',{}).get('address')
                if address:session_evidence.refresh(basic_run,Path(DB).with_name('session-activity-evidence.json'),address)
            if SERVICE.get('worker'):ERROR=None
        except Exception:ERROR='Activity logs temporarily unavailable.'
        time.sleep(3)


def live_snapshot():
    with LIVE_LOCK:return dict(LIVE)


def activity_loop():
    global LIVE
    code='''import json,os,urllib.request
r=urllib.request.Request('http://127.0.0.1:8000/internal/flop-activity',headers={'Authorization':'Bearer '+os.environ['INFERENCE_API_KEY']})
d=json.load(urllib.request.urlopen(r,timeout=3));print(json.dumps(d))'''
    while True:
        started=time.monotonic()
        result=basic_run(['docker','exec','flop-testnet-01-backend-1','python3','-c',code],timeout=5)
        data={}
        try:
            if result['ok']:data=json.loads(result['output'])
        except ValueError:pass
        valid=(isinstance(data.get('boot_id'),str) and type(data.get('running')) is int
               and type(data.get('completed')) is int and type(data.get('failed')) is int)
        snapshot={'available':valid,'checked_at':dt.datetime.now(dt.timezone.utc).isoformat(),
                  'worker_running':SERVICE.get('worker',{}).get('running'),
                  'services_checked':SERVICE.get('checked'),
                  'activity':data if valid else None}
        with connection() as db:
            row=db.execute("SELECT ts,data FROM events WHERE kind='turn' ORDER BY ts DESC LIMIT 1").fetchone()
            snapshot['last_turn']={'time':dt.datetime.fromtimestamp(row['ts'],dt.timezone.utc).isoformat(),
                                   'gn':json.loads(row['data'])['gn']} if row else None
            turns=[{'kind':'turn','time':dt.datetime.fromtimestamp(r['ts'],dt.timezone.utc).isoformat(),
                    'gn':json.loads(r['data'])['gn']} for r in db.execute("SELECT ts,data FROM events WHERE kind='turn'")]
        snapshot['gn_calendar']=gn_calendar(turns)
        with LIVE_LOCK:LIVE=snapshot
        time.sleep(max(.1,2-(time.monotonic()-started)))


def gn_calendar(events, now=None):
    """Calendar buckets in Berlin; only completed turn GN count, never acknowledgements."""
    zone=ZoneInfo('Europe/Berlin')
    current=dt.datetime.fromtimestamp(now if now is not None else time.time(),zone)
    midnight=current.replace(hour=0,minute=0,second=0,microsecond=0)
    starts={'hour':current.replace(minute=0,second=0,microsecond=0),'day':midnight,
            'week':midnight-dt.timedelta(days=midnight.weekday()),'month':midnight.replace(day=1)}
    groups={kind:{} for kind in starts}
    totals={kind:0 for kind in starts}
    all_time=0
    for event in events:
        if event['kind']!='turn':continue
        moment=dt.datetime.fromisoformat(event['time']).astimezone(zone)
        if moment.timestamp()>current.timestamp():continue
        value=int(event['gn'])
        all_time+=value
        day=moment.replace(hour=0,minute=0,second=0,microsecond=0)
        buckets={'hour':moment.replace(minute=0,second=0,microsecond=0),'day':day,
                 'week':day-dt.timedelta(days=day.weekday()),'month':day.replace(day=1)}
        for kind,start in starts.items():
            if moment.timestamp()>=start.timestamp():totals[kind]+=value
            key=buckets[kind].isoformat()
            item=groups[kind].setdefault(key,{'start':key,'gn':'0','turns':0})
            item['gn']=str(int(item['gn'])+value);item['turns']+=1
    return {'timezone':'Europe/Berlin','checked_at':current.isoformat(),'all_time':str(all_time),'totals':{k:str(v) for k,v in totals.items()},
            'starts':{k:v.isoformat() for k,v in starts.items()},
            'history':{k:sorted(v.values(),key=lambda row:dt.datetime.fromisoformat(row['start']).timestamp(),reverse=True)[:48] for k,v in groups.items()}}


def parse_event(line, container):
    """Only known public fields survive parsing; raw logs are never persisted."""
    stamp, _, message = line.partition(' ')
    message = message.strip()
    try:
        timestamp = dt.datetime.fromisoformat(stamp.replace('Z', '+00:00')).timestamp()
    except ValueError:
        return None
    data = {}
    if m := re.fullmatch(r'\[session\] settle cooperative tx=(0x[0-9a-f]{64}) gn=(\d{1,39}) minerPaid=(\d{1,39})', message):
        kind = 'settled'
        data = dict(tx=m[1], gn=m[2], paid_raw=m[3], evidence='worker_settled_event')
    elif m := re.fullmatch(r'\[session\] turn (\d{1,10}) g_n=(\d{1,39}) unacked=(\d{1,39})(?: toploc=(yes|no|omit))?', message):
        kind = 'turn'
        data = dict(turn=int(m[1]), gn=m[2], toploc=m[4] == 'yes')
    elif m := re.match(r'^\[session\] open (0x[0-9a-f]{1,64})', message):
        kind = 'opened'
        data = dict(session_prefix=m[1])
    elif m := re.fullmatch(r'\[session\] ack turn=(\d{1,10}) unacked=(\d{1,39})', message):
        kind = 'ack'
        data = dict(turn=int(m[1]))
    elif m := re.fullmatch(r'\[session\] checkpoint throughTurn=(\d{1,10}) gn=(\d{1,39})', message):
        kind = 'checkpoint'
        data = dict(turn=int(m[1]), gn=m[2])
    elif message.startswith('[session] turn-failed '):
        try:
            failure = json.loads(message.removeprefix('[session] turn-failed '))
        except ValueError:
            return None
        if not isinstance(failure, dict):
            return None
        channel = failure.get('channelId')
        turn = failure.get('turnIndex')
        if not isinstance(channel, str) or not re.fullmatch(r'0x[0-9a-f]{64}', channel, re.I):
            return None
        if type(turn) is not int or not 0 <= turn < 2**32:
            return None
        kind = 'turn_failed'
        reason = 'client_disconnect' if failure.get('reason') == 'client_disconnect' else 'turn_failed'
        data = dict(channel=channel.lower(), turn=turn, reason=reason)
    elif re.match(r'^\[session\] error:', message):
        kind = 'error'
        data = dict(category='session_error')
    else:
        return None
    if any(int(data[k]) >= 2**128 for k in ['gn', 'paid_raw'] if k in data):
        return None
    # Never assign unlabelled concurrent turns to a guessed session.
    identity = 'settled:'+data['tx'] if kind == 'settled' else hashlib.sha256((container+line).encode()).hexdigest()
    return identity, timestamp, kind, data


def ingest_lines(db, lines, container):
    for line in lines:
        event = parse_event(line, container)
        if event:
            identity, timestamp, kind, data = event
            db.execute('INSERT OR IGNORE INTO events VALUES (?,?,?,?)',
                       (identity, timestamp, kind, json.dumps(data)))


def refresh_services(run):
    global SERVICE, ERROR
    if not DB:
        return
    names = ['flop-testnet-01-worker-1', 'flop-testnet-01-backend-1']
    result = run(['docker', 'inspect', '--format', '{{json .State}}|{{.RestartCount}}|{{.Id}}', *names], timeout=8)
    if not result['ok']:
        ERROR = 'Unable to read container status.'
        SERVICE = {'checked': time.time()}
        return
    services = {'checked': time.time()}
    with connection() as db:
        for name, line in zip(names, result['output'].splitlines()):
            state_json, restarts, cid = line.split('|')
            state = json.loads(state_json)
            role = 'worker' if '-worker-' in name else 'backend'
            services[role] = {'running': state['Running'], 'started_at': state['StartedAt'], 'restarts': int(restarts)}
            if role != 'worker':
                continue
            # Replay retained logs once to recover full channel IDs from past failures.
            key = 'cursor:v2:'+cid
            cursor = db.execute('SELECT v FROM meta WHERE k=?', (key,)).fetchone()
            args = ['docker', 'logs', '--timestamps', '--tail', '20000']
            if cursor:
                args += ['--since', cursor['v']]
            logs = subprocess.run([*args, name], capture_output=True, text=True, timeout=12)
            if logs.returncode == 0:
                lines = (logs.stdout+'\n'+logs.stderr).splitlines()
                ingest_lines(db, lines, cid)
                stamps = [l.split(' ', 1)[0] for l in lines if re.match(r'^\d{4}-\d\d-\d\dT', l)]
                if stamps:
                    db.execute('INSERT OR REPLACE INTO meta VALUES (?,?)', (key, max(stamps)))
            else:
                ERROR = 'Unable to read worker log; history may be incomplete.'
    SERVICE = services


def save_sample(db, now, util, temp, power, elapsed, energy, worker):
    minute = int(now//60)*60
    db.execute('''INSERT INTO gpu VALUES (?,?,?,?,?,?,?,?,?)
      ON CONFLICT(minute) DO UPDATE SET n=n+1,total=total+excluded.total,
      peak=max(peak,excluded.peak),temp=temp+excluded.temp,power=power+excluded.power,
      energy=energy+excluded.energy,worker=worker+excluded.worker,observed=observed+excluded.observed''',
      (minute, 1, util, util, temp, power, energy, elapsed if worker else 0, elapsed))


def gpu_sampling_paused():
    import miner_runtime
    return (miner_runtime.read_json('admission-control.json', {}).get('enabled') is False
            and SERVICE.get('worker', {}).get('running') is not True
            and SERVICE.get('backend', {}).get('running') is not True)


def sample_loop():
    global ERROR
    previous = None
    while True:
        started = time.monotonic()
        try:
            if gpu_sampling_paused():
                previous = None  # Never bridge the pause with invented energy/uptime.
                time.sleep(2)
                continue
            result = subprocess.run(['/usr/lib/wsl/lib/nvidia-smi',
                '--query-gpu=utilization.gpu,temperature.gpu,power.draw', '--format=csv,noheader,nounits'],
                capture_output=True, text=True, timeout=4)
            if result.returncode:
                raise ValueError('GPU measurement unavailable')
            util, temp, power = map(float, result.stdout.strip().splitlines()[0].split(','))
            if not (0 <= util <= 100 and 0 <= temp <= 150 and 0 <= power <= 2000):
                raise ValueError('Invalid GPU measurement')
            now = time.time()
            elapsed = now-previous[0] if previous and 0 <= now-previous[0] <= 5 else 0
            energy = elapsed*(power+previous[1])/2/3600 if elapsed else 0
            known = now-SERVICE.get('checked', 0) < 60
            with connection() as db:
                save_sample(db, now, util, temp, power, elapsed if known else 0,
                            energy, known and SERVICE.get('worker', {}).get('running'))
                db.execute('DELETE FROM gpu WHERE minute<?', (now-30*86400,))
            previous = now, power
        except Exception:
            ERROR = 'GPU observation interrupted; missing intervals are not filled with 0%.'
            previous = None
        time.sleep(max(.1, 2-(time.monotonic()-started)))


def public_key(address):
    alphabet = '123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz'
    n = 0
    for c in address:
        n = n*58+alphabet.index(c)
    raw = n.to_bytes((n.bit_length()+7)//8, 'big')
    if len(raw) != 35 or raw[0] != 42 or hashlib.blake2b(b'SS58PRE'+raw[:-2]).digest()[:2] != raw[-2:]:
        raise ValueError('Invalid SS58-42 address')
    return '0x'+raw[1:-2].hex()


def amount(raw):
    whole, fraction = divmod(int(raw), 10**18)
    tail = str(fraction).zfill(18).rstrip('0')
    return str(whole)+('.'+tail if tail else '')


def summary(address):
    if not DB:
        return {}
    now = time.time()
    with connection() as db:
        events = [dict(row) for row in db.execute('SELECT * FROM events ORDER BY ts DESC')]
        for e in events:
            e.update(json.loads(e.pop('data')))
            e['time'] = dt.datetime.fromtimestamp(e.pop('ts'), dt.timezone.utc).isoformat()
        start = float(db.execute('SELECT v FROM meta WHERE k="started"').fetchone()['v'])
        series = [dict(r) for r in db.execute('SELECT * FROM gpu WHERE minute>=? ORDER BY minute', (now-86400,))]
        all_gpu = db.execute('SELECT sum(energy) energy,sum(worker) worker,sum(observed) observed,sum(n) n,sum(total) total,max(peak) peak FROM gpu').fetchone()
    turns = [e for e in events if e['kind'] == 'turn']
    settled = [e for e in events if e['kind'] == 'settled']
    buckets = {r['minute']: r for r in series}
    for r in series:
        r.update(avg=round(r['total']/r['n'], 2), jobs=0, reward_raw='0')
    for e in events:
        minute = int(dt.datetime.fromisoformat(e['time']).timestamp()//60)*60
        if minute < now-86400:
            continue
        r = buckets.setdefault(minute, {'minute': minute, 'n': 0, 'avg': None, 'peak': None, 'jobs': 0, 'reward_raw': '0'})
        if e['kind'] == 'turn':
            r['jobs'] += 1
        if e['kind'] == 'settled':
            r['reward_raw'] = str(int(r['reward_raw'])+int(e['paid_raw']))
    for e in settled:
        e['paid_flop'] = amount(e['paid_raw'])
    services = json.loads(json.dumps(SERVICE))
    for service in ['worker', 'backend']:
        item = services.get(service, {})
        if item.get('running'):
            item['uptime_seconds'] = max(0, now-dt.datetime.fromisoformat(item['started_at'].replace('Z', '+00:00')).timestamp())
    total_raw = sum(int(e['paid_raw']) for e in settled)
    return {'network':'testnet', 'genesis':GENESIS, 'started_at': dt.datetime.fromtimestamp(start, dt.timezone.utc).isoformat(),
        'gn_calendar':gn_calendar(events,now), 'live':live_snapshot(),
        'history_start': events[-1]['time'] if events else None, 'checked_at': dt.datetime.now(dt.timezone.utc).isoformat(),
        'address': address, 'public_key': public_key(address) if address else None, 'token_decimals': 18,
        'reward_evidence': 'Worker log receipt for the Settled event; not independently verified on-chain by this dashboard.',
        'reward_value': 'Test-FLOP has no monetary value. Voucher campaign from block 448,897; no Mainnet forecast.',
        'totals': {'turns': len(turns), 'opened': sum(e['kind']=='opened' for e in events), 'settlements': len(settled),
            'errors': sum(e['kind']=='error' for e in events), 'gn': str(sum(int(e['gn']) for e in turns)),
            'paid_raw': str(total_raw), 'paid_flop': amount(total_raw),
            'gpu_energy_kwh': round((all_gpu['energy'] or 0)/1000, 6),
            'observed_worker_seconds': round(all_gpu['worker'] or 0), 'observed_seconds': round(all_gpu['observed'] or 0),
            'gpu_avg': round((all_gpu['total'] or 0)/all_gpu['n'], 2) if all_gpu['n'] else None, 'gpu_peak': all_gpu['peak']},
        'services': services, 'series': sorted(buckets.values(), key=lambda r:r['minute']),
        'events': events[:500], 'events_total': len(events), 'warning': ERROR,
        'session_evidence':session_evidence.read(Path(DB).with_name('session-activity-evidence.json'),address),
        'retention_days': 30, 'sampling_seconds': 2}
