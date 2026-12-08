/* Testnet operational evidence plus private, bounded backend content previews. */
let statsLive=null;
let requestPreviews=null,requestPreviewError='';
const statsNumber=value=>{try{return new Intl.NumberFormat('en-US').format(BigInt(value));}catch{return '—';}};
const statsDuration=value=>{const n=Math.max(0,Math.floor(value||0));return `${Math.floor(n/3600)} h ${Math.floor(n%3600/60)} min`;};
const statsDate=value=>value?new Date(value).toLocaleString('en-US'):'—';
function paintLiveStatistics(data=statsLive){
 if(!data)return;
 const fresh=data.checked_at&&Date.now()-Date.parse(data.checked_at)<10000;
 const active=fresh&&data.available&&data.activity;
 const miner=state?.host?.miner;
 let title='Activity monitoring unavailable',detail='The last observation does not count as current work.';
 if(active){
  const a=data.activity;
   title=a.running?`${a.running} backend request${a.running===1?'':'s'} running`:
   miner?.registered?(data.worker_running?(minerFeeBlocked(miner)?'Worker online · order admission paused':'Worker waiting for work'):'Worker is stopped'):'Waiting for testnet admission';
  detail=a.running?`${a.inference_running} Inference · ${a.calibration_running} calibration · longest request ${Math.round(a.oldest_running_seconds)} s`:
   `${statsNumber(a.completed)} successful and ${statsNumber(a.failed)} failed backend requests since backend startup.`;
  if(a.last_finished)detail+=` Last request: ${statsDate(a.last_finished.time)} (${a.last_finished.ok?'successful':'failed'}).`;
 }
 if(data.paused){title='Miner fully stopped';detail='Docker and WSL are shut down. Saved statistics are retained.';}
 text('live-state',title);text('live-detail',detail);
 $('live-dot').classList.toggle('working',!!(active&&data.activity.running));
 $('live-dot').classList.toggle('ready',!!(active&&!data.activity.running&&!minerFeeBlocked(miner)));
 $('live-dot').classList.toggle('warning',!!(active&&!data.activity.running&&minerFeeBlocked(miner)));
 text('live-freshness',data.paused?'Paused':fresh&&data.available?'Live · '+time(data.checked_at):'Measurement unavailable');
 const gn=data.gn_calendar||state?.host?.statistics?.gn_calendar;
 for(const key of ['hour','day','week','month'])text('gn-'+key,gn?statsNumber(gn.totals[key]):'—');
 text('gn-detail','GN from completed worker turns · Europe/Berlin calendar · Monday week start. Vouchers require finalized campaign issuance from block 448,897. Backend requests alone do not prove network work.');
}
function statsChart(statistics){
 const hours=Number($('history-range').value),metric=$('history-metric').value;
 const end=Date.now()/1000,start=end-hours*3600;
 const rows=(statistics.series||[]).filter(r=>r.minute>=start&&r.minute<=end);
 const svg=$('history-chart');svg.replaceChildren();
 const element=(tag,attributes,value)=>{const item=document.createElementNS('http://www.w3.org/2000/svg',tag);for(const [k,v] of Object.entries(attributes))item.setAttribute(k,v);if(value!==undefined)item.textContent=value;svg.append(item);return item;};
 const x=t=>50+(t-start)/(end-start)*930;
 const value=r=>metric==='jobs'?r.jobs:metric==='paid'?Number(r.reward_raw)/1e18:r.avg;
 const max=metric==='gpu'?100:Math.max(1,...rows.map(value));
 const y=v=>185-Math.min(max,v)/max*160;
 for(let i=0;i<=4;i++){
  const v=max*i/4;
  element('line',{x1:50,x2:980,y1:y(v),y2:y(v),class:'grid'});
  element('text',{x:43,y:y(v)+4,'text-anchor':'end',class:'axis'},new Intl.NumberFormat('en-US',{maximumFractionDigits:4}).format(v)+(metric==='gpu'?' %':''));
  const t=start+(end-start)*i/4;
  element('text',{x:x(t),y:210,'text-anchor':'middle',class:'axis'},new Date(t*1000).toLocaleTimeString('en-US',{hour:'2-digit',minute:'2-digit'}));
 }
 if(metric==='gpu'){
  let path='',previous=null;
  for(const r of rows){
   if(r.avg===null||r.avg===undefined){previous=null;continue;}
   element('line',{x1:x(r.minute),x2:x(r.minute),y1:y(r.avg),y2:y(r.peak??r.avg),class:'peak'});
   path+=(previous!==null&&r.minute-previous<=90?' L':' M')+x(r.minute).toFixed(2)+' '+y(r.avg).toFixed(2);
   previous=r.minute;
  }
  element('path',{d:path,class:'avg',fill:'none'});
 }else for(const r of rows){const v=value(r);if(v>0)element('rect',{x:x(r.minute),y:y(v),width:Math.max(2,930/(hours*60)*.8),height:185-y(v),class:metric==='jobs'?'jobbar':'rewardbar'});}
 text('history-caption',`${hours} h · ${metric==='gpu'?'Average and peak':metric==='jobs'?'Worker turns':'Test-FLOP reported by worker'}`);
 text('history-note',rows.length?'Minute values from received observations. Gaps remain visible; GPU load includes other programs.':'No observations are available for this period yet.');
}
function paintStatistics(){
 const s=state?.host?.statistics;
 if(!s||s.network!=='testnet'||s.genesis!=='0x918abd58fb16306b30ef3886514cfaebffecb4de43e82b6f8ec4795c43cfd800')return;
 const t=s.totals||{};
 text('stats-since','Since '+statsDate(s.started_at));
 text('stat-turns',statsNumber(t.turns));text('stat-gn',statsNumber(t.gn)+' GN reported by worker');
 text('stat-settled',statsNumber(t.settlements));
 const period=feeSpendView(state),paid=period.known&&period.complete?feeRaw(period.p.gross_raw):null;
 text('stat-paid',paid===null?'Checking payout statistics':feeAmount(paid)+' gross Test-FLOP since '+period.p.period_label);
 $('stat-paid').title=paid===null?'Reconciliation in progress':feeExact(paid)+' gross';
 text('stat-uptime',statsDuration(t.observed_worker_seconds));
 text('stat-restarts',`${s.services?.worker?.running?'Worker running':'Worker stopped'} · ${s.services?.worker?.restarts??'—'} Docker restarts for this container`);
 text('stat-gpu',t.gpu_avg===null?'—':`${fmt(t.gpu_avg)} / ${fmt(t.gpu_peak)} %`);
 text('stat-energy',fmt(t.gpu_energy_kwh)+' kWh');text('stat-errors',statsNumber(t.errors));
 text('stats-coverage',`${statsDuration(t.observed_seconds)} observed · GPU sampled every ${s.sampling_seconds} s · GPU history ${s.retention_days} days · ${statsNumber(s.events_total)} stored activities.`);
 text('stats-warning',[s.warning,'Payouts are gross. See Turn admission for current costs and eligibility.'].filter(Boolean).join(' '));
 $('stats-warning').classList.toggle('bad',!!s.warning);
 paintNetworkObservations();
 statsChart(s);
 paintJobRows(s);
 if(!statsLive)paintLiveStatistics(s.live);
}
function paintNetworkObservations(){
 const anchor=$('stats-warning');if(typeof anchor?.after!=='function')return;
 let box=$('community-diagnostics');
 if(!box){box=node('details');box.id='community-diagnostics';anchor.after(box);}
 const summary=node('summary',null,'Public discovery & verified fees');
 const observation=state?.host?.network_observations||{},audit=state?.host?.session_fee_audit||{};
 const rows=observation.sources||[],checks=observation.public_handshake||{},gateway=observation.gateway||{};
 const measured=observation.checked_at?' · checked '+statsDate(observation.checked_at):'';
 const own=node('p','footnote',`Own endpoint: ${checks.alive?'Challenge handshake verified':'Handshake unconfirmed'}; Gateway: ${gateway.confirmed?(gateway.own_listed?'listed':'currently unlisted'):'unconfirmed'}.${measured} See the signed session proof to verify readiness.`);
 const table=node('table','job-table'),head=node('tr');
 for(const title of ['Source','Snapshot','entries','Minimum budgets','Own miner'])head.append(node('th',null,title));
 const thead=node('thead');thead.append(head);table.append(thead);const body=node('tbody');
 for(const r of rows){
  const row=node('tr'),link=node('a',null,r.name);link.href=r.url;link.target='_blank';link.rel='noopener noreferrer';
  const source=node('td');source.append(link);row.append(source);
  const own=r.scope==='operator_fleet'?'External fleet · listing optional':r.own_listed?(r.own?.status||'listed')+(r.own?.success_rate_24h!=null?` · ${fmt(r.own.success_rate_24h*100)}% success reported by source`:''):'No listing confirmed';
  for(const value of [!r.available?'unavailable':r.fresh?'current':'Source unverified or stale',r.available?r.rows:'—',r.minimum_escrow_range_flop?r.minimum_escrow_range_flop.join('–')+' Test-FLOP':'—',own])row.append(node('td',null,value));
  body.append(row);
 }
 table.append(body);const scroll=node('div','table-scroll');scroll.append(table);
 const items=audit.results||[],samples=node('div');
 if(items.length){
  samples.append(node('p','footnote','Miner fees attributed to selected completed sessions across all blocks from before opening to settlement. Electricity and other costs are excluded.'));
  const t=node('table','job-table'),h=node('tr');for(const x of ['Block','Payout','Chain fees','Net Test-FLOP'])h.append(node('th',null,x));
  const th=node('thead');th.append(h);t.append(th);const tb=node('tbody');
  for(const r of items){const tr=node('tr');for(const x of [r.to,Number(r.paid_raw)/1e18,Number(r.attributed_native_fees_raw)/1e18,Number(r.net_after_attributed_native_fees_raw)/1e18])tr.append(node('td',null,typeof x==='number'?new Intl.NumberFormat('en-US',{maximumFractionDigits:4}).format(x):x));tb.append(tr);}
  t.append(tb);samples.append(t);
 }
 const note=node('p','footnote','Community figures are third-party reports. The 70% threshold is a heuristic. External fleets can operate without listings.');
 box.replaceChildren(summary,own,scroll,samples,note);
}
function activityHash(value){return typeof value==='string'&&/^(?:0x)?[0-9a-f]{64}$/i.test(value)?'0x'+value.replace(/^0x/i,'').toLowerCase():null;}
function activityRaw(value){try{return typeof value==='string'&&/^(0|[1-9][0-9]*)$/.test(value)?BigInt(value):null;}catch{return null;}}
const activityWindowMs=24*60*60*1000;
function buildActivityGroups(snapshot,previews,knownChannels=[]){
 const genesis='0x918abd58fb16306b30ef3886514cfaebffecb4de43e82b6f8ec4795c43cfd800',address=snapshot?.host?.miner?.address;
 const statistics=snapshot?.host?.statistics||{},local=statistics.session_evidence||{},ledger=snapshot?.miner_fees||{};
 const localOK=!!address&&local.schema===1&&local.network==='testnet'&&local.genesis===genesis&&local.address===address&&local.source==='authenticated_local_session_records';
 const feesOK=!!address&&ledger.schema===1&&ledger.network==='testnet'&&ledger.genesis===genesis&&ledger.address===address&&ledger.source==='transactionPayment.TransactionFeePaid'&&ledger.scope==='finalized_miner_signed_current_nonce_sequence';
 const groups=new Map(),legacy=[],txIndex=new Map(),seenFees=new Set();
 const feeComplete=feesOK&&ledger.complete===true&&ledger.records_complete===true&&ledger.associations_complete===true;
 const group=(id,channel,type='session')=>{
  if(!groups.has(id))groups.set(id,{id,channel,type,events:[],turns:new Map(),paid:new Map(),fees:new Map(),checkpoints:0,requests:0,failures:0,localRetired:false,latest:0,feeComplete});
  return groups.get(id);
 };
 const session=channel=>group('session:'+channel,channel);
 for(const channel of knownChannels)if(activityHash(channel)===channel)session(channel);
 const add=(g,event)=>{
  if(g.events.some(e=>e.id===event.id))return;
  g.events.push(event);const stamp=Date.parse(event.time);if(Number.isFinite(stamp))g.latest=Math.max(g.latest,stamp);
 };
 if(localOK)for(const record of local.sessions||[]){
  const channel=activityHash(record.channel);if(!channel)continue;
  const g=session(channel);g.localRetired=record.retired===true;
  for(const t of record.turns||[]){
   const gn=activityRaw(t.gn);if(!Number.isSafeInteger(t.turn)||t.turn<0||gn===null)continue;
   g.turns.set(t.turn,gn);
   add(g,{id:'turn:'+channel+':'+t.turn,kind:'turn',turn:t.turn,gn:t.gn,time:t.recorded_at,label:'Turn '+t.turn,source:'Local turn receipt · stored',note:(t.acked?'Acknowledged by buyer':'Buyer acknowledgement absent from this receipt')+(t.toploc?' · TOPLOC vorhanden':''),fee_raw:null});
  }
  const c=record.checkpoint;
  if(c&&Number.isSafeInteger(c.through_turn)&&activityRaw(c.gn)!==null){g.checkpoints++;
   add(g,{id:'checkpoint:'+channel+':'+c.through_turn,kind:'checkpoint',turn:c.through_turn,gn:c.gn,time:c.recorded_at,label:'Checkpoint through turn '+c.through_turn,source:'Latest stored checkpoint',fee_raw:null});}
 }
 if(feesOK)for(const r of ledger.records||[]){
  const tx=activityHash(r.tx),fee=activityRaw(r.fee_raw);if(!tx||fee===null||seenFees.has(tx))continue;seenFees.add(tx);
  const channel=r.association_schema===1?activityHash(r.channel):null;
  const g=channel?session(channel):group(r.association_schema===1?'account':'fee-unassigned',null,r.association_schema===1?'account':'unassigned_fee');
  g.fees.set(tx,fee);if(r.success===false)g.failures++;
  const settled=channel&&r.success===true&&r.settlement&&activityRaw(r.settlement.paid_raw)!==null&&activityRaw(r.settlement.gn)!==null;
  const event={id:'tx:'+tx,kind:settled?'settled':r.success===false?'error':'chain',turn:r.turn,tx,time:r.time,call:r.call,fee_raw:r.fee_raw,success:r.success,block:r.block,source:'Finalized chain transaction',paid_raw:settled?r.settlement.paid_raw:null,gn:settled?r.settlement.gn:undefined};
  if(settled)g.paid.set(tx,{raw:BigInt(r.settlement.paid_raw),source:'chain'});
  add(g,event);txIndex.set(tx,{g,event});
 }
 const statsOK=statistics.network==='testnet'&&statistics.genesis===genesis&&(!statistics.address||statistics.address===address);
 if(statsOK)for(const e of statistics.events||[]){
  const tx=activityHash(e.tx),match=tx&&txIndex.get(tx);
  if(match){
   if(e.kind==='settled'){
    const paid=activityRaw(e.paid_raw??(typeof dashboardDecimalRaw==='function'?dashboardDecimalRaw(e.paid_flop)?.toString():undefined));
    if(!match.g.paid.has(tx)&&paid!==null){match.g.paid.set(tx,{raw:paid,source:'worker'});Object.assign(match.event,{kind:'settled',paid_raw:String(paid),payment_source:'worker',gn:e.gn});}
   }
   continue;
  }
  let channel=activityHash(e.channel||e.channel_id);
  if(!channel&&typeof e.session_prefix==='string'&&/^0x[0-9a-f]{12,64}$/.test(e.session_prefix)){
   const candidates=[...groups.values()].filter(g=>g.channel?.startsWith(e.session_prefix));
   if(candidates.length===1)channel=candidates[0].channel;
   else if(e.session_prefix.length===66)channel=e.session_prefix;
  }
  if(!channel){legacy.push(e);continue;}
  const g=session(channel),id='worker:'+(e.id||[e.kind,e.time,e.turn,e.tx].join(':'));
  if(e.kind==='settled'&&tx&&activityRaw(e.paid_raw)!==null&&!g.paid.has(tx))g.paid.set(tx,{raw:BigInt(e.paid_raw),source:'worker'});
  if(e.kind==='turn'&&g.turns.has(e.turn))continue;
  const label=e.kind==='opened'?'Session opened':e.kind==='turn_failed'?(e.reason==='client_disconnect'?'Client disconnected':'Turn failed'):undefined;
  add(g,{...e,id,source:'Worker log with session ID',label,fee_raw:null});
  if(e.kind==='turn'&&activityRaw(e.gn)!==null)g.turns.set(e.turn,BigInt(e.gn));
 }
 const requestsOK=previews?.network==='testnet'&&previews.genesis===genesis;
 if(requestsOK)for(const entry of previews.entries||[]){
  const channel=activityHash(entry.task_hash),known=channel&&groups.has('session:'+channel);
  const g=known?session(channel):group('request:'+entry.id,null,'request');g.requests++;
  const backendStatus=entry.ok===true?'Backend succeeded':entry.ok===false?'Backend failed':'';
  const note=[backendStatus,Number.isInteger(entry.http_status)?'HTTP '+entry.http_status:''].filter(Boolean).join(' · ');
  add(g,{...entry,id:'request:'+entry.id,kind:'request',label:'Backend request'+(entry.turn==null?'':' · Turn '+entry.turn),source:known?'Backend request session ID':'Session match unconfirmed',note,request:entry,fee_raw:null});
 }
 const result=[...groups.values()].map(g=>{
  const proof=feesOK&&g.channel&&ledger.channel_outcomes?.[g.channel];
  if(proof&&proof.id===g.channel&&Number.isSafeInteger(proof.head)&&proof.head<=ledger.head){
   g.outcome=proof;
   const terminal=['TimedOutRefunded','Settled'].includes(proof.state)&&activityHash(proof.tx)&&activityHash(proof.hash)&&Number.isSafeInteger(proof.block)&&proof.block<=proof.head;
   if(terminal){
    if(proof.state==='Settled'&&activityRaw(proof.paid_raw)!==null)g.paid.set(proof.tx,{raw:BigInt(proof.paid_raw),source:'chain'});
    g.refunded=proof.state==='TimedOutRefunded'&&proof.paid_raw==='0'&&!g.paid.size;
    if(g.refunded||proof.state==='Settled')add(g,{id:'tx:'+proof.tx,kind:g.refunded?'refund':'settled',tx:proof.tx,time:proof.time,block:proof.block,
     label:g.refunded?'Budget refunded to buyer':'Miner payout',source:'Finalized block '+proof.block,paid_raw:proof.paid_raw,
     note:g.refunded?'Miner payout 0 · The miner pays any network fees already charged.':undefined});
   }
  }
  g.gn=[...g.turns.values()].reduce((n,v)=>n+v,0n);g.fee=[...g.fees.values()].reduce((n,v)=>n+v,0n);g.payment=[...g.paid.values()].reduce((n,v)=>n+v.raw,0n);
  g.paymentSource=[...g.paid.values()].some(p=>p.source!=='chain')?'worker':'chain';
  g.events.sort((a,b)=>(Date.parse(b.time)||0)-(Date.parse(a.time)||0));
  g.turnFailure=g.events.find(e=>e.kind==='turn_failed'&&!g.turns.has(e.turn));
  g.status=g.paid.size?(g.paymentSource==='chain'?'Settled':'Settlement reported by worker'):g.failures?'Failure receipts':g.type==='request'?'Backend request':g.localRetired?'Finished locally':g.turns.size?'Turn verified':g.type==='account'?'Miner administration':'Chain receipts';
  if(!g.paid.size&&g.type==='session'){
   if(g.refunded)g.status='Timed out · budget returned to buyer';
   else if(g.outcome?.state==='Expired')g.status='Deadline passed · closure pending';
   else if(g.outcome?.state==='Closed')g.status='Closed · payout unconfirmed';
   else if(g.turnFailure)g.status=g.turnFailure.label;
   else if(['Open','PendingAck','Settling'].includes(g.outcome?.state))g.status='Settlement pending';
  }
  return g;
 }).sort((a,b)=>b.latest-a.latest||a.id.localeCompare(b.id));
 return {groups:result,legacy,localOK,feesOK,feeComplete,checkedAt:ledger.checked_at,metadataCheckedAt:local.checked_at};
}

