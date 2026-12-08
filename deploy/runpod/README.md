# Runpod render host

[Create a Runpod account](https://runpod.io?ref=ufa2782o).

## Normal setup: Runpod HTTP Proxy

This is the recommended setup for most users. Leave `IMAGINE_RENDER_TLS_CERT` and `IMAGINE_RENDER_TLS_KEY` unset; Runpod provides external HTTPS and forwards it to the container.

1. Build and push the image.
2. Start a Runpod Pod with this image and keep the Runpod network/global volume mounted at `/workspace`.
3. Expose HTTP ports `8080` and `8188`.
4. Generate a 64-character token in **Studio Settings > Rendering servers**.
5. Set `IMAGINE_RENDER_TOKEN` to that exact token in Runpod.
6. The default profile is `nsfw`. Set `CIVITAI_TOKEN` in Runpod. Set `IMAGINE_MODEL_PROFILE=sfw` to use the stock profile instead. Set `HF_TOKEN` for gated Hugging Face repositories.
7. Use the Runpod HTTPS proxy URLs for both servers in Studio Settings, for example:
   - llama.cpp: `https://<pod-id>-8080.proxy.runpod.net`
   - ComfyUI: `https://<pod-id>-8188.proxy.runpod.net`

Published images are available from GHCR:

```text
ghcr.io/2929dance/imagine-studio-runpod:<tag>
```

Use `latest` for the newest published GitHub Release, a release version such as `1.2.3`, or a tag selected with **Actions > Publish Runpod render image > Run workflow**. Published packages are public or private according to the repository package visibility settings.

Create an `Imagine Studio A40` template from [`template.json`](template.json). Attach the network/global volume at `/workspace`. Model weights are stored at `/workspace/models`; engines and Python/CUDA packages stay at `/opt/imagine-engines` on the Pod container disk. See [Runpod A40 template](../../docs/runpod-template.md).

Runpod terminates HTTPS and sends plain HTTP inside the Pod. The container's reverse proxy then requires the bearer token. Do not expose raw ports publicly outside Runpod's proxy.

Build from the repository root:

```bash
docker build -f deploy/runpod/Dockerfile -t imagine-studio-render .
```

Run with a GPU and a persistent `/workspace` volume:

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

The container:

- persists models and setup state under `/workspace`;
- includes ComfyUI, custom-node source, and llama.cpp in a pruned image seed (no `.git` repositories);
- runs baked engine source at `/opt/imagine-engines` and installs Python/CUDA dependencies there once;
- copies the active profile's H3 and Moss checkpoints, encoders and VAEs from `/workspace/models` to ComfyUI's model directory on the 80 GB Pod disk at startup, avoiding repeated legacy-network-volume reads;
- starts ComfyUI and llama.cpp on loopback-only internal ports;
- exposes bearer-protected ComfyUI and llama.cpp proxies on 8188 and 8080;
- requires `IMAGINE_RENDER_TOKEN` to match Studio Settings;
- runs setup on first start and skips app/frontend dependencies;
- keeps the launcher supervisor in the foreground;
- exposes a Docker health check for both rendering services.

Generate a token in **Studio Settings > Rendering servers**, copy it into `IMAGINE_RENDER_TOKEN`, and configure the same token locally. ComfyUI and llama.cpp require `Authorization: Bearer <token>`.

Runpod's proxy may impose idle-timeout and request-size limits. For direct TCP exposure, this is an advanced non-default mode: set both `IMAGINE_RENDER_TLS_CERT` and `IMAGINE_RENDER_TLS_KEY`, and use `https://` URLs because direct TCP is not TLS-protected otherwise. Direct TCP avoids the HTTP proxy idle-timeout trade-off.
