'use strict';
// Read-only. No wallet, signing capability, public-RPC fallback or GPU dependency.
const {ApiPromise,HttpProvider}=require('/opt/flop-cli/0.10.4/node_modules/@polkadot/api');
const {decodeAddress}=require('/opt/flop-cli/0.10.4/node_modules/@polkadot/util-crypto');
const {unsigned,issuedForAccount,voucherEventRegistry,earningsEventSignatures,minerPayout}=require('./voucher-evidence.cjs');
const GENESIS='0x918abd58fb16306b30ef3886514cfaebffecb4de43e82b6f8ec4795c43cfd800';
const URL='http://127.0.0.1:19944';
const SOURCES=['Agent','MinerBlockReward','MinerInferenceFee'];
const DAY_MS=24*60*60*1000;
const timer=setTimeout(()=>process.exit(124),85000);
async function batch(calls,size=16,allowMissing=false){
 const output=[];
 for(let offset=0;offset<calls.length;offset+=size){
  const part=calls.slice(offset,offset+size);
  const req=part.map((v,i)=>({jsonrpc:'2.0',id:i+1,method:v[0],params:v[1]}));
  const r=await fetch(URL,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(req),signal:AbortSignal.timeout(15000)});
  if(!r.ok)throw Error('Private RPC unavailable');const text=await r.text();if(text.length>8_000_000)throw Error('RPC response too large');
  const a=JSON.parse(text);if(!Array.isArray(a)||a.length!==part.length)throw Error('Incomplete RPC batch');
  const responses=new Map(a.map(row=>[row.id,row]));
  if(responses.size!==part.length)throw Error('Duplicate RPC batch item');
  output.push(...req.map(q=>{const row=responses.get(q.id);if(!row||row.error||!Object.hasOwn(row,'result')||!allowMissing&&row.result===null)throw Error('RPC batch item unavailable');return row.result;}));
 }return output;
}
async function blockTimes(at,hashes){
 const values=await batch(hashes.map(hash=>['state_getStorage',[at.query.timestamp.now.key(),hash]]));
 return values.map(value=>{
  if(!/^0x[0-9a-f]{16}$/.test(value))throw Error('Missing block timestamp');
  const timestamp=Number(Buffer.from(value.slice(2),'hex').readBigUInt64LE());
  if(!Number.isSafeInteger(timestamp)||timestamp<=0)throw Error('Invalid block timestamp');
  return timestamp;
 });
}
async function windowStart(api,at,head,end){
 const cutoff=end-DAY_MS;
 let lo=1,hi=head;
 const stamp=async n=>(await blockTimes(at,[(await api.rpc.chain.getBlockHash(n)).toHex()]))[0];
 while(lo<hi){
  const mid=Math.floor((lo+hi)/2);
  if(await stamp(mid)<cutoff)lo=mid+1;else hi=mid;
 }
 if(await stamp(lo)<cutoff||(lo>1&&await stamp(lo-1)>=cutoff))throw Error('Invalid earnings boundary');
 return lo;
}
async function sessionPayouts(sessions,account){
 const read=async(rows,hashField)=>batch(rows.map(row=>['state_getStorage',[row.key,row[hashField]]]),64,true);
 const encoded=await read(sessions,'block_hash');
 const missing=sessions.filter((_,i)=>encoded[i]===null);
 const parents=await read(missing,'parent_hash');
 let parent=0;
 return sessions.flatMap(({registry,type,block,block_hash,event_index,paid_raw},i)=>{
  const bytes=encoded[i]??parents[parent++];
  if(!bytes)throw Error('Missing payout channel');
  const channel=registry.createType(type,bytes);
  if(channel.toHex()!==bytes||typeof channel.miner?.eq!=='function')throw Error('Invalid payout channel');
  return channel.miner.eq(account)?[{block,block_hash,event_index,paid_raw}]:[];
 });
}
async function relevantEarningsBlocks(blocks,account){
 const mine=Buffer.from(decodeAddress(account)),candidates=[];
 for(const block of blocks){
  const bytes=Buffer.from(block.encoded.slice(2),'hex');
  block.relevant=bytes.includes(mine)&&block.signatures.account.some(signature=>bytes.includes(signature));
  if(block.relevant)continue;
  const ids=new Set();
  for(const signature of block.signatures.sessions){
   for(let offset=bytes.indexOf(signature);offset>=0;offset=bytes.indexOf(signature,offset+1)){
    const phase=bytes[offset-1];
    const extrinsic=offset>=5&&bytes[offset-5]===0&&bytes.readUInt32LE(offset-4)<bytes.length;
    if(phase!==1&&phase!==2&&!extrinsic)continue;
    const end=offset+34;
    if(end<=bytes.length)ids.add('0x'+bytes.subarray(offset+2,end).toString('hex'));
   }
  }
  for(const id of ids)candidates.push({block,key:block.channels.key(id)});
 }
 // An apparent signature can also occur inside arbitrary event data. With missing
 // storage, decode the block to distinguish a false match from a real settlement.
 const encoded=await batch(candidates.map(({block,key})=>['state_getStorage',[key,block.hash]]),64,true);
 const accountHex=mine.toString('hex');
 for(let i=0;i<candidates.length;i++){
  const channel=encoded[i];
  if(channel===null||!/^0x(?:[0-9a-f]{2})+$/.test(channel)||channel.includes(accountHex))candidates[i].block.relevant=true;
 }
 return blocks.filter(block=>block.relevant);
}
(async()=>{
 const chunks=[];for await(const c of process.stdin)chunks.push(c);const request=JSON.parse(Buffer.concat(chunks).toString());
 const earnings=request.mode==='earnings';
 const account=String(request.address||'');decodeAddress(account);const limit=request.limit??512;if(!Number.isInteger(limit)||limit<1||limit>(earnings?2048:512))throw Error('Invalid scan bound');
 const batchSize=earnings?64:16;
 const api=await ApiPromise.create({provider:new HttpProvider(URL),noInitWarn:true});
 try{
  if(api.genesisHash.toHex()!==GENESIS)throw Error('Wrong genesis');
  const hash=await api.rpc.chain.getFinalizedHead(),at=await api.at(hash),header=await api.rpc.chain.getHeader(hash),best=await api.rpc.chain.getHeader(),health=await api.rpc.system.health();
  const block=header.number.toNumber(),chainTime=Number((await at.query.timestamp.now()).toString()),now=Date.now();
  const finalityGap=best.number.toNumber()-block;
  if(finalityGap<0||!Number.isSafeInteger(chainTime)||chainTime>now+15000)throw Error('Invalid finalized block observation');
  const rpcCurrent=!health.isSyncing.isTrue&&health.peers.toNumber()>0&&finalityGap<=30&&now-chainTime<=90000;
  if(earnings&&!rpcCurrent)throw Error('Private RPC not current');
  // A verified checkpoint can be extended with already finalized history while
  // the observer catches up. The resulting snapshot must remain stale.
  if(!rpcCurrent&&(!request.checkpoint||request.from!==request.checkpoint.block+1||request.from>block))throw Error('Private RPC not current');
  const runtime=(await api.rpc.state.getRuntimeVersion(hash)).specVersion.toNumber();
  voucherEventRegistry(at);
  const rawCampaign=(await at.query.campaign.campaign()).toJSON();const active=rawCampaign?.active,closed=rawCampaign?.closed;const activation=active||closed?.activation;
  if(!activation||activation.deployment?.genesis!==GENESIS||activation.deployment?.environment!=='Testnet')throw Error('Campaign identity unavailable');
  const deployment=activation.deployment,cutoffCodec=await at.query.retainedMint.cutoff();if(cutoffCodec.isNone)throw Error('Voucher cutoff unavailable');const cutoff=cutoffCodec.unwrap().toNumber();
  const instruments=[];
  for(const id of deployment.instruments){
   const raw=await at.query.ledger.instruments(id);if(raw.isNone)throw Error('Voucher descriptor missing');const descriptor=raw.unwrap().toJSON();
   if(descriptor.genesis!==GENESIS||descriptor.campaign!==deployment.campaign||descriptor.policy!==deployment.policy||!SOURCES.includes(descriptor.source))throw Error('Voucher descriptor mismatch');
   const bal=earnings?null:await at.query.assets.account(id,account);instruments.push({id,source:descriptor.source,atomic_unit:descriptor.atomicUnit,balance_raw:!bal||bal.isNone?'0':unsigned(bal.unwrap().balance.toString())});
  }
  if(instruments.length!==3||new Set(instruments.map(x=>x.source)).size!==3||new Set(instruments.map(x=>x.atomic_unit)).size!==1||api.registry.chainDecimals[0]!==18)throw Error('Incomplete voucher instruments');
  if(request.checkpoint){const p=request.checkpoint;if(!Number.isSafeInteger(p.block)||p.block>block||!/^0x[0-9a-f]{64}$/.test(p.hash))throw Error('Invalid checkpoint');if((await api.rpc.chain.getBlockHash(p.block)).toHex()!==p.hash)throw Error('Finalized voucher checkpoint changed');}
  const from=request.from??(earnings?await windowStart(api,at,block,chainTime):cutoff);
  if(!Number.isSafeInteger(from)||from<(earnings?1:cutoff)||from>block+1)throw Error('Invalid scan range');
  const through=Math.min(block,from+limit-1);
  const heights=Array.from({length:Math.max(0,through-from+1)},(_,i)=>from+i),hashes=await batch(heights.map(n=>['chain_getBlockHash',[n]]),batchSize);
  const key=at.query.system.events.key();
  const firstParent=hashes.length?(request.checkpoint?.block===from-1?request.checkpoint.hash:(await api.rpc.chain.getBlockHash(from-1)).toHex()):null;
  const [headers,records]=await Promise.all([
   batch(hashes.map(h=>['chain_getHeader',[h]]),batchSize),batch(hashes.map(h=>['state_getStorage',[key,h]]),batchSize)
  ]);
  const accepted=new Set(instruments.map(x=>x.id)),events=[],payouts=[],sessions=[],blocks=[];
  let registry,historical,signatures,channels,voucherSchemaChecked=false;
  for(let n=0;n<heights.length;n++){
   const header=headers[n];
   if(Number(header.number)!==heights[n]||header.parentHash!==(n?hashes[n-1]:firstParent)||!Array.isArray(header.digest?.logs))throw Error('Noncontiguous voucher headers');
   if(!registry){
    historical=await api.at(hashes[n]);
    if(historical.query.system.events.key()!==key)throw Error('Event storage key changed');
    registry=historical.registry;
    if(earnings){
     if(registry.createType('Phase',{ApplyExtrinsic:0}).toHex()!=='0x0000000000'
        ||registry.createType('Phase','Finalization').toHex()!=='0x01'
        ||registry.createType('Phase','Initialization').toHex()!=='0x02')throw Error('Event phase schema changed');
     signatures=earningsEventSignatures(registry);
     channels=historical.query.computeChannel.channels;
     const fields=registry.lookup.getSiType(channels.meta.type.asMap.value).def.asComposite.fields;
     const miner=fields.find(field=>field.name.unwrapOrDefault().toString()==='miner');
     if(!miner||registry.lookup.getTypeDef(miner.type).type!=='AccountId32')throw Error('Miner channel schema changed');
    }
    voucherSchemaChecked=false;
   }
   if(heights[n]>=cutoff&&!voucherSchemaChecked){voucherEventRegistry(historical);voucherSchemaChecked=true;}
   const encoded=records[n];
   if(!/^0x(?:[0-9a-f]{2})+$/.test(encoded))throw Error('Invalid event storage');
   blocks.push({number:heights[n],hash:hashes[n],parent:header.parentHash,encoded,registry,view:historical,signatures,channels});
   // RuntimeEnvironmentUpdated applies to the next block.
   if(header.digest.logs.some(log=>registry.createType('DigestItem',log).isRuntimeEnvironmentUpdated))registry=undefined;
  }
  const relevant=earnings?await relevantEarningsBlocks(blocks,account):blocks;
  for(const {number,hash,parent,encoded,registry,view} of relevant){
   const decoded=registry.createType('Vec<EventRecord>',encoded);
   if(decoded.toHex()!==encoded)throw Error('Incomplete event decoding');
   const settled=new Map();
   for(let i=0;i<decoded.length;i++){
    const e=decoded[i].event,identity={block:number,block_hash:hash,event_index:i};
    if(number>=cutoff&&e.section==='ledger'&&e.method==='Issued'){
     const row=issuedForAccount(e.section,e.method,e.data.toJSON(),account,accepted);
     if(row)events.push({...identity,...row});
    }
    if(earnings){
     const payout=minerPayout(e,account,registry);
     if(payout?.channel){
      const prior=settled.get(payout.channel);
      if(prior&&prior.paid_raw!==payout.paid_raw)throw Error('Conflicting session payout events');
      if(!prior)settled.set(payout.channel,{...identity,...payout});
     }else if(payout)payouts.push({...identity,paid_raw:payout.paid_raw});
    }
   }
   if(settled.size){
    const query=view.query.computeChannel.channels;
    const type='Lookup'+query.meta.type.asMap.value.toString();
    for(const [id,payout] of settled)sessions.push({...payout,key:query.key(id),type,registry,parent_hash:parent});
   }
  }
  // A finalized anchor cannot move underneath a persisted chunk.
  const endHash=heights.length?hashes.at(-1):(request.checkpoint?.hash||hash.toHex());if(heights.length&&(await api.rpc.chain.getBlockHash(through)).toHex()!==endHash)throw Error('Voucher chunk changed');
  if(earnings){
   const receipts=[...events,...payouts,...await sessionPayouts(sessions,account)],receiptHashes=[...new Set(receipts.map(row=>row.block_hash))];
   const timestamps=await blockTimes(at,receiptHashes),byHash=new Map(receiptHashes.map((hash,i)=>[hash,timestamps[i]]));
   const rows=receipts.map(row=>({...row,at_ms:byHash.get(row.block_hash)}));
   console.log(JSON.stringify({schema:1,genesis:GENESIS,address:account,campaign:deployment.campaign,from,through,through_hash:endHash,head:block,as_of_ms:chainTime,rows}));
   return;
  }
  console.log(JSON.stringify({schema:1,genesis:GENESIS,address:account,campaign:deployment.campaign,cutoff,active:!!active,activated_at:activation.activatedAt,expires_at:activation.expiresAt,runtime,head:block,head_hash:hash.toHex(),from,through:heights.length?through:from-1,through_hash:endHash,events,instruments,chain_decimals:api.registry.chainDecimals[0],rpc_current:rpcCurrent,checked_at:new Date().toISOString()}));
 }finally{await api.disconnect();clearTimeout(timer);}
})().catch(()=>{clearTimeout(timer);console.error('Voucher read failed; last verified data retained.');process.exitCode=1;});
