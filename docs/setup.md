# Installation and setup

## Requirements

- Windows or Linux
- NVIDIA GPU with at least 24 GB VRAM and 32 GB system RAM recommended for fully local rendering
- [uv](https://docs.astral.sh/uv/getting-started/installation/)
- [Python 3.12+](https://www.python.org/downloads/)
- [Node.js](https://nodejs.org/en/download) 20.19+, 22.12+, or 23 or newer, with npm, for the web interface
- [Git](https://git-scm.com/install/) for fully local rendering setup (used to clone ComfyUI)
- Approximately 70 GB of disk space for downloaded models

Automatic rendering setup supports NVIDIA/CUDA only. It checks `nvidia-smi` before installing rendering dependencies. CPU, AMD, and Intel GPUs are not detected. Web-only setup does not require an NVIDIA GPU, Git, or the model files. Model weights are downloaded later and are not part of the GPU check.

Setup does not install Node on Windows. On Linux and macOS it runs `nvm install` only when nvm is already present. Windows `setup-backends.ps1` also skips the web dependency install unless `-WebOnly` is set, and that switch skips the GPU engines.

## Web-only setup (local)

The Studio website stays on your computer. Rendering runs on a rented GPU.

Windows:

```powershell
scripts\setup-backends.ps1 -WebOnly
start.bat
```

Linux:

```bash
scripts/setup-backends.sh --web-only
./start.sh
```

In the launcher, choose **Web only** and start it. Studio is at `http://localhost:5173`. After the cloud GPU is running, open **Settings > Rendering servers** and enter that host's URLs and the shared bearer token.

Cloud GPU walkthroughs:

- [Vast.ai rendering host](vast.md)
- [Runpod rendering host](runpod.md)

## Fully local setup

### Windows

```powershell
scripts\setup-backends.ps1
start.bat
```

### Linux

```bash
scripts/setup-backends.sh
./start.sh
```

The setup scripts are idempotent. They install ComfyUI, llama.cpp, required custom nodes and frontend dependencies. They do not download model weights.

Useful setup flags include `-Update`, `-Verify`, `-SkipComfy`, `-SkipLlama`, `-LlamaTag`, `-LlamaCuda` and `-TorchIndex`. Run `python scripts/setup_backends.py --help` for the shared CLI options.

Open the launcher, choose **Everything** or the services you need, and start them. The Studio is normally available at `http://localhost:5173`.

## Download models

Open **Settings > Model files**, choose an SFW or NSFW profile, and download missing files. You can also download a profile from the terminal:

```powershell
scripts\download-models.bat sfw
scripts\download-models.bat nsfw
```

```bash
./scripts/download-models.sh sfw
./scripts/download-models.sh nsfw
```

Omit the profile to use the saved choice. Interrupted downloads resume. The NSFW profile needs `CIVITAI_TOKEN`. Gated Hugging Face repositories need `HF_TOKEN`. Paste each value into the environment of a local download, or into the same variables on a Runpod or Vast.ai render host. Do not commit the tokens.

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

## Start Studio

### Windows

```powershell
start.bat
```

### Linux

```bash
./start.sh
```

Choose Everything, Rendering only or Web only in the launcher, then start the selected services. See [Usage](usage.md) for launcher modes and split-host networking.
