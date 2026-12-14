from __future__ import annotations

import asyncio
import base64
import json
import logging
import mimetypes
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
from . import enhance as en
from . import workflows as wf
from .comfy import ComfyClient
from .config import RenderServers, Settings
from .db import Database
from .events import TERMINAL, EventBus
from .lineage import DeletePlan, plan_delete
from . import choices
from .installer import Installer, Profile, SetupStatus
from .llm import LlmClient
from .render_info import RenderInfoClient
from .tagging import auto_tag
from .thumbnails import gallery_thumbnail
from .schemas import (
    AssetMeta, AssetNode, Capabilities, DeleteBody, DeleteResult, H3Params, ImageParams, Job, JobCreate, JobKind, JobStatus, ModelOption, PostRequest,
    REQUEST_VERSION, RatingBody, ReelRequest, RefmodInfo, RefmodRef, RenameTagBody, TagBody, TagsBody, clean_tags,
    VideoParams,
)
from .worker import Deps, Worker, source_image_resources


class SetupStart(BaseModel):
    profile: Profile
    civitai_token: str | None = None


class SetupProfileSelect(BaseModel):
    profile: Profile


def create_app(settings: Settings | None = None, comfy=None, llm=None, installer: Installer | None = None,
               render_info: RenderInfoClient | None = None) -> FastAPI:
    settings = settings or Settings()
    thumbnail_slots = asyncio.Semaphore(3)
    thumbnail_dir = settings.data_dir / "gallery_thumbnails"
    servers_path = settings.data_dir / "render-servers.json"

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        if servers_path.exists():
            saved = RenderServers.model_validate_json(servers_path.read_text(encoding="utf8"))
            settings.comfy_url, settings.llm_url = saved.comfy_url, saved.llm_url
            settings.render_token = saved.render_token
        info = render_info or RenderInfoClient(settings.comfy_url, settings.render_token)
        info.configure(settings.comfy_url, settings.render_token)
        db = Database(settings.db_path)
        await db.init()
        await db.fail_running("interrupted by server restart")
        settings.media_dir.mkdir(parents=True, exist_ok=True)
        deps = Deps(settings, db, EventBus(),
                    comfy or ComfyClient(settings.comfy_url, settings.render_token),
                    llm or LlmClient(settings.llm_url, settings.render_token),
                    info)
        worker = Worker(deps)
        app.state.deps, app.state.worker = deps, worker
        worker.start()
        worker.wake()  # pick up jobs queued before a restart
        yield
        await worker.stop()
        await deps.comfy.aclose()
        await deps.llm.aclose()
        await deps.render_info.aclose()
        await db.close()

    app = FastAPI(title="Imagine Studio", version="0.1.0", lifespan=lifespan)
    app.add_middleware(CORSMiddleware, allow_origins=settings.cors_origins, allow_methods=["*"], allow_headers=["*"])

    def deps(request: Request) -> Deps:
        return request.app.state.deps

    def local_refmod_names() -> list[str]:
        root = settings.refmod_dir
        if not root.is_dir():
            return []
        return sorted(p.relative_to(root).with_suffix("").as_posix() for p in root.rglob("*.safetensors"))

    async def refmod_infos(comfy, inventory) -> list[RefmodInfo]:
        """RefMods from the render report when present; otherwise local disk union Comfy discovery."""
        if inventory is not None:
            return list(inventory.refmods)
        from .render_info import list_refmods
        by_name = {r.name: r for r in list_refmods(settings.refmod_dir)}
        names = sorted(set(local_refmod_names()) | set(await comfy.refmod_names()))
        return [
            by_name.get(n) or RefmodInfo(name=n, has_thumbnail=(settings.refmod_dir / f"{n}.png").is_file())
            for n in names
        ]

    async def motion_lora_option(comfy, inventory=None) -> ModelOption:
        profile = inst.profile()
        reason = None
        if profile != "nsfw":
            available = False
            reason = "Switch the model profile to NSFW to use the motion slider."
        elif inventory is not None:
            available = inventory.motion_lora
            if not available:
                reason = f"{wf.MOTION_LORA_FILE} is missing from the rendering computer"
        else:
            available = (
                (settings.loras_dir / wf.MOTION_LORA_FILE).is_file()
                or wf.MOTION_LORA_FILE in await comfy.lora_names()
            )
            if not available:
                reason = f"{wf.MOTION_LORA_FILE} is missing from the rendering computer"
        return ModelOption(
            id="pornmaster-fast-motion", label="PornMaster fast motion",
            note="Negative values slow motion; positive values make it faster.",
            available=available, reason=reason,
        )

    @app.get("/api/settings/servers", response_model=RenderServers)
    async def render_servers():
        return RenderServers(comfy_url=settings.comfy_url, llm_url=settings.llm_url, render_token=settings.render_token)

    @app.get("/api/settings/servers/health")
    async def render_servers_health(request: Request):
        d = deps(request)
        comfy_ok, llm_ok, _reported = await asyncio.gather(d.comfy.ok(), d.llm.ok(), d.render_info.refresh())
        return {"comfy_ok": comfy_ok, "llm_ok": llm_ok, "info_ok": d.render_info.reported is not None}

    @app.put("/api/settings/servers", response_model=RenderServers)
    async def save_render_servers(body: RenderServers, request: Request):
        if request.app.state.worker.busy:
            raise HTTPException(409, "Wait for generation and prompt preparation to finish before changing servers")
        token = body.render_token if "render_token" in body.model_fields_set else settings.render_token
        saved = RenderServers(comfy_url=body.comfy_url, llm_url=body.llm_url, render_token=token)
        pending = servers_path.with_suffix(".tmp")
        try:
            pending.write_text(saved.model_dump_json(indent=2), encoding="utf8")
            pending.replace(servers_path)
        except OSError as e:
            logging.getLogger("imagine.config").exception("Could not save rendering server URLs")
            raise HTTPException(500, "Could not save rendering server URLs") from e
        d = deps(request)
        d.comfy.configure(body.comfy_url, token)
        d.llm.configure(body.llm_url, token)
        d.render_info.configure(body.comfy_url, token)
        settings.comfy_url, settings.llm_url, settings.render_token = body.comfy_url, body.llm_url, token
        return saved

    # ------------------------------------------------------------ capabilities
    @app.get("/api/capabilities", response_model=Capabilities)
    async def capabilities(request: Request):
        d = deps(request)
        inventory = await d.render_info.refresh()
        refmods = await refmod_infos(d.comfy, inventory)
        motion_lora = await motion_lora_option(d.comfy, inventory)
        return Capabilities(
            llm_ok=await d.llm.ok(),
            comfy_ok=await d.comfy.ok(),
            video_max_megapixels=settings.video_max_megapixels,
            video_max_duration=settings.video_max_duration,
            aspect_ratios=settings.aspect_ratios,
            refmods=refmods,
            h3_models=await choices.options(settings, d.comfy, "h3_model", inventory=inventory),
            h3_samplers=await choices.options(settings, d.comfy, "h3_sampler", inventory=inventory),
            image_models=await choices.options(settings, d.comfy, "image_model", inventory=inventory),
            moss_models=await choices.options(settings, d.comfy, "moss_model", inventory=inventory),
            h3_model=settings.h3_model, h3_sampler=settings.h3_sampler, image_model=settings.image_model,
            moss_model=choices.default_moss_model(settings, inventory, inst.profile()),
            setup_profile=inst.profile(), motion_loras=[motion_lora],
            low_vram=d.render_info.low_vram(settings.low_vram),
        )

    # ------------------------------------------------------------ model setup
    inst = installer or Installer(settings)

    @app.get("/api/setup", response_model=SetupStatus)
    async def setup_status(profile: Profile | None = None):
        return inst.status(profile)

    @app.put("/api/setup/profile", response_model=SetupStatus)
    async def setup_profile(body: SetupProfileSelect):
        try:
            return inst.select_profile(body.profile)
        except RuntimeError as e:
            raise HTTPException(409, str(e)) from e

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

    @app.get("/api/refmods/{name:path}/thumbnail")
    async def refmod_thumbnail(name: str, request: Request):
        d = deps(request)
        inventory = d.render_info.reported
        if inventory is None:
            await d.render_info.refresh()
            inventory = d.render_info.reported
        if inventory is not None:
            data = await d.render_info.fetch_refmod_thumbnail(name)
            if data is None:
                raise HTTPException(404, "no such refmod thumbnail")
            return Response(content=data, media_type="image/png")
        thumbnail = (settings.refmod_dir / f"{name}.png").resolve()
        root = settings.refmod_dir.resolve()
        if not thumbnail.is_relative_to(root) or not thumbnail.is_file():
            raise HTTPException(404, "no such refmod thumbnail")
        return FileResponse(thumbnail)

    # ------------------------------------------------------------ jobs
    @app.post("/api/jobs", response_model=Job, status_code=202)
    async def create_job(req: JobCreate, request: Request):
        d = deps(request)
        wanted = []  # (field, the request's choice): each must be usable right now, the server default stands in for an empty one
        if req.kind is JobKind.video and not req.post_of:
            v = req.video
            if v.megapixels > settings.video_max_megapixels + 1e-6:
                raise HTTPException(422, f"video megapixels exceed the limit of {settings.video_max_megapixels}")
        inventory = await d.render_info.refresh()
        if not req.post_of:
            if req.h3.motion_lora:
                option = await motion_lora_option(d.comfy, inventory)
                if not option.available:
                    raise HTTPException(422, option.reason)
            available_refmods = {r.name for r in await refmod_infos(d.comfy, inventory)}
            unknown = [r.name for r in req.h3.refmods if r.name not in available_refmods]
            if unknown:
                raise HTTPException(422, f"unknown refmod(s): {', '.join(unknown)}")
            if req.kind is JobKind.image:
                image_choice = "h3still" if req.h3.refmods else req.image.model
                wanted.append(("image_model", image_choice))
                if (image_choice or settings.image_model) == "moss" and not req.h3.refmods:
                    wanted.append(("moss_model", req.image.moss_model))
            if req.kind is JobKind.edit:
                wanted.append(("image_model", "h3still"))
            if req.kind is not JobKind.image or req.h3.refmods or (req.image.model or settings.image_model) == "h3still":
                wanted += [("h3_model", req.h3.model), ("h3_sampler", req.h3.sampler)]
        for field, given in wanted:
            if (why := await choices.refuse(settings, d.comfy, field, given, still=req.kind is not JobKind.video,
                                           inventory=inventory)) is not None:
                raise HTTPException(422, why)
        if req.post_of:
            target = await d.db.get_asset(req.post_of)
            if target is None or target.kind is not JobKind.video:
                raise HTTPException(422, "post_of must reference an existing video")
        if req.source_asset_id:
            src = await d.db.get_asset(req.source_asset_id)
            if src is None or (src.kind is JobKind.video and not src.thumbnail):
                raise HTTPException(422, "source_asset_id must reference an existing image or a video with a first frame")
            # Edit and I2VA both accept a root video: its poster is the first frame. Derived videos
            # still walk up to the original image when one exists.
            while src.kind is JobKind.video and src.source_asset_id:
                parent = await d.db.get_asset(src.source_asset_id)
                if parent is None:
                    break
                src = parent
            req.source_asset_id = src.id
        job = Job(id=uuid.uuid4().hex[:12], request_version=REQUEST_VERSION, status=JobStatus.queued, request=req, created_at=datetime.now(UTC))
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
        db = deps(request).db
        async with db.metadata_lock:
            meta = await db.set_rating(asset_id, body.rating)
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

    def _tag_name(value: str) -> str:
        names = clean_tags([value])
        if not names:
            raise HTTPException(422, "Tag cannot be empty")
        return names[0]

    @app.post("/api/tags", status_code=201)
    async def add_tag(body: TagBody, request: Request):
        tag = _tag_name(body.tag)
        if not await deps(request).db.add_tag(tag):
            raise HTTPException(409, "Tag already exists")
        return {"tag": tag, "count": 0}

    async def _change_tag(request: Request, old: str, new: str | None):
        db = deps(request).db
        async with db.metadata_lock:
            changed = await db.change_tag(old, new)
            if changed is None:
                raise HTTPException(404, "Tag not found")
            failed = []
            for meta in changed:
                try:
                    await _save_meta(meta)
                except OSError:
                    logging.exception("Could not update metadata for asset %s", meta.id)
                    failed.append(meta.id)
        if failed:
            raise HTTPException(500, f"Tags were updated in the database, but metadata could not be saved for: {', '.join(failed)}")
        return {"count": len(changed), "tag": new}

    @app.post("/api/tags/rename")
    async def rename_tag(body: RenameTagBody, request: Request):
        old, new = _tag_name(body.old), _tag_name(body.new)
        if old == new:
            raise HTTPException(422, "The new tag must be different")
        return await _change_tag(request, old, new)

    @app.post("/api/tags/delete")
    async def delete_tag(body: TagBody, request: Request):
        return await _change_tag(request, _tag_name(body.tag), None)

    @app.put("/api/assets/{asset_id}/tags", response_model=AssetMeta)
    async def tag_asset(asset_id: str, body: TagsBody, request: Request):
        db = deps(request).db
        async with db.metadata_lock:
            meta = await db.set_tags(asset_id, clean_tags(body.tags))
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
        async with d.db.metadata_lock:
            meta = await _asset_or_404(request, asset_id)
            current = {t for t, _ in await d.db.tag_counts()}
            meta = await d.db.set_tags(asset_id, clean_tags([*meta.tags, *(t for t in found if t in current)]))
            await _save_meta(meta)
        return meta

    @app.get("/api/reel", response_model=list[AssetMeta])
    async def reel(request: Request, limit: int = Query(20, le=100), rating: int | None = Query(None, ge=-1, le=1), tag: str | None = None,
                   character: str | None = None):
        """A random selection of videos for the reel view."""
        return await deps(request).db.random_videos(limit, rating, tag, character)

    @app.post("/api/reel", response_model=list[AssetMeta])
    async def reel_batch(body: ReelRequest, request: Request):
        """A random batch excluding videos already included in the current reel cycle."""
        return await deps(request).db.random_videos(body.limit, body.rating, body.tag, body.character, body.exclude, body.avoid_first)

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
        if meta.kind is JobKind.image and (
            meta.params.get("image_model") == "h3still"
            or meta.params.get("edit_model") == "h3still"
        ):
            resources = wf.h3_resources(meta.params.get("h3_model", settings.h3_model))
        if meta.kind is JobKind.video:
            resources = wf.h3_resources(meta.params.get("h3_model", settings.h3_model))
            source_resources = await source_image_resources(deps(request).db, meta.source_asset_id, settings)
            resources = source_resources + [resource for resource in resources if resource not in source_resources]
            resources = wf.with_motion_lora_resources(resources, meta.params.get("motion_lora", 0))
        refmod_names = [ref["name"] for ref in meta.params.get("refmods", [])
                        if isinstance(ref, dict) and isinstance(ref.get("name"), str)]
        resources = wf.with_refmod_resources(resources, refmod_names)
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
        async with db.metadata_lock:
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
        """Preview or delete the selected assets and their affected descendants."""
        db = deps(request).db
        plan = await plan_delete(db, body.ids)
        liked_ids = [asset.id for asset in plan.doomed if asset.rating == 1]
        if not body.dry_run:
            if set(liked_ids) - set(body.confirmed_liked_ids):
                raise HTTPException(409, "The deletion includes liked items that have not been confirmed. Review the selection and try again.")
            await _remove(db, plan)
        return DeleteResult(count=len(plan.doomed), liked_ids=liked_ids)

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
        edit_model = p.get("edit_model")
        if ref or (is_edit and edit_model != "h3still") or p.get("hq") is not None or p.get("snapref") is not None:
            raise HTTPException(409, "This asset has unsupported legacy edit or reference parameters and cannot be remixed.")
        h3_id = p.get("h3_model")
        if m.kind is JobKind.video or h3_id is not None:
            try:
                wf.h3_spec(h3_id or "")
            except ValueError:
                raise HTTPException(409, "This asset has unknown H3 model metadata and cannot be remixed.")
        sampler = p.get("h3_sampler")
        if sampler is not None and sampler not in wf.H3_SAMPLERS:
            raise HTTPException(409, "This asset uses unsupported sampler metadata and cannot be remixed.")
        refs = [RefmodRef(**r) for r in p.get("refmods", [])] if isinstance(p.get("refmods", []), list) else None
        if refs is None:
            raise HTTPException(409, "This asset has unsupported legacy reference parameters and cannot be remixed.")
        prompt = en.prompt_with_mentions(prompt, refs)
        source_id = m.source_asset_id
        source = await request.app.state.deps.db.get_asset(source_id) if source_id else None
        while source is not None and source.kind is JobKind.video and source.source_asset_id:
            parent = await request.app.state.deps.db.get_asset(source.source_asset_id)
            if parent is None:
                break
            source = parent
        if source is not None:
            source_id = source.id
        req = JobCreate(
            kind=JobKind.edit if is_edit and not ref else m.kind, prompt=prompt, enhance=m.enhance_enabled, parent_id=m.id,
            llm_temperature=(m.llm or {}).get("temperature"),
            source_asset_id=source_id,
            reuse_enhanced_prompt=m.enhanced_prompt if reuse_prompt else None,
        )
        common = {"aspect_ratio": p.get("aspect_ratio"), "megapixels": p.get("megapixels"), "seed": seed}
        common = {k: v for k, v in common.items() if v is not None or k == "seed"}
        if m.kind is JobKind.image:
            image_model = p.get("image_model")
            if image_model not in (None, "moss", "h3still"):
                raise HTTPException(409, "This asset uses an unsupported image model and cannot be remixed.")
            moss_checkpoint = p.get("moss_model")
            if moss_checkpoint is not None:
                try:
                    wf.moss_spec(moss_checkpoint)
                except ValueError:
                    raise HTTPException(409, "This asset uses an unsupported Moss checkpoint and cannot be remixed.")
            req.image = ImageParams(**common, model=image_model or "moss", moss_model=moss_checkpoint)
        else:
            # assets from before the model choice existed were made with the defaults
            req.video = VideoParams(**common, duration=p.get("duration", 6.0))
        model = p.get("h3_model")
        if model is None:
            model = settings.h3_model
        sampler = sampler
        req.h3 = H3Params(
            model=model, sampler=sampler, steps=p.get("steps", 8), refmods=refs,
            motion_lora=p.get("motion_lora", 0) if m.kind is JobKind.video else 0,
        )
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
                    duration=p.get("duration", 6.0), seed=p.get("seed"), upscale=body.upscale, interpolate=body.interpolate,
                ),
                h3=H3Params(steps=p.get("steps", 8), refmods=[RefmodRef(**r) for r in p.get("refmods", [])]),
            )
        except ValueError as e:
            raise HTTPException(422, str(e)) from e
        return await create_job(req, request)

    return app


app = create_app()
