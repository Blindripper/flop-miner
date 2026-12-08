'use strict';
// Read-only private RPC. No wallet, seed, signing API, GPU or public fallback.
const {ApiPromise,HttpProvider}=require('/opt/flop-cli/0.10.4/node_modules/@polkadot/api');
const {decodeAddress}=require('/opt/flop-cli/0.10.4/node_modules/@polkadot/util-crypto');
const {locateBlocks,validateRecords,channelBinding}=require('./miner-fee-evidence.cjs');
const HASH=/^0x[0-9a-f]{64}$/;
const PROGRESS_LIMIT=24;
const PROGRESS_WINDOW_MS=24*60*60*1000;
const GENESIS='0x918abd58fb16306b30ef3886514cfaebffecb4de43e82b6f8ec4795c43cfd800';
const timer=setTimeout(()=>process.exit(124),110000);
async function channelOutcome(api,at,head,id,matches){
 const read=async(view)=>view.query.computeChannel.channels(id);
 const value=await read(at);
 if(!value.isSome||!matches(value.unwrap().miner))return null;
 const channel=value.unwrap(),expires=Number(channel.openedAt)+Number(channel.sla.maxDuration);
 if(!channel.state.isClosed)return {id,head,expires,state:channel.state.isOpen&&head>expires?'Expired':channel.state.type};
 let lo=Number(channel.openedAt)-1,hi=head;
 while(hi-lo>1){
  const mid=Math.floor((lo+hi)/2),past=await read(await api.at(await api.rpc.chain.getBlockHash(mid)));
  if(past.isSome&&past.unwrap().state.isClosed)hi=mid;else lo=mid;
 }
 const hash=await api.rpc.chain.getBlockHash(hi),view=await api.at(hash);
 const [events,block,timestamp]=await Promise.all([view.query.system.events(),api.rpc.chain.getBlock(hash),view.query.timestamp.now()]);
 for(const {event,phase} of events){
  if(!phase.isApplyExtrinsic||event.section!=='computeChannel'||!['TimedOutRefunded','Settled'].includes(event.method))continue;
  const fields=Object.fromEntries(event.meta.fields.map((f,i)=>[f.name.toString(),event.data[i].toString()]));
  if(fields.channel_id!==id||event.method==='Settled'&&!/^\d+$/.test(fields.miner_paid))continue;
  return {id,head,block:hi,hash:hash.toHex(),tx:block.block.extrinsics[Number(phase.asApplyExtrinsic)].hash.toHex(),
   time:new Date(Number(timestamp)).toISOString(),state:event.method,paid_raw:event.method==='Settled'?fields.miner_paid:'0'};
 }
 return {id,head,state:'Closed'};
}

