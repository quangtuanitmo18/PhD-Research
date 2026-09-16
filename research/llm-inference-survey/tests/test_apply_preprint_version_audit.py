import csv
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "apply_preprint_version_audit.py"


class ApplyPreprintVersionAuditTests(unittest.TestCase):
    def test_promotes_matrix_evidence_and_bibliography(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            audit = root / "audit.csv"
            matrix = root / "matrix.csv"
            evidence = root / "evidence.csv"
            bib = root / "references.bib"
            self._write(
                audit,
                ["paper_id", "bibtex_key", "title", "published_year", "official_venue", "doi", "official_url", "metadata_action", "evidence_note"],
                [{"paper_id": "P0001", "bibtex_key": "example", "title": "Example", "published_year": "2026", "official_venue": "Example Conference", "doi": "10.1/example", "official_url": "https://doi.org/10.1/example", "metadata_action": "UPGRADE_TO_PROCEEDINGS", "evidence_note": "official record checked"}],
            )
            self._write(
                matrix,
                ["paper_id", "title", "year", "venue", "doi", "url", "peer_review_status", "version_status"],
                [{"paper_id": "P0001", "title": "Example", "year": "2025", "doi": "10.48550/arXiv.1", "url": "https://arxiv.org/abs/1", "peer_review_status": "PREPRINT", "version_status": "PREPRINT_ONLY"}],
            )
            self._write(
                evidence,
                ["paper_id", "title_override", "year_override", "venue_override", "doi_override", "url_override", "peer_review_status_override", "version_status_override", "notes"],
                [{"paper_id": "P0001", "notes": "full text checked"}],
            )
            bib.write_text("@article{example,\n  title        = {Example},\n  year         = {2025},\n  doi          = {10.48550/arXiv.1},\n  url          = {https://arxiv.org/abs/1}\n}\n", encoding="utf-8")

            result = subprocess.run(
                [sys.executable, str(SCRIPT), "--audit", str(audit), "--matrix", str(matrix), "--evidence", str(evidence), "--bib", str(bib)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(0, result.returncode, result.stderr)
            with matrix.open(encoding="utf-8", newline="") as handle:
                matrix_row = next(csv.DictReader(handle))
            self.assertEqual("PRIMARY_PUBLISHED", matrix_row["version_status"])
            self.assertEqual("10.1/example", matrix_row["doi"])
            with evidence.open(encoding="utf-8", newline="") as handle:
                evidence_row = next(csv.DictReader(handle))
            self.assertEqual("PEER_REVIEWED", evidence_row["peer_review_status_override"])
            bib_text = bib.read_text(encoding="utf-8")
            self.assertIn("@inproceedings{example", bib_text)
            self.assertIn("booktitle    = {Example Conference}", bib_text)
            self.assertNotIn("10.48550/arXiv.1", bib_text)

    @staticmethod
    def _write(path, fields, rows):
        with path.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=fields, lineterminator="\n")
            writer.writeheader()
            writer.writerows(rows)


if __name__ == "__main__":
    unittest.main()
