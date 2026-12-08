import asyncio
import datetime as dt
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import backend_activity
import statistics_store as store


class TestStatistics(unittest.TestCase):
    def test_paused_sampler_does_not_query_gpu_or_write_zero_samples(self):
        import miner_runtime
        with patch.object(miner_runtime,'read_json',return_value={'enabled':False}),patch.object(store,'SERVICE',{}),patch.object(store.subprocess,'run') as run,patch.object(store,'connection') as connection,patch.object(store.time,'sleep',side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):store.sample_loop()
            run.assert_not_called();connection.assert_not_called()

    def test_running_container_keeps_statistics_sampling_even_if_stop_was_blocked(self):
        import miner_runtime
        for enabled,services,paused in [(False,{},True),(False,{'worker':{'running':False},'backend':{'running':False}},True),(False,{'worker':{'running':True}},False),(False,{'backend':{'running':True}},False),(True,{},False)]:
            with self.subTest(enabled=enabled,services=services),patch.object(miner_runtime,'read_json',return_value={'enabled':enabled}),patch.object(store,'SERVICE',services):
                self.assertEqual(store.gpu_sampling_paused(),paused)

    def test_duplicate_receipt_and_uint128_are_exact(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(store.threading.Thread, 'start'):
            store.init(Path(directory)/'testnet.sqlite3')
            raw=2**128-1
            line='2026-11-26T19:00:00Z [session] settle cooperative tx=0x'+'a'*64+f' gn=1 minerPaid={raw}'
            with store.connection() as db:
                store.ingest_lines(db,[line,line],'a')
                store.ingest_lines(db,[line],'b')
            result=store.summary(None)
            self.assertEqual(result['totals']['settlements'],1)
            self.assertEqual(result['totals']['paid_raw'],str(raw))
            self.assertEqual(result['totals']['paid_flop'],store.amount(raw))
            self.assertIsNone(store.parse_event(line.replace(str(raw),str(2**128)),'a'))
            self.assertIsNone(store.parse_event('2026-11-26T19:00:00Z private key: secret','a'))
            for suffix in [' toploc=yes',' toploc=omit','']:
                turn=store.parse_event('2026-11-26T19:00:00Z [session] turn 1 g_n=42 unacked=42'+suffix,'a')
                self.assertEqual(turn[2],'turn')
                self.assertEqual(turn[3]['toploc'],suffix==' toploc=yes')

    def test_turn_failure_retains_only_exact_session_evidence(self):
        prefix = '2026-11-26T19:00:00Z [session] turn-failed '
        channel = '0x' + 'ab' * 32
        failure = {'channelId': channel, 'turnIndex': 0, 'reason': 'client_disconnect',
                   'requestId': 'private request', 'prompt': 'private prompt'}
        event = store.parse_event(prefix + json.dumps(failure), 'worker')
        self.assertEqual(event[2:], ('turn_failed', {'channel': channel, 'turn': 0, 'reason': 'client_disconnect'}))
        for invalid in ({'channelId': channel[:14]}, {'turnIndex': True}, {'turnIndex': 2**32}):
            self.assertIsNone(store.parse_event(prefix + json.dumps({**failure, **invalid}), 'worker'))
        self.assertIsNone(store.parse_event(prefix + '{malformed', 'worker'))
        event = store.parse_event(prefix + json.dumps({**failure, 'reason': 'private failure'}), 'worker')
        self.assertEqual(event[3]['reason'], 'turn_failed')

    def test_foreign_network_database_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(store.threading.Thread,'start'):
            path=Path(directory)/'testnet.sqlite3'
            store.init(path)
            with store.connection() as db:
                db.execute("UPDATE meta SET v='devnet' WHERE k='genesis'")
            with self.assertRaises(ValueError):store.init(path)

    def test_berlin_calendar_retains_distinct_dst_hours(self):
        events=[{'kind':'turn','time':stamp,'gn':'7'} for stamp in ['2026-10-25T00:30:00+00:00','2026-10-25T01:30:00+00:00']]
        events.append({'kind':'ack','time':events[0]['time'],'gn':'999'})
        now=dt.datetime.fromisoformat('2026-10-25T01:45:00+00:00').timestamp()
        result=store.gn_calendar(events,now)
        self.assertEqual(result['totals']['hour'],'7')
        self.assertEqual(result['totals']['day'],'14')
        self.assertEqual(len(result['history']['hour']),2)

    def test_activity_preserves_stream_and_counts_failure(self):
        async def scenario(fail=False):
            sent=[]
            payload={'type':'http.request','body':b'private prompt','more_body':False}
            async def receive():return payload
            async def send(message):sent.append(message)
            async def app(scope,receive,send):
                self.assertIs(await receive(),payload)
                self.assertEqual(monitor.status()['running'],1)
                await send({'type':'http.response.start','status':200})
                await send({'type':'http.response.body','body':b'exact chunk','more_body':True})
                if fail:raise RuntimeError('stream failed')
                await send({'type':'http.response.body','body':b'final','more_body':False})
            monitor=backend_activity.Activity(app,'secret')
            scope={'type':'http','method':'POST','path':'/v1/chat/completions','headers':[(b'authorization',b'Bearer secret')]}
            if fail:
                with self.assertRaises(RuntimeError):await monitor(scope,receive,send)
            else:await monitor(scope,receive,send)
            self.assertEqual(monitor.status()['completed'],int(not fail))
            self.assertEqual(monitor.status()['failed'],int(fail))
            self.assertEqual(monitor.status()['running'],0)
            self.assertEqual(sent[1]['body'],b'exact chunk')
            self.assertNotIn('private prompt',json.dumps(monitor.status()))
            sent.clear()
            await monitor({'type':'http','path':'/internal/flop-activity','headers':[]},receive,send)
            self.assertEqual(sent[0]['status'],401)
        asyncio.run(scenario())
        asyncio.run(scenario(True))


if __name__=='__main__':unittest.main()
