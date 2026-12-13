# Configuration

Environment variables are the recommended deployment interface for containers and headless hosts. The backend uses Pydantic `IMAGINE_*` settings; the launcher uses its own network/runtime variables.

## Storage and paths

| Variable | Default | Description |
| --- | --- | --- |
| `IMAGINE_DATA_DIR` | `data` | Database, generated media, thumbnails and gallery state. Relative paths are resolved from the repository root. |
| `IMAGINE_MODELS_DIR` | `models` | Local model, LoRA and RefMod directory. |
| `IMAGINE_ENGINES_DIR` | `engines` | ComfyUI and llama.cpp install directory. |
| `IMAGINE_WORKFLOWS_DIR` | `backend/comfy_workflows` | ComfyUI workflow JSON directory. |
| `IMAGINE_MODELS_MANIFEST` | `backend/models.json` | Model setup manifest. |
| `IMAGINE_RENDER_TOKEN` | unset | Bearer token protecting Runpod llama.cpp and ComfyUI proxy ports. Required on the Runpod render container; use at least 32 characters. |
| `IMAGINE_RENDER_TLS_CERT` | unset | Optional PEM certificate file for HTTPS when exposing Runpod ports directly over TCP. Do not set it when using Runpod's TLS-terminating HTTP Proxy. |
| `IMAGINE_RENDER_TLS_KEY` | unset | Optional PEM private-key file for direct TCP TLS; set together with `IMAGINE_RENDER_TLS_CERT`. |
| `IMAGINE_COMFY_LOCAL_MODELS` | H3 + Moss profile assets | Runpod-only: comma-separated relative paths under `IMAGINE_MODELS_DIR` to copy into ComfyUI's Pod-disk model directory at startup. The default is the profile's H3 and Moss checkpoints, encoders and VAEs; set it to an empty value to disable. |

For Runpod, use volume-backed absolute paths:

```text
IMAGINE_ENGINES_DIR=/opt/imagine-engines
IMAGINE_MODELS_DIR=/workspace/models
IMAGINE_DATA_DIR=/workspace/data
IMAGINE_WORKFLOWS_DIR=/app/backend/comfy_workflows
```

## Rendering connections

| Variable | Default | Description |
| --- | --- | --- |
| `IMAGINE_COMFY_URL` | `http://127.0.0.1:8188` | ComfyUI HTTP/WebSocket base URL. Studio Settings persists an override. |
| `IMAGINE_LLM_URL` | `http://127.0.0.1:8080` | llama.cpp OpenAI-compatible HTTP base URL. |

These values accept full HTTP(S) URLs only. Do not use listen addresses such as `0.0.0.0`, credentials, query strings or fragments. Environment values are overridden by `data/render-servers.json` after Studio Settings saves.

## Backend generation behavior

| Variable | Default | Description |
| --- | --- | --- |
| `IMAGINE_WEB_ONLY` | `false` | `true` disables model downloads and tells the backend there is no local rendering engine. |
| `IMAGINE_VIDEO_MAX_MEGAPIXELS` | `1.2` | Default server-side video resolution ceiling; a job still cannot exceed this limit. |
| `IMAGINE_VIDEO_MAX_DURATION` | `20` | UI slider maximum. Direct API duration input is not capped. |
| `IMAGINE_IMAGE_MODEL` | `moss` | Default image model: `moss` or `h3still`. |
| `IMAGINE_H3_MODEL` | `motiontie` | Default H3 model key (`motiontie` or `handtie`). |
| `IMAGINE_H3_SAMPLER` | `default` | `default` uses Euler/simple; `lcm_beta57` uses LCM/beta57. |
| `IMAGINE_H3_REFMOD_HINTS` | `true` | Read RefMod embedded hints and add them to enhancement context. |
| `IMAGINE_H3_EVICT_TEXT_ENCODER` | `true` | Force-unload the H3 text encoder after conditioning is built. Set `false` on GPUs with enough VRAM to avoid needless reloads. |
| `IMAGINE_LLM_TEMPERATURE` | `1.0` | Prompt-enhancer sampling temperature. |
| `IMAGINE_AUTO_TAG` | `true` | Auto-tag finished assets from the existing local vocabulary. |
| `IMAGINE_INTERP_MODEL` | `rife_v4.26.safetensors` | RIFE frame-interpolation model file. |

## llama.cpp runtime

These are launcher/environment settings; the web backend does not launch llama.cpp itself.

