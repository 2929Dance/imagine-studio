"""Cross-platform backend setup shared by the PowerShell and shell entry points."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.request
import urllib.error
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ENGINES = Path(os.environ.get("IMAGINE_ENGINES_DIR", str(ROOT / "engines")))
COMFY_DIR = ENGINES / "ComfyUI"
LLAMA_DIR = ENGINES / "llama.cpp"
MODELS_DIR = Path(os.environ.get("IMAGINE_MODELS_DIR", str(ROOT / "models")))
WORKFLOW_DIR = Path(os.environ.get("IMAGINE_WORKFLOWS_DIR", str(ROOT / "backend" / "comfy_workflows")))
CUSTOM_NODES = {
    "ComfyUI-KJNodes": "https://github.com/kijai/ComfyUI-KJNodes",
    "ComfyUI-MiniMaxH3Mod": "https://github.com/Luisacaotica/ComfyUI-MiniMaxH3Mod",
    "ComfyUI-H3RefModPicker": "https://github.com/FranckyB/ComfyUI-H3RefModPicker",
    "ComfyUI-PlagueKind-Nodes": "https://github.com/PlagueKind/ComfyUI-PlagueKind-Nodes",
    "minimax-h3-hybrid-cond": "https://github.com/kitsune123150/minimax-h3-hybrid-cond",
    "ComfyUI-Fizgig-H3-Still": "https://github.com/shootthesound/ComfyUI-Fizgig-H3-Still",
}
# Architecture-specific Spark-H3 wheels (https://github.com/zechengtang/Spark-H3).
SPARK_RELEASE = "comfyui-v0.2.1"
SPARK_VERSION = "0.2.1"
SPARK_NODE = "ComfyUI-Spark-H3"
SPARK_ARCH = {(8, 6): "sm86", (8, 9): "sm89", (12, 0): "sm120"}
IGNORES = (
    "__pycache__/", "*.py[cod]", ".pytest_cache/", ".mypy_cache/", ".ruff_cache/",
    ".tox/", ".nox/", ".coverage", "htmlcov/", ".cache/", "node_modules/", ".venv/", "venv/",
)


def step(message: str) -> None:
    print(f"\n==> {message}", flush=True)


def info(message: str) -> None:
    print(f"    {message}", flush=True)


def warn(message: str) -> None:
    print(f"    WARNING: {message}", file=sys.stderr, flush=True)


def run(args: list[str | Path], cwd: Path | None = None, check: bool = True) -> subprocess.CompletedProcess:
    command = [str(arg) for arg in args]
    return subprocess.run(command, cwd=cwd, check=check)


def output(args: list[str | Path], cwd: Path | None = None) -> str:
    command = [str(arg) for arg in args]
    return subprocess.run(command, cwd=cwd, check=True, capture_output=True, text=True).stdout


def need(name: str) -> str:
    found = shutil.which(name)
    if not found:
        raise RuntimeError(f"'{name}' not found on PATH")
    return found


def latest_tag(repo: str) -> str | None:
    try:
        request = urllib.request.Request(
            f"https://api.github.com/repos/{repo}/releases/latest",
            headers={"User-Agent": "imagine-studio-setup"},
        )
        with urllib.request.urlopen(request, timeout=20) as response:
            return str(json.load(response)["tag_name"])
    except Exception as exc:
        warn(f"could not resolve latest release of {repo} ({exc}); using the default branch")
        return None


def ensure_excludes(directory: Path) -> None:
    exclude = directory / ".git" / "info" / "exclude"
    exclude.parent.mkdir(parents=True, exist_ok=True)
    existing = exclude.read_text(encoding="utf8").splitlines() if exclude.exists() else []
    additions = [pattern for pattern in IGNORES if pattern not in existing]
    if additions:
        with exclude.open("a", encoding="utf8") as stream:
            if existing and existing[-1]:
                stream.write("\n")
            stream.write("\n".join(additions) + "\n")


def ensure_repo(url: str, directory: Path, release_repo: str | None, update: bool) -> None:
    baked = (directory / ".imagine-baked").is_file()
    fresh = not (directory / ".git").is_dir() and not baked
    if fresh:
        info(f"cloning {url}")
        run(["git", "clone", url, directory])
    elif update and not baked:
        run(["git", "fetch", "--tags", "--force", "--prune"], cwd=directory)
    elif update:
        info(f"{directory.name} is image-baked; skipping git update")
    ensure_excludes(directory)
    if (not fresh and not update) or baked:
        return
    if release_repo:
        tag = latest_tag(release_repo)
        if not tag:
            return
        if output(["git", "status", "--porcelain"], cwd=directory).strip():
            warn(f"{directory} has local changes; leaving it at the current checkout")
            return
        run(["git", "checkout", "--quiet", tag], cwd=directory)
        info(f"{directory.name} at {tag}")
    elif not fresh:
        if output(["git", "status", "--porcelain"], cwd=directory).strip():
            warn(f"{directory} has local changes; skipping pull")
            return
        result = run(["git", "pull", "--ff-only", "--quiet"], cwd=directory, check=False)
        if result.returncode:
            warn(f"could not fast-forward {directory}")


def node_version(executable: str | Path) -> tuple[int, int] | None:
    try:
        text = output([
            executable, "-p",
            "process.versions.node.split('.').slice(0,2).join('.')",
        ]).strip()
        major, minor = text.split(".", 1)
        return int(major), int(minor)
    except (OSError, subprocess.SubprocessError, ValueError):
        return None


def supported_node(version: tuple[int, int] | None) -> bool:
    return bool(version and (version[0] >= 23 or (version[0] == 22 and version[1] >= 12)
                             or (version[0] == 20 and version[1] >= 19)))


def node_tools() -> tuple[Path, Path]:
    node = Path(shutil.which("node") or "")
    if supported_node(node_version(node) if node else None):
        return node, Path(need("npm"))
    if os.name == "posix":
        nvm_dir = Path(os.environ.get("NVM_DIR", str(Path.home() / ".nvm")))
        wanted = (ROOT / ".nvmrc").read_text(encoding="utf8").strip().removeprefix("v")
        candidates = [
            path for path in (nvm_dir / "versions" / "node").glob("v*")
            if (path.name.removeprefix("v") == wanted or path.name.removeprefix("v").startswith(wanted + "."))
        ]
        for candidate in sorted(candidates, key=lambda path: path.name, reverse=True):
            executable = candidate / "bin" / "node"
            npm = candidate / "bin" / "npm"
            if supported_node(node_version(executable)) and npm.exists():
                return executable, npm
        nvm = nvm_dir / "nvm.sh"
        if nvm.is_file():
            run(["bash", "-lc", f'. "{nvm}"; nvm install {wanted!s}'], check=True)
            return node_tools()
    raise RuntimeError("Node.js 20.19+ or 22.12+ is required for the frontend; install it and rerun")


def ensure_model_layout() -> None:
    """Create h3/moss folders and move known flat weights from older installs."""
    backend = str(ROOT / "backend")
    if backend not in sys.path:
        sys.path.insert(0, backend)
    try:
        from app.models_layout import ensure_model_layout as migrate
    except ImportError:
        info("model layout helper missing; skipping family folder migration")
        return
    moved = migrate(MODELS_DIR)
    if not moved:
        info(f"model family folders ready under {MODELS_DIR}")
        return
    for source, destination in moved:
        src = source.relative_to(MODELS_DIR).as_posix()
        dst = destination.relative_to(MODELS_DIR).as_posix()
        info(f"moved {src} -> {dst}")


def write_model_paths() -> None:
    path = COMFY_DIR / "extra_model_paths.yaml"
    text = (
        "# Generated by scripts/setup_backends.py - do not edit.\n"
        "imagine_studio:\n"
        f"    base_path: {MODELS_DIR.as_posix()}\n"
        "    diffusion_models: diffusion_models/\n"
        "    unet: diffusion_models/\n"
        "    loras: loras/\n"
        "    text_encoders: text_encoders/\n"
        "    clip: text_encoders/\n"
        "    vae: vae/\n"
        "    vae_approx: vae_approx/\n"
        "    frame_interpolation: frame_interpolation/\n"
        "    refmods: refmods/\n"
        "imagine_studio_nodes:\n"
        f"    custom_nodes: {(ROOT / 'comfy_nodes').as_posix()}\n"
    )
    if path.exists() and path.read_text(encoding="utf8") == text:
        info("extra_model_paths.yaml up to date")
        return
    path.write_text(text, encoding="utf8")
    info(f"wrote {path}")


def comfy_python() -> Path:
    return COMFY_DIR / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def install_requirements(python: Path, requirements: Path, stamp_name: str) -> None:
    fingerprint = hashlib.sha256(requirements.read_bytes()).hexdigest()
    stamp = COMFY_DIR / ".venv" / stamp_name
    if stamp.is_file() and stamp.read_text(encoding="ascii").strip() == fingerprint:
        info(f"{requirements.name} unchanged; skipping dependency install")
        return
    run(["uv", "pip", "install", "--python", python, "-r", requirements])
    stamp.write_text(fingerprint, encoding="ascii")


def probe_cuda_capability(python: Path) -> tuple[int, int] | None:
    """Return (major, minor) for the first CUDA GPU, or None when it cannot be read."""
    try:
        text = output([
            python, "-c",
            "import torch; print(*torch.cuda.get_device_capability()) if torch.cuda.is_available() else print()",
        ]).strip()
        if text:
            major, minor = text.split()
            return int(major), int(minor)
    except (OSError, subprocess.SubprocessError, ValueError):
        pass
    result = subprocess.run(
        ["nvidia-smi", "--query-gpu=compute_cap", "--format=csv,noheader"],
        capture_output=True, text=True, check=False,
    )
    if result.returncode != 0:
        return None
    try:
        major, minor = result.stdout.strip().splitlines()[0].strip().split(".")
        return int(major), int(minor)
    except (IndexError, ValueError):
        return None


def spark_arch_for(capability: tuple[int, int]) -> str | None:
    """Map a CUDA compute capability to a Spark-H3 release archive arch tag."""
    if capability in SPARK_ARCH:
        return SPARK_ARCH[capability]
    if capability[0] == 12:  # Blackwell family beyond the exact 12.0 tag
        return "sm120"
    return None


def spark_platform_tag() -> str:
    """Release archive OS tag for the current host."""
    return "windows-x86_64" if os.name == "nt" else "linux-x86_64"


def install_spark(python: Path | None, *, update: bool = False) -> None:
    """Install the architecture-specific Spark-H3 ComfyUI node and its kitchen wheels."""
    step("Spark-H3 attention")
    if python is None:
        info("skipping (Python deps skipped)")
        return
    capability = probe_cuda_capability(python)
    if capability is None:
        warn("no CUDA GPU available; skipping Spark-H3 (native sparse attention stays)")
        return
    arch = spark_arch_for(capability)
    if arch is None:
        warn(f"GPU compute capability {capability[0]}.{capability[1]} is unsupported by Spark-H3; "
             "keeping native sparse attention")
        return
    platform = spark_platform_tag()
    wanted = f"{SPARK_RELEASE}:{platform}:{arch}:cu130"
    directory = COMFY_DIR / "custom_nodes" / SPARK_NODE
    stamp = COMFY_DIR / ".venv" / ".spark-h3.stamp"
    if (directory / "install.py").is_file() and stamp.is_file() and stamp.read_text(encoding="utf8").strip() == wanted and not update:
        info(f"Spark-H3 {wanted} already installed")
        return
    archive_name = f"ComfyUI-Spark-H3-{SPARK_VERSION}-{platform}-{arch}-cu130.zip"
    url = f"https://github.com/zechengtang/Spark-H3/releases/download/{SPARK_RELEASE}/{archive_name}"
    with tempfile.TemporaryDirectory(prefix="imagine-spark-") as temporary:
        archive = Path(temporary) / archive_name
        download(url, archive)
        target_parent = COMFY_DIR / "custom_nodes"
        target_parent.mkdir(parents=True, exist_ok=True)
        if directory.exists():
            shutil.rmtree(directory)
        with zipfile.ZipFile(archive) as zipped:
            zipped.extractall(target_parent)
        if not (directory / "install.py").is_file():
            raise RuntimeError(f"Spark-H3 archive did not contain {SPARK_NODE}/install.py")
    if platform.startswith("windows"):
        # ComfyUI's Windows torch wheels do not bundle Triton; Spark-H3's installer requires it.
        info("installing triton-windows for Spark-H3")
        run(["uv", "pip", "install", "--python", python, "triton-windows<3.9"])
    info(f"running Spark-H3 installer ({arch})")
    run([python, directory / "install.py"], cwd=directory)
    stamp.write_text(wanted, encoding="utf8")
    info(f"Spark-H3 {wanted} ready")


def setup_comfy(args: argparse.Namespace) -> None:
    step("ComfyUI")
    ensure_repo("https://github.com/comfyanonymous/ComfyUI", COMFY_DIR, "comfyanonymous/ComfyUI", args.update)
    if args.skip_python_deps:
        python = None
    else:
        python = comfy_python()
        if not python.is_file():
            info("creating venv (Python 3.12)")
            run(["uv", "venv", COMFY_DIR / ".venv", "--python", "3.12"])
        torch_ready = run(
            [python, "-c", "import torch,sys;sys.exit(0 if torch.cuda.is_available() else 1)"],
            check=False,
        ).returncode == 0
        if not torch_ready:
            info(f"installing PyTorch ({args.torch_index})")
            run(["uv", "pip", "install", "--python", python, "torch", "torchvision", "torchaudio",
                 "--index-url", f"https://download.pytorch.org/whl/{args.torch_index}"])
        else:
            info("PyTorch with CUDA already installed")
        info("installing ComfyUI requirements")
        install_requirements(python, COMFY_DIR / "requirements.txt", ".comfyui-requirements.sha256")
    step("Custom nodes")
    for name, url in CUSTOM_NODES.items():
        info(name)
        directory = COMFY_DIR / "custom_nodes" / name
        ensure_repo(url, directory, None, args.update)
        requirements = directory / "requirements.txt"
        if requirements.is_file() and python is not None:
            install_requirements(python, requirements, f".{name}-requirements.sha256")
    install_spark(python, update=args.update)
    step("Model paths")
    write_model_paths()
    ensure_model_layout()


def download(url: str, destination: Path) -> None:
    info(f"downloading {destination.name}")
    request = urllib.request.Request(url, headers={"User-Agent": "imagine-studio-setup"})
    temporary = destination.with_suffix(destination.suffix + ".part")
    for attempt in range(3):
        try:
            with urllib.request.urlopen(request, timeout=60) as response, temporary.open("wb") as stream:
                shutil.copyfileobj(response, stream)
            break
        except OSError:
            temporary.unlink(missing_ok=True)
            if attempt == 2:
                raise
            time.sleep(1)
    temporary.replace(destination)


def copy_llama_release(extracted: Path, server: Path) -> Path:
    found = next(extracted.rglob(server.name), None)
    if not found:
        raise RuntimeError(f"{server.name} not found in the release archive")
    shutil.copytree(found.parent, LLAMA_DIR)
    for library in extracted.rglob("*.so*"):
        if library.is_file() and library.parent != found.parent:
            shutil.copy2(library, LLAMA_DIR / library.name)
    return LLAMA_DIR / server.name


def install_llama(args: argparse.Namespace) -> None:
    step("llama.cpp")
    tag = args.llama_tag
    if tag == "latest":
        resolved = latest_tag("ggml-org/llama.cpp")
        if not resolved:
            raise RuntimeError("could not resolve the latest llama.cpp release")
        tag = resolved
    server = LLAMA_DIR / ("llama-server.exe" if os.name == "nt" else "llama-server")
    stamp = LLAMA_DIR / ".installed"
    wanted = f"{tag} cuda-{args.llama_cuda}"
    cuda_runtime = [LLAMA_DIR / name for name in ("libcudart.so.13", "libcublas.so.13", "libcublasLt.so.13")]
    if server.is_file() and stamp.exists() and stamp.read_text(encoding="utf8").strip() == wanted and all(p.is_file() for p in cuda_runtime):
        info(f"llama-server {wanted} already installed")
        return
    info(f"installing llama.cpp {wanted}")
    base = f"https://github.com/ggml-org/llama.cpp/releases/download/{tag}"
    if os.name == "nt":
        archives = [
            f"llama-{tag}-bin-win-cuda-{args.llama_cuda}-x64.zip",
            f"cudart-llama-bin-win-cuda-{args.llama_cuda}-x64.zip",
        ]
    else:
        archives = [
            f"llama-{tag}-bin-ubuntu-cuda-{args.llama_cuda}-x64.tar.gz",
            f"cudart-llama-{tag}-bin-ubuntu-cuda-{args.llama_cuda}-x64.tar.gz",
        ]
    with tempfile.TemporaryDirectory(prefix="imagine-llama-") as temporary:
        temp = Path(temporary)
        extracted = temp / "extract"
        extracted.mkdir()
        for name in archives:
            archive = temp / name
            download(f"{base}/{name}", archive)
            if archive.suffix == ".zip":
                with zipfile.ZipFile(archive) as zipped:
                    zipped.extractall(extracted)
            else:
                with tarfile.open(archive, "r:gz") as tar:
                    tar.extractall(extracted)
        shutil.rmtree(LLAMA_DIR, ignore_errors=True)
        server = copy_llama_release(extracted, server)
    server.chmod(server.stat().st_mode | 0o111)
    stamp.write_text(wanted, encoding="ascii")


def install_apps() -> None:
    step("Backend and frontend dependencies")
    run(["uv", "sync"], cwd=ROOT / "backend")
    node, npm = node_tools()
    info(f"Node.js {output([node, '-v']).strip()}")
    run([npm, "install", "--no-save"], cwd=ROOT / "frontend")


def probe_gpu() -> str:
    result = subprocess.run(
        ["nvidia-smi", "--query-gpu=name", "--format=csv,noheader"],
        capture_output=True, text=True, check=False,
    )
    return result.stdout.strip() if result.returncode == 0 else ""


def verify_comfy() -> None:
    step("Verifying workflow nodes against ComfyUI")
    process = subprocess.Popen(
        [str(comfy_python()), "main.py", "--port", "8199", "--listen", "127.0.0.1", "--disable-auto-launch"],
        cwd=COMFY_DIR,
    )
    try:
        data = None
        for _ in range(90):
            if process.poll() is not None:
                raise RuntimeError("ComfyUI exited during startup; run it manually to see the error")
            try:
                with urllib.request.urlopen("http://127.0.0.1:8199/object_info", timeout=5) as response:
                    data = json.load(response)
                break
            except Exception:
                time.sleep(2)
        if not data:
            raise RuntimeError("ComfyUI did not become ready within 3 minutes")
        available = set(data)
        missing = []
        for path in (WORKFLOW_DIR / "moss_image_api.json", WORKFLOW_DIR / "h3_refmod_api.json"):
            for node in json.loads(path.read_text(encoding="utf8")).values():
                if node["class_type"] not in available:
                    missing.append(f"{path.name}: {node['class_type']}")
        if missing:
            raise RuntimeError("workflow nodes are missing (see below)\n" + "\n".join(sorted(set(missing))))
        info(f"all workflow nodes are registered ({len(available)} node types)")
    finally:
        if process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=15)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()


def parser() -> argparse.ArgumentParser:
    result = argparse.ArgumentParser(description="Set up Imagine Studio rendering and web dependencies.")
    result.add_argument("--web-only", action="store_true")
    result.add_argument("--update", action="store_true")
    result.add_argument("--verify", action="store_true")
    result.add_argument("--skip-comfy", action="store_true")
    result.add_argument("--skip-llama", action="store_true")
    result.add_argument("--skip-app", action="store_true")
    result.add_argument("--skip-demo", action="store_true")
    result.add_argument("--skip-gpu-check", action="store_true")
    result.add_argument("--skip-python-deps", action="store_true")
    result.add_argument("--llama-tag", default="b12359")
    result.add_argument("--llama-cuda", default="13.5")
    result.add_argument("--torch-index", default="cu130")
    return result


def main(argv: list[str] | None = None) -> int:
    args = parser().parse_args(argv)
    os.environ["UV_LINK_MODE"] = "copy"
    if args.web_only:
        args.skip_comfy = args.skip_llama = True
    try:
        step("Checking prerequisites")
        if (not args.skip_comfy or not args.skip_llama) and not args.skip_gpu_check:
            gpu = probe_gpu()
            if not gpu:
                raise RuntimeError(
                    "Local rendering setup needs an NVIDIA GPU with a working driver "
                    "(nvidia-smi could not detect one). For a web-only computer, rerun with "
                    "--web-only. No CUDA packages were installed."
                )
            info(f"NVIDIA GPU: {gpu}")
        if not args.skip_comfy or not args.skip_app:
            need("uv")
        if not args.skip_comfy:
            need("git")
        ENGINES.mkdir(parents=True, exist_ok=True)
        info("ok")

        if not args.skip_demo:
            step("Demo gallery")
            run([sys.executable, ROOT / "scripts" / "install_demo.py"])
        if not args.skip_comfy:
            setup_comfy(args)
        else:
            step("Model layout")
            ensure_model_layout()
        if not args.skip_llama:
            install_llama(args)
        if not args.skip_app:
            install_apps()
        if args.verify and not args.skip_comfy:
            verify_comfy()
        step("Done")
        return 0
    except (OSError, RuntimeError, subprocess.SubprocessError, urllib.error.URLError) as exc:
        print(str(exc), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
