import importlib.util
import unittest
from pathlib import Path


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "apply_approved_cross_database_screening.py"


def load_module():
    spec = importlib.util.spec_from_file_location("apply_approved_screening", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


class ApprovedScreeningTests(unittest.TestCase):
    def setUp(self):
        self.module = load_module()

    def test_source_decisions_are_propagated_without_resolving_pending_records(self):
        masters = {
            "C1": {"proposed_decision": "TITLE_ABSTRACT_INCLUDE", "reason_code": "DIRECT"},
            "C2": {"proposed_decision": "TITLE_ABSTRACT_EXCLUDE", "reason_code": "TRAINING_ONLY"},
            "C3": {"proposed_decision": "PENDING_REVIEW", "reason_code": "AMBIGUOUS"},
            "C4": {"proposed_decision": "DUPLICATE", "reason_code": "EXISTING_CORPUS_MATCH"},
        }
        rows = [
            {"title": "Included", "doi": "10.1/a", "duplicate_paper_id": "", "final_decision": "", "exclusion_reason": "", "reviewer_notes": ""},
            {"title": "Excluded", "doi": "10.1/b", "duplicate_paper_id": "", "final_decision": "", "exclusion_reason": "", "reviewer_notes": ""},
            {"title": "Pending", "doi": "10.1/c", "duplicate_paper_id": "", "final_decision": "", "exclusion_reason": "", "reviewer_notes": ""},
            {"title": "Duplicate", "doi": "10.1/d", "duplicate_paper_id": "P0001", "final_decision": "", "exclusion_reason": "", "reviewer_notes": ""},
        ]
        identities = {
            self.module.identity_key(row): cluster
            for row, cluster in zip(rows, ("C1", "C2", "C3", "C4"))
        }

        updated = self.module.propagate_source_rows(rows, identities, masters, "2026-09-14")

        self.assertEqual("TITLE_ABSTRACT_INCLUDE", updated[0]["final_decision"])
        self.assertEqual("TITLE_ABSTRACT_EXCLUDE", updated[1]["final_decision"])
        self.assertEqual("TRAINING_ONLY", updated[1]["exclusion_reason"])
        self.assertEqual("", updated[2]["final_decision"])
        self.assertIn("PENDING_REVIEW", updated[2]["reviewer_notes"])
        self.assertEqual("", updated[3]["final_decision"])
        self.assertEqual("P0001", updated[3]["duplicate_paper_id"])
        repeated = self.module.propagate_source_rows(updated, identities, masters, "2026-09-14")
        self.assertEqual(updated, repeated)

    def test_new_matrix_rows_are_append_only_and_idempotent(self):
        fields = [
            "paper_id", "title", "authors", "year", "doi", "url", "source_database",
            "search_query_id", "search_date", "peer_review_status", "version_status",
            "evidence_layer", "full_text_verified", "evidence_strength", "main_contribution",
            "limitations", "relevance_rq", "relevance_paper", "screening_status",
            "exclusion_reason", "notes",
        ]
        existing = [{field: "" for field in fields}]
        existing[0].update({"paper_id": "P0408", "title": "Old", "screening_status": "FULL_TEXT_INCLUDED"})
        masters = [
            {
                "cluster_id": "C-NEW", "title": "New", "authors": "A", "year": "2026",
                "doi": "10.1/new", "url": "https://doi.org/10.1/new", "source_databases": "arXiv",
                "query_ids": "SF1-ARXIV-EN-001", "query_families": "SF1", "mapped_rq": "RQ1",
                "duplicate_paper_ids": "", "proposed_decision": "TITLE_ABSTRACT_INCLUDE",
                "proposed_layer": "CORE_LLM", "reason_code": "DIRECT", "decision_basis": "TITLE_ABSTRACT",
            },
            {
                "cluster_id": "C-DUP", "title": "Old", "duplicate_paper_ids": "P0408",
                "proposed_decision": "DUPLICATE",
            },
        ]

        once, mapping = self.module.append_matrix_rows(existing, fields, masters, {}, "2026-09-14")
        twice, mapping2 = self.module.append_matrix_rows(once, fields, masters, {}, "2026-09-14")

        self.assertEqual(2, len(once))
        self.assertEqual(2, len(twice))
        self.assertEqual("P0409", mapping["C-NEW"])
        self.assertEqual("P0409", mapping2["C-NEW"])
        self.assertEqual("TITLE_ABSTRACT_INCLUDED", once[-1]["screening_status"])
        self.assertIn("CROSS_DATABASE_CLUSTER=C-NEW", once[-1]["notes"])

    def test_fulltext_review_overrides_title_abstract_status(self):
        fields = [
            "paper_id", "title", "authors", "year", "doi", "url", "source_database",
            "search_query_id", "search_date", "peer_review_status", "version_status",
            "evidence_layer", "full_text_verified", "evidence_strength", "main_contribution",
            "limitations", "relevance_rq", "relevance_paper", "screening_status",
            "exclusion_reason", "notes",
        ]
        master = [{
            "cluster_id": "C-FT", "title": "Reviewed", "authors": "A", "year": "2026",
            "doi": "", "url": "https://arxiv.org/abs/1", "source_databases": "arXiv",
            "query_ids": "SF2-ARXIV-EN-001", "query_families": "SF2", "mapped_rq": "RQ2",
            "duplicate_paper_ids": "", "proposed_decision": "FULLTEXT_INCLUDE",
            "proposed_layer": "SUPPORTING", "reason_code": "FULLTEXT_REVIEWED_SUPPORTING",
            "decision_basis": "FULLTEXT",
        }]
        reviews = {"C-FT": {
            "publication_status": "PREPRINT", "new_shortlist_role": "SUPPORTING",
            "evidence_contribution": "Measured latency", "important_limitation": "Single GPU",
            "primary_rq": "RQ2",
        }}

        rows, _ = self.module.append_matrix_rows([], fields, master, reviews, "2026-09-14")

        self.assertEqual("FULL_TEXT_INCLUDED", rows[0]["screening_status"])
        self.assertEqual("YES", rows[0]["full_text_verified"])
        self.assertEqual("B", rows[0]["evidence_strength"])
        self.assertEqual("Measured latency", rows[0]["main_contribution"])

    def test_retrieval_manifest_adds_shortlist_only_once(self):
        existing = [{"paper_id": "P1", "title": "Old", "retrieval_status": "VERIFIED_INCLUDED"}]
        shortlist = [
            {"cluster_id": "C1", "priority_band": "P1", "title": "A", "doi": "10.1/a", "url": "https://doi.org/10.1/a"},
            {"cluster_id": "C2", "priority_band": "P2", "title": "B", "doi": "", "url": "https://arxiv.org/abs/1234.5"},
        ]
        paper_ids = {"C1": "P2", "C2": "P3"}

        once = self.module.append_retrieval_requests(existing, shortlist, paper_ids)
        twice = self.module.append_retrieval_requests(once, shortlist, paper_ids)

        self.assertEqual(3, len(once))
        self.assertEqual(3, len(twice))
        self.assertEqual("PENDING_RETRIEVAL", once[-1]["retrieval_status"])
        self.assertEqual("https://arxiv.org/pdf/1234.5", once[-1]["open_access_url"])


if __name__ == "__main__":
    unittest.main()
