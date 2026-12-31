"""Patch ComfyUI API-format workflows. Node IDs are tied to the exported files."""

from __future__ import annotations

import copy
import json
import math
import re
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .schemas import RefmodRef

# ComfyUI folder_paths uses the *render host* os.sep in nested combo values (Windows: h3\foo.safetensors).
_MODEL_PATH_KEYS = frozenset({
    "unet_name", "clip_name", "vae_name", "tiny_vae", "lora_name", "ckpt_name", "model_name",
})


def posix_comfy_path(name: str) -> str:
    """Canonical nested Comfy relative path (forward slashes)."""
    return name.replace("\\", "/")


def native_comfy_path(name: str, sep: str = "/") -> str:
    """Path form the target ComfyUI expects in combo widgets."""
    return posix_comfy_path(name).replace("/", sep)


def localize_graph_paths(graph: dict, sep: str = "/") -> dict:
    """Rewrite nested model names to the render host's path separator for ComfyUI validation."""
    if sep == "/":
        return graph
    out = copy.deepcopy(graph)
    for node in out.values():
        inputs = node.get("inputs") or {}
        for key, value in list(inputs.items()):
            if key in _MODEL_PATH_KEYS and isinstance(value, str) and ("/" in value or "\\" in value):
                inputs[key] = native_comfy_path(value, sep)
    return out

