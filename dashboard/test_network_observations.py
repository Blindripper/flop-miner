import unittest
import network_observations as n

class Observations(unittest.TestCase):
    def test_network_own_status_is_annotated_not_treated_as_profit(self):
        d={'network':'testnet','at':'2026-12-01T19:00:00Z','miners':[{'address':'own','successRate24h':.68,'status':'not-acking','settled24h':67}]}
        r=n.summarize('trackingport',d,'own',1796152800)
        self.assertTrue(r['own_listed']);self.assertTrue(r['self_reported'])
        self.assertEqual(r['own']['success_rate_24h'],.68);self.assertFalse(r['fresh'])
        self.assertNotIn('profitable',r)

    def test_fleet_absence_is_not_a_missing_registration(self):
        r=n.summarize('mintfleet',{'network':'flop-testnet','updatedAt':'2026-12-01T19:00:00Z','data':[{'miner':'other','minEscrowFlop':'6.8'}]},'own',1796151600)
        self.assertIsNone(r['own_listed']);self.assertEqual(r['minimum_escrow_range_flop'],[6.8,6.8])

    def test_empty_stale_and_wrong_network_do_not_claim_health(self):
        self.assertEqual(n.summarize('flopmesh',{'data':[]},'own')['rows'],0)
        self.assertFalse(n.summarize('flopmesh',{'data':[]},'own')['fresh'])
        with self.assertRaises(ValueError):n.summarize('trackingport',{'network':'devnet','miners':[]},'own')
        self.assertIsNone(n.number('NaN'));self.assertIsNone(n.number(True));self.assertIsNone(n.number('-1'))

if __name__=='__main__':unittest.main()
