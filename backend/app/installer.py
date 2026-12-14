"""Downloads the model files listed in models.json into the models directory, with progress for the settings page."""

from __future__ import annotations

import asyncio
import argparse
import errno
import json
import logging
import os
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

import httpx
from pydantic import BaseModel

from .config import Settings

log = logging.getLogger("imagine.installer")

Profile = Literal["sfw", "nsfw"]
CHUNK = 1 << 20


@dataclass
class Item:
    dest: str
    note: str
    url: str
    profile: str | None = None
    civitai: bool = False
    credit_url: str = ""


class ItemStatus(BaseModel):
    id: str
    note: str
    profile: str | None
    status: Literal["present", "missing", "remote", "queued", "downloading", "error"]
    bytes: int = 0
    total: int | None = None
    error: str | None = None
    needs_token: bool = False
    url: str = ""


class SetupStatus(BaseModel):
    profile: Profile
    running: bool
    ready: bool  # every profile file is present, or downloads are disabled
    items: list[ItemStatus]
    downloads_enabled: bool = True


def saved_profile(path: Path) -> Profile | None:
    try:
        profile = json.loads(path.read_text(encoding="utf8")).get("profile")
    except (OSError, ValueError, AttributeError):
        return None
    return profile if profile in ("sfw", "nsfw") else None


def load_items(manifest: Path) -> list[Item]:
    items = []
    for m in json.loads(manifest.read_text(encoding="utf8")):
        url = m.get("url") or f"https://huggingface.co/{m['repo']}/resolve/main/{m['file']}"
        credit_url = m.get("page") or (f"https://huggingface.co/{m['repo']}" if m.get("repo") else url)
        items.append(Item(m["dest"], m.get("note", ""), url, m.get("profile"), "civitai.com" in url, credit_url))
    return items


