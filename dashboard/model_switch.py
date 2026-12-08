"""Model changes only from locally qualified profiles in a proven quiet window."""
import datetime as dt
import json
from pathlib import Path
import re
import time
import miner_runtime as runtime
import model_offload

FIELDS=('MODEL_NAME','MODEL_HASH','MODEL_CHECKPOINT_DIR','DECODE_POLICY','DECODE_POLICY_HASH',
        'MAX_MODEL_LEN','MAX_NEW_TOKENS','OPENROUTER_MODEL_SLUG','TOPLOC_PRECISION','MODEL_PRECISION','GPU_MEMORY_UTILIZATION')+model_offload.FIELDS


def approved_profile(values):
    h=values.get('MODEL_HASH')
    if h==runtime.MODEL and values.get('DECODE_POLICY_HASH')==runtime.POLICY and values.get('MAX_MODEL_LEN')=='40960' and not model_offload.enabled(values):
        model_offload.validate(values,{})
        return None  # Existing independently reviewed installation.
    path=runtime.ROOT/'qualified-models.json'
    if not path.is_file() or path.stat().st_mode&0o077 or path.stat().st_uid!=0:
        raise RuntimeError('Local model qualification is missing or file permissions are inappropriate.')
    registry=runtime.read_json('qualified-models.json',{})
    q=registry.get('models',{}).get(h,{})
    preflight=q.get('preflight',{})
    if (registry.get('genesis')!=runtime.GENESIS or q.get('model_hash')!=h or not preflight.get('passed')
            or preflight.get('model_hash')!=h or preflight.get('decode_policy_hash')!=values.get('DECODE_POLICY_HASH')
            or q.get('policy_hash')!=values.get('DECODE_POLICY_HASH')
            or q.get('image_pins')!=runtime.read_json('reviewed-pins.json',{})
            or any(str(q.get('env',{}).get(k,''))!=str(values.get(k,'')) for k in FIELDS)):
        raise RuntimeError('Model, policy, profile or GPU qualification receipt is not locally qualified.')
    checkpoint=Path(values.get('MODEL_CHECKPOINT_DIR','')).resolve()
    if not checkpoint.is_relative_to((runtime.ROOT/'models').resolve()) or not checkpoint.is_dir():
        raise RuntimeError('Qualified checkpoint missing from the private models directory.')
    model_offload.validate(values,q)
    return q


def container_state():
    p=runtime.command(['docker','inspect','--format','{{json .State}}','flop-testnet-01-worker-1'],8)
    if p.returncode:raise RuntimeError('Worker state unknown. Model switch blocked.')
    return json.loads(p.stdout)


def safe_window(chain,worker,now=None):
    now=time.time() if now is None else now
    if not chain or chain.get('genesis')!=runtime.GENESIS:
        return False,'Fresh finalized chain data is unavailable.'
    if chain.get('obligations')!=0 or chain.get('activeReservations')!=0 or chain.get('forwardChannels')!=0:
        return False,'Unresolved sessions, reservations or forward commitments.'
    if worker.get('Running') is not False:
        return False,'Worker is running. This Mode-A package has no safe automatic drain; switching awaits a free maintenance window.'
    try:finished=dt.datetime.fromisoformat(worker['FinishedAt'].replace('Z','+00:00')).timestamp()
    except (KeyError,ValueError):return False,'Worker stop time is unknown.'
    if now-finished<180:return False,'Waiting for old offers to expire after worker shutdown.'
    marker=runtime.read_json('model-stopped-window.json',{})
    if marker.get('finished_at')!=worker['FinishedAt']:
        runtime.persist('model-stopped-window.json',{'finished_at':worker['FinishedAt'],'block':chain['block']})
        return False,'Worker shutdown detected. Wait at least 96 more finalized blocks for old offers to expire.'
    if chain['block']-marker.get('block',chain['block'])<96:
        return False,'Fewer than 96 finalized blocks since confirmed worker shutdown.'
    return True,'No open commitments; old offers expired.'


def write_env(text):
    p=runtime.ROOT/'miner.env.next'
    p.write_text(text,encoding='utf-8');p.chmod(0o600);p.replace(runtime.ROOT/'miner.env')


def replace_fields(original,fields):
    lines=[];seen=set()
    for line in original.splitlines():
        key=line.split('=',1)[0]
        if key in fields:
            if key in seen:raise RuntimeError('Duplicate model field in miner.env')
            line=key+'='+fields[key];seen.add(key)
        lines.append(line)
    lines.extend(key+'='+value for key,value in fields.items() if key not in seen)
    return '\n'.join(lines)+'\n'


