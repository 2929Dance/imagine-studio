"""In-process pub/sub for job events (SSE). Keeps per-job history so late subscribers catch up."""

from __future__ import annotations

import asyncio
from collections import OrderedDict
from collections.abc import AsyncIterator

TERMINAL = {"done", "failed", "cancelled"}
MAX_JOBS_KEPT = 50


class EventBus:
    def __init__(self) -> None:
        self._history: OrderedDict[str, list[tuple[str, dict]]] = OrderedDict()
        self._subs: dict[str, set[asyncio.Queue]] = {}
        self._global: set[asyncio.Queue] = set()
        self.last_preview: dict[str, dict] = {}

    def known(self, job_id: str) -> bool:
        return job_id in self._history

    def publish(self, job_id: str, name: str, data: dict) -> None:
        if name == "preview":  # large and only the latest matters; not kept in history
            self.last_preview[job_id] = data
        else:
            self._history.setdefault(job_id, []).append((name, data))
            while len(self._history) > MAX_JOBS_KEPT:
                old, _ = self._history.popitem(last=False)
                self.last_preview.pop(old, None)
        for q in list(self._subs.get(job_id, ())):
            q.put_nowait((name, data))

    def publish_global(self, name: str, data: dict) -> None:
        for q in list(self._global):
            q.put_nowait((name, data))

    @staticmethod
    def _is_terminal(name: str, data: dict) -> bool:
        return name == "status" and data.get("status") in TERMINAL

    async def subscribe(self, job_id: str) -> AsyncIterator[tuple[str, dict]]:
        """Replay history, then stream live events until the job reaches a terminal status."""
        q: asyncio.Queue = asyncio.Queue()
        self._subs.setdefault(job_id, set()).add(q)
        backlog = list(self._history.get(job_id, ()))
        preview = self.last_preview.get(job_id)
        try:
            for name, data in backlog:
                yield name, data
            if backlog and self._is_terminal(*backlog[-1]):
                return
            if preview:
                yield "preview", preview
            while True:
                name, data = await q.get()
                yield name, data
                if self._is_terminal(name, data):
                    return
        finally:
            self._subs[job_id].discard(q)

    async def subscribe_all(self) -> AsyncIterator[tuple[str, dict]]:
        q: asyncio.Queue = asyncio.Queue()
        self._global.add(q)
        try:
            while True:
                yield await q.get()
        finally:
            self._global.discard(q)
