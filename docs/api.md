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
| `GET /api/capabilities` | Server limits and available models/RefMods. When the render report is reachable, checkpoint/VAE/RefMod/motion-LoRA availability and `low_vram` follow that report only (no local∪remote union). |
| `GET /api/refmods/{name}/thumbnail` | RefMod icon. Proxied from the render host when its inventory report is active; otherwise served from local `models/refmods/`. |
| `GET /api/render/info` | On the rendering computer, port 8190: launch options and inventory (`version` 3: `low_vram`, `model_path_sep`, `h3_unets`, `vaes`, `moss_unets`, `motion_lora`, `refmods` with optional `members` `{concept_type, description}`). Bearer token when `IMAGINE_RENDER_TOKEN` is set. `GET /health` on that port stays open for the launcher. |
| `GET /api/render/refmods/{name}/thumbnail` | On port 8190: RefMod PNG from the rendering computer's `models/refmods/`. |
| `GET /api/gallery` | Stacked gallery |
| `GET /api/assets/{id}` | Asset metadata |
| `GET /api/assets/{id}/file` | Download media |
| `GET /api/assets/{id}/download` | Download media with updated Civitai metadata |
| `POST /api/assets/{id}/remix` | Build a new job from an asset recipe |
| `POST /api/assets/{id}/postprocess` | Upscale or interpolate a video |
| `GET/PUT /api/settings/servers` | Read or update `comfy_url`, `llm_url` and optional `render_token` |
| `POST /api/assets/delete` | Preview or delete a selection and descendants |

Rendering URLs and the bearer token are persisted in `data/render-servers.json`. URL changes apply when the queue is idle and wait until generation/prompt preparation finishes.
