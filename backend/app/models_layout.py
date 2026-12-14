"""Family subfolders under ComfyUI model types (h3/, moss/).

Comfy loaders take paths relative to each type root, so a file at
`models/diffusion_models/h3/foo.safetensors` is requested as `h3/foo.safetensors`.
Shared assets (GGUF, RIFE, RefMods) stay flat.
"""

from __future__ import annotations

import logging
import shutil
from pathlib import Path

log = logging.getLogger("imagine.models_layout")

# Type folder → family subdirs that setup creates even when empty.
FAMILY_DIRS: dict[str, tuple[str, ...]] = {
    "diffusion_models": ("h3", "moss"),
    "text_encoders": ("h3", "moss"),
    "vae": ("h3", "moss"),
    "vae_approx": ("h3",),
    "loras": ("h3",),
}


def flat_to_family() -> dict[str, str]:
    """Basename → models_dir-relative path, derived from workflow constants."""
    from . import workflows as wf

    mapping: dict[str, str] = {}

    def add(type_root: str, comfy_rel: str) -> None:
        mapping[Path(comfy_rel).name] = f"{type_root}/{comfy_rel}"

    for spec in wf.H3_MODELS.values():
        if spec.get("unet"):
            add("diffusion_models", spec["unet"])
    for unet in wf.MOSS_MODELS:
        add("diffusion_models", unet)
    add("text_encoders", wf.H3_CLIP)
    add("text_encoders", wf.MOSS_CLIP)
    for vae in {*wf.H3_VAES.values(), *wf.H3_STILL_VAES.values(), wf.MOSS_VAE}:
        add("vae", vae)
    add("vae_approx", wf.H3_TINY_VAE)
    add("loras", wf.MOTION_LORA_FILE)
    return mapping


def ensure_family_dirs(models_dir: Path) -> None:
    """Create the h3/ and moss/ folders under each ComfyUI model type."""
    models_dir.mkdir(parents=True, exist_ok=True)
    for type_root, families in FAMILY_DIRS.items():
        for family in families:
            (models_dir / type_root / family).mkdir(parents=True, exist_ok=True)


def migrate_flat_models(models_dir: Path) -> list[tuple[Path, Path]]:
    """Move known flat weights into h3/ and moss/ subfolders. No-op when already nested."""
    moved: list[tuple[Path, Path]] = []
    if not models_dir.is_dir():
        return moved
    for basename, dest_rel in flat_to_family().items():
        destination = models_dir / dest_rel
        if destination.is_file():
            continue
        type_root = dest_rel.split("/", 1)[0]
        source = models_dir / type_root / basename
        if not source.is_file():
            continue
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(source), str(destination))
        moved.append((source, destination))
        log.info("Moved model %s -> %s", source, destination)
    return moved


def ensure_model_layout(models_dir: Path) -> list[tuple[Path, Path]]:
    """Create family subdirs and relocate flat weights from older installs."""
    ensure_family_dirs(models_dir)
    return migrate_flat_models(models_dir)
