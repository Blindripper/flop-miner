function testnetNetworkStatus(t,fresh,now=Date.now()){
 const reference=t?.explorer_reference;
 const referenceAge=reference?now/1000-reference.observed_at:Infinity;
 const referenceFresh=referenceAge>=-15&&referenceAge<=60;
 const lag=referenceFresh?t.finalized_lag:null;
 const advancing=t?.last_advance&&now-Date.parse(t.last_advance)<90000;
 const progressSince=t?.last_advance||t?.first_observed_at;
 const stalled=progressSince&&now-Date.parse(progressSince)>=90000;
 const chainAge=Number.isFinite(t?.chain_time)?now/1000-t.chain_time:null;
 const stale=stalled||(chainAge!==null&&(chainAge>90||chainAge< -15));
 const behind=lag>30||t?.local_finalized_lag>30||t?.sync_lag>30;
 const syncing=t?.health?.isSyncing===true;
 const shortSync=syncing&&t.sync_lag===0&&chainAge!==null&&chainAge>=-15&&chainAge<=30&&Number.isInteger(t.local_finalized_lag)&&t.local_finalized_lag>=0&&t.local_finalized_lag<=30;
 const shared=t?.shared_finality_reference;
 const sharedAge=shared?now/1000-shared.observed_at:Infinity;
 const sharedDelay=chainAge>90&&sharedAge>=0&&sharedAge<=60&&shared?.hash===t.finalized_hash&&shared?.block===t.block&&shared?.chain_time===t.chain_time&&t?.health?.peers>0&&!(lag>30);
 let finality,detail,warning=true;
 if(!fresh||!t?.rpc_ok){
  finality='RPC not reliably reachable';detail='The private RPC is not providing a reliable current observation. Registration and admission cannot be confirmed from this source.';
 }else if(sharedDelay){
  finality='Testnet finality also delayed at the official RPC';detail='The private and official RPC confirm the same finalized block with an identical hash. Both report a block older than 90 seconds. New miner approvals await current finality; restarting our observer cannot resolve this shared delay.';
 }else if(behind){
  finality=lag>30?`RPC is ${fmt(lag)} finalized blocks behind`:t.sync_lag>30?`RPC syncing · ${fmt(t.sync_lag)} blocks behind`:`RPC finality is ${fmt(t.local_finalized_lag)} blocks behind`;
  detail='The private RPC is behind the current chain state. Registration and admission must be confirmed again after it catches up.';
 }else if(stale){
  finality='Current finality unavailable';detail='The private RPC has no current finality for over 90 seconds or reports an invalid block time. The cause is checked against the official RPC. New miner approvals await current finality; existing on-chain registrations remain valid.';
 }else if(t.rpc_state==='no_peers'){
  finality='RPC has no network peers';detail='The private RPC is reachable but is not currently connected to other nodes.';
 }else if(syncing){
  finality=shortSync?'RPC briefly syncing · no block lag':`RPC syncing${Number.isInteger(t.sync_lag)?' · '+fmt(t.sync_lag)+' blocks behind':''}`;
  detail=shortSync?'The node reports syncing despite reaching the known peer height and providing fresh finalized blocks. Miner readiness checks still wait for synchronization to finish.':'The private RPC is syncing. Registration and admission will be checked again after it catches up.';
 }else if(t.rpc_state!=='healthy'){
  finality='Checking RPC state';detail='Block age, peers or finality lag could not yet be fully verified.';
 }else{
  warning=false;finality=advancing?'Finality advanced '+time(t.last_advance):'RPC current · monitoring progress';detail='';
 }
 const referenceText=referenceFresh?`${reference.cached?'Explorer temporarily unavailable · last comparison':'Explorer finalized'}: # ${fmt(reference.finalized_block)} · ${time(reference.observed_at*1000)}`:'Explorer temporarily unavailable · RPC checked independently';
 return {warning,finality,detail,referenceText};
}

