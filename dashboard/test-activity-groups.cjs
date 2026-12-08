const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const code=fs.readFileSync(__dirname+'/testnet-statistics.js','utf8').split('function paintJobRows(')[0];
const ctx=vm.createContext({Date,Intl});vm.runInContext(code+';this.build=buildActivityGroups;this.matches=activityGroupMatches;',ctx);
const genesis='0x918abd58fb16306b30ef3886514cfaebffecb4de43e82b6f8ec4795c43cfd800',address='wallet';
const channel='0x'+'a'.repeat(64),other='0x'+'b'.repeat(64),tx='0x'+'1'.repeat(64),when='2026-12-01T10:00:00Z';
const local={schema:1,network:'testnet',genesis,address,source:'authenticated_local_session_records',sessions:[channel,other].map(c=>({channel:c,turns:[{turn:0,gn:'99',recorded_at:when,acked:true}],checkpoint:{through_turn:0,gn:'99',recorded_at:when},retired:true}))};
const fee={association_schema:1,channel,turn:null,tx,fee_raw:'9007199254740993123',success:true,time:when,call:'computeChannel.settle',settlement:{paid_raw:'12000000000000000000',gn:'99'}};
const ledger={schema:1,network:'testnet',genesis,address,source:'transactionPayment.TransactionFeePaid',scope:'finalized_miner_signed_current_nonce_sequence',complete:true,records_complete:true,associations_complete:true,records:[fee,{...fee}]};
const events=[{id:'raw-turn',time:when,kind:'turn',turn:0,gn:'99'},{id:'raw-checkpoint',time:when,kind:'checkpoint',turn:0,gn:'99'},{id:'paid',time:when,kind:'settled',tx,paid_raw:'12000000000000000000',gn:'99'}];
const state={host:{miner:{address},statistics:{network:'testnet',genesis,address,session_evidence:local,events}},miner_fees:ledger};
const previews={network:'testnet',genesis,entries:[{id:'r1',kind:'request',task_hash:channel,turn:0,time:when},{id:'r2',kind:'request',task_hash:'c'.repeat(64),turn:0,time:when}]};
let model=ctx.build(state,previews),a=model.groups.find(g=>g.channel===channel),b=model.groups.find(g=>g.channel===other);
assert.equal(model.groups.length,3);assert.equal(model.legacy.length,2,'Same time/GN/turn never guesses a session');
assert.equal(a.turns.size,1);assert.equal(a.gn,99n,'Checkpoint GN is not counted twice');assert.equal(a.fee,9007199254740993123n,'Duplicate transaction counted once');
assert.equal(a.payment,12000000000000000000n,'Worker and chain settlement counted once');assert.equal(a.requests,1);assert.equal(b.requests,0);
assert.equal(a.fees.size,1);assert.equal(b.fees.size,0,'Missing fee stays unproven, not a quoted fee');
assert.equal(model.groups.find(g=>g.type==='request').channel,null,'Unknown task hashes do not invent sessions');
assert.equal(ctx.matches(a,'settled'),true);assert.equal(ctx.matches(b,'settled'),false);assert.equal(ctx.matches(a,'request'),true);
model=ctx.build({...state,miner_fees:{...ledger,genesis:'wrong'}},previews);assert.equal(model.feesOK,false);assert.equal(model.groups.find(g=>g.channel===channel).fees.size,0);
model=ctx.build({...state,miner_fees:{...ledger,records_complete:false}},previews);assert.equal(model.feeComplete,false);
const failed={...fee,tx:'0x'+'2'.repeat(64),success:false,settlement:null};
model=ctx.build({...state,miner_fees:{...ledger,records:[fee,failed]}},previews);a=model.groups.find(g=>g.channel===channel);assert.equal(a.failures,1);assert.equal(ctx.matches(a,'error'),true);
const disconnected='0x'+'d'.repeat(64),unknown='0x'+'e'.repeat(64);
const failureEvent={id:'worker-failure',kind:'turn_failed',time:when,channel:disconnected,turn:0,reason:'client_disconnect'};
const failedState={...state,host:{...state.host,statistics:{...state.host.statistics,events:[failureEvent]}}};
const failedPreviews={...previews,entries:[
 {id:'linked',task_hash:disconnected.slice(2),turn:0,time:when,ok:true,http_status:200},
 {id:'unknown',task_hash:unknown,turn:0,time:when,ok:true,http_status:200}
]};
model=ctx.build(failedState,failedPreviews);
const session=model.groups.find(g=>g.channel===disconnected);
assert.equal(session.status,'Client disconnected');
assert.equal(session.turns.size,0);
assert.equal(session.paid.size,0);
assert.equal(session.requests,1);
assert.equal(session.events.find(e=>e.kind==='request').note,'Backend succeeded · HTTP 200');
assert.equal(ctx.matches(session,'error'),true);
assert.equal(model.groups.find(g=>g.id==='request:unknown').channel,null);
console.log('Activity groups: exact session/tx binding, duplicate protection, concurrent turns, unmatched content and fee coverage passed.');
