from copy import deepcopy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import model_market as market
import miner_runtime as runtime

H='0x'+'a'*64
P='0x'+'b'*64
NOW=1795722000


def model(h=H):
    return {'hash':h,'name':'Example/Model','status':'Verified','precision':['BF16'],'params':2,
            'min_vram_gib':4,'epoch_price_raw':'20000000000','policies':[P],'published_block':1}


class TestModelMarket(unittest.TestCase):
    def test_gpu_qualification_is_bound_to_device_policy_and_images(self):
        chain={'network':'testnet','genesis':runtime.GENESIS,'block':20,'block_hash':'0xhead','chain_time':NOW,'models':[model()],'records':[]}
        profile={'model_hash':H,'policy_hash':P,'gpu_name':'RTX 5080','gpu_memory_mib':16303,'image_pins':{'cli':'pin'},
                 'preflight':{'passed':True,'model_hash':H,'decode_policy_hash':P}}
        manifest={'models':{H:{'decode_policies':{P:{}}}}}
        for gpu,pins,expected in [({'name':'RTX 5080','memory_mib':16303},{'cli':'pin'},'qualified'),
                                  ({'name':'Other GPU','memory_mib':16303},{'cli':'pin'},'unqualified'),
                                  ({'name':'RTX 5080','memory_mib':12000},{'cli':'pin'},'unqualified'),
                                  ({'name':'RTX 5080','memory_mib':16303},{'cli':'changed'},'unqualified')]:
            with patch.object(market,'qualifications',return_value={H:profile}), patch.object(runtime,'env',return_value={}), patch.object(runtime,'read_json',return_value=pins):
                result=market.build(chain,manifest,{}, {},complete=True,gpu=gpu,now=NOW)
                self.assertEqual(result['models'][0]['gpu_support'],expected)

    def test_exact_totals_duplicate_receipts_and_self_trade_exclusion(self):
        row={'id':'event:1','model':H,'time':NOW-5,'gn':'123','paid_raw':str(2**127+1),'agent':'buyer','miner':'seller','self_trade':False}
        self_trade={**row,'id':'event:2','agent':'seller','self_trade':True}
        future={**row,'id':'event:3','time':NOW+1}
        old={**row,'id':'event:4','time':NOW-86401}
        result=market.aggregate([row,row,self_trade,future,old],[model()],NOW)[H]
        self.assertEqual(result['24h']['settlements'],1)
        self.assertEqual(result['24h']['paid_raw'],str(2**127+1))
        self.assertEqual(result['24h']['gn'],'123')
        self.assertEqual(result['buyers'],1)

    def test_discovery_is_dynamic_and_retains_first_seen(self):
        health={'status':'ok','network':{'network':'testnet','expected_genesis_hash':runtime.GENESIS,'observed_genesis_hash':runtime.GENESIS}}
        chain={'network':'testnet','genesis':runtime.GENESIS,'block':20,'block_hash':'0xhead','chain_time':NOW,'models':[model()], 'records':[],'rejected':0}
        with patch.object(market,'qualifications',return_value={}), patch.object(runtime,'env',return_value={}), patch.object(runtime,'read_json',return_value={}):
            first=market.build(chain,{}, {'data':[]},health,complete=True,gpu={'memory_mib':16303,'name':'RTX 5080'},now=NOW)
            other=model('0x'+'c'*64);other['name']='New/Unseen'
            chain['models'].append(other);chain['chain_time']=NOW+300
            second=market.build(chain,{}, {'data':[]},health,previous=first,complete=True,gpu={'memory_mib':16303,'name':'RTX 5080'},now=NOW+300)
        self.assertEqual(len(second['models']),2)
        self.assertEqual(second['discovered'][H]['first_seen'],NOW)
        self.assertEqual(second['discovered'][other['hash']]['first_seen'],NOW+300)
        self.assertFalse(first['models'][0]['new'])
        self.assertTrue(next(m for m in second['models'] if m['hash']==other['hash'])['new'])
        self.assertTrue(all(m['gpu_support']=='unqualified' for m in second['models']))

    def test_foreign_or_stale_chain_is_refused(self):
        for chain in [{'network':'devnet','genesis':'wrong'}, {'network':'testnet','genesis':runtime.GENESIS,'chain_time':NOW-500}]:
            with self.assertRaises(ValueError):market.build(chain,{}, {},{},now=NOW)

    def test_registry_vram_floor_alone_never_qualifies(self):
        chain={'network':'testnet','genesis':runtime.GENESIS,'block':20,'block_hash':'0xhead','chain_time':NOW,'models':[model()], 'records':[]}
        with patch.object(market,'qualifications',return_value={}), patch.object(runtime,'env',return_value={}), patch.object(runtime,'read_json',return_value={}):
            result=market.build(chain,{'models':{H:{'decode_policies':{P:{}}}}},{},{},complete=True,gpu={'memory_mib':16303,'name':'RTX 5080'},now=NOW)
        self.assertEqual(result['models'][0]['gpu_support'],'unqualified')

    def test_partial_verification_disables_complete_window(self):
        chain={'network':'testnet','genesis':runtime.GENESIS,'block':20,'block_hash':'0xhead','chain_time':NOW,'models':[model()], 'records':[],'rejected':1}
        with patch.object(market,'qualifications',return_value={}), patch.object(runtime,'env',return_value={}):
            self.assertFalse(market.build(chain,{}, {},{},complete=True,now=NOW)['complete_24h'])


if __name__=='__main__':unittest.main()
