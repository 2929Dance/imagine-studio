"""llama.cpp (OpenAI-compatible) client used for prompt enhancement."""

from __future__ import annotations

import hashlib
import json
from collections.abc import AsyncIterator
from pathlib import Path

import httpx

PROMPT_DIR = Path(__file__).parent.parent / "llm_prompts"


def system_prompt(kind: str) -> tuple[str, str]:
    """Return (text, sha256) of the system prompt for 'image' or 'video'."""
    name = {"image": "image-system.txt", "video": "h3-system.txt"}[kind]
    text = (PROMPT_DIR / name).read_text(encoding="utf8").strip()
    return text, hashlib.sha256(text.encode()).hexdigest()[:16]


class LlmClient:
    def __init__(self, base_url: str = "http://127.0.0.1:8080", render_token: str = ""):
        headers = {"Authorization": f"Bearer {render_token}"} if render_token else {}
        self.render_token = render_token
        self.http = httpx.AsyncClient(base_url=base_url, timeout=300, headers=headers)

    async def aclose(self) -> None:
        await self.http.aclose()

    def configure(self, base_url: str, render_token: str = "") -> None:
        self.http.base_url = base_url
        self.render_token = render_token
        self.http.headers.pop("Authorization", None)
        if render_token:
            self.http.headers["Authorization"] = f"Bearer {render_token}"

    async def ok(self) -> bool:
        try:
            return (await self.http.get("/health", timeout=2)).status_code == 200
        except httpx.HTTPError:
            return False

    async def stream(self, system: str, user: str, seed: int, temperature: float = 1.0) -> AsyncIterator[str]:
        body = {
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "temperature": temperature,
            "seed": seed,
            "stream": True,
        }
        async with self.http.stream("POST", "/v1/chat/completions", json=body) as r:
            r.raise_for_status()
            async for line in r.aiter_lines():
                if not line.startswith("data:"):
                    continue
                payload = line[5:].strip()
                if payload == "[DONE]":
                    break
                choices = json.loads(payload).get("choices") or []
                delta = choices[0]["delta"].get("content") if choices else None
                if delta:
                    yield delta

    async def complete(self, system: str, user: str, seed: int, temperature: float = 1.0) -> str:
        r = await self.http.post(
            "/v1/chat/completions",
            json={
                "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
                "temperature": temperature,
                "seed": seed,
            },
        )
        r.raise_for_status()
        return r.json()["choices"][0]["message"]["content"].strip()
