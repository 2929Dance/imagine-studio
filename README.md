# Imagine Studio

Imagine Studio is a local-first image and video workspace. It expands rough prompts with a local LLM, renders images with Moss Image or H3 Still, creates I2VA/T2VA videos with MiniMax-H3, and keeps every result and its remix recipe in a searchable gallery.

![Gallery](docs/screenshots/gallery.jpg)

[![Support 2929Dance on Ko-fi](docs/kofi-banner.png)](https://ko-fi.com/2929dance)

## What it includes

- Prompt enhancement and separate prompts for batched image variants
- Moss Image, H3 Still, MiniMax-H3 and optional RefMods
- Live generation progress and ComfyUI previews
- FIFO rendering queue with dynamic VRAM unloading
- Images, edits, videos, RTX VSR, RIFE, tags, ratings and reel playback
- Embedded PNG/MP4 metadata for easy remix and Civitai model attribution
- Local SQLite history and a React/Vite interface

## Quick start

### Web-only setup (local)

The Studio website stays on your computer. Rendering runs on a rented GPU. This computer does not need an NVIDIA GPU, Git, or the model files.

- [uv](https://docs.astral.sh/uv/getting-started/installation/)
- [Python 3.12+](https://www.python.org/downloads/)
- [Node.js](https://nodejs.org/en/download) 20.19+, 22.12+, or 23 or newer, with npm. Windows does not install Node. On Linux and macOS, setup runs `nvm install` only when nvm is already installed.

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

### Vast.ai (cloud GPU)

Open the [Imagine Studio Render (SSH) template](https://cloud.vast.ai/?ref_id=899994&creator_id=899994&name=Imagine%20Studio%20Render%20(SSH)). That link already applies the template filters. Reach the instance through an SSH tunnel. Prefer an offer with a high download speed (the ↓ Mbps figure). See [Vast.ai deployment](docs/vast.md).

> [!NOTE]
> The first start downloads about 70 GB. The GPU is billed while that download runs, and Vast bills the transfer at the offer's internet rate. A 70 GB volume keeps billing after the GPU is stopped.

### Runpod (cloud GPU)

[Create a Runpod account](https://runpod.io?ref=ufa2782o), then deploy the [Imagine Studio template](https://console.runpod.io/hub/template/gixgley2qd?ref=ufa2782o). See [Runpod deployment](docs/runpod.md).

### Fully local

#### Prerequisites

- An NVIDIA GPU that `nvidia-smi` can see
- [uv](https://docs.astral.sh/uv/getting-started/installation/)
- [Python 3.12+](https://www.python.org/downloads/)
- [Git](https://git-scm.com/install/)

Rendering setup stops if `nvidia-smi` finds no GPU. CPU, AMD, and Intel GPUs are not detected. [Git](https://git-scm.com/install/) is used to clone ComfyUI. Model files are downloaded later and are not part of this check.

The Studio site also needs [Node.js](https://nodejs.org/en/download) 20.19+, 22.12+, or 23 or newer, with npm. Setup does not install Node on Windows. On Linux and macOS it runs `nvm install` only when nvm is already present. Windows `setup-backends.ps1` also skips the web dependency install unless `-WebOnly` is set, and that switch skips the GPU engines.

#### Windows

```powershell
scripts\setup-backends.ps1
start.bat
```

#### Linux

```bash
scripts/setup-backends.sh
./start.sh
```

The setup command installs ComfyUI, llama.cpp, custom nodes and frontend dependencies. It does not download model weights. Use **Settings > Model files** in the browser, or download a profile from the terminal:

```powershell
# Windows
scripts\download-models.bat sfw
# or
scripts\download-models.bat nsfw
```

```bash
# Linux
./scripts/download-models.sh sfw
# or
./scripts/download-models.sh nsfw
```

Open the launcher, choose **Everything** or the services you need, and start them. The Studio is normally available at `http://localhost:5173`.

## Documentation

- [Documentation index](docs/index.md)
- [Installation and setup](docs/setup.md)
- [Local, split-host and launcher usage](docs/usage.md)
- [Models and RefMods](docs/models.md)
- [Vast.ai deployment](docs/vast.md)
- [Runpod deployment](docs/runpod.md)
- [Environment variables](docs/configuration.md)
- [Architecture](docs/architecture.md)
- [API](docs/api.md)
- [Localization](docs/localization.md)
- [Development](docs/development.md)
- [License and notices](docs/license.md)

## Responsible use

Imagine Studio can generate and edit NSFW images and video. You are responsible for how you use it and must comply with the laws, consent, privacy, age, copyright, trademark and platform rules that apply where you live and where you use or publish generated content.

Do not use this tool to depict real persons in NSFW or otherwise harmful situations, including through prompts, RefMods, source images or edited media. Do not generate sexual content involving minors, non-consensual or exploitative content, or content that impersonates or harms another person. Use only fictional characters or material you are authorized to use.

## Disclaimer

THE SOFTWARE AND ANY GENERATED OUTPUT ARE PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR IMPLIED. The project authors are not responsible for generated content, third-party models or services, legal compliance, loss of data, or damages resulting from use of the software.

## License

The application code is MIT licensed. See [License and notices](docs/license.md) for third-party software and model license guidance.
