import assert from 'node:assert/strict';
import {validate,inspectCandidate,inspect,GENESIS} from './signer-proof.mjs';
const hex=n=>'0x'+String(n).repeat(64),codec=x=>({toHex:()=>x,toString:()=>String(x),toNumber:()=>Number(x)});
const selector={genesis:GENESIS,address:'own',signerAccountId:hex(1),txHash:hex(2),callHash:hex(3),checkpointHash:hex(4),birth:'100',death:'164',nonce:'66'};
const event=(method,index=0,section='system')=>({phase:{isApplyExtrinsic:true,asApplyExtrinsic:codec(index)},event:{section,method}});
function fixture(){
 const tx={hash:codec(selector.txHash),isSigned:true,signer:codec('own'),method:{hash:codec(selector.callHash)},nonce:codec('66'),
  era:{isMortalEra:true,asMortalEra:{birth:()=>100n,death:()=>164n}}};
 const events=[event('ExtrinsicSuccess')];
 const api={genesisHash:codec(GENESIS),registry:{createType:(_,address)=>codec(address==='own'?hex(1):hex(9))},rpc:{chain:{
  getBlock:async()=>({block:{extrinsics:[tx]}}),getBlockHash:async n=>codec(String(n)==='0'?GENESIS:String(n)==='100'?hex(4):hex(5)),
  getFinalizedHead:async()=>codec(hex(6)),getHeader:async h=>({number:codec(h?200:202)})},
  system:{health:async()=>({isSyncing:{isTrue:false},peers:codec(5)})}},
  at:async()=>({query:{system:{events:async()=>events},timestamp:{now:async()=>codec(Date.now()-1000)}}})};
 return {api,tx,events};
}
assert.equal(validate(selector),selector);
for(const bad of [{death:'357'},{nonce:66},{txHash:'invalid'},{genesis:hex(9)}])assert.throws(()=>validate({...selector,...bad}));
{
 const {api}=fixture();const result=await inspectCandidate(api,selector,105n,hex(5));assert.equal(result.outcome,'finalized_success');
}
for(const mutate of [f=>f.tx.nonce=codec(67),f=>f.tx.signer=codec('other'),f=>f.tx.method.hash=codec(hex(9)),
 f=>f.tx.isSigned=false,f=>f.tx.era.isMortalEra=false,f=>f.events.splice(0,1,event('ExtrinsicSuccess',1)),
 f=>f.events.push(event('ExtrinsicFailed')),f=>f.api.rpc.chain.getBlockHash=async()=>codec(hex(9))]){
 const f=fixture();mutate(f);await assert.rejects(inspectCandidate(f.api,selector,105n,hex(5)));
}
{
 const {api,events}=fixture();events.splice(0,1,event('ExtrinsicFailed'));
 assert.equal((await inspectCandidate(api,selector,105n,hex(5))).outcome,'finalized_failure');
}
{
 const {api,tx}=fixture();tx.hash=codec(hex(9));assert.equal(await inspectCandidate(api,selector,105n,hex(5)),null);
 const result=await inspect(api,selector);assert.equal(result.outcome,'not_found');assert.equal(result.scanComplete,true);
}
{
 const {api}=fixture();api.rpc.chain.getHeader=async h=>({number:codec(h?150:152)});
 api.rpc.chain.getBlock=()=>{throw Error('pending history must not be scanned');};
 assert.equal((await inspect(api,selector)).outcome,'pending');
}
{
 const {api}=fixture();api.rpc.system.health=async()=>({isSyncing:{isTrue:true},peers:codec(5)});
 await assert.rejects(inspect(api,selector));
}
console.log('Signer chain-proof identity, exact event scope, mortality, pending and RPC checks passed.');
