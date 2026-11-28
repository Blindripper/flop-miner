// Reject an available but stale/syncing private RPC before using chain evidence.
export function requireCurrentRpc({syncing,peers,best,finalized,chainTime},now=Date.now()){
 if(syncing!==false||!Number.isSafeInteger(peers)||peers<1||
    !Number.isSafeInteger(best)||!Number.isSafeInteger(finalized)||finalized<0||
    best<finalized||best-finalized>30||!Number.isSafeInteger(chainTime)||
    chainTime>now+15000||now-chainTime>90000)
  throw Error('Private RPC is not current and synced');
}
