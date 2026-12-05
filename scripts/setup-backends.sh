#!/usr/bin/env bash
# Idempotent setup of the ComfyUI and llama.cpp backends under <repo>/engines (Linux counterpart of setup-backends.ps1).
#
# Safe to re-run: existing clones, venvs and builds are reused. An existing ComfyUI checkout is NOT moved unless
# --update is given. llama.cpp is installed from the prebuilt Ubuntu CUDA release at the tag given by --llama-tag.
#
# Usage: scripts/setup-backends.sh [--web-only] [--update] [--verify] [--skip-comfy] [--skip-llama] [--skip-app]
#                                  [--llama-tag b12359|latest] [--llama-cuda 13.5] [--torch-index cu130]
# Needs: git, uv, curl, tar and python3.
set -euo pipefail

UPDATE=0 VERIFY=0 SKIP_COMFY=0 SKIP_LLAMA=0 SKIP_APP=0
LLAMA_TAG=b12359 LLAMA_CUDA=13.5 TORCH_INDEX=cu130
while [ $# -gt 0 ]; do
  case "$1" in
    --update) UPDATE=1 ;;
    --verify) VERIFY=1 ;;
    --web-only) SKIP_COMFY=1; SKIP_LLAMA=1 ;;
    --skip-comfy) SKIP_COMFY=1 ;;
    --skip-llama) SKIP_LLAMA=1 ;;
    --skip-app) SKIP_APP=1 ;;
    --llama-tag) LLAMA_TAG="$2"; shift ;;
    --torch-index) TORCH_INDEX="$2"; shift ;;
    --llama-cuda) LLAMA_CUDA="$2"; shift ;;
    -h|--help) sed -n '2,10p' "$0"; exit 0 ;;
    *) echo "unknown option: $1" >&2; exit 2 ;;
  esac
  shift
done

export UV_LINK_MODE=copy
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
. "$ROOT/scripts/node-env.sh"
ENGINES="$ROOT/engines"
COMFY_DIR="$ENGINES/ComfyUI"
LLAMA_DIR="$ENGINES/llama.cpp"
MODELS_DIR="$ROOT/backend/models"
WORKFLOW_DIR="$ROOT/backend/comfy_workflows"
PYTHON_VERSION=3.12
COMFY_PY="$COMFY_DIR/.venv/bin/python"

CUSTOM_NODES=(
  "ComfyUI-KJNodes https://github.com/kijai/ComfyUI-KJNodes"
  "ComfyUI-MiniMaxH3Mod https://github.com/Luisacaotica/ComfyUI-MiniMaxH3Mod"
  "ComfyUI-H3RefModPicker https://github.com/FranckyB/ComfyUI-H3RefModPicker"
  "ComfyUI-PlagueKind-Nodes https://github.com/PlagueKind/ComfyUI-PlagueKind-Nodes"
  "minimax-h3-hybrid-cond https://github.com/kitsune123150/minimax-h3-hybrid-cond"
  "ComfyUI-Fizgig-H3-Still https://github.com/shootthesound/ComfyUI-Fizgig-H3-Still"
)

step() { printf '\n==> %s\n' "$*"; }
info() { printf '    %s\n' "$*"; }
warn() { printf '    WARNING: %s\n' "$*" >&2; }
need() { command -v "$1" >/dev/null 2>&1 || { echo "'$1' not found on PATH" >&2; exit 1; }; }

latest_tag() {  # latest_tag owner/repo
  curl -fsSL -H 'User-Agent: imagine-studio-setup' "https://api.github.com/repos/$1/releases/latest" \
    | python3 -c 'import json,sys; print(json.load(sys.stdin)["tag_name"])' 2>/dev/null || true
}

ensure_generated_files_excluded() {
  local exclude="$1/.git/info/exclude" pattern
  mkdir -p "$(dirname "$exclude")"
  touch "$exclude"
  for pattern in \
    "__pycache__/" "*.py[cod]" ".pytest_cache/" ".mypy_cache/" ".ruff_cache/" \
    ".tox/" ".nox/" ".coverage" "htmlcov/" ".cache/" "node_modules/" ".venv/" "venv/"; do
    grep -qxF "$pattern" "$exclude" || printf '%s\n' "$pattern" >> "$exclude"
  done
}

