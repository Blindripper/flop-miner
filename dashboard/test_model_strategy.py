from copy import deepcopy
import unittest
from unittest.mock import patch
import miner_runtime as runtime
import model_strategy as strategy

NOW=1795722000


def fixture():
    def model(h,active,gn):
        return {'hash':h,'name':h,'active':active,'status':'Verified','gpu_support':'qualified','policy_published':True,
                'providers':2,'epoch_price_raw':'20000000000','demand':{'24h':{'settlements':8,'gn':str(gn)},'buyers':4,'sellers':2,'median_price_raw':'999999999999999'}}
    return {'network':'testnet','genesis':runtime.GENESIS,'checked_epoch':NOW,'complete_24h':True,
            'accepted_cap':'200','gateway_healthy':True,'models':[model('a',True,100000),model('b',False,200000)]}


class TestModelStrategy(unittest.TestCase):
    def setUp(self):
        self.settings={**strategy.DEFAULT,'enabled':True}
        self.read=patch.object(runtime,'read_json',return_value={});self.read.start();self.addCleanup(self.read.stop)

    def test_disabled_stale_partial_or_uncalibrated_cannot_switch(self):
        variants=[{'checked_epoch':NOW-901},{'complete_24h':False},{'accepted_cap':None},{'gateway_healthy':False},{'genesis':'wrong'}]
        for fields in variants:
            self.assertNotEqual(strategy.assess({**fixture(),**fields},self.settings,now=NOW)['state'],'eligible')
        self.assertEqual(strategy.assess(fixture(),strategy.DEFAULT,now=NOW)['state'],'off')

    def test_scheduled_economics_cannot_use_optimistic_market_switching(self):
        result=strategy.assess(fixture(),{**self.settings,'controller':'economics'},now=NOW)
        self.assertEqual(result['state'],'scheduled')
        self.assertIsNone(result['candidate'])

    def test_unqualified_or_thin_market_cannot_trigger(self):
        for field,value in [('gpu_support','unqualified'),('status','Pending'),('policy_published',False)]:
            data=fixture();data['models'][1][field]=value
            self.assertNotEqual(strategy.assess(data,self.settings,now=NOW)['state'],'eligible')
            self.assertNotIn('b',strategy.assess(data,self.settings,now=NOW)['scores'])
        data=fixture();data['models'][1]['demand']['buyers']=2
        self.assertNotIn('b',strategy.assess(data,self.settings,now=NOW)['scores'])

    def test_distinct_snapshots_required_and_fee_is_capped(self):
        data=fixture();result={}
        for index in range(3):
            data['checked_epoch']=NOW+index*300
            result=strategy.assess(data,self.settings,result,now=NOW+index*300)
            same=strategy.assess(data,self.settings,result,now=NOW+index*300)
            self.assertEqual(same['streak'],result['streak'])
        self.assertEqual(result['state'],'eligible')
        self.assertEqual(result['candidate'],'b')
        # An anomalously high historical fee cannot inflate the scenario beyond registry price.
        self.assertLess(float(result['scores']['b']),1)

    def test_small_gain_or_cooldown_prevents_switch(self):
        data=fixture();data['models'][1]['demand']['24h']['gn']='110000'
        self.assertNotEqual(strategy.assess(data,self.settings,now=NOW)['state'],'eligible')
        with patch.object(runtime,'read_json',return_value={'at':NOW-100}):
            self.assertEqual(strategy.assess(fixture(),self.settings,now=NOW)['state'],'cooldown')


if __name__=='__main__':unittest.main()
