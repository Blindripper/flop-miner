'use strict';
function unsigned(value){
 if(typeof value==='number'&&!Number.isSafeInteger(value))throw Error('Unsafe voucher integer');
 const s=String(value);if(!/^(?:0|[1-9][0-9]*|0x[0-9a-fA-F]+)$/.test(s))throw Error('Invalid voucher amount');
 const n=BigInt(s);if(n<0n||n>=(1n<<128n))throw Error('Voucher amount outside u128');return n.toString();
}
function issuedForAccount(section,method,values,account,instruments){
 if(section!=='ledger'||method!=='Issued')return null;
 if(!Array.isArray(values)||values.length!==3)throw Error('Voucher event schema changed');
 if(values[1]!==account||!instruments.has(values[0]))return null;
 return {instrument:values[0],units_raw:unsigned(values[2])};
}
function voucherEventRegistry(view){
 const fields=view.events.ledger?.Issued?.meta.fields;
 const expected=[['instrument','H256'],['beneficiary','AccountId32'],['units','u128']];
 if(fields?.length!==expected.length||expected.some(([name,type],index)=>{
  const field=fields[index];
  return field.name.unwrapOrDefault().toString()!==name||view.registry.lookup.getTypeDef(field.type).type!==type;
 }))throw Error('Voucher event schema changed');
 return view.registry;
}
const PAYOUT_EVENTS={ComputeChannel:['Settled','UnrecoverableTranscriptVoided'],BlockRewards:['MinerRewarded'],Ledger:['Issued']};
function earningsEventSignatures(registry){
 // SCALE starts each runtime event with a pallet byte and variant byte.
 const account=[],sessions=[];
 for(const pallet of registry.metadata.pallets){
  const section=pallet.name.toString(),methods=PAYOUT_EVENTS[section];
  if(!methods||pallet.events.isNone)continue;
  const variants=registry.lookup.getSiType(pallet.events.unwrap().type).def.asVariant.variants;
  for(const variant of variants){
   if(!methods.includes(variant.name.toString()))continue;
   const signature=Buffer.from([pallet.index.toNumber(),variant.index.toNumber()]);
   if(section==='ComputeChannel'){
    const channel=variant.fields[0];
    if(channel.name.unwrapOrDefault().toString()!=='channel_id'||registry.lookup.getTypeDef(channel.type).type!=='H256')throw Error('Miner payout channel schema changed');
    sessions.push(signature);
   }else{
    const recipient=variant.fields.find(field=>field.name.unwrapOrDefault().toString()===(section==='Ledger'?'beneficiary':'miner'));
    if(!recipient||registry.lookup.getTypeDef(recipient.type).type!=='AccountId32')throw Error('Earnings recipient schema changed');
    account.push(signature);
   }
  }
 }
 if(!account.length||!sessions.length)throw Error('Missing earnings event signatures');
 return {account,sessions};
}
function minerPayout(event,account,registry){
 const {section,method}=event;
 const blockReward=section==='blockRewards'&&method==='MinerRewarded';
 const session=section==='computeChannel'&&['Settled','UnrecoverableTranscriptVoided'].includes(method);
 if(!blockReward&&!session)return null;
 const names=event.meta.fields.map(field=>field.name.unwrapOrDefault().toString());
 const types=event.meta.fields.map(field=>registry.lookup.getTypeDef(field.type).type);
 const recipient=names.indexOf(blockReward?'miner':'channel_id'),amount=names.indexOf(blockReward?'amount':'miner_paid');
 if(types[recipient]!== (blockReward?'AccountId32':'H256')||types[amount]!=='u128')throw Error('Miner payout event schema changed');
 if(blockReward&&!event.data[recipient].eq(account))return null;
 const paid_raw=unsigned(event.data[amount].toString());
 if(paid_raw==='0')return null;
 return blockReward?{paid_raw}:{channel:event.data[recipient].toHex(),paid_raw};
}
module.exports={unsigned,issuedForAccount,voucherEventRegistry,earningsEventSignatures,minerPayout};
