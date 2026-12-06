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
    token = os.environ.get("IMAGINE_RENDER_TOKEN", "").strip()
    if not token:
        print("IMAGINE_RENDER_TOKEN is required. Generate a token in Studio Settings and paste it into Runpod.", file=sys.stderr)
        return 2
    if any(ch.isspace() for ch in token):
        print("IMAGINE_RENDER_TOKEN must not contain whitespace.", file=sys.stderr)
        return 2

    template = ROOT / "deploy/runpod/nginx.conf"
    nginx_conf = Path("/tmp/imagine-nginx.conf")
    nginx_conf.write_text(template.read_text(encoding="utf8").replace("__RENDER_TOKEN__", token), encoding="utf8")

    os.environ["IMAGINE_LLAMA_PORT"] = "18080"
    os.environ["IMAGINE_COMFY_PORT"] = "18188"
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
        "--render-host", "127.0.0.1",
        "--no-browser",
        "--llm-gpu-layers", os.environ.get("IMAGINE_LLM_GPU_LAYERS", "999"),
    ]
    if os.environ.get("IMAGINE_LLM_KV_OFFLOAD", "true").lower() not in ("1", "true", "yes", "on"):
        command.append("--no-llm-kv-offload")

    proxy = subprocess.Popen(["nginx", "-c", str(nginx_conf), "-g", "daemon off;"], cwd=ROOT)
    process = subprocess.Popen([str(arg) for arg in command], cwd=ROOT)

    def stop(signum, frame):
        process.terminate()
        proxy.terminate()

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    code = process.wait()
    proxy.terminate()
    proxy.wait(timeout=10)
    return code


if __name__ == "__main__":
    raise SystemExit(main())
