import unittest
import model_economics as economics


class TestEconomics(unittest.TestCase):
    def test_receipts_are_bound_to_model_and_window_and_minutes_not_split(self):
        receipts=[{'model':'a','time':150,'paid_raw':'100','gn':'20'},
            {'model':'b','time':150,'paid_raw':'999','gn':'999'},
            {'model':'a','time':300,'paid_raw':'999','gn':'999'}]
        gpu=[{'minute':120,'worker':60,'observed':60,'energy':2},
             {'minute':240,'worker':30,'observed':60,'energy':4},
             {'minute':60,'worker':60,'observed':60,'energy':999}]
        row=economics.summarize('a',100,300,receipts,gpu)
        self.assertEqual(row['confirmed_paid_raw'],'100')
        self.assertEqual(row['confirmed_gn'],'20')
        self.assertEqual(row['worker_seconds'],90)
        self.assertEqual(row['estimated_worker_gpu_wh'],4)
        self.assertFalse(row['comparable'])

    def test_missing_exposure_cannot_be_a_zero_earning_baseline(self):
        self.assertIsNone(economics.rate(12,0))
        self.assertFalse(economics.summarize('a',0,21600,[],[])['comparable'])

    def test_complete_zero_work_is_distinct_from_missing_or_short_observation(self):
        samples=[{'minute':minute,'worker':60,'observed':60,'energy':1} for minute in range(0,21600,60)]
        current=economics.summarize('a',0,21600,[],samples)
        self.assertTrue(current['comparable']);self.assertTrue(current['verified_zero_work'])
        candidate={'model_hash':'b','comparable':True,'settlements':16,
            'gn_per_worker_hour':'12000','paid_raw_per_worker_hour':'100','gpu_wh_per_million_gn':'12'}
        decision=economics.preference(current,candidate)
        self.assertEqual(decision['candidate'],'b');self.assertIsNone(decision['fee_ratio'])
        for duration in (120,21599):
            short=economics.summarize('a',0,duration,[],samples)
            self.assertFalse(short['verified_zero_work']);self.assertIsNone(economics.preference(short,candidate))
        missing=economics.summarize('a',0,21600,[],samples[:100])
        self.assertFalse(missing['verified_zero_work']);self.assertIsNone(economics.preference(missing,candidate))
        self.assertIsNone(economics.preference(current,{**candidate,'settlements':0}))

    def test_gain_requires_evidence_and_no_conflicting_work_fee_energy_loss(self):
        current={'model_hash':'a','comparable':True,'gn_per_worker_hour':'100',
            'paid_raw_per_worker_hour':'100','gpu_wh_per_million_gn':'10'}
        candidate={**current,'model_hash':'b','gn_per_worker_hour':'130'}
        self.assertEqual(economics.preference(current,candidate)['candidate'],'b')
        for changed in ({'comparable':False},{'gn_per_worker_hour':'124'},
                        {'paid_raw_per_worker_hour':'99'},{'gpu_wh_per_million_gn':'11'},
                        {'gpu_wh_per_million_gn':None}):
            self.assertIsNone(economics.preference(current,{**candidate,**changed}))


if __name__=='__main__':unittest.main()
