import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "validate_gate6.py"


class ValidateGate6CliTests(unittest.TestCase):
    def test_validator_accepts_complete_gate6_package_from_any_directory(self):
        with tempfile.TemporaryDirectory() as directory:
            result = subprocess.run(
                [sys.executable, str(SCRIPT)],
                cwd=directory,
                capture_output=True,
                text=True,
                check=False,
            )
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertIn("Gate 6 validation passed", result.stdout)
        self.assertIn("gaps=3", result.stdout)


if __name__ == "__main__":
    unittest.main()
