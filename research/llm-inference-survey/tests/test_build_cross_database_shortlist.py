import csv
import importlib.util
import tempfile
import unittest
from pathlib import Path


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "build_cross_database_shortlist.py"


def load_module():
    spec = importlib.util.spec_from_file_location("cross_database_shortlist", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


class CrossDatabaseShortlistTests(unittest.TestCase):
    def setUp(self):
        self.module = load_module()

    def test_deduplicates_by_doi_then_normalized_title_and_preserves_provenance(self):
        rows = [
            {
                "source_database": "ACM Digital Library",
                "query_ids": "SF1-ACM-EN-001",
                "query_families": "SF1",
                "mapped_rq": "RQ1",
                "title": "Token-Dependent LLM Serving Latency",
                "authors": "A. Author",
                "year": "2025",
                "doi": "https://doi.org/10.1000/ABC.1",
                "url": "https://dl.acm.org/a",
                "abstract": "We measure token-dependent service time and tail latency.",
                "duplicate_paper_id": "",
            },
            {
                "source_database": "IEEE Xplore",
                "query_ids": "SF2-IEEE-EN-001",
                "query_families": "SF2",
                "mapped_rq": "RQ2",
                "title": "A publisher version with another title",
                "authors": "A. Author",
                "year": "2025",
                "doi": "10.1000/abc.1",
                "url": "https://ieeexplore.ieee.org/a",
                "abstract": "Queueing and scheduling for LLM inference.",
                "duplicate_paper_id": "",
            },
            {
                "source_database": "arXiv",
                "query_ids": "SF1-ARXIV-EN-001",
                "query_families": "SF1",
                "mapped_rq": "RQ1",
                "title": "Token dependent: LLM serving latency",
                "authors": "A. Author",
                "year": "2025",
                "doi": "",
                "url": "https://arxiv.org/abs/2501.00001",
                "abstract": "We measure latency.",
                "duplicate_paper_id": "",
            },
        ]

        clusters, ambiguous = self.module.deduplicate(rows)

        self.assertEqual(1, len(clusters))
        cluster = clusters[0]
        self.assertEqual(3, cluster["record_count"])
        self.assertEqual(
            "ACM Digital Library;IEEE Xplore;arXiv", cluster["source_databases"]
        )
        self.assertEqual("SF1;SF2", cluster["query_families"])
        self.assertEqual("RQ1;RQ2", cluster["mapped_rq"])
        self.assertIn("DOI", cluster["match_methods"])
        self.assertIn("NORMALIZED_TITLE", cluster["match_methods"])
        self.assertEqual([], ambiguous)

    def test_does_not_merge_similar_titles_without_compatible_author_and_year(self):
        rows = [
            {
                "source_database": "ACM Digital Library",
                "title": "Reliable LLM inference serving under failures",
                "authors": "Alice Smith",
                "year": "2025",
                "doi": "",
                "url": "https://example.org/a",
                "abstract": "",
                "duplicate_paper_id": "",
            },
            {
                "source_database": "IEEE Xplore",
                "title": "Reliable LLM inference serving under failure",
                "authors": "Bob Jones",
                "year": "2019",
                "doi": "",
                "url": "https://example.org/b",
                "abstract": "",
                "duplicate_paper_id": "",
            },
        ]

        clusters, ambiguous = self.module.deduplicate(rows)

        self.assertEqual(2, len(clusters))
        self.assertEqual(1, len(ambiguous))
        self.assertEqual("REVIEW_ONLY", ambiguous[0]["action"])

    def test_existing_matrix_duplicates_are_excluded_from_shortlist(self):
        clusters = [
            {
                "cluster_id": "XDB0001",
                "canonical_title": "LLM inference queueing and tail latency",
                "canonical_abstract": "A queueing model for token-dependent service time.",
                "canonical_year": "2025",
                "source_databases": "IEEE Xplore",
                "query_families": "SF1;SF2",
                "mapped_rq": "RQ1;RQ2",
                "duplicate_paper_ids": "P0001",
                "canonical_url": "https://example.org/known",
                "canonical_doi": "10.1000/known",
                "record_count": 1,
            },
            {
                "cluster_id": "XDB0002",
                "canonical_title": "LLM inference queueing and tail latency under load",
                "canonical_abstract": "We validate a stochastic service-time model and SLO attainment.",
                "canonical_year": "2026",
                "source_databases": "ACM Digital Library",
                "query_families": "SF1;SF2",
                "mapped_rq": "RQ1;RQ2",
                "duplicate_paper_ids": "",
                "canonical_url": "https://example.org/new",
                "canonical_doi": "10.1000/new",
                "record_count": 1,
            },
        ]

        ranked = self.module.rank_clusters(clusters)

        known = next(row for row in ranked if row["cluster_id"] == "XDB0001")
        novel = next(row for row in ranked if row["cluster_id"] == "XDB0002")
        self.assertEqual("KNOWN_CORPUS", known["screening_bucket"])
        self.assertEqual("CANDIDATE", novel["screening_bucket"])
        self.assertGreater(novel["relevance_score"], 0)
        self.assertIn("LLM inference/serving", novel["score_rationale"])

    def test_shortlist_is_limited_and_keeps_rq3_and_rq4_candidates(self):
        clusters = []
        for index in range(12):
            rq = "RQ3" if index == 10 else "RQ4" if index == 11 else "RQ1"
            topic = (
                "degradation recovery fail-slow reliability" if rq == "RQ3"
                else "workflow fork join bounded retry" if rq == "RQ4"
                else "service time latency tokens"
            )
            clusters.append({
                "cluster_id": f"XDB{index:04d}",
                "canonical_title": f"LLM inference {topic} study {index}",
                "canonical_abstract": "measurement stochastic model validation queueing",
                "canonical_year": "2025",
                "source_databases": "arXiv",
                "query_families": "SF3" if rq == "RQ3" else "SF5" if rq == "RQ4" else "SF1",
                "mapped_rq": rq,
                "duplicate_paper_ids": "",
                "canonical_url": f"https://example.org/{index}",
                "canonical_doi": "",
                "record_count": 1,
            })

        selected = self.module.build_shortlist(self.module.rank_clusters(clusters), limit=6)

        self.assertEqual(6, len(selected))
        self.assertIn("RQ3", {rq for row in selected for rq in row["mapped_rq"].split(";")})
        self.assertIn("RQ4", {rq for row in selected for rq in row["mapped_rq"].split(";")})
        self.assertTrue(all(row["review_decision"] == "" for row in selected))

    def test_abstract_keywords_do_not_promote_non_llm_system_paper(self):
        clusters = [
            {
                "cluster_id": "XDB1000",
                "canonical_title": "Distributionally Robust Decision-Focused Learning",
                "canonical_abstract": "Failure recovery, scheduling and stochastic queueing are discussed.",
                "canonical_year": "2026",
                "source_databases": "IEEE Xplore;arXiv",
                "query_families": "SF3",
                "mapped_rq": "RQ3",
                "duplicate_paper_ids": "",
                "canonical_url": "https://example.org/not-llm-serving",
                "canonical_doi": "",
                "record_count": 2,
            },
            {
                "cluster_id": "XDB1001",
                "canonical_title": "Stochastic Service-Time Modeling for LLM Inference",
                "canonical_abstract": "Validated under token-dependent workloads.",
                "canonical_year": "2026",
                "source_databases": "arXiv",
                "query_families": "SF1",
                "mapped_rq": "RQ1",
                "duplicate_paper_ids": "",
                "canonical_url": "https://example.org/llm-serving",
                "canonical_doi": "",
                "record_count": 1,
            },
        ]

        ranked = {row["cluster_id"]: row for row in self.module.rank_clusters(clusters)}

        self.assertEqual("LOWER_PRIORITY", ranked["XDB1000"]["screening_bucket"])
        self.assertEqual("CANDIDATE", ranked["XDB1001"]["screening_bucket"])
        self.assertGreater(
            ranked["XDB1001"]["relevance_score"], ranked["XDB1000"]["relevance_score"]
        )

    def test_training_recovery_and_output_reliability_are_not_system_candidates(self):
        clusters = [
            {
                "cluster_id": "XDB2000",
                "canonical_title": "From Detection to Recovery: Operational Analysis on LLM Pre-training",
                "canonical_abstract": "Failures in a 504 GPU training job.",
                "canonical_year": "2026", "source_databases": "arXiv",
                "query_families": "SF3", "mapped_rq": "RQ3",
                "duplicate_paper_ids": "", "canonical_url": "https://example.org/train",
                "canonical_doi": "", "record_count": 1,
            },
            {
                "cluster_id": "XDB2001",
                "canonical_title": "Evaluating Reliability Gaps in LLM Safety via Repeated Prompt Sampling",
                "canonical_abstract": "Output correctness and prompt robustness.",
                "canonical_year": "2026", "source_databases": "IEEE Xplore",
                "query_families": "SF3", "mapped_rq": "RQ3",
                "duplicate_paper_ids": "", "canonical_url": "https://example.org/output",
                "canonical_doi": "", "record_count": 1,
            },
            {
                "cluster_id": "XDB2002",
                "canonical_title": "Reliable LLM Inference with Hardware Fault Tolerance and Recovery",
                "canonical_abstract": "Measured service availability under transient faults.",
                "canonical_year": "2026", "source_databases": "IEEE Xplore",
                "query_families": "SF3", "mapped_rq": "RQ3",
                "duplicate_paper_ids": "", "canonical_url": "https://example.org/system",
                "canonical_doi": "", "record_count": 1,
            },
        ]

        ranked = {row["cluster_id"]: row for row in self.module.rank_clusters(clusters)}

        self.assertEqual("LOWER_PRIORITY", ranked["XDB2000"]["screening_bucket"])
        self.assertEqual("LOWER_PRIORITY", ranked["XDB2001"]["screening_bucket"])
        self.assertEqual("CANDIDATE", ranked["XDB2002"]["screening_bucket"])
        self.assertEqual("RQ3", ranked["XDB2002"]["suggested_rq"])

    def test_curated_selection_controls_order_focus_and_reason_without_deciding(self):
        ranked = [
            {
                "cluster_id": "XDB2", "canonical_title": "Second", "canonical_authors": "B",
                "canonical_year": "2026", "canonical_doi": "", "canonical_url": "u2",
                "source_databases": "arXiv", "query_families": "SF2", "mapped_rq": "RQ2",
                "suggested_rq": "RQ2", "relevance_score": 50, "score_rationale": "automatic",
                "screening_bucket": "CANDIDATE",
            },
            {
                "cluster_id": "XDB1", "canonical_title": "First", "canonical_authors": "A",
                "canonical_year": "2025", "canonical_doi": "", "canonical_url": "u1",
                "source_databases": "IEEE Xplore", "query_families": "SF1", "mapped_rq": "RQ1",
                "suggested_rq": "RQ1", "relevance_score": 30, "score_rationale": "automatic",
                "screening_bucket": "CANDIDATE",
            },
        ]
        selections = [
            {"cluster_id": "XDB1", "primary_rq": "RQ1", "selection_reason": "Service model"},
            {"cluster_id": "XDB2", "primary_rq": "RQ2", "selection_reason": "Queueing model"},
        ]

        shortlist = self.module.build_shortlist(ranked, limit=2, selections=selections)

        self.assertEqual(["XDB1", "XDB2"], [row["cluster_id"] for row in shortlist])
        self.assertEqual(["RQ1", "RQ2"], [row["primary_rq"] for row in shortlist])
        self.assertEqual("Service model", shortlist[0]["why_review"])
        self.assertTrue(all(row["review_decision"] == "" for row in shortlist))

    def test_manual_duplicate_overrides_merge_or_keep_fuzzy_pairs(self):
        rows = [
            {"source_database": "ACM", "title": "COMET practical LLM serving", "authors": "A Smith", "year": "2025", "url": "u1"},
            {"source_database": "arXiv", "title": "COMET partical LLM serving", "authors": "A Smith", "year": "2025", "url": "u2"},
            {"source_database": "IEEE", "title": "Queue repair algorithm analysis", "authors": "B Jones", "year": "2019", "url": "u3"},
            {"source_database": "IEEE", "title": "Queue repair algorithms algorithm analysis", "authors": "B Jones", "year": "2019", "url": "u4"},
        ]
        overrides = {
            frozenset(("u1", "u2")): "MERGE",
            frozenset(("u3", "u4")): "KEEP_SEPARATE",
        }

        clusters, ambiguous = self.module.deduplicate(rows, overrides=overrides)

        self.assertEqual(3, len(clusters))
        self.assertEqual([], ambiguous)
        comet = next(cluster for cluster in clusters if cluster["record_count"] == 2)
        self.assertIn("MANUAL_OVERRIDE", comet["match_methods"])

    def test_cluster_id_is_stable_when_an_unrelated_record_is_added(self):
        target = {
            "source_database": "arXiv", "title": "Stable LLM serving paper",
            "authors": "A Smith", "year": "2025", "doi": "10.1000/stable",
            "url": "https://example.org/stable",
        }
        extra = {
            "source_database": "ACM Digital Library", "title": "Earlier alphabetic paper",
            "authors": "B Jones", "year": "2024", "doi": "10.1000/extra",
            "url": "https://example.org/extra",
        }

        one, _ = self.module.deduplicate([target])
        two, _ = self.module.deduplicate([extra, target])
        target_after = next(row for row in two if row["canonical_doi"] == "10.1000/stable")

        self.assertEqual(one[0]["cluster_id"], target_after["cluster_id"])

    def test_reads_arxiv_year_from_identifier_when_export_year_is_blank(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "arxiv.csv"
            with path.open("w", encoding="utf-8", newline="") as handle:
                writer = csv.DictWriter(handle, fieldnames=[
                    "source_database", "title", "year", "url",
                ])
                writer.writeheader()
                writer.writerow({
                    "source_database": "arXiv", "title": "A paper", "year": "",
                    "url": "https://arxiv.org/abs/2603.16054",
                })

            rows = self.module.read_screening_files([path])

        self.assertEqual("2026", rows[0]["year"])


if __name__ == "__main__":
    unittest.main()
