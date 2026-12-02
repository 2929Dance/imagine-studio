"""Patch ComfyUI API-format workflows. Node IDs are tied to the exported files."""

from __future__ import annotations

import copy
import json
import re
from pathlib import Path

from .schemas import RefmodRef

# Moss image
M_SAVE, M_RES, M_PROMPT, M_LATENT, M_SAMPLER, M_ENHANCE_SWITCH = "9", "19", "18:17", "18:6", "18:7", "18:16"
# H3
H_SAVE_VIDEO, H_SAVE_POSTER = "5641", "5649"
H_NOISE, H_PROMPT, H_DURATION, H_RES = "5494", "5510:523", "5510:568", "5510:380"
H_LOAD_IMAGE, H_COND, H_REFMOD_APPLY, H_REFMOD_LOADER, H_EVICT = "5640", "5645", "5646", "5647", "5612"
H_LENGTH_NODE = "5508"  # output 1 = frame count
H_SCHEDULER = "5501"
H_LORA, H_PREVIEW = "5651", "5525"  # the first LoRA loader (the rest chain after it) and the node that takes the final model for previews
H_UNET = "5509"
H_VAE_VIDEO, H_VAE_AUDIO = "5489", "5490"
H_SAMPLER = "5496"  # KSamplerSelect; the scheduler is H_SCHEDULER
H_SAMPLER_ADVANCED = "5504"  # SamplerCustomAdvanced
# H3 sampler/scheduler pairs selectable with Settings.h3_sampler. beta57 is added to ComfyUI by comfy_nodes/imagine_studio.
H3_SAMPLERS = {
    "default": dict(sampler="euler", scheduler="simple", label="Euler / simple", note="The workflow's own settings."),
    "lcm_beta57": dict(sampler="lcm", scheduler="beta57", label="LCM / beta57",
                       note="The pair MotionTie recommends: bigger early steps, finer ones near the end."),
}
# All H3 videos use the "mt" video and audio VAEs (files in models/vae); the backend sets them on the workflow's two VAE loaders.
H3_VAES = dict(video="minimax_h3_video_vae_mt_fp16.safetensors", audio="minimax_h3_audio_vae_mt_fp32.safetensors")
# H3 checkpoints selectable with Settings.h3_model: the file in models/diffusion_models (None = the workflow's own) and whether
# the LoRA stack is applied. MotionTie and SilkTie are turbo-merged, so they run without the LoRAs.
H3_MODELS = {
    "default": dict(unet=None, loras=True, label="MiniMax H3 + LoRAs",
                    note="The fused ref-delta checkpoint with the turbo LoRA stack."),
    "motiontie": dict(unet="motiontie_v2Sing_hybrid_turbo_int8_minmaxxed.safetensors", loras=False, label="MotionTie",
                      note="A turbo-merged checkpoint that needs no LoRAs. Recommended sampler: lcm / beta57.",
                      resources=["urn:air:minimaxh3:checkpoint:civitai:3061357@3484189+3391865"]),
    "silktie": dict(unet="silktie_v2Sing_eros_8step_int8_minmaxxed.safetensors", loras=False, label="SilkTie",
                    note="Another turbo-merged checkpoint that needs no LoRAs.",
                    resources=["urn:air:minimaxh3:checkpoint:civitai:3061357@3493040+3403197"]),
}
# Applied to every video, in order: (file in models/loras, strength, Civitai AIR if the LoRA is published there).
H_LORAS = [
    # The Civitai files are converted differently from the local ones, so these AIRs are for linking only
    ("minimax_h3_fl2v_turbo_4step_v1.3_768p_comfyui_bf16.safetensors", 1.1, "urn:air:minimaxh3:lora:civitai:2837571@3297123+3181960"),
    ("minimax_h3_fl2v_turbo_4step_v0.1_comfyui_alpha8-T8-convert.safetensors", 0.7, "urn:air:minimaxh3:lora:civitai:2837571@3206543+3088145"),
    ("M3_Unlocked_V3.1_B.safetensors", 0.65, "urn:air:minimaxh3:lora:civitai:2925727@3478361+3384137"),  # MiniMax H3 NSFW Unlocked, V3.1 B
    ("BoobSlider_V2.safetensors", -1.0, "urn:air:minimaxh3:lora:civitai:2920106@3309568+3194784"),  # BoobSlider, v2.0
]
OPTIONAL_LORAS = {"M3_Unlocked_V3.1_B.safetensors", "BoobSlider_V2.safetensors"}  # installed by the NSFW profile of the setup script
# The fused ref-delta model is built from both published pruned files (fl2va, ref2va), so both are credited.
H_MODELS = [
    "urn:air:minimaxh3:diffusionmodel:civitai:2821932@3216500+3085953",  # fl2va pruned int8
    "urn:air:minimaxh3:diffusionmodel:civitai:2821932@3216500+3086408",  # ref2va pruned int8
]
H_RESOURCES = H_MODELS + [(air, strength) for _, strength, air in H_LORAS if air]
# Moss base models, best first. The SFT checkpoint is the stock one the setup script downloads for the SFW profile.
MOSS_MODELS = ["Moody-Moss-Mix-V6_00001__clean-fp8.safetensors", "moss_image_sft_int8_convrot.safetensors"]
M_UNET, E_UNET = "18:1", "1"
M_VAE = "18:3"
# How a new image takes a character from its icon: CharRef is an edit LoRA run through the edit workflow; SnapRef is a reference
# adapter with its own ComfyUI node (comfy_nodes are installed by the setup scripts), run on the plain Moss workflow.
REF_MODELS = {
    "charref": dict(label="CharRef", note="Edit LoRA that redraws the icon's character in a new scene."),
    "snapref": dict(label="SnapRef", note="Reference adapter (preview) that reads the character from the icon.",
                    adapter="loras/snapref_moss_v1_pre1.safetensors", node="SnapRefMoss"),
    # MiniMax H3 itself renders the image as a single frame, with the character's refmod; needs the Fizgig H3 Still nodes
    "h3still": dict(label="H3 Still", note="MiniMax H3 renders a single frame with the character's refmod. Best at 3 MP and up.",
                    node="FizgigH3StillLatent"),
}
SNAPREF_NODE = "snapref"  # id of the node build_snapref adds