# Moss image
M_SAVE, M_RES, M_PROMPT, M_LATENT, M_SAMPLER, M_ENHANCE_SWITCH = "9", "19", "18:17", "18:6", "18:7", "18:16"
# H3
H_SAVE_VIDEO, H_SAVE_POSTER = "5641", "5649"
H_NOISE, H_PROMPT, H_DURATION, H_RES = "5494", "5510:523", "5510:568", "5510:380"
H_LOAD_IMAGE, H_COND, H_REFMOD_APPLY, H_REFMOD_LOADER, H_EVICT = "5640", "5645", "5646", "5647", "5612"
H_PROMPT_WITH_HINT, H_SUBJECT_HINT = "refmod_prompt", "refmod_subject_hint"
H_REQUIRE_REFMODS = "require_refmods"
H_LENGTH_NODE = "5508"  # output 1 = frame count
H_SCHEDULER = "5501"
H_LORA, H_PREVIEW = "5651", "5525"  # the first LoRA loader (the rest chain after it) and the node that takes the final model for previews
MOTION_LORA = "motion_lora"
MOTION_LORA_FILE = "h3/PornMaster_MMH3_Fast_motion_slider_V2_blocks30.safetensors"
MOTION_LORA_AIR = "urn:air:minimaxh3:lora:civitai:2948513@3408385+3300137"
H_UNET = "5509"
H_CLIP = "5488"
H_VAE_VIDEO, H_VAE_AUDIO = "5489", "5490"
H_SAMPLER = "5496"  # KSamplerSelect; the scheduler is H_SCHEDULER
H_SAMPLER_ADVANCED = "5504"  # SamplerCustomAdvanced
# Model chain after the preview override: Sparse -> AttentionBackend -> LowVRAM -> (optional ChunkFF + Spark) -> SigmaShift
H_SPARSE, H_ATTN_BACKEND, H_LOWVRAM, H_SIGMA = "5597", "5605", "5601", "5495"
H_CHUNK_FF, H_SPARK = "chunk_ff", "spark_attn"
# Only the matching SM package is installed; probe ComfyUI for whichever class is present.
SPARK_CLASSES = (
    "MiniMaxH3SparkAttentionSM120",
    "MiniMaxH3SparkAttentionSM89",
    "MiniMaxH3SparkAttentionSM86",
)
# H3 sampler/scheduler pairs selectable with Settings.h3_sampler. beta57 is added to ComfyUI by comfy_nodes/imagine_studio.
H3_SAMPLERS = {
    "default": dict(sampler="euler", scheduler="simple", label="Euler / simple", note="The workflow's own settings."),
    "lcm_beta57": dict(sampler="lcm", scheduler="beta57", label="LCM / beta57",
                       note="The pair MotionTie recommends: bigger early steps, finer ones near the end."),
}
# Paths are relative to each ComfyUI type root (models/vae/h3/… → vae_name "h3/…").
H3_CLIP = "h3/qwen3vl_32b_minimax_h3_int4_convrot.safetensors"
H3_TINY_VAE = "h3/taeh3.safetensors"
# H3 videos use the Sol video VAE and the MT audio VAE.
H3_VAES = dict(video="h3/minimax_h3_sol_vae_int8_convrot.safetensors", audio="h3/minimax_h3_audio_vae_mt_fp32.safetensors")
# Fizgig's single-frame decoder needs the MT video VAE, not Sol's decoder interface.
H3_STILL_VAES = {**H3_VAES, "video": "h3/minimax_h3_video_vae_mt_fp16.safetensors"}
MIO_REFMOD_AIR = "urn:air:minimaxh3:unknown:civitai:3020701@3429772+3414213"
RUNA_REFMOD_AIR = "urn:air:minimaxh3:lora:civitai:3073354@3501538+3414211"
REFMOD_RESOURCES = {"mio": MIO_REFMOD_AIR, "runa": RUNA_REFMOD_AIR}
# CleanTie-family turbo INT8 merges: already baked, so do not stack turbo/anatomy LoRAs.
H3_MODELS = {
    "motiontie": dict(unet="h3/motiontie_v2Sing_hybrid_turbo_int8_minmaxxed.safetensors", label="MotionTie",
                      note="Sharper motion & close-ups on the HandTie anatomy spine. Recommended sampler: lcm / beta57.",
                      resources=["urn:air:minimaxh3:checkpoint:civitai:3061357@3484189+3405533"]),
    "handtie": dict(unet="h3/handtie_v2Sing_hybrid_anatomy_turbo_int8_minmaxxed.safetensors", label="HandTie",
                    note="Classic anatomy spine with LoRA headroom (0.2–0.6). Same 8-step turbo bake as MotionTie.",
                    resources=["urn:air:minimaxh3:checkpoint:civitai:3061357@3484189+3405533"]),
}
# Resources for assets made with the retired H3 + LoRA stack.
H_LORAS = [
    # The Civitai files are converted differently from the local ones, so these AIRs are for linking only
    ("minimax_h3_fl2v_turbo_4step_v1.3_768p_comfyui_bf16.safetensors", 1.1, "urn:air:minimaxh3:lora:civitai:2837571@3297123+3181960"),
    ("minimax_h3_fl2v_turbo_4step_v0.1_comfyui_alpha8-T8-convert.safetensors", 0.7, "urn:air:minimaxh3:lora:civitai:2837571@3206543+3088145"),
    ("M3_Unlocked_V3.1_B.safetensors", 0.65, "urn:air:minimaxh3:lora:civitai:2925727@3478361+3384137"),  # MiniMax H3 NSFW Unlocked, V3.1 B
    ("BoobSlider_V2.safetensors", -1.0, "urn:air:minimaxh3:lora:civitai:2920106@3309568+3194784"),  # BoobSlider, v2.0
]
OPTIONAL_LORAS = {"M3_Unlocked_V3.1_B.safetensors", "BoobSlider_V2.safetensors"}
# The fused ref-delta model is built from both published pruned files (fl2va, ref2va), so both are credited.
H_MODELS = [
    "urn:air:minimaxh3:diffusionmodel:civitai:2821932@3216500+3085953",  # fl2va pruned int8
    "urn:air:minimaxh3:diffusionmodel:civitai:2821932@3216500+3086408",  # ref2va pruned int8
]
# Moss base models, best first. The SFT checkpoint is the stock one the setup script downloads for the SFW profile.
MOSS_MODELS = ["moss/Moody-Moss-Mix-V6_00001__clean-fp8.safetensors", "moss/moss_image_sft_int8_convrot.safetensors"]
MOSS_MODEL_INFO = {
    MOSS_MODELS[0]: dict(label="Moody Moss Mix", note="NSFW Moss Image base checkpoint (Moody Moss Mix V6.0)."),
    MOSS_MODELS[1]: dict(label="Moss SFT", note="Stock Moss Image SFT checkpoint."),
}
MOSS_CLIP = "moss/qwen3.5_9b_w4a8_gptq.safetensors"
MOSS_VAE = "moss/flux2-vae_small.safetensors"
M_UNET, M_CLIP, M_VAE = "18:1", "18:2", "18:3"
IMAGE_MODELS = {
    "moss": dict(label="MOSS Image · Quality", note="MOSS Image text-to-image generation."),
    "h3still": dict(label="H3 Still · Fast", note="MiniMax H3 renders a single frame.", node="FizgigH3StillLatent"),
}


