"""Transparent ASGI counter with bounded, authenticated in-memory content previews."""
from collections import deque
import asyncio
import datetime as dt
import hmac
import json
import os
import re
import runpy
import time
import uuid
from urllib.parse import parse_qs

BODY_LIMIT = 2 * 1024 * 1024
HISTORY_BYTES = 16 * 1024 * 1024
HISTORY_LIMIT = 20
RETENTION_SECONDS = 86400


def utc():
    return dt.datetime.now(dt.timezone.utc).isoformat()


def object_body(body, clipped):
    if clipped:
        return None
    try:
        value = json.loads(body)
        return value if isinstance(value, dict) else None
    except (ValueError, UnicodeError):
        return None


def text_content(value):
    """Only textual chat fields; never copy TOPLOC evidence, headers or credentials."""
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        return '\n'.join(text_content(item) for item in value)
    if isinstance(value, dict):
        parts = []
        if isinstance(value.get('role'), str):
            parts.append('[' + value['role'] + ']')
        for key in ('content', 'text', 'messages', 'input'):
            if key in value:
                parts.append(text_content(value[key]))
        if isinstance(value.get('tool_calls'), list):
            for call in value['tool_calls']:
                function = call.get('function', {}) if isinstance(call, dict) else {}
                if isinstance(function, dict):
                    parts.extend(text_content(function.get(k)) for k in ('name', 'arguments'))
        return '\n'.join(p for p in parts if p)
    return ''


