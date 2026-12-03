import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]


@unittest.skipUnless(os.name == "nt", "requires Windows PowerShell")
class WebSetupTest(unittest.TestCase):
    def test_web_only_installs_app_without_rendering_or_verification(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name in ("scripts", "backend", "frontend"):
                (root / name).mkdir()
            launcher = root / "scripts" / "setup-backends.ps1"
            shutil.copyfile(ROOT / "scripts" / "setup-backends.ps1", launcher)
            harness = root / "test.ps1"
            harness.write_text(r"""
param($Launcher)
$global:calls = @()
function uv {
    $global:calls += @{ exe = 'uv'; args = @($args); dir = (Get-Location).Path }
    $global:LASTEXITCODE = 0
}
function npm {
    $global:calls += @{ exe = 'npm'; args = @($args); dir = (Get-Location).Path }
    $global:LASTEXITCODE = 0
}
function node {}
function git { throw 'web-only setup must not use git' }
function Invoke-WebRequest { throw 'web-only setup must not download engines' }
function Invoke-RestMethod { throw 'web-only setup must not fetch releases or verify ComfyUI' }
function Start-Process { throw 'web-only setup must not launch ComfyUI' }
& $Launcher -WebOnly -Update -Verify
ConvertTo-Json -Depth 5 -Compress @($global:calls)
""", encoding="utf8")
            result = subprocess.run(
                ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(harness), str(launcher)],
                check=True, capture_output=True, text=True, timeout=20,
            )
            calls = json.loads(result.stdout.strip().splitlines()[-1])
            self.assertEqual(len(calls), 3)
            self.assertEqual(calls[0]["args"][:4], ["run", "--no-project", "--offline", "python"])
            self.assertTrue(calls[0]["args"][-1].endswith("install_demo.py"))
            self.assertEqual((calls[1]["exe"], calls[1]["args"], calls[1]["dir"]),
                             ("uv", ["sync"], str(root / "backend")))
            self.assertEqual((calls[2]["exe"], calls[2]["args"], calls[2]["dir"]),
                             ("npm", ["install", "--no-save"], str(root / "frontend")))
            self.assertFalse((root / "engines" / "ComfyUI").exists())
            self.assertFalse((root / "engines" / "llama.cpp").exists())


if __name__ == "__main__":
    unittest.main()
