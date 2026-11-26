import {ApiPromise,HttpProvider} from '@polkadot/api';
const timer=setTimeout(()=>process.exit(124),45000);
const api=await ApiPromise.create({provider:new HttpProvider('https://testnet.flop.network/'),noInitWarn:true});
try{
 const genesis=api.genesisHash.toHex();
 if(genesis!=='0x918abd58fb16306b30ef3886514cfaebffecb4de43e82b6f8ec4795c43cfd800')throw Error('Wrong genesis');
 const hash=await api.rpc.chain.getFinalizedHead(),at=await api.at(hash),header=await api.rpc.chain.getHeader(hash);
 const modelHash=process.argv[3]||'0x263622e42364eb7f21c7442027822c67cb37bb424232eff0803a0e9394e7d087';
 if(!/^0x[0-9a-f]{64}$/.test(modelHash))throw Error('Invalid model hash');
 const queries=Object.keys(at.query.modelRegistry||{});
 const models={};
 for(const q of ['models','allowedDecodePolicies'])if(at.query.modelRegistry?.[q])models[q]=(await at.query.modelRegistry[q](modelHash)).toJSON();
 const address=process.argv[2];
 const miner=address?(await at.query.minerStaking.miners(address)).toJSON():null;
 const cap=address&&at.query.hwCalibration?.benchmarkBurstCaps?(await at.query.hwCalibration.benchmarkBurstCaps(address)).toJSON():null;
 const balance=address?(await at.query.system.account(address)).toJSON():null;
 const entries=address&&at.query.computeChannel?.channels?await at.query.computeChannel.channels.entries():[];
 const channels=entries.map(([key,value])=>({id:key.args.map(x=>x.toString()).join(':'),...value.toJSON()})).filter(x=>x.miner===address || x.minerId===address || x.minerAccount===address);
 const state=x=>{const value=x.status?.type||x.status||x.state;return typeof value==='object'&&value?Object.keys(value)[0]?.toLowerCase():String(value).toLowerCase();};
 const obligations=channels.filter(x=>!['closed','settled','refunded'].includes(state(x))).length;
 const reservations=address?(await at.query.computeChannel.minerCapacityReservations(address)).toJSON():[];
 const forwards=address?(await at.query.computeChannel.forwardChannelsByMiner(address)).toJSON():[];
 const activeReservations=reservations.filter(r=>Number(r.lapsesAt)>header.number.toNumber()).length;
 console.log(JSON.stringify({channels,obligations,activeReservations,forwardChannels:forwards.length,genesis,block:header.number.toNumber(),hash:hash.toHex(),runtime:(await api.rpc.state.getRuntimeVersion(hash)).toJSON(),queries,models,address,miner,cap,balance}));
}finally{await api.disconnect();clearTimeout(timer);}
