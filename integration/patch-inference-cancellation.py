"""Build the cancellable HTTP service from the qualified Qwen3-4B overlay."""

import argparse
import hashlib
from pathlib import Path


BASELINE = '131968718d5d8138c984d43441c8729646b4059467e58055a00c9f57cc3979fe'
UPSTREAM = '005dca46595fe627ed2d50eb3756f287f4479c6c1f69f466c918e3c28a8105c6'

HELPERS = '''class InferenceCancelled(Exception):
    """The HTTP caller closed its connection before the turn completed."""


def raise_if_disconnected(disconnected):
    if disconnected is not None and disconnected.is_set():
        raise InferenceCancelled


def generate_cancellable(llm, prompt, sampling, disconnected):
    if disconnected is None:
        return llm.generate([prompt], sampling, use_tqdm=False)
    raise_if_disconnected(disconnected)
    # This profile runs the engine in-process and holds the TOPLOC lock here.
    # Keep all scheduler operations on the generation thread.
    request_ids = llm.enqueue([prompt], sampling, use_tqdm=False)
    scheduler = llm.llm_engine
    try:
        while scheduler.has_unfinished_requests():
            raise_if_disconnected(disconnected)
            outputs = scheduler.step()
            raise_if_disconnected(disconnected)
            for output in outputs:
                if output.finished:
                    return [output]
        raise RuntimeError("vLLM completed without producing a final output")
    except BaseException:
        # LLM.enqueue returns internal IDs in the pinned vLLM release.
        scheduler.abort_request(request_ids, internal=True)
        raise


async def watch_disconnect(request, disconnected):
    while True:
        if (await request.receive())["type"] == "http.disconnect":
            disconnected.set()
            return


'''

HTTP_HANDLER = '''async def chat_completions(body: dict[str, Any], request: Request) -> dict[str, Any]:
    disconnected = threading.Event()
    watcher = asyncio.create_task(watch_disconnect(request, disconnected))
    try:
        result = await run_in_threadpool(engine.infer, body, disconnected)
    except InferenceCancelled:
        print("HTTP client disconnected; inference cancelled", flush=True)
        raise HTTPException(status_code=499, detail="HTTP client disconnected") from None
    except ValueError as error:
'''


def replace_once(source, old, new):
    if source.count(old) != 1:
        raise ValueError(f'Unexpected qualified service around {old.splitlines()[0]!r}')
    return source.replace(old, new, 1)


def add_offload(upstream):
    if hashlib.sha256(upstream).hexdigest() != UPSTREAM:
        raise ValueError('The upstream backend differs from the reviewed image.')
    source = upstream.decode()
    gpu_option = '            gpu_memory_utilization=GPU_MEMORY_UTILIZATION,\n'
    source = replace_once(source, gpu_option, gpu_option +
                          '            cpu_offload_gb=float(os.environ.get("CPU_OFFLOAD_GB", "0")),\n')
    expert_status = '        "expert_parallel": EXPERT_PARALLEL,\n'
    source = replace_once(
        source, expert_status, expert_status +
        '        "cpu_offload_gb": engine.llm.llm_engine.vllm_config.offload_config.uva.cpu_offload_gb,\n'
        '        "offload_service_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),\n'
        '        "weight_offloading_disable_uva": os.environ.get("VLLM_WEIGHT_OFFLOADING_DISABLE_UVA") == "1",\n',
    )
    return source.encode()


def build(baseline):
    if hashlib.sha256(baseline).hexdigest() != BASELINE:
        raise ValueError('The qualified Qwen3-4B overlay differs from the reviewed baseline')
    source = baseline.decode()
    source = replace_once(source, 'import hashlib\n', 'import asyncio\nfrom contextlib import suppress\nimport hashlib\n')
    source = replace_once(
        source, 'from fastapi import Depends, FastAPI, Header, HTTPException  # noqa: E402\n',
        'from fastapi import Depends, FastAPI, Header, HTTPException, Request  # noqa: E402\n'
        'from starlette.concurrency import run_in_threadpool  # noqa: E402\n',
    )
    source = replace_once(source, 'class ToplocVllmEngine:\n', HELPERS + 'class ToplocVllmEngine:\n')
    source = replace_once(
        source, '    def infer(self, data: dict[str, Any]) -> dict[str, Any]:\n',
        '    def infer(self, data: dict[str, Any], disconnected: threading.Event | None = None) -> dict[str, Any]:\n'
        '        raise_if_disconnected(disconnected)\n',
    )
    source = replace_once(
        source, '        with self.lock:\n            if self.hybrid_capture:\n',
        '        with self.lock:\n            raise_if_disconnected(disconnected)\n            if self.hybrid_capture:\n',
    )
    old_generate = '''            outputs = self.llm.generate(
                [served_prompt],
                SamplingParams(
                    max_tokens=max_tokens,
                    temperature=temperature,
                    seed=sampling_seed,
                    **({"skip_special_tokens": False} if structured else {}),
                    **({"top_p": top_p} if top_p is not None else {}),
                    **({"top_k": top_k} if top_k else {}),
                ),
                use_tqdm=False,
            )
'''
    new_generate = '''            sampling = SamplingParams(
                max_tokens=max_tokens,
                temperature=temperature,
                seed=sampling_seed,
                **({"skip_special_tokens": False} if structured else {}),
                **({"top_p": top_p} if top_p is not None else {}),
                **({"top_k": top_k} if top_k else {}),
            )
            try:
                outputs = generate_cancellable(self.llm, served_prompt, sampling, disconnected)
            except InferenceCancelled:
                self.capture.take_activations()
                raise
'''
    source = replace_once(source, old_generate, new_generate)
    source = replace_once(
        source, '        lanes = produce_lanes(hidden, producer, bytes.fromhex(seed), k=k)\n',
        '        raise_if_disconnected(disconnected)\n'
        '        lanes = produce_lanes(hidden, producer, bytes.fromhex(seed), k=k)\n'
        '        raise_if_disconnected(disconnected)\n',
    )
    source = replace_once(
        source, 'def chat_completions(body: dict[str, Any]) -> dict[str, Any]:\n'
        '    try:\n        result = engine.infer(body)\n    except ValueError as error:\n',
        HTTP_HANDLER,
    )
    source = replace_once(
        source, '        raise HTTPException(status_code=400, detail=str(error)) from error\n    return {\n',
        '        raise HTTPException(status_code=400, detail=str(error)) from error\n'
        '    finally:\n        watcher.cancel()\n        with suppress(asyncio.CancelledError):\n            await watcher\n    return {\n',
    )
    compile(source, 'cancellable-service.py', 'exec')
    return source.encode()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--upstream', action='store_true', help='Add the reviewed offload changes before cancellation')
    args = parser.parse_args()
    baseline = args.source.read_bytes()
    output = build(add_offload(baseline) if args.upstream else baseline)
    with args.output.open('xb') as handle:
        handle.write(output)
