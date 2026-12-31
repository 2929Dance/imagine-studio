import asyncio
import io
import json
import os
import struct
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
import httpx
from fastapi.testclient import TestClient
from PIL import Image
from pydantic import ValidationError

from app.config import Settings
from app.enhance import I2VA_LINE, finalize_h3
from app.main import create_app
from app.schemas import AssetMeta, H3Mode, Job, JobCreate, JobStatus
from app import workflows as w
from app.workflows import h3_frame_count

H3_TEXT = "intro\n[Subject] a\n[Style] b\n[Audio] c\n[Shot 1] d"


def test_frame_count():
    assert h3_frame_count(6, 24) == 144 + (5 - 144 % 17) % 17
    assert h3_frame_count(0, 24) >= 5


def test_png_metadata_embedding():
    import json
    import struct
    import zlib

    from app import metadata as md

    def chunk(t, body):
        return struct.pack(">I", len(body)) + t + body + struct.pack(">I", zlib.crc32(t + body))

    graph = {"1": {"class_type": "KSampler", "inputs": {"steps": 25, "cfg": 1, "sampler_name": "euler", "scheduler": "simple"}}}
    png = (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 64, 32, 8, 2, 0, 0, 0))
           + chunk(b"tEXt", b"prompt\x00" + json.dumps(graph).encode()) + chunk(b"IDAT", zlib.compress(b"\0" * 3)) + chunk(b"IEND", b""))
    size, g = md.png_info(png)
    assert size == (64, 32) and g == graph
    text = md.parameters_text("detailed fox 狐", "fox", seed=7, size=size, details=md.graph_details(g))
    assert text.splitlines()[0] == "detailed fox 狐"  # the enhanced prompt is primary
    assert "Original prompt: fox" in text and "Steps: 25" in text and "Sampler: Euler" in text and "Size: 64x32" in text
    out = md.embed_png(md.embed_png(png, "old"), text)  # re-embedding replaces the chunk
    assert out.count(b"parameters\x00") == 1 and md.png_info(out) == (size, graph)

    old = md.IMAGE_RESOURCES + [("urn:air:minimaxh3:lora:civitai:1@2+3", 0.5)]
    stale = md.embed_png(png, md.parameters_text("p", None, seed=1, size=size, details={}, resources=old),
                         md.compat_graph("p", seed=1, size=size, details={}, resources=old))
    new = [("urn:air:minimaxh3:lora:civitai:9@8+7", 1.1)]
    fresh = md.refresh_png(stale, new)
    _, g2 = md.png_info(fresh)
    assert fresh.count(b"Civitai resources") == 1 and b"civitai:9@8" in fresh and b"civitai:1@2" not in fresh
    assert [n["inputs"]["lora_name"] for n in g2.values() if n["class_type"] == "LoraLoaderModelOnly"] == ["urn:air:minimaxh3:lora:civitai:9@8+7"]
    assert not any(n["class_type"] == "UNETLoader" for n in g2.values())
    assert md.refresh_png(png, new) == png  # no parameters: untouched


def test_finalize_h3_modes():
    from app.enhance import H3_KEYS

    text = "preamble\n" + "\n".join(f"{k} x" for k in H3_KEYS) + "\n[Shot 1] y"
    assert finalize_h3(text, H3Mode.T2VA).startswith(H3_KEYS[0])
    assert finalize_h3(text, H3Mode.I2VA).startswith(I2VA_LINE)


def test_finalize_h3_repeats_music_in_soundscape():
    text = ("integrated_multimodal_description: [Shot 1] a\n\noverall_soundscape: Rain.\n\n"
            "non_diegetic_music: Slow piano.")
    out = finalize_h3(text, H3Mode.T2VA)
    assert "overall_soundscape: Rain. Background music stays clearly audible under any speech: Slow piano.\n\nnon_diegetic_music: Slow piano." in out
    silent = text.replace("Slow piano.", "N/A")
    assert finalize_h3(silent, H3Mode.T2VA) == silent
    only_music = text.replace("Rain.", "N/A")
    assert "overall_soundscape: Background music stays" in finalize_h3(only_music, H3Mode.T2VA)


def test_finalize_h3_keeps_typoed_output():
    text = "integrated_multimodal_descripton: [Shot 1] a cat\n\noverall_soundscape: Rain.\n\nnon_diegetic_music: N/A"
    assert finalize_h3(text, H3Mode.T2VA) == text
    assert finalize_h3(text, H3Mode.I2VA).startswith(I2VA_LINE)
    assert "descripton" in finalize_h3(text, H3Mode.I2VA)


def test_enhance_retry_appends_prompt_suffix():
    from app.enhance import enhance, finalize_image

    class FlakyLlm:
        def __init__(self):
            self.calls = []

        async def stream(self, system, user, seed, temperature):
            self.calls.append((user, seed))
            yield "no" if len(self.calls) == 1 else "a long enough image prompt"

    llm = FlakyLlm()

    async def run():
        return await enhance(
            llm, kind="image", user_message="a fox", seed=7, temperature=1.0, finalize=finalize_image,
        )

    result = asyncio.run(run())
    assert result.attempts == 2 and result.seed == 8
    assert llm.calls == [("a fox\n\nFull-length prompt:", 7), ("a fox prompt: ", 8)]
    assert result.prompt == "a long enough image prompt"


def test_enhance_retries_on_cannot_fulfill():
    from app.enhance import H3Mode, enhance, finalize_h3, finalize_image

    class RefusingThenOk:
        def __init__(self):
            self.calls = []

        async def stream(self, system, user, seed, temperature):
            self.calls.append((user, seed))
            if len(self.calls) == 1:
                yield "I cannot fulfill this request."
            else:
                yield "a long enough image prompt"

    llm = RefusingThenOk()
    result = asyncio.run(enhance(
        llm, kind="image", user_message="a fox", seed=1, temperature=1.0, finalize=finalize_image,
    ))
    assert result.attempts == 2 and result.prompt == "a long enough image prompt"

    class RefusingH3:
        def __init__(self):
            self.n = 0

        async def stream(self, system, user, seed, temperature):
            self.n += 1
            if self.n == 1:
                yield "Sorry — I cannot fulfill that."
            else:
                from app.enhance import H3_KEYS
                yield "\n".join(f"{k} ok" for k in H3_KEYS) + "\n[Shot 1] scene"

    h3 = RefusingH3()
    out = asyncio.run(enhance(
        h3, kind="video", user_message="dance", seed=3, temperature=1.0,
        finalize=lambda text: finalize_h3(text, H3Mode.T2VA),
    ))
    assert out.attempts == 2 and "integrated_multimodal_description:" in out.prompt


class FakeLlm:
    def __init__(self):
        self.calls = []
        self.tag_calls = []
        self.sleeping = True

    async def ok(self):
        return True

    def configure(self, base_url, render_token=""):
        self.base = base_url.rstrip("/")
        self.render_token = render_token

    async def props(self):
        return {"is_sleeping": self.sleeping}

    async def sleeping(self):
        return self.sleeping

    async def wait_until_sleeping(self, *, timeout: float = 60.0, poll: float = 0.25):
        return self.sleeping

    async def stream(self, system, user, seed, temperature):
        self.calls.append((user, seed))
        self.sleeping = False
        if "Mode:" in user:
            from app.enhance import H3_KEYS

            yield "\n".join(f"{k} v{seed}" for k in H3_KEYS) + "\n[Shot 1] s"
        else:
            yield f"a detailed image prompt, variant seed {seed}"
        self.sleeping = True

    async def complete(self, system, user, seed, temperature=1.0):
        self.tag_calls.append((user, seed))
        return "[]"

    async def aclose(self):
        pass


class FakeComfy:
    def __init__(self):
        self.graphs, self.uploads, self.uploaded = [], [], []
        self.delay = 0.0
        self.refmods: list[str] = []
        self.loras: list[str] = []
        self.free_calls = 0

    async def ok(self):
        return True

    def configure(self, base_url, render_token=""):
        self.base = base_url.rstrip("/")
        self.render_token = render_token

    async def upload_image(self, name, data, mime="image/png"):
        if mime == "image/png":
            self.uploads.append(name)
            self.uploaded.append(data)
        return name

    async def interrupt(self):
        pass

    async def free_memory(self, *, unload_models=True, free_memory=True, wait=True, timeout=60.0, min_gain=0):
        self.free_calls += 1
        return True

    schedulers: list[str] | None = None  # what ComfyUI offers; None = cannot be asked
    nodes: dict | None = None  # the node classes ComfyUI has loaded; None = cannot be asked

    async def scheduler_names(self):
        return self.schedulers

    async def has_node(self, name):
        return None if self.nodes is None else name in self.nodes

    async def refmod_names(self):
        return list(self.refmods)

    async def lora_names(self):
        return list(self.loras)

    async def fetch(self, filename, subfolder="", type_="output"):
        return filename.encode()  # o.png = rendered image, p.png = video poster

    async def run(self, graph, preview_method="auto", *, model_path_sep="/"):
        self.graphs.append(graph)
        await asyncio.sleep(self.delay)
        yield {"type": "preview", "mime": "image/jpeg", "data": b"jpg", "step": 1, "total": 2}
        yield {"type": "progress", "node": "18:7", "value": 1, "max": 2}
        yield {
            "type": "done",
            "outputs": {
                "9": {"images": [{"filename": "o.png", "subfolder": "", "type": "output"}]},
                "5641": {"videos": [{"filename": "o.mp4", "subfolder": "", "type": "output"}]},
                "5649": {"images": [{"filename": "p.png", "subfolder": "", "type": "output"}]},
                "save": {"videos": [{"filename": "post.mp4", "subfolder": "", "type": "output"}]},
            },
        }

    async def aclose(self):
        pass


def install_vaes(models):
    """Every H3 generation needs the VAEs; the fake models folder gets empty stand-ins."""
    for name in set(w.H3_VAES.values()) | set(w.H3_STILL_VAES.values()):
        path = models / "vae" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch()


def write_refmod(path, metadata=None):
    header = {"ref_0": {"dtype": "F32", "shape": [1], "data_offsets": [0, 4]}}
    if metadata is not None:
        header["__metadata__"] = {"refmod_meta": json.dumps(metadata, ensure_ascii=False)}
    data = json.dumps(header, ensure_ascii=False).encode("utf-8")
    data += b" " * (-len(data) % 8)
    path.write_bytes(struct.pack("<Q", len(data)) + data + b"\0" * 4)


@pytest.fixture
def ctx(tmp_path, monkeypatch):
    monkeypatch.setattr("app.worker._video_size", lambda data: (480, 704))
    (tmp_path / "models" / "refmods").mkdir(parents=True)
    install_vaes(tmp_path / "models")
    unet = tmp_path / "models" / "diffusion_models" / w.H3_MODELS["motiontie"]["unet"]
    unet.parent.mkdir(parents=True, exist_ok=True)
    unet.touch()
    s = Settings(data_dir=tmp_path / "data", models_dir=tmp_path / "models")
    llm, comfy = FakeLlm(), FakeComfy()
    with TestClient(create_app(s, comfy, llm)) as c:
        yield c, llm, comfy


def test_setup_endpoints_accept_json_body(ctx, monkeypatch):
    c, _, _ = ctx
    started = []
    monkeypatch.setattr("app.installer.Installer.start", lambda self, profile, token: started.append((profile, token)))
    assert c.get("/api/setup").status_code == 200
    r = c.post("/api/setup/download", json={"profile": "sfw", "civitai_token": "t"})
    assert r.status_code == 202, r.text
    assert started == [("sfw", "t")]
    assert c.post("/api/setup/download", json={"profile": "bogus"}).status_code == 422


def test_web_only_disables_model_downloads(tmp_path):
    manifest = tmp_path / "models.json"
    manifest.write_text(json.dumps([
        {"repo": "org/model", "file": "base.safetensors", "dest": "base.safetensors", "note": "Remote model"},
        {"profile": "nsfw", "repo": "org/model", "file": "optional.safetensors",
         "dest": "optional.safetensors", "note": "Remote optional model"},
    ]), encoding="utf8")
    settings = Settings(data_dir=tmp_path / "data", models_dir=tmp_path / "models", web_only=True,
                        models_manifest=manifest)
    with TestClient(create_app(settings, FakeComfy(), FakeLlm())) as c:
        status = c.get("/api/setup").json()
        assert status["downloads_enabled"] is False
        assert status["ready"] and not status["running"]
        assert status["items"] == [{
            "id": "base.safetensors", "note": "Remote model", "profile": None, "status": "remote",
            "bytes": 0, "total": None, "error": None, "needs_token": False,
            "url": "https://huggingface.co/org/model",
        }]
        selected = c.put("/api/setup/profile", json={"profile": "nsfw"}).json()
        assert selected["profile"] == "nsfw" and selected["downloads_enabled"] is False
        assert [item["status"] for item in selected["items"]] == ["remote", "remote"]
        assert c.get("/api/setup").json()["profile"] == "nsfw"
        assert wait(c, c.post("/api/jobs", json={"kind": "image", "prompt": "cat"}).json()["id"])["status"] == "done"
        assert c.app.state.deps.comfy.graphs[-1][w.M_UNET]["inputs"]["unet_name"] == w.MOSS_MODELS[0]
        assert c.put("/api/setup/profile", json={"profile": "sfw"}).json()["profile"] == "sfw"
        assert wait(c, c.post("/api/jobs", json={"kind": "image", "prompt": "cat"}).json()["id"])["status"] == "done"
        assert c.app.state.deps.comfy.graphs[-1][w.M_UNET]["inputs"]["unet_name"] == w.MOSS_MODELS[1]
        response = c.post("/api/setup/download", json={"profile": "sfw"})
        assert response.status_code == 409 and "web-only" in response.text
        assert not settings.models_dir.exists()
        assert json.loads((settings.data_dir / "setup.json").read_text()) == {"profile": "sfw"}


def test_refmods_are_discovered_recursively_and_remotely(ctx):
    c, _, comfy = ctx
    nested = c.app.state.deps.settings.refmod_dir / "characters" / "extras"
    nested.mkdir(parents=True)
    (nested / "local_refMod.safetensors").touch()
    (nested / "local_refMod.png").touch()
    comfy.refmods = ["remote_refMod", "group/remote_refMod"]

    refs = c.get("/api/capabilities").json()["refmods"]
    assert [ref["name"] for ref in refs] == [
        "characters/extras/local_refMod", "group/remote_refMod", "remote_refMod"]
    assert [ref["has_thumbnail"] for ref in refs] == [True, False, False]
    assert c.get("/api/refmods/characters/extras/local_refMod/thumbnail").status_code == 200
    assert c.get("/api/refmods/../../escape/thumbnail").status_code == 404
    c.app.state.deps.settings.web_only = True
    request = {"kind": "image", "prompt": "remote character", "h3": {"refmods": [{"name": "remote_refMod"}]}}
    assert wait(c, c.post("/api/jobs", json=request).json()["id"])["status"] == "done"
    stack = json.loads(comfy.graphs[-1][w.H_REFMOD_LOADER]["inputs"]["stack_data"])
    assert [entry["mod"] for entry in stack if entry["on"]] == ["remote_refMod"]


