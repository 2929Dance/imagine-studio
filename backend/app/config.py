from __future__ import annotations

from pathlib import Path
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="IMAGINE_")

    comfy_url: str = "http://127.0.0.1:8188"
    llm_url: str = "http://127.0.0.1:8080"
    data_dir: Path = BACKEND_DIR / "data"
    workflows_dir: Path = BACKEND_DIR / "comfy_workflows"
    models_dir: Path = BACKEND_DIR / "models"
    models_manifest: Path = BACKEND_DIR / "models.json"  # what the settings page downloads
    cors_origins: list[str] = ["http://localhost:5173", "http://127.0.0.1:5173"]

    # Limits imposed by running the LLM next to the video model; raise when the LLM is not resident.
    video_max_megapixels: float = 1.2
    video_max_duration: float = 20.0
    edit_model: Literal["hq", "charref", "h3still"] = "hq"  # default edit LoRA when a request does not choose one, see workflows.EDIT_MODELS
    h3_model: Literal["default", "motiontie", "silktie"] = "default"  # default H3 checkpoint, see workflows.H3_MODELS
    h3_sampler: Literal["default", "lcm_beta57"] = "default"  # default H3 sampler/scheduler pair, see workflows.H3_SAMPLERS
    ref_model: Literal["charref", "snapref", "h3still"] = "charref"  # default way a new image takes a character from its icon, see workflows.REF_MODELS
    llm_temperature: float = 1.0
    auto_tag: bool = True
    # Post-processing: RTX Video Super Resolution (KJNodes ImageResizeKJv2 + nvidia-vfx) and ComfyUI's native RIFE.
    interp_model: str = "rife_v4.26.safetensors"  # drop e.g. rife47.pth into ComfyUI/models/frame_interpolation to use it
    # Options of ComfyUI's ResolutionSelector node, which both workflows use.
    aspect_ratios: list[str] = [
        "1:1 (Square)", "2:3 (Portrait Photo)", "3:2 (Photo)", "3:4 (Portrait Standard)",
        "4:3 (Standard)", "9:16 (Portrait Widescreen)", "16:9 (Widescreen)", "21:9 (Ultrawide)",
    ]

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
