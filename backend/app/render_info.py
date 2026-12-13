"""Capability report served by the rendering computer and read by the Studio API.

The render launcher starts this alongside llama.cpp and ComfyUI. Studio asks it for
launch options that must match the GPU process (Low VRAM today; more fields can be added).
"""

from __future__ import annotations

import hmac
import logging
import os
import re
import time
from urllib.parse import urlsplit

import httpx
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ValidationError

from .config import Settings

log = logging.getLogger("imagine.render_info")

# Public port. Runpod/Vast publish this; the container may bind another port behind nginx.
RENDER_INFO_PORT = 8190
_RUNPOD_COMFY = re.compile(r"(https?)://([A-Za-z0-9_-]+)-8188\.proxy\.runpod\.net/?", re.IGNORECASE)


class RenderInfo(BaseModel):
    """What the rendering computer was launched with. Add fields as new launch options appear."""

    version: int = 1
    low_vram: bool = False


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


def create_render_info_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings()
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
        return RenderInfo(low_vram=settings.low_vram)

    return app


class RenderInfoClient:
    """Cached reader used by the Studio API. A miss keeps the last report, or leaves it unknown."""

    def __init__(self, comfy_url: str, render_token: str = ""):
        self.reported: bool | None = None
        self._fresh_until = 0.0
        self._warned = False
        self.http = httpx.AsyncClient(timeout=httpx.Timeout(2.0, connect=0.4))
        self.configure(comfy_url, render_token)

    def configure(self, comfy_url: str, render_token: str = "") -> None:
        self.base = render_info_url(comfy_url)
        self.http.headers.pop("Authorization", None)
        if render_token:
            self.http.headers["Authorization"] = f"Bearer {render_token}"
        self.reported = None
        self._fresh_until = 0.0
        self._warned = False

    async def aclose(self) -> None:
        await self.http.aclose()

    def low_vram(self, fallback: bool) -> bool:
        return fallback if self.reported is None else self.reported

    async def refresh(self) -> bool | None:
        return await refresh_render_info(self)


async def refresh_render_info(client: RenderInfoClient) -> bool | None:
    if time.monotonic() < client._fresh_until:
        return client.reported
    try:
        payload = await read_render_info(client.http, client.base)
    except (httpx.HTTPError, ValidationError, ValueError) as exc:
        if not client._warned:
            detail = str(exc).strip() or type(exc).__name__
            log.warning(
                "Could not read render capabilities at %s (%s). Using the last report or the local Low VRAM setting.",
                client.base, detail,
            )
            client._warned = True
        client._fresh_until = time.monotonic() + (10.0 if client.reported is not None else 30.0)
        return client.reported
    client.reported = payload.low_vram
    client._warned = False
    client._fresh_until = time.monotonic() + 10.0
    return client.reported


async def read_render_info(http: httpx.AsyncClient, base: str) -> RenderInfo:
    response = await http.get(base.rstrip("/") + "/api/render/info")
    response.raise_for_status()
    return RenderInfo.model_validate(response.json())


app = create_render_info_app()
