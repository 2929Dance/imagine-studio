# Installation and setup

Imagine Studio has two supported layouts. Pick one, then follow that option's steps.

1. **Host everything locally** — Studio, ComfyUI, llama.cpp, and model weights all run on one NVIDIA GPU computer. Gallery data stays on that machine.
2. **Web local, render remote** — Studio, SQLite, and media stay on your computer. Rendering runs on a rented GPU (Vast.ai or Runpod).

## What to install

Install these yourself before running setup. Setup does **not** install a system Python; [uv](https://docs.astral.sh/uv/getting-started/installation/) downloads and manages Python 3.12.

| Software | Option 1 (everything local) | Option 2 (web local, render remote) |
| --- | --- | --- |
| [uv](https://docs.astral.sh/uv/getting-started/installation/) | Required | Required |
| [Node.js](https://nodejs.org/en/download) 20.19+, 22.12+, or 23+ with npm | Required | Required |
| [Git](https://git-scm.com/install/) | Required (clones ComfyUI) | Not required |
| NVIDIA GPU (`nvidia-smi`) | Required (24 GB VRAM / 32 GB RAM recommended) | Not required |
| Disk for models (~70 GB) | On this computer | On the cloud render host |

On Windows, install Node yourself. On Linux and macOS, setup runs `nvm install` only if nvm is already present. Local rendering is NVIDIA/CUDA only.

## Option 1: Host everything locally

1. Clone this repository and open a terminal in the repo root.

2. Install backends and the web UI.

    Windows:

    ```powershell
    scripts\setup-backends.ps1
    ```

    Linux:

    ```bash
    scripts/setup-backends.sh
    ```

    This installs ComfyUI, llama.cpp, custom nodes (including Spark-H3 attention on supported NVIDIA GPUs), and frontend dependencies. It does not download model weights.

3. Start the launcher (`start.bat` or `./start.sh`), choose **Everything**, and start the services.

4. Open Studio at `http://localhost:5173`.

5. Download models from **Settings > Model files** (SFW or NSFW), or run:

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

    NSFW needs `CIVITAI_TOKEN`. Gated Hugging Face repos need `HF_TOKEN`. See [Download tokens](#download-tokens). Do not commit tokens.

## Option 2: Web local, render remote

1. Clone this repository and open a terminal in the repo root.

2. Install the web stack only.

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

5. In **Settings > Rendering servers**, generate `IMAGINE_RENDER_TOKEN` before any cloud deploy. The render host needs that value in its environment at startup. Create `CIVITAI_TOKEN` / `HF_TOKEN` now too if the model profile needs them; see [Download tokens](#download-tokens).

6. Deploy a rendering host with those tokens in its env, and leave it running:

    - [Vast.ai rendering host](vast.md) (SSH tunnel)
    - [Runpod rendering host](runpod.md)

7. Back in **Settings > Rendering servers**, enter that host's ComfyUI and llama.cpp URLs and the same bearer token. Studio asks the same computer on port 8190 whether Low VRAM mode is on; you do not enter that URL. For Vast.ai, choose **Vast.ai** so Studio fills `127.0.0.1` ports and builds the SSH tunnel command, including the forward for port 8190.

8. Models download on the render host (about 70 GB on first start).

Studio has no application sign-in. Keep its ports on a trusted LAN, VPN, or reverse proxy; do not expose the launcher or Studio directly to the public internet.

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
