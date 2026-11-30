import {requireCurrentRpc} from './rpc-readiness.mjs';
import {ApiPromise,HttpProvider} from '@polkadot/api';
// Bound RPC fan-out while checking the complete finalized map, including old open channels.
async function readMinerChannels(storage,address,pageSize=256){
 const channels=[];let startKey;
 for(;;){
  const entries=await storage.entriesPaged({args:[],pageSize,startKey});
  if(!Array.isArray(entries)||entries.length>pageSize)throw Error('Invalid channel page');
  for(const [key,value] of entries){
   const hex=key.toHex();
   if(!/^0x[0-9a-f]+$/.test(hex)||(startKey&&hex<=startKey))throw Error('Channel pagination did not advance');
   if(key.args.length!==1)throw Error('Invalid channel key');
   const info=value.toJSON();
   if(!info||typeof info!=='object'||Array.isArray(info))throw Error('Channel state unavailable');
   if(info.miner===address||info.minerId===address||info.minerAccount===address){
    channels.push({id:key.args[0].toString(),...info});
   }
   startKey=hex;
  }
  if(entries.length<pageSize)return channels;
 }
}
const timer=setTimeout(()=>process.exit(124),45000);
const rpc=process.env.FLOP_READ_RPC;
if(rpc!=='http://host.docker.internal:19944')throw Error('Unapproved private RPC');
const api=await ApiPromise.create({provider:new HttpProvider(rpc),noInitWarn:true});
try{
 const genesis=api.genesisHash.toHex();
 if(genesis!=='0x918abd58fb16306b30ef3886514cfaebffecb4de43e82b6f8ec4795c43cfd800')throw Error('Wrong genesis');
 const hash=await api.rpc.chain.getFinalizedHead(),at=await api.at(hash),header=await api.rpc.chain.getHeader(hash);
 const health=await api.rpc.system.health(),best=await api.rpc.chain.getHeader();
 const chainTime=Number((await at.query.timestamp.now()).toString());
 requireCurrentRpc({syncing:health.isSyncing.isTrue,peers:health.peers.toNumber(),best:best.number.toNumber(),finalized:header.number.toNumber(),chainTime});
 const modelHash=process.argv[3]||'0x263622e42364eb7f21c7442027822c67cb37bb424232eff0803a0e9394e7d087';
 if(!/^0x[0-9a-f]{64}$/.test(modelHash))throw Error('Invalid model hash');
 const queries=Object.keys(at.query.modelRegistry||{});
 const models={};
 for(const q of ['models','allowedDecodePolicies'])if(at.query.modelRegistry?.[q])models[q]=(await at.query.modelRegistry[q](modelHash)).toJSON();
 const address=process.argv[2];
 const miner=address?(await at.query.minerStaking.miners(address)).toJSON():null;
 const cap=address&&at.query.hwCalibration?.benchmarkBurstCaps?(await at.query.hwCalibration.benchmarkBurstCaps(address)).toJSON():null;
 const balance=address?(await at.query.system.account(address)).toJSON():null;
 const channels=address?await readMinerChannels(at.query.computeChannel.channels,address):[];
 const state=x=>{const value=x.status?.type||x.status||x.state;return typeof value==='object'&&value?Object.keys(value)[0]?.toLowerCase():String(value).toLowerCase();};
 const obligations=channels.filter(x=>!['closed','settled','refunded'].includes(state(x))).length;
 const reservations=address?(await at.query.computeChannel.minerCapacityReservations(address)).toJSON():[];
 const forwards=address?(await at.query.computeChannel.forwardChannelsByMiner(address)).toJSON():[];
 const activeReservations=reservations.filter(r=>Number(r.lapsesAt)>header.number.toNumber()).length;
 console.log(JSON.stringify({channels,obligations,activeReservations,forwardChannels:forwards.length,genesis,block:header.number.toNumber(),hash:hash.toHex(),runtime:(await api.rpc.state.getRuntimeVersion(hash)).toJSON(),queries,models,address,miner,cap,balance}));
}finally{await api.disconnect();clearTimeout(timer);}
