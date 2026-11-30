import unittest
import json
from pathlib import Path
import subprocess
import tempfile
from unittest.mock import patch
import watchdog
from watchdog import assess


class RecoveryPolicy(unittest.TestCase):
    def setUp(self):
        self.now = 10000
        self.local = dict(block=100, hash='local', chain_time=9600, observed_at=10000,
                          peers=12, syncing=True)
        self.reference = dict(block=300, hash='remote', chain_time=9990,
                              observed_at=10000, peers=15, syncing=False)
        self.state = dict(identity='running', hash='local', unchanged_since=9700)

    def decide(self, state=None, local=None, reference=None, now=None, identity='running', common_hash='local'):
        return assess(self.state if state is None else state,
                      self.local if local is None else local,
                      self.reference if reference is None else reference,
                      self.now if now is None else now, identity, common_hash)

    def test_confirmed_local_stall_requires_advancing_reference_across_two_passes(self):
        state, reason, restart = self.decide()
        self.assertEqual(reason, 'confirming_local_stall')
        self.assertFalse(restart)
        state, reason, restart = self.decide(state=state, now=10030,
                                            reference={**self.reference, 'block': 315, 'observed_at': 10030,
                                                       'chain_time': 10025})
        self.assertTrue(restart)
        self.assertEqual(reason, 'restart_verified_local_stall')

    def test_shared_network_pause_never_restarts_even_after_hours(self):
        state, reason, restart = self.decide(reference={**self.local, 'syncing': False})
        self.assertEqual(reason, 'shared_finality_delay')
        self.assertFalse(restart)
        self.assertNotIn('candidate', state)

    def test_unavailable_reference_does_not_restart(self):
        state, reason, restart = assess(self.state, self.local, None, self.now, 'running')
        self.assertFalse(restart)
        self.assertEqual(reason, 'reference_unavailable')

    def test_mismatching_canonical_hash_syncing_stale_or_peerless_reference_never_restarts(self):
        for changes in ({'syncing': True}, {'peers': 0}, {'chain_time': 9900},
                        {'chain_time': 10016}, {'observed_at': 9969}, {'observed_at': 10001},
                        {'block': 129}):
            state, _, restart = self.decide(reference={**self.reference, **changes})
            self.assertFalse(restart)
            self.assertNotIn('candidate', state)
        state, _, restart = self.decide(common_hash='different-chain')
        self.assertFalse(restart)
        self.assertNotIn('candidate', state)

    def test_observer_or_container_progress_resets_observation_window(self):
        for changes in ({'local': {**self.local, 'hash': 'new'}}, {'identity': 'recreated'}):
            state, _, restart = self.decide(**changes)
            self.assertFalse(restart)
            self.assertEqual(state['unchanged_since'], self.now)
            self.assertNotIn('candidate', state)

    def test_reference_must_actually_advance_not_just_reply(self):
        state, _, _ = self.decide()
        state, _, restart = self.decide(state=state, now=10025,
                                        reference={**self.reference, 'observed_at': 10025})
        self.assertFalse(restart)

    def test_cooldown_and_maximum_three_attempts_per_six_hours(self):
        for attempts in ([9900], [3000, 5500, 8000]):
            state, reason, restart = self.decide(state={**self.state, 'restart_attempts': attempts})
            self.assertFalse(restart)
            self.assertEqual(reason, 'restart_rate_limited')
            self.assertNotIn('candidate', state)

    def test_no_restart_before_three_minutes_of_continuous_stall(self):
        state, _, restart = self.decide(state={**self.state, 'unchanged_since': 9821})
        self.assertFalse(restart)
        self.assertNotIn('candidate', state)

    def test_clock_rollback_or_expired_candidate_requires_new_observation(self):
        state, _, restart = self.decide(state={**self.state, 'unchanged_since': 10001})
        self.assertFalse(restart)
        self.assertEqual(state['unchanged_since'], 10000)
        state, _, _ = self.decide(state={**self.state, 'candidate': {'at': 9800, 'reference_block': 200}})
        self.assertEqual(state['candidate']['at'], 10000)

    def exercise_main(self, rpc_head='local', running=True, restart_error=None):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            state = {**self.state, 'candidate': {'at': 9970, 'reference_block': 280}}
            (root / 'state.json').write_text(json.dumps(state))
            def read_rpc(url, method, params=None):
                return 'local' if method == 'chain_getBlockHash' else rpc_head
            with patch.object(watchdog, 'STATE_DIR', root), patch.object(watchdog.time, 'time', return_value=self.now), \
                 patch.object(watchdog, 'identity', return_value='running' if running else None), \
                 patch.object(watchdog, 'snapshot', side_effect=[self.local, self.reference]) as snapshots, \
                 patch.object(watchdog, 'rpc', side_effect=read_rpc), \
                 patch.object(watchdog.subprocess, 'run', side_effect=restart_error) as run:
                watchdog.main()
            return (json.loads((root / 'state.json').read_text()),
                    json.loads((root / 'public-status.json').read_text()), run, snapshots)

    def test_restart_targets_only_existing_observer_and_persists_cooldown(self):
        state, status, run, _ = self.exercise_main()
        run.assert_called_once_with(['docker', 'restart', '--time', '90', watchdog.CONTAINER],
                                    capture_output=True, text=True, timeout=150, check=True)
        self.assertEqual(state['restart_attempts'], [10000])
        self.assertEqual(status['assessment'], 'observer_restarted')

    def test_recovery_during_final_recheck_cancels_restart(self):
        state, status, run, _ = self.exercise_main(rpc_head='advanced')
        run.assert_not_called()
        self.assertEqual(status['assessment'], 'recovered_before_restart')
        self.assertNotIn('candidate', state)

    def test_manually_stopped_container_stays_stopped(self):
        state, status, run, snapshots = self.exercise_main(running=False)
        run.assert_not_called()
        snapshots.assert_not_called()
        self.assertEqual(status['assessment'], 'container_stopped')
        self.assertNotIn('identity', state)

    def test_failed_restart_still_retains_attempt_limit(self):
        state, status, run, _ = self.exercise_main(restart_error=subprocess.TimeoutExpired('docker', 150))
        self.assertEqual(state['restart_attempts'], [10000])
        self.assertEqual(status['assessment'], 'observation_failed')


if __name__ == '__main__':
    unittest.main()
