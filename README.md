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

Studio runs on your computer; rendering runs on a rented GPU. No local NVIDIA GPU, Git, or model files required.

```powershell
# Windows
scripts\setup-backends.ps1 -WebOnly
start.bat
```

```bash
# Linux
scripts/setup-backends.sh --web-only
./start.sh
```

Choose **Web only** in the launcher. Studio is at `http://localhost:5173`. Full prerequisites, Node notes, and Settings steps: [Installation and setup](https://2929dance.github.io/imagine-studio/setup/#web-only-setup-local).

### Vast.ai (cloud GPU)

Open the [Imagine Studio Render (SSH) template](https://cloud.vast.ai/?ref_id=899994&creator_id=899994&name=Imagine%20Studio%20Render%20(SSH)), prefer a high download speed (↓ Mbps), and reach the instance through an SSH tunnel. Details and cost notes: [Vast.ai rendering host](https://2929dance.github.io/imagine-studio/vast/).

### Runpod (cloud GPU)

[Create a Runpod account](https://runpod.io?ref=ufa2782o), then deploy the [Imagine Studio template](https://console.runpod.io/hub/template/gixgley2qd?ref=ufa2782o). Details: [Runpod rendering host](https://2929dance.github.io/imagine-studio/runpod/).

### Fully local

Needs an NVIDIA GPU (`nvidia-smi`), uv, Python 3.12+, Git, and Node for the web UI.

```powershell
# Windows
scripts\setup-backends.ps1
start.bat
```

```bash
# Linux
scripts/setup-backends.sh
./start.sh
```

Then download models from **Settings > Model files** or `scripts/download-models`. Full prerequisites and flags: [Installation and setup](https://2929dance.github.io/imagine-studio/setup/#fully-local-setup).

## Documentation

Full docs (setup, cloud GPU hosts, configuration, API, and more): [https://2929dance.github.io/imagine-studio/](https://2929dance.github.io/imagine-studio/)

## Responsible use

Imagine Studio can generate and edit NSFW images and video. You are responsible for how you use it and must comply with the laws, consent, privacy, age, copyright, trademark and platform rules that apply where you live and where you use or publish generated content.

Do not use this tool to depict real persons in NSFW or otherwise harmful situations, including through prompts, RefMods, source images or edited media. Do not generate sexual content involving minors, non-consensual or exploitative content, or content that impersonates or harms another person. Use only fictional characters or material you are authorized to use.

## Disclaimer

THE SOFTWARE AND ANY GENERATED OUTPUT ARE PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR IMPLIED. The project authors are not responsible for generated content, third-party models or services, legal compliance, loss of data, or damages resulting from use of the software.

## License

The application code is MIT licensed. See [License and notices](https://2929dance.github.io/imagine-studio/license/) for third-party software and model license guidance.
