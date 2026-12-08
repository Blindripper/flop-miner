import json
import subprocess
import time
import unittest
from contextlib import ExitStack
from types import SimpleNamespace
from unittest.mock import patch
import miner_runtime as runtime
import stop_guard
import windows_supervisor as control


class TestStopReaderBudget(unittest.TestCase):
    def proof(self):
        return {'genesis': runtime.GENESIS, 'address': 'miner', 'block': 102,
                'chainTime': time.time() * 1000, 'activeReservations': 0,
                'forwardChannels': 0, 'channels': []}

    def test_full_scan_has_its_own_budget_and_respects_the_stop_deadline(self):
        proof = self.proof()
        result = SimpleNamespace(returncode=0, stdout=json.dumps(proof))
        for request, deadline, expected in [
            ({}, None, 900),
            ({'ids': []}, None, 260),
            ({'headOnly': True}, None, 260),
            ({}, 600, 480),
        ]:
            with self.subTest(request=request, deadline=deadline), patch.object(
                    stop_guard.time, 'monotonic', return_value=100), patch.object(
                    runtime, 'command', return_value=result) as command:
                self.assertEqual(stop_guard.stop_read({'FLOP_CLI': 'pinned'}, 'miner',
                                                      deadline=deadline, **request), proof)
                args, process_timeout = command.call_args.args
                self.assertIn(f'FLOP_STOP_READ_TIMEOUT_SECONDS={expected}', args)
                self.assertEqual(process_timeout, expected + 20)
                self.assertNotIn('deadline', json.loads(command.call_args.kwargs['input_text']))

    def test_reader_deadline_cannot_be_mistaken_for_a_clear_chain(self):
        with patch.object(stop_guard.time, 'monotonic', return_value=100), patch.object(
                runtime, 'command') as command:
            with self.assertRaisesRegex(RuntimeError, 'timed out'):
                stop_guard.stop_read({'FLOP_CLI': 'pinned'}, 'miner', deadline=115)
            command.assert_not_called()
        for result in (SimpleNamespace(returncode=124), subprocess.TimeoutExpired('docker', 920)):
            with self.subTest(result=result), patch.object(
                    runtime, 'command', side_effect=[result]):
                with self.assertRaisesRegex(RuntimeError, 'timed out'):
                    stop_guard.stop_read({'FLOP_CLI': 'pinned'}, 'miner')

    def test_independently_stopped_worker_uses_full_proof_and_rejects_open_channels(self):
        for channels in ([], [{'id': '0x' + 'a' * 64, 'reason': 'expired_without_work'}]):
            with self.subTest(channels=channels), patch.object(
                    runtime, 'read_json', side_effect=[{'address': 'miner'}, {}]), patch.object(
                    stop_guard, 'docker_json', return_value={'Running': False}), patch.object(
                    stop_guard, 'stop_read', return_value={**self.proof(), 'channels': channels}) as read:
                if channels:
                    with self.assertRaisesRegex(RuntimeError, 'open or unconfirmed'):
                        stop_guard.prepare({}, lambda _: None)
                else:
                    stop_guard.prepare({}, lambda _: None)
                read.assert_called_once_with({}, 'miner')


