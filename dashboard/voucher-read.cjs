'use strict';
// Read-only. No wallet, signing capability, public-RPC fallback or GPU dependency.
const path=require('node:path');
const moduleRoot=process.env.FLOP_VOUCHER_NODE_MODULES||'/opt/flop-cli/0.10.4/node_modules';
const {ApiPromise,HttpProvider}=require(path.join(moduleRoot,'@polkadot/api'));
const {decodeAddress}=require(path.join(moduleRoot,'@polkadot/util-crypto'));
const {unsigned,issuedForAccount}=require('./voucher-evidence.cjs');
const GENESIS='0x918abd58fb16306b30ef3886514cfaebffecb4de43e82b6f8ec4795c43cfd800';
const URL='http://127.0.0.1:19944';
const SOURCES=['Agent','MinerBlockReward','MinerInferenceFee'];
const timer=setTimeout(()=>process.exit(124),85000);
async function batch(calls){
 const output=[];
 for(let offset=0;offset<calls.length;offset+=64){
  const parts=[calls.slice(offset,offset+32),calls.slice(offset+32,offset+64)].filter(x=>x.length);
  const results=await Promise.all(parts.map(async part=>{
   const req=part.map((v,i)=>({jsonrpc:'2.0',id:i+1,method:v[0],params:v[1]}));
   const r=await fetch(URL,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(req),signal:AbortSignal.timeout(15000)});
   if(!r.ok)throw Error('Private RPC unavailable');const text=await r.text();if(text.length>8_000_000)throw Error('RPC response too large');
   const a=JSON.parse(text);if(!Array.isArray(a)||a.length!==part.length)throw Error('Incomplete RPC batch');
   return req.map(q=>{const matches=a.filter(x=>x.id===q.id);if(matches.length!==1||matches[0].error||matches[0].result===null)throw Error('RPC batch item unavailable');return matches[0].result;});
  }));output.push(...results.flat());
 }return output;
}
(async()=>{
 const chunks=[];for await(const c of process.stdin)chunks.push(c);const request=JSON.parse(Buffer.concat(chunks).toString());
 const account=String(request.address||'');decodeAddress(account);const limit=request.limit??512;if(!Number.isInteger(limit)||limit<1||limit>512)throw Error('Invalid scan bound');
 const api=await ApiPromise.create({provider:new HttpProvider(URL),noInitWarn:true});
 try{
  if(api.genesisHash.toHex()!==GENESIS)throw Error('Wrong genesis');
  const hash=await api.rpc.chain.getFinalizedHead(),at=await api.at(hash),header=await api.rpc.chain.getHeader(hash),best=await api.rpc.chain.getHeader(),health=await api.rpc.system.health();
  const block=header.number.toNumber(),chainTime=Number((await at.query.timestamp.now()).toString()),now=Date.now();
  if(health.isSyncing.isTrue||health.peers.toNumber()<1||best.number.toNumber()-block>30||now-chainTime>90000||chainTime-now>15000)throw Error('Private RPC not current');
  const runtime=(await api.rpc.state.getRuntimeVersion(hash)).specVersion.toNumber();if(runtime!==1014042)throw Error('Voucher runtime requires review');
  const rawCampaign=(await at.query.campaign.campaign()).toJSON();const active=rawCampaign?.active,closed=rawCampaign?.closed;const activation=active||closed?.activation;
  if(!activation||activation.deployment?.genesis!==GENESIS||activation.deployment?.environment!=='Testnet')throw Error('Campaign identity unavailable');
  const deployment=activation.deployment,cutoffCodec=await at.query.retainedMint.cutoff();if(cutoffCodec.isNone)throw Error('Voucher cutoff unavailable');const cutoff=cutoffCodec.unwrap().toNumber();
  const instruments=[];
  for(const id of deployment.instruments){
   const raw=await at.query.ledger.instruments(id);if(raw.isNone)throw Error('Voucher descriptor missing');const descriptor=raw.unwrap().toJSON();
   if(descriptor.genesis!==GENESIS||descriptor.campaign!==deployment.campaign||descriptor.policy!==deployment.policy||!SOURCES.includes(descriptor.source))throw Error('Voucher descriptor mismatch');
   const bal=await at.query.assets.account(id,account);instruments.push({id,source:descriptor.source,atomic_unit:descriptor.atomicUnit,balance_raw:bal.isNone?'0':unsigned(bal.unwrap().balance.toString())});
  }
  if(instruments.length!==3||new Set(instruments.map(x=>x.source)).size!==3||new Set(instruments.map(x=>x.atomic_unit)).size!==1)throw Error('Incomplete voucher instruments');
  if(request.checkpoint){const p=request.checkpoint;if(!Number.isSafeInteger(p.block)||p.block>block||!/^0x[0-9a-f]{64}$/.test(p.hash))throw Error('Invalid checkpoint');if((await api.rpc.chain.getBlockHash(p.block)).toHex()!==p.hash)throw Error('Finalized voucher checkpoint changed');}
  const from=request.from??cutoff;if(!Number.isSafeInteger(from)||from<cutoff||from>block+1)throw Error('Invalid voucher range');const through=Math.min(block,from+limit-1);
  const heights=Array.from({length:Math.max(0,through-from+1)},(_,i)=>from+i),hashes=await batch(heights.map(n=>['chain_getBlockHash',[n]]));
  const key=at.query.system.events.key(),records=await batch(hashes.flatMap(h=>[['state_getRuntimeVersion',[h]],['state_getStorage',[key,h]]]));
  const accepted=new Set(instruments.map(x=>x.id)),events=[];
  for(let n=0;n<heights.length;n++){
   if(records[2*n].specVersion!==1014042)throw Error('Historical voucher runtime requires review');
   const decoded=at.registry.createType('Vec<EventRecord>',records[2*n+1]);
   for(let i=0;i<decoded.length;i++){const e=decoded[i].event;const row=issuedForAccount(e.section,e.method,e.section==='ledger'&&e.method==='Issued'?e.data.toJSON():null,account,accepted);if(row)events.push({block:heights[n],block_hash:hashes[n],event_index:i,...row});}
  }
  // A finalized anchor cannot move underneath a persisted chunk.
  const endHash=heights.length?hashes.at(-1):(request.checkpoint?.hash||hash.toHex());if(heights.length&&(await api.rpc.chain.getBlockHash(through)).toHex()!==endHash)throw Error('Voucher chunk changed');
  console.log(JSON.stringify({schema:1,genesis:GENESIS,address:account,campaign:deployment.campaign,cutoff,active:!!active,activated_at:activation.activatedAt,expires_at:activation.expiresAt,runtime,head:block,head_hash:hash.toHex(),from,through:heights.length?through:from-1,through_hash:endHash,events,instruments,chain_decimals:api.registry.chainDecimals[0],checked_at:new Date().toISOString()}));
 }finally{await api.disconnect();clearTimeout(timer);}
})().catch(()=>{clearTimeout(timer);console.error('Voucher read failed; last verified data retained.');process.exitCode=1;});
