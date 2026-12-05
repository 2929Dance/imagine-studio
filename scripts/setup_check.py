"""Report missing setup pieces for the selected launcher mode."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def selected_mode(mode: str | None, rendering_only: bool) -> str:
    if rendering_only:
        return "render" if mode is None else mode
    if mode:
        return mode
    try:
        saved = json.loads((ROOT / "engines" / "launcher" / "settings.json").read_text(encoding="utf8"))
        if saved.get("mode") in {"all", "render", "web"}:
            return saved["mode"]
    except (OSError, ValueError, AttributeError):
        pass
    return "all"


def missing_setup(mode: str) -> list[str]:
    missing = []
    if mode in {"all", "web"}:
        if not (ROOT / "backend" / ".venv").is_dir():
            missing.append("Backend dependencies")
        if not (ROOT / "frontend" / "node_modules").is_dir():
            missing.append("Frontend dependencies")
    if mode in {"all", "render"}:
        comfy_python = ROOT / "engines" / "ComfyUI" / ".venv" / (
            "Scripts/python.exe" if os.name == "nt" else "bin/python"
        )
        llama = ROOT / "engines" / "llama.cpp" / (
            "llama-server.exe" if os.name == "nt" else "llama-server"
        )
        if not comfy_python.is_file():
            missing.append("ComfyUI")
        if not llama.is_file():
            missing.append("llama.cpp")
    return missing


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", choices=("all", "render", "web"))
    parser.add_argument("--rendering-only", action="store_true")
    args = parser.parse_args(argv)
    mode = selected_mode(args.mode, args.rendering_only)
    print(mode)
    for item in missing_setup(mode):
        print(item)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
