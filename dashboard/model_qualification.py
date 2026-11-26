"""Metadata admission followed by isolated, signerless GPU/TOPLOC qualification."""
import datetime as dt
try:import fcntl
except ImportError:fcntl=None  # Production qualification runs on WSL/Linux.
import json
import re
import secrets
import shutil
import time
from pathlib import Path
import miner_runtime as runtime
import model_market
import model_recovery
import model_switch

REPO=re.compile(r'^[A-Za-z0-9._-]+/[A-Za-z0-9._-]+$')
SHA=re.compile(r'^[0-9a-f]{40}$')


def state(model_hash,status,detail,**fields):
    result=runtime.read_json('model-qualification.json',{'genesis':runtime.GENESIS,'models':{}})
    if result.get('genesis')!=runtime.GENESIS:raise RuntimeError('Qualification store belongs to another network')
    previous=result['models'].get(model_hash,{})
    result['models'][model_hash]={**previous,**fields,'status':status,'detail':detail,'checked_at':runtime.utc()}
    runtime.persist('model-qualification.json',result)
    if previous.get('status')!=status or previous.get('detail')!=detail:
        print(runtime.utc(),model_hash[:14],status,detail,flush=True)
    return result['models'][model_hash]


def memory_failure(text,context):
    match=re.search(r'([\d.]+) GiB KV cache is needed.*?available KV cache memory \(([\d.]+) GiB\)',text,re.S)
    if match:return f'GPU test failed: {context:,} tokens require {match[1]} GiB KV cache; the backend test had {match[2]} GiB available. Context remains unchanged.'
    return 'Backend cannot start with the full registered profile; automatic switching to this profile is blocked.'


