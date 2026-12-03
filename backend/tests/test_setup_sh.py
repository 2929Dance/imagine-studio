import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]


@unittest.skipUnless(os.name == "posix", "requires Linux")
class WebSetupTest(unittest.TestCase):
    def test_web_only_skips_rendering_setup_and_verification(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name in ("scripts", "backend", "frontend", "bin"):
                (root / name).mkdir()
            shutil.copyfile(ROOT / "scripts" / "setup-backends.sh", root / "scripts" / "setup-backends.sh")
            (root / "scripts" / "node-env.sh").write_text("ensure_node() { return 0; }\n")
            log = root / "calls"
            for name in ("git", "uv", "curl", "python3", "npm", "node", "nvidia-smi"):
                executable = root / "bin" / name
                executable.write_text(
                    '#!/usr/bin/env bash\n'
                    f'printf "%s\\n" "{name} $*" >> "$CALLS"\n'
                    + ("exit 1\n" if name in ("git", "curl", "nvidia-smi") else "exit 0\n")
                )
                executable.chmod(0o755)
            env = {**os.environ, "PATH": f"{root / 'bin'}:{os.environ['PATH']}", "CALLS": str(log)}
            subprocess.run(
                ["bash", str(root / "scripts" / "setup-backends.sh"), "--web-only", "--update", "--verify"],
                check=True, capture_output=True, text=True, timeout=10, env=env,
            )
            calls = log.read_text().splitlines()
            self.assertIn("uv sync", calls)
            self.assertIn("npm install --no-save", calls)
            self.assertTrue(any(line.startswith("python3 ") and line.endswith("install_demo.py") for line in calls))
            self.assertFalse(any(line.startswith(("git ", "curl ", "uv pip ", "uv venv ")) for line in calls))
            self.assertFalse(any(line.startswith("nvidia-smi ") for line in calls))
            self.assertFalse((root / "engines" / "ComfyUI").exists())
            self.assertFalse((root / "engines" / "llama.cpp").exists())

    def test_rendering_setup_checks_gpu_before_any_install(self):
        for detected in ("unavailable", "empty", "nvidia"):
            with self.subTest(detected=detected), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                for name in ("scripts", "bin"):
                    (root / name).mkdir()
                shutil.copyfile(ROOT / "scripts" / "setup-backends.sh", root / "scripts" / "setup-backends.sh")
                (root / "scripts" / "node-env.sh").write_text("ensure_node() { return 0; }\n")
                llama = root / "engines" / "llama.cpp"
                llama.mkdir(parents=True)
                (llama / "llama-server").touch(mode=0o755)
                (llama / ".installed").write_text("b12359 cuda-13.5")
                for name in ("git", "uv", "curl", "python3", "nvidia-smi"):
                    executable = root / "bin" / name
                    body = 'echo "unexpected installation" >&2; exit 99\n'
                    if name == "nvidia-smi":
                        body = {"unavailable": "exit 1\n", "empty": "exit 0\n",
                                "nvidia": 'echo "NVIDIA test GPU"\n'}[detected]
                    elif name == "python3":
                        body = 'echo "demo-installed"\n'
                    executable.write_text("#!/usr/bin/env bash\n" + body)
                    executable.chmod(0o755)
                env = {**os.environ, "PATH": f"{root / 'bin'}:{os.environ['PATH']}"}
                result = subprocess.run(
                    ["bash", str(root / "scripts" / "setup-backends.sh"), "--skip-comfy", "--skip-app"],
                    capture_output=True, text=True, timeout=10, env=env,
                )
                if detected == "nvidia":
                    self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                    self.assertIn("already installed", result.stdout)
                else:
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn("--web-only", result.stderr)
                    self.assertIn("No CUDA packages were installed", result.stderr)
                    self.assertNotIn("demo-installed", result.stdout)


if __name__ == "__main__":
    unittest.main()
