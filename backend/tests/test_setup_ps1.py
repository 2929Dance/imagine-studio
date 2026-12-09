import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]


@unittest.skipUnless(os.name == "nt", "requires Windows PowerShell")
class SetupPowerShellWrapperTest(unittest.TestCase):
    def test_forwards_setup_flags_to_shared_python(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "scripts").mkdir()
            launcher = root / "scripts" / "setup-backends.ps1"
            shutil.copyfile(ROOT / "scripts" / "setup-backends.ps1", launcher)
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
& $Launcher -WebOnly -Update -Verify -SkipApp
""", encoding="utf8")
            result = subprocess.run(
                ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(harness), str(launcher)],
                check=True, capture_output=True, text=True, timeout=20,
            )
            args = json.loads(result.stdout)
            self.assertEqual(args[:6], ["run", "--no-project", "--python", "3.12", "--offline", "python"])
            self.assertTrue(args[6].endswith("setup_backends.py"))
            self.assertTrue({"--web-only", "--update", "--verify", "--skip-app"} <= set(args))


if __name__ == "__main__":
    unittest.main()