function minerSignerBlocked(miner){
 return miner?.signer_fenced===true||miner?.session_blocker==='signer_fenced';
}
function minerFeeBlocked(miner){
 return !!miner?.fee_policy&&Object.keys(miner.fee_policy).length>0&&(!miner.fee_policy.fresh||miner.fee_policy.accepting!==true);
}
function feePolicyReason(reason){
 const reasons={fee_quote_unavailable:'Current chain fee quotes are unavailable.',policy_config_invalid:'The order configuration is invalid.',
  fee_reserve_low:'Fee reserve too low.',loss_limit:'Estimated loss exceeds the order limit.',
  cost_coverage:'The buyer budget is below the estimated minimum.',idle_wait:'Waiting for the ten-minute idle window.',
  session_deadline:'Too little time remains for inference, evidence and settlement.',surplus_low:'The available session balance cannot cover the estimated loss.',surplus_unknown:'Reconciling the finalized session balance.',
  occupied:'Capacity is reserved for another order.',outstanding_offer:'A break-even buyer offer remains valid.',
  better_request:'Another queued request has priority.',queue_unknown:'A current full queue scan is unavailable.',
  minimum_escrow:'The buyer budget is below the active floor.',protocol_floor:'The buyer budget is below the protocol minimum.'};
 return Object.hasOwn(reasons,reason)?reasons[reason]:null;
}
function feePolicyText(miner){
 const p=miner?.fee_policy;
 if(!p||!Object.keys(p).length)return '';
 if(!p.fresh)return 'The last measurement is stale.';
 return feePolicyReason(p.reason)||'See Turn admission for current eligibility.';

}

