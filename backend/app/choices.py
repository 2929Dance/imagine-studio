"""Selectable image and H3 models and samplers, and whether each can be used right now."""

from __future__ import annotations

from pathlib import Path

from . import workflows as wf
from .config import Settings
from .render_info import RenderInfo
from .schemas import ModelOption

CATALOGS = {"h3_model": wf.H3_MODELS, "h3_sampler": wf.H3_SAMPLERS, "image_model": wf.IMAGE_MODELS}


def _files(settings: Settings, field: str, key: str, *, still: bool = False) -> list[Path]:
    """The files that have to exist for a choice to be usable."""
    spec = CATALOGS[field][key]
    if field == "h3_model":
        files = [settings.models_dir / "diffusion_models" / spec["unet"]] if spec["unet"] else []
        vaes = wf.H3_STILL_VAES if still else wf.H3_VAES
        return files + [settings.models_dir / "vae" / name for name in vaes.values()]
    if field == "image_model" and key == "h3still":
        return [settings.models_dir / "vae" / name for name in wf.H3_STILL_VAES.values()]
    return []


def _required_names(field: str, key: str, *, still: bool = False) -> tuple[list[str], list[str]]:
    """Return (unet filenames, vae filenames) required for a catalog choice."""
    spec = CATALOGS[field][key]
    if field == "h3_model":
        unets = [spec["unet"]] if spec.get("unet") else []
        vaes = list((wf.H3_STILL_VAES if still else wf.H3_VAES).values())
        return unets, vaes
    if field == "image_model" and key == "h3still":
        return [], list(wf.H3_STILL_VAES.values())
    return [], []


async def _probe(comfy, field: str):
    """What ComfyUI says about a field's choices: the schedulers it offers, or whether it has each node loaded.
    None means it could not be asked; the job then decides."""
    if field == "h3_sampler":
        return await comfy.scheduler_names()
    if field == "image_model":
        return {k: await comfy.has_node(v["node"]) for k, v in CATALOGS[field].items() if "node" in v}
    return None


def _problem(settings: Settings, field: str, key: str, probe, *, still: bool = False,
             inventory: RenderInfo | None = None) -> str | None:
    spec = CATALOGS[field][key]
    if field == "h3_sampler":
        if probe is not None and spec["scheduler"] not in probe:
            return f"ComfyUI does not offer the {spec['scheduler']} scheduler yet. Restart ComfyUI so the Imagine Studio node can add it."
        return None
    if inventory is not None and field in ("h3_model", "image_model"):
        unets, vaes = _required_names(field, key, still=still)
        present_unets = set(inventory.h3_unets) | set(inventory.moss_unets)
        missing = [name for name in unets if name not in present_unets]
        missing += [name for name in vaes if name not in inventory.vaes]
        if missing:
            return f"{', '.join(missing)} {'is' if len(missing) == 1 else 'are'} missing from the rendering computer"
    else:
        missing = [f.name for f in _files(settings, field, key, still=still) if not f.exists()]
        if missing:
            return f"{', '.join(missing)} {'is' if len(missing) == 1 else 'are'} missing from the models folder"
    if field == "image_model" and probe and probe.get(key) is False:
        return "ComfyUI has no H3 Still node. Run the setup script to install it, then restart ComfyUI."
    return None


async def problem(settings: Settings, comfy, field: str, key: str, *, still: bool = False,
                  inventory: RenderInfo | None = None) -> str | None:
    """Why this choice cannot be used right now, or None when it can."""
    return _problem(settings, field, key, await _probe(comfy, field), still=still, inventory=inventory)


async def options(settings: Settings, comfy, field: str, *,
                  inventory: RenderInfo | None = None) -> list[ModelOption]:
    probe = await _probe(comfy, field)
    out = []
    for key, spec in CATALOGS[field].items():
        reason = _problem(settings, field, key, probe, inventory=inventory)
        out.append(ModelOption(id=key, label=spec["label"], note=spec["note"], available=reason is None, reason=reason))
    return out


async def refuse(settings: Settings, comfy, field: str, given: str | None, *, still: bool = False,
                 inventory: RenderInfo | None = None) -> str | None:
    """The error for a request that cannot run with its (or the server's default) choice, or None when it is fine."""
    key = given or getattr(settings, field)
    if key not in CATALOGS[field]:
        return f"unknown choice for {field}: {key}"
    why = await problem(settings, comfy, field, key, still=still, inventory=inventory)
    return None if why is None else f"{CATALOGS[field][key]['label']} is not available: {why}"
