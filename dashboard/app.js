const $=id=>document.getElementById(id);
let state=null;
const fmt=n=>new Intl.NumberFormat('en-US').format(n);
const time=t=>t?new Date(t).toLocaleTimeString('en-US',{hour:'2-digit',minute:'2-digit',second:'2-digit'}):'—';
function text(id,value){$(id).textContent=value;}
function node(tag,cls,value){const n=document.createElement(tag);if(cls)n.className=cls;if(value!==undefined)n.textContent=value;return n;}
function paint(){
 if(!state)return;
 paintTestnet();
 if(typeof paintStatistics==='function')paintStatistics();
 if(typeof paintOrderProgress==='function')paintOrderProgress();
 if(typeof paintModelMarket==='function')paintModelMarket();
 const controller=state.controller;
 const controllerFresh=controller?.network==='testnet'&&controller.genesis==='0x918abd58fb16306b30ef3886514cfaebffecb4de43e82b6f8ec4795c43cfd800'&&controller.updated_at&&Date.now()-Date.parse(controller.updated_at)<60000;
 const fullyStopped=controllerFresh&&controller.runtime_state==='stopped'&&controller.full_stop_verified;
 const fresh=state.updated&&Date.now()-Date.parse(state.updated)<60000&&!state.poll_error;
 const networkHealthy=fresh&&state.testnet?.rpc_state==='healthy'&&state.testnet?.last_advance&&Date.now()-Date.parse(state.testnet.last_advance)<90000;
 text('connection',!fresh?'● Checking connection':networkHealthy?(fullyStopped?'● GUI live · miner stopped':'● Live · Testnet'):'● GUI live · RPC degraded');
 $('connection').classList.toggle('bad',!networkHealthy);
 text('updated','Snapshot '+time(state.updated));
 const host=state.host,gpu=host?.gpus?.[0];
 const hostFresh=!state.host_cached&&!state.poll_error&&host?.checked_at&&Date.now()-Date.parse(host.checked_at)<60000;
 const gpuFresh=gpu&&hostFresh&&!host.gpu_monitoring_paused&&!fullyStopped;
 text('gpu-name',gpu?.name||'GPU host disconnected');
 text('gpu-badge',fullyStopped||hostFresh&&host.gpu_monitoring_paused?'Paused':gpuFresh?'Live':'Measurement unavailable');
 text('gpu-util',gpuFresh?gpu.utilization+' %':'—');
 text('gpu-temp',gpuFresh?gpu.temperature+' °C':'—');
 text('gpu-power',gpuFresh?gpu.power+' W':'—');
 text('gpu-memory',gpuFresh?`${(Number(gpu.memory_used)/1024).toFixed(1)} / ${(Number(gpu.memory_total)/1024).toFixed(1)} GB`:'—');
 $('memory-bar').style.width=gpuFresh?Math.min(100,Number(gpu.memory_used)/Number(gpu.memory_total)*100)+'%':'0%';
 text('docker',fullyStopped?'● Docker and WSL stopped':hostFresh?(host.docker?'● Docker '+host.docker_version:'Docker stopped'):'Hardware agent unavailable');
 text('disk',hostFresh?fmt(host.disk_free_gb)+' GB free':'');
 const miner=host?.miner||{},op=miner.operation||{};
 const configured=controllerFresh||hostFresh&&miner.installed;
 text('host-status',fullyStopped?'Miner fully stopped. Docker and WSL are shut down; start control remains available.':!hostFresh?(controllerFresh?controller.phase:'Host status unavailable'):miner.error||(minerSignerBlocked(miner)?'Signer fenced. Transaction reconciliation required.':!configured?'Miner not configured':miner.session_ready?'Ready for testnet sessions':miner.worker_running?(miner.registered===null?'Worker online · current chain confirmation pending':miner.registered?'Worker online · checking calibration and readiness':'Worker online · registration pending'):miner.backend_running?(miner.registered===null?'Backend ready · private chain check pending':miner.registered?'Registered and funded · checking automatic worker startup':'Backend ready · worker awaiting registration'):'Miner configured · services stopped'));
 text('miner-badge',fullyStopped?'Stopped':!hostFresh?'Unknown':minerSignerBlocked(miner)?'Signer fenced':miner.session_ready?'Ready':miner.registered?'Registered':configured?'Configured':'Preparing');
 if(hostFresh&&!fullyStopped&&!minerSignerBlocked(miner)&&minerFeeBlocked(miner)){
  text('host-status',feePolicyText(miner));text('miner-badge','Admission paused');
 }
 const containers=hostFresh?host.containers||[]:[];
 $('containers').replaceChildren(...(containers.length?containers.map(c=>{const row=node('div','container-row');row.append(node('span',null,c.Names),node('span',null,c.Status));return row;}):[node('p','muted',fullyStopped?'Miner services stopped.':!hostFresh?'Live container status unavailable.':miner.installed?'No running miner containers reported.':'No testnet miner installed yet.') ]));
 text('wallet-status',miner.address?'Testnet wallet configured':'Dedicated test wallet pending');
 text('wallet-address',miner.address||'');
 const chain=miner.chain;
 text('wallet-balance',chain?`Available: ${flop(chain.balance?.data?.free)} Test-FLOP · finalized block #${fmt(chain.block)}`:'Balance not yet confirmed at finality.');
 text('operation-status',actionMessage||(controllerFresh&&controller.running?controller.phase:hostFresh&&op.running?op.phase:hostFresh&&minerSignerBlocked(miner)?'Signer fenced. Transaction reconciliation required.':hostFresh&&miner.session_ready?'Miner running · registration, calibration and session readiness confirmed.':hostFresh&&miner.worker_running&&miner.registered===null?'Worker running · current chain confirmation temporarily pending.':hostFresh&&miner.backend_running&&!miner.worker_running&&miner.registered===null?'Backend ready · private chain check pending; automatic worker startup will be checked again.':hostFresh&&miner.backend_running&&!miner.worker_running&&miner.registered?'Registered and funded · checking automatic worker startup.':controllerFresh?controller.phase:op.phase)||'Ready');
 if(hostFresh&&!fullyStopped&&!minerSignerBlocked(miner)&&minerFeeBlocked(miner))text('operation-status',feePolicyText(miner));
 $('operation-status').hidden=!actionBusy&&$('operation-status').textContent===$('host-status').textContent;
 const admission=miner.admission;
 const retry=miner.sponsor?.retry_at>Date.now()/1000?` Next sponsorship request no earlier than ${new Date(miner.sponsor.retry_at*1000).toLocaleString('en-US')}.`:'';
 text('admission-status',(admission?.detail?`${admission.detail} · checked ${time(admission.checked_at)} · 30 s interval.`: 'Checking automatic admission.')+retry);
 $('operation-status').classList.toggle('busy',!!op.running||actionBusy);
 text('calibration-status',fullyStopped?'Miner fully stopped. Calibration will be checked on the next start.':!hostFresh?'Current calibration and signer status unavailable.':minerSignerBlocked(miner)?'Signer fenced – transaction reconciliation required. Calibration will be checked again after reconciliation.':miner.calibrated?'Accepted calibration confirmed.':miner.registered?'Network calibration not yet confirmed. Keep the worker running for the 64 jobs.':miner.preflight?.passed?'GPU and TOPLOC checks passed. Network calibration follows sponsorship.':'GPU and TOPLOC checks not yet confirmed.');
 text('endpoint-status',miner.endpoint?`Session endpoint: ${miner.endpoint} · ${miner.identity_verified?'Worker identity verified':'Checking worker identity'}`:'');
 const busy=actionBusy||controllerFresh&&controller.running||!state.host_cached&&op.running;
 $('miner-start').disabled=busy||(controllerFresh?controller.runtime_state==='running':!hostFresh||!miner.controls?.start);
 $('miner-stop').disabled=busy||fullyStopped||(!controllerFresh&&(!hostFresh||!miner.controls?.stop));
 const sponsorFresh=state.onboarding?.sponsor?.as_of&&Date.now()-Date.parse(state.onboarding.sponsor.as_of)<180000;
 $('miner-sponsor').disabled=!configured||busy||!miner.controls?.sponsor||!sponsorFresh||state.onboarding?.sponsor?.state!=='open'||Date.now()/1000<(miner.sponsor?.retry_at||0);
 const channels=host?.history||[];
 text('history-status',channels.length?`${channels.length} saved own channels · last complete scan ${time(chain?.channels_checked_at||chain?.checked_at)}. Settlement and channel status are separate evidence.`:'No own finalized testnet channels recorded yet.');
 $('channel-history').replaceChildren(...channels.map(c=>{
  const row=node('div','channel-row'),identity=node('code',null,c.id?c.id.slice(0,14)+'…'+c.id.slice(-6):'Channel unknown');
  identity.title=c.id||'';
  const raw=c.status||c.state,status=typeof raw==='object'&&raw?Object.keys(raw)[0]:raw;
  const labels={open:'Open',closed:'Closed',settled:'Settled',expired:'Expired'};
  row.append(identity,node('span','badge',labels[String(status).toLowerCase()]||status||'Unknown'),node('span','channel-payment','Payout: '+(typeof feeAmount==='function'?feeAmount(c.minerPaid??c.totalMinerPaid):flop(c.minerPaid??c.totalMinerPaid))+' FLOP'));
  return row;
 }));
 paintDashboardOverview();
}
function flop(value){try{if(value===undefined||value===null)return '—';const n=BigInt(value),scale=10n**18n;return fmt(n/scale)+'.'+String(n%scale).padStart(18,'0').slice(0,6);}catch{return '—';}}
let actionBusy=false,actionMessage='';
async function minerAction(action){
 if(actionBusy)return;
 if(action==='stop'&&!confirm('Stop miner? Open channels block stopping. Unanswered calibration jobs may be penalized and automatically sponsored stake may be reclaimed after the grace period.'))return;
 actionBusy=true;actionMessage='Submitting action …';paint();
 try{
  const response=await fetch('/api/action',{method:'POST',headers:{'Content-Type':'application/json','X-CSRF-Token':state.csrf},body:JSON.stringify({action})});
  const result=await response.json();
  if(!response.ok||!result.ok)throw Error(result.error||'Action not confirmed');
  actionMessage=result.operation?.phase||'Action accepted';
  setTimeout(()=>{actionMessage='';refresh();},2500);
 }catch(error){actionMessage=error.message;}
 finally{actionBusy=false;paint();await refresh();}
}
async function refresh(){
 try{
  const response=await fetch('/api/status',{cache:'no-store'});
  if(!response.ok)throw Error('Access failed ('+response.status+')');
  const next=await response.json();
  if(next.network!=='testnet')throw Error('Testnet configuration unconfirmed');
  state=next;paint();
 }catch(e){text('connection','● '+e.message);$('connection').classList.add('bad');}
}
// Presentation helpers retain exact balances in tooltips and use two decimals in cards.
function dashboardDecimalRaw(value){
 const match=/^(\d+)(?:\.(\d{1,18}))?$/.exec(String(value??''));
 return match?BigInt(match[1])*10n**18n+BigInt((match[2]||'').padEnd(18,'0')):null;
}
function dashboardTone(id,tone){
 const el=$(id);if(!el)return;
 for(const name of ['good','bad','unknown'])el.classList.toggle('is-'+name,tone===name);
}
function paintDashboardOverview(){
 if(!$('overview-worker'))return;
 const v=feeReadinessView(state),m=v.miner,s=state?.host?.statistics;
 const hostFresh=!state?.host_cached&&!state?.poll_error&&state?.host?.checked_at&&Date.now()-Date.parse(state.host.checked_at)>=-15000&&Date.now()-Date.parse(state.host.checked_at)<60000;
 const stopped=v.title==='Miner stopped';
 text('overview-worker',stopped?'Stopped':!hostFresh?'Unconfirmed':m.worker_running?'Online':'Offline');
 text('overview-worker-detail',stopped?'Services stopped · controls available':!hostFresh?'Current host status unavailable':m.worker_running?'Worker online · see turn admission below':'Worker is currently stopped');
 dashboardTone('overview-worker-card',stopped?'bad':!hostFresh?'unknown':m.worker_running?'good':'bad');
 text('overview-balance',feeAmount(v.available));$('overview-balance').title=feeExact(v.available);
 text('overview-balance-detail',v.policyFresh?'Test-FLOP available for mining':'Last confirmed balance · checking for updates');
 const period=feeSpendView(state),paid=period.known&&period.complete?feeRaw(period.p.gross_raw):null;
 text('overview-paid',paid!==null?feeAmount(paid):'—');
 $('overview-paid').title=paid!==null?feeExact(paid)+' gross':'Reconciling payout receipts';
 text('overview-paid-detail',paid!==null?'Since '+period.p.period_label+(period.fresh?' · finalized':' · last confirmed snapshot'):'Checking statistics');
 paintDashboardVouchers();
 paintDashboardEarnings();
 paintFeeSpend();
 dashboardTone('miner-controls',!hostFresh?'unknown':stopped||v.tone==='bad'?'bad':v.tone);
 for(const [id,value] of [['gpu-badge',!stopped&&hostFresh&&state.host.gpus?.length?'good':'unknown'],['miner-badge',v.tone]])dashboardTone(id,value);
}
function paintDashboardVouchers(){
 if(!$('overview-vouchers'))return;
 const v=state?.vouchers,confirmed=!!v?.checked_at&&v.complete;
 const fresh=confirmed&&!v.stale&&!state?.poll_error&&Date.now()-Date.parse(v.checked_at)<120000;
 text('overview-vouchers',confirmed?feeAmount(v.total_earned_raw):'—');
 $('overview-vouchers').title=confirmed?feeExact(v.total_earned_raw).replace('Test-FLOP','voucher units'):'Reconciliation in progress';
 text('overview-voucher-detail',confirmed?(fresh?'Newly issued · all three voucher instruments':'Last confirmed snapshot · reconciliation pending'):'Checking finalized voucher issuance');
}
function paintDashboardEarnings(){
 if(!$('earnings-status'))return;
 const earnings=state?.vouchers?.earnings_24h;
 const asOf=earnings?.as_of_ms,flop=feeRaw(earnings?.flop_raw),voucher=feeRaw(earnings?.voucher_raw);
 const confirmed=earnings?.complete===true&&Number.isSafeInteger(asOf)&&asOf>0&&flop!==null&&voucher!==null;
 const age=Date.now()-asOf;
 const fresh=confirmed&&!earnings.stale&&!state?.poll_error&&age>=-15000&&age<=120000;
 for(const [id,value,unit] of [['earnings-flop',flop,'Test-FLOP'],['earnings-voucher',voucher,'voucher units']]){
  let shown='—';
  if(confirmed){
   const [whole,fraction='']=feePrecise(value).split('.');
   const decimals=fraction.slice(0,6).replace(/0+$/,'');
   shown=value>0n&&value<10n**12n?'< 0.000001':whole+(decimals?'.'+decimals:'');
  }
  text(id,shown);
  $(id).title=confirmed?feePrecise(value)+' '+unit:'';
 }
 const stamp=confirmed?new Date(asOf).toLocaleString('en-US',{timeZone:'Europe/Berlin',dateStyle:'short',timeStyle:'medium'}):'';
 text('earnings-status',confirmed?(fresh?'Finalized through ':'Last confirmed snapshot · ')+stamp:'Reconciling chain history.');
}
function feeSpendView(snapshot,now=Date.now()){
 const ledger=snapshot?.miner_fees||{},period=ledger.reporting_period,address=snapshot?.host?.miner?.address;
 if(!period||period.address!==address||period.genesis!==ledger.genesis||!Number.isSafeInteger(period.head)||period.head<0||period.head>ledger.head||!Number.isFinite(Date.parse(period.start_at)))return {p:{},known:false,complete:false,fresh:false};
 const p={...ledger,total_raw:period.total_raw,transactions:period.transactions,failed_transactions:period.failed_transactions,
  recent:period.recent,gross_raw:period.gross_raw,first_at:null,period_label:new Date(period.start_at).toLocaleString('en-US',{timeZone:'Europe/Berlin'})+' (Berlin)'};
 const raw=feeRaw(p.total_raw),age=now-Date.parse(p.checked_at);
 const known=p.schema===1&&p.network==='testnet'&&p.genesis==='0x918abd58fb16306b30ef3886514cfaebffecb4de43e82b6f8ec4795c43cfd800'&&!!address&&p.address===address&&p.decimals===18&&p.scope==='finalized_miner_signed_current_nonce_sequence'&&p.source==='transactionPayment.TransactionFeePaid'&&raw!==null&&Number.isFinite(age)&&Number.isSafeInteger(p.head)&&p.head>0&&Number.isSafeInteger(p.transactions)&&p.transactions>=0&&Number.isSafeInteger(p.failed_transactions)&&p.failed_transactions>=0&&p.failed_transactions<=p.transactions&&Number.isSafeInteger(p.remaining_transactions)&&p.remaining_transactions>=0&&(p.transactions>0||p.complete===true);
 const complete=known&&p.complete===true&&p.remaining_transactions===0;
 const fresh=known&&p.stale!==true&&!snapshot?.poll_error&&age>=-15000&&age<120000;
 return {p,known,raw,complete,fresh};
}
function paintFeeSpend(){
 if(!$('overview-fees'))return;
 const v=feeSpendView(state),p=v.p;
 text('overview-fees',v.known?(v.complete?'':'≥ ')+feeAmount(v.raw):'—');
 $('overview-fees').title=v.known?feeExact(v.raw)+' · actually charged':'Fee total not yet confirmed';
 text('overview-fees-detail',!v.known?'Collecting actual miner fees.':`Since ${p.period_label} · ${fmt(p.transactions)} transactions${!v.complete?' · reconciling':!v.fresh?' · last verified snapshot':''}`);
 text('fee-spend-status',!v.known?'Reconciliation in progress':!v.fresh?'Last confirmed snapshot':v.complete?'Confirmed at finality':'Backfilling history');
 dashboardTone('fee-spend-status',v.complete&&v.fresh?'good':'unknown');
 text('fee-spend-scope',!v.known?'Checking finalized miner transactions.':`Since ${p.period_label}, ${fmt(p.transactions)} miner transactions were recorded, including ${fmt(p.failed_transactions)} failed calls.`);
 text('fee-spend-checked',v.known?`Verified through finalized block #${fmt(p.head)} · checked ${new Date(p.checked_at).toLocaleString('en-US')} · rounded amounts, exact values in tooltips.`:'');
 const labels={'computeChannel.forceAck':'Acknowledge session','computeChannel.registerSessionEvidence':'Register session evidence','computeChannel.submitToplocEvidence':'Submit TOPLOC evidence','computeChannel.settle':'Settle session','computeChannel.activate':'Activate session'};
 const rows=(v.known&&Array.isArray(p.recent)?p.recent:[]).slice(0,8).map(r=>{
  const row=node('tr'),payment=node('td',null,feeAmount(r.fee_raw));payment.title=feeExact(r.fee_raw);
  const call=node('td',null,labels[r.call]||r.call);call.title=`Block #${r.block} · ${r.tx}`;
  row.append(node('td',null,new Date(r.time).toLocaleString('en-US')),call,payment,node('td',r.success?'good':'bad',r.success?'Succeeded':'Failed'));return row;
 });
 if(!rows.length){const row=node('tr'),cell=node('td',null,v.known?'No fee-bearing miner transactions recorded yet.':'Reconciling fee receipts.');cell.colSpan=4;row.append(cell);rows.push(row);}
 $('fee-spend-rows').replaceChildren(...rows);
}
$('refresh').addEventListener('click',refresh);
$('overview-fees-card').addEventListener('click',()=>{$('fee-spend-details').open=true;});
$('copy-wallet').addEventListener('click',async()=>{
 const address=state?.host?.miner?.address;if(!address){text('copy-wallet-status','No address available yet.');return;}
 try{await navigator.clipboard.writeText(address);text('copy-wallet-status','Address copied');}
 catch{text('copy-wallet-status','Select and copy the address manually.');}
});
const dashboardNav=[...document.querySelectorAll('aside .nav')];
function updateDashboardNav(id){for(const link of dashboardNav){const active=link.getAttribute('href')==='#'+id;link.classList.toggle('active',active);if(active)link.setAttribute('aria-current','location');else link.removeAttribute('aria-current');}}
for(const link of dashboardNav)link.addEventListener('click',()=>updateDashboardNav(link.getAttribute('href').slice(1)));
if('IntersectionObserver' in window){
 const observer=new IntersectionObserver(entries=>{for(const entry of entries)if(entry.isIntersecting)updateDashboardNav(entry.target.id);},{rootMargin:'-10% 0px -65% 0px',threshold:0});
 for(const link of dashboardNav){const el=$(link.getAttribute('href').slice(1));if(el)observer.observe(el);}
}
$('miner-start').addEventListener('click',()=>minerAction('start'));
$('miner-stop').addEventListener('click',()=>minerAction('stop'));
$('miner-sponsor').addEventListener('click',()=>minerAction('sponsor'));
refresh();setInterval(refresh,15000);setInterval(paint,5000);
