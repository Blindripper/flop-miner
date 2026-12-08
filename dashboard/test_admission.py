from contextlib import ExitStack
import time
import unittest
from unittest.mock import patch
import admission_watch as watch

ADDRESS = '5C4iA2und8WV6mbvTBYupm2eZwtxk3wCYUM2SFHXSyQuapGp'


class TestAdmission(unittest.TestCase):
    def fixture(self,stack,previous=None,enabled=True,miner=None):
        values={'admission-control.json':{'enabled':enabled,'address':ADDRESS},'public-account.json':{'address':ADDRESS},'sponsor-result.json':previous or {}}
        stack.enter_context(patch.object(watch.runtime,'read_json',side_effect=lambda name,fallback=None:values.get(name,fallback)))
        stack.enter_context(patch.object(watch.runtime,'configuration'))
        chain=stack.enter_context(patch.object(watch.runtime,'membership_read',return_value={'miner':miner,'balance':{'data':{'free':0}}}))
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

    def test_registered_hex_funding_controls_worker_start_without_responsoring(self):
        for balance,funded in [('0x000000000000000d8d726b7177a80000',True),('0x00',False),('250000000000000000000',True),('0',False)]:
            with self.subTest(balance=balance),ExitStack() as stack:
                chain,note,action,http=self.fixture(stack,miner={'isActive':True})
                chain.return_value['balance']['data']['free']=balance
                stack.enter_context(patch.object(watch.runtime,'observe',return_value={'worker_running':False}))
                stack.enter_context(patch.object(watch.runtime,'backend_read',return_value={'available':True}))
                stack.enter_context(patch.object(watch.runtime,'persist'))
                watch.tick()
                http.assert_not_called()
                if funded:action.assert_called_once_with('start')
                else:action.assert_not_called()

    def test_signer_block_is_reconciled_before_reporting_calibration(self):
        for recovered in (False,True):
            with self.subTest(recovered=recovered),ExitStack() as stack:
                chain,note,action,http=self.fixture(stack,miner={'isActive':True})
                chain.return_value['balance']['data']['free']=1
                blocked={'worker_running':True,'signer_fenced':True,'session_ready':False,'calibrated':False}
                after={'worker_running':True,'signer_fenced':False,'session_ready':True,'calibrated':True} if recovered else blocked
                stack.enter_context(patch.object(watch.runtime,'observe',side_effect=[blocked,after]))
                recover=stack.enter_context(patch.object(watch.signer_recovery,'tick'))
                watch.tick()
                recover.assert_called_once_with(watch.server.curl_json)
                self.assertEqual(note.call_args.args[0],'ready' if recovered else 'signer_blocked')
                action.assert_not_called();http.assert_not_called()

    def test_admission_hold_is_reported_instead_of_calibration_failure(self):
        with ExitStack() as stack:
            chain,note,action,http=self.fixture(stack,miner={'isActive':True})
            chain.return_value['balance']['data']['free']=1
            stack.enter_context(patch.object(watch.runtime,'observe',return_value={
                'worker_running':True,'signer_fenced':False,'fee_policy':{'accepting':False}}))
            watch.tick()
            self.assertEqual(note.call_args.args[0],'admission_hold')
            action.assert_not_called();http.assert_not_called()

    def test_downtime_recovery_takes_precedence_over_fee_hold(self):
        with ExitStack() as stack:
            chain,note,action,http=self.fixture(stack,miner={'isActive':True})
            chain.return_value['balance']['data']['free']=1
            stack.enter_context(patch.object(watch.runtime,'observe',return_value={
                'worker_running':True,'signer_fenced':False,'calibration_recovering':True,
                'fee_policy':{'accepting':False}}))
            watch.tick()
            self.assertEqual(note.call_args.args[0],'calibration_recovery')
            action.assert_not_called();http.assert_not_called()


if __name__=='__main__':unittest.main()
