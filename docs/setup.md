# Installation and setup

Imagine Studio has two supported layouts. Pick one, then follow that option's steps.

1. **Host everything locally** — Studio, ComfyUI, llama.cpp, and model weights all run on one NVIDIA GPU computer. Gallery data stays on that machine.
2. **Web local, render remote** — Studio, SQLite, and media stay on your computer. Rendering runs on a rented GPU (Vast.ai or Runpod). Your computer does not need an NVIDIA GPU, Git, or the model files.

## Shared notes

- Install [uv](https://docs.astral.sh/uv/getting-started/installation/). You do not need a separate system Python install: setup and the launcher run through `uv`, which installs and pins Python 3.12 even when the distro Python is older (for example Ubuntu 22's `python3` is 3.10).
- The web UI needs [Node.js](https://nodejs.org/en/download) 20.19+, 22.12+, or 23 or newer, with npm. Setup does not install Node on Windows. On Linux and macOS it runs `nvm install` only when nvm is already present.
- Automatic rendering setup supports NVIDIA/CUDA only (`nvidia-smi`). CPU, AMD, and Intel GPUs are not detected.
- Setup scripts are idempotent. Useful flags include `-Update`, `-Verify`, `-SkipComfy`, `-SkipLlama`, `-LlamaTag`, `-LlamaCuda` and `-TorchIndex`. Run `uv run --no-project python scripts/setup_backends.py --help` for the shared CLI. Windows `setup-backends.ps1` skips the web dependency install unless `-WebOnly` is set; `-WebOnly` also skips the GPU engines.
- Launcher modes and split-host networking details live in [Usage](usage.md).

## Option 1: Host everything locally

Studio, rendering engines, and model weights run on one computer. Gallery data stays there.

### Requirements

- Windows or Linux
- An NVIDIA GPU that `nvidia-smi` can see (24 GB VRAM and 32 GB system RAM recommended)
- [uv](https://docs.astral.sh/uv/getting-started/installation/), [Git](https://git-scm.com/install/), and Node.js as above
- About 70 GB of disk for downloaded models

Rendering setup stops if `nvidia-smi` finds no GPU. [Git](https://git-scm.com/install/) is used to clone ComfyUI. Model weights are downloaded later and are not part of that check.

### Steps

1. Clone this repository and open a terminal in the repo root.
2. Install backends and the web UI:

   Windows:

   ```powershell
   scripts\setup-backends.ps1
   ```

   Linux:

   ```bash
   scripts/setup-backends.sh
   ```

   This installs ComfyUI, llama.cpp, required custom nodes, and frontend dependencies. It does not download model weights.
3. Start the launcher:

   Windows: `start.bat`  
   Linux: `./start.sh`
4. In the launcher, choose **Everything** (or the services you need) and start them.
5. Open Studio at `http://localhost:5173`.
6. Download models from **Settings > Model files** (SFW or NSFW profile), or from the terminal:

   ```powershell
   scripts\download-models.bat sfw
   # or
   scripts\download-models.bat nsfw
   ```

   ```bash
   ./scripts/download-models.sh sfw
   # or
   ./scripts/download-models.sh nsfw
   ```

   Omit the profile to use the saved choice. Interrupted downloads resume. NSFW needs `CIVITAI_TOKEN`. Gated Hugging Face repos need `HF_TOKEN`. See [Download tokens](#download-tokens). Do not commit tokens.

## Option 2: Web local, render remote

The website and gallery stay on your computer. Rendering runs on a cloud GPU. Prefer this when you do not have a suitable local NVIDIA GPU.

### Requirements (local computer)

- Windows or Linux
- [uv](https://docs.astral.sh/uv/getting-started/installation/) and Node.js as above
- No local NVIDIA GPU, Git, or model files required on this machine

### Steps

1. Clone this repository and open a terminal in the repo root.
2. Install the web stack only:

   Windows:

   ```powershell
   scripts\setup-backends.ps1 -WebOnly
   ```

   Linux:

   ```bash
   scripts/setup-backends.sh --web-only
   ```
3. Start the launcher (`start.bat` or `./start.sh`), choose **Web only**, and start it.
4. Open Studio at `http://localhost:5173`.
5. In Studio, open **Settings > Rendering servers** and generate `IMAGINE_RENDER_TOKEN` before any cloud deploy. The render host needs that value in its environment at startup. Create `CIVITAI_TOKEN` / `HF_TOKEN` now too if the model profile needs them; see [Download tokens](#download-tokens).
6. Deploy a rendering host with those tokens in its env, and leave it running:
   - [Vast.ai rendering host](vast.md) (SSH tunnel)
   - [Runpod rendering host](runpod.md)
7. Back in **Settings > Rendering servers**, enter that host's ComfyUI and llama.cpp URLs and the same bearer token. For Vast.ai, choose **Vast.ai** so Studio fills `127.0.0.1` ports and builds the SSH tunnel command.
8. Models download on the render host (about 70 GB on first start).

## Download tokens

Paste tokens into the environment of a local download, or into the same variables on a Runpod or Vast.ai render host. Do not commit them.

### Civitai

1. Open your user menu, then **Settings**.
2. Open **Security & Apps**.
3. Choose **Add API key**.
4. Name the key, for example `Imagine studio`.
5. Set **Permission preset** to **Read Only**.
6. Save, then copy the key into `CIVITAI_TOKEN`.

Read Only can download models. It cannot run generation jobs or spend Buzz. Presets that can generate are **AI Services** and **Full Access**; this download does not need them.

![Civitai Create API Key dialog. The name is Imagine studio and the permission preset is Read Only.](screenshots/civitai-api-key.png)

### Hugging Face

1. Open your user menu, then **Access Tokens**.
2. Choose **Create new token**.
3. Set **Token type** to **Read**. This cannot be changed after the token is created.
4. Name the token, for example `Imagine studio`.
5. Create the token, then copy it into `HF_TOKEN`.

[Create a Read token named Imagine studio](https://huggingface.co/settings/tokens/new?displayName=Imagine+studio&ownUserPermissions=repo.content.read&canReadGatedRepos=true&tokenType=read). That link opens the form with Read already selected, including permission to read gated repositories.

![Hugging Face Create new Access Token dialog. Token type Read is selected and the name is Imagine studio.](screenshots/huggingface-access-token.png)
