"""Discover Testnet models and rank independently verified, settled compute."""
import concurrent.futures
from decimal import Decimal
import json
import statistics
import subprocess
import time
import urllib.request
import miner_runtime as runtime
import rpc_config
from market_cache import MarketCache

INTERVAL=300
MANIFEST='https://flop.network/releases.json'
GATEWAY='https://gateway.testnet.flop.network'
UNIT=10**18
PAYOUT_STEP=UNIT//10
PAYOUT_CAP=100*UNIT
# Candidate comparison assumes the current Testnet miner share of 85%.
DISCOUNT_LOW=935*UNIT//100
DISCOUNT_HIGH=102*UNIT//10


class MarketReadError(RuntimeError):
    def __init__(self, returncode):
        self.reason={75:'rpc_not_current',124:'reader_timeout'}.get(returncode,'reader_failed')
        super().__init__(self.reason)


def fetch(url):
    request=urllib.request.Request(url,headers={'User-Agent':'FLOP-Control/2.0'})
    with urllib.request.urlopen(request,timeout=20) as response:
        if int(response.headers.get('Content-Length',0))>8000000:raise ValueError('Response too large')
        data=response.read(8000001)
        if len(data)>8000000:raise ValueError('Response too large')
        return json.loads(data)


def amount(raw):
    whole,fraction=divmod(int(raw),10**18)
    tail=str(fraction).zfill(18).rstrip('0')
    return str(whole)+('.'+tail if tail else '')


