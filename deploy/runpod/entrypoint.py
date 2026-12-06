"""Run Imagine Studio rendering services headlessly on a GPU container."""

from __future__ import annotations

import os
import signal
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path("/app")


class BackendLogHandler(BaseHTTPRequestHandler):
    def do_POST(self):
        if self.path != "/_imagine/backend-log":
            self.send_error(404)
            return
        length = int(self.headers.get("content-length", "0") or 0)
        if length <= 0 or length > 64_000:
            self.send_error(413)
            return
        text = self.rfile.read(length).decode("utf8", errors="replace").rstrip()
        if text:
            print(f"[web-backend] {text}", flush=True)
        self.send_response(204)
        self.end_headers()

    def log_message(self, format, *args):
        pass


def start_log_receiver() -> ThreadingHTTPServer:
    server = ThreadingHTTPServer(("127.0.0.1", 19090), BackendLogHandler)
    threading.Thread(target=server.serve_forever, name="backend-log-receiver", daemon=True).start()
    return server


def configure_storage_paths() -> None:
    configured_models = os.environ.get("IMAGINE_MODELS_DIR")
    if configured_models:
        return
    os.environ["IMAGINE_MODELS_DIR"] = "/workspace/models"


def run(args: list[str], cwd: Path = ROOT) -> subprocess.CompletedProcess:
    return subprocess.run([str(arg) for arg in args], cwd=cwd)


def main() -> int:
    os.environ["UV_LINK_MODE"] = "copy"
    configure_storage_paths()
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
    log_receiver = start_log_receiver()
    process = subprocess.Popen([str(arg) for arg in command], cwd=ROOT)

    def stop(signum, frame):
        process.terminate()
        proxy.terminate()

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    code = process.wait()
    log_receiver.shutdown()
    log_receiver.server_close()
    proxy.terminate()
    try:
        proxy.wait(timeout=10)
    except subprocess.TimeoutExpired:
        proxy.kill()
        proxy.wait(timeout=5)
    return code


if __name__ == "__main__":
    raise SystemExit(main())