def list_family_unets(models_dir: Path, family: str) -> list[str]:
    """Comfy-relative paths under diffusion_models/<family>/ (e.g. h3/foo.safetensors)."""
    root = models_dir / "diffusion_models" / family
    if not root.is_dir():
        return []
    out = []
    for path in sorted(root.rglob("*.safetensors")):
        if path.is_file():
            out.append((Path(family) / path.relative_to(root)).as_posix())
    return out


def is_family_unet(name: str, family: str) -> bool:
    """True for a safe Comfy-relative unet path in the family folder."""
    if ".." in name or not name.startswith(f"{family}/") or not name.endswith(".safetensors"):
        return False
    return Path(name).as_posix() == name


def diffusion_unet_path(models_dir: Path, comfy_rel: str) -> Path:
    return models_dir / "diffusion_models" / comfy_rel


def disk_rel(type_root: str, comfy_rel: str) -> str:
    """Path under IMAGINE_MODELS_DIR for a Comfy-relative name in a type folder."""
    return f"{type_root}/{comfy_rel}"


def pod_bundle_paths(profile: str) -> list[str]:
    """Default relative paths Runpod stages onto the Pod-disk ComfyUI models tree."""
    moss = MOSS_MODELS[0] if profile == "nsfw" else MOSS_MODELS[1]
    return [
        disk_rel("text_encoders", H3_CLIP),
        disk_rel("text_encoders", MOSS_CLIP),
        disk_rel("diffusion_models", H3_MODELS["motiontie"]["unet"]),
        disk_rel("vae", H3_VAES["video"]),
        disk_rel("vae", H3_STILL_VAES["video"]),
        disk_rel("vae", H3_VAES["audio"]),
        disk_rel("vae_approx", H3_TINY_VAE),
        disk_rel("vae", MOSS_VAE),
        disk_rel("diffusion_models", moss),
    ]


def available_loras(loras_dir: Path) -> list[tuple[str, float, str]]:
    """Estimate the old LoRA stack for metadata on historical assets."""
    return [x for x in H_LORAS if (loras_dir / x[0]).exists() or x[0] not in OPTIONAL_LORAS]


def _dropin_spec(unet: str, family: str, note: str) -> dict:
    return dict(unet=unet, label=Path(unet).stem, note=note, resources=[])


def h3_spec(model: str) -> dict:
    """Catalog entry or drop-in under diffusion_models/h3/."""
    if model in H3_MODELS:
        return H3_MODELS[model]
    if is_family_unet(model, "h3"):
        return _dropin_spec(model, "h3", "Drop-in H3 checkpoint.")
    raise ValueError(f"unsupported H3 model: {model}")


def h3_resources(model: str = "motiontie") -> list:
    """Credit the active H3 checkpoint."""
    return list(h3_spec(model).get("resources") or [])


def moss_spec(unet: str) -> dict:
    """Known Moss checkpoint metadata or a drop-in under diffusion_models/moss/."""
    if unet in MOSS_MODEL_INFO:
        return {"unet": unet, **MOSS_MODEL_INFO[unet]}
    if is_family_unet(unet, "moss"):
        return _dropin_spec(unet, "moss", "Drop-in Moss checkpoint.")
    raise ValueError(f"unsupported Moss model: {unet}")


def with_refmod_resources(resources: list, names: list[str]) -> list:
    """Append Civitai resources for known RefMods while preserving order and uniqueness."""
    additions = []
    for name in names:
        key = re.sub(r"_?refmod$", "", Path(name).stem, flags=re.IGNORECASE).lower()
        air = REFMOD_RESOURCES.get(key)
        if air:
            additions.append(air)
    return list(dict.fromkeys([*resources, *additions]))


