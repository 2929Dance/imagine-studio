# Vast.ai render host (maintainer notes)

End-user setup (SSH key, tunnel, Studio settings, cost): [Vast.ai rendering host](../../docs/vast.md).

Template fields and Hub notes: [Vast.ai SSH template](../../docs/vast-template.md).

## Image

Reuse the published render image (same as Runpod):

```text
ghcr.io/2929dance/imagine-studio-runpod:latest
```

Build locally from the repository root if needed:

```bash
docker build -f deploy/runpod/Dockerfile -t imagine-studio-render .
```

Vast SSH launch mode skips the Docker `ENTRYPOINT`, so [`onstart.sh`](onstart.sh) starts the stack (models under `/workspace/models`, engines under `/opt/imagine-engines`, nginx on 8080/8188 with the bearer token).

## Create the template

Use [`template.json`](template.json) as the checklist:

| Setting | Value |
| --- | --- |
| Image | `ghcr.io/2929dance/imagine-studio-runpod:latest` |
| Launch mode | **Interactive shell server, SSH** |
| Direct SSH | On (prefer machines with open ports) |
| Disk | **80 GB** container disk |
| Volume | **70 GB** local volume mounted at `/workspace` |
| Download | At least **1000 Mbps** (the ↓ figure on the offer card), and at most **$14/TB** |
| DLP | At least **150** |
| GPU | At least **24 GB** VRAM. RTX Pro 5000, RTX 5090, or RTX Pro 6000 for longer and high-resolution videos |
| CPU RAM | At least **60 GB** |
| Ports | **None** for 8080/8188 — leave app ports closed |
| On-start | [`onstart.sh`](onstart.sh) |
| Env | See [`render.env.example`](render.env.example) |

### Secrets

The template exposes these variables empty. Fill them on the instance before renting. Do not save real tokens into a public template.

- `IMAGINE_RENDER_TOKEN` — required (generate in Studio Settings)
- `CIVITAI_TOKEN` — required when `IMAGINE_MODEL_PROFILE=nsfw` (template default). Set the profile to `sfw` to skip it.
- `HF_TOKEN` — optional, for gated Hugging Face downloads

Create download keys with [Installation and setup](../../docs/setup.md#download-tokens).

### CLI

```bash
vastai create template \
  --name "Imagine Studio Render (SSH)" \
  --image "ghcr.io/2929dance/imagine-studio-runpod" \
  --image_tag "latest" \
  --env "-e IMAGINE_ENGINES_DIR=/opt/imagine-engines -e IMAGINE_MODELS_DIR=/workspace/models -e IMAGINE_DATA_DIR=/workspace/data -e IMAGINE_MODEL_PROFILE=nsfw -e IMAGINE_AUTODOWNLOAD_MODELS=true -e IMAGINE_H3_EVICT_TEXT_ENCODER=true -e IMAGINE_LLAMA_GPU_LAYERS=999 -e IMAGINE_LLM_KV_OFFLOAD=true -e IMAGINE_LLM_CONTEXT_SIZE=3072 -e IMAGINE_LLM_THREADS=8 -e IMAGINE_LLM_BATCH_SIZE=2048 -e IMAGINE_LLM_UBATCH_SIZE=512 -e LLAMA_TAG=b12359 -e LLAMA_CUDA=12.8 -e TORCH_INDEX=cu130 -e IMAGINE_RENDER_TOKEN= -e CIVITAI_TOKEN= -e HF_TOKEN=" \
  --onstart-cmd 'bash /app/deploy/vast/onstart.sh' \
  --disk_space 80 \
  --ssh --direct \
  --search_params "gpu_ram>=24 cpu_ram>=60 num_gpus=1 inet_down>=1000 inet_down_cost<=0.013671875 dlperf>=150 direct_port_count>=1 disk_space>=80" \
  --desc "Imagine Studio render host; access via SSH tunnel only"
```

`gpu_ram` and `cpu_ram` in that query are gigabytes; the CLI stores megabytes. `inet_down_cost` is dollars per GB, so `0.013671875` is $14 per TB. `dlperf` is the DLP score.

## Verify

With the tunnel running:

```bash
curl -sS -H "Authorization: Bearer $IMAGINE_RENDER_TOKEN" http://127.0.0.1:8080/health
curl -sS -H "Authorization: Bearer $IMAGINE_RENDER_TOKEN" http://127.0.0.1:8188/system_stats
```

Both should return JSON.

## Publish checklist

1. Confirm `deploy/vast/onstart.sh` is executable in git and present under `/app/deploy/vast/` after `docker build -f deploy/runpod/Dockerfile`.
2. Confirm the image `ENTRYPOINT` is still `python /entrypoint.py`. SSH launch mode will not call it; On-start must.
3. Publish with **Actions → Publish Runpod render image**, or by publishing a GitHub Release (same workflow tags `latest` for stable releases). See [development](../../docs/development.md).
4. On a short-lived Vast instance: SSH launch mode, no public 8080/8188, `IMAGINE_RENDER_TOKEN` set, On-start runs `onstart.sh`.
5. From your computer, open the SSH tunnel and check both endpoints with the curls above.
6. In Studio, choose **Settings → Rendering servers → Vast.ai**, confirm the local URLs, save, and run one short generation.
7. Stop or destroy the test instance when finished.

## See also

- [Vast SSH / port forwarding](https://docs.vast.ai/guides/instances/connect/ssh)
- [Runpod render host](../../docs/runpod.md)
