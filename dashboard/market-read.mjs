// Signerless Testnet registry discovery and independent settlement verification.
import {ApiPromise,HttpProvider} from '@polkadot/api';
import {readFileSync} from 'node:fs';
import {verifySettlement} from './market-evidence.mjs';
const GENESIS='0x918abd58fb16306b30ef3886514cfaebffecb4de43e82b6f8ec4795c43cfd800';
const timer=setTimeout(()=>process.exit(124),110000);
const api=await ApiPromise.create({provider:new HttpProvider('https://testnet.flop.network/'),noInitWarn:true});
const decode=v=>typeof v==='string'&&v.startsWith('0x')?Buffer.from(v.slice(2),'hex').toString('utf8'):String(v??'');
const raw=v=>BigInt(v).toString();
try{
 if(api.genesisHash.toHex()!==GENESIS)throw Error('Wrong genesis');
 const head=await api.rpc.chain.getFinalizedHead(),at=await api.at(head),header=await api.rpc.chain.getHeader(head);
 const block=header.number.toNumber(),now=Number((await at.query.timestamp.now()).toString());
 const entries=await at.query.modelRegistry.models.entries();
 const models=await Promise.all(entries.map(async([key,value])=>{
  const info=value.toJSON(),hash=key.args[0].toHex();
  return {hash,name:decode(info.modelName),version:decode(info.version),status:info.status,
   precision:info.supportedPrecisions,params:info.paramsBillion,min_vram_gib:info.minVramGb,
   gflops_per_token:String(info.gflopsPerToken),epoch_price_raw:raw(info.avgPricePerGflop),published_block:info.publishedAt,
   policies:(await at.query.modelRegistry.allowedDecodePolicies(hash)).toJSON()};
 }));
 const input=JSON.parse(readFileSync('/market-input.json','utf8'));
 if(input.network!=='testnet'||!Array.isArray(input.data)||input.data.length>1500)throw Error('Invalid input');
 const rows=input.data,ids=[...new Set(rows.map(r=>r.channelId))];
 const channels=ids.length?await at.query.computeChannel.channels.multi(ids):[];
 const byChannel=new Map(ids.map((id,i)=>[id,channels[i].toJSON()]));
 const blocks=[...new Set(rows.map(r=>r.settledBlock))],events=new Map();
 let cursor=0;
 async function worker(){while(cursor<blocks.length){
  const n=blocks[cursor++];
  if(!Number.isSafeInteger(n)||n>block||n<1)continue;
  const hash=await api.rpc.chain.getBlockHash(n),view=await api.at(hash);
  const records=await view.query.system.events(),timestamp=Number((await view.query.timestamp.now()).toString());
  events.set(n,{hash:hash.toHex(),timestamp,events:records.map(record=>({section:record.event.section,method:record.event.method,
   names:record.event.meta.fields.map(f=>f.name.toString()),data:record.event.data.toJSON()}))});
 }}
 await Promise.all(Array.from({length:Math.min(6,blocks.length)},worker));
 const verified=[],rejected=[];const seen=new Set();
 for(const row of rows){
  const batch=events.get(row.settledBlock),channel=byChannel.get(row.channelId);
  const record=verifySettlement(row,channel,batch);
  if(!record){rejected.push('settlement_event');continue;}
  if(!seen.has(record.id))verified.push(record);
  seen.add(record.id);
 }
 let acceptedCap=null;
 const address=process.argv[2];
 if(address){
  const {decodeAddress}=await import('@polkadot/util-crypto');
  const bytes=Buffer.from(decodeAddress(address)).toString('hex');
  const cap=(await api.rpc.state.call('TrustRootApi_accepted_calibration_cap',`0x80${bytes}`,head)).toU8a(true);
  if(cap.length===9&&cap[0]===1)acceptedCap=Buffer.from(cap.slice(1)).readBigUInt64LE(0).toString();
 }
 console.log(JSON.stringify({network:'testnet',genesis:GENESIS,block,block_hash:head.toHex(),chain_time:now/1000,
  models,records:verified,rejected:rejected.length,accepted_cap:acceptedCap,input_count:rows.length}));
}finally{await api.disconnect();clearTimeout(timer);}