def with_motion_lora_resources(resources: list, strength: float) -> list:
    return [*resources, (MOTION_LORA_AIR, strength)] if strength else list(resources)


def moss_model(models_dir: Path, profile: str | None = None, remote: bool = False,
               present: list[str] | None = None, preferred: str | None = None) -> str | None:
    if preferred is not None:
        if not is_family_unet(preferred, "moss"):
            return None
        if present is not None:
            return preferred if preferred in present else None
        return preferred if diffusion_unet_path(models_dir, preferred).is_file() else None
    names = [MOSS_MODELS[0] if profile == "nsfw" else MOSS_MODELS[1]] if profile else list(MOSS_MODELS)
    if present is not None:
        for name in names:
            if name in present:
                return name
        return next((name for name in present if is_family_unet(name, "moss")), None)
    if remote and profile:
        return names[0]
    for name in names:
        if diffusion_unet_path(models_dir, name).is_file():
            return name
    found = list_family_unets(models_dir, "moss")
    return found[0] if found else None


def load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf8"))


def build_moss(wf: dict, *, prompt: str, seed: int, aspect_ratio: str, megapixels: float, prefix: str, unet: str | None = None) -> dict:
    g = copy.deepcopy(wf)
    g[M_UNET]["inputs"]["unet_name"] = unet or MOSS_MODELS[0]
    g[M_CLIP]["inputs"]["clip_name"] = MOSS_CLIP
    g[M_VAE]["inputs"]["vae_name"] = MOSS_VAE
    g[M_PROMPT]["inputs"]["value"] = prompt
    g[M_ENHANCE_SWITCH]["inputs"]["switch"] = False  # enhancement is done by llama.cpp
    g[M_LATENT]["inputs"]["batch_size"] = 1
    g[M_SAMPLER]["inputs"]["seed"] = seed
    g[M_RES]["inputs"].update(aspect_ratio=aspect_ratio, megapixels=megapixels)
    g[M_SAVE]["inputs"]["filename_prefix"] = prefix
    return g


H_EDIT_LOAD, H_EDIT_SCALE, H_EDIT_SIZE = "edit_load", "edit_scale", "edit_size"


def build_h3_edit(wf: dict, *, instruction: str, seed: int, megapixels: float, source: str, prefix: str,
                  refmods: list[RefmodRef] | None = None, **kw) -> dict:
    """The H3 Still graph with the source image as <Picture 1> of MiniMaxH3ReferenceToVideo (and the refmods, if any applied
    to its conditioning); the output has the source's aspect ratio at `megapixels`."""
    g = build_h3_still(wf, prompt=f"<Picture 1> and {instruction}", seed=seed, aspect_ratio="1:1", megapixels=megapixels,
                       prefix=prefix, refmods=refmods, **kw)
    g[H_EDIT_LOAD] = {"class_type": "LoadImage", "inputs": {"image": source}}
    g[H_EDIT_SCALE] = {"class_type": "ImageScaleToTotalPixels", "inputs": {
        "image": [H_EDIT_LOAD, 0], "upscale_method": "lanczos", "megapixels": megapixels, "resolution_steps": 32}}
    g[H_EDIT_SIZE] = {"class_type": "GetImageSize", "inputs": {"image": [H_EDIT_SCALE, 0]}}
    prompt_input = g[H_COND]["inputs"]["prompt"]
    g[H_COND] = {"class_type": "MiniMaxH3ReferenceToVideo", "inputs": {
        "clip": ["5488", 0], "vae": [H_VAE_VIDEO, 0], "audio_vae": [H_VAE_AUDIO, 0], "prompt": prompt_input,
        "width": [H_EDIT_SIZE, 0], "height": [H_EDIT_SIZE, 1], "length": [H_LENGTH_NODE, 1], "ref_image_size": "match",
        "ref_images.ref_image_0": [H_EDIT_SCALE, 0]}}
    g[STILL_LATENT]["inputs"].update(width=[H_EDIT_SIZE, 0], height=[H_EDIT_SIZE, 1])
    return g


