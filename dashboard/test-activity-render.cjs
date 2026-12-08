const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict');
class Element{
 constructor(){this.children=[];this.attributes={};this.listeners={};this.style={};this.value='all';this.hidden=false;this.classList={toggle(){}};this._text='';}
 set textContent(value){this._text=String(value);this.children=[];}get textContent(){return this._text+this.children.map(c=>c.textContent).join(' ');}
 append(...items){this.children.push(...items);}replaceChildren(...items){this._text='';this.children=items;}
 setAttribute(k,v){this.attributes[k]=v;}getAttribute(k){return this.attributes[k]??null;}addEventListener(k,fn){this.listeners[k]=fn;}
 get firstChild(){return this.children[0];}
}
const nodes=new Map(),document={getElementById(id){if(!nodes.has(id))nodes.set(id,new Element());return nodes.get(id);},createElement(){return new Element();}};
const testnet=fs.readFileSync(__dirname+'/testnet.js','utf8'),app=fs.readFileSync(__dirname+'/app.js','utf8').split("$('refresh').addEventListener")[0],statistics=fs.readFileSync(__dirname+'/testnet-statistics.js','utf8').split('async function showRequestContent(')[0];
const genesis='0x918abd58fb16306b30ef3886514cfaebffecb4de43e82b6f8ec4795c43cfd800',address='wallet',when=new Date(Date.now()-2000).toISOString();
const hash=n=>'0x'+n.toString(16).padStart(64,'0');
const sessions=Array.from({length:105},(_,i)=>({channel:hash(i+1),turns:[{turn:0,gn:'99',recorded_at:when}],checkpoint:{through_turn:0,gn:'99',recorded_at:when}}));
const records=sessions.map((s,i)=>({channel:s.channel,association_schema:1,tx:hash(i+1000),fee_raw:'1000000000000000000',time:when,success:true,call:'computeChannel.settle',settlement:i<79?{paid_raw:'2000000000000000000',gn:'99'}:null}));
const fixture={host:{miner:{address},statistics:{network:'testnet',genesis,address,session_evidence:{schema:1,network:'testnet',genesis,address,source:'authenticated_local_session_records',sessions},events:[{id:'legacy',time:when,kind:'turn',turn:0,gn:'99'}]}},miner_fees:{schema:1,network:'testnet',genesis,address,source:'transactionPayment.TransactionFeePaid',scope:'finalized_miner_signed_current_nonce_sequence',complete:true,records_complete:true,associations_complete:true,records}};
fixture.miner_fees.head=50;
fixture.miner_fees.channel_outcomes={
 [hash(80)]:{id:hash(80),head:49,block:46,hash:hash(8500),tx:hash(8600),state:'TimedOutRefunded',paid_raw:'0',time:when},
 [hash(81)]:{id:hash(81),head:49,state:'Expired'}
};
const ctx=vm.createContext({document,Intl,Date,setInterval(){},setTimeout(){}});vm.runInContext(testnet+'\n'+app+'\n'+statistics+'\nstate='+JSON.stringify(fixture)+';paintJobRows();',ctx);
const root=nodes.get('job-rows'),row=root.children.find(r=>r.children[0].title),index=root.children.indexOf(row),details=root.children[index+1],button=row.children[7].children[0];
assert.equal(row.children.length,8);assert.equal(details.hidden,true);assert.equal(button.getAttribute('aria-expanded'),'false');
button.listeners.click();assert.equal(details.hidden,false);assert.equal(button.getAttribute('aria-expanded'),'true');assert.match(details.textContent,/Fees · FLOP/);
vm.runInContext('paintJobRows();',ctx);assert.equal(nodes.get('job-rows').children[index+1],details,'Unchanged polling preserves expansion and focus');
assert.equal(nodes.get('activity-legacy').hidden,false);assert.equal(nodes.get('activity-more').hidden,false);
assert.equal(vm.runInContext("activityFeeAmount('2857292832915181')",ctx),'< 0.01');
assert.equal(vm.runInContext("activityFeeAmount('0')",ctx),'0.00');
assert.equal(vm.runInContext("activityFeeAmount('10000000000000000')",ctx),'0.01');
const byChannel=i=>root.children.find(r=>r.children[0]?.title===hash(i));
assert.equal(byChannel(80).children[3].textContent,'0.00');
assert.equal(byChannel(80).children[5].textContent,'−1.00');
assert.match(byChannel(80).children[6].textContent,/budget returned to buyer/);
assert.match(byChannel(81).children[5].textContent,/Open.*Fees already paid/);
assert.match(byChannel(81).children[6].textContent,/Deadline passed/);
assert.equal(byChannel(1).children[5].textContent,'+1.00');

