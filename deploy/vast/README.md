# Vast.ai render host (SSH tunnel)

[Create a Vast.ai account](https://cloud.vast.ai/?ref_id=899994).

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
| Disk | At least **120 GB** (models + engines staging) |
| Ports | **None** for 8080/8188 — leave app ports closed |
| On-start | Prefer [`onstart.sh`](onstart.sh); template includes a fallback that works on older images |
| Env | See [`render.env.example`](render.env.example) |

### Secrets (important)

Do **not** put tokens in a public template. Prefer **Account → Environment Variables** on Vast:

- `IMAGINE_RENDER_TOKEN` — required (generate in Studio Settings)
- `CIVITAI_TOKEN` — required only for `IMAGINE_MODEL_PROFILE=nsfw`
- `HF_TOKEN` — optional, for gated Hugging Face downloads

If the image is private on GHCR, fill Docker login (`ghcr.io` + username + token) in the template.

### CLI

```bash
vastai create template \
  --name "Imagine Studio Render (SSH)" \
  --image "ghcr.io/2929dance/imagine-studio-runpod" \
  --image_tag "latest" \
  --env "-e IMAGINE_ENGINES_DIR=/opt/imagine-engines -e IMAGINE_MODELS_DIR=/workspace/models -e IMAGINE_DATA_DIR=/workspace/data -e IMAGINE_MODEL_PROFILE=sfw -e IMAGINE_AUTODOWNLOAD_MODELS=true -e IMAGINE_H3_EVICT_TEXT_ENCODER=true -e IMAGINE_LLAMA_GPU_LAYERS=999 -e IMAGINE_LLM_KV_OFFLOAD=true -e IMAGINE_LLM_CONTEXT_SIZE=3072 -e IMAGINE_LLM_THREADS=8 -e IMAGINE_LLM_BATCH_SIZE=2048 -e IMAGINE_LLM_UBATCH_SIZE=512 -e LLAMA_TAG=b12359 -e LLAMA_CUDA=12.8 -e TORCH_INDEX=cu130" \
  --onstart-cmd 'if [ -f /app/deploy/vast/onstart.sh ]; then bash /app/deploy/vast/onstart.sh; else env | grep -E "^(IMAGINE_|CIVITAI_|HF_|LLAMA_|TORCH_)" >> /etc/environment || true; touch "$HOME/.no_auto_tmux" || true; exec python /entrypoint.py; fi' \
  --disk_space 120 \
  --ssh --direct \
  --search_params "gpu_ram>=24 num_gpus=1 inet_down>=100 direct_port_count>=1 disk_space>=120" \
  --desc "Imagine Studio render host; access via SSH tunnel only"
```

Then set `IMAGINE_RENDER_TOKEN` (and optional download tokens) as account or instance environment variables before renting.

### Older images without `deploy/vast/onstart.sh`

If On-start fails with “No such file”, paste this instead:

```bash
env | grep -E '^(IMAGINE_|CIVITAI_|HF_|LLAMA_|TORCH_)' >> /etc/environment || true
touch "$HOME/.no_auto_tmux" || true
exec python /entrypoint.py
```

## Rent an instance

1. Select the template and a GPU with **≥ 24 GB VRAM** (A40-class is a good match).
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
