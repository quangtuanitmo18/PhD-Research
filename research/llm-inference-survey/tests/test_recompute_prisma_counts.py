import csv
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "recompute_prisma_counts.py"


class RecomputePrismaCountsTests(unittest.TestCase):
    def test_derives_counts_from_search_log_and_matrix(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            log = root / "search.csv"
            matrix = root / "matrix.csv"
            output = root / "prisma.json"
            self._write(log, ["search_status", "records_exported"], [
                {"search_status": "RUN", "records_exported": "5"},
                {"search_status": "FAILED", "records_exported": "0"},
            ])
            self._write(matrix, [
                "paper_id", "screening_status", "full_text_verified", "exclusion_reason"
            ], [
                {"paper_id": "P1", "screening_status": "TITLE_ABSTRACT_EXCLUDED", "full_text_verified": "NO", "exclusion_reason": ""},
                {"paper_id": "P0", "screening_status": "TITLE_ABSTRACT_INCLUDED", "full_text_verified": "NO", "exclusion_reason": ""},
                {"paper_id": "P2", "screening_status": "FULL_TEXT_INCLUDED", "full_text_verified": "YES", "exclusion_reason": ""},
                {"paper_id": "P3", "screening_status": "FULL_TEXT_EXCLUDED", "full_text_verified": "YES", "exclusion_reason": "OUT_OF_SCOPE"},
                {"paper_id": "P4", "screening_status": "FULL_TEXT_EXCLUDED", "full_text_verified": "NO", "exclusion_reason": "FULL_TEXT_UNAVAILABLE"},
                {"paper_id": "M1", "screening_status": "METHOD_REFERENCE_OUTSIDE_CORPUS", "full_text_verified": "YES", "exclusion_reason": ""},
            ])

            result = subprocess.run([
                sys.executable, str(SCRIPT), "--search-log", str(log), "--matrix", str(matrix),
                "--output", str(output), "--search-date", "2026-09-08",
            ], capture_output=True, text=True, check=False)

            self.assertEqual(0, result.returncode, result.stderr)
            counts = json.loads(output.read_text(encoding="utf-8"))
            self.assertEqual(2, counts["logged_search_routes"])
            self.assertEqual(1, counts["completed_search_routes"])
            self.assertEqual(5, counts["records_exported_raw"])
            self.assertEqual(5, counts["records_after_deduplication"])
            self.assertEqual(0, counts["duplicates_removed"])
            self.assertEqual(4, counts["reports_sought_for_retrieval"])
            self.assertEqual(1, counts["reports_awaiting_retrieval"])
            self.assertEqual(1, counts["reports_not_retrieved"])
            self.assertEqual(2, counts["full_text_assessed"])
            self.assertEqual(1, counts["full_text_included"])
            self.assertEqual(1, counts["full_text_excluded"])

    @staticmethod
    def _write(path: Path, fields: list[str], rows: list[dict[str, str]]) -> None:
        with path.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=fields, lineterminator="\n")
            writer.writeheader()
            writer.writerows(rows)


if __name__ == "__main__":
    unittest.main()
