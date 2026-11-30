import unittest
import time
import json
from pathlib import Path
import tempfile
from unittest.mock import Mock, patch
import testnet


class TestPublicObservations(unittest.TestCase):
    def setUp(self):
        testnet.EXPLORER_CACHE['reference'] = None

    def observe(self, overrides=None, explorer=None):
        answers = {
            'chain_getBlockHash': testnet.GENESIS,
            'chain_getFinalizedHead': '0x' + 'a' * 64,
            'system_health': {'peers': 6, 'isSyncing': False},
            'system_syncState': {'currentBlock': 31, 'highestBlock': 31},
            'system_chain': 'FLOP Testnet',
            'chain_getHeader': {'number': '0x1f'},
            'state_getRuntimeVersion': {'specName': 'flop', 'specVersion': 1014020},
            'state_getStorage': '0x' + int(time.time()*1000).to_bytes(8, 'little').hex(),
        }
        answers.update(overrides or {})
        self.calls = []

        def rpc(url, body=None, **kwargs):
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
            if call['method'] == 'state_getRuntimeVersion' or (call['method'] == 'chain_getHeader' and call['params']):
                self.assertEqual(call['params'], [result['finalized_hash']])
            if call['method'] == 'state_getStorage':
                self.assertEqual(call['params'], [testnet.TIMESTAMP_NOW, result['finalized_hash']])
        self.assertIsNone(result['registered'])
        self.assertIsNone(result['calibrated'])
        self.assertTrue(result['miner_release_verified'])

    def test_foreign_genesis_never_confirms_finality_or_miner(self):
        result = self.observe({'chain_getBlockHash': '0x' + '0' * 64})
        self.assertFalse(result['genesis_ok'])
        self.assertFalse(result['rpc_ok'])
        self.assertIsNone(result['block'])
        self.assertEqual(len(self.calls), 5)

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
                result = testnet.collect(lambda url, body=None, **kwargs: {'ok': False})
                self.assertTrue(result['miner_release_verified'])

    def test_fresh_rpc_response_can_still_be_behind_explorer(self):
        result = self.observe(explorer={'finalized_block': 1200, 'observed_at': time.time()})
        self.assertTrue(result['rpc_ok'])
        self.assertEqual(result['rpc_state'], 'behind')
        self.assertEqual(result['finalized_lag'], 1169)
        self.assertEqual(result['block'], 31)  # Explorer never replaces RPC evidence.

    def test_local_health_is_independent_of_explorer_but_syncing_remains_unsafe(self):
        self.assertEqual(self.observe({'system_health': {'isSyncing': True}})['rpc_state'], 'syncing')
        self.assertEqual(self.observe()['rpc_state'], 'healthy')
        self.assertEqual(self.observe(explorer={'finalized_block': 35})['rpc_state'], 'healthy')

    def test_stale_future_missing_and_malformed_chain_time_are_not_healthy(self):
        for seconds, expected in ((-91, 'stale'), (16, 'stale'), (-5, 'healthy')):
            stamp = '0x' + int((time.time()+seconds)*1000).to_bytes(8, 'little').hex()
            self.assertEqual(self.observe({'state_getStorage': stamp})['rpc_state'], expected)
        for value in (None, '0x', '0x1234', 'rpc-error'):
            self.assertEqual(self.observe({'state_getStorage': value})['rpc_state'], 'unconfirmed')

    def test_missing_peers_or_health_never_reports_healthy(self):
        for health, expected in ((None, 'unconfirmed'), ({'peers': 0, 'isSyncing': False}, 'no_peers'),
                                 ({'peers': True, 'isSyncing': False}, 'unconfirmed'),
                                 ({'peers': 5}, 'unconfirmed')):
            self.assertEqual(self.observe({'system_health': health})['rpc_state'], expected)

    def test_sync_target_exposes_real_backlog_without_ignoring_sync_flag(self):
        result = self.observe({'system_syncState': {'currentBlock': 31, 'highestBlock': 100}})
        self.assertEqual(result['sync_lag'], 69)
        self.assertEqual(result['rpc_state'], 'behind')
        result = self.observe({'system_health': {'peers': 6, 'isSyncing': True}})
        self.assertEqual(result['sync_lag'], 0)
        self.assertEqual(result['rpc_state'], 'syncing')

    def test_missing_best_header_cannot_confirm_local_finality_gap(self):
        original = testnet.header_number
        with patch.object(testnet, 'header_number', side_effect=[31, None]):
            self.assertEqual(self.observe()['rpc_state'], 'unconfirmed')
        self.assertEqual(original({'number': '0x20'}), 32)

    def test_large_local_finality_gap_is_behind_even_without_explorer(self):
        with patch.object(testnet, 'header_number', side_effect=[31, 70]):
            result = self.observe()
            self.assertEqual(result['local_finalized_lag'], 39)
            self.assertEqual(result['rpc_state'], 'behind')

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

    def test_explorer_retries_transient_failure(self):
        data = {'liveUpdatedAt': time.time()*1000, 'finality': {'finalizedBlock': 1200}}
        with patch.object(testnet, 'time') as clock:
            clock.time.return_value = data['liveUpdatedAt']/1000
            clock.time_ns.return_value = 123
            fetch = Mock(side_effect=[{'ok': False}, {'ok': True, 'data': data}])
            result = testnet.explorer_status(fetch)
        self.assertFalse(result['cached'])
        self.assertEqual(fetch.call_count, 2)
        self.assertEqual(fetch.call_args.args, (testnet.EXPLORER_STATS+'?_flop_control=123',))

    def test_explorer_cache_expires_by_source_time_and_does_not_become_live(self):
        now = time.time()
        data = {'liveUpdatedAt': (now-10)*1000, 'finality': {'finalizedBlock': 1200}}
        testnet.explorer_status(lambda url: {'ok': True, 'data': data})
        failed = lambda url: {'ok': False}
        with patch.object(testnet.time, 'time', return_value=now+30):
            result = testnet.explorer_status(failed)
            self.assertTrue(result['cached'])
            self.assertEqual(result['observed_at'], now-10)
        with patch.object(testnet.time, 'time', return_value=now+51):
            self.assertIsNone(testnet.explorer_status(failed))

    def test_malformed_explorer_data_cannot_replace_fresh_reference(self):
        data = {'liveUpdatedAt': time.time()*1000, 'finality': {'finalizedBlock': 1200}}
        testnet.explorer_status(lambda url: {'ok': True, 'data': data})
        result = testnet.explorer_status(lambda url: {'ok': True, 'data': {'liveUpdatedAt': float('nan'), 'finality': {'finalizedBlock': 99999}}})
        self.assertEqual(result['finalized_block'], 1200)
        self.assertTrue(result['cached'])

    def test_shared_finality_requires_fresh_exact_hash_height_and_timestamp(self):
        now = time.time()
        finalized = '0x' + 'a' * 64
        reference = {'hash': finalized, 'block': 100, 'chain_time': now-120, 'observed_at': now}
        status = {'schema': 'flop-rpc-watchdog/v1', 'genesis': testnet.GENESIS,
                  'assessment': 'shared_finality_delay', 'checked_at': now, 'reference': reference}
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'status.json'
            with patch.object(testnet, 'WATCHDOG_STATUS', path):
                path.write_text(json.dumps(status))
                self.assertEqual(testnet.shared_finality_reference(finalized, 100, now-120)['hash'], finalized)
                for change in ({'genesis': 'foreign'}, {'checked_at': now-61}, {'checked_at': now+1},
                               {'assessment': 'local_finality_delay'}, {'reference': None},
                               {'reference': {**reference, 'hash': 'different'}},
                               {'reference': {**reference, 'block': 101}},
                               {'reference': {**reference, 'chain_time': now-121}},
                               {'reference': {**reference, 'observed_at': now-61}}):
                    path.write_text(json.dumps({**status, **change}))
                    self.assertIsNone(testnet.shared_finality_reference(finalized, 100, now-120))
                for malformed in ('[]', 'null', 'invalid json'):
                    path.write_text(malformed)
                    self.assertIsNone(testnet.shared_finality_reference(finalized, 100, now-120))
                path.unlink()
                self.assertIsNone(testnet.shared_finality_reference(finalized, 100, now-120))


if __name__ == '__main__':
    unittest.main()
