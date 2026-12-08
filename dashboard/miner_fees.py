"""Persist actual native fees of finalized, miner-signed account transactions.

Coverage is the current account nonce sequence, not a balance-delta estimate.
Incoming transfers, escrow, stake, projected fees and energy are never summed.
"""
import datetime as dt
from contextlib import closing
import json,os,re,sqlite3,subprocess,threading,time
from pathlib import Path

GENESIS='0x918abd58fb16306b30ef3886514cfaebffecb4de43e82b6f8ec4795c43cfd800'
DIRECTORY=Path('/var/lib/flop-control')
SCRIPT=Path(__file__).with_name('miner-fee-read.cjs')
LOCK=threading.Lock()
RUNNING_ADDRESS=None
HASH=re.compile(r'^0x[0-9a-f]{64}$')
PROGRESS_WINDOW_MS=24*60*60*1000

def utc():return dt.datetime.now(dt.timezone.utc).isoformat()
def uint(n):return type(n) is int and n>=0
def amount(value):
    if not isinstance(value,str) or not re.fullmatch(r'0|[1-9][0-9]*',value) or int(value)>=2**128:raise ValueError('Invalid native fee')
    return int(value)
def read_state(directory=DIRECTORY):
    try:return json.loads((directory/'miner-fees.json').read_text(encoding='utf-8'))
    except (OSError,ValueError):return {}
def save_state(value,directory=DIRECTORY):
    directory.mkdir(parents=True,exist_ok=True)
    target=directory/'miner-fees.json';temporary=directory/'miner-fees.next.json'
    temporary.write_text(json.dumps(value,ensure_ascii=False),encoding='utf-8');temporary.chmod(0o600);temporary.replace(target)
def checkpoint(directory=DIRECTORY):
    path=directory/'miner-fee-ledger.sqlite3'
    if not path.exists():return {}
    with closing(sqlite3.connect(path)) as db:return dict(db.execute('select key,value from meta'))
def validate_binding(row):
    if row.get('association_schema') is None:return
    if row['association_schema']!=1 or row.get('channel') is not None and not HASH.fullmatch(str(row['channel'])):raise ValueError('Invalid fee channel')
    if row.get('turn') is not None and (not uint(row['turn']) or row['turn']>=2**32):raise ValueError('Invalid fee turn')
    if row.get('settlement') is not None:
        if not row.get('channel') or not row['success']:raise ValueError('Unproven settlement')
        amount(row['settlement']['paid_raw']);amount(row['settlement']['gn'])

def recent_progress(progress,cutoff):
    return {**progress,'channels':[row for row in progress.get('channels',[])
                                   if uint(row.get('opened_at_ms')) and row['opened_at_ms']>=cutoff]} if progress else {}

def progress_snapshot(value,previous):
    cutoff=int(time.time()*1000)-PROGRESS_WINDOW_MS
    rows=value.get('order_progress')
    if not isinstance(rows,list) or len(rows)>24:
        return recent_progress(previous,cutoff)
    head=value['head']
    outcomes={r['id']:r['outcome'] for r in previous.get('channels',[]) if r.get('outcome')}
    verified=[]
    try:
        for row in rows:
            channel=row['id']
            if (not HASH.fullmatch(channel) or not uint(row['opened']) or not uint(row['deadline'])
                    or not 0<row['opened']<=head or row['deadline']<row['opened']
                    or row['state'] not in ('Open','PendingAck','Expired','Settling','Closed','Disputed')
                    or row['reserved_until'] is not None and (not uint(row['reserved_until']) or row['reserved_until']<=head)):
                raise ValueError('Invalid progress channel')
            amount(row['escrow_raw'])
            if not uint(row.get('opened_at_ms')) or row['opened_at_ms']<cutoff:
                continue
            public={key:row[key] for key in ('id','opened','opened_at_ms','deadline','state','escrow_raw','reserved_until')}
            if row.get('timeout_candidate') is True and row['state']=='Expired' and row['deadline']<head:
                # This timeout returns escrow to the buyer. It credits the miner zero.
                public['refund_unfunded']=True
            if row['state']=='Expired' and row.get('stop_reason') in ('reservation','dispute','forward','work','expired_without_work'):
                public['stop_reason']=row['stop_reason']
            timeout=row.get('timeout_at')
            if (row['state']=='Expired' and isinstance(timeout,dict) and timeout.get('block')==row['deadline']+1
                    and timeout['block']<=head and uint(timeout.get('time')) and timeout['time']>0):
                public['timeout_at']={'block':timeout['block'],'time':timeout['time']}
            outcome=row.get('outcome') or outcomes.get(channel)
            if outcome and row['state']=='Closed':
                if outcome['id']!=channel or not uint(outcome['head']) or outcome['head']>head:
                    raise ValueError('Invalid progress outcome')
                if outcome['state'] in ('Settled','TimedOutRefunded'):
                    if not uint(outcome['block']) or not row['opened']<=outcome['block']<=outcome['head'] or not all(HASH.fullmatch(outcome[k]) for k in ('hash','tx')):
                        raise ValueError('Unverified progress close')
                    paid=amount(outcome['paid_raw'])
                    if outcome['state']=='TimedOutRefunded' and paid!=0:raise ValueError('Invalid progress refund')
                    public['outcome']={key:outcome[key] for key in ('id','head','block','hash','tx','state','time','paid_raw')}
                elif outcome['state']=='Closed':
                    public['outcome']={key:outcome[key] for key in ('id','head','state')}
            verified.append(public)
    except (AttributeError,KeyError,TypeError,ValueError):
        return recent_progress(previous,cutoff)
    return {'head':head,'checked_at':value['checked_at'],'channels':verified}