def available_loras(loras_dir: Path) -> list[tuple[str, float, str]]:
    """The H3 LoRAs that are installed; the optional (NSFW profile) ones are skipped when their file is missing."""
    return [x for x in H_LORAS if (loras_dir / x[0]).exists() or x[0] not in OPTIONAL_LORAS]


def h3_resources(loras: list[tuple[str, float, str]] | None = None, model: str = "default") -> list:
    """Civitai resources to credit for an H3 render. A checkpoint that runs without the LoRA stack credits only itself."""
    if not H3_MODELS[model]["loras"]:
        return list(H3_MODELS[model].get("resources", []))
    return H_MODELS + [(air, strength) for _, strength, air in (H_LORAS if loras is None else loras) if air]


def moss_model(models_dir: Path) -> str | None:
    for name in MOSS_MODELS:
        if (models_dir / "diffusion_models" / name).exists():
            return name
    return None

def load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf8"))


def build_moss(wf: dict, *, prompt: str, seed: int, aspect_ratio: str, megapixels: float, prefix: str, unet: str | None = None) -> dict:
    g = copy.deepcopy(wf)
    if unet:
        g[M_UNET]["inputs"]["unet_name"] = unet
    g[M_PROMPT]["inputs"]["value"] = prompt
    g[M_ENHANCE_SWITCH]["inputs"]["switch"] = False  # enhancement is done by llama.cpp
    g[M_LATENT]["inputs"]["batch_size"] = 1
    g[M_SAMPLER]["inputs"]["seed"] = seed
    g[M_RES]["inputs"].update(aspect_ratio=aspect_ratio, megapixels=megapixels)
    g[M_SAVE]["inputs"]["filename_prefix"] = prefix
    return g


