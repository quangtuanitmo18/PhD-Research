import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "validate_gate7.py"


class ValidateGate7CliTests(unittest.TestCase):
    def test_validator_accepts_complete_gate7_package_from_any_directory(self):
        with tempfile.TemporaryDirectory() as directory:
            result = subprocess.run(
                [sys.executable, str(SCRIPT)],
                cwd=directory,
                capture_output=True,
                text=True,
                check=False,
            )
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertIn("Gate 7 validation passed", result.stdout)
        self.assertIn("full_text=145", result.stdout)
        self.assertIn("preprints=54", result.stdout)
        self.assertIn("pending_full_text=788", result.stdout)
        self.assertIn("pending_review=798", result.stdout)
        self.assertIn("not_retrieved=0", result.stdout)


if __name__ == "__main__":
    unittest.main()