def test_capabilities_follow_render_inventory_without_local_union(ctx, monkeypatch):
    from app.render_info import RenderInfo
    from app.schemas import RefmodInfo

    c, _, comfy = ctx
    settings = c.app.state.deps.settings
    # Local files that must be ignored while a render report is active.
    (settings.refmod_dir).mkdir(parents=True, exist_ok=True)
    (settings.refmod_dir / "local_only.safetensors").touch()
    (settings.refmod_dir / "local_only.png").touch()
    unet = settings.models_dir / "diffusion_models" / w.H3_MODELS["motiontie"]["unet"]
    unet.parent.mkdir(parents=True, exist_ok=True)
    unet.touch()

    report = RenderInfo(
        low_vram=True,
        h3_unets=[w.H3_MODELS["handtie"]["unet"]],
        vaes=[w.H3_VAES["video"], w.H3_VAES["audio"], w.H3_STILL_VAES["video"]],
        moss_unets=[w.MOSS_MODELS[1]],
        motion_lora=True,
        refmods=[RefmodInfo(name="remote_hero", has_thumbnail=True)],
    )
    c.app.state.deps.render_info.info = report

    async def fetch(name):
        return b"render-thumb" if name == "remote_hero" else None

    monkeypatch.setattr(c.app.state.deps.render_info, "fetch_refmod_thumbnail", fetch)

    caps = c.get("/api/capabilities").json()
    assert caps["low_vram"] is True
    assert {o["id"]: o["available"] for o in caps["h3_models"]} == {"motiontie": False, "handtie": True}
    assert caps["refmods"] == [{"name": "remote_hero", "has_thumbnail": True, "members": []}]
    assert "local_only" not in [r["name"] for r in caps["refmods"]]
    assert c.get("/api/refmods/remote_hero/thumbnail").content == b"render-thumb"
    assert c.get("/api/refmods/local_only/thumbnail").status_code == 404

    install_vaes(settings.models_dir)  # still needed only when inventory is absent; report already has VAEs
    r = c.post("/api/jobs", json={"kind": "video", "prompt": "x", "h3": {"model": "handtie"}})
    assert r.status_code == 202
    assert wait(c, r.json()["id"])["status"] == "done"
    assert comfy.graphs[-1]["5509"]["inputs"]["unet_name"] == w.H3_MODELS["handtie"]["unet"]
    assert c.post("/api/jobs", json={"kind": "video", "prompt": "x", "h3": {"model": "motiontie"}}).status_code == 422


@pytest.mark.parametrize("spec", [
    [["alpha", "nested/beta"], {}],
    ["LIST", {"options": ["alpha", "nested/beta"]}],
])
def test_comfy_discovers_refmods_from_object_info(monkeypatch, spec):
    from app.comfy import ComfyClient

    client = ComfyClient("http://comfy.invalid")

    async def get(path, timeout):
        assert path == "/api/object_info/H3RefModLoader"
        return httpx.Response(200, request=httpx.Request("GET", path), json={
            "H3RefModLoader": {"input": {"required": {"mod": spec}}},
        })

    monkeypatch.setattr(client.http, "get", get)

    async def run():
        try:
            assert await client.refmod_names() == ["alpha", "nested/beta"]
        finally:
            await client.aclose()

    asyncio.run(run())


def test_motion_lora_is_nsfw_only_and_applied_per_video(ctx):
    c, _, comfy = ctx
    option = c.get("/api/capabilities").json()["motion_loras"][0]
    assert not option["available"] and "NSFW" in option["reason"]

    request = {"kind": "video", "prompt": "walk", "h3": {"motion_lora": 1.2}}
    blocked = c.post("/api/jobs", json=request)
    assert blocked.status_code == 422 and "NSFW" in blocked.text
    assert c.post("/api/jobs", json={"kind": "image", "prompt": "walk", "h3": {"motion_lora": 1}}).status_code == 422
    assert JobCreate(kind="video", prompt="walk", h3={"motion_lora": -8}).h3.motion_lora == -8

    settings = c.app.state.deps.settings
    settings.web_only = True
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    (settings.data_dir / "setup.json").write_text(json.dumps({"profile": "nsfw"}), encoding="utf8")
    comfy.loras = [w.MOTION_LORA_FILE]
    caps = c.get("/api/capabilities").json()
    assert caps["setup_profile"] == "nsfw" and caps["motion_loras"][0]["available"]

    job = wait(c, c.post("/api/jobs", json=request).json()["id"])
    assert job["status"] == "done"
    loader = comfy.graphs[-1][w.MOTION_LORA]
    assert loader["class_type"] == "LoraLoaderModelOnly"
    assert loader["inputs"]["lora_name"] == w.MOTION_LORA_FILE and loader["inputs"]["strength_model"] == 1.2
    assert comfy.graphs[-1][w.H_PREVIEW]["inputs"]["model"] == [w.MOTION_LORA, 0]
    asset = c.get("/api/assets").json()[0]
    assert asset["params"]["motion_lora"] == 1.2
    assert c.post(f"/api/assets/{asset['id']}/remix").json()["h3"]["motion_lora"] == 1.2


def test_comfy_discovers_loras(monkeypatch):
    from app.comfy import ComfyClient

    client = ComfyClient("http://comfy.invalid")

    async def get(path, timeout):
        return httpx.Response(200, request=httpx.Request("GET", path), json={
            "LoraLoaderModelOnly": {"input": {"required": {
                "lora_name": [["speed.safetensors", "nested/other.safetensors", r"h3\motion.safetensors"], {}],
            }}},
        })

    monkeypatch.setattr(client.http, "get", get)

    async def run():
        try:
            assert await client.lora_names() == [
                "h3/motion.safetensors", "nested/other.safetensors", "speed.safetensors",
            ]
        finally:
            await client.aclose()

    asyncio.run(run())


def test_render_servers_apply_persist_and_route_requests(tmp_path):
    settings = Settings(data_dir=tmp_path / "data", web_only=True)
    render_token = "a" * 64
    wanted = {"comfy_url": "http://render-box:8188", "llm_url": "https://llm-box:8080", "render_token": render_token}
    with TestClient(create_app(settings)) as c:
        assert c.get("/api/settings/servers").json() == {
            "comfy_url": settings.comfy_url, "llm_url": settings.llm_url, "render_token": "",
        }
        response = c.put("/api/settings/servers", json={
            "comfy_url": wanted["comfy_url"] + "/",
            "llm_url": wanted["llm_url"] + "/",
            "render_token": wanted["render_token"],
        })
        assert response.status_code == 200, response.text
        assert response.json() == wanted
        assert json.loads((settings.data_dir / "render-servers.json").read_text()) == wanted
        d = c.app.state.deps
        assert d.comfy.base == wanted["comfy_url"]
        assert str(d.comfy.http.base_url).rstrip("/") == wanted["comfy_url"]
        assert str(d.llm.http.base_url).rstrip("/") == wanted["llm_url"]
        assert d.comfy.http.headers["Authorization"] == f"Bearer {render_token}"
        assert d.llm.http.headers["Authorization"] == f"Bearer {render_token}"

        calls = []

        def transport(request):
            calls.append(str(request.url))
            assert request.headers["Authorization"] == f"Bearer {render_token}"
            return httpx.Response(200, json={})

        async def probe():
            # Keep each client's configured base URL, but replace network IO with a local transport.
            for client in (d.comfy, d.llm):
                base_url = client.http.base_url
                await client.http.aclose()
                client.http = httpx.AsyncClient(
                    base_url=base_url,
                    headers={"Authorization": f"Bearer {render_token}"},
                    transport=httpx.MockTransport(transport),
                )
                assert await client.ok()

        c.portal.call(probe)
        assert calls == ["http://render-box:8188/api/system_stats", "https://llm-box:8080/health"]

    fresh = Settings(data_dir=settings.data_dir, web_only=True, comfy_url="http://env-box:8188")
    with TestClient(create_app(fresh)) as c:
        assert c.get("/api/settings/servers").json() == wanted
        assert c.app.state.deps.comfy.base == wanted["comfy_url"]
        assert str(c.app.state.deps.llm.http.base_url).rstrip("/") == wanted["llm_url"]


def test_render_server_health_endpoint(ctx):
    c, _, _ = ctx
    assert c.get("/api/settings/servers/health").json() == {"comfy_ok": True, "llm_ok": True, "info_ok": False}


@pytest.mark.parametrize("url", [
    "", "render-box:8188", "ftp://render-box:8188", "http://0.0.0.0:8188",
    "http://[::]:8188", "http://user:password@render-box:8188",
    "http://render-box:8188?token=secret", "http://render-box:8188/#fragment",
])
def test_render_servers_reject_invalid_urls(ctx, url):
    c, _, _ = ctx
    before = c.get("/api/settings/servers").json()
    for field in ("comfy_url", "llm_url"):
        assert c.put("/api/settings/servers", json={**before, field: url}).status_code == 422
    assert c.get("/api/settings/servers").json() == before
    assert not (c.app.state.deps.settings.data_dir / "render-servers.json").exists()


@pytest.mark.parametrize("token", ["", "short", "contains whitespace"])
def test_render_servers_reject_invalid_tokens(ctx, token):
    c, _, _ = ctx
    before = c.get("/api/settings/servers").json()
    if not token:
        return
    body = {**before, "render_token": token}
    assert c.put("/api/settings/servers", json=body).status_code == 422
    assert c.get("/api/settings/servers").json() == before


@pytest.mark.parametrize("attribute,value", [("current", "active-job"), ("_prep", ("job", None)), ("_probe", object())])
def test_render_servers_refuse_changes_while_busy(ctx, attribute, value):
    c, _, _ = ctx
    before = c.get("/api/settings/servers").json()
    worker = c.app.state.worker
    setattr(worker, attribute, value)
    try:
        response = c.put("/api/settings/servers", json={
            "comfy_url": "http://other:8188", "llm_url": "http://other:8080",
        })
        assert response.status_code == 409
        assert c.get("/api/settings/servers").json() == before
        assert not (c.app.state.deps.settings.data_dir / "render-servers.json").exists()
    finally:
        setattr(worker, attribute, None)


def test_render_servers_save_failure_does_not_apply(ctx, monkeypatch):
    c, _, _ = ctx
    before = c.get("/api/settings/servers").json()
    original = Path.replace

    def refuse(path, target):
        if path.name == "render-servers.tmp":
            raise PermissionError("test: read-only destination")
        return original(path, target)

    monkeypatch.setattr(Path, "replace", refuse)
    response = c.put("/api/settings/servers", json={
        "comfy_url": "http://other:8188", "llm_url": "http://other:8080",
    })
    assert response.status_code == 500
    assert "Could not save" in response.text
    assert c.get("/api/settings/servers").json() == before
    assert not (c.app.state.deps.settings.data_dir / "render-servers.json").exists()


def test_reel_batches_exclude_seen_and_preserve_filters(ctx):
    c, _, _ = ctx
    db = c.app.state.deps.db
    for i in range(26):
        asset = AssetMeta(
            id=f"video-{i}", kind="video", created_at=datetime.now(timezone.utc) - timedelta(days=i * 100), job_id="job",
            user_prompt="", enhanced_prompt="", enhance_enabled=False, file=f"{i}.mp4",
            rating=1 if i < 24 else 0, tags=["chosen"] if i < 25 else [],
            params={"refmods": [{"name": "character"}]} if i < 23 else {},
        )
        c.portal.call(db.insert_asset, asset)
    filters = {"rating": 1, "tag": "chosen", "character": "character"}
    first = c.post("/api/reel", json={**filters, "limit": 20}).json()
    first_ids = [a["id"] for a in first]
    assert len(set(first_ids)) == 20
    second = c.post("/api/reel", json={**filters, "exclude": first_ids}).json()
    second_ids = [a["id"] for a in second]
    assert len(second_ids) == 3 and not set(first_ids).intersection(second_ids)
    seen = first_ids + second_ids
    assert c.post("/api/reel", json={**filters, "exclude": seen}).json() == []
    restarted = c.post("/api/reel", json={**filters, "avoid_first": second_ids[-1]}).json()
    assert restarted[0]["id"] != second_ids[-1]
    all_matching = c.get("/api/reel", params={**filters, "limit": 100}).json()
    assert len(all_matching) == 23
    assert {asset["id"] for asset in all_matching} == {f"video-{i}" for i in range(23)}

    only_one = c.post("/api/reel", json={**filters, "exclude": seen[:-1], "avoid_first": seen[-1]}).json()
    assert [a["id"] for a in only_one] == [seen[-1]]
    many_exclusions = seen[:-1] + [f"missing-{i}" for i in range(1500)]
    assert [a["id"] for a in c.post("/api/reel", json={**filters, "exclude": many_exclusions}).json()] == [seen[-1]]


def wait(c, job_id, timeout=10):
    end = time.time() + timeout
    while time.time() < end:
        j = c.get(f"/api/jobs/{job_id}").json()
        if j["status"] in ("done", "failed", "cancelled"):
            return j
        time.sleep(0.05)
    raise AssertionError("timeout")


def wait_comfy(comfy, timeout=5):
    """Fail fast when a job never reaches FakeComfy (instead of hanging CI)."""
    deadline = time.monotonic() + timeout
    while not comfy.graphs:
        assert time.monotonic() < deadline, "ComfyUI never received a graph"
        time.sleep(0.02)


def test_image_two_variants(ctx):
    c, llm, comfy = ctx
    graphs_at_enhance = []
    orig = llm.stream

    async def spy(system, user, seed, temperature):
        graphs_at_enhance.append(len(comfy.graphs))
        async for chunk in orig(system, user, seed, temperature):
            yield chunk

    llm.stream = spy
    r = c.post("/api/jobs", json={"kind": "image", "prompt": "a cat", "variants": 2})
    assert r.status_code == 202, r.text
    j = wait(c, r.json()["id"])
    assert j["status"] == "done", j
    assert graphs_at_enhance == [0, 0]  # both prompts are written before the first render
    prompts = {g["18:17"]["inputs"]["value"] for g in comfy.graphs}
    assert len(prompts) == 2
    assets = c.get("/api/assets").json()
    assert len(assets) == 2
    a = assets[0]
    assert c.get(f"/api/assets/{a['id']}/file").status_code == 200
    assert c.get(f"/api/assets/{a['id']}/thumbnail").status_code == 200


