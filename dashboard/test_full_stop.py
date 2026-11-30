import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from contextlib import ExitStack
from types import SimpleNamespace
from unittest.mock import patch
import miner_runtime as runtime
import windows_supervisor as control


class TestContainerStop(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(runtime, 'ROOT', Path(directory)))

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