function feeRaw(value){
 try{if(value===null||value===undefined||value==='')return null;const n=BigInt(value);return n>=0n?n:null;}catch{return null;}
}
function feeAmount(value,roundUp=false){
 const n=feeRaw(value);if(n===null)return '—';
 const step=10n**16n,rounded=(n+(roundUp?step-1n:step/2n))/step;
 return new Intl.NumberFormat('en-US').format(rounded/100n)+'.'+String(rounded%100n).padStart(2,'0');
}
function feeExact(value){
 const n=feeRaw(value);if(n===null)return 'Unavailable';
 return `${n/10n**18n}.${String(n%10n**18n).padStart(18,'0')} Test-FLOP`;
}
function feePaymentAmount(value){const n=feeRaw(value);return n!==null&&n>0n&&n<10n**16n?'< 0.01':feeAmount(value);}
function feePrecise(value){
 const n=feeRaw(value);if(n===null)return '—';
 const whole=new Intl.NumberFormat('en-US').format(n/10n**18n),fraction=String(n%10n**18n).padStart(18,'0').replace(/0+$/,'');
 return whole+(fraction?'.'+fraction:'');
}
function channelDecisionText(decision){
 const parts=[];
 if(decision.block!=null)parts.push('Block '+decision.block);
 if(decision.channel)parts.push('Channel '+decision.channel.slice(0,10)+'…');
 if(decision.turns!=null)parts.push(decision.turns+(decision.turns===1?' Turn':' Turns'));
 if(feeRaw(decision.escrow_raw)!==null)parts.push('Budget '+feePrecise(decision.escrow_raw)+' Test-FLOP');
 if(decision.required_blocks!=null)parts.push(Math.max(0,decision.remaining_blocks)+' of '+decision.required_blocks+' required blocks remaining');
 const payout=feeRaw(decision.estimated_payment_raw),fees=feeRaw(decision.estimated_fees_raw);
 if(payout!==null)parts.push('Gross payout for a regular settlement '+feePrecise(payout)+' Test-FLOP');
 if(fees!==null)parts.push('Estimated chain fees '+feePrecise(fees)+' Test-FLOP');
 if(payout!==null&&fees!==null){
  const net=payout-fees;
  const label=net<0n?'Estimated net loss':net>0n?'Estimated net gain':'Estimated net result';
  parts.push(label+' after chain fees '+feePrecise(net<0n?-net:net)+' Test-FLOP');
 }else if(decision.estimated_loss_raw!=null){
  parts.push('Estimated loss '+feePrecise(decision.estimated_loss_raw)+' Test-FLOP');
 }
 if(decision.accepting===true)parts.push(decision.mode==='idle_exception'?'admitted under the idle-capacity exception':'admitted at break-even');
 else if(decision.accepting===false)parts.push('Declined. '+(feePolicyReason(decision.reason)||decision.reason));
 return parts.join(' · ');
}
function channelDecisionDate(stamp){
 const date=new Date(stamp);
 return stamp&&Number.isFinite(date.getTime())?date.toLocaleString('en-US',{dateStyle:'medium',timeStyle:'medium'}):'—';
}
function paintChannelDecisions(policy,fresh){
 const card=$('channel-decision-card');if(!card)return;
 const decision=policy.last_channel_decision;
 const tone=decision?.accepting===true?'good':decision?.accepting===false?'bad':'unknown';
 card.classList.toggle('is-good',tone==='good');card.classList.toggle('is-bad',tone==='bad');
 text('channel-decision-badge',tone==='good'?'✓ Admitted':tone==='bad'?'× Declined':'— Open');
 text('channel-decision-time',decision?.checked_at?`${channelDecisionDate(decision.checked_at)}${fresh?'':' · last known snapshot'}`:'');
 text('offer-decision',decision?channelDecisionText(decision):policy.checked_at?'No channel outcome recorded yet.':'Worker data is loading or currently unavailable.');
 const history=policy.channel_history;
 const cutoff=Date.now()-24*60*60_000;
 const loaded=history?.recent||[],recent=loaded.filter(entry=>Date.parse(entry.checked_at)>=cutoff);
 const totals=fresh&&history?.window_hours===24&&recent.length===loaded.length?history.rejections:null;
 const counts=totals||Object.create(null);
 if(!totals){
  for(const entry of recent)if(!entry.accepting)counts[entry.reason]=(counts[entry.reason]??0)+1;
 }
 const reasons=Object.entries(counts).sort((a,b)=>b[1]-a[1]);
 const rejected=reasons.reduce((sum,[,count])=>sum+count,0);
 text('channel-history-title',`Decision history · last 24 hours${rejected?` · ${rejected} ${rejected===1?'decline':'declines'}`:''}`);
 text('channel-history-info',history?.error?'The decision archive could not be fully read or written.':recent.length?
  'Repeated checks count once per channel, result and reason until the decision changes.':
  history?'No decisions recorded in the last 24 hours.':'The archive is still waiting for current worker data.');
 const summary=$('channel-history-reasons'),list=$('channel-history-rows');
 summary.replaceChildren();list.replaceChildren();
 for(const [reason,count] of reasons){
  const item=document.createElement('li');item.textContent=`${count} × ${feePolicyReason(reason)||reason}`;summary.append(item);
 }
 for(const entry of recent){
  const item=document.createElement('li'),heading=document.createElement('strong'),detail=document.createElement('p');
  heading.className=entry.accepting?'channel-result is-good':'channel-result is-bad';
  heading.textContent=`${entry.accepting?'✓ Admitted':'× Declined'} · ${channelDecisionDate(entry.checked_at)}`;
  detail.textContent=channelDecisionText(entry);
  item.append(heading,detail);list.append(item);
 }
 text('channel-history-caption',recent.length?`Latest ${recent.length} recorded decisions`:'');
}
function feeReadinessView(snapshot,now=Date.now()){
 const miner=snapshot?.host?.miner||{},p=miner.fee_policy||{},t=snapshot?.testnet;
 const age=stamp=>{const parsed=Date.parse(stamp);return Number.isFinite(parsed)?now-parsed:Infinity;};
 const hostFresh=!snapshot?.host_cached&&!snapshot?.poll_error&&age(snapshot?.host?.checked_at)>=-15000&&age(snapshot?.host?.checked_at)<90000;
 const quoteAge=age(p.checked_at);
 const policyFresh=hostFresh&&p.fresh===true&&quoteAge>=-15000&&quoteAge<90000;
 const finalized=feeRaw(p.available_raw),live=feeRaw(p.live_available_raw);
 const available=finalized!==null&&live!==null&&live<finalized?live:finalized;
 const reserve=feeRaw(p.reserve_raw),minimum=feeRaw(p.min_escrow_raw);
 const loss=feeRaw(p.estimated_loss_raw),limit=feeRaw(p.loss_limit_raw);
 const validLimit=limit===0n||p.policy_version===16&&p.market_pricing==='market_trial'&&limit===5n*10n**18n;
 const known=policyFresh&&[6,7,8,9,10,11,12,13,14,15,16].includes(p.policy_version)&&p.policy_mode==='balance_first'&&validLimit&&feeRaw(p.idle_loss_limit_raw)!==null&&p.config_valid===true&&
  loss!==null&&limit!==null&&available!==null&&reserve!==null&&reserve>0n&&minimum!==null&&minimum>0n;
 const enough=known&&available>=reserve,missing=known&&!enough?reserve-available:0n;
 const controller=snapshot?.controller;
 const stopped=controller?.network==='testnet'&&controller.genesis==='0x918abd58fb16306b30ef3886514cfaebffecb4de43e82b6f8ec4795c43cfd800'&&age(controller.updated_at)<60000&&controller.runtime_state==='stopped'&&controller.full_stop_verified===true;
 const chainFresh=age(t?.checked_at)>=-15000&&age(t?.checked_at)<60000;
 const chainOK=chainFresh&&t?.genesis_ok===true&&t.rpc_ok===true&&t.rpc_state==='healthy'&&t.health?.isSyncing===false;
 const technicalOK=hostFresh&&!stopped&&chainOK&&miner.worker_running===true&&miner.registered===true&&miner.calibrated===true&&miner.identity_verified===true&&miner.signer_fenced===false;
 const technicalBad=stopped||hostFresh&&(minerSignerBlocked(miner)||miner.worker_running===false||miner.registered===false||miner.calibrated===false||miner.identity_verified===false)||chainFresh&&t?.rpc_ok===false;
 let technicalDetail=stopped?'Miner is fully stopped.':!hostFresh?'Current host status unavailable.':minerSignerBlocked(miner)?'Signer awaiting transaction reconciliation.':miner.worker_running===false?'Worker is stopped.':miner.registered===false?'Registration pending.':miner.calibration_recovering===true?'The worker renews calibration automatically after downtime.':miner.calibrated===false?'Calibration not yet confirmed.':miner.identity_verified===false?'Worker identity unconfirmed.':!chainOK?'Checking chain freshness and health.':technicalOK?'Worker online · calibrated · signer available':'Checking service readiness.';
 let tone='unknown',title='Checking admission',detail='Loading current worker and chain data.';
 if(stopped){tone='bad';title='Miner stopped';detail=technicalDetail;}
 else if(technicalBad){tone='bad';title='Service readiness unconfirmed';detail=technicalDetail;}
 else if(policyFresh&&p.accepting===false){tone='bad';title='Order admission paused';detail=feePolicyText(miner);}
 else if(known&&(!enough||loss>limit)){tone='bad';title='Offer outside limits';detail='The fee reserve or loss limit cannot support this offer.';}
 else if(known&&technicalOK&&p.accepting===true&&miner.session_ready===true){tone='good';title='Ready for buyer requests';detail=p.market_pricing==='market_trial'?'One-turn offer with a capped fee subsidy.':'The worker quotes the estimated break-even price. Buyers choose where to route orders.';}
 else if(known){detail=technicalOK?'The worker has yet to confirm session readiness.':technicalDetail;}
 const progress=known?Number((available>=reserve?reserve:available)*10000n/reserve)/100:0;
 return {p,miner,known,policyFresh,available,reserve,minimum,loss,limit,enough,missing,technicalOK,technicalBad,technicalDetail,tone,title,detail,progress};
}
function paintFeeReadiness(){
 const root=$('fee-readiness');if(!root)return;
 const v=feeReadinessView(state);
 const tone=(id,value)=>{const el=$(id);if(!el)return;for(const name of ['good','bad','unknown'])el.classList.toggle('is-'+name,name===value);};
 tone('fee-readiness',v.tone);tone('fee-funding-card',v.known?(v.enough?'good':'bad'):'unknown');
 tone('fee-technical-card',v.technicalOK?'good':v.technicalBad?'bad':'unknown');
 text('fee-gate-title',v.title);text('fee-gate-detail',v.detail);
 text('fee-gate-badge',v.tone==='good'?'✓ Admitted':v.tone==='bad'?'× Paused':'… checking');
 text('fee-funds',feeAmount(v.available));text('fee-reserve',feeAmount(v.reserve,true));
 $('fee-funds').title=feeExact(v.available);$('fee-reserve').title=feeExact(v.reserve);
 text('fee-funding-status',!v.known?'Snapshot stale':v.enough?'✓ Reserve covered':`× Short by ${v.missing<10n**16n?'< 0.01':feeAmount(v.missing,true)} FLOP`);
 $('fee-reserve-fill').style.width=v.progress+'%';
 $('fee-reserve-meter').setAttribute?.('aria-valuenow',String(v.progress));
 $('fee-reserve-meter').setAttribute?.('aria-valuetext',v.known?`${feeAmount(v.available)} of ${feeAmount(v.reserve,true)} Test-FLOP available`:'Data stale');
 const p=v.p;
 for(const [id,raw] of [['offer-minimum',v.minimum],['overview-offer',v.minimum],['offer-fees',p.normal_fees_raw],['offer-share',p.estimated_payment_raw],['offer-loss',v.loss],['offer-limit',v.limit],['offer-idle-limit',p.idle_loss_limit_raw]]){
  const n=feeRaw(raw);
  text(id,!v.known||n===null?'—':n>0n&&n<10n**16n?feePrecise(n):feeAmount(n,(id==='offer-minimum'||id==='overview-offer')));
  $(id).title=v.known?feeExact(n):'Current measurement unavailable';
 }
 text('offer-pending',v.known?p.pending_requests??'—':'—');
 const confirmed=v.known&&[7,8,9,10,11,12,13,14,15,16].includes(p.policy_version)&&p.surplus_ready===true;
 const net=confirmed&&/^-?\d+$/.test(p.surplus_net_raw)?BigInt(p.surplus_net_raw):null;
 const available=feeRaw(p.surplus_available_raw),cap=feeRaw(p.idle_loss_limit_raw);
 text('offer-surplus-net',net===null?'—':(net<0n?'−':'')+feePaymentAmount(net<0n?-net:net));
 text('offer-surplus-reserved',confirmed?feePaymentAmount(p.surplus_reserved_raw):'—');
 text('offer-surplus-usable',confirmed&&available!==null&&cap!==null?feePaymentAmount(available<cap?available:cap):'—');
 const idleMessage=p.idle_reason==='idle'?'Idle window satisfied. The miner evaluates lower-budget direct orders against alternatives.':
  p.idle_reason==='idle_wait'?`Time until the exception becomes available ${Math.ceil(p.idle_wait_remaining_seconds/60)} min of idle time.`:
  feePolicyText({fee_policy:{fresh:true,reason:p.idle_reason}});
 const surplusMessage=![7,8,9,10,11,12,13,14,15,16].includes(p.policy_version)?'':!confirmed?' · surplus check pending.':available===0n?' · loss exceptions paused until surplus is available.':'';
 if(v.known&&p.policy_version>=12){
  const detail=p.market_pricing==='market_trial'
   ?'One-turn offers start at 6.25 Test-FLOP. The operating reserve covers the estimated upfront charge, a 10% buffer and a 50 Test-FLOP remaining balance.'
   :p.market_pricing==='refund_adjusted'
   ?`The minimum budget covers estimated fees after refunds plus 10%. The operating reserve covers the full upfront charge and ${p.committed_sessions??0} active commitments.`
   :p.market_pricing==='economics_floor'
   ?'The minimum budget uses the median measured chain fee. Higher current fees raise the offer.'
   :p.market_pricing==='competitive'
   ?'One-turn offers start at 11 Test-FLOP with a 10% fee buffer.'
   :p.pricing_tier==='current_fees'
   ?'More than 100 FLOP remains after reserving operating funds. The minimum covers current fees.'
   :'At most 100 FLOP remains after reserving operating funds. The minimum covers risk-adjusted fees plus a 10% target margin.';
  $('offer-fees').title=detail;
  text('fee-gate-detail',v.detail+' '+detail+(p.policy_version===13?' New orders require at least 12 Test-FLOP in escrow.':''));
 }else if(v.known&&p.policy_version===11){
  const detail='Fee estimate '+feePrecise(p.normal_fees_raw)+' Test-FLOP. It uses finalized block '+p.block+', live block '+p.live_quote_block+' and historical risk block '+p.risk_block+'. The minimum also includes '+feePrecise(p.target_margin_raw)+' Test-FLOP in target profit (10% of estimated fees).';
  $('offer-fees').title=detail;
  text('fee-gate-detail',v.detail+' '+detail);
 }else if(v.known&&p.policy_version>=8){
  const label='Each transaction uses the higher fee estimate. Finalized block '+p.block+': '+feePrecise(p.finalized_normal_raw)+' Test-FLOP. live block '+p.live_quote_block+': '+feePrecise(p.live_normal_raw)+' Test-FLOP.';
  $('offer-fees').title=label;
  text('fee-gate-detail',v.detail+' fee comparison for '+p.max_new_turns+' Turn(s): finalized '+feeAmount(p.finalized_normal_raw)+' · live '+feeAmount(p.live_normal_raw)+' Test-FLOP. Each transaction uses the higher estimate.');
 }
 text('offer-idle-status',v.known?(p.market_pricing==='market_trial'?'Estimated fee subsidy up to 5 Test-FLOP for one turn.':p.policy_version>=11?'Zero-FLOP loss limit. Direct orders use the public offer floor.':idleMessage+surplusMessage):'Current check pending.');
 for(const id of ['offer-turns','overview-offer-turns'])text(id,v.known?p.max_new_turns:'—');
 if(v.known&&p.min_session_blocks)text('fee-gate-detail',$('fee-gate-detail').textContent+' Minimum duration '+p.min_session_blocks+' blocks.');
 text('offer-direct-turns',v.known?p.max_direct_turns:'—');
 text('fee-technical-value',v.technicalOK?'Ready':v.technicalBad?'Blocked':'Checking');text('fee-technical-detail',v.technicalDetail);
 paintChannelDecisions(p,v.policyFresh);
 const stats=state.host?.statistics;
 const totals=stats?.network==='testnet'&&stats.genesis==='0x918abd58fb16306b30ef3886514cfaebffecb4de43e82b6f8ec4795c43cfd800'?stats.totals:null;
 for(const [id,key] of [['offer-opened','opened'],['offer-processed','turns'],['offer-settlements','settlements']])text(id,totals?.[key]??'—');
 text('offer-stats-period',totals&&stats.started_at?'Worker records since '+new Date(stats.started_at).toLocaleDateString('en-US'):'Since worker records began');
 const vouchers=state.vouchers,issued=vouchers?.instruments?.find(x=>x.source==='MinerInferenceFee');
 text('offer-vouchers',vouchers?.complete&&vouchers.checked_at&&issued?feePrecise(issued.earned_raw):'—');
 text('offer-voucher-date',vouchers?.complete&&issued?`${vouchers.stale||state.poll_error||Date.now()-Date.parse(vouchers.checked_at)>120000?'Last confirmed snapshot':'Finalized'} · Block ${vouchers.through_block} · ${time(vouchers.checked_at)}`:'Reconciling finalized voucher issuance');
 text('fee-checked',v.p.checked_at?`${v.policyFresh?'Live':'Last snapshot'} · ${time(v.p.checked_at)}`:'Fee estimate pending');
}

