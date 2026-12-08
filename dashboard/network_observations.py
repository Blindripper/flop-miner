"""Read-only community discovery context; no endpoint selection, signing or spending."""
import concurrent.futures
import datetime as dt
import json
import math
import time
import urllib.request
import urllib.error
import miner_runtime as runtime

SOURCES={
 'trackingport':('https://flop.trackingport.com/api/miners','network'),
 'live':('http://live.138-201-203-184.sslip.io/live','operator_fleet'),
 'flopmesh':('https://flopmesh.com/api/miners','operator_fleet'),
 'tensormesh':('https://edge-01.f.tensormesh.app/api/miners','operator_fleet'),
 'mintfleet':('https://flop.mintfleet.app/api/miners','operator_fleet')}

def rows(data):
    if isinstance(data,list):return [r for r in data if isinstance(r,dict)]
    if isinstance(data,dict):
        for key in ('miners','data','items','results','nodes'):
            found=rows(data.get(key))
            if found:return found
    return []

def number(value):
    if isinstance(value,bool):return None
    try:
        result=float(value)
        return result if math.isfinite(result) and result>=0 else None
    except (ValueError,TypeError):return None

def age(stamp,now):
    try:
        if isinstance(stamp,(int,float)):parsed=float(stamp)/(1000 if stamp>10**12 else 1)
        else:parsed=dt.datetime.fromisoformat(stamp.replace('Z','+00:00')).timestamp()
        return now-parsed
    except (TypeError,ValueError,AttributeError):return None

def summarize(name,data,own,now=None):
    now=time.time() if now is None else now
    if not isinstance(data,(dict,list)):raise ValueError('Invalid discovery document')
    label=data.get('network') if isinstance(data,dict) else None
    if label is not None and label not in ('testnet','flop-testnet'):raise ValueError('Wrong network')
    entries=rows(data)
    stamp=next((data.get(k) for k in ('updatedAt','updated','at','checked_at') if data.get(k)),None) if isinstance(data,dict) else None
    source_age=age(stamp,now)
    own_rows=[r for r in entries if r.get('miner',r.get('address'))==own]
    thresholds=[number(r.get('min_escrow_flop',r.get('minEscrowFlop'))) for r in entries]
    thresholds=[n for n in thresholds if n is not None]
    own_stats=None
    if own_rows:
        r=own_rows[0]
        own_stats={k:r.get(k) for k in ('status','settled24h','settled1h','lastSettledMin','waiting','open','outcomes24h')}
        success=number(r.get('successRate24h'))
        own_stats['success_rate_24h']=success if success is not None and success<=1 else None
    return {'name':name,'url':SOURCES[name][0],'scope':SOURCES[name][1],'available':True,
        'self_reported':True,'network_label_confirmed':label in ('testnet','flop-testnet'),
        'source_age_seconds':round(source_age,1) if source_age is not None else None,
        'fresh':source_age is not None and -30<=source_age<=600,
        'rows':len(entries),'own_listed':bool(own_rows) if SOURCES[name][1]=='network' else None,
        'own':own_stats,'minimum_escrow_range_flop':[min(thresholds),max(thresholds)] if thresholds else None,
        'note':'Community observations are not signed readiness, finalized receipts, or a profitability guarantee.'}

def fetch(url):
    request=urllib.request.Request(url,headers={'User-Agent':'FLOP-Control/2.0'})
    with urllib.request.urlopen(request,timeout=10) as response:
        raw=response.read(8000001)
        if len(raw)>8000000:raise ValueError('Oversized source')
        return json.loads(raw)

def collect(force=False):
    if runtime.read_json('admission-control.json',{}).get('enabled') is not True:return None
    now=time.time();previous=runtime.read_json('network-observations.json',{})
    if not force and 0<=now-previous.get('checked_epoch',0)<300:return previous
    own=runtime.read_json('public-account.json')['address'];values=runtime.configuration()
    def one(name):
        try:return summarize(name,fetch(SOURCES[name][0]),own,now)
        except Exception:return {'name':name,'url':SOURCES[name][0],'scope':SOURCES[name][1],
            'available':False,'fresh':False,'error':'Source unavailable or invalid; no zero result inferred.'}
    with concurrent.futures.ThreadPoolExecutor(max_workers=5) as pool:sources=list(pool.map(one,SOURCES))
    gateway={'confirmed':False,'own_listed':None}
    try:
        health=fetch('https://gateway.testnet.flop.network/health');identity=health.get('network',{})
        if (health.get('status')!='ok' or identity.get('expected_genesis_hash')!=runtime.GENESIS
                or identity.get('observed_genesis_hash')!=runtime.GENESIS):raise ValueError('Gateway identity')
        catalog=fetch('https://gateway.testnet.flop.network/v1/models');matching=[]
        for model in catalog.get('data',[]):
            if own in json.dumps(model.get('x-flop',{}).get('price_sources',[])):matching.append(model.get('id'))
        gateway={'confirmed':True,'own_listed':bool(matching),'listed_models':matching}
    except Exception:pass
    handshake={'alive':False,'ready_inferred':False}
    try:
        started=time.monotonic()
        request=urllib.request.Request('https://'+values['SESSION_PUBLIC_HOST']+'/session/info',headers={'User-Agent':'FLOP-Control/2.0'})
        try:response=urllib.request.urlopen(request,timeout=8)
        except urllib.error.HTTPError as error:response=error
        with response:
            handshake={'alive':response.code in (200,401) and bool(response.headers.get('x-flop-session-challenge')),
                'http_status':response.code,'challenge_present':bool(response.headers.get('x-flop-session-challenge')),
                'latency_ms':round((time.monotonic()-started)*1000),'ready_inferred':False}
    except Exception:pass
    result={'checked_at':runtime.utc(),'checked_epoch':now,'genesis':runtime.GENESIS,'address':own,
        'sources':sources,'gateway':gateway,'public_handshake':handshake,
        'notes':['Alive, signed readiness, gateway listing and actual settlement are separate checks.',
            'Fleet lists normally contain only that operator; absence there is not a fault.',
            'The 70% success threshold in the X post is an operator heuristic, not a protocol rule.']}
    runtime.persist('network-observations.json',result)
    return result
