import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]


@unittest.skipUnless(os.name == "nt", "requires Windows PowerShell")
class LauncherEntryTest(unittest.TestCase):
    def test_batch_terminal_actions_run_in_foreground_and_preserve_exit_code(self):
        with tempfile.TemporaryDirectory(prefix="studio entry ") as tmp:
            root = Path(tmp)
            (root / "scripts").mkdir()
            for name in ("start.bat", "scripts/start.bat"):
                shutil.copyfile(ROOT / name, root / name)
            (root / "powershell.cmd").write_text("@echo off\necho %*\nexit /b 7\n")
            for action in ("-Start", "-Stop", "-Restart", "-Cancel", "-NoBrowser"):
                with self.subTest(action=action):
                    result = subprocess.run(
                        ["cmd", "/d", "/c", str(root / "start.bat"), "-Mode", "render", action],
                        cwd=root, capture_output=True, text=True, timeout=10,
                    )
                    self.assertEqual(result.returncode, 7, result.stdout + result.stderr)
                    self.assertIn("-Mode render " + action, result.stdout)
                    self.assertNotIn("-WindowStyle Hidden", result.stdout)

    def test_powershell_entry_forwards_options_to_shared_controller(self):
        with tempfile.TemporaryDirectory(prefix="studio entry ") as tmp:
            root = Path(tmp)
            (root / "scripts").mkdir()
            shutil.copyfile(ROOT / "scripts" / "start.ps1", root / "scripts" / "start.ps1")
            harness = root / "test.ps1"
            harness.write_text(r"""
param($Launcher)
function uv {
    if ($args[0] -eq 'python' -and $args[1] -eq 'install') {
        $global:LASTEXITCODE = 0
        return
    }
    ConvertTo-Json -Compress @($args)
    $global:LASTEXITCODE = 0
}
& $Launcher -Mode render -RenderHost 0.0.0.0 -Model 'a model.gguf' -NoBrowser -Restart
""")
            result = subprocess.run(
                ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(harness),
                 str(root / "scripts" / "start.ps1")],
                check=True, capture_output=True, text=True, timeout=20,
            )
            self.assertEqual(json.loads(result.stdout), [
                "run", "--no-project", "--python", "3.12", "--offline", "python",
                str(root / "scripts" / "launcher.py"),
                "--mode", "render", "--render-host", "0.0.0.0", "--model", "a model.gguf",
                "--no-browser", "--restart",
            ])

    def test_rendering_shortcut_is_forwarded_to_python_for_defaults(self):
        with tempfile.TemporaryDirectory() as tmp:
            harness = Path(tmp) / "test.ps1"
            harness.write_text(r"""
param($Launcher, $HostOverride)
function uv {
    if ($args[0] -eq 'python' -and $args[1] -eq 'install') {
        $global:LASTEXITCODE = 0
        return
    }
    ConvertTo-Json -Compress @($args)
    $global:LASTEXITCODE = 0
}
$options = @{ RenderingOnly = $true; NoBrowser = $true }
if ($HostOverride) { $options.RenderHost = $HostOverride }
& $Launcher @options
""")
            for override in ("", "192.0.2.10"):
                with self.subTest(host=override):
                    result = subprocess.run(
                        ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(harness),
                         str(ROOT / "scripts" / "start.ps1"), override],
                        check=True, capture_output=True, text=True, timeout=20,
                    )
                    args = json.loads(result.stdout)
                    self.assertIn("--rendering-only", args)
                    if override:
                        self.assertEqual(args[args.index("--render-host") + 1], override)
                    else:
                        self.assertNotIn("--render-host", args)
                        self.assertNotIn("--mode", args)


if __name__ == "__main__":
    unittest.main()
