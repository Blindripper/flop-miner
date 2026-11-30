/* Testnet-only operational evidence. No request bodies or private keys. */
let statsLive=null;
const statsNumber=value=>{try{return new Intl.NumberFormat('en-GB').format(BigInt(value));}catch{return '—';}};
const statsDuration=value=>{const n=Math.max(0,Math.floor(value||0));return `${Math.floor(n/3600)} h ${Math.floor(n%3600/60)} min`;};
const statsDate=value=>value?new Date(value).toLocaleString('en-GB'):'—';
function paintLiveStatistics(data=statsLive){
 if(!data)return;
 const fresh=data.checked_at&&Date.now()-Date.parse(data.checked_at)<10000;
 const active=fresh&&data.available&&data.activity;
 const miner=state?.host?.miner;
 let title='Activity monitoring unavailable',detail='The last observation does not count as current work.';
 if(active){
  const a=data.activity;
  title=a.running?`${a.running} backend request${a.running===1?'':'s'} running`:
   miner?.registered?(data.worker_running?'Worker waiting for work':'Worker is stopped'):'Waiting for testnet admission';
  detail=a.running?`${a.inference_running} inference · ${a.calibration_running} calibration · longest request ${Math.round(a.oldest_running_seconds)} s`:
   `${statsNumber(a.completed)} successful and ${statsNumber(a.failed)} failed backend requests since backend startup.`;
  if(a.last_finished)detail+=` Last request: ${statsDate(a.last_finished.time)} (${a.last_finished.ok?'successful':'failed'}).`;
 }
 if(data.paused){title='Miner fully stopped';detail='Docker and WSL are shut down. Saved statistics are retained.';}
 text('live-state',title);text('live-detail',detail);
 $('live-dot').classList.toggle('working',!!(active&&data.activity.running));
 $('live-dot').classList.toggle('ready',!!(active&&!data.activity.running));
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
  element('text',{x:43,y:y(v)+4,'text-anchor':'end',class:'axis'},new Intl.NumberFormat('en-GB',{maximumFractionDigits:4}).format(v)+(metric==='gpu'?' %':''));
  const t=start+(end-start)*i/4;
  element('text',{x:x(t),y:210,'text-anchor':'middle',class:'axis'},new Date(t*1000).toLocaleTimeString('en-GB',{hour:'2-digit',minute:'2-digit'}));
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
 text('stats-since','Seit '+statsDate(s.started_at));
 text('stat-turns',statsNumber(t.turns));text('stat-gn',statsNumber(t.gn)+' GN laut Worker');
 text('stat-settled',statsNumber(t.settlements));text('stat-paid',(t.paid_flop??'—')+' Test-FLOP');
 text('stat-uptime',statsDuration(t.observed_worker_seconds));
 text('stat-restarts',`${s.services?.worker?.running?'Worker running':'Worker stopped'} · ${s.services?.worker?.restarts??'—'} Docker restarts for this container`);
 text('stat-gpu',t.gpu_avg===null?'—':`${fmt(t.gpu_avg)} / ${fmt(t.gpu_peak)} %`);
 text('stat-energy',fmt(t.gpu_energy_kwh)+' kWh');text('stat-errors',statsNumber(t.errors));
 text('stats-coverage',`${statsDuration(t.observed_seconds)} observed · GPU samples every ${s.sampling_seconds} s · GPU history ${s.retention_days} days · ${statsNumber(s.events_total)} stored activities.`);
 text('stats-warning',s.warning||'');
 statsChart(s);
 const filter=$('job-filter').value,events=(s.events||[]).filter(e=>filter==='all'||e.kind===filter),labels={turn:'Turn '+0,settled:'Abrechnung',error:'Session-Errors',opened:'Session opened',ack:'Confirmation',checkpoint:'Checkpoint'};
 $('job-rows').replaceChildren(...events.slice(0,100).map(e=>{
  const row=node('tr');
  const label=e.kind==='turn'?'Turn '+e.turn:labels[e.kind]||e.kind;
  for(const value of [statsDate(e.time),label,e.gn===undefined?'—':statsNumber(e.gn),e.paid_flop??'—',e.tx?e.tx.slice(0,12)+'…':e.kind==='turn'?(e.toploc?'TOPLOC present':'Without TOPLOC'):e.session_prefix||'Worker log'])row.append(node('td',null,value));
  if(e.tx)row.lastChild.title=e.tx;
  return row;
 }));
 if(!events.length){const row=node('tr'),cell=node('td',null,'No matching testnet activities recorded yet.');cell.colSpan=5;row.append(cell);$('job-rows').append(row);}
 text('job-count',`${Math.min(events.length,100)} entries displayed. The view retains the last 500 activities; totals use all stored receipts.`);
 if(!statsLive)paintLiveStatistics(s.live);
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
for(const id of ['history-range','history-metric','job-filter'])$(id).addEventListener('change',paintStatistics);
refreshLiveStatistics();