class TestContainerStop(unittest.TestCase):
    def test_dependency_shutdown_has_enough_time_and_checks_result(self):
        with patch.object(runtime, 'command', side_effect=[
            SimpleNamespace(returncode=0),
            SimpleNamespace(returncode=0, stdout='[{"Service":"worker","State":"exited"},{"Service":"backend","State":"exited"}]'),
        ]) as command:
            runtime.stop_containers()
        stop = command.call_args_list[0]
        self.assertGreaterEqual(stop.args[1], 3 * 45 + 15)
        self.assertIn('gpu-inventory', stop.args[0])
        self.assertIn('ps', command.call_args_list[1].args[0])

    def test_timeout_or_cli_error_only_recovers_with_independent_stop_proof(self):
        for stopped in [True, False]:
            for first in [subprocess.TimeoutExpired('compose', 165), SimpleNamespace(returncode=1)]:
                with self.subTest(stopped=stopped, first=type(first).__name__), patch.object(runtime, 'command', side_effect=[
                    first, SimpleNamespace(returncode=0, stdout=json.dumps({'State': 'exited' if stopped else 'running'})),
                ]):
                    if stopped:
                        runtime.stop_containers()
                    else:
                        with self.assertRaises(RuntimeError):
                            runtime.stop_containers()

    def test_successful_cli_is_not_enough_when_container_is_active_or_inventory_fails(self):
        for result in [SimpleNamespace(returncode=0, stdout='{"State":"restarting"}'),
                       SimpleNamespace(returncode=0, stdout='broken'),
                       SimpleNamespace(returncode=1, stdout=''),
                       subprocess.TimeoutExpired('ps', 15)]:
            with self.subTest(result=repr(result)), patch.object(runtime, 'command', side_effect=[SimpleNamespace(returncode=0), result]):
                with self.assertRaises(RuntimeError):
                    runtime.stop_containers()

    def test_expired_zero_work_requires_seal_before_stopping(self):
        boot='b'*32
        nonce='c'*32
        phases=[]
        expired={'id':'0x'+'a'*64,'reason':'expired_without_work'}
        proof={'channels':[expired],'activeReservations':0,'forwardChannels':0,
               'block':102,'chainTime':time.time()*1000}
        statuses=[
            {'boot':boot},
            {'boot':boot,'id':nonce,'phase':'draining','offer_expiry':'100','sessions':0},
            {'boot':boot,'id':nonce,'phase':'sealed','offer_expiry':'100','sessions':0},
            {'boot':boot,'id':nonce,'phase':'sealed','offer_expiry':'100','sessions':0},
        ]
        with ExitStack() as stack:
            patchers=[
                patch.object(runtime,'read_json',return_value={'address':'miner'}),
                patch.object(runtime,'persist'),
                patch.object(stop_guard,'docker_json',return_value={'Running':True,'Paused':False,'StartedAt':'original'}),
                patch.object(stop_guard,'worker_status',side_effect=statuses),
                patch.object(stop_guard.secrets,'token_hex',return_value=nonce),
                patch.object(stop_guard,'write_marker',side_effect=lambda r:phases.append(r['phase'])),
                patch.object(stop_guard,'stop_read',side_effect=[{'block':101},proof]),
                patch.object(stop_guard,'local_work',return_value=[]),
                patch.object(stop_guard,'idle_worker',return_value=True),
                patch.object(stop_guard.time,'sleep'),
            ]
            for entry in patchers:stack.enter_context(entry)
            stop_guard.prepare({},lambda _:None)
        self.assertEqual(phases,['draining','sealed'])
        self.assertFalse(stop_guard.blocking(proof))
        for reason in ('live','work','dispute','forward','reservation','unknown'):
            self.assertTrue(stop_guard.blocking({**proof,'channels':[{'reason':reason}]}))


class TestFullShutdown(unittest.TestCase):
    def fixtures(self, stack, distros, processes):
        stack.enter_context(patch.object(control, 'ROOT', None))
        stack.enter_context(patch.object(control, 'STATE', dict(control.STATE)))
        stack.enter_context(patch.object(control, 'pause_marker'))
        stack.enter_context(patch.object(control, 'stop_keeper'))
        stack.enter_context(patch.object(control, 'check_other_wsl'))
        stack.enter_context(patch.object(control, 'running_distros', side_effect=distros))
        stack.enter_context(patch.object(control, 'processes', side_effect=processes))
        stack.enter_context(patch.object(control, 'run', return_value=SimpleNamespace(returncode=0)))

    def test_retry_without_docker_still_stops_leftover_services(self):
        with ExitStack() as stack:
            self.fixtures(stack, [['Ubuntu-24.04'], []], [set(), set()])
            wsl = stack.enter_context(patch.object(control, 'wsl'))
            rng = stack.enter_context(patch.object(control, 'pause_rng'))
            miner = stack.enter_context(patch.object(control, 'wsl_action'))
            control.ACTION_LOCK.acquire()
            control.execute('stop')
            wsl.assert_called_once_with('systemctl', 'stop', *control.UNITS, timeout=120)
            rng.assert_called_once()
            miner.assert_not_called()
            self.assertTrue(control.snapshot()['full_stop_verified'])

    def test_repeated_stop_does_not_wake_a_stopped_distro(self):
        with ExitStack() as stack:
            self.fixtures(stack, [[], []], [set(), set()])
            wsl = stack.enter_context(patch.object(control, 'wsl'))
            rng = stack.enter_context(patch.object(control, 'pause_rng'))
            control.ACTION_LOCK.acquire()
            control.execute('stop')
            wsl.assert_not_called()
            rng.assert_not_called()
            self.assertTrue(control.snapshot()['full_stop_verified'])

    def test_running_distro_prevents_false_memory_release_confirmation(self):
        with ExitStack() as stack:
            self.fixtures(stack, [[], ['Ubuntu']], [set(), set()])
            stack.enter_context(patch.object(control.time, 'monotonic', side_effect=[0, 31]))
            control.ACTION_LOCK.acquire()
            control.execute('stop')
            self.assertFalse(control.snapshot()['full_stop_verified'])
            self.assertFalse(control.snapshot()['ok'])


if __name__ == '__main__':
    unittest.main()
