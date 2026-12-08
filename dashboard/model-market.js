function paintMarketPricing(models,valid){
 const own=state?.host?.miner?.fee_policy;
 const active=models.find(m=>own?.fresh&&m.hash===own.model)||models.find(m=>m.active);
 const demand=valid?active?.demand?.competition_1h:null;
 const quoted=own?.fresh===true&&!state?.host_cached&&active?.hash===own.model;
 const minimum=quoted?feeRaw(own.min_escrow_raw):null;
 const share=quoted?feeRaw(own.miner_share_ppt):null;
 const payout=minimum!==null&&share!==null?minimum*share/1000n:null;
 text('market-hour',valid?statsNumber(models.reduce((n,m)=>n+m.demand['1h'].settlements,0)):'—');
 text('market-own-hour',valid&&models.every(m=>Number.isSafeInteger(m.demand.own_1h))
  ?statsNumber(models.reduce((n,m)=>n+m.demand.own_1h,0)):'—');
 text('market-price-model',active?active.name+' · last hour':'Checking the active model');
 text('market-our-price',minimum===null?'—':feeAmount(minimum,true));
 text('market-peer-median',demand?.p50_raw==null?'—':feeAmount(feeRaw(demand.p50_raw)));
 const covered=payout===null||!demand?null:demand.histogram.reduce((count,[lower,n])=>count+(BigInt(lower)>=payout?n:0),0);
 text('market-peer-covered',covered===null?'—':`≥ ${statsNumber(covered)} of ${statsNumber(demand.settlements)}`);
 const reasons={
  competitive:'11 Test-FLOP for one turn · demand confirmed · 10% fee buffer.',
  limited_demand:'Standard floor 12 Test-FLOP · insufficient demand in the 11 Test-FLOP price band.',
  standard_price:'Standard floor 12 Test-FLOP · fees, the protocol price or the operating reserve limit discounts.',
  market_unavailable:'Standard floor 12 Test-FLOP · checking market data for the pricing rule.',
  refund_adjusted:'The minimum budget covers estimated chain fees after refunds plus 10%.',
  market_trial:'One turn from 6.25 Test-FLOP. Current fees and available reserves determine the actual price.',
  economics_floor:''
 };
 let detail=quoted?(reasons[own.market_pricing]??'Comparing our live offer with market data.'):'Checking the current miner offer.';
 if(quoted&&own.economics_floor){
  const sample=own.economics_floor;
  detail=`Break-even minimum ${feeAmount(feeRaw(own.minimum_order_escrow_raw),true)} Test-FLOP buyer budget. `+
   `Median chain fees ${feeAmount(feeRaw(sample.feesRaw))} Test-FLOP across ${statsNumber(sample.count)} orders from ${statsNumber(sample.miners)} miners.`;
 }
 if(demand)detail+=` ${statsNumber(demand.discount_settlements)} settlements in the lower price band across ${statsNumber(demand.discount_buyers)} buyers.`;
 if(payout!==null)detail+=` Our estimated miner share at the minimum budget is ${feeAmount(payout)} Test-FLOP.`;
 text('market-pricing-status',detail);
}

