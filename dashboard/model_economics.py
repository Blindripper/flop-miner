"""Own finalized earnings and measured GPU exposure, without token/euro assumptions."""
import datetime as dt
from decimal import Decimal
import hashlib
import json
from pathlib import Path
import sqlite3
import time
import miner_runtime as runtime

PERIOD=21600


def rate(value,seconds):
    return str(Decimal(value)*Decimal(3600)/Decimal(str(seconds))) if seconds>0 else None


def summarize(model,start,end,receipts,gpu):
    own=[r for r in receipts if r['model']==model and start<=r['time']<end]
    # Whole minute buckets only: no invented allocation across a model change.
    samples=[r for r in gpu if start<=r['minute'] and r['minute']+60<=end]
    worker=sum(r['worker'] or 0 for r in samples)
    observed=sum(r['observed'] or 0 for r in samples)
    energy=sum((r['energy'] or 0)*(r['worker'] or 0)/r['observed'] for r in samples if r['observed'])
    paid=sum(int(r['paid_raw']) for r in own);gn=sum(int(r['gn']) for r in own)
    duration=end-start
    observed_enough=(duration>=PERIOD-120 and worker>=3600 and observed>=duration*.9)
    verified_idle=(duration>=PERIOD and worker>=duration*.9 and observed>=duration*.9 and not own)
    return {'model_hash':model,'from':start,'to':end,'wall_seconds':duration,
        'worker_seconds':round(worker,3),'gpu_observed_seconds':round(observed,3),
        'coverage_ratio':round(observed/duration,4) if duration>0 else 0,
        'settlements':len(own),'confirmed_gn':str(gn),'confirmed_paid_raw':str(paid),
        'confirmed_native_fees_raw':None,'net_paid_raw':None,'net_comparable':False,
        'gn_per_worker_hour':rate(gn,worker),'paid_raw_per_worker_hour':rate(paid,worker),
        'estimated_worker_gpu_wh':round(energy,6),
        'gpu_wh_per_million_gn':str(Decimal(str(energy))*1000000/gn) if gn>0 else None,
        'verified_zero_work':verified_idle,
        'comparable':observed_enough and (len(own)>=3 or verified_idle)}


def preference(current,candidate):
    if not current.get('comparable') or not candidate.get('comparable'):return None
    # A complete, measured six-hour run with zero receipts is evidence, not a
    # missing sample. Do not divide by zero or require paid jobs from an idle run.
    if current.get('verified_zero_work') is True:
        if (candidate.get('settlements',0)>=3
                and Decimal(candidate.get('gn_per_worker_hour') or '0')>0
                and Decimal(candidate.get('paid_raw_per_worker_hour') or '0')>0
                and candidate.get('gpu_wh_per_million_gn') is not None):
            return {'candidate':candidate['model_hash'],'work_ratio':None,'fee_ratio':None,
                'basis':'Recovery from a complete, >=90% covered six-hour zero-work run to a current qualified profile with >=3 own finalized paid settlements; no invented percentage against zero.'}
        return None
    if any(Decimal(str(row.get(k) or 0))<=0 for row in (current,candidate)
           for k in ('gn_per_worker_hour','paid_raw_per_worker_hour')):return None
    work=Decimal(candidate['gn_per_worker_hour'])/Decimal(current['gn_per_worker_hour'])
    fees=Decimal(candidate['paid_raw_per_worker_hour'])/Decimal(current['paid_raw_per_worker_hour'])
    if work<1 or fees<1 or max(work,fees)<Decimal('1.25'):return None
    old_energy=current.get('gpu_wh_per_million_gn');new_energy=candidate.get('gpu_wh_per_million_gn')
    if old_energy is None or new_energy is None:return None
    if Decimal(new_energy)>Decimal(old_energy):return None
    return {'candidate':candidate['model_hash'],'work_ratio':str(work),'fee_ratio':str(fees),
        'basis':'Own finalized G_n and fees per measured worker hour; neither declines, one improves >=25%; GPU Wh/G_n does not worsen.'}


def profile_key(certificate):
    return hashlib.sha256(json.dumps({k:certificate.get(k) for k in
        ('model_hash','policy_hash','gpu_name','gpu_memory_mib','image_pins','env','execution')},sort_keys=True).encode()).hexdigest()


