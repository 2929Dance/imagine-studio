import json
from pathlib import Path

import pytest

from app import workflows as w
from app.schemas import JobCreate, RefmodRef

WF = Path(__file__).parent.parent / "comfy_workflows"
H3 = w.load(WF / "h3_refmod_api.json")
MOSS = w.load(WF / "moss_image_api.json")
COMMON = dict(seed=1, aspect_ratio="1:1", megapixels=0.32, prefix="t/x")


def h3(**kw):
    return w.build_h3(H3, prompt="p", duration=6, **{**COMMON, **kw})


def test_moss():
    g = w.build_moss(MOSS, prompt="hello", **COMMON)
    w.assert_valid(g)
    assert g["18:17"]["inputs"]["value"] == "hello"
    assert g["18:6"]["inputs"]["batch_size"] == 1
    assert g["18:16"]["inputs"]["switch"] is False
    assert MOSS["18:6"]["inputs"]["batch_size"] == 2  # original untouched


@pytest.mark.parametrize("ff", [None, "a.png"])
@pytest.mark.parametrize("refmod", [False, True])
def test_h3_combinations(ff, refmod):
    g = h3(first_frame=ff, refmods=[RefmodRef(name="mio_refMod", strength=0.8)] if refmod else None)
    w.assert_valid(g)
    assert ("5640" in g) == bool(ff)
    assert ("first_frame" in g["5645"]["inputs"]) == bool(ff)
    assert ("5646" in g) == refmod
    if refmod:
        stack = {e["mod"]: e for e in json.loads(g["5647"]["inputs"]["stack_data"])}
        assert stack["mio_refMod"]["on"] and stack["mio_refMod"]["str"] == 0.8
        assert not stack["runa_refMod"]["on"]
    else:
        assert g["5612"]["inputs"]["conditioning"] == ["5645", 0]


def test_h3_skips_missing_optional_loras(tmp_path):
    (tmp_path / "minimax_h3_fl2v_turbo_4step_v1.3_768p_comfyui_bf16.safetensors").touch()
    loras = w.available_loras(tmp_path)
    assert not {n for n, *_ in loras} & w.OPTIONAL_LORAS
    g = h3(loras=loras)
    w.assert_valid(g)
    assert len([n for n in g.values() if n["class_type"] == "LoraLoaderModelOnly"]) == len(loras)
    assert len(w.h3_resources(loras)) < len(w.h3_resources())


@pytest.mark.parametrize("model", ["motiontie", "silktie"])
@pytest.mark.parametrize("ff", [None, "a.png"])
@pytest.mark.parametrize("refmod", [False, True])
def test_h3_checkpoints_without_loras(model, ff, refmod):
    g = h3(first_frame=ff, refmods=[RefmodRef(name="mio_refMod")] if refmod else None, model=model)
    w.assert_valid(g)
    assert g["5509"]["inputs"]["unet_name"] == w.H3_MODELS[model]["unet"]
    assert not [n for n in g.values() if n["class_type"] == "LoraLoaderModelOnly"]
    assert g["5525"]["inputs"]["model"] == ["5509", 0]  # the model feeds the rest of the graph directly
    assert (g["5489"]["inputs"]["vae_name"], g["5490"]["inputs"]["vae_name"]) == (w.H3_VAES["video"], w.H3_VAES["audio"])  # the mt VAEs
    assert g["5496"]["inputs"]["sampler_name"] == "euler" and g["5501"]["inputs"]["scheduler"] == "simple"  # sampler settings are untouched
    from app import metadata as md

    (air,) = w.h3_resources(model=model)  # credits only itself, no LoRAs
    assert md.civitai_resources([air])[0]["type"] == "checkpoint"
    d = h3()  # the default keeps its checkpoint and the whole stack
    assert d["5509"]["inputs"]["unet_name"] == H3["5509"]["inputs"]["unet_name"]
    assert len([n for n in d.values() if n["class_type"] == "LoraLoaderModelOnly"]) == len(w.H_LORAS)
    assert d["5489"]["inputs"]["vae_name"] == w.H3_VAES["video"]  # the default model uses the same mt VAEs
    assert d["5490"]["inputs"]["vae_name"] == w.H3_VAES["audio"]
    assert (H3["5489"]["inputs"]["vae_name"], H3["5490"]["inputs"]["vae_name"]) == (w.H3_VAES["video"], w.H3_VAES["audio"])  # and so does the file


