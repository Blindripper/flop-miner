import {ApiPromise,HttpProvider} from '@polkadot/api';
import {decodeAddress} from '@polkadot/util-crypto';
import {requireCurrentRpc} from './rpc-readiness.mjs';

const HASH=/^0x[0-9a-f]{64}$/;
const GENESIS='0x918abd58fb16306b30ef3886514cfaebffecb4de43e82b6f8ec4795c43cfd800';

async function minerChannelIds(provider,view,hash,address){
 const storage=view.query.computeChannel.channels,prefix=storage.keyPrefix();
 const layout=view.registry.lookup.getTypeDef(storage.meta.type.asMap.value).sub;
 if(layout?.[0]?.name!=='agent'||layout[0].type!=='AccountId32'||
    layout?.[1]?.name!=='miner'||layout[1].type!=='AccountId32'||
    storage.meta.type.asMap.hashers.map(String).join()!=='Blake2_128Concat')throw Error('Channel layout needs review');
 const account=Buffer.from(decodeAddress(address)).toString('hex'),ids=[];
 let cursor=null;
 for(;;){
  const keys=await provider.send('state_getKeysPaged',[prefix,1000,cursor,hash]);
  if(!Array.isArray(keys)||keys.length>1000)throw Error('Invalid channel key page');
  for(const key of keys){
   if(typeof key!=='string'||!key.startsWith(prefix)||!/^0x[0-9a-f]{160}$/.test(key)||(cursor&&key<=cursor))throw Error('Channel keys did not advance');
   cursor=key;
  }
  if(keys.length){
   const page=await provider.send('state_queryStorageAt',[keys,hash]);
   if(!Array.isArray(page)||page.length!==1||page[0].block!==hash||page[0].changes?.length!==keys.length)throw Error('Incomplete channel values');
   const values=new Map(page[0].changes);
   for(const key of keys){
    const raw=values.get(key);
    if(typeof raw!=='string'||raw.length<130)throw Error('Missing channel value');
    if(raw.slice(66,130)===account)ids.push('0x'+key.slice(-64));
   }
  }
  if(keys.length<1000)return ids;
 }
}

function classifyChannel({state,deadline,reserved,work,dispute,forward},block){
 if(state==='Closed')return 'closed';
 if(reserved)return 'reservation';
 if(dispute)return 'dispute';
 if(forward)return 'forward';
 if(state==='Settling'||work)return 'work';
 if((state==='Open'||state==='PendingAck')&&Number.isSafeInteger(deadline)&&deadline<block)return 'expired_without_work';
 if(state==='Open'||state==='PendingAck')return 'live';
 return 'unknown';
}

async function inspectChannels(at,address,ids,block,localWork){
 const q=at.query.computeChannel;
 const [reservations,forwards]=await Promise.all([q.minerCapacityReservations(address),q.forwardChannelsByMiner(address)]);
 const active=new Set(reservations.filter(r=>Number(r.lapsesAt)>block).map(r=>r.channelId.toHex()));
 const rows=[];
 for(let offset=0;offset<ids.length;offset+=16){
  const part=ids.slice(offset,offset+16),values=await q.channels.multi(part);
  for(const [i,opt] of values.entries()){
   if(opt.isNone||opt.unwrap().miner.toString()!==address)throw Error('Channel ownership is unconfirmed');
   const channel=opt.unwrap(),id=part[i],state=channel.state.type;
   const deadline=channel.state.isPendingAck?Number(channel.state.asPendingAck.ackDeadline):Number(channel.openedAt)+Number(channel.sla.maxDuration);
   rows.push({id,state,deadline,reserved:active.has(id),work:localWork.has(id)||channel.transcriptRef.isSome});
  }
 }
 const unclear=rows.filter(r=>r.state!=='Closed'&&!r.reserved&&!r.work);
 for(let i=0;i<unclear.length;i+=8){
  await Promise.all(unclear.slice(i,i+8).map(async row=>{
   const [dispute,escalation,forward,evidence,toploc]=await Promise.all([
    q.disputes(row.id),q.toplocEscalations(row.id),q.forwardPositions(row.id),q.sessionEvidenceRegistrations(row.id),q.channelToplocEvidence(row.id)
   ]);
   Object.assign(row,{dispute:dispute.isSome||escalation.isSome,forward:forward.isSome,work:evidence.isSome||toploc.isSome});
  }));
 }
 return {activeReservations:active.size,forwardChannels:forwards.length,
  channels:rows.filter(r=>r.state!=='Closed').map(r=>({id:r.id,state:r.state,deadline:r.deadline,reason:classifyChannel(r,block)}))};
}

const timeoutSeconds=Number(process.env.FLOP_STOP_READ_TIMEOUT_SECONDS??900);
if(!Number.isSafeInteger(timeoutSeconds)||timeoutSeconds<1||timeoutSeconds>900)throw Error('Invalid stop reader timeout');
const timer=setTimeout(()=>process.exit(124),timeoutSeconds*1000);
try{
 let raw='';for await(const chunk of process.stdin)raw+=chunk;
 const input=JSON.parse(raw);
 if(!Array.isArray(input.localWork)||input.localWork.some(id=>!HASH.test(id)))throw Error('Invalid local evidence');
 const rpc=process.env.FLOP_READ_RPC;
 if(rpc!=='http://host.docker.internal:19944')throw Error('Unapproved private RPC');
 const provider=new HttpProvider(rpc),api=await ApiPromise.create({provider,noInitWarn:true});
 try{
  if(api.genesisHash.toHex()!==GENESIS)throw Error('Wrong genesis');
  async function current(){
   const h=await api.rpc.chain.getFinalizedHead(),at=await api.at(h);
   const [header,health,best,stamp]=await Promise.all([api.rpc.chain.getHeader(h),api.rpc.system.health(),api.rpc.chain.getHeader(),at.query.timestamp.now()]);
   const block=header.number.toNumber(),chainTime=Number(stamp);
   requireCurrentRpc({syncing:health.isSyncing.isTrue,peers:health.peers.toNumber(),best:best.number.toNumber(),finalized:block,chainTime});
   return {at,hash:h.toHex(),block,chainTime};
  }
  if(input.headOnly===true){
   const {block,hash,chainTime}=await current();
   console.log(JSON.stringify({genesis:GENESIS,block,hash,chainTime}));
  }else{
   const snapshot=await current();
   if(input.ids!==undefined&&(!Array.isArray(input.ids)||input.ids.some(id=>!HASH.test(id))))throw Error('Invalid recheck channels');
   const ids=input.ids??await minerChannelIds(provider,snapshot.at,snapshot.hash,input.address);
   const fresh=await current();
   const result=await inspectChannels(fresh.at,input.address,ids,fresh.block,new Set(input.localWork));
   const final=await current();
   if(final.block<fresh.block||Date.now()-fresh.chainTime>60000)throw Error('Stop proof is stale');
   if(final.block>fresh.block){
    const q=final.at.query.computeChannel;
    const [reservations,forwards]=await Promise.all([q.minerCapacityReservations(input.address),q.forwardChannelsByMiner(input.address)]);
    result.activeReservations=Math.max(result.activeReservations,reservations.filter(r=>Number(r.lapsesAt)>final.block).length);
    result.forwardChannels=Math.max(result.forwardChannels,forwards.length);
   }
   console.log(JSON.stringify({genesis:GENESIS,address:input.address,scannedBlock:snapshot.block,block:fresh.block,
    hash:fresh.hash,chainTime:fresh.chainTime,checked_at:new Date().toISOString(),...result}));
  }
 }finally{await api.disconnect();}
}finally{clearTimeout(timer);}
