import copy
import tempfile
import unittest
from pathlib import Path
import vouchers

class VoucherAccounting(unittest.TestCase):
    def fixture(self):
        return {'schema':1,'genesis':vouchers.GENESIS,'address':'wallet','campaign':'campaign','cutoff':100,'active':True,'activated_at':1,'expires_at':9999999999999,'head':101,'head_hash':'0x'+'b'*64,'checked_at':'2026-11-30T14:00:00+00:00','runtime':1014042,'from':100,'through':101,'through_hash':'0x'+'b'*64,'chain_decimals':18,'events':[],'instruments':[{'id':'0x'+str(i)*64,'source':s,'atomic_unit':'unit','balance_raw':'0'} for i,s in enumerate(['Agent','MinerBlockReward','MinerInferenceFee'],1)]}

    def test_issuance_is_exact_and_independent_of_current_holdings(self):
        with tempfile.TemporaryDirectory() as d:
            v=self.fixture();n=2**100+123
            e={'block':100,'block_hash':'0x'+'a'*64,'event_index':4,'instrument':v['instruments'][2]['id'],'units_raw':str(n)}
            v['events']=[e,copy.deepcopy(e)]
            v['instruments'][0]['balance_raw']='7000000000000000000' # incoming transfer is not earnings
            result=vouchers.apply_batch(v,Path(d))
            self.assertEqual(result['total_earned_raw'],str(n))
            self.assertEqual(result['total_held_raw'],'7000000000000000000')
            self.assertTrue(result['complete'])

    def test_resume_requires_contiguous_chunks_and_preserves_totals(self):
        with tempfile.TemporaryDirectory() as d:
            v=self.fixture();v['head']=105;first=vouchers.apply_batch(v,Path(d));self.assertFalse(first['complete'])
            v.update(from_=102,through=105,head=105);v['from']=v.pop('from_')
            self.assertTrue(vouchers.apply_batch(v,Path(d))['complete'])
            with self.assertRaises(ValueError):vouchers.apply_batch(v,Path(d))
            self.assertEqual(vouchers.checkpoint(Path(d))['through'],'105')

    def test_finalized_history_can_advance_while_rpc_is_not_current(self):
        with tempfile.TemporaryDirectory() as d:
            directory=Path(d)
            v=self.fixture()
            v.update(head=110,rpc_current=False)
            result=vouchers.apply_batch(v,directory)
            self.assertTrue(result['stale'])
            self.assertFalse(result['complete'])
            self.assertEqual(vouchers.checkpoint(directory)['through'],'101')
            v.update({'from':102,'through':110,'rpc_current':True})
            result=vouchers.apply_batch(v,directory)
            self.assertFalse(result['stale'])
            self.assertTrue(result['complete'])

    def test_foreign_identity_and_invalid_events_do_not_advance_checkpoint(self):
        with tempfile.TemporaryDirectory() as d:
            v=self.fixture();vouchers.apply_batch(v,Path(d));v.update(from_=102,through=103,head=103);v['from']=v.pop('from_')
            foreign=copy.deepcopy(v);foreign['address']='other'
            with self.assertRaises(ValueError):vouchers.apply_batch(foreign,Path(d))
            v['events']=[{'block':102,'block_hash':'bad','event_index':0,'instrument':v['instruments'][0]['id'],'units_raw':'3'}]
            with self.assertRaises(ValueError):vouchers.apply_batch(v,Path(d))
            self.assertEqual(vouchers.checkpoint(Path(d))['through'],'101')

    def test_missing_instrument_unit_mismatch_and_amount_overflow_are_refused(self):
        for mutate in [lambda v:v['instruments'].pop(),lambda v:v['instruments'][0].update(atomic_unit='other'),lambda v:v['instruments'][0].update(balance_raw=str(2**128))]:
            with tempfile.TemporaryDirectory() as d:
                v=self.fixture();mutate(v)
                with self.assertRaises(ValueError):vouchers.apply_batch(v,Path(d))

    def test_rolling_earnings_include_the_boundary_and_expire_exact_amounts(self):
        with tempfile.TemporaryDirectory() as d:
            directory=Path(d)
            end=1796710605000
            boundary=end-vouchers.DAY_MS
            block_hash='0x'+'b'*64
            base={'schema':1,'genesis':vouchers.GENESIS,'address':'wallet','campaign':'campaign',
                  'from':100,'through':101,'head':102,'as_of_ms':end,'through_hash':block_hash}
            receipt={'block':101,'block_hash':block_hash}
            batch={**base,'rows':[
                {**receipt,'event_index':0,'at_ms':boundary-1,'paid_raw':'100'},
                {**receipt,'event_index':1,'at_ms':boundary,'paid_raw':str(2**100+123)},
                {**receipt,'event_index':2,'at_ms':boundary+1,'instrument':'id','units_raw':'42'},
            ]}
            self.assertFalse(vouchers.apply_earnings_batch(batch,directory))
            self.assertEqual(vouchers.read_earnings('wallet',directory,end),{'complete':False,'remaining_blocks':1})
            closing={**base,'from':102,'through':102,'through_hash':'0x'+'c'*64,'rows':[]}
            with self.assertRaises(ValueError):
                vouchers.apply_earnings_batch({**closing,'from':103},directory)
            self.assertTrue(vouchers.apply_earnings_batch(closing,directory))
            result=vouchers.read_earnings('wallet',directory,end)
            self.assertEqual((result['flop_raw'],result['voucher_raw']),(str(2**100+123),'42'))
            self.assertTrue(vouchers.read_earnings('wallet',directory,end+120001)['stale'])
            self.assertFalse(vouchers.read_earnings('other',directory,end)['complete'])
            later={**closing,'from':103,'through':103,'head':103,'as_of_ms':end+1}
            self.assertTrue(vouchers.apply_earnings_batch(later,directory))
            result=vouchers.read_earnings('wallet',directory,end+1)
            self.assertEqual((result['flop_raw'],result['voucher_raw']),('0','42'))

if __name__=='__main__':unittest.main()
