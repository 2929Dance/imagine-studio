#!/usr/bin/env bash
# Vast SSH / Jupyter launch modes replace the image ENTRYPOINT.
# This script starts the same render stack the Docker entrypoint would run.
set -euo pipefail

# Persist key env vars so later SSH shells still see them after reboot.
for key in \
  IMAGINE_RENDER_TOKEN \
  IMAGINE_MODEL_PROFILE \
  IMAGINE_AUTODOWNLOAD_MODELS \
  IMAGINE_H3_EVICT_TEXT_ENCODER \
  IMAGINE_ENGINES_DIR \
  IMAGINE_MODELS_DIR \
  IMAGINE_DATA_DIR \
  IMAGINE_LLAMA_GPU_LAYERS \
  IMAGINE_LLM_KV_OFFLOAD \
  IMAGINE_LLM_CONTEXT_SIZE \
  IMAGINE_LLM_THREADS \
  IMAGINE_LLM_BATCH_SIZE \
  IMAGINE_LLM_UBATCH_SIZE \
  CIVITAI_TOKEN \
  HF_TOKEN \
  LLAMA_TAG \
  LLAMA_CUDA \
  TORCH_INDEX
do
  value="${!key-}"
  if [ -n "${value}" ]; then
    # Replace an existing assignment if present, otherwise append.
    if grep -q "^${key}=" /etc/environment 2>/dev/null; then
      sed -i "s|^${key}=.*|${key}=${value}|" /etc/environment
    else
      printf '%s=%s\n' "${key}" "${value}" >> /etc/environment
    fi
  fi
done

# Prefer a plain shell when connecting over SSH for troubleshooting.
touch "${HOME}/.no_auto_tmux" 2>/dev/null || true

exec python /entrypoint.py
