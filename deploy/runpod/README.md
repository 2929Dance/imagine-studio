# Runpod render host

Build from the repository root:

```bash
docker build -f deploy/runpod/Dockerfile -t imagine-studio-render .
```

Run with a GPU and a persistent `/workspace` volume:

```bash
docker run --gpus all --network=host \
  -v imagine-models:/workspace \
  --env-file deploy/runpod/render.env.example \
  -e IMAGINE_LLAMA_GPU_LAYERS=999 \
  -e IMAGINE_LLM_KV_OFFLOAD=true \
  -e IMAGINE_LLM_CONTEXT_SIZE=3072 \
  -e IMAGINE_LLM_THREADS=8 \
  -e IMAGINE_LLM_BATCH_SIZE=2048 \
  -e IMAGINE_LLM_UBATCH_SIZE=512 \
  -e IMAGINE_RENDER_TOKEN="<generate-this-in-studio-settings>" \
  -e LLAMA_TAG=b12359 \
  -e LLAMA_CUDA=13.5 \
  imagine-studio-render
```

The container:

- persists models and setup state under `/workspace`;
- starts ComfyUI and llama.cpp on loopback-only internal ports;
- exposes bearer-protected ComfyUI and llama.cpp proxies on 8188 and 8080;
- requires `IMAGINE_RENDER_TOKEN` to match Studio Settings;
- runs setup on first start and skips app/frontend dependencies;
- keeps the launcher supervisor in the foreground;
- exposes a Docker health check for both rendering services.

Generate a token in **Studio Settings > Rendering servers**, copy it into `IMAGINE_RENDER_TOKEN`, and configure the same token locally. ComfyUI and llama.cpp require `Authorization: Bearer <token>`. HTTPS and a private network remain recommended.