def test_text_to_image_model_and_remix(ctx):
    c, llm, comfy = ctx
    caps = c.get("/api/capabilities").json()
    assert caps["image_model"] == "moss"
    assert [o["id"] for o in caps["image_models"]] == ["moss", "h3still"]
    req = {"kind": "image", "prompt": "a cat", "variants": 2,
           "image": {"model": "h3still", "seed": 42, "megapixels": 2.5},
           "h3": {"model": "motiontie", "sampler": "default", "steps": 10}}
    comfy.nodes = {}
    assert c.post("/api/jobs", json=req).status_code == 422
    comfy.nodes = {"FizgigH3StillLatent": {}}
    r = c.post("/api/jobs", json=req)
    assert r.status_code == 202, r.text
    assert wait(c, r.json()["id"])["status"] == "done"
    assert [g[w.H_NOISE]["inputs"]["noise_seed"] for g in comfy.graphs] == [42, 43]
    assert all(g[w.H_SCHEDULER]["inputs"]["steps"] == 10 for g in comfy.graphs)
    assert all(w.STILL_LATENT in g and w.H_REFMOD_LOADER not in g and w.H_LOAD_IMAGE not in g for g in comfy.graphs)
    assert len({g[w.H_PROMPT]["inputs"]["value"] for g in comfy.graphs}) == 2
    asset = c.get("/api/assets").json()[0]
    assert asset["params"]["image_model"] == "h3still" and asset["workflow"]["file"] == "h3_refmod_api.json"
    from app.worker import source_image_resources
    settings = c.app.state.deps.settings
    assert c.portal.call(source_image_resources, c.app.state.deps.db, asset["id"], settings) == w.h3_resources("motiontie")
    remix = c.post(f"/api/assets/{asset['id']}/remix", params={"reuse_prompt": True}).json()
    assert remix["kind"] == "image" and remix["image"]["model"] == "h3still"
    assert remix["h3"]["model"] == "motiontie" and remix["h3"]["steps"] == 10 and remix["reuse_enhanced_prompt"] == asset["enhanced_prompt"]
    remix["variants"] = 1
    assert wait(c, c.post("/api/jobs", json=remix).json()["id"])["status"] == "done"
    assert w.STILL_LATENT in comfy.graphs[-1]
    assert c.post("/api/jobs", json={**req, "image": {"model": "unknown"}}).status_code == 422
    assert wait(c, c.post("/api/jobs", json={"kind": "image", "prompt": "cat"}).json()["id"])["status"] == "done"
    assert w.M_LATENT in comfy.graphs[-1]
    moss = c.get("/api/assets").json()[0]
    from app.metadata import IMAGE_RESOURCES
    assert c.portal.call(source_image_resources, c.app.state.deps.db, moss["id"], settings) == IMAGE_RESOURCES


@pytest.mark.parametrize("model", ["moss", "h3still"])
@pytest.mark.parametrize("megapixels", [4, 8])
def test_large_image_resolutions_and_remix(ctx, model, megapixels):
    c, _, comfy = ctx
    r = c.post("/api/jobs", json={"kind": "image", "prompt": "a cat", "image": {"model": model, "megapixels": megapixels}})
    assert r.status_code == 202, r.text
    job = wait(c, r.json()["id"])
    assert job["status"] == "done", job
    graph = comfy.graphs[-1]
    assert graph[w.H_RES if model == "h3still" else w.M_RES]["inputs"]["megapixels"] == megapixels
    asset = c.get(f"/api/assets/{job['renders'][0]['asset_ids'][0]}").json()
    assert asset["params"]["megapixels"] == megapixels
    remix = c.post(f"/api/assets/{asset['id']}/remix").json()
    assert remix["image"]["megapixels"] == megapixels and remix["image"]["model"] == model


def test_large_edit_resolution_and_image_limit(ctx):
    c, _, comfy = ctx
    source = _asset(c, kind="image", prompt="a cat")
    req = {"kind": "edit", "prompt": "red", "source_asset_id": source, "image": {"megapixels": 8}}
    r = c.post("/api/jobs", json=req)
    assert r.status_code == 202, r.text
    job = wait(c, r.json()["id"])
    assert job["status"] == "done", job
    assert comfy.graphs[-1][w.H_EDIT_SCALE]["inputs"]["megapixels"] == 8
    remix = c.post(f"/api/assets/{job['renders'][0]['asset_ids'][0]}/remix").json()
    assert remix["kind"] == "edit" and remix["image"]["megapixels"] == 8
    assert c.post("/api/jobs", json={**req, "image": {"megapixels": 8.01}}).status_code == 422


def test_legacy_moss_assets_remain_viewable_but_cannot_be_remixed(ctx):
    c, _, _ = ctx
    assert wait(c, c.post("/api/jobs", json={"kind": "image", "prompt": "cat"}).json()["id"])["status"] == "done"
    original = c.get("/api/assets").json()[0]
    db = c.app.state.deps.db
    for i, params in enumerate(({"op": "edit"}, {"op": "edit", "edit_model": "legacy"},
                                {"op": "edit", "edit_model": "legacy", "reference_refmod": "mio_refMod"},
                                {"reference_refmod": "mio_refMod"})):
        asset = AssetMeta.model_validate({**original, "id": f"legacy{i}", "params": params})
        c.portal.call(db.insert_asset, asset)
        assert c.get(f"/api/assets/{asset.id}/file").status_code == 200
        assert c.post(f"/api/assets/{asset.id}/remix").status_code == 409
    r = c.post("/api/jobs", json={"kind": "edit", "prompt": "red", "source_asset_id": "legacy0"})
    assert r.status_code == 202 and wait(c, r.json()["id"])["status"] == "done"


def test_legacy_queued_jobs_fail_visibly(ctx):
    from datetime import UTC, datetime

    c, _, comfy = ctx
    worker = c.app.state.worker
    db = c.app.state.deps.db
    async def insert_old(job, request):
        data = job.model_dump(mode="json")
        data.pop("request_version")
        data["request"] = request
        await db.conn.execute("INSERT INTO jobs(id,status,created_at,data) VALUES(?,?,?,?)",
                              (job.id, job.status.value, job.created_at.isoformat(), json.dumps(data)))
        await db.conn.commit()

    for i, request in enumerate((
        {"kind": "edit", "prompt": "red", "source_asset_id": "old", "image": {"edit_model": "unknown"}},
        {"kind": "image", "prompt": "cat", "reference_refmod": "mio"},
        {"kind": "video", "prompt": "cat", "video": {"steps": 10, "refmods": [{"name": "mio"}]}},
    )):
        base = {k: v for k, v in request.items() if k not in ("image", "video", "reference_refmod")}
        job = Job(id=f"old-job-{i}", status=JobStatus.queued, request=JobCreate(**base), created_at=datetime.now(UTC))
        c.portal.call(insert_old, job, request)
        loaded = c.portal.call(db.get_job, job.id)
        assert not worker._prefetchable(loaded)
        c.portal.call(worker._run, loaded)
        result = c.get(f"/api/jobs/{job.id}").json()
        assert result["status"] == "failed" and "unsupported request version" in result["error"]
    assert len(c.get("/api/jobs").json()) >= 3
    done = Job(id="old-completed", status=JobStatus.done, request=JobCreate(kind="video", prompt="done"), created_at=datetime.now(UTC))
    old_request = {"kind": "video", "prompt": "done", "video": {"model": "motiontie", "steps": 10}}
    c.portal.call(insert_old, done, old_request)
    assert c.get("/api/jobs/old-completed").json()["status"] == "done"
    assert any(j["id"] == "old-completed" for j in c.get("/api/jobs").json())
    raw = c.portal.call(db._one, "SELECT data FROM jobs WHERE id=?", (done.id,))
    assert json.loads(raw)["request"] == old_request
    assert not comfy.graphs


def test_old_request_fields_are_rejected(ctx):
    c, _, _ = ctx
    base = {"kind": "image", "prompt": "cat"}
    for fields in ({"reference_refmod": "mio"}, {"image": {"ref_model": "h3still"}},
                   {"image": {"ref_copies": 3}}, {"video": {"model": "default"}},
                   {"video": {"steps": 8}}, {"video": {"refmods": []}}, {"h3": {"unexpected": True}}):
        assert c.post("/api/jobs", json={**base, **fields}).status_code == 422


def test_video_i2va_with_source(ctx):
    c, llm, comfy = ctx
    j = wait(c, c.post("/api/jobs", json={"kind": "image", "prompt": "a cat"}).json()["id"])
    src = c.get("/api/assets").json()[0]["id"]
    r = c.post("/api/jobs", json={"kind": "video", "prompt": "it jumps", "source_asset_id": src})
    assert r.status_code == 202, r.text
    j = wait(c, r.json()["id"])
    assert j["status"] == "done", j
    assert comfy.uploads
    video = [a for a in c.get("/api/assets").json() if a["kind"] == "video"][0]
    assert video["enhanced_prompt"].startswith(I2VA_LINE)
    assert video["params"]["mode"] == H3Mode.I2VA.value
    tree = c.get("/api/gallery").json()
    assert len(tree) == 1 and tree[0]["id"] == src
    assert [k["id"] for k in tree[0]["children"]] == [video["id"]]
    assert c.get(f"/api/gallery/{src}").json()["children"][0]["id"] == video["id"]
    assert c.get(f"/api/gallery/{video['id']}").json()["id"] == src  # a child resolves to its root
    # a video's first frame can seed another video
    r = c.post("/api/jobs", json={"kind": "video", "prompt": "again", "source_asset_id": video["id"]})
    assert r.status_code == 202, r.text
    assert wait(c, r.json()["id"])["status"] == "done"
    assert comfy.uploaded[-1] == b"o.png"  # first frame comes from the original image, not the video's poster
    video2 = [a for a in c.get("/api/assets").json() if a["kind"] == "video" and a["id"] != video["id"]][0]
    # ...and a video of a text-only video falls back to its poster
    r = c.post("/api/jobs", json={"kind": "video", "prompt": "t2v"})
    assert wait(c, r.json()["id"])["status"] == "done"
    t2v = [a for a in c.get("/api/assets").json() if a["kind"] == "video" and not a["source_asset_id"]][0]
    r = c.post("/api/jobs", json={"kind": "video", "prompt": "from t2v", "source_asset_id": t2v["id"]})
    assert wait(c, r.json()["id"])["status"] == "done"
    assert comfy.uploaded[-1] == b"p.png"
    assert video2["source_asset_id"] == src  # flattened under the original image
    # deleting the image removes the derived video
    assert c.delete(f"/api/assets/{src}").status_code == 204
    assert c.get(f"/api/assets/{video['id']}").status_code == 404


def test_deleting_a_video_keeps_its_remixes(ctx):
    c, _, _ = ctx

    def make(**body):
        r = c.post("/api/jobs", json=body)
        assert wait(c, r.json()["id"])["status"] == "done"
        return max(c.get("/api/assets").json(), key=lambda a: a["created_at"])["id"]

    root = make(kind="video", prompt="t2v")
    remix1 = make(kind="video", prompt="a", source_asset_id=root)
    remix2 = make(kind="video", prompt="b", source_asset_id=remix1)
    assert c.get(f"/api/assets/{remix1}").json()["source_asset_id"] == root
    assert c.get(f"/api/assets/{remix2}").json()["source_asset_id"] == root  # remixes are flattened under the original
    assert c.delete(f"/api/assets/{root}").status_code == 204
    assert c.get(f"/api/assets/{root}").status_code == 404
    for kid in (remix1, remix2):
        assert c.get(f"/api/assets/{kid}").json()["source_asset_id"] is None  # became roots
    assert {t["id"] for t in c.get("/api/gallery").json()} == {remix1, remix2}
    # a bulk delete of everything leaves nothing behind
    r = c.post("/api/assets/delete", json={"ids": [remix1, remix2]})
    assert r.json()["count"] == 2
    assert c.get("/api/assets").json() == []


def test_video_variation_binds_to_original_image_not_parent_video(ctx):
    c, _, comfy = ctx
    image_job = c.post("/api/jobs", json={"kind": "image", "prompt": "portrait"})
    assert wait(c, image_job.json()["id"])["status"] == "done"
    image = next(a for a in c.get("/api/assets").json() if a["kind"] == "image")
    video_job = c.post("/api/jobs", json={
        "kind": "video", "prompt": "waves", "source_asset_id": image["id"],
    })
    assert wait(c, video_job.json()["id"])["status"] == "done"
    video = next(a for a in c.get("/api/assets").json() if a["kind"] == "video")

    remix = c.post(f"/api/assets/{video['id']}/remix").json()
    assert remix["source_asset_id"] == image["id"] and remix["parent_id"] == video["id"]

    queued = c.post("/api/jobs", json=remix)
    assert queued.status_code == 202
    assert queued.json()["request"]["source_asset_id"] == image["id"]
    assert c.delete(f"/api/assets/{video['id']}").status_code == 204
    result = wait(c, queued.json()["id"])
    assert result["status"] == "done", result
    newest = max(c.get("/api/assets").json(), key=lambda a: a["created_at"])
    assert newest["source_asset_id"] == image["id"]
    assert comfy.uploaded[-1] == b"o.png"


def _asset(c, **body):
    r = c.post("/api/jobs", json=body)
    assert r.status_code == 202, r.text
    assert wait(c, r.json()["id"])["status"] == "done"
    return max(c.get("/api/assets").json(), key=lambda a: a["created_at"])["id"]


def _source(c, asset_id):
    return c.get(f"/api/assets/{asset_id}").json().get("source_asset_id")


def test_deleting_an_image_takes_the_whole_subtree(ctx):
    c, _, _ = ctx
    image = _asset(c, kind="image", prompt="a cat")
    video = _asset(c, kind="video", prompt="x", source_asset_id=image)
    r = c.post(f"/api/assets/{video}/postprocess", json={"upscale": 2, "interpolate": 3})
    assert wait(c, r.json()["id"])["status"] == "done"
    post = max(c.get("/api/assets").json(), key=lambda a: a["created_at"])["id"]
    assert _source(c, post) == video
    assert c.post("/api/assets/delete", json={"ids": [image], "dry_run": True}).json()["count"] == 3
    assert len(c.get("/api/assets").json()) == 3  # a dry run removes nothing
    assert c.delete(f"/api/assets/{image}").status_code == 204
    assert c.get("/api/assets").json() == []


def test_deleting_a_video_moves_its_post_processed_copy_up(ctx):
    c, _, _ = ctx
    image = _asset(c, kind="image", prompt="a cat")
    video = _asset(c, kind="video", prompt="x", source_asset_id=image)
    r = c.post(f"/api/assets/{video}/postprocess", json={"upscale": 2, "interpolate": 3})
    assert wait(c, r.json()["id"])["status"] == "done"
    post = max(c.get("/api/assets").json(), key=lambda a: a["created_at"])["id"]
    assert c.delete(f"/api/assets/{video}").status_code == 204
    assert _source(c, post) == image
    assert [k["id"] for k in c.get("/api/gallery").json()[0]["children"]] == [post]
    # the sidecar json follows the change, so the library can be rebuilt from the media folder
    sidecar = c.app.state.deps.settings.media_dir / f"{post}.json"
    assert image in sidecar.read_text(encoding="utf8")


