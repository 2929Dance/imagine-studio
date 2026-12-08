# Vast.ai render host (SSH tunnel)

Open the [Imagine Studio Render (SSH) template](https://cloud.vast.ai/?ref_id=899994&creator_id=899994&name=Imagine%20Studio%20Render%20(SSH)). That search already includes the template filters.

Vast.ai does not provide a Runpod-style HTTPS proxy. The recommended secure setup is:

1. Run the render container with **SSH launch mode**.
2. Keep ComfyUI / llama.cpp **off the public internet** (do not open ports 8080 or 8188).
3. From your computer, open an **SSH tunnel** so those ports appear on `127.0.0.1`.
4. Point local Imagine Studio at `http://127.0.0.1:8080` and `http://127.0.0.1:8188` with the shared bearer token.

```text
Local computer                         Vast.ai GPU instance
  Studio web + FastAPI  --SSH tunnel-->  nginx :8080 / :8188  -->  engines on loopback
  (http://127.0.0.1:…)                   (not publicly mapped)
```

This encrypts traffic with SSH. You do not need Cloudflare, TLS certificates, or public HTTP ports.

## Cost

> [!NOTE]
> The first start downloads about **70 GB** of model files. The GPU is billed during that download, and Vast bills the transfer at the offer's per-TB internet rate. That fee is the bandwidth setup cost. A 70 GB volume keeps billing after the GPU is stopped.

Prefer an offer with a high download speed. On the offer card the down arrow (↓) is download and the up arrow (↑) is upload. About 14 Gbps down, as on this card, is much faster for the first 70 GB than a few hundred Mbps:

![Vast.ai offer card. Download speed is the down arrow, about 14196 Mbps, next to an upload speed of about 3958 Mbps.](../../docs/screenshots/vast-download-speed.png)

Vast charges internet by the terabyte, using the upload and download rates in the offer's Price Breakdown. Rates differ by machine.

![Vast.ai price breakdown. Internet is usage-based, about $3.96 per TB up and $2.60 per TB down. A 70 GB volume is about $0.024 per hour.](../../docs/screenshots/vast-price-breakdown.png)

Stopping the instance stops the GPU charge. The **70 GB volume** in that breakdown keeps billing at about $0.024 per hour (about $0.56 per day, about $17 per month) until you delete it. Instance disk is also billed while the instance exists, including while it is stopped.

## Image

Reuse the published render image (same as Runpod):

```text
ghcr.io/2929dance/imagine-studio-runpod:latest
```

That image includes OpenSSH. Vast's `/.launch` starts `/usr/sbin/sshd` and also calls the `ssh` client. A build from before that package was added fails with `sshd: No such file or directory`. Republish the image before renting again.

Build locally from the repository root if needed:

```bash
docker build -f deploy/runpod/Dockerfile -t imagine-studio-render .
```

## One-time: SSH key on Vast

1. Generate a key if you do not already have one:

```powershell
ssh-keygen -t ed25519
```

2. Copy the public key (`id_ed25519.pub`) into **Vast Console → Account → SSH Keys**.
3. New instances created after that can use the key. Existing instances need the key added on the instance SSH dialog.

See [Vast SSH docs](https://docs.vast.ai/guides/instances/connect/ssh).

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
| On-start | Prefer [`onstart.sh`](onstart.sh); template includes a fallback that works on older images |
| Env | See [`render.env.example`](render.env.example) |

### Secrets (important)

The template exposes these variables empty. Fill them on the instance before renting. Vast rejects an empty value, as in the screenshot below. Do not save real tokens into a public template.

![Vast environment variables. IMAGINE_RENDER_TOKEN, CIVITAI_TOKEN, and HF_TOKEN are empty and each shows Value cannot be empty.](../../docs/screenshots/vast-token-settings.png)

- `IMAGINE_RENDER_TOKEN` — required (generate in Studio Settings)
- `CIVITAI_TOKEN` — required. The template defaults to `IMAGINE_MODEL_PROFILE=nsfw`. Set the profile to `sfw` to skip it.
- `HF_TOKEN` — optional, for gated Hugging Face downloads

Create both keys with [Installation and setup](../../docs/setup.md#civitai). Civitai uses a **Read Only** API key. Hugging Face uses a **Read** access token.

### CLI

```bash
vastai create template \
  --name "Imagine Studio Render (SSH)" \
  --image "ghcr.io/2929dance/imagine-studio-runpod" \
  --image_tag "latest" \
  --env "-e IMAGINE_ENGINES_DIR=/opt/imagine-engines -e IMAGINE_MODELS_DIR=/workspace/models -e IMAGINE_DATA_DIR=/workspace/data -e IMAGINE_MODEL_PROFILE=nsfw -e IMAGINE_AUTODOWNLOAD_MODELS=true -e IMAGINE_H3_EVICT_TEXT_ENCODER=true -e IMAGINE_LLAMA_GPU_LAYERS=999 -e IMAGINE_LLM_KV_OFFLOAD=true -e IMAGINE_LLM_CONTEXT_SIZE=3072 -e IMAGINE_LLM_THREADS=8 -e IMAGINE_LLM_BATCH_SIZE=2048 -e IMAGINE_LLM_UBATCH_SIZE=512 -e LLAMA_TAG=b12359 -e LLAMA_CUDA=12.8 -e TORCH_INDEX=cu130 -e IMAGINE_RENDER_TOKEN= -e CIVITAI_TOKEN= -e HF_TOKEN=" \
  --onstart-cmd 'if [ -f /app/deploy/vast/onstart.sh ]; then bash /app/deploy/vast/onstart.sh; else env | grep -E "^(IMAGINE_|CIVITAI_|HF_|LLAMA_|TORCH_)" >> /etc/environment || true; touch "$HOME/.no_auto_tmux" || true; exec python /entrypoint.py; fi' \
  --disk_space 80 \
  --ssh --direct \
  --search_params "gpu_ram>=24 cpu_ram>=60 num_gpus=1 inet_down>=1000 inet_down_cost<=0.013671875 dlperf>=150 direct_port_count>=1 disk_space>=80" \
  --desc "Imagine Studio render host; access via SSH tunnel only"
```

`gpu_ram` and `cpu_ram` in that query are gigabytes; the CLI stores megabytes. `inet_down_cost` is dollars per GB, so `0.013671875` is $14 per TB. `dlperf` is the DLP score.

Then set `IMAGINE_RENDER_TOKEN` (and optional download tokens) as account or instance environment variables before renting.

### Older images without `deploy/vast/onstart.sh`

If On-start fails with “No such file”, paste this instead:

```bash
env | grep -E '^(IMAGINE_|CIVITAI_|HF_|LLAMA_|TORCH_)' >> /etc/environment || true
touch "$HOME/.no_auto_tmux" || true
exec python /entrypoint.py
```

## Rent an instance

1. Open the [Imagine Studio Render (SSH) template](https://cloud.vast.ai/?ref_id=899994&creator_id=899994&name=Imagine%20Studio%20Render%20(SSH)) and pick an offer. The link already filters disk, volume, download speed, download price, DLP, and RAM. An RTX Pro 5000, RTX 5090, or RTX Pro 6000 is the match for longer and high-resolution videos.
2. Prefer **direct SSH** offers when available (faster than proxy SSH).
3. Confirm **no** public mappings for 8080/8188.
4. Confirm `IMAGINE_RENDER_TOKEN` is set.
5. Start the instance and wait for first-boot setup (engines / model download can take a long time).

## Open the SSH tunnel (every session)

In the Vast instance UI, open the **SSH** / Terminal Connections dialog and copy the host, user, and port. Then on your computer:

### Windows (PowerShell) / macOS / Linux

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

### Optional: keep the tunnel alive

```bash
ssh -p <SSH_PORT> root@<HOST> \
  -L 8080:127.0.0.1:8080 \
  -L 8188:127.0.0.1:8188 \
  -N -o ServerAliveInterval=30 -o ServerAliveCountMax=3 -o ExitOnForwardFailure=yes
```

## Configure Imagine Studio

1. Generate a token in **Settings → Rendering servers** (or reuse the one already set as `IMAGINE_RENDER_TOKEN`).
2. Choose **Local / custom URL**.
3. Set:

| Field | Value |
| --- | --- |
| llama.cpp URL | `http://127.0.0.1:8080` |
| ComfyUI URL | `http://127.0.0.1:8188` |
| Render token | same as `IMAGINE_RENDER_TOKEN` |

4. Save when no generation is running.

Studio talks to localhost; SSH carries the traffic to the GPU instance. The container still checks `Authorization: Bearer <token>`.

## Verify

With the tunnel running:

```bash
curl -sS -H "Authorization: Bearer $IMAGINE_RENDER_TOKEN" http://127.0.0.1:8080/health
curl -sS -H "Authorization: Bearer $IMAGINE_RENDER_TOKEN" http://127.0.0.1:8188/system_stats
```

Both should return JSON. Without the tunnel, or without the token, they should fail.

## What the container does

Same behavior as the Runpod image:

- models under `/workspace/models`
- engines under `/opt/imagine-engines`
- ComfyUI and llama.cpp bound to loopback only
- nginx on 8080 / 8188 requiring the bearer token

Vast SSH mode skips the Docker `ENTRYPOINT`, so [`onstart.sh`](onstart.sh) starts that stack.

## Troubleshooting

| Symptom | What to check |
| --- | --- |
| `Permission denied (publickey)` | Account SSH key; instance-specific key for older instances |
| Tunnel connects but Studio fails | Tunnel still running; URLs are `http://127.0.0.1:…`; token matches |
| On-start / services never come up | Instance logs; `IMAGINE_RENDER_TOKEN` set (≥ 32 chars, no spaces); use fallback On-start if the image predates `deploy/vast/` |
| NSFW download errors | `CIVITAI_TOKEN` set |
| Slow transfers | Prefer **direct** SSH offers over proxy SSH |
| Local port already allocated | Use alternate `-L` local ports and matching Studio URLs |

## Do not do this (default path)

- Do not map `-p 8080:8080` / `-p 8188:8188` for normal use.
- Do not rely on Cloudflare tunnels or self-signed HTTPS for this template.
- Do not put `IMAGINE_RENDER_TOKEN` into a public Vast template.

## Publish checklist

The Vast template uses the same GHCR image as Runpod (`deploy/runpod/Dockerfile` copies the repo, including `deploy/vast/onstart.sh`). Publish that image before asking users to rent from `latest`.

1. Confirm `deploy/vast/onstart.sh` is executable in git and present under `/app/deploy/vast/` after `docker build -f deploy/runpod/Dockerfile`.
2. Confirm the image `ENTRYPOINT` is still `python /entrypoint.py`. SSH launch mode will not call it; On-start must.
3. Publish with **Actions → Publish Runpod render image**, or by publishing a GitHub Release (same workflow tags `latest` for stable releases). See [development](../../docs/development.md).
4. On a short-lived Vast instance: SSH launch mode, no public 8080/8188, `IMAGINE_RENDER_TOKEN` set, On-start from [`template.json`](template.json).
5. From your computer, open the SSH tunnel and check both endpoints:

```bash
curl -sS -H "Authorization: Bearer $IMAGINE_RENDER_TOKEN" http://127.0.0.1:8080/health
curl -sS -H "Authorization: Bearer $IMAGINE_RENDER_TOKEN" http://127.0.0.1:8188/system_stats
```

6. In Studio, choose **Settings → Rendering servers → Vast.ai**, confirm the local URLs, save, and run one short generation.
7. Stop or destroy the test instance when finished.

Until that image is published, the On-start fallback in `template.json` still starts `/entrypoint.py` on older images.

## See also

- [Vast SSH / port forwarding](https://docs.vast.ai/guides/instances/connect/ssh)
- [Runpod render host](../../docs/runpod.md) (HTTPS proxy path on Runpod)
- [`docs/vast.md`](../../docs/vast.md)
