import http.client
import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch
import server


class TestConsoleIsolation(unittest.TestCase):
    def test_linux_lifecycle_fallback_and_partial_windows_configuration(self):
        from unittest.mock import MagicMock
        options=[({},202),({'windows_url':'http://127.0.0.1:18768'},503),({'windows_token_file':'configured-later'},503)]
        for windows_fields,expected in options:
            with self.subTest(windows_fields=windows_fields),tempfile.TemporaryDirectory() as directory:
                token=Path(directory)/'token';token.write_text('fixture')
                config={'mode':'dashboard','allowed_logins':['operator'],'public_origin':'https://private.example','agent_url':'http://127.0.0.1:8766','agent_token_file':str(token),**windows_fields}
                with patch.dict(server.CONFIG,config,clear=True),patch('urllib.request.urlopen') as post:
                    response=MagicMock();response.status=202;response.read.side_effect=lambda *args:b'{"ok":true}'
                    post.return_value.__enter__.return_value=response
                    httpd=server.ThreadingHTTPServer(('127.0.0.1',0),server.Handler);thread=threading.Thread(target=httpd.serve_forever,daemon=True);thread.start()
                    client=http.client.HTTPConnection(*httpd.server_address,timeout=3)
                    try:
                        for action in ['start','stop']:
                            client.request('POST','/api/action',json.dumps({'action':action}),headers={'Tailscale-User-Login':'operator','Origin':config['public_origin'],'X-CSRF-Token':server.CSRF})
                            reply=client.getresponse();self.assertEqual(reply.status,expected);reply.read()
                        if expected==202:self.assertEqual(post.call_args.args[0].full_url,'http://127.0.0.1:8766/api/action')
                        else:post.assert_not_called()
                    finally:client.close();httpd.shutdown();httpd.server_close();thread.join()

    def test_historical_host_survives_dashboard_restart_without_looking_live(self):
        data={'network':'testnet','checked_at':'2026-11-27T18:00:00+00:00','statistics':{'retained':True},'model_market':{'complete_24h':True}}
        with tempfile.TemporaryDirectory() as directory,patch.object(server,'ROOT',Path(directory)):
            server.remember_host(data)
            self.assertEqual(server.previous_host(),data)
            self.assertEqual((Path(directory)/'last-host.json').stat().st_mode&0o077,0 if __import__('os').name!='nt' else (Path(directory)/'last-host.json').stat().st_mode&0o077)

    def test_start_stop_are_proxied_to_windows_with_existing_csrf_protection(self):
        import io
        from unittest.mock import MagicMock
        with tempfile.TemporaryDirectory() as directory:
            token=Path(directory)/'token';token.write_text('fixture')
            config={'mode':'dashboard','allowed_logins':['operator'],'public_origin':'https://private.example','windows_url':'http://127.0.0.1:18768','windows_token_file':str(token),'agent_url':'http://127.0.0.1:18766','agent_token_file':str(token)}
            with patch.dict(server.CONFIG,config,clear=True),patch('urllib.request.urlopen') as post:
                response=MagicMock();response.status=202;response.read.side_effect=lambda *args:b'{"ok":true}'
                post.return_value.__enter__.return_value=response
                httpd=server.ThreadingHTTPServer(('127.0.0.1',0),server.Handler);thread=threading.Thread(target=httpd.serve_forever,daemon=True);thread.start()
                client=http.client.HTTPConnection(*httpd.server_address,timeout=3)
                try:
                    for action in ['start','stop']:
                        client.request('POST','/api/action',json.dumps({'action':action}),headers={'Tailscale-User-Login':'operator','Origin':config['public_origin'],'X-CSRF-Token':server.CSRF})
                        reply=client.getresponse();self.assertEqual(reply.status,202);reply.read()
                        self.assertEqual(post.call_args.args[0].full_url,'http://127.0.0.1:18768/api/action')
                finally:client.close();httpd.shutdown();httpd.server_close();thread.join()

    def test_controller_rejects_foreign_or_stale_identity(self):
        from datetime import datetime,timezone,timedelta
        with tempfile.TemporaryDirectory() as directory:
            token=Path(directory)/'token';token.write_text('fixture')
            for network,age,expected in [('testnet',0,True),('devnet',0,False),('testnet',120,False)]:
                data={'network':network,'genesis':server.testnet.GENESIS,'updated_at':(datetime.now(timezone.utc)-timedelta(seconds=age)).isoformat()}
                with patch.dict(server.CONFIG,{'windows_url':'http://127.0.0.1:18768','windows_token_file':str(token)},clear=True),patch.object(server,'curl_json',return_value={'ok':True,'data':data}):
                    self.assertEqual(server.controller_status() is not None,expected)

    def test_gpu_queries_pause_only_when_both_miner_containers_are_confirmed_stopped(self):
        from types import SimpleNamespace
        for enabled,worker,backend,expected in [(False,False,False,True),(True,False,False,False),(False,True,False,False),(False,False,True,False),(False,None,None,False)]:
            miner={'installed':True,'worker_running':worker,'backend_running':backend}
            saved={'admission-control.json':{'enabled':enabled},'model-market.json':{'gpu':{'name':'RTX 5080','memory_mib':16303}}}
            with self.subTest(enabled=enabled,worker=worker,backend=backend), patch.object(server.miner_runtime,'observe',return_value=miner), patch.object(server.miner_runtime,'read_json',side_effect=lambda n,fallback=None:saved.get(n,fallback)), patch.object(server,'run',return_value={'ok':False,'output':''}) as run, patch.object(server.shutil,'disk_usage',return_value=SimpleNamespace(free=1024**3)), patch.object(server.statistics_store,'summary',return_value={}), patch.object(server.model_market,'public_snapshot',return_value={}), patch.object(server.model_strategy,'public_snapshot',return_value={}):
                result=server.local_status()
                gpu_calls=[c for c in run.call_args_list if 'nvidia-smi' in c.args[0][0]]
                self.assertEqual(result['gpu_monitoring_paused'],expected)
                self.assertEqual(len(gpu_calls),int(not expected))
                if expected:
                    self.assertEqual(result['gpus'][0]['name'],'RTX 5080')
                    self.assertNotIn('utilization',result['gpus'][0])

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
