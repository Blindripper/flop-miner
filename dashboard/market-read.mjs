import {requireCurrentRpc} from './rpc-readiness.mjs';
import {ApiPromise,HttpProvider} from '@polkadot/api';
import {readFileSync} from 'node:fs';
import {setTimeout as sleep} from 'node:timers/promises';
import {settlementCandidates,canonicalRecords} from './market-chain-records.mjs';
const GENESIS='0x918abd58fb16306b30ef3886514cfaebffecb4de43e82b6f8ec4795c43cfd800';
const MAX_BLOCKS=2048, RPC_BATCH=32;
const RUNTIME_CODE='0x3a636f6465'; // Substrate's :code key.
const TIMESTAMP_NOW='0xf0c365c3cf59d671eb72da0e7a4113c49f1f0515f462cdcf84e0f1d6045dfcbb';
const timer=setTimeout(()=>process.exit(124),110000);
const rpc=process.env.FLOP_READ_RPC;
if(rpc!=='http://host.docker.internal:19944')throw Error('Unapproved private RPC');
const api=await ApiPromise.create({provider:new HttpProvider(rpc),noInitWarn:true});
const decode=v=>typeof v==='string'&&v.startsWith('0x')?Buffer.from(v.slice(2),'hex').toString('utf8'):String(v??'');
const raw=v=>BigInt(v).toString();
const RPC_NOT_READY=75;
async function currentFinalizedHead(){
 for(let attempt=0;attempt<5;attempt++){
  const head=await api.rpc.chain.getFinalizedHead();
  const at=await api.at(head);
  const [header,timestamp,health,best]=await Promise.all([
   api.rpc.chain.getHeader(head),at.query.timestamp.now(),api.rpc.system.health(),api.rpc.chain.getHeader()
  ]);
  const block=header.number.toNumber(),now=Number(timestamp.toString());
  try{
   requireCurrentRpc({syncing:health.isSyncing.isTrue,peers:health.peers.toNumber(),best:best.number.toNumber(),finalized:block,chainTime:now});
  }catch(error){
   if(error.code!=='RPC_NOT_CURRENT'&&error.message!=='Private RPC is not current and synced')throw error;
   if(attempt===4)return null;
   await sleep(5000);
   continue;
  }
  return {head,at,block,now,headParent:header.parentHash.toHex()};
 }
}
let requestId=0;
async function batchRead(calls){
 const output=new Array(calls.length);
 let cursor=0;
 async function worker(){
  while(cursor<calls.length){
   const start=cursor;cursor+=RPC_BATCH;
   const part=calls.slice(start,start+RPC_BATCH).map(([method,params])=>({jsonrpc:'2.0',id:++requestId,method,params}));
   const response=await fetch(rpc,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(part),signal:AbortSignal.timeout(20000)});
   if(!response.ok||Number(response.headers.get('content-length')||0)>16000000)throw Error('RPC batch unavailable');
   const text=await response.text();if(text.length>16000000)throw Error('RPC batch too large');
   const results=JSON.parse(text);
   if(!Array.isArray(results)||results.length!==part.length)throw Error('Incomplete RPC batch');
   const byId=new Map(results.map(r=>[r.id,r]));
   if(byId.size!==part.length)throw Error('Duplicate RPC response');
   part.forEach((call,i)=>{const result=byId.get(call.id);if(!result||result.error||!Object.hasOwn(result,'result'))throw Error('RPC batch failed');output[start+i]=result.result;});
  }
 }
 await Promise.all([worker(),worker()]);
 return output;
}

async function blockTimestamp(block){
 const hash=(await api.rpc.chain.getBlockHash(block)).toHex();
 const [encoded]=await batchRead([['state_getStorage',[TIMESTAMP_NOW,hash]]]);
 if(!/^0x[0-9a-f]{16}$/.test(encoded))throw Error('Historical block timestamp unavailable');
 const timestamp=Number(Buffer.from(encoded.slice(2),'hex').readBigUInt64LE());
 if(!Number.isSafeInteger(timestamp))throw Error('Invalid historical block timestamp');
 return timestamp;
}