def aggregate(records,models,now=None,own=None):
    now=now if now is not None else time.time()
    result={m['hash']:{'1h':{'settlements':0,'gn':'0','paid_raw':'0'},'24h':{'settlements':0,'gn':'0','paid_raw':'0'},
                        'buyers':set(),'sellers':set(),'prices':[],
                        'peer_payouts':[],'recent_miners':set(),'discount_buyers':set(),'own_1h':0,
                        'own_24h':0,'recent_discount':0} for m in models}
    seen=set()
    for row in records:
        key=row.get('id');model=row.get('model')
        if not key or key in seen or model not in result:continue
        seen.add(key)
        if row.get('self_trade') or row.get('agent')==row.get('miner'):continue
        stamp=row.get('time')
        if not isinstance(stamp,(int,float)) or not now-86400<=stamp<=now:continue
        gn,paid=int(row['gn']),int(row['paid_raw'])
        if gn<=0 or paid<0 or gn>=2**128 or paid>=2**128:continue
        item=result[model]
        item['buyers'].add(row['agent']);item['sellers'].add(row['miner'])
        item['prices'].append(Decimal(paid)/Decimal(gn))
        if row['miner']==own:
            item['own_24h']+=1
        if stamp>=now-3600:
            if row['miner']==own:
                item['own_1h']+=1
            else:
                item['peer_payouts'].append(paid)
                item['recent_miners'].add(row['miner'])
                if DISCOUNT_LOW<=paid<DISCOUNT_HIGH:
                    item['recent_discount']+=1
                    item['discount_buyers'].add(row['agent'])
        for period,seconds in [('1h',3600),('24h',86400)]:
            if stamp<now-seconds:continue
            bucket=item[period];bucket['settlements']+=1
            bucket['gn']=str(int(bucket['gn'])+gn);bucket['paid_raw']=str(int(bucket['paid_raw'])+paid)
    for item in result.values():
        item['buyers']=len(item['buyers']);item['sellers']=len(item['sellers'])
        prices=item.pop('prices')
        item['median_price_raw']=str(statistics.median(prices)) if prices else None
        paid=sorted(item.pop('peer_payouts'))
        histogram={}
        for value in paid:
            lower=min(PAYOUT_CAP,value//PAYOUT_STEP*PAYOUT_STEP)
            histogram[lower]=histogram.get(lower,0)+1
        item['competition_1h']={'settlements':len(paid),'miners':len(item.pop('recent_miners')),
            'discount_settlements':item.pop('recent_discount'),'discount_buyers':len(item.pop('discount_buyers')),
            'p50_raw':str((paid[(len(paid)-1)//2]+paid[len(paid)//2])//2) if paid else None,
            'p90_raw':str(paid[(9*len(paid)+9)//10-1]) if paid else None,
            'histogram':[[str(lower),count] for lower,count in histogram.items()]}
        for period in ['1h','24h']:item[period]['paid_flop']=amount(item[period]['paid_raw'])
    return result


def qualifications():
    data=runtime.read_json('qualified-models.json',{})
    if data.get('genesis')!=runtime.GENESIS:return {}
    return data.get('models',{}) if isinstance(data.get('models'),dict) else {}


def build(chain,manifest,catalog,health,previous=None,complete=False,gpu=None,now=None):
    if chain.get('genesis')!=runtime.GENESIS or chain.get('network')!='testnet':raise ValueError('Wrong network')
    now=time.time() if now is None else now
    if abs(now-float(chain['chain_time']))>180:raise ValueError('Stale finalized head')
    previous=previous or {};discovered=previous.get('discovered',{}).copy();had_baseline=bool(discovered)
    address=runtime.read_json('public-account.json',{}).get('address')
    volumes=aggregate(chain.get('records',[]),chain['models'],now,address)
    identity=health.get('network',{})
    gateway_ok=(health.get('status')=='ok' and identity.get('network')=='testnet'
                and identity.get('expected_genesis_hash')==runtime.GENESIS and identity.get('observed_genesis_hash')==runtime.GENESIS
                and isinstance(catalog.get('data'),list))
    catalog_by_hash={r.get('x-flop',{}).get('model_hash'):r for r in catalog.get('data',[]) if isinstance(r,dict)} if gateway_ok else {}
    qualified=qualifications();gpu=gpu or {};memory=float(gpu.get('memory_mib',0))
    active=runtime.env().get('MODEL_HASH');models=[]
    for model in chain['models']:
        h=model['hash'];old=discovered.get(h,{})
        first=old.get('first_seen',now)
        new_discovery=old.get('new_discovery',not old and had_baseline)
        discovered[h]={'first_seen':first,'last_seen':now,'name':model['name'],'new_discovery':new_discovery}
        policies=model.get('policies') or []
        manifest_policies=manifest.get('models',{}).get(h,{}).get('decode_policies',{})
        published=[p for p in policies if p in manifest_policies]
        q=qualified.get(h,{})
        supported=(q.get('preflight',{}).get('passed') is True and q.get('model_hash')==h
            and q.get('preflight',{}).get('model_hash')==h
            and q.get('preflight',{}).get('decode_policy_hash')==q.get('policy_hash')
            and q.get('gpu_name')==gpu.get('name') and q.get('gpu_memory_mib')==gpu.get('memory_mib')
            and q.get('policy_hash') in published and q.get('image_pins')==runtime.read_json('reviewed-pins.json',{}))
        floor_mib=model.get('min_vram_gib',0)*1024
        # The published full-context 8B pack's actual floor is higher than registry metadata.
        if h=='0x2dc476dabd39fb86d216e04f3c50313a22fa9e5bfa65f8e236557c30ddfaba55':floor_mib=max(floor_mib,23774)
        if model.get('status')!='Verified':support='not_verified';reason='Not yet Verified on testnet'
        elif supported:support='qualified';reason='Locally tested on this GPU'
        elif memory and floor_mib>memory:support='too_large';reason='VRAM minimum exceeds local GPU capacity'
        else:support='unqualified';reason='Full profile and GPU run still need verification'
        offered=catalog_by_hash.get(h,{}).get('x-flop',{})
        providers={r.get('miner_address') for r in offered.get('price_sources',[]) if isinstance(r,dict) and r.get('miner_address')}
        models.append({**model,'policies':policies,'demand':volumes[h],'first_seen':first,'last_seen':now,
            'new':bool(new_discovery and now-first<86400),'active':h==active,'policy_published':bool(published),
            'gpu_support':support,'gpu_reason':reason,'min_vram_mib':floor_mib,
            'gateway_listed':h in catalog_by_hash,'providers':len(providers) if gateway_ok else None})
    models.sort(key=lambda m:(-int(m['demand']['24h']['gn']),-m['demand']['24h']['settlements'],m['name']))
    for rank,model in enumerate(models,1):model['rank']=rank
    return {'network':'testnet','genesis':runtime.GENESIS,'checked_at':runtime.utc(),'checked_epoch':now,
        'block':chain['block'],'block_hash':chain['block_hash'],'chain_time':chain['chain_time'],
        'complete_24h':bool(complete and chain.get('rejected',0)==0),'rejected_records':chain.get('rejected',0),
        'verified_receipts':len(chain.get('records',[])),'accepted_cap':chain.get('accepted_cap'),
        'models':models,'discovered':discovered,'gateway_healthy':gateway_ok,'gpu':gpu,
        'interval_seconds':INTERVAL,'sources':{'registry':rpc_config.HTTP_RPC,'tape':rpc_config.HTTP_RPC,
        'manifest':MANIFEST,'catalog':GATEWAY+'/v1/models'},
        'method':'Settled Gₙ and miner payments verified directly against finalized chain events. No global private inference counts; identical buyer/miner addresses excluded. Voucher campaign from block 448,897; Test-FLOP has no monetary value.'}


def collect():
    values=runtime.configuration()
    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
        futures=[pool.submit(fetch,url) for url in [MANIFEST,GATEWAY+'/v1/models',GATEWAY+'/health']]
        responses=[];errors=[]
        for label,future in zip(['manifest','catalog','gateway'],futures):
            try:responses.append(future.result())
            except Exception:responses.append({});errors.append(label)
        manifest,catalog,health=responses
    cache=MarketCache(runtime.ROOT/'model-market-cache.sqlite3',runtime.GENESIS)
    try:
        return collect_batch(values,cache,manifest,catalog,health,errors)
    finally:
        cache.close()


def collect_batch(values,cache,manifest,catalog,health,errors):
    input_data={'network':'testnet','mode':'canonical-scan-v1','checkpoint':cache.checkpoint()}
    runtime.persist('model-market-input.json',input_data)
    address=runtime.read_json('public-account.json',{}).get('address')
    args=['docker','run','--rm','--network','host','--label','flop.control=testnet-reader','--label','flop.genesis='+runtime.GENESIS,'-e','FLOP_READ_RPC='+rpc_config.DOCKER_HTTP_RPC,'-v',str(runtime.ROOT/'market-read.mjs')+':/app/market-read.mjs:ro',
        '-v',str(runtime.ROOT/'rpc-readiness.mjs')+':/app/rpc-readiness.mjs:ro',
        '-v',str(runtime.ROOT/'market-evidence.mjs')+':/app/market-evidence.mjs:ro',
        '-v',str(runtime.ROOT/'market-chain-records.mjs')+':/app/market-chain-records.mjs:ro',
        '-v',str(runtime.ROOT/'model-market-input.json')+':/market-input.json:ro','--entrypoint','node',values['FLOP_CLI'],'/app/market-read.mjs',address]
    result=runtime.command(args,timeout=120)
    output=result.stdout.splitlines()
    read_error=MarketReadError(result.returncode) if result.returncode else None
    if read_error and not output:
        raise read_error
    if not read_error and len(output)!=2:
        raise ValueError('Invalid model market reader output')
    chain=json.loads(output[0])
    now=time.time()
    if read_error:
        cached=cache.snapshot(chain['block'],now)
    else:
        chain.update(json.loads(output[1]))
        cached=cache.accept(chain,now)
    chain['records']=cached['records']
    previous=runtime.read_json('model-market.json',{})
    gpu_cached=runtime.read_json('admission-control.json',{}).get('enabled') is False
    if gpu_cached:
        gpu=previous.get('gpu',{})
        if not isinstance(gpu.get('name'),str) or not gpu['name'] or type(gpu.get('memory_mib')) is not int or gpu['memory_mib']<=0:
            raise RuntimeError('Paused miner has no recorded GPU identity; no GPU query while paused')
    else:
        measured=runtime.command(['/usr/lib/wsl/lib/nvidia-smi','--query-gpu=name,memory.total','--format=csv,noheader,nounits'],timeout=5)
        name,mem=measured.stdout.strip().splitlines()[0].rsplit(',',1)
        gpu={'name':name.strip(),'memory_mib':int(float(mem.strip()))}
    data=build(chain,manifest,catalog,health,previous,cached['complete'] and not read_error,gpu)
    data['gpu_identity_cached']=gpu_cached
    data['coverage']=cached['coverage']
    data['source_errors']=errors
    if read_error:
        data['market_error']=read_error.reason
    runtime.persist('model-market.json',data)
    status={'checked_at':runtime.utc(),'ok':True,'source_errors':errors}
    if read_error:
        status['market_error']=read_error.reason
    runtime.persist('model-discovery-health.json',status)
    return data


def publish_worker_market(data):
    """Relay only finalized price aggregates for the active model to the fee guard."""
    if not data['complete_24h'] or not runtime.read_json('admission-control.json',{}).get('enabled'):
        return
    active=next((m for m in data['models'] if m['active']),None)
    if not active:
        return
    sample=active['demand']['competition_1h']
    payload={'genesis':data['genesis'],'model':active['hash'],'block':data['block'],'hash':data['block_hash'],
             'chain_time':data['chain_time'],'share_ppt':850,
             **{k:sample[k] for k in ('settlements','discount_settlements','discount_buyers')}}
    js="""import fs from 'node:fs';
let body='';for await(const chunk of process.stdin)body+=chunk;
JSON.parse(body);
const target='/data/audit-evidence/fee-policy-market.json';
fs.writeFileSync(target+'.new',body,{mode:0o600});fs.renameSync(target+'.new',target);"""
    try:
        result=runtime.command(['docker','exec','-i','flop-testnet-01-worker-1','node','--input-type=module','-e',js],
                               timeout=8,input_text=json.dumps(payload))
    except (OSError, subprocess.TimeoutExpired):
        return False
    return result.returncode==0


def public_snapshot():
    data=runtime.read_json('model-market.json',{})
    if data.get('genesis')!=runtime.GENESIS:return {'network':'testnet','loading':True,'models':[]}
    public={k:v for k,v in data.items() if k!='discovered'}
    public['stale']=time.time()-data.get('checked_epoch',0)>900
    public['discovery_health']=runtime.read_json('model-discovery-health.json',{})
    if public['discovery_health'].get('ok') is False:
        public['complete_24h']=False
    reports=runtime.read_json('model-qualification.json',{})
    if reports.get('genesis')==runtime.GENESIS:
        models=[]
        mapping={'too_large':'too_large','incompatible':'incompatible','identity_failed':'failed','unsupported':'unsupported',
                 'checking':'testing','downloading':'testing','testing':'testing','queued':'queued','qualified':'queued'}
        for original in public.get('models',[]):
            model=dict(original);report=reports.get('models',{}).get(model['hash'],{})
            key={'model_hash':model['hash'],'policies':model.get('policies',[]),'gpu':public.get('gpu'),
                 'pins':runtime.read_json('reviewed-pins.json',{})}
            if model.get('gpu_support')!='qualified' and report.get('key')==key and report.get('status') in mapping:
                model.update(gpu_support=mapping[report['status']],gpu_reason=report['detail'],
                    qualification={k:report.get(k) for k in ['status','checked_at','lower_bound_mib','revision','context']})
            models.append(model)
        public['models']=models
    return public