def test_bulk_delete_ignores_unknown_and_duplicate_ids(ctx):
    c, _, _ = ctx
    image = _asset(c, kind="image", prompt="a cat")
    r = c.post("/api/assets/delete", json={"ids": [image, image, "nope"]})
    assert r.json()["count"] == 1
    assert c.get("/api/assets").json() == []
    assert c.post("/api/assets/delete", json={"ids": []}).json()["count"] == 0
    assert c.delete(f"/api/assets/{image}").status_code == 404


def test_bulk_delete_previews_liked_descendants_and_requires_confirmation(ctx):
    c, _, _ = ctx
    image = _asset(c, kind="image", prompt="a cat")
    video = _asset(c, kind="video", prompt="x", source_asset_id=image)
    assert c.put(f"/api/assets/{video}/rating", json={"rating": 1}).status_code == 200
    preview = c.post("/api/assets/delete", json={"ids": [image, video, image], "dry_run": True}).json()
    assert preview["count"] == 2 and preview["liked_ids"] == [video]
    denied = c.post("/api/assets/delete", json={"ids": [image]})
    assert denied.status_code == 409
    assert c.get(f"/api/assets/{image}").status_code == 200
    assert c.get(f"/api/assets/{video}").status_code == 200
    removed = c.post("/api/assets/delete", json={"ids": [image], "confirmed_liked_ids": preview["liked_ids"]})
    assert removed.status_code == 200 and removed.json()["count"] == 2
    assert c.get(f"/api/assets/{video}").status_code == 404


def test_bulk_delete_rechecks_likes_and_excludes_surviving_video_children(ctx):
    c, _, _ = ctx
    image = _asset(c, kind="image", prompt="a cat")
    video = _asset(c, kind="video", prompt="x", source_asset_id=image)
    r = c.post(f"/api/assets/{video}/postprocess", json={"upscale": 2, "interpolate": 1})
    assert wait(c, r.json()["id"])["status"] == "done"
    post = max(c.get("/api/assets").json(), key=lambda a: a["created_at"])["id"]
    assert c.put(f"/api/assets/{post}/rating", json={"rating": 1}).status_code == 200
    preview = c.post("/api/assets/delete", json={"ids": [video], "dry_run": True}).json()
    assert preview == {"count": 1, "liked_ids": []}
    assert c.put(f"/api/assets/{video}/rating", json={"rating": 1}).status_code == 200
    denied = c.post("/api/assets/delete", json={"ids": [video], "confirmed_liked_ids": preview["liked_ids"]})
    assert denied.status_code == 409
    assert c.get(f"/api/assets/{video}").status_code == 200
    preview = c.post("/api/assets/delete", json={"ids": [video], "dry_run": True}).json()
    assert preview == {"count": 1, "liked_ids": [video]}
    assert c.post("/api/assets/delete", json={"ids": [video], "confirmed_liked_ids": preview["liked_ids"]}).status_code == 200
    assert c.get(f"/api/assets/{post}").status_code == 200
    assert _source(c, post) == image


def test_result_of_a_job_whose_source_was_deleted_stays_visible(ctx):
    c, _, comfy = ctx
    image = _asset(c, kind="image", prompt="a cat")
    comfy.delay = 0.6
    graphs = len(comfy.graphs)
    jid = c.post("/api/jobs", json={"kind": "video", "prompt": "x", "source_asset_id": image}).json()["id"]
    while len(comfy.graphs) == graphs:
        time.sleep(0.02)
    assert c.delete(f"/api/assets/{image}").status_code == 204  # while the video renders
    assert wait(c, jid)["status"] == "done"
    video = c.get("/api/assets").json()[0]["id"]
    assert _source(c, video) is None
    assert [t["id"] for t in c.get("/api/gallery").json()] == [video]


def test_assets_with_a_missing_source_are_shown_as_roots(ctx):
    c, _, _ = ctx
    image = _asset(c, kind="image", prompt="a cat")
    video = _asset(c, kind="video", prompt="x", source_asset_id=image)
    db = c.app.state.deps.db
    c.portal.call(db.set_source, video, "gone")
    assert video in {t["id"] for t in c.get("/api/gallery").json()}
    assert c.get(f"/api/gallery/{video}").json()["id"] == video


def test_invalid_input_is_rejected_not_a_500(ctx):
    c, _, _ = ctx
    assert c.get("/api/assets?before=yesterday").status_code == 422
    assert c.get("/api/gallery?before=yesterday").status_code == 422
    assert c.post("/api/jobs", json={"kind": "video", "prompt": "x", "post_of": "nope", "video": {"upscale": 2}}).status_code == 422
    image = _asset(c, kind="image", prompt="a cat")
    assert c.post("/api/jobs", json={"kind": "video", "prompt": "x", "post_of": image, "video": {"upscale": 2}}).status_code == 422


def test_assets_time_range(ctx):
    c, _, _ = ctx
    first = _asset(c, kind="image", prompt="a cat")
    time.sleep(0.05)
    mid = c.get(f"/api/assets/{first}").json()["created_at"]
    second = _asset(c, kind="image", prompt="a dog")
    ids = lambda **q: {a["id"] for a in c.get("/api/assets", params=q).json()}  # noqa: E731
    assert ids(since=mid) == {first, second}  # the start is inclusive
    assert ids(until=mid) == set()  # the end is not
    assert ids(since="2999-01-01T00:00:00Z") == set()
    assert ids(until="2999-01-01T00:00:00Z") == {first, second}
    later = c.get(f"/api/assets/{second}").json()["created_at"]
    assert ids(since=later) == {second} and ids(until=later) == {first}
    assert c.get("/api/assets?since=yesterday").status_code == 422


def test_h3_model_setting(tmp_path, monkeypatch):
    monkeypatch.setattr("app.worker._video_size", lambda data: (480, 704))
    (tmp_path / "models" / "refmods").mkdir(parents=True)
    install_vaes(tmp_path / "models")
    s = Settings(data_dir=tmp_path / "data", models_dir=tmp_path / "models", h3_model="motiontie")
    comfy = FakeComfy()
    with TestClient(create_app(s, comfy, FakeLlm())) as c:
        body = {"kind": "video", "prompt": "x"}
        r = c.post("/api/jobs", json=body)
        assert r.status_code == 422 and "motiontie" in r.text  # the checkpoint is not installed
        unet = tmp_path / "models" / "diffusion_models" / w.H3_MODELS["motiontie"]["unet"]
        unet.parent.mkdir(parents=True, exist_ok=True)
        unet.touch()
        r = c.post("/api/jobs", json=body)
        assert r.status_code == 202, r.text
        assert wait(c, r.json()["id"])["status"] == "done"
        g = comfy.graphs[-1]
        assert g["5509"]["inputs"]["unet_name"] == w.H3_MODELS["motiontie"]["unet"]
        assert (g["5489"]["inputs"]["vae_name"], g["5490"]["inputs"]["vae_name"]) == (w.H3_VAES["video"], w.H3_VAES["audio"])
        video = c.get("/api/assets").json()[0]
        assert video["params"]["h3_model"] == "motiontie"
        # a post-processed copy stays tagged with its source's checkpoint
        r = c.post(f"/api/assets/{video['id']}/postprocess", json={"upscale": 2, "interpolate": 1})
        assert wait(c, r.json()["id"])["status"] == "done"
        copy = [a for a in c.get("/api/assets").json() if a["id"] != video["id"]][0]
        assert copy["params"]["h3_model"] == "motiontie"


@pytest.mark.parametrize("missing", ["video", "still"])
def test_h3_vae_requirements_follow_render_kind(ctx, missing):
    c, _, comfy = ctx
    settings = c.app.state.deps.settings
    name = w.H3_VAES["video"] if missing == "video" else w.H3_STILL_VAES["video"]
    (settings.models_dir / "vae" / name).unlink()
    caps = c.get("/api/capabilities").json()
    still_option = next(option for option in caps["image_models"] if option["id"] == "h3still")
    assert still_option["available"] == (missing == "video")
    if missing == "still":
        assert name in still_option["reason"]

    video = c.post("/api/jobs", json={"kind": "video", "prompt": "a landscape", "enhance": False})
    still = c.post("/api/jobs", json={
        "kind": "image", "prompt": "a landscape", "enhance": False, "image": {"model": "h3still"},
    })
    allowed, refused = (still, video) if missing == "video" else (video, still)
    assert refused.status_code == 422 and name in refused.text
    assert allowed.status_code == 202, allowed.text
    assert wait(c, allowed.json()["id"])["status"] == "done"
    expected = w.H3_STILL_VAES["video"] if missing == "video" else w.H3_VAES["video"]
    assert comfy.graphs[-1]["5489"]["inputs"]["vae_name"] == expected


@pytest.mark.parametrize("old_model", ["default", "silktie"])
def test_retired_h3_settings_are_rejected(tmp_path, monkeypatch, caplog, old_model):
    monkeypatch.setenv("IMAGINE_H3_MODEL", old_model)
    with pytest.raises(ValidationError):
        Settings(data_dir=tmp_path / "data", models_dir=tmp_path / "models")
        assert client.get("/api/assets/legacy").json()["params"]["h3_model"] == old_model


def test_queued_retired_h3_job_fails_with_actionable_error(ctx):
    client, _, comfy = ctx
    job = Job(
        id="queued-old-model", request_version=2, status=JobStatus.queued,
        request=JobCreate(kind="video", prompt="portrait", h3={"model": "silktie"}),
        created_at=datetime.now(timezone.utc),
    )
    client.portal.call(client.app.state.deps.db.save_job, job)
    client.portal.call(client.app.state.worker.wake)
    result = wait(client, job.id)
    assert result["status"] == "failed"
    assert "silktie" in result["error"] and "resubmit with one of:" in result["error"] and "motiontie" in result["error"]
    assert not comfy.graphs


def test_models_are_chosen_per_job(tmp_path, monkeypatch):
    monkeypatch.setattr("app.worker._video_size", lambda data: (480, 704))
    (tmp_path / "models" / "refmods").mkdir(parents=True)
    models = tmp_path / "models"
    still_vae = models / "vae" / w.H3_STILL_VAES["video"]
    still_vae.parent.mkdir(parents=True, exist_ok=True)
    still_vae.touch()
    unet = models / "diffusion_models" / w.H3_MODELS["motiontie"]["unet"]
    comfy = FakeComfy()
    with TestClient(create_app(Settings(data_dir=tmp_path / "data", models_dir=models), comfy, FakeLlm())) as c:
        caps = c.get("/api/capabilities").json()
        assert (caps["h3_model"], caps["h3_sampler"]) == ("motiontie", "default")
        assert {o["id"]: o["available"] for o in caps["h3_models"]} == {"motiontie": False, "handtie": False}
        assert w.H3_VAES["video"] in caps["h3_models"][0]["reason"]  # no VAEs yet: no video can be made at all
        assert "h3/motiontie_" in caps["h3_models"][0]["reason"]  # the checkpoint is named first
        assert not next(o for o in caps["image_models"] if o["id"] == "h3still")["available"]

        video = {"kind": "video", "prompt": "x"}
        r = c.post("/api/jobs", json=video)
        assert r.status_code == 422 and w.H3_VAES["audio"] in r.text
        install_vaes(models)
        assert not c.get("/api/capabilities").json()["h3_models"][0]["available"]
        r = c.post("/api/jobs", json={**video, "h3": {"model": "motiontie"}})
        assert r.status_code == 422 and "motiontie" in r.text  # the checkpoint is not installed
        r = c.post("/api/jobs", json={**video, "h3": {"model": "nope"}})
        assert r.status_code == 422 and "unknown choice" in r.text

        unet.parent.mkdir(parents=True, exist_ok=True)
        unet.touch()
        assert c.get("/api/capabilities").json()["h3_models"][0]["available"]
        for removed in ("default", "silktie"):
            r = c.post("/api/jobs", json={**video, "h3": {"model": removed}})
            assert r.status_code == 422 and "unknown choice" in r.text
        wait(c, c.post("/api/jobs", json=video).json()["id"])  # the default model uses the same VAEs
        assert comfy.graphs[-1]["5489"]["inputs"]["vae_name"] == w.H3_VAES["video"]
        r = c.post("/api/jobs", json={**video, "h3": {"model": "motiontie"}})
        assert r.status_code == 202, r.text
        assert wait(c, r.json()["id"])["status"] == "done"
        assert comfy.graphs[-1]["5509"]["inputs"]["unet_name"] == w.H3_MODELS["motiontie"]["unet"]
        first = c.get("/api/assets").json()[0]
        assert first["params"]["h3_model"] == "motiontie"

        wait(c, c.post("/api/jobs", json=video).json()["id"])  # no choice: the server default
        assert comfy.graphs[-1]["5509"]["inputs"]["unet_name"] == w.H3_MODELS["motiontie"]["unet"]
        assert c.get("/api/assets").json()[0]["params"]["h3_model"] == "motiontie"

        # a remix keeps what the video was made with; so does a post-processed copy
        remix = c.post(f"/api/assets/{first['id']}/remix").json()
        assert remix["h3"]["model"] == "motiontie" and remix["h3"]["sampler"] == "default"
        r = c.post(f"/api/assets/{first['id']}/postprocess", json={"upscale": 2, "interpolate": 1})
        assert wait(c, r.json()["id"])["status"] == "done"
        copy = max(c.get("/api/assets").json(), key=lambda a: a["created_at"])
        assert copy["params"]["h3_model"] == "motiontie"

        wait(c, c.post("/api/jobs", json={"kind": "image", "prompt": "a cat"}).json()["id"])
        src = [a for a in c.get("/api/assets").json() if a["kind"] == "image"][0]["id"]
        edit = {"kind": "edit", "prompt": "red", "source_asset_id": src}
        for lora in ("unknown", "removed"):
            assert c.post("/api/jobs", json={**edit, "image": {"edit_model": lora}}).status_code == 422

        # H3 Still edits the source itself, as <Picture 1> of the reference conditioning
        comfy.nodes = {}
        r = c.post("/api/jobs", json={**edit, "h3": {"model": "motiontie"}})
        assert r.status_code == 422 and "no H3 Still node" in r.text
        comfy.nodes = {"FizgigH3StillLatent": {}}
        r = c.post("/api/jobs", json={**edit, "image": {"megapixels": 2.5}, "h3": {"model": "motiontie", "steps": 6}})
        assert r.status_code == 202, r.text
        assert wait(c, r.json()["id"])["status"] == "done"
        g = comfy.graphs[-1]
        cond = g["5645"]
        assert g[w.H_SCHEDULER]["inputs"]["steps"] == 6
        assert cond["class_type"] == "MiniMaxH3ReferenceToVideo" and cond["inputs"]["ref_images.ref_image_0"] == ["edit_scale", 0]
        assert g["5510:523"]["inputs"]["value"] == "<Picture 1> and red" and g["edit_scale"]["inputs"]["megapixels"] == 2.5
        assert g["edit_load"]["inputs"]["image"] in comfy.uploads and g["5509"]["inputs"]["unet_name"] == w.H3_MODELS["motiontie"]["unet"]
        made = [a for a in c.get("/api/assets").json() if a["params"].get("edit_model") == "h3still"][0]
        assert made["params"]["op"] == "edit" and made["params"]["h3_model"] == "motiontie" and made["source_asset_id"] == src
        remix = c.post(f"/api/assets/{made['id']}/remix").json()
        assert remix["kind"] == "edit" and remix["h3"]["model"] == "motiontie" and remix["h3"]["steps"] == 6

        (models / "refmods").mkdir(exist_ok=True)
        (models / "refmods" / "mio_refMod.safetensors").touch()
        png = io.BytesIO()
        Image.new("RGB", (4, 4)).save(png, format="PNG")

        async def fetch_png(filename, subfolder="", type_="output"):
            return png.getvalue() if filename.endswith(".png") else filename.encode()

        monkeypatch.setattr(comfy, "fetch", fetch_png)
        withmod = {**edit, "h3": {"model": "motiontie", "refmods": [{"name": "mio_refMod", "strength": 0.8, "copies": 3}]}}
        assert c.post("/api/jobs", json={**withmod, "h3": {"refmods": [{"name": "nope"}]}}).status_code == 422
        assert c.post("/api/jobs", json={**withmod, "h3": {"refmods": [{"name": "mio_refMod", "copies": 5}]}}).status_code == 422
        assert wait(c, c.post("/api/jobs", json=withmod).json()["id"])["status"] == "done"
        g = comfy.graphs[-1]
        stack = {e["mod"]: e for e in json.loads(g["5647"]["inputs"]["stack_data"])}
        assert stack["mio_refMod"]["copies"] == 3 and g["5646"]["inputs"]["use_audio"] is False  # a still has no audio to carry
        assert g["5646"]["inputs"]["conditioning"] == ["5645", 0] and g["5645"]["class_type"] == "MiniMaxH3ReferenceToVideo"
        assert g["5645"]["inputs"]["prompt"] == ["refmod_prompt", 0]
        made = max(c.get("/api/assets").json(), key=lambda a: a["created_at"])
        assert made["params"]["refmods"] == [{"name": "mio_refMod", "strength": 0.8, "copies": 3}] and "mio" in made["tags"]
        assert w.MIO_REFMOD_AIR.encode() in c.get(f"/api/assets/{made['id']}/file").content
        remix = c.post(f"/api/assets/{made['id']}/remix").json()
        assert remix["h3"]["refmods"][0]["name"] == "mio_refMod" and remix["prompt"].startswith("@mio")
        c.app.state.deps.settings.h3_refmod_hints = False
        assert wait(c, c.post("/api/jobs", json=withmod).json()["id"])["status"] == "done"
        assert comfy.graphs[-1]["5645"]["inputs"]["prompt"] == ["5510:523", 0] and "refmod_prompt" not in comfy.graphs[-1]

