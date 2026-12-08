// Admission economics and funding of already accepted work are independent gates.
import fs from 'node:fs';
import {randomBytes} from 'node:crypto';
import {requireCurrentRpc} from './rpc-readiness.mjs';
const GENESIS='0x918abd58fb16306b30ef3886514cfaebffecb4de43e82b6f8ec4795c43cfd800';
const UNIT=10n**18n,ZERO='0x'+'00'.repeat(32),SIGNATURE='0x'+'00'.repeat(64);
const IDLE_MS=10*60_000, QUEUE_FRESH_MS=30_000;
const CHANNEL_HISTORY_MS=24*60*60_000;
const TIMEOUT_GRACE_BLOCKS=24, TIMEOUT_FEE_LIMIT=UNIT/10n;
// 269 blocks at the 95th percentile from confirmed acknowledgement to settlement.
export const minimumSessionBlocks=turns=>320+64*(turns-1);
export function remainingSessionBlocks(channel,block){
 const duration=Number(channel.sla.maxDuration);
 const opened=Number(channel.openedAt),attested=Number(channel.lastAttestedAt);
 if(!Number.isSafeInteger(duration)||duration<=0)throw Error('Invalid session duration');
 // On Testnet the stored opening block can precede forceAck. Pending
 // acknowledgements may not yet have a usable attestation block.
 const start=channel.state.isPendingAck?opened:Math.min(opened,attested);
 const deadline=start+duration;
 if(!Number.isSafeInteger(deadline))throw Error('Invalid session deadline');
 return deadline-block;
}
const ceil=(n,d)=>(n+d-1n)/d;
const MINIMUM_ESCROW=12n*UNIT;
const COMPETITIVE_ESCROW=11n*UNIT;
const MARKET_MAX_AGE_MS=8*60_000;
const BALANCE_FLOOR=100n*UNIT;
const MARKET_BALANCE_BUFFER=50n*UNIT;
const MARKET_TRIAL_MODEL='0xf2a08aee12ffc0695999ece482a09fc85dd3d6abed479ea7445533f42cc4da21';
export const DEFAULT_POLICY=Object.freeze({version:15,maxLossFlop:'0'});
export const REFUND_POLICY=Object.freeze({version:16,maxLossFlop:'0'});
const MARKET_POLICY=Object.freeze({...REFUND_POLICY,marketTrial:true});
export function validatePolicy(input){
 if(input?.version===REFUND_POLICY.version&&input.maxLossFlop==='0'&&Object.keys(input).length===2)return REFUND_POLICY;
 if(input?.version===REFUND_POLICY.version&&input.maxLossFlop==='0'&&input.marketTrial===true&&Object.keys(input).length===3)return MARKET_POLICY;
 if(input?.version!==DEFAULT_POLICY.version||input.maxLossFlop!=='0'||
    Object.keys(input).some(k=>!['version','maxLossFlop','economicsFloor'].includes(k)))throw Error('Invalid risk pricing policy');
 if(!Object.hasOwn(input,'economicsFloor'))return DEFAULT_POLICY;
 const evidence=input.economicsFloor;
 if(!evidence||Object.keys(evidence).length!==5||!/^0x[0-9a-f]{64}$/.test(evidence.model)||
    !/^[1-9][0-9]{0,38}$/.test(evidence.feesRaw)||BigInt(evidence.feesRaw)>=2n**128n||
    !Number.isSafeInteger(evidence.count)||evidence.count<1||
    !Number.isSafeInteger(evidence.miners)||evidence.miners<1||evidence.miners>evidence.count||
    !Number.isSafeInteger(evidence.block)||evidence.block<1)throw Error('Invalid economics floor evidence');
 return {...DEFAULT_POLICY,economicsFloor:evidence};
}
// Compare historical starts with a similar multiplier. At this Testnet cadence
// 32 blocks roughly separate evidence submissions. Sample through the configured
// session horizon so slower closes are represented as well.
export function createFeeHistory(api,maxTurns){
 const stride=32;
 const horizon=Math.ceil(minimumSessionBlocks(maxTurns)/stride);
 const samples=new Map();
 return async function historicalQuote(head,currentMultiplier){
  const end=head-head%stride,first=end-(159+horizon)*stride;
  if(first<=0)throw Error('Insufficient finalized fee history');
  for(const height of samples.keys())if(height<first||height>end)samples.delete(height);
  const missing=[];
  for(let height=first;height<=end;height+=stride)if(!samples.has(height))missing.push(height);
  for(let i=0;i<missing.length;i+=8){
   await Promise.all(missing.slice(i,i+8).map(async height=>{
    const hash=await api.rpc.chain.getBlockHash(height);
    const multiplier=BigInt((await api.query.transactionPayment.nextFeeMultiplier.at(hash)).toString());
    if(multiplier<=0n)throw Error('Historical multiplier unavailable');
    samples.set(height,{height,hash,multiplier});
   }));
  }
  const starts=[];
  for(let height=first;height<=end-horizon*stride;height+=stride){
   const diff=samples.get(height).multiplier-currentMultiplier;
   starts.push({height,distance:diff<0n?-diff:diff});
  }
  starts.sort((a,b)=>a.distance<b.distance?-1:a.distance>b.distance?1:b.height-a.height);
  // Pool future observations for the 24 closest starts. Reprice the actual
  // signed payloads at the 90th percentile observed within these sessions.
  const forward=[];
  for(const start of starts.slice(0,24)){
   for(let j=1;j<=horizon;j++)forward.push(samples.get(start.height+j*stride));
  }
  forward.sort((a,b)=>a.multiplier<b.multiplier?-1:a.multiplier>b.multiplier?1:0);
  return {...forward[Math.ceil(forward.length*0.9)-1],first,end,stride};
 };
}
const formatted=raw=>raw===undefined||raw===null?null:`${BigInt(raw)/UNIT}.${(BigInt(raw)%UNIT).toString().padStart(18,'0').replace(/0+$/,'')||'0'}`;
export function lifecycleFees(fees,turns=1,evidenceCap=null){
 const names=['force_ack','activation','transcript','toploc','settle','repair','finalize'];
 if(Object.keys(fees).length!==names.length||names.some(k=>typeof fees[k]!=='bigint'||fees[k]<=0n))throw Error('Incomplete lifecycle fee quote');
 if(!Number.isSafeInteger(turns)||turns<1||turns>1024)throw Error('Invalid costed turns');
 // One activation registration per possible turn; one final transcript/TOPLOC.
 // Settlement quotes carry maxTurns leaves, so fewer-turn opens are conservative.
 if(evidenceCap!==null&&(typeof evidenceCap!=='bigint'||evidenceCap<=0n))throw Error('Invalid evidence fee cap');
 const net=fee=>evidenceCap!==null&&fee>evidenceCap?evidenceCap:fee;
 const activation=net(fees.activation),transcript=net(fees.transcript),count=BigInt(turns);
 const common=fees.force_ack+activation*count+transcript+fees.toploc;
 const normal=common+fees.settle,recovery=common+fees.repair+fees.finalize;
 // The signer processes one transaction at a time. Each evidence call must
 // fund its full precharge plus fees already spent. The refund is available
 // before the next call. Also fund a cooperative attempt followed by recovery.
 const lastActivationPeak=fees.force_ack+activation*(count-1n)+fees.activation;
 const transcriptPeak=fees.force_ack+activation*count+fees.transcript;
 const closingPeak=normal+fees.repair+fees.finalize;
 const reserve=[lastActivationPeak,transcriptPeak,closingPeak].reduce((a,b)=>a>b?a:b);
 return {normal,recovery,admission:normal>recovery?normal:recovery,reserve};
}
export function evaluate({price,base,minerShare,fees,spotFees=fees,available,liveAvailable=available,deposit,multiplier=UNIT,escrow,turns=1,maxTurns=4,committedSessions=0,market=null,model,policy=DEFAULT_POLICY,evidenceCap=null}){
 const settings=validatePolicy(policy);
 for(const x of [price,base,minerShare,available,liveAvailable,deposit,multiplier,...Object.values(fees)])
  if(typeof x!=='bigint'||x<0n)throw Error('Invalid economic input');
 if(price===0n||minerShare===0n||minerShare>1000n||!Number.isSafeInteger(maxTurns)||maxTurns<1||maxTurns>1024||!Number.isSafeInteger(turns)||turns<1||turns>maxTurns)throw Error('Unsupported economic profile');
 if(!Number.isSafeInteger(committedSessions)||committedSessions<0)throw Error('Invalid liabilities');
 const capped=settings.version===REFUND_POLICY.version&&evidenceCap!==null;
 const cap=capped?evidenceCap:null;
 const riskPaths=lifecycleFees(fees,turns,cap);
 const balance=available<liveAvailable?available:liveAvailable;
 const riskCommitted=lifecycleFees(fees,maxTurns,cap).reserve;
 const riskReserve=deposit+riskPaths.reserve+riskCommitted*BigInt(committedSessions);
 const trialEligible=settings.marketTrial&&model===MARKET_TRIAL_MODEL&&capped&&turns===1&&committedSessions===0;
 const trialPaths=trialEligible?lifecycleFees(spotFees,turns,cap):null;
 const trialReserve=trialPaths?deposit+ceil(trialPaths.reserve*11n,10n)+MARKET_BALANCE_BUFFER:null;
 const trial=trialReserve!==null&&balance>=trialReserve;
 const reserve=trial?trialReserve:riskReserve;
 const relaxed=!capped&&balance>reserve+BALANCE_FLOOR;
 const paths=trial?trialPaths:relaxed?lifecycleFees(spotFees,turns):riskPaths;
 const protocolFloor=base+price;
 const discountMargin=ceil(paths.normal,10n);
 const median=settings.economicsFloor?.model===model?settings.economicsFloor??null:null;
 const economyEscrow=median?ceil((BigInt(median.feesRaw)+1n)*1000n,minerShare):null;
 const observed=market?.share_ppt===Number(minerShare)&&market.settlements>=20&&market.discount_settlements>=5&&market.discount_buyers>=3;
 const competitive=!median&&relaxed&&turns===1&&observed&&protocolFloor<=COMPETITIVE_ESCROW&&
  paths.normal+discountMargin<=COMPETITIVE_ESCROW*minerShare/1000n;
 const targetMargin=!trial&&(!relaxed||competitive)?discountMargin:0n;
 const lossLimit=trial?5n*UNIT:0n;
 const minimumOrder=trial?625n*UNIT/100n:capped?protocolFloor:economyEscrow??(competitive?COMPETITIVE_ESCROW:MINIMUM_ESCROW);
 // The installed SDK's cooperative close signs the full reserved amount.
 // A failed session or recovery can have different fees and proceeds.
 const requiredPayment=paths.normal+targetMargin>lossLimit?paths.normal+targetMargin-lossLimit:0n;
 const costFloor=ceil(requiredPayment*1000n,minerShare);
 const offerFloor=protocolFloor>minimumOrder?protocolFloor:minimumOrder;
 const minEscrow=costFloor>offerFloor?costFloor:offerFloor;
 if(escrow!==undefined&&(typeof escrow!=='bigint'||escrow<0n))throw Error('Invalid escrow');
 const payment=(escrow??minEscrow)*minerShare/1000n;
 const loss=paths.normal>payment?paths.normal-payment:0n;
 const reason=balance<reserve?'fee_reserve_low':escrow!==undefined&&escrow<protocolFloor?'protocol_floor':
  escrow!==undefined&&escrow<minimumOrder?'minimum_escrow':payment<requiredPayment?'cost_coverage':'ready';
 const strictCost=ceil((riskPaths.normal+ceil(riskPaths.normal,10n))*1000n,minerShare);
 return {policy_version:settings.version,policy_mode:'balance_first',accepting:reason==='ready',reason,
  pricing_tier:trial?'current_fees':relaxed?'current_fees':'risk_adjusted',balance_floor_raw:String(trial?MARKET_BALANCE_BUFFER:BALANCE_FLOOR),live_available_raw:String(liveAvailable),
  strict_min_escrow_raw:String([strictCost,protocolFloor,economyEscrow??(capped?protocolFloor:MINIMUM_ESCROW)].reduce((a,b)=>a>b?a:b)),
  minimum_order_escrow_raw:String(minimumOrder),
  market_pricing:trial?'market_trial':capped?'refund_adjusted':median?'economics_floor':competitive?'competitive':!market?'market_unavailable':!observed?'limited_demand':'standard_price',
  economics_floor:median,
  min_escrow_raw:String(minEscrow),protocol_floor_raw:String(protocolFloor),loss_limit_raw:String(lossLimit),idle_loss_limit_raw:'0',target_margin_raw:String(targetMargin),
  estimated_loss_raw:String(loss),normal_fees_raw:String(paths.normal),recovery_fees_raw:String(paths.recovery),
  reserve_raw:String(reserve),available_raw:String(available),deposit_raw:String(deposit),active_capacity_reservations:committedSessions,
  evidence_fee_cap_raw:cap===null?null:String(cap),committed_reserve_per_session_raw:String(riskCommitted),
  max_new_turns:turns,max_direct_turns:maxTurns,base_per_turn_raw:String(base),miner_share_ppt:String(minerShare),
  min_session_blocks:minimumSessionBlocks(turns),
  fee_multiplier_raw:String(multiplier),estimated_payment_raw:String(payment)};

}
export function createFeeGuard({api,address,model,enclaveKey,maxTurns=4,root='/data/audit-evidence',now=Date.now,onError}){
 if(!Number.isSafeInteger(maxTurns)||maxTurns<1||maxTurns>1024)throw Error('Invalid maximum turns');
 const path=root+'/fee-policy-status.json',existingPath=root+'/fee-policy-existing.json',configPath=root+'/fee-policy-config.json';
 const historyPath=root+'/channel-decisions.jsonl';
 let current={accepting:false,reason:'fee_quote_unavailable'},checked=0,pending,completionCheck=null,lastDecision=null;
 let reservedIds=[],idleSince=now(),queue=null,sessionCount=null,offerExpiry=0n,offerExpiryKnown=false;
 const holdPath=root+'/fee-policy-loss-holds.json';
 const hashPattern=/^0x[0-9a-f]{64}$/,rawPattern=/^(0|[1-9][0-9]*)$/;
 const stopPath=root+'/stop-drain.json',offerPath=root+'/issued-offer-expiry.json',boot=randomBytes(16).toString('hex');
 function stopMarker(){
  try{
   const marker=JSON.parse(fs.readFileSync(stopPath,'utf8'));
   if(marker.genesis===GENESIS&&marker.address===address&&/^[0-9a-f]{32}$/.test(marker.id)&&
      /^[0-9a-f]{32}$/.test(marker.boot)&&['draining','sealed'].includes(marker.phase))return marker.boot===boot?marker:null;
  }catch(error){if(error.code==='ENOENT')return null;}
  return {phase:'invalid'};
 }
 function rememberOfferExpiry(value){
  const tmp=offerPath+'.tmp';
  fs.writeFileSync(tmp,JSON.stringify({genesis:GENESIS,address,expires:String(value)}),{mode:0o600,flush:true});
  fs.renameSync(tmp,offerPath);
  offerExpiry=value;offerExpiryKnown=true;
 }
 try{
  const previous=JSON.parse(fs.readFileSync(offerPath,'utf8'));
  if(previous.genesis===GENESIS&&previous.address===address&&rawPattern.test(previous.expires)){
   offerExpiry=BigInt(previous.expires);offerExpiryKnown=true;
  }
 }catch{ /* The first finalized quote covers offers issued before this version. */ }
 let holds=null,ledger=null,timeoutCheck=null,timeoutRunning=false;
 const timeoutRetryAt=new Map();
 const decisionsByChannel=new Map(),history=[];
 let records=[],rejectionCounts=Object.create(null),historyError=false,historyDirty=false;
 const outcome=decision=>`${decision.accepting}:${decision.reason}`;
 const validDecision=decision=>decision&&hashPattern.test(decision.channel)&&Number.isFinite(Date.parse(decision.checked_at))&&
  typeof decision.accepting==='boolean'&&/^[a-z_]{1,60}$/.test(decision.reason);
 function includeDecision({genesis,address:owner,model:recordModel,decision}){
  if(genesis!==GENESIS||owner!==address||recordModel!==model)return;
  decisionsByChannel.set(decision.channel,outcome(decision));
  if(!decision.accepting)rejectionCounts[decision.reason]=(rejectionCounts[decision.reason]??0)+1;
  history.push(decision);
  if(history.length>30)history.shift();
 }
 function pruneHistory(){
  const cutoff=now()-CHANNEL_HISTORY_MS;
  const retained=records.filter(record=>Date.parse(record.decision.checked_at)>=cutoff);
  if(retained.length!==records.length){
   records=retained;
   decisionsByChannel.clear();history.length=0;rejectionCounts=Object.create(null);
   for(const record of records)includeDecision(record);
   historyDirty=true;
  }
  if(!historyDirty)return;
  try{
   const tmp=historyPath+'.tmp';
   fs.writeFileSync(tmp,records.map(record=>JSON.stringify(record)+'\n').join(''),{mode:0o600,flush:true});
   fs.renameSync(tmp,historyPath);
   historyDirty=false;
  }catch{historyError=true;}
 }
 function archiveDecision(decision,version){
  pruneHistory();
  if(!validDecision(decision)||Date.parse(decision.checked_at)<now()-CHANNEL_HISTORY_MS||decisionsByChannel.get(decision.channel)===outcome(decision))return;
  const record={genesis:GENESIS,address,model,policy_version:version,decision};
  try{
   fs.appendFileSync(historyPath,JSON.stringify(record)+'\n',{mode:0o600,flush:true});
   records.push(record);
   includeDecision(record);
  }catch{historyError=true;}
 }
 try{
  for(const line of fs.readFileSync(historyPath,'utf8').split('\n')){
   if(!line)continue;
   try{
    const record=JSON.parse(line);
    if(!validDecision(record?.decision))throw Error('Invalid channel decision');
    records.push(record);
    includeDecision(record);
   }catch{historyError=true;historyDirty=true;}
  }
 }catch(error){if(error.code!=='ENOENT')historyError=true;}
 lastDecision=history.at(-1)??null;
 pruneHistory();
 try{
  const previous=JSON.parse(fs.readFileSync(path,'utf8'));
  const decision=previous.last_channel_decision;
  if(previous.genesis===GENESIS&&previous.address===address&&previous.model===model&&validDecision(decision)&&
     (!lastDecision||Date.parse(decision.checked_at)>=Date.parse(lastDecision.checked_at))){
   lastDecision=decision;
   archiveDecision(decision,previous.policy_version);
  }
 }catch{ /* The current decision can be restored from the archive. */ }
 function loadHolds(){
  const data=JSON.parse(fs.readFileSync(holdPath,'utf8'));
  if(data.genesis!==GENESIS||data.address!==address||!data.holds||Array.isArray(data.holds)||typeof data.holds!=='object')throw Error('Invalid loss reservations');
  for(const [id,h] of Object.entries(data.holds)){
   if(!hashPattern.test(id)||!rawPattern.test(h.loss)||!Number.isSafeInteger(h.block)||h.block<0)throw Error('Invalid loss reservation');
  }
  return data.holds;
 }
 function storeHolds(next){
  fs.writeFileSync(holdPath+'.tmp',JSON.stringify({genesis:GENESIS,address,holds:next}),{mode:0o600,flush:true});
  fs.renameSync(holdPath+'.tmp',holdPath);holds=next;
 }
 async function refreshLedger(block,nonce){
  ledger=null;
  try{
   holds=loadHolds();
   const l=JSON.parse(fs.readFileSync(root+'/fee-policy-ledger.json','utf8')),age=now()-Date.parse(l.checked_at);
   if(l.schema!==1||l.genesis!==GENESIS||l.address!==address||l.complete!==true||!Number.isFinite(age)||age< -15000||age>120000||
      !Number.isSafeInteger(l.head)||l.head<=0||l.head>block||!hashPattern.test(l.hash)||l.nonce!==nonce||
      !rawPattern.test(l.gross_raw)||!rawPattern.test(l.fees_raw)||!l.channel_fees||typeof l.channel_fees!=='object'||
      (await api.rpc.chain.getBlockHash(l.head)).toHex()!==l.hash)return;
   const ids=Object.keys(holds).filter(id=>holds[id].block<=l.head);
   if(ids.length){
    const atLedger=await api.at(l.hash),channels=await atLedger.query.computeChannel.channels.multi(ids);
    if(channels.length!==ids.length)return;
    const next={...holds};
    for(let i=0;i<ids.length;i++){
     const c=channels[i];if(c.isSome&&c.unwrap().miner.toString()===address&&c.unwrap().state.isClosed)delete next[ids[i]];
    }
    if(Object.keys(next).length!==Object.keys(holds).length)storeHolds(next);
   }
   ledger=l;
  }catch{ledger=null;}
 }
 function budget(exclude=null){
  if(!ledger||!holds)return {surplus_ready:false,surplus_available_raw:'0'};
  const net=BigInt(ledger.gross_raw)-BigInt(ledger.fees_raw);
  let reserved=0n;
  for(const [id,h] of Object.entries(holds)){
   if(id===exclude)continue;
   const outstanding=BigInt(h.loss)-BigInt(ledger.channel_fees[id]??'0');
   if(outstanding>0n)reserved+=outstanding;
  }
  return {surplus_ready:true,surplus_net_raw:String(net),surplus_reserved_raw:String(reserved),
   surplus_available_raw:String(net>reserved?net-reserved:0n),surplus_head:ledger.head};
 }
 function markBusy(){idleSince=now();}
 function observeQueue(block,complete,rows){
  const at=now();
  if(!complete||!queue||at-queue.at>QUEUE_FRESH_MS||sessionCount?.()>0)markBusy();
  queue={block,at,complete,rows};
 }
 function idleState(s,id=null){
  const at=now(),block=BigInt(s.block);
  const recent=queue?.complete&&at>=queue.at&&at-queue.at<=QUEUE_FRESH_MS&&block-queue.block<=4n&&queue.block<=block;
  const seconds=Math.max(0,Math.ceil((idleSince+IDLE_MS-at)/1000));
  const reason=!recent||!sessionCount?'queue_unknown':sessionCount()>0||reservedIds.some(key=>key!==id)||s.forward_channels?'occupied':
   block<=offerExpiry?'outstanding_offer':seconds?'idle_wait':'idle';
  return {reason,seconds};
 }
 let existing;
 try{const p=JSON.parse(fs.readFileSync(existingPath,'utf8'));
  if(p.genesis!==GENESIS||p.address!==address||!Array.isArray(p.ids)||p.ids.some(x=>!/^0x[0-9a-f]{64}$/.test(x)))throw Error();
  existing=new Set(p.ids);
 }catch{throw Error('Fee guard requires the reviewed existing-channel inventory');}
 const tracked=new Set(existing);
 const liabilities=(forwardCount,except)=>{
  const ids=new Set([...reservedIds,...tracked]);
  if(except)ids.delete(except);
  return Math.max(ids.size,sessionCount?.()??0)+forwardCount;
 };
 function stopSnapshot(){
  const stop=stopMarker();
  return {genesis:GENESIS,address,boot,id:stop?.id??null,phase:stop?.phase??null,
   offer_expiry:offerExpiryKnown?String(offerExpiry):null,sessions:sessionCount?.()??null,checked_at_ms:now()};
 }
 const save=()=>{
  pruneHistory();
  const tmp=path+'.tmp';fs.writeFileSync(tmp,JSON.stringify({...current,last_completion_check:completionCheck,last_channel_decision:lastDecision,last_timeout_check:timeoutCheck,
   stop_drain:stopSnapshot(),
   channel_history:{recent:[...history].reverse(),rejections:rejectionCounts,window_hours:24,error:historyError}}),{mode:0o600});fs.renameSync(tmp,path);
 };

 function recordDecision(channel,quote,assessment){
  lastDecision={channel,checked_at:new Date(now()).toISOString(),block:quote.block,...assessment};
  archiveDecision(lastDecision,quote.policy_version);
  save();
 }
 const hex=id=>typeof id==='string'?id:'0x'+Buffer.from(id).toString('hex');
 const remember=id=>{
  const key=hex(id);markBusy();tracked.add(key);checked=0;
  if(existing.has(key))return;
  const tmp=existingPath+'.tmp';fs.writeFileSync(tmp,JSON.stringify({genesis:GENESIS,address,ids:[...existing,key]}),{mode:0o600});
  fs.renameSync(tmp,existingPath);existing.add(key);
 };
 function readPolicy(){return validatePolicy(JSON.parse(fs.readFileSync(configPath,'utf8')));}
 async function context(){
  if(api.genesisHash.toHex()!==GENESIS)throw Error('Wrong chain');
  for(let attempt=0;;attempt++){
   const hash=await api.rpc.chain.getFinalizedHead();
   const [at,header,health,best]=await Promise.all([
    api.at(hash),api.rpc.chain.getHeader(hash),api.rpc.system.health(),api.rpc.chain.getHeader()
   ]);
   const chainTime=Number((await at.query.timestamp.now()).toString());
   try{
    requireCurrentRpc({syncing:health.isSyncing.isTrue,peers:health.peers.toNumber(),best:best.number.toNumber(),finalized:header.number.toNumber(),chainTime},now());
    return {hash,at,header,best};
   }catch(error){
    if(attempt!==0||error.code!=='RPC_NOT_CURRENT')throw error;
   }
  }
 }
 const toBig=x=>BigInt(x.toString());
 const evidenceCapAt=at=>toBig(at.consts.computeChannel.sessionEvidenceInclusionFeeCap??0n);
 async function refreshTrackedChannels(at,block){
  const ids=[...tracked];
  const ackWindow=toBig(at.consts.computeChannel.ackWindow);
  for(let offset=0;offset<ids.length;offset+=32){
   const batch=ids.slice(offset,offset+32),states=await at.query.computeChannel.channels.multi(batch);
   if(states.length!==batch.length)throw Error('Incomplete committed-channel read');
   for(const [index,value] of states.entries()){
    const channel=value.isSome?value.unwrap():null;
    const active=channel?.state.isOpen||channel?.state.isSettling||
     (channel?.state.isPendingAck&&toBig(channel.openedAt)+ackWindow>=block);
    if(!active||channel.miner.toString()!==address)tracked.delete(batch[index]);
   }
  }
 }
 const historicalQuote=createFeeHistory(api,maxTurns);
 async function marketSample(header){
  try{
   const m=JSON.parse(fs.readFileSync(root+'/fee-policy-market.json','utf8'));
   const age=now()-m.chain_time*1000;
   if(m.genesis!==GENESIS||m.model!==model||!Number.isFinite(age)||age<0||age>MARKET_MAX_AGE_MS||
      !Number.isSafeInteger(m.block)||m.block<1||m.block>header.number.toNumber()||!hashPattern.test(m.hash)||
      ![m.settlements,m.discount_settlements,m.discount_buyers].every(n=>Number.isSafeInteger(n)&&n>=0)||
      m.discount_buyers>m.discount_settlements||m.discount_settlements>m.settlements||
      (await api.rpc.chain.getBlockHash(m.block)).toHex()!==m.hash)return null;
   return {block:m.block,share_ppt:m.share_ppt,settlements:m.settlements,
    discount_settlements:m.discount_settlements,discount_buyers:m.discount_buyers};
  }catch{return null;}
 }
 async function quote(){
  let configValid=false,policy=DEFAULT_POLICY;
  try{
   policy=readPolicy();configValid=true;
   const {hash,at,header,best}=await context();
   const market=await at.query.modelRegistry.marketStates(model);if(!market.isSome)throw Error('No price');
   const price=toBig(market.unwrap().epochPricePerGflop);
   const live=best.hash.eq(hash)?at:await api.at(best.hash);
   const refundPolicy=policy.version===REFUND_POLICY.version;
   const finalCap=refundPolicy?evidenceCapAt(at):0n,liveCap=refundPolicy?evidenceCapAt(live):0n;
   const evidenceCap=finalCap>0n&&liveCap>0n?(finalCap>liveCap?finalCap:liveCap):null;
   const [finalMultiplier,liveMultiplier]=await Promise.all([at,live].map(async view=>toBig(await view.query.transactionPayment.nextFeeMultiplier())));
   const multiplier=finalMultiplier>liveMultiplier?finalMultiplier:liveMultiplier;
   const risk=await historicalQuote(header.number.toNumber(),multiplier);
   const historicalView=await api.at(risk.hash);
   const reservations=view=>view.query.computeChannel.minerCapacityReservations(address);
   const activeIds=async (view,block)=>(await reservations(view)).filter(r=>toBig(r.lapsesAt)>toBig(block)).map(r=>r.channelId.toHex());
   const active=await activeIds(at,header.number);
   if(refundPolicy&&live!==at)active.push(...await activeIds(live,best.number));
   const reserved=[...new Set(active)];
   // A buyer may already hold its own on-chain reservation before the first
   // HTTP open. Only other reservations compete with that specific request.
   if(reservedIds.some(key=>!reserved.includes(key))||reserved.length>1)markBusy();
   reservedIds=reserved;
   const forwards=view=>view.query.computeChannel.forwardChannelsByMiner(address);
   const finalizedForwards=(await forwards(at)).length;
   const forwardCount=refundPolicy&&live!==at?Math.max(finalizedForwards,(await forwards(live)).length):finalizedForwards;
   if(refundPolicy)await refreshTrackedChannels(at,toBig(header.number));
   if(forwardCount||sessionCount?.()>0)markBusy();
   const account=await at.query.system.account(address),channel=api.tx.computeChannel;
   const liveAccount=live===at?account:await live.query.system.account(address);
   const ref={commitment:ZERO,provider_id:0,retention:'Ephemeral'};
   const turn={leaf_version:'V3',turn_index:0,h_in:ZERO,h_out:ZERO,g_n:1,decode_policy_hash:ZERO,h_ids:ZERO,
    toploc_commitment_hash:ZERO,miner_recv_ms:0,miner_done_ms:1,latency_ms:1,enclave_sig:SIGNATURE,merkle_path:Array.from({length:64},()=>[ZERO,false])};
   const settlement=[ZERO,ZERO,maxTurns,model,SIGNATURE,ref,Array.from({length:maxTurns},(_,i)=>({...turn,turn_index:i}))];
   const calls={force_ack:channel.forceAck(ZERO,enclaveKey),activation:channel.registerSessionEvidence(ZERO,{Activation:0},ZERO,65536),
    transcript:channel.registerSessionEvidence(ZERO,'Transcript',ZERO,65536),toploc:channel.submitToplocEvidence(ZERO,ZERO),
    settle:channel.settle(...settlement),repair:channel.forceSettle(...settlement),finalize:channel.finalize(ZERO)};
   // Both runtimes price the identical signed-length payload, including nonce and era.
   // These dummy signatures are used exclusively for read-only fee queries.
   const options={blockHash:hash,genesisHash:api.genesisHash,nonce:account.nonce,
    era:api.createType('ExtrinsicEra',{current:header.number.toNumber(),period:64}),runtimeVersion:api.runtimeVersion,
    signedExtensions:api.registry.signedExtensions,version:api.extrinsicVersion,tip:0};
   const fees={},finalFees={},liveFees={},spotFees={};
   for(const [name,tx] of Object.entries(calls)){
    const bytes=tx.signFake(address,options).toU8a();
    const cost=async view=>toBig((await view.call.transactionPaymentApi.queryInfo(bytes,bytes.length)).partialFee);
    const [finalFee,liveFee,riskFee]=await Promise.all([cost(at),cost(live),cost(historicalView)]);
    if(finalFee<=0n||liveFee<=0n||riskFee<=0n)throw Error('Missing admission fee');
    finalFees[name]=finalFee;liveFees[name]=liveFee;fees[name]=[finalFee,liveFee,riskFee].reduce((a,b)=>a>b?a:b);
    spotFees[name]=finalFee>liveFee?finalFee:liveFee;
   }
   if(now()-Number(await at.query.timestamp.now())>90000||Math.abs((await api.rpc.chain.getHeader()).number.toNumber()-best.number.toNumber())>8)throw Error('Fee quote moved during sampling');
   const marketSampleAtHead=await marketSample(header);
   const committedSessions=refundPolicy?liabilities(forwardCount):reservedIds.length;
   const inputs={price,multiplier,committedSessions,policy,evidenceCap,maxTurns,model,market:marketSampleAtHead,base:toBig(at.consts.computeChannel.basePerTurn),
    minerShare:toBig(at.consts.computeChannel.inferenceFeeMinerSharePpt),fees,spotFees,available:toBig(account.data.free)-toBig(account.data.frozen),
    liveAvailable:toBig(liveAccount.data.free)-toBig(liveAccount.data.frozen),
    deposit:toBig(at.consts.balances.existentialDeposit)};
   // Advertise the cheapest supported offer. Include more turns whenever
   // they fit the same buyer minimum and the available signing balance.
   let selected=evaluate({...inputs,turns:1});
   for(let turns=2;turns<=maxTurns;turns++){
    const candidate=evaluate({...inputs,turns});
   if(selected.market_pricing==='market_trial'||!candidate.accepting||candidate.min_escrow_raw!==selected.min_escrow_raw)break;
    selected=candidate;
   }
   current={schema:'flop.fee-policy.v1',genesis:GENESIS,address,model,checked_at:new Date(now()).toISOString(),checked_at_ms:now(),
    block:header.number.toString(),block_hash:hash.toHex(),config_valid:true,fees:Object.fromEntries(Object.entries(fees).map(([k,v])=>[k,String(v)])),
    spot_fees:Object.fromEntries(Object.entries(spotFees).map(([k,v])=>[k,String(v)])),
    risk_block:risk.height,risk_history_start:risk.first,risk_history_end:risk.end,risk_sample_stride:risk.stride,
    forward_channels:forwardCount,...selected,active_capacity_reservations:reservedIds.length,committed_sessions:committedSessions,
    market_sample:marketSampleAtHead,live_quote_block:best.number.toNumber(),
    finalized_fees:Object.fromEntries(Object.entries(finalFees).map(([k,v])=>[k,String(v)])),
    live_fees:Object.fromEntries(Object.entries(liveFees).map(([k,v])=>[k,String(v)])),
    finalized_normal_raw:String(lifecycleFees(finalFees,selected.max_new_turns,evidenceCap).normal),
    live_normal_raw:String(lifecycleFees(liveFees,selected.max_new_turns,evidenceCap).normal)};
   if(!offerExpiryKnown){
    const blockTime=toBig(at.consts.babe.expectedBlockTime);
    if(blockTime<=0n)throw Error('Missing expected block time');
    // Cover both legacy standing offers (600 seconds of blocks) and direct offers (90 blocks).
    const standing=ceil(600000n,blockTime);
    rememberOfferExpiry(BigInt(current.block)+(standing>90n?standing:90n));
   }
   await refreshLedger(header.number.toNumber(),Number(account.nonce?.toString()));
   Object.assign(current,budget());
   const idle=idleState(current);
   Object.assign(current,{idle_reason:idle.reason,idle_wait_remaining_seconds:idle.seconds,idle_wait_seconds:IDLE_MS/1000,
    pending_requests:queue?.complete?queue.rows.length:null});

  }catch(error){markBusy();onError?.(error);current={schema:'flop.fee-policy.v1',policy_version:policy.version,genesis:GENESIS,address,model,
   checked_at:new Date(now()).toISOString(),checked_at_ms:now(),config_valid:configValid,accepting:false,reason:configValid?'fee_quote_unavailable':'policy_config_invalid'};}
  checked=now();save();return current;
 }
 async function status(force=false){if(!force&&now()-checked<15000)return current;if(!pending)pending=quote().finally(()=>{pending=undefined});return pending;}
 const hold=message=>{const e=Error(message);e.code='FEE_POLICY';e.status=503;return e;};
 const canTimeout=(value,block)=>{
  if(!value.isSome)return false;
  const c=value.unwrap(),deadline=Number(c.openedAt)+Number(c.sla.maxDuration);
  return c.miner.toString()===address&&c.state.isOpen&&Number.isSafeInteger(deadline)&&block>deadline+TIMEOUT_GRACE_BLOCKS;
 };
 const timeoutCandidates=()=>{
  const age=now()-Date.parse(ledger?.checked_at);
  return age>=-15000&&age<=120000&&Array.isArray(ledger?.expired_channels)?
   ledger.expired_channels.filter(id=>hashPattern.test(id)).slice(0,32):[];
 };
 async function checkTimeout(tx){
  readPolicy();
  if(!current.accepting)throw hold('Timeout maintenance is paused');
  const id=hex(tx.method.args[0]);
  if(!timeoutCandidates().includes(id))throw hold('Timeout has no funding authorization');
  const {at,header,best}=await context();
  if(!hashPattern.test(id)||!canTimeout(await at.query.computeChannel.channels(id),header.number.toNumber()))throw hold('Channel is not eligible for timeout');
  const live=await api.at(best.hash),channels=live.query.computeChannel;
  const [channel,dispute,escalation,forward]=await Promise.all([
   channels.channels(id),channels.disputes(id),channels.toplocEscalations(id),channels.forwardPositions(id)
  ]);
  if(!canTimeout(channel,best.number.toNumber())||dispute.isSome||escalation.isSome||forward.isSome)throw hold('Channel is active or disputed');
  const [quoted,account]=await Promise.all([tx.paymentInfo(address),at.query.system.account(address)]);
  const fee=toBig(quoted.partialFee),available=toBig(account.data.free)-toBig(account.data.frozen);
  if(fee<=0n||fee>TIMEOUT_FEE_LIMIT||available<BigInt(current.reserve_raw)+fee)throw hold('Timeout fee or operating reserve exceeded');
  return fee;
 }
 async function closeExpired(submit,signerReady){
  if(timeoutRunning||!signerReady())return;
  timeoutRunning=true;
  try{
   const s=await status(true);
   if(!s.accepting)return;
   const ids=timeoutCandidates().filter(id=>(timeoutRetryAt.get(id)??0)<=now());
   if(!ids.length)return;
   const {at,header}=await context();
   const states=await at.query.computeChannel.channels.multi(ids);
   const id=ids.find((_,i)=>canTimeout(states[i],header.number.toNumber()));
   if(!id)return;
   timeoutRetryAt.set(id,now()+10*60_000);
   const fee=await checkTimeout(api.tx.computeChannel.timeout(id));
   await submit(id);
   timeoutCheck={channel:id,block:header.number.toNumber(),fee_quote_raw:String(fee),checked_at:new Date(now()).toISOString()};
   save();
  }catch(error){
   if(error?.code!=='FEE_POLICY')onError?.(error);
  }finally{timeoutRunning=false;}
 }
 async function funded(intent){
  // The signer provides the exact call before creating its durable fence.
  let tx=intent;
  if(intent&&typeof intent.section==='string'){
   const factory=api.tx[intent.section]?.[intent.method];if(!factory||!Array.isArray(intent.args))throw hold('Unknown signing intent');
   tx=factory(...intent.args);
  }
  const method=tx?.method,section=method?.section,name=method?.method;
  const administrative=(section==='hwCalibration'&&
   ['declareGpuInventory','acceptBenchmarkBurst','renewBenchmarkCap','requestRecoveryRenewal'].includes(name))||
   (section==='computeChannel'&&name==='setCapacityReservationRate');
  if(administrative){
   if(stopMarker())throw hold('Administrative signing paused for shutdown');
   const {hash,at,best}=await context();
   const live=best.hash.eq(hash)?at:await api.at(best.hash);
   const [quoted,finalAccount,liveAccount]=await Promise.all([
    tx.paymentInfo(address),at.query.system.account(address),live.query.system.account(address)
   ]);
   const fee=toBig(quoted.partialFee),required=fee+toBig(at.consts.balances.existentialDeposit);
   if(fee<=0n||[finalAccount,liveAccount].some(account=>toBig(account.data.free)-toBig(account.data.frozen)<required))
    throw hold('Administrative fee and deposit are not funded');
   if(stopMarker())throw hold('Administrative signing paused for shutdown');
   checked=0;
   return;
  }
  if(section==='computeChannel'&&name==='timeout'){
   await checkTimeout(tx);
   return;
  }
  const completion=section==='computeChannel'&&['registerSessionEvidence','submitToplocEvidence','settle','forceSettle','finalize'].includes(name);
  if(completion){
   const id=hex(method.args[0]);if(!/^0x[0-9a-f]{64}$/.test(id)||!existing.has(id))throw hold('Completion requires a known accepted channel');
   const {hash,at,header,best}=await context(),value=await at.query.computeChannel.channels(id);
   if(!value.isSome)throw hold('Accepted channel unavailable');
   const channel=value.unwrap();
   if(channel.miner.toString()!==address||!(channel.state.isOpen||channel.state.isSettling))throw hold('Channel is not this miner\'s accepted obligation');
   const live=best.hash.eq(hash)?at:await api.at(best.hash);
   const [quoted,finalBalance,liveBalance]=await Promise.all([tx.paymentInfo(address),...[at,live].map(async view=>{
    const {data}=await view.query.system.account(address);return toBig(data.free)-toBig(data.frozen);
   })]);
   const fee=toBig(quoted.partialFee);if(fee<=0n)throw hold('Unknown completion fee');
   const available=finalBalance<liveBalance?finalBalance:liveBalance;
   const required=toBig(at.consts.balances.existentialDeposit)+fee;
   completionCheck={checked_at:new Date(now()).toISOString(),block:header.number.toString(),channel:id,call:name,
    fee_raw:String(fee),required_raw:String(required),available_raw:String(available),allowed:available>=required};
   save();checked=0;
   if(available<required)throw hold('Actual completion fee and deposit are not funded');
   return;
  }
  const s=await status(true);
  if(section==='computeChannel'&&name==='forceAck'){
   if(stopMarker())throw hold('New work paused for shutdown');
   if(!s.accepting&&!(s.policy_version===REFUND_POLICY.version&&s.reason==='fee_reserve_low')){
    recordDecision(hex(method.args[0]),s,{mode:'policy',accepting:false,reason:s.reason});
    throw hold('New work paused: '+s.reason);
   }
   const id=hex(method.args[0]),at=await api.at(s.block_hash),channel=await at.query.computeChannel.channels(id);
   if(!channel.isSome||!channel.unwrap().state.isPendingAck)throw hold('New acknowledgement is not pending');
  }else if(!s.accepting)throw hold('New work/maintenance paused: '+s.reason);
  if(tx){
   const fee=toBig((await tx.paymentInfo(address)).partialFee);
   const required=fee+BigInt(s.deposit_raw);
   if(fee<=0n||BigInt(s.available_raw)<required||BigInt(s.live_available_raw)<required)throw hold('Signing fee is not funded');
  }
  if(section==='computeChannel'&&name==='forceAck'){
   if(stopMarker())throw hold('New work paused for shutdown');
   await guard.admit(hex(method.args[0]),true);
   if(stopMarker())throw hold('New work paused for shutdown');
  }
  checked=0;
 }
 const guard={status,stopSnapshot,closeExpired,observeQueue,watchSessions(read){sessionCount=read;},
  offerDuration(duration,turns){
   const minimum=BigInt(minimumSessionBlocks(turns));
   return duration>=minimum?duration:minimum;
  },
  async pendingRetirements(ids,closeRequested=()=>false){
   if(ids.length===0)return [];
   const {at,best}=await context();
   const channels=await at.query.computeChannel.channels.multi(ids);
   return ids.filter((id,i)=>{
    const value=channels[i];if(!value.isSome)return false;
    const c=value.unwrap();if(c.miner.toString()!==address||c.modelHash.toHex()!==model||!c.state.isOpen)return false;
    const left=remainingSessionBlocks(c,best.number.toNumber());
    return left>16&&(left<=160||closeRequested(id));
   });
  },
  async retirementToplocRecorded(id,root){
   const {at}=await context();
   const evidence=await at.query.computeChannel.channelToplocEvidence(id);
   if(!evidence.isSome)return false;
   if(evidence.unwrap().commitmentRef.toHex()!==hex(root)){
    const error=new Error('Finalized TOPLOC commitment differs from sealed retirement');
    error.code='RETIREMENT_TOPLOC_CONFLICT';
    throw error;
   }
   return true;
  },
  async openRepairWorthwhile(args,payable,id){
   const {at,best}=await context(),live=await api.at(best.hash);
   const value=await live.query.computeChannel.channels(id);
   if(!value.isSome)return false;
   const c=value.unwrap();
   if(c.miner.toString()!==address||!c.state.isOpen||remainingSessionBlocks(c,best.number.toNumber())<=64)return false;
   const settle=api.tx.computeChannel.forceSettle(...args),finalize=api.tx.computeChannel.finalize(id);
   const [post,finish]=await Promise.all([settle.paymentInfo(address),finalize.paymentInfo(address)]);
   const postFee=toBig(post.partialFee),finalizeFee=toBig(finish.partialFee);
   const share=toBig(at.consts.computeChannel.inferenceFeeMinerSharePpt);
   return postFee>0n&&finalizeFee>0n&&payable*share/1000n>=postFee+finalizeFee;
  },
  offered(expiry){
   if(stopMarker()||!offerExpiryKnown)throw hold('Offer publication is paused');
   if(expiry>offerExpiry)rememberOfferExpiry(expiry);
  },
  async ready(){
   const allowsExisting=marker=>!marker||marker.phase==='draining';
   return allowsExisting(stopMarker())&&(await status()).accepting===true&&allowsExisting(stopMarker());
  },
  async ackLaneReady(){
   if(stopMarker())return false;
   const s=await status();
   // A pending buyer's own reservation is already included in the public quote.
   // Let the per-channel gate re-evaluate that candidate without counting it twice.
   const canRecheck=s.policy_version===REFUND_POLICY.version&&s.reason==='fee_reserve_low'&&reservedIds.length>0&&
    (model===MARKET_TRIAL_MODEL&&readPolicy().marketTrial||[s.available_raw,s.live_available_raw].every(balance=>BigInt(balance)>=BigInt(s.reserve_raw)-BigInt(s.committed_reserve_per_session_raw)));
   return !stopMarker()&&(s.accepting||canRecheck);
  },
  async admit(id,claimPending=false){
   const draining=stopMarker();
   if(draining&&draining.phase!=='draining')throw hold('Session start is paused for shutdown');
   if(existing.has(hex(id)))return;
   // A pending force-open can be newer than the 15-second general quote cache.
   const s=await status(true);
   const refundPolicy=s.policy_version===REFUND_POLICY.version;
   if(!s.accepting&&!(refundPolicy&&s.reason==='fee_reserve_low')){
    recordDecision(hex(id),s,{mode:'policy',accepting:false,reason:s.reason});
    const e=hold(s.reason);e.reason=s.reason;e.terms=this.publicTerms(s);throw e;
   }
   const at=await api.at(s.block_hash),value=await at.query.computeChannel.channels(hex(id));if(!value.isSome)throw Error('Unknown economic channel');
   const c=value.unwrap(),p=await at.query.computeChannel.channelPricePerGn(hex(id));
   const turns=Number(c.sla.maxTurns.toString());
   if(c.miner.toString()!==address||c.modelHash.toHex()!==model||!Number.isSafeInteger(turns)||turns<1||turns>maxTurns||!(c.state.isOpen||c.state.isPendingAck))throw Error('Channel does not match the costed session profile');
   const left=remainingSessionBlocks(c,s.live_quote_block);
   const requiredBlocks=minimumSessionBlocks(turns);
   if(left<requiredBlocks){
    recordDecision(hex(id),s,{mode:'session_duration',turns,escrow_raw:c.escrow.toString(),
     accepting:false,reason:'session_deadline',remaining_blocks:left,required_blocks:requiredBlocks});
    const error=hold('session_deadline');error.status=402;error.reason='session_deadline';
    error.terms={...this.publicTerms(s),accepting:false,reason:'session_deadline',remainingBlocks:left,minDurationBlocks:requiredBlocks};
    throw error;
   }
   // Match the SDK's legacy unpinned-channel fallback, never substitute the
   // current market price for the channel's finalized pinned tariff.
   const channelPrice=p.isSome?toBig(p.unwrap()):1n;
   if(channelPrice<=0n)throw Error('Invalid pinned channel tariff');
   const policy=readPolicy();
   if(policy.version!==s.policy_version)throw hold('Fee policy changed during admission');
   const assessment=evaluate({price:channelPrice,base:BigInt(s.base_per_turn_raw),minerShare:BigInt(s.miner_share_ppt),
    fees:Object.fromEntries(Object.entries(s.fees).map(([k,v])=>[k,BigInt(v)])),available:BigInt(s.available_raw),deposit:BigInt(s.deposit_raw),
    spotFees:Object.fromEntries(Object.entries(s.spot_fees).map(([k,v])=>[k,BigInt(v)])),liveAvailable:BigInt(s.live_available_raw),
    multiplier:BigInt(s.fee_multiplier_raw),escrow:toBig(c.escrow),turns,maxTurns,model,policy,
    evidenceCap:s.evidence_fee_cap_raw===null?null:BigInt(s.evidence_fee_cap_raw),
    market:s.market_sample,committedSessions:refundPolicy?liabilities(s.forward_channels,hex(id)):s.active_capacity_reservations});
   if(assessment.accepting)markBusy();
   recordDecision(hex(id),s,{mode:'cost_coverage',turns,escrow_raw:c.escrow.toString(),
    accepting:assessment.accepting,reason:assessment.reason,estimated_loss_raw:assessment.estimated_loss_raw,
    estimated_fees_raw:assessment.normal_fees_raw,estimated_payment_raw:assessment.estimated_payment_raw,live_quote_block:s.live_quote_block,
    pricing_tier:assessment.pricing_tier,target_margin_raw:assessment.target_margin_raw,risk_block:s.risk_block,loss_limit_raw:assessment.loss_limit_raw,min_escrow_raw:assessment.min_escrow_raw});
   if(!assessment.accepting){const e=hold(assessment.reason);e.status=402;e.reason=assessment.reason;e.terms=this.publicTerms(assessment);throw e;}
   const latestStop=stopMarker();
   if(latestStop&&latestStop.phase!=='draining')throw hold('Session start is paused for shutdown');
   if(c.state.isOpen)remember(id);
   else if(claimPending){tracked.add(hex(id));checked=0;}
  },async forceAck(id){if(stopMarker())throw hold('New work paused for shutdown');await this.admit(id);},acknowledged(id){remember(id);checked=0;},funded,
  publicTerms(s=current){const draining=!!stopMarker();return {policy:'balance_first',policyVersion:s.policy_version??DEFAULT_POLICY.version,minEscrow:s.min_escrow_raw??null,minEscrowFlop:formatted(s.min_escrow_raw),
   pricingTier:s.pricing_tier??null,minimumOrderEscrowFlop:formatted(s.minimum_order_escrow_raw),
   marketPricing:s.market_pricing??null,economicsFloor:s.economics_floor??null,
   balanceFloorFlop:formatted(s.balance_floor_raw),strictMinEscrowFlop:formatted(s.strict_min_escrow_raw),
   minDurationBlocks:s.min_session_blocks??minimumSessionBlocks(1),
   additionalTurnBlocks:minimumSessionBlocks(2)-minimumSessionBlocks(1),
   maxTurns:s.max_new_turns??null,maxDirectTurns:maxTurns,maxLossFlop:formatted(s.idle_loss_limit_raw),offerLossFlop:formatted(s.loss_limit_raw),idleWaitSeconds:IDLE_MS/1000,normalFees:s.normal_fees_raw??null,
   targetMargin:s.target_margin_raw??null,riskBlock:s.risk_block??null,accepting:!draining&&s.accepting===true,reason:draining?'stop_draining':s.reason,budgetIsRevenue:false,
   evidenceFeeCapFlop:formatted(s.evidence_fee_cap_raw),
   terms:s.market_pricing==='market_trial'?'Single-turn market price with a capped estimated fee subsidy. The account must cover the evidence precharge and operating buffer.'
    :s.evidence_fee_cap_raw?'The minimum covers risk-adjusted fees after evidence refunds. Admission also requires the full evidence precharge and funding for outstanding sessions.'
    :'The quoted minimum covers chain fees and protocol requirements.'};},
  async offer(){
   if(stopMarker())return 'stop_draining';
   const s=await status(true);
   return stopMarker()?'stop_draining':s.accepting?null:s.reason;
  }};
 return guard;
}
