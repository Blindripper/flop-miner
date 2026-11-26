import http.client
import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch
import server


class TestConsoleIsolation(unittest.TestCase):
    def test_log_proxy_requires_login_and_testnet_identity(self):
        with tempfile.TemporaryDirectory() as directory:
            token=Path(directory)/'token';token.write_text('fixture')
            config={'mode':'dashboard','allowed_logins':['operator'],'agent_url':'http://127.0.0.1', 'agent_token_file':str(token)}
            with patch.dict(server.CONFIG,config,clear=True), patch.object(server,'curl_json') as proxy:
                httpd=server.ThreadingHTTPServer(('127.0.0.1',0),server.Handler)
                thread=threading.Thread(target=httpd.serve_forever,daemon=True);thread.start()
                client=http.client.HTTPConnection(*httpd.server_address,timeout=3)
                try:
                    client.request('GET','/api/testnet-log?source=worker')
                    response=client.getresponse();self.assertEqual(response.status,401);response.read()
                    proxy.assert_not_called()
                    headers={'Tailscale-User-Login':'operator'}
                    client.request('GET','/api/testnet-log?source=devnet',headers=headers)
                    response=client.getresponse();self.assertEqual(response.status,400);response.read()
                    proxy.assert_not_called()
                    proxy.return_value={'ok':True,'data':{'network':'devnet','text':'old logs'}}
                    client.request('GET','/api/testnet-log?source=worker',headers=headers)
                    response=client.getresponse();self.assertEqual(response.status,502)
                    self.assertNotIn('old logs',response.read().decode())
                    data={'network':'testnet','genesis':server.testnet.GENESIS,'source':'worker','available':True,'text':'new logs'}
                    proxy.return_value={'ok':True,'data':data}
                    client.request('GET','/api/testnet-log?source=worker',headers=headers)
                    response=client.getresponse();self.assertEqual(response.status,200)
                    self.assertEqual(json.loads(response.read()),data)
                finally:
                    client.close();httpd.shutdown();httpd.server_close();thread.join()

    def test_browser_actions_require_origin_and_current_csrf(self):
        config = {'mode': 'dashboard', 'allowed_logins': ['operator'], 'public_origin': 'https://private.example'}
        with patch.dict(server.CONFIG, config, clear=True), patch.object(server.miner_runtime, 'submit') as submit:
            httpd = server.ThreadingHTTPServer(('127.0.0.1', 0), server.Handler)
            thread = threading.Thread(target=httpd.serve_forever, daemon=True)
            thread.start()
            client = http.client.HTTPConnection(*httpd.server_address, timeout=3)
            try:
                for headers in ({'Tailscale-User-Login': 'operator'},
                                {'Tailscale-User-Login': 'operator', 'Origin': config['public_origin'], 'X-CSRF-Token': 'wrong'}):
                    client.request('POST', '/api/action', json.dumps({'action': 'start'}), headers=headers)
                    response = client.getresponse()
                    self.assertEqual(response.status, 403)
                    response.read()
                submit.assert_not_called()
            finally:
                client.close()
                httpd.shutdown()
                httpd.server_close()
                thread.join()

    def test_old_agent_payload_is_not_exposed(self):
        old = {'ok': True, 'data': {'host': {'statistics': {'paid': '1000'}, 'readiness': {'registered': True}}}}
        with tempfile.TemporaryDirectory() as directory:
            token = Path(directory)/'token'
            token.write_text('test')
            with patch.dict(server.CONFIG, {'mode': 'dashboard', 'agent_url': 'http://127.0.0.1', 'agent_token_file': str(token)}, clear=True), patch.object(server, 'curl_json', return_value=old), patch.object(server.testnet, 'collect', return_value={'genesis_ok': True}):
                result = server.collect()
        self.assertEqual(result['network'], 'testnet')
        self.assertIsNone(result['host'])
        self.assertNotIn('sources', result)

    def test_old_routes_and_commands_cannot_reach_miner(self):
        config = {'mode': 'dashboard', 'allowed_logins': ['operator'], 'public_origin': 'https://private.example'}
        with patch.dict(server.CONFIG, config, clear=True):
            httpd = server.ThreadingHTTPServer(('127.0.0.1', 0), server.Handler)
            thread = threading.Thread(target=httpd.serve_forever, daemon=True)
            thread.start()
            client = http.client.HTTPConnection(*httpd.server_address, timeout=3)
            try:
                client.request('GET', '/api/status')
                response = client.getresponse()
                self.assertEqual(response.status, 401)
                response.read()
                for route in ('/api/miner-log', '/api/operation', '/statistics.js', '/controls.js'):
                    client.request('GET', route, headers={'Tailscale-User-Login': 'operator'})
                    response = client.getresponse()
                    self.assertEqual(response.status, 404)
                    response.read()
                client.request('POST', '/api/action', json.dumps({'action': 'stack-start'}), headers={
                    'Tailscale-User-Login': 'operator', 'Origin': config['public_origin'], 'X-CSRF-Token': server.CSRF})
                response = client.getresponse()
                self.assertEqual(response.status, 400)
                self.assertFalse(json.loads(response.read())['ok'])
            finally:
                client.close()
                httpd.shutdown()
                httpd.server_close()
                thread.join()


if __name__ == '__main__':
    unittest.main()
