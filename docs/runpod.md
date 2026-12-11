# Runpod rendering host

[Create a Runpod account](https://runpod.io?ref=ufa2782o).

The recommended layout is:

```text
Local computer
  frontend + FastAPI + SQLite + data/media

Runpod GPU pod
  80 GB container disk
    ComfyUI + llama.cpp at /opt/imagine-engines
  70 GB network volume at /workspace
    downloaded model weights
```

Use an RTX Pro 5000, RTX 5090, or RTX Pro 6000. Those cards are the ones that handle longer and high-resolution videos. Deploy the [Imagine Studio template](https://console.runpod.io/hub/template/gixgley2qd?ref=ufa2782o).

The web/backend computer stays local and owns the gallery. The GPU pod is disposable after the queue drains. The network volume keeps the downloaded weights.

## Network (HTTP Proxy)

This is the recommended path. Leave `IMAGINE_RENDER_TLS_CERT` and `IMAGINE_RENDER_TLS_KEY` unset; Runpod provides external HTTPS and forwards it to the container.

1. Deploy the [Imagine Studio template](https://console.runpod.io/hub/template/gixgley2qd?ref=ufa2782o), or create a Pod from [`template.json`](https://github.com/2929Dance/imagine-studio/blob/main/deploy/runpod/template.json).
2. Use an RTX Pro 5000, RTX 5090, or RTX Pro 6000 with an **80 GB** container disk and a **70 GB** network volume mounted at `/workspace`.
3. Expose HTTP ports `8080`, `8188`, and `8190`. Port 8190 is Render info. Studio derives its URL from the ComfyUI host; you do not paste it into Settings.
4. Generate a token in **Studio Settings → Rendering servers**, then set `IMAGINE_RENDER_TOKEN` to that exact value in Runpod.
5. The default profile is `nsfw`. Set `CIVITAI_TOKEN` in Runpod. Set `IMAGINE_MODEL_PROFILE=sfw` to use the stock profile instead. Set `HF_TOKEN` for gated Hugging Face repositories. See [Installation and setup](setup.md#download-tokens).
6. In Studio Settings, use the Runpod HTTPS proxy URLs, for example:
   - llama.cpp: `https://<pod-id>-8080.proxy.runpod.net`
   - ComfyUI: `https://<pod-id>-8188.proxy.runpod.net`
   - Render info: `https://<pod-id>-8190.proxy.runpod.net` (Studio calls this itself)

Runpod terminates HTTPS and sends plain HTTP inside the Pod. The container's reverse proxy then requires `Authorization: Bearer <token>`. Do not expose raw ports publicly outside Runpod's proxy. Proxy requests have Runpod's idle-timeout and body-size limits.

For direct TCP exposure (advanced, non-default): mount a persistent `/workspace` volume, expose ports `8080`, `8188`, and `8190`, set both `IMAGINE_RENDER_TLS_CERT` and `IMAGINE_RENDER_TLS_KEY`, and use `https://` URLs locally. Direct TCP avoids the HTTP proxy idle-timeout trade-off.

## Storage

Use an **80 GB** container disk and a **70 GB** network volume mounted at `/workspace`.

The network volume holds the downloaded weights:

```text
/workspace/models/
```

The container disk holds the engines and a local copy of the checkpoints ComfyUI reads. On startup the container copies those files from `/workspace/models` to `/opt/imagine-engines/ComfyUI/models`, so later reads stay on the Pod disk. Generated media stays on the local web backend; ComfyUI output is downloaded over the API.

## Environment

See [`configuration.md`](configuration.md) and [`deploy/runpod/render.env.example`](https://github.com/2929Dance/imagine-studio/blob/main/deploy/runpod/render.env.example).

Published image: `ghcr.io/2929dance/imagine-studio-runpod:latest`. Template notes: [`runpod-template.md`](runpod-template.md). Maintainer checklist: [`deploy/runpod/README.md`](https://github.com/2929Dance/imagine-studio/blob/main/deploy/runpod/README.md).
