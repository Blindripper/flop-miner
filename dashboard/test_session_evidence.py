import json,os,subprocess,tempfile,unittest
from pathlib import Path
import session_evidence as evidence

ADDRESS='5C4iA2und8WV6mbvTBYupm2eZwtxk3wCYUM2SFHXSyQuapGp'
CREATE=r'''
const fs=require('node:fs'),crypto=require('node:crypto'),path=require('node:path'),root=process.argv[1],address=process.argv[2];
const stem='a'.repeat(64),key=Buffer.alloc(32,17);fs.writeFileSync(path.join(root,'key'),key.toString('hex'));
function save(suffix,value){const name=stem+'.'+suffix,iv=crypto.randomBytes(12),c=crypto.createCipheriv('aes-256-gcm',key,iv);c.setAAD(Buffer.from('FLOP/AUDIT_HANDOFF/V1/'+name));const raw=Buffer.concat([c.update(JSON.stringify(value)),c.final()]);fs.writeFileSync(path.join(root,name),Buffer.concat([Buffer.from([1]),iv,c.getAuthTag(),raw]));}
const channelId={bytes:'aa'.repeat(32)},turn={turnIndex:0,gN:{bigint:'99'},minerRecvMs:1234,minerDoneMs:1500,toplocCommitmentHash:{bytes:'bb'.repeat(32)},enclaveSig:'PRIVATE_SIGNATURE'};
save('turn-0-proof',{channelId,turn,input:'PRIVATE_PROMPT',agentKey:'PRIVATE_KEY'});
save('checkpoint',{channelId,turns:[{...turn,agentAck:{signature:'PRIVATE_ACK'}}],checkpoint:{throughTurn:0,aggregateGn:{bigint:'99'},agentReceiptSig:'PRIVATE_SIGNATURE'}});
save('retired',{version:1,minerAddress:address,snapshot:{input:'PRIVATE_PROMPT'}});
'''
class SessionEvidence(unittest.TestCase):
    def test_authenticated_metadata_is_exact_and_never_exposes_content(self):
        with tempfile.TemporaryDirectory() as d:
            subprocess.run(['node','-e',CREATE,d,ADDRESS],check=True,capture_output=True,text=True)
            env={**os.environ,'SESSION_AUDIT_EVIDENCE_DIR':d,'SESSION_AUDIT_EVIDENCE_KEY_FILE':str(Path(d)/'key')}
            p=subprocess.run(['node','-e',evidence.SCRIPT,evidence.GENESIS,ADDRESS],env=env,capture_output=True,text=True,check=True)
            data=json.loads(p.stdout);self.assertEqual(len(data['sessions']),1);s=data['sessions'][0]
            self.assertTrue(s['retired']);self.assertTrue(s['turns'][0]['acked']);self.assertEqual(s['turns'][0]['gn'],'99')
            self.assertEqual(s['checkpoint']['through_turn'],0);self.assertNotIn('1970',s['turns'][0]['recorded_at'])
            for text in ['PRIVATE_PROMPT','PRIVATE_KEY','PRIVATE_ACK','PRIVATE_SIGNATURE','minerRecvMs','minerDoneMs']:self.assertNotIn(text,p.stdout)
            bad=Path(d)/('a'*64+'.checkpoint');raw=bytearray(bad.read_bytes());raw[-1]^=1;bad.write_bytes(raw)
            failed=subprocess.run(['node','-e',evidence.SCRIPT,evidence.GENESIS,ADDRESS],env=env,capture_output=True,text=True)
            self.assertNotEqual(failed.returncode,0);self.assertEqual(failed.stdout,'')
if __name__=='__main__':unittest.main()
