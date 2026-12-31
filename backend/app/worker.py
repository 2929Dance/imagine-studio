"""Single-consumer FIFO worker: enhance -> render -> save, one ComfyUI prompt at a time."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import logging
import os
import secrets
import time
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime

from . import enhance as en
from . import metadata as md
from . import workflows as wf
from .comfy import ComfyClient, ComfyError
from .config import Settings
from .db import Database
from .events import EventBus
from .installer import saved_profile
from .llm import LlmClient
from .render_info import RenderInfoClient
from .tagging import auto_tag
from .schemas import REQUEST_VERSION, clean_tags, AssetMeta, H3Mode, Job, JobKind, JobStatus, Render, Stage

log = logging.getLogger("worker")

SAMPLER_NODES = {"18:7", "5504"}  # Moss KSampler, H3 SamplerCustomAdvanced
# Share of one render's progress bar per stage.
ENHANCE_SHARE, SAMPLE_SHARE = 0.1, 0.8
H3_FPS = 24
OUTPUT_KEYS = ("images", "videos", "gifs", "video")
MAX_CONTEXT_EDITS = 6  # how many of the latest edits of an image are passed along as context


class _Cancelled(Exception):
    pass


@dataclass
class Deps:
    settings: Settings
    db: Database
    bus: EventBus
    comfy: ComfyClient
    llm: LlmClient
    render_info: RenderInfoClient


async def source_image_resources(db, anchor_id: str | None, settings: Settings) -> list:
    """Resources for the first image behind a video, if one exists."""
    seen = set()
    asset = await db.get_asset(anchor_id) if anchor_id else None
    while asset is not None and asset.kind is JobKind.video and asset.source_asset_id and asset.id not in seen:
        seen.add(asset.id)
        asset = await db.get_asset(asset.source_asset_id)
    if asset is None or asset.kind is JobKind.video:
        return []
    if asset.params.get("image_model") == "h3still" or asset.params.get("edit_model") == "h3still":
        resources = wf.h3_resources(asset.params.get("h3_model", settings.h3_model))
        names = [ref["name"] for ref in asset.params.get("refmods", []) if isinstance(ref, dict) and isinstance(ref.get("name"), str)]
        return wf.with_refmod_resources(resources, names)
    return list(md.IMAGE_RESOURCES)


def _workflow(settings: Settings, name: str) -> tuple[dict, dict]:
    path = settings.workflows_dir / name
    return wf.load(path), {"file": name, "sha256": hashlib.sha256(path.read_bytes()).hexdigest()[:16]}


def _video_size(data: bytes) -> tuple[int, int]:
    import io

    import av

    with av.open(io.BytesIO(data)) as c:
        v = c.streams.video[0]
        return v.width, v.height


class Worker:
    def __init__(self, deps: Deps):
        self.d = deps
        self._wake = asyncio.Event()
        self._task: asyncio.Task | None = None
        self._cancel: set[str] = set()
        self._prep_task: asyncio.Task | None = None
        self.current: str | None = None
        self._rendering = False
        self._prep: tuple[Job, asyncio.Task] | None = None
        self._probe: asyncio.Task | None = None
        self._flows = {
            JobKind.image: _workflow(deps.settings, "moss_image_api.json"),
            JobKind.video: _workflow(deps.settings, "h3_refmod_api.json"),
        }

    # ---- lifecycle
    @property
    def busy(self) -> bool:
        return self.current is not None or self._prep is not None or self._probe is not None

    def start(self) -> None:
        self._task = asyncio.create_task(self._loop())

    async def stop(self) -> None:
        if self._prep:
            self._prep[1].cancel()
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass

    def wake(self) -> None:
        self._wake.set()
        self._maybe_prefetch()

    async def cancel(self, job: Job) -> bool:
        """Cancel a queued or running job. Returns False if it already finished."""
        if job.status is JobStatus.queued:
            if self._prep and self._prep[0].id == job.id:
                self._prep[1].cancel()
                self._prep = None
            await self._finish(job, JobStatus.cancelled)
            return True
        if job.status is JobStatus.running and self.current == job.id:
            self._cancel.add(job.id)
            if self._prep_task and not self._prep_task.done():
                self._prep_task.cancel()  # drops the LLM stream, so llama-server stops generating
            await self.d.comfy.interrupt()
            return True
        return False

    async def _loop(self) -> None:
        while True:
            self._wake.clear()
            if self._probe:
                await self._probe
            prep, self._prep = self._prep, None
            if prep:
                job, task = prep
                fresh = await self.d.db.get_job(job.id)
                if fresh is None or fresh.status is not JobStatus.queued:  # cancelled meanwhile
                    task.cancel()
                    continue
            else:
                job, task = await self.d.db.next_queued(), None
            if job is None:
                await self._wake.wait()
                continue
            await self._run(job, task)

    # ---- helpers
    def _emit(self, job: Job, name: str, data: dict) -> None:
        self.d.bus.publish(job.id, name, data)

    async def _status(self, job: Job, *, stage: Stage | None = None, progress: float | None = None) -> None:
        if stage is not None:
            job.stage = stage
        if progress is not None:
            job.progress = progress
        await self.d.db.save_job(job)
        payload = {"id": job.id, "status": job.status.value, "stage": job.stage.value, "progress": job.progress, "error": job.error}
        self._emit(job, "status", payload)
        self.d.bus.publish_global("job", payload)

    async def _finish(self, job: Job, status: JobStatus, error: str | None = None) -> None:
        job.status, job.error = status, error
        job.finished_at = datetime.now(UTC)
        if status is JobStatus.done:
            job.progress = 1.0
        await self._status(job)

    def _check_cancel(self, job: Job) -> None:
        if job.id in self._cancel:
            raise _Cancelled

    # ---- job execution
    async def _run(self, job: Job, prep: asyncio.Task | None = None) -> None:
        self.current = job.id
        try:
            await self._process(job, prep)
            self._emit(job, "result", {"asset_ids": [a for r in job.renders for a in r.asset_ids]})
            await self._finish(job, JobStatus.done)
        except _Cancelled:
            await self._finish(job, JobStatus.cancelled)
        except ComfyError as e:
            if job.id in self._cancel:
                await self._finish(job, JobStatus.cancelled)
            else:
                await self._fail(job, str(e))
        except Exception as e:  # noqa: BLE001 - any failure must end the job, not kill the worker
            log.exception("job %s failed", job.id)
            await self._fail(job, f"{type(e).__name__}: {e}")
        finally:
            self.current = None
            self._rendering = False
            self._cancel.discard(job.id)

    async def _fail(self, job: Job, message: str) -> None:
        self._emit(job, "error", {"message": message})
        await self._finish(job, JobStatus.failed, message)

    def _low_vram(self) -> bool:
        return self.d.render_info.low_vram(self.d.settings.low_vram)

    async def _process(self, job: Job, prep: asyncio.Task | None = None) -> None:
        await self.d.render_info.refresh()
        req = job.request
        if job.request_version != REQUEST_VERSION:
            if prep:
                prep.cancel()
            raise ValueError("This queued job uses an unsupported request version; submit a new job.")
        if req.post_of:
            return await self._process_post(job)
        job.status = JobStatus.running
        # prompts may already have been enhanced while the previous job was rendering
        ctx_task = prep or asyncio.create_task(self._prepare(job))
        self._prep_task = ctx_task
        try:
            ctx = await ctx_task
        except asyncio.CancelledError:
            if job.id in self._cancel:  # cancelled while the LLM was writing prompts
                raise _Cancelled from None
            raise
        finally:
            self._prep_task = None
        await self._status(job)
        await self._release_llm_for_render()
        self._rendering = True
        self._maybe_prefetch()
        n = len(job.renders)
        try:
            for r, info in zip(job.renders, ctx["enhanced"]):
                self._check_cancel(job)
                await self._release_llm_for_render()
                await self._render(job, r, ctx["first_frame"], {**info, "anchor_id": ctx["anchor_id"]}, n)
        finally:
            # Unload after the job so the next enhance (or a later auto-tag) gets a clear GPU.
            await self._release_comfy_for_llm()

    @staticmethod
    def _prefetchable(job: Job) -> bool:
        req = job.request
        return (job.request_version == REQUEST_VERSION and not req.post_of and req.kind is not JobKind.edit and req.enhance and not req.reuse_enhanced_prompt
                and bool(req.prompt.strip()))

    def _maybe_prefetch(self) -> None:
        """While a job renders on ComfyUI, enhance the next queued job's prompts on the LLM."""
        if self._low_vram():
            return  # Low VRAM mode keeps the LLM unloaded during ComfyUI; no enhance∥render overlap.
        if self._rendering and self._prep is None and self._probe is None:
            self._probe = asyncio.create_task(self._start_prefetch())

    async def _release_llm_for_render(self) -> None:
        """In Low VRAM mode, wait until llama-server has slept (unloaded) before ComfyUI work."""
        if not self._low_vram():
            return
        await self.d.llm.wait_until_sleeping()

    async def _release_comfy_for_llm(self) -> None:
        """In Low VRAM mode, unload ComfyUI models and wait until VRAM actually frees."""
        if not self._low_vram():
            return
        try:
            ok = await self.d.comfy.free_memory(wait=True)
            if not ok:
                # One retry — the first /api/free can be ignored if the prompt worker was busy.
                log.warning("ComfyUI unload did not free VRAM; retrying /api/free")
                await self.d.comfy.free_memory(wait=True)
        except Exception:
            log.warning("ComfyUI free_memory failed", exc_info=True)

    async def _start_prefetch(self) -> None:
        try:
            job = await self.d.db.next_queued()
            if job and self._prefetchable(job):
                self._prep = (job, asyncio.create_task(self._prepare(job)))
        except Exception:  # noqa: BLE001 - prefetching is an optimisation only
            log.exception("prefetch failed")
        finally:
            self._probe = None

    async def _prepare(self, job: Job) -> dict:
        """Resolve the first frame and enhance every prompt (LLM only; no ComfyUI render)."""
        req = job.request
        is_video = req.kind is JobKind.video
        params = req.video if is_video else req.image
        job.renders = [
            Render(
                index=i,
                seed=(params.seed + i) if params.seed is not None else secrets.randbelow(2**32),
                llm_seed=secrets.randbelow(2**31),
            )
            for i in range(req.variants)
        ]
        await self._status(job, stage=Stage.enhancing, progress=0.0)

        first_frame: str | None = None
        source_prompt: str | None = None
        anchor_id: str | None = None
        if req.source_asset_id:
            src = await self.d.db.get_asset(req.source_asset_id)
            if src is None:
                raise ValueError("source asset not found")
            # a video's first frame is that of its source: walk up to the original image if there is one
            frame_src = src
            while frame_src.kind is JobKind.video and frame_src.source_asset_id:
                parent = await self.d.db.get_asset(frame_src.source_asset_id)
                if parent is None:
                    break
                frame_src = parent
            frame = frame_src.thumbnail if frame_src.kind is JobKind.video and frame_src.thumbnail else frame_src.file
            anchor_id = frame_src.id  # derived videos hang off the original, not off another video
            data = (self.d.settings.media_dir / frame).read_bytes()
            first_frame = await self.d.comfy.upload_image(f"{job.id}.png", data)
            if req.use_source_context:
                source_prompt = await self._context_prompt(frame_src) if frame_src.kind is not JobKind.video else src.user_prompt

        n = len(job.renders)
        enhanced = []
        for r in job.renders:
            self._check_cancel(job)
            enhanced.append(await self._enhance(job, r, n, first_frame, source_prompt))
        # Tag while the LLM is still warm — before ComfyUI render — so Low VRAM does not need a second wake.
        for r, info in zip(job.renders, enhanced):
            self._check_cancel(job)
            info["auto_tags"] = await self._auto_tags(r.enhanced_prompt)
        return {"first_frame": first_frame, "anchor_id": anchor_id, "enhanced": enhanced}

    async def _context_prompt(self, image) -> str:
        """What the first-frame image shows, for the LLM: the prompt of the image it was edited from, then the edits made to
        it in order. The LLM merges them itself (later edits win) as part of the enhancement, so no extra pass is needed;
        only the last few edits are kept because the small model copes badly with a long context."""
        edits: list[str] = []
        node = image
        while node.source_asset_id and node.params.get("op") == "edit" and len(edits) < MAX_CONTEXT_EDITS:
            parent = await self.d.db.get_asset(node.source_asset_id)
            if parent is None or parent.kind is JobKind.video:
                break
            edits.append(node.enhanced_prompt)
            node = parent
        if not edits:
            return image.enhanced_prompt
        steps = "\n".join(f"{i}. {text}" for i, text in enumerate(reversed(edits), 1))
        return f"{node.enhanced_prompt}\n\nThen edited, in this order (later edits override earlier details):\n{steps}"

    def _progress(self, job: Job, r: Render, base: float, share: float, frac: float, **extra) -> None:
        job.progress = base + share * frac
        self._emit(job, "progress", {"render": r.index, "stage": job.stage.value, "pct": round(job.progress, 4), **extra})
        self.d.bus.publish_global("progress", {"id": job.id, "stage": job.stage.value, "pct": round(job.progress, 4)})

    async def _enhance(self, job: Job, r: Render, n: int, first_frame: str | None, source_prompt: str | None) -> dict:
        s, req = self.d.settings, job.request
        is_video = req.kind is JobKind.video
        mode = H3Mode.I2VA if first_frame else H3Mode.T2VA
        subject_hints: dict[str, str] = {}
        subject_refs: list = []
        if req.h3.refmods:
            # pose_motion → inline prompt text; identity/voice → subject hints / character framing.
            # On web-only hosts, concept_type/description come from the render-info inventory.
            need_meta = s.h3_refmod_hints and req.enhance and req.kind is not JobKind.edit
            inventory = (self.d.render_info.reported.refmods if self.d.render_info.reported else None)
            prompt, subject_hints, subject_refs = en.prepare_refmod_prompt(
                s.refmod_dir, req.prompt, req.h3.refmods, missing_ok=s.web_only, require_meta=need_meta,
                inventory=inventory,
            )
            if not s.h3_refmod_hints:
                subject_hints = {}
        else:
            prompt = req.prompt
        sys_hash, attempts = None, 0

        job.stage = Stage.enhancing
        self._progress(job, r, 0.0, ENHANCE_SHARE, r.index / n)
        t = time.monotonic()
        if req.reuse_enhanced_prompt:
            r.enhanced_prompt = req.reuse_enhanced_prompt
        elif not prompt.strip() and req.kind is not JobKind.edit and not (req.enhance and source_prompt):
            # empty prompt without enhancement: the source image's prompt is passed through when context was asked for
            text = source_prompt or ""
            r.enhanced_prompt = en.h3_direct(text, mode) if is_video else text
        elif req.enhance and req.kind is not JobKind.edit:
            request = prompt.strip() or (source_prompt or "")
            hints = subject_hints if s.h3_refmod_hints else {}
            if is_video:
                user = en.h3_user_message(request, mode, req.video.duration, subject_refs, source_prompt, hints)
                finalize = lambda text: en.finalize_h3(text, mode)  # noqa: E731
            elif subject_refs:
                user, finalize = en.image_ref_user_message(request, subject_refs, hints), en.finalize_image
            else:
                user, finalize = request, en.finalize_image

            def on_delta(attempt: int, text: str) -> None:
                self._emit(job, "enhance.delta", {"render": r.index, "attempt": attempt, "text": text})

            res = await en.enhance(
                self.d.llm, kind=req.kind.value, user_message=user, seed=r.llm_seed,
                temperature=req.llm_temperature or s.llm_temperature, finalize=finalize, on_delta=on_delta,
            )
            r.enhanced_prompt, r.enhance_attempts, r.llm_seed, sys_hash = res.prompt, res.attempts, res.seed, res.system_hash
            attempts = res.attempts
        else:
            r.enhanced_prompt = prompt
        timings = {"enhance_s": round(time.monotonic() - t, 2)}
        self._emit(job, "enhance.done", {"render": r.index, "prompt": r.enhanced_prompt})
        self._progress(job, r, 0.0, ENHANCE_SHARE, (r.index + 1) / n)
        return {"timings": timings, "sys_hash": sys_hash, "attempts": attempts, "mode": mode}

    async def _render(self, job: Job, r: Render, first_frame: str | None, info: dict, n: int) -> None:
        timings = info["timings"]
        rest = 1 - ENHANCE_SHARE
        share = rest / n
        base = ENHANCE_SHARE + r.index * share
        sample = SAMPLE_SHARE / rest

        # --- render
        job.stage = Stage.rendering
        await self._status(job)
        self._progress(job, r, base, share, 0.0)
        v = job.request.video
        post = job.request.kind is JobKind.video and (v.upscale > 1 or v.interpolate > 1)
        # a request may choose its models; an empty choice means the server default
        h3 = job.request.h3
        info["h3_model"], info["h3_sampler"] = h3.model or self.d.settings.h3_model, h3.sampler or self.d.settings.h3_sampler
        info["h3_still"] = job.request.kind is JobKind.edit or (
            job.request.kind is JobKind.image and (bool(h3.refmods) or (job.request.image.model or self.d.settings.image_model) == "h3still"))
        if job.request.kind is JobKind.video or info["h3_still"]:
            try:
                wf.h3_spec(info["h3_model"])
            except ValueError as exc:
                known = list(wf.H3_MODELS)
                inventory = self.d.render_info.reported
                if inventory is not None:
                    known = list(dict.fromkeys([*known, *inventory.h3_unets]))
                raise ValueError(
                    f"H3 model {info['h3_model']} is no longer available; "
                    f"resubmit with one of: {', '.join(known)}"
                ) from exc
        graph = await self._graph(job, r, first_frame, info)
        t = time.monotonic()
        outputs = await self._exec(job, r, graph, base, share, sample, 0.0, 0.35 if post else 1.0, None)
        if post:
            raw = await self._fetch_output(outputs, wf.H_SAVE_VIDEO)
            if raw is None:
                raise ComfyError("workflow produced no output file")
            raw_path = self.d.settings.media_dir / f"{job.id}.{r.index}.raw.mp4"
            raw_path.parent.mkdir(parents=True, exist_ok=True)
            raw_path.write_bytes(raw[0])
            try:
                info["h3_graph"] = md.mp4_info(raw_path)[1]
            except Exception:
                log.exception("could not read the generation graph")
            finally:
                raw_path.unlink(missing_ok=True)
            # show the finished low-res / low-fps clip while it is being upscaled
            self._emit(job, "preview", {
                "render": r.index, "mime": "video/mp4", "step": None, "total": None, "final": True,
                "data": base64.b64encode(raw[0]).decode("ascii"),
            })
            outputs[wf.H_SAVE_VIDEO] = await self._postprocess(job, r, raw[0], H3_FPS, base, share, sample, 0.35, previews=False)
        timings["render_s"] = round(time.monotonic() - t, 2)

        # --- save (tags were computed before render; do not wake the LLM here)
        job.stage = Stage.saving
        self._progress(job, r, base, share, sample)
        await self._save_assets(job, r, outputs, timings, info)
        self._progress(job, r, base, share, 1.0)

    async def _postprocess(self, job: Job, r: Render, video: bytes, fps: float, base, share, sample, lo, previews: bool = True) -> dict:
        """Upscale / interpolate a finished video in ComfyUI; returns the output entry of its save node."""
        s, v = self.d.settings, job.request.video
        name = await self.d.comfy.upload_image(f"{job.id}-{r.index}.mp4", video, "video/mp4")
        pg = wf.build_post(
            video=name, fps=fps, upscale=v.upscale, size=_video_size(video), interpolate=v.interpolate,
            prefix=wf.sanitize_prefix(f"imagine/{job.id}/{r.index}-post"), interp_model=s.interp_model,
        )
        wf.assert_valid(pg)
        self._check_cancel(job)
        return (await self._exec(job, r, pg, base, share, sample, lo, 1.0, wf.P_WEIGHTS, previews))[wf.P_SAVE]

    async def _process_post(self, job: Job) -> None:
        """Post-process an existing video asset into a new one (no LLM, no generation)."""
        req = job.request
        src = await self.d.db.get_asset(req.post_of)
        if src is None or src.kind is not JobKind.video:
            raise ValueError("source video not found")
        path = self.d.settings.media_dir / src.file
        r = Render(index=0, seed=src.params.get("seed", 0), llm_seed=(src.llm or {}).get("seed", 0), enhanced_prompt=src.enhanced_prompt)
        job.status, job.renders = JobStatus.running, [r]
        job.stage = Stage.rendering
        await self._status(job, progress=0.0)
        fps = src.params.get("fps", H3_FPS)
        try:
            graph = md.mp4_info(path)[1]
        except Exception:
            graph = None
        thumb = None
        if src.thumbnail:
            thumb = ((self.d.settings.media_dir / src.thumbnail).read_bytes(), src.thumbnail.rsplit(".", 1)[-1])
        auto_tags = await self._auto_tags(src.enhanced_prompt)
        t = time.monotonic()
        try:
            out = await self._postprocess(job, r, path.read_bytes(), fps, 0.0, 1.0, 0.9, 0.0)
            job.stage = Stage.saving
            self._progress(job, r, 0.0, 1.0, 0.9)
            info = {
                "timings": {**src.timings, "post_s": round(time.monotonic() - t, 2)}, "sys_hash": src.system_prompt_hash,
                "attempts": (src.llm or {}).get("attempts", 0), "mode": H3Mode(src.params.get("mode", "T2VA")),
                "anchor_id": src.id, "h3_graph": graph, "base_fps": fps, "thumb": thumb,
                "prev": (src.params.get("upscale", 1), src.params.get("interpolate", 1)),
                "h3_model": src.params.get("h3_model"),
                "h3_sampler": src.params.get("h3_sampler"),
                "motion_lora": src.params.get("motion_lora", 0),
                "workflow": {"file": "post (RTX VSR + RIFE)"},
                "auto_tags": auto_tags,
            }
            await self._save_assets(job, r, {wf.H_SAVE_VIDEO: out}, info["timings"], info)
        finally:
            await self._release_comfy_for_llm()

    def _model_path_sep(self) -> str:
        """Render-host separator for nested Comfy model names; local os.sep when the report is missing."""
        fallback = "/" if self.d.settings.web_only else os.sep
        return self.d.render_info.model_path_sep(fallback)

    async def _exec(self, job, r: Render, graph: dict, base, share, sample, lo, hi, weights, previews: bool = True) -> dict:
        """Run one ComfyUI graph, mapping its sampler progress onto [lo, hi] of the render's sampling share."""
        outputs: dict = {}
        async for ev in self.d.comfy.run(graph, model_path_sep=self._model_path_sep()):
            kind = ev["type"]
            if kind == "progress":
                if weights is None:
                    f = ev["value"] / ev["max"] if ev["node"] in SAMPLER_NODES else 0
                else:
                    off, w = weights.get(ev["node"], (0.0, 0.0))
                    f = off + w * ev["value"] / ev["max"]
                frac = sample * (lo + (hi - lo) * f)
                self._progress(job, r, base, share, frac, node=ev["node"], step=ev["value"], total=ev["max"])
            elif kind == "preview" and previews and job.id not in self._cancel:
                self._emit(job, "preview", {
                    "render": r.index, "mime": ev["mime"], "step": ev.get("step"), "total": ev.get("total"),
                    "data": base64.b64encode(ev["data"]).decode("ascii"),
                })
            elif kind == "done":
                outputs = ev["outputs"]
        return outputs

    async def _spark_class(self) -> str | None:
        """The Spark-H3 node class ComfyUI has loaded, if setup installed one for this GPU."""
        for name in wf.SPARK_CLASSES:
            if await self.d.comfy.has_node(name):
                return name
        return None

    async def _graph(self, job: Job, r: Render, first_frame: str | None, info: dict) -> dict:
        req = job.request
        prefix = wf.sanitize_prefix(f"imagine/{job.id}/{r.index}")
        profile = saved_profile(self.d.settings.data_dir / "setup.json")
        if self.d.settings.web_only and profile is None:
            profile = "sfw"
        inventory = self.d.render_info.reported
        unet = wf.moss_model(
            self.d.settings.models_dir, profile, remote=self.d.settings.web_only,
            present=None if inventory is None else inventory.moss_unets,
            preferred=req.image.moss_model if req.kind is JobKind.image else None,
        )
        subject_hints = None
        include_hint = bool(self.d.settings.h3_refmod_hints and req.h3.refmods)
        if include_hint:
            active = [r for r in req.h3.refmods if r.strength > 0]
            # Multi-refmod static hints must read every file (same failure mode as before).
            members = en.refmod_members(
                self.d.settings.refmod_dir, req.h3.refmods,
                missing_ok=self.d.settings.web_only, soft=len(active) <= 1,
            )
            inventory = self.d.render_info.reported.refmods if self.d.render_info.reported else None
            for name, parts in en.members_from_inventory(inventory).items():
                members.setdefault(name, parts)
            parsed = en.subject_refmod_hints(members)
            motion_only = {
                name for name, parts in members.items()
                if parts and all(ctype in en.MOTION_CONCEPT_TYPES for ctype, _ in parts)
            }
            # Readable identity/voice → static subject block when multiple (or mixed with motion).
            # Unreadable stubs / single identity → Comfy loader hint (legacy RegexReplace path).
            if parsed and (len(active) > 1 or motion_only):
                subject_hints = parsed
                include_hint = bool(parsed)
            elif not parsed and motion_only and {r.name for r in active} <= motion_only:
                include_hint = False  # pose_motion already folded into the prompt text
        spark = await self._spark_class() if (req.kind is JobKind.video or info.get("h3_still")
                                              or req.kind is JobKind.edit) else None
        if req.kind is JobKind.edit:  # an edit by H3: the source is <Picture 1>
            g = wf.build_h3_edit(self._flows[JobKind.video][0], instruction=r.enhanced_prompt, seed=r.seed, prefix=prefix,
                                 megapixels=req.image.megapixels, source=first_frame, steps=req.h3.steps, refmods=req.h3.refmods,
                                 include_refmod_hint=include_hint, refmod_hints=subject_hints,
                                 model=info["h3_model"], sampler=info["h3_sampler"],
                                 evict_text_encoder=self.d.settings.h3_evict_text_encoder, spark=spark)
        elif info["h3_still"]:
            g = wf.build_h3_still(self._flows[JobKind.video][0], prompt=r.enhanced_prompt, seed=r.seed, prefix=prefix,
                                  aspect_ratio=req.image.aspect_ratio, megapixels=req.image.megapixels, steps=req.h3.steps,
                                  refmods=req.h3.refmods, include_refmod_hint=include_hint, refmod_hints=subject_hints,
                                  model=info["h3_model"], sampler=info["h3_sampler"],
                                  evict_text_encoder=self.d.settings.h3_evict_text_encoder, spark=spark)
        elif req.kind is JobKind.image:
            info["moss_unet"] = unet
            g = wf.build_moss(self._flows[JobKind.image][0], prompt=r.enhanced_prompt, seed=r.seed, prefix=prefix,
                              aspect_ratio=req.image.aspect_ratio, megapixels=req.image.megapixels, unet=unet)
        else:
            v = req.video
            g = wf.build_h3(self._flows[JobKind.video][0], prompt=r.enhanced_prompt, seed=r.seed, prefix=prefix,
                            aspect_ratio=v.aspect_ratio, megapixels=v.megapixels, duration=v.duration,
                            first_frame=first_frame, refmods=req.h3.refmods, steps=req.h3.steps,
                            include_refmod_hint=include_hint, refmod_hints=subject_hints,
                            model=info["h3_model"], sampler=info["h3_sampler"], motion_lora=req.h3.motion_lora,
                            evict_text_encoder=self.d.settings.h3_evict_text_encoder, spark=spark)
        wf.assert_valid(g)
        return g

    async def _fetch_output(self, outputs: dict, node: str) -> tuple[bytes, str] | None:
        out = outputs.get(node) or {}
        for key in OUTPUT_KEYS:
            if out.get(key):
                f = out[key][0]
                data = await self.d.comfy.fetch(f["filename"], f.get("subfolder", ""), f.get("type", "output"))
                return data, f["filename"].rsplit(".", 1)[-1].lower()
        return None

    async def _auto_tags(self, prompt: str) -> list[str]:
        """Best-effort: tags from the existing vocabulary that fit the prompt. Never fails a render."""
        if not self.d.settings.auto_tag:
            return []
        try:
            vocabulary = [t for t, _ in await self.d.db.tag_counts()]
            return await asyncio.wait_for(auto_tag(self.d.llm, prompt, vocabulary), 180)
        except Exception:
            log.warning("auto-tagging failed", exc_info=True)
            return []

    async def _save_assets(self, job, r: Render, outputs, timings, info: dict) -> None:
        mode: H3Mode = info["mode"]
        sys_hash, attempts, anchor_id, h3_graph = info["sys_hash"], info["attempts"], info["anchor_id"], info.get("h3_graph")
        s, req = self.d.settings, job.request
        is_video = req.kind is JobKind.video
        media = s.media_dir
        media.mkdir(parents=True, exist_ok=True)

        if is_video:
            files = [(await self._fetch_output(outputs, wf.H_SAVE_VIDEO),
                      info.get("thumb") or await self._fetch_output(outputs, wf.H_SAVE_POSTER))]
        else:
            out = outputs.get(wf.M_SAVE, {}).get("images", [])
            files = []
            for f in out:  # batch size is 1, but accept more
                data = await self.d.comfy.fetch(f["filename"], f.get("subfolder", ""), f.get("type", "output"))
                files.append(((data, f["filename"].rsplit(".", 1)[-1].lower()), None))
        if not files or files[0][0] is None:
            raise ComfyError("workflow produced no output file")

        _, wf_info = self._flows[JobKind.video if info.get("h3_still") else req.kind]
        if anchor_id and await self.d.db.get_asset(anchor_id) is None:
            anchor_id = None  # the source was deleted while this job ran; keep the result visible as a root
        wf_info = info.get("workflow", wf_info)
        base_fps = info.get("base_fps", H3_FPS)
        prev_up, prev_ip = info.get("prev", (1, 1))
        names = [x.name for x in req.h3.refmods]
        motion_lora = info.get("motion_lora", req.h3.motion_lora)
        refmod_tags = [en.refmod_label(n) for n in names]
        # Tags are computed in _prepare / _process_post before ComfyUI. Never wake the LLM here.
        auto_tags = list(info.get("auto_tags") or [])
        h3_model = info.get("h3_model", s.h3_model)  # a post-processed copy keeps its source's checkpoint
        video_resources = wf.h3_resources(h3_model)
        video_resources = wf.with_motion_lora_resources(video_resources, motion_lora)
        video_resources = wf.with_refmod_resources(video_resources, names)
        if is_video:
            source_resources = await source_image_resources(self.d.db, anchor_id, s)
            video_resources = source_resources + [resource for resource in video_resources if resource not in source_resources]
        # an H3 Still image was made by the H3 checkpoint, not by Moss
        image_resources = wf.h3_resources(h3_model) if info.get("h3_still") else md.IMAGE_RESOURCES
        if info.get("h3_still"):
            image_resources = wf.with_refmod_resources(image_resources, names)
        for main, thumb in files:
            asset_id = uuid.uuid4().hex[:12]
            data, ext = main
            size = (0, 0)
            if ext == "png" and not is_video and data[:8] == b"\x89PNG\r\n\x1a\n":
                size, graph = md.png_info(data)
                details = md.graph_details(graph or {})
                extra = {"Edit model": "h3still" if req.kind is JobKind.edit else None, "Software": "imagine-studio"}
                text = md.parameters_text(r.enhanced_prompt, req.prompt, seed=r.seed, size=size or None,
                                          details=details, extra=extra, resources=image_resources)
                data = md.embed_png(data, text, md.compat_graph(r.enhanced_prompt, seed=r.seed, size=size or None,
                                                                details=details, resources=image_resources))
            path = media / f"{asset_id}.{ext}"
            path.write_bytes(data)
            if is_video and ext == "mp4":
                v = req.video
                up, ip = prev_up * v.upscale, prev_ip * v.interpolate  # cumulative over earlier post-processing
                try:  # metadata is best-effort; never fail a finished render over it
                    size, graph = md.mp4_info(path)
                    details = md.graph_details(h3_graph or graph or {})  # post-processing changes the file's own graph
                    text = md.parameters_text(r.enhanced_prompt, req.prompt, seed=r.seed, size=size, details=details, extra={
                        "Aspect ratio": v.aspect_ratio, "Megapixels": v.megapixels, "Duration": v.duration,
                        "Motion LoRA": motion_lora or None,
                        "FPS": base_fps * v.interpolate, "Mode": mode.value,
                        "Upscale": f"RTX VSR x{up:g}" if up > 1 else None,
                        "Frame interpolation": f"RIFE x{ip}" if ip > 1 else None,
                        "Refmods": ", ".join(x.name for x in req.h3.refmods) or None, "Software": "imagine-studio",
                    }, resources=video_resources)
                    md.embed_mp4(path, text, md.compat_graph(r.enhanced_prompt, seed=r.seed, size=size, details=details,
                                                             resources=video_resources))
                except Exception:
                    log.exception("video metadata embedding failed")
            thumb_name = None
            if thumb:
                thumb_name = f"{asset_id}.thumb.{thumb[1]}"
                (media / thumb_name).write_bytes(thumb[0])

            p = req.video if is_video else req.image
            aspect = p.aspect_ratio
            if req.kind is JobKind.edit:
                # Edits keep the source picture's shape (GetImageSize); the request's image aspect is unused.
                matched = md.closest_aspect(size[0], size[1], s.aspect_ratios)
                if matched:
                    aspect = matched
                elif anchor_id and (src := await self.d.db.get_asset(anchor_id)):
                    if ar := src.params.get("aspect_ratio"):
                        aspect = ar
            params = {"seed": r.seed, "aspect_ratio": aspect, "megapixels": p.megapixels}
            if not is_video and req.kind is not JobKind.edit:
                params["image_model"] = "h3still" if info.get("h3_still") else "moss"
                if params["image_model"] == "moss":
                    if moss_unet := info.get("moss_unet"):
                        params["moss_model"] = moss_unet
            if is_video:
                params.update(
                    duration=p.duration, fps=base_fps * p.interpolate, frames=wf.h3_frame_count(p.duration, H3_FPS), mode=mode.value,
                    upscale=prev_up * p.upscale, interpolate=prev_ip * p.interpolate,
                    motion_lora=motion_lora,
                )
            if is_video or info.get("h3_still"):
                params.update(h3_model=h3_model, h3_sampler=info.get("h3_sampler", s.h3_sampler), steps=req.h3.steps,
                              refmods=[x.model_dump() for x in req.h3.refmods])
            if req.kind is JobKind.edit:
                params["op"] = "edit"
                params["edit_model"] = "h3still"
            meta = AssetMeta(
                id=asset_id, kind=JobKind.video if is_video else JobKind.image, created_at=datetime.now(UTC), job_id=job.id,
                parent_id=req.parent_id, source_asset_id=anchor_id,
                user_prompt=req.prompt, enhanced_prompt=r.enhanced_prompt, enhance_enabled=req.enhance,
                system_prompt_hash=sys_hash,
                llm={"temperature": req.llm_temperature or s.llm_temperature, "seed": r.llm_seed, "attempts": attempts},
                workflow=wf_info, params=params, timings=timings, file=f"{asset_id}.{ext}", thumbnail=thumb_name,
            )
            async with self.d.db.metadata_lock:
                current = {t for t, _ in await self.d.db.tag_counts()}
                meta.tags = clean_tags([*refmod_tags, *(t for t in auto_tags if t in current)])
                (media / f"{asset_id}.json").write_text(meta.model_dump_json(indent=2), encoding="utf8")
                await self.d.db.insert_asset(meta)
            r.asset_ids.append(asset_id)
            self.d.bus.publish_global("asset", meta.model_dump(mode="json"))
