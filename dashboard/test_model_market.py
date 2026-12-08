from copy import deepcopy
import json
from pathlib import Path
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import Mock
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
    def test_competition_counts_only_paid_peers_in_the_current_hour(self):
        payouts=[
            ('1',NOW-3,'buyer-a','peer',market.DISCOUNT_LOW),
            ('2',NOW-4,'buyer-a','another-peer',market.DISCOUNT_HIGH),
            ('3',NOW-5,'buyer-b','own',market.DISCOUNT_LOW),
            ('4',NOW-3601,'buyer-c','peer',market.DISCOUNT_LOW),
            ('5',NOW-5,'same','same',market.DISCOUNT_LOW),
        ]
        rows=[{'id':i,'time':stamp,'agent':agent,'miner':miner,'model':H,'gn':'1','paid_raw':str(paid)}
              for i,stamp,agent,miner,paid in payouts]
        result=market.aggregate(rows+[rows[0]],[model()],now=NOW,own='own')[H]
        peers=result['competition_1h']
        self.assertEqual((result['own_1h'],result['24h']['settlements']),(1,4))
        self.assertEqual((peers['settlements'],peers['miners'],peers['discount_settlements'],peers['discount_buyers']),(2,2,1,1))
        self.assertEqual(sum(count for lower,count in peers['histogram']),2)

    def test_paused_market_scans_chain_without_querying_gpu(self):
        for known in [{'name':'RTX 5080','memory_mib':16303},{}]:
            saved={'admission-control.json':{'enabled':False},'model-market.json':{'gpu':known}}
            cache=Mock();cache.checkpoint.return_value=None
            cache.accept.return_value={'records':[],'complete':True,'coverage':{'remaining_blocks':0}}
            with self.subTest(known=known),patch.object(runtime,'command',return_value=SimpleNamespace(returncode=0,stdout='{}\n{}')) as command,patch.object(runtime,'persist'),patch.object(runtime,'read_json',side_effect=lambda n,fallback=None:saved.get(n,fallback)),patch.object(market,'build',return_value={}) as build:
                if known:
                    data=market.collect_batch({'FLOP_CLI':'pinned'},cache,{},{},{},[])
                    self.assertTrue(data['gpu_identity_cached'])
                    self.assertEqual(build.call_args.args[-1],known)
                else:
                    with self.assertRaises(RuntimeError):market.collect_batch({'FLOP_CLI':'pinned'},cache,{},{},{},[])
                self.assertEqual(command.call_count,1)
                self.assertEqual(command.call_args.args[0][0],'docker')

    def test_failed_scan_disables_cached_complete_window(self):
        saved={'genesis':runtime.GENESIS,'complete_24h':True,'checked_epoch':NOW,'models':[]}
        values={'model-market.json':saved,'model-discovery-health.json':{'ok':False}}
        with patch.object(runtime,'read_json',side_effect=lambda name,fallback=None:values.get(name,fallback)),patch.object(market.time,'time',return_value=NOW):
            self.assertFalse(market.public_snapshot()['complete_24h'])

    def test_collect_uses_full_retained_window_not_only_latest_batch(self):
        row={'id':'event:1','model':H,'time':NOW-5,'gn':'123','paid_raw':'42','agent':'buyer','miner':'seller','self_trade':False}
        older={**row,'id':'event:2'}
        chain={'network':'testnet','genesis':runtime.GENESIS,'block':20,'block_hash':'0xhead','chain_time':NOW,
               'models':[model()]}
        cache=Mock()
        cache.checkpoint.return_value=None
        cache.accept.return_value={'records':[row,older],'complete':True,'coverage':{'remaining_blocks':0}}
        output=json.dumps(chain)+'\n'+json.dumps({'records':[row],'rejected':0})
        commands=[SimpleNamespace(returncode=0,stdout=output),SimpleNamespace(stdout='RTX 5080, 16303')]
        with patch.object(runtime,'command',side_effect=commands),patch.object(runtime,'persist') as persist,patch.object(runtime,'read_json',return_value={}),patch.object(runtime,'env',return_value={}),patch.object(market,'qualifications',return_value={}),patch.object(market.time,'time',return_value=NOW):
            data=market.collect_batch({'FLOP_CLI':'pinned'},cache,{}, {},{},[])
        self.assertTrue(data['complete_24h'])
        self.assertEqual(data['verified_receipts'],2)
        self.assertEqual(data['models'][0]['demand']['24h']['settlements'],2)
        self.assertEqual(persist.call_args_list[0].args[1]['mode'],'canonical-scan-v1')

    def test_archive_timeout_publishes_finalized_models_without_enabling_market_relay(self):
        chain={'network':'testnet','genesis':runtime.GENESIS,'block':20,'block_hash':'0xhead',
               'chain_time':NOW,'models':[{**model(),'policies':None}]}
        cache=Mock()
        cache.checkpoint.return_value=None
        cache.snapshot.return_value={'records':[],'complete':True,'coverage':{'remaining_blocks':0}}
        commands=[SimpleNamespace(returncode=124,stdout=json.dumps(chain)+'\n'),SimpleNamespace(stdout='RTX 5080, 16303')]
        with patch.object(runtime,'command',side_effect=commands) as command,patch.object(runtime,'persist') as persist,patch.object(runtime,'read_json',return_value={}),patch.object(runtime,'env',return_value={}),patch.object(market.time,'time',return_value=NOW):
            data=market.collect_batch({'FLOP_CLI':'pinned'},cache,{},{},{},[])
            self.assertIsNone(market.publish_worker_market(data))
        self.assertEqual([entry['hash'] for entry in data['models']],[H])
        self.assertEqual(data['models'][0]['policies'],[])
        self.assertFalse(data['models'][0]['policy_published'])
        self.assertFalse(data['complete_24h'])
        self.assertEqual(data['market_error'],'reader_timeout')
        self.assertEqual(persist.call_args.args[1]['market_error'],'reader_timeout')
        self.assertEqual(command.call_count,2)
        cache.accept.assert_not_called()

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


