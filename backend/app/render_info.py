"""Capability report served by the rendering computer and read by the Studio API.

The render launcher starts this alongside llama.cpp and ComfyUI. Studio asks it for
launch options and model inventory that must match the GPU machine.
"""

from __future__ import annotations

import hmac
import logging
import os
import re
import time
from pathlib import Path
from urllib.parse import quote, urlsplit

import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, ValidationError

from . import workflows as wf
from .config import Settings
from .schemas import RefmodInfo, RefmodMemberInfo

log = logging.getLogger("imagine.render_info")

# Public port. Runpod/Vast publish this; the container may bind another port behind nginx.
RENDER_INFO_PORT = 8190
_RUNPOD_COMFY = re.compile(r"(https?)://([A-Za-z0-9_-]+)-8188\.proxy\.runpod\.net/?", re.IGNORECASE)


class RenderInfo(BaseModel):
    """Launch options and model inventory on the rendering computer."""

    version: int = 3
    low_vram: bool = False
    # ComfyUI nested combo values use the render host's os.sep (Windows `\`, POSIX `/`).
    model_path_sep: str = "/"
    h3_unets: list[str] = []
    vaes: list[str] = []
    moss_unets: list[str] = []
    motion_lora: bool = False
    refmods: list[RefmodInfo] = []


def render_info_url(comfy_url: str, port: int = RENDER_INFO_PORT) -> str:
    """Capability URL on the same computer as ComfyUI. Callers do not configure it separately."""
    text = comfy_url.strip()
    # Match the original host text. urlsplit lowercases hostnames, and Runpod puts the port in the host.
    runpod = _RUNPOD_COMFY.fullmatch(text)
    if runpod:
        return f"{runpod.group(1)}://{runpod.group(2)}-8190.proxy.runpod.net"
    parts = urlsplit(text)
    host = parts.hostname or ""
    if ":" in host:
        host = f"[{host}]"
    return f"{parts.scheme}://{host}:{port}"


def _token() -> str:
    return os.environ.get("IMAGINE_RENDER_TOKEN", "").strip()


def _bearer_ok(header: str, token: str) -> bool:
    if not token:
        return True
    expected = f"Bearer {token}".encode()
    given = header.encode()
    if len(given) != len(expected):
        return False
    return hmac.compare_digest(given, expected)


def _present(folder: Path, names: list[str]) -> list[str]:
    return [name for name in names if (folder / name).is_file()]


def list_refmods(refmod_dir: Path) -> list[RefmodInfo]:
    if not refmod_dir.is_dir():
        return []
    from .enhance import _read_refmod_members

    out = []
    for path in sorted(refmod_dir.rglob("*.safetensors")):
        name = path.relative_to(refmod_dir).with_suffix("").as_posix()
        members: list[RefmodMemberInfo] = []
        try:
            members = [
                RefmodMemberInfo(concept_type=ctype, description=desc)
                for ctype, desc in _read_refmod_members(path)
            ]
        except (OSError, ValueError, TypeError, UnicodeError):
            pass
        out.append(RefmodInfo(
            name=name,
            has_thumbnail=(refmod_dir / f"{name}.png").is_file(),
            members=members,
        ))
    return out


def build_render_info(settings: Settings) -> RenderInfo:
    models = settings.models_dir
    vae_names = sorted({*wf.H3_VAES.values(), *wf.H3_STILL_VAES.values()})
    return RenderInfo(
        version=3,
        low_vram=settings.low_vram,
        model_path_sep=os.sep,
        h3_unets=wf.list_family_unets(models, "h3"),
        vaes=_present(models / "vae", vae_names),
        moss_unets=wf.list_family_unets(models, "moss"),
        motion_lora=(models / "loras" / wf.MOTION_LORA_FILE).is_file(),
        refmods=list_refmods(settings.refmod_dir),
    )


def refmod_thumbnail_path(refmod_dir: Path, name: str) -> Path | None:
    thumbnail = (refmod_dir / f"{name}.png").resolve()
    root = refmod_dir.resolve()
    if not thumbnail.is_relative_to(root) or not thumbnail.is_file():
        return None
    return thumbnail


