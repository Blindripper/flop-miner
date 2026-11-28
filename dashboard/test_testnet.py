import unittest
import time
from unittest.mock import patch
import testnet


class TestPublicObservations(unittest.TestCase):
    def observe(self, overrides=None, explorer=None):
        answers = {
            'chain_getBlockHash': testnet.GENESIS,
            'chain_getFinalizedHead': '0x' + 'a' * 64,
            'system_health': {'peers': 6, 'isSyncing': False},
            'system_chain': 'FLOP Testnet',
            'chain_getHeader': {'number': '0x1f'},
            'state_getRuntimeVersion': {'specName': 'flop', 'specVersion': 1014020},
        }
        answers.update(overrides or {})
        self.calls = []

        def rpc(url, body):
            self.calls.append(body)
            result = answers[body['method']]
            if result == 'rpc-error':
                return {'ok': True, 'data': {'error': {'code': -1}}}
            return {'ok': True, 'data': {'result': result}}

        with patch.object(testnet, 'operator_status', return_value={'state': 'unavailable'}), patch.object(testnet, 'explorer_status', return_value=explorer):
            return testnet.collect(rpc)

    def test_finalized_block_and_runtime_bound_to_same_hash(self):
        result = self.observe()
        self.assertTrue(result['rpc_ok'])
        self.assertEqual(result['block'], 31)
        for call in self.calls:
            if call['method'] in ('chain_getHeader', 'state_getRuntimeVersion'):
                self.assertEqual(call['params'], [result['finalized_hash']])
        self.assertIsNone(result['registered'])
        self.assertIsNone(result['calibrated'])
        self.assertTrue(result['miner_release_verified'])

    def test_foreign_genesis_never_confirms_finality_or_miner(self):
        result = self.observe({'chain_getBlockHash': '0x' + '0' * 64})
        self.assertFalse(result['genesis_ok'])
        self.assertFalse(result['rpc_ok'])
        self.assertIsNone(result['block'])
        self.assertEqual(len(self.calls), 4)

    def test_rpc_error_cannot_be_a_verified_identity(self):
        result = self.observe({'chain_getBlockHash': 'rpc-error'})
        self.assertFalse(result['genesis_ok'])
        self.assertFalse(result['rpc_ok'])

    def test_invalid_or_missing_finalized_header_is_unknown(self):
        for header in (None, {'number': 'invalid'}, {'number': 31}):
            self.assertFalse(self.observe({'chain_getHeader': header})['rpc_ok'])

    def test_operator_page_does_not_change_reviewed_release_or_miner_readiness(self):
        for state in ('unknown', 'review_required', 'unavailable'):
            with patch.object(testnet, 'operator_status', return_value={'state': state}):
                result = testnet.collect(lambda url, body=None: {'ok': False})
                self.assertTrue(result['miner_release_verified'])

    def test_fresh_rpc_response_can_still_be_behind_explorer(self):
        result = self.observe(explorer={'finalized_block': 1200, 'observed_at': time.time()})
        self.assertTrue(result['rpc_ok'])
        self.assertEqual(result['rpc_state'], 'behind')
        self.assertEqual(result['finalized_lag'], 1169)
        self.assertEqual(result['block'], 31)  # Explorer never replaces RPC evidence.

    def test_syncing_or_missing_reference_never_reports_healthy(self):
        self.assertEqual(self.observe({'system_health': {'isSyncing': True}})['rpc_state'], 'syncing')
        self.assertEqual(self.observe()['rpc_state'], 'unconfirmed')
        self.assertEqual(self.observe(explorer={'finalized_block': 35})['rpc_state'], 'healthy')

    def test_rpc_failure_preserves_independent_reference_only(self):
        result = self.observe({'chain_getBlockHash': 'rpc-error'}, explorer={'finalized_block': 1200})
        self.assertEqual(result['rpc_state'], 'unavailable')
        self.assertIsNone(result['block'])
        self.assertIsNone(result['finalized_lag'])
        self.assertEqual(result['explorer_reference']['finalized_block'], 1200)

    def test_explorer_reference_rejects_stale_and_malformed_data(self):
        now = time.time()
        for data in ({}, {'liveUpdatedAt': (now-120)*1000, 'finality': {'finalizedBlock': 1200}},
                     {'liveUpdatedAt': (now+120)*1000, 'finality': {'finalizedBlock': 1200}},
                     {'liveUpdatedAt': now*1000, 'finality': {'finalizedBlock': True}},
                     {'liveUpdatedAt': now*1000, 'finality': {'finalizedBlock': '1200'}}):
            self.assertIsNone(testnet.explorer_status(lambda url: {'ok': True, 'data': data}))
        data = {'liveUpdatedAt': now*1000, 'finality': {'finalizedBlock': 1200}}
        result = testnet.explorer_status(lambda url: {'ok': True, 'data': data})
        self.assertEqual(result['finalized_block'], 1200)


if __name__ == '__main__':
    unittest.main()
