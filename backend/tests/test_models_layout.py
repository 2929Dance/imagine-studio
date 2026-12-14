from pathlib import Path

from app.models_layout import FAMILY_DIRS, ensure_model_layout, flat_to_family


def test_ensure_model_layout_creates_family_dirs_and_moves_flat_files(tmp_path):
    models = tmp_path / "models"
    flat = models / "diffusion_models" / "motiontie_v2Sing_hybrid_turbo_int8_minmaxxed.safetensors"
    flat.parent.mkdir(parents=True)
    flat.write_bytes(b"checkpoint")
    (models / "vae" / "flux2-vae_small.safetensors").parent.mkdir(parents=True)
    (models / "vae" / "flux2-vae_small.safetensors").write_bytes(b"moss-vae")

    moved = ensure_model_layout(models)

    assert {src.name for src, _ in moved} == {
        "motiontie_v2Sing_hybrid_turbo_int8_minmaxxed.safetensors",
        "flux2-vae_small.safetensors",
    }
    assert not flat.exists()
    assert (models / flat_to_family()[flat.name]).read_bytes() == b"checkpoint"
    assert (models / "vae/moss/flux2-vae_small.safetensors").read_bytes() == b"moss-vae"
    for type_root, families in FAMILY_DIRS.items():
        for family in families:
            assert (models / type_root / family).is_dir()
    # Second pass is a no-op once files are nested.
    assert ensure_model_layout(models) == []


def test_setup_backends_ensure_model_layout(tmp_path, monkeypatch, capsys):
    import importlib.util

    root = Path(__file__).resolve().parents[2]
    spec = importlib.util.spec_from_file_location("setup_backends", root / "scripts" / "setup_backends.py")
    setup = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(setup)

    models = tmp_path / "models"
    source = models / "text_encoders" / "qwen3vl_32b_minimax_h3_int4_convrot.safetensors"
    source.parent.mkdir(parents=True)
    source.write_bytes(b"clip")
    monkeypatch.setattr(setup, "MODELS_DIR", models)
    monkeypatch.setattr(setup, "ROOT", root)

    setup.ensure_model_layout()

    assert not source.exists()
    assert (models / "text_encoders/h3/qwen3vl_32b_minimax_h3_int4_convrot.safetensors").read_bytes() == b"clip"
    assert "moved text_encoders/qwen3vl_32b_minimax_h3_int4_convrot.safetensors -> text_encoders/h3/" in (
        capsys.readouterr().out
    )
