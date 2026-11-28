"""Private durable last-known-working model and verified rollback after interruption."""
import hashlib
from pathlib import Path
import re
import time
import miner_runtime as runtime

PROBE='flop-testnet-qualification'


def pending():
    return runtime.read_json('model-switch-transaction.json',{}).get('state') in ('applying','restoring','recovery_failed')


def capture():
    values=runtime.configuration()
    runtime.BACKEND={'checked':0,'data':None}
    if not runtime.backend_read().get('available'):
        raise RuntimeError('The current model is not verified as working; the existing fallback will not be overwritten.')
    proof=runtime.read_json('backend-preflight.json',{})
    if not proof.get('passed') or proof.get('model_hash')!=values['MODEL_HASH'] or proof.get('decode_policy_hash')!=values['DECODE_POLICY_HASH']:
        raise RuntimeError('Matching GPU qualification receipt missing for fallback.')
    original=(runtime.ROOT/'miner.env').read_bytes()
    filename='model-good-'+str(time.time_ns())+'.env'
    backup=runtime.ROOT/filename
    backup.write_bytes(original);backup.chmod(0o600)
    snapshot={'network':'testnet','genesis':runtime.GENESIS,'model_hash':values['MODEL_HASH'],
        'policy_hash':values['DECODE_POLICY_HASH'],'name':values['MODEL_NAME'],
        'env_file':filename,'env_sha256':hashlib.sha256(original).hexdigest(),
        'preflight':proof,'image_pins':runtime.read_json('reviewed-pins.json',{}),
        'verified_at':runtime.utc(),'state':'verified'}
    runtime.persist('model-last-good.json',snapshot)
    return snapshot


def start_transaction(snapshot,target,kind='switch'):
    validate(snapshot)
    runtime.persist('model-switch-transaction.json',{'state':'applying','kind':kind,
        'from':snapshot['model_hash'],'to':target,'fallback':snapshot,'updated_at':runtime.utc()})


def validate(snapshot):
    if snapshot.get('genesis')!=runtime.GENESIS or snapshot.get('network')!='testnet':
        raise RuntimeError('Fallback belongs to a different testnet.')
    name=snapshot.get('env_file','')
    if not re.fullmatch(r'model-good-\d+\.env',name):raise RuntimeError('Invalid fallback file')
    path=runtime.ROOT/name
    if not path.is_file() or path.stat().st_mode&0o077 or path.stat().st_uid!=0:
        raise RuntimeError('Private fallback file missing or permissions incorrect.')
    data=path.read_bytes()
    if hashlib.sha256(data).hexdigest()!=snapshot.get('env_sha256'):raise RuntimeError('Fallback checksum mismatch.')
    if snapshot.get('image_pins')!=runtime.read_json('reviewed-pins.json',{}):raise RuntimeError('Fallback images have changed.')
    proof=snapshot.get('preflight',{})
    if not proof.get('passed') or proof.get('model_hash')!=snapshot.get('model_hash') or proof.get('decode_policy_hash')!=snapshot.get('policy_hash'):
        raise RuntimeError('Fallback GPU qualification receipt mismatch.')
    return data


def remove_probe():
    import json
    p=runtime.command(['docker','inspect','--format','{{json .Config.Labels}}',PROBE],8)
    if p.returncode:return
    labels=json.loads(p.stdout)
    if labels.get('flop.control')!='testnet-qualification' or labels.get('flop.genesis')!=runtime.GENESIS:
        raise RuntimeError('Unknown container occupies the qualification slot; no unrelated container will be removed.')
    result=runtime.command(['docker','rm','-f',PROBE],30)
    if result.returncode:raise RuntimeError('Unable to release qualification container.')


def restore():
    import model_switch
    transaction=runtime.read_json('model-switch-transaction.json',{})
    snapshot=transaction.get('fallback') or runtime.read_json('model-last-good.json',{})
    original=validate(snapshot)
    # Never roll a serving worker back under existing channels after an external start.
    if model_switch.container_state().get('Running') is not False:
        raise RuntimeError('Fallback waiting: worker is active. Running sessions will not be interrupted.')
    runtime.persist('model-switch-transaction.json',{**transaction,'state':'restoring','updated_at':runtime.utc()})
    try:
        remove_probe()
        # Model rollback must preserve the independently pinned private network route.
        model_switch.write_env(model_switch.replace_fields(original.decode('utf-8'),
            {'FLOP_RPC': runtime.rpc_config.WORKER_WS_RPC}))
        runtime.persist('backend-preflight.json',snapshot['preflight'])
        values=runtime.configuration()
        if values['MODEL_HASH']!=snapshot['model_hash'] or values['DECODE_POLICY_HASH']!=snapshot['policy_hash']:
            raise RuntimeError('Restored model identity mismatch.')
        result=runtime.command(runtime.compose('up','-d','backend','gpu-inventory'),90)
        if result.returncode or not runtime.wait_backend():raise RuntimeError('Fallback backend not yet verified as working.')
        snapshot={**snapshot,'verified_at':runtime.utc(),'state':'verified'}
        runtime.persist('model-last-good.json',snapshot)
        runtime.persist('model-switch-transaction.json',{**transaction,'state':'restored','updated_at':runtime.utc()})
        record='model-last-qualification-restore.json' if transaction.get('kind')=='qualification' else 'model-last-switch.json'
        runtime.persist(record,{'at':time.time(),'from':transaction.get('from'),
            'to':transaction.get('to'),'state':'fallback_verified','fallback_model':snapshot['model_hash'],'name':snapshot['name']})
        return snapshot
    except Exception as error:
        runtime.persist('model-switch-transaction.json',{**transaction,'state':'recovery_failed','updated_at':runtime.utc()})
        settings=runtime.read_json('model-strategy.json',{});settings['enabled']=False
        runtime.persist('model-strategy.json',settings)
        raise RuntimeError('Fallback not yet verified as working. Further model switches are blocked; recovery remains pending.') from error


def recover_pending():
    if pending():return restore()


def operation_busy():
    import fcntl
    with (runtime.ROOT/'operation.lock').open('a') as handle:
        try:fcntl.flock(handle,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:return True
        return False


def public_snapshot():
    saved=runtime.read_json('model-last-good.json',{})
    transaction=runtime.read_json('model-switch-transaction.json',{})
    return {k:saved.get(k) for k in ['name','model_hash','verified_at','state']}|{
        'recovery_pending':pending(),'transaction_state':transaction.get('state')}
