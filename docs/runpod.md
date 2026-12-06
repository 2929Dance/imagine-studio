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
  imagine-studio-render
```

The container:

1. runs the shared setup engine;
2. downloads/updates ComfyUI and llama.cpp;
3. uses `/workspace/models` for weights;
4. starts llama.cpp on 8080 and ComfyUI on 8188;
5. stays alive as the container/launcher supervisor.

## Persistent volume

Mount a persistent volume at `/workspace`. It should contain:

```text
/workspace/models/
/workspace/engines/
/workspace/data/
```

Store model weights and engines on the volume. Generated media stays on the local web backend; ComfyUI output is downloaded over the API.

## Network

Use Tailscale, an SSH tunnel, or another private route. Do not expose raw llama.cpp/ComfyUI ports to the public internet. Configure full URLs in **Studio Settings > Rendering servers**.

## Environment

See [`configuration.md`](configuration.md) and `deploy/runpod/env.example`.
