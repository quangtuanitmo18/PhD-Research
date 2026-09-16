import importlib.util
import csv
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "apply_gate4_evidence.py"
SPEC = importlib.util.spec_from_file_location("apply_gate4_evidence", SCRIPT)
MODULE = importlib.util.module_from_spec(SPEC)
assert SPEC and SPEC.loader
sys.modules[SPEC.name] = MODULE
SPEC.loader.exec_module(MODULE)


class MergeNewRecordsTests(unittest.TestCase):
    def test_module_imports_when_project_root_is_not_working_directory(self):
        loader = (
            "import importlib.util; "
            f"p={str(SCRIPT)!r}; "
            "s=importlib.util.spec_from_file_location('isolated_gate4', p); "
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

    def test_adds_new_record_once(self):
        matrix = [{"paper_id": "P0001", "doi": "10.1/existing", "title": "Existing"}]
        additions = [{"paper_id": "P0002", "doi": "10.1/new", "title": "New"}]

        first = MODULE.merge_new_records(matrix, additions)
        second = MODULE.merge_new_records(first, additions)

        self.assertEqual(["P0001", "P0002"], [row["paper_id"] for row in second])

    def test_rejects_conflicting_existing_paper_id(self):
        matrix = [{"paper_id": "P0001", "doi": "10.1/existing", "title": "Existing"}]
        additions = [{"paper_id": "P0001", "doi": "10.1/different", "title": "Different"}]

        with self.assertRaisesRegex(ValueError, "conflicting existing paper_id"):
            MODULE.merge_new_records(matrix, additions)

    def test_rejects_duplicate_doi_under_different_paper_id(self):
        matrix = [{"paper_id": "P0001", "doi": "10.1/existing", "title": "Existing"}]
        additions = [{"paper_id": "P0002", "doi": "HTTPS://DOI.ORG/10.1/EXISTING", "title": "New"}]

        with self.assertRaisesRegex(ValueError, "duplicate DOI"):
            MODULE.merge_new_records(matrix, additions)

    def test_applies_gate4_evidence_to_new_record_on_disk(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            matrix_path = root / "matrix.csv"
            additions_path = root / "additions.csv"
            evidence_path = root / "evidence.csv"
            fieldnames = ["paper_id", "doi", "title", "screening_status", "notes"]
            self._write_rows(
                matrix_path,
                fieldnames,
                [{"paper_id": "P0001", "doi": "10.1/existing", "title": "Existing"}],
            )
            self._write_rows(
                additions_path,
                fieldnames,
                [{"paper_id": "P0002", "doi": "10.1/new", "title": "New"}],
            )
            self._write_rows(
                evidence_path,
                ["paper_id", "screening_status", "notes"],
                [{
                    "paper_id": "P0002",
                    "screening_status": "FULL_TEXT_INCLUDED",
                    "notes": "official full text checked",
                }],
            )

            added, evidenced = MODULE.apply_gate4(
                matrix_path,
                additions_path,
                evidence_path,
            )

            with matrix_path.open(encoding="utf-8", newline="") as handle:
                rows = list(csv.DictReader(handle))
            self.assertEqual((1, 1), (added, evidenced))
            self.assertEqual("FULL_TEXT_INCLUDED", rows[1]["screening_status"])
            self.assertEqual(
                "FULLTEXT_GATE4=official full text checked",
                rows[1]["notes"],
            )

    @staticmethod
    def _write_rows(path, fieldnames, rows):
        with path.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=fieldnames, lineterminator="\n")
            writer.writeheader()
            writer.writerows(rows)


if __name__ == "__main__":
    unittest.main()
