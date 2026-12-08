"""Independent, read-only server voucher accounting at the private finalized RPC."""
import datetime as dt
from contextlib import closing
import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import threading
import time

GENESIS='0x918abd58fb16306b30ef3886514cfaebffecb4de43e82b6f8ec4795c43cfd800'
DIRECTORY=Path('/var/lib/flop-control')
SCRIPT=Path(__file__).with_name('voucher-read.cjs')
LOCK=threading.Lock()
RUNNING=False
ADDRESS=None
SOURCES={'Agent','MinerBlockReward','MinerInferenceFee'}
DAY_MS=24*60*60*1000
EARNINGS_DB='earnings-24h.sqlite3'
EARNINGS_FAILED=False

def utc():return dt.datetime.now(dt.timezone.utc).isoformat()

def amount(v):
    if not isinstance(v,str) or not re.fullmatch(r'0|[1-9][0-9]*',v):raise ValueError('Invalid voucher amount')
    n=int(v)
    if n>=2**128:raise ValueError('Voucher amount exceeds u128')
    return n

def read_state(directory=DIRECTORY):
    try:return json.loads((directory/'vouchers.json').read_text(encoding='utf-8'))
    except (OSError,ValueError):return {}

def save_state(value,directory=DIRECTORY):
    path=directory/'vouchers.json';tmp=directory/'vouchers.next.json'
    tmp.write_text(json.dumps(value,ensure_ascii=False),encoding='utf-8');tmp.chmod(0o600);tmp.replace(path)

def checkpoint(directory=DIRECTORY):
    path=directory/'voucher-ledger.sqlite3'
    if not path.exists():return {}
    with closing(sqlite3.connect(path)) as db:return dict(db.execute('select key,value from meta'))

def apply_batch(value,directory=DIRECTORY):
    """Commit a complete contiguous finalized chunk and exact lifetime issuance totals."""
    if value.get('schema')!=1 or value.get('genesis')!=GENESIS:raise ValueError('Wrong voucher identity')
    instruments=value['instruments']
    if len(instruments)!=3 or {x['source'] for x in instruments}!=SOURCES:raise ValueError('Incomplete instruments')
    ids={x['id'] for x in instruments}
    if len(ids)!=3 or len({x['atomic_unit'] for x in instruments})!=1 or value['chain_decimals']!=18:raise ValueError('Voucher unit mismatch')
    for row in instruments:amount(row['balance_raw'])
    directory.mkdir(parents=True,exist_ok=True)
    path=directory/'voucher-ledger.sqlite3'
    with closing(sqlite3.connect(path)) as db, db:
        db.execute('create table if not exists meta(key text primary key,value text not null)')
        db.execute('create table if not exists issuance(block integer not null,hash text not null,event_index integer not null,instrument text not null,units text not null,primary key(hash,event_index))')
        meta=dict(db.execute('select key,value from meta'))
        identity={k:str(value[k]) for k in ['genesis','address','campaign','cutoff']}
        if meta and any(meta.get(k)!=v for k,v in identity.items()):raise ValueError('Voucher cache identity changed')
        expected=int(meta['through'])+1 if 'through' in meta else value['cutoff']
        if value['from']!=expected or value['through']<expected-1 or value['through']>value['head']:raise ValueError('Voucher scan gap')
        for event in value['events']:
            if event['instrument'] not in ids or not expected<=event['block']<=value['through'] or not re.fullmatch(r'0x[0-9a-f]{64}',event['block_hash']) or type(event['event_index']) is not int or event['event_index']<0:raise ValueError('Invalid voucher event')
            units=str(amount(event['units_raw']))
            prior=db.execute('select block,instrument,units from issuance where hash=? and event_index=?',(event['block_hash'],event['event_index'])).fetchone()
            if prior and prior!=(event['block'],event['instrument'],units):raise ValueError('Conflicting voucher event')
            db.execute('insert or ignore into issuance values(?,?,?,?,?)',(event['block'],event['block_hash'],event['event_index'],event['instrument'],units))
        for k,v in {**identity,'through':str(value['through']),'through_hash':value['through_hash']}.items():db.execute('insert or replace into meta values(?,?)',(k,v))
        totals={key:0 for key in ids}
        for key,units in db.execute('select instrument,units from issuance'):totals[key]+=int(units)
        rows=[{**x,'earned_raw':str(totals[x['id']])} for x in instruments]
    path.chmod(0o600)
    current=value.get('rpc_current',True) is True
    complete=value['through']==value['head']
    result={k:value[k] for k in ['genesis','address','campaign','cutoff','active','activated_at','expires_at','head','head_hash','checked_at','runtime']}
    result.update(network='testnet',source='Eigener privater RPC · finalisierte ledger.Issued-Ereignisse',decimals=18,instruments=rows,total_earned_raw=str(sum(totals.values())),total_held_raw=str(sum(amount(x['balance_raw']) for x in rows)),complete=complete,through_block=value['through'],remaining_blocks=value['head']-value['through'],stale=not current,error=None if current else 'The private RPC is catching up. The voucher snapshot is historical.')
    save_state(result,directory);return result

