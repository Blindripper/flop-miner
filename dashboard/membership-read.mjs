// Read only this miner's membership/profile. Channel obligations are deliberately unknown.
import {requireCurrentRpc} from './rpc-readiness.mjs';
import {ApiPromise,HttpProvider} from '@polkadot/api';
const GENESIS='0x918abd58fb16306b30ef3886514cfaebffecb4de43e82b6f8ec4795c43cfd800';
const rpc=process.env.FLOP_READ_RPC;
if(rpc!=='http://host.docker.internal:19944')throw Error('Unapproved private RPC');
const address=process.argv[2],modelHash=process.argv[3];
if(!address||!/^0x[0-9a-f]{64}$/.test(modelHash))throw Error('Invalid membership identity');
const timer=setTimeout(()=>process.exit(124),15000);
const api=await ApiPromise.create({provider:new HttpProvider(rpc),noInitWarn:true});
try{
 if(api.genesisHash.toHex()!==GENESIS)throw Error('Wrong genesis');
 const hash=await api.rpc.chain.getFinalizedHead(),at=await api.at(hash),header=await api.rpc.chain.getHeader(hash);
 const health=await api.rpc.system.health(),best=await api.rpc.chain.getHeader();
 const chainTime=Number((await at.query.timestamp.now()).toString());
 const check=()=>requireCurrentRpc({syncing:health.isSyncing.isTrue,peers:health.peers.toNumber(),best:best.number.toNumber(),finalized:header.number.toNumber(),chainTime});
 check();
 const models={};
 for(const q of ['models','allowedDecodePolicies'])if(at.query.modelRegistry?.[q])models[q]=(await at.query.modelRegistry[q](modelHash)).toJSON();
 const miner=(await at.query.minerStaking.miners(address)).toJSON();
 const cap=at.query.hwCalibration?.benchmarkBurstCaps?(await at.query.hwCalibration.benchmarkBurstCaps(address)).toJSON():null;
 const balance=(await at.query.system.account(address)).toJSON();
 check();
 console.log(JSON.stringify({genesis:GENESIS,address,modelHash,block:header.number.toNumber(),hash:hash.toHex(),chain_time:chainTime,runtime:(await api.rpc.state.getRuntimeVersion(hash)).toJSON(),models,miner,cap,balance,channel_scan_complete:false,channels:null,obligations:null,activeReservations:null,forwardChannels:null}));
}finally{await api.disconnect();clearTimeout(timer);}
