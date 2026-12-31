"""Minimal async ComfyUI client: queue a prompt, stream progress/previews, fetch outputs."""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import struct
import uuid
from collections.abc import AsyncIterator

import httpx
import websockets

log = logging.getLogger("imagine.comfy")


class ComfyError(RuntimeError):
    pass


class ComfyClient:
    def __init__(self, base_url: str = "http://127.0.0.1:8188", render_token: str = ""):
        self.base = base_url.rstrip("/")
        self.client_id = uuid.uuid4().hex
        headers = {"Authorization": f"Bearer {render_token}"} if render_token else {}
        self.render_token = render_token
        self.http = httpx.AsyncClient(base_url=self.base, timeout=60, headers=headers)

    async def aclose(self) -> None:
        await self.http.aclose()

    def configure(self, base_url: str, render_token: str = "") -> None:
        self.base = base_url.rstrip("/")
        self.http.base_url = self.base
        self.render_token = render_token
        self.http.headers.pop("Authorization", None)
        if render_token:
            self.http.headers["Authorization"] = f"Bearer {render_token}"

    async def upload_image(self, name: str, data: bytes, mime: str = "image/png") -> str:
        """Upload into ComfyUI's input folder (also used for videos); returns the name to reference in a graph."""
        r = await self.http.post("/api/upload/image", files={"image": (name, data, mime)}, data={"overwrite": "true"})
        r.raise_for_status()
        j = r.json()
        return f"{j['subfolder']}/{j['name']}" if j.get("subfolder") else j["name"]

    async def ok(self) -> bool:
        try:
            return (await self.http.get("/api/system_stats", timeout=2)).status_code == 200
        except httpx.HTTPError:
            return False

    async def interrupt(self) -> None:
        await self.http.post("/api/interrupt")

    async def cuda_vram(self) -> tuple[int | None, int | None]:
        """(vram_free, vram_total) bytes from /api/system_stats, or (None, None) when unavailable."""
        try:
            r = await self.http.get("/api/system_stats", timeout=5)
            r.raise_for_status()
            devices = r.json().get("devices") or []
            if not devices:
                return None, None
            d0 = devices[0]
            return int(d0.get("vram_free") or 0), int(d0.get("vram_total") or 0) or None
        except (httpx.HTTPError, TypeError, ValueError, IndexError, KeyError):
            return None, None

    async def cuda_vram_free(self) -> int | None:
        """Bytes of free CUDA VRAM from /api/system_stats, or None when unavailable."""
        free, _ = await self.cuda_vram()
        return free

    async def free_memory(
        self,
        *,
        unload_models: bool = True,
        free_memory: bool = True,
        wait: bool = True,
        timeout: float = 60.0,
        min_gain: int = 256 * 1024 * 1024,
    ) -> bool:
        """Ask ComfyUI to drop loaded models and empty the CUDA cache (POST /api/free).

        ComfyUI only sets queue flags; unload runs asynchronously on the prompt worker.
        When wait=True, poll until free VRAM rises by min_gain, or settles (already empty).
        Returns True when unload looks done, False on timeout.
        """
        before, total = await self.cuda_vram() if wait else (None, None)
        r = await self.http.post(
            "/api/free",
            json={"unload_models": unload_models, "free_memory": free_memory},
            timeout=120,
        )
        r.raise_for_status()
        if not wait:
            return True
        # Already mostly free — /api/free was still sent; no need to wait for a gain.
        if before is not None and total and before >= int(total * 0.85):
            return True
        deadline = asyncio.get_running_loop().time() + timeout
        last: int | None = before
        stable = 0
        while asyncio.get_running_loop().time() < deadline:
            free = await self.cuda_vram_free()
            if free is not None:
                if before is None or free >= before + min_gain:
                    return True
                # No further change: unload finished with little/no gain (already empty).
                if last is not None and abs(free - last) < 16 * 1024 * 1024:
                    stable += 1
                    if stable >= 3:
                        return True
                else:
                    stable = 0
                last = free
            await asyncio.sleep(0.2)
        log.warning(
            "ComfyUI /api/free returned but VRAM did not settle within %.1fs (before=%s total=%s)",
            timeout,
            before,
            total,
        )
        return False

    async def has_node(self, name: str) -> bool | None:
        """Whether ComfyUI has loaded a node class, or None when it cannot be asked."""
        try:
            r = await self.http.get(f"/api/object_info/{name}", timeout=5)
            r.raise_for_status()
            return name in r.json()
        except (httpx.HTTPError, TypeError, ValueError):
            return None

    async def scheduler_names(self) -> list[str] | None:
        """The schedulers BasicScheduler accepts, or None when ComfyUI cannot be asked."""
        try:
            r = await self.http.get("/api/object_info/BasicScheduler", timeout=5)
            r.raise_for_status()
            spec = r.json()["BasicScheduler"]["input"]["required"]["scheduler"]
            return spec[0] if isinstance(spec[0], list) else spec[1]["options"]  # old and new object_info formats
        except (httpx.HTTPError, KeyError, IndexError, TypeError, ValueError):
            return None

    def _combo_choices(self, node: dict, field: str) -> list:
        spec = node["input"]["required"][field]
        return spec[0] if isinstance(spec[0], list) else spec[1]["options"]

    async def refmod_names(self) -> list[str]:
        """RefMods discovered by ComfyUI, including subfolders and extra model paths."""
        from .workflows import posix_comfy_path

        try:
            r = await self.http.get("/api/object_info/H3RefModLoader", timeout=5)
            r.raise_for_status()
            choices = self._combo_choices(r.json()["H3RefModLoader"], "mod")
            return sorted({posix_comfy_path(name) for name in choices if isinstance(name, str)})
        except (httpx.HTTPError, KeyError, IndexError, TypeError, ValueError):
            return []

    async def lora_names(self) -> list[str]:
        """LoRAs known to ComfyUI's model loader."""
        from .workflows import posix_comfy_path

        try:
            r = await self.http.get("/api/object_info/LoraLoaderModelOnly", timeout=5)
            r.raise_for_status()
            choices = self._combo_choices(r.json()["LoraLoaderModelOnly"], "lora_name")
            return sorted({posix_comfy_path(name) for name in choices if isinstance(name, str)})
        except (httpx.HTTPError, KeyError, IndexError, TypeError, ValueError):
            return []

    async def fetch(self, filename: str, subfolder: str = "", type_: str = "output") -> bytes:
        r = await self.http.get("/api/view", params={"filename": filename, "subfolder": subfolder, "type": type_})
        r.raise_for_status()
        return r.content

    async def run(self, graph: dict, preview_method: str = "auto", *, model_path_sep: str = "/") -> AsyncIterator[dict]:
        """Yield events: queued / start / node / progress / preview / done. Raises ComfyError on failure.

        model_path_sep comes from the render-host capability report (ComfyUI nested combo separator).
        """
        from .workflows import localize_graph_paths

        graph = localize_graph_paths(graph, model_path_sep)
        ws_url = self.base.replace("http", "ws", 1) + f"/ws?clientId={self.client_id}"
        kwargs = {"max_size": None}
        if self.render_token:
            kwargs["additional_headers"] = {"Authorization": f"Bearer {self.render_token}"}
        async with websockets.connect(ws_url, **kwargs) as ws:
            r = await self.http.post(
                "/api/prompt",
                json={"prompt": graph, "client_id": self.client_id, "extra_data": {"preview_method": preview_method}},
            )
            if r.status_code != 200:
                raise ComfyError(f"/api/prompt rejected: {r.text}")
            pid = r.json()["prompt_id"]
            yield {"type": "queued", "prompt_id": pid}

            finished = False
            try:
                async for msg in ws:
                    if isinstance(msg, bytes):
                        kind, fmt = struct.unpack(">II", msg[:8])
                        if kind == 1:  # PREVIEW_IMAGE
                            yield {"type": "preview", "mime": "image/jpeg" if fmt == 1 else "image/png", "data": msg[8:]}
                        elif kind == 4:  # PREVIEW_IMAGE_WITH_METADATA: u32 meta length, json, image
                            n = struct.unpack(">I", msg[8:12])[0]
                            meta = json.loads(msg[12 : 12 + n])
                            yield {"type": "preview", "mime": meta.get("image_type", "image/jpeg"), "data": msg[12 + n :]}
                        continue
                    m = json.loads(msg)
                    d = m.get("data", {})
                    if d.get("prompt_id") not in (None, pid):
                        continue
                    t = m["type"]
                    if t == "kj_preview_override":  # KJNodes video previews (animated mp4/webp), base64 in JSON
                        if d.get("image"):
                            yield {"type": "preview", "mime": d.get("mime", "image/jpeg"), "data": base64.b64decode(d["image"]),
                                   "step": d.get("step"), "total": d.get("total")}
                    elif t == "execution_start":
                        yield {"type": "start"}
                    elif t == "executing" and d.get("node"):
                        yield {"type": "node", "node": d["node"]}
                    elif t == "progress":
                        yield {"type": "progress", "node": d.get("node"), "value": d["value"], "max": d["max"]}
                    elif t == "execution_error":
                        raise ComfyError(f"{d.get('node_type')}: {d.get('exception_message')}")
                    elif t == "execution_interrupted":
                        raise ComfyError("interrupted")
                    elif t == "execution_success":
                        finished = True
                        break
            except websockets.ConnectionClosed as e:
                raise ComfyError(f"lost the connection to ComfyUI: {e}") from e
            if not finished:
                raise ComfyError("ComfyUI closed the connection before the job finished")
            history = (await self.http.get(f"/api/history/{pid}")).json()
            if pid not in history:
                raise ComfyError("ComfyUI has no record of the finished job")
            yield {"type": "done", "outputs": history[pid]["outputs"]}
