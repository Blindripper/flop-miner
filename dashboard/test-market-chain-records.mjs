import assert from 'node:assert/strict';
import {canonicalRecords,settlementCandidates} from './market-chain-records.mjs';
const h='0x'+'a'.repeat(64),c='0x'+'b'.repeat(64),m='0x'+'c'.repeat(64);
const event={section:'computeChannel',method:'Settled',names:['channel_id','miner_paid','aggregate_gn'],data:[c,(2n**127n+1n).toString(),'123']};
const batch={number:7,hash:h,timestamp:100000,events:[{section:'system',method:'ExtrinsicSuccess',names:[],data:[]},event]};
const channels=new Map([[c,{modelHash:m,miner:'seller',agent:'buyer'}]]);
assert.equal(settlementCandidates(batch).length,1);
const records=canonicalRecords([batch],channels);
assert.equal(records[0].id,h+':1');assert.equal(records[0].paid_raw,(2n**127n+1n).toString());
assert.equal(canonicalRecords([{...batch,events:[]}],channels).length,0);
assert.throws(()=>canonicalRecords([batch],new Map()),/unavailable/);
assert.throws(()=>canonicalRecords([{...batch,events:[{...event,data:[c,'-1','123']}]}],channels),/verification/);
assert.throws(()=>canonicalRecords([{...batch,events:[{...event,data:[c,(2n**128n).toString(),'123']}]}],channels),/verification/);
assert.throws(()=>settlementCandidates({...batch,events:[{...event,data:['bad','1','1']}]}),/Invalid/);
const manyChannels=new Map();
const many=Array.from({length:2001},(_,i)=>({number:i+1,hash:'0x'+(i+10000).toString(16).padStart(64,'0'),timestamp:100000,
 events:Array.from({length:3},(_,j)=>{
  const channel='0x'+(i*3+j+1).toString(16).padStart(64,'0');
  manyChannels.set(channel,{modelHash:m,miner:'seller',agent:'buyer'});
  return {...event,data:[channel,'1','1']};
 })}));
assert.equal(canonicalRecords(many,manyChannels).length,6003);
console.log('Canonical event extraction: exact u128, global index, empty blocks, missing channels and invalid events passed.');

