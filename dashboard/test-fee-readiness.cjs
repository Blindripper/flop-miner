const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const source=fs.readFileSync(__dirname+'/testnet.js','utf8').split('function paintTestnet(){')[0];
const ctx=vm.createContext({Intl,Date});
vm.runInContext(source+';this.view=feeReadinessView;this.amount=feeAmount;',ctx);
const now=Date.now(),stamp=new Date(now).toISOString();
function ready(){
 const policy={fresh:true,checked_at:stamp,config_valid:true,policy_version:6,policy_mode:'balance_first',
  available_raw:'17454888183226731982',reserve_raw:'17454888183226731982',min_escrow_raw:'1176470588235294118',
  idle_loss_limit_raw:'5000000000000000000',loss_limit_raw:'0',estimated_loss_raw:'0',accepting:true,reason:'ready'};
 return {host:{checked_at:stamp,miner:{worker_running:true,registered:true,calibrated:true,identity_verified:true,
  signer_fenced:false,session_ready:true,fee_policy:policy}},testnet:{checked_at:stamp,genesis_ok:true,rpc_ok:true,rpc_state:'healthy',health:{isSyncing:false}}};
}
assert.equal(ctx.view(ready(),now).tone,'good');
const trial=ready();
Object.assign(trial.host.miner.fee_policy,{policy_version:16,market_pricing:'market_trial',loss_limit_raw:'5000000000000000000',estimated_loss_raw:'3000000000000000000'});
assert.equal(ctx.view(trial,now).tone,'good');
trial.host.miner.fee_policy.estimated_loss_raw='5000000000000000001';
assert.equal(ctx.view(trial,now).tone,'bad');
Object.assign(trial.host.miner,{calibrated:false,calibration_recovering:true});
assert.match(ctx.view(trial,now).technicalDetail,/renews calibration/);
const high=ready();high.host.miner.fee_policy.estimated_loss_raw='1';
assert.equal(ctx.view(high,now).tone,'bad');
const low=ready();low.host.miner.fee_policy.available_raw='17454888183226731981';
assert.equal(ctx.view(low,now).tone,'bad');
for(const change of [s=>delete s.host.miner.fee_policy.loss_limit_raw,s=>s.host.miner.fee_policy.policy_version=4,s=>s.host_cached=true,s=>s.poll_error=true,s=>s.host.miner.fee_policy.checked_at=new Date(now-90001).toISOString()]){
 const s=ready();change(s);assert.equal(ctx.view(s,now).tone,'unknown');
}
for(const change of [s=>s.host.miner.signer_fenced=true,s=>s.host.miner.worker_running=false,s=>s.host.miner.registered=false,s=>s.testnet.rpc_ok=false]){
 const s=ready();change(s);assert.equal(ctx.view(s,now).tone,'bad');
}
assert.equal(ctx.amount('17454888183226731982',true),'17.46');
assert.equal(ctx.amount('11769096927349239824'),'11.77');
assert.equal(ctx.amount('999999999999999999999999999999',true),'1,000,000,000,000.00');
assert.equal(ctx.amount('bad'),'—');
// Exercise the live panel renderer against its actual HTML field names.
const html=fs.readFileSync(__dirname+'/index.html','utf8');
assert.match(html, /id="overview-voucher-detail"[\s\S]*?<\/section>\s*<article[^>]+id="order-progress"[\s\S]*?<\/article>\s*<article[^>]+id="channel-decision-card"/);
assert.match(html, /id="overview-worker-card"[^>]*>[\s\S]*?id="testnet-block"[\s\S]*?<\/a>\s*<a[^>]*>[\s\S]*?id="overview-balance"[\s\S]*?<\/a>\s*<a[^>]*>[\s\S]*?id="overview-offer"/);
assert.match(html, /id="channel-decision-card"[\s\S]*?<\/article>\s*<div class="section-heading"><div><h2>Work & earnings/);
assert.match(html, /<h2>Operations overview<\/h2>[\s\S]*?<article[^>]+id="miner-log"[\s\S]*?<details[^>]+ open>/);
assert.doesNotMatch(html, /id="(?:sponsorship|participation)"/);
function element(){
 const children=[],classes=new Set();
 return {style:{},children,classes,classList:{toggle(name,show){if(show)classes.add(name);else classes.delete(name);}},
  replaceChildren(){children.length=0;},append(...nodes){children.push(...nodes);}};
}
const fields=new Map([...html.matchAll(/\bid="([^"]+)"/g)].map(([,id])=>[id,element()]));
ctx.document={createElement:element};
ctx.$=id=>fields.get(id);
ctx.text=(id,value)=>{fields.get(id).textContent=value;};
ctx.time=stamp=>stamp;
ctx.state=ready();
const p=ctx.state.host.miner.fee_policy;
Object.assign(p,{idle_reason:'idle_wait',idle_wait_remaining_seconds:95,pending_requests:0,max_new_turns:1,max_direct_turns:4});
vm.runInContext('paintFeeReadiness()',ctx);
assert.equal(fields.get('overview-offer').textContent,fields.get('offer-minimum').textContent);
assert.equal(fields.get('overview-offer-turns').textContent,1);
assert.equal(fields.get('offer-idle-limit').textContent,'5.00');
assert.equal(fields.get('offer-limit').textContent,'0.00');
assert.equal(fields.get('offer-loss').textContent,'0.00');
assert.match(fields.get('offer-idle-status').textContent,/2 min/);
Object.assign(p,{policy_version:7,surplus_ready:true,surplus_net_raw:'-2000000000000000000',surplus_available_raw:'0',surplus_reserved_raw:'0'});
vm.runInContext('paintFeeReadiness()',ctx);
assert.equal(fields.get('offer-surplus-net').textContent,'−2.00');
assert.equal(fields.get('offer-surplus-usable').textContent,'0.00');
assert.match(fields.get('offer-idle-status').textContent,/until surplus is available/);
Object.assign(p,{surplus_net_raw:'8000000000000000000',surplus_available_raw:'7000000000000000000',surplus_reserved_raw:'1000000000000000000'});
vm.runInContext('paintFeeReadiness()',ctx);
assert.equal(fields.get('offer-surplus-usable').textContent,'5.00');
assert.equal(fields.get('offer-surplus-reserved').textContent,'1.00');
p.idle_reason='outstanding_offer';
vm.runInContext('paintFeeReadiness()',ctx);
assert.match(fields.get('offer-idle-status').textContent,/buyer offer/);
p.last_channel_decision={channel:'0x1234',mode:'idle_exception',turns:1,escrow_raw:'1',loss_limit_raw:'5000000000000000000',estimated_loss_raw:'1',reason:'better_request',accepting:false};
vm.runInContext('paintFeeReadiness()',ctx);
assert.match(fields.get('offer-decision').textContent,/priority/);
assert.equal(fields.get('channel-decision-badge').textContent,'× Declined');
assert.ok(fields.get('channel-decision-card').classes.has('is-bad'));
p.channel_history={recent:[{...p.last_channel_decision,checked_at:stamp},{...p.last_channel_decision,reason:'session_deadline',checked_at:new Date(now-25*60*60_000).toISOString()}],rejections:{better_request:1,session_deadline:1}};
p.last_channel_decision.accepting=true;
vm.runInContext('paintFeeReadiness()',ctx);
assert.match(fields.get('offer-decision').textContent,/admitted under the idle-capacity exception/);
assert.equal(fields.get('channel-decision-badge').textContent,'✓ Admitted');
assert.ok(fields.get('channel-decision-card').classes.has('is-good'));
assert.match(fields.get('channel-history-title').textContent,/1 decline$/);
assert.match(fields.get('channel-history-title').textContent,/last 24 hours/);
assert.equal(fields.get('channel-history-rows').children.length,1);
assert.match(fields.get('channel-history-reasons').children[0].textContent,/1 × .*priority/);
assert.match(fields.get('channel-history-rows').children[0].children[1].textContent,/Declined.*priority/);
Object.assign(p,{policy_version:8,block:'633285',live_quote_block:633290,finalized_normal_raw:'8824572499180010651',live_normal_raw:'7947144546935778283',max_new_turns:1});
Object.assign(p.last_channel_decision,{accepting:false,reason:'surplus_low',estimated_fees_raw:p.finalized_normal_raw,estimated_payment_raw:'8185964499500000000'});
vm.runInContext('paintFeeReadiness()',ctx);
assert.match(fields.get('fee-gate-detail').textContent,/finalized 8\.82 · live 7\.95/);
assert.match(fields.get('offer-fees').title,/633285.*633290/);
assert.match(fields.get('offer-decision').textContent,/Gross payout.*chain fees.*Estimated net loss.*Declined.*session balance/);
const quoted={...p.last_channel_decision,estimated_payment_raw:'657109027763737100',estimated_fees_raw:'11325800270166769985'};
assert.match(ctx.channelDecisionText(quoted),/Estimated net loss after chain fees 10\.668691242403032885 Test-FLOP/);
const atCost={...quoted,estimated_payment_raw:quoted.estimated_fees_raw};
assert.match(ctx.channelDecisionText(atCost),/Estimated net result after chain fees 0 Test-FLOP/);
const profitable={...quoted,estimated_payment_raw:'11325800270166769986',accepting:true};
assert.match(ctx.channelDecisionText(profitable),/Estimated net gain after chain fees 0\.000000000000000001 Test-FLOP.*admitted/);
assert.doesNotMatch(ctx.channelDecisionText({...quoted,estimated_fees_raw:null}),/after chain fees/);
Object.assign(p,{policy_version:11,idle_loss_limit_raw:'0',risk_block:633120,target_margin_raw:'1000000000000000000'});
vm.runInContext('paintFeeReadiness()',ctx);
assert.match(fields.get('offer-idle-status').textContent,/Zero-FLOP loss limit/);
assert.match(fields.get('fee-gate-detail').textContent,/historical risk block 633120.*10%/);
Object.assign(p,{policy_version:12,pricing_tier:'current_fees',target_margin_raw:'0'});
vm.runInContext('paintFeeReadiness()',ctx);
assert.match(fields.get('fee-gate-detail').textContent,/More than 100 FLOP.*covers current fees/);
p.pricing_tier='risk_adjusted';
vm.runInContext('paintFeeReadiness()',ctx);
assert.match(fields.get('fee-gate-detail').textContent,/At most 100 FLOP.*10%/);
Object.assign(p,{policy_version:13,pricing_tier:'current_fees'});
vm.runInContext('paintFeeReadiness()',ctx);
assert.match(fields.get('fee-gate-detail').textContent,/at least 12 Test-FLOP in escrow/);
Object.assign(p,{policy_version:16,market_pricing:'refund_adjusted',normal_fees_raw:'9864692061678748211',
 committed_sessions:0,available_raw:'522139248348082337576',live_available_raw:'522139248348082337576',
 reserve_raw:'525873969880683120609',min_escrow_raw:'12766072079819556510',accepting:false,reason:'fee_reserve_low'});
vm.runInContext('paintFeeReadiness()',ctx);
assert.equal(fields.get('overview-offer').textContent,'12.77');
assert.equal(fields.get('offer-fees').textContent,'9.86');
assert.equal(fields.get('fee-reserve').textContent,'525.88');
assert.equal(fields.get('fee-funds').textContent,'522.14');
assert.match(fields.get('fee-gate-detail').textContent,/after refunds plus 10%/);
assert.equal(ctx.view(ctx.state,now).title,'Order admission paused');
Object.assign(p,{reserve_raw:'511356714717093637356',accepting:true,reason:'ready'});
assert.equal(ctx.view(ctx.state,now).title,'Ready for buyer requests');
console.log('Fee readiness: reserve boundaries, stale data, technical blockers, loss allowance and exact rounding passed.');
