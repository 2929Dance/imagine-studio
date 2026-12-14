import importlib.util
import json
import sys
from pathlib import Path
from types import ModuleType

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
@pytest.mark.parametrize("include_hint", [False, True])
def test_h3_combinations(ff, refmod, include_hint):
    g = h3(first_frame=ff, refmods=[RefmodRef(name="mio_refMod", strength=0.8)] if refmod else None,
           include_refmod_hint=include_hint)
    w.assert_valid(g)
    assert g[w.H_RES]["inputs"]["multiple"] == 128
    assert ("5640" in g) == bool(ff)
    assert ("first_frame" in g["5645"]["inputs"]) == bool(ff)
    assert ("5646" in g) == refmod
    if refmod:
        stack = {e["mod"]: e for e in json.loads(g["5647"]["inputs"]["stack_data"])}
        assert stack["mio_refMod"]["on"] and stack["mio_refMod"]["str"] == 0.8
        assert not stack["runa_refMod"]["on"]
        assert g["require_refmods"] == {"class_type": "ImagineRequireRefMods", "inputs": {"mods": ["5647", 0]}}
        assert g["5646"]["inputs"]["mods"] == ["require_refmods", 0]
    if refmod and include_hint:
        assert g["5645"]["inputs"]["prompt"] == ["refmod_prompt", 0]
        assert g["refmod_prompt"] == {"class_type": "StringConcatenate", "inputs": {
            "string_a": ["refmod_subject_hint", 0], "string_b": ["5510:523", 0], "delimiter": "\n\n"}}
        assert g["refmod_subject_hint"] == {"class_type": "RegexReplace", "inputs": {
            "string": ["5647", 1], "regex_pattern": r"(^|; )identity: ",
            "replace": r"\1identity: <Subject 1>: ", "case_insensitive": False}}
    else:
        assert g["5645"]["inputs"]["prompt"] == ["5510:523", 0] and "refmod_prompt" not in g
    if not refmod:
        assert g["5612"]["inputs"]["conditioning"] == ["5645", 0]


@pytest.mark.parametrize("ff", [None, "a.png"])
@pytest.mark.parametrize("refmod", [False, True])
@pytest.mark.parametrize("model", ["motiontie", "handtie"])
def test_h3_checkpoint_without_loras(ff, refmod, model):
    g = h3(first_frame=ff, refmods=[RefmodRef(name="mio_refMod")] if refmod else None, model=model)
    w.assert_valid(g)
    assert g["5509"]["inputs"]["unet_name"] == w.H3_MODELS[model]["unet"]
    assert not [n for n in g.values() if n["class_type"] == "LoraLoaderModelOnly"]
    assert g["5525"]["inputs"]["model"] == ["5509", 0]  # the model feeds the rest of the graph directly
    assert (g["5489"]["inputs"]["vae_name"], g["5490"]["inputs"]["vae_name"]) == (
        w.H3_VAES["video"], w.H3_VAES["audio"])
    assert g["5496"]["inputs"]["sampler_name"] == "euler" and g["5501"]["inputs"]["scheduler"] == "simple"  # sampler settings are untouched
    from app import metadata as md

    (air,) = w.h3_resources(model=model)
    assert md.civitai_resources([air])[0]["type"] == "checkpoint"
    assert (H3["5489"]["inputs"]["vae_name"], H3["5490"]["inputs"]["vae_name"]) == (w.H3_VAES["video"], w.H3_VAES["audio"])  # and so does the file