def _link_src(value) -> str | None:
    return value[0] if isinstance(value, list) and len(value) == 2 else None


def apply_spark(g: dict, spark_class: str, steps: int) -> None:
    """Replace native BlockSparseAttention with Spark-H3 + KJNodes Chunk FeedForward.

    Required MODEL order: Low VRAM Attention -> Chunk FeedForward -> Spark Attention -> SigmaShift.
    Only one attention patch may be active, so the stock sparse node is removed.
    """
    if spark_class not in SPARK_CLASSES:
        raise ValueError(f"unsupported Spark class: {spark_class}")
    if H_SPARSE in g and H_ATTN_BACKEND in g and _link_src(g[H_ATTN_BACKEND]["inputs"].get("model")) == H_SPARSE:
        g[H_ATTN_BACKEND]["inputs"]["model"] = g[H_SPARSE]["inputs"]["model"]
        del g[H_SPARSE]
    if H_LOWVRAM not in g or H_SIGMA not in g:
        return
    if _link_src(g[H_SIGMA]["inputs"].get("model")) != H_LOWVRAM:
        return
    warmup = max(1, math.ceil(steps * 0.125))

    g[H_CHUNK_FF] = {"class_type": "MiniMaxChunkFeedForward", "inputs": {
        "model": [H_LOWVRAM, 0], "chunks": 4, "seq_threshold": 4096,
    }}
    g[H_SPARK] = {"class_type": spark_class, "inputs": {
        "model": [H_CHUNK_FF, 0],
        "mode": "custom",
        "steps": steps,
        "warmup_mode": "warmup_steps",
        "warmup_ratio": 0.2,
        "warmup_steps": warmup,
        "topk_mode": "topk_ratio",
        "topk_ratio": 0.2,
        "topk_blocks": 228,
        "dense_layers": 0,
        "min_tokens": 12288,
        "strict": True,
        "dense_backend": "inherit",
        "tail_granularity": "query",
        "reblock_layout": "q_reuse_k",
        "sparse_scope": "joint-video",
        "producer_chunk": 16384,
        "chunk_path": "none",
    }}
    g[H_SIGMA]["inputs"]["model"] = [H_SPARK, 0]


