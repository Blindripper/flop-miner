import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import {evaluate,lifecycleFees,createFeeGuard,createFeeHistory,DEFAULT_POLICY,REFUND_POLICY,validatePolicy} from './fee-guard.mjs';
const U=10n**18n,G='0x918abd58fb16306b30ef3886514cfaebffecb4de43e82b6f8ec4795c43cfd800';
const old='0x'+'01'.repeat(32),fresh='0x'+'02'.repeat(32),model='0x'+'03'.repeat(32),address='own';
const fees={force_ack:U/100n,activation:U,transcript:U,toploc:U/100n,settle:U/5n,repair:U/10n,finalize:U/5n};
const base={price:13n*U,base:1n,minerShare:850n,fees,available:100n*U,deposit:U/100n};
const cost=evaluate(base),reserve=BigInt(cost.reserve_raw),minimum=BigInt(cost.min_escrow_raw);
const market={share_ppt:850,settlements:30,discount_settlements:5,discount_buyers:3};
const competitive={...base,price:U,base:0n,available:1000n*U,market};
const discount=evaluate(competitive);
assert.equal(discount.min_escrow_raw,String(11n*U));
assert.equal(discount.target_margin_raw,String(222n*U/1000n));
assert.equal(evaluate({...competitive,escrow:11n*U}).accepting,true);
assert.equal(evaluate({...competitive,escrow:11n*U-1n}).reason,'minimum_escrow');
const economicsFloor={model,feesRaw:String(12635783062659977500n),count:76,miners:23,block:705665};
const profitable={...competitive,model,policy:{...DEFAULT_POLICY,economicsFloor}};
const economicsTerms=evaluate(profitable);
const economicsMin=BigInt(economicsTerms.min_escrow_raw);
assert.equal(economicsMin,14865627132541150002n);
assert.equal(evaluate({...profitable,escrow:economicsMin}).accepting,true);
assert.equal(evaluate({...profitable,escrow:economicsMin-1n}).reason,'minimum_escrow');
assert.equal(evaluate({...profitable,model:old}).market_pricing,'competitive');
assert.equal(evaluate({...profitable,spotFees:{...fees,transcript:20n*U}}).market_pricing,'economics_floor');
assert.ok(BigInt(evaluate({...profitable,spotFees:{...fees,transcript:20n*U}}).min_escrow_raw)>economicsMin);
assert.throws(()=>validatePolicy({...DEFAULT_POLICY,economicsFloor:{...economicsFloor,count:1}}));
for(const patch of [{market:null},{market:{...market,discount_buyers:2}},
 {market:{...market,share_ppt:800}},{turns:2},{available:100n*U},
 {spotFees:{...fees,transcript:10n*U}}]){
 assert.ok(BigInt(evaluate({...competitive,...patch}).min_escrow_raw)>=12n*U);
}
assert.equal(evaluate({...base,available:reserve}).accepting,true);
assert.equal(evaluate({...base,available:reserve-1n}).reason,'fee_reserve_low');
assert.equal(evaluate({...base,escrow:minimum}).accepting,true);
assert.equal(evaluate({...base,escrow:minimum-1n}).reason,'protocol_floor');
const smallFees=Object.fromEntries(Object.keys(fees).map(k=>[k,5n*U]));
const lossCase={...base,base:0n,price:1n,fees:smallFees};
const standard=evaluate(lossCase),minimumRisk=BigInt(standard.min_escrow_raw);
const threshold=100n*U+BigInt(standard.reserve_raw);
const spotFees=Object.fromEntries(Object.keys(fees).map(k=>[k,3n*U]));
const tierCase={...lossCase,spotFees};
for(const available of [100n*U-1n,100n*U,threshold-1n,threshold]){
 const strict=evaluate({...tierCase,available});
 assert.equal(strict.pricing_tier,'risk_adjusted');
 assert.equal(strict.min_escrow_raw,standard.min_escrow_raw);
}
const room={...tierCase,available:threshold+1n};
const cheaper=evaluate(room);
assert.equal(cheaper.pricing_tier,'current_fees');
assert.equal(cheaper.normal_fees_raw,String(15n*U));
assert.equal(cheaper.target_margin_raw,'0');
assert.equal(cheaper.strict_min_escrow_raw,standard.min_escrow_raw);
assert.equal(cheaper.reserve_raw,standard.reserve_raw);
assert.equal(evaluate({...room,committedSessions:1}).pricing_tier,'risk_adjusted');
assert.equal(evaluate({...room,liveAvailable:threshold}).pricing_tier,'risk_adjusted');
assert.equal(standard.normal_fees_raw,String(25n*U));
assert.equal(standard.target_margin_raw,String(5n*U/2n));
assert.equal(evaluate({...lossCase,escrow:minimumRisk}).accepting,true);
assert.equal(evaluate({...lossCase,escrow:minimumRisk-1n}).reason,'cost_coverage');
assert.equal(evaluate({...lossCase,escrow:0n}).reason,'protocol_floor');
assert.equal(evaluate({...lossCase,turns:4,escrow:minimumRisk}).reason,'cost_coverage');
assert.throws(()=>validatePolicy({version:11,maxLossFlop:'5'}));
assert.equal(evaluate({...base,available:reserve,committedSessions:1}).reason,'fee_reserve_low');
assert.equal(lifecycleFees(smallFees,4).normal,40n*U);
for(const patch of [{maxLossFlop:'-1'},{maxLossFlop:'1e2'},{version:2},{unknown:1}])assert.throws(()=>validatePolicy({...DEFAULT_POLICY,...patch}));
for(const patch of [{price:0n},{fees:{}},{fees:{...fees,repair:0n}},{available:-1n},{turns:5},{minerShare:1001n}])assert.throws(()=>evaluate({...base,...patch}));
{
 const cap=12n*U/1000n,high={...fees,activation:300n*U,transcript:350n*U};
 const paths=lifecycleFees(high,2,cap);
 assert.equal(paths.normal,256n*U/1000n);
 assert.equal(paths.reserve,350034n*U/1000n);
 const closing={...fees,activation:cap/2n,transcript:cap/2n,finalize:400n*U};
 assert.equal(lifecycleFees(closing,1,cap).reserve,lifecycleFees(closing).reserve);
 const input={...base,price:1n,fees:high,available:522n*U,policy:REFUND_POLICY,evidenceCap:cap};
 const quote=evaluate(input),minimum=BigInt(quote.min_escrow_raw),required=BigInt(quote.reserve_raw);
 assert.equal(quote.market_pricing,'refund_adjusted');
 assert.equal(quote.normal_fees_raw,String(244n*U/1000n));
 assert.ok(minimum<U);
 assert.equal(evaluate({...input,escrow:minimum}).accepting,true);
 assert.equal(evaluate({...input,escrow:minimum-1n}).reason,'cost_coverage');
 assert.equal(evaluate({...input,liveAvailable:required}).accepting,true);
 assert.equal(evaluate({...input,liveAvailable:required-1n}).reason,'fee_reserve_low');
 assert.equal(evaluate({...input,committedSessions:1}).reason,'fee_reserve_low');
 assert.equal(evaluate({...input,evidenceCap:null}).reason,'fee_reserve_low');
}
{
 const policy={...REFUND_POLICY,marketTrial:true};
 const trialModel='0xf2a08aee12ffc0695999ece482a09fc85dd3d6abed479ea7445533f42cc4da21';
 const risk={...fees,activation:900n*U,transcript:900n*U,settle:12n*U};
 const spot={...risk,activation:400n*U,transcript:400n*U,settle:8n*U};
 const params={...base,price:1n,fees:risk,spotFees:spot,available:533n*U,policy,model:trialModel,evidenceCap:12n*U/1000n};
 const trial=evaluate(params),target=625n*U/100n,required=BigInt(trial.reserve_raw);
 assert.equal(trial.market_pricing,'market_trial');
 assert.equal(trial.min_escrow_raw,String(target));
 assert.equal(trial.loss_limit_raw,String(5n*U));
 assert.equal(evaluate({...params,escrow:target-1n}).reason,'minimum_escrow');
 assert.equal(evaluate({...params,escrow:target}).accepting,true);
 assert.equal(evaluate({...params,liveAvailable:required-1n}).reason,'fee_reserve_low');
 for(const patch of [{turns:2},{committedSessions:1},{model},{evidenceCap:null}]){
  assert.equal(evaluate({...params,...patch}).loss_limit_raw,'0');
 }
 const rising={...params,spotFees:{...spot,settle:12n*U}};
 const minimum=BigInt(evaluate(rising).min_escrow_raw);
 assert.ok(minimum>target);
 assert.equal(evaluate({...rising,escrow:minimum-1n}).reason,'cost_coverage');
 assert.equal(evaluate({...rising,escrow:minimum}).accepting,true);
}
// A strictly increasing history makes the nearest starts and forward ranks
// independently calculable. No sample may use a block after the pricing head.
{
 const heights=[];
 const api={rpc:{chain:{getBlockHash:async n=>n}},query:{transactionPayment:{nextFeeMultiplier:{at:async n=>{heights.push(n);return BigInt(n);}}}}};
 const history=createFeeHistory(api,1),head=8192;
 const low=await history(head,1n),high=await history(head,100000n);
 assert.equal(heights.length,170);
 assert.equal(Math.max(...heights),head);
 assert.equal(Math.min(...heights),head-169*32);
 // The 24 nearest starts are 0..23 or 136..159. Their ten forward
 // observations have rank 216 of 240 at offset 27 from the first start.
 assert.equal(low.height,low.first+27*32);
 assert.equal(high.height,low.height+136*32);
 await history(head+31,1n);assert.equal(heights.length,170);
 await history(head+32,1n);assert.equal(heights.length,171);
}
const root=fs.mkdtempSync(path.join(os.tmpdir(),'fee-tariff-'));
try{
 fs.writeFileSync(path.join(root,'fee-policy-existing.json'),JSON.stringify({genesis:G,address,ids:[old]}));
 const configure=p=>fs.writeFileSync(path.join(root,'fee-policy-config.json'),JSON.stringify(p));
 configure(DEFAULT_POLICY);
 let reservations=[],openSessions=0,duration=1200;
 let clock=1800000000000,mult=3n*U,available=20n*U,escrow=20n*U,marketPrice=10n*U,pinnedPrice=10n*U,owner=address,state='Open',rpcBroken=false,quoteBroken=false;
 const offset=10000;
 const codec=n=>({toString:()=>String(n),toNumber:()=>Number(n),toHex:()=>String(n)});
 const transaction=(name,args)=>({method:{section:'computeChannel',method:name,args},signFake:()=>({toU8a:()=>Buffer.from(name)}),paymentInfo:async()=>{
  if(quoteBroken)throw Error('fee quote missing');return {partialFee:codec(name==='registerSessionEvidence'?U:U/10n)};
 }});
 const at={query:{timestamp:{now:async()=>codec(clock-1000)},transactionPayment:{nextFeeMultiplier:async()=>codec(mult)},
  system:{account:async()=>({nonce:codec(8),data:{free:codec(available),frozen:codec(0n)}})},
  modelRegistry:{marketStates:async()=>({isSome:true,unwrap:()=>({epochPricePerGflop:codec(marketPrice)})})},
  computeChannel:{forwardChannelsByMiner:async()=>[],minerCapacityReservations:async()=>reservations,channels:async id=>({isSome:true,unwrap:()=>({miner:codec(owner),modelHash:codec(model),openedAt:codec(offset+100),lastAttestedAt:codec(offset+100),sla:{maxTurns:codec(1),maxDuration:codec(duration)},escrow:codec(escrow),
   state:{isOpen:state==='Open',isSettling:state==='Settling',isPendingAck:state==='PendingAck'}})}),channelPricePerGn:async()=>({isSome:pinnedPrice!==null,unwrap:()=>codec(pinnedPrice)})}},
  consts:{babe:{expectedBlockTime:codec(1000)},computeChannel:{basePerTurn:codec(1n),inferenceFeeMinerSharePpt:codec(850n)},balances:{existentialDeposit:codec(U/100n)}}};
 let historyBroken=false,historyReads=0,historyPremium=0n;
 at.query.transactionPayment.nextFeeMultiplier.at=async hash=>{
  if(historyBroken)throw Error('Missing historical block');
  historyReads++;return codec(BigInt('0x'+hash.toString().slice(-3))+1n);
 };
 const liveHash={...codec('best'),eq:()=>false};
 let finalPremium=0n,livePremium=0n,liveBroken=false;
 const paymentApi=live=>({transactionPaymentApi:{queryInfo:async bytes=>{
  if(quoteBroken||(live&&liveBroken))throw Error('Unavailable fee data');
  return {partialFee:codec(bytes.toString()==='registerSessionEvidence'?U+(live?livePremium:finalPremium):U/10n)};
 }}});
 at.call=paymentApi(false);
 const api={genesisHash:codec(G),registry:{signedExtensions:[]},createType:()=>({}),query:at.query,at:async hash=>{if(rpcBroken)throw Error('RPC unavailable');return hash===liveHash?{...at,call:paymentApi(true)}:hash.toString().startsWith('history')?{...at,call:{transactionPaymentApi:{queryInfo:async()=>({partialFee:codec(historyPremium||U/100n)})}}}:at;},
  rpc:{chain:{getBlockHash:async n=>n===100?codec('0x'+'04'.repeat(32)):codec('history'+n.toString(16).padStart(3,'0')),getFinalizedHead:async()=>codec('0x'+'04'.repeat(32)),getHeader:async h=>({number:codec(offset+(h?100:102)),hash:liveHash})},
   system:{health:async()=>({isSyncing:{isTrue:false},peers:codec(4)})}},
  tx:{computeChannel:Object.fromEntries(['forceAck','registerSessionEvidence','submitToplocEvidence','settle','forceSettle','finalize'].map(name=>[name,(...args)=>transaction(name,args)]))}};
 const guard=createFeeGuard({api,address,model,enclaveKey:model,root,now:()=>clock});
 assert.equal((await guard.status()).reason,'ready');
 const initialReads=historyReads;
 historyPremium=2n*U;const risk=await guard.status(true);
 assert.ok(BigInt(risk.normal_fees_raw)>BigInt(risk.finalized_normal_raw));
 assert.equal(historyReads,initialReads);
 historyPremium=0n;
 historyBroken=true;
 const missing=createFeeGuard({api,address,model,enclaveKey:model,root,now:()=>clock});
 assert.equal((await missing.status(true)).reason,'fee_quote_unavailable');
 await missing.funded(transaction('settle',[old]));
 historyBroken=false;
 duration=120;await assert.rejects(guard.admit(fresh),e=>e.reason==='session_deadline');
 duration=320;await assert.rejects(guard.admit(fresh),e=>e.reason==='session_deadline');
 state='PendingAck';assert.equal(guard.offerDuration(120n,1),320n);
 await assert.rejects(guard.admit(fresh),e=>e.reason==='session_deadline');
 const persisted=()=>JSON.parse(fs.readFileSync(path.join(root,'fee-policy-status.json'),'utf8'));
 assert.deepEqual(persisted().channel_history.rejections,{session_deadline:1});
 assert.equal(persisted().channel_history.recent.length,1);
 duration=322;
 await guard.admit(fresh);
 state='Open';duration=1200;
 finalPremium=2n*U;let quote=await guard.status(true);
 assert.equal(quote.normal_fees_raw,quote.finalized_normal_raw);assert.ok(BigInt(quote.normal_fees_raw)>BigInt(quote.live_normal_raw));
 finalPremium=0n;livePremium=2n*U;quote=await guard.status(true);
 assert.equal(quote.normal_fees_raw,quote.live_normal_raw);assert.ok(BigInt(quote.normal_fees_raw)>BigInt(quote.finalized_normal_raw));
 liveBroken=true;assert.equal((await guard.status(true)).reason,'fee_quote_unavailable');
 await guard.funded(transaction('settle',[old]));
 liveBroken=false;livePremium=0n;await guard.status(true);
 await guard.funded();
 await guard.funded(transaction('settle',[old]));

 const admin=(section,method,fee=U/10n)=>({
  method:{section,method,args:[]},paymentInfo:async()=>({partialFee:codec(fee)})
 });
 api.tx.hwCalibration={acceptBenchmarkBurst:()=>admin('hwCalibration','acceptBenchmarkBurst')};
 const initialAvailable=available;
 available=U/2n;
 assert.equal((await guard.status(true)).reason,'fee_reserve_low');
 await guard.funded(admin('computeChannel','setCapacityReservationRate'));
 await guard.funded(admin('hwCalibration','declareGpuInventory'));
 await guard.funded(admin('hwCalibration','renewBenchmarkCap'));
 await guard.funded(admin('hwCalibration','requestRecoveryRenewal'));
 await guard.funded({section:'hwCalibration',method:'acceptBenchmarkBurst',args:[]});
 await assert.rejects(guard.funded(admin('hwCalibration','newCall')),/fee_reserve_low/);
 await assert.rejects(guard.funded(admin('minerStaking','topUpSelfStake')),/fee_reserve_low/);
 await assert.rejects(guard.funded(transaction('forceAck',[fresh])),/fee_reserve_low/);
 await assert.rejects(guard.funded(admin('computeChannel','setCapacityReservationRate',U)),/not funded/);
 rpcBroken=true;
 await assert.rejects(guard.funded(admin('hwCalibration','declareGpuInventory')));
 rpcBroken=false;
 available=initialAvailable;

 await guard.funded({section:'computeChannel',method:'forceSettle',args:[old]});
 state='Settling';await guard.funded({section:'computeChannel',method:'finalize',args:[old]});state='Open';
 available=U/2n;
 await guard.funded(transaction('settle',[old]));
 await assert.rejects(guard.funded(transaction('registerSessionEvidence',[old])),/not funded/);
 await assert.rejects(guard.funded(transaction('settle',[fresh])),/known accepted/);
 owner='other';await assert.rejects(guard.funded(transaction('settle',[old])),/accepted obligation/);owner=address;
 state='PendingAck';await assert.rejects(guard.funded(transaction('settle',[old])),/accepted obligation/);state='Open';
 available=20n*U;
 rpcBroken=true;await assert.rejects(guard.funded(transaction('settle',[old])));rpcBroken=false;
 quoteBroken=true;await assert.rejects(guard.funded(transaction('settle',[old])));quoteBroken=false;
 fs.writeFileSync(path.join(root,'fee-policy-config.json'),'{bad');
 assert.equal((await guard.status(true)).reason,'policy_config_invalid');
 await guard.funded(transaction('settle',[old]));
 configure(DEFAULT_POLICY);assert.equal((await guard.status(true)).accepting,true);
 escrow=U;state='PendingAck';await assert.rejects(guard.funded(transaction('forceAck',[fresh])),e=>e.status===402&&e.reason==='protocol_floor');
 escrow=2n*U;pinnedPrice=1n;marketPrice=1n;
 guard.watchSessions(()=>openSessions);
 const receipt={schema:1,genesis:G,address,head:100,hash:'0x'+'04'.repeat(32),nonce:8,complete:true,checked_at:new Date(clock).toISOString(),gross_raw:String(3n*U),fees_raw:String(2n*U),channel_fees:{}};
 const publish=()=>fs.writeFileSync(path.join(root,'fee-policy-ledger.json'),JSON.stringify(receipt));
 fs.writeFileSync(path.join(root,'fee-policy-loss-holds.json'),JSON.stringify({genesis:G,address,holds:{}}));
 publish();
 const restarted=createFeeGuard({api,address,model,enclaveKey:model,root,now:()=>clock});
 restarted.watchSessions(()=>0);
 for(let i=0;i<62;i++){clock+=10000;restarted.observeQueue(BigInt(offset+100),true,[]);}
 receipt.checked_at=new Date(clock).toISOString();publish();
 historyPremium=3n*U;
 const terms=restarted.publicTerms(await restarted.status(true));
 assert.equal(persisted().last_channel_decision.reason,'protocol_floor');
 assert.deepEqual(persisted().channel_history.recent.map(entry=>entry.reason),['protocol_floor','fee_reserve_low','ready','session_deadline']);
 assert.deepEqual(persisted().channel_history.rejections,{session_deadline:1,protocol_floor:1,fee_reserve_low:1});
 for(const field of ['maxLossFlop','offerLossFlop'])assert.equal(terms[field],'0.0');
 assert.equal(terms.policyVersion,15);
 assert.equal(terms.minimumOrderEscrowFlop,"12.0");
 assert.equal(terms.policy,'balance_first');
 assert.ok(BigInt(terms.targetMargin)>0n);
 // An idle miner with positive surplus applies the same floor to HTTP and the signing queue.
 escrow=BigInt(terms.minEscrow)-1n;
 available=1000n*U;
 const relaxedTerms=restarted.publicTerms(await restarted.status(true));
 assert.equal(relaxedTerms.pricingTier,'current_fees');
 assert.equal(relaxedTerms.balanceFloorFlop,'100.0');
 assert.ok(BigInt(relaxedTerms.minEscrow)<BigInt(terms.minEscrow));
 await restarted.admit(fresh);
 escrow=BigInt(relaxedTerms.minEscrow)-1n;
 assert.equal(escrow,12n*U-1n);
 await assert.rejects(restarted.admit(fresh),e=>e.reason==='minimum_escrow');
 await assert.rejects(restarted.funded(transaction('forceAck',[fresh])),e=>e.reason==='minimum_escrow');
 escrow=BigInt(relaxedTerms.minEscrow);
 await restarted.funded(transaction('forceAck',[fresh]));
 const samplePath=path.join(root,'fee-policy-market.json');
 const sample={...market,genesis:G,model,block:100,hash:'0x'+'04'.repeat(32),chain_time:clock/1000};
 fs.writeFileSync(samplePath,JSON.stringify(sample));
 const competitiveTerms=restarted.publicTerms(await restarted.status(true));
 assert.equal(competitiveTerms.marketPricing,'competitive');
 assert.equal(competitiveTerms.minEscrow,String(11n*U));
 escrow=11n*U;
 await restarted.funded(transaction('forceAck',[fresh]));
 for(const patch of [{chain_time:clock/1000-481},{model:old},{hash:old},{block:offset+101}]){
  fs.writeFileSync(samplePath,JSON.stringify({...sample,...patch}));
  assert.equal((await restarted.status(true)).market_pricing,'market_unavailable');
  await assert.rejects(restarted.admit(fresh),e=>e.reason==='minimum_escrow');
 }
 fs.unlinkSync(samplePath);
 configure({...DEFAULT_POLICY,economicsFloor});
 escrow=economicsMin-1n;
 await assert.rejects(restarted.funded(transaction('forceAck',[fresh])),e=>e.reason==='minimum_escrow');
 escrow=economicsMin;
 await restarted.funded(transaction('forceAck',[fresh]));
 configure(DEFAULT_POLICY);
 escrow=BigInt(relaxedTerms.minEscrow);
 available=100n*U;
 await assert.rejects(restarted.admit(fresh),e=>e.reason==='cost_coverage');
 await assert.rejects(restarted.funded(transaction('forceAck',[fresh])),e=>e.reason==='cost_coverage');
 escrow=BigInt(terms.minEscrow);
 await restarted.admit(fresh);
 livePremium=10n*U;
 await assert.rejects(restarted.funded(transaction('forceAck',[fresh])),e=>e.reason==='cost_coverage');
 livePremium=0n;
 await restarted.funded(transaction('forceAck',[fresh]));
 restarted.acknowledged(fresh);
 state='Open';await assert.rejects(guard.funded(transaction('forceAck',[fresh])),/not pending/);
 state='Settling';await assert.rejects(guard.admit(fresh),/session profile/);state='Open';
 available=U/2n;assert.equal((await guard.status(true)).reason,'fee_reserve_low');
 await guard.admit(old);await assert.rejects(guard.admit(fresh));
 await guard.funded(transaction('settle',[old]));
 at.query.computeChannel.channels.multi=async ids=>ids.map(()=>({isSome:true,unwrap:()=>({miner:codec(address),state:{isClosed:true}})}));
 receipt.gross_raw=String(3n*U);receipt.checked_at=new Date(clock).toISOString();publish();
 const released=await restarted.status(true);
 assert.equal(released.surplus_reserved_raw,'0');
 assert.equal(released.surplus_available_raw,String(U));
 receipt.checked_at=new Date(clock-120001).toISOString();publish();
 const stale=await restarted.status(true);assert.equal(stale.surplus_ready,false);
 // Check the state again inside the signer's queue before paying a timeout fee.
 historyPremium=0n;
 available=20n*U;
 let disputed=false,deadline=75,submissions=0,timeoutFee=U/100n;
 const none=()=>({isSome:false});
 Object.assign(at.query.computeChannel,{
  channels:Object.assign(async()=>({isSome:true,unwrap:()=>({miner:codec(owner),openedAt:codec(offset+1),sla:{maxDuration:codec(deadline)},state:{isOpen:true}})}),{
   multi:async ids=>Promise.all(ids.map(id=>at.query.computeChannel.channels(id)))
  }),
  disputes:async()=>({isSome:disputed}),toplocEscalations:async()=>none(),forwardPositions:async()=>none()
 });
 api.tx.computeChannel.timeout=id=>({method:{section:'computeChannel',method:'timeout',args:[id]},paymentInfo:async()=>({partialFee:codec(timeoutFee)})});
 const submit=async id=>{await restarted.funded(api.tx.computeChannel.timeout(id));submissions++;};
 deadline=50;
 receipt.checked_at=new Date(clock).toISOString();
 receipt.expired_channels=[];
 publish();
 await restarted.closeExpired(submit,()=>true);assert.equal(submissions,0);
 await assert.rejects(restarted.funded(api.tx.computeChannel.timeout(old)),/no funding authorization/);
 receipt.expired_channels=[old];publish();
 deadline=75;
 await restarted.closeExpired(submit,()=>true);assert.equal(submissions,0);
 deadline=50;disputed=true;
 await assert.rejects(restarted.funded(api.tx.computeChannel.timeout(old)),/disputed/);
 disputed=false;owner='other';
 await assert.rejects(restarted.funded(api.tx.computeChannel.timeout(old)),/eligible/);
 owner=address;timeoutFee=U;
 await assert.rejects(restarted.funded(api.tx.computeChannel.timeout(old)),/reserve/);
 timeoutFee=U/100n;
 await restarted.closeExpired(submit,()=>true);assert.equal(submissions,1);
 deadline=200;
 const openChannel=at.query.computeChannel.channels;
 at.query.computeChannel.channels=Object.assign(async id=>{
  const c=(await openChannel(id)).unwrap();
  return {isSome:true,unwrap:()=>({...c,lastAttestedAt:codec(offset+1),modelHash:codec(model)})};
 },{multi:openChannel.multi});
 assert.deepEqual(await restarted.pendingRetirements([old]),[old]);
 deadline=1200;
 assert.deepEqual(await restarted.pendingRetirements([old]),[]);
 assert.deepEqual(await restarted.pendingRetirements([old],id=>id===old),[old]);
 at.query.computeChannel.channelToplocEvidence=async()=>none();
 assert.equal(await restarted.retirementToplocRecorded(old,model),false);
 at.query.computeChannel.channelToplocEvidence=async()=>({isSome:true,unwrap:()=>({commitmentRef:codec(model)})});
 assert.equal(await restarted.retirementToplocRecorded(old,model),true);
 await assert.rejects(restarted.retirementToplocRecorded(old,old),{code:'RETIREMENT_TOPLOC_CONFLICT'});
 deadline=200;
 const originalHealth=api.rpc.system.health;
 let healthReads=0;
 api.rpc.system.health=async()=>({isSyncing:{isTrue:++healthReads===1},peers:codec(4)});
 assert.deepEqual(await restarted.pendingRetirements([]),[]);
 assert.equal(healthReads,0);
 assert.deepEqual(await restarted.pendingRetirements([old]),[old]);
 assert.equal(healthReads,2);
 api.rpc.system.health=async()=>({isSyncing:{isTrue:true},peers:codec(4)});
 await assert.rejects(restarted.pendingRetirements([old]),/node is syncing/);
 await assert.rejects(restarted.retirementToplocRecorded(old,model),/node is syncing/);
 api.rpc.system.health=originalHealth;
 assert.equal(await restarted.openRepairWorthwhile([old],U,old),true);
 assert.equal(await restarted.openRepairWorthwhile([old],1n,old),false);
 deadline=110;
 assert.equal(await restarted.openRepairWorthwhile([old],U,old),false);
 assert.deepEqual(await restarted.pendingRetirements([old]),[]);
 assert.deepEqual(await restarted.pendingRetirements([old],()=>true),[]);

 const stopFile=path.join(root,'stop-drain.json');
 const boot=restarted.stopSnapshot().boot,id='a'.repeat(32);
 const mark=phase=>fs.writeFileSync(stopFile,JSON.stringify({genesis:G,address,boot,id,phase}));
 restarted.offered(BigInt(offset+5000));
 assert.equal(restarted.stopSnapshot().offer_expiry,String(offset+5000));
 mark('draining');
 assert.equal(await restarted.offer(),'stop_draining');
 assert.equal(await restarted.ready(),true);
 assert.throws(()=>restarted.offered(BigInt(offset+5001)),/paused/);
 await assert.rejects(restarted.forceAck(old),/shutdown/);
 await restarted.admit(old);
 mark('sealed');
 await assert.rejects(restarted.admit(old),/shutdown/);
 assert.equal(await restarted.ready(),false);
 assert.equal(restarted.stopSnapshot().phase,'sealed');
 fs.unlinkSync(stopFile);

 // Migration purges legacy entries and idle quotes continue to expire rows and totals.
 const window=24*60*60_000,archive=path.join(root,'channel-decisions.jsonl');
 const entry=(channel,age,reason)=>({genesis:G,address,model,policy_version:15,
  decision:{channel,checked_at:new Date(clock-age).toISOString(),accepting:false,reason}});
 const legacy=[entry(old,window+1,'session_deadline'),entry(fresh,window,'minimum_escrow'),entry(old,100,'cost_coverage')];
 fs.writeFileSync(archive,legacy.map(record=>JSON.stringify(record)+'\n').join(''));
 fs.writeFileSync(path.join(root,'fee-policy-status.json'),'{}');
 const rolling=createFeeGuard({api,address,model,enclaveKey:model,root,now:()=>clock});
 await rolling.status(true);
 assert.equal(persisted().channel_history.window_hours,24);
 assert.deepEqual(persisted().channel_history.rejections,{minimum_escrow:1,cost_coverage:1});
 assert.ok(!fs.readFileSync(archive,'utf8').includes('session_deadline'));
 clock++;
 await rolling.status(true);
 assert.deepEqual(persisted().channel_history.recent.map(entry=>entry.reason),['cost_coverage']);
 assert.ok(!fs.readFileSync(archive,'utf8').includes('minimum_escrow'));
 clock+=window;
 await rolling.status(true);
 assert.deepEqual(persisted().channel_history.rejections,{});
 assert.equal(fs.readFileSync(archive,'utf8'),'');

 // A reservation for this buyer consumes the public slot without blocking its own acknowledgement.
 const next='0x'+'05'.repeat(32);
 configure(REFUND_POLICY);
 fs.writeFileSync(path.join(root,'fee-policy-existing.json'),JSON.stringify({genesis:G,address,ids:[]}));
 at.consts.computeChannel.ackWindow=codec(600);
 at.consts.computeChannel.sessionEvidenceInclusionFeeCap=codec(12n*U/1000n);
 const states=new Map([[fresh,'PendingAck'],[next,'Open']]);
 const readChannel=async id=>({isSome:true,unwrap:()=>({miner:codec(address),modelHash:codec(model),
  openedAt:codec(offset+100),lastAttestedAt:codec(offset+100),sla:{maxDuration:codec(1200),maxTurns:codec(1)},escrow:codec(10n*U),
  state:{isPendingAck:states.get(id)==='PendingAck',isOpen:states.get(id)==='Open'}})});
 at.query.computeChannel.channels=Object.assign(readChannel,{multi:ids=>Promise.all(ids.map(readChannel))});
 available=522n*U;finalPremium=400n*U;livePremium=400n*U;
 reservations=[{channelId:codec(fresh),lapsesAt:codec(offset+1000)}];
 const cappedGuard=createFeeGuard({api,address,model,enclaveKey:model,root,now:()=>clock});
 const limited=await cappedGuard.status(true);
 assert.equal(limited.market_pricing,'refund_adjusted');
 assert.equal(limited.reason,'fee_reserve_low');
 assert.equal(await cappedGuard.ready(),false);
 assert.equal(await cappedGuard.ackLaneReady(),true);
 await assert.rejects(cappedGuard.admit(next),e=>e.reason==='fee_reserve_low');
 await cappedGuard.funded(transaction('forceAck',[fresh]));
 reservations=[];
 states.set(fresh,'Open');cappedGuard.acknowledged(fresh);
 assert.equal((await cappedGuard.status(true)).committed_sessions,1);
 await assert.rejects(cappedGuard.admit(next),e=>e.reason==='fee_reserve_low');
 states.set(fresh,'Closed');
 assert.equal((await cappedGuard.status(true)).accepting,true);
 delete at.consts.computeChannel.sessionEvidenceInclusionFeeCap;
 assert.equal((await cappedGuard.status(true)).reason,'fee_reserve_low');
}finally{fs.rmSync(root,{recursive:true});}
console.log('Risk pricing, margin, history, direct and signer admission, and accepted settlement passed.');
