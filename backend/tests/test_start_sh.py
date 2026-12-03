import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]


@unittest.skipUnless(os.name == "posix", "requires Linux")
class LauncherEntryTest(unittest.TestCase):
    def test_entry_points_forward_arguments_from_paths_with_spaces(self):
        with tempfile.TemporaryDirectory(prefix="studio entry ") as tmp:
            root = Path(tmp)
            (root / "scripts").mkdir()
            for name in ("start.sh", "scripts/start.sh"):
                destination = root / name
                shutil.copyfile(ROOT / name, destination)
                destination.chmod(0o755)
            (root / "scripts" / "launcher.py").write_text("import json, sys; print(json.dumps(sys.argv[1:]))")
            result = subprocess.run(
                ["bash", str(root / "start.sh"), "--mode", "render", "--model", "a model.gguf", "--no-browser"],
                check=True, capture_output=True, text=True, timeout=10,
            )
            import json
            self.assertEqual(json.loads(result.stdout), ["--mode", "render", "--model", "a model.gguf", "--no-browser"])

    def test_portable_desktop_entry_resolves_its_own_directory(self):
        import shlex
        with tempfile.TemporaryDirectory(prefix="studio desktop ") as tmp:
            root = Path(tmp)
            (root / "scripts").mkdir()
            desktop = root / "Imagine Studio.desktop"
            shutil.copyfile(ROOT / "Imagine Studio.desktop", desktop)
            (root / "scripts" / "launcher.py").write_text("print('desktop entry works')")
            command = next(line.removeprefix("Exec=") for line in desktop.read_text().splitlines() if line.startswith("Exec="))
            args = [str(desktop) if arg == "%k" else arg for arg in shlex.split(command)]
            result = subprocess.run(args, cwd="/", capture_output=True, text=True, timeout=10)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout.strip(), "desktop entry works")


if __name__ == "__main__":
    unittest.main()
