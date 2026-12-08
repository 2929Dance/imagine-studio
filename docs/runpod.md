# Runpod rendering host

[Create a Runpod account](https://runpod.io?ref=ufa2782o).

The recommended layout is:

```text
Local computer
  frontend + FastAPI + SQLite + data/media

Runpod GPU pod
  80 GB container disk
    ComfyUI + llama.cpp at /opt/imagine-engines
  70 GB network volume at /workspace
    downloaded model weights
```

Use an RTX Pro 5000, RTX 5090, or RTX Pro 6000. Those cards are the ones that handle longer and high-resolution videos. Deploy the [Imagine Studio template](https://console.runpod.io/hub/template/gixgley2qd?ref=ufa2782o).

The web/backend computer stays local and owns the gallery. The GPU pod is disposable after the queue drains. The network volume keeps the downloaded weights.

## Recommended image

Use a published GHCR image:

```text
ghcr.io/2929dance/imagine-studio-runpod:latest
```

Manual workflow_dispatch builds can publish a custom tag. Publishing a GitHub Release publishes semantic-version tags and `latest` for stable releases.

## Build

From the repository root:

```bash
docker build -f deploy/runpod/Dockerfile -t imagine-studio-render .
```

## Run

```bash
docker run --gpus all --network=host \
  -v imagine-models:/workspace \
  -e IMAGINE_MODEL_PROFILE=nsfw \
  -e IMAGINE_AUTODOWNLOAD_MODELS=true \
  -e CIVITAI_TOKEN="<required-for-the-default-nsfw-profile>" \
  -e HF_TOKEN="<optional-hugging-face-token>" \
  -e IMAGINE_LLAMA_GPU_LAYERS=999 \
  -e IMAGINE_LLM_KV_OFFLOAD=true \
  -e IMAGINE_LLM_CONTEXT_SIZE=3072 \
  -e IMAGINE_LLM_THREADS=8 \
  -e IMAGINE_RENDER_TOKEN="<generate-this-in-studio-settings>" \
  imagine-studio-render
```

The container:

1. runs the shared setup engine;
2. downloads/updates ComfyUI and llama.cpp;
3. uses `/workspace/models` for weights and `/opt/imagine-engines` for mutable engines;
4. starts llama.cpp and ComfyUI on loopback-only internal ports;
5. exposes bearer-protected proxies on 8080 and 8188;
6. stays alive as the container/launcher supervisor.

## Storage

Use an **80 GB** container disk and a **70 GB** network volume mounted at `/workspace`.

The network volume holds the downloaded weights:

```text
/workspace/models/
```

The container disk holds the engines and a local copy of the checkpoints ComfyUI reads. On startup the container copies those files from `/workspace/models` to `/opt/imagine-engines/ComfyUI/models`, so later reads stay on the Pod disk. Generated media stays on the local web backend; ComfyUI output is downloaded over the API.

## Network

Generate a token in **Studio Settings > Rendering servers**, then set `IMAGINE_RENDER_TOKEN` to the same value on Runpod. ComfyUI and llama.cpp require `Authorization: Bearer <token>` on ports 8188 and 8080.

For Runpod's HTTP Proxy, leave TLS variables unset. Runpod terminates external HTTPS and forwards plain HTTP to the container ports. Configure the local Studio URLs with Runpod's `https://<pod-id>-<port>.proxy.runpod.net` addresses. Proxy requests have Runpod's idle-timeout and body-size limits.

For direct TCP exposure, mount a persistent `/workspace` volume and expose ports `8080` and `8188`. Direct TCP is unencrypted unless the container serves TLS: mount a certificate and key, set both `IMAGINE_RENDER_TLS_CERT` and `IMAGINE_RENDER_TLS_KEY`, and use `https://` URLs locally. Direct TCP avoids HTTP proxy idle-timeout and body-size limits.

## Environment

See [`configuration.md`](configuration.md) and [`deploy/runpod/render.env.example`](../deploy/runpod/render.env.example).
