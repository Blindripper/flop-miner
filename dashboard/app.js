const $=id=>document.getElementById(id);
let state=null;
const fmt=n=>new Intl.NumberFormat('en-GB').format(n);
const time=t=>t?new Date(t).toLocaleTimeString('en-GB',{hour:'2-digit',minute:'2-digit',second:'2-digit'}):'—';
function text(id,value){$(id).textContent=value;}
function node(tag,cls,value){const n=document.createElement(tag);if(cls)n.className=cls;if(value!==undefined)n.textContent=value;return n;}
function paint(){
 if(!state)return;
 paintTestnet();
 if(typeof paintStatistics==='function')paintStatistics();
 if(typeof paintModelMarket==='function')paintModelMarket();
 const controller=state.controller;
 const controllerFresh=controller?.network==='testnet'&&controller.genesis==='0x918abd58fb16306b30ef3886514cfaebffecb4de43e82b6f8ec4795c43cfd800'&&controller.updated_at&&Date.now()-Date.parse(controller.updated_at)<60000;
 const fullyStopped=controllerFresh&&controller.runtime_state==='stopped'&&controller.full_stop_verified;
 const fresh=state.updated&&Date.now()-Date.parse(state.updated)<60000&&!state.poll_error;
 const networkHealthy=fresh&&state.testnet?.rpc_state==='healthy'&&state.testnet?.last_advance&&Date.now()-Date.parse(state.testnet.last_advance)<90000;
 text('connection',!fresh?'● Checking connection':networkHealthy?(fullyStopped?'● GUI live · miner stopped':'● Live · Testnet'):'● GUI live · RPC degraded');
 $('connection').classList.toggle('bad',!networkHealthy);
 text('updated','Updated '+time(state.updated));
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
 text('host-status',fullyStopped?'Miner fully stopped. Docker and WSL are shut down; start control remains available.':!hostFresh?(controllerFresh?controller.phase:'Hardware status unavailable'):miner.error||(minerSignerBlocked(miner)?'Signer fenced – transaction reconciliation required.':!configured?'Miner not configured':miner.session_ready?'Ready for testnet sessions':miner.worker_running?(miner.registered===null?'Worker online · current chain confirmation pending':miner.registered?'Worker online · checking calibration and readiness':'Worker online · registration pending'):miner.backend_running?(miner.registered===null?'Backend ready · private chain check pending':miner.registered?'Registered and funded · checking automatic worker startup':'Backend ready · worker awaiting registration'):'Miner configured · services stopped'));
 text('miner-badge',fullyStopped?'Stopped':!hostFresh?'Unknown':minerSignerBlocked(miner)?'Signer fenced':miner.session_ready?'Ready':miner.registered?'Registered':configured?'Configured':'Preparation');
 const containers=hostFresh?host.containers||[]:[];
 $('containers').replaceChildren(...(containers.length?containers.map(c=>{const row=node('div','container-row');row.append(node('span',null,c.Names),node('span',null,c.Status));return row;}):[node('p','muted',fullyStopped?'Miner services stopped.':!hostFresh?'Live container status unavailable.':miner.installed?'No running miner containers reported.':'No testnet miner installed yet.') ]));
 text('wallet-status',miner.address?'Testnet wallet configured':'Dedicated test wallet pending');
 text('wallet-address',miner.address||'');
 const chain=miner.chain;
 text('wallet-balance',chain?`Available: ${flop(chain.balance?.data?.free)} Test-FLOP · finalized block #${fmt(chain.block)}`:'Balance not yet confirmed at finality.');
 text('operation-status',actionMessage||(controllerFresh&&controller.running?controller.phase:hostFresh&&op.running?op.phase:hostFresh&&minerSignerBlocked(miner)?'Signer fenced – transaction reconciliation required.':hostFresh&&miner.session_ready?'Miner running · registration, calibration and session readiness confirmed.':hostFresh&&miner.worker_running&&miner.registered===null?'Worker running · current chain confirmation temporarily pending.':hostFresh&&miner.backend_running&&!miner.worker_running&&miner.registered===null?'Backend ready · private chain check pending; automatic worker startup will be checked again.':hostFresh&&miner.backend_running&&!miner.worker_running&&miner.registered?'Registered and funded · checking automatic worker startup.':controllerFresh?controller.phase:op.phase)||'Ready');
 const admission=miner.admission;
 const retry=miner.sponsor?.retry_at>Date.now()/1000?` Next sponsorship request no earlier than ${new Date(miner.sponsor.retry_at*1000).toLocaleString('en-GB')}.`:'';
 text('admission-status',(admission?.detail?`${admission.detail} · checked ${time(admission.checked_at)} · interval 30 s.`: 'Checking automatic admission.')+retry);
 $('operation-status').classList.toggle('busy',!!op.running||actionBusy);
 text('calibration-status',fullyStopped?'Miner fully stopped. Calibration will be checked on the next start.':!hostFresh?'Current calibration and signer status unavailable.':minerSignerBlocked(miner)?'Signer fenced – transaction reconciliation required. Calibration will be checked again after reconciliation.':miner.registered===null?'Current chain confirmation pending; retained calibration is not a fresh readiness check.':miner.calibrated?'Accepted calibration confirmed.':miner.registered?'Network calibration not yet confirmed. Keep the worker running for the 64 jobs.':miner.preflight?.passed?'GPU and TOPLOC checks passed. Network calibration follows sponsorship.':'GPU and TOPLOC checks not yet confirmed.');
 text('endpoint-status',miner.endpoint?`Session endpoint: ${miner.endpoint} · ${miner.identity_verified?'Worker identity verified':'Checking worker identity'}`:'');
 const busy=actionBusy||controllerFresh&&controller.running||!state.host_cached&&op.running;
 $('miner-start').disabled=busy||(controllerFresh?controller.runtime_state==='running':!hostFresh||!miner.controls?.start);
 $('miner-stop').disabled=busy||fullyStopped||(!controllerFresh&&(!hostFresh||!miner.controls?.stop));
 const sponsorFresh=state.onboarding?.sponsor?.as_of&&Date.now()-Date.parse(state.onboarding.sponsor.as_of)<180000;
 $('miner-sponsor').disabled=!configured||busy||!miner.controls?.sponsor||!sponsorFresh||state.onboarding?.sponsor?.state!=='open'||Date.now()/1000<(miner.sponsor?.retry_at||0);
 const channels=host?.history||[];
 text('history-status',channels.length?`${channels.length} saved own channels · last complete scan ${time(chain?.channels_checked_at||chain?.checked_at)}. Settlement and channel status are separate evidence.`:'No own finalized testnet channels recorded yet.');
 $('channel-history').replaceChildren(...channels.map(c=>node('div','channel-row',`${c.id} · ${JSON.stringify(c.status||c.state||'Unknown')} · Payment: ${flop(c.minerPaid??c.totalMinerPaid)} FLOP`)));
}
function flop(value){try{if(value===undefined||value===null)return '—';const n=BigInt(value),scale=10n**18n;return fmt(Number(n/scale))+'.'+String(n%scale).padStart(18,'0').slice(0,6);}catch{return '—';}}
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
$('refresh').addEventListener('click',refresh);
$('miner-start').addEventListener('click',()=>minerAction('start'));
$('miner-stop').addEventListener('click',()=>minerAction('stop'));
$('miner-sponsor').addEventListener('click',()=>minerAction('sponsor'));
refresh();setInterval(refresh,15000);setInterval(paint,5000);
