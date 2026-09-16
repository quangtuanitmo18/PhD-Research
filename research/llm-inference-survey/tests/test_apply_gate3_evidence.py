import importlib.util
import sys
import tempfile
import unittest
from pathlib import Path


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "apply_gate3_evidence.py"
SPEC = importlib.util.spec_from_file_location("apply_gate3_evidence", SCRIPT)
MODULE = importlib.util.module_from_spec(SPEC)
assert SPEC and SPEC.loader
sys.modules[SPEC.name] = MODULE
SPEC.loader.exec_module(MODULE)


class ApplyEvidenceTests(unittest.TestCase):
    def test_applies_nonempty_fields_and_appends_audit_note(self):
        matrix = [{"paper_id": "P0001", "bibtex_key": "", "notes": "existing"}]
        evidence = [{
            "paper_id": "P0001",
            "bibtex_key": "key2026",
            "doi_override": "",
            "notes": "checked sections 1-3",
        }]

        result = MODULE.apply_evidence(matrix, evidence)

        self.assertEqual("key2026", result[0]["bibtex_key"])
        self.assertEqual("existing; FULLTEXT_GATE3=checked sections 1-3", result[0]["notes"])

    def test_rejects_unknown_paper_id(self):
        with self.assertRaisesRegex(ValueError, "unknown paper_id"):
            MODULE.apply_evidence([], [{"paper_id": "P9999", "notes": "checked"}])

    def test_is_idempotent_when_audit_note_contains_semicolons(self):
        matrix = [{"paper_id": "P0001", "notes": "existing"}]
        evidence = [{"paper_id": "P0001", "notes": "checked; pages 1-3"}]

        first = MODULE.apply_evidence(matrix, evidence)
        second = MODULE.apply_evidence(first, evidence)

        self.assertEqual(
            "existing; FULLTEXT_GATE3=checked; pages 1-3",
            second[0]["notes"],
        )

    def test_uses_configurable_audit_tag(self):
        matrix = [{"paper_id": "P0001", "notes": "existing"}]
        evidence = [{"paper_id": "P0001", "notes": "checked for Gate 4"}]

        result = MODULE.apply_evidence(matrix, evidence, audit_tag="FULLTEXT_GATE4")

        self.assertEqual(
            "existing; FULLTEXT_GATE4=checked for Gate 4",
            result[0]["notes"],
        )

    def test_rejects_csv_rows_with_more_values_than_header(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "bad.csv"
            path.write_text("paper_id,notes\nP0001,checked,unexpected\n", encoding="utf-8")

            with self.assertRaisesRegex(ValueError, "malformed CSV row"):
                MODULE.read_csv(path)


if __name__ == "__main__":
    unittest.main()
