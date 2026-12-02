from __future__ import annotations

import asyncio
import base64
import json
import logging
import mimetypes
import re
import shutil
import tempfile
import uuid
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel
from sse_starlette.sse import EventSourceResponse
from starlette.background import BackgroundTask

from . import metadata as md
from . import workflows as wf
from .comfy import ComfyClient
from .config import Settings
from .db import Database
from .events import TERMINAL, EventBus
from .lineage import DeletePlan, plan_delete
from . import choices
from .installer import Installer, Profile, SetupStatus
from .llm import LlmClient
from .tagging import auto_tag
from .thumbnails import gallery_thumbnail
from .schemas import (
    AssetMeta, AssetNode, Capabilities, DeleteBody, DeleteResult, ImageParams, Job, JobCreate, JobKind, JobStatus, PostRequest,
    RatingBody, RefmodInfo, RefmodRef, TagsBody, clean_tags,
    VideoParams,
)
from .worker import Deps, Worker, source_image_resources


class SetupStart(BaseModel):
    profile: Profile
    civitai_token: str | None = None


def create_app(settings: Settings | None = None, comfy=None, llm=None, installer: Installer | None = None) -> FastAPI:
    settings = settings or Settings()
    thumbnail_slots = asyncio.Semaphore(3)
    thumbnail_dir = settings.data_dir / "gallery_thumbnails"

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        db = Database(settings.db_path)
        await db.init()
        await db.fail_running("interrupted by server restart")
        settings.media_dir.mkdir(parents=True, exist_ok=True)
        deps = Deps(settings, db, EventBus(), comfy or ComfyClient(settings.comfy_url), llm or LlmClient(settings.llm_url))
        worker = Worker(deps)
        app.state.deps, app.state.worker = deps, worker
        worker.start()
        worker.wake()  # pick up jobs queued before a restart
        yield
        await worker.stop()
        await deps.comfy.aclose()
        await deps.llm.aclose()
        await db.close()

    app = FastAPI(title="Imagine Studio", version="0.1.0", lifespan=lifespan)
    app.add_middleware(CORSMiddleware, allow_origins=settings.cors_origins, allow_methods=["*"], allow_headers=["*"])

    def deps(request: Request) -> Deps:
        return request.app.state.deps

    def refmod_names() -> list[str]:
        return sorted(p.stem for p in settings.refmod_dir.glob("*.safetensors"))

    # ------------------------------------------------------------ capabilities
    @app.get("/api/capabilities", response_model=Capabilities)
    async def capabilities(request: Request):
        d = deps(request)
        return Capabilities(
            llm_ok=await d.llm.ok(),
            comfy_ok=await d.comfy.ok(),
            video_max_megapixels=settings.video_max_megapixels,
            video_max_duration=settings.video_max_duration,
            aspect_ratios=settings.aspect_ratios,
            refmods=[RefmodInfo(name=n, has_thumbnail=(settings.refmod_dir / f"{n}.png").exists()) for n in refmod_names()],
            h3_models=await choices.options(settings, d.comfy, "h3_model"),
            h3_samplers=await choices.options(settings, d.comfy, "h3_sampler"),
            image_models=await choices.options(settings, d.comfy, "image_model"),
            edit_models=await choices.options(settings, d.comfy, "edit_model"),
            ref_models=await choices.options(settings, d.comfy, "ref_model"),
            h3_model=settings.h3_model, h3_sampler=settings.h3_sampler, image_model=settings.image_model,
            edit_model="h3still", ref_model="h3still",
        )

    # ------------------------------------------------------------ model setup
    inst = installer or Installer(settings)

    @app.get("/api/setup", response_model=SetupStatus)
    async def setup_status(profile: Profile | None = None):
        return inst.status(profile)

    @app.post("/api/setup/download", response_model=SetupStatus, status_code=202)
    async def setup_download(body: SetupStart):
        try:
            inst.start(body.profile, body.civitai_token)
        except RuntimeError as e:
            raise HTTPException(409, str(e))
        return inst.status(body.profile)

    @app.post("/api/setup/cancel", response_model=SetupStatus)
    async def setup_cancel():
        await inst.cancel()
        return inst.status()

    @app.get("/api/refmods/{name}/thumbnail")
    async def refmod_thumbnail(name: str):
        if name not in refmod_names() or not (settings.refmod_dir / f"{name}.png").exists():
            raise HTTPException(404, "no such refmod thumbnail")
        return FileResponse(settings.refmod_dir / f"{name}.png")

    # ------------------------------------------------------------ jobs
    @app.post("/api/jobs", response_model=Job, status_code=202)
    async def create_job(req: JobCreate, request: Request):
        d = deps(request)
        wanted = []  # (field, the request's choice): each must be usable right now, the server default stands in for an empty one
        if req.kind is JobKind.video and not req.post_of:
            v = req.video
            if v.megapixels > settings.video_max_megapixels + 1e-6:
                raise HTTPException(422, f"video megapixels exceed the limit of {settings.video_max_megapixels}")
            if v.duration > settings.video_max_duration + 1e-6:
                raise HTTPException(422, f"video duration exceeds the limit of {settings.video_max_duration}s")
            unknown = [r.name for r in v.refmods if r.name not in refmod_names()]
            if unknown:
                raise HTTPException(422, f"unknown refmod(s): {', '.join(unknown)}")
            wanted += [("h3_model", v.model), ("h3_sampler", v.sampler)]
        if req.kind is JobKind.edit:
            wanted.append(("edit_model", req.image.edit_model or "h3still"))
            unknown = [r.name for r in req.video.refmods if r.name not in refmod_names()]
            if unknown:
                raise HTTPException(422, f"unknown refmod(s): {', '.join(unknown)}")
            wanted += [("h3_model", req.video.model), ("h3_sampler", req.video.sampler)]
        if req.reference_refmod:
            wanted.append(("ref_model", req.image.ref_model or "h3still"))
            wanted += [("h3_model", req.video.model), ("h3_sampler", req.video.sampler)]
            if req.image.ref_strength is not None or req.image.ref_fidelity is not None:
                raise HTTPException(422, "MOSS reference strength and fidelity are no longer supported")
        elif req.kind is JobKind.image:
            wanted.append(("image_model", req.image.model))
            if (req.image.model or settings.image_model) == "h3still":
                wanted += [("h3_model", req.video.model), ("h3_sampler", req.video.sampler)]
        for field, given in wanted:
            if (why := await choices.refuse(settings, d.comfy, field, given)) is not None:
                raise HTTPException(422, why)
        if req.kind is JobKind.edit:
            req.image.edit_model = "h3still"
        if req.reference_refmod:
            req.image.ref_model = "h3still"
        if req.reference_refmod and req.reference_refmod not in refmod_names():
            raise HTTPException(422, f"unknown refmod: {req.reference_refmod}")
        if req.post_of:
            target = await d.db.get_asset(req.post_of)
            if target is None or target.kind is not JobKind.video:
                raise HTTPException(422, "post_of must reference an existing video")
        if req.source_asset_id:
            src = await d.db.get_asset(req.source_asset_id)
            if src is None or (src.kind is JobKind.video and not src.thumbnail):
                raise HTTPException(422, "source_asset_id must reference an existing image or a video with a first frame")
            if req.kind is JobKind.edit and src.kind is not JobKind.image:
                raise HTTPException(422, "edit jobs need an image source")
        job = Job(id=uuid.uuid4().hex[:12], status=JobStatus.queued, request=req, created_at=datetime.now(UTC))
        await d.db.save_job(job)
        payload = {"id": job.id, "status": "queued", "stage": "queued", "progress": 0.0, "error": None}
        d.bus.publish(job.id, "status", payload)
        d.bus.publish_global("job", payload)
        request.app.state.worker.wake()
        return job

    @app.get("/api/jobs", response_model=list[Job])
    async def list_jobs(request: Request, limit: int = Query(50, le=200)):
        return await deps(request).db.list_jobs(limit)

    async def _job_or_404(request: Request, job_id: str) -> Job:
        job = await deps(request).db.get_job(job_id)
        if job is None:
            raise HTTPException(404, "job not found")
        return job

    @app.get("/api/jobs/{job_id}", response_model=Job)
    async def get_job(job_id: str, request: Request):
        job = await _job_or_404(request, job_id)
        # the worker mutates progress in memory between saves; prefer the live value
        return job

    @app.post("/api/jobs/{job_id}/cancel", response_model=Job)
    async def cancel_job(job_id: str, request: Request):
        job = await _job_or_404(request, job_id)
        if not await request.app.state.worker.cancel(job):
            raise HTTPException(409, f"job is {job.status.value}")
        return await _job_or_404(request, job_id)

    @app.get("/api/jobs/{job_id}/events")
    async def job_events(job_id: str, request: Request):
        d = deps(request)
        job = await _job_or_404(request, job_id)

        async def gen():
            if not d.bus.known(job_id):  # finished before this process started (or not yet announced)
                yield {"event": "status", "data": json.dumps(
                    {"id": job.id, "status": job.status.value, "stage": job.stage.value, "progress": job.progress, "error": job.error})}
                if job.status.value in TERMINAL:
                    ids = [a for r in job.renders for a in r.asset_ids]
                    if job.status is JobStatus.done:
                        yield {"event": "result", "data": json.dumps({"asset_ids": ids})}
                    return
            async for name, data in d.bus.subscribe(job_id):
                yield {"event": name, "data": json.dumps(data)}

        return EventSourceResponse(gen())

    @app.get("/api/jobs/{job_id}/preview")
    async def job_preview(job_id: str, request: Request):
        p = deps(request).bus.last_preview.get(job_id)
        if not p:
            raise HTTPException(404, "no preview yet")
        return Response(base64.b64decode(p["data"]), media_type=p["mime"], headers={"Cache-Control": "no-store"})

    @app.get("/api/events")
    async def global_events(request: Request):
        async def gen():
            async for name, data in deps(request).bus.subscribe_all():
                yield {"event": name, "data": json.dumps(data)}

        return EventSourceResponse(gen())

    # ------------------------------------------------------------ assets
    async def _asset_or_404(request: Request, asset_id: str) -> AssetMeta:
        meta = await deps(request).db.get_asset(asset_id)
        if meta is None:
            raise HTTPException(404, "asset not found")
        return meta

    def _check_cursor(before: str | None) -> None:
        if before:
            try:
                Database._cursor(before)
            except ValueError:
                raise HTTPException(422, "before must be an ISO timestamp") from None

    @app.get("/api/assets", response_model=list[AssetMeta])
    async def list_assets(request: Request, kind: JobKind | None = None, limit: int = Query(50, le=200), before: str | None = None,
                          rating: int | None = Query(None, ge=-1, le=1), tag: str | None = None, character: str | None = None,
                          since: str | None = None, until: str | None = None):
        for cursor in (before, since, until):
            _check_cursor(cursor)
        return await deps(request).db.list_assets(kind.value if kind else None, limit, before, rating, tag, character, since, until)

    @app.put("/api/assets/{asset_id}/rating", response_model=AssetMeta)
    async def rate_asset(asset_id: str, body: RatingBody, request: Request):
        meta = await deps(request).db.set_rating(asset_id, body.rating)
        if meta is None:
            raise HTTPException(404, "asset not found")
        (settings.media_dir / f"{asset_id}.json").write_text(meta.model_dump_json(indent=2), encoding="utf8")
        return meta

    async def _save_meta(meta: AssetMeta) -> None:
        (settings.media_dir / f"{meta.id}.json").write_text(meta.model_dump_json(indent=2), encoding="utf8")

    @app.get("/api/characters")
    async def list_characters(request: Request):
        return [{"name": n, "count": c} for n, c in await deps(request).db.character_counts()]

    @app.get("/api/tags")
    async def list_tags(request: Request):
        return [{"tag": t, "count": n} for t, n in await deps(request).db.tag_counts()]

    @app.put("/api/assets/{asset_id}/tags", response_model=AssetMeta)
    async def tag_asset(asset_id: str, body: TagsBody, request: Request):
        meta = await deps(request).db.set_tags(asset_id, clean_tags(body.tags))
        if meta is None:
            raise HTTPException(404, "asset not found")
        await _save_meta(meta)
        return meta

    @app.post("/api/assets/{asset_id}/autotag", response_model=AssetMeta)
    async def autotag_asset(asset_id: str, request: Request):
        """Add the existing tags that fit this asset's prompt (keeps tags already set)."""
        d = deps(request)
        meta = await _asset_or_404(request, asset_id)
        vocabulary = [t for t, _ in await d.db.tag_counts()]
        try:
            found = await auto_tag(d.llm, meta.enhanced_prompt, vocabulary)
        except Exception as e:
            raise HTTPException(502, f"LLM tagging failed: {e}")
        meta = await d.db.set_tags(asset_id, clean_tags([*meta.tags, *found]))
        await _save_meta(meta)
        return meta

    @app.get("/api/reel", response_model=list[AssetMeta])
    async def reel(request: Request, limit: int = Query(20, le=100), rating: int | None = Query(None, ge=-1, le=1), tag: str | None = None,
                   character: str | None = None):
        """A random selection of videos for the reel view."""
        return await deps(request).db.random_videos(limit, rating, tag, character)

    async def _nest(db, roots: list[AssetMeta], activity: dict[str, str] | None = None) -> list[AssetNode]:
        nodes = {m.id: AssetNode(**m.model_dump(), activity=(activity or {}).get(m.id)) for m in roots}
        level = list(nodes)
        while level:
            kids = await db.list_children(level)
            level = []
            for k in kids:
                node = AssetNode(**k.model_dump())
                nodes[k.id] = node
                nodes[k.source_asset_id].children.append(node)
                level.append(k.id)
        return [nodes[m.id] for m in roots]

    @app.get("/api/gallery", response_model=list[AssetNode])
    async def gallery(request: Request, limit: int = Query(30, le=100), before: str | None = None):
        """Root assets (newest first), each with its derived assets nested."""
        db = deps(request).db
        _check_cursor(before)
        rows = await db.list_roots(limit, before)
        return await _nest(db, [m for m, _ in rows], {m.id: a for m, a in rows})

    @app.get("/api/gallery/{root_id}", response_model=AssetNode)
    async def gallery_root(root_id: str, request: Request):
        root = await _asset_or_404(request, root_id)
        while root.source_asset_id and (parent := await deps(request).db.get_asset(root.source_asset_id)) is not None:
            root = parent
        return (await _nest(deps(request).db, [root]))[0]

    @app.get("/api/assets/{asset_id}", response_model=AssetMeta)
    async def get_asset(asset_id: str, request: Request):
        return await _asset_or_404(request, asset_id)

    def _file(name: str) -> FileResponse:
        if not (settings.media_dir / name).is_file():
            raise HTTPException(404, "the media file is missing")
        return FileResponse(settings.media_dir / name, media_type=mimetypes.guess_type(name)[0])

    @app.get("/api/assets/{asset_id}/file")
    async def asset_file(asset_id: str, request: Request):
        return _file((await _asset_or_404(request, asset_id)).file)

    @app.get("/api/assets/{asset_id}/download")
    async def asset_download(asset_id: str, request: Request):
        """The file with its Civitai resource metadata brought up to date (older files may carry stale ones)."""
        meta = await _asset_or_404(request, asset_id)
        src = settings.media_dir / meta.file
        if not src.is_file():
            raise HTTPException(404, "the media file is missing")
        resources: list = list(md.IMAGE_RESOURCES)
        if meta.kind is JobKind.image and (meta.params.get("image_model") == "h3still" or meta.params.get("edit_model") == "h3still"):
            resources = wf.h3_resources(wf.available_loras(settings.loras_dir), meta.params.get("h3_model", "default"))
        if meta.kind is JobKind.video:
            resources = wf.h3_resources(wf.available_loras(settings.loras_dir), meta.params.get("h3_model", "default"))
            source_resources = await source_image_resources(deps(request).db, meta.source_asset_id, settings)
            resources = source_resources + [resource for resource in resources if resource not in source_resources]
        try:
            tmp = Path(tempfile.mkdtemp()) / src.name
            shutil.copyfile(src, tmp)
            if tmp.suffix.lower() == ".png":
                tmp.write_bytes(md.refresh_png(tmp.read_bytes(), resources))
            elif tmp.suffix.lower() == ".mp4":
                md.refresh_mp4(tmp, resources)
        except Exception:
            logging.getLogger("api").warning("metadata refresh failed for %s", asset_id, exc_info=True)
            return FileResponse(src, media_type=mimetypes.guess_type(src.name)[0], filename=src.name)
        return FileResponse(tmp, media_type=mimetypes.guess_type(src.name)[0], filename=src.name,
                            background=BackgroundTask(shutil.rmtree, tmp.parent, True))

    @app.get("/api/assets/{asset_id}/thumbnail")
    async def asset_thumbnail(asset_id: str, request: Request):
        meta = await _asset_or_404(request, asset_id)
        return _file(meta.thumbnail or meta.file)

    @app.get("/api/assets/{asset_id}/gallery-thumbnail")
    async def asset_gallery_thumbnail(asset_id: str, request: Request):
        meta = await _asset_or_404(request, asset_id)
        if meta.kind is JobKind.video and not meta.thumbnail:
            return _file(meta.file)
        source = settings.media_dir / (meta.thumbnail or meta.file)
        if not source.is_file():
            raise HTTPException(404, "the media file is missing")
        async with thumbnail_slots:
            path = await asyncio.to_thread(gallery_thumbnail, source, thumbnail_dir / f"{meta.id}.webp")
        return FileResponse(path, media_type="image/webp", headers={"Cache-Control": "private, max-age=3600"})

    async def _remove(db, plan: DeletePlan) -> None:
        for kid_id, source in plan.reattach.items():
            await _save_meta(await db.set_source(kid_id, source))
        for meta in plan.doomed:
            await db.delete_asset(meta.id)
            for name in {meta.file, meta.thumbnail, f"{meta.id}.json"} - {None}:
                try:
                    (settings.media_dir / name).unlink(missing_ok=True)
                except OSError:  # e.g. Windows keeps a file that is still being streamed; the entry is gone either way
                    logging.getLogger("api").warning("could not remove %s", name, exc_info=True)
            try:
                (thumbnail_dir / f"{meta.id}.webp").unlink(missing_ok=True)
            except OSError:
                logging.getLogger("api").warning("could not remove gallery thumbnail for %s", meta.id, exc_info=True)

    @app.delete("/api/assets/{asset_id}", status_code=204)
    async def delete_asset(asset_id: str, request: Request):
        """Deletes the asset and everything derived from it."""
        await _asset_or_404(request, asset_id)
        db = deps(request).db
        await _remove(db, await plan_delete(db, [asset_id]))

    @app.post("/api/assets/delete", response_model=DeleteResult)
    async def delete_assets(body: DeleteBody, request: Request):
        """Bulk delete; derived assets go too. dry_run only reports how many would be removed."""
        db = deps(request).db
        plan = await plan_delete(db, body.ids)
        if not body.dry_run:
            await _remove(db, plan)
        return DeleteResult(count=len(plan.doomed))

    @app.post("/api/assets/{asset_id}/remix", response_model=JobCreate)
    async def remix(asset_id: str, request: Request, reuse_prompt: bool = False):
        """Build a prefilled job request. New seed and new LLM sample by default;
        reuse_prompt=true keeps the exact enhanced prompt and seed for a faithful re-render."""
        m = await _asset_or_404(request, asset_id)
        p = m.params
        seed = p.get("seed") if reuse_prompt else None
        is_edit = p.get("op") == "edit"
        prompt = m.user_prompt
        ref = p.get("reference_refmod")
        if m.kind is JobKind.image and (is_edit or ref) and p.get("edit_model") != "h3still":
            raise HTTPException(409, "This asset used a removed MOSS edit/reference model; start a new H3 Still generation instead.")
        names = [r["name"] for r in p.get("refmods", [])] if m.kind is JobKind.video or p.get("refmods") else [ref] if ref else []
        if names:  # refmods were typed as @mentions; put them back so the prompt reads as written
            tags = " ".join(f"@{re.sub(r'_?refmod$', '', n, flags=re.I)}" for n in names)
            prompt = f"{tags} {prompt}".strip()
        req = JobCreate(
            kind=JobKind.edit if is_edit and not ref else m.kind, prompt=prompt, enhance=m.enhance_enabled, parent_id=m.id,
            llm_temperature=(m.llm or {}).get("temperature"),
            source_asset_id=m.source_asset_id, reference_refmod=ref,
            reuse_enhanced_prompt=m.enhanced_prompt if reuse_prompt else None,
        )
        common = {"aspect_ratio": p.get("aspect_ratio"), "megapixels": p.get("megapixels"), "seed": seed}
        common = {k: v for k, v in common.items() if v is not None or k == "seed"}
        if m.kind is JobKind.image:
            # H3 Still remixes keep their model and refmod settings.
            req.image = ImageParams(**common, model=p.get("image_model", "moss"), edit_model=p.get("edit_model") if is_edit and not ref else None,
                                    ref_model=p.get("edit_model") if ref else None,
                                    ref_strength=p.get("ref_strength") if ref else None, ref_fidelity=p.get("ref_fidelity") if ref else None,
                                    ref_copies=p.get("ref_copies") if ref else None)
            if p.get("h3_model"):  # H3 Still: the checkpoint and sampler that rendered it
                req.video = VideoParams(model=p["h3_model"], sampler=p.get("h3_sampler"), steps=p.get("steps", 8),
                                        refmods=[RefmodRef(**r) for r in p.get("refmods", [])])
        else:
            # assets from before the model choice existed were made with the defaults
            req.video = VideoParams(**common, duration=p.get("duration", 6.0), steps=p.get("steps", 8),
                                    refmods=[RefmodRef(**r) for r in p.get("refmods", [])],
                                    model=p.get("h3_model", "default"), sampler=p.get("h3_sampler", "default"))
        return req

    @app.post("/api/assets/{asset_id}/postprocess", response_model=Job, status_code=202)
    async def postprocess(asset_id: str, body: PostRequest, request: Request):
        """Queue an upscale / frame-interpolation pass over a finished video; the result is a new video asset."""
        m = await _asset_or_404(request, asset_id)
        if m.kind is not JobKind.video:
            raise HTTPException(422, "only videos can be post-processed")
        p = m.params
        if p.get("fps", 24) * body.interpolate > 120:
            raise HTTPException(422, "the resulting frame rate would exceed 120 fps")
        try:
            req = JobCreate(
                kind=JobKind.video, prompt=m.user_prompt, parent_id=m.id, post_of=m.id,
                video=VideoParams(
                    aspect_ratio=p.get("aspect_ratio", "2:3 (Portrait Photo)"), megapixels=p.get("megapixels", 0.4),
                    duration=p.get("duration", 6.0), seed=p.get("seed"), steps=p.get("steps", 8),
                    upscale=body.upscale, interpolate=body.interpolate,
                    refmods=[RefmodRef(**r) for r in p.get("refmods", [])],
                ),
            )
        except ValueError as e:
            raise HTTPException(422, str(e)) from e
        return await create_job(req, request)

    return app


app = create_app()