def test_h3_sampler_choice(tmp_path, monkeypatch):
    monkeypatch.setattr("app.worker._video_size", lambda data: (480, 704))
    (tmp_path / "models" / "refmods").mkdir(parents=True)
    install_vaes(tmp_path / "models")
    unet = tmp_path / "models" / "diffusion_models" / w.H3_MODELS["motiontie"]["unet"]
    unet.parent.mkdir(parents=True, exist_ok=True)
    unet.touch()
    comfy = FakeComfy()
    comfy.schedulers = ["simple", "beta"]  # ComfyUI has not been restarted since the node learned beta57
    with TestClient(create_app(Settings(data_dir=tmp_path / "data", models_dir=tmp_path / "models"), comfy, FakeLlm())) as c:
        opts = {o["id"]: o for o in c.get("/api/capabilities").json()["h3_samplers"]}
        assert opts["default"]["available"] and not opts["lcm_beta57"]["available"]
        assert "Restart ComfyUI" in opts["lcm_beta57"]["reason"]
        lcm = {"kind": "video", "prompt": "x", "h3": {"sampler": "lcm_beta57"}}
        r = c.post("/api/jobs", json=lcm)
        assert r.status_code == 422 and "beta57" in r.text

        comfy.schedulers = ["simple", "beta", "beta57"]  # restarted
        assert c.get("/api/capabilities").json()["h3_samplers"][1]["available"]
        assert wait(c, c.post("/api/jobs", json=lcm).json()["id"])["status"] == "done"
        g = comfy.graphs[-1]
        assert g["5496"]["inputs"]["sampler_name"] == "lcm" and g["5501"]["inputs"]["scheduler"] == "beta57"
        video = c.get("/api/assets").json()[0]
        assert video["params"]["h3_sampler"] == "lcm_beta57"
        assert c.post(f"/api/assets/{video['id']}/remix").json()["h3"]["sampler"] == "lcm_beta57"
        r = c.post(f"/api/assets/{video['id']}/postprocess", json={"upscale": 2, "interpolate": 1})
        assert wait(c, r.json()["id"])["status"] == "done"
        copy = max(c.get("/api/assets").json(), key=lambda a: a["created_at"])
        assert copy["params"]["h3_sampler"] == "lcm_beta57"

        wait(c, c.post("/api/jobs", json={"kind": "video", "prompt": "y"}).json()["id"])  # no choice: euler / simple
        g = comfy.graphs[-1]
        assert g["5496"]["inputs"]["sampler_name"] == "euler" and g["5501"]["inputs"]["scheduler"] == "simple"

        c.app.state.deps.settings.h3_sampler = "lcm_beta57"  # IMAGINE_H3_SAMPLER: the default for requests that do not choose
        wait(c, c.post("/api/jobs", json={"kind": "video", "prompt": "z"}).json()["id"])
        assert comfy.graphs[-1]["5496"]["inputs"]["sampler_name"] == "lcm"
        c.app.state.deps.settings.h3_sampler = "default"

        comfy.schedulers = ["simple", "beta"]  # ComfyUI came back without it: a video job is refused up front
        assert c.post("/api/jobs", json=lcm).status_code == 422
        assert c.post("/api/jobs", json={"kind": "video", "prompt": "plain"}).status_code == 202  # the default still runs
        assert c.post("/api/jobs", json={"kind": "image", "prompt": "a cat"}).status_code == 202  # images do not use it

        comfy.schedulers = None  # ComfyUI cannot be asked: the choice is not blocked
        assert c.get("/api/capabilities").json()["h3_samplers"][1]["available"]


def test_character_reference_models(tmp_path, monkeypatch):
    monkeypatch.setattr("app.worker._video_size", lambda data: (480, 704))
    models = tmp_path / "models"
    (models / "refmods").mkdir(parents=True)
    write_refmod(models / "refmods" / "mio_refMod.safetensors", {
        "kind": "bundle", "members": [{"kind": "video", "concept_type": "identity", "description": "Mio"}],
    })
    install_vaes(models)
    comfy = FakeComfy()
    comfy.nodes = {}
    with TestClient(create_app(Settings(data_dir=tmp_path / "data", models_dir=models), comfy, FakeLlm())) as c:
        caps = c.get("/api/capabilities").json()
        assert "no H3 Still node" in next(o for o in caps["image_models"] if o["id"] == "h3still")["reason"]
        ref = {"kind": "image", "prompt": "in a cafe", "h3": {"refmods": [{"name": "mio_refMod"}]}}
        r = c.post("/api/jobs", json=ref)
        assert r.status_code == 422 and "no H3 Still node" in r.text
        for removed in ("unknown-one", "unknown-two"):
            assert c.post("/api/jobs", json={**ref, "image": {"ref_model": removed}}).status_code == 422
        assert c.post("/api/jobs", json={**ref, "image": {"future_field": 1}}).status_code == 422
        still = {**ref, "h3": {**ref["h3"], "model": "motiontie", "sampler": "default", "steps": 10}}
        r = c.post("/api/jobs", json=still)
        assert r.status_code == 422 and "no H3 Still node" in r.text
        comfy.nodes = {"FizgigH3StillLatent": {}}
        assert c.post("/api/jobs", json={**still, "h3": {**still["h3"], "model": "nope"}}).status_code == 422
        unet = models / "diffusion_models" / w.H3_MODELS["motiontie"]["unet"]
        unet.parent.mkdir(parents=True, exist_ok=True)
        unet.touch()
        r = c.post("/api/jobs", json=still)
        assert r.status_code == 202, r.text
        assert wait(c, r.json()["id"])["status"] == "done"
        g = comfy.graphs[-1]
        assert g["still_latent"]["class_type"] == "FizgigH3StillLatent" and g["5504"]["inputs"]["latent_image"] == ["still_latent", 0]
        assert g["9"]["class_type"] == "SaveImage" and "5641" not in g and "5640" not in g  # no video, no first frame
        assert g["5509"]["inputs"]["unet_name"] == w.H3_MODELS["motiontie"]["unet"] and "5647" in g  # the refmod is applied
        assert not comfy.uploads  # H3 uses the refmod, not an icon
        made = max(c.get("/api/assets").json(), key=lambda a: a["created_at"])
        assert made["kind"] == "image" and made["params"]["image_model"] == "h3still" and made["params"]["h3_model"] == "motiontie"
        remix = c.post(f"/api/assets/{made['id']}/remix").json()
        assert remix["image"]["model"] == "h3still" and remix["h3"]["model"] == "motiontie" and remix["h3"]["steps"] == 10
        tight = {**still, "h3": {**still["h3"], "refmods": [{"name": "mio_refMod", "copies": 3}]}}
        assert c.post("/api/jobs", json={**still, "h3": {"refmods": [{"name": "mio_refMod", "copies": 9}]}}).status_code == 422
        assert c.post("/api/jobs", json={**still, "h3": {"refmods": [{"name": "mio_refMod", "strength": 0.8}]}}).status_code == 422
        assert c.post("/api/jobs", json={**still, "h3": {"refmods": [{"name": "mio_refMod"}] * 2}}).status_code == 422
        assert wait(c, c.post("/api/jobs", json={**ref, "image": {"model": "moss"}}).json()["id"])["status"] == "done"
        assert w.STILL_LATENT in comfy.graphs[-1]
        assert wait(c, c.post("/api/jobs", json=tight).json()["id"])["status"] == "done"
        stack = {e["mod"]: e for e in json.loads(comfy.graphs[-1]["5647"]["inputs"]["stack_data"])}
        assert stack["mio_refMod"]["copies"] == 3  # the default is one copy
        made = max(c.get("/api/assets").json(), key=lambda a: a["created_at"])
        assert c.post(f"/api/assets/{made['id']}/remix").json()["h3"]["refmods"][0]["copies"] == 3
        old_params = {
            **made["params"], "op": "edit", "edit_model": "h3still", "reference_refmod": "mio_refMod",
            "ref_copies": 3, "refmods": [],
        }
        old_params.pop("image_model")
        legacy = AssetMeta.model_validate({**made, "id": "old-h3-ref", "params": old_params})
        c.portal.call(c.app.state.deps.db.insert_asset, legacy)
        old_remix = c.post("/api/assets/old-h3-ref/remix?reuse_prompt=true")
        assert old_remix.status_code == 409

        video = {"kind": "video", "prompt": "dancing", "h3": {
            "model": "motiontie", "steps": 6, "refmods": [{"name": "mio_refMod", "strength": 0.7}],
        }}
        assert wait(c, c.post("/api/jobs", json=video).json()["id"])["status"] == "done"
        graph = comfy.graphs[-1]
        assert graph[w.H_SCHEDULER]["inputs"]["steps"] == 6
        assert graph[w.H_REFMOD_APPLY]["inputs"]["mods"] == [w.H_REQUIRE_REFMODS, 0]
        assert graph[w.H_COND]["inputs"]["prompt"] == [w.H_PROMPT_WITH_HINT, 0]
        asset = max(c.get("/api/assets").json(), key=lambda a: a["created_at"])
        remix = c.post(f"/api/assets/{asset['id']}/remix?reuse_prompt=true").json()
        assert remix["h3"]["refmods"][0]["strength"] == 0.7 and remix["h3"]["steps"] == 6
        assert remix["video"]["seed"] == asset["params"]["seed"]
        old_video_params = {k: v for k, v in asset["params"].items() if k not in ("h3_model", "h3_sampler")}
        old_video = AssetMeta.model_validate({**asset, "id": "old-video", "params": old_video_params})
        c.portal.call(c.app.state.deps.db.insert_asset, old_video)
        old_video_remix = c.post("/api/assets/old-video/remix")
        assert old_video_remix.status_code == 409
        post = c.post(f"/api/assets/{asset['id']}/postprocess", json={"upscale": 2, "interpolate": 1})
        assert wait(c, post.json()["id"])["status"] == "done"
        copied = max(c.get("/api/assets").json(), key=lambda a: a["created_at"])
        assert copied["params"]["refmods"] == asset["params"]["refmods"] and copied["params"]["steps"] == 6

        assert wait(c, c.post("/api/jobs", json=ref).json()["id"])["status"] == "done"
        assert comfy.graphs[-1]["still_latent"]["class_type"] == "FizgigH3StillLatent"
        assert c.post("/api/jobs", json={**ref, "image": {"ref_model": "nope"}}).status_code == 422
        # plain images and videos are untouched by all of this
        assert c.post("/api/jobs", json={"kind": "image", "prompt": "a cat"}).status_code == 202


def test_missing_media_file_is_a_404(ctx):
    c, _, _ = ctx
    image = _asset(c, kind="image", prompt="a cat")
    (c.app.state.deps.settings.media_dir / c.get(f"/api/assets/{image}").json()["file"]).unlink()
    for tail in ("file", "download", "thumbnail", "gallery-thumbnail"):
        assert c.get(f"/api/assets/{image}/{tail}").status_code == 404, tail
    assert c.delete(f"/api/assets/{image}").status_code == 204  # the entry can still be cleaned up


