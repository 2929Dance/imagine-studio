import importlib.util
from pathlib import Path
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("setup_check", ROOT / "scripts" / "setup_check.py")
setup = importlib.util.module_from_spec(spec)
spec.loader.exec_module(setup)


def test_setup_check_uses_saved_mode_and_requested_override(tmp_path):
    settings = tmp_path / "engines" / "launcher" / "settings.json"
    settings.parent.mkdir(parents=True)
    settings.write_text('{"mode":"web"}', encoding="utf8")
    with patch.object(setup, "ROOT", tmp_path):
        assert setup.selected_mode(None, False) == "web"
        assert setup.selected_mode(None, True) == "render"
        assert setup.selected_mode("all", True) == "all"


def test_setup_check_reports_only_components_needed_by_mode(tmp_path):
    with patch.object(setup, "ROOT", tmp_path):
        assert setup.missing_setup("web") == ["Backend dependencies", "Frontend dependencies"]
        assert setup.missing_setup("render") == ["ComfyUI", "llama.cpp"]
        assert setup.missing_setup("all") == [
            "Backend dependencies", "Frontend dependencies", "ComfyUI", "llama.cpp"]