def build_snapref(wf: dict, *, prompt: str, seed: int, aspect_ratio: str, megapixels: float, prefix: str, reference: str,
                  unet: str | None = None, strength: float = 1.0, fidelity: float = 1.0) -> dict:
    """The Moss text-to-image graph with a SnapRef Moss node right after the model loader, reading `reference` (an image already
    uploaded to ComfyUI) as the character. The prompt should only describe the scene."""
    g = build_moss(wf, prompt=prompt, seed=seed, aspect_ratio=aspect_ratio, megapixels=megapixels, prefix=prefix, unet=unet)
    for node in g.values():  # whatever took the loader's model now takes the adapted one
        for k, v in node["inputs"].items():
            if v == [M_UNET, 0]:
                node["inputs"][k] = [SNAPREF_NODE, 0]
    g[SNAPREF_NODE] = {"class_type": REF_MODELS["snapref"]["node"], "inputs": {
        "model": [M_UNET, 0], "vae": [M_VAE, 0], "adapter": REF_MODELS["snapref"]["adapter"],
        "reference_1": reference, "weight_1": 1.0, "strength": strength, "fidelity": fidelity}}
    return g


E_LOAD, E_SCALE, E_POS, E_NEG, E_LORA, E_SAMPLER = "10", "11", "14", "15", "4", "16"  # the save node is M_SAVE
E_LATENT, E_SIZE = "13", "20"
# Edit LoRAs: file in models/loras, the text-encode layout it was trained with, and sampler settings.
EDIT_MODELS = {
    "hq": dict(lora="moss_edit_hq_armV5.safetensors", edit_format="ai-toolkit", steps=25, cfg=1.0,  # akhaliq/MOSS-Image-Edit-HQ
               label="Edit HQ", note="General instruction-based edits."),
    # 7err4/MOSS-Image-CharRef: reference character -> new scene; full-mode sampling
    "charref": dict(lora="moss_image_charref_v2.safetensors", edit_format="ai-toolkit", steps=50, cfg=3.0, scheduler="sgm_uniform",
                    prefix="Same character and art style as Picture 1. ", label="CharRef",
                    note="Keeps a character's look; slower. Edits that use a reference character always use it."),
    # MiniMax H3 edits the picture itself (an experiment); needs the Fizgig H3 Still nodes, no LoRA file
    "h3still": dict(label="H3 Still", note="MiniMax H3 edits the image as a single frame (experimental). Works best at about 2.5 MP.",
                    node="FizgigH3StillLatent"),
}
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
    g[H_COND] = {"class_type": "MiniMaxH3ReferenceToVideo", "inputs": {
        "clip": ["5488", 0], "vae": [H_VAE_VIDEO, 0], "audio_vae": [H_VAE_AUDIO, 0], "prompt": [H_PROMPT, 0],
        "width": [H_EDIT_SIZE, 0], "height": [H_EDIT_SIZE, 1], "length": [H_LENGTH_NODE, 1], "ref_image_size": "match",
        "ref_images.ref_image_0": [H_EDIT_SCALE, 0]}}
    g[STILL_LATENT]["inputs"].update(width=[H_EDIT_SIZE, 0], height=[H_EDIT_SIZE, 1])
    return g


