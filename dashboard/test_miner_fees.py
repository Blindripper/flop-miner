import copy,json,tempfile,unittest
from pathlib import Path
import miner_fees as fees

ADDRESS='5C4iA2und8WV6mbvTBYupm2eZwtxk3wCYUM2SFHXSyQuapGp'
class FeeLedger(unittest.TestCase):
    def batch(self,start=0,end=2,head_nonce=3):
        return dict(schema=1,network='testnet',genesis=fees.GENESIS,address=ADDRESS,decimals=18,
                    from_nonce=start,to_nonce=end,head_nonce=head_nonce,head=200,head_hash='0x'+'a'*64,checked_at='2026-12-02T18:00:00Z',
                    records=[dict(nonce=n,block=100+n,hash='0x'+'b'*64,index=n,tx='0x'+str(n+1)*64,fee_raw=str(2**90+n),success=n!=1,call='computeChannel.settle',time='2026-12-02T17:00:00Z') for n in range(start,end)])
    def test_partial_exact_totals_resume_and_failed_calls(self):
        with tempfile.TemporaryDirectory() as d:
            path=Path(d);one=fees.apply_batch(self.batch(),path)
            self.assertEqual(one['total_raw'],str(2**91+1));self.assertEqual(one['transactions'],2)
            self.assertEqual(one['failed_transactions'],1);self.assertFalse(one['complete'])
            two=fees.apply_batch(self.batch(2,3),path)
            self.assertTrue(two['complete']);self.assertEqual(two['total_raw'],str(3*2**90+3))
            self.assertEqual(fees.checkpoint(path)['next_nonce'],'3')
            with self.assertRaises(ValueError):fees.apply_batch(self.batch(0,2),path)
            self.assertEqual(fees.read_state(path)['total_raw'],two['total_raw'])
    def test_invalid_or_foreign_batches_cannot_advance(self):
        changes=[lambda x:x.update(genesis='wrong'),lambda x:x['records'].pop(),lambda x:x['records'][0].update(fee_raw='-1'),lambda x:x['records'][1].update(tx=x['records'][0]['tx']),lambda x:x['records'][0].update(block=201)]
        for change in changes:
            with self.subTest(change=change),tempfile.TemporaryDirectory() as d:
                value=self.batch();change(value)
                with self.assertRaises(ValueError):fees.apply_batch(value,Path(d))
                self.assertEqual(fees.checkpoint(Path(d)),{})
        with tempfile.TemporaryDirectory() as d:
            path=Path(d);fees.apply_batch(self.batch(),path);bad=self.batch(2,3);bad['address']='5G1RZNbyfzJCGqW8gtCqcV5MED2PjPgfL9zCdnCgzjhHAdsT'
            with self.assertRaises(ValueError):fees.apply_batch(bad,path)
            self.assertEqual(fees.checkpoint(path)['next_nonce'],'2')
    def test_verified_zero_is_distinct_from_missing_data(self):
        with tempfile.TemporaryDirectory() as d:
            result=fees.apply_batch(self.batch(0,0,0),Path(d))
            self.assertTrue(result['complete']);self.assertEqual(result['total_raw'],'0')
    def test_refund_is_retained_and_open_channel_is_rechecked(self):
        closed='0x'+'c'*64
        pending='0x'+'d'*64
        first=self.batch(0,2,2)
        for row,channel in zip(first['records'],[closed,pending]):
            row.update(association_schema=1,channel=channel,settlement=None)
        first['outcomes']=[dict(id=closed,head=200,block=170,hash='0x'+'e'*64,tx='0x'+'f'*64,state='TimedOutRefunded',paid_raw='0'),
                           dict(id=pending,head=200,state='Expired')]
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)
            initial=fees.apply_batch(first,path)
            refreshed=fees.apply_batch(self.batch(2,2,2),path)
            self.assertEqual(refreshed['channel_outcomes'],initial['channel_outcomes'])
            self.assertEqual(fees.outcome_candidates(refreshed),[pending])
            self.assertEqual(refreshed['total_raw'],str(2**91+1))
            self.assertEqual(refreshed['session_surplus']['gross_raw'],'0')
            self.assertEqual(refreshed['session_surplus']['fees_raw'],str(2**91+1))

    def test_expired_buyer_refunds_are_closed_in_dashboard_without_authorizing_fees(self):
        ids=['0x'+char*64 for char in 'bcdef']
        def channel(i,state,deadline,candidate=True):
            return dict(id=ids[i],state=state,opened=100,deadline=deadline,escrow_raw='28',
                        opened_at_ms=int(fees.time.time()*1000)-(fees.PROGRESS_WINDOW_MS+1000 if i==4 else 0),
                        reserved_until=None,timeout_candidate=candidate)
        batch=self.batch(0,0,0)
        batch['order_progress']=[
            channel(0,'Expired',180),channel(1,'Open',230),channel(2,'Expired',170,False),
            channel(3,'Expired',165),channel(4,'Expired',200)]
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)
            result=fees.apply_batch(batch,path)
            self.assertNotIn(ids[4],{row['id'] for row in fees.read_state(path)['order_progress']['channels']})
            self.assertEqual(result['session_surplus']['expired_channels'],[])
            self.assertEqual({row['id'] for row in result['order_progress']['channels'] if row.get('refund_unfunded')},{ids[0],ids[3]})
            self.assertEqual(result['session_surplus']['gross_raw'],'0')
            self.assertEqual(result['session_surplus']['fees_raw'],'0')
            later={**self.batch(0,0,0),'head':201}
            result=fees.apply_batch(later,path)
            self.assertEqual(result['order_progress']['head'],200)
            self.assertEqual(result['session_surplus']['expired_channels'],[])
            later['order_progress']=[channel(0,'Closed',180)]
            self.assertEqual(fees.apply_batch(later,path)['session_surplus']['expired_channels'],[])

    def test_surplus_counts_third_party_payout_once_and_only_session_costs(self):
        channel='0x'+'c'*64
        first=self.batch(0,2,2)
        first['records'][0].update(association_schema=1,channel=channel,settlement={'paid_raw':'120','gn':'1'})
        first['records'][1].update(association_schema=1,channel=None)
        first['outcomes']=[dict(id=channel,head=200,block=170,hash='0x'+'e'*64,tx='0x'+'f'*64,state='Settled',paid_raw='120')]
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)
            fees.apply_batch(first,path)
            ledger=fees.apply_batch(self.batch(2,2,2),path)['session_surplus']
            self.assertTrue(ledger['complete'])
            self.assertEqual((ledger['gross_raw'],ledger['fees_raw'],ledger['nonce']),('120',str(2**90),2))

    def test_new_period_counts_only_bookings_after_the_finalized_block(self):
        channel='0x'+'c'*64
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)
            anchor=dict(address=ADDRESS,genesis=fees.GENESIS,head=100,hash='0x'+'a'*64,start_at='2026-12-02T22:34:00Z')
            (path/'session-period.json').write_text(json.dumps(anchor))
            first=self.batch(0,1,1)
            first['records'][0].update(association_schema=1,channel=channel,settlement={'paid_raw':'99','gn':'1'})
            before=fees.apply_batch(first,path)
            self.assertEqual((before['reporting_period']['gross_raw'],before['reporting_period']['total_raw']),('0','0'))
            new=self.batch(1,3,3)
            new['records'][0].update(association_schema=1,channel=None)
            new['records'][1].update(association_schema=1,channel='0x'+'d'*64,settlement={'paid_raw':'120','gn':'1'})
            new['outcomes']=[dict(id=channel,head=200,block=100,hash='0x'+'e'*64,tx='0x'+'f'*64,state='Settled',paid_raw='99')]
            result=fees.apply_batch(new,path);period=result['reporting_period']
            self.assertEqual((period['gross_raw'],period['total_raw'],period['transactions']),('120',str(2**91+3),2))
            self.assertEqual(result['session_surplus']['fees_raw'],str(2**90+2))
            self.assertEqual(len(result['records']),3)
    def test_channel_enrichment_never_changes_charged_fees(self):
        with tempfile.TemporaryDirectory() as d:
            path=Path(d);original=self.batch();before=fees.apply_batch(original,path)
            enriched=copy.deepcopy(original);enriched['mode']='enrichment'
            for row in enriched['records']:row.update(association_schema=1,channel='0x'+'c'*64,turn=None,settlement=None)
            result=fees.apply_enrichment(enriched,path)
            self.assertEqual(result['total_raw'],before['total_raw']);self.assertEqual(result['transactions'],2)
            self.assertTrue(result['associations_complete']);self.assertEqual(result['records'][0]['channel'],'0x'+'c'*64)
            bad=copy.deepcopy(enriched);bad['records'][0]['fee_raw']='1'
            with self.assertRaises(ValueError):fees.apply_enrichment(bad,path)
            self.assertEqual(fees.read_state(path)['total_raw'],before['total_raw'])
if __name__=='__main__':unittest.main()
