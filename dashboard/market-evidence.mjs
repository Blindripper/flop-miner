// Pure verification used by the signerless reader; values stay exact beyond 2^53.
export function verifySettlement(row,channel,batch){
 if(!batch||batch.hash!==row.settledBlockHash||!channel||channel.modelHash!==row.modelHash
    ||channel.miner!==row.miner||channel.agent!==row.agent)return null;
 for(let index=0;index<batch.events.length;index++){
  const event=batch.events[index];
  if(event.section!=='computeChannel'||event.method!=='Settled')continue;
  const fields=Object.fromEntries(event.names.map((name,i)=>[name,event.data[i]]));
  if(fields.channel_id!==row.channelId)continue;
  try{
   const paid=BigInt(fields.miner_paid),gn=BigInt(fields.aggregate_gn);
   if(paid<0n||gn<0n||paid>=2n**128n||gn>=2n**128n||paid!==BigInt(row.minerPaid)||gn!==BigInt(row.aggregateGn))continue;
   return {id:batch.hash+':'+index,model:channel.modelHash,channel:row.channelId,block:row.settledBlock,
    block_hash:batch.hash,time:batch.timestamp/1000,paid_raw:paid.toString(),gn:gn.toString(),
    miner:channel.miner,agent:channel.agent,self_trade:channel.agent===channel.miner};
  }catch{continue;}
 }
 return null;
}