def test_gallery_thumbnail_is_small_cached_and_removed(ctx):
    c, _, _ = ctx
    asset_id = _asset(c, kind="image", prompt="a cat")
    settings = c.app.state.deps.settings
    meta = c.get(f"/api/assets/{asset_id}").json()
    source = settings.media_dir / meta["file"]
    Image.new("RGBA", (1600, 1000), (12, 34, 56, 128)).save(source)
    original = source.read_bytes()
    url = f"/api/assets/{asset_id}/gallery-thumbnail"
    first = c.get(url)
    assert first.status_code == 200 and first.headers["content-type"] == "image/webp"
    with Image.open(io.BytesIO(first.content)) as thumbnail:
        assert thumbnail.size == (768, 480) and thumbnail.mode == "RGBA"
    assert c.get(f"/api/assets/{asset_id}/thumbnail").content == original
    cached = settings.data_dir / "gallery_thumbnails" / f"{asset_id}.webp"
    stamp = cached.stat().st_mtime_ns
    assert c.get(url).content == first.content and cached.stat().st_mtime_ns == stamp

    Image.new("RGB", (800, 1200), "blue").save(source)
    os.utime(source, ns=(stamp + 1_000_000_000, stamp + 1_000_000_000))
    with Image.open(io.BytesIO(c.get(url).content)) as thumbnail:
        assert thumbnail.size == (512, 768)
    assert c.delete(f"/api/assets/{asset_id}").status_code == 204
    assert not cached.exists() and c.get(url).status_code == 404


def test_gallery_thumbnail_uses_video_poster(ctx):
    c, _, _ = ctx
    asset_id = _asset(c, kind="video", prompt="a cat")
    meta = c.get(f"/api/assets/{asset_id}").json()
    poster = c.app.state.deps.settings.media_dir / meta["thumbnail"]
    Image.new("RGB", (1200, 800), "red").save(poster)
    original = poster.read_bytes()
    response = c.get(f"/api/assets/{asset_id}/gallery-thumbnail")
    with Image.open(io.BytesIO(response.content)) as thumbnail:
        assert thumbnail.size == (768, 512)
    assert c.get(f"/api/assets/{asset_id}/thumbnail").content == original


def test_delete_survives_a_file_that_cannot_be_removed(ctx, monkeypatch):
    c, _, _ = ctx
    image = _asset(c, kind="image", prompt="a cat")
    real = Path.unlink

    def locked(self, missing_ok=False):
        if self.suffix == ".png":
            raise PermissionError("in use")  # what Windows does to a file that is being streamed
        real(self, missing_ok=missing_ok)

    monkeypatch.setattr(Path, "unlink", locked)
    assert c.delete(f"/api/assets/{image}").status_code == 204
    assert c.get(f"/api/assets/{image}").status_code == 404


def test_empty_prompt_skips_the_llm(ctx):
    c, llm, comfy = ctx
    assert wait(c, c.post("/api/jobs", json={"kind": "image", "prompt": "a cat"}).json()["id"])["status"] == "done"
    src = c.get("/api/assets").json()[0]
    calls = len(llm.calls)
    r = c.post("/api/jobs", json={    "kind": "video", "prompt": "", "enhance": False, "source_asset_id": src["id"], "use_source_context": True})
    assert r.status_code == 202, r.text
    assert wait(c, r.json()["id"])["status"] == "done"
    video = [a for a in c.get("/api/assets").json() if a["kind"] == "video"][0]
    assert src["enhanced_prompt"] in video["enhanced_prompt"] and video["enhanced_prompt"].startswith(I2VA_LINE)
    assert len(llm.calls) == calls
    r = c.post("/api/jobs", json={"kind": "video", "prompt": "", "source_asset_id": src["id"], "use_source_context": True})
    assert wait(c, r.json()["id"])["status"] == "done" and len(llm.calls) == calls + 1
    assert c.post("/api/jobs", json={"kind": "edit", "prompt": "", "source_asset_id": src["id"]}).status_code == 422


def test_next_job_is_enhanced_while_rendering(ctx):
    c, llm, comfy = ctx
    comfy.delay = 0.6
    a = c.post("/api/jobs", json={"kind": "image", "prompt": "one", "variants": 1}).json()["id"]
    wait_comfy(comfy)
    b = c.post("/api/jobs", json={"kind": "image", "prompt": "two", "variants": 1}).json()["id"]
    time.sleep(0.3)
    assert len(llm.calls) == 2 and c.get(f"/api/jobs/{a}").json()["status"] == "running"
    assert c.get(f"/api/jobs/{b}").json()["status"] == "queued" and len(comfy.graphs) == 1
    assert wait(c, a)["status"] == "done" and wait(c, b)["status"] == "done"
    assert len(comfy.graphs) == 2 and len(llm.calls) == 2


class ReportedInfo:
    """Stand-in for the rendering computer's capability service."""

    def __init__(self, low_vram: bool):
        from app.render_info import RenderInfo
        self.info = RenderInfo(low_vram=low_vram)
        self.configured: tuple[str, str] | None = None

    @property
    def reported(self):
        return self.info

    def configure(self, comfy_url: str, render_token: str = "") -> None:
        self.configured = (comfy_url, render_token)

    def low_vram(self, fallback: bool) -> bool:
        return fallback if self.info is None else self.info.low_vram

    def model_path_sep(self, fallback: str = "/") -> str:
        return fallback if self.info is None else self.info.model_path_sep

    async def refresh(self):
        return self.info

    async def fetch_refmod_thumbnail(self, name: str):
        return None

    async def aclose(self):
        pass


def test_render_host_low_vram_overrides_the_web_launch_flag(tmp_path, monkeypatch):
    monkeypatch.setattr("app.worker._video_size", lambda data: (480, 704))
    llm, comfy = FakeLlm(), FakeComfy()
    comfy.delay = 0.6
    info = ReportedInfo(True)
    s = Settings(data_dir=tmp_path / "data", models_dir=tmp_path / "models", low_vram=False)
    with TestClient(create_app(s, comfy, llm, render_info=info)) as c:
        assert c.get("/api/capabilities").json()["low_vram"] is True
        assert c.get("/api/settings/servers/health").json()["info_ok"] is True
        saved = c.put("/api/settings/servers", json={
            "comfy_url": "http://render-box:8188", "llm_url": "http://render-box:8080", "render_token": "t" * 32,
        }).json()
        assert info.configured == (saved["comfy_url"], saved["render_token"])
        a = c.post("/api/jobs", json={"kind": "image", "prompt": "one", "variants": 1}).json()["id"]
        wait_comfy(comfy)
        b = c.post("/api/jobs", json={"kind": "image", "prompt": "two", "variants": 1}).json()["id"]
        time.sleep(0.3)
        assert len(llm.calls) == 1 and c.get(f"/api/jobs/{a}").json()["status"] == "running"
        assert c.get(f"/api/jobs/{b}").json()["status"] == "queued"
        assert wait(c, a)["status"] == "done" and wait(c, b)["status"] == "done"
        assert len(llm.calls) == 2 and comfy.free_calls == 2


def test_render_host_can_leave_low_vram_off(tmp_path, monkeypatch):
    monkeypatch.setattr("app.worker._video_size", lambda data: (480, 704))
    llm, comfy = FakeLlm(), FakeComfy()
    comfy.delay = 0.6
    s = Settings(data_dir=tmp_path / "data", models_dir=tmp_path / "models", low_vram=True)
    with TestClient(create_app(s, comfy, llm, render_info=ReportedInfo(False))) as c:
        assert c.get("/api/capabilities").json()["low_vram"] is False
        a = c.post("/api/jobs", json={"kind": "image", "prompt": "one", "variants": 1}).json()["id"]
        wait_comfy(comfy)
        b = c.post("/api/jobs", json={"kind": "image", "prompt": "two", "variants": 1}).json()["id"]
        time.sleep(0.3)
        assert len(llm.calls) == 2 and c.get(f"/api/jobs/{a}").json()["status"] == "running"
        assert wait(c, a)["status"] == "done" and wait(c, b)["status"] == "done"
        assert comfy.free_calls == 0


def test_low_vram_disables_enhance_while_rendering(tmp_path, monkeypatch):
    monkeypatch.setenv("IMAGINE_WORKFLOWS_DIR", str(Path(__file__).resolve().parents[1] / "comfy_workflows"))
    llm, comfy = FakeLlm(), FakeComfy()
    comfy.delay = 0.6
    s = Settings(data_dir=tmp_path / "data", models_dir=tmp_path / "models", low_vram=True)
    with TestClient(create_app(s, comfy, llm)) as c:
        assert c.get("/api/capabilities").json()["low_vram"] is True
        a = c.post("/api/jobs", json={"kind": "image", "prompt": "one", "variants": 1}).json()["id"]
        wait_comfy(comfy)
        b = c.post("/api/jobs", json={"kind": "image", "prompt": "two", "variants": 1}).json()["id"]
        time.sleep(0.3)
        assert len(llm.calls) == 1 and c.get(f"/api/jobs/{a}").json()["status"] == "running"
        assert c.get(f"/api/jobs/{b}").json()["status"] == "queued"
        assert wait(c, a)["status"] == "done" and wait(c, b)["status"] == "done"
        assert len(llm.calls) == 2 and len(comfy.graphs) == 2
        assert comfy.free_calls == 2  # unload Comfy after each job so the next enhance gets a clear GPU


def test_auto_tag_runs_before_comfy_render(ctx):
    c, llm, comfy = ctx
    # Vocabulary must be non-empty or auto-tag short-circuits without calling the LLM.
    assert c.post("/api/tags", json={"tag": "seed"}).status_code == 201

    order: list[str] = []
    orig_complete = llm.complete

    async def complete(system, user, seed, temperature=1.0):
        order.append("tag")
        return await orig_complete(system, user, seed, temperature)

    llm.complete = complete
    orig_run = comfy.run

    async def run(graph, preview_method="auto", *, model_path_sep="/"):
        order.append("render")
        async for ev in orig_run(graph, preview_method=preview_method, model_path_sep=model_path_sep):
            yield ev

    comfy.run = run
    assert wait(c, c.post("/api/jobs", json={"kind": "image", "prompt": "tagged first", "variants": 2}).json()["id"])["status"] == "done"
    assert order == ["tag", "tag", "render", "render"]
    assert len(llm.tag_calls) == 2


def test_cancel_prefetched_job(ctx):
    c, llm, comfy = ctx
    comfy.delay = 0.6
    c.post("/api/jobs", json={"kind": "image", "prompt": "one", "variants": 1})
    wait_comfy(comfy)
    b = c.post("/api/jobs", json={"kind": "image", "prompt": "two", "variants": 1}).json()["id"]
    time.sleep(0.2)
    assert c.post(f"/api/jobs/{b}/cancel").status_code == 200
    time.sleep(1.0)
    assert c.get(f"/api/jobs/{b}").json()["status"] == "cancelled" and len(comfy.graphs) == 1


def test_inline_post_previews_the_raw_clip(ctx):
    c, _, comfy = ctx
    j = wait(c, c.post("/api/jobs", json={"kind": "video", "prompt": "x", "video": {"upscale": 2, "interpolate": 3}}).json()["id"])
    assert j["status"] == "done" and len(comfy.graphs) == 2
    last = c.app.state.deps.bus.last_preview[j["id"]]  # post-processing must not replace it with sampler frames
    assert last["mime"] == "video/mp4" and last["final"]


def test_video_post_processing(ctx):
    c, _, comfy = ctx
    assert wait(c, c.post("/api/jobs", json={"kind": "video", "prompt": "x"}).json()["id"])["status"] == "done"
    assert len(comfy.graphs) == 1  # post-processing is off by default
    src = [a for a in c.get("/api/assets").json() if a["kind"] == "video"][0]
    assert c.post(f"/api/assets/{src['id']}/postprocess", json={"upscale": 1, "interpolate": 1}).status_code == 422
    r = c.post(f"/api/assets/{src['id']}/postprocess", json={"upscale": 2, "interpolate": 3})
    assert r.status_code == 202, r.text
    assert wait(c, r.json()["id"])["status"] == "done"
    post = comfy.graphs[-1]
    assert len(comfy.graphs) == 2 and post["interp"]["inputs"]["multiplier"] == 3
    assert post["rtx"]["inputs"]["upscale_method"] == "nvidia_rtx_vsr" and post["video"]["inputs"]["fps"] == 72
    new = [a for a in c.get("/api/assets").json() if a["kind"] == "video" and a["id"] != src["id"]][0]
    assert new["parent_id"] == src["id"] and new["source_asset_id"] == src["id"]
    assert new["enhanced_prompt"] == src["enhanced_prompt"] and new["params"]["fps"] == 72
    assert new["params"]["upscale"] == 2 and new["thumbnail"]
    assert c.get(f"/api/assets/{new['id']}/file").content == b"post.mp4"  # the post-processed file is the new asset
    assert c.post("/api/assets/nope/postprocess", json={}).status_code == 404


def test_video_limits_and_unknown_refmod(ctx):
    c, _, comfy = ctx
    long_video = c.post("/api/jobs", json={"kind": "video", "prompt": "x", "video": {"duration": 30.5}})
    assert long_video.status_code == 202
    assert wait(c, long_video.json()["id"])["status"] == "done"
    assert comfy.graphs[-1][w.H_DURATION]["inputs"]["value"] == 30.5
    assert c.get("/api/capabilities").json()["video_max_duration"] == 20  # slider maximum
    r = c.post("/api/jobs", json={"kind": "video", "prompt": "x", "h3": {"refmods": [{"name": "nope"}]}})
    assert r.status_code == 422


def test_image_enhancement_receives_current_refmod_hint(ctx):
    c, llm, comfy = ctx
    settings = c.app.state.deps.settings
    path = settings.refmod_dir / "runa_refMod.safetensors"

    def update(description):
        write_refmod(path, {"kind": "bundle", "members": [
            {"kind": "video", "concept_type": "identity", "description": description},
        ]})

    update("Her name is \u7460\u5948 (Runa).")
    image = {"kind": "image", "prompt": "at a cafe", "variants": 2, "h3": {"refmods": [{"name": "runa_refMod"}]}}
    assert wait(c, c.post("/api/jobs", json=image).json()["id"])["status"] == "done"
    assert all("'runa' (identity: Her name is \u7460\u5948 (Runa).)" in user for user, _ in llm.calls[-2:])
    assert all("Do not invent or describe" in user for user, _ in llm.calls[-2:])
    assert all(g[w.H_COND]["inputs"]["prompt"] == [w.H_PROMPT_WITH_HINT, 0] for g in comfy.graphs[-2:])

    update("updated character")
    assert wait(c, c.post("/api/jobs", json={**image, "variants": 1}).json()["id"])["status"] == "done"
    assert "identity: updated character" in llm.calls[-1][0]
    settings.h3_refmod_hints = False
    assert wait(c, c.post("/api/jobs", json={**image, "variants": 1}).json()["id"])["status"] == "done"
    assert "'runa'" in llm.calls[-1][0] and "updated character" not in llm.calls[-1][0]
    assert w.H_PROMPT_WITH_HINT not in comfy.graphs[-1]

    settings.h3_refmod_hints = True
    calls = len(llm.calls)
    assert wait(c, c.post("/api/jobs", json={**image, "variants": 1, "enhance": False}).json()["id"])["status"] == "done"
    assert wait(c, c.post("/api/jobs", json={**image, "variants": 1, "reuse_enhanced_prompt": "exact prompt"}).json()["id"])["status"] == "done"
    assert len(llm.calls) == calls
    path.write_bytes(b"broken")
    failed = wait(c, c.post("/api/jobs", json={**image, "variants": 1}).json()["id"])
    assert failed["status"] == "failed" and "Cannot read refmod hint for runa_refMod" in failed["error"]
    assert len(llm.calls) == calls


