"""Verify HTTP disconnect and subsequent TOPLOC inference inside a signerless probe."""

import hashlib
import http.client
import json
import os
import secrets
import socket
import time
import urllib.request


BASE = 'http://127.0.0.1:8000'
HEADERS = {'Authorization': 'Bearer ' + os.environ['INFERENCE_API_KEY'],
           'Content-Type': 'application/json'}


def request_body(max_tokens):
    prompt = 'List and explain several reasons why the daytime sky appears blue.'
    return json.dumps({
        'model': os.environ['MODEL_NAME'],
        'prompt': prompt,
        'max_tokens': max_tokens,
        'toploc': {
            'task_hash': secrets.token_hex(32),
            'model_hash': os.environ['MODEL_HASH'].removeprefix('0x'),
            'prompt_hash': hashlib.sha256(prompt.encode()).hexdigest(),
            'decode_policy_hash': os.environ['DECODE_POLICY_HASH'].removeprefix('0x'),
            'seed': '33' * 32, 'precision': 'bf16', 'layer_index': 0xFFFFFFFF,
            'turn': 0, 'producer': 'topk', 'k': 8,
        },
    }).encode()


def read(path, body=None, timeout=5):
    req = urllib.request.Request(BASE + path, data=body, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=timeout) as response:
        return json.load(response)


def wait_activity(test, timeout):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        state = read('/internal/flop-activity')
        if test(state):
            return state
        time.sleep(0.1)
    raise RuntimeError('Expected inference activity was not observed')


def main():
    before = read('/internal/flop-activity')
    assert before['running'] == 0
    call = http.client.HTTPConnection('127.0.0.1', 8000, timeout=5)
    try:
        call.request('POST', '/v1/chat/completions', body=request_body(512), headers=HEADERS)
        wait_activity(lambda state: state['inference_running'] == 1, 5)
        time.sleep(2)
        disconnected_at = time.monotonic()
        call.sock.shutdown(socket.SHUT_RDWR)
    finally:
        call.close()
    after = wait_activity(lambda state: state['inference_running'] == 0, 10)
    stopped_after = time.monotonic() - disconnected_at
    assert after['completed'] == before['completed']
    assert after['failed'] == before['failed'] + 1

    next_result = read('/v1/chat/completions', request_body(8), timeout=90)
    top = next_result['toploc']
    assert top['source'] == 'captured' and len(top['lanes']) == 8
    assert top['capture']['shape'][0] == next_result['usage']['prompt_tokens']
    assert next_result['usage']['completion_tokens'] > 0
    print(json.dumps({'disconnect_to_idle_seconds': round(stopped_after, 3),
                      'cancelled': True, 'subsequent_inference_verified': True}))


if __name__ == '__main__':
    main()