def test_checkpoint_resources():
    from app import metadata as md

    assert w.h3_resources() == w.h3_resources(model="handtie") == ["urn:air:minimaxh3:checkpoint:civitai:3061357@3484189+3405533"]
    resources = w.with_refmod_resources(w.h3_resources(), ["mio_refMod", "runa_refMod", "mio_refMod"])
    assert resources[-2:] == [w.MIO_REFMOD_AIR, w.RUNA_REFMOD_AIR]
    assert resources.count(w.MIO_REFMOD_AIR) == resources.count(w.RUNA_REFMOD_AIR) == 1
    graph = md.compat_graph("mio", seed=1, size=(512, 512), details={}, resources=resources)
    loaders = [node["inputs"]["lora_name"] for node in graph.values() if node["class_type"] == "LoraLoaderModelOnly"]
    assert loaders == [w.MIO_REFMOD_AIR, w.RUNA_REFMOD_AIR]
    assert md.civitai_resources(resources)[-1]["modelVersionId"] == 3501538
    motion = w.with_motion_lora_resources(w.h3_resources(), -0.7)
    assert md.civitai_resources(motion)[-1] == {
        "modelVersionId": 3408385, "type": "lora", "weight": -0.7, "air": w.MOTION_LORA_AIR}
    assert w.MOTION_LORA_AIR in md.parameters_text(
        "p", None, seed=1, size=(512, 512), details={}, resources=motion)


def test_h3_sampler_pairs():
    for key, spec in w.H3_SAMPLERS.items():
        g = h3(sampler=key)
        w.assert_valid(g)
        assert g["5496"]["inputs"]["sampler_name"] == spec["sampler"] and g["5501"]["inputs"]["scheduler"] == spec["scheduler"]


def test_h3_workflow_uses_int4_text_encoder():
    assert H3["5488"]["inputs"]["clip_name"] == w.H3_CLIP


@pytest.mark.parametrize("with_refmod", [False, True])
def test_h3_text_encoder_eviction_is_optional(with_refmod):
    refs = [RefmodRef(name="mio_refMod")] if with_refmod else None
    enabled = h3(refmods=refs)
    disabled = h3(refmods=refs, evict_text_encoder=False)
    assert w.H_EVICT in enabled
    assert w.H_EVICT not in disabled
    source = enabled[w.H_EVICT]["inputs"]["conditioning"]
    assert disabled["5500"]["inputs"]["conditioning"] == source
    w.assert_valid(disabled)


@pytest.mark.parametrize("strength", [-8, -0.3, 1.4, 8])
def test_motion_lora_patch_and_weights(strength):
    g = h3(motion_lora=strength)
    assert g[w.MOTION_LORA] == {
        "class_type": "LoraLoaderModelOnly",
        "inputs": {"model": [w.H_UNET, 0], "lora_name": w.MOTION_LORA_FILE, "strength_model": strength},
    }
    assert g[w.H_PREVIEW]["inputs"]["model"] == [w.MOTION_LORA, 0]
    w.assert_valid(g)
    assert H3["5496"]["inputs"]["sampler_name"] == w.H3_SAMPLERS["default"]["sampler"]  # "default" is what the workflow ships with
    assert H3["5501"]["inputs"]["scheduler"] == w.H3_SAMPLERS["default"]["scheduler"]
    assert h3(sampler="lcm_beta57", model="motiontie", steps=10)["5501"]["inputs"]["steps"] == 10  # independent of model and steps


def test_h3_spark_replaces_native_sparse_attention():
    g = h3(spark="MiniMaxH3SparkAttentionSM120", steps=8)
    w.assert_valid(g)
    assert w.H_SPARSE not in g
    assert g[w.H_ATTN_BACKEND]["inputs"]["model"] == [w.H_PREVIEW, 0]
    assert g[w.H_CHUNK_FF]["class_type"] == "MiniMaxChunkFeedForward"
    assert g[w.H_CHUNK_FF]["inputs"]["model"] == [w.H_LOWVRAM, 0]
    assert g[w.H_SPARK]["class_type"] == "MiniMaxH3SparkAttentionSM120"
    assert g[w.H_SPARK]["inputs"]["model"] == [w.H_CHUNK_FF, 0]
    assert g[w.H_SPARK]["inputs"]["warmup_mode"] == "warmup_steps"
    assert g[w.H_SPARK]["inputs"]["warmup_steps"] == 1
    assert g[w.H_SPARK]["inputs"]["steps"] == 8
    assert g[w.H_SIGMA]["inputs"]["model"] == [w.H_SPARK, 0]
    assert w.H_SPARSE in h3()
    assert h3(spark="MiniMaxH3SparkAttentionSM89", steps=20)[w.H_SPARK]["inputs"]["warmup_steps"] == 3


