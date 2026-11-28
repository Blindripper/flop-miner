// Decode actual canonical Settled events; the Explorer is not an input.
import {verifySettlement} from './market-evidence.mjs';
export function settlementCandidates(batch){
 const rows=[];
 for(let index=0;index<batch.events.length;index++){
  const event=batch.events[index];
  if(event.section!=='computeChannel'||event.method!=='Settled')continue;
  const fields=Object.fromEntries(event.names.map((name,i)=>[name,event.data[i]]));
  const channelId=fields.channel_id;
  if(!/^0x[0-9a-f]{64}$/.test(channelId))throw Error('Invalid channel in canonical event');
  rows.push({channelId,settledBlock:batch.number,settledBlockHash:batch.hash,
             minerPaid:String(fields.miner_paid),aggregateGn:String(fields.aggregate_gn),eventIndex:index});
 }
 return rows;
}
export function canonicalRecords(batches,channels){
 const result=[];
 for(const batch of batches)for(const row of settlementCandidates(batch)){
  const channel=channels.get(row.channelId);
  if(!channel)throw Error('Historical settlement channel is unavailable');
  const record=verifySettlement({...row,modelHash:channel.modelHash,miner:channel.miner,agent:channel.agent},channel,batch);
  if(!record||record.id!==batch.hash+':'+row.eventIndex)throw Error('Canonical settlement verification failed');
  result.push(record);
 }
 return result;
}

