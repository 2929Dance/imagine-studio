# Imagine Studio

A local, single-user "Grok Imagine"-style studio. Type a rough idea and an LLM expands it into a detailed prompt, **Moss Image** renders it, and **MiniMax-H3** turns any image (or just text) into a short video, with optional reference characters. Everything runs on your own GPU through [ComfyUI](https://github.com/comfyanonymous/ComfyUI) and [llama.cpp](https://github.com/ggml-org/llama.cpp).

![Gallery](docs/screenshots/gallery.jpg)

## Features

- **Rough prompt in, detailed prompt out.** A local LLM rewrites every image and video prompt using the system prompts in [`backend/llm_prompts`](backend/llm_prompts). Each image in a batch gets its own rewrite, so outcomes vary while staying predictable. Enhancement can be switched off, and "Variation" controls how far the rewrite may wander.
- **Images** with Moss Image, two at a time (batch of 2 costs almost nothing extra on one GPU).
- **Videos** with MiniMax-H3: image-to-video (I2VA) or text-to-video (T2VA), up to 10 s. The first frame is wired in automatically, and the image-loading node is bypassed for text-only jobs.
- **Reference characters.** Type `@name` to use a character from `backend/models/refmods` as the reference for H3. The backend keeps the refmod list extensible (one per video for now).
- **Edit mode.** Describe a change to an existing image ("make it snow instead of rain") with the edit LoRA and keep going from the result.
- **Live progress.** Jobs stream stage, progress and sampler previews over SSE; a header chip tracks the running job from any page.
- **Single FIFO queue.** One task runs at a time. ComfyUI's dynamic unloading swaps Moss, H3 and the LLM in and out of VRAM.
- **Post-processing.** RTX VSR upscale and RIFE frame interpolation on any video.
- **Remix.** Every asset stores its full recipe (prompt, enhanced prompt, seed, size, LoRAs, refmods). *Remix* re-enhances the original prompt for a new variation; *Exact remix* replays the same seed and enhanced prompt.
- **Tags, ratings, reel.** Auto-tagging from a growing vocabulary, 👍/👎 ratings, filters, stacked or flat gallery, bulk select and delete, and a full-screen swipeable reel.
- **Portable metadata.** Recipes are embedded in downloaded PNG and MP4 files, including [Civitai](https://civitai.com) resource hashes so uploads link the models automatically.
- **Responsive UI** that works down to phone widths.

## Screenshots

**Filter** by rating, type, character or tag from one popover.

![Filter](docs/screenshots/filter.jpg)

**Prompt bar options** for quality, upscale, FPS, seed, enhancement and variation.

![Options](docs/screenshots/options.jpg)

**Focus page.** Every image keeps a tree of its edits and videos. The side panel shows the prompt, the enhanced prompt, render details and actions.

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

The script is idempotent. It clones ComfyUI and the required custom nodes (including Fizgig H3 Still for single-frame H3 images; the SnapRef Moss node is fetched from its Hugging Face repo at a pinned commit, and `onnxruntime` is added for its background removal), installs a prebuilt llama.cpp and creates the virtual environments. It does not download models; the app does that from its first-run **settings page**.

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

The backend adapts to what is installed: it uses Moody Moss Mix when present (else the stock model) and leaves out the optional LoRAs whose files are missing. Refmods are your own files and are not downloaded: put `<name>.safetensors` and `<name>.png` in `backend/models/refmods`. Set `HF_TOKEN` for gated Hugging Face repos.

**Choosing models.** Each generation can use a different model: open the prompt bar's **Options** and look under **Advanced**. For a video you pick the checkpoint (the default fused H3 model with its LoRA stack, or MotionTie / SilkTie, which run without LoRAs) and the sampler (Euler / simple, or LCM / beta57 as MotionTie recommends); for an edit you pick the edit LoRA (Edit HQ or CharRef) or **H3 Still** (an experiment: MiniMax H3 edits the image as a single frame, with the source as `<Picture 1>`; type an `@character` to apply a refmod as well (the **Copies** slider injects it up to 4 times for a tighter face, since the refmod's own strength tops out at 1); the output keeps the source's aspect ratio at the chosen size, ideally about 2.5 MP, and H3's Model and Sampler menus appear). For a new image with an `@character` the Advanced row offers **Character**: CharRef (an edit LoRA that redraws the icon in a new scene) or [SnapRef](https://huggingface.co/0ppxnhximxr/SnapRef-Moss-PRE1) (a reference adapter, a preview release, that reads the character from the icon and runs on the plain Moss workflow) or **H3 Still** (MiniMax H3 itself renders the image as a single frame, with the character's refmod instead of the icon; it also shows H3's Model and Sampler menus, uses the video Steps default of 8, and works best at 3 MP and up, so raise the image size). H3 Still needs the [Fizgig H3 Still](https://github.com/shootthesound/ComfyUI-Fizgig-H3-Still) node pack (installed by the setup script, then restart ComfyUI) and the H3 VAEs below; it unloads Moss and loads H3, like a video does. SnapRef needs its ComfyUI node (installed by the setup script, then restart ComfyUI) and its adapter file (downloaded by the settings page); it removes the icon's background with `onnxruntime`, fetching a small segmentation model on first use. With SnapRef two more sliders appear: **Strength** (0–2, 1 = as trained) and **Fidelity** (0–1, 1 = keep every detail of the icon; lower it, for example to 0.5–0.75, when you want the prompt to change the outfit). Your last pick is remembered in the browser, a remix keeps the models its source was made with, and a choice that cannot be used right now (a missing file, or ComfyUI not offering the scheduler) is greyed out with the reason as a tooltip. MotionTie and SilkTie checkpoints are not downloaded for you: put `motiontie_v2Sing_hybrid_turbo_int8_minmaxxed.safetensors` and `silktie_v2Sing_eros_8step_int8_minmaxxed.safetensors` in `backend/models/diffusion_models`. All videos, whichever checkpoint, use the `minimax_h3_video_vae_mt_fp16.safetensors` and `minimax_h3_audio_vae_mt_fp32.safetensors` VAEs (from [lovartai/H3-VAE-MT](https://huggingface.co/lovartai/H3-VAE-MT)); the settings page downloads them with the other model files, and video generation is refused until they are present. The `beta57` scheduler is added to ComfyUI by the Imagine Studio node in [`comfy_nodes`](comfy_nodes/imagine_studio), so restart ComfyUI once after updating (no extra node pack needed).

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
| `IMAGINE_EDIT_MODEL` | `hq` | Edit model for requests that do not choose one: `hq`, `charref` or `h3still` (edits that use a reference character always use `charref`) |
| `IMAGINE_H3_MODEL` | `default` | Video checkpoint for requests that do not choose one: `default`, `motiontie` or `silktie` |
| `IMAGINE_H3_SAMPLER` | `default` | Video sampler/scheduler for requests that do not choose one: `default` (euler / simple) or `lcm_beta57` |
| `IMAGINE_REF_MODEL` | `charref` | How a new image with an `@character` reads the icon, for requests that do not choose: `charref`, `snapref` or `h3still` |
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
| `GET /api/capabilities` | Limits, aspect ratios, refmods and the selectable models, samplers and edit models (with whether each can be used now). A job picks them in `video.model`, `video.sampler` and `image.edit_model` |
| `GET /api/gallery`, `GET /api/gallery/{root}` | Stacked gallery and a single asset tree |
| `GET /api/assets`, `GET /api/assets/{id}` | Asset metadata |
| `GET /api/assets/{id}/file`, `/thumbnail`, `/download` | Media; `download` embeds the recipe |
| `PUT /api/assets/{id}/rating`, `PUT /api/assets/{id}/tags` | Rate and tag |
| `POST /api/assets/{id}/remix` | Build a new job from an asset's recipe |
| `POST /api/assets/{id}/postprocess` | Upscale and/or interpolate a video |
| `GET /api/reel` | Randomised videos, filterable by rating, tag and character |

## Project layout

```
backend/
  app/              FastAPI app, queue worker, ComfyUI and LLM clients
  comfy_workflows/  Moss Image, Moss Edit and H3 (+ refmod) workflows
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

## License

The code in this repository is [MIT](LICENSE), except [comfy_nodes/imagine_studio](comfy_nodes/imagine_studio), a ComfyUI custom node that links against ComfyUI and is [GPL-3.0](comfy_nodes/imagine_studio/LICENSE). ComfyUI, llama.cpp and the models are separate projects that the setup scripts and the settings page download on demand. They are not included here and keep their own licenses, so check the terms of each model (for example the Civitai ones) before redistributing outputs.