def test_h3_still_graph():
    g = w.build_h3_still(H3, prompt="p", refmods=[RefmodRef(name="mio_refMod")], include_refmod_hint=True, **COMMON)
    w.assert_valid(g)
    assert g["5504"]["inputs"]["latent_image"] == ["still_latent", 0] and g["still_latent"]["inputs"]["width"] == ["5510:380", 0]
    assert g[w.H_RES]["inputs"]["multiple"] == 32
    assert g["still_decode"]["inputs"] == {"samples": ["5504", 0], "vae": ["5489", 0]}
    assert g["5489"]["inputs"]["vae_name"] == w.H3_STILL_VAES["video"]
    assert g["9"]["inputs"]["images"] == ["still_decode", 0] and g["9"]["inputs"]["filename_prefix"] == "t/x"
    assert g["5645"]["inputs"]["prompt"] == ["refmod_prompt", 0]
    assert not {"5640", "5641", "5643", "5596", "5648", "5649", "5497"} & set(g)  # the video and audio outputs are gone
    assert "5641" in H3 and "still_latent" not in H3  # the original is untouched


@pytest.mark.parametrize("with_refmod", [False, True])
@pytest.mark.parametrize("include_hint", [False, True])
def test_h3_edit_prompt_hint(with_refmod, include_hint):
    refs = [RefmodRef(name="mio_refMod", copies=3)] if with_refmod else None
    g = w.build_h3_edit(H3, instruction="change her hair", seed=1, megapixels=2, source="a.png", prefix="t/x",
                        refmods=refs, include_refmod_hint=include_hint)
    w.assert_valid(g)
    assert g["5510:523"]["inputs"]["value"] == "<Picture 1> and change her hair"
    assert g["5489"]["inputs"]["vae_name"] == w.H3_STILL_VAES["video"]
    assert g["5645"]["inputs"]["prompt"] == (["refmod_prompt", 0] if with_refmod and include_hint else ["5510:523", 0])
    assert ("refmod_prompt" in g) == (with_refmod and include_hint)


@pytest.mark.parametrize("kind", ["video", "still", "edit"])
def test_multiple_refmods_keep_order_settings_and_individual_hints(kind):
    refs = [RefmodRef(name="runa_refMod", strength=0.8, copies=2),
            RefmodRef(name="mio_refMod", strength=0.5, copies=3)]
    hints = {"runa_refMod": "identity: Runa; voice: soft", "mio_refMod": "identity: Mio"}
    kw = dict(refmods=refs, include_refmod_hint=True, refmod_hints=hints)
    if kind == "video":
        g = h3(**kw)
    elif kind == "still":
        g = w.build_h3_still(H3, prompt="p", **COMMON, **kw)
    else:
        g = w.build_h3_edit(H3, instruction="p", seed=1, megapixels=1, source="a.png", prefix="t/x", **kw)
    w.assert_valid(g)
    stack = [e for e in json.loads(g["5647"]["inputs"]["stack_data"]) if e["on"]]
    assert [e["mod"] for e in stack] == ["runa_refMod", "mio_refMod"]
    assert [(e["str"], e["vstr"], e["astr"], e["copies"]) for e in stack] == [(0.8, 1, 1, 2), (0.5, 1, 1, 3)]
    assert g["refmod_prompt"]["inputs"]["string_a"] == (
        "<Subject 1>: identity: Runa; voice: soft\n<Subject 2>: identity: Mio")
    assert g["5646"]["inputs"]["mods"] == ["require_refmods", 0]


def test_multiple_refmods_skip_disabled_hints_and_fall_back_to_loader_hint():
    refs = [RefmodRef(name="runa_refMod", strength=0), RefmodRef(name="mio_refMod")]
    g = h3(refmods=refs, refmod_hints={"mio_refMod": "identity: Mio"})
    assert g["refmod_prompt"]["inputs"]["string_a"] == "<Subject 1>: identity: Mio"
    assert "require_refmods" in g
    assert h3(refmods=refs)["refmod_prompt"]["inputs"]["string_a"] == ["5647", 1]
    assert "refmod_prompt" not in h3(refmods=refs, include_refmod_hint=False)


