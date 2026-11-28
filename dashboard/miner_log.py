"""Bounded, authenticated Testnet log snapshots. Never accepts command arguments."""
import datetime as dt
import re
import subprocess
import threading
import time
from zoneinfo import ZoneInfo
import miner_runtime

SOURCES = {'worker': 'flop-testnet-01-worker-1', 'backend': 'flop-testnet-01-backend-1',
           'admission': None,'discovery': None}
LOCK = threading.Lock()
CACHE = {}


def admission_status():
    """Show persisted observations separately from optional journal history."""
    watch = miner_runtime.read_json('admission-watch.json', {})
    sponsor = miner_runtime.read_json('sponsor-result.json', {})
    if not isinstance(watch, dict):
        watch = {}
    if not isinstance(sponsor, dict):
        sponsor = {}

    def timestamp(value):
        try:
            parsed = (dt.datetime.fromtimestamp(value, dt.timezone.utc)
                      if isinstance(value, (int, float)) else dt.datetime.fromisoformat(value))
            if parsed.tzinfo is None:
                return 'unknown'
            return parsed.astimezone(ZoneInfo('Europe/Berlin')).strftime('%d.%m.%Y %H:%M:%S %Z')
        except (ValueError, TypeError, OverflowError, OSError):
            return 'unknown'

    def public(value):
        return str(value or 'unknown').replace('\n', ' ')[:500]

    lines = ['Aktueller gespeicherter Aufnahmestand (kein Ereignisverlauf):']
    lines.append('Last admission check: ' + timestamp(watch.get('checked_at')))
    try:
        checked = dt.datetime.fromisoformat(watch.get('checked_at', ''))
        age = (dt.datetime.now(dt.timezone.utc) - checked).total_seconds()
        if age > 180 or age < -15:
            lines.append('WARNING: check is stale or timestamp implausible; not evidence of current progress.')
    except (TypeError, ValueError):
        lines.append('No valid check timestamp recorded yet.')
    lines.append('Aufnahmestatus: ' + public(watch.get('state')))
    lines.append(public(watch.get('detail')))
    if sponsor:
        lines.append('Letzte Sponsorantwort: ' + timestamp(sponsor.get('checked_at'))
                     + ' · HTTP ' + public(sponsor.get('http_status'))
                     + ' · ' + public(sponsor.get('reason')))
        lines.append('Previous sponsorship requests: ' + public(sponsor.get('attempts')))
        if sponsor.get('retry_at'):
            lines.append('Earliest next sponsorship request: ' + timestamp(sponsor['retry_at'])
                         + ' (other prerequisites will be checked again).')
    return '\n'.join(lines)


def redact(output, values):
    # Scrub before truncation so a clipped credential cannot leak its remaining suffix.
    secrets = [value for key, value in values.items() if value and
               any(part in key for part in ('TOKEN', 'PASSWORD', 'API_KEY', 'SECRET'))]
    for value in sorted(secrets, key=len, reverse=True):
        output = output.replace(value, '[privat]')
    output = re.sub(r'(?i)(bearer\s+)[^\s"\',;]+', r'\1[privat]', output)
    output = re.sub(r'\x1b\[[0-?]*[ -/]*[@-~]', '', output)
    output = re.sub(r'[\x00-\x08\x0b-\x1f\x7f]', '', output)
    return output[-32000:]


def run(args):
    return subprocess.run(args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                          text=True, encoding='utf-8', errors='replace', timeout=6)


def snapshot(source='worker'):
    if source not in SOURCES:
        raise ValueError('Unbekannte Testnet-Logquelle')
    with LOCK:
        cached = CACHE.get(source)
        if cached and time.monotonic()-cached['at'] < 2:
            return dict(cached['data'])
        data = {'network': 'testnet', 'genesis': miner_runtime.GENESIS, 'source': source,
                'checked_at': miner_runtime.utc(), 'available': False, 'state': 'unknown', 'text': ''}
        try:
            values = miner_runtime.configuration()
            if source in ('admission','discovery'):
                unit='flop-testnet-admission' if source=='admission' else 'flop-model-discovery'
                result = run(['journalctl', '-u', unit, *(['-u','flop-model-qualification'] if source=='discovery' else []),'--no-pager',
                              '--output=short-iso', '--lines=160'])
                status = run(['systemctl', 'is-active', unit])
                data['state'] = status.stdout.strip() if status.returncode == 0 else 'inactive'
            else:
                container = SOURCES[source]
                result = run(['docker', 'logs', '--timestamps', '--tail', '200', container])
                status = run(['docker', 'inspect', '--format', '{{.State.Status}}', container])
                data['state'] = status.stdout.strip() if status.returncode == 0 else 'unknown'
            if result.returncode == 0:
                output = result.stdout
                if source == 'admission':
                    history = redact(output, values)[-24000:].strip()
                    if not history or history == '-- No entries --':
                        history = 'No journal entries found. The admission check above is independent.'
                    output = admission_status() + '\n\nJournal-Verlauf:\n' + history
                data.update(available=True, text=redact(output, values))
            else:
                data['error'] = 'Log source temporarily unavailable.'
        except (OSError, RuntimeError, subprocess.TimeoutExpired):
            data['error'] = 'Current testnet logs temporarily unavailable.'
        data['checked_at'] = miner_runtime.utc()
        CACHE[source] = {'at': time.monotonic(), 'data': data}
        return dict(data)
