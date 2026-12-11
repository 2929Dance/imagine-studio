# Imagine Studio Vast.ai Render Template

Set up the local website first. Follow [Web local, render remote](https://2929dance.github.io/imagine-studio/setup/#option-2-web-local-render-remote). This template is only the cloud GPU.

A reusable Vast.ai template for running Imagine Studio's ComfyUI and llama.cpp rendering services, reached securely through an SSH tunnel from the user's computer.

## Description

This template runs the GPU rendering side of Imagine Studio while the web interface, FastAPI backend, SQLite database, and generated gallery remain on the user's local computer. It pulls the published `ghcr.io/2929dance/imagine-studio-runpod` image, installs missing engines, downloads the selected model profile into `/workspace/models`, and protects the ComfyUI and llama.cpp HTTP endpoints with a shared bearer token.

Unlike Runpod, Vast has no platform HTTPS proxy for app ports. The template therefore uses **SSH launch mode**, does **not** publish ports 8080/8188/8190, and expects the user to forward those ports locally. Port 8190 is Render info. The template definition is kept in [`deploy/vast/template.json`](https://github.com/2929Dance/imagine-studio/blob/main/deploy/vast/template.json).

## Getting Started

### Dependencies

* The [Imagine Studio Render (SSH) template](https://cloud.vast.ai/?ref_id=899994&creator_id=899994&name=Imagine%20Studio%20Render%20(SSH)) and an SSH public key registered on the account. The template link applies the offer filters.
* An NVIDIA GPU with at least 24 GB VRAM. For longer and high-resolution videos, use an RTX Pro 5000, RTX 5090, or RTX Pro 6000.
* **80 GB** of container disk, plus a **70 GB** local volume mounted at `/workspace` for the model download.
* At least **24 GB** of GPU VRAM, **60 GB** of CPU RAM, a DLP score of at least **150**, and **1000 Mbps** download (the ↓ figure on the offer card). Download bandwidth must cost no more than **$14 per TB**. Prefer an RTX Pro 5000, RTX 5090, or RTX Pro 6000 for longer and high-resolution videos.
* Check the offer's Price Breakdown for the per-TB internet rate and the volume price.
* A published image:

```text
ghcr.io/2929dance/imagine-studio-runpod:latest
```

* Environment variables (prefer Vast **Account → Environment Variables** for secrets):
  * `IMAGINE_RENDER_TOKEN`: a strong token shared with the local Studio web backend.
  * `CIVITAI_TOKEN`: required for the NSFW model profile. Create a Read Only key; see [Installation and setup](setup.md#civitai).
  * `HF_TOKEN`: optional for gated Hugging Face downloads. Create a Read token; see [Installation and setup](setup.md#hugging-face).
* Local Imagine Studio running in Web-only mode.

> [!NOTE]
> The first start downloads about **70 GB**. The GPU bills during that download, and Vast bills the transfer at the offer's per-TB internet rate. That fee is the bandwidth setup cost. The 70 GB volume keeps billing after the GPU is stopped (on one offer, about $0.024 per hour).

### Using the template

1. Open the [Imagine Studio Render (SSH) template](https://cloud.vast.ai/?ref_id=899994&creator_id=899994&name=Imagine%20Studio%20Render%20(SSH)). The search is already filtered. Maintainers can recreate it from [`deploy/vast/template.json`](https://github.com/2929Dance/imagine-studio/blob/main/deploy/vast/template.json).
2. Launch mode: **Interactive shell server, SSH**, with direct SSH preferred.
3. Do **not** add public ports `8080`, `8188`, or `8190`.
4. Use the On-start command from [`template.json`](https://github.com/2929Dance/imagine-studio/blob/main/deploy/vast/template.json) (runs [`onstart.sh`](https://github.com/2929Dance/imagine-studio/blob/main/deploy/vast/onstart.sh)).
5. Set `IMAGINE_RENDER_TOKEN` and any download tokens.
6. Rent a matching offer, start the instance, and wait for engine setup / model downloads.
7. On the local computer, register an SSH key if needed and open the tunnel. See [Vast.ai rendering host](vast.md#one-time-ssh-key-on-vast).
8. In Studio **Settings → Rendering servers**, choose **Vast.ai** (local tunnel URLs):

```text
http://127.0.0.1:8080
http://127.0.0.1:8188
```

The tunnel command also forwards `127.0.0.1:8190` for Render info. Studio calls that port itself.

Template defaults:

```text
IMAGINE_MODEL_PROFILE=nsfw
IMAGINE_AUTODOWNLOAD_MODELS=true
IMAGINE_LLAMA_GPU_LAYERS=999
IMAGINE_LLM_KV_OFFLOAD=true
IMAGINE_LLM_CONTEXT_SIZE=3072
IMAGINE_LLM_THREADS=8
IMAGINE_LLM_BATCH_SIZE=2048
IMAGINE_LLM_UBATCH_SIZE=512
LLAMA_TAG=b12359
LLAMA_CUDA=12.8
TORCH_INDEX=cu130
```

`IMAGINE_MODEL_PROFILE=nsfw` is the default, so `CIVITAI_TOKEN` is required. Set the profile to `sfw` to use the stock models instead.

## Help

* If the container rejects startup, verify that `IMAGINE_RENDER_TOKEN` exists and is at least 32 characters.
* If NSFW profile downloads fail, verify that `CIVITAI_TOKEN` is set and valid.
* If a gated Hugging Face download fails, configure `HF_TOKEN`.
* If Studio cannot reach the engines, confirm the SSH tunnel is still running and that the URLs are localhost HTTP (not a public Vast IP).
* Prefer direct SSH offers; proxy SSH works on more machines but is slower for large transfers.
* Never publish a template that embeds real tokens.

Models are written to `/workspace/models`. Engines and the Python/CUDA environment live at `/opt/imagine-engines`.

## Authors

2929Dance

[@2929Dance](https://github.com/2929Dance)

## Version History

* 0.1 — Initial SSH-tunnel Vast template
