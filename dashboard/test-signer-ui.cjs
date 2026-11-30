const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const testnet=fs.readFileSync(__dirname+'/testnet.js','utf8');
const app=fs.readFileSync(__dirname+'/app.js','utf8').split("$('refresh').addEventListener")[0];
function render({fenced=false,ready=false,stale=false,stopped=false,pollError=false}={}){
 const elements=new Map();
 const element=()=>({textContent:'',style:{},classList:{toggle(){}},append(){},replaceChildren(){}});
 const document={getElementById(id){if(!elements.has(id))elements.set(id,element());return elements.get(id);},createElement:element};
 const now=new Date().toISOString(),genesis='0x918abd58fb16306b30ef3886514cfaebffecb4de43e82b6f8ec4795c43cfd800';
 const miner={installed:true,registered:true,calibrated:ready,session_ready:ready,signer_fenced:fenced,worker_running:true,
   controls:{},operation:{},preflight:{passed:true}};
 const fixture={updated:now,host_cached:stale,poll_error:pollError?'synthetic polling failure':null,testnet:{genesis,checked_at:now,rpc_ok:true,rpc_state:'healthy',last_advance:now,health:{peers:5,isSyncing:false}},
   host:{checked_at:now,miner,containers:[]},controller:stopped?{network:'testnet',genesis,updated_at:now,runtime_state:'stopped',full_stop_verified:true}:undefined};
 vm.runInNewContext(testnet+'\n'+app+'\nstate='+JSON.stringify(fixture)+';paint();',{document,Date,Intl,setTimeout(){},setInterval(){}});
 return id=>elements.get(id)?.textContent;
}
let text=render({fenced:true});
for(const id of ['testnet-participation','testnet-blocker','host-status','miner-badge','operation-status','calibration-status'])assert.match(text(id),/Signer fenced/,id);
assert.doesNotMatch(text('calibration-status'),/64 jobs|not yet confirmed/);
text=render({fenced:true,ready:true});assert.equal(text('testnet-participation'),'Signer fenced');
text=render({ready:true});assert.equal(text('testnet-participation'),'Ready');assert.equal(text('miner-badge'),'Ready');
text=render({fenced:true,stale:true});assert.equal(text('testnet-participation'),'Status unknown');assert.equal(text('miner-badge'),'Unknown');
assert.doesNotMatch(text('calibration-status'),/Signer fenced/);
text=render({fenced:true,pollError:true});assert.equal(text('testnet-participation'),'Status unknown');assert.equal(text('miner-badge'),'Unknown');
text=render({fenced:true,stopped:true});assert.equal(text('testnet-participation'),'Stopped');assert.equal(text('miner-badge'),'Stopped');
assert.match(text('calibration-status'),/Miner fully stopped/);
console.log('Full dashboard signer-blocked, ready, stale and stopped rendering passed.');
