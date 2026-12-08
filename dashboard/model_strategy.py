"""Conservative selection from measured Testnet fees; never treats popularity as profit."""
from decimal import Decimal
import time
import miner_runtime as runtime

DEFAULT={'enabled':False,'minimum_improvement_pct':25,'stable_checks':3,'cooldown_seconds':21600}


def config():
    saved=runtime.read_json('model-strategy.json',{})
    return {**DEFAULT,'enabled':saved.get('enabled') is True,'controller':saved.get('controller','market')}


def set_enabled(enabled):
    if enabled:
        import model_recovery
        model_recovery.capture()
    value=config();value['enabled']=bool(enabled)
    runtime.persist('model-strategy.json',value)
    runtime.persist('model-strategy-state.json',{'state':'waiting' if enabled else 'off','candidate':None,'streak':0,
        'checked_at':runtime.utc(),'detail':'Automatic selection awaits fresh measurements.' if enabled else 'Automatic model switching is off.'})
    if enabled:
        import model_market
        evaluate(model_market.public_snapshot())


def assess(market,settings=None,previous=None,now=None):
    settings=settings or config();previous=previous or {};now=time.time() if now is None else now
    result={'state':'waiting','detail':'No reliable alternative yet.','candidate':None,'streak':0,
            'checked_at':runtime.utc(),'scores':{},'enabled':bool(settings['enabled'])}
    if not settings['enabled']:return {**result,'state':'off','detail':'Automatic model switching is off.'}
    if settings.get('controller')=='economics':
        return {**result,'state':'scheduled','detail':'Automatic model switching is disabled.'}
    import model_recovery
    if model_recovery.pending():
        return {**result,'state':'recovering','detail':'GPU qualification or model recovery is running. Switching remains blocked until fallback is verified again.'}
    age=now-market.get('checked_epoch',0)
    if market.get('genesis')!=runtime.GENESIS or not -30<=age<=900:
        return {**result,'detail':'Fresh testnet market data is unavailable.'}
    if not market.get('complete_24h'):
        return {**result,'detail':'The 24-hour settlement window is incomplete; automatic switching is blocked.'}
    if not market.get('gateway_healthy'):
        return {**result,'detail':'Current testnet gateway and offer data unavailable.'}
    cap=Decimal(str(market.get('accepted_cap') or 0))
    if cap<=0:return {**result,'detail':'Accepted network calibration unavailable. GPU fee estimates are not yet possible.'}
    for model in market.get('models',[]):
        if model.get('gpu_support')!='qualified' or model.get('status')!='Verified' or not model.get('policy_published'):continue
        d=model['demand'];v=d['24h']
        if v['settlements']<5 or d['buyers']<3 or d['sellers']<2:continue
        # The host cap is an upper bound. Equal market share is only a scenario,
        # and conservative price is capped at the live registry's epoch rate.
        price=min(Decimal(d['median_price_raw']),Decimal(model['epoch_price_raw']))
        suppliers=max(d['sellers'],int(model.get('providers') or 0))+1
        delivered=min(cap,Decimal(v['gn'])/Decimal(86400*suppliers))
        score=delivered*price*Decimal(3600)/Decimal(10**18)
        if score>0:result['scores'][model['hash']]=str(score)
    if not result['scores']:return {**result,'detail':'No locally qualified alternative with at least 5 settlements, 3 buyers and 2 miners in the 24-hour window.'}
    active=next((m['hash'] for m in market['models'] if m.get('active')),None)
    best=max(result['scores'],key=lambda h:(Decimal(result['scores'][h]),h==active))
    if best==active:return {**result,'state':'optimal','detail':'The active model already has the highest estimated fee return.'}
    current=Decimal(result['scores'].get(active,'0'));advantage=Decimal(1)+Decimal(settings['minimum_improvement_pct'])/100
    if current>0 and Decimal(result['scores'][best])<current*advantage:
        return {**result,'detail':'The estimated advantage is below the 25% switching threshold.'}
    changed=runtime.read_json('model-last-switch.json',{}).get('at',0)
    if changed and now-changed<settings['cooldown_seconds']:
        return {**result,'state':'cooldown','detail':'The six-hour minimum interval since the last model switch has not elapsed.'}
    # Count only distinct successful discovery snapshots; page refreshes cannot advance this.
    same=previous.get('candidate')==best
    streak=previous.get('streak',0) if same else 0
    if previous.get('market_checked')!=market.get('checked_epoch'):streak+=1
    result.update(candidate=best,streak=streak,market_checked=market['checked_epoch'])
    if streak<settings['stable_checks']:
        return {**result,'state':'confirming','detail':f'Earnings advantage confirmed in {streak}/{settings["stable_checks"]} independent checks.'}
    return {**result,'state':'eligible','detail':'Stable fee advantage confirmed. Checking safe switching conditions.'}


def evaluate(market):
    result=assess(market,previous=runtime.read_json('model-strategy-state.json',{}))
    runtime.persist('model-strategy-state.json',result)
    return result


def public_snapshot():
    import model_recovery
    return {'config':config(),'status':runtime.read_json('model-strategy-state.json',{}),
            'fallback':model_recovery.public_snapshot(),
            'last_switch':runtime.read_json('model-last-switch.json',{}),
            'method':('Compares finalized own GN and fees per measured worker hour and GPU Wh per GN. The six-hour review requires at least a 25% gain with the other measures preserved. No fiat profit estimate.'
                if config().get('controller')=='economics' else
                'Estimates Test-FLOP in fees per hour from finalized median fees per GN, the registry cap, estimated routing and accepted host capacity. Block rewards and electricity costs are excluded.')}