def publish(value,all_rows,directory):
    total=sum(amount(r['fee_raw']) for r in all_rows);end=len(all_rows);target=value['head_nonce']
    public_fields=['nonce','block','tx','call','fee_raw','success','time','association_schema','channel','turn','settlement']
    result={'schema':1,'network':'testnet','genesis':GENESIS,'address':value['address'],'decimals':18,'checked_at':value['checked_at'],
            'total_raw':str(total),'transactions':end,'failed_transactions':sum(not r['success'] for r in all_rows),
            'complete':end==target,'remaining_transactions':target-end,'head':value['head'],'head_hash':value['head_hash'],
            'first_block':all_rows[0]['block'] if all_rows else None,'first_at':all_rows[0]['time'] if all_rows else None,
            'scope':'finalized_miner_signed_current_nonce_sequence','source':'transactionPayment.TransactionFeePaid',
            'stale':False,'error':None,'recent':list(reversed(all_rows[-8:])),
            'associations_complete':all(r.get('association_schema')==1 for r in all_rows),
            'records_complete':len(all_rows)<=2000,'records':[{k:r[k] for k in public_fields if k in r} for r in all_rows[-2000:]]}
    prior=read_state(directory)
    same_wallet=prior.get('address')==value['address'] and prior.get('genesis')==GENESIS
    progress=progress_snapshot(value,prior.get('order_progress',{}) if same_wallet else {})
    if progress:result['order_progress']=progress
    outcomes=dict(prior.get('channel_outcomes',{})) if prior.get('address')==value['address'] and prior.get('genesis')==GENESIS else {}
    for row in value.get('outcomes',[]):
        if not HASH.fullmatch(str(row.get('id'))) or row.get('head')!=value['head']:raise ValueError('Invalid outcome identity')
        if row.get('state') in ('Settled','TimedOutRefunded'):
            if not uint(row.get('block')) or row['block']>row['head'] or not all(HASH.fullmatch(str(row.get(k))) for k in ('hash','tx')):raise ValueError('Invalid closure proof')
            amount(row['paid_raw'])
            if row['state']=='TimedOutRefunded' and row['paid_raw']!='0':raise ValueError('Invalid refund')
        outcomes[row['id']]=row
    visible={r.get('channel') for r in result['records']}
    result['channel_outcomes']={k:v for k,v in outcomes.items() if k in visible}
    # Keep third-party closes after their activity rows roll out of the web view.
    external=dict(prior.get('external_session_payouts',{})) if prior.get('address')==value['address'] and prior.get('genesis')==GENESIS else {}
    external.update({k:v['paid_raw'] for k,v in outcomes.items() if v.get('state')=='Settled'})
    result['external_session_payouts']=external
    anchor_file=directory/'session-period.json'
    anchor=json.loads(anchor_file.read_text()) if anchor_file.exists() else None
    if not anchor and prior.get('reporting_period'):raise ValueError('Missing statistics start')
    if anchor and (anchor.get('address')!=value['address'] or anchor.get('genesis')!=GENESIS or not uint(anchor.get('head')) or
                   not HASH.fullmatch(str(anchor.get('hash'))) or anchor['head']>value['head'] or not anchor.get('start_at')):
        raise ValueError('Invalid statistics start')
    after=anchor['head'] if anchor else -1
    period_rows=[r for r in all_rows if r['block']>after]
    same_period=anchor and prior.get('address')==value['address'] and prior.get('reporting_period',{}).get('hash')==anchor['hash']
    payouts=dict(prior.get('period_external_payouts',{})) if same_period else {} if anchor else dict(external)
    payouts.update({k:v['paid_raw'] for k,v in outcomes.items() if v.get('state')=='Settled' and v['block']>after})
    if anchor:result['period_external_payouts']=dict(payouts)
    charges={}
    for row in period_rows:
        channel=row.get('channel')
        if not channel:continue
        charges[channel]=charges.get(channel,0)+amount(row['fee_raw'])
        if row.get('settlement'):payouts[channel]=row['settlement']['paid_raw']
    result['session_surplus']={'schema':1,'address':value['address'],'genesis':GENESIS,
        'complete':result['complete'] and result['associations_complete'],'nonce':end,
        'head':value['head'],'hash':value['head_hash'],'checked_at':value['checked_at'],
        'gross_raw':str(sum(amount(v) for v in payouts.values())),'fees_raw':str(sum(charges.values())),
        'channel_fees':{k:str(v) for k,v in charges.items()}}
    # Permissionless timeouts currently pay the submitter nothing and charge a fee.
    # This list is authorization to spend, not an inventory of expired channels.
    result['session_surplus']['expired_channels']=[]
    if anchor:
        result['reporting_period']={**anchor,'gross_raw':result['session_surplus']['gross_raw'],
            'total_raw':str(sum(amount(r['fee_raw']) for r in period_rows)),'transactions':len(period_rows),
            'failed_transactions':sum(not r['success'] for r in period_rows),'recent':list(reversed(period_rows[-8:]))}
        result['session_surplus']['after_block']=after
    save_state(result,directory);return result

