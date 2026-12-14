import json

import httpx
import pytest
from websockets.asyncio.server import serve

from app.comfy import ComfyClient, ComfyError
from app.llm import LlmClient


async def comfy_with(handler, history=None, prompts=None):
    """A ComfyClient whose websocket is a local server running `handler` and whose HTTP side is canned."""
    server = await serve(handler, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    client = ComfyClient(f"http://127.0.0.1:{port}")

    def http(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/prompt":
            if prompts is not None:
                prompts.append(json.loads(req.content.decode())["prompt"])
            return httpx.Response(200, json={"prompt_id": "p"})
        return httpx.Response(200, json=history or {})

    client.http = httpx.AsyncClient(base_url=client.base, transport=httpx.MockTransport(http))
    return server, client


async def drain(client):
    return [ev async for ev in client.run({})]


async def test_comfy_connection_closed_early_is_an_error():
    async def handler(ws):
        await ws.send(json.dumps({"type": "execution_start", "data": {"prompt_id": "p"}}))
        await ws.close()  # ComfyUI went away mid-job

    server, client = await comfy_with(handler)
    async with server:
        with pytest.raises(ComfyError, match="closed the connection"):
            await drain(client)


async def test_comfy_success_without_history_is_an_error():
    async def handler(ws):
        await ws.send(json.dumps({"type": "execution_success", "data": {"prompt_id": "p"}}))

    server, client = await comfy_with(handler, history={})
    async with server:
        with pytest.raises(ComfyError, match="no record"):
            await drain(client)


async def test_comfy_happy_path_and_foreign_events_ignored():
    async def handler(ws):
        await ws.send(json.dumps({"type": "progress", "data": {"prompt_id": "other", "value": 1, "max": 2, "node": "n"}}))
        await ws.send(json.dumps({"type": "progress", "data": {"prompt_id": "p", "value": 1, "max": 2, "node": "n"}}))
        await ws.send(json.dumps({"type": "execution_success", "data": {"prompt_id": "p"}}))

    server, client = await comfy_with(handler, history={"p": {"outputs": {"9": {}}}})
    async with server:
        events = await drain(client)
    assert [e["type"] for e in events] == ["queued", "progress", "done"]
    assert events[-1]["outputs"] == {"9": {}}


async def test_comfy_run_localizes_nested_model_paths(monkeypatch):
    import app.workflows as w

    prompts = []

    async def handler(ws):
        await ws.send(json.dumps({"type": "execution_success", "data": {"prompt_id": "p"}}))

    monkeypatch.setattr(w.os, "sep", "\\")
    server, client = await comfy_with(
        handler, history={"p": {"outputs": {}}}, prompts=prompts,
    )
    graph = {"5489": {"class_type": "VAELoader", "inputs": {
        "vae_name": "h3/minimax_h3_video_vae_mt_fp16.safetensors",
    }}}
    async with server:
        events = [ev async for ev in client.run(graph)]
    assert [e["type"] for e in events] == ["queued", "done"]
    assert prompts[0]["5489"]["inputs"]["vae_name"] == r"h3\minimax_h3_video_vae_mt_fp16.safetensors"
    assert graph["5489"]["inputs"]["vae_name"] == "h3/minimax_h3_video_vae_mt_fp16.safetensors"


async def test_comfy_scheduler_names_in_both_object_info_formats():
    def client(status, **kwargs):
        c = ComfyClient()
        c.http = httpx.AsyncClient(base_url=c.base, transport=httpx.MockTransport(lambda r: httpx.Response(status, **kwargs)))
        return c

    def info(spec):
        return dict(json={"BasicScheduler": {"input": {"required": {"scheduler": spec}}}})

    new = client(200, **info(["COMBO", {"multiselect": False, "options": ["simple", "beta57"]}]))
    old = client(200, **info([["simple", "beta57"]]))
    assert await new.scheduler_names() == await old.scheduler_names() == ["simple", "beta57"]
    assert await client(500).scheduler_names() is None  # cannot be asked
    assert await client(200, json={}).scheduler_names() is None  # an unexpected answer


async def test_llm_ok_treats_sleeping_as_up_when_health_is_503():
    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/health":
            return httpx.Response(503, json={"error": {"message": "Loading model"}})
        if req.url.path == "/props":
            return httpx.Response(200, json={"is_sleeping": True})
        return httpx.Response(404)

    client = LlmClient()
    client.http = httpx.AsyncClient(base_url="http://x", transport=httpx.MockTransport(handler))
    assert await client.ok()


async def test_llm_ok_loading_without_sleep_is_down():
    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/health":
            return httpx.Response(503, json={"error": {"message": "Loading model"}})
        if req.url.path == "/props":
            return httpx.Response(200, json={"is_sleeping": False})
        return httpx.Response(404)

    client = LlmClient()
    client.http = httpx.AsyncClient(base_url="http://x", transport=httpx.MockTransport(handler))
    assert not await client.ok()


async def test_comfy_free_memory_posts_unload_and_waits_for_vram():
    seen = {"stats": 0}

    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/system_stats":
            seen["stats"] += 1
            free = 1_000_000_000 if seen["stats"] == 1 else 2_000_000_000
            return httpx.Response(200, json={"devices": [{"vram_free": free, "vram_total": 32_000_000_000}]})
        seen["path"] = req.url.path
        seen["body"] = json.loads(req.content.decode())
        return httpx.Response(200)

    client = ComfyClient()
    client.http = httpx.AsyncClient(base_url=client.base, transport=httpx.MockTransport(handler))
    assert await client.free_memory(min_gain=256 * 1024 * 1024) is True
    assert seen["path"] == "/free"
    assert seen["body"] == {"unload_models": True, "free_memory": True}
    assert seen["stats"] >= 2


async def test_comfy_free_memory_skips_wait_when_already_free():
    paths = []

    def handler(req: httpx.Request) -> httpx.Response:
        paths.append(req.url.path)
        if req.url.path == "/system_stats":
            return httpx.Response(200, json={"devices": [{"vram_free": 30_000_000_000, "vram_total": 32_000_000_000}]})
        return httpx.Response(200)

    client = ComfyClient()
    client.http = httpx.AsyncClient(base_url=client.base, transport=httpx.MockTransport(handler))
    assert await client.free_memory() is True
    assert paths == ["/system_stats", "/free"]


async def test_comfy_free_memory_can_skip_wait():
    paths = []

    def handler(req: httpx.Request) -> httpx.Response:
        paths.append(req.url.path)
        return httpx.Response(200)

    client = ComfyClient()
    client.http = httpx.AsyncClient(base_url=client.base, transport=httpx.MockTransport(handler))
    assert await client.free_memory(wait=False) is True
    assert paths == ["/free"]


async def test_llm_stream_skips_noise():
    sse = "\n".join([
        ": keep-alive",
        'data: {"choices": [{"delta": {"role": "assistant"}}]}',  # no content
        'data: {"choices": [{"delta": {"content": "Hel"}}]}',
        "",
        'data: {"choices": []}',  # trailing usage chunk
        'data: {"choices": [{"delta": {"content": "lo"}}]}',
        "data: [DONE]",
        'data: {"choices": [{"delta": {"content": "never"}}]}',
    ])
    client = LlmClient()
    client.http = httpx.AsyncClient(base_url="http://x", transport=httpx.MockTransport(lambda r: httpx.Response(200, text=sse)))
    assert "".join([c async for c in client.stream("s", "u", 1)]) == "Hello"


async def test_llm_stream_http_error_raises():
    client = LlmClient()
    client.http = httpx.AsyncClient(base_url="http://x", transport=httpx.MockTransport(lambda r: httpx.Response(503)))
    with pytest.raises(httpx.HTTPStatusError):
        [c async for c in client.stream("s", "u", 1)]