def build_h3(
    wf: dict,
    *,
    prompt: str,
    seed: int,
    aspect_ratio: str,
    megapixels: float,
    duration: float,
    prefix: str,
    first_frame: str | None = None,  # filename already uploaded to Comfy
    refmods: list[RefmodRef] | None = None,
    include_refmod_hint: bool = True,
    refmod_hints: dict[str, str] | None = None,
    steps: int = 8,
    model: str = "motiontie",  # a key of H3_MODELS
    sampler: str = "default",  # a key of H3_SAMPLERS
    motion_lora: float = 0.0,
    resolution_multiple: int = 128,
    evict_text_encoder: bool = True,
    spark: str | None = None,  # a SPARK_CLASSES entry when ComfyUI has Spark-H3 installed
) -> dict:
    g = copy.deepcopy(wf)
    spec = h3_spec(model)
    g[H_SAMPLER]["inputs"]["sampler_name"] = H3_SAMPLERS[sampler]["sampler"]
    g[H_SCHEDULER]["inputs"]["scheduler"] = H3_SAMPLERS[sampler]["scheduler"]
    g[H_CLIP]["inputs"]["clip_name"] = H3_CLIP
    g[H_VAE_VIDEO]["inputs"]["vae_name"] = H3_VAES["video"]
    g[H_VAE_AUDIO]["inputs"]["vae_name"] = H3_VAES["audio"]
    g[H_UNET]["inputs"]["unet_name"] = spec["unet"]
    g[H_PREVIEW]["inputs"]["tiny_vae"] = H3_TINY_VAE
    del g[H_LORA]
    g[H_PREVIEW]["inputs"]["model"] = [H_UNET, 0]
    if motion_lora:
        g[MOTION_LORA] = {"class_type": "LoraLoaderModelOnly", "inputs": {
            "model": [H_UNET, 0], "lora_name": MOTION_LORA_FILE, "strength_model": motion_lora,
        }}
        g[H_PREVIEW]["inputs"]["model"] = [MOTION_LORA, 0]
    g[H_SCHEDULER]["inputs"]["steps"] = steps
    g[H_PROMPT]["inputs"]["value"] = prompt
    g[H_DURATION]["inputs"]["value"] = duration
    g[H_RES]["inputs"].update(aspect_ratio=aspect_ratio, megapixels=megapixels, multiple=resolution_multiple)
    g[H_NOISE]["inputs"]["noise_seed"] = seed
    g[H_SAVE_VIDEO]["inputs"]["filename_prefix"] = prefix
    g[H_SAVE_POSTER]["inputs"]["filename_prefix"] = prefix

    if first_frame:
        g[H_LOAD_IMAGE]["inputs"]["image"] = first_frame
    else:  # T2VA: emulate the bypassed Load Image node
        del g[H_LOAD_IMAGE]
        del g[H_COND]["inputs"]["first_frame"]

    if refmods:
        stack = json.loads(g[H_REFMOD_LOADER]["inputs"]["stack_data"])
        by_name = {e["mod"]: e for e in stack}
        selected = []
        for r in refmods:
            entry = by_name.get(r.name)
            if entry is None:
                entry = {"mod": r.name, "copies": 1, "components": "All"}
            entry.update(on=True, str=r.strength, vstr=1, astr=1, copies=r.copies)
            selected.append(entry)
        names = {r.name for r in refmods}
        stack = selected + [{**e, "on": False} for e in stack if e.get("mod") not in names]
        g[H_REFMOD_LOADER]["inputs"]["stack_data"] = json.dumps(stack)
        if any(r.strength > 0 for r in refmods):
            g[H_REQUIRE_REFMODS] = {"class_type": "ImagineRequireRefMods", "inputs": {"mods": [H_REFMOD_LOADER, 0]}}
            g[H_REFMOD_APPLY]["inputs"]["mods"] = [H_REQUIRE_REFMODS, 0]
        if include_refmod_hint:
            # Subject-style block for identity/voice. pose_motion is folded into the prompt text instead.
            if refmod_hints is not None:
                lines, index = [], 0
                for r in refmods:
                    if r.name not in refmod_hints:
                        continue
                    index += 1
                    lines.append(f"<Subject {index}>: {refmod_hints[r.name]}")
                hint = "\n".join(lines) if lines else [H_REFMOD_LOADER, 1]
            elif len(refmods) == 1:
                hint = [H_REFMOD_LOADER, 1]
                g[H_SUBJECT_HINT] = {"class_type": "RegexReplace", "inputs": {
                    "string": hint, "regex_pattern": r"(^|; )identity: ", "replace": r"\1identity: <Subject 1>: ",
                    "case_insensitive": False}}
                hint = [H_SUBJECT_HINT, 0]
            else:
                hint = [H_REFMOD_LOADER, 1]
            g[H_PROMPT_WITH_HINT] = {"class_type": "StringConcatenate", "inputs": {
                "string_a": hint, "string_b": [H_PROMPT, 0], "delimiter": "\n\n"}}
            g[H_COND]["inputs"]["prompt"] = [H_PROMPT_WITH_HINT, 0]
    else:  # no refmod: rewire around the apply node and drop it
        g[H_EVICT]["inputs"]["conditioning"] = [H_COND, 0]
        del g[H_REFMOD_APPLY]
        del g[H_REFMOD_LOADER]
    if not evict_text_encoder:
        source = g[H_EVICT]["inputs"]["conditioning"]
        for node in g.values():
            for key, value in node.get("inputs", {}).items():
                if value == [H_EVICT, 0]:
                    node["inputs"][key] = source
        del g[H_EVICT]
    if spark:
        apply_spark(g, spark, steps)
    return g


STILL_LATENT, STILL_DECODE = "still_latent", "still_decode"


