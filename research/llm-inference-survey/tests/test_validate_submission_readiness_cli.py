import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "validate_submission_readiness.py"


class ValidateSubmissionReadinessCliTests(unittest.TestCase):
    def test_validator_accepts_audited_priority_batch_from_any_directory(self):
        with tempfile.TemporaryDirectory() as directory:
            result = subprocess.run(
                [sys.executable, str(SCRIPT)],
                cwd=directory,
                capture_output=True,
                text=True,
                check=False,
            )
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertIn("Submission-readiness validation passed", result.stdout)
        self.assertIn("submission_evidence=62", result.stdout)
        self.assertIn("update_evidence=15", result.stdout)
        self.assertIn("snowball_evidence=3", result.stdout)
        self.assertIn("retrieved_evidence=12", result.stdout)
        self.assertIn("full_text=145", result.stdout)
        self.assertIn("full_text_excluded=15", result.stdout)
        self.assertIn("not_retrieved=0", result.stdout)
        self.assertIn("pending_full_text=788", result.stdout)


if __name__ == "__main__":
    unittest.main()
