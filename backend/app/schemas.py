from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

MAX_REFMODS = 8  # MiniMaxH3RefModsLoader has eight slots
REQUEST_VERSION = 2
MAX_TAGS = 30


def clean_tags(tags: list[str]) -> list[str]:
    """Lowercase, trimmed, de-duplicated, order kept."""
    out: list[str] = []
    for t in tags:
        t = " ".join(t.lower().split())[:32]
        if t and t not in out:
            out.append(t)
    return out[:MAX_TAGS]


class JobKind(StrEnum):
    image = "image"
    video = "video"
    edit = "edit"  # instruction-based edit of a source image; the result is saved as an image


class JobStatus(StrEnum):
    queued = "queued"
    running = "running"
    done = "done"
    failed = "failed"
    cancelled = "cancelled"


class Stage(StrEnum):
    queued = "queued"
    enhancing = "enhancing"
    rendering = "rendering"
    saving = "saving"


class H3Mode(StrEnum):
    T2VA = "T2VA"
    I2VA = "I2VA"


class RefmodRef(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str  # file stem, e.g. "mio_refMod"
    strength: float = Field(1.0, ge=0, le=1)
    copies: int = Field(1, ge=1, le=4)  # the refmod is injected this many times: a tighter identity lock, at the cost of time and VRAM


class ImageParams(BaseModel):
    model_config = ConfigDict(extra="forbid")
    aspect_ratio: str = "2:3 (Portrait Photo)"
    megapixels: float = Field(1.0, gt=0, le=8)
    seed: int | None = None  # None = random per variant
    model: Literal["moss", "h3still"] | None = None  # text-to-image model; None = server default
    moss_model: str | None = None  # diffusion_models-relative path; None = server default


class VideoParams(BaseModel):
    model_config = ConfigDict(extra="forbid")
    aspect_ratio: str = "2:3 (Portrait Photo)"
    megapixels: float = Field(0.4, gt=0)
    duration: float = Field(6.0, gt=0)
    seed: int | None = None
    upscale: float = Field(1.0, ge=1, le=4)  # RTX Video Super Resolution factor after generation; 1 = off
    interpolate: int = Field(1, ge=1, le=6)  # RIFE frame-rate multiplier after generation; 1 = off


class H3Params(BaseModel):
    model_config = ConfigDict(extra="forbid")

    steps: Literal[6, 8, 10] = 8
    refmods: list[RefmodRef] = Field(default_factory=list, max_length=MAX_REFMODS)
    model: str | None = None  # a key of workflows.H3_MODELS; None = the server default
    sampler: str | None = None  # a key of workflows.H3_SAMPLERS; None = the server default
    motion_lora: float = 0.0

    @model_validator(mode="after")
    def _unique_refmods(self) -> H3Params:
        names = [ref.name for ref in self.refmods]
        if len(set(names)) != len(names):
            raise ValueError("refmods must be unique; use copies to repeat a refmod")
        return self


class PostRequest(BaseModel):
    upscale: float = Field(1.0, ge=1, le=4)
    interpolate: int = Field(3, ge=1, le=6)


class JobCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: JobKind
    prompt: str = ""  # empty: skip the LLM (see Worker._enhance)
    variants: Literal[1, 2] = 1  # images: separate prompt + render each; video: must be 1
    enhance: bool = True
    llm_temperature: float | None = Field(None, gt=0, le=2)  # enhancement creativity; None = server default
    image: ImageParams = Field(default_factory=ImageParams)
    video: VideoParams = Field(default_factory=VideoParams)
    h3: H3Params = Field(default_factory=H3Params)
    source_asset_id: str | None = None  # I2VA / edit first frame (image, or a video with a poster)
    use_source_context: bool = True  # pass the source's enhanced prompt to the LLM
    parent_id: str | None = None  # remix lineage
    reuse_enhanced_prompt: str | None = None  # remix: skip LLM, render this exact prompt
    post_of: str | None = None  # video asset to upscale / frame-interpolate (video.upscale / interpolate) instead of generating

    @model_validator(mode="after")
    def _check(self) -> JobCreate:
        if self.kind is JobKind.image and self.h3.refmods:
            if not self.prompt.strip():
                raise ValueError("a reference character needs a prompt")
            if any(ref.strength != 1 for ref in self.h3.refmods):
                raise ValueError("image character reference strength must be 1")
        if self.kind is not JobKind.video and self.h3.motion_lora != 0:
            raise ValueError("motion_lora is only available for video jobs")
        if self.post_of:
            if self.kind is not JobKind.video or self.variants != 1:
                raise ValueError("post_of requires a single video job")
            if self.video.interpolate <= 1 and self.video.upscale <= 1:
                raise ValueError("post-processing needs upscale > 1 or interpolate > 1")
            self.enhance, self.source_asset_id = False, None
            return self
        if self.kind is JobKind.video and self.variants != 1:
            raise ValueError("video jobs support variants=1 only")
        if self.kind is JobKind.image and self.source_asset_id:
            raise ValueError("source_asset_id is only valid for video and edit jobs")
        if self.kind is JobKind.edit:
            if not self.source_asset_id:
                raise ValueError("edit jobs require source_asset_id")
            if not self.prompt.strip():
                raise ValueError("edit jobs require a prompt")
            self.enhance = False  # the edit instruction goes to the model verbatim
        return self


class Render(BaseModel):
    """One enhance+render unit. A job owns `variants` of them."""

    index: int
    seed: int
    llm_seed: int
    enhanced_prompt: str | None = None
    enhance_attempts: int = 0
    asset_ids: list[str] = []


class Job(BaseModel):
    id: str
    request_version: int = 1  # stored jobs predating versioning must not be executed
    status: JobStatus
    stage: Stage = Stage.queued
    request: JobCreate
    renders: list[Render] = []
    progress: float = 0.0  # 0..1 overall
    error: str | None = None
    created_at: datetime
    finished_at: datetime | None = None


class AssetMeta(BaseModel):
    id: str
    kind: JobKind
    created_at: datetime
    job_id: str
    parent_id: str | None = None
    source_asset_id: str | None = None
    user_prompt: str
    enhanced_prompt: str
    enhance_enabled: bool
    rating: Literal[-1, 0, 1] = 0  # dislike / none / like
    tags: list[str] = []
    system_prompt_hash: str | None = None
    llm: dict = {}  # model, temperature, seed, attempts
    workflow: dict = {}  # file, sha256
    params: dict = {}  # seed, resolution, duration, frames, fps, mode, refmods
    timings: dict = {}
    file: str  # media filename
    thumbnail: str | None = None


class TagsBody(BaseModel):
    tags: list[str] = Field(max_length=MAX_TAGS)


class TagBody(BaseModel):
    tag: str


class RenameTagBody(BaseModel):
    old: str
    new: str


class AssetNode(AssetMeta):
    """An asset with everything derived from it nested underneath (videos, later edits)."""

    children: list[AssetNode] = []
    activity: datetime | None = None  # roots only: newest created_at in the whole tree (the paging cursor)


class RefmodMemberInfo(BaseModel):
    """One concept inside a RefMod bundle (identity, voice, pose_motion, …)."""
    concept_type: str = "generic"
    description: str = ""


class RefmodInfo(BaseModel):
    name: str
    has_thumbnail: bool
    # From embedded safetensors metadata on the render host (empty when unread/unavailable).
    members: list[RefmodMemberInfo] = Field(default_factory=list)


class ModelOption(BaseModel):
    id: str
    label: str
    note: str
    available: bool
    reason: str | None = None  # why it cannot be chosen right now


class Capabilities(BaseModel):
    llm_ok: bool
    comfy_ok: bool
    max_refmods: int = MAX_REFMODS
    max_variants_image: int = 2
    max_variants_video: int = 1
    video_max_megapixels: float
    video_max_duration: float
    aspect_ratios: list[str] = []
    refmods: list[RefmodInfo] = []
    # selectable models and the server's default for each (used when a request leaves its choice empty)
    h3_models: list[ModelOption] = []
    h3_samplers: list[ModelOption] = []
    image_models: list[ModelOption] = []
    moss_models: list[ModelOption] = []
    h3_model: str = "motiontie"
    h3_sampler: str = "default"
    image_model: str = "moss"
    moss_model: str | None = None  # default Moss checkpoint when image_model is moss
    setup_profile: Literal["sfw", "nsfw"] = "sfw"
    motion_loras: list[ModelOption] = []
    low_vram: bool = False  # from the render host when it can be asked; otherwise this process's launch option


# --- SSE events (GET /api/jobs/{id}/events) ---
class EventName(StrEnum):
    status = "status"
    enhance_delta = "enhance.delta"
    enhance_done = "enhance.done"
    progress = "progress"
    preview = "preview"
    result = "result"
    error = "error"


class RatingBody(BaseModel):
    rating: Literal[-1, 0, 1]


class ReelRequest(BaseModel):
    limit: int = Field(20, ge=1, le=100)
    rating: Literal[-1, 0, 1] | None = None
    tag: str | None = None
    character: str | None = None
    exclude: list[str] = Field(default_factory=list)
    avoid_first: str | None = None


class DeleteBody(BaseModel):
    ids: list[str] = Field(max_length=500)
    dry_run: bool = False
    confirmed_liked_ids: list[str] = Field(default_factory=list)


class DeleteResult(BaseModel):
    count: int
    liked_ids: list[str]
