# Runpod rendering host

The recommended layout is:

```text
Local computer
  frontend + FastAPI + SQLite + data/media

Runpod GPU pod
  ComfyUI + llama.cpp + network volume with models
```

The web/backend computer stays local and owns the gallery. The GPU pod is disposable after the queue drains.

## Build

From the repository root:

```bash
docker build -f deploy/runpod/Dockerfile -t imagine-studio-render .
```

## Run

```bash
docker run --gpus all --network=host \
  -v imagine-models:/workspace \
  -e IMAGINE_RENDER_HOST=0.0.0.0 \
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
3. uses `/workspace/models` for weights;
4. starts llama.cpp and ComfyUI on loopback-only internal ports;
5. exposes bearer-protected proxies on 8080 and 8188;
6. stays alive as the container/launcher supervisor.

## Persistent volume

Mount a persistent volume at `/workspace`. It should contain:

```text
/workspace/models/
/workspace/engines/
/workspace/data/
```

Store model weights and engines on the volume. Generated media stays on the local web backend; ComfyUI output is downloaded over the API.

## Network

Generate a token in **Studio Settings > Rendering servers**, then set `IMAGINE_RENDER_TOKEN` to the same value on Runpod. ComfyUI and llama.cpp require `Authorization: Bearer <token>` on ports 8188 and 8080. Use HTTPS or a private route such as Tailscale or SSH forwarding.

In the Runpod pod configuration, expose TCP ports `8080` and `8188` and mount `/workspace` as persistent storage. The container requires a token of at least 32 characters. For TLS, mount a certificate and key, then set both `IMAGINE_RENDER_TLS_CERT` and `IMAGINE_RENDER_TLS_KEY`. When TLS is configured, use `https://` URLs locally; otherwise use a private HTTPS/Tailscale or SSH tunnel.

## Environment

See [`configuration.md`](configuration.md) and [`deploy/runpod/render.env.example`](../deploy/runpod/render.env.example).