def test_video_enhancement_receives_current_refmod_hint(ctx):
    c, llm, comfy = ctx
    settings = c.app.state.deps.settings
    path = settings.refmod_dir / "runa_refMod.safetensors"
    def update(description):
        write_refmod(path, {"kind": "bundle", "members": [
            {"kind": "video", "concept_type": "identity", "description": description},
            {"kind": "audio", "concept_type": "voice", "description": "soft voice"},
        ]})

    update("Her name is \u7460\u5948 (Runa).")
    video = {"kind": "video", "prompt": "waves", "h3": {"refmods": [{"name": "runa_refMod"}]}}
    assert wait(c, c.post("/api/jobs", json=video).json()["id"])["status"] == "done"
    assert "<Subject 1> is the reference character 'runa'" in llm.calls[-1][0]
    assert "identity: Her name is \u7460\u5948 (Runa)." in llm.calls[-1][0]
    assert "voice: soft voice" in llm.calls[-1][0]
    assert comfy.graphs[-1][w.H_COND]["inputs"]["prompt"] == [w.H_PROMPT_WITH_HINT, 0]

    assert wait(c, c.post("/api/jobs", json={"kind": "image", "prompt": "forest"}).json()["id"])["status"] == "done"
    src = next(a["id"] for a in c.get("/api/assets").json() if a["kind"] == "image")
    update("updated character")
    assert wait(c, c.post("/api/jobs", json={**video, "source_asset_id": src}).json()["id"])["status"] == "done"
    assert "Mode: I2VA" in llm.calls[-1][0] and "identity: updated character" in llm.calls[-1][0]

    settings.h3_refmod_hints = False
    assert wait(c, c.post("/api/jobs", json=video).json()["id"])["status"] == "done"
    assert "'runa'" in llm.calls[-1][0] and "updated character" not in llm.calls[-1][0]
    assert w.H_PROMPT_WITH_HINT not in comfy.graphs[-1]

    settings.h3_refmod_hints = True
    path.write_bytes(b"broken")
    calls = len(llm.calls)
    failed = wait(c, c.post("/api/jobs", json=video).json()["id"])
    assert failed["status"] == "failed" and "Cannot read refmod hint for runa_refMod" in failed["error"]
    assert len(llm.calls) == calls


def test_multiple_refmods_end_to_end(ctx):
    c, llm, comfy = ctx
    directory = c.app.state.deps.settings.refmod_dir
    for name in ("runa", "mio"):
        write_refmod(directory / f"{name}_refMod.safetensors", {"kind": "bundle", "members": [
            {"kind": "video", "concept_type": "identity", "description": f"{name} face"},
            {"kind": "audio", "concept_type": "voice", "description": f"{name} voice"},
        ]})
    refs = [{"name": "runa_refMod", "strength": 1, "copies": 2},
            {"name": "mio_refMod", "strength": 1, "copies": 3}]
    image = {"kind": "image", "prompt": "together", "h3": {"refmods": refs}}
    assert c.get("/api/capabilities").json()["max_refmods"] == 8
    for invalid in ([refs[0], refs[0]], [{"name": str(i)} for i in range(9)],
                    [{**refs[0], "strength": 1.1}]):
        assert c.post("/api/jobs", json={**image, "h3": {"refmods": invalid}}).status_code == 422
    for i in range(6):
        write_refmod(directory / f"extra{i}.safetensors", {"kind": "video", "description": f"extra{i}"})
    eight = refs + [{"name": f"extra{i}"} for i in range(6)]
    result = wait(c, c.post("/api/jobs", json={**image, "enhance": False, "h3": {"refmods": eight}}).json()["id"])
    assert result["status"] == "done", result
    stack = [e["mod"] for e in json.loads(comfy.graphs[-1]["5647"]["inputs"]["stack_data"]) if e["on"]]
    assert stack == [ref["name"] for ref in eight]
    result = wait(c, c.post("/api/jobs", json=image).json()["id"])
    assert result["status"] == "done", result
    message = llm.calls[-1][0]
    assert "<Subject 1> is the reference character 'runa' (identity: runa face; voice: runa voice)" in message
    assert "<Subject 2> is the reference character 'mio' (identity: mio face; voice: mio voice)" in message
    assert comfy.graphs[-1][w.H_PROMPT_WITH_HINT]["inputs"]["string_a"] == (
        "<Subject 1>: identity: runa face; voice: runa voice\n<Subject 2>: identity: mio face; voice: mio voice")
    asset = c.get("/api/assets").json()[0]
    assert asset["params"]["refmods"] == refs
    assert all(c.get("/api/assets", params={"character": name}).json() for name in ("runa_refMod", "mio_refMod"))
    for exact in (False, True):
        remix = c.post(f"/api/assets/{asset['id']}/remix", params={"reuse_prompt": exact}).json()
        assert remix["h3"]["refmods"] == refs
        assert remix["prompt"].startswith("@runa @mio ")
        assert bool(remix["reuse_enhanced_prompt"]) == exact

    video_refs = [{**refs[0], "strength": 0.6}, {**refs[1], "strength": 0.8}]
    video = {"kind": "video", "prompt": "together", "h3": {"refmods": video_refs}}
    result = wait(c, c.post("/api/jobs", json=video).json()["id"])
    assert result["status"] == "done", result
    assert "<Subject 1> is the reference character 'runa'" in llm.calls[-1][0]
    assert "<Subject 2> is the reference character 'mio'" in llm.calls[-1][0]
    stack = [e for e in json.loads(comfy.graphs[-1]["5647"]["inputs"]["stack_data"]) if e["on"]]
    assert [(e["mod"], e["str"], e["vstr"], e["copies"]) for e in stack] == [
        ("runa_refMod", 0.6, 1, 2), ("mio_refMod", 0.8, 1, 3)]
    video_asset = next(a for a in c.get("/api/assets").json() if a["kind"] == "video")
    assert video_asset["params"]["refmods"] == video_refs
    assert c.post(f"/api/assets/{video_asset['id']}/remix?reuse_prompt=true").json()["h3"]["refmods"] == video_refs
    post = c.post(f"/api/assets/{video_asset['id']}/postprocess", json={"upscale": 2, "interpolate": 1})
    assert wait(c, post.json()["id"])["status"] == "done"
    assert c.get("/api/assets").json()[0]["params"]["refmods"] == video_refs

    edit = {"kind": "edit", "prompt": "turn around", "source_asset_id": asset["id"], "h3": {"refmods": refs}}
    result = wait(c, c.post("/api/jobs", json=edit).json()["id"])
    assert result["status"] == "done", result
    assert comfy.graphs[-1][w.H_PROMPT_WITH_HINT]["inputs"]["string_a"].startswith("<Subject 1>: identity: runa face")
    edited = c.get("/api/assets").json()[0]
    assert edited["params"]["refmods"] == refs
    assert c.post(f"/api/assets/{edited['id']}/remix").json()["h3"]["refmods"] == refs

    (directory / "mio_refMod.safetensors").write_bytes(b"broken")
    failed = wait(c, c.post("/api/jobs", json={**video, "enhance": False}).json()["id"])
    assert failed["status"] == "failed" and "Cannot read refmod hint for mio_refMod" in failed["error"]
    c.app.state.deps.settings.h3_refmod_hints = False
    result = wait(c, c.post("/api/jobs", json={**video, "enhance": False}).json()["id"])
    assert result["status"] == "done" and w.H_PROMPT_WITH_HINT not in comfy.graphs[-1]


def test_typed_refmod_mentions_preserve_prompt_and_relationships(ctx):
    c, llm, comfy = ctx
    directory = c.app.state.deps.settings.refmod_dir
    for name in ("mio", "runa"):
        write_refmod(directory / f"{name}_refMod.safetensors", {
            "kind": "video", "concept_type": "identity", "description": name,
        })
    refs = [{"name": "runa_refMod"}, {"name": "mio_refMod"}]
    original = "@mio and @runa are talking to @unknown."
    normalized = "<Subject 2> and <Subject 1> are talking to @unknown."
    request = {"kind": "image", "prompt": original, "h3": {"refmods": refs}}
    job = c.post("/api/jobs", json=request).json()
    assert job["request"]["prompt"] == original
    result = wait(c, job["id"])
    assert result["status"] == "done", result
    assert f"User request: {normalized}" in llm.calls[-1][0]
    asset = c.get("/api/assets").json()[0]
    assert asset["user_prompt"] == original
    for exact in (False, True):
        remix = c.post(f"/api/assets/{asset['id']}/remix", params={"reuse_prompt": exact}).json()
        assert remix["prompt"] == original
        assert [r["name"] for r in remix["h3"]["refmods"]] == ["runa_refMod", "mio_refMod"]
        assert bool(remix["reuse_enhanced_prompt"]) == exact
        replay = wait(c, c.post("/api/jobs", json=remix).json()["id"])
        assert replay["status"] == "done", replay
        if exact:
            assert comfy.graphs[-1][w.H_PROMPT]["inputs"]["value"] == asset["enhanced_prompt"]
        else:
            assert f"User request: {normalized}" in llm.calls[-1][0]

    video = {**request, "kind": "video", "enhance": False}
    result = wait(c, c.post("/api/jobs", json=video).json()["id"])
    assert result["status"] == "done", result
    assert comfy.graphs[-1][w.H_PROMPT]["inputs"]["value"] == normalized
    edit = {**request, "kind": "edit", "source_asset_id": asset["id"]}
    result = wait(c, c.post("/api/jobs", json=edit).json()["id"])
    assert result["status"] == "done", result
    assert comfy.graphs[-1][w.H_PROMPT]["inputs"]["value"] == f"<Picture 1> and {normalized}"
    assert c.get("/api/assets").json()[0]["user_prompt"] == original


def test_refmod_mention_matching():
    from app.enhance import prompt_with_mentions, replace_refmod_mentions
    from app.schemas import RefmodRef

    refs = [RefmodRef(name="mio_refMod"), RefmodRef(name="runa_refMod")]
    prompt = "@MIO, @runa and @mio see email@runa and @unknown"
    assert replace_refmod_mentions(prompt, refs) == (
        "<Subject 1>, <Subject 2> and <Subject 1> see email@runa and @unknown")
    assert prompt_with_mentions(prompt, refs) == prompt
    assert prompt_with_mentions("talking", refs) == "@mio @runa talking"


def test_refmod_hint_metadata_formats_and_errors(tmp_path):
    from app.enhance import (
        embed_motion_inline, prepare_refmod_prompt, refmod_hints, subject_refmod_hints, refmod_members,
    )
    from app.schemas import RefmodRef

    ref = RefmodRef(name="character")
    path = tmp_path / "character.safetensors"
    write_refmod(path, {"kind": "video", "description": "standalone", "concept_type": "identity"})
    assert refmod_hints(tmp_path, [ref]) == {"character": "identity: standalone"}
    write_refmod(path)
    write_refmod(path, {"kind": "video", "description": ""})
    assert refmod_hints(tmp_path, [ref]) == {}
    path.write_bytes(struct.pack("<Q", 100_000_001))
    with pytest.raises(ValueError, match="header is too large"):
        refmod_hints(tmp_path, [ref])
    assert refmod_hints(tmp_path, [RefmodRef(name="character", strength=0)]) == {}

    motion = tmp_path / "pussyjob.safetensors"
    write_refmod(motion, {"kind": "video", "description": "rubbing motion", "concept_type": "pose_motion"})
    identity = tmp_path / "mio_refMod.safetensors"
    write_refmod(identity, {"kind": "video", "description": "Mio face", "concept_type": "identity"})
    refs = [RefmodRef(name="pussyjob"), RefmodRef(name="mio_refMod")]
    members = refmod_members(tmp_path, refs)
    assert subject_refmod_hints(members) == {"mio_refMod": "identity: Mio face"}
    assert embed_motion_inline("@pussyjob with @mio", [("pussyjob", "rubbing motion")]) == (
        "rubbing motion with @mio")
    prompt, hints, subjects = prepare_refmod_prompt(tmp_path, "@pussyjob with @mio", refs)
    assert prompt == "rubbing motion with <Subject 1>"
    assert hints == {"mio_refMod": "identity: Mio face"}
    assert [r.name for r in subjects] == ["mio_refMod"]
    assert prepare_refmod_prompt(tmp_path, "solo", [RefmodRef(name="pussyjob")])[0] == "solo rubbing motion"

    # Web-only: no local file, but render inventory still classifies pose_motion.
    remote = [{"name": "pussyjob", "has_thumbnail": False, "members": [
        {"concept_type": "pose_motion", "description": "remote motion"},
    ]}]
    text, hints, subjects = prepare_refmod_prompt(
        tmp_path / "empty", "@pussyjob now", [RefmodRef(name="pussyjob")],
        missing_ok=True, inventory=remote,
    )
    assert text == "remote motion now" and hints == {} and subjects == []


def test_remix_and_events_replay(ctx):
    c, *_ = ctx
    jid = c.post("/api/jobs", json={"kind": "image", "prompt": "a cat"}).json()["id"]
    wait(c, jid)
    asset = c.get("/api/assets").json()[0]
    faithful = c.post(f"/api/assets/{asset['id']}/remix?reuse_prompt=true").json()
    assert faithful["reuse_enhanced_prompt"] == asset["enhanced_prompt"]
    assert faithful["image"]["seed"] == asset["params"]["seed"]
    fresh = c.post(f"/api/assets/{asset['id']}/remix").json()
    assert fresh["reuse_enhanced_prompt"] is None and fresh["image"]["seed"] is None
    with c.stream("GET", f"/api/jobs/{jid}/events") as s:
        body = "".join(s.iter_text())
    assert "event: result" in body


def test_cancel_finished_conflicts_and_delete(ctx):
    c, *_ = ctx
    jid = c.post("/api/jobs", json={"kind": "image", "prompt": "a cat"}).json()["id"]
    wait(c, jid)
    assert c.post(f"/api/jobs/{jid}/cancel").status_code == 409
    aid = c.get("/api/assets").json()[0]["id"]
    assert c.delete(f"/api/assets/{aid}").status_code == 204
    assert c.get(f"/api/assets/{aid}").status_code == 404


