FROM python:3.12-slim

ENV DEBIAN_FRONTEND=noninteractive \
    UV_LINK_MODE=copy \
    UV_CACHE_DIR=/tmp/uv-cache \
    IMAGINE_MODE=render \
    IMAGINE_ENGINES_DIR=/opt/imagine-engines \
    IMAGINE_MODELS_DIR=/workspace/models \
    IMAGINE_DATA_DIR=/workspace/data \
    IMAGINE_WORKFLOWS_DIR=/app/backend/comfy_workflows \
    IMAGINE_LLAMA_PORT=8080 \
    IMAGINE_COMFY_PORT=8188 \
    IMAGINE_MODEL_PROFILE=nsfw \
    IMAGINE_AUTODOWNLOAD_MODELS=true

RUN apt-get update && apt-get install -y --no-install-recommends \
    git curl ca-certificates tar bzip2 libgl1 libglib2.0-0 libgomp1 pciutils nginx build-essential \
    openssh-server openssh-client \
    && rm -rf /var/lib/apt/lists/* \
    && mkdir -p /run/sshd \
    && chmod 755 /run/sshd \
    && ssh-keygen -A \
    && printf '%s\n' \
         'PermitRootLogin yes' \
         'PasswordAuthentication no' \
         'PubkeyAuthentication yes' \
       > /etc/ssh/sshd_config.d/imagine.conf \
    && pip install --no-cache-dir uv

WORKDIR /app
COPY . /app

RUN mkdir -p /workspace/engines /workspace/models /workspace/data

RUN cd /app/backend && uv sync

RUN IMAGINE_ENGINES_DIR=/opt/imagine-engines \
    IMAGINE_MODELS_DIR=/runpod-volume/models \
    python /app/scripts/setup_backends.py \
      --skip-app --skip-demo --skip-gpu-check \
      --skip-python-deps \
      --llama-tag b12359 --llama-cuda 12.8 --torch-index cu130 \
    && python -c "from pathlib import Path; import shutil; root=Path('/opt/imagine-engines'); repos=[root/'ComfyUI', *(root/'ComfyUI'/'custom_nodes').iterdir()]; [shutil.rmtree(p) for p in sorted(root.rglob('.git'), reverse=True)]; [p.joinpath('.imagine-baked').touch() for p in repos if p.is_dir()]; [shutil.rmtree(p) for p in sorted(root.rglob('__pycache__'), reverse=True)]; [p.unlink() for p in root.rglob('*.pyc')]" \
    && rm -rf /tmp/uv-cache /root/.cache/uv /root/.cache/pip

EXPOSE 8080 8188 8190

HEALTHCHECK --interval=30s --timeout=5s --start-period=180s --retries=3 \
    CMD python -c "import os,ssl,urllib.request; h={'Authorization':'Bearer '+os.environ.get('IMAGINE_RENDER_TOKEN','')}; scheme='https' if os.environ.get('IMAGINE_RENDER_TLS_CERT') else 'http'; ctx=ssl._create_unverified_context(); urllib.request.urlopen(urllib.request.Request(scheme+'://127.0.0.1:8080/health',headers=h),timeout=3,context=ctx); urllib.request.urlopen(urllib.request.Request(scheme+'://127.0.0.1:8188/api/system_stats',headers=h),timeout=3,context=ctx); urllib.request.urlopen(urllib.request.Request(scheme+'://127.0.0.1:8190/health',headers=h),timeout=3,context=ctx)"

COPY deploy/runpod/entrypoint.py /entrypoint.py
ENTRYPOINT ["python", "/entrypoint.py"]
