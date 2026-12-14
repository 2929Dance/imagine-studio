# Model files

Imagine Studio downloads the weights listed in [`backend/models.json`](https://github.com/2929Dance/imagine-studio/blob/main/backend/models.json). `scripts/download-models.sh` (and `scripts/download-models.bat`) run `backend/tools/download_models.py`, which reads that manifest. **Settings > Model files** uses the same list.

Files with no `profile` are part of both the `sfw` and `nsfw` profiles. A `profile` value is downloaded only for that profile. NSFW Civitai files need `CIVITAI_TOKEN`. Hugging Face downloads send `HF_TOKEN` when it is set; a 401 or 403 tells you to set it for a gated repo. See [Download tokens](setup.md#download-tokens).

Weights are written under `IMAGINE_MODELS_DIR`, which defaults to `models/` at the repository root. Cloud templates set that directory to `/workspace/models`. On Runpod, the container copies the H3 and Moss checkpoints, text encoders, and VAEs from there onto the Pod disk ComfyUI reads. The GGUF stays in the models directory; the launcher starts llama.cpp with `gemma-4-31B-it-UD-IQ2_M.gguf`.

Family-specific ComfyUI assets live under `h3/` or `moss/` inside each type folder (`diffusion_models/`, `text_encoders/`, `vae/`, `vae_approx/`, `loras/`). Setup creates those folders and moves known flat filenames from older installs into them. Shared assets (the GGUF, RIFE, RefMods) stay flat.

The manifest records a download size in some notes. It does not record a license. These files are not covered by the application MIT license. Use the terms on each source page. See [License and notices](license.md).

A local install recommends an NVIDIA GPU with 24 GB of VRAM and 32 GB of RAM. The first cloud download is about 70 GB. `IMAGINE_H3_EVICT_TEXT_ENCODER` defaults to unloading the H3 text encoder after conditioning. Video size limits in the backend assume the prompt model stays loaded next to the video model.

## Prompt model

| File | Role | Source | On disk | Size in manifest |
| --- | --- | --- | --- | --- |
| `gemma-4-31B-it-UD-IQ2_M.gguf` | Prompt enhancement and tagging through llama.cpp | [unsloth/gemma-4-31B-it-GGUF](https://huggingface.co/unsloth/gemma-4-31B-it-GGUF) | `models/gemma-4-31B-it-UD-IQ2_M.gguf` | 10.8 GB |

## Image

Moss Image uses the text encoder and VAE below with one base checkpoint. The SFW profile downloads the stock SFT checkpoint. The NSFW profile downloads Moody Moss Mix instead. H3 Still renders a single frame with the H3 checkpoint and the MT video VAE, not the Sol video VAE.

| File | Role | Source | On disk | Size in manifest |
| --- | --- | --- | --- | --- |
| `qwen3.5_9b_w4a8_gptq.safetensors` | Moss Image text encoder | [Comfy-Org/MOSS-Image](https://huggingface.co/Comfy-Org/MOSS-Image) | `models/text_encoders/moss/` | 7.3 GB |
| `flux2-vae_small.safetensors` | Moss Image VAE | [Comfy-Org/MOSS-Image](https://huggingface.co/Comfy-Org/MOSS-Image) | `models/vae/moss/` | 0.25 GB |
| `moss_image_sft_int8_convrot.safetensors` | SFW Moss Image base checkpoint | [Comfy-Org/MOSS-Image](https://huggingface.co/Comfy-Org/MOSS-Image) | `models/diffusion_models/moss/` | 5.4 GB |
| `Moody-Moss-Mix-V6_00001__clean-fp8.safetensors` | NSFW Moss Image base checkpoint (Moody Moss Mix V6.0) | [Civitai model 3007871](https://civitai.com/models/3007871?modelVersionId=3486581) | `models/diffusion_models/moss/` | 4.9 GB; needs `CIVITAI_TOKEN` |

## Video

Supported H3 checkpoints are MotionTie (downloaded by setup) and HandTie (drop-in). Video jobs use the Sol video VAE and the MT audio VAE. The NSFW profile can also download the PornMaster fast-motion slider LoRA. `taeh3.safetensors` is the live preview decoder.

| File | Role | Source | On disk | Size in manifest |
| --- | --- | --- | --- | --- |
| `qwen3vl_32b_minimax_h3_int4_convrot.safetensors` | H3 text encoder, INT4 | [Merserk/MiniMax-H3-INT4-ConvRot](https://huggingface.co/Merserk/MiniMax-H3-INT4-ConvRot) | `models/text_encoders/h3/` | 15 GB |
| `motiontie_v2Sing_hybrid_turbo_int8_minmaxxed.safetensors` | MotionTie H3 checkpoint, 8-step INT8 | [sandpies/cleantie-v2Sing-hybrid](https://huggingface.co/sandpies/cleantie-v2Sing-hybrid) | `models/diffusion_models/h3/` | 22.5 GB |
| `handtie_v2Sing_hybrid_anatomy_turbo_int8_minmaxxed.safetensors` | HandTie H3 checkpoint, anatomy + 8-step INT8 | [sandpies/cleantie-v2Sing-hybrid](https://huggingface.co/sandpies/cleantie-v2Sing-hybrid) | `models/diffusion_models/h3/` | drop-in (~21 GB; not in setup manifest) |
| `minimax_h3_sol_vae_int8_convrot.safetensors` | H3 Sol video VAE | [Comfy-Org/MiniMax-H3](https://huggingface.co/Comfy-Org/MiniMax-H3) | `models/vae/h3/` | 2 GB |
| `minimax_h3_video_vae_mt_fp16.safetensors` | H3 Still and edit video VAE | [lovartai/H3-VAE-MT](https://huggingface.co/lovartai/H3-VAE-MT) | `models/vae/h3/` | 5.2 GB |
| `minimax_h3_audio_vae_mt_fp32.safetensors` | H3 audio VAE | [lovartai/H3-VAE-MT](https://huggingface.co/lovartai/H3-VAE-MT) | `models/vae/h3/` | 0.6 GB |
| `taeh3.safetensors` | H3 live preview decoder | [t8star/Taeh3-Comfy](https://huggingface.co/t8star/Taeh3-Comfy) (`models/vae_approx/taeh3_2d_kijai.safetensors`) | `models/vae_approx/h3/taeh3.safetensors` | 10 MB |
| `PornMaster_MMH3_Fast_motion_slider_V2_blocks30.safetensors` | NSFW fast-motion slider LoRA | [Civitai model 2948513](https://civitai.red/models/2948513/pornmaster-mmh3-fast-motion-slider?modelVersionId=3408385) | `models/loras/h3/` | needs `CIVITAI_TOKEN` |

## RefMods

Both profiles download the Mio and Runa character files. The PNG is the icon. How RefMods are selected is described in [Models and RefMods](models.md). The manifest does not give a size for these files.

| File | Role | Source | On disk |
| --- | --- | --- | --- |
| `mio_refMod.safetensors` | Mio character RefMod | [tomedonaku29/Minimax-H3-RefMods-2929Dance](https://huggingface.co/tomedonaku29/Minimax-H3-RefMods-2929Dance) | `models/refmods/` |
| `mio_refMod.png` | Mio thumbnail | same repository | `models/refmods/` |
| `runa_refMod.safetensors` | Runa character RefMod | same repository | `models/refmods/` |
| `runa_refMod.png` | Runa thumbnail | same repository | `models/refmods/` |

## Post-processing

| File | Role | Source | On disk | Size in manifest |
| --- | --- | --- | --- | --- |
| `rife_v4.26.safetensors` | RIFE frame interpolation of a finished video | [Comfy-Org/Frame-Interpolation](https://huggingface.co/Comfy-Org/Frame-Interpolation) | `models/frame_interpolation/` | 23 MB |