const now=Date.parse(when)+2000,unstarted=hash(500),accepted='0x'+'b'.repeat(64),declined=hash(502);
fixture.miner_fees.order_progress={head:50,checked_at:when,channels:[
 {id:unstarted,opened:40,deadline:60,state:'Open',escrow_raw:'28000000000000000000',reserved_until:61},
 {id:accepted,opened:41,deadline:45,state:'Expired',escrow_raw:'28000000000000000000',reserved_until:null,timeout_at:{block:46,time:Date.parse(when)}},
 {id:hash(80),opened:42,deadline:45,state:'Closed',escrow_raw:'28000000000000000000',reserved_until:null}
]};
for(const channel of fixture.miner_fees.order_progress.channels)channel.opened_at_ms=Date.parse(when);
fixture.miner_fees.order_progress.channels.push({id:hash(1),opened_at_ms:now-86400001,state:'Open'});
fixture.host.miner.fee_policy={genesis,address,last_channel_decision:{channel:declined,checked_at:new Date(now-1000).toISOString(),accepting:false,reason:'minimum_escrow'}};
fixture.host.statistics.events.push({kind:'opened',session_prefix:accepted.slice(0,14),time:when});
const progress=vm.runInContext('state='+JSON.stringify(fixture)+';orderProgressView(state,'+now+')',ctx);
const tracked=progress.rows.find(row=>row.id===unstarted);
assert.ok(!progress.rows.some(row=>row.id===hash(1)),'Old Channels stay out even with a fresh activity');
assert.equal(progress.rows[0].id,unstarted);
assert.equal(tracked.current,1);
assert.match(tracked.status,/worker start unconfirmed/);
assert.equal(tracked.steps[2].done,false);
assert.match(tracked.steps[4].detail,/from block 61/);
assert.equal(progress.rows.find(row=>row.id===accepted).steps[2].done,true);
assert.equal(progress.rows.find(row=>row.id===accepted).steps[4].stop,true);
assert.match(progress.rows.find(row=>row.id===accepted).steps[4].detail,/Eligible for timeout since .*confirmed timeout transaction/);
assert.equal(progress.rows.find(row=>row.id===declined).steps[1].stop,true);
assert.equal(progress.rows.find(row=>row.id===hash(80)).status,'Budget refunded');
assert.match(progress.rows.find(row=>row.id===hash(80)).steps[4].detail,/Refunded on .*Block 46/);
fixture.miner_fees.order_progress.channels.find(row=>row.id===accepted).refund_unfunded=true;
const unfunded=vm.runInContext('state='+JSON.stringify(fixture)+';orderProgressView(state,'+now+').rows.find(row=>row.id==="'+accepted+'");',ctx);
assert.equal(unfunded.status,'Finished locally · chain open');
assert.equal(unfunded.chain.state,'Expired');
assert.equal(unfunded.steps[4].done,false);
vm.runInContext('paintOrderProgress();',ctx);
assert.equal(nodes.get('order-progress-steps').children.length,5);
assert.match(nodes.get('order-progress-meta').textContent,/28 Test-FLOP/);

const refunded=hash(503);
fixture.miner_fees.order_progress.channels.push({
 id:refunded,opened:43,opened_at_ms:now-120000,deadline:45,state:'Closed',escrow_raw:'6600000000000000000',
 outcome:{id:refunded,head:49,block:46,hash:hash(9503),tx:hash(9603),state:'TimedOutRefunded',paid_raw:'0',time:when}
});
const refundProgress=()=>vm.runInContext('state='+JSON.stringify(fixture)+';orderProgressView(state,'+now+').rows.find(row=>row.id==="'+refunded+'");',ctx);
let refundRow=refundProgress();
assert.match(refundRow.refundReason,/buyer received the budget.*deadline passed at block 45.*worker logged no check/);
assert.doesNotMatch(refundRow.refundReason,/active floor/,'A different Channel’s rejection is unrelated');
fixture.host.miner.fee_policy.channel_history={recent:[
 {channel:refunded,checked_at:new Date(now-3000).toISOString(),accepting:false,reason:'session_deadline'},
 {channel:refunded,checked_at:new Date(now-1000).toISOString(),accepting:false,reason:'minimum_escrow'}
]};
refundRow=refundProgress();
assert.match(refundRow.refundReason,/miner declined this order.*Too little time remains/);
assert.doesNotMatch(refundRow.refundReason,/active floor/,'A check recorded after the refund cannot explain it');
vm.runInContext('paintChannelDecisions(state.host.miner.fee_policy,true);paintOrderProgress();',ctx);
const select=nodes.get('order-progress-select');
select.value=refunded;select.onchange();
assert.equal(nodes.get('order-progress-refund').textContent,refundRow.refundReason);
assert.equal(nodes.get('channel-decision-refund').hidden,false);
assert.equal(nodes.get('channel-decision-refund').title,refunded);
assert.ok(nodes.get('channel-decision-refund').textContent.endsWith(refundRow.refundReason));
assert.match(nodes.get('offer-decision').textContent,/active floor/,'The latest actual Worker check remains visible');
select.value=unstarted;select.onchange();
assert.equal(nodes.get('order-progress-refund').hidden,true);
assert.equal(nodes.get('channel-decision-refund').hidden,true);
assert.equal(nodes.get('channel-decision-refund').textContent,'');

nodes.get('job-filter').value='settled';vm.runInContext('paintJobRows();',ctx);assert.match(nodes.get('job-count').textContent,/79 of 79/);

const prompt='[user]\nWrite a Python function.';
const partialAnswer='[assistant]\nAlso check whether the list is sorted. Now, I can';
const notice=()=>nodes.get('request-content-notice');
const paintContent=entry=>vm.runInContext('paintRequestContent('+JSON.stringify(entry)+');',ctx);
paintContent({prompt,answer:partialAnswer,finish_reason:'length',usage:{prompt_tokens:15,completion_tokens:96}});
assert.equal(nodes.get('request-content-prompt').textContent,prompt);
assert.equal(nodes.get('request-content-answer').textContent,partialAnswer);
assert.equal(notice().hidden,false);
assert.match(notice().textContent,/model reached its token limit/);
assert.match(nodes.get('request-content-note').textContent,/96 output tokens/);

paintContent({prompt,answer_body_limit:true});
assert.match(notice().textContent,/2 MiB capture limit/);
assert.doesNotMatch(notice().textContent,/token limit/);

const fullAnswer='[assistant]\n'+('A complete response.\\n\n'.repeat(500))+'Last line';
paintContent({prompt,answer:fullAnswer,finish_reason:'stop'});
assert.equal(nodes.get('request-content-answer').textContent,fullAnswer);
assert.equal(notice().hidden,true);

console.log('Grouped activity rendering: expansion, stable polling, filters, pagination and Channel refund reasons passed.');
