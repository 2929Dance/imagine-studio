"""Selectable image and H3 models and samplers, and whether each can be used right now."""

from __future__ import annotations

from . import workflows as wf
from .config import Settings
from .render_info import RenderInfo
from .schemas import ModelOption

CATALOGS = {"h3_sampler": wf.H3_SAMPLERS, "image_model": wf.IMAGE_MODELS}


def _present_unets(settings: Settings, family: str, inventory: RenderInfo | None) -> list[str]:
    if inventory is not None:
        bucket = inventory.h3_unets if family == "h3" else inventory.moss_unets
        return [name for name in bucket if wf.is_family_unet(name, family)]
    return wf.list_family_unets(settings.models_dir, family)


def _merge_dropins(builtins: dict[str, dict], present: list[str], known_unets: set[str],
                   spec) -> dict[str, dict]:
    out = {key: dict(value) for key, value in builtins.items()}
    for unet in present:
        if unet not in known_unets:
            out[unet] = spec(unet)
    return out


def h3_model_catalog(settings: Settings, inventory: RenderInfo | None = None) -> dict[str, dict]:
    """Built-in H3 models plus drop-ins found under diffusion_models/h3/."""
    known = {spec["unet"] for spec in wf.H3_MODELS.values() if spec.get("unet")}
    return _merge_dropins(wf.H3_MODELS, _present_unets(settings, "h3", inventory), known, wf.h3_spec)


def moss_model_catalog(settings: Settings, inventory: RenderInfo | None = None) -> dict[str, dict]:
    """Known Moss checkpoints plus drop-ins found under diffusion_models/moss/."""
    builtins = {unet: wf.moss_spec(unet) for unet in wf.MOSS_MODELS}
    return _merge_dropins(builtins, _present_unets(settings, "moss", inventory), set(builtins), wf.moss_spec)


def _required_names(field: str, key: str, catalog: dict[str, dict], *, still: bool | None = False
                    ) -> tuple[list[str], list[str]]:
    """Return (unet paths, vae paths) relative to each ComfyUI type root.

    For h3_model, still=None means require VAEs for both video and still (capabilities listing).
    """
    spec = catalog[key]
    if field == "h3_model":
        unets = [spec["unet"]] if spec.get("unet") else []
        if still is None:
            vaes = sorted({*wf.H3_VAES.values(), *wf.H3_STILL_VAES.values()})
        else:
            vaes = list((wf.H3_STILL_VAES if still else wf.H3_VAES).values())
        return unets, vaes
    if field == "moss_model":
        return [spec["unet"]], []
    if field == "image_model" and key == "h3still":
        return [], list(wf.H3_STILL_VAES.values())
    return [], []


def _missing_local(settings: Settings, unets: list[str], vaes: list[str]) -> list[str]:
    missing = [name for name in unets if not wf.diffusion_unet_path(settings.models_dir, name).is_file()]
    missing += [name for name in vaes if not (settings.models_dir / "vae" / name).is_file()]
    return missing


async def _probe(comfy, field: str):
    """What ComfyUI says about a field's choices: the schedulers it offers, or whether it has each node loaded.
    None means it could not be asked; the job then decides."""
    if field == "h3_sampler":
        return await comfy.scheduler_names()
    if field == "image_model":
        return {k: await comfy.has_node(v["node"]) for k, v in CATALOGS[field].items() if "node" in v}
    return None


def _catalog_for(settings: Settings, field: str, inventory: RenderInfo | None) -> dict[str, dict]:
    if field == "h3_model":
        return h3_model_catalog(settings, inventory)
    if field == "moss_model":
        return moss_model_catalog(settings, inventory)
    return CATALOGS[field]


def _problem(settings: Settings, field: str, key: str, probe, catalog: dict[str, dict], *,
             still: bool | None = False, inventory: RenderInfo | None = None) -> str | None:
    spec = catalog[key]
    if field == "h3_sampler":
        if probe is not None and spec["scheduler"] not in probe:
            return f"ComfyUI does not offer the {spec['scheduler']} scheduler yet. Restart ComfyUI so the Imagine Studio node can add it."
        return None
    if field in ("h3_model", "moss_model", "image_model"):
        unets, vaes = _required_names(field, key, catalog, still=still)
        if inventory is not None:
            present_unets = set(inventory.h3_unets) | set(inventory.moss_unets)
            missing = [name for name in unets if name not in present_unets]
            missing += [name for name in vaes if name not in inventory.vaes]
            where = "the rendering computer"
        else:
            missing = _missing_local(settings, unets, vaes)
            where = "the models folder"
        if missing:
            return f"{', '.join(missing)} {'is' if len(missing) == 1 else 'are'} missing from {where}"
    if field == "image_model" and probe and probe.get(key) is False:
        return "ComfyUI has no H3 Still node. Run the setup script to install it, then restart ComfyUI."
    return None


async def problem(settings: Settings, comfy, field: str, key: str, *, still: bool = False,
                  inventory: RenderInfo | None = None) -> str | None:
    """Why this choice cannot be used right now, or None when it can."""
    catalog = _catalog_for(settings, field, inventory)
    return _problem(settings, field, key, await _probe(comfy, field), catalog, still=still, inventory=inventory)


async def options(settings: Settings, comfy, field: str, *,
                  inventory: RenderInfo | None = None) -> list[ModelOption]:
    probe = await _probe(comfy, field)
    catalog = _catalog_for(settings, field, inventory)
    # h3_model is shared by video and still; require both VAE sets so capabilities match refuse.
    still: bool | None = None if field == "h3_model" else False
    out = []
    for key, spec in catalog.items():
        reason = _problem(settings, field, key, probe, catalog, still=still, inventory=inventory)
        out.append(ModelOption(id=key, label=spec["label"], note=spec["note"], available=reason is None, reason=reason))
    return out


async def refuse(settings: Settings, comfy, field: str, given: str | None, *, still: bool = False,
                 inventory: RenderInfo | None = None) -> str | None:
    """The error for a request that cannot run with its (or the server's default) choice, or None when it is fine."""
    if field == "moss_model" and given is None:
        # Auto-picked Moss checkpoints stay soft: the worker falls back when nothing is installed yet.
        return None
    catalog = _catalog_for(settings, field, inventory)
    key = given or getattr(settings, field, None)
    if key is None:
        return f"no {field} is available"
    if key not in catalog:
        return f"unknown choice for {field}: {key}"
    reason = _problem(settings, field, key, await _probe(comfy, field), catalog, still=still, inventory=inventory)
    return None if reason is None else f"{catalog[key]['label']} is not available: {reason}"


def default_moss_model(settings: Settings, inventory: RenderInfo | None = None,
                       profile: str | None = None) -> str | None:
    present = None if inventory is None else inventory.moss_unets
    return wf.moss_model(settings.models_dir, profile, remote=settings.web_only, present=present)