ensure_repo() {  # ensure_repo url dir [owner/repo for release checkout]
  local url="$1" dir="$2" repo="${3:-}" fresh=0
  if [ ! -d "$dir/.git" ]; then
    fresh=1; info "cloning $url"; git clone "$url" "$dir"
  elif [ "$UPDATE" = 1 ]; then
    git -C "$dir" fetch --tags --force --prune
  fi
  ensure_generated_files_excluded "$dir"
  [ "$fresh" = 1 ] || [ "$UPDATE" = 1 ] || return 0
  if [ -n "$repo" ]; then
    local tag; tag="$(latest_tag "$repo")"
    if [ -z "$tag" ]; then warn "could not resolve latest release of $repo; using the default branch"; return 0; fi
    if [ -n "$(git -C "$dir" status --porcelain)" ]; then warn "$dir has local changes; leaving it at the current checkout"; return 0; fi
    git -C "$dir" checkout --quiet "$tag"; info "$(basename "$dir") at $tag"
  elif [ "$fresh" = 0 ]; then
    if [ -n "$(git -C "$dir" status --porcelain)" ]; then warn "$dir has local changes; skipping pull"; return 0; fi
    git -C "$dir" pull --ff-only --quiet || warn "could not fast-forward $dir"
  fi
}

step 'Checking prerequisites'
if [ "$SKIP_COMFY" = 0 ] || [ "$SKIP_LLAMA" = 0 ]; then
  gpu=""
  if command -v nvidia-smi >/dev/null 2>&1; then
    gpu="$(nvidia-smi --query-gpu=name --format=csv,noheader 2>/dev/null)" || gpu=""
  fi
  if [ -z "${gpu//[[:space:]]/}" ]; then
    echo 'Local rendering setup needs an NVIDIA GPU with a working driver (nvidia-smi could not detect one).' >&2
    echo 'For a web-only computer using a separate rendering server, re-run with --web-only. No CUDA packages were installed.' >&2
    exit 1
  fi
  info "NVIDIA GPU: $gpu"
fi
need git; need uv; need curl; need python3
mkdir -p "$ENGINES"
info ok

step 'Demo gallery'
python3 "$ROOT/scripts/install_demo.py"

if [ "$SKIP_COMFY" = 0 ]; then
  step 'ComfyUI'
  ensure_repo https://github.com/comfyanonymous/ComfyUI "$COMFY_DIR" comfyanonymous/ComfyUI
  if [ ! -x "$COMFY_PY" ]; then
    info "creating venv (Python $PYTHON_VERSION)"
    uv venv "$COMFY_DIR/.venv" --python "$PYTHON_VERSION"
  fi
  if "$COMFY_PY" -c 'import torch,sys; sys.exit(0 if torch.cuda.is_available() else 1)' 2>/dev/null; then
    info 'PyTorch with CUDA already installed'
  else
    info "installing PyTorch ($TORCH_INDEX)"
    uv pip install --python "$COMFY_PY" torch torchvision torchaudio --index-url "https://download.pytorch.org/whl/$TORCH_INDEX"
  fi
  info 'installing ComfyUI requirements'
  uv pip install --python "$COMFY_PY" -r "$COMFY_DIR/requirements.txt"

  step 'Custom nodes'
  for entry in "${CUSTOM_NODES[@]}"; do
    name="${entry%% *}"; url="${entry#* }"
    info "$name"
    ensure_repo "$url" "$COMFY_DIR/custom_nodes/$name"
    [ -f "$COMFY_DIR/custom_nodes/$name/requirements.txt" ] \
      && uv pip install --python "$COMFY_PY" -r "$COMFY_DIR/custom_nodes/$name/requirements.txt"
  done
  step 'Model paths'
  yaml="# Generated by scripts/setup-backends.sh - do not edit.
imagine_studio:
    base_path: $MODELS_DIR
    diffusion_models: diffusion_models/
    unet: diffusion_models/
    loras: loras/
    text_encoders: text_encoders/
    clip: text_encoders/
    vae: vae/
    vae_approx: vae_approx/
    frame_interpolation: frame_interpolation/
    refmods: refmods/
