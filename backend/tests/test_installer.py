import asyncio
import json
from pathlib import Path

import httpx
import pytest

from app.config import Settings
from app.installer import Installer, download_profile, load_items

FILES = {
    "/org/repo/resolve/main/a.bin": b"a" * 3000,
    "/api/download/models/1": b"c" * 100,
}
MANIFEST = [
    {"repo": "org/repo", "file": "a.bin", "dest": "sub/a.bin", "note": "base"},
    {"profile": "nsfw", "url": "https://civitai.com/api/download/models/1", "dest": "c.bin", "note": "civitai"},
    {"profile": "sfw", "repo": "org/repo", "file": "missing.bin", "dest": "s.bin", "note": "sfw only"},
]


def make(tmp_path, seen):
    (tmp_path / "models.json").write_text(json.dumps(MANIFEST))

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append((req.url.path, req.headers.get("authorization"), req.headers.get("range")))
        body = FILES.get(req.url.path)
        if body is None:
            return httpx.Response(404)
        if rng := req.headers.get("range"):
            start = int(rng.split("=")[1].rstrip("-"))
            if start >= len(body):
                return httpx.Response(416, headers={"content-range": f"bytes */{len(body)}"})
            return httpx.Response(206, content=body[start:])
        return httpx.Response(200, content=body)

    s = Settings(data_dir=tmp_path / "data", models_dir=tmp_path / "models", models_manifest=tmp_path / "models.json")
    return Installer(s, httpx.MockTransport(handler)), s


async def finish(inst):
    await asyncio.wait_for(inst._task, 5)


