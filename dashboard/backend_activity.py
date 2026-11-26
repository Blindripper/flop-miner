"""Transparent ASGI activity counter; no request/response bodies are inspected or stored."""
import datetime as dt
import hmac
import json
import os
import runpy
import time
import uuid


class Activity:
    def __init__(self, app, token):
        self.app, self.token = app, token
        self.boot_id = uuid.uuid4().hex
        self.active = {}
        self.completed = 0
        self.failed = 0
        self.last_finished = None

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
        if scope['path']=='/internal/flop-activity':
            code=200 if authorized else 401
            body=json.dumps(self.status() if authorized else {'error':'unauthorized'}).encode()
            await send({'type':'http.response.start','status':code,'headers':[(b'content-type',b'application/json'),(b'cache-control',b'no-store')]})
            return await send({'type':'http.response.body','body':body})
        tracked=authorized and scope.get('method')=='POST' and scope['path'] in ('/v1/chat/completions','/v1/calibration/generate')
        if not tracked:return await self.app(scope,receive,send)
        identifier=uuid.uuid4().hex
        kind='inference' if scope['path']=='/v1/chat/completions' else 'calibration'
        self.active[identifier]=(time.monotonic(),kind)
        code=None
        returned=False
        async def observed_send(message):
            nonlocal code
            if message['type']=='http.response.start':code=message['status']
            await send(message)
        try:
            # Original ASGI messages and bodies pass through untouched.
            await self.app(scope,receive,observed_send)
            returned=True
        finally:
            started,_=self.active.pop(identifier)
            success=returned and code is not None and 200<=code<300
            self.completed+=int(success);self.failed+=int(not success)
            self.last_finished={'time':dt.datetime.now(dt.timezone.utc).isoformat(),'kind':kind,
                                'ok':success,'duration_seconds':round(time.monotonic()-started,3)}


def main():
    import uvicorn
    original=uvicorn.run
    def monitored_run(app,*args,**kwargs):
        return original(Activity(app,os.environ.get('INFERENCE_API_KEY','')),*args,**kwargs)
    uvicorn.run=monitored_run
    runpy.run_path('/opt/flop-toploc/service.py',run_name='__main__')


if __name__=='__main__':main()
