from fastapi.testclient import TestClient

from app import choices
from app import workflows as w
from app.config import Settings
from app.main import create_app
from app.render_info import RenderInfo, build_render_info

from test_api import FakeComfy, FakeLlm, install_vaes, wait


def test_list_family_unets_includes_nested_dropins(tmp_path):
    root = tmp_path / "diffusion_models" / "h3"
    (root / "custom.safetensors").parent.mkdir(parents=True)
    (root / "custom.safetensors").touch()
    (root / "pack" / "extra.safetensors").parent.mkdir(parents=True)
    (root / "pack" / "extra.safetensors").touch()
    assert w.list_family_unets(tmp_path, "h3") == [
        "h3/custom.safetensors",
        "h3/pack/extra.safetensors",
    ]


def test_render_info_lists_dropin_unets(tmp_path):
    models = tmp_path / "models"
    for relative in (
        "diffusion_models/h3/handtie_v2Sing_hybrid_anatomy_turbo_int8_minmaxxed.safetensors",
        "diffusion_models/h3/my_merge.safetensors",
        "diffusion_models/moss/moss_image_sft_int8_convrot.safetensors",
        "diffusion_models/moss/community_mix.safetensors",
    ):
        path = models / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch()
    info = build_render_info(Settings(models_dir=models))
    assert "h3/my_merge.safetensors" in info.h3_unets
    assert "moss/community_mix.safetensors" in info.moss_unets


def test_h3_and_moss_catalogs_expose_dropins(tmp_path):
    models = tmp_path / "models"
    drop_h3 = models / "diffusion_models/h3/custom_h3.safetensors"
    drop_moss = models / "diffusion_models/moss/custom_moss.safetensors"
    drop_h3.parent.mkdir(parents=True)
    drop_moss.parent.mkdir(parents=True)
    drop_h3.touch()
    drop_moss.touch()
    settings = Settings(models_dir=models)
    h3 = choices.h3_model_catalog(settings)
    moss = choices.moss_model_catalog(settings)
    assert "motiontie" in h3 and "handtie" in h3
    assert h3["h3/custom_h3.safetensors"]["label"] == "custom_h3"
    assert moss["moss/custom_moss.safetensors"]["label"] == "custom_moss"


def test_capabilities_and_jobs_accept_dropins(tmp_path, monkeypatch):
    monkeypatch.setattr("app.worker._video_size", lambda data: (480, 704))
    models = tmp_path / "models"
    (models / "refmods").mkdir(parents=True)
    install_vaes(models)
    h3_drop = models / "diffusion_models/h3/drop_h3.safetensors"
    moss_drop = models / "diffusion_models/moss/drop_moss.safetensors"
    h3_drop.parent.mkdir(parents=True)
    moss_drop.parent.mkdir(parents=True)
    h3_drop.touch()
    moss_drop.touch()
    # also install a catalog H3 so defaults still work elsewhere
    catalog = models / "diffusion_models" / w.H3_MODELS["motiontie"]["unet"]
    catalog.parent.mkdir(parents=True, exist_ok=True)
    catalog.touch()

    comfy = FakeComfy()
    with TestClient(create_app(Settings(data_dir=tmp_path / "data", models_dir=models), comfy, FakeLlm())) as c:
        caps = c.get("/api/capabilities").json()
        assert any(o["id"] == "h3/drop_h3.safetensors" and o["available"] for o in caps["h3_models"])
        assert any(o["id"] == "moss/drop_moss.safetensors" and o["available"] for o in caps["moss_models"])

        video = c.post("/api/jobs", json={
            "kind": "video", "prompt": "x", "h3": {"model": "h3/drop_h3.safetensors"},
        })
        assert video.status_code == 202, video.text
        assert wait(c, video.json()["id"])["status"] == "done"
        assert comfy.graphs[-1]["5509"]["inputs"]["unet_name"] == "h3/drop_h3.safetensors"

        image = c.post("/api/jobs", json={
            "kind": "image", "prompt": "a cat",
            "image": {"model": "moss", "moss_model": "moss/drop_moss.safetensors"},
        })
        assert image.status_code == 202, image.text
        assert wait(c, image.json()["id"])["status"] == "done"
        assert comfy.graphs[-1][w.M_UNET]["inputs"]["unet_name"] == "moss/drop_moss.safetensors"
        asset = c.get("/api/assets").json()[0]
        assert asset["params"]["moss_model"] == "moss/drop_moss.safetensors"


def test_render_inventory_dropin_wins_over_local(tmp_path):
    settings = Settings(models_dir=tmp_path / "models")
    inventory = RenderInfo(
        h3_unets=["h3/remote_only.safetensors"],
        moss_unets=["moss/remote_moss.safetensors"],
        vaes=list(w.H3_VAES.values()),
    )
    h3 = choices.h3_model_catalog(settings, inventory)
    moss = choices.moss_model_catalog(settings, inventory)
    assert "h3/remote_only.safetensors" in h3
    assert "moss/remote_moss.safetensors" in moss
