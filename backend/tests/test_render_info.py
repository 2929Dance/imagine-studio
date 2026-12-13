import asyncio

import httpx
from fastapi.testclient import TestClient

from app.config import Settings
from app.render_info import RenderInfoClient, create_render_info_app, refresh_render_info, render_info_url


def test_capability_url_follows_the_comfy_host():
    assert render_info_url("http://127.0.0.1:8188") == "http://127.0.0.1:8190"
    assert render_info_url("http://192.168.1.50:8188") == "http://192.168.1.50:8190"
    assert render_info_url("http://[::1]:8188") == "http://[::1]:8190"
    assert render_info_url("https://AbC-8188.proxy.runpod.net") == "https://AbC-8190.proxy.runpod.net"


def test_render_info_reports_low_vram_and_requires_the_render_token(monkeypatch):
    with TestClient(create_render_info_app(Settings(low_vram=True))) as client:
        assert client.get("/health").json() == {"ok": True}
        assert client.get("/api/render/info").json() == {"version": 1, "low_vram": True}
        monkeypatch.setenv("IMAGINE_RENDER_TOKEN", "t" * 32)
        assert client.get("/health").status_code == 200
        assert client.get("/api/render/info").status_code == 401
        assert client.get("/api/render/info", headers={"Authorization": "Bearer " + "t" * 31 + "u"}).status_code == 401
        assert client.get("/api/render/info", headers={"Authorization": "Bearer " + "t" * 32}).json()["low_vram"] is True


def test_client_caches_a_successful_report_and_keeps_it_when_the_host_drops():
    async def check():
        client = RenderInfoClient("http://192.0.2.10:8188", "t" * 32)
        calls = {"n": 0}

        def handler(request: httpx.Request) -> httpx.Response:
            calls["n"] += 1
            assert str(request.url) == "http://192.0.2.10:8190/api/render/info"
            assert request.headers["authorization"] == "Bearer " + "t" * 32
            if calls["n"] == 1:
                return httpx.Response(200, json={"version": 1, "low_vram": True})
            return httpx.Response(503)

        await client.http.aclose()
        client.http = httpx.AsyncClient(
            transport=httpx.MockTransport(handler),
            headers={"Authorization": "Bearer " + "t" * 32},
        )
        assert await refresh_render_info(client) is True
        assert client.low_vram(False) is True
        assert await refresh_render_info(client) is True  # fresh cache, no second request
        assert calls["n"] == 1
        client._fresh_until = 0
        assert await refresh_render_info(client) is True  # 503 keeps the last report
        assert calls["n"] == 2
        await client.aclose()

    asyncio.run(check())


def test_client_falls_open_when_the_report_was_never_read():
    async def check():
        client = RenderInfoClient("http://192.0.2.10:8188")

        def handler(request: httpx.Request) -> httpx.Response:
            raise httpx.ConnectError("refused")

        await client.http.aclose()
        client.http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        assert await refresh_render_info(client) is None
        assert client.low_vram(True) is True
        assert client.low_vram(False) is False
        await client.aclose()

    asyncio.run(check())
