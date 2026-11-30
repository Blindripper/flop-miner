function paintModelMarket(){
 const market=state?.host?.model_market,strategy=state?.host?.model_strategy;
 const fresh=market?.network==='testnet'&&market.genesis==='0x918abd58fb16306b30ef3886514cfaebffecb4de43e82b6f8ec4795c43cfd800'&&!market.stale&&Date.now()/1000-market.checked_epoch<900;
 const enabled=!!strategy?.config?.enabled,status=strategy?.status||{};
 const paused=state?.controller?.runtime_state==='stopped'&&state.controller.full_stop_verified;
 const labels={off:'Off',waiting:'Waiting for measurements',optimal:'Active model verified',confirming:'Confirming advantage',eligible:'Check switching conditions',blocked:'Waiting for a free maintenance window',cooldown:'Switching cooldown',recovering:'Qualification / fallback running'};
 text('market-freshness',paused?'Discovery paused · last saved snapshot':fresh?'Discovery active · '+time(market.checked_at):'Checking discovery');
 $('market-freshness').classList.toggle('bad',!fresh&&!paused);
 const all=fresh?market.models||[]:market?.models||[];
 const qualified=all.filter(m=>m.gpu_support==='qualified');
 text('market-model-count',String(all.length));text('market-gpu-count',String(qualified.length));
 const valid=fresh&&market.complete_24h;
 text('market-receipts',valid?statsNumber(all.reduce((n,m)=>n+m.demand['24h'].settlements,0)):'—');
 const newCount=all.filter(m=>m.new).length;
 const coverage=market?.coverage,catchingUp=coverage?.mode==='canonical_blocks'&&coverage.remaining_blocks>0;
 text('market-discovery-note',market?.checked_at?`Last registry scan ${new Date(market.checked_at).toLocaleString('en-GB')} · every 5 minutes · finalized block #${fmt(market.block)}.`+(catchingUp?`24-hour scan: verified through block #${fmt(coverage.through_block)}, ${fmt(coverage.remaining_blocks)} blocks remaining. Progress survives restarts.`:'Rolling 24-hour window · scan every 5 minutes.')+(newCount?` ${newCount} models discovered since the first scan.`:''):'The host is loading the model registry and finalized settlements.');
 text('market-warning',!fresh?'Current model/market data unavailable. Previously displayed values cannot trigger a switch.':!market.complete_24h?'The 24-hour window is incomplete or some receipts could not be verified. Automatic fee decisions are blocked.':'');
 const period=$('market-period').value,sort=$('market-sort').value;
 let models=all.filter(m=>!$('market-compatible').checked||m.gpu_support==='qualified');
 models=[...models].sort((a,b)=>{
  const value=m=>sort==='settlements'?BigInt(m.demand[period].settlements):BigInt(m.demand[period][sort]||0);
  const av=value(a),bv=value(b);return av===bv?a.name.localeCompare(b.name):av>bv?-1:1;
 });
 $('market-rows').replaceChildren(...models.map((m,index)=>{
  const tr=node('tr'),name=node('td');
  name.append(node('strong',null,m.name+(m.active?' · Active':'')),node('small',null,`${(m.precision||[]).join(' / ')} · ${m.hash.slice(0,12)}…`));name.title=m.hash;
  if(m.new)name.append(node('small','good','Newly discovered'));
  const d=m.demand[period],support=node('td');
  const supportLabels={qualified:'Locally verified',too_large:'Insufficient VRAM',incompatible:'Incompatible profile',failed:'Verification failed',unsupported:'Unsupported',testing:'Verification running',queued:'Verification scheduled'};
  support.append(node('span',m.gpu_support==='qualified'?'good':['too_large','incompatible','failed'].includes(m.gpu_support)?'bad':'muted',supportLabels[m.gpu_support]||'Review required'));
  support.append(node('small',null,m.gpu_reason));
  const discovery=node('td');discovery.append(node('span',null,m.policy_published?'Policy published':'Policy missing'),node('small',null,'Discovered '+new Date(m.first_seen*1000).toLocaleString('en-GB')));
  const suppliers=node('td',null,m.providers===null?'—':String(m.providers));suppliers.title='Distinct miner addresses in current gateway price sources. The smaller line shows buyers and paid miners from verified 24-hour settlements. A listing does not guarantee request selection.';suppliers.append(node('small',null,`${m.demand.buyers} buyers · ${m.demand.sellers} ${m.demand.sellers===1?'paid miner':'paid miners'} / 24 h`));
  tr.append(node('td',null,String(index+1)),name,node('td',null,valid?statsNumber(d.settlements):'—'),node('td',null,valid?statsNumber(d.gn):'—'),node('td',null,valid?d.paid_flop:'—'),suppliers,support,discovery);
  return tr;
 }));
 if(!models.length){const row=node('tr'),cell=node('td',null,all.length?'No locally qualified models match the filter.':'Model discovery running …');cell.colSpan=8;row.append(cell);$('market-rows').append(row);}
 text('model-auto-state',enabled?(labels[status.state]||'Active'):'Off');
 text('model-auto-detail',status.detail||'Automatic switching is disabled. New models are still discovered regularly.');
 text('model-auto-toggle',enabled?'Disable automation':'Enable automation');
 $('model-auto-toggle').setAttribute('aria-pressed',String(enabled));
 $('model-auto-toggle').disabled=paused||state.host_cached||(!fresh&&!enabled)||actionBusy||!!state?.host?.miner?.operation?.running;
 $('model-switch-best').disabled=paused||state.host_cached||!fresh||!enabled||status.state!=='eligible'||actionBusy||!!state?.host?.miner?.operation?.running;
 const candidate=all.find(m=>m.hash===status.candidate);
 const estimate=candidate&&status.scores?.[candidate.hash];
 text('model-auto-candidate',candidate?`${candidate.name} · Scenario ${new Intl.NumberFormat('en-GB',{maximumSignificantDigits:5}).format(Number(estimate||0))} Test-FLOP/h`:'No reliable alternative selected.');
 const fallback=strategy?.fallback;
 text('model-fallback-status',fallback?.name?`${fallback.recovery_pending?'Recovery pending':'Fallback ready'}: ${fallback.name} · last verified ${new Date(fallback.verified_at).toLocaleString('en-GB')}`:'The working model is saved as fallback before automation is enabled.');
}
for(const id of ['market-period','market-sort','market-compatible'])$(id).addEventListener('change',paintModelMarket);
$('model-auto-toggle').addEventListener('click',()=>minerAction(state?.host?.model_strategy?.config?.enabled?'model-auto-off':'model-auto-on'));
$('model-switch-best').addEventListener('click',()=>minerAction('model-switch-best'));