function orderProgressView(snapshot,now=Date.now()){
 const cutoff=now-activityWindowMs;
 const miner=snapshot?.host?.miner,ledger=snapshot?.miner_fees,packet=ledger?.order_progress;
 const genesis='0x918abd58fb16306b30ef3886514cfaebffecb4de43e82b6f8ec4795c43cfd800';
 const valid=!!miner?.address&&ledger?.network==='testnet'&&ledger.genesis===genesis&&ledger.address===miner.address;
 const checkedAt=valid?packet?.checked_at:null;
 const age=now-Date.parse(checkedAt);
 const fresh=age>=-15000&&age<120000&&!ledger.stale&&!snapshot.poll_error;
 const chain=new Map((valid?packet?.channels||[]:[]).filter(row=>activityHash(row.id)===row.id).map(row=>[row.id,row]));
 const stop=miner?.stop_check,stopAge=now-Date.parse(stop?.checked_at);
 const stopValid=stop?.genesis===genesis&&stop.address===miner?.address&&stopAge>=-15000&&stopAge<120000&&!snapshot.host_cached&&!snapshot.poll_error;
 const stopRows=new Map((stopValid?stop.channels||[]:[]).map(row=>[row.id,row.reason]));
 const policy=miner?.fee_policy;
 const decisions=new Map();
 if(miner?.address&&policy?.genesis===genesis&&policy.address===miner.address){
  for(const entry of [policy.last_channel_decision,...(policy.channel_history?.recent||[])]){
   const id=activityHash(entry?.channel),stamp=Date.parse(entry?.checked_at);
   if(!id||!(stamp>=cutoff))continue;
   if(!decisions.has(id))decisions.set(id,[]);
   decisions.get(id).push({entry,stamp});
  }
  for(const entries of decisions.values())entries.sort((a,b)=>b.stamp-a.stamp);
 }
 const known=new Set([...chain.keys(),...decisions.keys()]);
 const {groups,localOK,metadataCheckedAt}=buildActivityGroups(snapshot,null,known);
 const rows=[];
 for(const g of groups){
  if(!g.channel)continue;
  const c=chain.get(g.channel);
  const outcome=c?.outcome?.state==='Settled'||c?.outcome?.state==='TimedOutRefunded'?c.outcome:null;
  const refund=g.refunded||outcome?.state==='TimedOutRefunded';
  const refundAt=refund?Date.parse((outcome??g.outcome)?.time):Infinity;
  const decision=decisions.get(g.channel)?.find(({stamp})=>stamp<=refundAt)?.entry;
  const firstEvidence=Math.min(...g.events.map(event=>Date.parse(event.time)).filter(Number.isFinite),Date.parse(decision?.checked_at)||Infinity);
  const openedAt=c?.opened_at_ms??firstEvidence;
  if(!Number.isFinite(openedAt)||openedAt<cutoff)continue;
  const accepted=c&&c.state!=='PendingAck';
  const opened=g.events.some(e=>e.kind==='opened');
  const inference=g.turns.size>0||g.events.some(e=>e.call==='computeChannel.submitToplocEvidence'&&e.success===true);
  const paid=g.paid.size>0&&g.paymentSource==='chain';
  const settled=paid||outcome?.state==='Settled';
  const rejected=decision?.accepting===false&&!opened&&!inference&&!settled;
  const approved=opened||inference||decision?.accepting===true;
  const terminal=refund||settled||c?.state==='Closed';
  const expired=!terminal&&(c?.state==='Expired'||g.outcome?.state==='Expired');
  const refundUnfunded=expired&&c?.refund_unfunded===true;
  const localAge=now-Date.parse(metadataCheckedAt);
  const localChecked=localOK&&localAge>=-15000&&localAge<90000&&!snapshot.host_cached;
  const stopReason=stopRows.get(g.channel)??(fresh?c?.stop_reason:null);
  const stopWork=opened&&c?.state==='Open'||inference||g.checkpoints||g.localRetired||stopReason==='work'||c?.state==='Settling';
  const stopHolds={reservation:'Capacity reserved',dispute:'Dispute open',forward:'Forward commitment open',live:'Deadline still active',unknown:'Evidence unavailable'};
  const stopLabel=terminal?'This channel is clear for stopping.':
   stopWork?'Stop blocked · work or settlement pending':
   stopHolds[stopReason]?'Stop blocked · '+stopHolds[stopReason]:
   fresh&&c?.state==='Open'?'Stop blocked · order deadline active':
   stopReason==='expired_without_work'&&(stopRows.has(g.channel)||localChecked)?'Clear for stopping · buyer refund pending':
   'Stop check pending for this channel.';
  const deadline=c?.deadline??g.outcome?.expires;
  let refundReason='';
  if(refund){
   refundReason='The buyer received the budget after the order expired and timed out.';
   if(Number.isSafeInteger(deadline))refundReason+=' The deadline passed at block '+fmt(deadline)+'.';
   if(rejected)refundReason+=' The miner declined this order. '+(feePolicyReason(decision.reason)||'The miner logged no reason for declining.');
   else if(!decision&&!approved)refundReason+=' The worker logged no check for this channel.';
   else refundReason+=' The reason settlement did not complete is unknown.';
  }
  const timeoutBlock=Number.isSafeInteger(deadline)?deadline+1:null;
  const timeoutAt=c?.timeout_at?.block===timeoutBlock?c.timeout_at.time:null;
  const settledEvent=g.events.find(event=>event.kind==='settled'&&g.paid.get(event.tx)?.source==='chain');
  const finalTime=(outcome??(refund?g.outcome:settledEvent))?.time;
  const finalBlock=(outcome??(refund?g.outcome:settledEvent))?.block;
  const finalized=finalTime?[(refund?'Refunded on ':'Settled on ')+channelDecisionDate(finalTime),finalBlock?'Block '+fmt(finalBlock):''].filter(Boolean).join(' · '):'';
  const timeoutDetail=timeoutAt?channelDecisionDate(timeoutAt):timeoutBlock?'Block '+fmt(timeoutBlock):'';
  const closeDetail=finalized||(
   refundUnfunded?'Timeout requires a transaction. The buyer receives the refund. The miner would pay the fee if it submitted the transaction.':
   expired?(timeoutDetail?'Eligible for timeout since '+timeoutDetail+' · ':'')+'Refund follows a confirmed timeout transaction. Timing is unknown.':
   c?.state==='Open'&&timeoutBlock?'If work is undelivered, timeout from block '+fmt(timeoutBlock)+' is possible.':''
  );
  const steps=[
   {title:'Channel',text:accepted?'Opened on chain':c?.state==='PendingAck'?'Awaiting acknowledgement':settled||refund?'Confirmed by settlement':'Opening record unavailable',done:accepted||settled||refund},
   {title:'Fee check',text:rejected?(feePolicyReason(decision.reason)||'Declined'):approved?'Admission verified':'Decision unavailable',done:approved,stop:rejected},
   {title:'Session start',text:opened||inference?'Worker started the session':approved?'Awaiting session start':'Start unconfirmed',done:opened||inference},
   {title:'Inference',text:g.turns.size?g.turns.size+(g.turns.size===1?' turn verified':' turns verified'):inference?'TOPLOC evidence available':'Inference unconfirmed',done:inference},
   {title:'Closure',text:refund?'Budget refunded':settled?'Settlement finalized':refundUnfunded?'Finished locally · chain open':
    expired?'Deadline passed · closure pending':terminal?'Closed · outcome unconfirmed':'Closure pending',detail:closeDetail,done:settled||refund,stop:expired&&!refundUnfunded}
  ];
  const waiting=steps.findIndex(step=>!step.done);
  const current=!terminal&&!expired&&!rejected&&waiting>=0?waiting:-1;
  const status=refund?'Budget refunded':settled?'Settled':terminal?'Channel closed · outcome unconfirmed':refundUnfunded?'Finished locally · chain open':expired?'Deadline passed · closure pending':rejected?'Declined by worker':
   inference?'Inference verified · awaiting settlement':opened?'Session started · awaiting inference':approved?'Admitted · awaiting session start':
   c?.state==='Open'?'Channel open · worker start unconfirmed':c?.state==='PendingAck'?'Awaiting acknowledgement':'Channel evidence incomplete';
  rows.push({id:g.channel,steps,current,status,refundReason,stopLabel,chain:c,live:!!c&&['Open','PendingAck','Settling'].includes(c.state),
   recent:Math.max(g.latest,Date.parse(decision?.checked_at)||0),paidRaw:outcome?.state==='Settled'?outcome.paid_raw:paid?g.payment.toString():null});
 }
 rows.sort((a,b)=>Number(b.live)-Number(a.live)||(b.chain?.opened||0)-(a.chain?.opened||0)||b.recent-a.recent);
 return {rows:rows.slice(0,30),fresh,checkedAt,head:valid?packet?.head:null};
}

