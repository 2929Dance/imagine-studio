# Vast.ai rendering host

Rent from the [Imagine Studio Render (SSH) template](https://cloud.vast.ai/?ref_id=899994&creator_id=899994&name=Imagine%20Studio%20Render%20(SSH)). The link applies the template's disk, volume, download, DLP, and RAM filters, so those do not need to be set by hand.

The recommended layout is:

```text
Local computer
  frontend + FastAPI + SQLite + data/media

Vast.ai GPU instance
  ComfyUI + llama.cpp + disk storage for model weights
```

The web/backend computer stays local and owns the gallery. The GPU instance is disposable after the queue drains.

Vast does not offer a Runpod-style HTTPS proxy. Use **SSH local port forwarding** so Studio only talks to `127.0.0.1` while SSH encrypts the path to the instance. Do not open public HTTP ports for ComfyUI or llama.cpp.

## One-time: SSH key on Vast

1. Generate a key if you do not already have one:

    ```bash
    ssh-keygen -t ed25519
    ```

2. Copy the public key (`id_ed25519.pub`) into **Vast Console → Account → SSH Keys**.

3. New instances created after that can use the key. Existing instances need the key added on the instance SSH dialog.

See [Vast SSH docs](https://docs.vast.ai/guides/instances/connect/ssh).

## Network (SSH tunnel)

1. Open the [Imagine Studio Render (SSH) template](https://cloud.vast.ai/?ref_id=899994&creator_id=899994&name=Imagine%20Studio%20Render%20(SSH)). It uses **SSH** launch mode and does **not** publish ports 8080 or 8188.

2. Click **Edit** on the Imagine Studio Render (SSH) template, then fill the token fields. Vast rejects an empty value. Generate `IMAGINE_RENDER_TOKEN` in Studio Settings. `CIVITAI_TOKEN` is a Civitai Read Only key, and `HF_TOKEN` is a Hugging Face Read token. See [Installation and setup](setup.md#civitai).

    ![Vast template header for Imagine Studio Render (SSH). The pencil button is Edit.](screenshots/vast-template-edit.png)

    ![Vast environment variables. IMAGINE_RENDER_TOKEN, CIVITAI_TOKEN, and HF_TOKEN are empty and each shows Value cannot be empty.](screenshots/vast-token-settings.png)

3. Start the instance and wait for setup. Prefer a **direct SSH** offer when available.

4. In Studio **Settings → Rendering servers**, choose **Vast.ai**. That fills `http://127.0.0.1:8080` and `http://127.0.0.1:8188`.

5. Build the tunnel command there. Paste the Vast SSH line, such as `ssh -p 55555 root@ssh0.vast.ai`, into **Vast SSH host**. Studio splits that into the host and port. You can also type the host and port from the instance connection dialog. **Copy** the command and leave it running in a terminal while you render. Use the same bearer token as `IMAGINE_RENDER_TOKEN`.

    ![Studio Settings. Vast SSH host and port produce the tunnel command ssh -p 55555 root@ssh0.vast.ai with local forwards for ports 8080 and 8188.](screenshots/vast-ssh-tunnel.png)

You can also open the tunnel by hand. In the Vast instance UI, open the **SSH** / Terminal Connections dialog and copy the host and port, then on your computer:

```bash
ssh -p <SSH_PORT> root@<HOST> \
  -L 8080:127.0.0.1:8080 \
  -L 8188:127.0.0.1:8188 \
  -N
```

Leave that window open while you use Studio. `-N` means “tunnel only, no remote shell”.

If local 8080 or 8188 is already in use, pick other local ports:

```bash
ssh -p <SSH_PORT> root@<HOST> \
  -L 18080:127.0.0.1:8080 \
  -L 18188:127.0.0.1:8188 \
  -N
```

Then use `http://127.0.0.1:18080` and `http://127.0.0.1:18188` in Studio.

Optional keep-alive:

```bash
ssh -p <SSH_PORT> root@<HOST> \
  -L 8080:127.0.0.1:8080 \
  -L 8188:127.0.0.1:8188 \
  -N -o ServerAliveInterval=30 -o ServerAliveCountMax=3 -o ExitOnForwardFailure=yes
```

Template notes: [`vast-template.md`](vast-template.md). Maintainer checklist: [`deploy/vast/README.md`](https://github.com/2929Dance/imagine-studio/blob/main/deploy/vast/README.md).

## Storage and cost

Keep models on a **70 GB local volume** mounted at `/workspace`. The template asks for **80 GB** of container disk. Engines live at `/opt/imagine-engines` on that disk. Generated media stays on the local web backend; ComfyUI output is downloaded over the API through the tunnel. The template also requires at least **1000 Mbps** download, a download price of at most **$14 per TB**, a DLP score of at least **150**, **24 GB** of GPU VRAM, and **60 GB** of CPU RAM. For longer and high-resolution videos, rent an RTX Pro 5000, RTX 5090, or RTX Pro 6000.

> [!NOTE]
> The first start downloads about **70 GB** of model files. The GPU is billed while that download runs, and Vast bills the transfer at the offer's per-TB internet rate. That fee is the bandwidth setup cost. A 70 GB volume keeps billing after the GPU is stopped.

Pick an offer with a high **download** speed. On the offer card the down arrow (↓) is download and the up arrow (↑) is upload. This card is about 14 Gbps down, which finishes 70 GB much sooner than a link of a few hundred Mbps:

![Vast.ai offer card. Download speed is the down arrow, about 14196 Mbps, next to an upload speed of about 3958 Mbps.](screenshots/vast-download-speed.png)

Vast bills internet only for bytes transferred, at the upload and download rates in the offer's **Price Breakdown**. Rates differ by machine. In this breakdown the download rate is about $2.60 per TB and the upload rate is about $3.96 per TB:

![Vast.ai price breakdown. Internet is usage-based, about $3.96 per TB up and $2.60 per TB down. A 70 GB volume is about $0.024 per hour.](screenshots/vast-price-breakdown.png)

Stopping the instance stops the GPU charge. The **70 GB volume** in that breakdown keeps billing at about $0.024 per hour (about $0.56 per day, about $17 per month) for as long as the volume exists. Instance disk is billed while the instance exists, including while it is stopped. Delete the volume when you no longer need the weights.

## Environment

See [`configuration.md`](configuration.md) and [`deploy/vast/render.env.example`](https://github.com/2929Dance/imagine-studio/blob/main/deploy/vast/render.env.example). Leave `IMAGINE_RENDER_TLS_*` unset — SSH provides transport security.
