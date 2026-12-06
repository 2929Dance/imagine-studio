import importlib.util
import os
from pathlib import Path
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("runpod_entrypoint", ROOT / "deploy" / "runpod" / "entrypoint.py")
entrypoint = importlib.util.module_from_spec(spec)
spec.loader.exec_module(entrypoint)


def test_copy_seed_avoids_directory_metadata_and_tolerates_chmod(tmp_path):
    source = tmp_path / "source"
    destination = tmp_path / "destination"
    (source / "nested").mkdir(parents=True)
    binary = source / "nested" / "binary"
    binary.write_text("payload", encoding="utf8")
    binary.chmod(0o755)

    with patch.object(Path, "chmod", side_effect=PermissionError):
        entrypoint.copy_seed(source, destination)

    assert (destination / "nested" / "binary").read_text(encoding="utf8") == "payload"


def test_storage_paths_keep_explicit_model_override(monkeypatch):
    monkeypatch.setenv("IMAGINE_MODELS_DIR", "/custom/models")
    entrypoint.configure_storage_paths()
    assert os.environ["IMAGINE_MODELS_DIR"] == "/custom/models"
