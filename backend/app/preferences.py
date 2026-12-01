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

CATALOGS = {"h3_model": wf.H3_MODELS, "edit_model": wf.EDIT_MODELS}


def _file(settings: Settings, field: str, key: str):
    """The file that has to exist for a choice to be usable (None: nothing to check)."""
    spec = CATALOGS[field][key]
    if field == "h3_model":
        return settings.models_dir / "diffusion_models" / spec["unet"] if spec["unet"] else None
    return settings.loras_dir / spec["lora"]


def options(settings: Settings, field: str) -> list[ModelOption]:
    out = []
    for key, spec in CATALOGS[field].items():
        f = _file(settings, field, key)
        out.append(ModelOption(id=key, label=spec["label"], note=spec["note"], installed=f is None or f.exists(),
                               file=f.name if f else None))
    return out


def current(settings: Settings) -> Preferences:
    return Preferences(h3_model=settings.h3_model, edit_model=settings.edit_model,
                       h3_models=options(settings, "h3_model"), edit_models=options(settings, "edit_model"))


def load(settings: Settings) -> None:
    try:
        saved = json.loads(settings.preferences_path.read_text(encoding="utf8"))
    except (OSError, ValueError):
        return
    for field, catalog in CATALOGS.items():
        if isinstance(saved, dict) and saved.get(field) in catalog:
            setattr(settings, field, saved[field])


def update(settings: Settings, body: PreferencesBody) -> Preferences:
    """Apply and save the given choices. Raises LookupError for an unknown model and ValueError for one that is not installed."""
    changes = body.model_dump(exclude_none=True)
    for field, key in changes.items():
        if key not in CATALOGS[field]:
            raise LookupError(f"unknown model: {key}")
        f = _file(settings, field, key)
        if f is not None and not f.exists():
            raise ValueError(f"{CATALOGS[field][key]['label']} is not installed: {f.name} is missing")
    for field, key in changes.items():
        setattr(settings, field, key)
    # only what was chosen here is saved, so an environment default that was never overridden keeps working
    try:
        saved = json.loads(settings.preferences_path.read_text(encoding="utf8"))
    except (OSError, ValueError):
        saved = {}
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    settings.preferences_path.write_text(json.dumps({**(saved if isinstance(saved, dict) else {}), **changes}), encoding="utf8")
    return current(settings)
