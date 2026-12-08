# Vast.ai rendering host

[Create a Vast.ai account](https://cloud.vast.ai/?ref_id=899994).

The recommended layout is:

```text
Local computer
  frontend + FastAPI + SQLite + data/media

Vast.ai GPU instance
  ComfyUI + llama.cpp + disk storage for model weights
```

The web/backend computer stays local and owns the gallery. The GPU instance is disposable after the queue drains.

Vast does not offer a Runpod-style HTTPS proxy. Use **SSH local port forwarding** so Studio only talks to `127.0.0.1` while SSH encrypts the path to the instance. Do not open public HTTP ports for ComfyUI or llama.cpp.

## Recommended image

Use the same published GHCR image as Runpod:

```text
ghcr.io/2929dance/imagine-studio-runpod:latest
```

## Network (SSH tunnel)

1. Create a Vast template from [`deploy/vast/template.json`](../deploy/vast/template.json) with **SSH** launch mode and **no** public 8080/8188 mappings.
2. Set `IMAGINE_RENDER_TOKEN` (generate it in Studio Settings) as a Vast account or instance environment variable.
3. Start the instance and wait for setup.
4. Keep this tunnel open while rendering:

```bash
ssh -p <SSH_PORT> root@<HOST> \
  -L 8080:127.0.0.1:8080 \
  -L 8188:127.0.0.1:8188 \
  -N
```

5. In Studio **Settings → Rendering servers**, choose **Vast.ai**. That fills:

```text
http://127.0.0.1:8080
http://127.0.0.1:8188
```

Paste the Vast SSH line into the host field to build the tunnel command, then keep that command running. Use the same bearer token as `IMAGINE_RENDER_TOKEN`.

Full walkthrough: [`deploy/vast/README.md`](../deploy/vast/README.md). Template notes: [`vast-template.md`](vast-template.md).

## Storage

Keep models under `/workspace/models` on the instance disk (template recommends ≥ 120 GB). Engines live at `/opt/imagine-engines`. Generated media stays on the local web backend; ComfyUI output is downloaded over the API through the tunnel.

## Environment

See [`configuration.md`](configuration.md) and [`deploy/vast/render.env.example`](../deploy/vast/render.env.example). Leave `IMAGINE_RENDER_TLS_*` unset — SSH provides transport security.
