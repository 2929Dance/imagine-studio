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
             |
             v
        data/media + data/imagine.db
```

## Backend

The FastAPI application in `backend/app` owns job persistence, the FIFO queue, prompt enhancement and asset lineage. ComfyUI progress and previews are relayed through SSE.

## ComfyUI

Workflows live in `backend/comfy_workflows`. Execution uses API-format workflow JSON. Bundled custom nodes provide H3 Still support, VRAM staging and additional sampler behavior.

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
