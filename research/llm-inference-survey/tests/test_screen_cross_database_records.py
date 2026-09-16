import importlib.util
import unittest
from pathlib import Path


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "screen_cross_database_records.py"


def load_module():
    spec = importlib.util.spec_from_file_location("screen_cross_database_records", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def cluster(**overrides):
    row = {
        "cluster_id": "XDB-TEST",
        "canonical_title": "",
        "canonical_abstract": "",
        "canonical_year": "2025",
        "canonical_doi": "",
        "canonical_url": "https://example.org/paper",
        "canonical_authors": "A. Author",
        "source_databases": "IEEE Xplore",
        "query_ids": "SF1-IEEE-EN-001",
        "query_families": "SF1",
        "mapped_rq": "RQ1",
        "record_count": "1",
        "duplicate_paper_ids": "",
    }
    row.update(overrides)
    return row


class ScreeningProposalTests(unittest.TestCase):
    def setUp(self):
        self.module = load_module()

    def test_direct_llm_serving_measurement_is_sent_to_full_text_review(self):
        row = cluster(
            canonical_title="Token-dependent latency of LLM inference serving",
            canonical_abstract=(
                "We measure request latency, TTFT and throughput under continuous batching "
                "on an A100 GPU and validate a stochastic service-time model."
            ),
        )

        result = self.module.propose_screening(row)

        self.assertEqual("TITLE_ABSTRACT_INCLUDE", result["proposed_decision"])
        self.assertEqual("CORE_LLM", result["proposed_layer"])
        self.assertEqual("DIRECT_LLM_SYSTEM_EVIDENCE", result["reason_code"])
        self.assertEqual("HIGH", result["confidence"])

    def test_transferable_queueing_method_is_kept_as_foundational(self):
        row = cluster(
            canonical_title="Semi-Markov queue with server breakdown and repair",
            canonical_abstract=(
                "We derive the stationary response-time distribution for a queue in a random "
                "environment and validate it by discrete-event simulation."
            ),
            query_families="SF4;SF6",
            mapped_rq="RQ3",
        )

        result = self.module.propose_screening(row)

        self.assertEqual("TITLE_ABSTRACT_INCLUDE", result["proposed_decision"])
        self.assertEqual("FOUNDATIONAL", result["proposed_layer"])
        self.assertEqual("TRANSFERABLE_FOUNDATIONAL_METHOD", result["reason_code"])

    def test_training_only_and_output_correctness_are_excluded_with_distinct_reasons(self):
        training = cluster(
            canonical_title="Failure recovery for large language model pre-training",
            canonical_abstract="We recover failed distributed training jobs on 512 GPUs.",
        )
        output = cluster(
            canonical_title="Reliability of LLM answers under hallucination",
            canonical_abstract="We evaluate factuality, truthfulness and semantic robustness.",
        )

        training_result = self.module.propose_screening(training)
        output_result = self.module.propose_screening(output)

        self.assertEqual("TITLE_ABSTRACT_EXCLUDE", training_result["proposed_decision"])
        self.assertEqual("TRAINING_ONLY", training_result["reason_code"])
        self.assertEqual("TITLE_ABSTRACT_EXCLUDE", output_result["proposed_decision"])
        self.assertEqual("OUTPUT_RELIABILITY_NOT_SYSTEM_RELIABILITY", output_result["reason_code"])

    def test_missing_abstract_is_not_automatically_excluded(self):
        row = cluster(canonical_title="Adaptive inference architecture", canonical_abstract="")

        result = self.module.propose_screening(row)

        self.assertEqual("PENDING_REVIEW", result["proposed_decision"])
        self.assertEqual("INSUFFICIENT_ABSTRACT", result["reason_code"])
        self.assertEqual("YES", result["requires_human_review"])

    def test_llm_capability_or_quality_study_is_not_promoted_by_system_words_in_abstract(self):
        row = cluster(
            canonical_title="Do Emergent Abilities Exist in Quantized Large Language Models: An Empirical Study",
            canonical_abstract=(
                "We evaluate model accuracy and benchmark latency as part of an analysis of "
                "emergent reasoning capabilities."
            ),
        )

        result = self.module.propose_screening(row)

        self.assertEqual("TITLE_ABSTRACT_EXCLUDE", result["proposed_decision"])
        self.assertEqual("LLM_WITHOUT_SYSTEM_SCOPE", result["reason_code"])

    def test_generic_title_is_not_promoted_only_because_abstract_mentions_llm_serving(self):
        row = cluster(
            canonical_title="Research on layer group optimization using branch and bound",
            canonical_abstract=(
                "The method can be used in LLM inference serving and we evaluate performance "
                "on a compiler benchmark."
            ),
        )

        result = self.module.propose_screening(row)

        self.assertEqual("TITLE_ABSTRACT_EXCLUDE", result["proposed_decision"])
        self.assertEqual("NO_DIRECT_TITLE_SCOPE", result["reason_code"])

    def test_direct_llm_serving_title_without_method_evidence_remains_pending(self):
        row = cluster(
            canonical_title="LLM serving under dynamic workloads",
            canonical_abstract="This paper discusses challenges and opportunities.",
        )

        result = self.module.propose_screening(row)

        self.assertEqual("PENDING_REVIEW", result["proposed_decision"])
        self.assertEqual("DIRECT_SCOPE_BUT_WEAK_EVIDENCE", result["reason_code"])

    def test_direct_llm_serving_subject_with_measurement_evidence_is_retained(self):
        row = cluster(
            canonical_title="Energy Optimization for Serverless LLM Inference on Shared GPUs",
            canonical_abstract=(
                "We evaluate several policies in experiments and report energy savings."
            ),
        )

        result = self.module.propose_screening(row)

        self.assertEqual("TITLE_ABSTRACT_INCLUDE", result["proposed_decision"])
        self.assertEqual("DIRECT_LLM_SYSTEM_CANDIDATE", result["reason_code"])

    def test_inference_time_alignment_is_not_mistaken_for_serving_subject(self):
        row = cluster(
            canonical_title="Preference-Guided Inference-Time Alignment for LLM Post-Training",
            canonical_abstract=(
                "We evaluate preference accuracy and alignment quality on reasoning benchmarks."
            ),
        )

        result = self.module.propose_screening(row)

        self.assertNotEqual("DIRECT_LLM_SYSTEM_CANDIDATE", result["reason_code"])

    def test_membership_inference_attack_is_not_treated_as_serving_inference(self):
        row = cluster(
            canonical_title="Semantic Membership Inference Attack against Large Language Models",
            canonical_abstract="We measure attack accuracy, privacy leakage, and adversarial success rate.",
        )

        result = self.module.propose_screening(row)

        self.assertEqual("TITLE_ABSTRACT_EXCLUDE", result["proposed_decision"])
        self.assertEqual("SECURITY_INFERENCE_NOT_SERVING", result["reason_code"])

    def test_low_level_inference_optimization_without_service_behavior_is_excluded(self):
        row = cluster(
            canonical_title="FlattenQuant: Efficient LLM Inference with Per-Tensor Quantization",
            canonical_abstract=(
                "We evaluate perplexity and single-model kernel speedup on transformer benchmarks."
            ),
        )

        result = self.module.propose_screening(row)

        self.assertEqual("TITLE_ABSTRACT_EXCLUDE", result["proposed_decision"])
        self.assertEqual("LOW_LEVEL_OPTIMIZATION_NO_SERVICE_MODEL", result["reason_code"])

    def test_direct_multi_request_serving_system_remains_included(self):
        row = cluster(
            canonical_title="SLO-aware scheduling for multi-request LLM inference serving",
            canonical_abstract=(
                "We evaluate queueing delay, TTFT and goodput under bursty arrival traces and "
                "continuous batching on an A100 GPU."
            ),
        )

        result = self.module.propose_screening(row)

        self.assertEqual("TITLE_ABSTRACT_INCLUDE", result["proposed_decision"])
        self.assertEqual("DIRECT_LLM_SYSTEM_EVIDENCE", result["reason_code"])

    def test_domain_repair_model_without_queueing_title_is_not_foundational(self):
        row = cluster(
            canonical_title="Modeling the repair process of a power distribution system",
            canonical_abstract=(
                "A stochastic model and simulation represent repair and recovery in an electrical grid."
            ),
            query_families="SF6",
            mapped_rq="RQ3",
        )

        result = self.module.propose_screening(row)

        self.assertEqual("TITLE_ABSTRACT_EXCLUDE", result["proposed_decision"])
        self.assertEqual("NO_DIRECT_TITLE_SCOPE", result["reason_code"])

    def test_llm_generated_scheduling_code_is_not_llm_serving(self):
        row = cluster(
            canonical_title="Deployment-Oriented Evaluation of LLM-Generated Optimization Code for Parallel-Machine Scheduling",
            canonical_abstract=(
                "We evaluate locally served models that generate scheduling programs and report "
                "their validity, compatibility, and execution latency."
            ),
        )

        result = self.module.propose_screening(row)

        self.assertEqual("TITLE_ABSTRACT_EXCLUDE", result["proposed_decision"])
        self.assertEqual("LLM_USED_AS_TOOL_NOT_SERVED_SYSTEM", result["reason_code"])

    def test_llm_based_scheduler_for_hpc_jobs_is_not_llm_serving(self):
        row = cluster(
            canonical_title="Evaluating LLM-Based Reasoning for Multiobjective HPC Job Scheduling",
            canonical_abstract=(
                "An LLM chooses an HPC scheduling action. We compare makespan and wait time "
                "against FCFS and report the reasoning overhead."
            ),
        )

        result = self.module.propose_screening(row)

        self.assertEqual("TITLE_ABSTRACT_EXCLUDE", result["proposed_decision"])
        self.assertEqual("LLM_USED_AS_TOOL_NOT_SERVED_SYSTEM", result["reason_code"])

    def test_named_model_serving_system_with_llm_abstract_is_supporting_candidate(self):
        row = cluster(
            canonical_title="HorizonServe: Coordinating Request Scheduling with GPU Sharing for Omni-Model Serving",
            canonical_abstract=(
                "We present a serving system for large language models under concurrent requests, "
                "evaluate tail latency, and compare scheduling policies on production traces."
            ),
        )

        result = self.module.propose_screening(row)

        self.assertEqual("TITLE_ABSTRACT_INCLUDE", result["proposed_decision"])
        self.assertEqual("SUPPORTING_LLM_SYSTEM_EVIDENCE", result["reason_code"])

    def test_direct_llm_serving_survey_without_abstract_is_not_lost(self):
        row = cluster(
            canonical_title="Load balancing for large language model inference serving: A survey",
            canonical_abstract="",
        )

        result = self.module.propose_screening(row)

        self.assertEqual("PENDING_REVIEW", result["proposed_decision"])
        self.assertEqual("DIRECT_TITLE_MISSING_ABSTRACT", result["reason_code"])

    def test_quantized_serving_queue_is_not_discarded_as_kernel_only(self):
        row = cluster(
            canonical_title="QMLFQ: A Quantization-based Queue Scheduling Framework for Efficient LLM Serving",
            canonical_abstract=(
                "The framework schedules concurrent requests with different quantization levels "
                "and evaluates latency and throughput under online workloads."
            ),
        )

        result = self.module.propose_screening(row)

        self.assertNotEqual("TITLE_ABSTRACT_EXCLUDE", result["proposed_decision"])

    def test_kv_compression_for_serving_is_not_discarded_as_low_level(self):
        row = cluster(
            canonical_title="MosaicKV: Serving Long-Context LLM with Dynamic KV Cache Compression",
            canonical_abstract=(
                "We evaluate the serving workload with concurrent requests and report tail latency."
            ),
        )

        result = self.module.propose_screening(row)

        self.assertEqual("TITLE_ABSTRACT_INCLUDE", result["proposed_decision"])

    def test_dynamic_llm_serving_workload_is_not_discarded_as_hardware_only(self):
        row = cluster(
            canonical_title="HYDRA: A Heterogeneous Chiplet Framework for Serving Dynamic Hybrid LLM Workloads",
            canonical_abstract=(
                "We simulate arrival traces and evaluate request latency across changing workloads."
            ),
        )

        result = self.module.propose_screening(row)

        self.assertEqual("TITLE_ABSTRACT_INCLUDE", result["proposed_decision"])

    def test_training_and_inference_framework_failures_are_not_training_only(self):
        row = cluster(
            canonical_title="Understanding Bugs in Distributed Training and Inference Frameworks for Large Language Models",
            canonical_abstract=(
                "We analyze failures, hangs, and recovery behavior in distributed LLM inference frameworks."
            ),
        )

        result = self.module.propose_screening(row)

        self.assertNotEqual("TRAINING_ONLY", result["reason_code"])

    def test_missing_abstract_with_clear_llm_application_title_is_excluded_at_title_stage(self):
        row = cluster(
            canonical_title="Large language models for psychiatric diagnosis",
            canonical_abstract="",
        )

        result = self.module.propose_screening(row)

        self.assertEqual("TITLE_ABSTRACT_EXCLUDE", result["proposed_decision"])
        self.assertEqual("TITLE_ONLY_LLM_NO_SYSTEM_SCOPE", result["reason_code"])

    def test_missing_abstract_with_no_llm_or_foundational_signal_is_excluded(self):
        row = cluster(
            canonical_title="One-step diffusion for real-world image super-resolution",
            canonical_abstract="",
        )

        result = self.module.propose_screening(row)

        self.assertEqual("TITLE_ABSTRACT_EXCLUDE", result["proposed_decision"])
        self.assertEqual("TITLE_ONLY_NO_SCOPE_SIGNAL", result["reason_code"])

    def test_missing_abstract_with_llm_platform_performance_scope_remains_pending(self):
        row = cluster(
            canonical_title="Lucid: A high-performance local LLM platform for operational efficiency",
            canonical_abstract="",
        )

        result = self.module.propose_screening(row)

        self.assertEqual("PENDING_REVIEW", result["proposed_decision"])
        self.assertEqual("DIRECT_TITLE_MISSING_ABSTRACT", result["reason_code"])

    def test_missing_abstract_with_foundational_queueing_title_remains_pending(self):
        row = cluster(
            canonical_title="Semi-Markov queue with server breakdown and repair",
            canonical_abstract="",
        )

        result = self.module.propose_screening(row)

        self.assertEqual("PENDING_REVIEW", result["proposed_decision"])
        self.assertEqual("FOUNDATIONAL_TITLE_MISSING_ABSTRACT", result["reason_code"])

    def test_existing_corpus_match_is_marked_duplicate_before_scope_rules(self):
        row = cluster(
            canonical_title="Hallucination reliability in LLMs",
            canonical_abstract="Output quality only.",
            duplicate_paper_ids="P0042",
        )

        result = self.module.propose_screening(row)

        self.assertEqual("DUPLICATE", result["proposed_decision"])
        self.assertEqual("EXISTING_CORPUS_MATCH", result["reason_code"])
        self.assertEqual("NO", result["requires_human_review"])

    def test_sidecar_metadata_can_resolve_a_missing_abstract_without_mutating_input(self):
        row = cluster(
            canonical_title="HorizonServe: request scheduling platform",
            canonical_abstract="",
            canonical_year="",
            canonical_doi="",
            canonical_url="https://www.sciencedirect.com/science/article/pii/S0000000000000000",
            source_databases="ScienceDirect",
        )
        enrichment = {
            row["canonical_url"]: {
                "doi": "10.1016/j.example.2026.1",
                "year": "2026",
                "abstract": (
                    "We evaluate a large language model serving system under concurrent requests "
                    "and report tail latency from production workload traces."
                ),
                "elsevier_status": "VERIFIED",
                "openalex_status": "VERIFIED",
            }
        }

        result = self.module.build_master([row], enrichment_by_url=enrichment)[0]

        self.assertEqual("", row["canonical_abstract"])
        self.assertEqual("10.1016/j.example.2026.1", result["doi"])
        self.assertEqual("2026", result["year"])
        self.assertEqual("TITLE_ABSTRACT_INCLUDE", result["proposed_decision"])
        self.assertEqual("ELSEVIER;OPENALEX", result["metadata_enrichment"])

    def test_full_text_review_overrides_automatic_title_abstract_proposal(self):
        row = cluster(
            cluster_id="XDB-REVIEWED",
            canonical_title="Reliability of cached LLM outputs",
            canonical_abstract="Factual correctness and statistical independence.",
        )
        reviewed = {
            "XDB-REVIEWED": {
                "new_shortlist_role": "SUPPORTING",
                "decision_basis": "FULLTEXT",
                "important_limitation": "Narrow but useful system boundary evidence",
            }
        }

        result = self.module.propose_screening(row, reviewed)

        self.assertEqual("FULLTEXT_INCLUDE", result["proposed_decision"])
        self.assertEqual("FULLTEXT_REVIEWED_SUPPORTING", result["reason_code"])
        self.assertEqual("FULLTEXT", result["decision_basis"])

    def test_boundary_full_text_review_is_excluded_but_kept_for_human_confirmation(self):
        row = cluster(cluster_id="XDB-BOUNDARY", canonical_title="Boundary paper")
        reviewed = {
            "XDB-BOUNDARY": {
                "new_shortlist_role": "BOUNDARY",
                "decision_basis": "FULLTEXT_SCOPE_MISMATCH",
                "important_limitation": "Output correctness rather than system reliability",
            }
        }

        result = self.module.propose_screening(row, reviewed)

        self.assertEqual("FULLTEXT_EXCLUDE", result["proposed_decision"])
        self.assertEqual("FULLTEXT_SCOPE_MISMATCH", result["reason_code"])
        self.assertEqual("YES", result["requires_human_review"])

    def test_exclusion_audit_is_deterministic_and_stratified_by_reason(self):
        rows = []
        for reason in ("TRAINING_ONLY", "OUTPUT_RELIABILITY_NOT_SYSTEM_RELIABILITY"):
            for index in range(20):
                rows.append({
                    "cluster_id": f"{reason}-{index:02d}",
                    "source_databases": "arXiv",
                    "proposed_decision": "TITLE_ABSTRACT_EXCLUDE",
                    "reason_code": reason,
                })

        first = self.module.select_exclusion_audit(rows, fraction=0.10)
        second = self.module.select_exclusion_audit(list(reversed(rows)), fraction=0.10)

        self.assertEqual(
            sorted(row["cluster_id"] for row in first),
            sorted(row["cluster_id"] for row in second),
        )
        self.assertEqual(4, len(first))
        self.assertEqual(
            {"TRAINING_ONLY", "OUTPUT_RELIABILITY_NOT_SYSTEM_RELIABILITY"},
            {row["reason_code"] for row in first},
        )


if __name__ == "__main__":
    unittest.main()
