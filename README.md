# Imagine Studio

Imagine Studio is a local-first image and video workspace. It expands rough prompts with a local LLM, renders images with Moss Image or H3 Still, creates I2VA/T2VA videos with MiniMax-H3, and keeps every result and its remix recipe in a searchable gallery.

![Gallery](docs/screenshots/gallery.jpg)

## What it includes

- Prompt enhancement and separate prompts for batched image variants
- Moss Image, H3 Still, MiniMax-H3 and optional RefMods
- Live generation progress and ComfyUI previews
- FIFO rendering queue with dynamic VRAM unloading
- Images, edits, videos, RTX VSR, RIFE, tags, ratings and reel playback
- Embedded PNG/MP4 metadata for easy remix and Civitai model attribution
- Local SQLite history and a React/Vite interface

## Prerequisites

- Windows or Linux
- NVIDIA GPU with at least 24 GB VRAM and 32 GB system RAM recommended
- Python 3.12+
- `uv`
- Node.js 22.12+ for the web frontend
- Git
- Approximately 70 GB free disk space for models

Automatic rendering setup currently supports NVIDIA/CUDA. Web-only setup can run on a computer without an NVIDIA GPU. CPU, AMD and Intel rendering are not configured automatically.

## Quick start locally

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

## Quick start with Runpod

[Create a Runpod account](https://runpod.io?ref=ufa2782o).

1. Build or pull the published Runpod render image.
2. Start a GPU Pod with `/workspace` mounted for persistent engines and models.
3. Expose ports `8080` and `8188` through Runpod's HTTP Proxy.
4. Generate a bearer token in **Settings > Rendering servers**.
5. Set `IMAGINE_RENDER_TOKEN` to that exact token in the Pod.
6. In Studio, use the Pod's HTTPS proxy URLs and the same bearer token.

Example image:

```text
ghcr.io/2929dance/imagine-studio-runpod:latest
```

Runpod HTTP Proxy provides external HTTPS and forwards to the container over HTTP. The container keeps its llama.cpp and ComfyUI services on loopback and protects both public proxy ports with the bearer token.

See [Runpod deployment](docs/runpod.md) for the pod layout, persistent volume and direct-TCP/TLS options.

## Quick start with Vast.ai

[Create a Vast.ai account](https://cloud.vast.ai/?ref_id=899994). Rent a GPU and reach it through an SSH tunnel. The first start downloads about 70 GB, so prefer an offer with a high download speed (the ↓ Mbps figure). That transfer is billed at the offer's internet rate, and a 70 GB volume keeps billing after the GPU is stopped. See [Vast.ai deployment](docs/vast.md).

## Documentation

- [Documentation index](docs/index.md)
- [Installation and setup](docs/setup.md)
- [Local, split-host and launcher usage](docs/usage.md)
- [Models and RefMods](docs/models.md)
- [Runpod deployment](docs/runpod.md)
- [Vast.ai deployment](docs/vast.md)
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
