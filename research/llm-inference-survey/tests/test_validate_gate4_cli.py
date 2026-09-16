import subprocess
import sys
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "validate_gate4.py"


class ValidateGate4CliTests(unittest.TestCase):
    def test_current_gate4_package_passes_validation(self):
        result = subprocess.run(
            [sys.executable, str(SCRIPT)],
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=False,
        )

        self.assertEqual(0, result.returncode, result.stdout + result.stderr)
        self.assertIn("Gate 4 validation passed", result.stdout)


if __name__ == "__main__":
    unittest.main()
