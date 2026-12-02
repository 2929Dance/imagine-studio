"""The selectable video models, samplers, edit models and reference models: what exists and whether each can be used right now."""

from __future__ import annotations

from . import workflows as wf
from .config import Settings
from .schemas import ModelOption

CATALOGS = {"h3_model": wf.H3_MODELS, "h3_sampler": wf.H3_SAMPLERS, "edit_model": wf.EDIT_MODELS, "ref_model": wf.REF_MODELS}


def _files(settings: Settings, field: str, key: str) -> list:
    """The files that have to exist for a choice to be usable."""
    spec = CATALOGS[field][key]
    if field == "h3_model":
        files = [settings.models_dir / "diffusion_models" / spec["unet"]] if spec["unet"] else []
        return files + [settings.models_dir / "vae" / name for name in wf.H3_VAES.values()]  # every H3 video needs these VAEs
    if field == "edit_model":
        if "lora" not in spec:  # H3 Still
            return [settings.models_dir / "vae" / name for name in wf.H3_VAES.values()]
        return [settings.loras_dir / spec["lora"]]
    if field == "ref_model":  # SnapRef is an adapter file; CharRef is the edit LoRA of that name; H3 Still needs the H3 VAEs
        if key == "h3still":
            return [settings.models_dir / "vae" / name for name in wf.H3_VAES.values()]
        return [settings.models_dir / spec["adapter"]] if "adapter" in spec else [settings.loras_dir / wf.EDIT_MODELS["charref"]["lora"]]
    return []


async def _probe(comfy, field: str):
    """What ComfyUI says about a field's choices: the schedulers it offers, or whether it has each node loaded.
    None means it could not be asked; the job then decides."""
    if field == "h3_sampler":
        return await comfy.scheduler_names()
    if field in ("ref_model", "edit_model"):
        return {k: await comfy.has_node(v["node"]) for k, v in CATALOGS[field].items() if "node" in v}
    return None


def _problem(settings: Settings, field: str, key: str, probe) -> str | None:
    spec = CATALOGS[field][key]
    if field == "h3_sampler":
        if probe is not None and spec["scheduler"] not in probe:
            return f"ComfyUI does not offer the {spec['scheduler']} scheduler yet. Restart ComfyUI so the Imagine Studio node can add it."
        return None
    missing = [f.name for f in _files(settings, field, key) if not f.exists()]
    if missing:
        return f"{', '.join(missing)} {'is' if len(missing) == 1 else 'are'} missing from the models folder"
    if field in ("ref_model", "edit_model") and probe and probe.get(key) is False:
        return f"ComfyUI has no {spec['label']} node. Run the setup script to install it, then restart ComfyUI."
    return None


async def problem(settings: Settings, comfy, field: str, key: str) -> str | None:
    """Why this choice cannot be used right now, or None when it can."""
    return _problem(settings, field, key, await _probe(comfy, field))


async def options(settings: Settings, comfy, field: str) -> list[ModelOption]:
    probe = await _probe(comfy, field)
    out = []
    for key, spec in CATALOGS[field].items():
        reason = _problem(settings, field, key, probe)
        out.append(ModelOption(id=key, label=spec["label"], note=spec["note"], available=reason is None, reason=reason))
    return out


async def refuse(settings: Settings, comfy, field: str, given: str | None) -> str | None:
    """The error for a request that cannot run with its (or the server's default) choice, or None when it is fine."""
    key = given or getattr(settings, field)
    if key not in CATALOGS[field]:
        return f"unknown choice for {field}: {key}"
    why = await problem(settings, comfy, field, key)
    return None if why is None else f"{CATALOGS[field][key]['label']} is not available: {why}"
