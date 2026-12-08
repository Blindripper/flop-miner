"""Fixed Testnet actions invoked only by the Windows supervisor."""
import json,sys,time
import miner_runtime as runtime
def main():
 if len(sys.argv)!=2 or sys.argv[1] not in ('start','stop'):return 2
 action=sys.argv[1];result,code=runtime.submit(action)
 if code==202:
  deadline=time.monotonic()+(2450 if action=='stop' else 560)
  while runtime.OPERATION.get('running') and time.monotonic()<deadline:time.sleep(.25)
  result=dict(runtime.OPERATION)
 ok=code==202 and result.get('ok') is True and not result.get('running')
 print(json.dumps({'network':'testnet','genesis':runtime.GENESIS,'action':action,'ok':ok,'phase':result.get('phase') or result.get('error') or 'Miner action unconfirmed.'},ensure_ascii=False),flush=True)
 return 0
if __name__=='__main__':sys.exit(main())
