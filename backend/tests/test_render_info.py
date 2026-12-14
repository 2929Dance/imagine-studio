import asyncio

import httpx
from fastapi.testclient import TestClient

from app.config import Settings
from app.render_info import (
    RenderInfo, RenderInfoClient, build_render_info, create_render_info_app,
    refresh_render_info, render_info_url,
)
from app import workflows as w


def test_capability_url_follows_the_comfy_host():
    assert render_info_url("http://127.0.0.1:8188") == "http://127.0.0.1:8190"
    assert render_info_url("http://192.168.1.50:8188") == "http://192.168.1.50:8190"
    assert render_info_url("http://[::1]:8188") == "http://[::1]:8190"
    assert render_info_url("https://AbC-8188.proxy.runpod.net") == "https://AbC-8190.proxy.runpod.net"


def test_build_render_info_lists_present_models(tmp_path):
    models = tmp_path / "models"
    for relative in (
        f"diffusion_models/{w.H3_MODELS['handtie']['unet']}",
        f"vae/{w.H3_VAES['video']}",
        f"vae/{w.H3_VAES['audio']}",
        f"loras/{w.MOTION_LORA_FILE}",
        "refmods/cast/hero.safetensors",
        "refmods/solo.safetensors",
    ):
        path = models / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch()
    (models / "refmods" / "cast" / "hero.png").write_bytes(b"png")

    info = build_render_info(Settings(models_dir=models, low_vram=True))
    assert info.version == 3 and info.low_vram is True
    assert info.model_path_sep in ("/", "\\")
    assert info.h3_unets == [w.H3_MODELS["handtie"]["unet"]]
    assert w.H3_VAES["video"] in info.vaes and w.H3_VAES["audio"] in info.vaes
    assert info.motion_lora is True
    assert [r.model_dump() for r in info.refmods] == [
        {"name": "cast/hero", "has_thumbnail": True, "members": []},
        {"name": "solo", "has_thumbnail": False, "members": []},
    ]


def test_render_info_reports_inventory_and_serves_thumbnails(tmp_path, monkeypatch):
    models = tmp_path / "models"
    (models / "refmods").mkdir(parents=True)
    (models / "refmods" / "mio_refMod.png").write_bytes(b"thumb-bytes")
    settings = Settings(models_dir=models, low_vram=True)
    with TestClient(create_render_info_app(settings)) as client:
        assert client.get("/health").json() == {"ok": True}
        body = client.get("/api/render/info").json()
        assert body["version"] == 3 and body["low_vram"] is True
        assert body["model_path_sep"] in ("/", "\\")
        assert body["h3_unets"] == [] and body["refmods"] == []
        assert client.get("/api/render/refmods/mio_refMod/thumbnail").content == b"thumb-bytes"
        assert client.get("/api/render/refmods/../../escape/thumbnail").status_code == 404
        monkeypatch.setenv("IMAGINE_RENDER_TOKEN", "t" * 32)
        assert client.get("/health").status_code == 200
        assert client.get("/api/render/info").status_code == 401
        assert client.get("/api/render/info", headers={"Authorization": "Bearer " + "t" * 31 + "u"}).status_code == 401
        assert client.get("/api/render/info", headers={"Authorization": "Bearer " + "t" * 32}).json()["low_vram"] is True
        assert client.get(
            "/api/render/refmods/mio_refMod/thumbnail",
            headers={"Authorization": "Bearer " + "t" * 32},
        ).content == b"thumb-bytes"


def test_client_caches_a_successful_report_and_keeps_it_when_the_host_drops():
    async def check():
        client = RenderInfoClient("http://192.0.2.10:8188", "t" * 32)
        calls = {"n": 0}
        payload = {
            "version": 3, "low_vram": True, "model_path_sep": "\\",
            "h3_unets": [w.H3_MODELS["handtie"]["unet"]],
            "vaes": [w.H3_VAES["video"]], "moss_unets": [], "motion_lora": False,
            "refmods": [{"name": "mio_refMod", "has_thumbnail": True}],
        }

        def handler(request: httpx.Request) -> httpx.Response:
            calls["n"] += 1
            assert str(request.url) == "http://192.0.2.10:8190/api/render/info"
            assert request.headers["authorization"] == "Bearer " + "t" * 32
            if calls["n"] == 1:
                return httpx.Response(200, json=payload)
            return httpx.Response(503)

        await client.http.aclose()
        client.http = httpx.AsyncClient(
            transport=httpx.MockTransport(handler),
            headers={"Authorization": "Bearer " + "t" * 32},
        )
        info = await refresh_render_info(client)
        assert info is not None and info.low_vram is True
        assert client.low_vram(False) is True
        assert client.model_path_sep("/") == "\\"
        assert client.reported.h3_unets == [w.H3_MODELS["handtie"]["unet"]]
        assert await refresh_render_info(client) is info  # fresh cache, no second request
        assert calls["n"] == 1
        client._fresh_until = 0
        assert await refresh_render_info(client) is info  # 503 keeps the last report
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
        assert client.reported is None
        assert client.low_vram(True) is True
        assert client.low_vram(False) is False
        await client.aclose()

    asyncio.run(check())


def test_client_fetches_refmod_thumbnails_from_the_report():
    async def check():
        client = RenderInfoClient("http://192.0.2.10:8188")
        client.info = RenderInfo(
            refmods=[{"name": "mio_refMod", "has_thumbnail": True},
                     {"name": "plain", "has_thumbnail": False}],
        )

        def handler(request: httpx.Request) -> httpx.Response:
            assert str(request.url).endswith("/api/render/refmods/mio_refMod/thumbnail")
            return httpx.Response(200, content=b"png-data")

        await client.http.aclose()
        client.http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        assert await client.fetch_refmod_thumbnail("mio_refMod") == b"png-data"
        assert await client.fetch_refmod_thumbnail("plain") is None
        assert await client.fetch_refmod_thumbnail("missing") is None
        await client.aclose()

    asyncio.run(check())