def create_render_info_app(settings: Settings | None = None, *, migrate: bool = True) -> FastAPI:
    settings = settings or Settings()
    if migrate:
        from .models_layout import ensure_model_layout
        ensure_model_layout(settings.models_dir)
    app = FastAPI(title="Imagine Studio Render", version="0.1.0")

    @app.middleware("http")
    async def require_render_token(request: Request, call_next):
        # The launcher probes /health without a token. Everything else follows ComfyUI's bearer.
        if request.url.path != "/health" and not _bearer_ok(request.headers.get("authorization", ""), _token()):
            return JSONResponse({"detail": "Unauthorized"}, status_code=401)
        return await call_next(request)

    @app.get("/health")
    async def health():
        return {"ok": True}

    @app.get("/api/render/info", response_model=RenderInfo)
    async def info():
        return build_render_info(settings)

    @app.get("/api/render/refmods/{name:path}/thumbnail")
    async def refmod_thumbnail(name: str):
        path = refmod_thumbnail_path(settings.refmod_dir, name)
        if path is None:
            raise HTTPException(404, "no such refmod thumbnail")
        return FileResponse(path)

    return app


class RenderInfoClient:
    """Cached reader used by the Studio API. A miss keeps the last report, or leaves it unknown."""

    def __init__(self, comfy_url: str, render_token: str = ""):
        self.info: RenderInfo | None = None
        self._fresh_until = 0.0
        self._warned = False
        self.http = httpx.AsyncClient(timeout=httpx.Timeout(2.0, connect=0.4))
        self.configure(comfy_url, render_token)

    @property
    def reported(self) -> RenderInfo | None:
        return self.info

    def configure(self, comfy_url: str, render_token: str = "") -> None:
        self.base = render_info_url(comfy_url)
        self.http.headers.pop("Authorization", None)
        if render_token:
            self.http.headers["Authorization"] = f"Bearer {render_token}"
        self.info = None
        self._fresh_until = 0.0
        self._warned = False

    async def aclose(self) -> None:
        await self.http.aclose()

    def low_vram(self, fallback: bool) -> bool:
        return fallback if self.info is None else self.info.low_vram

    def model_path_sep(self, fallback: str = "/") -> str:
        """Separator ComfyUI uses for nested model names on the render host."""
        return fallback if self.info is None else self.info.model_path_sep

    async def refresh(self) -> RenderInfo | None:
        return await refresh_render_info(self)

    async def fetch_refmod_thumbnail(self, name: str) -> bytes | None:
        if self.info is None:
            return None
        match = next((r for r in self.info.refmods if r.name == name), None)
        if match is None or not match.has_thumbnail:
            return None
        url = f"{self.base.rstrip('/')}/api/render/refmods/{quote(name, safe='/')}/thumbnail"
        try:
            response = await self.http.get(url, timeout=httpx.Timeout(5.0, connect=0.4))
            response.raise_for_status()
        except httpx.HTTPError:
            return None
        return response.content


async def refresh_render_info(client: RenderInfoClient) -> RenderInfo | None:
    if time.monotonic() < client._fresh_until:
        return client.info
    try:
        payload = await read_render_info(client.http, client.base)
    except (httpx.HTTPError, ValidationError, ValueError) as exc:
        if not client._warned:
            detail = str(exc).strip() or type(exc).__name__
            log.warning(
                "Could not read render capabilities at %s (%s). Using the last report or local inventory.",
                client.base, detail,
            )
            client._warned = True
        client._fresh_until = time.monotonic() + (10.0 if client.info is not None else 30.0)
        return client.info
    client.info = payload
    client._warned = False
    client._fresh_until = time.monotonic() + 10.0
    return client.info


async def read_render_info(http: httpx.AsyncClient, base: str) -> RenderInfo:
    response = await http.get(base.rstrip("/") + "/api/render/info")
    response.raise_for_status()
    return RenderInfo.model_validate(response.json())


# Lazy so Studio imports of RenderInfoClient do not run layout migration.
_app: FastAPI | None = None


def __getattr__(name: str):
    global _app
    if name == "app":
        if _app is None:
            _app = create_render_info_app()
        return _app
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