async function orderProgress(api,at,head,address,matches,request){
 const read=async view=>(await view.query.computeChannel.minerCapacityReservations(address)).toJSON();
 const reservations=await read(at);
 const active=new Map(reservations.filter(row=>Number(row.lapsesAt)>head).map(row=>[row.channelId,Number(row.lapsesAt)]));
 const previous=request.tracked??[];
 if(!Array.isArray(previous)||previous.length>PROGRESS_LIMIT||previous.some(id=>!HASH.test(id)))throw Error('Invalid tracked channels');
 const discovered=new Set(reservations.map(row=>row.channelId));
 const gap=Number.isSafeInteger(request.previous_head)?head-request.previous_head:0;
 const lookback=request.bootstrap===true?8192:Math.min(gap,8192);
 if(lookback>=256){
  // Recover recent channels whose reservation lapsed while collection was offline.
  for(let offset=256;offset<=lookback&&offset<head;offset+=1024){
   const blocks=Array.from({length:4},(_,i)=>offset+i*256)
    .filter(distance=>distance<=lookback&&distance<head).map(distance=>head-distance);
   const hashes=await Promise.all(blocks.map(n=>api.rpc.chain.getBlockHash(n)));
   const pages=await Promise.allSettled(hashes.map(async hash=>read(await api.at(hash))));
   for(const page of pages)if(page.status==='fulfilled')for(const row of page.value)discovered.add(row.channelId);
  }
 }
 const closed=new Set(request.confirmed??[]);
 const ids=[...new Set([...active.keys(),...discovered,...previous.filter(id=>!closed.has(id)),...previous])]
  .filter(id=>HASH.test(id)).slice(0,PROGRESS_LIMIT);
 const channels=ids.length?await at.query.computeChannel.channels.multi(ids):[];
 const openingTimes=new Map();
 const cutoff=Date.now()-PROGRESS_WINDOW_MS;
 const rows=[],withoutTranscript=new Set();
 for(const [index,id] of ids.entries()){
  const opt=channels[index];
  if(!opt.isSome||!matches(opt.unwrap().miner))continue;
  const channel=opt.unwrap(),opened=Number(channel.openedAt),deadline=opened+Number(channel.sla.maxDuration);
  const state=channel.state.isOpen&&head>deadline?'Expired':channel.state.type;
  const cached=request.opening_times?.[id];
  if(cached?.block===opened&&Number.isSafeInteger(cached.time)&&cached.time>0)openingTimes.set(opened,cached.time);
  rows.push({id,opened,deadline,state,escrow_raw:channel.escrow.toString(),reserved_until:active.get(id)??null});
  if(state==='Expired'&&channel.transcriptRef.isNone)withoutTranscript.add(id);
 }
 const missing=[...new Set(rows.map(row=>row.opened))].filter(block=>!openingTimes.has(block));
 for(let offset=0;offset<missing.length;offset+=4){
  await Promise.all(missing.slice(offset,offset+4).map(async block=>{
   const historic=await api.at(await api.rpc.chain.getBlockHash(block));
   const time=Number(await historic.query.timestamp.now());
   if(Number.isSafeInteger(time)&&time>0)openingTimes.set(block,time);
  }));
 }
 const recent=rows.filter(row=>openingTimes.get(row.opened)>=cutoff);
 for(const row of recent)row.opened_at_ms=openingTimes.get(row.opened);
 const expired=recent.filter(row=>row.state==='Expired');
 for(let offset=0;offset<expired.length;offset+=4){
  await Promise.allSettled(expired.slice(offset,offset+4).map(async row=>{
   const q=at.query.computeChannel;
   const [toploc,evidence,dispute,escalation,forward]=await Promise.all([
    q.channelToplocEvidence(row.id),q.sessionEvidenceRegistrations(row.id),q.disputes(row.id),q.toplocEscalations(row.id),q.forwardPositions(row.id)
   ]);
   const work=!withoutTranscript.has(row.id)||toploc.isSome||evidence.isSome;
   if(withoutTranscript.has(row.id)&&toploc.isNone)row.timeout_candidate=true;
   row.stop_reason=row.reserved_until?'reservation':dispute.isSome||escalation.isSome?'dispute':forward.isSome?'forward':work?'work':'expired_without_work';
  }));
  await Promise.allSettled(expired.slice(offset,offset+4).map(async row=>{
   const block=row.deadline+1,cached=request.timeout_times?.[row.id];
   if(cached?.block===block&&Number.isSafeInteger(cached.time)&&cached.time>0){
    row.timeout_at=cached;
    return;
   }
   const hash=await api.rpc.chain.getBlockHash(block),historic=await api.at(hash);
   const time=Number(await historic.query.timestamp.now());
   if(Number.isSafeInteger(time)&&time>0)row.timeout_at={block,time};
  }));
 }
 return recent.sort((a,b)=>b.opened-a.opened||a.id.localeCompare(b.id));
}
(async()=>{
 const chunks=[];for await(const c of process.stdin)chunks.push(c);const request=JSON.parse(Buffer.concat(chunks).toString());
 const address=String(request.address||''),accountHex=Buffer.from(decodeAddress(address)).toString('hex');
 const matches=value=>{try{return Buffer.from(decodeAddress(value.toString())).toString('hex')===accountHex;}catch{return false;}};
 const provider=new HttpProvider('http://127.0.0.1:19944');
 const api=await ApiPromise.create({provider,noInitWarn:true});
 try{
  if(api.genesisHash.toHex()!==GENESIS||api.registry.chainDecimals[0]!==18)throw Error('Wrong fee chain');
  const final=await api.rpc.chain.getFinalizedHead(),at=await api.at(final),head=(await api.rpc.chain.getHeader(final)).number.toNumber();
  const best=(await api.rpc.chain.getHeader()).number.toNumber(),health=await api.rpc.system.health(),chainTime=Number((await at.query.timestamp.now()).toString());
  if(health.isSyncing.isTrue||health.peers.toNumber()<1||best-head>30||Date.now()-chainTime>90000||chainTime-Date.now()>15000)throw Error('Private RPC not current');
  const headNonce=(await at.query.system.account(address)).nonce.toNumber();
  if(!Number.isSafeInteger(headNonce)||headNonce>100000)throw Error('Unsupported nonce range');
  if(request.checkpoint){const p=request.checkpoint;if(!Number.isSafeInteger(p.block)||p.block>head||!/^0x[0-9a-f]{64}$/.test(p.hash)||(await api.rpc.chain.getBlockHash(p.block)).toHex()!==p.hash)throw Error('Finalized fee checkpoint changed');}
  const enrichment=Array.isArray(request.enrich_records)?request.enrich_records:null;
  if(enrichment&&(!enrichment.length||enrichment.length>64))throw Error('Invalid enrichment bound');
  const from=enrichment?enrichment[0].nonce:request.from_nonce??0,to=enrichment?enrichment.at(-1).nonce+1:Math.min(headNonce,from+64);if(from>headNonce||to>headNonce)throw Error('Account nonce reset');
  const hashes=new Map([[head,final]]),key=at.query.system.account.key(address);
  async function hash(n){if(!hashes.has(n))hashes.set(n,await api.rpc.chain.getBlockHash(n));return hashes.get(n);}
  // Bound simultaneous historical reads so the miner's RPC remains responsive.
  let running=0;const queue=[];
  async function limited(fn){if(running>=12)await new Promise(resolve=>queue.push(resolve));running++;try{return await fn();}finally{running--;queue.shift()?.();}}
  const readNonce=n=>limited(async()=>{
   const data=await provider.send('state_getStorage',[key,(await hash(n)).toHex()]);
   return data===null?0:at.registry.createType('AccountInfo',data).nonce.toNumber();
  });
  if(await readNonce(0)!==0)throw Error('Non-zero genesis nonce requires review');
  const blocks=enrichment?[...new Set(enrichment.map(r=>r.block))]:await locateBlocks(readNonce,head,headNonce,from,to),rows=[];
  for(let offset=0;offset<blocks.length;offset+=8){
   await Promise.all(blocks.slice(offset,offset+8).map(async number=>{
    const h=await hash(number),historic=await api.at(h),[signed,events,stamp]=await Promise.all([api.rpc.chain.getBlock(h),historic.query.system.events(),historic.query.timestamp.now()]);
    for(let index=0;index<signed.block.extrinsics.length;index++){
     const tx=signed.block.extrinsics[index];if(!tx.isSigned||!matches(tx.signer))continue;
     const nonce=tx.nonce.toNumber();if(nonce<from||nonce>=to)continue;
     const related=events.filter(e=>e.phase.isApplyExtrinsic&&e.phase.asApplyExtrinsic.toNumber()===index);
     const paid=related.filter(e=>e.event.section==='transactionPayment'&&e.event.method==='TransactionFeePaid'&&matches(e.event.data[0]));
     const result=related.filter(e=>e.event.section==='system'&&['ExtrinsicSuccess','ExtrinsicFailed'].includes(e.event.method));
     if(paid.length!==1||result.length!==1)throw Error('Fee or outcome not proven');
     const binding=channelBinding(tx.method);
     const settled=related.find(e=>e.event.section==='computeChannel'&&e.event.method==='Settled');
     let settlement=null;
     if(settled){const fields=Object.fromEntries(settled.event.meta.fields.map((f,i)=>[f.name.isSome?f.name.unwrap().toString().replace(/_/g,'').toLowerCase():String(i),settled.event.data[i].toString()]));
      if(fields.channelid?.toLowerCase()===binding.channel&&fields.minerpaid&&fields.aggregategn)settlement={paid_raw:fields.minerpaid,gn:fields.aggregategn};}
     const row={nonce,block:number,hash:h.toHex(),index,tx:tx.hash.toHex(),call:tx.method.section+'.'+tx.method.method,fee_raw:paid[0].event.data[1].toString(),success:result[0].event.method==='ExtrinsicSuccess',time:new Date(Number(stamp.toString())).toISOString(),...binding,settlement};
     if(enrichment){const original=enrichment.find(r=>r.nonce===nonce);if(!original||['block','hash','index','tx','fee_raw','success','call'].some(k=>original[k]!==row[k]))throw Error('Fee evidence changed');}
     rows.push(row);
    }
   }));
  }
  const records=validateRecords(rows,from,to);
  let progress;
  if(request.order_progress){
   try{progress=await orderProgress(api,at,head,address,matches,request.order_progress);}catch{ /* Keep the last confirmed progress on a read failure. */ }
  }
  const ids=request.outcome_channels??[];
  if(!Array.isArray(ids)||ids.length>8||ids.some(id=>!/^0x[0-9a-f]{64}$/.test(id)))throw Error('Invalid outcome request');
  const outcomes=[];
  for(let i=0;i<ids.length;i+=2){
   const results=await Promise.allSettled(ids.slice(i,i+2).map(id=>channelOutcome(api,at,head,id,matches)));
   for(const [j,result] of results.entries())outcomes.push(result.status==='fulfilled'&&result.value?result.value:{id:ids[i+j],head,state:'Unverified'});
  }
  const knownClosed=new Set(request.order_progress?.confirmed??[]);
  const closed=(progress??[]).filter(row=>row.state==='Closed'&&!knownClosed.has(row.id)).slice(0,2);
  // Keep this display-only evidence outside the fee ledger and its operating budget.
  await Promise.allSettled(closed.map(async row=>{
   row.outcome=outcomes.find(x=>x.id===row.id&&x.state!=='Unverified')??await channelOutcome(api,at,head,row.id,matches);
  }));
  if((await api.rpc.chain.getBlockHash(head)).toHex()!==final.toHex())throw Error('Fee anchor changed');
  console.log(JSON.stringify({schema:1,network:'testnet',genesis:GENESIS,address,decimals:18,mode:enrichment?'enrichment':'append',from_nonce:from,to_nonce:to,head_nonce:headNonce,head,head_hash:final.toHex(),records,outcomes,order_progress:progress,checked_at:new Date().toISOString()}));
 }finally{await api.disconnect();clearTimeout(timer);}
})().catch(()=>{clearTimeout(timer);console.error('Miner fee evidence unavailable; verified history retained.');process.exitCode=1;});
