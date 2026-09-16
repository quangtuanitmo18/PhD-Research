import importlib.util
import unittest
from pathlib import Path


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "build_fulltext_screening_priority.py"


def load_module():
    spec = importlib.util.spec_from_file_location("build_fulltext_screening_priority", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def row(**overrides):
    value = {
        "cluster_id": "XDB-TEST",
        "title": "",
        "abstract": "",
        "mapped_rq": "RQ1",
        "source_databases": "arXiv",
        "proposed_decision": "TITLE_ABSTRACT_INCLUDE",
        "proposed_layer": "CORE_LLM",
        "reason_code": "DIRECT_LLM_SYSTEM_EVIDENCE",
        "doi": "",
        "url": "https://example.org",
    }
    value.update(overrides)
    return value


class FullTextPriorityTests(unittest.TestCase):
    def setUp(self):
        self.module = load_module()

    def test_direct_service_time_queueing_evidence_outranks_ambiguous_optimization(self):
        direct = row(
            cluster_id="DIRECT",
            title="Token-dependent service time and queueing delay in LLM serving",
            abstract="We measure TTFT under concurrent requests and validate a stochastic model.",
        )
        ambiguous = row(
            cluster_id="AMBIGUOUS",
            title="Efficient transformer inference optimization",
            abstract="We accelerate a kernel.",
            proposed_decision="PENDING_REVIEW",
            reason_code="AMBIGUOUS_SCOPE_OR_EVIDENCE",
        )

        ranked = self.module.rank_candidates([ambiguous, direct])

        self.assertEqual("DIRECT", ranked[0]["cluster_id"])
        self.assertGreater(int(ranked[0]["priority_score"]), int(ranked[1]["priority_score"]))

    def test_degradation_recovery_and_workflow_topics_receive_explicit_coverage_tags(self):
        candidate = row(
            title="Fail-slow recovery in multi-stage LLM workflows with bounded retry",
            abstract="We model availability and end-to-end deadline latency.",
            mapped_rq="RQ3;RQ4",
        )

        ranked = self.module.rank_candidates([candidate])

        self.assertEqual("DEGRADATION_RECOVERY;WORKFLOW_COMPOSITION", ranked[0]["priority_topics"])

    def test_already_decided_or_excluded_records_are_not_new_retrieval_candidates(self):
        rows = [
            row(cluster_id="DUP", proposed_decision="DUPLICATE"),
            row(cluster_id="EX", proposed_decision="TITLE_ABSTRACT_EXCLUDE"),
            row(cluster_id="FULL", proposed_decision="FULLTEXT_INCLUDE"),
            row(cluster_id="NEW"),
        ]

        ranked = self.module.rank_candidates(rows)

        self.assertEqual(["NEW"], [item["cluster_id"] for item in ranked])

    def test_equal_scores_have_deterministic_cluster_id_order(self):
        ranked = self.module.rank_candidates([
            row(cluster_id="XDB-B"),
            row(cluster_id="XDB-A"),
        ])

        self.assertEqual(["XDB-A", "XDB-B"], [item["cluster_id"] for item in ranked])

    def test_balanced_selection_reserves_requested_topic_coverage(self):
        ranked = [
            {"cluster_id": "Q1", "priority_topics": "QUEUEING_SCHEDULING"},
            {"cluster_id": "Q2", "priority_topics": "QUEUEING_SCHEDULING"},
            {"cluster_id": "Q3", "priority_topics": "QUEUEING_SCHEDULING"},
            {"cluster_id": "W1", "priority_topics": "WORKFLOW_COMPOSITION"},
            {"cluster_id": "R1", "priority_topics": "DEGRADATION_RECOVERY"},
        ]

        selected = self.module.select_balanced_shortlist(
            ranked,
            limit=3,
            minimums={"WORKFLOW_COMPOSITION": 1, "DEGRADATION_RECOVERY": 1},
        )

        self.assertEqual(["W1", "R1", "Q1"], [item["cluster_id"] for item in selected])

    def test_balanced_shortlist_has_contiguous_local_ranks_and_preserves_global_rank(self):
        ranked = [
            {"cluster_id": "Q1", "priority_topics": "QUEUEING_SCHEDULING", "global_rank": "1"},
            {"cluster_id": "W1", "priority_topics": "WORKFLOW_COMPOSITION", "global_rank": "9"},
        ]

        selected = self.module.select_balanced_shortlist(
            ranked,
            limit=2,
            minimums={"WORKFLOW_COMPOSITION": 1},
        )

        self.assertEqual(["1", "2"], [item["shortlist_rank"] for item in selected])
        self.assertEqual(["9", "1"], [item["global_rank"] for item in selected])


if __name__ == "__main__":
    unittest.main()
