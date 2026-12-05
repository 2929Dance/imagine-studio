"""Download model files without starting the Studio frontend."""

from __future__ import annotations

import argparse
import asyncio
import getpass
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.config import Settings  # noqa: E402
from app.installer import Installer  # noqa: E402


def _size(value: int) -> str:
    if value >= 1_000_000_000:
        return f"{value / 1_000_000_000:.1f} GB"
    if value >= 1_000_000:
        return f"{value / 1_000_000:.1f} MB"
    return f"{value / 1_000:.0f} KB"


async def download(profile: str | None, token: str | None) -> int:
    installer = Installer(Settings(web_only=False))
    profile = profile or installer.profile()
    status = installer.status(profile)
    missing = [item for item in status.items if item.status != "present"]
    if not missing:
        print(f"{profile.upper()} model profile is already installed.")
        return 0

    if any(item.needs_token for item in missing) and not token:
        if not sys.stdin.isatty():
            print("Set CIVITAI_TOKEN for the NSFW Civitai downloads.", file=sys.stderr)
            return 2
        token = getpass.getpass("Civitai API token: ").strip() or None

    installer.start(profile, token)
    previous: dict[str, tuple[str, int]] = {}
    try:
        while installer.running:
            await asyncio.sleep(0.2)
            for item in installer.status(profile).items:
                state = (item.status, item.bytes)
                if state == previous.get(item.id):
                    continue
                previous[item.id] = state
                if item.status == "downloading":
                    progress = f"{_size(item.bytes)} / {_size(item.total)}" if item.total else _size(item.bytes)
                    print(f"Downloading {item.note or item.id}: {progress}", flush=True)
                elif item.status == "error":
                    print(f"Failed {item.id}: {item.error}", file=sys.stderr, flush=True)
                elif item.status == "present":
                    print(f"Ready {item.note or item.id}", flush=True)
        await installer._task
    except (KeyboardInterrupt, asyncio.CancelledError):
        await installer.cancel()
        print("\nDownload cancelled; rerun the command to resume partial files.", file=sys.stderr)
        return 130

    final = installer.status(profile)
    failed = [item for item in final.items if item.status != "present"]
    if failed:
        print(f"{len(failed)} file(s) still need attention:", file=sys.stderr)
        for item in failed:
            print(f"- {item.note or item.id}: {item.error or item.status}", file=sys.stderr)
        return 1
    print(f"{profile.upper()} model profile is ready.")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Download Imagine Studio models without starting the frontend.")
    parser.add_argument("profile", nargs="?", choices=("sfw", "nsfw"), help="Model profile; defaults to the saved profile")
    args = parser.parse_args()
    return asyncio.run(download(args.profile, os.environ.get("CIVITAI_TOKEN")))


if __name__ == "__main__":
    raise SystemExit(main())
