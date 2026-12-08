// Reject an available but stale/syncing private RPC before using chain evidence.
export function requireCurrentRpc({syncing,peers,best,finalized,chainTime},now=Date.now()){
 const reasons=[];
 if(syncing!==false)reasons.push(syncing===true?'node is syncing':'sync status unavailable');
 if(!Number.isSafeInteger(peers)||peers<1)reasons.push('no confirmed peers');
 if(!Number.isSafeInteger(best)||!Number.isSafeInteger(finalized)||finalized<0||best<finalized)
  reasons.push('invalid best or finalized block');
 else if(best-finalized>30)reasons.push(`finality is ${best-finalized} blocks behind best at #${best}`);
 if(!Number.isSafeInteger(chainTime))reasons.push('finalized block timestamp unavailable');
 else if(chainTime>now+15000)reasons.push(`finalized timestamp is ${Math.round((chainTime-now)/1000)}s ahead of local time`);
 else if(now-chainTime>90000)reasons.push(`finalized block timestamp is ${Math.round((now-chainTime)/1000)}s old`);
 if(reasons.length){
  const error=new Error(`Private RPC is not current and synced (${reasons.join(', ')})`);
  error.code='RPC_NOT_CURRENT';
  throw error;
 }
}
