# Installation and setup

## Requirements

- Windows or Linux
- NVIDIA GPU with at least 24 GB VRAM and 32 GB system RAM recommended
- Python 3.12+ and [uv](https://docs.astral.sh/uv/)
- Node.js 22.12+ for the web interface
- Git
- Approximately 70 GB of disk space for downloaded models

Automatic rendering setup supports NVIDIA/CUDA only. It checks `nvidia-smi` before installing rendering dependencies. Web-only setup does not require an NVIDIA GPU.

## Local setup

### Windows

```powershell
scripts\setup-backends.ps1
```

For web-only setup:

```powershell
scripts\setup-backends.ps1 -WebOnly
```

### Linux

```bash
scripts/setup-backends.sh
```

For web-only setup:

```bash
scripts/setup-backends.sh --web-only
```

The setup scripts are idempotent. They install ComfyUI, llama.cpp, required custom nodes and frontend dependencies. Models are downloaded separately through the Settings page or the model downloader.

Useful setup flags include `-Update`, `-Verify`, `-SkipComfy`, `-SkipLlama`, `-LlamaTag`, `-LlamaCuda` and `-TorchIndex`. Run `python scripts/setup_backends.py --help` for the shared CLI options.

## Download models

Open **Settings > Model files**, choose an SFW or NSFW profile, and download missing files. The profile is optional:

```powershell
scripts\download-models.bat sfw
scripts\download-models.bat nsfw
```

```bash
./scripts/download-models.sh sfw
./scripts/download-models.sh nsfw
```

Omit the profile to use the saved choice. Interrupted downloads resume. Set `CIVITAI_TOKEN` for gated Civitai downloads and `HF_TOKEN` for gated Hugging Face repositories.

## Start Studio

### Windows

```powershell
start.bat
```

### Linux

```bash
./start.sh
```

Choose Everything, Rendering only or Web only in the launcher, then start the selected services.