async def test_download_profile_cli_returns_ready_status(tmp_path, monkeypatch):
    monkeypatch.setenv("IMAGINE_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("IMAGINE_MODELS_DIR", str(tmp_path / "models"))

    class FakeInstaller:
        running = False

        def __init__(self, settings):
            self.settings = settings

        def start(self, profile, civitai_token=None):
            assert profile == "sfw"
            assert civitai_token is None

        def status(self, profile):
            return type("Status", (), {"items": []})()

    monkeypatch.setattr("app.installer.Installer", FakeInstaller)
    assert await download_profile("sfw") == 0


async def test_download_profile_reports_filename_and_progress(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("IMAGINE_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("IMAGINE_MODELS_DIR", str(tmp_path / "models"))
    states = iter([
        type("Item", (), {"id": "models/large.safetensors", "status": "downloading", "bytes": 512, "total": 1024, "error": None})(),
        type("Item", (), {"id": "models/large.safetensors", "status": "present", "bytes": 1024, "total": 1024, "error": None})(),
        type("Item", (), {"id": "models/large.safetensors", "status": "present", "bytes": 1024, "total": 1024, "error": None})(),
    ])

    class FakeInstaller:
        running = True

        def __init__(self, settings):
            pass

        def start(self, profile, civitai_token=None):
            pass

        def status(self, profile=None):
            item = next(states)
            self.running = item.status != "present"
            return type("Status", (), {"items": [item]})()

    monkeypatch.setattr("app.installer.Installer", FakeInstaller)
    assert await download_profile("sfw") == 0
    output = capsys.readouterr().out
    assert "models/large.safetensors" in output and "50%" in output and "ready" in output


async def test_profiles_and_resume(tmp_path, monkeypatch):
    monkeypatch.delenv("CIVITAI_TOKEN", raising=False)
    seen = []
    inst, s = make(tmp_path, seen)
    assert [i.id for i in inst.status("sfw").items] == ["sub/a.bin", "s.bin"]
    assert [i.id for i in inst.status("nsfw").items] == ["sub/a.bin", "c.bin"]
    assert inst.status("nsfw").items[1].needs_token

    part = s.models_dir / "sub" / "a.bin.part"
    part.parent.mkdir(parents=True)
    part.write_bytes(b"a" * 1000)  # an interrupted download is resumed
    inst.start("nsfw")
    await finish(inst)

    st = {i.id: i for i in inst.status().items}
    assert (s.models_dir / "sub" / "a.bin").read_bytes() == FILES["/org/repo/resolve/main/a.bin"]
    assert st["sub/a.bin"].status == "present"
    assert st["c.bin"].status == "error" and "token" in st["c.bin"].error  # no request was made without a token
    assert ("/org/repo/resolve/main/a.bin", None, "bytes=1000-") in seen
    assert not any(p.startswith("/api/download") for p, *_ in seen)
    assert inst.profile() == "nsfw" and not inst.status().ready


async def test_finished_part_is_kept_but_an_oversized_one_restarts(tmp_path, monkeypatch):
    monkeypatch.delenv("CIVITAI_TOKEN", raising=False)
    inst, s = make(tmp_path, [])
    dest = s.models_dir / "sub" / "a.bin"
    part = dest.with_name("a.bin.part")
    part.parent.mkdir(parents=True)

    part.write_bytes(b"a" * 3000)  # complete, only the rename was missed
    inst.start("sfw")
    await finish(inst)
    assert dest.read_bytes() == FILES["/org/repo/resolve/main/a.bin"] and not part.exists()

    dest.unlink()
    part.write_bytes(b"a" * 4000)  # longer than the file on the server: stale
    inst.start("sfw")
    await finish(inst)
    st = {i.id: i for i in inst.status().items}["sub/a.bin"]
    assert st.status == "error" and "did not match" in st.error
    assert not part.exists() and not dest.exists()
    inst.start("sfw")  # the next run starts from scratch and succeeds
    await finish(inst)
    assert dest.read_bytes() == FILES["/org/repo/resolve/main/a.bin"]


def test_publish_falls_back_to_copy_on_restricted_volume(tmp_path, monkeypatch):
    part = tmp_path / "model.part"
    dest = tmp_path / "model.gguf"
    part.write_bytes(b"model")

    def deny_metadata(path, target):
        raise PermissionError()

    monkeypatch.setattr(Path, "replace", deny_metadata)
    Installer._publish(part, dest)
    assert dest.read_bytes() == b"model" and not part.exists()


async def test_token_is_sent_to_civitai(tmp_path, monkeypatch):
    monkeypatch.delenv("CIVITAI_TOKEN", raising=False)
    seen = []
    inst, s = make(tmp_path, seen)
    inst.start("nsfw", civitai_token=" secret ")
    await finish(inst)
    assert ("/api/download/models/1", "Bearer secret", None) in seen
    assert inst.status().ready


def test_h3_vae_manifest():
    manifest = json.loads((Path(__file__).parent.parent / "models.json").read_text(encoding="utf8"))
    vaes = {item["dest"]: item for item in manifest if "/h3/minimax_h3_" in item["dest"]}
    sol = "vae/h3/minimax_h3_sol_vae_int8_convrot.safetensors"
    still = "vae/h3/minimax_h3_video_vae_mt_fp16.safetensors"
    audio = "vae/h3/minimax_h3_audio_vae_mt_fp32.safetensors"
    assert set(vaes) == {sol, still, audio}
    assert vaes[sol]["repo"] == "Comfy-Org/MiniMax-H3"
    assert vaes[sol]["file"] == "vae/minimax_h3_sol_vae_int8_convrot.safetensors"
    assert vaes[audio]["repo"] == "lovartai/H3-VAE-MT"
    assert vaes[still]["repo"] == "lovartai/H3-VAE-MT"
    assert vaes[still]["file"] == "comfy/minimax_h3_video_vae_mt_fp16.safetensors"
    assert all("profile" not in item for item in vaes.values())


def test_model_credit_pages_are_separate_from_download_urls():
    items = {item.dest: item for item in load_items(Path(__file__).parent.parent / "models.json")}
    motion = items["loras/h3/PornMaster_MMH3_Fast_motion_slider_V2_blocks30.safetensors"]
    assert motion.url == "https://civitai.com/api/download/models/3408385"
    assert motion.civitai
    assert motion.credit_url == (
        "https://civitai.red/models/2948513/pornmaster-mmh3-fast-motion-slider?modelVersionId=3408385")
    assert motion.url != motion.credit_url
    assert all(item.credit_url.startswith("https://") for item in items.values())


def test_h3_text_encoder_manifest_uses_int4():
    manifest = json.loads((Path(__file__).parent.parent / "models.json").read_text(encoding="utf8"))
    item = next(row for row in manifest if "qwen3vl_32b_minimax_h3" in row["dest"])
    assert item["repo"] == "Merserk/MiniMax-H3-INT4-ConvRot"
    assert item["file"] == item["dest"].rsplit("/", 1)[-1] == "qwen3vl_32b_minimax_h3_int4_convrot.safetensors"


@pytest.mark.parametrize("profile", ["sfw", "nsfw"])
async def test_motiontie_is_installed_for_both_profiles(tmp_path, monkeypatch, profile):
    monkeypatch.delenv("HF_TOKEN", raising=False)
    manifest = json.loads((Path(__file__).parent.parent / "models.json").read_text(encoding="utf8"))
    filename = "motiontie_v2Sing_hybrid_turbo_int8_minmaxxed.safetensors"
    models = [item for item in manifest if item["dest"].startswith("diffusion_models/") and
              ("h3" in item["dest"].lower() or "tie" in item["dest"].lower())]
    assert len(models) == 1
    item = models[0]
    assert item["repo"] == "sandpies/cleantie-v2Sing-hybrid"
    assert item["file"] == f"diffusion_models/{filename}"
    assert item["dest"] == f"diffusion_models/h3/{filename}"
    assert "profile" not in item
    motion_loras = [item for item in manifest if item["dest"].startswith("loras/")]
    assert len(motion_loras) == 1 and motion_loras[0]["profile"] == "nsfw"
    assert motion_loras[0]["dest"] == "loras/h3/PornMaster_MMH3_Fast_motion_slider_V2_blocks30.safetensors"
    assert motion_loras[0]["url"] == "https://civitai.com/api/download/models/3408385"
    manifest_path = tmp_path / "models.json"
    manifest_path.write_text(json.dumps(models), encoding="utf8")
    settings = Settings(data_dir=tmp_path / "data", models_dir=tmp_path / "models", models_manifest=manifest_path)
    seen = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append((req.url.path, req.headers.get("authorization")))
        return httpx.Response(200, content=b"motiontie")

    inst = Installer(settings, httpx.MockTransport(handler))
    inst.start(profile)
    await finish(inst)
    assert inst.status(profile).ready
    assert (settings.models_dir / item["dest"]).read_bytes() == b"motiontie"
    assert seen == [(f"/{item['repo']}/resolve/main/{item['file']}", None)]
    inst.start(profile)
    await finish(inst)
    assert len(seen) == 1


@pytest.mark.parametrize("profile", ["sfw", "nsfw"])
async def test_bundled_refmods_download_in_both_profiles_without_overwriting(tmp_path, monkeypatch, profile):
    monkeypatch.delenv("HF_TOKEN", raising=False)
    repo = "tomedonaku29/Minimax-H3-RefMods-2929Dance"
    manifest = json.loads((Path(__file__).parent.parent / "models.json").read_text(encoding="utf8"))
    refs = [item for item in manifest if item.get("repo") == repo]
    names = {"mio_refMod.safetensors", "mio_refMod.png", "runa_refMod.safetensors", "runa_refMod.png"}
    assert {item["file"] for item in refs} == names
    assert all(item["dest"] == f"refmods/{item['file']}" and "profile" not in item for item in refs)
    manifest_path = tmp_path / "models.json"
    manifest_path.write_text(json.dumps(refs), encoding="utf8")
    settings = Settings(data_dir=tmp_path / "data", models_dir=tmp_path / "models", models_manifest=manifest_path)
    existing = settings.refmod_dir / "mio_refMod.safetensors"
    existing.parent.mkdir(parents=True)
    existing.write_bytes(b"custom file")
    seen = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append(req.url.path)
        return httpx.Response(200, content=req.url.path.rsplit("/", 1)[-1].encode())

    inst = Installer(settings, httpx.MockTransport(handler))
    assert not inst.status(profile).ready
    inst.start(profile)
    await finish(inst)
    assert inst.status(profile).ready
    assert existing.read_bytes() == b"custom file"
    assert set(seen) == {f"/{repo}/resolve/main/{name}" for name in names if name != existing.name}
    for name in names - {existing.name}:
        assert (settings.refmod_dir / name).read_bytes() == name.encode()
