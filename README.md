# Imagine Studio

A local, single-user "Grok Imagine"-style studio. Type a rough idea and an LLM expands it into a detailed prompt, **Moss Image** or **H3 Still** renders it, and **MiniMax-H3** turns any image (or just text) into a short video, with optional reference characters. Everything runs on your own GPU through [ComfyUI](https://github.com/comfyanonymous/ComfyUI) and [llama.cpp](https://github.com/ggml-org/llama.cpp).

![Gallery](docs/screenshots/gallery.jpg)

## Features

- **Rough prompt in, detailed prompt out.** A local LLM rewrites every image and video prompt using the system prompts in [`backend/llm_prompts`](backend/llm_prompts). Each image in a batch gets its own rewrite, so outcomes vary while staying predictable. Enhancement can be switched off, and "Variation" controls how far the rewrite may wander.
- **Images** with Moss Image (quality) or H3 Still (fast), with up to two independently prompted variants.
- **Videos** with MiniMax-H3: image-to-video (I2VA) or text-to-video (T2VA), up to 10 s. The first frame is wired in automatically, and the image-loading node is bypassed for text-only jobs.
- **Reference characters.** Select or type `@name` for up to eight characters from `backend/models/refmods` in one H3 image, edit, or video.
- **Edit mode.** Describe a change to an existing image ("make it snow instead of rain") with H3 Still and keep going from the result.
- **Live progress.** Jobs stream stage, progress and sampler previews over SSE; a header chip tracks the running job from any page.
- **Single FIFO queue.** One task runs at a time. ComfyUI's dynamic unloading swaps Moss, H3 and the LLM in and out of VRAM.
- **Post-processing.** RTX VSR upscale and RIFE frame interpolation on any video.
- **Remix.** Every asset stores its full recipe (prompt, enhanced prompt, seed, size, LoRAs, refmods). *Remix* re-enhances the original prompt for a new variation; *Exact remix* replays the same seed and enhanced prompt.
- **Tags, ratings, reel.** Auto-tagging from a growing vocabulary, 👍/👎 ratings, filters, stacked or flat gallery, bulk select and delete, and a full-screen swipeable reel. The reel shuffles matching videos without repeats until each has appeared, then starts another cycle.
- **Gallery thumbnails.** Small previews are generated on first view and cached in `backend/data/gallery_thumbnails`; originals and video posters remain unchanged.
- **Portable metadata.** Recipes are embedded in downloaded PNG and MP4 files, including [Civitai](https://civitai.com) resource hashes so uploads link the models automatically.
- **Responsive UI** that works down to phone widths.

## Screenshots

**Filter** by rating, type, character or tag from one popover.

![Filter](docs/screenshots/filter.jpg)

**Prompt bar options** for quality, upscale, FPS, seed, enhancement and variation.

![Options](docs/screenshots/options.jpg)

**Focus page.** Every image keeps a tree of its edits and videos. The side panel shows the prompt, the enhanced prompt, render details and actions. Use **Select** in the tree to delete several items at once; the confirmation shows the total including any image descendants.

![Focus](docs/screenshots/focus.jpg)

**Videos** play in place, next to the recipe that produced them.

![Video](docs/screenshots/video.jpg)

**Progress.** The queued job's stage and progress appear on the focus page and in the header while it renders.

![Progress](docs/screenshots/progress.jpg)

**Mobile.** The gallery and the reel adapt to small screens.

| Gallery | Reel |
| --- | --- |
| <img src="docs/screenshots/mobile-gallery.jpg" width="300" alt="Mobile gallery"> | <img src="docs/screenshots/mobile-reel.jpg" width="300" alt="Mobile reel"> |

## Architecture

```
┌──────────────┐  /api (REST + SSE)  ┌──────────────────┐  HTTP + WebSocket  ┌─────────┐
│ Vite + React │ ──────────────────▶ │ FastAPI backend  │ ─────────────────▶ │ ComfyUI │
│  :5173       │ ◀────────────────── │  :8000 (SQLite)  │                    │  :8188  │
└──────────────┘                     │                  │  OpenAI-style API  ├─────────┤
                                     │  FIFO worker     │ ─────────────────▶ │llama.cpp│
                                     └──────────────────┘                    │  :8080  │
                                                                             └─────────┘
```

- **Backend** ([`backend/app`](backend/app)): FastAPI + SQLite (aiosqlite). A single worker pulls jobs off a FIFO queue, asks the LLM to enhance the prompt ([`enhance.py`](backend/app/enhance.py)), fills in the ComfyUI workflow ([`workflows.py`](backend/app/workflows.py)), submits it, and relays progress and previews from ComfyUI's WebSocket to the browser ([`comfy.py`](backend/app/comfy.py), [`events.py`](backend/app/events.py)). Results land in `backend/data` as files plus rows in `imagine.db`.
- **ComfyUI** runs the workflows in [`backend/comfy_workflows`](backend/comfy_workflows) (API format for execution, UI format kept for editing). A small custom node in [`comfy_nodes/imagine_studio`](comfy_nodes/imagine_studio) evicts the text encoder between stages to save VRAM and adds the `beta57` scheduler.
- **llama.cpp** serves the prompt-enhancer model (default `gemma-4-31B-it-UD-IQ2_M`, 4096 context).
- **Frontend** ([`frontend/src`](frontend/src)): React 19, Vite, TypeScript, hash-based routes.

## Requirements

- Windows or Linux with an NVIDIA GPU: **24 GB VRAM and 32 GB system RAM minimum** (tested on Windows and Linux with 24 GB cards).
- Python 3.12+ with [uv](https://docs.astral.sh/uv/)
- Node.js 22.12+ (required by Vite 8). On Linux with [nvm](https://github.com/nvm-sh/nvm) installed, `setup-backends.sh` installs the version in [`.nvmrc`](.nvmrc) (26) when your Node is too old, and `start.sh` switches to it automatically.
- Git, and roughly 70 GB of disk for models

## Setup

```powershell
# Windows
scripts\setup-backends.ps1
```

```bash
# Linux
scripts/setup-backends.sh
```

The script is idempotent. It clones ComfyUI and the required custom nodes (including Fizgig H3 Still for single-frame H3 images), installs a prebuilt llama.cpp and creates the virtual environments. On Linux it also installs frontend dependencies without rewriting the lockfile. It does not download models; the app does that from its first-run **settings page**.

Setup copies the bundled demo gallery (an image, its edit, and a video) from `backend/demo_data` into `backend/data` only when the data directory is absent or completely empty. Any existing entry, including a hidden file, prevents the copy. If `IMAGINE_DATA_DIR` is set, setup uses that directory instead (relative paths are relative to `backend`). Stop the app before running setup. If copying fails, inspect the data directory for a partial copy before retrying.

Useful flags: `-Update` (pull latest), `-Verify` (check only), `-SkipComfy`, `-SkipLlama`, `-LlamaTag`, `-LlamaCuda`, `-TorchIndex`.

Then install the frontend and backend dependencies once:

```powershell
cd backend;  uv sync
cd ..\frontend; npm install
```

## Models

When any model listed in [`backend/models.json`](backend/models.json) is missing, the app opens the settings page (also at `#/settings`, or the ⚙ button in the header). Its **Model files** section downloads the files into `backend/models` with progress, resumes interrupted downloads and skips files you already have. Pick a content profile first:

- **sfw** (default): the stock Moss Image SFT model from Hugging Face.
- **nsfw**: Moody Moss Mix V6 and the unlocked H3 LoRAs (`M3_Unlocked`, `BoobSlider`). Moody Moss Mix and `M3_Unlocked` come from Civitai and need an API token. Paste it on the page (it is kept in memory only) or set `CIVITAI_TOKEN`, or download those files yourself into the listed `backend/models` folders.

The backend adapts to what is installed: it uses Moody Moss Mix when present (else the stock model) and leaves out the optional LoRAs whose files are missing. Both profiles include the [Mio and Runa RefMods and thumbnails](https://huggingface.co/tomedonaku29/Minimax-H3-RefMods-2929Dance). To add your own, put `<name>.safetensors` in `backend/models/refmods`; a matching `<name>.png` is optional and used only as an icon. Set `HF_TOKEN` for gated Hugging Face repos.

H3 uses each refmod's embedded hint as context when enhancing a character-image or video prompt and prepends it at render time, associating hints with `<Subject 1>`, `<Subject 2>`, and so on in selection order. To disable both, start the backend with `IMAGINE_H3_REFMOD_HINTS=false`. The saved prompt does not include the render-time hint, so an exact remix uses the current refmod hint if it has since changed.

Typed `@character` mentions stay in their original positions in the saved prompt; for generation, recognized mentions are converted to the corresponding `<Subject N>` labels.
Recognized mentions are highlighted in the prompt editor and focus-page prompt; hover to see the character's image when one is available.

The launcher starts ComfyUI with UTF-8 output so refmod descriptions can contain non-ASCII text. If you start ComfyUI yourself, use Python's `-X utf8` option. A selected refmod that fails to load causes the job to fail instead of silently rendering without it.

**Choosing models.** For text-to-image, use **Image model** to select MOSS Image (quality, default) or H3 Still (fast). Toggle characters in **Character** or type `@character` mentions; reference images use H3 Still automatically. Edits also use H3 Still, with the source as `<Picture 1>`. Each character has its own video strength (0–1) or image/edit **Copies** slider, injecting it up to four times for a tighter face at additional VRAM and time cost. Images and edits offer resolutions up to 8 MP; larger renders need more time and memory. Edits retain the source's aspect ratio; H3 Still works best at around 2.5–3 MP or higher. H3 Still needs [Fizgig H3 Still](https://github.com/shootthesound/ComfyUI-Fizgig-H3-Still) and the H3 VAEs; it unloads Moss and loads H3, like a video.

Under **Options → Advanced**, H3 images and videos offer a checkpoint (the default fused model with its LoRA stack, or MotionTie / SilkTie without LoRAs) and sampler (Euler / simple, or LCM / beta57). Your last picks are remembered, and a remix retains the original choices. Unavailable choices are greyed out with a reason. MotionTie and SilkTie are not downloaded automatically: put `motiontie_v2Sing_hybrid_turbo_int8_minmaxxed.safetensors` and `silktie_v2Sing_eros_8step_int8_minmaxxed.safetensors` in `backend/models/diffusion_models`. H3 uses `minimax_h3_video_vae_mt_fp16.safetensors` and `minimax_h3_audio_vae_mt_fp32.safetensors` from [lovartai/H3-VAE-MT](https://huggingface.co/lovartai/H3-VAE-MT), downloaded by the settings page. The `beta57` scheduler is provided by [`comfy_nodes`](comfy_nodes/imagine_studio).

MOSS Edit, CharRef and SnapRef are no longer used or downloaded; existing model files and supplied workflow exports are not deleted. Older images remain viewable and can be edited with H3 Still, but their removed MOSS edit/reference recipes cannot be remixed. Jobs queued with the previous request format fail instead of running with changed settings; submit them again.

## Run

```powershell
start.bat       # starts llama.cpp, ComfyUI, backend and frontend (Ctrl+C stops what it started)
stop.bat
restart.bat
```

On Linux use `./start.sh`. Services that already answer on their port are left alone. Open <http://localhost:5173>.

| Service | Port |
| --- | --- |
| llama.cpp | 8080 |
| ComfyUI | 8188 |
| Backend | 8000 |
| Frontend (dev) | 5173 |

[`scripts/start.ps1`](scripts/start.ps1) does the work and accepts `-Model <gguf>` to pick another LLM, `-ListenAll`, `-Daemon` to detach, and `-Stop`. Logs go to `engines/logs`. The Linux script takes `--model`, `--listen-all`, `--daemon` and `--stop`.

To reach the UI from another device (for example over Tailscale), start with `start.bat -ListenAll` or `./start.sh --listen-all`, or create an empty file named `.listen` in the repo root to make it the default (it is git-ignored), then open `http://<host>:5173`. Only the web UI binds to `0.0.0.0`; it proxies `/api` to the backend, and the backend, ComfyUI and llama.cpp stay on `127.0.0.1`. There is no authentication, so use this only on a network you trust.

## Configuration

The backend reads environment variables prefixed with `IMAGINE_` (see [`config.py`](backend/app/config.py)):

| Variable | Default | Purpose |
| --- | --- | --- |
| `IMAGINE_COMFY_URL` | `http://127.0.0.1:8188` | ComfyUI address |
| `IMAGINE_LLM_URL` | `http://127.0.0.1:8080` | llama.cpp address |
| `IMAGINE_DATA_DIR` | `backend/data` | Database and generated media |
| `IMAGINE_VIDEO_MAX_MEGAPIXELS` | `1.2` | Upper limit for video size |
| `IMAGINE_VIDEO_MAX_DURATION` | `20` | Upper limit for video length (s) |
| `IMAGINE_IMAGE_MODEL` | `moss` | Text-to-image default: `moss` or `h3still` |
| `IMAGINE_H3_MODEL` | `default` | H3 checkpoint for requests that do not choose one: `default`, `motiontie` or `silktie` |
| `IMAGINE_H3_SAMPLER` | `default` | H3 sampler/scheduler for requests that do not choose one: `default` (euler / simple) or `lcm_beta57` |
| `IMAGINE_LLM_TEMPERATURE` | `1.0` | Prompt-enhancer sampling temperature |
| `IMAGINE_AUTO_TAG` | `true` | Tag new assets from the existing vocabulary |
| `IMAGINE_INTERP_MODEL` | `rife_v4.26.safetensors` | Frame interpolation model |

## Customising

- **Prompt style.** Edit [`image-system.txt`](backend/llm_prompts/image-system.txt), [`h3-system.txt`](backend/llm_prompts/h3-system.txt) and [`tag-system.txt`](backend/llm_prompts/tag-system.txt). The IQ2 quant struggles with long contexts, so keep them compact.
- **Workflows.** Replace the JSON in `backend/comfy_workflows` with your own exports; the backend patches inputs by node ID (the constants at the top of [`workflows.py`](backend/app/workflows.py)), so update those if your node IDs differ.
- **Characters.** Drop a refmod and its icon into `backend/models/refmods`; it shows up in the `@` picker.

## API

Interactive docs are at <http://localhost:8000/docs>. The main routes:

| Route | Purpose |
| --- | --- |
| `POST /api/jobs` | Queue an image, video or edit job |
| `GET /api/jobs`, `GET /api/jobs/{id}` | List jobs / get status, stage and progress |
| `GET /api/jobs/{id}/events`, `GET /api/events` | SSE stream for one job / all jobs |
| `POST /api/jobs/{id}/cancel` | Cancel a job |
| `GET /api/setup`, `POST /api/setup/download`, `POST /api/setup/cancel` | Model install status, start (profile, optional Civitai token) and cancel |
| `GET /api/capabilities` | Limits, aspect ratios, refmods and selectable models and samplers (with availability). A job picks text-to-image in `image.model`; shared H3 settings use `h3.model`, `h3.sampler`, `h3.steps` and `h3.refmods` for images, edits and videos. Refmod entries contain `name`, `strength` and `copies`; image strength is fixed at 1. Old request fields are rejected. |
| `GET /api/gallery`, `GET /api/gallery/{root}` | Stacked gallery and a single asset tree |
| `GET /api/assets`, `GET /api/assets/{id}` | Asset metadata |
| `GET /api/assets/{id}/file`, `/thumbnail`, `/download` | Media; `download` embeds the recipe |
| `PUT /api/assets/{id}/rating`, `PUT /api/assets/{id}/tags` | Rate and tag |
| `POST /api/assets/{id}/remix` | Build a new job from an asset's recipe |
| `POST /api/assets/{id}/postprocess` | Upscale and/or interpolate a video |
| `GET /api/reel` / `POST /api/reel` | Randomised videos, filterable by rating, tag and character. POST accepts `exclude` IDs and an `avoid_first` ID for non-repeating playlist cycles. |

## Project layout

```
backend/
  app/              FastAPI app, queue worker, ComfyUI and LLM clients
  comfy_workflows/  Moss Image and H3 (+ refmod) workflows, plus supplied legacy exports
  llm_prompts/      System prompts for the enhancer and tagger
  models/           Model files (git-ignored; filled by setup script)
  tests/            pytest suite
  tools/            smoke.py (end-to-end check), demo.py (seed demo content)
comfy_nodes/        Custom ComfyUI nodes
frontend/src/
  pages/            Gallery, Focus, Reel
  components/       PromptBar, JobCard, FilterMenu, Tile, TagEditor, ...
  hooks/            useJobLive, useClickAway, useDismissed
  lib/              API client, presets, date helpers
scripts/            Setup and start scripts
docs/screenshots/   Images used in this README
```

## Development

```powershell
cd backend;  uv run pytest -q                      # offline tests
cd frontend; npx tsc -b; npx vite build            # typecheck and build
cd backend;  uv run python tools/smoke.py          # needs ComfyUI and llama.cpp running
cd backend;  uv run python tools/demo.py           # generates the demo gallery used for screenshots
```

`backend/data`, `backend/models` and `engines` are git-ignored.
If updating a checkout that previously tracked `backend/data`, back up that directory before pulling: Git may remove tracked files during the update. Restore the backup afterward to keep your gallery and jobs.

## License

The code in this repository is [MIT](LICENSE), except [comfy_nodes/imagine_studio](comfy_nodes/imagine_studio), a ComfyUI custom node that links against ComfyUI and is [GPL-3.0](comfy_nodes/imagine_studio/LICENSE). ComfyUI, llama.cpp and the models are separate projects that the setup scripts and the settings page download on demand. They are not included here and keep their own licenses, so check the terms of each model (for example the Civitai ones) before redistributing outputs.
