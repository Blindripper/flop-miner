function paintTestnet(){
 const t=state?.testnet;
 const fresh=t?.checked_at&&Date.now()-Date.parse(t.checked_at)<60000&&!state.poll_error;
 const verified=fresh&&t.genesis_ok;
 text('testnet-identity',!t?'Checking':!fresh?'Daten veraltet':verified?'Confirmed':'Unconfirmed');
 $('testnet-identity').classList.toggle('good',!!verified);
 text('testnet-chain',t?.rpc_label||t?.chain||'Private Testnet RPC');
 text('testnet-block',fresh&&t?.rpc_ok?'# '+fmt(t.block):'—');
 const advancing=t?.last_advance&&Date.now()-Date.parse(t.last_advance)<90000;
 const reference=t?.explorer_reference,referenceFresh=reference&&Date.now()/1000-reference.observed_at<90;
 const lag=fresh&&referenceFresh?t.finalized_lag:null;
 const behind=lag>30,syncing=t?.health?.isSyncing===true;
 const progressSince=t?.last_advance||t?.first_observed_at;
 const stalled=fresh&&t?.rpc_ok&&progressSince&&Date.now()-Date.parse(progressSince)>=90000;
 const warning=!fresh||!t?.rpc_ok||behind||syncing||stalled||t?.rpc_state!=='healthy';
 text('testnet-finality',!fresh||!t?.rpc_ok?'No fresh verified finality':behind?`RPC is ${fmt(lag)} finalized blocks behind`:syncing?'RPC is still syncing':stalled?'RPC finality stalled since '+time(progressSince):advancing?'Finality advanced '+time(t.last_advance):'Monitoring progress');
 $('testnet-finality').classList.toggle('bad',warning);
 $('testnet-block').classList.toggle('bad',warning);
 text('testnet-reference',referenceFresh?`Explorer finalized: # ${fmt(reference.finalized_block)} · ${time(reference.observed_at*1000)}`:'Explorer comparison currently unavailable');
 const notice=$('testnet-network-warning');
 notice.hidden=!warning;
 text('testnet-network-detail',!fresh||!t?.rpc_ok?'The private RPC is not providing a reliable current observation. Registration and admission cannot be confirmed from this source.':behind?`The private RPC is ${fmt(lag)} finalized blocks behind the Explorer. Its displayed block is stale; admission may be blocked.`:syncing?'The private RPC is still syncing. A successful request does not establish a current chain state.':stalled?'The private RPC has reported no finality progress for over 90 seconds. Registration and admission need to be checked again.':'The current RPC state has not yet been independently confirmed.');
 text('testnet-runtime',fresh&&t?.runtime?`${t.runtime.specName} · ${t.runtime.specVersion}`:'Unconfirmed');
 const docs=t?.operator_status;
 const docsFresh=docs?.checked_at&&Date.now()-Date.parse(docs.checked_at)<360000;
 const unavailable=docsFresh&&docs.state==='pack_unpublished';
 const miner=state?.host?.miner||{},hostFresh=state?.host?.checked_at&&Date.now()-Date.parse(state.host.checked_at)<90000;
 const installed=hostFresh&&miner.installed,preflight=installed&&miner.preflight?.passed;
 const workerVersion=miner.worker_software?.configured_version;
 text('testnet-release',installed?'Testnet package installed'+(workerVersion?` · Worker ${workerVersion} ${miner.worker_running?'active':'configured for start'}`:''):t?.miner_release_verified?'Testnet package reviewed':'Release status unknown');
 text('testnet-blocker',!installed?'Install the reviewed testnet package on the host.':miner.session_ready?'The worker confirms testnet readiness. Sessions and payments are read separately from finalized receipts.':miner.registered?'Miner registered. Checking accepted calibration and session readiness.':'Installation and model are prepared. Admission depends on sponsorship and subsequent network calibration.');
 const gpu=state?.host?.gpus?.[0];
 const gpuReady=!!gpu&&Date.now()-Date.parse(state.host.checked_at)<60000&&Number(gpu.memory_total)>0;
 const documented=docsFresh&&docs.onboarding_documented;
 const steps=[['Verify testnet chain',verified&&t?.rpc_ok,'Public RPC and genesis hash; finalized blocks are read live.'],
 ['GPU bereitstellen',gpuReady,gpu?`${gpu.name} · ${(Number(gpu.memory_total)/1024).toFixed(1)} GB VRAM`:'Current GPU observation unavailable.'],
 ['Check official onboarding path',documented,documented?'Testnet profile, sponsorship, calibration and gateway admission are documented.':'Review the current testnet instructions.'],
 ['Matching package & model',preflight&&miner.model_verified,preflight?`${miner.model_name} · measured weights and local TOPLOC verification passed.`:'Selected model · preparing GPU and TOPLOC checks.'],
 ['Test wallet, sponsorship & registration',installed&&miner.registered,miner.address?'Dedicated wallet configured; finalized registration '+(miner.registered?'confirmed.':'steht aus.'):'Dedizierte sr25519-Wallet einrichten.'],
 ['Calibration & session readiness',installed&&miner.calibrated&&miner.session_ready,'Verify 64 calibration jobs, accepted capacity and a ready signed HTTPS endpoint. Check gateway listing separately.'],
 ['Sessions & Abrechnungen',false,'Record finalized testnet receipts only. The current launch is unscored.']];
 $('testnet-steps').replaceChildren(...steps.map(([title,done,detail],i)=>{const row=node('div','step'+(done?' done':'')),content=node('div');row.append(node('span','step-icon',done?'✓':String(i+1)));content.append(node('strong',null,title),node('small',null,detail));row.append(content);return row;}));
 const controller=state?.controller;
 const stopped=controller?.network==='testnet'&&controller.genesis===t?.genesis&&controller.updated_at&&Date.now()-Date.parse(controller.updated_at)<60000&&controller.runtime_state==='stopped'&&controller.full_stop_verified===true;
 const minerFresh=hostFresh&&!state.host_cached&&!state.poll_error;
 const confirmed=miner.registered===true&&miner.calibrated===true;
 text('testnet-participation',stopped?'Stopped':!minerFresh?'Status unknown':!installed?'Setup pending':miner.session_ready?'Ready':miner.registered?'Calibration pending':'Admission pending');
 text('testnet-participation-detail',stopped?('Miner fully stopped.'+(confirmed?' Last confirmed state: registered and calibrated.':'')):!minerFresh?'Current miner status unavailable.':confirmed?('Registration and calibration confirmed · '+(miner.session_ready?'Session ready.':'Session not ready yet.')):miner.registered===true?'Registration confirmed · calibration pending.':miner.registered===false?'Registration not confirmed yet.':'Checking registration and calibration.');
 text('testnet-checked',`RPC ${time(t?.checked_at)} · Miner-Anleitung ${time(docs?.checked_at)} · Technischer Review: ${t?.reviewed_at||'—'}`);
 paintOnboarding();
}

