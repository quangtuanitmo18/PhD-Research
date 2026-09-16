import csv
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "apply_update_search.py"


class ApplyUpdateSearchTests(unittest.TestCase):
    def test_merge_is_idempotent_and_requires_matching_audit(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            matrix = root / "matrix.csv"
            additions = root / "additions.csv"
            audit = root / "audit.csv"
            self._write(matrix, ["paper_id", "doi", "title"], [{"paper_id": "P1", "doi": "10.1/a", "title": "A"}])
            self._write(additions, ["paper_id", "doi", "title"], [{"paper_id": "P2", "doi": "10.1/b", "title": "B"}])
            self._write(audit, ["paper_id"], [{"paper_id": "P2"}])
            command = [sys.executable, str(SCRIPT), "--matrix", str(matrix), "--additions", str(additions), "--audit", str(audit)]
            first = subprocess.run(command, capture_output=True, text=True, check=False)
            second = subprocess.run(command, capture_output=True, text=True, check=False)
            self.assertEqual(0, first.returncode, first.stderr)
            self.assertEqual(0, second.returncode, second.stderr)
            with matrix.open(encoding="utf-8", newline="") as handle:
                self.assertEqual(["P1", "P2"], [row["paper_id"] for row in csv.DictReader(handle)])

    @staticmethod
    def _write(path, fields, rows):
        with path.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=fields, lineterminator="\n")
            writer.writeheader()
            writer.writerows(rows)


if __name__ == "__main__":
    unittest.main()
