# Imagine Studio Runpod Render Pod

A reusable Runpod Pod template for running Imagine Studio's ComfyUI and llama.cpp rendering services on an A40 GPU.

## Description

This template runs the GPU rendering side of Imagine Studio while the web interface, FastAPI backend, SQLite database, and generated gallery remain on the user's local computer. It pulls the published `ghcr.io/2929dance/imagine-studio-runpod` image, installs missing engines, downloads the selected model profile into persistent storage, and protects the ComfyUI and llama.cpp HTTP endpoints with a shared bearer token.

The recommended configuration uses one NVIDIA A40, CUDA 13.2, and a 50 GB container disk. Mount a Runpod global volume at `/runpod-volume`; model weights are stored at `/runpod-volume/models`. Keep `/workspace` on the Pod container disk because ComfyUI's Python/CUDA environment requires normal package extraction and rename operations that restricted global-volume filesystems may reject. Expose container HTTP ports `8080` and `8188` through Runpod's HTTP Proxy. The template definition is kept in [`deploy/runpod/template.json`](../deploy/runpod/template.json).

## Getting Started

### Dependencies

* A Runpod account with access to Secure Cloud.
* An NVIDIA A40.
* A Runpod global volume mounted at `/runpod-volume`.
* A published image:

```text
ghcr.io/2929dance/imagine-studio-runpod:latest
```

* Three Runpod Secrets when the template's default secret references are used:
  * `IMAGINE_RENDER_TOKEN`: a strong token shared with the local Studio web backend.
  * `CIVITAI_TOKEN`: required for the NSFW model profile.
  * `HF_TOKEN`: optional for gated Hugging Face downloads.
* Local Imagine Studio running in Web-only mode.

### Using the template

1. Create a private Runpod template from [`deploy/runpod/template.json`](../deploy/runpod/template.json).
2. Create or select a Runpod global volume for model weights.
3. Create an A40 Pod from the template and mount the global volume at `/runpod-volume`.
4. Expose HTTP ports `8080` and `8188`.
5. Set the required Runpod Secrets and any desired environment overrides.
6. Start the Pod and wait for engine setup and model downloads to finish.
7. In local Studio, open **Settings > Rendering servers** and enter the Pod proxy URLs:

```text
https://<pod-id>-8080.proxy.runpod.net
https://<pod-id>-8188.proxy.runpod.net
```

Template defaults:

```text
IMAGINE_MODEL_PROFILE=sfw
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

Set `IMAGINE_MODEL_PROFILE=nsfw` only when `CIVITAI_TOKEN` is configured.

## Help

* If the container rejects startup, verify that `IMAGINE_RENDER_TOKEN` exists and is at least 32 characters.
* If NSFW profile downloads fail, verify that `CIVITAI_TOKEN` is set and valid.
* If a gated Hugging Face download fails, configure `HF_TOKEN`.
* If ComfyUI or llama.cpp is unreachable, confirm that HTTP ports `8080` and `8188` were exposed during Pod creation and that the same bearer token is saved in Studio.
* Runpod's HTTP Proxy has a request idle-timeout and request-size limits. Use direct TCP with container TLS if that affects long-running traffic.
* Configure ports on Pod creation rather than relying on stored template port entries if the Runpod template editor reports `port label is required`.

Models are written to `/runpod-volume/models` and survive Pod replacement. Engines and the Python/CUDA environment remain under `/workspace` on the Pod container disk because package installation requires normal POSIX rename and permission operations.

## Authors

2929Dance

[@2929Dance](https://github.com/2929Dance)

## Version History

* 0.1
    * Initial A40 Runpod render template