def build_edit(wf: dict, *, instruction: str, seed: int, megapixels: float, source: str, prefix: str, model: str = "hq",
               aspect_ratio: str | None = None, unet: str | None = None) -> dict:
    m = EDIT_MODELS[model]
    g = copy.deepcopy(wf)
    if unet:
        g[E_UNET]["inputs"]["unet_name"] = unet
    g[E_LOAD]["inputs"]["image"] = source
    if aspect_ratio:  # the source is only a reference (scaled to ~1MP); the output size is chosen separately
        g[E_SCALE]["inputs"]["megapixels"] = 1.0
        g[E_SIZE] = {"class_type": "ResolutionSelector", "inputs": {"aspect_ratio": aspect_ratio, "megapixels": megapixels, "multiple": 16}}
        g[E_LATENT]["inputs"].update(width=[E_SIZE, 0], height=[E_SIZE, 1])
    else:
        g[E_SCALE]["inputs"]["megapixels"] = megapixels  # output size follows the source's aspect ratio
    g[E_LORA]["inputs"]["lora_name"] = m["lora"]
    for n in (E_POS, E_NEG):
        g[n]["inputs"]["edit_format"] = m["edit_format"]
    g[E_POS]["inputs"]["prompt"] = m.get("prefix", "") + instruction
    g[E_SAMPLER]["inputs"].update(seed=seed, steps=m["steps"], cfg=m["cfg"], scheduler=m.get("scheduler", "sgm_uniform"))
    g[M_SAVE]["inputs"]["filename_prefix"] = prefix
    return g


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
    steps: int = 8,
    loras: list[tuple[str, float, str]] | None = None,  # defaults to all of H_LORAS
    model: str = "default",  # a key of H3_MODELS
    sampler: str = "default",  # a key of H3_SAMPLERS
) -> dict:
    g = copy.deepcopy(wf)
    spec = H3_MODELS[model]
    g[H_SAMPLER]["inputs"]["sampler_name"] = H3_SAMPLERS[sampler]["sampler"]
    g[H_SCHEDULER]["inputs"]["scheduler"] = H3_SAMPLERS[sampler]["scheduler"]
    g[H_VAE_VIDEO]["inputs"]["vae_name"] = H3_VAES["video"]
    g[H_VAE_AUDIO]["inputs"]["vae_name"] = H3_VAES["audio"]
    if spec["unet"]:
        g[H_UNET]["inputs"]["unet_name"] = spec["unet"]
    chain = (H_LORAS if loras is None else loras) if spec["loras"] else []
    prev = H_UNET
    for k, (name, strength, _) in enumerate(chain):
        nid = H_LORA if k == 0 else f"{H_LORA}:{k}"
        node = g.setdefault(nid, {"class_type": "LoraLoaderModelOnly", "inputs": {"model": [prev, 0]}})
        node["inputs"].update(lora_name=name, strength_model=strength)
        prev = nid
    if not chain:  # the model goes straight to the preview node
        del g[H_LORA]
    g[H_PREVIEW]["inputs"]["model"] = [prev, 0]
    g[H_SCHEDULER]["inputs"]["steps"] = steps
    g[H_PROMPT]["inputs"]["value"] = prompt
    g[H_DURATION]["inputs"]["value"] = duration
    g[H_RES]["inputs"].update(aspect_ratio=aspect_ratio, megapixels=megapixels)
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
        for e in stack:
            e["on"] = False
        for r in refmods:
            entry = by_name.get(r.name)
            if entry is None:
                entry = {"mod": r.name, "copies": 1, "components": "All"}
                stack.append(entry)
            entry.update(on=True, str=r.strength, vstr=r.strength, astr=r.strength, copies=r.copies)
        g[H_REFMOD_LOADER]["inputs"]["stack_data"] = json.dumps(stack)
    else:  # no refmod: rewire around the apply node and drop it
        g[H_EVICT]["inputs"]["conditioning"] = [H_COND, 0]
        del g[H_REFMOD_APPLY]
        del g[H_REFMOD_LOADER]
    return g


STILL_LATENT, STILL_DECODE = "still_latent", "still_decode"


def build_h3_still(wf: dict, *, prompt: str, seed: int, aspect_ratio: str, megapixels: float, prefix: str,
                   refmods: list[RefmodRef] | None = None, **kw) -> dict:
    """The H3 graph rendering one frame (Fizgig H3 Still nodes) saved as an image by the node Moss images use (M_SAVE).
    Its conditioning node still makes the video latent, which nothing reads."""
    g = build_h3(wf, prompt=prompt, seed=seed, aspect_ratio=aspect_ratio, megapixels=megapixels, duration=1.0, prefix=prefix,
                 first_frame=None, refmods=refmods, **kw)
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