let selectedOrder=null,orderProgressSignature='',orderOptionsSignature='';
function paintOrderProgress(){
 const select=$('order-progress-select');if(!select)return;
 const view=orderProgressView(state),row=view.rows.find(r=>r.id===selectedOrder)||view.rows[0];
 const list=$('order-progress-steps'),picker=$('order-progress-picker');
 const signature=JSON.stringify([view,row?.id]);
 if(signature===orderProgressSignature)return;
 orderProgressSignature=signature;
 const progressRefund=$('order-progress-refund'),decisionRefund=$('channel-decision-refund');
 const refundReason=row?.refundReason||'';
 if(progressRefund){progressRefund.hidden=!refundReason;progressRefund.textContent=refundReason;}
 if(decisionRefund){
  decisionRefund.hidden=!refundReason;
  decisionRefund.textContent=refundReason?'Selected channel '+row.id.slice(0,12)+'… · '+refundReason:'';
  decisionRefund.title=refundReason?row.id:'';
 }
 picker.hidden=view.rows.length<2;
 const optionsSignature=JSON.stringify(view.rows.map(item=>[item.id,item.live]));
 if(optionsSignature!==orderOptionsSignature){
  orderOptionsSignature=optionsSignature;
  select.replaceChildren(...view.rows.map(item=>{
   const option=node('option',null,item.id.slice(0,10)+'…'+(item.live?' · open':''));
   option.value=item.id;option.title=item.id;return option;
  }));
 }
 list.hidden=!row;
 if(!row){
  text('order-progress-status',view.fresh?'No channels in the last 24 hours':'Channel status currently unavailable');
  text('order-progress-meta','');text('order-progress-note','');list.replaceChildren();return;
 }
 select.value=row.id;
 select.onchange=()=>{selectedOrder=select.value;paintOrderProgress();};
 text('order-progress-status',row.status);
 const c=row.chain,meta=['Channel '+row.id.slice(0,12)+'…'];
 if(c)meta.push('Budget '+feePrecise(c.escrow_raw)+' Test-FLOP','Opened at block '+fmt(c.opened));
 if(c?.reserved_until)meta.push('Reserved through block '+fmt(c.reserved_until));
 if(row.paidRaw!==null)meta.push('Payout '+feePrecise(row.paidRaw)+' Test-FLOP');
 text('order-progress-meta',meta.join(' · '));$('order-progress-meta').title=row.id;
 const stamp=view.checkedAt?(view.fresh?'Finalized chain snapshot':'Last verified chain snapshot')+' '+fmt(view.head)+' · '+channelDecisionDate(view.checkedAt):'Loading chain data for order history.';
 text('order-progress-note',row.stopLabel+' '+stamp);
 list.replaceChildren(...row.steps.map((step,index)=>{
  const current=index===row.current;
  const item=node('li','order-progress-step'+(step.stop?' is-stop':step.done?' is-done':current?' is-current':''));
  if(current)item.setAttribute('aria-current','step');
  item.append(node('strong',null,step.title),node('small',null,step.text));
  if(step.detail)item.append(node('small',null,step.detail));
  return item;
 }));
}
function activityGroupMatches(g,filter){return filter==='all'||filter==='turn'&&g.turns.size>0||filter==='request'&&g.requests>0||filter==='settled'&&g.paid.size>0||filter==='error'&&(g.failures>0||g.events.some(e=>e.kind==='error'||e.kind==='turn_failed'||e.kind==='request'&&e.ok===false));}
const expandedActivityGroups=new Set();
let lastActivitySignature='';
let activityGroupLimit=100;
const activityLabels={settled:'Settlement',error:'Error',opened:'Session opened',ack:'Confirmation',checkpoint:'Checkpoint',turn:'Turn'};
const activityCalls={'computeChannel.forceAck':'Acknowledge session','computeChannel.registerSessionEvidence':'Register session evidence','computeChannel.submitToplocEvidence':'Submit TOPLOC evidence','computeChannel.settle':'Settle session','computeChannel.submitTranscriptCommitment':'Commit transcript','computeChannel.finalize':'Finalize session'};
function activityFeeAmount(value){const raw=activityRaw(value);return raw!==null&&raw>0n&&raw<10n**16n?'< 0.01':feeAmount(value);}
function activityDetail(g){
 const box=node('div','activity-detail');
 if(g.channel){const identity=node('code','activity-full-id',g.channel);box.append(identity);}
 const explanation=node('p','footnote',`${g.turns.size} ${g.turns.size===1?'verified turn':'verified turns'} · ${g.checkpoints} ${g.checkpoints===1?'stored checkpoint':'stored checkpoints'} · ${g.fees.size} ${g.fees.size===1?'fee receipt':'fee receipts'} · ${g.requests} ${g.requests===1?'captured backend request':'captured backend requests'}. ${g.failures?g.failures+' failed chain transactions included. ':''}Local timestamps show when evidence was stored. Older unlabelled logs stay separate.`);
 box.append(explanation);
 const scroll=node('div','table-scroll activity-detail-scroll'),table=node('table','job-table'),head=node('tr');
 for(const label of ['Time / source','Stage','Turn','GN','Gross · FLOP','Fees · FLOP','Content / evidence'])head.append(node('th',null,label));
 const thead=node('thead');thead.append(head);table.append(thead);const body=node('tbody');
 for(const e of g.events){
  const row=node('tr'),stamp=node('td',null,e.time?statsDate(e.time):'—');stamp.append(node('small',null,e.source||'Worker receipt'));
  const step=node('td',null,e.label||activityCalls[e.call]||e.call||activityLabels[e.kind]||e.kind);
  if(e.note)step.append(node('small',null,e.note));
  if(e.success===false)step.append(node('small','bad','Call failed · fee paid'));
  const payout=node('td',null,e.paid_raw!=null?feeAmount(e.paid_raw):'—');
  if(e.paid_raw!=null){payout.title=feeExact(e.paid_raw);if(e.payment_source==='worker')payout.append(node('small',null,'Reported by worker'));
  }
  const fee=node('td',null,e.fee_raw!=null?activityFeeAmount(e.fee_raw):'—');
  fee.title=e.fee_raw!=null?feeExact(e.fee_raw):'No separate chain fee is confirmed for this event.';
  const proof=node('td');
  if(e.request){const button=node('button','secondary','Content');button.type='button';button.addEventListener('click',()=>showRequestContent(e.request));proof.append(button);}
  else if(e.tx){const tx=node('code','activity-tx',e.tx.slice(0,12)+'…');tx.title=e.tx+(e.block?' · Block #'+e.block:'');proof.append(tx);}
  else proof.textContent='—';
  row.append(stamp,step,node('td',null,e.turn==null?'—':String(e.turn)),node('td',null,e.gn==null?'—':statsNumber(e.gn)),payout,fee,proof);body.append(row);
 }
 table.append(body);scroll.append(table);box.append(scroll);return box;
}
function paintJobRows(s=state?.host?.statistics||{}){
 if(requestPreviews?.entries)requestPreviews.entries=requestPreviews.entries.filter(entry=>Date.parse(entry.finished_at||entry.time)>Date.now()-activityWindowMs);
 const filter=$('job-filter').value,model=buildActivityGroups({...state,host:{...state?.host,statistics:s}},requestPreviews);
 const matching=model.groups.filter(g=>activityGroupMatches(g,filter)),shown=matching.slice(0,activityGroupLimit);
 const legacy=model.legacy.filter(e=>filter==='all'||e.kind===filter);
 const signature=JSON.stringify({filter,complete:model.feeComplete,groups:shown.map(g=>[g.id,g.status,String(g.gn),String(g.fee),String(g.payment),g.turns.size,g.checkpoints,g.requests,g.failures,g.events.map(e=>[e.id,e.time,e.note,e.source,e.payment_source,e.fee_raw])]),legacy:legacy.map(e=>e.id)});
 if(signature!==lastActivitySignature){
  lastActivitySignature=signature;
  const rows=[];
  for(const [index,g] of shown.entries()){
   const row=node('tr','activity-group-row'),title=node('td'),heading=g.type==='session'?'Session':g.type==='account'?'Miner administration':g.type==='request'?'Backend request':'Fees without a session ID';
   title.append(node('strong',null,heading),node('small','activity-session-id',g.channel?g.channel.slice(0,14)+'…'+g.channel.slice(-6):g.type==='request'?'No confirmed session match':'Account transactions'));
   if(g.channel)title.title=g.channel;
   const work=node('td',null,g.turns.size?`${g.turns.size} Turn${g.turns.size===1?'':'s'}`:'—');if(g.turns.size)work.append(node('small',null,statsNumber(String(g.gn))+' GN'));
   const realized=g.paid.size>0||g.refunded;
   const paid=node('td',null,realized?activityFeeAmount(String(g.payment)):g.type==='session'?'Unconfirmed':'—');
   if(realized){paid.title=feeExact(String(g.payment));if(g.paymentSource==='worker')paid.append(node('small',null,'Reported by worker'));}
   const fee=node('td',g.fees.size?'activity-fee-value':null,g.fees.size?(g.feeComplete?'':'≥ ')+(g.feeComplete?activityFeeAmount(String(g.fee)):feeAmount(String(g.fee))):'—');
   fee.title=g.fees.size?feeExact(String(g.fee))+(g.feeComplete?' · attributed finalized miner fees':' · fees linked so far, history incomplete'):'No attributed finalized miner fee confirmed.';
   const net=node('td',null,'—');
   if(g.type==='session'){
    if(realized&&g.feeComplete){
     const delta=g.payment-g.fee,mag=delta<0n?-delta:delta,sign=delta<0n?'−':delta>0n?'+':'';
     net.textContent=sign+activityFeeAmount(String(mag));net.title=sign+feeExact(String(mag));
     if(delta<0n)net.className='bad';
     if(g.paymentSource==='worker')net.append(node('small',null,'Reported by worker'));
    }else{net.textContent='Open';net.append(node('small',null,realized?'Fees incomplete':g.fees.size?'Fees already paid':'Payout unconfirmed'));}
   }
   const status=node('td'),badge=node('span','badge'+(g.paid.size&&g.paymentSource==='chain'?' is-good':g.failures||g.status===g.turnFailure?.label?' is-bad':''),g.status);status.append(badge);
   if(g.failures)status.append(node('small','bad',g.failures+' failed calls'));
   if(g.turnFailure&&g.status!==g.turnFailure.label)status.append(node('small','bad',g.turnFailure.label));
   const controls=node('td'),button=node('button','secondary activity-toggle',expandedActivityGroups.has(g.id)?'Close':'Open');button.type='button';button.setAttribute('aria-expanded',String(expandedActivityGroups.has(g.id)));button.setAttribute('aria-label',(expandedActivityGroups.has(g.id)?'Close: ':'Open: ')+heading+(g.channel?' '+g.channel.slice(0,14):''));
   const detailRow=node('tr','activity-expanded-row'),cell=node('td');cell.colSpan=8;detailRow.id='activity-details-'+index;button.setAttribute('aria-controls',detailRow.id);
   detailRow.hidden=!expandedActivityGroups.has(g.id);if(!detailRow.hidden)cell.append(activityDetail(g));detailRow.append(cell);
   button.addEventListener('click',()=>{
    const open=detailRow.hidden;detailRow.hidden=!open;button.textContent=open?'Close':'Open';button.setAttribute('aria-expanded',String(open));button.setAttribute('aria-label',(open?'Close: ':'Open: ')+heading+(g.channel?' '+g.channel.slice(0,14):''));
    if(open){expandedActivityGroups.add(g.id);if(!cell.firstChild)cell.append(activityDetail(g));}else expandedActivityGroups.delete(g.id);
   });
   controls.append(button);row.append(title,node('td',null,g.latest?statsDate(new Date(g.latest).toISOString()):'—'),work,paid,fee,net,status,controls);rows.push(row,detailRow);
  }
  if(!shown.length){const row=node('tr'),cell=node('td',null,'No matching testnet activities recorded yet.');cell.colSpan=8;row.append(cell);rows.push(row);}
  $('job-rows').replaceChildren(...rows);
  $('activity-legacy').hidden=legacy.length===0;
  text('activity-legacy-title',`${fmt(legacy.length)} older messages without an exact session ID`);
  const old=legacy.slice(0,80).map(e=>{const row=node('tr');for(const value of [statsDate(e.time),e.kind==='turn'?'Turn '+e.turn:activityLabels[e.kind]||e.kind,e.turn==null?'—':String(e.turn),e.gn==null?'—':statsNumber(e.gn),e.paid_raw!=null?feeAmount(e.paid_raw):'—','—',e.tx?e.tx.slice(0,12)+'…':'No session ID'])row.append(node('td',null,value));return row;});
  $('job-legacy-rows').replaceChildren(...old);
 }
 text('job-count',`${shown.length} of ${matching.length} matching activity entries · ${legacy.length} older messages shown separately. Net payout subtracts network fees. Timeout refunds go to the buyer. The miner pays its own fees. Fee snapshot: ${model.checkedAt?statsDate(model.checkedAt):'unknown'}${model.feeComplete?'.':' · reconciliation incomplete.'}`);
 $('activity-more').hidden=shown.length>=matching.length;text('activity-more',`Show ${Math.min(100,matching.length-shown.length)} more entries`);
 text('activity-evidence-status',`${model.localOK?'Stored turn and checkpoint receipts loaded':'Loading session receipts'} · ${model.feesOK?'Chain fees loaded':'Fee reconciliation pending'}${model.checkedAt?' · fees checked '+statsDate(model.checkedAt):''}.`);
 text('request-preview-status',requestPreviewError||
  (requestPreviews?.pending_restart?'Capture is configured for the next backend restart. Earlier content is unavailable.':
   requestPreviews?.paused?'Miner stopped. Content lives in backend memory and clears on restart.':
   requestPreviews?.available?`${requestPreviews.entries.length} captured backend requests · up to 24 hours in memory · checked ${statsDate(requestPreviews.checked_at)}. Content is linked only by a confirmed session ID.`:'Checking content capture …'));
}

