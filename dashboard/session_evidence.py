"""Read authenticated local session metadata; never return keys, signatures or content."""
import datetime as dt
import json
from pathlib import Path
import threading,time

GENESIS='0x918abd58fb16306b30ef3886514cfaebffecb4de43e82b6f8ec4795c43cfd800'
LAST_ATTEMPT=0
LOCK=threading.Lock()
SCRIPT=r'''
const fs=require('node:fs'),crypto=require('node:crypto'),path=require('node:path');
const root=process.env.SESSION_AUDIT_EVIDENCE_DIR;
const key=Buffer.from(fs.readFileSync(process.env.SESSION_AUDIT_EVIDENCE_KEY_FILE,'utf8').trim().replace(/^0x/,''),'hex');
if(key.length!==32)throw Error('Invalid audit key');
const hex=v=>Buffer.isBuffer(v)?'0x'+v.toString('hex'):typeof v==='string'?v.toLowerCase():'';
const unsigned=v=>{const s=String(v);if(!/^(0|[1-9][0-9]*)$/.test(s)||BigInt(s)>=2n**128n)throw Error('Invalid work amount');return s;};
let bytes=0;const sessions=new Map();
function read(name){
 const file=path.join(root,name),stat=fs.statSync(file);bytes+=stat.size;
 if(stat.size>8_000_000||bytes>96_000_000)throw Error('Session metadata bound exceeded');
 const raw=fs.readFileSync(file);if(raw[0]!==1||raw.length<29)throw Error('Invalid record');
 const d=crypto.createDecipheriv('aes-256-gcm',key,raw.subarray(1,13));d.setAAD(Buffer.from('FLOP/AUDIT_HANDOFF/V1/'+name));d.setAuthTag(raw.subarray(13,29));
 const value=JSON.parse(Buffer.concat([d.update(raw.subarray(29)),d.final()]).toString(),(_k,v)=>v&&typeof v==='object'&&Object.keys(v).length===1?(typeof v.bigint==='string'?BigInt(v.bigint):typeof v.bytes==='string'?Buffer.from(v.bytes.replace(/^0x/,''),'hex'):v):v);
 return {value,recorded_at:new Date(stat.mtimeMs).toISOString()};
}
function turn(session,receipt,recorded_at){
 const index=Number(receipt.turnIndex);if(!Number.isSafeInteger(index)||index<0||index>=2**32)throw Error('Invalid turn');
 const gn=unsigned(receipt.gN),prior=session.turns.get(index);
 if(prior&&prior.gn!==gn)throw Error('Conflicting session turn');
 // Receipt millisecond counters are monotonic, not calendar timestamps.
 session.turns.set(index,{turn:index,gn,acked:!!receipt.agentAck||!!prior?.acked,toploc:!!receipt.toplocCommitmentHash&&hex(receipt.toplocCommitmentHash)!=='0x'+'00'.repeat(32),recorded_at:prior&&prior.recorded_at<recorded_at?prior.recorded_at:recorded_at});
}
try{
 const names=fs.readdirSync(root).filter(n=>/^[a-f0-9]{64}\.(?:checkpoint|retired|turn-\d+-.*)$/.test(n)).sort();
 if(names.length>4096)throw Error('Too many session records');
 for(const name of names){
  const {value:v,recorded_at}=read(name),channel='0x'+name.slice(0,64);
  if(name.endsWith('.retired')){if(v.minerAddress!==process.argv[2])throw Error('Retirement miner mismatch');}
  else if(hex(v.channelId)!==channel)throw Error('Session identity mismatch');
  if(!sessions.has(channel))sessions.set(channel,{channel,turns:new Map(),checkpoint:null,retired:false});
  const session=sessions.get(channel);
  if(name.includes('.turn-')&&v.turn)turn(session,v.turn,recorded_at);
  if(name.endsWith('.checkpoint')){
   for(const r of v.turns||[])turn(session,r,recorded_at);
   const c=v.checkpoint;
   if(c){const through=Number(c.throughTurn);if(!Number.isSafeInteger(through)||through<0)throw Error('Invalid checkpoint');session.checkpoint={through_turn:through,gn:unsigned(c.aggregateGn),recorded_at};}
  }
  if(name.endsWith('.retired'))session.retired=true;
 }
 const rows=[...sessions.values()].map(s=>({...s,turns:[...s.turns.values()].sort((a,b)=>a.turn-b.turn)}));
 console.log(JSON.stringify({schema:1,network:'testnet',genesis:process.argv[1],address:process.argv[2],checked_at:new Date().toISOString(),available:true,source:'authenticated_local_session_records',sessions:rows}));
}finally{key.fill(0);}
'''

def read(path,address):
    try:
        value=json.loads(Path(path).read_text(encoding='utf-8'))
        if value.get('genesis')!=GENESIS or value.get('address')!=address:return {}
        return value
    except (OSError,ValueError):return {}

def refresh(run,path,address):
    global LAST_ATTEMPT
    if time.monotonic()-LAST_ATTEMPT<15:return
    with LOCK:
        if time.monotonic()-LAST_ATTEMPT<15:return
        LAST_ATTEMPT=time.monotonic()
        try:
            result=run(['docker','exec','flop-testnet-01-worker-1','node','-e',SCRIPT,GENESIS,address],timeout=12)
            value=json.loads(result['output']) if result.get('ok') else {}
            if value.get('source')!='authenticated_local_session_records' or value.get('genesis')!=GENESIS or value.get('address')!=address or not isinstance(value.get('sessions'),list):raise ValueError('Session records unavailable')
            target=Path(path);temp=target.with_suffix('.next.json');temp.write_text(json.dumps(value),encoding='utf-8');temp.chmod(0o600);temp.replace(target)
        except (OSError,ValueError,TypeError):pass  # Historical records remain explicitly dated.