| Variable | Default | Description |
| --- | --- | --- |
| `IMAGINE_LLAMA_PORT` | `8080` | llama.cpp listen/API port. |
| `IMAGINE_LLM_GPU_LAYERS` | `999` | Model layers offloaded to GPU. `0` CPU-only, `999` full. |
| `IMAGINE_LLM_KV_OFFLOAD` | `true` | Keep KV cache on GPU. Set `false`/`0`/`no` to use `--no-kv-offload` and save VRAM. |
| `IMAGINE_LOW_VRAM` | `false` | Launch option on the rendering computer (launcher Low VRAM / `--low-vram`): start llama.cpp with `--sleep-idle-seconds` and report `low_vram` from Render info. The Studio API follows that report: skip enhance∥render overlap, wait for LLM unload before ComfyUI, and free ComfyUI models after each job (POST `/free`, wait until VRAM rises or settles). The same variable on the website computer is only the fallback when Render info cannot be reached. Auto-tag runs after enhance, before ComfyUI — never after render. |
| `IMAGINE_LLM_CONTEXT_SIZE` | `3072` | llama.cpp context size (`-c`). |
| `IMAGINE_LLM_THREADS` | `8` | llama.cpp generation and batch CPU threads (`-t`/`-tb`). |
| `IMAGINE_LLM_BATCH_SIZE` | `2048` | Logical prompt batch size (`-b`). |
| `IMAGINE_LLM_UBATCH_SIZE` | `512` | Physical prompt batch size (`-ub`). |
| `IMAGINE_LLM_SLEEP_IDLE_SECONDS` | `1` when Low VRAM is on | Passed to llama.cpp `--sleep-idle-seconds` by the launcher in Low VRAM mode so the GGUF unloads after enhance. |

Example Runpod/Vulkan settings:

```text
IMAGINE_LLM_GPU_LAYERS=999
IMAGINE_LLM_KV_OFFLOAD=true
IMAGINE_LLM_CONTEXT_SIZE=3072
IMAGINE_LLM_THREADS=8
IMAGINE_LLM_BATCH_SIZE=2048
IMAGINE_LLM_UBATCH_SIZE=1024
IMAGINE_LOW_VRAM=true
```

The model itself is selected from `models/*.gguf` in the launcher, or with `--model`.

## ComfyUI runtime

| Variable | Default | Description |
| --- | --- | --- |
| `IMAGINE_COMFY_PORT` | `8188` | ComfyUI listen/API port. |
| `IMAGINE_RENDER_INFO_PORT` | `8190` | Render info listen port on the rendering computer. The Studio API always calls public port 8190 on the ComfyUI host (Runpod: the `-8190` proxy host). The cloud image binds 18190 behind nginx and publishes 8190. |
| `IMAGINE_RENDER_HOST` | `127.0.0.1` | Launcher listen address for llama.cpp, ComfyUI and Render info. Use `0.0.0.0` for trusted-LAN access. |

## Website/runtime

| Variable | Default | Description |
| --- | --- | --- |
| `IMAGINE_BACKEND_PORT` | `8000` | FastAPI launcher/process port. |
| `IMAGINE_FRONTEND_PORT` | `5173` | Vite/dev frontend port. |
| `IMAGINE_LISTEN_ALL` | unset | Set `1` to let Vite accept network hosts. |
| `IMAGINE_CORS_ORIGINS` | localhost/127.0.0.1 | JSON/Pydantic list of allowed origins for FastAPI. |

## Setup/download

| Variable | Default | Description |
| --- | --- | --- |
| `LLAMA_TAG` | `b12359` | llama.cpp release/tag to install. `latest` is accepted by setup scripts. |
| `LLAMA_CUDA` | `13.5` locally, `12.8` in Runpod | Prebuilt CUDA package flavor. Runpod uses 12.8 for compatibility with current CUDA 13.2 hosts. |
| `TORCH_INDEX` | `cu130` | PyTorch wheel index suffix. |
| `CIVITAI_TOKEN` | unset | Civitai API token for gated NSFW downloads. Kept in memory by the installer. Create a Read Only key; see [Installation and setup](setup.md#civitai). |
| `HF_TOKEN` | unset | Hugging Face token for gated repositories. Create a Read token; see [Installation and setup](setup.md#hugging-face). |
| `IMAGINE_MODEL_PROFILE` | `nsfw` on Runpod and Vast.ai | Model profile downloaded automatically: `nsfw` or `sfw`. The `nsfw` profile requires `CIVITAI_TOKEN`. |
| `IMAGINE_AUTODOWNLOAD_MODELS` | `true` | Runpod downloads the selected model profile before starting rendering services. Set `false` to skip. |

## Runpod

See [Runpod rendering host](runpod.md). Render-container variables include:

- `IMAGINE_RENDER_HOST`
- `IMAGINE_LLAMA_PORT`
- `IMAGINE_COMFY_PORT`
- `IMAGINE_RENDER_INFO_PORT`
- `IMAGINE_RENDER_TOKEN`
- `IMAGINE_RENDER_TLS_CERT`
- `IMAGINE_RENDER_TLS_KEY`
- `IMAGINE_LLM_GPU_LAYERS`
- `IMAGINE_LLM_KV_OFFLOAD`
- `IMAGINE_LOW_VRAM`
- `IMAGINE_LLM_SLEEP_IDLE_SECONDS`
- `IMAGINE_LLM_CONTEXT_SIZE`
- `IMAGINE_LLM_THREADS`
- `IMAGINE_LLM_BATCH_SIZE`
- `IMAGINE_LLM_UBATCH_SIZE`
- `LLAMA_TAG`
- `LLAMA_CUDA`
- `TORCH_INDEX`

## Vast.ai

See [Vast.ai rendering host](vast.md). Uses the same render image and most of the same variables. Prefer SSH tunneling and leave `IMAGINE_RENDER_TLS_*` unset. Put `IMAGINE_RENDER_TOKEN` (and download tokens) in Vast account environment variables rather than a public template.
