"""Options that can be changed at runtime from the settings page.

They are saved next to the database and, once saved, win over the IMAGINE_* environment defaults.
"""

from __future__ import annotations

import json
import logging

from . import workflows as wf
from .config import Settings
from .schemas import ModelOption, Preferences, PreferencesBody

log = logging.getLogger("imagine.preferences")

CATALOGS = {"h3_model": wf.H3_MODELS, "h3_sampler": wf.H3_SAMPLERS, "edit_model": wf.EDIT_MODELS}


def _file(settings: Settings, field: str, key: str):
    """The file that has to exist for a model choice to be usable (None: nothing to check)."""
    spec = CATALOGS[field][key]
    if field == "h3_model":
        return settings.models_dir / "diffusion_models" / spec["unet"] if spec["unet"] else None
    if field == "edit_model":
        return settings.loras_dir / spec["lora"]
    return None


async def problem(settings: Settings, comfy, field: str, key: str) -> str | None:
    """Why this choice cannot be used right now, or None when it can."""
    spec = CATALOGS[field][key]
    if field == "h3_sampler":
        names = await comfy.scheduler_names()  # None = ComfyUI cannot be asked; let the job decide
        if names is not None and spec["scheduler"] not in names:
            return f"ComfyUI does not offer the {spec['scheduler']} scheduler yet. Restart ComfyUI so the Imagine Studio node can add it."
        return None
    f = _file(settings, field, key)
    return f"{f.name} is missing from the models folder" if f is not None and not f.exists() else None


async def options(settings: Settings, comfy, field: str) -> list[ModelOption]:
    out = []
    for key, spec in CATALOGS[field].items():
        reason = await problem(settings, comfy, field, key)
        out.append(ModelOption(id=key, label=spec["label"], note=spec["note"], available=reason is None, reason=reason))
    return out


async def current(settings: Settings, comfy) -> Preferences:
    return Preferences(
        h3_model=settings.h3_model, h3_sampler=settings.h3_sampler, edit_model=settings.edit_model,
        h3_models=await options(settings, comfy, "h3_model"), h3_samplers=await options(settings, comfy, "h3_sampler"),
        edit_models=await options(settings, comfy, "edit_model"),
    )


def load(settings: Settings) -> None:
    try:
        saved = json.loads(settings.preferences_path.read_text(encoding="utf8"))
    except (OSError, ValueError):
        return
    for field, catalog in CATALOGS.items():
        if isinstance(saved, dict) and saved.get(field) in catalog:
            setattr(settings, field, saved[field])


async def update(settings: Settings, comfy, body: PreferencesBody) -> Preferences:
    """Apply and save the given choices. Raises LookupError for an unknown choice and ValueError for one that cannot be used."""
    changes = body.model_dump(exclude_none=True)
    for field, key in changes.items():
        if key not in CATALOGS[field]:
            raise LookupError(f"unknown choice: {key}")
        if (why := await problem(settings, comfy, field, key)) is not None:
            raise ValueError(f"{CATALOGS[field][key]['label']} is not available: {why}")
    for field, key in changes.items():
        setattr(settings, field, key)
    # only what was chosen here is saved, so an environment default that was never overridden keeps working
    try:
        saved = json.loads(settings.preferences_path.read_text(encoding="utf8"))
    except (OSError, ValueError):
        saved = {}
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    settings.preferences_path.write_text(json.dumps({**(saved if isinstance(saved, dict) else {}), **changes}), encoding="utf8")
    return await current(settings, comfy)
