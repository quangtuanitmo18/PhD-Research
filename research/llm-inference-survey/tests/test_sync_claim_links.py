import csv
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "sync_claim_links.py"


class SyncClaimLinksTests(unittest.TestCase):
    def test_links_are_appended_once(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            matrix = root / "matrix.csv"
            claims = root / "claims.csv"
            gaps = root / "gaps.csv"
            self._write(matrix, ["paper_id", "screening_status", "supported_claim_ids", "contradicted_claim_ids"], [{"paper_id": "P1", "screening_status": "FULL_TEXT_INCLUDED", "supported_claim_ids": "", "contradicted_claim_ids": ""}, {"paper_id": "P2", "screening_status": "FULL_TEXT_INCLUDED", "supported_claim_ids": "C-1", "contradicted_claim_ids": "C-GAP-1"}])
            self._write(claims, ["claim_id", "supporting_paper_ids", "contradicting_paper_ids"], [{"claim_id": "C-1", "supporting_paper_ids": "P1", "contradicting_paper_ids": ""}, {"claim_id": "C-GAP-1", "supporting_paper_ids": "", "contradicting_paper_ids": ""}])
            self._write(gaps, ["claim_id", "closest_prior_art_ids"], [{"claim_id": "C-GAP-1", "closest_prior_art_ids": "P1"}])
            command = [sys.executable, str(SCRIPT), "--matrix", str(matrix), "--claims", str(claims), "--gaps", str(gaps)]
            for _ in range(2):
                result = subprocess.run(command, capture_output=True, text=True, check=False)
                self.assertEqual(0, result.returncode, result.stderr)
            with claims.open(encoding="utf-8", newline="") as handle:
                rows = {row["claim_id"]: row for row in csv.DictReader(handle)}
            self.assertEqual("P1;P2", rows["C-1"]["supporting_paper_ids"])
            self.assertEqual("P2", rows["C-GAP-1"]["contradicting_paper_ids"])
            with matrix.open(encoding="utf-8", newline="") as handle:
                matrix_rows = {row["paper_id"]: row for row in csv.DictReader(handle)}
            self.assertEqual("C-1", matrix_rows["P1"]["supported_claim_ids"])
            self.assertEqual("C-GAP-1", matrix_rows["P2"]["contradicted_claim_ids"])

    @staticmethod
    def _write(path, fields, rows):
        with path.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=fields, lineterminator="\n")
            writer.writeheader()
            writer.writerows(rows)


if __name__ == "__main__":
    unittest.main()
