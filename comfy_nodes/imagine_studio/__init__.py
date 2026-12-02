"""Small ComfyUI nodes used by the Imagine Studio workflows.

Licensed under GPL-3.0 (see LICENSE in this folder) because it links against ComfyUI.
"""
import comfy.model_management as mm
import comfy.samplers
from functools import partial


def _register_beta57() -> None:
    """Adds the `beta57` scheduler (the stock beta schedule with alpha=0.5, beta=0.7), as RES4LYF does,
    so it can be picked in BasicScheduler without installing that pack."""
    if "beta57" not in comfy.samplers.SCHEDULER_HANDLERS:
        comfy.samplers.SCHEDULER_HANDLERS["beta57"] = comfy.samplers.SchedulerHandler(
            handler=partial(comfy.samplers.beta_scheduler, alpha=0.5, beta=0.7), use_ms=True)
        if "beta57" not in comfy.samplers.SCHEDULER_NAMES:
            comfy.samplers.SCHEDULER_NAMES.append("beta57")


_register_beta57()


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


class RequireRefMods:
    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {"mods": ("H3_REF_MODS",)}}

    RETURN_TYPES = ("H3_REF_MODS",)
    FUNCTION = "run"
    CATEGORY = "imagine-studio"

    def run(self, mods):
        if not mods:
            raise RuntimeError("The selected refmod could not be loaded. Check the ComfyUI logs for the loader error.")
        return (mods,)


NODE_CLASS_MAPPINGS = {"ImagineEvictTextEncoder": EvictTextEncoder, "ImagineRequireRefMods": RequireRefMods}
NODE_DISPLAY_NAME_MAPPINGS = {"ImagineEvictTextEncoder": "Evict Text Encoder (unload after encode)",
                              "ImagineRequireRefMods": "Require RefMods"}
