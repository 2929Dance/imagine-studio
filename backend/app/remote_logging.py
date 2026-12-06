from __future__ import annotations

import logging
import queue
import threading
from typing import Callable

import httpx


class RemoteLogHandler(logging.Handler):
    def __init__(self, target: Callable[[], tuple[str, str] | None]):
        super().__init__(logging.WARNING)
        self._target = target
        self._queue: queue.Queue[str] = queue.Queue(maxsize=256)
        self._closed = False
        threading.Thread(target=self._send, name="runpod-log-forwarder", daemon=True).start()

    def emit(self, record: logging.LogRecord) -> None:
        try:
            self._queue.put_nowait(f"{record.levelname} {record.name}: {self.format(record)}")
        except queue.Full:
            pass

    def close(self) -> None:
        self._closed = True
        super().close()

    def _send(self) -> None:
        with httpx.Client(timeout=5) as client:
            while True:
                try:
                    line = self._queue.get(timeout=0.5)
                except queue.Empty:
                    if self._closed:
                        break
                    continue
                target = self._target()
                if target is None:
                    continue
                url, token = target
                try:
                    client.post(url + "/_imagine/backend-log",
                                headers={"Authorization": f"Bearer {token}"},
                                content=line.encode("utf8"))
                except httpx.HTTPError:
                    continue
