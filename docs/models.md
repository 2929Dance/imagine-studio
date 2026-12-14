# Models and RefMods

Downloaded weight names, sources, and paths are listed in [Model files](model-files.md).

## Image profiles

- `sfw`: stock Moss Image SFT model
- `nsfw`: Moody Moss Mix V6 plus the optional PornMaster fast-motion LoRA

Profiles are selected in **Settings > Model files**. Both profiles include the MotionTie H3 resources and Mio/Runa RefMods when the setup profile makes them available. HandTie is selectable when its checkpoint is present under `models/diffusion_models/h3/`.

Drop-in diffusion checkpoints are selectable too: put extra `.safetensors` files in `models/diffusion_models/h3/` (video / H3 Still) or `models/diffusion_models/moss/` (Moss Image). They appear in the Model menu with the file stem as the label.

## RefMods

Place files in `models/refmods`:

```text
models/refmods/<name>.safetensors
models/refmods/<name>.png
```

The PNG is optional and used as an icon. RefMods can be selected in the Character control or addressed with `@name` in prompts.

RefMod names can contain subfolders. Embedded Safetensors metadata supplies prompt hints; JSON sidecar hint files are not used.

## Prompt hints

H3 enhancement reads embedded RefMod descriptions and associates them with `<Subject N>` labels. Set `IMAGINE_H3_REFMOD_HINTS=false` to disable this behavior.

## Motion and image modes

H3 videos support the Motion LoRA slider from the NSFW profile. H3 Still requires the Fizgig H3 Still ComfyUI node.

Supported H3 checkpoints are MotionTie (default), HandTie, and any drop-ins under `diffusion_models/h3/`. H3 uses Sol VAEs for video and the compatible MT video/audio VAEs for H3 Still and video conditioning.