function paintModelMarket(){
 const market=state?.host?.model_market,strategy=state?.host?.model_strategy;
 const fresh=market?.network==='testnet'&&market.genesis==='0x918abd58fb16306b30ef3886514cfaebffecb4de43e82b6f8ec4795c43cfd800'&&!market.stale&&Date.now()/1000-market.checked_epoch<900;
 const enabled=!!strategy?.config?.enabled,status=strategy?.status||{};
 const paused=state?.controller?.runtime_state==='stopped'&&state.controller.full_stop_verified;
 const labels={off:'Off',waiting:'Waiting for measurements',optimal:'Active model verified',confirming:'Confirming advantage',eligible:'Check switching conditions',blocked:'Waiting for a maintenance window',cooldown:'Switch cooldown',recovering:'Qualification / fallback running'};
 text('market-freshness',paused?'Discovery paused · last saved snapshot':fresh?'Discovery active · '+time(market.checked_at):'Checking discovery');
 $('market-freshness').classList.toggle('bad',!fresh&&!paused);
 const all=market?.models||[];
 const valid=fresh&&market.complete_24h;
 paintMarketPricing(all,valid);
 text('market-receipts',valid?statsNumber(all.reduce((n,m)=>n+m.demand['24h'].settlements,0)):'—');
 const newCount=all.filter(m=>m.new).length;
 const coverage=market?.coverage,catchingUp=coverage?.mode==='canonical_blocks'&&coverage.remaining_blocks>0;
 text('market-discovery-note',market?.checked_at?`Last registry scan ${new Date(market.checked_at).toLocaleString('en-US')} · finalized block #${fmt(market.block)}. `+(catchingUp?`24-hour scan: verified through block #${fmt(coverage.through_block)}, ${fmt(coverage.remaining_blocks)} blocks remaining. Progress survives restarts.`:'Rolling 24-hour window · scan every 5 minutes.')+(newCount?` ${newCount} models discovered since the first scan.`:''):'The host is loading the model registry and finalized settlements.');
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
  const discovery=node('td');discovery.append(node('span',null,m.policy_published?'Policy published':'Policy missing'),node('small',null,'Discovered '+new Date(m.first_seen*1000).toLocaleString('en-US')));
  const suppliers=node('td',null,m.providers===null?'—':String(m.providers));suppliers.append(node('small',null,`${m.demand.buyers} buyers · ${m.demand.sellers} ${m.demand.sellers===1?'paid miner':'paid miners'} / 24 h`));
  const payment=node('td',null,valid?feeAmount(dashboardDecimalRaw(d.paid_flop)):'—');payment.title=valid?d.paid_flop+' Test-FLOP':'';
  tr.append(node('td',null,String(index+1)),name,node('td',null,valid?statsNumber(d.settlements):'—'),node('td',null,valid?statsNumber(d.gn):'—'),payment,suppliers,support,discovery);
  return tr;
 }));
 if(!models.length){const row=node('tr'),cell=node('td',null,all.length?'No locally qualified models match the filter.':'Model discovery running …');cell.colSpan=8;row.append(cell);$('market-rows').append(row);}
 text('model-auto-state',enabled?(labels[status.state]||'Active'):'Off');
 text('model-auto-detail',status.detail||'Automatic switching is disabled. New models are still discovered regularly.');
 text('model-auto-toggle',enabled?'Disable automatic selection':'Enable automatic selection');
 $('model-auto-toggle').setAttribute('aria-pressed',String(enabled));
 $('model-auto-toggle').disabled=state.preview===true||paused||state.host_cached||(!fresh&&!enabled)||actionBusy||!!state?.host?.miner?.operation?.running;
 $('model-switch-best').disabled=state.preview===true||paused||state.host_cached||!fresh||!enabled||status.state!=='eligible'||actionBusy||!!state?.host?.miner?.operation?.running;
 const candidate=all.find(m=>m.hash===status.candidate);
 const estimate=candidate&&status.scores?.[candidate.hash];
 text('model-auto-candidate',candidate?`${candidate.name} · Estimated earnings ${new Intl.NumberFormat('en-US',{maximumSignificantDigits:5}).format(Number(estimate||0))} Test-FLOP/h`:'No reliable alternative selected.');
 const fallback=strategy?.fallback;
 text('model-fallback-status',fallback?.name?`${fallback.recovery_pending?'Recovery pending':'Fallback ready'}: ${fallback.name} · last verified ${new Date(fallback.verified_at).toLocaleString('en-US')}`:'The working model is saved as fallback before automation is enabled.');
}
for(const id of ['market-period','market-sort','market-compatible'])$(id).addEventListener('change',paintModelMarket);
$('model-auto-toggle').addEventListener('click',()=>minerAction(state?.host?.model_strategy?.config?.enabled?'model-auto-off':'model-auto-on'));
$('model-switch-best').addEventListener('click',()=>minerAction('model-switch-best'));
