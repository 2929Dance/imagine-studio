# Runpod render host (maintainer notes)

End-user setup (Hub template, proxy URLs, Studio settings, storage): [Runpod rendering host](../../docs/runpod.md).

Template fields and Hub notes: [Runpod template](../../docs/runpod-template.md).

## Image

Published images:

```text
ghcr.io/2929dance/imagine-studio-runpod:<tag>
```

Use `latest` for the newest published GitHub Release, a release version such as `1.2.3`, or a tag selected with **Actions → Publish Runpod render image → Run workflow**. The published image is public, so a registry login is not required. Vast.ai reuses this same image.

Build locally from the repository root:

```bash
docker build -f deploy/runpod/Dockerfile -t imagine-studio-render .
```

Local smoke run (GPU + persistent `/workspace`):

```bash
docker run --gpus all --network=host \
  -v imagine-models:/workspace \
  --env-file deploy/runpod/render.env.example \
  -e IMAGINE_LLAMA_GPU_LAYERS=999 \
  -e IMAGINE_LLM_KV_OFFLOAD=true \
  -e IMAGINE_LLM_CONTEXT_SIZE=3072 \
  -e IMAGINE_LLM_THREADS=8 \
  -e IMAGINE_LLM_BATCH_SIZE=2048 \
  -e IMAGINE_LLM_UBATCH_SIZE=512 \
  -e IMAGINE_RENDER_TOKEN="<generate-this-in-studio-settings>" \
  -e LLAMA_TAG=b12359 \
  -e LLAMA_CUDA=12.8 \
  imagine-studio-render
```

The image:

- persists models and setup state under `/workspace`;
- includes ComfyUI, custom-node source, and llama.cpp in a pruned seed (no `.git` repositories);
- runs baked engine source at `/opt/imagine-engines` and installs Python/CUDA dependencies there once;
- copies the active profile's checkpoints from `/workspace/models` to ComfyUI's model directory on the container disk at startup;
- starts ComfyUI and llama.cpp on loopback-only internal ports;
- exposes bearer-protected proxies on 8188 and 8080;
- keeps the launcher supervisor in the foreground;
- exposes a Docker health check for both rendering services.

## Create the template

Use [`template.json`](template.json) as the checklist. Hub template: [Imagine Studio](https://console.runpod.io/hub/template/gixgley2qd?ref=ufa2782o).

| Setting | Value |
| --- | --- |
| Image | `ghcr.io/2929dance/imagine-studio-runpod:latest` |
| CUDA | **13.2** |
| Disk | **80 GB** container disk |
| Volume | **70 GB** network volume at `/workspace` |
| Ports | HTTP **8080** and **8188** (Runpod proxy) |
| GPU | RTX Pro 5000, RTX 5090, or RTX Pro 6000 (min **24 GB** VRAM) |
| Env | See [`render.env.example`](render.env.example) |

### Secrets

Template secret refs (fill in Runpod Secrets; do not embed real tokens in a public template):

- `IMAGINE_RENDER_TOKEN` — required (generate in Studio Settings)
- `CIVITAI_TOKEN` — required when `IMAGINE_MODEL_PROFILE=nsfw` (template default). Set the profile to `sfw` to skip it.
- `HF_TOKEN` — optional, for gated Hugging Face downloads
- `IMAGINE_RENDER_TLS_CERT` / `IMAGINE_RENDER_TLS_KEY` — only for direct TCP; leave unset for the HTTP proxy path

Create download keys with [Installation and setup](../../docs/setup.md#download-tokens).

## Verify

With the Pod proxy URLs (or a local tunnel to the container):

```bash
curl -sS -H "Authorization: Bearer $IMAGINE_RENDER_TOKEN" https://<pod-id>-8080.proxy.runpod.net/health
curl -sS -H "Authorization: Bearer $IMAGINE_RENDER_TOKEN" https://<pod-id>-8188.proxy.runpod.net/system_stats
```

Both should return JSON.

## Publish checklist

1. Confirm `deploy/runpod/entrypoint.py` and `nginx.conf` are present after `docker build -f deploy/runpod/Dockerfile`.
2. Publish with **Actions → Publish Runpod render image**, or by publishing a GitHub Release (same workflow tags `latest` for stable releases). See [development](../../docs/development.md).
3. On a short-lived Pod from the Hub template: 80 GB disk, 70 GB volume at `/workspace`, ports 8080/8188, secrets set, leave TLS vars unset.
4. Check both proxy endpoints with the curls above.
5. In Studio, set the proxy URLs and the same render token, save, and run one short generation.
6. Stop or destroy the test Pod when finished.

## See also

- [Runpod rendering host](../../docs/runpod.md)
- [Vast.ai render host](../vast/README.md)
