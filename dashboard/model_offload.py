"""Bind a tested weight-offload overlay to its local GPU certificate."""
import hashlib
from pathlib import Path
import miner_runtime as runtime

FIELDS=('CPU_OFFLOAD_GB','CPU_OFFLOAD_SERVICE_SHA256','CPU_OFFLOAD_COMPOSE_SHA256')
MODEL='0xf2a08aee12ffc0695999ece482a09fc85dd3d6abed479ea7445533f42cc4da21'


def enabled(values):
    raw=values.get('CPU_OFFLOAD_GB','')
    if raw in ('','0','0.0',None):return False
    if raw!='3':raise RuntimeError('No qualified weight-offload profile for this value.')
    return True


def validate(values,certificate):
    if not enabled(values):
        if any(values.get(k) for k in FIELDS[1:]):raise RuntimeError('Offload checksums require an offload profile.')
        return
    execution=certificate.get('execution',{})
    expected={'cpu_offload_gb':3,'disable_uva':True,
        'service_sha256':values.get('CPU_OFFLOAD_SERVICE_SHA256'),
        'compose_sha256':values.get('CPU_OFFLOAD_COMPOSE_SHA256')}
    if (values.get('MODEL_HASH')!=MODEL or values.get('TOPLOC_PRECISION')!='bf16'
            or values.get('MAX_MODEL_LEN')!='40960' or execution!=expected
            or certificate.get('preflight',{}).get('offload_validated') is not True
            or certificate.get('preflight',{}).get('tokenizer_replay_passed') is not True):
        raise RuntimeError('Weight offload differs from the GPU qualification record.')
    for path,sha in ((runtime.ROOT/'qwen4b-offload/service.py',expected['service_sha256']),
                     (runtime.ROOT/'docker-compose.offload.yml',expected['compose_sha256'])):
        if (not path.is_file() or path.is_symlink() or path.stat().st_uid!=0 or path.stat().st_mode&0o022
                or not sha or hashlib.sha256(path.read_bytes()).hexdigest()!=sha):
            raise RuntimeError('The qualified offload runtime file is missing or has changed.')


def compose_files(values):
    if not enabled(values):return []
    certificate=runtime.read_json('qualified-models.json',{}).get('models',{}).get(values.get('MODEL_HASH'),{})
    validate(values,certificate)
    return ['-f',str(runtime.ROOT/'docker-compose.offload.yml')]


def health_matches(raw,values):
    if not enabled(values):return raw.get('cpu_offload_gb',0)==0
    return (raw.get('cpu_offload_gb')==3
        and raw.get('offload_service_sha256')==values.get('CPU_OFFLOAD_SERVICE_SHA256')
        and raw.get('weight_offloading_disable_uva') is True)
