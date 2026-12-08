"""Regression tests for the pinned vLLM request lifecycle."""

import runpy
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace


patch = runpy.run_path(str(Path(__file__).with_name('patch-inference-cancellation.py')))
ns = {}
exec(patch['HELPERS'], ns)
generate = ns['generate_cancellable']
InferenceCancelled = ns['InferenceCancelled']


class Engine:
    def __init__(self, disconnected, cancel, fail=False):
        self.llm_engine = self
        self.disconnected = disconnected
        self.cancel = cancel
        self.fail = fail
        self.steps = 0
        self.abort_calls = []
        self.enqueued = False

    def enqueue(self, prompts, sampling, *, use_tqdm):
        self.enqueued = True
        return ['target-internal-id']

    def has_unfinished_requests(self):
        return self.steps < 2

    def step(self):
        self.steps += 1
        if self.fail:
            raise RuntimeError('step failed')
        if self.cancel:
            self.disconnected.set()
        return [SimpleNamespace(finished=self.steps == 2)]

    def abort_request(self, ids, *, internal):
        self.abort_calls.append((ids, internal))


class TestInferenceCancellation(unittest.TestCase):
    def test_disconnect_skips_the_next_decode_step(self):
        event = threading.Event()
        engine = Engine(event, cancel=True)
        with self.assertRaises(InferenceCancelled):
            generate(engine, 'prompt', object(), event)
        self.assertEqual(engine.steps, 1)
        self.assertEqual(engine.abort_calls, [(['target-internal-id'], True)])

    def test_success_and_already_disconnected(self):
        event = threading.Event()
        engine = Engine(event, cancel=False)
        self.assertTrue(generate(engine, 'prompt', object(), event)[0].finished)
        self.assertEqual(engine.abort_calls, [])
        event.set()
        engine = Engine(event, cancel=False)
        with self.assertRaises(InferenceCancelled):
            generate(engine, 'prompt', object(), event)
        self.assertFalse(engine.enqueued)

    def test_vllm_execution_error_releases_its_request(self):
        event = threading.Event()
        engine = Engine(event, cancel=False, fail=True)
        with self.assertRaisesRegex(RuntimeError, 'step failed'):
            generate(engine, 'prompt', object(), event)
        self.assertEqual(engine.abort_calls, [(['target-internal-id'], True)])


if __name__ == '__main__':
    unittest.main()
