import csv
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "apply_retrieved_fulltexts.py"


class ApplyRetrievedFulltextsTests(unittest.TestCase):
    def test_updates_matrix_claims_gaps_and_manifest_idempotently(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            matrix = root / "matrix.csv"
            claims = root / "claims.csv"
            gaps = root / "gaps.csv"
            manifest = root / "manifest.csv"
            evidence = root / "evidence.csv"
            self._write(matrix, [
                "paper_id", "zotero_item_key", "bibtex_key", "full_text_verified",
                "evidence_strength", "screening_status", "exclusion_reason",
                "supported_claim_ids", "contradicted_claim_ids", "notes",
            ], [{
                "paper_id": "P1", "zotero_item_key": "", "bibtex_key": "",
                "full_text_verified": "NO", "evidence_strength": "U",
                "screening_status": "FULL_TEXT_EXCLUDED",
                "exclusion_reason": "FULL_TEXT_UNAVAILABLE",
                "supported_claim_ids": "", "contradicted_claim_ids": "", "notes": "old",
            }])
            self._write(claims, [
                "claim_id", "supporting_paper_ids", "contradicting_paper_ids"
            ], [
                {"claim_id": "C1", "supporting_paper_ids": "", "contradicting_paper_ids": ""},
                {"claim_id": "C-GAP-1", "supporting_paper_ids": "", "contradicting_paper_ids": ""},
            ])
            self._write(gaps, ["gap_id", "claim_id", "closest_prior_art_ids"], [{
                "gap_id": "G1", "claim_id": "C-GAP-1", "closest_prior_art_ids": "P0"
            }])
            self._write(manifest, [
                "paper_id", "retrieval_status", "pdf_path", "full_text_verified", "notes"
            ], [{
                "paper_id": "P1", "retrieval_status": "DOWNLOADED_PENDING_EVIDENCE_CHECK",
                "pdf_path": "paper.pdf", "full_text_verified": "FALSE", "notes": "waiting",
            }])
            self._write(evidence, [
                "paper_id", "zotero_item_key", "bibtex_key", "full_text_verified",
                "screening_decision", "evidence_strength", "supported_claim_ids",
                "contradicted_claim_ids", "gap_impact", "notes",
            ], [{
                "paper_id": "P1", "zotero_item_key": "ITEMKEY1", "bibtex_key": "key1",
                "full_text_verified": "YES", "screening_decision": "FULL_TEXT_INCLUDED",
                "evidence_strength": "B", "supported_claim_ids": "C1",
                "contradicted_claim_ids": "C-GAP-1", "gap_impact": "NARROWS",
                "notes": "checked",
            }])
            command = [
                sys.executable, str(SCRIPT), "--matrix", str(matrix), "--claims", str(claims),
                "--gaps", str(gaps), "--manifest", str(manifest), "--evidence", str(evidence),
            ]

            first = subprocess.run(command, capture_output=True, text=True, check=False)
            second = subprocess.run(command, capture_output=True, text=True, check=False)

            self.assertEqual(0, first.returncode, first.stderr)
            self.assertEqual(0, second.returncode, second.stderr)
            row = self._read(matrix)[0]
            self.assertEqual("ITEMKEY1", row["zotero_item_key"])
            self.assertEqual("FULL_TEXT_INCLUDED", row["screening_status"])
            self.assertEqual("", row["exclusion_reason"])
            self.assertEqual("C1", row["supported_claim_ids"])
            self.assertEqual("C-GAP-1", row["contradicted_claim_ids"])
            self.assertEqual(1, row["notes"].count("FULLTEXT_RETRIEVAL_20260908="))
            claim_rows = {row["claim_id"]: row for row in self._read(claims)}
            self.assertEqual("P1", claim_rows["C1"]["supporting_paper_ids"])
            self.assertEqual("P1", claim_rows["C-GAP-1"]["contradicting_paper_ids"])
            self.assertEqual("P0;P1", self._read(gaps)[0]["closest_prior_art_ids"])
            manifest_row = self._read(manifest)[0]
            self.assertEqual("VERIFIED_INCLUDED", manifest_row["retrieval_status"])
            self.assertEqual("TRUE", manifest_row["full_text_verified"])

    def test_verified_exclusion_replaces_stale_exclusion_reason(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            matrix = root / "matrix.csv"
            claims = root / "claims.csv"
            gaps = root / "gaps.csv"
            manifest = root / "manifest.csv"
            evidence = root / "evidence.csv"
            self._write(matrix, [
                "paper_id", "zotero_item_key", "bibtex_key", "full_text_verified",
                "evidence_strength", "screening_status", "exclusion_reason",
                "supported_claim_ids", "contradicted_claim_ids", "notes",
            ], [{
                "paper_id": "P2", "zotero_item_key": "", "bibtex_key": "",
                "full_text_verified": "NO", "evidence_strength": "U",
                "screening_status": "FULL_TEXT_EXCLUDED",
                "exclusion_reason": "FULL_TEXT_UNAVAILABLE",
                "supported_claim_ids": "", "contradicted_claim_ids": "", "notes": "old",
            }])
            self._write(claims, [
                "claim_id", "supporting_paper_ids", "contradicting_paper_ids"
            ], [])
            self._write(gaps, ["gap_id", "claim_id", "closest_prior_art_ids"], [])
            self._write(manifest, [
                "paper_id", "retrieval_status", "pdf_path", "full_text_verified", "notes"
            ], [{
                "paper_id": "P2", "retrieval_status": "DOWNLOADED_PENDING_EVIDENCE_CHECK",
                "pdf_path": "paper.pdf", "full_text_verified": "FALSE", "notes": "waiting",
            }])
            self._write(evidence, [
                "paper_id", "zotero_item_key", "bibtex_key", "full_text_verified",
                "screening_decision", "exclusion_reason", "evidence_strength",
                "supported_claim_ids", "contradicted_claim_ids", "gap_impact", "notes",
            ], [{
                "paper_id": "P2", "zotero_item_key": "", "bibtex_key": "",
                "full_text_verified": "YES", "screening_decision": "FULL_TEXT_EXCLUDED",
                "exclusion_reason": "REDUNDANT_FOUNDATIONAL_MODEL",
                "evidence_strength": "C", "supported_claim_ids": "",
                "contradicted_claim_ids": "", "gap_impact": "NO_CHANGE",
                "notes": "checked and excluded",
            }])

            result = subprocess.run([
                sys.executable, str(SCRIPT), "--matrix", str(matrix), "--claims", str(claims),
                "--gaps", str(gaps), "--manifest", str(manifest), "--evidence", str(evidence),
                "--marker-date", "20260909",
            ], capture_output=True, text=True, check=False)

            self.assertEqual(0, result.returncode, result.stderr)
            row = self._read(matrix)[0]
            self.assertEqual("FULL_TEXT_EXCLUDED", row["screening_status"])
            self.assertEqual("REDUNDANT_FOUNDATIONAL_MODEL", row["exclusion_reason"])
            self.assertEqual("YES", row["full_text_verified"])
            self.assertIn("FULLTEXT_RETRIEVAL_20260909=", row["notes"])
            manifest_row = self._read(manifest)[0]
            self.assertEqual("VERIFIED_EXCLUDED", manifest_row["retrieval_status"])
            self.assertEqual("TRUE", manifest_row["full_text_verified"])

    @staticmethod
    def _write(path: Path, fields: list[str], rows: list[dict[str, str]]) -> None:
        with path.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=fields, lineterminator="\n")
            writer.writeheader()
            writer.writerows(rows)

    @staticmethod
    def _read(path: Path) -> list[dict[str, str]]:
        with path.open(encoding="utf-8", newline="") as handle:
            return list(csv.DictReader(handle))


if __name__ == "__main__":
    unittest.main()
