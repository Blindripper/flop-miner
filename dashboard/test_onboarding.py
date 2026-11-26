import datetime as dt
import unittest
from unittest.mock import patch
import onboarding
import testnet


def now():
    return dt.datetime.now(dt.timezone.utc).isoformat()


class TestAdmissionEvidence(unittest.TestCase):
    def limits(self, **changes):
        return {'network': 'testnet', 'stale': False, 'asOf': now(),
                'sponsor': {'miner': {'status': 'daily_limit_reached',
                                     'automatic': {'open': True, 'uncalibrated': 18, 'max': 20}}},
                **changes}

    def test_free_automatic_slots_do_not_override_daily_budget_block(self):
        result = onboarding.summarize_limits(self.limits())
        self.assertEqual(result['state'], 'daily_limit_reached')
        self.assertTrue(result['automatic']['open'])
        self.assertFalse(result['admission_guaranteed'])

    def test_foreign_stale_or_missing_sponsor_evidence_never_shows_open(self):
        for change in ({'network': 'devnet'}, {'stale': True}, {'asOf': None},
                       {'asOf': '2026-01-01T00:00:00Z'}):
            self.assertEqual(onboarding.summarize_limits(self.limits(**change))['state'], 'unknown')

    def test_live_budget_string_amounts_are_renderable_and_keep_position_block(self):
        data = self.limits()
        data['sponsor']['miner'].update(status='positions_full', dailyStakeBudget={
            'limitFlop': '40000000', 'usedFlop': '2239999'})
        result = onboarding.summarize_limits(data)
        self.assertEqual(result['state'], 'positions_full')
        self.assertEqual(result['daily_stake'], {'limitFlop': 40000000, 'usedFlop': 2239999})

    def test_fresh_faucet_does_not_override_stale_miner_sponsor(self):
        data = self.limits()
        data['sponsor']['miner'].update(status='open', stale=True, asOf=now())
        self.assertEqual(onboarding.summarize_limits(data)['state'], 'unknown')

    def test_manifest_profile_is_not_model_verification_or_local_calibration(self):
        name, model_hash, _ = onboarding.MODEL_PINS[0]
        manifest = {'models': {model_hash: {'name': name, 'decode_policies': {
            'policy': {'serving': {'max_model_len': 40960}}}}}}
        result = onboarding.summarize(manifest, {}, {}, {})
        small = result['models'][0]
        self.assertTrue(small['profile_published'])
        self.assertIsNone(small['testnet_verified'])
        self.assertIsNone(small['min_gpu_memory_mib'])
        self.assertIsNone(small['local_calibration'])
        self.assertGreater(result['models'][2]['min_gpu_memory_mib'], 16303)

    def test_foreign_gateway_cannot_confirm_testnet_model_availability(self):
        health = {'status': 'ok', 'network': {'network': 'testnet',
                  'expected_genesis_hash': onboarding.GENESIS, 'observed_genesis_hash': '0xwrong'}}
        catalog = {'data': [{'id': 'qwen/qwen3-8b'}]}
        result = onboarding.summarize({}, {}, health, catalog)
        self.assertFalse(result['gateway']['healthy'])
        self.assertFalse(result['models'][2]['gateway_listed'])
        health['network']['observed_genesis_hash'] = onboarding.GENESIS
        result = onboarding.summarize({}, {}, health, catalog)
        self.assertTrue(result['models'][2]['gateway_listed'])
        self.assertIsNone(result['models'][2]['testnet_verified'])

    def test_updated_miner_guide_separates_instructions_from_available_pack(self):
        html = b'<h2>Sponsor refusal codes</h2><h3>Mine on Testnet</h3><p>GHOST_MAILBOX_URL</p><p>No Testnet pack is published yet</p><h4>Testnet sponsorship is reviewed</h4>'

        class Response:
            def __enter__(self):
                return self

            def __exit__(self, *args):
                pass

            def read(self, size):
                return html

        with patch.object(testnet, 'DOCS', {'checked': 0}), patch.object(testnet.urllib.request, 'urlopen', return_value=Response()):
            result = testnet.operator_status()
        self.assertTrue(result['onboarding_documented'])
        self.assertFalse(result['pack_published'])
        self.assertTrue(result['sponsorship_reviewed'])
        self.assertEqual(result['state'], 'pack_unpublished')


if __name__ == '__main__':
    unittest.main()
