# Vast.ai rendering host

[Create a Vast.ai account](https://cloud.vast.ai/?ref_id=899994), then rent from the [Imagine Studio Render (SSH) template](https://cloud.vast.ai/?ref_id=899994&creator_id=899994&name=Imagine%20Studio%20Render%20(SSH)). The link applies the template's disk, volume, download, DLP, and RAM filters, so those do not need to be set by hand.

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

1. Open the [Imagine Studio Render (SSH) template](https://cloud.vast.ai/?ref_id=899994&creator_id=899994&name=Imagine%20Studio%20Render%20(SSH)). It uses **SSH** launch mode and does **not** publish ports 8080 or 8188.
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

## Storage and cost

Keep models on a **70 GB local volume** mounted at `/workspace`. The template asks for **80 GB** of container disk. Engines live at `/opt/imagine-engines` on that disk. Generated media stays on the local web backend; ComfyUI output is downloaded over the API through the tunnel. The template also requires at least **1000 Mbps** download, a download price of at most **$14 per TB**, a DLP score of at least **150**, **24 GB** of GPU VRAM, and **60 GB** of CPU RAM. For longer and high-resolution videos, rent an RTX Pro 5000, RTX 5090, or RTX Pro 6000.

The first start downloads about **70 GB** of model files. The GPU is billed while that download runs, so pick an offer with a high **download** speed. On the offer card the down arrow (↓) is download and the up arrow (↑) is upload. This card is about 14 Gbps down, which finishes 70 GB much sooner than a link of a few hundred Mbps:

![Vast.ai offer card. Download speed is the down arrow, about 14196 Mbps, next to an upload speed of about 3958 Mbps.](screenshots/vast-download-speed.png)

Vast also bills internet only for bytes transferred, at the upload and download rates in the offer's **Price Breakdown**. That first download is the bandwidth setup cost. Rates differ by machine. In this breakdown the download rate is about $2.60 per TB and the upload rate is about $3.96 per TB:

![Vast.ai price breakdown. Internet is usage-based, about $3.96 per TB up and $2.60 per TB down. A 70 GB volume is about $0.024 per hour.](screenshots/vast-price-breakdown.png)

Stopping the instance stops the GPU charge. The **70 GB volume** in that breakdown keeps billing at about $0.024 per hour (about $0.56 per day, about $17 per month) for as long as the volume exists. Instance disk is billed while the instance exists, including while it is stopped. Delete the volume when you no longer need the weights.

## Environment

See [`configuration.md`](configuration.md) and [`deploy/vast/render.env.example`](../deploy/vast/render.env.example). Leave `IMAGINE_RENDER_TLS_*` unset — SSH provides transport security.
