from __future__ import annotations

import os
import tempfile
from pathlib import Path

from PIL import Image, ImageOps


def gallery_thumbnail(source: Path, target: Path) -> Path:
    if target.is_file() and target.stat().st_mtime_ns >= source.stat().st_mtime_ns:
        return target

    target.parent.mkdir(parents=True, exist_ok=True)
    temp_path = None
    try:
        with Image.open(source) as image, ImageOps.exif_transpose(image) as preview:
            preview.thumbnail((768, 768), Image.Resampling.LANCZOS)
            with tempfile.NamedTemporaryFile(dir=target.parent, suffix=".webp", delete=False) as temp:
                temp_path = Path(temp.name)
                preview.save(temp, format="WEBP", quality=82)
        os.replace(temp_path, target)
    finally:
        if temp_path is not None:
            temp_path.unlink(missing_ok=True)
    return target
