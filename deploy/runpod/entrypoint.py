"""Run Imagine Studio rendering services headlessly on a GPU container."""

from __future__ import annotations

import os
import signal
import subprocess
import sys
from pathlib import Path

ROOT = Path("/app")


def run(args: list[str]) -> subprocess.CompletedProcess:
    return subprocess.run([str(arg) for arg in args], cwd=ROOT)


def main() -> int:
    os.environ["UV_LINK_MODE"] = "copy"
    setup = [
        sys.executable, str(ROOT / "scripts/setup_backends.py"),
        "--skip-app", "--llama-tag", os.environ.get("LLAMA_TAG", "b12359"),
        "--llama-cuda", os.environ.get("LLAMA_CUDA", "13.5"),
        "--torch-index", os.environ.get("TORCH_INDEX", "cu130"),
    ]
    result = run(setup)
    if result.returncode:
        return result.returncode

    command = [
        sys.executable, str(ROOT / "scripts/launcher.py"),
        "--headless",
        "--rendering-only",
        "--render-host", os.environ.get("IMAGINE_RENDER_HOST", "0.0.0.0"),
        "--no-browser",
        "--llm-gpu-layers", os.environ.get("IMAGINE_LLM_GPU_LAYERS", "999"),
    ]
    if os.environ.get("IMAGINE_LLM_KV_OFFLOAD", "true").lower() not in ("1", "true", "yes", "on"):
        command.append("--no-llm-kv-offload")

    process = subprocess.Popen([str(arg) for arg in command], cwd=ROOT)

    def stop(signum, frame):
        process.terminate()

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    return process.wait()


if __name__ == "__main__":
    raise SystemExit(main())
