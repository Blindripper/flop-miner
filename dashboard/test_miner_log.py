from types import SimpleNamespace
import subprocess
import unittest
from unittest.mock import patch
import miner_log


class TestMinerLog(unittest.TestCase):
    def setUp(self):
        miner_log.CACHE.clear()

    def test_credentials_scrubbed_before_clipping_and_ansi_removed(self):
        values={'SESSION_AUTH_TOKEN':'test-session-credential','HF_TOKEN':'test-hf-credential'}
        raw='x'*40000+'test-session-credential\n\x1b[31mBearer unexpected-token\x1b[0m\n'+values['HF_TOKEN']
        result=miner_log.redact(raw,values)
        for secret in [*values.values(),'unexpected-token','\x1b']:
            self.assertNotIn(secret,result)
        self.assertLessEqual(len(result),32000)
        self.assertIn('[private]',result)

    def test_only_fixed_testnet_container_is_read_and_result_cached(self):
        results=[SimpleNamespace(returncode=0,stdout='2026-11-26T19:00:00Z Worker message\n'),
                 SimpleNamespace(returncode=0,stdout='exited\n')]
        with patch.object(miner_log.miner_runtime,'configuration',return_value={}), patch.object(miner_log,'run',side_effect=results) as run:
            first=miner_log.snapshot('worker')
            self.assertEqual(first['state'],'exited')
            self.assertTrue(first['available'])
            self.assertEqual(first,miner_log.snapshot('worker'))
            self.assertEqual(run.call_count,2)
            self.assertEqual(run.call_args_list[0].args[0],['docker','logs','--timestamps','--tail','200','flop-testnet-01-worker-1'])

    def test_untrusted_source_never_reaches_process(self):
        with patch.object(miner_log,'run') as run:
            for source in ['devnet','worker; rm -rf /','../miner.env']:
                with self.assertRaises(ValueError):miner_log.snapshot(source)
            run.assert_not_called()

    def test_process_errors_never_expose_raw_output(self):
        with patch.object(miner_log.miner_runtime,'configuration',return_value={}), patch.object(miner_log,'run',side_effect=[SimpleNamespace(returncode=1,stdout='private process error'),SimpleNamespace(returncode=1,stdout='private state')]):
            result=miner_log.snapshot('worker')
        self.assertFalse(result['available'])
        self.assertEqual(result['text'],'')
        self.assertNotIn('private',str(result))

    def test_stderr_is_included_in_log_read(self):
        with patch.object(miner_log.subprocess,'run') as run:
            miner_log.run(['docker','logs','fixed-name'])
            self.assertEqual(run.call_args.kwargs['stderr'],subprocess.STDOUT)


if __name__=='__main__':unittest.main()
