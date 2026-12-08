const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const source=fs.readFileSync(__dirname+'/chain-read.mjs','utf8');
const body=source.slice(source.indexOf('async function readMinerChannels('),source.indexOf('\nconst timer='));
const read=vm.runInNewContext(body+';readMinerChannels');
const stop=fs.readFileSync(__dirname+'/stop-read.mjs','utf8');
const classify=vm.runInNewContext(stop.slice(stop.indexOf('function classifyChannel('),stop.indexOf('async function inspectChannels('))+';classifyChannel');
const expired={state:'Open',deadline:30,reserved:false,work:false,dispute:false,forward:false};
assert.equal(classify(expired,31),'expired_without_work');
assert.equal(classify(expired,30),'live');
assert.equal(classify({...expired,state:'PendingAck'},31),'expired_without_work');
assert.equal(classify({...expired,state:'Settling'},31),'work');
for(const [field,reason] of [['reserved','reservation'],['work','work'],['dispute','dispute'],['forward','forward']])
 assert.equal(classify({...expired,[field]:true},31),reason);
const entry=(n,info)=>[{toHex:()=>`0x${n.toString(16).padStart(12,'0')}`,args:[{toString:()=>`channel-${n}`}]},{toJSON:()=>info}];
(async()=>{
 let concurrent=0,max=0,calls=0;
 const rows=Array.from({length:7993},(_,i)=>entry(i,{miner:'other',state:{closed:null}}));
 rows[0]=entry(0,{miner:'own',state:{closed:null}});
 rows[5000]=entry(5000,{minerId:'own',state:{open:null}});
 rows[7992]=entry(7992,{minerAccount:'own',state:{pendingAck:null}});
 const storage={entriesPaged:async({args,pageSize,startKey})=>{
  assert.deepEqual(Array.from(args),[]);assert.equal(pageSize,256);concurrent++;max=Math.max(max,concurrent);calls++;
  await Promise.resolve();const start=startKey?parseInt(startKey.slice(2),16)+1:0;concurrent--;return rows.slice(start,start+pageSize);
 }};
 const result=await read(storage,'own');assert.equal(result.length,3);assert.equal(result[1].id,'channel-5000');assert.equal(result[2].id,'channel-7992');assert.equal(max,1);assert.equal(calls,32);
 let exactCalls=0;await read({entriesPaged:async({startKey})=>{exactCalls++;return startKey?[]:[entry(0,{miner:'own'})];}},'own',1);assert.equal(exactCalls,2);
 const duplicate={entriesPaged:async()=>[entry(1,{miner:'other'})]};await assert.rejects(read(duplicate,'own',1),/did not advance/);
 await assert.rejects(read({entriesPaged:async()=>[entry(2,{miner:'other'}),entry(1,{miner:'own'})]},'own'),/did not advance/);
 await assert.rejects(read({entriesPaged:async()=>{throw Error('RPC unavailable');}},'own'),/RPC unavailable/);
 await assert.rejects(read({entriesPaged:async()=>[entry(1,null)]},'own'),/state unavailable/);
 await assert.rejects(read({entriesPaged:async()=>[entry(1,{}),entry(2,{})]},'own',1),/Invalid channel page/);
 assert.equal((await read({entriesPaged:async()=>[]},'own')).length,0);
 console.log(JSON.stringify({passed:true,scanned:7993,retained:3,beyond_5000:true,concurrent_pages:max,fail_closed:true}));
})().catch(e=>{console.error(e);process.exitCode=1;});
