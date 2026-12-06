# Imagine Studio

A local, single-user image and video generation studio. Type a rough idea and an LLM expands it into a detailed prompt, **Moss Image** or **H3 Still** renders it, and **MiniMax-H3** turns any image (or just text) into a short video, with optional reference characters. Everything runs on your own GPU through [ComfyUI](https://github.com/comfyanonymous/ComfyUI) and [llama.cpp](https://github.com/ggml-org/llama.cpp).

![Gallery](docs/screenshots/gallery.jpg)

## Features

- **Rough prompt in, detailed prompt out.** A local LLM rewrites every image and video prompt using the system prompts in [`backend/llm_prompts`](backend/llm_prompts). Each image in a batch gets its own rewrite, so outcomes vary while staying predictable. Enhancement can be switched off, and "Variation" controls how far the rewrite may wander.
- **Images** with Moss Image (quality) or H3 Still (fast), with up to two independently prompted variants.
- **Videos** with MiniMax-H3: image-to-video (I2VA) or text-to-video (T2VA), up to 10 s. The first frame is wired in automatically, and the image-loading node is bypassed for text-only jobs.
- **Reference characters.** Select or type `@name` for up to eight characters from `models/refmods` in one H3 image, edit, or video.
- **Edit mode.** Describe a change to an existing image ("make it snow instead of rain") with H3 Still and keep going from the result.
- **Live progress.** Jobs stream stage, progress and sampler previews over SSE; a header chip tracks the running job from any page.
- **Single FIFO queue.** One task runs at a time. ComfyUI's dynamic unloading swaps Moss, H3 and the LLM in and out of VRAM.
- **Post-processing.** RTX VSR upscale and RIFE frame interpolation on any video.
- **Reuse recipes.** Every asset stores its full recipe (prompt, enhanced prompt, seed, size, LoRAs, refmods). *New variation* loads it with a new seed and, when enhancement is enabled, a fresh prompt; *Reuse prompt & seed* loads the saved enhanced prompt and seed. Both let you review settings before generating.
- **Tags, ratings, reel.** Auto-tagging from a growing vocabulary, like/dislike ratings, filters, stacked or flat gallery, bulk select and delete, and a full-screen swipeable reel. Bulk deletion asks for an additional confirmation when liked items, including derived items, would be deleted. The reel shuffles matching videos without repeats until each has appeared, then starts another cycle.
- **Gallery thumbnails.** Small previews are generated on first view and cached in `data/gallery_thumbnails`; originals and video posters remain unchanged.
- **Portable metadata.** Recipes are embedded in downloaded PNG and MP4 files, including [Civitai](https://civitai.com) resource hashes so uploads link the models automatically.
- **Responsive UI** that works down to phone widths. On narrow or short screens, use **Show generation panel** to reveal the prompt controls. On phones, tap a reel video to show or hide its controls and thumbnails.
- **Languages:** English, Spanish, French, Hindi, Indonesian, Japanese, Brazilian Portuguese, Russian, Simplified Chinese and Traditional Chinese (listed by locale code). Change the language in Settings; the choice is saved in this browser.

## Localization

The interface defaults to English. Prompts, tags and character names are left as entered; some model information and server errors are supplied by the backend and may still be in English.

To add a language, create a catalog in `frontend/src/i18n` using `en.ts` as the key reference and declare it with `satisfies Record<MessageKey, Message>`, as in the existing catalogs. Use a locale-code filename and export a matching identifier (replace hyphens with underscores). Register the locale, catalog and native-language label in `messages.ts`. Keep named placeholders such as `{name}` and `{count}` in every translation; write complete messages rather than assembling translated fragments. For count-dependent messages use an object with an `other` form and any needed CLDR categories (`zero`, `one`, `two`, `few`, `many`); selection uses `Intl.PluralRules`, except that an explicit `zero` form takes precedence for a count of zero. Numeric placeholders use `Intl.NumberFormat`. Review wording in context, then run `npm --prefix frontend run test:i18n` and `npm --prefix frontend run build` to check placeholders, catalogs and types.

## Screenshots

**Filter** by rating, type, character or tag from one popover. In the **Settings → Tags** tab, add vocabulary tags (even before assigning them), rename or merge them, or remove them from all assets. Renaming and deletion update asset metadata and require confirmation; they do not delete the assets. The vocabulary is also used for automatic tagging. Reference-model labels can be added again when generating new assets.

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

- **Backend** ([`backend/app`](backend/app)): FastAPI + SQLite (aiosqlite). A single worker pulls jobs off a FIFO queue, asks the LLM to enhance the prompt ([`enhance.py`](backend/app/enhance.py)), fills in the ComfyUI workflow ([`workflows.py`](backend/app/workflows.py)), submits it, and relays progress and previews from ComfyUI's WebSocket to the browser ([`comfy.py`](backend/app/comfy.py), [`events.py`](backend/app/events.py)). Results land in `data` as files plus rows in `imagine.db`.
- **ComfyUI** runs the workflows in [`backend/comfy_workflows`](backend/comfy_workflows) (API format for execution, UI format kept for editing). A small custom node in [`comfy_nodes/imagine_studio`](comfy_nodes/imagine_studio) evicts the text encoder between stages to save VRAM and adds the `beta57` scheduler.
- **llama.cpp** serves the prompt-enhancer model (default `gemma-4-31B-it-UD-IQ2_M`, 3072-token context, 2800-token output cap). Input, chat formatting and output share the context limit, so long inputs leave less room for output.
- **Frontend** ([`frontend/src`](frontend/src)): React 19, Vite, TypeScript, hash-based routes.

## Requirements

- Windows or Linux with an NVIDIA GPU: **24 GB VRAM and 32 GB system RAM minimum** (tested on Windows and Linux with 24 GB cards).
- Python 3.12+ with [uv](https://docs.astral.sh/uv/)
- Node.js 22.12+ for the Studio website (required by Vite 8; not needed on rendering-only computers). On Linux with [nvm](https://github.com/nvm-sh/nvm) installed, `setup-backends.sh` installs the version in [`.nvmrc`](.nvmrc) (26) when your Node is too old. The launcher can find that installation even when opened from the desktop.
- Git, and roughly 70 GB of disk for models

The automatic rendering setup supports NVIDIA/CUDA only. Both setup scripts check for a GPU and working driver with `nvidia-smi` before installing anything; they stop with guidance instead of downloading CUDA on an unsupported machine. A web-only computer does not need an NVIDIA GPU: use `scripts/setup-backends.sh --web-only` on Linux or `scripts\setup-backends.ps1 -WebOnly` on Windows, then configure the remote rendering URLs in Settings. CPU, AMD and Intel rendering installs are not configured automatically.

## Setup

```powershell
# Windows
scripts\setup-backends.ps1
```

```bash
# Linux
scripts/setup-backends.sh
```

The script is idempotent. The PowerShell and shell entry points share their setup logic in [`scripts/setup_backends.py`](scripts/setup_backends.py). It clones ComfyUI and the required custom nodes (including Fizgig H3 Still for single-frame H3 images), installs a prebuilt llama.cpp and creates the virtual environments. On Linux it also installs frontend dependencies without rewriting the lockfile. It does not download models; use the Model files settings page or the terminal-only command below.

Setup copies the bundled demo gallery (an image, its edit, and a video) from `backend/demo_data` into `data` only when the data directory is absent or completely empty. Any existing entry, including a hidden file, prevents the copy. If `IMAGINE_DATA_DIR` is set, setup uses that directory instead (relative paths are relative to `backend` for compatibility). Stop the app before running setup. If copying fails, inspect the data directory for a partial copy before retrying.

Useful flags: `-Update` (pull latest), `-Verify` (check only), `-SkipComfy`, `-SkipLlama`, `-LlamaTag`, `-LlamaCuda`, `-TorchIndex`.

For a Windows web-only machine, use `scripts\setup-backends.ps1 -WebOnly`. This installs API/frontend dependencies and the demo gallery, skips rendering services (including `-Verify`), and replaces the separate dependency-install commands below. Requires uv and a supported Node.js/npm installation.

Then install the frontend and backend dependencies once:

```powershell
cd backend;  uv sync
cd ..\frontend; npm install
```

## Models

When any model listed in [`backend/models.json`](backend/models.json) is missing, the app opens the settings page (also at `#/settings`, or the ⚙ button in the header). Its **Model files** section downloads the files into `models` with progress, resumes interrupted downloads and skips files you already have. Pick a content profile first:

- **sfw** (default): the stock Moss Image SFT model from Hugging Face.
- **nsfw**: Moody Moss Mix V6. It comes from Civitai and needs an API token. Paste it on the page (it is kept in memory only) or set `CIVITAI_TOKEN`, or download it yourself into the listed `models` folder.

On a rendering machine, download the selected profile without starting the frontend:

```powershell
scripts\download-models.bat nsfw
```

```bash
./scripts/download-models.sh nsfw
```

Omit `nsfw`/`sfw` to reuse the saved profile. Interrupted files resume on the next run. The command prompts for a Civitai token when needed, or uses `CIVITAI_TOKEN` from the environment.

The backend adapts to what is installed: it uses Moody Moss Mix when present (else the stock model). The NSFW profile also installs the PornMaster fast-motion LoRA, which exposes a per-video motion slider in advanced options. Both profiles include the [Mio and Runa RefMods and thumbnails](https://huggingface.co/tomedonaku29/Minimax-H3-RefMods-2929Dance). To add your own, put `<name>.safetensors` in `models/refmods`; a matching `<name>.png` is optional and used only as an icon. Set `HF_TOKEN` for gated Hugging Face repos.

H3 uses each refmod's embedded hint as context when enhancing a character-image or video prompt and prepends it at render time, associating hints with `<Subject 1>`, `<Subject 2>`, and so on in selection order. To disable both, start the backend with `IMAGINE_H3_REFMOD_HINTS=false`. The saved prompt does not include the render-time hint, so *Reuse prompt & seed* uses the current refmod hint if it has since changed.

Typed `@character` mentions stay in their original positions in the saved prompt; for generation, recognized mentions are converted to the corresponding `<Subject N>` labels.
Recognized mentions are highlighted in the prompt editor and focus-page prompt; hover to see the character's image when one is available.

The launcher starts ComfyUI with UTF-8 output so refmod descriptions can contain non-ASCII text. If you start ComfyUI yourself, use Python's `-X utf8` option. A selected refmod that fails to load causes the job to fail instead of silently rendering without it.

**Choosing models.** For text-to-image, use **Image model** to select MOSS Image (quality, default) or H3 Still (fast). Toggle characters in **Character** or type `@character` mentions; reference images use H3 Still automatically. Edits also use H3 Still, with the source as `<Picture 1>`. Each character has its own video strength (0–1) or image/edit **Copies** slider, injecting it up to four times for a tighter face at additional VRAM and time cost. Images and edits offer resolutions up to 8 MP; larger renders need more time and memory. Edits retain the source's aspect ratio; H3 Still works best at around 2.5–3 MP or higher. H3 Still needs [Fizgig H3 Still](https://github.com/shootthesound/ComfyUI-Fizgig-H3-Still) and the H3 VAEs; it unloads Moss and loads H3, like a video.

Both profiles use the MotionTie INT8 checkpoint for H3 images and videos. The settings page downloads it from [sandpies/cleantie-v2Sing-hybrid](https://huggingface.co/sandpies/cleantie-v2Sing-hybrid), the Sol video VAE from [Comfy-Org/MiniMax-H3](https://huggingface.co/Comfy-Org/MiniMax-H3), and the MT video/audio VAEs from [lovartai/H3-VAE-MT](https://huggingface.co/lovartai/H3-VAE-MT). Videos use Sol; H3 Still images and edits use the MT video VAE for compatibility with the Fizgig single-frame decoder. Both use the MT audio VAE for conditioning. Under **Options → Advanced**, select Euler / simple or LCM / beta57; the `beta57` scheduler is provided by [`comfy_nodes`](comfy_nodes/imagine_studio).

## Run

**Windows:** double-click `start.bat`. **Linux:** open `Imagine Studio.desktop` (your file manager may first ask you to allow launching/trust this file), or run `./start.sh`. Both open the same browser control panel. The panel uses Python's standard library: no Electron, extra GUI packages, Node.js or running Studio API are needed just to manage rendering services. On Windows the entry point uses the Python available through `uv`; on Linux the panel needs Python 3.10+.

The `start.bat` and `./start.sh` entry points check the components required by the selected or saved mode. If setup is incomplete, they ask before running the shared setup command. Stop, Restart and Cancel terminal actions skip this check so they can still be used on a partially installed checkout.

1. Choose **Everything**, **Rendering only**, or **Web only**.
2. Choose **This computer only** or **Other computers on my network**, separately for rendering services and the website. A specific IPv4 interface is also available.
3. Choose the prompt-enhancement GGUF model from `models`. **LLM GPU layers** controls model-weight VRAM (`0` uses CPU only, `999` uses all available layers); turn off **Keep LLM KV cache on GPU** to move the context cache into system RAM, then **Save settings**.
4. Click **Start selected group**. Service cards show Starting / Loading / Ready, with individual **Start**, **Stop**, **Restart** and **Logs** controls. **Open Studio** opens the website.

Settings are remembered on this computer in `engines/launcher/settings.json`. Saving does not interrupt services; cards say **Settings changed** until restarted. Service logs are in `engines/logs`; controller diagnostics are in `engines/launcher/controller.log`. Missing models/dependencies and occupied ports are reported in the panel, not silently skipped.

Closing the browser tab or the controller leaves services running. Open the launcher again to reconnect; only one controller runs per checkout, and process ownership survives a controller restart. To detach immediately, use `./start.sh --daemon` or `start.bat -Daemon`; output goes to `engines/launcher/daemon.log`. Without the flag, `start.sh` stays attached in the terminal. The launcher tracks process creation identities, not just PIDs or port numbers. It never stops a process it did not start. Stop/Restart wait for the Studio API's queued/running jobs, ComfyUI's queue and llama.cpp's active slots where applicable; **Cancel pending action** cancels the wait. If a running service cannot be queried, it is not assumed idle: the action waits and explains why. A partial failed/canceled action leaves services already started or stopped as they are.

Services can also be managed directly from a terminal, without opening a browser:

```powershell
# Windows
scripts\start.bat -Stop -Mode render
scripts\start.bat -Restart -Target comfy
```

```bash
# Linux
./start.sh --stop --mode render
./start.sh --restart --target comfy
```

`--start`, `--stop` and `--restart` perform the action and print progress. Use `--mode all|render|web` for a group or `--target llama|comfy|backend|frontend` for one service. Without either, the saved run mode is used. Stop/Restart wait for active and queued work; Ctrl+C cancels the pending action, or use `./start.sh --cancel` (`scripts\start.ps1 -Cancel` on Windows). Terminal actions work with or without an open control panel and report errors with a nonzero exit code. A scoped Stop does not change the saved run mode. Setup scripts install/update dependencies separately and are not run automatically by the launcher.

| Service | Port |
| --- | --- |
| llama.cpp | 8080 |
| ComfyUI | 8188 |
| Backend | 8000 |
| Frontend (dev) | 5173 |

The launcher is implemented in [`scripts/launcher.py`](scripts/launcher.py), with organized Windows and Linux commands in [`scripts/`](scripts). Only `start.bat` and `start.sh` remain at the repository root as launcher entry points. Optional flags can preselect settings: `start.bat -Mode render -RenderHost 0.0.0.0` or `./start.sh --mode render --render-host 0.0.0.0`; then use the panel's Start button. `--model` / `-Model` and `--listen-all` / `-ListenAll` are also supported. `python scripts/launcher.py --help` explains the command-line interface, and `--no-browser` prints panel URLs without opening a browser. Panel links contain an access token; share them only with trusted users who may manage services.

On Windows, `scripts\start.bat -RenderingOnly` preselects **Rendering only** and **Other computers on my network**. It also forwards options such as `-Model`. The ordinary launcher remembers your last settings.

### Separate rendering and web computers

On the rendering computer, install rendering dependencies, open the launcher, choose **Rendering only** and allow other computers to use rendering services. Save and start. The panel lists ComfyUI and llama.cpp URLs using this computer's LAN/VPN addresses; use the address on your trusted network.

On the web computer, run `scripts/setup-backends.sh --web-only` (Linux) or `scripts\setup-backends.ps1 -WebOnly` (Windows). Open the launcher, choose **Web only**, save and start. In Studio, open **Settings > Rendering servers** and enter full URLs such as `http://192.168.1.50:8188` and `http://192.168.1.50:8080`, using the rendering computer's actual IP, not `0.0.0.0`.

Web-only mode sets `IMAGINE_WEB_ONLY=true`: model downloads and their Settings panel are disabled, and missing model downloads do not trigger the setup redirect. Install models on the rendering computer. The web backend still checks local model filenames and reads RefMod metadata: provide a matching models folder (or shared mount via `IMAGINE_MODELS_DIR`). Output media transfers over ComfyUI's API. The web/API computer stores media, job history and metadata in `data` (override with `IMAGINE_DATA_DIR`); ComfyUI also retains its own output files.

Rendering URLs saved in Studio Settings apply without restarting the API, while generation/prompt preparation are idle. They persist in `data/render-servers.json` (under `IMAGINE_DATA_DIR` if overridden) and override `IMAGINE_COMFY_URL` / `IMAGINE_LLM_URL`. Remove that file while the API is stopped to return to environment defaults. These URLs select connection destinations; the launcher manages processes on the computer where it runs. To manage that computer remotely, open one of its control panel network links.

To browse Studio from another device, allow network access for the **Studio website**, save, restart the frontend and open `http://<web-computer-IP>:5173`. This is independent of rendering access. An existing `.listen` file supplies the initial website-access default only until launcher settings are saved.

The control panel follows the rendering interface in **Rendering only** mode, the website interface in **Web only** mode, and both in **Everything** mode. `0.0.0.0` allows all IPv4 interfaces; specific addresses expose only those interfaces. Saving updates panel access immediately, without restarting services. A separate local loopback link remains available so the launcher and terminal controls can reconnect. The panel lists token-bearing **Control panel links** using its dynamically assigned network port. Remote requests require that token and matching IP-based Host/Origin checks; use the provided IP links rather than custom hostnames.

The generation services and Studio website have no sign-in protection. The control panel requires its token but uses unencrypted HTTP. Use only a trusted LAN or encrypted VPN, restrict ports with your firewall, and never forward the panel or services directly to the internet.
Prompt copying also works over HTTP where the browser supports selection-based copying; if it is blocked, select and copy the prompt manually.

## Configuration

The backend reads environment variables prefixed with `IMAGINE_` (see [`config.py`](backend/app/config.py)):

| Variable | Default | Purpose |
| --- | --- | --- |
| `IMAGINE_COMFY_URL` | `http://127.0.0.1:8188` | ComfyUI address |
| `IMAGINE_LLM_URL` | `http://127.0.0.1:8080` | llama.cpp address |
| `IMAGINE_DATA_DIR` | `data` | Database and generated media |
| `IMAGINE_MODELS_DIR` | `models` | Model, LoRA and RefMod files |
| `IMAGINE_ENGINES_DIR` | `engines` | ComfyUI/llama.cpp engine installs |
| `IMAGINE_WORKFLOWS_DIR` | `backend/comfy_workflows` | ComfyUI workflow JSON files |
| `IMAGINE_MODELS_MANIFEST` | `backend/models.json` | Setup download manifest |
| `IMAGINE_VIDEO_MAX_MEGAPIXELS` | `1.2` | Upper limit for video size |
| `IMAGINE_VIDEO_MAX_DURATION` | `20` | Maximum shown by the video-length slider; longer values can be entered directly |
| `IMAGINE_IMAGE_MODEL` | `moss` | Text-to-image default: `moss` or `h3still` |
| `IMAGINE_H3_MODEL` | `motiontie` | H3 checkpoint |
| `IMAGINE_H3_SAMPLER` | `default` | H3 sampler/scheduler for requests that do not choose one: `default` (euler / simple) or `lcm_beta57` |
| `IMAGINE_LLM_TEMPERATURE` | `1.0` | Prompt-enhancer sampling temperature |
| `IMAGINE_AUTO_TAG` | `true` | Tag new assets from the existing vocabulary |
| `IMAGINE_INTERP_MODEL` | `rife_v4.26.safetensors` | Frame interpolation model |

## Customising

- **Prompt style.** Edit [`image-system.txt`](backend/llm_prompts/image-system.txt), [`h3-system.txt`](backend/llm_prompts/h3-system.txt) and [`tag-system.txt`](backend/llm_prompts/tag-system.txt). The IQ2 quant struggles with long contexts, so keep them compact.
- **Workflows.** Replace the JSON in `backend/comfy_workflows` with your own exports; the backend patches inputs by node ID (the constants at the top of [`workflows.py`](backend/app/workflows.py)), so update those if your node IDs differ.
- **Characters.** Drop a refmod and its icon into `models/refmods`; it shows up in the `@` picker.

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
| `GET /api/settings/servers`, `PUT /api/settings/servers` | Read or save `comfy_url` and `llm_url`. HTTP(S) URLs required; changes apply immediately and persist on the web backend. Returns 409 while generation or prompt preparation is active. |
| `GET /api/gallery`, `GET /api/gallery/{root}` | Stacked gallery and a single asset tree |
| `GET /api/assets`, `GET /api/assets/{id}` | Asset metadata |
| `GET /api/assets/{id}/file`, `/thumbnail`, `/download` | Media; `download` embeds the recipe |
| `PUT /api/assets/{id}/rating`, `PUT /api/assets/{id}/tags` | Rate and tag |
| `GET /api/tags`, `POST /api/tags` | List tag vocabulary and asset counts / add a tag |
| `POST /api/tags/rename`, `POST /api/tags/delete` | Rename or merge a tag / remove it from all assets |
| `POST /api/assets/delete` | Bulk delete. `dry_run: true` returns the count and `liked_ids` affected; a delete must send those IDs in `confirmed_liked_ids`, or it returns 409 without deleting anything. |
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
scripts/            Setup, shared Python launcher and its browser control panel
docs/screenshots/   Images used in this README
```

## Development

```powershell
cd backend;  uv run pytest -q                      # offline tests
cd frontend; npx tsc -b; npx vite build            # typecheck and build
cd backend;  uv run python tools/smoke.py          # needs ComfyUI and llama.cpp running
cd backend;  uv run python tools/demo.py           # generates the demo gallery used for screenshots
```

`data`, `models` and `engines` are git-ignored. Legacy `backend/data` and `backend/models` paths remain supported for existing installs.

## License

The code in this repository is [MIT](LICENSE), except [comfy_nodes/imagine_studio](comfy_nodes/imagine_studio), a ComfyUI custom node that links against ComfyUI and is [GPL-3.0](comfy_nodes/imagine_studio/LICENSE). ComfyUI, llama.cpp and the models are separate projects that the setup scripts and the settings page download on demand. They are not included here and keep their own licenses, so check the terms of each model (for example the Civitai ones) before redistributing outputs.

### Third-party software notices

The following projects are used by Imagine Studio or installed by its setup scripts. Copyright and attribution are shown as stated upstream where available; the links contain the full license terms and any additional notices.

| Software | Copyright / attribution | License |
|---|---|---|
| [ComfyUI](https://github.com/comfyanonymous/ComfyUI) | Comfy and contributors | [GPL-3.0](https://github.com/comfyanonymous/ComfyUI/blob/master/LICENSE) |
| [llama.cpp](https://github.com/ggml-org/llama.cpp) | Copyright (c) 2023-2026 The ggml authors | [MIT](https://github.com/ggml-org/llama.cpp/blob/b12359/LICENSE) |
| [ComfyUI-KJNodes](https://github.com/kijai/ComfyUI-KJNodes) | Kijai and contributors | [GPL-3.0](https://github.com/kijai/ComfyUI-KJNodes/blob/main/LICENSE) |
| [ComfyUI-MiniMaxH3Mod](https://github.com/Luisacaotica/ComfyUI-MiniMaxH3Mod) | Copyright (c) 2026 Luisa (luisacaotica) | [MIT](https://github.com/Luisacaotica/ComfyUI-MiniMaxH3Mod/blob/main/LICENSE) |
| [ComfyUI-H3RefModPicker](https://github.com/FranckyB/ComfyUI-H3RefModPicker) | Copyright (c) 2026 Luisa (luisacaotica), as stated in the upstream license | [MIT](https://github.com/FranckyB/ComfyUI-H3RefModPicker/blob/main/LICENSE) |
| [ComfyUI-PlagueKind-Nodes](https://github.com/PlagueKind/ComfyUI-PlagueKind-Nodes) | Copyright (c) 2026 PlagueKind | [MIT](https://github.com/PlagueKind/ComfyUI-PlagueKind-Nodes/blob/main/LICENSE) |
| [ComfyUI-Fizgig-H3-Still](https://github.com/shootthesound/ComfyUI-Fizgig-H3-Still) | Copyright (c) 2026 Peter Neill | [MIT](https://github.com/shootthesound/ComfyUI-Fizgig-H3-Still/blob/main/LICENSE) |
| [minimax-h3-hybrid-cond](https://github.com/kitsune123150/minimax-h3-hybrid-cond) | kitsune123150 and contributors | No license declared in the upstream repository; consult the author for usage and redistribution terms. |
| [PyTorch](https://github.com/pytorch/pytorch) | PyTorch and Caffe2 contributors; see upstream notice | [BSD-style license](https://github.com/pytorch/pytorch/blob/main/LICENSE) |
| [torchvision](https://github.com/pytorch/vision) | Copyright (c) Soumith Chintala 2016 | [BSD-3-Clause](https://github.com/pytorch/vision/blob/main/LICENSE) |
| [torchaudio](https://github.com/pytorch/audio) | Copyright (c) 2017 Facebook Inc. (Soumith Chintala) | [BSD-2-Clause](https://github.com/pytorch/audio/blob/main/LICENSE) |

#### Application libraries and tools

| Software | Copyright / attribution | License |
|---|---|---|
| [React and React DOM](https://github.com/facebook/react) | Copyright (c) Meta Platforms, Inc. and affiliates | [MIT](https://github.com/facebook/react/blob/main/LICENSE) |
| [Lucide](https://github.com/lucide-icons/lucide) | Copyright (c) Lucide Icons and Contributors; some icons are derived from Feather, copyright (c) 2013-present Cole Bemis | [ISC, with MIT for Feather-derived icons](https://github.com/lucide-icons/lucide/blob/main/LICENSE) |
| [Vite](https://github.com/vitejs/vite) | Copyright (c) 2019-present, VoidZero Inc. and Vite contributors | [MIT](https://github.com/vitejs/vite/blob/main/LICENSE) |
| [Vite React plugin](https://github.com/vitejs/vite-plugin-react) | Copyright (c) 2019-present, Yuxi (Evan) You and Vite contributors | [MIT](https://github.com/vitejs/vite-plugin-react/blob/main/packages/plugin-react/LICENSE) |
| [TypeScript](https://github.com/microsoft/TypeScript) | Microsoft and contributors | [Apache-2.0](https://github.com/microsoft/TypeScript/blob/main/LICENSE.txt) |
| [Oxlint](https://github.com/oxc-project/oxc) | Copyright (c) 2024-present VoidZero Inc. & Contributors; Copyright (c) 2023 Boshen | [MIT](https://github.com/oxc-project/oxc/blob/main/LICENSE) |
| [FastAPI](https://github.com/fastapi/fastapi) | Copyright (c) 2018 Sebastián Ramírez | [MIT](https://github.com/fastapi/fastapi/blob/master/LICENSE) |
| [aiosqlite](https://github.com/omnilib/aiosqlite) | Copyright (c) 2022 Amethyst Reese | [MIT](https://github.com/omnilib/aiosqlite/blob/main/LICENSE) |
| [PyAV](https://github.com/PyAV-Org/PyAV) | Copyright retained by original committers | [BSD-3-Clause](https://github.com/PyAV-Org/PyAV/blob/main/LICENSE.txt) |
| [HTTPX](https://github.com/encode/httpx) | Copyright (c) 2019 Encode OSS Ltd | [BSD-3-Clause](https://github.com/encode/httpx/blob/master/LICENSE.md) |
| [Pillow](https://github.com/python-pillow/Pillow) | Copyright (c) 1997-2011 Secret Labs AB; 1995-2011 Fredrik Lundh and contributors; 2010 Jeffrey 'Alex' Clark and contributors | [MIT-CMU](https://github.com/python-pillow/Pillow/blob/main/LICENSE) |
| [pydantic-settings](https://github.com/pydantic/pydantic-settings) | Copyright (c) 2022 Samuel Colvin and other contributors | [MIT](https://github.com/pydantic/pydantic-settings/blob/main/LICENSE) |
| [PyYAML](https://github.com/yaml/pyyaml) | Copyright (c) 2017-2021 Ingy döt Net; 2006-2016 Kirill Simonov | [MIT](https://github.com/yaml/pyyaml/blob/main/LICENSE) |
| [sse-starlette](https://github.com/sysid/sse-starlette) | Copyright (c) 2020 sysid | [BSD-3-Clause](https://github.com/sysid/sse-starlette/blob/main/LICENSE) |
| [Uvicorn](https://github.com/Kludex/uvicorn) | Copyright (c) 2017-present Encode OSS Ltd | [BSD-3-Clause](https://github.com/Kludex/uvicorn/blob/main/LICENSE.md) |
| [websockets](https://github.com/python-websockets/websockets) | Copyright (c) Aymeric Augustin and contributors | [BSD-3-Clause](https://github.com/python-websockets/websockets/blob/main/LICENSE) |
| [uv](https://github.com/astral-sh/uv) | Copyright (c) 2025 Astral Software Inc. | [MIT](https://github.com/astral-sh/uv/blob/main/LICENSE-MIT) or [Apache-2.0](https://github.com/astral-sh/uv/blob/main/LICENSE-APACHE) |

This is not an exhaustive list of transitive dependencies or model licenses. Check the installed packages, their bundled notices, and each model's own terms, including any [FFmpeg licensing](https://ffmpeg.org/legal.html) applicable to the PyAV build.
