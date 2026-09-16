import csv
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "prepare_database_screening.py"


class PrepareDatabaseScreeningTests(unittest.TestCase):
    def test_deduplicates_routes_without_making_screening_decisions(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            raw = root / "raw.json"
            matrix = root / "matrix.csv"
            output = root / "screening.csv"
            raw.write_text(json.dumps({"database": "Example", "records": [
                {"query_id": "S1", "query_family": "SF1", "mapped_rq": "RQ1",
                 "title": "LLM serving latency", "authors": "A", "year": "2025",
                 "url": "https://example.org/a"},
                {"query_id": "S2", "query_family": "SF2", "mapped_rq": "RQ2",
                 "title": "LLM serving latency", "authors": "A", "year": "2025",
                 "url": "https://example.org/a"},
                {"query_id": "S2", "query_family": "SF2", "mapped_rq": "RQ2",
                 "title": "Queue in a random environment", "authors": "B", "year": "2010",
                 "url": "https://example.org/b"},
            ]}), encoding="utf-8")
            with matrix.open("w", encoding="utf-8", newline="") as handle:
                writer = csv.DictWriter(handle, fieldnames=["paper_id", "title"])
                writer.writeheader()
                writer.writerow({"paper_id": "P1", "title": "LLM Serving Latency"})

            result = subprocess.run([
                sys.executable, str(SCRIPT), "--raw", str(raw), "--matrix", str(matrix),
                "--output", str(output),
            ], capture_output=True, text=True, check=False)

            self.assertEqual(0, result.returncode, result.stderr)
            with output.open(encoding="utf-8", newline="") as handle:
                rows = list(csv.DictReader(handle))
            self.assertEqual(2, len(rows))
            self.assertEqual("P1", rows[0]["duplicate_paper_id"])
            self.assertEqual("S1;S2", rows[0]["query_ids"])
            self.assertEqual("", rows[0]["final_decision"])
            self.assertEqual("", rows[1]["final_decision"])
            self.assertIn("unique_candidates=2", result.stdout)

    def test_matches_existing_record_by_normalized_doi_and_normalizes_web_metadata(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            raw = root / "raw.json"
            matrix = root / "matrix.csv"
            output = root / "screening.csv"
            raw.write_text(json.dumps({"database": "Example", "records": [
                {"query_id": "SF2-DB-EN-001", "query_family": "SF2", "mapped_rq": "RQ2",
                 "title": "A newly\n punctuated title", "authors": ["A. Author", "B. Author"],
                 "publication_date": "March 2025", "doi": "https://doi.org/10.1000/ABC.1",
                 "url": "https://example.org/a", "abstract": "Measured queueing latency."},
            ]}), encoding="utf-8")
            with matrix.open("w", encoding="utf-8", newline="") as handle:
                writer = csv.DictWriter(handle, fieldnames=["paper_id", "title", "doi"])
                writer.writeheader()
                writer.writerow({"paper_id": "P9", "title": "Different preprint title",
                                 "doi": "10.1000/abc.1"})

            result = subprocess.run([
                sys.executable, str(SCRIPT), "--raw", str(raw), "--matrix", str(matrix),
                "--output", str(output),
            ], capture_output=True, text=True, check=False)

            self.assertEqual(0, result.returncode, result.stderr)
            with output.open(encoding="utf-8", newline="") as handle:
                row = next(csv.DictReader(handle))
            self.assertEqual("P9", row["duplicate_paper_id"])
            self.assertEqual("A newly punctuated title", row["title"])
            self.assertEqual("10.1000/abc.1", row["doi"])
            self.assertEqual("A. Author; B. Author", row["authors"])
            self.assertEqual("2025", row["year"])
            self.assertEqual("Measured queueing latency.", row["abstract"])


if __name__ == "__main__":
    unittest.main()