def memory_floor(config,weights_bytes,context):
    if config.get('quantization_config') or config.get('auto_map'):
        raise ValueError('Unapproved quantization or remote code configuration')
    if config.get('model_type') not in ('qwen2','qwen3'):
        raise ValueError('Architecture requires separate runtime qualification')
    layers=int(config['num_hidden_layers']);heads=int(config['num_attention_heads'])
    kv=int(config.get('num_key_value_heads',heads));dim=int(config.get('head_dim',int(config['hidden_size'])//heads))
    if not 0<layers<=256 or not 0<kv<=heads<=256 or not 0<dim<=1024 or not 0<context<=262144 or weights_bytes<=0:
        raise ValueError('Implausible memory profile')
    cache=2*layers*kv*dim*context*2  # K + V, full context, BF16; excludes extra runtime overhead.
    return {'weights_bytes':weights_bytes,'kv_bytes':cache,'lower_bound_mib':(weights_bytes+cache)/2**20}


def profile_key(model,gpu):
    return {'model_hash':model['hash'],'policies':model.get('policies',[]),'gpu':gpu,
            'pins':runtime.read_json('reviewed-pins.json',{})}


def metadata(model,manifest,gpu):
    h=model['hash'];key=profile_key(model,gpu)
    old=runtime.read_json('model-qualification.json',{}).get('models',{}).get(h,{})
    if old.get('key')==key and old.get('status') in ('too_large','unsupported','qualified','incompatible','identity_failed'):
        return old
    if model['status']!='Verified':return state(h,'unsupported','Not yet Verified on testnet.',key=key)
    if model.get('min_vram_mib',0)>gpu['memory_mib']:
        return state(h,'too_large',f'Published profile requires at least {model["min_vram_mib"]:,.0f} MiB; available {gpu["memory_mib"]:,.0f} MiB.',key=key)
    state(h,'checking','Checking published profile and revision-pinned weight/KV sizes.',key=key)
    entry=manifest.get('models',{}).get(h,{})
    policies=entry.get('decode_policies',{})
    allowed=[p for p in model.get('policies',[]) if p in policies]
    if entry.get('name')!=model['name'] or len(allowed)!=1:
        return state(h,'queued','No unique published testnet profile.',key=key)
    policy_hash=allowed[0];policy=policies[policy_hash];serving=policy.get('serving',{})
    context=serving.get('max_model_len');output=serving.get('max_output_tokens')
    if not isinstance(context,int) or not isinstance(output,int) or not 0<output<=context:
        return state(h,'unsupported','Required serving profile missing; shortened tests are not permitted.',key=key)
    repo=model['name']
    if not REPO.fullmatch(repo) or any(part.startswith('.') for part in repo.split('/')):
        return state(h,'unsupported','No approved Hugging Face model identifier.',key=key)
    info=model_market.fetch('https://huggingface.co/api/models/'+repo+'?blobs=true')
    revision=info.get('sha','')
    if not SHA.fullmatch(revision):raise ValueError('Unpinned checkpoint')
    base='https://huggingface.co/'+repo+'/resolve/'+revision+'/'
    config=model_market.fetch(base+'config.json')
    index=model_market.fetch(base+'model.safetensors.index.json')
    try:floor=memory_floor(config,int(index['metadata']['total_size']),context)
    except ValueError as error:return state(h,'unsupported',str(error),key=key,revision=revision)
    shared={'key':key,'repo':repo,'revision':revision,'policy_hash':policy_hash,'policy':policy,
            'context':context,'output':output,**floor}
    if floor['lower_bound_mib']>gpu['memory_mib']:
        return state(h,'too_large',f'Weights and BF16 KV cache for {context:,} tokens already require {floor["lower_bound_mib"]:,.0f} MiB; available {gpu["memory_mib"]:,.0f} MiB. Additional runtime memory is required.',**shared)
    return state(h,'queued','Memory preflight passed. Real GPU/TOPLOC test is pending.',**shared)


def check_health(raw,model,profile):
    return (raw.get('ok') is True and raw.get('model_identity')=='measured'
        and raw.get('model_hash','').removeprefix('0x')==model['hash'].removeprefix('0x')
        and raw.get('decode_policy_hash','').removeprefix('0x')==profile['policy_hash'].removeprefix('0x')
        and raw.get('precision')=='bf16' and raw.get('serving_profile',{}).get('max_model_len')==profile['context'])


def checkpoint(model,profile):
    # Reuse the already staged, exact-revision 4B download from initial qualification.
    if profile['repo']=='Qwen/Qwen3-4B' and profile['revision']=='1cfa9a7208912126459214e8b04321603b3df60c':
        path=runtime.ROOT/'models'/'qwen3-4b-1cfa9a720891'
    else:path=runtime.ROOT/'models'/('qualified-'+model['hash'][2:14]+'-'+profile['revision'][:12])
    if path.exists() and not path.resolve().is_relative_to((runtime.ROOT/'models').resolve()):raise RuntimeError('Checkpoint path outside model directory')
    index=path/'model.safetensors.index.json'
    complete=False
    if index.is_file() and not (path/'.cache').exists():
        data=json.loads(index.read_text(encoding='utf-8'));files=set(data['weight_map'].values())
        complete=all(Path(f).name==f and (path/f).is_file() for f in files)
    if not complete:
        if shutil.disk_usage(runtime.ROOT).free<profile['weights_bytes']+2*1024**3:raise RuntimeError('Insufficient space for checkpoint')
        state(model['hash'],'downloading','Downloading the exactly pinned checkpoint. GPU approval is still pending.')
        result=runtime.command(['bash',str(runtime.ROOT/'fetch-model.sh'),profile['repo'],profile['revision'],str(path),'--resume'],1800)
        if result.returncode:raise RuntimeError('Checkpoint download unconfirmed')
    return path


def probe(model,profile,path,gpu):
    api_key=secrets.token_hex(32);pins=runtime.read_json('reviewed-pins.json',{})
    fields={'MODEL_NAME':profile['repo'],'MODEL_HASH':model['hash'],'MODEL_DIR':'/models/checkpoint','TOPLOC_PRECISION':'bf16',
        'DECODE_POLICY':json.dumps(profile['policy'],separators=(',',':')),'DECODE_POLICY_HASH':profile['policy_hash'],
        'MAX_MODEL_LEN':str(profile['context']),'MAX_NEW_TOKENS':str(profile['output']),
        'INFERENCE_API_KEY':api_key,'HF_HUB_OFFLINE':'1','TRANSFORMERS_OFFLINE':'1'}
    last='GPU test failed.'
    for utilization in ('0.9','0.95'):
        model_recovery.remove_probe()
        free=runtime.command(['/usr/lib/wsl/lib/nvidia-smi','--query-gpu=memory.free','--format=csv,noheader,nounits'],5)
        if float(free.stdout.strip().splitlines()[0])<float(utilization)*gpu['memory_mib']:
            if utilization=='0.95':break
            return {'status':'queued','detail':'GPU occupied by other processes; test will be retried later.'}
        fields['GPU_MEMORY_UTILIZATION']=utilization
        envfile=runtime.ROOT/'model-probe.env'
        envfile.write_text('\n'.join(k+'='+v for k,v in fields.items())+'\n',encoding='utf-8');envfile.chmod(0o600)
        state(model['hash'],'testing',f'Real BF16 GPU test with {profile["context"]:,} tokens and {float(utilization)*100:.0f} % memory budget.')
        result=runtime.command(['docker','run','-d','--name',model_recovery.PROBE,'--label','flop.control=testnet-qualification',
            '--label','flop.genesis='+runtime.GENESIS,'--network','none','--gpus','all','--shm-size','16g',
            '--env-file',str(envfile),'-v',str(path)+':/models/checkpoint:ro',pins['miner-vllm-toploc']],30)
        if result.returncode:raise RuntimeError('Unable to start GPU qualification container.')
        deadline=time.monotonic()+240;healthy=False
        code="import os,json,urllib.request; r=urllib.request.Request('http://127.0.0.1:8000/health',headers={'Authorization':'Bearer '+os.environ['INFERENCE_API_KEY']});print(json.dumps(json.load(urllib.request.urlopen(r,timeout=3))))"
        while time.monotonic()<deadline:
            p=runtime.command(['docker','inspect','--format','{{.State.Running}}',model_recovery.PROBE],5)
            if p.returncode or p.stdout.strip()!='true':break
            p=runtime.command(['docker','exec',model_recovery.PROBE,'python3','-c',code],6)
            if p.returncode==0:
                raw=json.loads(p.stdout)
                if not check_health(raw,model,profile):return {'status':'identity_failed','detail':'Measured model identity, policy or full profile mismatch.'}
                healthy=True;break
            time.sleep(2)
        if not healthy:
            logs=runtime.command(['docker','logs','--tail','120',model_recovery.PROBE],8)
            text=(logs.stdout+'\n'+logs.stderr).replace(api_key,'[private]')
            diagnostics=runtime.read_json('model-qualification-evidence.json',{})
            diagnostics[model['hash']]={'checked_at':runtime.utc(),'memory_utilization':utilization,
                'model_hash':model['hash'],'context':profile['context'],'log_tail':text[-30000:]}
            runtime.persist('model-qualification-evidence.json',diagnostics)
            evidence=[line for line in text.splitlines() if any(word in line.lower() for word in ('key hash','model hash','mismatch','kv cache','max seq len','maximum model length','out of memory','not enough memory','free memory'))]
            last=memory_failure(text,profile['context'])
            if any(word in text.lower() for word in ('model hash mismatch','model_hash mismatch','verity root','measured root mismatch')):
                return {'status':'identity_failed','detail':'Revision-pinned weights do not match the testnet root.'}
            continue
        state(model['hash'],'testing','Backend and model root verified. Official TOPLOC verification including full context is running.')
        validated=runtime.command(['docker','exec',model_recovery.PROBE,'python3','-u','/opt/flop-toploc/validate_capture.py'],900)
        text=validated.stdout+'\n'+validated.stderr
        rows=re.search(r'captured_rows=(\d+), prompt_tokens=(\d+)',text)
        if validated.returncode or 'PASS: bound activation lanes produced' not in text or not rows or rows[1]!=rows[2] or int(rows[1])<profile['context']-512:
            return {'status':'incompatible','detail':'Official full-context GPU/TOPLOC verification failed.'}
        proof={'passed':True,'checked_at':runtime.utc(),'model':profile['repo'],'model_hash':model['hash'],
            'decode_policy_hash':profile['policy_hash'],'context':profile['context'],'captured_rows':int(rows[1]),'lanes':8,
            'test':'bundled validate_capture.py, exit code 0','network_calibration':False,'revision':profile['revision']}
        qenv={k:v for k,v in fields.items() if k in model_switch.FIELDS}
        qenv.update(MODEL_CHECKPOINT_DIR=str(path),MODEL_PRECISION='BF16',OPENROUTER_MODEL_SLUG=profile['repo'].lower())
        return {'status':'qualified','detail':'Real GPU/TOPLOC test passed, including measured root and full context.',
                'certificate':{'model_hash':model['hash'],'policy_hash':profile['policy_hash'],'gpu_name':gpu['name'],
                'gpu_memory_mib':gpu['memory_mib'],'image_pins':pins,'preflight':proof,'env':qenv}}
    return {'status':'incompatible','detail':last}


def run_one(model,profile,gpu):
    if not runtime.read_json('admission-control.json',{}).get('enabled'):
        return state(model['hash'],'queued','Miner is paused; GPU testing will not start services against this instruction.')
    safe,reason=model_switch.safe_window(runtime.chain_read(),model_switch.container_state())
    if not safe:return state(model['hash'],'queued','GPU test awaiting a free maintenance window: '+reason)
    path=checkpoint(model,profile)
    with (runtime.ROOT/'operation.lock').open('a') as lock:
        try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:return state(model['hash'],'queued','Another miner action is running; GPU test is waiting.')
        safe,reason=model_switch.safe_window(runtime.chain_read(force=True),model_switch.container_state())
        if not safe:return state(model['hash'],'queued','GPU test awaiting a free maintenance window: '+reason)
        fallback=model_recovery.capture()
        model_recovery.start_transaction(fallback,model['hash'],kind='qualification')
        result=None
        try:
            stopped=runtime.command(runtime.compose('stop','--timeout','15','backend'),30)
            if stopped.returncode:raise RuntimeError('Unable to pause the local backend for testing.')
            result=probe(model,profile,path,gpu)
        finally:
            model_recovery.restore()
        if result.get('certificate'):
            registry=runtime.read_json('qualified-models.json',{'genesis':runtime.GENESIS,'models':{}})
            if registry.get('genesis')!=runtime.GENESIS:raise RuntimeError('Qualification store belongs to another network')
            registry['models'][model['hash']]=result['certificate'];runtime.persist('qualified-models.json',registry)
        return state(model['hash'],result['status'],result['detail'])


def cycle(market):
    if market.get('genesis')!=runtime.GENESIS:return
    manifest=model_market.fetch(model_market.MANIFEST);gpu=market['gpu']
    candidates=[]
    for model in market['models']:
        if model.get('gpu_support')=='qualified':continue
        try:
            profile=metadata(model,manifest,gpu)
            if profile['status']=='queued' and 'context' in profile:candidates.append((model,profile))
        except Exception as error:state(model['hash'],'queued','Preflight temporarily unavailable ('+type(error).__name__+').')
    if candidates:
        model,profile=min(candidates,key=lambda item:item[1]['weights_bytes'])
        try:run_one(model,profile,gpu)
        except Exception as error:state(model['hash'],'queued','GPU qualification incomplete ('+type(error).__name__+'); check fallback status.')


def main():
    while True:
        try:
            if model_recovery.pending():
                if not model_recovery.operation_busy():runtime.submit('model-recover')
            else:
                market=model_market.public_snapshot()
                if not market.get('stale') and market.get('genesis')==runtime.GENESIS:cycle(market)
        except Exception as error:print(runtime.utc(),'Qualification unavailable:',type(error).__name__,flush=True)
        time.sleep(60)


if __name__=='__main__':main()
