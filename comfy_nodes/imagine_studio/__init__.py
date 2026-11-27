"""Small ComfyUI nodes used by the Imagine Studio workflows.

Licensed under GPL-3.0 (see LICENSE in this folder) because it links against ComfyUI.
"""
import comfy.model_management as mm


class EvictTextEncoder:
    """Passes CONDITIONING through and unloads the text encoder that produced it.

    Wire the encoder's CONDITIONING in and the CLIP it came from; because the output
    depends on the input, the unload happens only once encoding has finished. This frees
    the encoder's VRAM before the diffusion model loads.
    """

    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {"conditioning": ("CONDITIONING",), "clip": ("CLIP",)}}

    RETURN_TYPES = ("CONDITIONING",)
    FUNCTION = "run"
    CATEGORY = "imagine-studio"

    def run(self, conditioning, clip):
        mm.unload_model_and_clones(clip.patcher)
        mm.soft_empty_cache()
        return (conditioning,)


NODE_CLASS_MAPPINGS = {"ImagineEvictTextEncoder": EvictTextEncoder}
NODE_DISPLAY_NAME_MAPPINGS = {"ImagineEvictTextEncoder": "Evict Text Encoder (unload after encode)"}