def collect(now=None):
    now=time.time() if now is None else now
    values=runtime.configuration();market=runtime.read_json('model-market.json',{})
    last=runtime.read_json('model-last-switch.json',{})
    registry=runtime.read_json('qualified-models.json',{})
    assert registry.get('genesis')==runtime.GENESIS
    current=values['MODEL_HASH'];address=runtime.read_json('public-account.json')['address']
    # The canonical cache already binds receipts to block, event, channel, miner and model.
    db=sqlite3.connect('file:'+str(runtime.ROOT/'model-market-cache.sqlite3')+'?mode=ro',uri=True)
    meta=json.loads(db.execute('SELECT body FROM metadata WHERE id=1').fetchone()[0])
    assert meta['genesis']==runtime.GENESIS
    receipts=[json.loads(r[0]) for r in db.execute('SELECT body FROM receipts WHERE time>=?',(now-86400,))]
    db.close()
    receipts=[r for r in receipts if r.get('miner')==address and r.get('self_trade') is False]
    db=sqlite3.connect('file:/opt/flop-control/testnet-statistics.sqlite3?mode=ro',uri=True)
    db.row_factory=sqlite3.Row
    assert db.execute('SELECT v FROM meta WHERE k="genesis"').fetchone()[0]==runtime.GENESIS
    gpu=[dict(r) for r in db.execute('SELECT * FROM gpu WHERE minute>=?',(now-86400,))]
    db.close()
    anchor=float(last.get('at',now))
    known=last.get('to')==current and last.get('state')=='backend_ready'
    intervals=[(current,max(now-PERIOD,anchor),now)] if known else []
    # The immediately preceding confirmed switch supplies a bounded historical baseline.
    previous=last.get('from')
    historical_profile_verified=False
    if known and previous in registry['models'] and anchor-PERIOD>=now-86400:
        intervals.append((previous,anchor-PERIOD,anchor))
        try:
            import model_recovery,model_switch
            fallback=runtime.read_json('model-switch-transaction.json',{}).get('fallback',{})
            original=model_recovery.validate(fallback).decode('utf-8')
            public={line.split('=',1)[0]:line.split('=',1)[1].strip().strip("'")
                    for line in original.splitlines() if '=' in line and line.split('=',1)[0] in model_switch.FIELDS}
            historical_profile_verified=(fallback.get('model_hash')==previous and
                all(str(registry['models'][previous].get('env',{}).get(k,''))==str(public.get(k,'')) for k in model_switch.FIELDS))
        except (OSError,ValueError,RuntimeError):pass
    observations=[]
    for model,start,end in intervals:
        cert=registry['models'].get(model,{})
        row=summarize(model,start,end,receipts,gpu)
        row['profile_key']=profile_key(cert)
        row['certificate_current']=cert.get('image_pins')==runtime.read_json('reviewed-pins.json') and cert.get('preflight',{}).get('passed') is True
        row['historical_profile_verified']=model==current or historical_profile_verified
        row['comparable']=row['comparable'] and row['certificate_current'] and row['historical_profile_verified']
        observations.append(row)
    fresh=(market.get('genesis')==runtime.GENESIS and market.get('complete_24h') is True
        and market.get('gateway_healthy') is True and -30<=now-market.get('checked_epoch',0)<=900
        and meta.get('through',-1)>=market.get('block',0))
    active=next((x for x in observations if x['model_hash']==current),None)
    recommendation=None
    if fresh and active:
        for candidate in observations:
            if candidate['model_hash']!=current:
                result=preference(active,candidate)
                if result:recommendation=result;break
    # Gross receipts cannot authorize a "profitable" switch after the operator's
    # 1 Dec loss-protection instruction. Fee attribution is not yet in this cache.
    net_hold=(runtime.ROOT/'docker-compose.fee-guard.yml').exists()
    if net_hold:recommendation=None
    return {'network':'testnet','genesis':runtime.GENESIS,'checked_at':runtime.utc(),'checked_epoch':now,
        'period_seconds':PERIOD,'current_model':current,'market_fresh_complete':fresh,'observations':observations,
        'recommendation':recommendation,'last_switch_at':anchor,
        'economic_hold':'net_fee_evidence_missing' if net_hold else None,
        'market_models':[{k:m.get(k) for k in ('hash','name','gpu_support','providers','epoch_price_raw','demand')} for m in market.get('models',[])],
        'limitations':['GPU energy only; CPU/system consumption and electricity tariff are unknown.',
            'Paid receipts are gross. Native inclusion fees are not yet attributed; no confirmed net-profit comparison is available.',
            'No euro valuation or conversion between work credits and Test-FLOP fees is assumed.',
            'Historical and current windows differ in market demand; these are measurements, not guaranteed future revenue.',
            'No own observation or missing evidence means unknown, never zero earnings.']}


def save_report(report):
    directory=runtime.ROOT/'economics-reviews';directory.mkdir(mode=0o700,exist_ok=True)
    name=dt.datetime.fromtimestamp(report['checked_epoch'],dt.timezone.utc).strftime('%Y%m%dT%H%M%SZ')+'-'+str(time.time_ns())+'.json'
    path=directory/name;path.write_text(json.dumps(report,indent=2,ensure_ascii=False));path.chmod(0o600)
    runtime.persist('economics-latest.json',{**report,'report_path':str(path)})
    return path
