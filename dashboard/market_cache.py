"""Atomic rolling canonical settlement cache; limits apply per batch, never per day."""
import json,math,os,re,sqlite3
from pathlib import Path

SCHEMA=1
HASH=re.compile(r'^0x[0-9a-f]{64}$')
MAX_BLOCKS=2048
WINDOW=86400

def integer(value):
    return isinstance(value,int) and not isinstance(value,bool) and value>=0

class MarketCache:
    def __init__(self,path,genesis):
        self.path=Path(path);self.genesis=genesis
        self.path.parent.mkdir(parents=True,exist_ok=True)
        self.db=sqlite3.connect(self.path,timeout=10)
        os.chmod(self.path,0o600)
        self.db.execute('PRAGMA journal_mode=DELETE')
        self.db.execute('CREATE TABLE IF NOT EXISTS metadata (id INTEGER PRIMARY KEY CHECK(id=1), body TEXT NOT NULL)')
        self.db.execute('CREATE TABLE IF NOT EXISTS receipts (id TEXT PRIMARY KEY, time REAL NOT NULL, body TEXT NOT NULL)')
        self.db.execute('CREATE INDEX IF NOT EXISTS receipts_time ON receipts(time)')
        self.db.commit()
        try:self.checkpoint()  # Foreign/incompatible files are refused, not reset.
        except Exception:
            self.db.close()
            raise
    def close(self):self.db.close()
    def checkpoint(self):
        row=self.db.execute('SELECT body FROM metadata WHERE id=1').fetchone()
        if not row:return None
        value=json.loads(row[0])
        if (value.get('schema')!=SCHEMA or value.get('genesis')!=self.genesis
            or not integer(value.get('through')) or not HASH.fullmatch(str(value.get('hash','')))
            or not integer(value.get('coverage_start')) or not 1<=value['coverage_start']<=value['through']
            or not isinstance(value.get('coverage_start_time'),(int,float))
            or not math.isfinite(value['coverage_start_time'])):
            raise ValueError('Incompatible market checkpoint')
        return value
    def accept(self,chain,now):
        with self.db:
            self.db.execute('BEGIN IMMEDIATE')
            return self._accept(chain,now)
    def _accept(self,chain,now):
        scan=chain.get('scan') or {};previous=self.checkpoint()
        start,end,head=scan.get('from'),scan.get('to'),chain.get('block')
        if (chain.get('network')!='testnet' or chain.get('genesis')!=self.genesis
            or chain.get('rejected')!=0 or not all(integer(n) for n in (start,end,head))
            or start<1 or end<start or end-start+1>MAX_BLOCKS or end>head
            or not HASH.fullmatch(str(scan.get('hash','')))
            or not isinstance(chain.get('chain_time'),(int,float))
            or not math.isfinite(chain['chain_time']) or abs(now-chain['chain_time'])>180):
            raise ValueError('Invalid canonical market batch')
        if previous:
            if (start!=previous['through']+1 or scan.get('previous_hash')!=previous['hash']
                or scan.get('coverage_start')!=previous['coverage_start']
                or scan.get('coverage_start_time')!=previous['coverage_start_time']):
                raise ValueError('Non-contiguous market batch')
            coverage_start=previous['coverage_start'];coverage_time=previous['coverage_start_time']
        else:
            coverage_start=scan.get('coverage_start');coverage_time=scan.get('coverage_start_time')
            if (coverage_start!=start or not isinstance(coverage_time,(int,float))
                or not math.isfinite(coverage_time) or (start!=1 and coverage_time>now-WINDOW)):
                raise ValueError('Initial market scan does not cover window')
        records=chain.get('records')
        if not isinstance(records,list):raise ValueError('Missing records')
        seen=set()
        for row in records:
            stamp=row.get('time')
            if (not integer(row.get('block')) or not start<=row['block']<=end
                or not HASH.fullmatch(str(row.get('block_hash','')))
                or not HASH.fullmatch(str(row.get('model','')))
                or not HASH.fullmatch(str(row.get('channel','')))
                or not re.fullmatch(re.escape(row['block_hash'])+r':\d+',str(row.get('id','')))
                or row['id'] in seen or not isinstance(stamp,(int,float))
                or not math.isfinite(stamp) or stamp<coverage_time or stamp>chain['chain_time']+15
                or not isinstance(row.get('agent'),str) or not row['agent']
                or not isinstance(row.get('miner'),str) or not row['miner']
                or row.get('self_trade')!=(row['agent']==row['miner'])):
                raise ValueError('Invalid cached receipt')
            for name in ('gn','paid_raw'):
                text=row.get(name)
                if not isinstance(text,str) or not text.isascii() or not text.isdecimal() or int(text)>=2**128:
                    raise ValueError('Invalid exact amount')
            seen.add(row['id'])
        checkpoint={'schema':SCHEMA,'genesis':self.genesis,'through':end,'hash':scan['hash'],
                    'coverage_start':coverage_start,'coverage_start_time':coverage_time}
        with self.db:
            for row in records:
                self.db.execute('INSERT INTO receipts VALUES (?,?,?)',(row['id'],row['time'],json.dumps(row,separators=(',',':'))))
            self.db.execute('INSERT OR REPLACE INTO metadata VALUES (1,?)',(json.dumps(checkpoint),))
            self.db.execute('DELETE FROM receipts WHERE time<?',(now-WINDOW,))
        return self.snapshot(head,now)
    def snapshot(self,head,now):
        checkpoint=self.checkpoint()
        rows=[json.loads(row[0]) for row in self.db.execute('SELECT body FROM receipts WHERE time>=? AND time<=? ORDER BY time,id',(now-WINDOW,now))]
        return {'records':rows,'complete':bool(checkpoint and checkpoint['through']>=head),
                'coverage':{'mode':'canonical_blocks','through_block':checkpoint['through'] if checkpoint else None,
                            'target_block':head,'remaining_blocks':max(0,head-checkpoint['through']) if checkpoint else None,
                            'cached_receipts':len(rows)}}

