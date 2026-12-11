# API

Interactive documentation is available at `http://localhost:8000/docs` when the backend is running.

## Main routes

| Route | Purpose |
| --- | --- |
| `POST /api/jobs` | Queue an image, video or edit |
| `GET /api/jobs` | List jobs |
| `GET /api/jobs/{id}` | Get job status and progress |
| `GET /api/jobs/{id}/events` | Stream one job's SSE events |
| `POST /api/jobs/{id}/cancel` | Cancel a queued or running job |
| `GET /api/capabilities` | Server limits and available models/RefMods. `low_vram` follows the rendering computer when it can be asked. |
| `GET /api/render/info` | On the rendering computer, port 8190: launch options (`low_vram`, and further fields as they are added). Bearer token when `IMAGINE_RENDER_TOKEN` is set. `GET /health` on that port stays open for the launcher. |
| `GET /api/gallery` | Stacked gallery |
| `GET /api/assets/{id}` | Asset metadata |
| `GET /api/assets/{id}/file` | Download media |
| `GET /api/assets/{id}/download` | Download media with updated Civitai metadata |
| `POST /api/assets/{id}/remix` | Build a new job from an asset recipe |
| `POST /api/assets/{id}/postprocess` | Upscale or interpolate a video |
| `GET/PUT /api/settings/servers` | Read or update `comfy_url`, `llm_url` and optional `render_token` |
| `POST /api/assets/delete` | Preview or delete a selection and descendants |

Rendering URLs and the bearer token are persisted in `data/render-servers.json`. URL changes apply when the queue is idle and wait until generation/prompt preparation finishes.
