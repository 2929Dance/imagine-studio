from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, HttpUrl, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).parent.parent
ROOT_DIR = BACKEND_DIR.parent


def default_storage_dir(name: str) -> Path:
    root_path = ROOT_DIR / name
    legacy_path = BACKEND_DIR / name
    return root_path if root_path.exists() or not legacy_path.exists() else legacy_path


class RenderServers(BaseModel):
    comfy_url: str
    llm_url: str

    @field_validator("comfy_url", "llm_url")
    @classmethod
    def server_url(cls, value: str) -> str:
        url = HttpUrl(value.strip())
        if url.username or url.password or url.query or url.fragment:
            raise ValueError("Server URLs must not contain credentials, query strings or fragments")
        if url.host in ("0.0.0.0", "[::]", "::"):
            raise ValueError("Use the rendering computer's IP or hostname, not a listen address")
        return str(url).rstrip("/")


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="IMAGINE_")

    comfy_url: str = "http://127.0.0.1:8188"
    llm_url: str = "http://127.0.0.1:8080"
    web_only: bool = False  # model downloads belong on the rendering machine
    data_dir: Path = default_storage_dir("data")
    workflows_dir: Path = Path(os.environ.get("IMAGINE_WORKFLOWS_DIR", str(BACKEND_DIR / "comfy_workflows")))
    models_dir: Path = default_storage_dir("models")
    models_manifest: Path = Path(os.environ.get("IMAGINE_MODELS_MANIFEST", str(BACKEND_DIR / "models.json")))  # what the settings page downloads
    engines_dir: Path = ROOT_DIR / "engines"
    cors_origins: list[str] = ["http://localhost:5173", "http://127.0.0.1:5173"]

    # Limits imposed by running the LLM next to the video model; raise when the LLM is not resident.
    video_max_megapixels: float = 1.2
    video_max_duration: float = 20.0  # duration slider maximum; the request itself is uncapped
    image_model: Literal["moss", "h3still"] = "moss"
    h3_model: Literal["motiontie"] = "motiontie"
    h3_sampler: Literal["default", "lcm_beta57"] = "default"  # default H3 sampler/scheduler pair, see workflows.H3_SAMPLERS
    h3_refmod_hints: bool = True
    llm_temperature: float = 1.0
    auto_tag: bool = True
    # Post-processing: RTX Video Super Resolution (KJNodes ImageResizeKJv2 + nvidia-vfx) and ComfyUI's native RIFE.
    interp_model: str = "rife_v4.26.safetensors"  # drop e.g. rife47.pth into ComfyUI/models/frame_interpolation to use it
    # Options of ComfyUI's ResolutionSelector node, which both workflows use.
    aspect_ratios: list[str] = [
        "1:1 (Square)", "2:3 (Portrait Photo)", "3:2 (Photo)", "3:4 (Portrait Standard)",
        "4:3 (Standard)", "9:16 (Portrait Widescreen)", "16:9 (Widescreen)", "21:9 (Ultrawide)",
    ]

    @field_validator("h3_model", mode="before")
    @classmethod
    def migrate_h3_model(cls, value):
        if value in ("default", "silktie"):
            logging.getLogger("imagine.config").warning("H3 model %s was removed; using MotionTie", value)
            return "motiontie"
        return value

    @property
    def media_dir(self) -> Path:
        return self.data_dir / "media"

    @property
    def db_path(self) -> Path:
        return self.data_dir / "imagine.db"

    @property
    def refmod_dir(self) -> Path:
        return self.models_dir / "refmods"

    @property
    def loras_dir(self) -> Path:
        return self.models_dir / "loras"
