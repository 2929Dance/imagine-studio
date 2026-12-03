import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]


@unittest.skipUnless(os.name == "nt", "requires Windows PowerShell")
class PowerShellLauncherTest(unittest.TestCase):
    def test_render_batch_wrapper_forwards_options(self):
        with tempfile.TemporaryDirectory(prefix="render launcher ") as tmp:
            root = Path(tmp)
            shutil.copyfile(ROOT / "start-render.bat", root / "start-render.bat")
            (root / "start.bat").write_text("@echo off\necho %*\n", encoding="ascii")
            result = subprocess.run(
                ["cmd", "/d", "/c", str(root / "start-render.bat"), "-RenderHost", "192.0.2.10"],
                check=True, capture_output=True, text=True, timeout=10,
            )
            self.assertEqual(result.stdout.strip(), "-Mode render -RenderHost 192.0.2.10")

    def test_modes_scope_start_and_stop(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "scripts").mkdir()
            launcher = root / "scripts" / "start.ps1"
            shutil.copyfile(ROOT / "scripts" / "start.ps1", launcher)
            for mode, ports in (("all", [8080, 8188, 8000, 5173]),
                                ("render", [8080, 8188]), ("web", [8000, 5173])):
                for stop in (False, True):
                    with self.subTest(mode=mode, stop=stop):
                        command = r"""
param($Launcher, $Mode, $Stopping)
$global:ports = @()
$global:actions = @()
function Get-NetTCPConnection {
    param($State, $LocalPort, $ErrorAction)
    $global:ports += $LocalPort
    if ($Stopping -eq 'yes') { [pscustomobject]@{ OwningProcess = $LocalPort } }
}
function Start-Process {
    param($FilePath, $ArgumentList, $WorkingDirectory, $WindowStyle, [switch]$PassThru,
          $RedirectStandardOutput, $RedirectStandardError)
    $global:actions += @{ exe = $FilePath; args = @($ArgumentList) }
    [pscustomobject]@{ Id = 123 }
}
function Stop-Process {
    param($Id, [switch]$Force)
    $global:actions += $Id
}
& $Launcher -Mode $Mode -RenderHost '192.0.2.10' -Daemon -Stop:($Stopping -eq 'yes') | Out-Null
ConvertTo-Json -Depth 5 -Compress @{ ports = @($global:ports); actions = @($global:actions) }
"""
                        harness = root / "test.ps1"
                        harness.write_text(command, encoding="utf8")
                        result = subprocess.run(
                            ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(harness),
                             str(launcher), mode, "yes" if stop else "no"],
                            check=True, capture_output=True, text=True, timeout=20,
                        )
                        data = json.loads(result.stdout.strip().splitlines()[-1])
                        self.assertEqual(data["ports"], ports)
                        self.assertEqual(len(data["actions"]), len(ports))
                        if stop:
                            self.assertEqual(data["actions"], ports)
                        else:
                            for port, action in zip(ports, data["actions"]):
                                if port in (8080, 8188):
                                    flag = "--host" if port == 8080 else "--listen"
                                    args = action["args"]
                                    self.assertEqual(args[args.index(flag) + 1], "192.0.2.10")
                                elif port == 5173:
                                    args = action["args"]
                                    self.assertEqual(args[args.index("--host") + 1], "127.0.0.1")


if __name__ == "__main__":
    unittest.main()
