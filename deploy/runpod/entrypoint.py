"""Run Imagine Studio rendering services headlessly on a GPU container."""

from __future__ import annotations

import os
import shutil
import signal
import subprocess
import sys
import threading
from pathlib import Path

ROOT = Path("/app")
ENGINE_LOG_FILES = {
    "llama-out": ROOT / "engines/logs/llama.out.log",
    "llama-err": ROOT / "engines/logs/llama.err.log",
    "comfy-out": ROOT / "engines/logs/comfy.out.log",
    "comfy-err": ROOT / "engines/logs/comfy.err.log",
    "info-out": ROOT / "engines/logs/info.out.log",
    "info-err": ROOT / "engines/logs/info.err.log",
}


def configure_storage_paths() -> None:
    configured_models = os.environ.get("IMAGINE_MODELS_DIR")
    if configured_models:
        return
    os.environ["IMAGINE_MODELS_DIR"] = "/workspace/models"


def pod_local_model_paths(profile: str) -> list[Path]:
    def parse(values: list[str]) -> list[Path]:
        paths = [Path(value) for value in values if value]
        if any(path.is_absolute() or ".." in path.parts for path in paths):
            raise ValueError("IMAGINE_COMFY_LOCAL_MODELS must contain relative model paths")
        return paths

    configured = os.environ.get("IMAGINE_COMFY_LOCAL_MODELS")
    if configured is not None:
        return parse([value.strip() for value in configured.split(",")])
    legacy_text_encoder = os.environ.get("IMAGINE_COMFY_LOCAL_TEXT_ENCODER")
    if legacy_text_encoder is not None:
        value = legacy_text_encoder.strip()
        return parse([str(Path("text_encoders") / value)]) if value else []
    paths = [
        Path("text_encoders/qwen3vl_32b_minimax_h3_int4_convrot.safetensors"),
        Path("text_encoders/qwen3.5_9b_w4a8_gptq.safetensors"),
        Path("diffusion_models/motiontie_v2Sing_hybrid_turbo_int8_minmaxxed.safetensors"),
        Path("vae/minimax_h3_sol_vae_int8_convrot.safetensors"),
        Path("vae/minimax_h3_video_vae_mt_fp16.safetensors"),
        Path("vae/minimax_h3_audio_vae_mt_fp32.safetensors"),
        Path("vae_approx/taeh3.safetensors"),
        Path("vae/flux2-vae_small.safetensors"),
    ]
    if profile == "nsfw":
        paths.append(Path("diffusion_models/Moody-Moss-Mix-V6_00001__clean-fp8.safetensors"))
    else:
        paths.append(Path("diffusion_models/moss_image_sft_int8_convrot.safetensors"))
    return parse([str(path) for path in paths])


def stage_file_on_pod_disk(source: Path, destination: Path) -> None:
    if destination.is_file() and destination.stat().st_size == source.stat().st_size:
        print(f"Pod-disk model is ready: {destination}", flush=True)
        return

    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_suffix(destination.suffix + ".part")
    total = source.stat().st_size
    copied = 0
    report_at = 0
    print(f"Staging model on Pod disk: {source} -> {destination}", flush=True)
    with source.open("rb") as src, temporary.open("wb") as dst:
        while chunk := src.read(8 * 1024 * 1024):
            dst.write(chunk)
            copied += len(chunk)
            if copied >= report_at:
                gib = copied / (1024 ** 3)
                percent = copied * 100 / total
                print(f"  {source.name}: {gib:.2f} GiB ({percent:.1f}%)", flush=True)
                report_at = copied + 2 * 1024 ** 3
        dst.flush()
        os.fsync(dst.fileno())
    temporary.replace(destination)
    print(f"Pod-disk model staging complete: {destination}", flush=True)


def stage_models_on_pod_disk(profile: str) -> None:
    models = Path(os.environ["IMAGINE_MODELS_DIR"])
    engines = Path(os.environ.get("IMAGINE_ENGINES_DIR", "/opt/imagine-engines"))
    comfy_models = engines / "ComfyUI" / "models"
    pending: list[tuple[Path, Path]] = []
    for relative in pod_local_model_paths(profile):
        source = models / relative
        destination = comfy_models / relative
        if not source.is_file():
            print(f"Skipping Pod-disk model staging: {source} is not available.", flush=True)
            continue
        if not destination.is_file() or destination.stat().st_size != source.stat().st_size:
            pending.append((source, destination))
    if not pending:
        return
    required = sum(source.stat().st_size for source, _ in pending)
    engines.mkdir(parents=True, exist_ok=True)
    free = shutil.disk_usage(engines).free
    reserve = 2 * 1024 ** 3
    if required + reserve > free:
        print(
            f"Skipping Pod-disk model staging: {required / 1024 ** 3:.1f} GiB required, "
            f"{free / 1024 ** 3:.1f} GiB free, 2.0 GiB reserve required.",
            flush=True,
        )
        return
    for source, destination in pending:
        stage_file_on_pod_disk(source, destination)


