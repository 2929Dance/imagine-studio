import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]


@unittest.skipUnless(os.name == "posix", "requires Linux")
class SetupShellWrapperTest(unittest.TestCase):
    def test_forwards_setup_flags_to_shared_python(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "scripts").mkdir()
            (root / "bin").mkdir()
            launcher = root / "scripts" / "setup-backends.sh"
            shutil.copyfile(ROOT / "scripts" / "setup-backends.sh", launcher)
            calls = root / "calls"
            python = root / "bin" / "python3"
            python.write_text('#!/usr/bin/env bash\nprintf "%s\\n" "$*" > "$CALLS"\n')
            python.chmod(0o755)
            env = {**os.environ, "PATH": f"{root / 'bin'}:{os.environ['PATH']}", "CALLS": str(calls)}
            subprocess.run(
                ["bash", str(launcher), "--web-only", "--update", "--verify"],
                check=True, env=env, capture_output=True, text=True, timeout=10,
            )
            self.assertIn("--web-only --update --verify", calls.read_text())
            self.assertTrue(calls.read_text().strip().endswith("setup_backends.py --web-only --update --verify"))


if __name__ == "__main__":
    unittest.main()