def test_subject_hints_skip_motion_and_motion_only_skips_hint_block():
    refs = [RefmodRef(name="pussyjob"), RefmodRef(name="mio_refMod")]
    g = h3(refmods=refs, refmod_hints={"mio_refMod": "identity: Mio"})
    assert g["refmod_prompt"]["inputs"]["string_a"] == "<Subject 1>: identity: Mio"
    assert "refmod_prompt" not in h3(refmods=[RefmodRef(name="pussyjob")], include_refmod_hint=False)


def test_zero_strength_refmod_can_be_disabled():
    g = h3(refmods=[RefmodRef(name="mio_refMod", strength=0)])
    w.assert_valid(g)
    assert "require_refmods" not in g
    assert g["5646"]["inputs"]["mods"] == ["5647", 0]


def test_refmod_guard_rejects_empty_bundle(monkeypatch):
    comfy = ModuleType("comfy")
    comfy.model_management = ModuleType("comfy.model_management")
    comfy.samplers = ModuleType("comfy.samplers")
    comfy.samplers.SCHEDULER_HANDLERS = {"beta57": object()}
    for module in (comfy, comfy.model_management, comfy.samplers):
        monkeypatch.setitem(sys.modules, module.__name__, module)
    path = WF.parent.parent / "comfy_nodes" / "imagine_studio" / "__init__.py"
    spec = importlib.util.spec_from_file_location("imagine_studio_test", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    mods = [object()]
    assert module.RequireRefMods().run(mods) == (mods,)
    with pytest.raises(RuntimeError, match="refmod could not be loaded"):
        module.RequireRefMods().run([])


def test_moss_model_fallback(tmp_path):
    d = tmp_path / "diffusion_models"
    assert w.moss_model(tmp_path) is None
    sft = d / w.MOSS_MODELS[1]
    sft.parent.mkdir(parents=True)
    sft.touch()
    assert w.moss_model(tmp_path) == w.MOSS_MODELS[1]
    assert w.moss_model(tmp_path, "nsfw", remote=True) == w.MOSS_MODELS[0]
    assert w.moss_model(tmp_path, "sfw", remote=True) == w.MOSS_MODELS[1]
    (d / w.MOSS_MODELS[0]).touch()
    assert w.moss_model(tmp_path, "sfw") == w.MOSS_MODELS[1]
    assert w.moss_model(tmp_path, "nsfw") == w.MOSS_MODELS[0]
    g = w.build_moss(MOSS, prompt="x", unet=w.MOSS_MODELS[1], **COMMON)
    assert g["18:1"]["inputs"]["unet_name"] == w.MOSS_MODELS[1]
    assert g["18:2"]["inputs"]["clip_name"] == w.MOSS_CLIP
    assert g["18:3"]["inputs"]["vae_name"] == w.MOSS_VAE


def test_video_variants_limit():
    with pytest.raises(ValueError):
        JobCreate(kind="video", prompt="x", variants=2)


def test_localize_graph_paths_uses_render_host_sep():
    g = {
        "a": {"class_type": "VAELoader", "inputs": {"vae_name": "h3/minimax_h3_video_vae_mt_fp16.safetensors"}},
        "b": {"class_type": "UNETLoader", "inputs": {"unet_name": r"moss\drop.safetensors", "weight_dtype": "default"}},
        "c": {"class_type": "Other", "inputs": {"prompt": "h3/keep literal"}},
    }
    out = w.localize_graph_paths(g, "\\")
    assert out["a"]["inputs"]["vae_name"] == r"h3\minimax_h3_video_vae_mt_fp16.safetensors"
    assert out["b"]["inputs"]["unet_name"] == r"moss\drop.safetensors"
    assert out["c"]["inputs"]["prompt"] == "h3/keep literal"
    assert g["a"]["inputs"]["vae_name"] == "h3/minimax_h3_video_vae_mt_fp16.safetensors"
    assert w.localize_graph_paths(g, "/") is g
