import csv
import importlib.util
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "apply_gate5_evidence.py"
SPEC = importlib.util.spec_from_file_location("apply_gate5_evidence", SCRIPT)
MODULE = importlib.util.module_from_spec(SPEC)
assert SPEC and SPEC.loader
sys.modules[SPEC.name] = MODULE
SPEC.loader.exec_module(MODULE)


class ApplyGate5EvidenceTests(unittest.TestCase):
    def test_module_imports_outside_project_directory(self):
        loader = (
            "import importlib.util; "
            f"p={str(SCRIPT)!r}; "
            "s=importlib.util.spec_from_file_location('isolated_gate5', p); "
            "m=importlib.util.module_from_spec(s); "
            "s.loader.exec_module(m)"
        )
        with tempfile.TemporaryDirectory() as directory:
            result = subprocess.run(
                [sys.executable, "-c", loader],
                cwd=directory,
                capture_output=True,
                text=True,
                check=False,
            )
        self.assertEqual(0, result.returncode, result.stderr)

    def test_applies_gate5_evidence_idempotently(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            matrix_path = root / "matrix.csv"
            evidence_path = root / "evidence.csv"
            self._write_rows(
                matrix_path,
                ["paper_id", "bibtex_key", "full_text_verified", "screening_status", "notes"],
                [{"paper_id": "P0001", "screening_status": "TITLE_ABSTRACT_INCLUDED"}],
            )
            self._write_rows(
                evidence_path,
                ["paper_id", "bibtex_key", "full_text_verified", "screening_status", "notes"],
                [{
                    "paper_id": "P0001",
                    "bibtex_key": "example2026",
                    "full_text_verified": "YES",
                    "screening_status": "FULL_TEXT_INCLUDED",
                    "notes": "official full text checked",
                }],
            )

            self.assertEqual(1, MODULE.apply_gate5(matrix_path, evidence_path))
            self.assertEqual(1, MODULE.apply_gate5(matrix_path, evidence_path))

            with matrix_path.open(encoding="utf-8", newline="") as handle:
                row = next(csv.DictReader(handle))
            self.assertEqual("example2026", row["bibtex_key"])
            self.assertEqual("YES", row["full_text_verified"])
            self.assertEqual("FULL_TEXT_INCLUDED", row["screening_status"])
            self.assertEqual(1, row["notes"].count("FULLTEXT_GATE5="))

    @staticmethod
    def _write_rows(path, fieldnames, rows):
        with path.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=fieldnames, lineterminator="\n")
            writer.writeheader()
            writer.writerows(rows)


if __name__ == "__main__":
    unittest.main()