class Installer:
    def __init__(self, settings: Settings, transport: httpx.AsyncBaseTransport | None = None):
        self.settings = settings
        if not settings.web_only:
            from .models_layout import ensure_model_layout
            ensure_model_layout(settings.models_dir)
        self.items = load_items(settings.models_manifest) if (
            not settings.web_only or settings.models_manifest.is_file()
        ) else []
        self._transport = transport
        self._state: dict[str, dict] = {}
        self._task: asyncio.Task | None = None
        self._token: str | None = None  # kept in memory only

    @property
    def _profile_file(self) -> Path:
        return self.settings.data_dir / "setup.json"

    def profile(self) -> Profile:
        profile = saved_profile(self._profile_file)
        if profile:
            return profile
        # an existing install keeps the profile it was set up with
        return "nsfw" if any((self.settings.models_dir / i.dest).exists() for i in self.items if i.profile == "nsfw") else "sfw"

    def _path(self, item: Item) -> Path:
        return self.settings.models_dir / item.dest

    def status(self, profile: Profile | None = None) -> SetupStatus:
        profile = profile or self.profile()
        out = []
        for i in self.items:
            if i.profile and i.profile != profile:
                continue
            st = self._state.get(i.dest, {})
            present = self._path(i).exists()
            out.append(ItemStatus(
                id=i.dest, note=i.note, profile=i.profile, url=i.credit_url or i.url,
                status="present" if present else "remote" if self.settings.web_only else st.get("status", "missing"),
                bytes=st.get("bytes", 0), total=st.get("total"), error=None if present else st.get("error"),
                needs_token=not self.settings.web_only and i.civitai and not present and not self._token_for(i),
            ))
        return SetupStatus(profile=profile, running=self.running,
                           ready=self.settings.web_only or all(x.status == "present" for x in out),
                           items=out, downloads_enabled=not self.settings.web_only)

    @property
    def running(self) -> bool:
        return self._task is not None and not self._task.done()

    def select_profile(self, profile: Profile) -> SetupStatus:
        if self.running:
            raise RuntimeError("a download is already running")
        self.settings.data_dir.mkdir(parents=True, exist_ok=True)
        self._profile_file.write_text(json.dumps({"profile": profile}), encoding="utf8")
        return self.status(profile)

    def _token_for(self, item: Item) -> str | None:
        return self._token or os.environ.get("CIVITAI_TOKEN") if item.civitai else os.environ.get("HF_TOKEN")

    def start(self, profile: Profile, civitai_token: str | None = None) -> None:
        if self.settings.web_only:
            raise RuntimeError("Model downloads are disabled in web-only mode; install models on the rendering machine.")
        if self.running:
            raise RuntimeError("a download is already running")
        self.select_profile(profile)
        if civitai_token and civitai_token.strip():
            self._token = civitai_token.strip()
        todo = [i for i in self.items if (not i.profile or i.profile == profile) and not self._path(i).exists()]
        for i in todo:
            self._state[i.dest] = {"status": "queued"}
        self._task = asyncio.create_task(self._run(todo))

    async def cancel(self) -> None:
        if self.running:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)
        for st in self._state.values():
            if st.get("status") in ("queued", "downloading"):
                st["status"] = "missing"

    async def _run(self, todo: list[Item]) -> None:
        async with httpx.AsyncClient(follow_redirects=True, timeout=httpx.Timeout(30, read=None), transport=self._transport) as client:
            for item in todo:
                st = self._state[item.dest]
                if item.civitai and not self._token_for(item):
                    st.update(status="error", error="needs a Civitai API token")
                    continue
                try:
                    st.update(status="downloading", error=None)
                    await self._download(client, item, st)
                    st.update(status="present")
                except asyncio.CancelledError:
                    raise
                except Exception as e:  # keep going so one bad file does not block the rest
                    log.warning("download of %s failed: %s", item.dest, e)
                    st.update(status="error", error=str(e) or type(e).__name__)

    async def _download(self, client: httpx.AsyncClient, item: Item, st: dict) -> None:
        dest = self._path(item)
        dest.parent.mkdir(parents=True, exist_ok=True)
        part = dest.with_name(dest.name + ".part")
        have = part.stat().st_size if part.exists() else 0
        headers = {}
        if token := self._token_for(item):
            headers["Authorization"] = f"Bearer {token}"
        if have:
            headers["Range"] = f"bytes={have}-"
        async with client.stream("GET", item.url, headers=headers) as r:
            if r.status_code in (401, 403):
                raise RuntimeError("access denied" + (" - check the Civitai API token" if item.civitai else " (gated repo? set HF_TOKEN)"))
            if r.status_code == 416:  # the partial file is at least as long as the real one
                total = r.headers.get("content-range", "").rpartition("/")[2]
                if total.isdigit() and int(total) != have:
                    part.unlink(missing_ok=True)  # stale or corrupt: start over on the next run
                    raise RuntimeError("the partial download did not match the file; run it again")
                self._publish(part, dest)
                return
            r.raise_for_status()
            resumed = r.status_code == 206
            if not resumed:
                have = 0
            length = int(r.headers.get("content-length", 0)) or None
            st.update(bytes=have, total=have + length if length else None)
            with part.open("ab" if resumed else "wb") as f:
                async for chunk in r.aiter_bytes(CHUNK):
                    f.write(chunk)
                    st["bytes"] += len(chunk)
        if st.get("total") and st["bytes"] < st["total"]:
            raise RuntimeError("download was cut short; run it again to resume")
        self._publish(part, dest)

    @staticmethod
    def _publish(part: Path, dest: Path) -> None:
        try:
            part.replace(dest)
        except PermissionError:
            shutil.copyfile(part, dest)
            part.unlink()
        except OSError as exc:
            if exc.errno not in (errno.EPERM, errno.EXDEV, errno.EOPNOTSUPP):
                raise
            shutil.copyfile(part, dest)
            part.unlink()


async def download_profile(profile: Profile) -> int:
    """Download one profile non-interactively, suitable for containers and automation."""
    settings = Settings()
    if settings.web_only:
        print("Model download is disabled in web-only mode.", file=sys.stderr)
        return 2
    installer = Installer(settings)
    installer.start(profile, civitai_token=None)
    last_line = ""
    while installer.running:
        for item in installer.status(profile).items:
            if item.status != "downloading":
                continue
            if item.total:
                percent = min(100, item.bytes * 100 / item.total)
                line = f"Downloading {item.id}: {item.bytes / 1024**3:.2f}/{item.total / 1024**3:.2f} GB ({percent:.0f}%)"
            else:
                line = f"Downloading {item.id}: {item.bytes / 1024**3:.2f} GB"
            if line != last_line:
                print(line, flush=True)
                last_line = line
            break
        await asyncio.sleep(1)
    status = installer.status(profile)
    errors = [item for item in status.items if item.status == "error"]
    if errors:
        for item in errors:
            print(f"{item.id}: {item.error}", file=sys.stderr)
        return 1
    print(f"Model profile '{profile}' is ready.")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Download an Imagine Studio model profile.")
    parser.add_argument("profile", choices=("sfw", "nsfw"))
    args = parser.parse_args(argv)
    return asyncio.run(download_profile(args.profile))


if __name__ == "__main__":
    raise SystemExit(main())
