"""Host service: discover registry changes and evaluate the user's switching policy."""
import json
import time
import miner_runtime as runtime
import model_market
import model_strategy


def main():
    while True:
        delay=model_market.INTERVAL
        try:
            import network_observations
            network_observations.collect()
            import model_recovery
            if model_recovery.pending() and not model_recovery.operation_busy():
                runtime.submit('model-recover')
                time.sleep(10)
                continue
            data=model_market.collect()
            market_relay=model_market.publish_worker_market(data)
            if not data.get('market_error') and (data.get('coverage',{}).get('remaining_blocks') or 0)>0:
                delay=1  # Continue bounded backfill batches; do not wait five minutes per batch.
            result=model_strategy.evaluate(data)
            # Observe the stopped generation even without a candidate so offer-expiry
            # waiting cannot be shortened by a page reload or an automatic selection.
            import model_switch
            worker=model_switch.container_state()
            if worker.get('Running') is False:
                model_switch.safe_window(runtime.chain_read(),worker)
            print(json.dumps({'at':runtime.utc(),'models':len(data['models']),
                'verified_receipts':data['verified_receipts'],'complete_24h':data['complete_24h'],'market_relay':market_relay,
                'market_error':data.get('market_error'),
                'strategy':result['state'],'detail':result['detail']},ensure_ascii=False),flush=True)
            if result['state']=='eligible':
                accepted,code=runtime.submit('model-switch-best')
                if code!=202:print('Model operation busy; retry at next discovery.',flush=True)
        except Exception as error:
            # Public diagnostics only; never log environments or raw subprocess output.
            reason=error.reason if isinstance(error,model_market.MarketReadError) else type(error).__name__
            runtime.persist('model-discovery-health.json',{'checked_at':runtime.utc(),'ok':False,'error':reason})
            print(runtime.utc(),'Discovery unavailable:',reason,flush=True)
            if reason=='rpc_not_current':
                delay=30
        time.sleep(delay)


if __name__=='__main__':main()