imagine_studio_nodes:
    custom_nodes: $ROOT/comfy_nodes"
  current=""; [ -f "$COMFY_DIR/extra_model_paths.yaml" ] && current="$(cat "$COMFY_DIR/extra_model_paths.yaml")"
  if [ "$current" != "$yaml" ]; then
    printf '%s\n' "$yaml" > "$COMFY_DIR/extra_model_paths.yaml"; info 'wrote extra_model_paths.yaml'
  else
    info 'extra_model_paths.yaml up to date'
  fi
fi

if [ "$SKIP_LLAMA" = 0 ]; then
  step 'llama.cpp'
  tag="$LLAMA_TAG"
  if [ "$tag" = latest ]; then tag="$(latest_tag ggml-org/llama.cpp)"; [ -n "$tag" ] || { echo 'could not resolve the latest llama.cpp release' >&2; exit 1; }; fi
  want="$tag cuda-$LLAMA_CUDA"
  have=""; [ -f "$LLAMA_DIR/.installed" ] && have="$(cat "$LLAMA_DIR/.installed")"
  if [ -x "$LLAMA_DIR/llama-server" ] && [ "$have" = "$want" ]; then
    info "llama-server $want already installed"
  else
    info "installing llama.cpp $want"
    dl="$(mktemp -d)"
    base="https://github.com/ggml-org/llama.cpp/releases/download/$tag"
    for f in "llama-$tag-bin-ubuntu-cuda-$LLAMA_CUDA-x64.tar.gz" "cudart-llama-$tag-bin-ubuntu-cuda-$LLAMA_CUDA-x64.tar.gz"; do
      info "downloading $f"
      curl -fL --retry 3 "$base/$f" -o "$dl/$f"
      mkdir -p "$dl/extract"; tar -xzf "$dl/$f" -C "$dl/extract"
    done
    inner="$(find "$dl/extract" -name llama-server -type f | head -n1)"
    [ -n "$inner" ] || { echo 'llama-server not found in the release archive' >&2; exit 1; }
    # Swap into place only after everything downloaded and extracted.
    rm -rf "$LLAMA_DIR"; mv "$(dirname "$inner")" "$LLAMA_DIR"
    chmod +x "$LLAMA_DIR/llama-server"
    echo "$want" > "$LLAMA_DIR/.installed"
    rm -rf "$dl"
  fi
fi
if [ "$SKIP_APP" = 0 ]; then
  step 'Backend and frontend dependencies'
  (cd "$ROOT/backend" && uv sync)
  if ensure_node "$ROOT" 1; then
    info "Node.js $(node -v)"; (cd "$ROOT/frontend" && npm install --no-save)
  else
    warn "Node.js $(node -v 2>/dev/null || echo missing) cannot run Vite 8 (needs 20.19+ or 22.12+) and nvm was not found. Install Node 22+ (e.g. https://nodejs.org) and re-run. Skipping the frontend install."
  fi
fi
if [ "$VERIFY" = 1 ] && [ "$SKIP_COMFY" = 0 ]; then
  step 'Verifying workflow nodes against ComfyUI'
  port=8199
  (cd "$COMFY_DIR" && exec "$COMFY_PY" main.py --port "$port" --listen 127.0.0.1 --disable-auto-launch) >/dev/null 2>&1 &
  pid=$!
  trap 'kill "$pid" 2>/dev/null || true' EXIT
  ready=0
  for _ in $(seq 1 90); do
    sleep 2
    kill -0 "$pid" 2>/dev/null || { echo 'ComfyUI exited during startup; run it manually to see the error' >&2; exit 1; }
    curl -fs "http://127.0.0.1:$port/object_info" -o /tmp/imagine-object-info.json && { ready=1; break; }
  done
  [ "$ready" = 1 ] || { echo 'ComfyUI did not become ready within 3 minutes' >&2; exit 1; }
  python3 - "$WORKFLOW_DIR" <<'PY'
import json, os, sys
available = set(json.load(open("/tmp/imagine-object-info.json")))
missing = []
for f in [os.path.join(sys.argv[1], name) for name in ("moss_image_api.json", "h3_refmod_api.json")]:
    for node in json.load(open(f, encoding="utf8")).values():
        if node["class_type"] not in available:
            missing.append(f"{f.rsplit('/', 1)[-1]}: {node['class_type']}")
if missing:
    print("\n".join(sorted(set(missing))))
    sys.exit("workflow nodes are missing (see above)")
print(f"    all workflow nodes are registered ({len(available)} node types)")
PY
fi

step 'Done'