def perform():
    import model_market,model_strategy
    market=model_market.public_snapshot()
    decision=model_strategy.assess(market,previous=runtime.read_json('model-strategy-state.json',{}))
    if decision['state']!='eligible':raise RuntimeError(decision['detail'])
    candidate=decision['candidate']
    target=next((m for m in market['models'] if m['hash']==candidate and m['gpu_support']=='qualified'),None)
    if not target:raise RuntimeError('No freshly verified, locally qualified alternative.')
    values=runtime.configuration()
    if not runtime.read_json('admission-control.json',{}).get('enabled'):
        raise RuntimeError('Miner was paused; model automation will not start services against this instruction.')
    if candidate==values['MODEL_HASH']:return
    qualified=model_market.qualifications().get(candidate,{})
    fields={k:str(qualified.get('env',{}).get(k,'')) for k in FIELDS}
    if fields.get('MODEL_HASH')!=candidate or fields.get('DECODE_POLICY_HASH') not in target.get('policies',[]):
        raise RuntimeError('Target model or decode policy not approved.')
    if any('\n' in v or '\r' in v for v in fields.values()):raise RuntimeError('Invalid model profile')
    future={**values,**fields};approved_profile(future)
    chain=runtime.chain_read(force=True)
    safe,reason=safe_window(chain,container_state())
    if not safe:
        runtime.persist('model-strategy-state.json',{**decision,'state':'blocked','detail':reason})
        raise RuntimeError(reason)
    if runtime.env().get('MODEL_LOAD_CONFIG_FILE'):
        raise RuntimeError('A separate model controller owns this host. Direct Compose switching is blocked.')
    # Check the exact policy preimage against finalized chain using the pinned official CLI,
    # mounting only public model fields rather than the private environment.
    candidate_env=runtime.ROOT/'model-candidate.env'
    candidate_env.write_text('\n'.join(k+'='+v for k,v in {**fields,'FLOP_RPC':values['FLOP_RPC']}.items())+'\n',encoding='utf-8')
    candidate_env.chmod(0o600)
    policy=runtime.command(['docker','run','--rm','--network','host','-v',str(candidate_env)+':/work/miner.env:ro',
        '-v',str(runtime.ROOT/'decode-policy.mjs')+':/app/decode-policy.mjs:ro','--entrypoint','node',
        values['FLOP_CLI'],'/app/decode-policy.mjs','/work/miner.env'],60)
    if policy.returncode:raise RuntimeError('Official policy verification refused target model.')
    for line in policy.stdout.splitlines():
        if line.startswith(('MAX_MODEL_LEN=','MAX_NEW_TOKENS=')):
            key,value=line.split('=',1)
            if fields.get(key)!=value:raise RuntimeError('Serving profile differs from local GPU qualification receipt.')
    # Recheck just before mutation; the process-wide OS lock is held by runtime.execute.
    safe,reason=safe_window(runtime.chain_read(force=True),container_state())
    if not safe:raise RuntimeError(reason)
    import model_recovery
    fallback=model_recovery.capture()
    original=model_recovery.validate(fallback).decode('utf-8')
    runtime.phase('Loading verified model during the free maintenance window')
    model_recovery.start_transaction(fallback,candidate)
    try:
        write_env(replace_fields(original,fields))
        runtime.persist('backend-preflight.json',qualified['preflight'])
        runtime.configuration()
        started=runtime.command(runtime.compose('up','-d','backend','gpu-inventory'),90)
        if started.returncode:raise RuntimeError('Target model backend failed to start.')
        if not runtime.wait_backend():raise RuntimeError('Measured identity of the new backend unconfirmed.')
        model_recovery.capture()
        transaction=runtime.read_json('model-switch-transaction.json',{})
        runtime.persist('model-switch-transaction.json',{**transaction,'state':'committed','updated_at':runtime.utc()})
        runtime.persist('model-last-switch.json',{'at':time.time(),'from':values['MODEL_HASH'],'to':candidate,'name':target['name'],'state':'backend_ready'})
        # The existing admission owner starts the worker only after this operation
        # releases its OS lock and rechecks funding. No rollback races a new session.
        runtime.phase('Model switched. Rechecking network calibration and admission.',ok=True)
    except Exception as error:
        model_recovery.restore()
        raise RuntimeError('Model switch failed; last working model restored and verified again.') from error