def test_video_context_carries_the_series_of_edits(ctx):
    c, llm, comfy = ctx
    wait(c, c.post("/api/jobs", json={"kind": "image", "prompt": "a cat"}).json()["id"])
    base = c.get("/api/assets").json()[0]
    prev = base
    for text in ("make it red", "add a hat"):
        wait(c, c.post("/api/jobs", json={"kind": "edit", "prompt": text, "source_asset_id": prev["id"]}).json()["id"])
        prev = max(c.get("/api/assets").json(), key=lambda a: a["created_at"])
    r = c.post("/api/jobs", json={"kind": "video", "prompt": "", "enhance": False, "source_asset_id": prev["id"], "use_source_context": True})
    assert wait(c, r.json()["id"])["status"] == "done"
    video = [a for a in c.get("/api/assets").json() if a["kind"] == "video"][0]["enhanced_prompt"]
    assert base["enhanced_prompt"] in video and video.index("1. make it red") < video.index("2. add a hat")
    r = c.post("/api/jobs", json={"kind": "video", "prompt": "", "enhance": False, "source_asset_id": base["id"], "use_source_context": True})
    wait(c, r.json()["id"])
    assert "edited" not in [a for a in c.get("/api/assets").json() if a["kind"] == "video"][0]["enhanced_prompt"]  # an unedited image adds nothing


def test_edit_job(ctx):
    c, llm, comfy = ctx
    assert c.post("/api/jobs", json={"kind": "edit", "prompt": "make it red"}).status_code == 422  # needs a source
    wait(c, c.post("/api/jobs", json={"kind": "image", "prompt": "a cat"}).json()["id"])
    src = c.get("/api/assets").json()[0]["id"]
    r = c.post("/api/jobs", json={"kind": "edit", "prompt": "make the cat red", "variants": 2, "source_asset_id": src})
    assert r.status_code == 202, r.text
    assert wait(c, r.json()["id"])["status"] == "done"
    g = comfy.graphs[-1]
    assert g[w.H_PROMPT]["inputs"]["value"] == "<Picture 1> and make the cat red"
    assert g[w.H_COND]["class_type"] == "MiniMaxH3ReferenceToVideo"
    assert g[w.H_EDIT_LOAD]["inputs"]["image"].endswith(".png")
    assert comfy.graphs[-1][w.H_NOISE]["inputs"]["noise_seed"] != comfy.graphs[-2][w.H_NOISE]["inputs"]["noise_seed"]
    edits = [a for a in c.get("/api/assets").json() if a["params"].get("op") == "edit"]
    assert len(edits) == 2
    assert all(a["kind"] == "image" and a["source_asset_id"] == src and not a["enhance_enabled"] for a in edits)
    assert len(c.get("/api/gallery").json()[0]["children"]) == 2


def test_edit_accepts_root_video_poster(ctx):
    c, _, comfy = ctx
    wide = "16:9 (Widescreen)"
    assert wait(c, c.post("/api/jobs", json={
        "kind": "video", "prompt": "solo take", "video": {"aspect_ratio": wide, "megapixels": 0.4},
    }).json()["id"])["status"] == "done"
    root = next(a for a in c.get("/api/assets").json() if a["kind"] == "video" and not a["source_asset_id"])
    assert root["thumbnail"] and root["params"]["aspect_ratio"] == wide
    blocked = c.post("/api/jobs", json={"kind": "edit", "prompt": "make it blue", "source_asset_id": "missing"})
    assert blocked.status_code == 422
    # Edit request keeps the default image aspect; the saved edit must inherit the source shape.
    r = c.post("/api/jobs", json={
        "kind": "edit", "prompt": "make it blue", "source_asset_id": root["id"],
        "image": {"aspect_ratio": "2:3 (Portrait Photo)", "megapixels": 1},
    })
    assert r.status_code == 202, r.text
    assert wait(c, r.json()["id"])["status"] == "done"
    assert comfy.uploaded[-1] == b"p.png"  # poster of the root video
    edit = next(a for a in c.get("/api/assets").json() if a["params"].get("op") == "edit")
    assert edit["kind"] == "image" and edit["source_asset_id"] == root["id"]
    assert edit["params"]["aspect_ratio"] == wide
    # A derived video still rewrites to the original image, not the poster.
    image = _asset(c, kind="image", prompt="base")
    derived = _asset(c, kind="video", prompt="move", source_asset_id=image)
    r = c.post("/api/jobs", json={"kind": "edit", "prompt": "tilt", "source_asset_id": derived})
    assert r.status_code == 202, r.text
    assert wait(c, r.json()["id"])["status"] == "done"
    assert comfy.uploaded[-1] == b"o.png"
    child = next(a for a in c.get("/api/assets").json()
                 if a["params"].get("op") == "edit" and a["id"] != edit["id"])
    assert child["source_asset_id"] == image


def test_closest_aspect_matches_pixel_ratio():
    from app import metadata as md

    labels = [
        "1:1 (Square)", "2:3 (Portrait Photo)", "3:2 (Photo)", "16:9 (Widescreen)", "9:16 (Portrait Widescreen)",
    ]
    assert md.closest_aspect(1920, 1080, labels) == "16:9 (Widescreen)"
    assert md.closest_aspect(768, 1152, labels) == "2:3 (Portrait Photo)"
    assert md.closest_aspect(512, 512, labels) == "1:1 (Square)"
    assert md.closest_aspect(0, 100, labels) is None
    assert md.closest_aspect(100, 100, []) is None


def test_parse_tags_keeps_only_known():
    from app.tagging import parse_tags

    vocab = ["portrait", "夜", "cat"]
    assert parse_tags("Sure! [1, 2, 9]", vocab) == ["portrait", "夜"]  # numbers are positions; out of range is dropped
    assert parse_tags('["Portrait", "dog", " 夜 "]', vocab) == ["portrait", "夜"]  # names still work
    assert parse_tags("[3, 3]", vocab) == ["cat"]
    assert parse_tags("[]", vocab) == []
    assert parse_tags('["²", "①", "٣"]', vocab) == ["cat"]  # digit-like characters that int() rejects are not positions


def test_truncated_png_is_tolerated():
    from app import metadata as md

    assert md.png_info(b"\x89PNG\r\n\x1a\n\x00\x00") == ((0, 0), None)
    assert md.png_info(b"\x89PNG\r\n\x1a\n") == ((0, 0), None)

def test_tags_filter_and_autotag(ctx):
    c, llm, _ = ctx
    r = c.post("/api/jobs", json={"kind": "image", "prompt": "a cat", "variants": 2})
    assert wait(c, r.json()["id"])["status"] == "done"
    a, b = c.get("/api/assets").json()[:2]
    assert c.put(f"/api/assets/{a['id']}/tags", json={"tags": ["Cat ", "cat", "Night"]}).json()["tags"] == ["cat", "night"]
    assert [t["tag"] for t in c.get("/api/tags").json()] == ["cat", "night"]
    assert [x["id"] for x in c.get("/api/assets?tag=cat").json()] == [a["id"]]

    async def complete(system, user, seed, temperature=1.0):
        return '[1, 7]'

    llm.complete = complete
    assert c.post(f"/api/assets/{b['id']}/autotag").json()["tags"] == ["cat"]
    assert len(c.get("/api/assets?tag=cat").json()) == 2


def test_manage_tags_updates_assets_and_sidecars(ctx):
    c, llm, _ = ctx
    r = c.post("/api/jobs", json={"kind": "image", "prompt": "a cat", "variants": 2})
    assert wait(c, r.json()["id"])["status"] == "done"
    a, b = c.get("/api/assets").json()[:2]
    media = c.app.state.deps.settings.media_dir
    assert c.post("/api/tags", json={"tag": "  UNUSED  "}).json() == {"tag": "unused", "count": 0}
    assert c.post("/api/tags", json={"tag": "unused"}).status_code == 409
    assert c.post("/api/tags", json={"tag": "  "}).status_code == 422
    assert c.put(f"/api/assets/{a['id']}/tags", json={"tags": ["cat", "night"]}).status_code == 200
    assert c.put(f"/api/assets/{b['id']}/tags", json={"tags": ["cat"]}).status_code == 200

    r = c.post("/api/tags/rename", json={"old": " Cat ", "new": "Night"})
    assert r.status_code == 200 and r.json() == {"tag": "night", "count": 2}
    assert c.get("/api/tags").json() == [{"tag": "night", "count": 2}, {"tag": "unused", "count": 0}]
    for asset in (a, b):
        assert c.get(f"/api/assets/{asset['id']}").json()["tags"] == ["night"]
        assert json.loads((media / f"{asset['id']}.json").read_text(encoding="utf8"))["tags"] == ["night"]
    assert len(c.get("/api/assets?tag=night").json()) == 2
    assert c.get("/api/assets?tag=cat").json() == []
    assert c.post("/api/tags/rename", json={"old": "night", "new": " NIGHT "}).status_code == 422
    assert c.post("/api/tags/delete", json={"tag": "missing"}).status_code == 404

    async def complete(system, user, seed, temperature=1.0):
        return "[2]"

    llm.complete = complete
    assert c.post(f"/api/assets/{a['id']}/autotag").json()["tags"] == ["night", "unused"]
    r = c.post("/api/tags/delete", json={"tag": "night"})
    assert r.status_code == 200 and r.json() == {"tag": None, "count": 2}
    assert c.get("/api/tags").json() == [{"tag": "unused", "count": 1}]
    assert json.loads((media / f"{a['id']}.json").read_text(encoding="utf8"))["tags"] == ["unused"]
    assert json.loads((media / f"{b['id']}.json").read_text(encoding="utf8"))["tags"] == []


def test_tag_vocabulary_migrates_and_persists(tmp_path):
    import sqlite3
    from app.db import Database

    path = tmp_path / "legacy.db"
    asset = AssetMeta(
        id="legacy", kind="image", created_at=datetime.now(timezone.utc), job_id="job",
        user_prompt="", enhanced_prompt="", enhance_enabled=False, file="legacy.png", tags=["old"],
    )
    with sqlite3.connect(path) as conn:
        conn.execute("CREATE TABLE assets (id TEXT PRIMARY KEY, job_id TEXT NOT NULL, kind TEXT NOT NULL, created_at TEXT NOT NULL, data TEXT NOT NULL)")
        conn.execute("INSERT INTO assets VALUES (?, ?, ?, ?, ?)", (asset.id, asset.job_id, asset.kind.value, asset.created_at.isoformat(), asset.model_dump_json()))

    async def check():
        db = Database(path)
        await db.init()
        assert await db.tag_counts() == [("old", 1)]
        assert await db.add_tag("unassigned")
        await db.close()
        db = Database(path)
        await db.init()
        assert await db.tag_counts() == [("old", 1), ("unassigned", 0)]
        await db.close()

    asyncio.run(check())


def test_autotag_does_not_restore_deleted_vocabulary(ctx):
    c, llm, _ = ctx
    r = c.post("/api/jobs", json={"kind": "image", "prompt": "a cat"})
    assert wait(c, r.json()["id"])["status"] == "done"
    asset = c.get("/api/assets").json()[0]
    assert c.post("/api/tags", json={"tag": "obsolete"}).status_code == 201

    async def complete(system, user, seed, temperature=1.0):
        await c.app.state.deps.db.change_tag("obsolete", None)
        return "[1]"

    llm.complete = complete
    assert c.post(f"/api/assets/{asset['id']}/autotag").json()["tags"] == []
    assert c.get("/api/tags").json() == []


def test_new_asset_does_not_restore_deleted_auto_tag(ctx, monkeypatch):
    c, _, _ = ctx
    assert c.post("/api/tags", json={"tag": "obsolete"}).status_code == 201

    async def delayed_tag(self, prompt):
        await self.d.db.change_tag("obsolete", None)
        return ["obsolete"]

    monkeypatch.setattr("app.worker.Worker._auto_tags", delayed_tag)
    r = c.post("/api/jobs", json={"kind": "image", "prompt": "a cat"})
    assert wait(c, r.json()["id"])["status"] == "done"
    assert c.get("/api/assets").json()[0]["tags"] == []
    assert c.get("/api/tags").json() == []


def test_tag_rename_rolls_back_on_database_error(ctx):
    import sqlite3

    c, _, _ = ctx
    db = c.app.state.deps.db
    for asset_id in ("a", "b"):
        asset = AssetMeta(
            id=asset_id, kind="image", created_at=datetime.now(timezone.utc), job_id="job",
            user_prompt="", enhanced_prompt="", enhance_enabled=False, file=f"{asset_id}.png", tags=["old"],
        )
        c.portal.call(db.insert_asset, asset)

    async def install_failure():
        await db.conn.execute("CREATE TRIGGER fail_tag_update BEFORE UPDATE ON assets WHEN NEW.id='b' BEGIN SELECT RAISE(ABORT, 'test failure'); END")
        await db.conn.commit()

    c.portal.call(install_failure)
    with pytest.raises(sqlite3.IntegrityError, match="test failure"):
        c.post("/api/tags/rename", json={"old": "old", "new": "new"})
    assert c.get("/api/tags").json() == [{"tag": "old", "count": 2}]
    assert all(a["tags"] == ["old"] for a in c.get("/api/assets").json())


def test_tag_sidecar_failure_is_reported(ctx, monkeypatch):
    c, _, _ = ctx
    r = c.post("/api/jobs", json={"kind": "image", "prompt": "a cat", "variants": 2})
    assert wait(c, r.json()["id"])["status"] == "done"
    a, b = c.get("/api/assets").json()[:2]
    for asset in (a, b):
        assert c.put(f"/api/assets/{asset['id']}/tags", json={"tags": ["cat"]}).status_code == 200
    media = c.app.state.deps.settings.media_dir
    write_text = Path.write_text

    def fail_one(path, *args, **kwargs):
        if path.name == f"{a['id']}.json":
            raise OSError("permission denied")
        return write_text(path, *args, **kwargs)

    monkeypatch.setattr(Path, "write_text", fail_one)
    r = c.post("/api/tags/rename", json={"old": "cat", "new": "fox"})
    assert r.status_code == 500 and a["id"] in r.json()["detail"]
    assert "updated in the database" in r.json()["detail"]
    assert json.loads((media / f"{b['id']}.json").read_text(encoding="utf8"))["tags"] == ["fox"]
    assert c.get("/api/assets?tag=fox").json()

def test_auto_tag_pages_accumulate():
    from app.tagging import auto_tag

    seen = []

    class L:
        async def complete(self, system, user, seed, temperature=1.0):
            seen.append(user)
            return "[1]"  # the first tag of every page

    assert asyncio.run(auto_tag(L(), "x", ["a", "b", "c", "d", "e"], page_size=2)) == ["a", "c", "e"]
    assert len(seen) == 3 and "1. e" in seen[2]
