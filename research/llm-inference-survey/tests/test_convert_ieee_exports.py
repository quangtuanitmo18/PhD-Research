import csv
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "convert_ieee_exports.py"


class ConvertIEEEExportsTests(unittest.TestCase):
    def test_converts_routes_without_deduplicating_raw_route_records(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            first = root / "sf1.csv"
            second = root / "sf2.csv"
            output = root / "ieee.json"
            fields = [
                "Document Title", "Authors", "Publication Title", "Publication Year",
                "Abstract", "DOI", "PDF Link",
            ]
            for path, title, doi in (
                (first, "Token-dependent LLM service", "https://doi.org/10.1/ABC"),
                (second, "Token-dependent LLM service", "10.1/abc"),
            ):
                with path.open("w", encoding="utf-8", newline="") as handle:
                    writer = csv.DictWriter(handle, fieldnames=fields)
                    writer.writeheader()
                    writer.writerow({
                        "Document Title": title,
                        "Authors": "A. Author; B. Author",
                        "Publication Title": "Proceedings",
                        "Publication Year": "2025",
                        "Abstract": "Measured latency.",
                        "DOI": doi,
                        "PDF Link": "https://ieeexplore.ieee.org/document/1",
                    })

            result = subprocess.run([
                sys.executable, str(SCRIPT),
                "--route", "SF1-IEEE-EN-001", "SF1", "RQ1", str(first),
                "--route", "SF2-IEEE-EN-001", "SF2", "RQ2", str(second),
                "--output", str(output),
            ], capture_output=True, text=True, check=False)

            self.assertEqual(0, result.returncode, result.stderr)
            payload = json.loads(output.read_text(encoding="utf-8"))
            self.assertEqual("IEEE Xplore", payload["database"])
            self.assertEqual(2, len(payload["records"]))
            self.assertEqual("SF1-IEEE-EN-001", payload["records"][0]["query_id"])
            self.assertEqual("RQ2", payload["records"][1]["mapped_rq"])
            self.assertEqual("10.1/abc", payload["records"][0]["doi"])
            self.assertEqual("https://doi.org/10.1/abc", payload["records"][0]["url"])
            self.assertIn("route_records=2", result.stdout)
            self.assertIn("unique_records=1", result.stdout)


if __name__ == "__main__":
    unittest.main()