def run(args: list[str], cwd: Path = ROOT) -> subprocess.CompletedProcess:
    return subprocess.run([str(arg) for arg in args], cwd=cwd)


def stream_engine_logs(stop: threading.Event) -> None:
    offsets = {name: 0 for name in ENGINE_LOG_FILES}
    pending = {name: "" for name in ENGINE_LOG_FILES}
    while not stop.is_set():
        for name, path in ENGINE_LOG_FILES.items():
            if not path.is_file():
                offsets[name] = 0
                continue
            try:
                with path.open("rb") as stream:
                    if path.stat().st_size < offsets[name]:
                        offsets[name] = 0
                    stream.seek(offsets[name])
                    data = stream.read()
                    offsets[name] = stream.tell()
            except OSError:
                continue
            if not data:
                continue
            text = pending[name] + data.decode("utf8", errors="replace")
            lines = text.splitlines(keepends=True)
            pending[name] = ""
            for line in lines:
                if not line.endswith(("\n", "\r")):
                    pending[name] = line
                    continue
                print(f"[{name}] {line.rstrip()}", flush=True)
        stop.wait(0.25)


def main() -> int:
    os.environ["UV_LINK_MODE"] = "copy"
    configure_storage_paths()
    token = os.environ.get("IMAGINE_RENDER_TOKEN", "").strip()
    if not token:
        print("IMAGINE_RENDER_TOKEN is required. Generate a token in Studio Settings and set it on the render host.", file=sys.stderr)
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
        tls_listen8190 = "8190 ssl"
        tls_cert_lines = f"ssl_certificate {tls_cert};\n        ssl_certificate_key {tls_key};"
    else:
        tls_listen8080 = "8080"
        tls_listen8188 = "8188"
        tls_listen8190 = "8190"
        tls_cert_lines = ""

    template = ROOT / "deploy/runpod/nginx.conf"
    nginx_conf = Path("/tmp/imagine-nginx.conf")
    nginx_conf.write_text(
        template.read_text(encoding="utf8")
        .replace("__RENDER_TOKEN__", token)
        .replace("__TLS_LISTEN_8080__", tls_listen8080)
        .replace("__TLS_LISTEN_8188__", tls_listen8188)
        .replace("__TLS_LISTEN_8190__", tls_listen8190)
        .replace("__TLS_CERT_LINES__", tls_cert_lines),
        encoding="utf8",
    )

    os.environ["IMAGINE_LLAMA_PORT"] = "18080"
    os.environ["IMAGINE_COMFY_PORT"] = "18188"
    os.environ["IMAGINE_RENDER_INFO_PORT"] = "18190"
    setup = [
        sys.executable, str(ROOT / "scripts/setup_backends.py"),
        "--skip-app", "--llama-tag", os.environ.get("LLAMA_TAG", "b12359"),
        "--llama-cuda", os.environ.get("LLAMA_CUDA", "12.8"),
        "--torch-index", os.environ.get("TORCH_INDEX", "cu130"),
    ]
    result = run(setup)
    if result.returncode:
        return result.returncode

    profile = os.environ.get("IMAGINE_MODEL_PROFILE", "nsfw").strip().lower()
    if profile not in ("sfw", "nsfw"):
        print("IMAGINE_MODEL_PROFILE must be 'sfw' or 'nsfw'.", file=sys.stderr)
        return 2
    auto_download = os.environ.get("IMAGINE_AUTODOWNLOAD_MODELS", "true").lower() not in ("0", "false", "no", "off")
    if auto_download:
        if profile == "nsfw" and not os.environ.get("CIVITAI_TOKEN", "").strip():
            print("NSFW model downloads require CIVITAI_TOKEN.", file=sys.stderr)
            return 2
        download = [
            "uv", "run", "--project", str(ROOT / "backend"),
            "python", "-m", "app.installer", profile,
        ]
        result = run(download, cwd=ROOT / "backend")
        if result.returncode:
            return result.returncode
    stage_models_on_pod_disk(profile)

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
    if os.environ.get("IMAGINE_LOW_VRAM", "false").lower() in ("1", "true", "yes", "on"):
        command.append("--low-vram")

    proxy = subprocess.Popen(["nginx", "-c", str(nginx_conf), "-g", "daemon off;"], cwd=ROOT)
    process = subprocess.Popen([str(arg) for arg in command], cwd=ROOT)
    stop_logs = threading.Event()
    log_thread = threading.Thread(target=stream_engine_logs, args=(stop_logs,), name="engine-log-forwarder", daemon=True)
    log_thread.start()

    def stop(signum, frame):
        process.terminate()
        proxy.terminate()

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    code = process.wait()
    stop_logs.set()
    log_thread.join(timeout=2)
    proxy.terminate()
    try:
        proxy.wait(timeout=10)
    except subprocess.TimeoutExpired:
        proxy.kill()
        proxy.wait(timeout=5)
    return code


if __name__ == "__main__":
    raise SystemExit(main())