class Activity:
    def __init__(self, app, token):
        self.app, self.token = app, token
        self.boot_id = uuid.uuid4().hex
        self.active = {}
        self.completed = 0
        self.failed = 0
        self.last_finished = None
        self.recent = deque(maxlen=HISTORY_LIMIT)
        self.expiry_timer = None
        self.secrets = [v for k, v in os.environ.items() if v and len(v) >= 8 and
                        any(part in k for part in ('TOKEN', 'PASSWORD', 'API_KEY', 'SECRET'))]
        if token:
            self.secrets.append(token)

    def preview(self, value):
        value = text_content(value)
        for secret in sorted(self.secrets, key=len, reverse=True):
            value = value.replace(secret, '[privat]')
        value = re.sub(r'(?i)bearer\s+[^\s"\',;]+', 'Bearer [privat]', value)
        value = re.sub(r'(?i)(?:https?|wss?)://[^\s<>"\']+', '[URL ausgeblendet]', value)
        return value

    def remember(self, row):
        row['_bytes'] = sum(len(row[key].encode()) for key in ('prompt', 'answer'))
        self.recent.append(row)
        size = sum(item['_bytes'] for item in self.recent)
        while size > HISTORY_BYTES:
            size -= self.recent.popleft()['_bytes']
        self.expire_previews()

    def expire_previews(self):
        if self.expiry_timer is not None:
            self.expiry_timer.cancel()
            self.expiry_timer = None
        now = time.monotonic()
        while self.recent and now - self.recent[0]['_at'] >= RETENTION_SECONDS:
            self.recent.popleft()
        if self.recent:
            delay = self.recent[0]['_at'] + RETENTION_SECONDS - now
            self.expiry_timer = asyncio.get_running_loop().call_later(delay, self.expire_previews)

    def requests(self, entry_id=None):
        self.expire_previews()
        entries = [
            {k: v for k, v in row.items() if not k.startswith('_') and (entry_id or k not in ('prompt', 'answer'))}
            for row in reversed(self.recent) if entry_id is None or row['id'] == entry_id
        ]
        return {'schema': 'flop.request-previews.v1', 'boot_id': self.boot_id,
                'checked_at': utc(), 'available': True, 'limit': HISTORY_LIMIT,
                'body_limit': BODY_LIMIT, 'retention_seconds': RETENTION_SECONDS,
                'detail_on_demand': True, 'entries': entries}

    def status(self):
        return {'boot_id':self.boot_id, 'checked_at':dt.datetime.now(dt.timezone.utc).isoformat(),
                'running':len(self.active), 'inference_running':sum(v[1]=='inference' for v in self.active.values()),
                'calibration_running':sum(v[1]=='calibration' for v in self.active.values()),
                'oldest_running_seconds':round(max((time.monotonic()-v[0] for v in self.active.values()),default=0),2),
                'completed':self.completed,'failed':self.failed,'last_finished':self.last_finished}

    async def __call__(self, scope, receive, send):
        if scope['type'] != 'http':
            return await self.app(scope,receive,send)
        headers=dict(scope.get('headers',[]))
        authorized=bool(self.token) and hmac.compare_digest(headers.get(b'authorization',b''),('Bearer '+self.token).encode())
        if scope['path'] in ('/internal/flop-activity', '/internal/flop-requests'):
            code=200 if authorized else 401
            entry_id = parse_qs(scope.get('query_string', b'').decode('ascii', errors='ignore')).get('id', [None])[0]
            value = (self.requests(entry_id) if scope['path']=='/internal/flop-requests' else self.status()) if authorized else {'error':'unauthorized'}
            body=json.dumps(value, ensure_ascii=False).encode()
            await send({'type':'http.response.start','status':code,'headers':[(b'content-type',b'application/json'),(b'cache-control',b'no-store')]})
            return await send({'type':'http.response.body','body':body})
        tracked=authorized and scope.get('method')=='POST' and scope['path'] in ('/v1/chat/completions','/v1/calibration/generate')
        if not tracked:return await self.app(scope,receive,send)
        identifier=uuid.uuid4().hex
        kind='inference' if scope['path']=='/v1/chat/completions' else 'calibration'
        self.active[identifier]=(time.monotonic(),kind)
        request_body, response_body = bytearray(), bytearray()
        request_clipped = response_clipped = False
        started_at = utc()
        code=None
        returned=False
        async def observed_receive():
            nonlocal request_clipped
            message = await receive()
            if kind == 'inference' and message['type'] == 'http.request':
                chunk = message.get('body', b'')
                remaining = BODY_LIMIT - len(request_body)
                request_body.extend(chunk[:remaining])
                request_clipped |= len(chunk) > remaining
            return message
        async def observed_send(message):
            nonlocal code, response_clipped
            if message['type']=='http.response.start':code=message['status']
            if kind == 'inference' and message['type'] == 'http.response.body':
                chunk = message.get('body', b'')
                remaining = BODY_LIMIT - len(response_body)
                response_body.extend(chunk[:remaining])
                response_clipped |= len(chunk) > remaining
            await send(message)
        try:
            # Original ASGI messages and bodies pass through untouched.
            await self.app(scope,observed_receive,observed_send)
            returned=True
        finally:
            started,_=self.active.pop(identifier)
            success=returned and code is not None and 200<=code<300
            self.completed+=int(success);self.failed+=int(not success)
            self.last_finished={'time':dt.datetime.now(dt.timezone.utc).isoformat(),'kind':kind,
                                'ok':success,'duration_seconds':round(time.monotonic()-started,3)}
            if kind == 'inference':
                # Preview failures must never change inference success or its wire payload.
                try:
                    request = object_body(request_body, request_clipped) or {}
                    response = object_body(response_body, response_clipped) or {}
                    prompt = self.preview(request.get('prompt') or request.get('messages') or request.get('chat_request'))
                    choices = response.get('choices') or []
                    choice = choices[0] if isinstance(choices, list) and choices and isinstance(choices[0], dict) else {}
                    answer = self.preview(choice.get('message') or choice.get('text'))
                    binding = request.get('toploc') or {}
                    task = binding.get('task_hash') if isinstance(binding, dict) else None
                    turn = binding.get('turn') if isinstance(binding, dict) else None
                    model = self.preview(response.get('model') or request.get('model'))
                    self.remember({'id': self.boot_id + ':' + identifier, '_at': time.monotonic(),
                        'time': started_at, 'finished_at': utc(), 'kind': 'request', 'ok': success,
                        'http_status': code, 'duration_seconds': self.last_finished['duration_seconds'],
                        'model': model[:200], 'prompt': prompt, 'answer': answer,
                        'prompt_body_limit': request_clipped, 'answer_body_limit': response_clipped,
                        'prompt_unavailable': not bool(prompt), 'answer_unavailable': not bool(answer),
                        'task_hash': task if isinstance(task, str) and re.fullmatch(r'(?:0x)?[a-fA-F0-9]{64}', task) else None,
                        'turn': turn if type(turn) is int and 0 <= turn < 2**32 else None,
                        'finish_reason': str(choice.get('finish_reason') or '')[:80],
                        'usage': {k: v for k, v in (response.get('usage') or {}).items()
                                  if k in ('prompt_tokens', 'completion_tokens', 'total_tokens') and type(v) is int}})
                except Exception:
                    pass


def main():
    import uvicorn
    original=uvicorn.run
    def monitored_run(app,*args,**kwargs):
        return original(Activity(app,os.environ.get('INFERENCE_API_KEY','')),*args,**kwargs)
    uvicorn.run=monitored_run
    runpy.run_path('/opt/flop-toploc/service.py',run_name='__main__')


if __name__=='__main__':main()
