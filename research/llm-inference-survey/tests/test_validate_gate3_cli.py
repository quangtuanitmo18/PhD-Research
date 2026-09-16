import subprocess
import sys
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "validate_gate3.py"


class ValidateGate3CliTests(unittest.TestCase):
    def test_approved_gate3_invariants_survive_later_gate_extensions(self):
        result = subprocess.run(
            [sys.executable, str(SCRIPT)],
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=False,
        )

        self.assertEqual(0, result.returncode, result.stdout + result.stderr)
        self.assertIn("Gate 3 validation passed", result.stdout)


if __name__ == "__main__":
    unittest.main()
