import copy,json,tempfile,unittest
from pathlib import Path
from market_cache import MarketCache,MAX_BLOCKS
import miner_runtime as runtime
from model_market import aggregate

NOW=1795786000
H='0x'+'a'*64
G=runtime.GENESIS
def batch(start=1,end=1,head=1,records=None,previous=None):
 return {'network':'testnet','genesis':G,'block':head,'chain_time':NOW,'rejected':0,'records':records or [],
  'scan':{'from':start,'to':end,'hash':H,'previous_hash':previous,'coverage_start':1,'coverage_start_time':NOW-86401}}
def record(index=0,block=1,stamp=NOW-10):
 return {'id':H+':'+str(index),'block_hash':H,'block':block,'model':H,'channel':'0x'+format(index,'064x'),
  'time':stamp,'paid_raw':str(2**127+index),'gn':'123','miner':'miner','agent':'buyer','self_trade':False}

class TestMarketCache(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
  self.path=Path(self.tmp.name)/'cache.sqlite3'
  self.cache=MarketCache(self.path,G);self.addCleanup(lambda:self.cache.close())
 def test_more_than_5000_receipts_remain_complete_and_exact(self):
  rows=[record(i) for i in range(6001)]
  result=self.cache.accept(batch(records=rows),NOW)
  self.assertTrue(result['complete']);self.assertEqual(len(result['records']),6001)
  total=aggregate(result['records'],[{'hash':H}],now=NOW)[H]['24h']
  self.assertEqual(total['settlements'],6001)
  self.assertEqual(int(total['paid_raw']),sum(2**127+i for i in range(6001)))
 def test_resume_after_reopen_and_partial_coverage(self):
  first=self.cache.accept(batch(end=5,head=10),NOW)
  self.assertFalse(first['complete']);self.assertEqual(first['coverage']['remaining_blocks'],5)
  other=MarketCache(self.path,G)
  try:
   self.assertEqual(other.checkpoint()['through'],5)
   result=other.accept(batch(start=6,end=10,head=10,previous=H),NOW)
   self.assertTrue(result['complete'])
  finally:other.close()
 def test_gap_overlap_foreign_genesis_and_checkpoint_fork_are_refused(self):
  self.cache.accept(batch(),NOW)
  variants=[batch(start=3,end=3,head=3,previous=H),
            batch(start=1,end=2,head=2,previous=H),
            batch(start=2,end=2,head=2,previous='0x'+'b'*64),
            {**batch(start=2,end=2,head=2,previous=H),'genesis':'other'}]
  for value in variants:
   with self.assertRaises(ValueError):self.cache.accept(value,NOW)
   self.assertEqual(self.cache.checkpoint()['through'],1)
 def test_failed_batch_never_advances_checkpoint_or_keeps_partial_records(self):
  self.cache.accept(batch(records=[record()]),NOW)
  bad=batch(start=2,end=2,head=2,previous=H,records=[record(index=2,block=2),record(index=2,block=2)])
  with self.assertRaises(ValueError):self.cache.accept(bad,NOW)
  self.assertEqual(self.cache.checkpoint()['through'],1)
  self.assertEqual(len(self.cache.snapshot(1,NOW)['records']),1)
 def test_24_hour_pruning_has_no_row_ceiling(self):
  self.cache.accept(batch(records=[record(0,stamp=NOW-86390),record(1)]),NOW)
  self.cache.accept(batch(start=2,end=2,head=2,previous=H),NOW+20)
  self.assertEqual([r['id'] for r in self.cache.snapshot(2,NOW+20)['records']],[H+':1'])
 def test_unknown_history_stale_head_bad_amount_and_rejections_are_refused(self):
  values=[batch(start=10,end=10,head=10),{**batch(),'chain_time':NOW-181},{**batch(),'rejected':1},
          batch(end=MAX_BLOCKS+1,head=MAX_BLOCKS+1)]
  bad=record();bad['paid_raw']=str(2**128);values.append(batch(records=[bad]))
  for value in values:
   with self.assertRaises(ValueError):self.cache.accept(value,NOW)
   self.assertIsNone(self.cache.checkpoint())
 def test_foreign_cache_is_preserved_and_rejected(self):
  self.cache.accept(batch(),NOW)
  with self.assertRaises(ValueError):MarketCache(self.path,'wrong')
  self.assertEqual(self.cache.checkpoint()['genesis'],G)

if __name__=='__main__':unittest.main()

