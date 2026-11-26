"""Keep WSL reachable and start the existing Docker Desktop once at Windows login."""
import argparse
import hmac
import json
import os
from pathlib import Path
import subprocess
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

CONFIG = {}
STATUS = {'enabled': True, 'running': False, 'network': 'testnet', 'phase': 'Connecting hardware supervisor'}
LOCK = threading.Lock()
SYSTEM32 = Path(os.environ.get('SystemRoot', r'C:\Windows'))/'System32'


def start_docker_once():
    desktop = Path(os.environ.get('LOCALAPPDATA', ''))/'Programs/DockerDesktop/Docker Desktop.exe'
    try:
        check = subprocess.run([str(SYSTEM32/'tasklist.exe'), '/FI', 'IMAGENAME eq com.docker.backend.exe',
                                '/FO', 'CSV', '/NH'], capture_output=True, text=True, timeout=8,
                               creationflags=subprocess.CREATE_NO_WINDOW)
        if 'com.docker.backend.exe' not in check.stdout.lower() and desktop.is_file():
            info = subprocess.STARTUPINFO()
            info.dwFlags |= subprocess.STARTF_USESHOWWINDOW
            info.wShowWindow = subprocess.SW_HIDE
            subprocess.Popen([str(desktop)], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL, startupinfo=info,
                             creationflags=subprocess.CREATE_NO_WINDOW)
    except (OSError, subprocess.TimeoutExpired):
        pass


def observe_loop():
    while True:
        try:
            # A long-lived WSL client prevents systemd-only idle shutdown.
            process = subprocess.Popen([str(SYSTEM32/'wsl.exe'), '-d', 'Ubuntu-24.04', '-u', 'root', '--',
                'bash', '-lc', 'systemctl start flop-agent.service flop-tunnel.service && exec sleep infinity'],
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                creationflags=subprocess.CREATE_NO_WINDOW)
            with LOCK:
                STATUS.update(phase='Testnet hardware supervisor active', observer_pid=process.pid)
            process.wait()
        except OSError:
            pass
        with LOCK:
            STATUS.update(phase='Reconnecting hardware supervisor', observer_pid=None)
        time.sleep(10)


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def reply(self, data, code=200):
        body = json.dumps(data, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        self.wfile.write(body)

    def authorized(self):
        expected = 'Bearer '+Path(CONFIG['token_file']).read_text().strip()
        return hmac.compare_digest(self.headers.get('Authorization', ''), expected)

    def do_GET(self):
        if not self.authorized():
            return self.reply({'error': 'Unauthorized'}, 401)
        if self.path != '/api/operation':
            return self.reply({'error': 'Not found'}, 404)
        with LOCK:
            self.reply(dict(STATUS))

    def do_POST(self):
        if not self.authorized():
            return self.reply({'error': 'Unauthorized'}, 401)
        self.reply({'ok': False, 'error': 'Testnet miner not approved yet; start/stop actions unavailable.'}, 409)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--config', required=True)
    CONFIG.update(json.loads(Path(parser.parse_args().config).read_text()))
    start_docker_once()
    httpd = ThreadingHTTPServer(('127.0.0.1', 8768), Handler)
    threading.Thread(target=observe_loop, daemon=True).start()
    httpd.serve_forever()


if __name__ == '__main__':
    main()
