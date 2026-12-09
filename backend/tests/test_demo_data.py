import importlib.util
import json
import os
import shutil
import sqlite3
import subprocess
from pathlib import Path
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from test_api import FakeComfy, FakeLlm

ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location("install_demo", ROOT / "scripts" / "install_demo.py")
demo = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(demo)
SOURCE = ROOT / "backend" / "demo_data"


@pytest.mark.parametrize("already_exists", [False, True])
def test_install_into_empty_directory_and_repeat(tmp_path, already_exists):
    dest = tmp_path / "data"
    if already_exists:
        dest.mkdir()
    assert demo.install_demo(SOURCE, dest)
    assert (dest / "imagine.db").read_bytes() == (SOURCE / "imagine.db").read_bytes()
    assert {p.name for p in (dest / "media").iterdir()} == {p.name for p in (SOURCE / "media").iterdir()}
    assert not demo.install_demo(SOURCE, dest)


@pytest.mark.parametrize("entry", [".hidden", "preferences.json", "media"])
def test_existing_data_is_untouched(tmp_path, entry):
    dest = tmp_path / "data"
    dest.mkdir()
    item = dest / entry
    if entry == "media":
        item.mkdir()
    else:
        item.write_text("keep")
    assert not demo.install_demo(SOURCE, dest)
    assert list(dest.iterdir()) == [item]
    if item.is_file():
        assert item.read_text() == "keep"


def test_copy_errors_are_reported_without_overwriting(tmp_path):
    dest = tmp_path / "data"
    with patch.object(demo.shutil, "copyfileobj", side_effect=OSError("copy failed")):
        with pytest.raises(OSError, match="copy failed"):
            demo.install_demo(SOURCE, dest)
    assert not demo.install_demo(SOURCE, dest)
    assert list(dest.iterdir())


def test_concurrent_file_is_not_overwritten(tmp_path):
    dest = tmp_path / "data"
    source = tmp_path / "bundle"
    source.mkdir()
    (source / "imagine.db").write_bytes(b"demo")
    (source / "media").mkdir()
    real_walk = os.walk

    def race(*args, **kwargs):
        (dest / "imagine.db").write_bytes(b"user data")
        return real_walk(*args, **kwargs)

    with patch.object(demo.os, "walk", side_effect=race):
        with pytest.raises(FileExistsError):
            demo.install_demo(source, dest)
    assert (dest / "imagine.db").read_bytes() == b"user data"


def test_incomplete_bundle_is_reported(tmp_path):
    with pytest.raises(FileNotFoundError, match="Incomplete demo data"):
        demo.install_demo(tmp_path / "missing", tmp_path / "data")


