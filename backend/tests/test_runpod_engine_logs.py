import importlib.util
from pathlib import Path
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("runpod_entrypoint", ROOT / "deploy" / "runpod" / "entrypoint.py")
entrypoint = importlib.util.module_from_spec(spec)
spec.loader.exec_module(entrypoint)


def test_stream_engine_logs_prefixes_new_lines(tmp_path, capsys):
    log = tmp_path / "comfy.err.log"
    log.write_text("first\nsecond\n", encoding="utf8")

    class Stop:
        def __init__(self):
            self.calls = 0

        def is_set(self):
            self.calls += 1
            return self.calls > 2

        def wait(self, timeout):
            pass

    with patch.object(entrypoint, "ENGINE_LOG_FILES", {"comfy-err": log}):
        entrypoint.stream_engine_logs(Stop())

    assert "[comfy-err] first" in capsys.readouterr().out


def test_stage_model_copies_to_comfy_model_directory(tmp_path, monkeypatch):
    models = tmp_path / "workspace" / "models"
    source = models / "diffusion_models" / "encoder.safetensors"
    source.parent.mkdir(parents=True)
    source.write_bytes(b"new-encoder!")
    engines = tmp_path / "engines"
    monkeypatch.setenv("IMAGINE_MODELS_DIR", str(models))
    monkeypatch.setenv("IMAGINE_ENGINES_DIR", str(engines))
    monkeypatch.setenv("IMAGINE_COMFY_LOCAL_MODELS", "diffusion_models/encoder.safetensors")

    entrypoint.stage_models_on_pod_disk("sfw")

    destination = engines / "ComfyUI" / "models" / "diffusion_models" / source.name
    assert destination.read_bytes() == source.read_bytes()
    assert not destination.with_suffix(destination.suffix + ".part").exists()


def test_stage_model_reuses_complete_pod_copy(tmp_path, monkeypatch):
    models = tmp_path / "workspace" / "models"
    source = models / "text_encoders" / "encoder.safetensors"
    source.parent.mkdir(parents=True)
    source.write_bytes(b"encoder-data")
    destination = (
        tmp_path / "engines" / "ComfyUI" / "models" / "text_encoders" / source.name
    )
    destination.parent.mkdir(parents=True)
    destination.write_bytes(b"old-encoder!")
    monkeypatch.setenv("IMAGINE_MODELS_DIR", str(models))
    monkeypatch.setenv("IMAGINE_ENGINES_DIR", str(tmp_path / "engines"))
    monkeypatch.setenv("IMAGINE_COMFY_LOCAL_MODELS", "text_encoders/encoder.safetensors")

    entrypoint.stage_models_on_pod_disk("sfw")

    assert destination.read_bytes() == b"old-encoder!"


def test_pod_local_model_paths_select_profile(monkeypatch):
    monkeypatch.delenv("IMAGINE_COMFY_LOCAL_MODELS", raising=False)
    monkeypatch.delenv("IMAGINE_COMFY_LOCAL_TEXT_ENCODER", raising=False)

    sfw = entrypoint.pod_local_model_paths("sfw")
    nsfw = entrypoint.pod_local_model_paths("nsfw")

    assert Path("diffusion_models/moss/moss_image_sft_int8_convrot.safetensors") in sfw
    assert Path("diffusion_models/moss/Moody-Moss-Mix-V6_00001__clean-fp8.safetensors") in nsfw
    assert Path("diffusion_models/h3/motiontie_v2Sing_hybrid_turbo_int8_minmaxxed.safetensors") in sfw
    assert Path("text_encoders/h3/qwen3vl_32b_minimax_h3_int4_convrot.safetensors") in sfw
    assert Path("vae/moss/flux2-vae_small.safetensors") in sfw