def test_checkpoint_resources():
    from app import metadata as md

    got = {m: md.civitai_resources(w.h3_resources(model=m))[0]["modelVersionId"] for m in ("motiontie", "silktie")}
    assert got == {"motiontie": 3484189, "silktie": 3493040}


def test_h3_sampler_pairs():
    for key, spec in w.H3_SAMPLERS.items():
        g = h3(sampler=key)
        w.assert_valid(g)
        assert g["5496"]["inputs"]["sampler_name"] == spec["sampler"] and g["5501"]["inputs"]["scheduler"] == spec["scheduler"]
    assert H3["5496"]["inputs"]["sampler_name"] == w.H3_SAMPLERS["default"]["sampler"]  # "default" is what the workflow ships with
    assert H3["5501"]["inputs"]["scheduler"] == w.H3_SAMPLERS["default"]["scheduler"]
    assert h3(sampler="lcm_beta57", model="motiontie", steps=10)["5501"]["inputs"]["steps"] == 10  # independent of model and steps


def test_h3_still_graph():
    g = w.build_h3_still(H3, prompt="p", refmods=[RefmodRef(name="mio_refMod")], **COMMON)
    w.assert_valid(g)
    assert g["5504"]["inputs"]["latent_image"] == ["still_latent", 0] and g["still_latent"]["inputs"]["width"] == ["5510:380", 0]
    assert g["still_decode"]["inputs"] == {"samples": ["5504", 0], "vae": ["5489", 0]}
    assert g["9"]["inputs"]["images"] == ["still_decode", 0] and g["9"]["inputs"]["filename_prefix"] == "t/x"
    assert not {"5640", "5641", "5643", "5596", "5648", "5649", "5497"} & set(g)  # the video and audio outputs are gone
    assert "5641" in H3 and "still_latent" not in H3  # the original is untouched


def test_snapref_graph():
    g = w.build_snapref(MOSS, prompt="in a cafe", reference="icon.png", **COMMON)
    w.assert_valid(g)
    node = g["snapref"]
    assert node["class_type"] == "SnapRefMoss" and node["inputs"]["reference_1"] == "icon.png"
    assert node["inputs"]["model"] == ["18:1", 0] and node["inputs"]["vae"] == ["18:3", 0]  # straight after the loader, the Moss VAE
    assert g["18:27"]["inputs"]["model"] == ["snapref", 0]  # and the rest of the model chain takes its output
    consumers = [k for k, n in g.items() for v in n["inputs"].values() if v == ["18:1", 0]]
    assert consumers == ["snapref"]  # nothing bypasses the adapter
    assert g["18:17"]["inputs"]["value"] == "in a cafe" and g["18:6"]["inputs"]["batch_size"] == 1  # still the Moss graph
    assert "snapref" not in MOSS and MOSS["18:27"]["inputs"]["model"] == ["18:1", 0]  # the original is untouched


def test_moss_model_fallback(tmp_path):
    d = tmp_path / "diffusion_models"
    d.mkdir()
    assert w.moss_model(tmp_path) is None
    (d / w.MOSS_MODELS[1]).touch()
    assert w.moss_model(tmp_path) == w.MOSS_MODELS[1]
    g = w.build_moss(MOSS, prompt="x", unet=w.MOSS_MODELS[1], **COMMON)
    assert g["18:1"]["inputs"]["unet_name"] == w.MOSS_MODELS[1]


def test_video_variants_limit():
    with pytest.raises(ValueError):
        JobCreate(kind="video", prompt="x", variants=2)
