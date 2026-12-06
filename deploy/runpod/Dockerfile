FROM python:3.12-slim

ENV DEBIAN_FRONTEND=noninteractive \
    UV_LINK_MODE=copy \
    IMAGINE_MODE=render \
    IMAGINE_ENGINES_DIR=/workspace/engines \
    IMAGINE_MODELS_DIR=/workspace/models \
    IMAGINE_DATA_DIR=/workspace/data \
    IMAGINE_WORKFLOWS_DIR=/app/backend/comfy_workflows \
    IMAGINE_LLAMA_PORT=8080 \
    IMAGINE_COMFY_PORT=8188 \
    IMAGINE_MODEL_PROFILE=sfw \
    IMAGINE_AUTODOWNLOAD_MODELS=true

RUN apt-get update && apt-get install -y --no-install-recommends \
    git curl ca-certificates tar bzip2 libgl1 libglib2.0-0 libgomp1 pciutils nginx build-essential \
    && rm -rf /var/lib/apt/lists/* \
    && pip install --no-cache-dir uv

WORKDIR /app
COPY . /app

RUN mkdir -p /workspace/engines /workspace/models /workspace/data

RUN cd /app/backend && uv sync

EXPOSE 8080 8188

HEALTHCHECK --interval=30s --timeout=5s --start-period=180s --retries=3 \
    CMD python -c "import os,ssl,urllib.request; h={'Authorization':'Bearer '+os.environ.get('IMAGINE_RENDER_TOKEN','')}; scheme='https' if os.environ.get('IMAGINE_RENDER_TLS_CERT') else 'http'; ctx=ssl._create_unverified_context(); urllib.request.urlopen(urllib.request.Request(scheme+'://127.0.0.1:8080/health',headers=h),timeout=3,context=ctx); urllib.request.urlopen(urllib.request.Request(scheme+'://127.0.0.1:8188/system_stats',headers=h),timeout=3,context=ctx)"

COPY deploy/runpod/entrypoint.py /entrypoint.py
ENTRYPOINT ["python", "/entrypoint.py"]
