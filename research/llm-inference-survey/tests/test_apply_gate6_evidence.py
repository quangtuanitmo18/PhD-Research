import csv
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "apply_gate6_evidence.py"


class ApplyGate6EvidenceCliTests(unittest.TestCase):
    def test_cli_merges_new_records_and_applies_evidence_idempotently(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            matrix_path = root / "matrix.csv"
            additions_path = root / "additions.csv"
            evidence_path = root / "evidence.csv"
            fieldnames = [
                "paper_id", "bibtex_key", "doi", "title",
                "full_text_verified", "screening_status", "notes",
            ]
            self._write_rows(
                matrix_path,
                fieldnames,
                [{
                    "paper_id": "P0001",
                    "doi": "10.1/existing",
                    "title": "Existing",
                    "screening_status": "TITLE_ABSTRACT_INCLUDED",
                }],
            )
            self._write_rows(
                additions_path,
                fieldnames,
                [{
                    "paper_id": "P0002",
                    "doi": "10.1/new",
                    "title": "New",
                    "screening_status": "TITLE_ABSTRACT_INCLUDED",
                }],
            )
            self._write_rows(
                evidence_path,
                [
                    "paper_id", "bibtex_key", "full_text_verified",
                    "screening_status", "notes",
                ],
                [{
                    "paper_id": "P0002",
                    "bibtex_key": "new2026",
                    "full_text_verified": "YES",
                    "screening_status": "FULL_TEXT_INCLUDED",
                    "notes": "official full text checked",
                }],
            )

            command = [
                sys.executable,
                str(SCRIPT),
                "--matrix", str(matrix_path),
                "--additions", str(additions_path),
                "--evidence", str(evidence_path),
            ]
            first = subprocess.run(command, capture_output=True, text=True, check=False)
            second = subprocess.run(command, capture_output=True, text=True, check=False)

            self.assertEqual(0, first.returncode, first.stderr)
            self.assertEqual(0, second.returncode, second.stderr)
            with matrix_path.open(encoding="utf-8", newline="") as handle:
                rows = list(csv.DictReader(handle))
            self.assertEqual(["P0001", "P0002"], [row["paper_id"] for row in rows])
            self.assertEqual("new2026", rows[1]["bibtex_key"])
            self.assertEqual("YES", rows[1]["full_text_verified"])
            self.assertEqual("FULL_TEXT_INCLUDED", rows[1]["screening_status"])
            self.assertEqual(1, rows[1]["notes"].count("FULLTEXT_GATE6="))

    @staticmethod
    def _write_rows(path, fieldnames, rows):
        with path.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=fieldnames, lineterminator="\n")
            writer.writeheader()
            writer.writerows(rows)


if __name__ == "__main__":
    unittest.main()