function paintOnboarding(){
 const o=state?.onboarding;
 const fresh=o?.checked_at&&Date.now()-Date.parse(o.checked_at)<180000&&!state.poll_error;
 const sponsor=o?.sponsor;
 const sponsorFresh=fresh&&sponsor?.as_of&&Date.now()-Date.parse(sponsor.as_of)<180000;
 const status=sponsorFresh?sponsor.state:'unknown';
 const labels={open:'Budget offen',automatic_full:'Calibration positions full',positions_full:'Sponsor-Positionen voll',daily_limit_reached:'Tageslimit erreicht',low_balance:'Insufficient sponsor balance',unknown:'Unconfirmed'};
 text('sponsor-badge',labels[status]||'Admission blocked');
 const reasons={open:'The sponsor currently reports available capacity. Account admission and model approval are not yet confirmed.',automatic_full:'All automatic positions for uncalibrated miners are occupied.',positions_full:'All sponsor stake positions are occupied. Increasing the daily budget alone does not free another miner position.',daily_limit_reached:'A rolling daily limit has been reached. Available calibration positions do not currently permit another commitment.',low_balance:'The sponsor reports insufficient balance for further commitments. Available calibration positions alone do not enable admission.',unknown:'No fresh verified testnet sponsor status available.'};
 text('sponsor-reason',reasons[status]||'The sponsor reports an admission blocker. Review the exact response before submitting a request.');
 const auto=sponsor?.automatic, budget=sponsor?.daily_stake, daily=sponsor?.daily_new;
 const numeric=n=>typeof n==='number'&&Number.isFinite(n);
 text('sponsor-slots',sponsorFresh&&numeric(auto?.uncalibrated)&&numeric(auto?.max)?`${fmt(auto.uncalibrated)} / ${fmt(auto.max)} belegt`:'—');
 text('sponsor-active',sponsorFresh&&numeric(sponsor?.capacity?.active)?`${fmt(sponsor.capacity.active)}${numeric(sponsor.capacity.max)?' / '+fmt(sponsor.capacity.max):''}`:'—');
 const budgetOK=sponsorFresh&&numeric(budget?.usedFlop)&&numeric(budget?.limitFlop)&&budget.limitFlop>0;
 text('sponsor-budget',budgetOK?`${fmt(budget.usedFlop)} / ${fmt(budget.limitFlop)} FLOP`:'—');
 $('sponsor-budget-bar').style.width=budgetOK?Math.max(0,Math.min(100,budget.usedFlop/budget.limitFlop*100))+'%':'0%';
 text('sponsor-daily',sponsorFresh&&numeric(daily?.used)&&numeric(daily?.limit)?`${fmt(daily.used)} / ${fmt(daily.limit)} new sponsorships in 24 hours`:'');
 text('sponsor-checked',`Source ${time(sponsor?.as_of)} · updates every 60 seconds`);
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
  content.append(node('small',null,fresh&&m.gateway_listed?'Im Testnet-Gateway gelistet':'No current gateway listing confirmed'));
  const local=m.hash===miner?.model_hash&&miner?.preflight?.passed;
  if(m.hash===miner?.model_hash&&miner.model_verified)content.append(node('small',null,'Verified on testnet · checked live'));
  const checkedModel=state?.host?.model_market?.models?.find(x=>x.hash===m.hash);
  const verdict=checkedModel?.gpu_support==='incompatible'?'GPU-Test: Profil ungeeignet':checkedModel?.gpu_support==='too_large'?'Zu wenig VRAM':local?'Locally verified':!fresh?'Unconfirmed':m.min_gpu_memory_mib?(memory?(memory<m.min_gpu_memory_mib?'Zu wenig VRAM':'VRAM minimum satisfied'):'Check host'):'Not locally qualified';
  row.append(content,node('span',m.min_gpu_memory_mib&&memory<m.min_gpu_memory_mib?'bad':'muted',verdict));return row;
 }));
}