let requestContentRevision=0;
function paintRequestContent(entry){
 text('request-content-prompt',entry.prompt||'No request text captured.');
 text('request-content-answer',entry.answer||'No response text captured.');
 const warnings=[
  entry.finish_reason==='length'?'The model reached its token limit. The answer may be incomplete.':'',
  entry.prompt_truncated?'This older request was clipped at 8,000 characters.':'',
  entry.answer_truncated?'This older response was clipped at 8,000 characters.':'',
  entry.prompt_body_limit?'The request exceeded the 2 MiB capture limit.':'',
  entry.answer_body_limit?'The model response exceeded the 2 MiB capture limit.':''
 ].filter(Boolean);
 text('request-content-notice',warnings.join(' '));
 $('request-content-notice').hidden=!warnings.length;
 text('request-content-note',[
  entry.finish_reason&&entry.finish_reason!=='length'?'Finish reason '+entry.finish_reason:'',
  entry.usage?`${entry.usage.prompt_tokens??'—'} input tokens · ${entry.usage.completion_tokens??'—'} output tokens`:''
 ].filter(Boolean).join(' · '));
}
async function showRequestContent(entry){
 const revision=++requestContentRevision,dialog=$('request-content-dialog');
 text('request-content-meta',`${statsDate(entry.time)} · ${entry.model||'Unknown model'} · HTTP ${entry.http_status??'—'} · ${entry.duration_seconds} s`+(entry.ok===false?' · request failed':''));
 text('request-content-binding',`Request ID: ${entry.id}`+(entry.task_hash?`\nChannel / Task: ${entry.task_hash}`:'')+(entry.turn===null?'':`\nTurn: ${entry.turn}`));
 if(!dialog.open)dialog.showModal();
 dialog.scrollTop=0;
 $('request-content-prompt').scrollTop=0;$('request-content-answer').scrollTop=0;
 if(Object.hasOwn(entry,'prompt')||Object.hasOwn(entry,'answer'))return paintRequestContent(entry);
 paintRequestContent({...entry,prompt:'Loading request …',answer:'Loading response …'});
 try{
  const response=await fetch('/api/request-previews?id='+encodeURIComponent(entry.id),{cache:'no-store',signal:AbortSignal.timeout(18000)});
  if(!response.ok)throw Error();
  const data=await response.json();
  if(data.network!=='testnet'||data.genesis!=='0x918abd58fb16306b30ef3886514cfaebffecb4de43e82b6f8ec4795c43cfd800')throw Error();
  if(revision!==requestContentRevision||!dialog.open)return;
  const matching=data.entries?.find(row=>row.id===entry.id);
  if(matching)return paintRequestContent(matching);
  paintRequestContent({});
  text('request-content-note',data.available?'This content has expired from memory.':'Content currently unavailable.');
 }catch{
  if(revision!==requestContentRevision||!dialog.open)return;
  paintRequestContent({});text('request-content-note','Content currently unavailable. Reopen to retry.');
 }
}
async function refreshRequestPreviews(){
 if(document.hidden)return;
 try{
  const response=await fetch('/api/request-previews',{cache:'no-store',signal:AbortSignal.timeout(18000)});
  if(!response.ok)throw Error();
  const data=await response.json();
  if(data.network!=='testnet'||data.genesis!=='0x918abd58fb16306b30ef3886514cfaebffecb4de43e82b6f8ec4795c43cfd800')throw Error();
  if(!data.available&&!data.pending_restart&&!data.paused)throw Error();
  requestPreviews=data;requestPreviewError='';
 }catch{requestPreviewError='Request content currently unavailable. Displayed entries are from the last snapshot.';}
 paintJobRows();
 requestPreviewTimer=setTimeout(refreshRequestPreviews,5000);
}
async function refreshLiveStatistics(){
 try{
  const response=await fetch('/api/live',{cache:'no-store'});if(!response.ok)throw Error();
  const data=await response.json();
  if(data.network!=='testnet'||data.genesis!=='0x918abd58fb16306b30ef3886514cfaebffecb4de43e82b6f8ec4795c43cfd800')throw Error();
  statsLive=data;paintLiveStatistics();
 }catch{if(statsLive)paintLiveStatistics({...statsLive,available:false});}
 setTimeout(refreshLiveStatistics,2500);
}
for(const id of ['history-range','history-metric','job-filter'])$(id).addEventListener('change',()=>{if(id==='job-filter')activityGroupLimit=100;paintStatistics();});
$('activity-more').addEventListener('click',()=>{activityGroupLimit+=100;paintJobRows();});
let requestPreviewTimer=null;
$('request-content-close').addEventListener('click',()=>$('request-content-dialog').close());
$('request-content-dialog').addEventListener('close',()=>paintRequestContent({}));
document.addEventListener('visibilitychange',()=>{clearTimeout(requestPreviewTimer);if(!document.hidden)refreshRequestPreviews();});
refreshRequestPreviews();
refreshLiveStatistics();
