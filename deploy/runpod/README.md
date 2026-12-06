# Runpod render host

Build from the repository root:

```bash
docker build -f deploy/runpod/Dockerfile -t imagine-studio-render .
```

Run with a GPU and a persistent `/workspace` volume:

```bash
docker run --gpus all --network=host \
  -v imagine-models:/workspace \
  -e IMAGINE_LLAMA_GPU_LAYERS=999 \
  -e IMAGINE_LLM_KV_OFFLOAD=true \
  -e IMAGINE_LLM_CONTEXT_SIZE=3072 \
  -e IMAGINE_LLM_THREADS=8 \
  -e IMAGINE_LLM_BATCH_SIZE=2048 \
  -e IMAGINE_LLM_UBATCH_SIZE=512 \
  -e LLAMA_TAG=b12359 \
  -e LLAMA_CUDA=13.5 \
  imagine-studio-render
```

The container:

- persists models and setup state under `/workspace`;
- starts ComfyUI and llama.cpp on ports 8188 and 8080;
- listens for the local Studio backend on `0.0.0.0`;
- runs setup on first start and skips app/frontend dependencies;
- keeps the launcher supervisor in the foreground;
- exposes a Docker health check for both rendering services.

Use Tailscale, SSH forwarding, or another private reverse proxy. Do not expose raw llama.cpp or ComfyUI ports publicly. The web/API backend remains on the local computer and downloads completed media locally.