@pytest.mark.parametrize("platform", ["windows", "linux"])
def test_setup_scripts_initialize_configured_data(tmp_path, platform):
    repo = tmp_path / "repo"
    scripts = repo / "scripts"
    scripts.mkdir(parents=True)
    shutil.copytree(SOURCE, repo / "backend" / "demo_data")
    for name in ("install_demo.py", "setup_backends.py", "setup-backends.ps1", "setup-backends.sh"):
        shutil.copy2(ROOT / "scripts" / name, scripts / name)

    env = os.environ.copy()
    env["IMAGINE_DATA_DIR"] = "custom-data"
    if platform == "windows":
        if os.name != "nt" or not shutil.which("powershell") or not shutil.which("uv"):
            pytest.skip("Windows setup prerequisites unavailable")
        command = ["powershell", "-NoProfile", "-File", str(scripts / "setup-backends.ps1"), "-SkipComfy", "-SkipLlama"]
    else:
        # Prefer a PATH stub over `export -f uv`: CI already has a real uv binary, and a
        # function stub can miss that lookup depending on how bash is invoked.
        bin_dir = repo / "bin"
        bin_dir.mkdir()
        uv = bin_dir / "uv"
        uv.write_text(
            "#!/usr/bin/env bash\n"
            'if [ "$1" = python ] && [ "$2" = install ]; then exit 0; fi\n'
            'args=("$@")\n'
            'for i in "${!args[@]}"; do\n'
            '  if [ "${args[$i]}" = python ]; then\n'
            '    exec python3 "${args[$((i + 1))]}" "${args[@]:$((i + 2))}"\n'
            "  fi\n"
            "done\n"
            'echo "uv stub: expected a python script argument: $*" >&2\n'
            "exit 1\n"
        )
        uv.chmod(0o755)
        env["PATH"] = f"{bin_dir}{os.pathsep}{env.get('PATH', '')}"
        if os.name == "nt":
            if not shutil.which("wsl"):
                pytest.skip("WSL unavailable")
            script = subprocess.check_output(["wsl", "--exec", "wslpath", "-a", str(scripts / "setup-backends.sh")], text=True).strip()
            bin_wsl = subprocess.check_output(["wsl", "--exec", "wslpath", "-a", str(bin_dir)], text=True).strip()
            command = ["wsl", "--exec", "bash", "-c",
                       'export PATH="$1:$PATH" IMAGINE_DATA_DIR=custom-data; bash "$2" --skip-comfy --skip-llama --skip-app',
                       "_", bin_wsl, script]
        else:
            command = ["bash", str(scripts / "setup-backends.sh"), "--skip-comfy", "--skip-llama", "--skip-app"]

    for _ in range(2):
        result = subprocess.run(command, env=env, capture_output=True, text=True)
        assert result.returncode == 0, result.stdout + result.stderr
    dest = repo / "backend" / "custom-data"
    assert (dest / "imagine.db").read_bytes() == (SOURCE / "imagine.db").read_bytes()
    assert len(list((dest / "media").glob("*.mp4"))) == 1
    assert not (repo / "backend" / "data").exists()

    (repo / "backend" / "demo_data" / "imagine.db").unlink()
    shutil.rmtree(dest)
    failed = subprocess.run(command, env=env, capture_output=True, text=True)
    assert failed.returncode != 0
    assert "Demo initialization failed" in failed.stderr


def test_bundled_gallery_and_remix(tmp_path):
    dest = tmp_path / "data"
    assert demo.install_demo(SOURCE, dest)
    with sqlite3.connect(dest / "imagine.db") as db:
        assert db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        rows = [json.loads(row[0]) for row in db.execute("SELECT data FROM assets")]
        assert len(rows) == 3
        assert db.execute("SELECT COUNT(*) FROM jobs").fetchone()[0] == 3
    for row in rows:
        assert json.loads((dest / "media" / f"{row['id']}.json").read_text(encoding="utf-8")) == row
        assert (dest / "media" / row["file"]).is_file()
        if row["thumbnail"]:
            assert (dest / "media" / row["thumbnail"]).is_file()

    with TestClient(create_app(Settings(data_dir=dest), FakeComfy(), FakeLlm())) as client:
        gallery = client.get("/api/gallery")
        assert gallery.status_code == 200
        roots = gallery.json()
        assert len(roots) == 1
        image = roots[0]
        edit = image["children"][0]
        video = edit["children"][0]
        assert (image["id"], edit["id"]) == ("f4c646d0579b", "c7a5c4997469")
        assert edit["params"]["op"] == "edit"
        assert edit["params"]["refmods"][0]["name"] == "mio_refMod"
        assert video["kind"] == "video" and not video["children"]
        assert video["params"]["megapixels"] == 0.4
        assert "zoom" in video["user_prompt"].lower()
        for asset in (image, edit, video):
            assert client.get(f"/api/assets/{asset['id']}/file").status_code == 200
            assert client.get(f"/api/assets/{asset['id']}/gallery-thumbnail").status_code == 200
            assert client.get(f"/api/jobs/{asset['job_id']}").status_code == 200
        assert client.post(f"/api/assets/{image['id']}/remix").status_code == 200
        edit_remix = client.post(f"/api/assets/{edit['id']}/remix")
        assert edit_remix.status_code == 200 and edit_remix.json()["h3"]["model"] == "motiontie"
        remix = client.post(f"/api/assets/{video['id']}/remix")
        assert remix.status_code == 200
        assert remix.json()["h3"]["model"] == "motiontie"
        assert remix.json()["source_asset_id"] == edit["id"]
