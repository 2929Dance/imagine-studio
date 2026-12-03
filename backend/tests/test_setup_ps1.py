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
function nvidia-smi { throw 'web-only setup must not probe NVIDIA hardware' }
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

    def test_rendering_setup_checks_gpu_before_any_install(self):
        for detected in ("unavailable", "empty", "nvidia"):
            with self.subTest(detected=detected), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                (root / "scripts").mkdir()
                launcher = root / "scripts" / "setup-backends.ps1"
                shutil.copyfile(ROOT / "scripts" / "setup-backends.ps1", launcher)
                llama = root / "engines" / "llama.cpp"
                llama.mkdir(parents=True)
                (llama / "llama-server.exe").touch()
                (llama / ".installed").write_text("b12359 cuda-13.5")
                harness = root / "test.ps1"
                harness.write_text(r"""
param($Launcher, $Detected)
$ErrorActionPreference = 'Stop'
function nvidia-smi {
    if ($Detected -eq 'unavailable') { $global:LASTEXITCODE = 1; return }
    $global:LASTEXITCODE = 0
    if ($Detected -eq 'nvidia') { 'NVIDIA test GPU' }
}
function git { throw 'unexpected git invocation' }
function uv {
    if ($args[0] -ne 'run') { throw 'unexpected dependency install' }
    $global:LASTEXITCODE = 0
    'demo-installed'
}
function Invoke-WebRequest { throw 'unexpected download' }
try {
    & $Launcher -SkipComfy
} catch {
    Write-Output $_.Exception.Message
    exit 1
}
""", encoding="utf8")
                result = subprocess.run(
                    ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(harness),
                     str(launcher), detected],
                    capture_output=True, text=True, timeout=20,
                )
                if detected == "nvidia":
                    self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                    self.assertIn("already installed", result.stdout)
                else:
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn("-WebOnly", result.stdout)
                    self.assertIn("No CUDA packages were installed", result.stdout)
                    self.assertNotIn("demo-installed", result.stdout)


if __name__ == "__main__":
    unittest.main()