def update_once(address,directory=DIRECTORY,limit=512):
    meta=checkpoint(directory);request={'address':address,'limit':limit}
    if meta:
        if meta.get('genesis')!=GENESIS or meta.get('address')!=address:raise ValueError('Wrong cached wallet')
        request.update(from_=int(meta['through'])+1,checkpoint={'block':int(meta['through']),'hash':meta['through_hash']})
        request['from']=request.pop('from_')
    p=subprocess.run(['node',str(SCRIPT)],input=json.dumps(request),capture_output=True,text=True,timeout=90)
    if p.returncode:raise RuntimeError('Voucher data at the private RPC is currently unconfirmed.')
    return apply_batch(json.loads(p.stdout),directory)

def loop(address):
    limit=512
    while True:
        try:
            value=update_once(address,limit=limit);delay=30 if value['complete'] else 1
            limit=min(512,limit*2)
        except (OSError,ValueError,TypeError,KeyError,RuntimeError,sqlite3.Error,subprocess.TimeoutExpired):
            limit=max(32,limit//4)
            value=read_state();value.update(error='Voucher read unconfirmed; retaining the last verified snapshot.',stale=True,last_attempt_at=utc())
            try:save_state(value)
            except OSError:pass
            delay=30
        time.sleep(delay)

def earnings_checkpoint(directory):
    path=directory/EARNINGS_DB
    if not path.exists():return {}
    with closing(sqlite3.connect(path)) as db:
        if not db.execute("select 1 from sqlite_master where type='table' and name='meta'").fetchone():return {}
        return dict(db.execute('select key,value from meta'))

def apply_earnings_batch(value,directory=DIRECTORY):
    """Keep finalized receipts and the rolling scan checkpoint in one transaction."""
    identity={key:value[key] for key in ('genesis','address','campaign')}
    start,through,head,end=(value[key] for key in ('from','through','head','as_of_ms'))
    block_hash=value['through_hash']
    if (value.get('schema')!=1 or identity['genesis']!=GENESIS
            or any(type(n) is not int for n in (start,through,head,end))
            or not 1<=start<=through+1<=head+1 or end<=DAY_MS
            or not re.fullmatch(r'0x[0-9a-f]{64}',block_hash)):
        raise ValueError('Invalid earnings coverage')
    directory.mkdir(parents=True,exist_ok=True)
    path=directory/EARNINGS_DB
    with closing(sqlite3.connect(path)) as db,db:
        path.chmod(0o600)
        db.execute('begin immediate')
        db.execute('create table if not exists meta(key text primary key,value text not null)')
        db.execute('create table if not exists receipts(hash text,event_index integer,at_ms integer,kind text,units text,primary key(hash,event_index))')
        db.execute('create index if not exists receipt_time on receipts(at_ms)')
        previous=dict(db.execute('select key,value from meta'))
        if previous and (any(previous[key]!=item for key,item in identity.items())
                         or start!=int(previous['through'])+1 or end<int(previous['as_of_ms'])):
            raise ValueError('Earnings scan gap or identity changed')
        for row in value['rows']:
            stamp,index,block=row['at_ms'],row['event_index'],row['block']
            if (any(type(n) is not int for n in (stamp,index,block))
                    or not 0<stamp<=end or index<0 or not start<=block<=through
                    or not re.fullmatch(r'0x[0-9a-f]{64}',row['block_hash'])):
                raise ValueError('Invalid earnings receipt')
            kind,units=('voucher',row['units_raw']) if 'instrument' in row else ('flop',row['paid_raw'])
            if stamp>=end-DAY_MS:
                db.execute('insert into receipts values(?,?,?,?,?)',(row['block_hash'],index,stamp,kind,str(amount(units))))
        db.execute('delete from receipts where at_ms<?',(end-DAY_MS,))
        db.executemany('insert or replace into meta values(?,?)',
                       {**identity,'through':str(through),'through_hash':block_hash,'head':str(head),'as_of_ms':str(end)}.items())
    return through==head

def read_earnings(address,directory=DIRECTORY,now_ms=None):
    try:
        path=directory/EARNINGS_DB
        if not path.exists():return {'complete':False}
        with closing(sqlite3.connect(path,timeout=0.25)) as db:
            db.execute('begin')
            meta=dict(db.execute('select key,value from meta'))
            if meta.get('address')!=address or meta.get('genesis')!=GENESIS:return {'complete':False}
            head,through,end=(int(meta[key]) for key in ('head','through','as_of_ms'))
            if through!=head:return {'complete':False,'remaining_blocks':head-through}
            amounts={'flop':0,'voucher':0}
            for kind,units in db.execute('select kind,units from receipts where at_ms between ? and ?',(end-DAY_MS,end)):
                amounts[kind]+=int(units)
            totals={kind:str(units) for kind,units in amounts.items()}
    except sqlite3.Error:
        return {'complete':False}
    age=(int(time.time()*1000) if now_ms is None else now_ms)-end
    return {'complete':True,'stale':EARNINGS_FAILED or not -15000<=age<=120000,
            'as_of_ms':end,'flop_raw':totals['flop'],'voucher_raw':totals['voucher']}

def earnings_loop(address):
    global EARNINGS_FAILED
    limit=2048
    while True:
        try:
            meta=earnings_checkpoint(DIRECTORY)
            request={'mode':'earnings','address':address,'limit':limit}
            if meta:
                if meta['address']!=address or meta['genesis']!=GENESIS:raise ValueError('Wrong earnings wallet')
                request.update({'from':int(meta['through'])+1,'checkpoint':{'block':int(meta['through']),'hash':meta['through_hash']}})
            p=subprocess.run(['node',str(SCRIPT)],input=json.dumps(request),capture_output=True,text=True,timeout=90)
            if p.returncode:raise RuntimeError('24-hour earnings not confirmed')
            value=json.loads(p.stdout)
            if value.get('address')!=address:raise ValueError('Wrong earnings wallet')
            complete=apply_earnings_batch(value)
            EARNINGS_FAILED=False
            limit=min(2048,limit*2)
            delay=30 if complete else 1
        except (OSError,ValueError,TypeError,KeyError,RuntimeError,sqlite3.Error,subprocess.TimeoutExpired):
            EARNINGS_FAILED=True
            limit=max(32,limit//2)
            delay=30
        time.sleep(delay)

def snapshot(address):
    global RUNNING,ADDRESS
    if not isinstance(address,str) or not re.fullmatch(r'[1-9A-HJ-NP-Za-km-z]{46,49}',address):return {'error':'Voucher address unconfirmed.','complete':False}
    with LOCK:
        if not RUNNING:
            ADDRESS=address;RUNNING=True;threading.Thread(target=loop,args=(address,),daemon=True,name='voucher-reader').start()
            threading.Thread(target=earnings_loop,args=(address,),daemon=True,name='earnings-24h').start()
    if address!=ADDRESS:return {'error':'Voucher address changed; a controlled restart is required.','complete':False}
    value=read_state()
    if value.get('address')!=address:value={'address':address,'complete':False,'status':'Synchronisierung startet','instruments':[]}
    try:age=time.time()-dt.datetime.fromisoformat(value['checked_at']).timestamp()
    except (KeyError,ValueError,TypeError):age=1000
    return {**value,'stale':value.get('stale',False) or not -15<=age<=120,'earnings_24h':read_earnings(address)}
