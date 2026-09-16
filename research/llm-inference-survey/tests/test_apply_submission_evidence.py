import csv
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "apply_submission_evidence.py"


class ApplySubmissionEvidenceTests(unittest.TestCase):
    def test_maps_screening_decision_and_preserves_one_audit_note(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            matrix_path = root / "matrix.csv"
            evidence_path = root / "evidence.csv"
            self._write_rows(
                matrix_path,
                ["paper_id", "authors", "year", "full_text_verified", "screening_status", "exclusion_reason", "notes"],
                [{"paper_id": "P0001", "authors": "Preliminary Author", "year": "2024", "screening_status": "FULL_TEXT_EXCLUDED", "exclusion_reason": "FULL_TEXT_UNAVAILABLE"}],
            )
            self._write_rows(
                evidence_path,
                ["paper_id", "authors_override", "year_override", "full_text_verified", "screening_decision", "notes"],
                [{
                    "paper_id": "P0001",
                    "authors_override": "Verified Author",
                    "year_override": "2025",
                    "full_text_verified": "YES",
                    "screening_decision": "FULL_TEXT_INCLUDED",
                    "notes": "official full text checked",
                }],
            )

            command = [
                sys.executable,
                str(SCRIPT),
                "--matrix", str(matrix_path),
                "--evidence", str(evidence_path),
            ]
            first = subprocess.run(command, capture_output=True, text=True, check=False)
            second = subprocess.run(command, capture_output=True, text=True, check=False)
            self.assertEqual(0, first.returncode, first.stderr)
            self.assertEqual(0, second.returncode, second.stderr)

            with matrix_path.open(encoding="utf-8", newline="") as handle:
                row = next(csv.DictReader(handle))
            self.assertEqual("YES", row["full_text_verified"])
            self.assertEqual("Verified Author", row["authors"])
            self.assertEqual("2025", row["year"])
            self.assertEqual("FULL_TEXT_INCLUDED", row["screening_status"])
            self.assertEqual("", row["exclusion_reason"])
            self.assertEqual(1, row["notes"].count("FULLTEXT_SUBMISSION="))

    @staticmethod
    def _write_rows(path, fieldnames, rows):
        with path.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=fieldnames, lineterminator="\n")
            writer.writeheader()
            writer.writerows(rows)


if __name__ == "__main__":
    unittest.main()