def outcome_candidates(state):
    rows=state.get('records',[])
    paid={r.get('channel') for r in rows if r.get('settlement')}
    known=state.get('channel_outcomes',{})
    ids={r['channel'] for r in rows if r.get('channel') and r.get('association_schema')==1}
    pending=[k for k in ids-paid if known.get(k,{}).get('state') not in ('Settled','TimedOutRefunded')]
    return sorted(pending,key=lambda k:(known.get(k,{}).get('head',-1),k))[:8]
def apply_batch(value,directory=DIRECTORY):
    if value.get('schema')!=1 or value.get('network')!='testnet' or value.get('genesis')!=GENESIS or value.get('decimals')!=18:raise ValueError('Wrong fee identity')
    address=value.get('address')
    if not isinstance(address,str) or not re.fullmatch(r'[1-9A-HJ-NP-Za-km-z]{46,49}',address):raise ValueError('Invalid miner address')
    start,end,target,head=[value.get(k) for k in ['from_nonce','to_nonce','head_nonce','head']]
    if not all(uint(n) for n in [start,end,target,head]) or not start<=end<=target or end-start>64 or not HASH.fullmatch(str(value.get('head_hash',''))):raise ValueError('Invalid fee coverage')
    records=value.get('records')
    if not isinstance(records,list) or len(records)!=end-start:raise ValueError('Incomplete miner fees')
    records=sorted(records,key=lambda r:r.get('nonce',-1));seen=set()
    for index,row in enumerate(records):
        if (row.get('nonce')!=start+index or not uint(row.get('block')) or not 1<=row['block']<=head or not uint(row.get('index'))
            or not HASH.fullmatch(str(row.get('hash',''))) or not HASH.fullmatch(str(row.get('tx',''))) or row['tx'] in seen
            or type(row.get('success')) is not bool or not isinstance(row.get('call'),str) or not isinstance(row.get('time'),str)):
            raise ValueError('Invalid fee receipt')
        amount(row.get('fee_raw'));validate_binding(row);seen.add(row['tx'])
    directory.mkdir(parents=True,exist_ok=True);path=directory/'miner-fee-ledger.sqlite3'
    with closing(sqlite3.connect(path)) as db,db:
        db.execute('create table if not exists meta(key text primary key,value text not null)')
        db.execute('create table if not exists fees(nonce integer primary key,tx text unique not null,body text not null)')
        meta=dict(db.execute('select key,value from meta'))
        if meta and (meta.get('genesis')!=GENESIS or meta.get('address')!=address):raise ValueError('Fee wallet changed')
        expected=int(meta.get('next_nonce','0'))
        if start!=expected:raise ValueError('Fee history gap or replay')
        for row in records:db.execute('insert into fees values(?,?,?)',(row['nonce'],row['tx'],json.dumps(row)))
        for k,v in {'genesis':GENESIS,'address':address,'next_nonce':str(end),'head':str(head),'head_hash':value['head_hash']}.items():db.execute('insert or replace into meta values(?,?)',(k,v))
        all_rows=[json.loads(r[0]) for r in db.execute('select body from fees order by nonce')]
        if len(all_rows)!=end or any(r['nonce']!=i for i,r in enumerate(all_rows)):raise ValueError('Stored fee sequence is incomplete')
    path.chmod(0o600)
    return publish(value,all_rows,directory)
