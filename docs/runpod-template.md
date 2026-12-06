# Runpod A40 template

Create the Pod template from [`deploy/runpod/template.json`](../deploy/runpod/template.json), then create or attach a 100 GB high-performance network volume named `imagine-studio-models` in `CA-MTL-1`.

## Pod settings

- GPU: `NVIDIA A40`
- GPU recommendation: A40 (48 GB, recommended for this workload; live catalog quote: $0.59/hour)
- Data center: `CA-MTL-1`
- Container disk: 50 GB
- Network volume mount: `/workspace`
- Image: `ghcr.io/2929dance/imagine-studio-runpod:latest`
- Expose HTTP ports `8080` and `8188` when creating the Pod

Set `IMAGINE_RENDER_TOKEN` to the same bearer token configured in Studio. Set `CIVITAI_TOKEN` for NSFW model downloads.

## Environment variables

Template defaults:

| Variable | Default |
| --- | --- |
| `IMAGINE_MODEL_PROFILE` | `sfw` |
| `IMAGINE_AUTODOWNLOAD_MODELS` | `true` |
| `IMAGINE_LLAMA_GPU_LAYERS` | `999` |
| `IMAGINE_LLM_KV_OFFLOAD` | `true` |
| `IMAGINE_LLM_CONTEXT_SIZE` | `3072` |
| `IMAGINE_LLM_THREADS` | `8` |
| `IMAGINE_LLM_BATCH_SIZE` | `2048` |
| `IMAGINE_LLM_UBATCH_SIZE` | `512` |
| `LLAMA_TAG` | `b12359` |
| `LLAMA_CUDA` | `13.5` |
| `TORCH_INDEX` | `cu130` |

Set per-Pod or Runpod Secret:

| Variable | Use |
| --- | --- |
| `IMAGINE_RENDER_TOKEN` | Required; bearer token shared with Studio |
| `CIVITAI_TOKEN` | Required for `IMAGINE_MODEL_PROFILE=nsfw` |
| `HF_TOKEN` | Optional for gated Hugging Face repositories |
| `IMAGINE_RENDER_TLS_CERT` | Optional PEM certificate path for direct-TCP TLS only |
| `IMAGINE_RENDER_TLS_KEY` | Optional PEM private-key path for direct-TCP TLS only |

Secret values are not stored in the template. Set them per Pod or configure Runpod Secrets and reference them from Pod environment variables.

The template exposes these defaults:

- `IMAGINE_RENDER_TOKEN={{ RUNPOD_SECRET_IMAGINE_RENDER_TOKEN }}`
- `CIVITAI_TOKEN={{ RUNPOD_SECRET_CIVITAI_TOKEN }}`
- `HF_TOKEN={{ RUNPOD_SECRET_HF_TOKEN }}`

Create the corresponding Runpod secrets before starting a Pod. The account currently has none. The render token is required for startup; Civitai and Hugging Face tokens are required only for their respective gated downloads. Because the template references all three secret names, create them before deployment and use empty values for optional tokens when your selected profile does not need them.
