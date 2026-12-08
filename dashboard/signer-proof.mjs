// Read-only bounded proof for one exact public signed-attempt identity.
import {pathToFileURL} from 'node:url';
import {requireCurrentRpc} from './rpc-readiness.mjs';
export const GENESIS='0x918abd58fb16306b30ef3886514cfaebffecb4de43e82b6f8ec4795c43cfd800';

export function validate(s){
 if(!s||s.genesis!==GENESIS||typeof s.address!=='string'||!s.address.length)throw Error('Invalid identity');
 for(const key of ['txHash','callHash','checkpointHash','signerAccountId'])if(!/^0x[0-9a-f]{64}$/.test(s[key]))throw Error('Invalid hash');
 for(const key of ['birth','death','nonce'])if(typeof s[key]!=='string'||!/^(0|[1-9][0-9]*)$/.test(s[key]))throw Error('Invalid number');
 const birth=BigInt(s.birth),death=BigInt(s.death);
 if(death<=birth||death-birth>256n)throw Error('Unsupported mortality');
 return s;
}

export async function inspectCandidate(api,s,number,hash){
 const block=await api.rpc.chain.getBlock(hash);
 const matches=block.block.extrinsics.flatMap((tx,index)=>tx.hash.toHex()===s.txHash?[{tx,index}]:[]);
 if(!matches.length)return null;
 if(matches.length!==1)throw Error('Ambiguous signed transaction');
 const {tx,index}=matches[0];
 if(!tx.isSigned||api.registry.createType('AccountId',tx.signer.toString()).toHex()!==s.signerAccountId||
    tx.method.hash.toHex()!==s.callHash||tx.nonce.toString()!==s.nonce||!tx.era.isMortalEra||
    tx.era.asMortalEra.birth(BigInt(s.birth)).toString()!==s.birth||
    tx.era.asMortalEra.death(BigInt(s.birth)).toString()!==s.death)throw Error('Signed identity differs');
 const events=await (await api.at(hash)).query.system.events();
 const outcomes=events.filter(e=>e.phase.isApplyExtrinsic&&e.phase.asApplyExtrinsic.toNumber()===index&&
    e.event.section==='system'&&['ExtrinsicSuccess','ExtrinsicFailed'].includes(e.event.method));
 if(outcomes.length!==1)throw Error('Exact dispatch outcome unavailable');
 if((await api.rpc.chain.getBlockHash(number.toString())).toHex()!==hash)throw Error('History changed');
 return {block:number.toString(),blockHash:hash,
    outcome:outcomes[0].event.method==='ExtrinsicSuccess'?'finalized_success':'finalized_failure'};
}

export async function inspect(api,s){
 validate(s);
 if(api.genesisHash.toHex()!==s.genesis||api.registry.createType('AccountId',s.address).toHex()!==s.signerAccountId||
    (await api.rpc.chain.getBlockHash(0)).toHex()!==s.genesis)throw Error('Chain or signer differs');
 const final=await api.rpc.chain.getFinalizedHead(),header=await api.rpc.chain.getHeader(final);
 const current=await api.at(final),health=await api.rpc.system.health(),best=await api.rpc.chain.getHeader();
 const check=()=>requireCurrentRpc({syncing:health.isSyncing.isTrue,peers:health.peers.toNumber(),
    best:best.number.toNumber(),finalized:header.number.toNumber(),chainTime:Number(currentTime)});
 const currentTime=(await current.query.timestamp.now()).toString();check();
 const finalized=BigInt(header.number.toString()),birth=BigInt(s.birth),death=BigInt(s.death);
 const base={...s,finalizedBlock:finalized.toString(),finalizedHash:final.toHex()};
 if(finalized<birth||(await api.rpc.chain.getBlockHash(s.birth)).toHex()!==s.checkpointHash)throw Error('Checkpoint differs');
 if(finalized<death)return {...base,outcome:'pending'};
 for(let start=birth;start<death;start+=4n){
  const jobs=[];
  for(let n=start;n<death&&n<start+4n;n++)jobs.push((async()=>{
   const hash=(await api.rpc.chain.getBlockHash(n.toString())).toHex();
   return inspectCandidate(api,s,n,hash);
  })());
  const results=await Promise.all(jobs),found=results.filter(Boolean);
  if(found.length>1)throw Error('Ambiguous inclusion');
  if(found.length){check();return {...base,...found[0]};}
 }
 check();return {...base,outcome:'not_found',scanComplete:true};
}

async function main(){
 if(process.env.FLOP_READ_RPC!=='http://host.docker.internal:19944')throw Error('Unapproved RPC');
 const timer=setTimeout(()=>process.exit(124),45000);
 let api;
 try{
  let input='';for await(const chunk of process.stdin){input+=chunk;if(input.length>8192)throw Error('Oversized selector');}
  const selector=validate(JSON.parse(input));
  const {ApiPromise,HttpProvider}=await import('@polkadot/api');
  api=await ApiPromise.create({provider:new HttpProvider(process.env.FLOP_READ_RPC),noInitWarn:true});
  console.log(JSON.stringify(await inspect(api,selector)));
 }finally{if(api)await api.disconnect();clearTimeout(timer);}
}
if(process.argv[1]&&import.meta.url===pathToFileURL(process.argv[1]).href){
 main().catch(()=>{console.error('Finalized transaction proof unavailable; signer remains fenced');process.exitCode=1;});
}
