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

if __name__=='__main__':unittest.main()
