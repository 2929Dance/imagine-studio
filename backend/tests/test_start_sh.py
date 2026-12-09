import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]


UV_STUB = """#!/usr/bin/env bash
if [ "$1" = python ] && [ "$2" = install ]; then
  exit 0
fi
args=("$@")
for i in "${!args[@]}"; do
  if [ "${args[$i]}" = python ]; then
    script="${args[$((i + 1))]}"
    shift_count=$((i + 2))
    exec python3 "$script" "${args[@]:$shift_count}"
  fi
done
echo "uv stub: expected a python script argument: $*" >&2
exit 1
"""


@unittest.skipUnless(os.name == "posix", "requires Linux")
class LauncherEntryTest(unittest.TestCase):
    def _install_uv_stub(self, root: Path) -> dict[str, str]:
        bin_dir = root / "bin"
        bin_dir.mkdir()
        uv = bin_dir / "uv"
        uv.write_text(UV_STUB)
        uv.chmod(0o755)
        return {**os.environ, "PATH": f"{bin_dir}:{os.environ['PATH']}"}

    def test_entry_points_forward_arguments_from_paths_with_spaces(self):
        with tempfile.TemporaryDirectory(prefix="studio entry ") as tmp:
            root = Path(tmp)
            (root / "scripts").mkdir()
            for name in ("start.sh", "scripts/start.sh", "scripts/setup_check.py"):
                destination = root / name
                shutil.copyfile(ROOT / name, destination)
                if destination.suffix == ".sh":
                    destination.chmod(0o755)
            (root / "backend" / ".venv").mkdir(parents=True)
            (root / "frontend" / "node_modules").mkdir(parents=True)
            comfy = root / "engines" / "ComfyUI" / ".venv" / "bin"
            comfy.mkdir(parents=True)
            (comfy / "python").touch()
            llama = root / "engines" / "llama.cpp"
            llama.mkdir(parents=True)
            (llama / "llama-server").touch()
            (root / "scripts" / "launcher.py").write_text("import json, sys; print(json.dumps(sys.argv[1:]))")
            env = self._install_uv_stub(root)
            result = subprocess.run(
                ["bash", str(root / "start.sh"), "--mode", "render", "--model", "a model.gguf", "--no-browser"],
                check=True, capture_output=True, text=True, timeout=10, env=env,
            )
            self.assertEqual(json.loads(result.stdout), ["--mode", "render", "--model", "a model.gguf", "--no-browser"])

    def test_portable_desktop_entry_resolves_its_own_directory(self):
        import shlex
        with tempfile.TemporaryDirectory(prefix="studio desktop ") as tmp:
            root = Path(tmp)
            (root / "scripts").mkdir()
            desktop = root / "Imagine Studio.desktop"
            shutil.copyfile(ROOT / "Imagine Studio.desktop", desktop)
            for name in ("start.sh", "scripts/start.sh", "scripts/setup_check.py"):
                destination = root / name
                shutil.copyfile(ROOT / name, destination)
                if destination.suffix == ".sh":
                    destination.chmod(0o755)
            (root / "backend" / ".venv").mkdir(parents=True)
            (root / "frontend" / "node_modules").mkdir(parents=True)
            comfy = root / "engines" / "ComfyUI" / ".venv" / "bin"
            comfy.mkdir(parents=True)
            (comfy / "python").touch()
            llama = root / "engines" / "llama.cpp"
            llama.mkdir(parents=True)
            (llama / "llama-server").touch()
            (root / "scripts" / "launcher.py").write_text("print('desktop entry works')")
            env = self._install_uv_stub(root)
            command = next(line.removeprefix("Exec=") for line in desktop.read_text().splitlines() if line.startswith("Exec="))
            args = [str(desktop) if arg == "%k" else arg for arg in shlex.split(command)]
            result = subprocess.run(args, cwd="/", capture_output=True, text=True, timeout=10, env=env)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout.strip(), "desktop entry works")


if __name__ == "__main__":
    unittest.main()
