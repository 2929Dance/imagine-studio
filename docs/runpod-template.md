# Imagine Studio Runpod Render Pod

Set up the local website first. Follow [Web local, render remote](https://2929dance.github.io/imagine-studio/setup/#option-2-web-local-render-remote). This template is only the cloud GPU.

A reusable Runpod Pod template for running Imagine Studio's ComfyUI and llama.cpp rendering services.

## Description

This template runs the GPU rendering side of Imagine Studio while the web interface, FastAPI backend, SQLite database, and generated gallery remain on the user's local computer. It pulls the published `ghcr.io/2929dance/imagine-studio-runpod` image, installs missing engines, downloads the selected model profile into persistent storage, and protects the ComfyUI and llama.cpp HTTP endpoints with a shared bearer token.

The recommended GPUs are an RTX Pro 5000, RTX 5090, or RTX Pro 6000. Those cards handle longer and high-resolution videos. Use CUDA 13.2, an **80 GB** container disk, and a **70 GB** network volume mounted at `/workspace` for the downloaded weights. Engines and the staged ComfyUI model copies live on the container disk at `/opt/imagine-engines`. Expose container HTTP ports `8080`, `8188`, and `8190` through Runpod's HTTP Proxy. Port 8190 serves Render info so Studio can read launch options such as Low VRAM. Deploy the [Imagine Studio template](https://console.runpod.io/hub/template/gixgley2qd?ref=ufa2782o). The template definition is kept in [`deploy/runpod/template.json`](https://github.com/2929Dance/imagine-studio/blob/main/deploy/runpod/template.json).

## Getting Started

### Dependencies

* A [Runpod account](https://runpod.io?ref=ufa2782o) with access to Secure Cloud.
* An RTX Pro 5000, RTX 5090, or RTX Pro 6000.
* An **80 GB** container disk and a **70 GB** network volume mounted at `/workspace`.
* A published image:

```text
ghcr.io/2929dance/imagine-studio-runpod:latest
```

* Three Runpod Secrets when the template's default secret references are used:
  * `IMAGINE_RENDER_TOKEN`: a strong token shared with the local Studio web backend.
  * `CIVITAI_TOKEN`: required for the NSFW model profile. Create a Read Only key; see [Installation and setup](setup.md#civitai).
  * `HF_TOKEN`: optional for gated Hugging Face downloads. Create a Read token; see [Installation and setup](setup.md#hugging-face).
* Local Imagine Studio running in Web-only mode.

### Using the template

1. Open the [Imagine Studio template](https://console.runpod.io/hub/template/gixgley2qd?ref=ufa2782o).
2. Create or select a **70 GB** network volume for model weights.
3. Create a Pod on an RTX Pro 5000, RTX 5090, or RTX Pro 6000 with an **80 GB** container disk, and keep the volume mounted at `/workspace`.
4. Expose HTTP ports `8080`, `8188`, and `8190`.
5. Set the required Runpod Secrets and any desired environment overrides.
6. Start the Pod and wait for engine setup and model downloads to finish.
7. In local Studio, open **Settings > Rendering servers** and enter the Pod proxy URLs:

```text
https://<pod-id>-8080.proxy.runpod.net
https://<pod-id>-8188.proxy.runpod.net
```

Studio derives Render info as `https://<pod-id>-8190.proxy.runpod.net`. Do not paste that URL into Settings.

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
* If ComfyUI, llama.cpp, or Render info is unreachable, confirm that HTTP ports `8080`, `8188`, and `8190` were exposed during Pod creation and that the same bearer token is saved in Studio.
* Runpod's HTTP Proxy has a request idle-timeout and request-size limits. Use direct TCP with container TLS if that affects long-running traffic.
* Configure ports on Pod creation rather than relying on stored template port entries if the Runpod template editor reports `port label is required`.

Downloaded weights are written to `/workspace/models` on the 70 GB network volume and survive Pod replacement. Engines and the staged checkpoints live at `/opt/imagine-engines` on the 80 GB container disk.

## Authors

2929Dance

[@2929Dance](https://github.com/2929Dance)

## Version History

* 0.1
    * Initial Runpod render template