async function readMarket(){
 if(api.genesisHash.toHex()!==GENESIS)throw Error('Wrong genesis');
 const ready=await currentFinalizedHead();
 if(!ready){process.exitCode=RPC_NOT_READY;return;}
 const {head,at,block,now,headParent}=ready;
 const entries=await at.query.modelRegistry.models.entries();
 const models=await Promise.all(entries.map(async([key,value])=>{
  const info=value.toJSON(),hash=key.args[0].toHex();
  return {hash,name:decode(info.modelName),version:decode(info.version),status:info.status,
   precision:info.supportedPrecisions,params:info.paramsBillion,min_vram_gib:info.minVramGb,
   gflops_per_token:String(info.gflopsPerToken),epoch_price_raw:raw(info.avgPricePerGflop),published_block:info.publishedAt,
   policies:(await at.query.modelRegistry.allowedDecodePolicies(hash)).toJSON()??[]};
 }));
 console.log(JSON.stringify({network:'testnet',genesis:GENESIS,block,block_hash:head.toHex(),chain_time:now/1000,models}));
 const input=JSON.parse(readFileSync('/market-input.json','utf8'));
 if(input.network!=='testnet'||input.mode!=='canonical-scan-v1')throw Error('Invalid scan input');
 const checkpoint=input.checkpoint;
 let from,coverageStart,coverageTime,previousHash=null;
 if(checkpoint){
  if(checkpoint.schema!==1||checkpoint.genesis!==GENESIS||!Number.isSafeInteger(checkpoint.through)||checkpoint.through<1||checkpoint.through>block)throw Error('Invalid checkpoint');
  const actual=(await api.rpc.chain.getBlockHash(checkpoint.through)).toHex();
  if(actual!==checkpoint.hash)throw Error('Finalized checkpoint changed');
  from=checkpoint.through+1;previousHash=actual;coverageStart=checkpoint.coverage_start;coverageTime=checkpoint.coverage_start_time;
 }else{
  // First scan includes the boundary block before the last 24 hours.
  const cutoff=Math.min(now,Date.now())-86400000;
  let lo=1,hi=block;
  while(lo<hi){
   const mid=Math.ceil((lo+hi)/2),stamp=await blockTimestamp(mid);
   if(stamp<=cutoff)lo=mid;else hi=mid-1;
  }
  const stamp=await blockTimestamp(lo);
  if((lo!==1&&stamp>cutoff)||(lo<block&&(await blockTimestamp(lo+1))<=cutoff))throw Error('Unverified market window boundary');
  from=lo;coverageStart=lo;
  coverageTime=stamp/1000;
 }
 if(from>block)throw Error('No new finalized block');
 const to=Math.min(block,from+MAX_BLOCKS-1);
 const numbers=Array.from({length:to-from+1},(_,i)=>from+i);
 const hashes=await batchRead(numbers.map(n=>['chain_getBlockHash',[n]]));
 if(hashes.some(h=>!/^0x[0-9a-f]{64}$/.test(h)))throw Error('Missing canonical hash');
 const scanParent=previousHash??(await api.rpc.chain.getBlockHash(from-1)).toHex();
 const parentHashes=[scanParent,...hashes.slice(0,-1)];
 const [headCode,...codes]=await batchRead([headParent,...parentHashes].map(h=>['state_getStorageHash',[RUNTIME_CODE,h]]));
 if([headCode,...codes].some(code=>!/^0x[0-9a-f]{64}$/.test(code)))throw Error('Missing historical runtime code');
 // A block executes its parent's runtime, including the block that installs an upgrade.
 // Resolve event metadata once per Wasm code hash rather than executing Core_version for each block.
 const views=new Map([[headCode,at]]);
 for(let i=0;i<codes.length;i++){
  if(!views.has(codes[i]))views.set(codes[i],await api.at(hashes[i]));
 }
 const layouts=codes.map(code=>views.get(code));
 const calls=hashes.flatMap((h,i)=>[['state_getStorage',[layouts[i].query.system.events.key(),h]],['state_getStorage',[layouts[i].query.timestamp.now.key(),h]]]);
 const storage=await batchRead(calls);
 const batches=hashes.map((hash,i)=>{
  if(!storage[2*i]||!storage[2*i+1])throw Error('Historical state unavailable');
  const registry=layouts[i].registry;
  const records=registry.createType('Vec<EventRecord>',storage[2*i]);
  return {number:numbers[i],hash,timestamp:registry.createType('u64',Buffer.from(storage[2*i+1].slice(2),'hex')).toNumber(),
    events:records.map(record=>({section:record.event.section,method:record.event.method,
      names:record.event.meta.fields.map(f=>f.name.toString()),data:record.event.data.toJSON()}))};
 });
 const ids=[...new Set(batches.flatMap(settlementCandidates).map(r=>r.channelId))];
 const values=ids.length?await at.query.computeChannel.channels.multi(ids):[];
 const channels=new Map(ids.map((id,i)=>[id,values[i].toJSON()]));
 const verified=canonicalRecords(batches,channels);
 let acceptedCap=null;const address=process.argv[2];
 if(address){
  const {decodeAddress}=await import('@polkadot/util-crypto');
  const bytes=Buffer.from(decodeAddress(address)).toString('hex');
  const cap=(await api.rpc.state.call('TrustRootApi_accepted_calibration_cap',`0x80${bytes}`,head)).toU8a(true);
  if(cap.length===9&&cap[0]===1)acceptedCap=Buffer.from(cap.slice(1)).readBigUInt64LE(0).toString();
 }
 console.log(JSON.stringify({records:verified,rejected:0,accepted_cap:acceptedCap,
  scan:{from,to,hash:hashes.at(-1),previous_hash:previousHash,coverage_start:coverageStart,coverage_start_time:coverageTime}}));
}

try{await readMarket();}finally{await api.disconnect();clearTimeout(timer);}

