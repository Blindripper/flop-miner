const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const source=fs.readFileSync(__dirname+'/testnet.js','utf8');
const view=vm.runInNewContext(source.slice(0,source.indexOf('function paintTestnet()'))+';testnetNetworkStatus', {fmt:String,time:String});
const now=Date.now();
const good={rpc_ok:true,rpc_state:'healthy',health:{peers:5,isSyncing:false},chain_time:now/1000-10,
 local_finalized_lag:8,sync_lag:0,last_advance:new Date(now-5000).toISOString()};
let status=view(good,true,now);
assert.equal(status.warning,false); // An unavailable Explorer does not imply an unhealthy private RPC.
assert.match(status.referenceText,/Explorer temporarily unavailable/);
const ref={finalized_block:1000,observed_at:now/1000-25,cached:true};
status=view({...good,explorer_reference:ref,finalized_lag:0},true,now);
assert.match(status.referenceText,/last comparison/);
assert.equal(status.warning,false);
status=view({...good,explorer_reference:{...ref,observed_at:now/1000-61}},true,now);
assert.doesNotMatch(status.referenceText,/# 1000/);
status=view({...good,health:{peers:5,isSyncing:true},rpc_state:'syncing'},true,now);
assert.match(status.finality,/no block lag/);
assert.equal(status.warning,true); // A true sync flag still blocks the readiness claim.
status=view({...good,health:{peers:5,isSyncing:true},rpc_state:'behind',sync_lag:48},true,now);
assert.match(status.finality,/48 blocks behind/);
assert.equal(status.warning,true);
for(const change of [{chain_time:now/1000-91},{chain_time:now/1000+16},{local_finalized_lag:40},
 {rpc_state:'unconfirmed'},{rpc_state:'no_peers'},{rpc_ok:false},
 {explorer_reference:{...ref,cached:false},finalized_lag:40}]){
 assert.equal(view({...good,...change},true,now).warning,true);
}
assert.equal(view(good,false,now).warning,true);
assert.equal(view(null,false,now).warning,true);
const shared={...good,block:100,finalized_hash:'same-hash',chain_time:now/1000-120,
 shared_finality_reference:{block:100,hash:'same-hash',chain_time:now/1000-120,observed_at:now/1000-10}};
status=view(shared,true,now);
assert.equal(status.warning,true); // A shared network delay must never permit miner admission.
assert.match(status.finality,/also delayed at the official RPC/);
assert.match(status.detail,/identical hash/);
for(const change of [{hash:'other'},{block:101},{chain_time:now/1000-121},{observed_at:now/1000-61},
 {observed_at:now/1000+1}]){
 assert.doesNotMatch(view({...shared,shared_finality_reference:{...shared.shared_finality_reference,...change}},true,now).finality,/at the official RPC/);
}
assert.doesNotMatch(view(shared,false,now).finality,/at the official RPC/);
assert.doesNotMatch(view({...shared,health:{peers:0,isSyncing:false}},true,now).finality,/at the official RPC/);
assert.doesNotMatch(view({...shared,explorer_reference:{...ref,cached:false},finalized_lag:40},true,now).finality,/at the official RPC/);
console.log('Dashboard RPC/Explorer regression scenarios passed.');
