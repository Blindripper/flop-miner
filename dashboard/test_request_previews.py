import asyncio
import http.client
import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch

import backend_activity as monitor
import request_previews
import server


class TestCapture(unittest.IsolatedAsyncioTestCase):
    async def test_previews_expire_without_a_new_request_or_read(self):
        wrapper = monitor.Activity(None, 'fixture-secret')
        with patch.object(monitor, 'RETENTION_SECONDS', 0.01):
            wrapper.remember({'_at': monitor.time.monotonic(), 'prompt': 'test', 'answer': 'test'})
            self.assertEqual(len(wrapper.recent), 1)
            await asyncio.sleep(0.03)
            self.assertEqual(len(wrapper.recent), 0)
            self.assertIsNone(wrapper.expiry_timer)

    async def invoke(self, wrapper, request, response, path='/v1/chat/completions', token='fixture-secret', status=200):
        sent = []
        messages = [{'type': 'http.request', 'body': request[:7], 'more_body': True},
                    {'type': 'http.request', 'body': request[7:], 'more_body': False}]
        received = []

        async def receive():
            message = messages.pop(0)
            received.append(message)
            return message

        async def send(message):
            sent.append(message)

        async def app(scope, receive, send):
            first = await receive()
            second = await receive()
            self.assertEqual(first['body'] + second['body'], request)
            await send({'type': 'http.response.start', 'status': status})
            await send({'type': 'http.response.body', 'body': response[:13], 'more_body': True})
            await send({'type': 'http.response.body', 'body': response[13:], 'more_body': False})

        wrapper.app = app
        await wrapper({'type': 'http', 'method': 'POST', 'path': path,
                       'headers': [(b'authorization', ('Bearer '+token).encode())]}, receive, send)
        self.assertEqual(b''.join(m.get('body', b'') for m in sent), response)
        self.assertEqual(len(received), 2)
        return [wrapper.requests(row['id'])['entries'][0] for row in wrapper.requests()['entries']]

    async def test_split_bodies_pair_exactly_and_only_preview_text_leaves_monitor(self):
        wrapper = monitor.Activity(None, 'fixture-secret')
        for i in range(2):
            request = json.dumps({'model': 'test', 'prompt': f'Frage {i} fixture-secret https://private.test/token',
                                  'toploc': {'task_hash': str(i)*64, 'turn': i, 'seed': 'never expose'}}).encode()
            response = json.dumps({'choices': [{'message': {'content': f'Antwort {i}'}, 'finish_reason': 'stop'}],
                                   'usage': {'prompt_tokens': 10, 'private': 'hidden'}, 'toploc': {'lanes': [123]}}).encode()
            entries = await self.invoke(wrapper, request, response)
            self.assertEqual(entries[0]['answer'], f'Antwort {i}')
            self.assertEqual(entries[0]['task_hash'], str(i)*64)
            self.assertEqual(entries[0]['turn'], i)
        self.assertNotEqual(entries[0]['id'], entries[1]['id'])
        serialized = json.dumps(entries)
        for secret in ('fixture-secret', 'https://private', 'never expose', 'lanes', 'hidden'):
            self.assertNotIn(secret, serialized)
        self.assertEqual(wrapper.status()['completed'], 2)
        self.assertNotIn('prompt', json.dumps(wrapper.status()))

    async def test_auth_calibration_and_non_json_responses(self):
        wrapper = monitor.Activity(None, 'fixture-secret')
        self.assertEqual(await self.invoke(wrapper, b'{}', b'{}', token='wrong'), [])
        self.assertEqual(await self.invoke(wrapper, b'{}', b'{}', path='/v1/calibration/generate'), [])
        entries = await self.invoke(wrapper, b'{"messages":[{"role":"user","content":"Hallo"}]}', b'internal error', status=500)
        self.assertFalse(entries[0]['ok'])
        self.assertEqual(entries[0]['prompt'], '[user]\nHallo')
        self.assertTrue(entries[0]['answer_unavailable'])
        self.assertEqual(wrapper.status()['failed'], 1)

    async def test_limits_and_expiry_do_not_truncate_wire_payloads(self):
        wrapper = monitor.Activity(None, 'fixture-secret')
        with patch.object(monitor, 'BODY_LIMIT', 40):
            entries = await self.invoke(wrapper, json.dumps({'prompt': 'x'*100}).encode(), b'{}')
        self.assertTrue(entries[0]['prompt_unavailable'])
        for i in range(monitor.HISTORY_LIMIT + 1):
            answer = json.dumps({'choices':[{'message':{'content':'a'*12000+' end'}}]}).encode()
            entries = await self.invoke(wrapper, json.dumps({'prompt': 'z'*9000}).encode(), answer)
        self.assertEqual(len(entries), monitor.HISTORY_LIMIT)
        self.assertEqual(entries[0]['prompt'], 'z'*9000)
        self.assertEqual(entries[0]['answer'], 'a'*12000+' end')
        self.assertNotIn('prompt', wrapper.requests()['entries'][0])
        self.assertTrue(entries[-1]['prompt'].endswith('zzz'))
        with patch.object(monitor.time, 'monotonic', return_value=wrapper.recent[-1]['_at']+86401):
            wrapper.expire_previews()
            self.assertEqual(len(wrapper.recent), 0)

    async def test_internal_endpoint_never_exposes_content_without_auth(self):
        wrapper = monitor.Activity(None, 'fixture-secret')
        wrapper.recent.append({'id':'test', '_at': monitor.time.monotonic(), 'prompt': 'private prompt'})
        for headers, expected in [([], 401), ([(b'authorization', b'Bearer fixture-secret')], 200)]:
            sent = []
            async def send(message):
                sent.append(message)
            await wrapper({'type': 'http', 'method': 'GET', 'path': '/internal/flop-requests','query_string':b'id=test', 'headers': headers}, None, send)
            self.assertEqual(sent[0]['status'], expected)
            self.assertEqual(b'private prompt' in sent[1]['body'], expected == 200)


