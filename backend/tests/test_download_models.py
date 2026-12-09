import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]


class DownloadModelsWrapperTest(unittest.TestCase):
    @unittest.skipUnless(os.name == "posix", "requires Bash")
    def test_linux_wrapper_forwards_profile(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "bin").mkdir()
            (root / "scripts").mkdir()
            shutil.copyfile(ROOT / "scripts" / "download-models.sh", root / "scripts" / "download-models.sh")
            tool = root / "backend" / "tools" / "download_models.py"
            tool.parent.mkdir(parents=True)
            tool.touch()
            calls = root / "calls"
            uv = root / "bin" / "uv"
            uv.write_text(
                '#!/usr/bin/env bash\n'
                'if [ "$1" = python ] && [ "$2" = install ]; then exit 0; fi\n'
                'printf "%s\\n" "$*" > "$CALLS"\n'
            )
            uv.chmod(0o755)
            env = {**os.environ, "PATH": f"{root / 'bin'}:{os.environ['PATH']}", "CALLS": str(calls)}
            subprocess.run(["bash", str(root / "scripts" / "download-models.sh"), "nsfw"],
                           check=True, env=env, capture_output=True, text=True, timeout=10)
            self.assertEqual(
                calls.read_text().strip(),
                f"run --project {root / 'backend'} --python 3.12 python {tool} nsfw",
            )

    @unittest.skipUnless(os.name == "nt", "requires Windows PowerShell")
    def test_windows_wrapper_forwards_profile(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "scripts").mkdir()
            launcher = root / "scripts" / "download-models.ps1"
            shutil.copyfile(ROOT / "scripts" / "download-models.ps1", launcher)
            harness = root / "test.ps1"
            harness.write_text(r"""
param($Launcher)
function uv {
    if ($args[0] -eq 'python' -and $args[1] -eq 'install') {
        $global:LASTEXITCODE = 0
        return
    }
    ConvertTo-Json -Compress @($args) | Set-Content $env:CALLS
    $global:LASTEXITCODE = 0
}
& $Launcher nsfw
""", encoding="utf8")
            calls = root / "calls"
            subprocess.run(
                ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(harness), str(launcher)],
                check=True, capture_output=True, text=True, timeout=10, env={**os.environ, "CALLS": str(calls)},
            )
            args = calls.read_text().strip()
            self.assertIn('"run"', args)
            self.assertIn('"--python"', args)
            self.assertIn('"3.12"', args)
            self.assertTrue(args.endswith('"nsfw"]'))


if __name__ == "__main__":
    unittest.main()