def build_h3_still(wf: dict, *, prompt: str, seed: int, aspect_ratio: str, megapixels: float, prefix: str,
                   refmods: list[RefmodRef] | None = None, **kw) -> dict:
    """The H3 graph rendering one frame (Fizgig H3 Still nodes) saved as an image by the node Moss images use (M_SAVE).
    Its conditioning node still makes the video latent, which nothing reads."""
    g = build_h3(wf, prompt=prompt, seed=seed, aspect_ratio=aspect_ratio, megapixels=megapixels, duration=1.0, prefix=prefix,
                 first_frame=None, refmods=refmods, resolution_multiple=32, **kw)
    g[H_VAE_VIDEO]["inputs"]["vae_name"] = H3_STILL_VAES["video"]
    for nid in (H_SAVE_VIDEO, H_SAVE_POSTER, "5643", "5596", "5648", "5497"):  # video / poster / audio outputs
        del g[nid]
    if H_REFMOD_APPLY in g:
        g[H_REFMOD_APPLY]["inputs"]["use_audio"] = False  # a still has no soundtrack to carry the refmod's voice
    g[STILL_LATENT] = {"class_type": "FizgigH3StillLatent", "inputs": {
        "width": [H_RES, 0], "height": [H_RES, 1], "batch_size": 1}}
    g[H_SAMPLER_ADVANCED]["inputs"]["latent_image"] = [STILL_LATENT, 0]
    g[STILL_DECODE] = {"class_type": "FizgigH3StillDecode", "inputs": {"samples": [H_SAMPLER_ADVANCED, 0], "vae": [H_VAE_VIDEO, 0]}}
    g[M_SAVE] = {"class_type": "SaveImage", "inputs": {"images": [STILL_DECODE, 0], "filename_prefix": prefix}}
    return g


P_SAVE, P_INTERP = "save", "interp"
P_WEIGHTS = {P_INTERP: (0.0, 1.0)}


def build_post(*, video: str, fps: float, upscale: float, size: tuple[int, int], interpolate: int, prefix: str,
               interp_model: str) -> dict:
    """RTX Video Super Resolution (to `size`) and/or RIFE frame interpolation of a finished video, audio kept."""
    g: dict = {
        "load": {"class_type": "LoadVideo", "inputs": {"file": video}},
        "parts": {"class_type": "GetVideoComponents", "inputs": {"video": ["load", 0]}},
    }
    frames = ["parts", 0]
    if upscale > 1:
        w, h = (round(d * upscale / 8) * 8 for d in size)
        g["rtx"] = {"class_type": "ImageResizeKJv2", "inputs": {
            "image": frames, "width": w, "height": h, "upscale_method": "nvidia_rtx_vsr", "keep_proportion": "stretch",
            "pad_color": "0, 0, 0", "crop_position": "center", "divisible_by": 8, "device": "gpu"}}
        frames = ["rtx", 0]
    if interpolate > 1:
        g["rife"] = {"class_type": "FrameInterpolationModelLoader", "inputs": {"model_name": interp_model}}
        g[P_INTERP] = {"class_type": "FrameInterpolate", "inputs": {
            "interp_model": ["rife", 0], "images": frames, "multiplier": interpolate}}
        frames = [P_INTERP, 0]
    g["video"] = {"class_type": "CreateVideo", "inputs": {
        "images": frames, "fps": fps * interpolate, "audio": ["parts", 1], "bit_depth": "auto",
        "color_space": "sRGB", "chroma_subsampling": "auto", "codec": "none"}}
    g[P_SAVE] = {"class_type": "SaveVideo", "inputs": {
        "video": ["video", 0], "filename_prefix": prefix, "format": "mp4", "format.codec": "h264",
        "format.codec.encoding": "re-encode", "format.codec.encoding.crf": 19, "codec": "auto"}}
    return g


def h3_frame_count(duration: float, fps: int = 24) -> int:
    """Mirror of the workflow's Math Expression node (5508): frames are quantized to a valid length."""
    f = max(5, round(duration * fps))
    return f + (5 - f % 17) % 17


def assert_valid(g: dict) -> None:
    """Every link must point at an existing node."""
    for nid, node in g.items():
        for k, v in node["inputs"].items():
            if isinstance(v, list) and len(v) == 2 and isinstance(v[0], str) and v[0] not in g:
                raise ValueError(f"node {nid}.{k} links to missing node {v[0]}")


def sanitize_prefix(s: str) -> str:
    return re.sub(r"[^\w./-]", "_", s)
