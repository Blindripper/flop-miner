import assert from 'node:assert/strict';
import {requireCurrentRpc} from './rpc-readiness.mjs';
const now=1800000000000;
const good={syncing:false,peers:8,best:101,finalized:100,chainTime:now-1000};
requireCurrentRpc(good,now);
for(const bad of [{syncing:true},{syncing:undefined},{peers:0},{best:140},{best:99},
 {finalized:-1},{chainTime:now-90001},{chainTime:now+15001},{chainTime:null}])
 assert.throws(()=>requireCurrentRpc({...good,...bad},now),{code:'RPC_NOT_CURRENT'});
assert.throws(()=>requireCurrentRpc({...good,best:140,syncing:true},now),/node is syncing, finality is 40 blocks behind best at #140/);
console.log('Private RPC readiness: healthy accepted; nine unsafe states rejected.');