function paintTestnet(){

 const t=state?.testnet;

 const fresh=t?.checked_at&&Date.now()-Date.parse(t.checked_at)<60000&&!state.poll_error;

 const verified=fresh&&t.genesis_ok;

 text('testnet-identity',!t?'Checking':!fresh?'Stale data':verified?'Confirmed':'Unconfirmed');

 $('testnet-identity').classList.toggle('good',!!verified);

 text('testnet-chain',t?.rpc_label||t?.chain||'Private testnet RPC');

 text('testnet-block',fresh&&t?.rpc_ok?'# '+fmt(t.block):'—');

 const networkStatus=testnetNetworkStatus(t,fresh);

 const warning=networkStatus.warning;

 text('testnet-finality',networkStatus.finality);

 $('testnet-finality').classList.toggle('bad',warning);

 $('testnet-block').classList.toggle('bad',warning);

 text('testnet-reference',networkStatus.referenceText);

 const notice=$('testnet-network-warning');

 notice.hidden=!warning;

 text('testnet-network-detail',networkStatus.detail);

 paintOnboarding();
 paintFeeReadiness();

}



function paintOnboarding(){

 const o=state?.onboarding;

 const fresh=o?.checked_at&&Date.now()-Date.parse(o.checked_at)<180000&&!state.poll_error;

 const gpu=state?.host?.gpus?.[0],hostFresh=gpu&&Date.now()-Date.parse(state.host.checked_at)<60000;

 const memory=hostFresh?Number(gpu.memory_total):null;

 text('model-host',memory?`${fmt(memory)} MiB VRAM`:'GPU measurement unavailable');

 const defaultModel=o?.models?.find(m=>m.min_gpu_memory_mib);

 const tooSmall=memory&&defaultModel&&memory<defaultModel.min_gpu_memory_mib;

 const miner=state?.host?.miner;

 text('model-summary',miner?.preflight?.passed?`${miner.model_name} has been locally tested with the full ${fmt(miner.context)}-token profile on the GPU. Network calibration and model market are recorded separately.`:tooSmall?'The model market table lists compatible and untested GPU profiles.':'Checking model approval and local GPU qualification.');

 $('model-list').replaceChildren(...(o?.models||[]).map(m=>{

  const row=node('div','model-row'),content=node('div');

  content.append(node('strong',null,m.name),node('small',null,fresh&&m.profile_published?'Profile and context window published':'Profile not currently confirmed'));

  if(m.min_gpu_memory_mib)content.append(node('small',null,`Official minimum: ${fmt(m.min_gpu_memory_mib)} MiB`));

  content.append(node('small',null,fresh&&m.gateway_listed?'Listed in the testnet gateway':'No current gateway listing confirmed'));

  const local=m.hash===miner?.model_hash&&miner?.preflight?.passed;

  if(m.hash===miner?.model_hash&&miner.model_verified)content.append(node('small',null,'Verified on testnet · checked live'));

  const checkedModel=state?.host?.model_market?.models?.find(x=>x.hash===m.hash);

  const verdict=checkedModel?.gpu_support==='incompatible'?'GPU profile incompatible':checkedModel?.gpu_support==='too_large'?'Insufficient VRAM':local?'Locally verified':!fresh?'Unconfirmed':m.min_gpu_memory_mib?(memory?(memory<m.min_gpu_memory_mib?'Insufficient VRAM':'VRAM minimum satisfied'):'Check host'):'Not locally qualified';

  row.append(content,node('span',m.min_gpu_memory_mib&&memory<m.min_gpu_memory_mib?'bad':'muted',verdict));return row;

 }));

}
