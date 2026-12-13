# Architecture

```text
Vite + React
    |
    | REST + SSE
    v
FastAPI + SQLite
    | FIFO worker
    +--> llama.cpp (OpenAI-compatible API)
    +--> ComfyUI (HTTP + WebSocket)
    +--> render info (same computer as ComfyUI, port 8190)
             |
             v
        data/media + data/imagine.db
```

## Backend

The FastAPI application in `backend/app` owns job persistence, the FIFO queue, prompt enhancement and asset lineage. ComfyUI progress and previews are relayed through SSE.

A rendering computer also runs a small subset of that API, `app.render_info`. It reports launch options such as Low VRAM. The Studio API asks it on port 8190 (derived from the ComfyUI host) and follows that report. `IMAGINE_LOW_VRAM` on the website computer is only the fallback when the report cannot be reached.

## ComfyUI

Workflows live in `backend/comfy_workflows`. Execution uses API-format workflow JSON. Bundled custom nodes provide H3 Still support, VRAM staging and additional sampler behavior. Setup installs architecture-specific Spark-H3 attention when the GPU is SM86, SM89, or SM120; H3 graphs then prefer Spark over native block-sparse attention.

## llama.cpp

llama.cpp exposes the local prompt-enhancement model through an OpenAI-compatible chat-completions endpoint.

## Frontend

The React/Vite frontend provides the gallery, focus tree, reel, prompts, settings and live job status.

## Storage

New installs use root:

```text
data/
models/
engines/
```

Generated files and thumbnails stay in `data/media`; metadata and queue state stay in `data/imagine.db`.
