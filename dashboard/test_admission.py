from contextlib import ExitStack
import time
import unittest
from unittest.mock import patch
import admission_watch as watch


class TestAdmission(unittest.TestCase):
    def fixture(self,stack,previous=None,enabled=True,miner=None):
        values={'admission-control.json':{'enabled':enabled,'address':'fixture-operator'},'public-account.json':{'address':'fixture-operator'},'sponsor-result.json':previous or {}}
        stack.enter_context(patch.object(watch.runtime,'read_json',side_effect=lambda name,fallback=None:values.get(name,fallback)))
        stack.enter_context(patch.object(watch.runtime,'configuration'))
        chain=stack.enter_context(patch.object(watch.runtime,'chain_read',return_value={'miner':miner,'balance':{'data':{'free':0}}}))
        note=stack.enter_context(patch.object(watch,'note'))
        action=stack.enter_context(patch.object(watch,'action'))
        http=stack.enter_context(patch.object(watch.urllib.request,'urlopen'))
        return chain,note,action,http

    def test_stop_pause_prevents_all_requests(self):
        with ExitStack() as stack:
            chain,note,action,http=self.fixture(stack,enabled=False)
            watch.tick()
            chain.assert_not_called();action.assert_not_called();http.assert_not_called()
            self.assertEqual(note.call_args.args[0],'paused')

    def test_changed_or_unapproved_identity_blocks_all_actions(self):
        for approved in (None, 'different-fixture-operator'):
            values = {'admission-control.json': {'enabled': True, 'address': approved},
                      'public-account.json': {'address': 'fixture-operator'}}
            with patch.object(watch.runtime, 'read_json', side_effect=lambda name, fallback=None: values.get(name, fallback)), patch.object(watch.runtime, 'configuration') as configuration, patch.object(watch, 'action') as action:
                with self.assertRaisesRegex(RuntimeError, 'approved identity'):
                    watch.tick()
                configuration.assert_not_called()
                action.assert_not_called()

    def test_cooldown_prevents_sponsor_request(self):
        with ExitStack() as stack:
            chain,note,action,http=self.fixture(stack,previous={'retry_at':time.time()+600})
            watch.tick()
            http.assert_not_called();action.assert_not_called()
            self.assertEqual(note.call_args.args[0],'cooldown')

    def test_unknown_or_budget_block_never_signs(self):
        for status in ['daily_limit_reached','unknown','positions_full','low_balance']:
            with ExitStack() as stack:
                chain,note,action,http=self.fixture(stack)
                stack.enter_context(patch.object(watch.json,'load',return_value={}))
                stack.enter_context(patch.object(watch.onboarding,'summarize_limits',return_value={'state':status}))
                watch.tick()
                action.assert_not_called()

    def test_open_requires_healthy_backend_then_same_sponsor_action(self):
        for healthy,status in [(False,'open'),(True,'open'),(True,'automatic_full')]:
            with ExitStack() as stack:
                chain,note,action,http=self.fixture(stack)
                stack.enter_context(patch.object(watch.json,'load',return_value={}))
                stack.enter_context(patch.object(watch.onboarding,'summarize_limits',return_value={'state':status}))
                stack.enter_context(patch.object(watch.runtime,'backend_read',return_value={'available':healthy}))
                watch.tick()
                if healthy:action.assert_called_once_with('sponsor')
                else:action.assert_not_called()

    def test_non_retryable_refusal_requires_clarification(self):
        with ExitStack() as stack:
            chain,note,action,http=self.fixture(stack,previous={'http_status':422,'reason':'operator_review'})
            watch.tick()
            http.assert_not_called();action.assert_not_called()
            self.assertEqual(note.call_args.args[0],'action_required')

    def test_registered_without_funds_never_resubmits(self):
        with ExitStack() as stack:
            chain,note,action,http=self.fixture(stack,miner={'isActive':True})
            watch.tick()
            http.assert_not_called();action.assert_not_called()
            self.assertEqual(note.call_args.args[0],'funding')


if __name__=='__main__':unittest.main()
