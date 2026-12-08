'use strict';
// Nonce-guided historical lookup. Every included fee must have a finalized event
// tied to the same signed miner extrinsic; failed calls are included as well.
async function locateBlocks(readNonce,head,headNonce,from,to){
 const cache=new Map([[0,0],[head,headNonce]]),blocks=new Set();
 async function nonce(n){if(!cache.has(n))cache.set(n,await readNonce(n));return cache.get(n);}
 async function visit(lo,ln,hi,hn){
  if(ln>=to||hn<=from||ln===hn)return;
  if(hi-lo===1){blocks.add(hi);return;}
  const mid=Math.floor((lo+hi)/2),mn=await nonce(mid);
  if(!Number.isSafeInteger(mn)||mn<ln||mn>hn)throw Error('Non-monotonic account history');
  await Promise.all([visit(lo,ln,mid,mn),visit(mid,mn,hi,hn)]);
 }
 if(![head,headNonce,from,to].every(Number.isSafeInteger)||head<1||from<0||to<from||to>headNonce||to-from>64)throw Error('Invalid bounded nonce range');
 await visit(0,0,head,headNonce);
 return [...blocks].sort((a,b)=>a-b);
}
function exactUnsigned(value){if(typeof value!=='string'||!/^(0|[1-9][0-9]*)$/.test(value)||BigInt(value)>=2n**128n)throw Error('Invalid exact fee');return BigInt(value);}
function validateRecords(records,from,to){
 if(!Array.isArray(records)||records.length!==to-from)throw Error('Incomplete fee history');
 const sorted=[...records].sort((a,b)=>a.nonce-b.nonce),seen=new Set();
 for(let i=0;i<sorted.length;i++){
  const r=sorted[i];if(r.nonce!==from+i||!Number.isSafeInteger(r.block)||r.block<1||!Number.isSafeInteger(r.index)||r.index<0||!/^0x[0-9a-f]{64}$/.test(r.hash)||!/^0x[0-9a-f]{64}$/.test(r.tx)||seen.has(r.tx)||typeof r.success!=='boolean')throw Error('Invalid fee evidence');
  exactUnsigned(r.fee_raw);seen.add(r.tx);
 }
 return sorted;
}
function channelBinding(method){
 if(method.section!=='computeChannel')return {association_schema:1,channel:null,turn:null};
 const fields=method.meta.args.map(a=>a.name.toString().replace(/_/g,'').toLowerCase());
 const index=fields.indexOf('channelid');let channel=null,turn=null;
 if(index>=0){const value=method.args[index]?.toHex();if(!/^0x[0-9a-f]{64}$/.test(value))throw Error('Invalid channel argument');channel=value;}
 const ti=fields.indexOf('turnindex');
 if(ti>=0){const value=Number(method.args[ti].toString());if(Number.isSafeInteger(value)&&value>=0&&value<2**32)turn=value;}
 return {association_schema:1,channel,turn};
}
module.exports={locateBlocks,validateRecords,exactUnsigned,channelBinding};
