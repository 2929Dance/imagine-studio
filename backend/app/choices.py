"""The selectable video models, samplers and edit models: what exists and whether each can be used right now."""

from __future__ import annotations

from . import workflows as wf
from .config import Settings
from .schemas import ModelOption

CATALOGS = {"h3_model": wf.H3_MODELS, "h3_sampler": wf.H3_SAMPLERS, "edit_model": wf.EDIT_MODELS}


def _file(settings: Settings, field: str, key: str):
    """The file that has to exist for a model choice to be usable (None: nothing to check)."""
    spec = CATALOGS[field][key]
    if field == "h3_model":
        return settings.models_dir / "diffusion_models" / spec["unet"] if spec["unet"] else None
    if field == "edit_model":
        return settings.loras_dir / spec["lora"]
    return None


def _problem(settings: Settings, field: str, key: str, schedulers: list[str] | None) -> str | None:
    spec = CATALOGS[field][key]
    if field == "h3_sampler":
        # None = ComfyUI could not be asked; let the job decide
        if schedulers is not None and spec["scheduler"] not in schedulers:
            return f"ComfyUI does not offer the {spec['scheduler']} scheduler yet. Restart ComfyUI so the Imagine Studio node can add it."
        return None
    f = _file(settings, field, key)
    return f"{f.name} is missing from the models folder" if f is not None and not f.exists() else None


async def problem(settings: Settings, comfy, field: str, key: str) -> str | None:
    """Why this choice cannot be used right now, or None when it can."""
    return _problem(settings, field, key, await comfy.scheduler_names() if field == "h3_sampler" else None)


async def options(settings: Settings, comfy, field: str) -> list[ModelOption]:
    schedulers = await comfy.scheduler_names() if field == "h3_sampler" else None
    out = []
    for key, spec in CATALOGS[field].items():
        reason = _problem(settings, field, key, schedulers)
        out.append(ModelOption(id=key, label=spec["label"], note=spec["note"], available=reason is None, reason=reason))
    return out


async def refuse(settings: Settings, comfy, field: str, given: str | None) -> str | None:
    """The error for a request that cannot run with its (or the server's default) choice, or None when it is fine."""
    key = given or getattr(settings, field)
    if key not in CATALOGS[field]:
        return f"unknown choice for {field}: {key}"
    why = await problem(settings, comfy, field, key)
    return None if why is None else f"{CATALOGS[field][key]['label']} is not available: {why}"