class TestPreviewProxy(unittest.TestCase):
    def test_dashboard_requires_login_and_matching_network_identity(self):
        with tempfile.TemporaryDirectory() as directory:
            token = Path(directory)/'token';token.write_text('fixture')
            config = {'mode': 'dashboard', 'allowed_logins': ['operator'], 'agent_url': 'http://127.0.0.1', 'agent_token_file': str(token)}
            with patch.dict(server.CONFIG, config, clear=True), patch.object(server, 'curl_json') as proxy:
                httpd = server.ThreadingHTTPServer(('127.0.0.1', 0), server.Handler)
                thread = threading.Thread(target=httpd.serve_forever, daemon=True);thread.start()
                client = http.client.HTTPConnection(*httpd.server_address, timeout=3)
                try:
                    client.request('GET', '/api/request-previews')
                    reply = client.getresponse();self.assertEqual(reply.status, 401);reply.read()
                    proxy.assert_not_called()
                    proxy.return_value = {'ok': True, 'data': {'network': 'devnet', 'entries': [{'prompt': 'wrong network'}]}}
                    client.request('GET', '/api/request-previews', headers={'Tailscale-User-Login': 'operator'})
                    reply = client.getresponse();self.assertEqual(reply.status, 502)
                    self.assertNotIn(b'wrong network', reply.read())
                    data = {'network': 'testnet', 'genesis': server.testnet.GENESIS, 'available': True, 'entries': []}
                    proxy.return_value = {'ok': True, 'data': data}
                    client.request('GET', '/api/request-previews', headers={'Tailscale-User-Login': 'operator'})
                    reply = client.getresponse();self.assertEqual(reply.status, 200)
                    self.assertEqual(json.loads(reply.read()), data)
                    entry_id = 'a'*32+':'+'b'*32
                    client.request('GET', '/api/request-previews?id='+entry_id, headers={'Tailscale-User-Login': 'operator'})
                    reply = client.getresponse();self.assertEqual(reply.status, 200);reply.read()
                    self.assertTrue(proxy.call_args.args[0].endswith('?id='+entry_id))
                    self.assertGreater(proxy.call_args.kwargs['max_bytes'], 2000000)
                    client.request('GET', '/api/request-previews?id=invalid', headers={'Tailscale-User-Login': 'operator'})
                    reply=client.getresponse();self.assertEqual(reply.status,400);reply.read()
                finally:
                    client.close();httpd.shutdown();httpd.server_close();thread.join()

    def test_unavailable_backend_does_not_return_stale_content(self):
        from types import SimpleNamespace
        with patch.dict(request_previews.CACHE, {}, clear=True), patch.object(request_previews.miner_runtime, 'command', return_value=SimpleNamespace(returncode=1, stdout='')):
            data = request_previews.snapshot()
            self.assertFalse(data['available'])
            self.assertEqual(data['entries'], [])


if __name__ == '__main__':
    unittest.main()