def apply_enrichment(value,directory=DIRECTORY):
    if value.get('mode')!='enrichment' or value.get('genesis')!=GENESIS or value.get('network')!='testnet':raise ValueError('Wrong enrichment identity')
    records=value.get('records')
    if not isinstance(records,list) or not 1<=len(records)<=64:raise ValueError('Invalid enrichment batch')
    with closing(sqlite3.connect(directory/'miner-fee-ledger.sqlite3')) as db,db:
        meta=dict(db.execute('select key,value from meta'))
        if meta.get('address')!=value.get('address') or meta.get('genesis')!=GENESIS:raise ValueError('Foreign fee enrichment')
        for row in records:
            validate_binding(row)
            if row.get('association_schema')!=1:raise ValueError('Missing association evidence')
            stored=db.execute('select body from fees where nonce=?',(row['nonce'],)).fetchone()
            if not stored:raise ValueError('Unknown fee transaction')
            old=json.loads(stored[0])
            if any(row.get(k)!=old.get(k) for k in ['block','hash','index','tx','fee_raw','success','call','time']):raise ValueError('Immutable fee evidence changed')
            old.update({k:row.get(k) for k in ['association_schema','channel','turn','settlement']})
            db.execute('update fees set body=? where nonce=?',(json.dumps(old),row['nonce']))
        all_rows=[json.loads(r[0]) for r in db.execute('select body from fees order by nonce')]
    return publish(value,all_rows,directory)
def update_once(address,directory=DIRECTORY):
    meta=checkpoint(directory);request={'address':address,'from_nonce':0}
    previous=read_state(directory)
    same_wallet=previous.get('address')==address and previous.get('genesis')==GENESIS
    progress=previous.get('order_progress',{}) if same_wallet else {}
    channels=progress.get('channels',[])
    request['order_progress']={'bootstrap':not progress,'previous_head':progress.get('head'),
                               'tracked':[r['id'] for r in channels],
                               'confirmed':[r['id'] for r in channels if r.get('outcome')],
                               'opening_times':{r['id']:{'block':r['opened'],'time':r['opened_at_ms']}
                                                for r in channels if 'opened_at_ms' in r},
                               'timeout_times':{r['id']:r['timeout_at'] for r in channels if r.get('timeout_at')}}
    if meta:
        if meta.get('genesis')!=GENESIS or meta.get('address')!=address:raise ValueError('Wrong cached fee account')
        request.update(from_nonce=int(meta['next_nonce']),checkpoint={'block':int(meta['head']),'hash':meta['head_hash']})
        with closing(sqlite3.connect(directory/'miner-fee-ledger.sqlite3')) as db:
            missing=[json.loads(r[0]) for r in db.execute('select body from fees order by nonce') if json.loads(r[0]).get('association_schema')!=1][:64]
        if missing:request['enrich_records']=missing
        if same_wallet:
            request['outcome_channels']=outcome_candidates(previous)
    p=subprocess.run(['node',str(SCRIPT)],input=json.dumps(request),text=True,capture_output=True,timeout=115)
    if p.returncode:raise RuntimeError('Miner fees unconfirmed')
    value=json.loads(p.stdout)
    return apply_enrichment(value,directory) if value.get('mode')=='enrichment' else apply_batch(value,directory)
def loop(address):
    while True:
        try:value=update_once(address);delay=45 if value['complete'] and value['associations_complete'] else 1
        except (OSError,ValueError,TypeError,KeyError,RuntimeError,sqlite3.Error,subprocess.TimeoutExpired):
            value=read_state()
            if value.get('address')==address:
                if 'order_progress' in value:
                    value['order_progress']=recent_progress(value['order_progress'],int(time.time()*1000)-PROGRESS_WINDOW_MS)
                value.update(stale=True,error='Fee reconciliation unavailable. The most recent verified snapshot is retained.',last_attempt_at=utc())
                try:save_state(value)
                except OSError:pass
            delay=30
        time.sleep(delay)
def snapshot(address):
    global RUNNING_ADDRESS
    if not isinstance(address,str) or not re.fullmatch(r'[1-9A-HJ-NP-Za-km-z]{46,49}',address):return {'complete':False,'error':'Miner address unavailable.'}
    with LOCK:
        if RUNNING_ADDRESS is None:
            RUNNING_ADDRESS=address;threading.Thread(target=loop,args=(address,),daemon=True,name='miner-fees').start()
        elif RUNNING_ADDRESS!=address:return {'complete':False,'error':'Miner address changed. Fee reconciliation is blocked.'}
    value=read_state()
    if value.get('address')!=address or value.get('genesis')!=GENESIS:return {'complete':False,'error':'Collecting verified miner fees.'}
    return value

if __name__=='__main__':
    import sys
    if sys.argv[1:]!=['--session-surplus']:raise SystemExit(2)
    state=read_state()
    if state.get('stale') or not state.get('session_surplus',{}).get('complete'):raise SystemExit(1)
    print(json.dumps(state['session_surplus']))
