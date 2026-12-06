"""Run Imagine Studio rendering services headlessly on a GPU container."""

from __future__ import annotations

import os
import shutil
import signal
import subprocess
import sys
from pathlib import Path

ROOT = Path("/app")
BAKED_ENGINES = Path("/opt/imagine-engines")


def configure_storage_paths() -> None:
    configured_models = os.environ.get("IMAGINE_MODELS_DIR")
    global_root = Path("/runpod-volume")
    if configured_models:
        return
    if global_root.is_dir():
        os.environ["IMAGINE_MODELS_DIR"] = str(global_root / "models")
    else:
        print("WARNING: /runpod-volume is not mounted; using /workspace/models for this Pod.", flush=True)
        os.environ["IMAGINE_MODELS_DIR"] = "/workspace/models"


def seed_engines() -> None:
    target = Path(os.environ.get("IMAGINE_ENGINES_DIR", "/workspace/engines"))
    if not BAKED_ENGINES.is_dir():
        return
    target.mkdir(parents=True, exist_ok=True)
    for source in BAKED_ENGINES.iterdir():
        destination = target / source.name
        if not destination.exists():
            print(f"Seeding {source.name} from the container image.", flush=True)
            copy_seed(source, destination)


def copy_seed(source: Path, destination: Path) -> None:
    destination.mkdir(parents=True, exist_ok=True)
    for path in source.iterdir():
        target = destination / path.name
        if path.is_symlink():
            if not target.exists():
                target.symlink_to(path.readlink())
        elif path.is_dir():
            copy_seed(path, target)
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, target)
            if path.stat().st_mode & 0o111:
                try:
                    target.chmod(0o755)
                except PermissionError:
                    pass


def run(args: list[str], cwd: Path = ROOT) -> subprocess.CompletedProcess:
    return subprocess.run([str(arg) for arg in args], cwd=cwd)


def main() -> int:
    os.environ["UV_LINK_MODE"] = "copy"
    configure_storage_paths()
    seed_engines()
    token = os.environ.get("IMAGINE_RENDER_TOKEN", "").strip()
    if not token:
        print("IMAGINE_RENDER_TOKEN is required. Generate a token in Studio Settings and paste it into Runpod.", file=sys.stderr)
        return 2
    if any(ch.isspace() for ch in token):
        print("IMAGINE_RENDER_TOKEN must not contain whitespace.", file=sys.stderr)
        return 2
    if len(token) < 32:
        print("IMAGINE_RENDER_TOKEN must be at least 32 characters.", file=sys.stderr)
        return 2

    tls_cert = os.environ.get("IMAGINE_RENDER_TLS_CERT", "").strip()
    tls_key = os.environ.get("IMAGINE_RENDER_TLS_KEY", "").strip()
    if bool(tls_cert) != bool(tls_key):
        print("Set both IMAGINE_RENDER_TLS_CERT and IMAGINE_RENDER_TLS_KEY for HTTPS.", file=sys.stderr)
        return 2
    if tls_cert:
        if not Path(tls_cert).is_file() or not Path(tls_key).is_file():
            print("IMAGINE_RENDER_TLS_CERT and IMAGINE_RENDER_TLS_KEY must point to existing files.", file=sys.stderr)
            return 2
        tls_listen8080 = "8080 ssl"
        tls_listen8188 = "8188 ssl"
        tls_cert_lines = f"ssl_certificate {tls_cert};\n        ssl_certificate_key {tls_key};"
    else:
        tls_listen8080 = "8080"
        tls_listen8188 = "8188"
        tls_cert_lines = ""

    template = ROOT / "deploy/runpod/nginx.conf"
    nginx_conf = Path("/tmp/imagine-nginx.conf")
    nginx_conf.write_text(
        template.read_text(encoding="utf8")
        .replace("__RENDER_TOKEN__", token)
        .replace("__TLS_LISTEN_8080__", tls_listen8080)
        .replace("__TLS_LISTEN_8188__", tls_listen8188)
        .replace("__TLS_CERT_LINES__", tls_cert_lines),
        encoding="utf8",
    )

    os.environ["IMAGINE_LLAMA_PORT"] = "18080"
    os.environ["IMAGINE_COMFY_PORT"] = "18188"
    setup = [
        sys.executable, str(ROOT / "scripts/setup_backends.py"),
        "--skip-app", "--llama-tag", os.environ.get("LLAMA_TAG", "b12359"),
        "--llama-cuda", os.environ.get("LLAMA_CUDA", "12.8"),
        "--torch-index", os.environ.get("TORCH_INDEX", "cu130"),
    ]
    result = run(setup)
    if result.returncode:
        return result.returncode

    profile = os.environ.get("IMAGINE_MODEL_PROFILE", "sfw").strip().lower()
    if profile not in ("sfw", "nsfw"):
        print("IMAGINE_MODEL_PROFILE must be 'sfw' or 'nsfw'.", file=sys.stderr)
        return 2
    auto_download = os.environ.get("IMAGINE_AUTODOWNLOAD_MODELS", "true").lower() not in ("0", "false", "no", "off")
    if auto_download:
        if profile == "nsfw" and not os.environ.get("CIVITAI_TOKEN", "").strip():
            print("NSFW Runpod model downloads require CIVITAI_TOKEN.", file=sys.stderr)
            return 2
        download = [
            "uv", "run", "--project", str(ROOT / "backend"),
            "python", "-m", "app.installer", profile,
        ]
        result = run(download, cwd=ROOT / "backend")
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
    try:
        proxy.wait(timeout=10)
    except subprocess.TimeoutExpired:
        proxy.kill()
        proxy.wait(timeout=5)
    return code


if __name__ == "__main__":
    raise SystemExit(main())
