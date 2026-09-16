import csv
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "backfill_zotero_keys.py"


class BackfillZoteroKeysTests(unittest.TestCase):
    def test_matches_doi_then_title_year_without_overwriting_existing_key(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            matrix = root / "literature-matrix.csv"
            with matrix.open("w", encoding="utf-8", newline="") as handle:
                writer = csv.DictWriter(
                    handle,
                    fieldnames=[
                        "paper_id", "zotero_item_key", "title", "authors",
                        "year", "doi", "screening_status",
                    ],
                )
                writer.writeheader()
                writer.writerows([
                    {
                        "paper_id": "P0001", "zotero_item_key": "", "title": "A Study",
                        "authors": "One, A.", "year": "2024", "doi": "https://doi.org/10.1/ABC",
                        "screening_status": "FULL_TEXT_INCLUDED",
                    },
                    {
                        "paper_id": "P0002", "zotero_item_key": "", "title": "Title-only Match!",
                        "authors": "Two, B.", "year": "2023", "doi": "",
                        "screening_status": "FULL_TEXT_INCLUDED",
                    },
                    {
                        "paper_id": "P0003", "zotero_item_key": "KEEPKEY1", "title": "Existing",
                        "authors": "Three, C.", "year": "2022", "doi": "10.3/existing",
                        "screening_status": "FULL_TEXT_INCLUDED",
                    },
                ])
            items = root / "items.json"
            items.write_text(json.dumps([
                {"key": "DOIKEY01", "data": {"title": "Different", "date": "2024", "DOI": "10.1/abc"}},
                {"key": "TITLEK01", "data": {"title": "Title only match", "date": "2023", "DOI": ""}},
                {"key": "NEWKEY03", "data": {"title": "Existing", "date": "2022", "DOI": "10.3/existing"}},
            ]), encoding="utf-8")

            result = subprocess.run(
                [sys.executable, str(SCRIPT), "--matrix", str(matrix), "--items-json", str(items)],
                capture_output=True,
                text=True,
                check=False,
            )

            self.assertEqual(0, result.returncode, result.stderr)
            with matrix.open(encoding="utf-8") as handle:
                rows = list(csv.DictReader(handle))
            self.assertEqual("DOIKEY01", rows[0]["zotero_item_key"])
            self.assertEqual("TITLEK01", rows[1]["zotero_item_key"])
            self.assertEqual("KEEPKEY1", rows[2]["zotero_item_key"])
            self.assertIn("matched=2", result.stdout)
            self.assertIn("preserved=1", result.stdout)


if __name__ == "__main__":
    unittest.main()
