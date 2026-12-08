"""Continue this host's explicitly authorized Testnet enrollment, preserving one identity."""
import json
import time
import urllib.request
import miner_runtime as runtime
import onboarding
import server
import signer_recovery

INTERVAL=30


def note(state, detail, **fields):
    previous=runtime.read_json('admission-watch.json', {})
    current={'state':state,'detail':detail,'checked_at':runtime.utc(),
             'next_check_at':time.time()+INTERVAL, **fields}
    runtime.persist('admission-watch.json',current)
    if previous.get('state')!=state or previous.get('detail')!=detail:
        print(json.dumps(current,ensure_ascii=False),flush=True)


def action(name):
    if not runtime.LOCK.acquire(blocking=False):return
    runtime.phase('Automatic admission: '+name,action=name,running=True,ok=None)
    runtime.execute(name)


def tick():
    control = runtime.read_json('admission-control.json', {})
    if not control.get('enabled', False):
        note('paused','Automatic admission is paused. Start Miner enables it again.')
        return
    if not control.get('address') or runtime.read_json('public-account.json', {}).get('address') != control['address']:
        raise RuntimeError('Testnet address does not match the approved identity.')
    runtime.configuration()
    chain=runtime.membership_read()
    if not chain:
        note('unknown','Finalized registration state currently unavailable; no new request.')
        return
    if chain.get('miner'):
        if runtime.free_balance(chain)<=0:
            note('funding','Registered; fee funding unconfirmed. Worker will not start.')
            return
        observed=runtime.observe(server.curl_json)
        if observed.get('worker_running') and observed.get('signer_fenced') is True:
            signer_recovery.tick(server.curl_json)
            observed=runtime.observe(server.curl_json)
            if observed.get('signer_fenced') is True:
                note('signer_blocked',signer_recovery.DETAIL,
                     recovery=runtime.read_json('signer-recovery.json', {}),cap=(chain or {}).get('cap'))
                return
        if observed.get('worker_running') and observed.get('calibration_recovering'):
            note('calibration_recovery','The worker renews calibration automatically after downtime. It waits for fresh verified jobs and finalized renewal.',cap=chain.get('cap'))
            return
        if observed.get('fee_policy') and observed['fee_policy'].get('accepting') is not True:
            note('admission_hold','Admission paused. See Turn admission for the reason.',
                 fee_policy=observed['fee_policy'],cap=(chain or {}).get('cap'))
            return
        if not observed.get('worker_running'):
            if not runtime.backend_read().get('available'):
                note('backend_wait','Registered; verified backend not ready yet.')
                return
            last=runtime.read_json('admission-worker-start.json',{}).get('at',0)
            if time.time()-last>=300:
                runtime.persist('admission-worker-start.json',{'at':time.time()})
                action('start')
            note('worker_start','Registered and funded; checking worker startup.')
        elif observed.get('session_ready') and observed.get('calibrated'):
            note('ready','Registration and local session readiness confirmed. Check gateway admission and paid work separately.',cap=(chain or {}).get('cap'))
        else:
            note('calibrating','Registered and funded. Worker is answering mailbox calibration; checking accepted result.',cap=(chain or {}).get('cap'))
        return
    previous=runtime.read_json('sponsor-result.json',{})
    if previous.get('http_status') in (400,401,403,409,422):
        note('action_required','Sponsor requires clarification: '+str(previous.get('reason') or previous.get('http_status'))+'. This refusal will not be retried automatically.')
        return
    if previous.get('retry_at',0)>time.time():
        note('cooldown','Respecting the last sponsor response cooldown.',retry_at=previous['retry_at'])
        return
    req=urllib.request.Request('https://faucet.flop.network/limits',headers={'User-Agent':'FLOP-Control/2.0'})
    with urllib.request.urlopen(req,timeout=15) as response:limits=json.load(response)
    sponsor=onboarding.summarize_limits(limits)
    status=sponsor.get('state','unknown')
    if status not in ('open','automatic_full'):
        note(status,'Sponsor reports full automatic calibration positions.' if status=='automatic_full' else 'No fresh open sponsor status confirmed.',automatic=sponsor.get('automatic'),as_of=sponsor.get('as_of'))
        return
    if not runtime.backend_read().get('available'):
        note('backend_wait','Sponsor open; verified backend not ready yet. No request sent.')
        return
    note('requesting','One request using the existing address; the official response determines admission and the next retry time.')
    action('sponsor')


def main():
    while True:
        try:tick()
        except Exception as error:
            # No raw process output, request signatures, credentials or exception payloads.
            note('unknown','Admission check temporarily unavailable ('+type(error).__name__+'). No unconfirmed commitment.')
        time.sleep(INTERVAL)


if __name__=='__main__':main()
