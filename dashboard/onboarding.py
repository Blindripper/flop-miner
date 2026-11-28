"""Public onboarding observations; never signs, enrolls or starts a miner."""
import concurrent.futures
import datetime as dt
import time

GENESIS = '0x918abd58fb16306b30ef3886514cfaebffecb4de43e82b6f8ec4795c43cfd800'
LIMITS = 'https://faucet.flop.network/limits'
MANIFEST = 'https://flop.network/releases.json'
GATEWAY = 'https://gateway.testnet.flop.network'
MODEL_PINS = [
    ('Qwen/Qwen3-1.7B', '0x263622e42364eb7f21c7442027822c67cb37bb424232eff0803a0e9394e7d087', None),
    ('Qwen/Qwen3-4B', '0xf2a08aee12ffc0695999ece482a09fc85dd3d6abed479ea7445533f42cc4da21', None),
    ('Qwen/Qwen3-8B', '0x2dc476dabd39fb86d216e04f3c50313a22fa9e5bfa65f8e236557c30ddfaba55', 23774),
]
CACHE = {'checked': 0}


def recent(value, seconds=180):
    try:
        stamp = dt.datetime.fromisoformat(value.replace('Z', '+00:00'))
        age = (dt.datetime.now(dt.timezone.utc) - stamp).total_seconds()
        return -30 <= age <= seconds
    except (TypeError, ValueError, AttributeError):
        return False


def summarize_limits(data):
    if not isinstance(data, dict) or data.get('network') != 'testnet':
        return {'state': 'unknown', 'reason': 'Source testnet identity unconfirmed.'}
    if data.get('stale') is not False or not recent(data.get('asOf')):
        return {'state': 'unknown', 'reason': 'Sponsorship source is not reporting fresh data.'}
    miner = data.get('sponsor', {}).get('miner', {})
    as_of = miner.get('asOf', data.get('asOf'))
    if miner.get('stale') is True or not recent(as_of):
        return {'state': 'unknown', 'reason': 'Der Miner-Sponsor selbst liefert veraltete Daten.'}
    status = miner.get('status')
    budget = miner.get('dailyStakeBudget', {})
    def amount(value):
        if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
            return value
        if isinstance(value, str) and value.isascii() and value.isdecimal():
            return int(value)
        return None
    # The overall status includes budget/capacity gates. automatic.open alone is insufficient.
    return {'state': status if isinstance(status, str) else 'unknown',
            'as_of': as_of, 'automatic': miner.get('automatic', {}),
            'capacity': miner.get('capacity', {}),
            'daily_new': miner.get('dailyNewSponsorships', {}),
            'daily_stake': {k: amount(budget.get(k)) for k in ('usedFlop', 'limitFlop')},
            'admission_guaranteed': False}


def summarize(manifest, limits, health, catalog):
    identity = health.get('network', {}) if isinstance(health, dict) else {}
    gateway_ok = (health.get('status') == 'ok' and identity.get('network') == 'testnet'
                  and identity.get('expected_genesis_hash') == GENESIS
                  and identity.get('observed_genesis_hash') == GENESIS)
    entries = catalog.get('data', []) if gateway_ok and isinstance(catalog, dict) else []
    names = {x.get('id') for x in entries if isinstance(x, dict)} if isinstance(entries, list) else set()
    registry = manifest.get('models', {}) if isinstance(manifest, dict) else {}
    models = []
    for name, model_hash, floor in MODEL_PINS:
        published = registry.get(model_hash, {})
        policies = published.get('decode_policies', {}) if isinstance(published, dict) else {}
        policy_ok = (published.get('name') == name and isinstance(policies, dict)
                     and any(isinstance(p, dict) and p.get('serving', {}).get('max_model_len') == 40960
                             for p in policies.values()))
        models.append({'name': name, 'hash': model_hash, 'profile_published': bool(policy_ok),
                       'min_gpu_memory_mib': floor, 'gateway_listed': name.lower() in names,
                       'testnet_verified': None, 'local_calibration': None})
    images = {k: {'version': manifest.get(k, {}).get('latest'),
                  'image': manifest.get(k, {}).get('image')}
              for k in ('miner-worker', 'miner-vllm-toploc')} if isinstance(manifest, dict) else {}
    return {'checked_at': dt.datetime.now(dt.timezone.utc).isoformat(),
            'sponsor': summarize_limits(limits), 'gateway': {'healthy': bool(gateway_ok)},
            'models': models, 'images': images,
            'sources': {'limits': LIMITS, 'manifest': MANIFEST, 'gateway': GATEWAY}}


def collect(curl_json):
    global CACHE
    if CACHE['checked'] and time.monotonic() - CACHE['checked'] < 60:
        return dict(CACHE['data'])
    urls = [MANIFEST, LIMITS, GATEWAY + '/health', GATEWAY + '/v1/models']

    def read(url):
        try:
            response = curl_json(url)
            data = response.get('data') if response.get('ok') else None
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError, TypeError):
            return {}

    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        data = list(pool.map(read, urls))
    result = summarize(*data)
    CACHE = {'checked': time.monotonic(), 'data': result}
    return dict(result)
