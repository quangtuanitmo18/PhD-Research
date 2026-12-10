"""Task T12 Independent Release Audit & GPU Rental Gate (G1 OFFLINE_VERIFIED).

Programmatic release-audit test suite verifying:
1. R01-R21 counterexample regression registry across all 16 plan-mandated test modules
   and AST presence without skip/xfail decorators or body skip/xfail calls.
2. Complete test suite collection (>=68 files, >=1066 test functions) and exact function
   counts across all 49 legacy Mac/MLX + core harness test files and 18 remediation test files.
   No skip/xfail decorators anywhere, except strict-form xfail on the test functions of the
   files in ``STRICT_XFAIL_ALLOWLIST`` (decision record 2026-11-09).
3. All 8 protected historical checkpoints, 77 release.json tracked files, 67 pre-existing
   test file SHA-256 digests, and read-only release/manuscript SHA-256 digests.
4. Layer-1 release descriptor, Docker build-context staging, and isolated clean-directory
   transfer bundle staging.
5. Gate boundaries: G1 OFFLINE_VERIFIED vs G2-G5 PENDING (fail-closed without live receipts/weights).
6. Acceptance decision document and T12 closeout reports consistency (blocking self-reported
   gate escalation and validating t12-test-results.json schema).
"""

from __future__ import annotations

import ast
import hashlib
import importlib.util
import inspect
import json
import re
import shlex
import shutil
import subprocess
from pathlib import Path

import pytest

from analysis.main.evaluate import (
    check_model_b_escalation_gate,
    evaluate_final_from_files,
    generate_reproducible_tables_and_figures,
    reproduce_package_from_files,
)
from analysis.main.length_model import fit_length
from analysis.main.service_model import (
    FreezeContext,
    ManifestIntegrityError,
    QueuePolicy,
    UncertaintyPolicy,
    build_default_feature_policy,
    build_t10_evaluation_policy,
    compute_analysis_source_digests,
    fit_s0,
    freeze_models,
    s0_identity_payload,
    select_service_family,
    write_frozen_model_bundle,
)
from paper1.nvidia_commands import _build_parser as build_paper1ctl_parser
from paper1.nvidia_release import (
    package_release_transfer_bundle,
    stage_docker_build_context,
    verify_release_and_receipt,
    verify_release_descriptor,
)

ROOT = Path(__file__).resolve().parents[1]

EXPECTED_16_REGRESSION_MODULES: frozenset[str] = frozenset(
    {
        "tests/test_nvidia_campaign.py",
        "tests/test_nvidia_evidence.py",
        "tests/test_nvidia_runtime.py",
        "tests/test_warmup_clock_contract.py",
        "tests/test_vllm_admission.py",
        "tests/test_nvidia_qualification.py",
        "tests/test_nvidia_calibration.py",
        "tests/test_nvidia_release.py",
        "tests/test_nvidia_release_integration.py",
        "tests/test_nvidia_workload.py",
        "tests/test_nvidia_operator_workflow.py",
        "tests/analysis/test_service_models.py",
        "tests/analysis/test_probability_scores.py",
        "tests/analysis/test_queue_models.py",
        "tests/analysis/test_uncertainty.py",
        "tests/analysis/test_evaluation.py",
    }
)

R01_TO_R21_REGRESSION_MAP: dict[str, tuple[tuple[str, str], ...]] = {
    "R01": (
        ("tests/test_nvidia_campaign.py", "test_qualify_rejects_bad_authorization"),
        (
            "tests/test_nvidia_campaign.py",
            "test_t0_blocks_fake_pass_receipts_and_empty_release_manifest",
        ),
        ("tests/test_nvidia_qualification.py", "test_inconclusive_overhead_blocks_main"),
        (
            "tests/test_nvidia_qualification.py",
            "test_t5_qualification_rejects_duplicates_bad_parity_and_serializes_roundtrip",
        ),
    ),
    "R02": (
        (
            "tests/test_nvidia_campaign.py",
            "test_t5_cli_preflight_qualify_estimate_freeze_collect_and_local_mock_canary",
        ),
        # renamed 2026-11-21 (review, approved in chat): qualify is the one hooked step; production
        # qualify moved to tests/test_t3_rental_day_chain.py::test_production_qualify_on_the_fake_engine
        (
            "tests/test_nvidia_campaign.py",
            "test_t5_remediation_local_http_server_production_except_qualify",
        ),
        ("tests/test_nvidia_campaign.py", "test_t5_cli_end_to_end_production_except_qualify"),
        (
            "tests/test_nvidia_operator_workflow.py",
            "test_complete_rehearsal_and_three_layer_transcript_separation",
        ),
    ),
    "R03": (
        (
            "tests/test_nvidia_runtime.py",
            "test_stop_owned_terminates_real_cpu_child_process_and_escalates_term_to_kill",
        ),
        (
            "tests/test_nvidia_runtime.py",
            "test_stop_owned_refuses_foreign_process_pid_reuse_and_failed_kill_keeps_lock",
        ),
        (
            "tests/test_nvidia_campaign.py",
            "test_t2_campaign_runner_budget_ceiling_and_stop_owned_ownership",
        ),
        (
            "tests/test_nvidia_runtime.py",
            "test_p1_dead_leader_requires_verified_group_member_ownership_and_preserves_grandchild_kill",
        ),
        (
            "tests/test_nvidia_runtime.py",
            "test_p1_stop_owned_blocks_concurrent_spawn_and_catches_late_registered_child",
        ),
    ),
    "R04": (
        ("tests/test_nvidia_evidence.py", "test_authorization_binds_scope_and_hash"),
        (
            "tests/test_nvidia_runtime.py",
            "test_runtime_import_has_no_live_side_effects_and_rejects_bad_authorization_or_zero_budget",
        ),
        (
            "tests/test_nvidia_runtime.py",
            "test_budget_watchdog_bounds_nominal_timeouts_and_stops_mid_run_with_partial_counts",
        ),
        (
            "tests/test_nvidia_calibration.py",
            "test_c4_i1_i2_e4_periodic_mapping_operator_approval_nan_rejection_and_final_invariance",
        ),
        (
            "tests/test_warmup_clock_contract.py",
            "test_epoch_invariance_with_prior_campaign_usage",
        ),
        (
            "tests/test_warmup_clock_contract.py",
            "test_real_clock_positive_warmup_schedule",
        ),
    ),
    "R05": (
        (
            "tests/test_nvidia_release.py",
            "test_r14_prepare_assets_fails_closed_on_empty_missing_or_mismatched_files",
        ),
        (
            "tests/test_nvidia_release.py",
            "test_r14_r15_receipt_tampering_and_tokenizer_only_separation",
        ),
        (
            "tests/test_nvidia_release.py",
            "test_r14_safetensors_extent_key_total_size_and_weight_digest_validation",
        ),
        (
            "tests/test_nvidia_release_integration.py",
            "test_cli_prepare_assets_failure_and_success_modes",
        ),
        (
            "tests/test_nvidia_runtime.py",
            "test_ctrl_c_and_client_disconnect_preserve_failure_artifacts_and_partial_ledger",
        ),
        (
            "tests/test_nvidia_campaign.py",
            "test_started_interrupted_run_is_marked_partial_and_not_replayed_on_resume",
        ),
    ),
    "R06": (
        (
            "tests/test_nvidia_release.py",
            "test_p1_2_malformed_and_mismatched_receipts_fail_closed",
        ),
        (
            "tests/test_nvidia_release_integration.py",
            "test_release_check_complete_inventory_and_one_byte_mutation_detection",
        ),
        ("tests/test_nvidia_evidence.py", "test_canonical_sha256_rejects_nan_and_sorts_keys"),
        (
            "tests/test_nvidia_campaign.py",
            "test_export_and_verify_copy_rejects_traversal_and_writes_receipt_outside_archive",
        ),
        (
            "tests/test_nvidia_operator_workflow.py",
            "test_verify_copy_rejects_malformed_and_tampered_archives",
        ),
    ),
    "R07": (
        (
            "tests/test_vllm_admission.py",
            "test_t3_patched_vllm_scheduler_hook_writer_persists_without_manual_flush_and_disabled_mode_is_inert",
        ),
        (
            "tests/test_vllm_admission.py",
            "test_t3_writer_long_run_exceeding_131072_events_has_zero_loss_and_bounded_memory",
        ),
        (
            "tests/test_vllm_admission.py",
            "test_t3_writer_exception_partial_write_and_full_queue_overflow_fail_closed_preserving_partial_trace",
        ),
        (
            "tests/test_vllm_admission.py",
            "test_t3_abrupt_process_exit_without_final_receipt_and_abnormal_shutdown_detected_as_incomplete",
        ),
    ),
    "R08": (
        ("tests/test_vllm_admission.py", "test_t4_counterexample_ghost_running_id_rejected"),
        ("tests/test_vllm_admission.py", "test_t4_counterexample_ghost_waiting_id_rejected"),
        (
            "tests/test_vllm_admission.py",
            "test_t4_atomic_joint_decision_admissions_preemptions_and_resumptions",
        ),
    ),
    "R09": (
        (
            "tests/test_vllm_admission.py",
            "test_t4_counterexample_post_terminal_transitions_rejected",
        ),
        (
            "tests/test_vllm_admission.py",
            "test_t4_counterexample_premature_readmission_and_invalid_preemption_rejected",
        ),
        (
            "tests/test_vllm_admission.py",
            "test_t4_preemption_double_counting_avoidance_queue_semantics",
        ),
    ),
    "R10": (
        (
            "tests/test_nvidia_evidence.py",
            "test_qualification_digest_changes_when_measurement_values_change",
        ),
        (
            "tests/test_nvidia_qualification.py",
            "test_c1_c2_i1_capture_runtime_parses_real_fields_dockerfile_wires_patch_and_nan_blocks_qualification",
        ),
        (
            "tests/test_nvidia_calibration.py",
            "test_t5_runtime_capacity_probe_deadline_calibration_and_serialization_roundtrips",
        ),
    ),
    "R11": (
        (
            "tests/test_nvidia_qualification.py",
            "test_t5_qualification_rejects_duplicates_bad_parity_and_serializes_roundtrip",
        ),
        (
            "tests/test_nvidia_calibration.py",
            "test_freeze_rates_and_deadlines_binds_both_models_and_forbids_open_dev_or_final_reads",
        ),
        (
            "tests/test_nvidia_release.py",
            "test_p1_3_non_destructive_staging_and_no_overwrite_guarantees",
        ),
        (
            "tests/test_nvidia_release_integration.py",
            "test_p1_2_p1_4_p1_5_cli_receipts_download_auth_and_clean_bundle_self_verification",
        ),
    ),
    "R12": (
        ("tests/test_nvidia_release.py", "test_r17_vllm_patch_and_dockerfile_contract"),
        (
            "tests/test_nvidia_release_integration.py",
            "test_build_release_staging_and_transfer_bundle_exclusions",
        ),
        (
            "tests/test_nvidia_release_integration.py",
            "test_r3_docker_copy_layout_contains_self_verifiable_release",
        ),
        (
            "tests/test_nvidia_release_integration.py",
            "test_tokenizer_only_assets_blocked_across_all_execution_commands",
        ),
        (
            "tests/test_nvidia_workload.py",
            "test_local_tokenizer_snapshots_are_strictly_tokenizer_only_and_not_execution_ready",
        ),
    ),
    "R13": (
        (
            "tests/test_nvidia_operator_workflow.py",
            "test_operator_handoff_step_blocks_and_parser_contract",
        ),
        (
            "tests/test_nvidia_operator_workflow.py",
            "test_complete_rehearsal_and_three_layer_transcript_separation",
        ),
        (
            "tests/test_nvidia_operator_workflow.py",
            "test_rehearsal_failure_branches_preserve_evidence_and_block_downstream",
        ),
        (
            "tests/test_nvidia_operator_workflow.py",
            "test_verify_copy_complete_and_partial_publish_v2_receipt_and_reject_occupied_or_in_export",
        ),
        (
            "tests/test_nvidia_release.py",
            "test_p1_1_production_release_rejects_synthetic_weights_and_enforces_pinned_weight_digests",
        ),
    ),
    "R14": (
        ("tests/analysis/test_service_models.py", "test_t9_lognormal_mean_is_not_median"),
        (
            "tests/analysis/test_service_models.py",
            "test_t9_distribution_moments_match_closed_form_oracles",
        ),
        (
            "tests/analysis/test_evaluation.py",
            "test_t9_predicted_mean_service_equals_lognormal_mean_not_median_and_status_boundaries",
        ),
    ),
    "R15": (
        (
            "tests/analysis/test_service_models.py",
            "test_t9_s0_select_and_fit_strips_q_adm_and_isolates_sequential_rows",
        ),
        (
            "tests/analysis/test_queue_models.py",
            "test_t9_q0_unstable_has_no_mean_and_no_fallback",
        ),
        (
            "tests/analysis/test_queue_models.py",
            "test_t9_q1_serial_draws_once_and_agrees_with_mm1_and_md1",
        ),
    ),
    "R16": (
        (
            "tests/analysis/test_uncertainty.py",
            "test_t10_whole_run_interval_not_pooled_blocks",
        ),
        (
            "tests/analysis/test_uncertainty.py",
            "test_t10_hierarchical_indices_structure_seed_and_order_invariance",
        ),
        (
            "tests/analysis/test_uncertainty.py",
            "test_t10_build_run_blocks_disjoint_partial_and_group_keys",
        ),
    ),
    "R17": (
        (
            "tests/analysis/test_service_models.py",
            "test_t8_manifest_winner_validation_and_field_tamper_matrix",
        ),
        (
            "tests/analysis/test_service_models.py",
            "test_t8_changed_service_rejected_with_original_external_anchor",
        ),
        (
            "tests/analysis/test_evaluation.py",
            "test_t8_atomic_freeze_bundle_roundtrip_and_tamper_blocks_final_file_open",
        ),
    ),
    "R18": (
        ("tests/analysis/test_service_models.py", "test_crps_retains_forecast_tail"),
        (
            "tests/analysis/test_probability_scores.py",
            "test_t8_single_point_mass_and_scaling_identity",
        ),
        (
            "tests/analysis/test_probability_scores.py",
            "test_t8_crps_from_cdf_tail_contract_and_work_exhaustion_failures",
        ),
        (
            "tests/analysis/test_probability_scores.py",
            "test_t8_exponential_lognormal_and_weibull_mixtures_match_independent_energy_oracles",
        ),
    ),
    "R19": (
        (
            "tests/analysis/test_uncertainty.py",
            "test_t10_tail_rules_completions_precision_and_non_tail_cell",
        ),
        (
            "tests/analysis/test_uncertainty.py",
            "test_t10_d6_a1_zero_width_outside_tolerance_and_boundary_probability",
        ),
        (
            "tests/analysis/test_uncertainty.py",
            "test_t10_classify_interval_boundaries_straddling_and_flag_overrides",
        ),
        (
            "tests/analysis/test_evaluation.py",
            "test_t10_coverage_oracle_mc_error_and_residual_pattern_gates",
        ),
    ),
    "R20": (
        (
            "tests/analysis/test_uncertainty.py",
            "test_t10_model_b_gate_r20_counterexample_and_cluster_rules",
        ),
        (
            "tests/analysis/test_uncertainty.py",
            "test_t10_paired_bootstrap_structural_pairing_counting_wrapper",
        ),
        (
            "tests/analysis/test_evaluation.py",
            "test_t10_model_b_escalation_gate_cluster_rules_and_r20_counterexample",
        ),
    ),
    "R21": (
        (
            "tests/analysis/test_evaluation.py",
            "test_t11_ce1_strict_reproduction_trust_anchor_and_no_overwrite",
        ),
        (
            "tests/analysis/test_evaluation.py",
            "test_t11_ce6_documentation_legacy_plan_and_operator_handoff_sync",
        ),
        (
            "tests/analysis/test_evaluation.py",
            "test_t11_ce6_manuscript_math_digest_and_ntv_itmo_invariants",
        ),
    ),
}

PROTECTED_HISTORICAL_CHECKPOINTS: dict[str, str] = {
    "configs/protocol-v1.toml": "34fcbdb333fd5b1bb4eeeb62e702931a1bb250c9bb68d5e5373408a2e6dff1c0",
    "configs/wp2a-mac-pilot-v1.toml": "1c7c6d6991c0af5529b6d7c704673084f576712ba3458db66621b9d339b282cc",
    "configs/nvidia-campaign-v1.toml": "8c19724fdb20e79bb1918b65eb383486ce46af3ff303bba6bea2075577c62a21",
    "results/derived/mei-v10-mlx-instrumented-v1/timing-rows.jsonl": "aa8d2e4e04d77fe51d39d3a5cac152645a673f27595f52f5f580dbaa79d04194",
    "results/derived/mei-v10-mlx-instrumented-v1/manifest.json": "7e2f2df7bb40d76fde2fec90d5f499436505ca22fb1e85e3c7e7521bc75cd4a6",
    "results/reports/2026-10-12-v10-engine-residence-diagnostic/results.json": "ea31f056da17e148e5d96bc350058ef16f7561620d1082ac5fbe005d3eb3518b",
    "results/reports/2026-10-12-v10-engine-residence-diagnostic/predictions.jsonl": "578475951822057ddf98109de8dfb3af6577bfe573a830eb64d48a0c6bf0a151",
    "environment/nvidia/release-assets-v1/manifest.json": "ae468d4dee39dae357166091bbae0f31d7f909d031c5148b896866ab7c640d1b",
}

LEGACY_49_TEST_FUNCTION_COUNTS: dict[str, int] = {
    "tests/backends/test_openai_stream.py": 35,
    "tests/test_arrow_schemas.py": 3,
    "tests/test_artifacts.py": 5,
    "tests/test_cli.py": 27,
    "tests/test_e0.py": 19,
    "tests/test_engine_event_artifacts.py": 14,
    "tests/test_engine_event_commands.py": 6,
    "tests/test_engine_event_final_review.py": 10,
    "tests/test_engine_event_hooks.py": 29,
    "tests/test_engine_event_launcher.py": 38,
    "tests/test_engine_event_runtime.py": 19,
    "tests/test_engine_event_smoke.py": 31,
    "tests/test_engine_event_source.py": 11,
    "tests/test_engine_event_validation.py": 48,
    "tests/test_engine_overhead_aggregate.py": 17,
    "tests/test_engine_overhead_analysis.py": 14,
    "tests/test_engine_overhead_artifacts.py": 8,
    "tests/test_engine_overhead_child_environment.py": 14,
    "tests/test_engine_overhead_client_worker.py": 4,
    "tests/test_engine_overhead_collection.py": 13,
    "tests/test_engine_overhead_commands.py": 9,
    "tests/test_engine_overhead_condition_validation.py": 14,
    "tests/test_engine_overhead_evidence.py": 25,
    "tests/test_engine_overhead_lifecycle.py": 38,
    "tests/test_engine_overhead_lifecycle_worker.py": 5,
    "tests/test_engine_overhead_prepare.py": 50,
    "tests/test_engine_overhead_process_runner.py": 25,
    "tests/test_engine_overhead_reports.py": 1,
    "tests/test_engine_overhead_server_worker.py": 5,
    "tests/test_engine_overhead_source.py": 5,
    "tests/test_engine_overhead_supervisor.py": 51,
    "tests/test_engine_overhead_workload.py": 9,
    "tests/test_latency.py": 9,
    "tests/test_mlx_instrumented_timing_export.py": 3,
    "tests/test_package.py": 1,
    "tests/test_pilot.py": 29,
    "tests/test_pilot_config.py": 8,
    "tests/test_pilot_report.py": 6,
    "tests/test_pilot_validation.py": 16,
    "tests/test_pilot_workload.py": 12,
    "tests/test_protocol.py": 4,
    "tests/test_readiness.py": 16,
    "tests/test_records.py": 10,
    "tests/test_runner.py": 10,
    "tests/test_storage.py": 14,
    "tests/test_telemetry.py": 16,
    "tests/test_tokenization.py": 12,
    "tests/test_tokenizer_preflight.py": 7,
    "tests/test_workload.py": 9,
}

REMEDIATION_18_TEST_FUNCTION_COUNTS: dict[str, int] = {
    "tests/analysis/test_evaluation.py": 25,
    "tests/analysis/test_length_model.py": 7,
    "tests/analysis/test_probability_scores.py": 10,
    "tests/analysis/test_queue_models.py": 7,
    "tests/analysis/test_service_models.py": 21,
    "tests/analysis/test_uncertainty.py": 15,
    "tests/test_nvidia_calibration.py": 11,
    "tests/test_nvidia_campaign.py": 18,
    "tests/test_nvidia_contract.py": 11,
    "tests/test_nvidia_evidence.py": 17,
    "tests/test_nvidia_operator_workflow.py": 29,
    "tests/test_nvidia_qualification.py": 34,
    "tests/test_nvidia_release.py": 21,
    "tests/test_nvidia_release_integration.py": 9,
    "tests/test_nvidia_runtime.py": 25,
    "tests/test_nvidia_workload.py": 15,
    "tests/test_vllm_admission.py": 38,
    # 2026-11-23: +2 real run_warmup tests of the signed warm-up note W-e (warm engine passes, cold refused)
    "tests/test_warmup_clock_contract.py": 12,
}

PREEXISTING_67_TEST_FILE_DIGESTS: dict[str, str] = {
    "tests/analysis/test_evaluation.py": "5c9c405c66fb498a0c47041bf96ca9faad69980c03b1b3f053d55ef11a135d0e",
    "tests/analysis/test_length_model.py": "39f6afb6d4db4ebd9805567fd9d1269b871efc830d82107e7a65437d5b98c568",
    "tests/analysis/test_probability_scores.py": "af52fad6af29360a472afec29b861f48e881283f81dfb097f55c62de72a5f8ac",
    "tests/analysis/test_queue_models.py": "4e5e66c93315776e695fed483960a462d15840bec0f19e40f72111044ca20cee",
    "tests/analysis/test_service_models.py": "657cb9d220943650d8f94e48b12c081a3ca86e0270f07a930da05c20838165dc",
    "tests/analysis/test_uncertainty.py": "28ec3096f341af4a9fb0af008fc13a07635dd93e8009538759e970b4a4e06390",
    "tests/backends/test_openai_stream.py": "5178303c06c951ecde0be416fb4f3233697de834ea3762af8fab6820a8321e98",
    "tests/test_arrow_schemas.py": "94835fc6825d06cc882b2e57a09d98a5fdf720ea90826eaea0f403c3405c2383",
    "tests/test_artifacts.py": "6e5e4fa36bf56325d8215a7f1d9c76ce8e6d626bb697bf22ecb4bbefb1ca18e1",
    "tests/test_cli.py": "70c3c6735af5fdd357688f75ab196f32b147cce66ddd37c5d47c77c44a01b176",
    "tests/test_e0.py": "c9514743aea3a858a72db7c558375e80e8f6e0201efd9dd3a5dd78c693243672",
    "tests/test_engine_event_artifacts.py": "7304ad91e663eebb5f8ca780fc9bc3839676b5a3847c963768f75c0bb6755611",
    "tests/test_engine_event_commands.py": "c16f8b065fe54963ad9d2ff2086f25816299ae3d691a07f6f6bcb99bc245e92b",
    "tests/test_engine_event_final_review.py": "2c14fb3e80877c562dc0f07c9d9e17714a7d06ded9683f333c148f069612d1ed",
    "tests/test_engine_event_hooks.py": "a666c3a9f11486b322dd231a9420649a21e084d027f928856adaf34bd56eae60",
    "tests/test_engine_event_launcher.py": "56722a833725e3632c3cd5e0084264de67c06289d5b7104951b924e868740a8f",
    "tests/test_engine_event_runtime.py": "f2673926fc2c677bd5e86e5082ad9a0ceb0b41553de483784ad5a9f61ffcdd76",
    "tests/test_engine_event_smoke.py": "ea7807ec604f11d3db0035b59ac0f37dddc1004e3cd5583e67602f4d7d515eb9",
    "tests/test_engine_event_source.py": "b9febfee3dcf50568a74325fb052abcc8ce3ff9385f71074f0c7eae50a9018a2",
    "tests/test_engine_event_validation.py": "73f3cebc02b808469de800edc5ecca1c57cb44ab1b8dbc13d39f5e14b7c39b69",
    "tests/test_engine_overhead_aggregate.py": "7b69447e48bad5759e61875c2692838eef3ac5216b583f4049b0a56aa2520042",
    "tests/test_engine_overhead_analysis.py": "8b8287a5c74fec19f3c9f08def1a200c74ee88225f6a3875e36668b2d19c229c",
    "tests/test_engine_overhead_artifacts.py": "068633001d894982d446a9c31ed9047c06867a5394497418d876500eeea704b4",
    "tests/test_engine_overhead_child_environment.py": "b0a94e14a2aa12a4617568f59e91ca4894ba802618f78ad498677f3c9a6f423f",
    "tests/test_engine_overhead_client_worker.py": "0f7fc7fd1f4c5872c16ddc47401054eb7e53e3ede8f8dde9a1c5b78519f4f36b",
    "tests/test_engine_overhead_collection.py": "0c4d0c19545eaaf91f0cec779ecf92cd109f241ed032e7091bb57616ca18fdc9",
    "tests/test_engine_overhead_commands.py": "3aafe2e38835343229eb99316c0e8be454934618a3cd7010a020006f2e077950",
    "tests/test_engine_overhead_condition_validation.py": "e37148cdc8487c803da2673816e5bd41847e0621862bc608633e67c58861850b",
    "tests/test_engine_overhead_evidence.py": "130314bf6243a9c1313777238caabf559c1b11141d68754561e3dc8ed95cb349",
    "tests/test_engine_overhead_lifecycle.py": "3d89882e8d9232681bffcbec290fc782526293b23617bff46e8a51ed04586dd9",
    "tests/test_engine_overhead_lifecycle_worker.py": "c6ed2a7e15c2834aa3b535bfe9b807fb5950b5e807c334f02205b7ae1f75a011",
    "tests/test_engine_overhead_prepare.py": "8e9fb12c5d910c310b8123da756779ee4179376f94cbab0f56708969360021e4",
    "tests/test_engine_overhead_process_runner.py": "15af31c15d5f126a374312d455045ddfd15f3d8d176a74a9c3a3a7e8fd0db340",
    "tests/test_engine_overhead_reports.py": "40d18780faec5a9cbf061a11b58aab712734a15b2042d434752e6b60f0445cdd",
    "tests/test_engine_overhead_server_worker.py": "fc4ee5711f0ecd8ddaa225491118471ee7257b0db70e60d2cd324faebdc3d192",
    "tests/test_engine_overhead_source.py": "43beb2114300f9d3801774cce48920e34ea6d7e16ec08aea940ba8081ade0640",
    "tests/test_engine_overhead_supervisor.py": "34676fbaebf626c345e561ab19f683279c54bdba79eed62d31c8307358b06851",
    "tests/test_engine_overhead_workload.py": "8c213f041c9e413a085c377b0fa9c413b60a606e0f9826c82f8a0cf0b7f82043",
    "tests/test_latency.py": "d84e8b3b45603549af8122e4de6f6f29e79855f9a0c6c21a25de78534a57602b",
    "tests/test_mlx_instrumented_timing_export.py": "fee6cdd4a9987f87e5cd26cb610f8c2ff273df26a6abfe64b774633a022c6958",
    "tests/test_nvidia_calibration.py": "948beb5e5b0b974808be371d1083cc6e58ea92d1f0d3e405685d36f52b7bb3f6",
    "tests/test_nvidia_campaign.py": "528c771c8c572ea6fecd32fe57a778d438f85139bbd03b497151c8f6c1e30a16",
    "tests/test_nvidia_contract.py": "f1f4f64fdb45df2572a0f4bb4f90b70d94fc68f3899dd81cf27014b19ecb594e",
    "tests/test_nvidia_evidence.py": "3516cae8617fbe8924050f2813051e769c9b998eaf034846230152b9c64180f1",
    "tests/test_nvidia_operator_workflow.py": "aa9ddf540cf5d2f6eb94e0a039cf382ae5b3ec48ead19adac6c2ee1e66a2bca1",
    "tests/test_nvidia_qualification.py": "74be9b56cb33c1d9c00c84a5bdcce4e9e272cbe77c72f305986356e320ae5efc",
    "tests/test_nvidia_release.py": "3b38df76facdc6210a053c3b085588c5bd054b7dcef81c1ccb328da5a9fe75ff",  # 2026-11-17: expectations follow the tree and weights-pinned states (signed)
    "tests/test_nvidia_release_integration.py": "d506373c55683fe5ec71defc0767033e5ca30a5c61b56a03e50d93124764cbbf",  # 2026-11-17: expectations follow the tree and weights-pinned states (signed)
    "tests/test_nvidia_runtime.py": "d6012d48ce2d674b595e7d71b7c430c0a401d3f67cc5a25888441169bc0563fc",
    "tests/test_nvidia_workload.py": "ec4091244f217a603acb51fb72678e580de0706312db2240a2ba7640fa399ee7",
    "tests/test_package.py": "5a9658c1b22af13bd65a4b6f0ff6bdf8849392a59f380948ad2d689738e5475c",
    "tests/test_pilot.py": "3ea9f42abd0570088681fd9f7876eb2aa50f63f00ade8947a3ff6bd6088a6b3f",
    "tests/test_pilot_config.py": "f6f0f57794c4242072c121c4385fa830cc1a673e3edc580076962a089b1cb133",
    "tests/test_pilot_report.py": "0f3a95ea3b1cf558f956bdd2156ee321b3a5f1bfdc9aa7ffb4dd637d300d6944",
    "tests/test_pilot_validation.py": "7be96854f15a84f04445a8bd51920c78ebb74ecfe4d053715e7047b71ed7b177",
    "tests/test_pilot_workload.py": "7cb9db79227eb081d5f8b986d10bd424473adcf04d8f034b2aa139df4b573f76",
    "tests/test_protocol.py": "55b83df7d3f6453185efe3160478f3b8abb1fd17f1402a1f09e138e2f28eb6d5",
    "tests/test_readiness.py": "192f9b7ef8004b5ae804a27c7946534564d4e78f4ce25482a4623546fb40b8bf",
    "tests/test_records.py": "be440f9af63d475910f31c36d0343d624dc88a0f0d72591d64b2a5d19289eebf",
    "tests/test_runner.py": "7b71e119f1cf6809c440a4316ed65755439e7f99e602b15135f60a04ac43cdab",
    "tests/test_storage.py": "cd5a7459ac2b714912427ef1e5c5c43b69ee2d38219a4dbb00f96a882e60a458",
    "tests/test_telemetry.py": "a96714e0273f23896021d7080c0dcc44ed4e02ede28c63ba52c8468e425d5fe9",
    "tests/test_tokenization.py": "382c6a8748d99ef4a8a20c036ca65022a6f2823fb2b8833f9fe1641db53701a2",
    "tests/test_tokenizer_preflight.py": "b664372af27a86356e7e78f6b7fc40b088435c4485c4c4d0cc0fc6fe4ba85dc6",
    "tests/test_vllm_admission.py": "baa9d876a6d9194f2dac7e6151026db512a7f6c354233b4ff9c6b3ff5fdafff4",
    # re-pinned 2026-11-21 (approved in chat): metric-names note M3 - the three fake servers in this file
    # emit vLLM 0.25.0 metric names; no assertion or expected value changed; parent 3ad15c6; was 5fbbc4f7...
    # re-pinned 2026-11-23: expectations changed by the signed warm-up note W-e (fixed warmup_min, drifts
    # diagnostic only) and two real run_warmup W-e tests added; earlier digest f58c1dd8... (57e267c, M1-M5)
    "tests/test_warmup_clock_contract.py": "bf9013c732e779bd9343af0f97d3def2346521a6dba130a80dbf8281cece7e31",
    "tests/test_workload.py": "dc8dc7f3efa445e86e1d82d98b78b83b5d90988ddfe60b76d2781422af8b1196",
}


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _has_skip_or_xfail_decorator(
    node: ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef,
) -> bool:
    for dec in node.decorator_list:
        dec_src = ast.unparse(dec)
        if "skip" in dec_src or "xfail" in dec_src:
            return True
    return False


# Narrow, researcher-approved exception to the "no skip/xfail" rule (decision record
# docs/decisions/2026-11-09-t12-strict-xfail-allowlist-measurement-integrity.md).
# Only the listed files may carry xfail decorators, and only on test functions, in the
# exact form ``@pytest.mark.xfail(strict=True, raises=AssertionError, reason="<non-empty>")``.
# skip stays forbidden everywhere; class-level and module-level xfail stay forbidden;
# the R01-R21 regression registry check is unaffected.
STRICT_XFAIL_ALLOWLIST: frozenset[str] = frozenset(
    {"tests/analysis/test_measurement_integrity_reproducers.py"}
)


def _is_allowed_strict_xfail_decorator(dec: ast.expr) -> bool:
    if not isinstance(dec, ast.Call) or ast.unparse(dec.func) != "pytest.mark.xfail":
        return False
    if dec.args:
        return False
    keywords = {kw.arg: kw.value for kw in dec.keywords}
    if set(keywords) != {"strict", "raises", "reason"}:
        return False
    strict = keywords["strict"]
    reason = keywords["reason"]
    return (
        isinstance(strict, ast.Constant)
        and strict.value is True
        and ast.unparse(keywords["raises"]) == "AssertionError"
        and isinstance(reason, ast.Constant)
        and isinstance(reason.value, str)
        and reason.value.strip() != ""
    )


def _has_forbidden_skip_or_xfail_decorator(
    node: ast.FunctionDef | ast.AsyncFunctionDef,
    *,
    allow_strict_xfail: bool,
) -> bool:
    for dec in node.decorator_list:
        if allow_strict_xfail and _is_allowed_strict_xfail_decorator(dec):
            continue
        dec_src = ast.unparse(dec)
        if "skip" in dec_src or "xfail" in dec_src:
            return True
    return False


def _has_module_level_pytestmark_skip_or_xfail(tree: ast.Module) -> bool:
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign):
            targets = [ast.unparse(t) for t in node.targets]
            if "pytestmark" in targets:
                val_src = ast.unparse(node.value)
                if "skip" in val_src or "xfail" in val_src:
                    return True
    return False


def _has_body_skip_or_xfail_call(node: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
    for sub in ast.walk(node):
        if isinstance(sub, ast.Call):
            func_src = ast.unparse(sub.func)
            if func_src in {
                "pytest.skip",
                "pytest.xfail",
                "skip",
                "xfail",
                "unittest.skip",
            }:
                return True
    return False


def test_t12_r01_to_r21_counterexample_registry_and_ast_presence() -> None:
    expected_keys = tuple(f"R{i:02d}" for i in range(1, 22))
    assert tuple(sorted(R01_TO_R21_REGRESSION_MAP)) == expected_keys

    mapped_modules = {
        rel_file
        for entries in R01_TO_R21_REGRESSION_MAP.values()
        for rel_file, _ in entries
    }
    assert mapped_modules == EXPECTED_16_REGRESSION_MODULES

    parsed_trees: dict[str, dict[str, ast.FunctionDef | ast.AsyncFunctionDef]] = {}
    for req_id in expected_keys:
        entries = R01_TO_R21_REGRESSION_MAP[req_id]
        assert len(entries) >= 1, f"{req_id} must map to at least one regression test"
        for rel_file, func_name in entries:
            full_path = ROOT / rel_file
            assert full_path.is_file(), f"{req_id}: missing test file {rel_file}"
            if rel_file not in parsed_trees:
                tree = ast.parse(full_path.read_text(encoding="utf-8"), filename=rel_file)
                assert not _has_module_level_pytestmark_skip_or_xfail(tree), (
                    f"{rel_file} defines forbidden skip/xfail pytestmark"
                )
                parsed_trees[rel_file] = {
                    node.name: node
                    for node in ast.walk(tree)
                    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
                    and node.name.startswith("test_")
                }
            assert func_name in parsed_trees[rel_file], (
                f"{req_id}: test function {func_name!r} not found in {rel_file}"
            )
            func_node = parsed_trees[rel_file][func_name]
            assert not _has_skip_or_xfail_decorator(func_node), (
                f"{req_id}: test function {rel_file}::{func_name} has skip/xfail decorator"
            )
            assert not _has_body_skip_or_xfail_call(func_node), (
                f"{req_id}: test function {rel_file}::{func_name} calls pytest.skip/xfail in body"
            )


def test_t12_complete_test_collection_and_legacy_mac_mlx_suite_integrity() -> None:
    test_files = sorted(
        p.relative_to(ROOT).as_posix() for p in (ROOT / "tests").rglob("test_*.py")
    )
    assert len(test_files) >= 68
    assert "tests/test_nvidia_remediation_audit.py" in test_files
    for allowlisted in STRICT_XFAIL_ALLOWLIST:
        assert allowlisted in test_files, f"Stale strict-xfail allowlist entry: {allowlisted}"

    counts_by_file: dict[str, int] = {}
    total_test_functions = 0
    for rel_file in test_files:
        full_path = ROOT / rel_file
        tree = ast.parse(full_path.read_text(encoding="utf-8"), filename=rel_file)
        assert not _has_module_level_pytestmark_skip_or_xfail(tree), (
            f"Test file {rel_file} defines module-level skip/xfail pytestmark"
        )
        for cls_node in ast.walk(tree):
            if isinstance(cls_node, ast.ClassDef):
                assert not _has_skip_or_xfail_decorator(cls_node), (
                    f"Test class {rel_file}::{cls_node.name} has skip/xfail decorator"
                )
        test_nodes = [
            node
            for node in ast.walk(tree)
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
            and node.name.startswith("test_")
        ]
        assert len(test_nodes) >= 1, f"Test file {rel_file} defines 0 test_* functions"
        allow_strict_xfail = rel_file in STRICT_XFAIL_ALLOWLIST
        for node in test_nodes:
            assert not _has_forbidden_skip_or_xfail_decorator(
                node, allow_strict_xfail=allow_strict_xfail
            ), f"Test function {rel_file}::{node.name} has forbidden skip/xfail decorator"
        counts_by_file[rel_file] = len(test_nodes)
        total_test_functions += len(test_nodes)

    assert total_test_functions >= 1067
    assert len(LEGACY_49_TEST_FUNCTION_COUNTS) == 49
    for legacy_rel, expected_count in LEGACY_49_TEST_FUNCTION_COUNTS.items():
        assert legacy_rel in counts_by_file, f"Missing legacy test file: {legacy_rel}"
        assert counts_by_file[legacy_rel] == expected_count, (
            f"Legacy test count drift in {legacy_rel}: "
            f"expected {expected_count}, got {counts_by_file[legacy_rel]}"
        )

    assert len(REMEDIATION_18_TEST_FUNCTION_COUNTS) == 18
    for rem_rel, expected_count in REMEDIATION_18_TEST_FUNCTION_COUNTS.items():
        assert rem_rel in counts_by_file, f"Missing remediation test file: {rem_rel}"
        assert counts_by_file[rem_rel] == expected_count, (
            f"Remediation test count drift in {rem_rel}: "
            f"expected {expected_count}, got {counts_by_file[rem_rel]}"
        )


def test_t12_strict_xfail_allowlist_accepts_only_the_fully_specified_strict_form() -> None:
    def _decorated(decorator_src: str) -> ast.FunctionDef:
        tree = ast.parse(f"@{decorator_src}\ndef test_x():\n    pass\n")
        node = tree.body[0]
        assert isinstance(node, ast.FunctionDef)
        return node

    accepted = 'pytest.mark.xfail(strict=True, raises=AssertionError, reason="pending")'
    rejected = (
        "pytest.mark.xfail",
        'pytest.mark.xfail(reason="pending")',
        'pytest.mark.xfail(strict=False, raises=AssertionError, reason="pending")',
        'pytest.mark.xfail(strict=True, reason="pending")',
        'pytest.mark.xfail(strict=True, raises=Exception, reason="pending")',
        'pytest.mark.xfail(strict=True, raises=AssertionError, reason="")',
        "pytest.mark.xfail(strict=True, raises=AssertionError, reason=REASON)",
        'pytest.mark.xfail(True, strict=True, raises=AssertionError, reason="pending")',
        'pytest.mark.xfail(strict=True, raises=AssertionError, reason="p", run=False)',
        'pytest.mark.skip(reason="pending")',
        'pytest.mark.skipif(True, reason="pending")',
    )

    assert not _has_forbidden_skip_or_xfail_decorator(_decorated(accepted), allow_strict_xfail=True)
    assert _has_forbidden_skip_or_xfail_decorator(_decorated(accepted), allow_strict_xfail=False)
    for decorator_src in rejected:
        assert _has_forbidden_skip_or_xfail_decorator(
            _decorated(decorator_src), allow_strict_xfail=True
        ), decorator_src


def test_t12_protected_historical_checkpoints_and_readonly_release_digests() -> None:
    baseline_doc = (
        ROOT / "docs" / "decisions" / "2026-10-16-nvidia-remediation-baseline.md"
    ).read_text(encoding="utf-8")
    assert len(PROTECTED_HISTORICAL_CHECKPOINTS) == 8
    for rel_path, expected_sha in PROTECTED_HISTORICAL_CHECKPOINTS.items():
        assert rel_path in baseline_doc
        assert expected_sha in baseline_doc
        full_path = ROOT / rel_path
        assert full_path.is_file(), f"Missing protected historical checkpoint: {rel_path}"
        assert _sha256_file(full_path) == expected_sha, (
            f"Protected checkpoint SHA-256 mismatch on {rel_path}"
        )

    release_json_path = ROOT / "environment" / "nvidia" / "release.json"
    # re-pinned 2026-11-25 by scripts/sync_release_hashes.py: release cut for the signed uniform-cap amendment (2026-11-25); earlier: signed W-1 amendment (per-window minimum of 10 per-token times, counts recorded); earlier: T9-2g D-1 signal stop + G-1 export inventory (c3c38be), warm-up rule W-e (f0f4b42), budget scope B1-B4 (c6d79ef), T9 D2/D3 (9375062), CLI-path v4 schema gate (9e64e45), GPU-loosening env refused (30ed031), v4 allowlist (7526678), outstanding_cap one source (772cef2), open-file limit gate (6f61c6f), resolve-unconfirmed-stop (37fb9c6), r0 window keys refused (2e3ea53), default-only keys + NaN-safe digest (e00e024), second-source refusal (309a1e0), qualify failure bounds (e9cb5a5), pass 2e T5/T6/T11 + metric-names note M1/M2, T1 (8c1b3ec), T4 (8487619), pass 2d d69024cd/3e2fc001
    assert (
        _sha256_file(release_json_path)
        == "1ada8dfed6ec973d24d0c463b13af8e8bdba8d50bce9a6ce9e8a2670637edd2c"
    )
    release_payload = json.loads(release_json_path.read_text(encoding="utf-8"))
    file_digests = release_payload["file_digests"]
    assert len(file_digests) == 104  # INTERIM (Q9) 2026-12-09: 104 = 102 + nvidia_spool.py and nvidia_replacement.py (batch plan Q43 finding 1); was 102: 102 with the replacement and top-up configs and the E3 sizes record (I3 ff639a9, I4 8a08c77); release re-cut for the signed D4 note (2026-11-30): 99 with budget_writer.py (2026-11-25: 98; 2026-11-20: 93; P5 2026-11-16: 92; R18: 87)
    assert len(file_digests) >= 56
    for rel_path, expected_sha in sorted(file_digests.items()):
        full_path = ROOT / rel_path
        assert full_path.is_file(), f"Missing release-tracked file: {rel_path}"
        assert _sha256_file(full_path) == expected_sha, (
            f"Release-tracked file digest mismatch on {rel_path}"
        )

    assert len(PREEXISTING_67_TEST_FILE_DIGESTS) == 67
    for rel_path, expected_sha in sorted(PREEXISTING_67_TEST_FILE_DIGESTS.items()):
        full_path = ROOT / rel_path
        assert full_path.is_file(), f"Missing pre-existing test file: {rel_path}"
        assert _sha256_file(full_path) == expected_sha, (
            f"Pre-existing test file digest mismatch on {rel_path}"
        )

    assert (
        _sha256_file(ROOT / "manuscript" / "paper1_ru.tex")
        == "9b575f7b439326a97267567daa68a8ca7e745de19b21911c9bd2530647797fb6"
    )
    assert (
        _sha256_file(ROOT / "manuscript" / "paper1_ru.pdf")
        == "46bba2d423b122bb7609b33e21dbab91a6863eea28b563ffa14b9d44b37e7cb2"
    )


def test_t12_release_descriptor_and_clean_transfer_bundle_stage_verification(
    tmp_path: Path,
) -> None:
    release_json_path = ROOT / "environment" / "nvidia" / "release.json"
    report = verify_release_descriptor(release_json_path, repo_root=ROOT)
    assert report.descriptor_verified is True
    # re-pinned 2026-11-25 by scripts/sync_release_hashes.py: release cut for the signed uniform-cap amendment (2026-11-25); earlier: signed W-1 amendment (per-window minimum of 10 per-token times, counts recorded); earlier: T9-2g D-1 signal stop + G-1 export inventory (c3c38be), warm-up rule W-e (f0f4b42), budget scope B1-B4 (c6d79ef), T9 D2/D3 (9375062), CLI-path v4 schema gate (9e64e45), GPU-loosening env refused (30ed031), v4 allowlist (7526678), outstanding_cap one source (772cef2), open-file limit gate (6f61c6f), resolve-unconfirmed-stop (37fb9c6), r0 window keys refused (2e3ea53), default-only keys + NaN-safe digest (e00e024), second-source refusal (309a1e0), qualify failure bounds (e9cb5a5), pass 2e T5/T6/T11 + metric-names note M1/M2, T1 (8c1b3ec), T4 (8487619), pass 2d d69024cd/3e2fc001
    assert (
        report.build_code_sha256
        == "bbc7f6ba2f4cbe50306e18e44440733e792d6d028375ed57c432417b8c8cdaef"
    )
    assert report.verified_file_count == 104  # INTERIM (Q9) 2026-12-09: 104 = 102 + nvidia_spool.py and nvidia_replacement.py (batch plan Q43 finding 1); was 102: 102 with the replacement and top-up configs and the E3 sizes record (I3 ff639a9, I4 8a08c77); release re-cut for the signed D4 note (2026-11-30): 99 with budget_writer.py (2026-11-25: 98; 2026-11-20: 93; P5 2026-11-16: 92; R18: 87)
    assert report.missing_files == ()
    assert report.mismatched_files == ()
    assert report.errors == ()

    build_ctx_dir = tmp_path / "docker-build-context"
    stage_docker_build_context(
        repo_root=ROOT,
        stage_dir=build_ctx_dir,
        release_json_path=release_json_path,
    )
    ctx_report = verify_release_descriptor(
        build_ctx_dir / "environment" / "nvidia" / "release.json",
        repo_root=build_ctx_dir,
    )
    assert ctx_report.descriptor_verified is True
    assert ctx_report.build_code_sha256 == report.build_code_sha256
    assert ctx_report.missing_files == ()
    assert ctx_report.mismatched_files == ()
    assert ctx_report.errors == ()

    transfer_dir = tmp_path / "transfer-bundle"
    receipt = package_release_transfer_bundle(
        repo_root=ROOT,
        out_dir=transfer_dir,
        release_json_path=release_json_path,
    )
    assert receipt["schema_version"] == "paper1-nvidia-transfer-receipt-v2"
    assert receipt["build_code_sha256"] == report.build_code_sha256

    staged_bundle_root = transfer_dir / "bundle"
    staged_release_json = staged_bundle_root / "environment" / "nvidia" / "release.json"
    staged_report = verify_release_descriptor(
        staged_release_json, repo_root=staged_bundle_root
    )
    assert staged_report.descriptor_verified is True
    assert staged_report.build_code_sha256 == report.build_code_sha256
    assert staged_report.verified_file_count == 104  # INTERIM (Q9) 2026-12-09: 104 = 102 + nvidia_spool.py and nvidia_replacement.py (batch plan Q43 finding 1); was 102: 102 with the replacement and top-up configs and the E3 sizes record (I3 ff639a9, I4 8a08c77); release re-cut for the signed D4 note (2026-11-30): 99 with budget_writer.py (2026-11-25: 98; 2026-11-20: 93; P5 2026-11-16: 92; R18: 87)
    assert staged_report.missing_files == ()
    assert staged_report.mismatched_files == ()
    assert staged_report.errors == ()
    for v2_toml_rel in (
        "configs/nvidia-campaign-v2-dev.toml",
        "configs/nvidia-campaign-v2-final.toml",
        "configs/nvidia-campaign-v2-main.toml",
        "configs/nvidia-campaign-v2-pilot.toml",
    ):
        assert (staged_bundle_root / v2_toml_rel).is_file()
        assert v2_toml_rel in receipt["files"]
    staged_rel_payload = json.loads(staged_release_json.read_text(encoding="utf-8"))
    assert "study_contract" in staged_rel_payload
    assert set(staged_rel_payload["phase_campaigns"].keys()) == {
        "PILOT",
        "DEVELOPMENT",
        "FINAL",
    }

    forbidden_suffixes = (".safetensors", ".bin", ".pem", ".key")
    leaked = [
        p.relative_to(staged_bundle_root).as_posix()
        for p in staged_bundle_root.rglob("*")
        if p.is_file() and p.name.endswith(forbidden_suffixes)
    ]
    assert leaked == []


def test_t12_gate_boundaries_g1_offline_verified_and_g2_to_g5_pending(
    tmp_path: Path,
) -> None:
    release_json_path = ROOT / "environment" / "nvidia" / "release.json"
    release_payload = json.loads(release_json_path.read_text(encoding="utf-8"))
    assert (
        release_payload["container_image"]["built_image_digest"]
        == "PENDING_DOCKER_DAEMON_BUILD"
    )
    # The weight digests are either not pinned yet or pinned for exactly the required files
    # (PP-2, lock-weights, done on 2026-11-17). Pinning does not clear a gate: the weights
    # themselves are verified on the host, so every G2 assertion below holds in both states.
    for model_key in ("main7b", "external3b"):
        model_entry = release_payload["models"][model_key]
        pinned_digests = model_entry["weight_file_digests"]
        assert pinned_digests == {} or (
            set(pinned_digests) == set(model_entry["required_weight_files"])
            and all(len(v) == 64 and set(v) <= set("0123456789abcdef") for v in pinned_digests.values())
        )

    desc_only = verify_release_and_receipt(
        release_json_path, repo_root=ROOT, descriptor_only=True
    )
    assert desc_only.descriptor_verified is True
    assert desc_only.release_ready is True
    assert desc_only.errors == ()

    full_check = verify_release_and_receipt(
        release_json_path,
        repo_root=ROOT,
        receipt_path=None,
        require_full_weights=True,
    )
    assert full_check.descriptor_verified is True
    assert full_check.release_ready is False
    assert "G2_DOCKER_IMAGE_BUILD" in full_check.pending_gates
    assert "G2_MODEL_WEIGHTS_VERIFICATION" in full_check.pending_gates
    assert "G2_PENDING_DOCKER_DAEMON_BUILD" in full_check.errors
    assert "MISSING_ASSET_ROOT_FOR_FULL_WEIGHTS" in full_check.errors

    empty_assets = tmp_path / "empty-assets"
    empty_assets.mkdir(parents=True, exist_ok=True)
    empty_assets_check = verify_release_and_receipt(
        release_json_path,
        repo_root=ROOT,
        receipt_path=None,
        asset_root=empty_assets,
        require_full_weights=True,
    )
    assert empty_assets_check.descriptor_verified is True
    assert empty_assets_check.release_ready is False
    assert "G2_MODEL_WEIGHTS_VERIFICATION" in empty_assets_check.pending_gates

    session_env_text = (ROOT / "environment" / "nvidia" / "session.env").read_text(
        encoding="utf-8"
    )
    assert "PENDING_DOCKER_DAEMON_BUILD" in session_env_text
    assert "PENDING_GPU_QUALIFICATION" in session_env_text

    handoff_text = (ROOT / "environment" / "nvidia" / "OPERATOR_HANDOFF.md").read_text(
        encoding="utf-8"
    )
    for step_idx in range(1, 14):
        marker = f"<!-- t7-step: O{step_idx:02d} -->"
        assert marker in handoff_text, f"Missing operator handoff step marker: {marker}"
    assert "reproduce_package_from_files" in handoff_text
    assert 'reproduction_mode="STRICT_VERIFIED_V3"' in handoff_text


def test_t12_acceptance_decision_and_closeout_reports_consistency() -> None:
    acceptance_path = (
        ROOT / "docs" / "decisions" / "2026-10-16-nvidia-remediation-acceptance.md"
    )
    assert acceptance_path.is_file(), (
        "Missing docs/decisions/2026-10-16-nvidia-remediation-acceptance.md"
    )
    acceptance_text = acceptance_path.read_text(encoding="utf-8")
    for req_idx in range(1, 22):
        req_id = f"R{req_idx:02d}"
        assert req_id in acceptance_text, f"Acceptance decision missing {req_id}"

    assert "OFFLINE_VERIFIED" in acceptance_text
    for pending_gate in ("G2", "G3", "G4", "G5"):
        assert pending_gate in acceptance_text
        assert re.search(rf"\b{pending_gate}\b[^\n]*PENDING", acceptance_text), (
            f"Acceptance decision must bind {pending_gate} to PENDING on the same line"
        )
    assert "scientific_acceptance = False" in acceptance_text
    forbidden_escalations = (
        "scientific_acceptance = True",
        "scientific_acceptance: true",
        "G2 = READY_TO_RENT",
        "G3 = MAIN_READY",
        "G4 = CAPTURE_COMPLETE",
        "G5 = SCIENTIFIC_DATA_SUFFICIENT",
    )
    for forbidden in forbidden_escalations:
        assert forbidden not in acceptance_text, (
            f"Forbidden gate escalation claim in acceptance decision: {forbidden}"
        )

    for reviewer_label in ("Reviewer 1", "Reviewer 2", "Reviewer 3"):
        assert reviewer_label in acceptance_text, (
            f"Acceptance decision missing sign-off for {reviewer_label}"
        )
    # re-pinned 2026-11-25 by scripts/sync_release_hashes.py: release cut for the signed uniform-cap amendment (2026-11-25); earlier: signed W-1 amendment (per-window minimum of 10 per-token times, counts recorded); earlier: T9-2g D-1 signal stop + G-1 export inventory (c3c38be), warm-up rule W-e (f0f4b42), budget scope B1-B4 (c6d79ef), T9 D2/D3 (9375062), CLI-path v4 schema gate (9e64e45), GPU-loosening env refused (30ed031), v4 allowlist (7526678), outstanding_cap one source (772cef2), open-file limit gate (6f61c6f), resolve-unconfirmed-stop (37fb9c6), r0 window keys refused (2e3ea53), default-only keys + NaN-safe digest (e00e024), second-source refusal (309a1e0), qualify failure bounds (e9cb5a5), pass 2e T5/T6/T11 + metric-names note M1/M2, T1 (8c1b3ec), T4 (8487619), pass 2d d69024cd/3e2fc001
    for required_digest in (
        "1ada8dfed6ec973d24d0c463b13af8e8bdba8d50bce9a6ce9e8a2670637edd2c",
        "bbc7f6ba2f4cbe50306e18e44440733e792d6d028375ed57c432417b8c8cdaef",
        "914f3a3521b8d1fcfae3442eac8471b2301535e90ad3d1cf8090abeab43cd3e0",
        "430b722e59bdfa0d83a564eecaf25c61a8cd18c970542db6ff70e1d280963349",
        "ac7b9576d9781f8d97c88cf5e229ea1617f7abd48b7192cd40682e8544b75839",
        *PROTECTED_HISTORICAL_CHECKPOINTS.values(),
    ):
        assert required_digest in acceptance_text, (
            f"Acceptance decision missing pinned SHA-256 digest {required_digest}"
        )

    reports_dir = ROOT / "results" / "reports" / "nvidia-remediation-v1"
    required_reports = (
        "t12-baseline.md",
        "t12-r01-r21-regression-matrix.md",
        "t12-full-suite-and-static-audit.md",
        "t12-reviewer1-runtime-authorization.md",
        "t12-reviewer2-measurement-source-patch.md",
        "t12-reviewer3-mathematics-statistics.md",
        "t12-implementation-report.md",
        "t12-limitations.md",
        "t12-test-results.json",
    )
    for report_name in required_reports:
        report_path = reports_dir / report_name
        assert report_path.is_file(), f"Missing T12 closeout report: {report_name}"
        assert report_path.stat().st_size > 0, f"Empty T12 closeout report: {report_name}"

    results_payload = json.loads(
        (reports_dir / "t12-test-results.json").read_text(encoding="utf-8")
    )
    assert isinstance(results_payload, dict)
    assert results_payload.get("scientific_acceptance") is False
    if "failed" in results_payload:
        assert results_payload["failed"] == 0
    if "skipped" in results_payload:
        assert results_payload["skipped"] == 0


_CACHED_ADEQUACY_SELECTION_FIXTURE: dict[str, object] | None = None


def _get_cached_adequacy_passing_selection_fixture() -> dict[str, object]:
    global _CACHED_ADEQUACY_SELECTION_FIXTURE
    if _CACHED_ADEQUACY_SELECTION_FIXTURE is not None:
        return _CACHED_ADEQUACY_SELECTION_FIXTURE

    import random

    import analysis.main.service_model as svc_mod
    from analysis.main.evaluate import (
        _online_mixture_quantile,
        build_queue_scenario,
        canonical_schedule_rows_sha256,
    )
    from analysis.main.queue_models import simulate_scenario_serial
    from analysis.main.service_model import online_service_moments
    from tests.analysis import t9_fixtures

    ds_t9 = t9_fixtures.build_synthetic_t9_dataset(
        seq_rows_per_mode=200,
        concurrent_rows_per_mode=20,
    )
    pre_len = fit_length(ds_t9.train_rows)
    pre_sel_init = select_service_family(
        ds_t9.train_rows,
        ds_t9.selection_rows,
        families=("gamma_q",),
        length_model=pre_len,
    )
    win_m_init = pre_sel_init.winning_model
    s0_fit_init = fit_s0(
        ds_t9.train_rows,
        winning_family=pre_sel_init.winning_family,
        length_model=pre_len,
    )
    assert s0_fit_init.s0_model is not None

    def _build_service_cycle_100(
        c_adm_val: int,
        q_adm_val: int,
        r_idx: int,
    ) -> list[float]:
        x_f = {
            "input_tokens": 128,
            "task_class": "SYNTHETIC_RETRIEVAL",
            "generation_mode": "FIXED_LENGTH",
        }
        z_f = {"c_adm": c_adm_val, "q_adm": q_adm_val}
        es, _ = online_service_moments(win_m_init, pre_len, x_f, z_f, 32)
        q05 = _online_mixture_quantile(win_m_init, pre_len, x_f, z_f, 32, 0.05)
        q10 = _online_mixture_quantile(win_m_init, pre_len, x_f, z_f, 32, 0.10)
        q50 = _online_mixture_quantile(win_m_init, pre_len, x_f, z_f, 32, 0.50)
        q90 = _online_mixture_quantile(win_m_init, pre_len, x_f, z_f, 32, 0.90)
        q95 = _online_mixture_quantile(win_m_init, pre_len, x_f, z_f, 32, 0.95)
        r_shift = (-0.008, 0.0, 0.008)[r_idx]
        n_in80 = (79, 80, 81)[r_idx]
        n_band90 = 10
        n_out90 = 100 - n_in80 - n_band90
        vals: list[float] = []
        for k in range(n_out90):
            if k % 2 == 0:
                vals.append(q05 * (0.70 + 0.02 * (k % 3)))
            else:
                vals.append(q95 * (1.15 + 0.02 * (k % 3)))
        for k in range(n_band90):
            if k % 2 == 0:
                vals.append(0.5 * (q05 + q10))
            else:
                vals.append(0.5 * (q90 + q95))
        target_sum = 100.0 * es * (1.0 + r_shift)
        rem_mean = (target_sum - sum(vals)) / n_in80
        lo_in = q10 + 0.08 * (q90 - q10)
        hi_in = q90 - 0.08 * (q90 - q10)
        mid_in = min(hi_in, max(lo_in, rem_mean if lo_in <= rem_mean <= hi_in else q50))
        half_span = min(mid_in - lo_in, hi_in - mid_in) * 0.65
        for k in range(n_in80):
            frac = (k / max(1, n_in80 - 1)) * 2.0 - 1.0
            vals.append(round(mid_in + frac * half_span, 6))
        interleaved = [0.0] * 100
        for k, v in enumerate(vals):
            sub_blk = k % 4
            pos_in_sub = k // 4
            interleaved[sub_blk * 25 + pos_in_sub] = round(float(v), 6)
        return interleaved

    selection_rows_all: list[dict[str, object]] = []
    for r_idx in range(3):
        rid = f"sel-e2-r{r_idx + 1}"
        svc_cycle = _build_service_cycle_100(2, 0, r_idx)
        for idx in range(2000):
            s_val = svc_cycle[(idx + (idx // 100) * 7) % 100]
            selection_rows_all.append(
                {
                    "attempt_index": idx,
                    "request_id": f"{rid}-req-{idx:05d}",
                    "run_id": rid,
                    "model_id": "main7b",
                    "stage": "E2",
                    "arrival_mode": "CONCURRENCY_CAP",
                    "split": "SELECTION",
                    "generation_mode": "FIXED_LENGTH",
                    "task_class": "SYNTHETIC_RETRIEVAL",
                    "completed": True,
                    "state_qualified": True,
                    "input_tokens": 128,
                    "output_max_tokens": 32,
                    "output_tokens": 32,
                    "c_adm": 2,
                    "q_adm": 0,
                    "wait_s": 0.0,
                    "service_s": s_val,
                    "total_s": s_val,
                }
            )

    x_s0 = {
        "input_tokens": 128,
        "task_class": "SYNTHETIC_RETRIEVAL",
        "generation_mode": "FIXED_LENGTH",
    }
    es0, _ = online_service_moments(
        s0_fit_init.s0_model, pre_len, x_s0, {"c_adm": 1, "q_adm": 0}, 32
    )
    lam_e3 = 0.75 / es0
    e3_sched_map: dict[str, str] = {}
    e3_prelim_by_run: dict[str, list[dict[str, object]]] = {}
    for r_idx in range(3):
        rid = f"sel-e3-075-r{r_idx + 1}"
        rng_sched = random.Random(9100 + r_idx)
        cur_off = 0.0
        sched_rows_r: list[dict[str, object]] = []
        recs_r: list[dict[str, object]] = []
        svc_cycle = _build_service_cycle_100(1, 0, r_idx)
        for idx in range(10000):
            if idx > 0:
                cur_off += rng_sched.expovariate(lam_e3)
            off_s = round(cur_off, 6)
            req_id = f"{rid}-req-{idx:05d}"
            sched_rows_r.append(
                {
                    "attempt_index": idx,
                    "request_id": req_id,
                    "phase": "MEASUREMENT",
                    "planned_offset_s": off_s,
                    "input_tokens": 128,
                    "output_max_tokens": 32,
                    "task_class": "SYNTHETIC_RETRIEVAL",
                    "generation_mode": "FIXED_LENGTH",
                }
            )
            s_val = svc_cycle[(idx + (idx // 100) * 7) % 100]
            recs_r.append(
                {
                    "attempt_index": idx,
                    "request_id": req_id,
                    "run_id": rid,
                    "model_id": "main7b",
                    "stage": "E3",
                    "arrival_mode": "POISSON_RHO",
                    "rho_target": 0.75,
                    "planned_rate_rps": lam_e3,
                    "split": "SELECTION",
                    "phase": "MEASUREMENT",
                    "planned_offset_s": off_s,
                    "arrival_s": off_s,
                    # Gap 8B (8B-1): run-level drain evidence replicated on SELECTION records.
                    "drain_evidence": {"drained": True, "active_after_drain": 0, "waiting_after_drain": 0},
                    "generation_mode": "FIXED_LENGTH",
                    "task_class": "SYNTHETIC_RETRIEVAL",
                    "completed": True,
                    "state_qualified": True,
                    "input_tokens": 128,
                    "output_max_tokens": 32,
                    "output_tokens": 32,
                    "c_adm": 1,
                    "q_adm": 0,
                    "wait_s": 0.0,
                    "service_s": s_val,
                    "total_s": s_val,
                }
            )
        e3_sched_map[rid] = canonical_schedule_rows_sha256(sched_rows_r)
        e3_prelim_by_run[rid] = recs_r

    e3_queue_policy = QueuePolicy(
        mc_replications=10,
        base_seed=20261013,
        final_schedule_sha256_by_run=dict(e3_sched_map),
    )
    s0_spec_128_32 = svc_mod.service_distribution_spec(
        s0_fit_init.s0_model, x_s0, {"c_adm": 1, "q_adm": 0}, 32
    )

    def _fast_s0_sampler(_att: object, rng_i: random.Random) -> float:
        return float(svc_mod.sample_distribution(s0_spec_128_32, rng_i))

    for r_idx in range(3):
        rid = f"sel-e3-075-r{r_idx + 1}"
        recs_r = e3_prelim_by_run[rid]
        sc_r = build_queue_scenario(
            {
                "run_id": rid,
                "model_id": "main7b",
                "stage": "E3",
                "arrival_mode": "POISSON_RHO",
                "rho_target": 0.75,
                "planned_rate_rps": lam_e3,
                "schedule_sha256": e3_sched_map[rid],
                "planned_schedule": [
                    {
                        "attempt_index": int(r["attempt_index"]),
                        "request_id": str(r["request_id"]),
                        "phase": "MEASUREMENT",
                        "planned_offset_s": float(r["planned_offset_s"]),
                        "input_tokens": 128,
                        "output_max_tokens": 32,
                        "task_class": "SYNTHETIC_RETRIEVAL",
                        "generation_mode": "FIXED_LENGTH",
                    }
                    for r in recs_r
                ],
                "records": recs_r,
            },
            queue_policy=e3_queue_policy,
        )
        q1_pred = simulate_scenario_serial(
            sc_r,
            _fast_s0_sampler,
            policy=e3_queue_policy,
            deadlines_s=(0.5, 1.0, 2.0),
        ).to_payload()
        r_shift = (-0.008, 0.0, 0.008)[r_idx]
        mean_t_target = float(q1_pred["mean_total_s"]) * (1.0 + r_shift)
        p95_t_target = float(q1_pred["p95_total_s"]) * (1.0 + r_shift)
        p99_t_target = float(q1_pred["p99_total_s"]) * (1.0 + r_shift)
        dl_probs = {
            float(k): 1.0 - float(v)
            for k, v in q1_pred["miss_prob_by_deadline"].items()  # type: ignore[union-attr]
        }

        t_sorted_100 = [0.0] * 100
        c05 = min(93, max(1, round(dl_probs[0.5] * 100.0) + (-1, 0, 1)[r_idx]))
        c10 = min(94, max(c05 + 1, round(dl_probs[1.0] * 100.0) + (-1, 0, 1)[r_idx]))
        for k in range(100):
            if k < c05:
                t_sorted_100[k] = 0.22 + 0.26 * (k / max(1, c05 - 1))
            elif k < c10:
                t_sorted_100[k] = 0.52 + 0.46 * ((k - c05) / max(1, c10 - c05 - 1))
            elif k < 94:
                t_sorted_100[k] = 1.02 + (p95_t_target - 1.04) * ((k - c10) / max(1, 93 - c10))
            elif k in (94, 95):
                t_sorted_100[k] = p95_t_target
            elif k in (96, 97):
                t_sorted_100[k] = 0.5 * (p95_t_target + p99_t_target)
            else:
                t_sorted_100[k] = p99_t_target
        cur_mean = sum(t_sorted_100) / 100.0
        delta_sum = (mean_t_target - cur_mean) * 100.0
        n_adj = max(1, min(c05, 70))
        for k in range(n_adj):
            t_sorted_100[k] = min(0.485, max(0.18, t_sorted_100[k] + delta_sum / n_adj))
        t_cycle_100 = [0.0] * 100
        for k, tv in enumerate(t_sorted_100):
            t_cycle_100[(k % 4) * 25 + (k // 4)] = round(float(tv), 6)

        for idx, rec in enumerate(recs_r):
            s_v = float(rec["service_s"])
            t_v = max(s_v, t_cycle_100[idx % 100])
            if dl_probs[2.0] > 0.99 and idx < (r_idx + 1) * 5:
                t_v = max(t_v, 2.005)
            rec["total_s"] = round(t_v, 6)
            rec["wait_s"] = round(max(0.0, t_v - s_v), 6)
        selection_rows_all.extend(recs_r)

    selection_records = tuple(selection_rows_all)
    pre_sel = select_service_family(
        ds_t9.train_rows,
        selection_records,
        families=(
            "token_linear",
            "lognormal",
            "gamma",
            "weibull",
            "lognormal_q",
            "gamma_q",
            "weibull_q",
        ),
        length_model=pre_len,
    )
    train_split_sha256 = hashlib.sha256(
        json.dumps(
            list(ds_t9.train_rows),
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        ).encode("utf-8")
    ).hexdigest()
    selection_split_sha256 = hashlib.sha256(
        json.dumps(
            list(selection_records),
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        ).encode("utf-8")
    ).hexdigest()
    selection_run_ids = sorted({str(r["run_id"]) for r in selection_records})
    base_selection_provenance = {
        "train_split_sha256": train_split_sha256,
        "selection_split_sha256": selection_split_sha256,
        "train_run_ids": sorted({str(r["run_id"]) for r in ds_t9.train_rows}),
        "selection_run_ids": selection_run_ids,
        "evidence_kind": "EMPIRICAL_GPU_VERIFIED",
    }
    _CACHED_ADEQUACY_SELECTION_FIXTURE = {
        "ds_t9": ds_t9,
        "pre_len": pre_len,
        "pre_sel": pre_sel,
        "selection_records": selection_records,
        "e3_sched_map": e3_sched_map,
        "train_split_sha256": train_split_sha256,
        "selection_split_sha256": selection_split_sha256,
        "selection_run_ids": selection_run_ids,
        "base_selection_provenance": base_selection_provenance,
    }
    return _CACHED_ADEQUACY_SELECTION_FIXTURE


def test_t12_operator_handoff_and_acceptance_checklist_api_and_cli_contract(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # 1. Verify build-release.sh case "$1" flag parser contract and ensure neither
    #    acceptance doc nor OPERATOR_HANDOFF.md references stale flags/filenames/schemas.
    build_release_sh = ROOT / "environment" / "nvidia" / "build-release.sh"
    build_release_text = build_release_sh.read_text(encoding="utf-8")
    allowed_build_release_flags = set(
        re.findall(r"^\s*(--[a-z0-9-]+)\)", build_release_text, flags=re.MULTILINE)
    )
    assert allowed_build_release_flags == {
        "--verify-context-only",
        "--stage-only",
        "--release",
        "--out-dir",
        "--receipt-out",
    }

    res = subprocess.run(
        ["bash", str(build_release_sh), "--package-transfer", str(tmp_path / "out")],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert res.returncode == 2
    assert "Unknown argument: --package-transfer" in res.stderr

    acceptance_text = (
        ROOT / "docs" / "decisions" / "2026-10-16-nvidia-remediation-acceptance.md"
    ).read_text(encoding="utf-8")
    handoff_text = (
        ROOT / "environment" / "nvidia" / "OPERATOR_HANDOFF.md"
    ).read_text(encoding="utf-8")

    for doc_name, doc_text in (
        ("2026-10-16-nvidia-remediation-acceptance.md", acceptance_text),
        ("OPERATOR_HANDOFF.md", handoff_text),
    ):
        for line in doc_text.splitlines():
            if "build-release.sh" in line:
                for span in re.findall(r"`([^`]+)`", line):
                    if "build-release.sh" in span or span.startswith("--"):
                        for flag in re.findall(r"--[a-z0-9-]+", span):
                            assert flag in allowed_build_release_flags, (
                                f"{doc_name} documents unsupported build-release.sh flag: {flag}"
                            )

    forbidden_stale_tokens = (
        "--package-transfer",
        "release-verification-receipt.json",
        "prepare-operator-inputs.py stage --stage",
        "-raw-bundle.tar",
        "verified=True",
        '"verified": true',
    )
    for doc_name, doc_text in (
        ("2026-10-16-nvidia-remediation-acceptance.md", acceptance_text),
        ("OPERATOR_HANDOFF.md", handoff_text),
    ):
        for stale_token in forbidden_stale_tokens:
            assert stale_token not in doc_text, (
                f"{doc_name} contains stale/nonexistent CLI/API token: {stale_token}"
            )

    # 2. Verify O01-O13 step order and contract alignment between acceptance checklist
    #    and OPERATOR_HANDOFF.md, plus parser contract on CLI flags.
    step_lines: dict[str, tuple[int, str]] = {}
    for line_no, line in enumerate(acceptance_text.splitlines(), start=1):
        match = re.match(r"^\s*-\s*\*\*`(O\d{2})`", line)
        if match:
            step_id = match.group(1)
            assert step_id not in step_lines, f"Duplicate {step_id} bullet in acceptance doc"
            step_lines[step_id] = (line_no, line)

    expected_steps = [f"O{i:02d}" for i in range(1, 14)]
    assert list(step_lines.keys()) == expected_steps
    line_numbers = [step_lines[s][0] for s in expected_steps]
    assert line_numbers == sorted(line_numbers)

    assert "release-check" in step_lines["O01"][1]
    assert "--descriptor-only" in step_lines["O01"][1]
    assert "package_release_transfer_bundle" in step_lines["O02"][1]
    assert "release-check" in step_lines["O03"][1]
    assert "prepare-assets" in step_lines["O04"][1]
    assert "prepared-assets-receipt.json" in step_lines["O04"][1]
    assert "paper1ctl release-check" in step_lines["O05"][1]
    assert "--receipt" in step_lines["O05"][1]
    assert "--require-full-weights" in step_lines["O05"][1]
    assert "paper1ctl preflight" in step_lines["O06"][1]
    assert "--scope qualify" in step_lines["O07"][1]
    assert "paper1ctl qualify" in step_lines["O07"][1]
    assert "--scope estimate" in step_lines["O08"][1]
    assert "paper1ctl estimate" in step_lines["O08"][1]
    assert "candidate-main" in step_lines["O09"][1]
    assert "paper1ctl freeze" in step_lines["O09"][1]
    assert "paper1ctl collect" in step_lines["O10"][1]
    assert "paper1ctl status" in step_lines["O10"][1]
    assert "paper1ctl verify" in step_lines["O10"][1]
    assert "--measurement-only" in step_lines["O10"][1]
    o11_text = step_lines["O11"][1]
    assert "paper1ctl stop-owned" in o11_text
    assert "paper1ctl export" in o11_text
    assert o11_text.index("paper1ctl stop-owned") < o11_text.index("paper1ctl export")
    assert "<campaign_id>.tar" in o11_text
    assert "paper1ctl verify-copy" in step_lines["O12"][1]
    assert "paper1-nvidia-copy-receipt-v2" in step_lines["O12"][1]
    assert 'state == "COPY_VERIFIED"' in step_lines["O12"][1]
    assert "PAPER1_LOCAL_COPY_RECEIPT" in step_lines["O13"][1]

    paper1ctl_parser = build_paper1ctl_parser()
    prep_path = ROOT / "environment" / "nvidia" / "prepare-operator-inputs.py"
    spec = importlib.util.spec_from_file_location("prepare_operator_inputs", prep_path)
    assert spec is not None and spec.loader is not None
    prep_mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(prep_mod)
    prep_parser = prep_mod.build_parser()

    parsed_paper1ctl = 0
    parsed_prep = 0
    for step_id in expected_steps:
        _, step_text = step_lines[step_id]
        for code_span in re.findall(r"`([^`]+)`", step_text):
            tokens = shlex.split(code_span)
            if not tokens:
                continue
            cmd0 = tokens[0]
            if cmd0.endswith("paper1ctl") and len(tokens) >= 3:
                paper1ctl_parser.parse_args(tokens[1:])
                parsed_paper1ctl += 1
            elif (
                len(tokens) >= 3
                and tokens[0] == "python3"
                and "prepare-operator-inputs.py" in tokens[1]
            ):
                prep_parser.parse_args(tokens[2:])
                parsed_prep += 1

    assert parsed_paper1ctl >= 12
    assert parsed_prep == 3

    # 3. Verify evaluate_final_from_files, generate_reproducible_tables_and_figures,
    #    reproduce_package_from_files, and post-capture analysis model freeze contract.
    eval_sig = inspect.signature(evaluate_final_from_files)
    assert tuple(eval_sig.parameters) == (
        "manifest_path",
        "receipt_path",
        "final_paths",
        "expected_receipt_sha256",
    )
    assert (
        eval_sig.parameters["expected_receipt_sha256"].kind
        == inspect.Parameter.KEYWORD_ONLY
    )

    from analysis.main.evaluate import (
        compute_fitted_model_sha256,
        evaluate_selection_adequacy,
        verify_selection_adequacy_report,
    )
    from paper1.nvidia_contract import (
        compute_shared_calibration_config_sha256,
        load_campaign,
    )
    from paper1.nvidia_evidence import (
        extract_development_manifest_provenance,
        verify_final_model_freeze_bundle,
    )

    tracked_callables = {
        "fit_length": fit_length,
        "select_service_family": select_service_family,
        "check_model_b_escalation_gate": check_model_b_escalation_gate,
        "fit_s0": fit_s0,
        "compute_fitted_model_sha256": compute_fitted_model_sha256,
        "extract_development_manifest_provenance": extract_development_manifest_provenance,
        "evaluate_selection_adequacy": evaluate_selection_adequacy,
        "verify_selection_adequacy_report": verify_selection_adequacy_report,
        "compute_analysis_source_digests": compute_analysis_source_digests,
        "build_default_feature_policy": build_default_feature_policy,
        "build_t10_evaluation_policy": build_t10_evaluation_policy,
        "s0_identity_payload": s0_identity_payload,
        "FreezeContext": FreezeContext,
        "UncertaintyPolicy": UncertaintyPolicy,
        "freeze_models": freeze_models,
        "write_frozen_model_bundle": write_frozen_model_bundle,
        "verify_final_model_freeze_bundle": verify_final_model_freeze_bundle,
        "evaluate_final_from_files": evaluate_final_from_files,
        "generate_reproducible_tables_and_figures": generate_reproducible_tables_and_figures,
        "reproduce_package_from_files": reproduce_package_from_files,
    }

    python_blocks = re.findall(r"```python\n(.*?)```", handoff_text, flags=re.DOTALL)
    assert len(python_blocks) >= 1
    seen_calls_in_handoff: set[str] = set()
    for block in python_blocks:
        tree = ast.parse(block)
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                fn_name = node.func.id
                if fn_name in tracked_callables:
                    sig = inspect.signature(tracked_callables[fn_name])
                    pos_args = [None] * len(node.args)
                    kw_args = {
                        kw.arg: None for kw in node.keywords if kw.arg is not None
                    }
                    sig.bind(*pos_args, **kw_args)
                    seen_calls_in_handoff.add(fn_name)

    assert seen_calls_in_handoff == set(tracked_callables.keys())

    # 3b. Execute the extracted post-O13 Python snippet from OPERATOR_HANDOFF.md end-to-end
    #     against synthetic TRAIN, SELECTION, and FINAL fixtures inside tmp_path.
    from tests.analysis import t10_fixtures
    from tests.analysis.test_evaluation import _build_t11_fast_v3_fixture

    cached_sel_fx = _get_cached_adequacy_passing_selection_fixture()
    ds_t9 = cached_sel_fx["ds_t9"]  # type: ignore[assignment]
    pre_sel = cached_sel_fx["pre_sel"]  # type: ignore[assignment]
    selection_records = cached_sel_fx["selection_records"]  # type: ignore[assignment]
    e3_sched_map = cached_sel_fx["e3_sched_map"]  # type: ignore[assignment]
    selection_provenance = dict(cached_sel_fx["base_selection_provenance"])  # type: ignore[arg-type]

    _, _, bundles_emp, _, _, _ = _build_t11_fast_v3_fixture(
        evidence_kind="EMPIRICAL_GPU_VERIFIED",
        include_e3_tail=False,
        include_e5_zero_shot=True,
        explicit_metadata=True,
    )
    e3_bundles = [b for b in bundles_emp if b.get("stage") == "E3"]
    e5_bundles = [b for b in bundles_emp if b.get("stage") == "E5"]
    e4_bundles = []
    sched_map: dict[str, str] = dict(e3_sched_map)
    for b in e3_bundles:
        sched_map[str(b["run_id"])] = str(b["schedule_sha256"])
    for b in e5_bundles:
        sched_map[str(b["run_id"])] = str(b["schedule_sha256"])
    for idx, b in enumerate(e3_bundles):
        b4 = json.loads(json.dumps(b))
        b4["run_id"] = f"t11_e4_040_r{idx + 1}"
        b4["stage"] = "E4"
        e4_bundles.append(b4)
        sched_map[str(b4["run_id"])] = str(b4["schedule_sha256"])

    sealed_dir = tmp_path / "results" / "nvidia-campaign-v1" / "unpacked" / "sealed-final"
    sealed_dir.mkdir(parents=True, exist_ok=True)
    manifest_dir = tmp_path / "results" / "nvidia-campaign-v1" / "unpacked" / "manifest"
    manifest_dir.mkdir(parents=True, exist_ok=True)
    dev_shared_cal_sha = compute_shared_calibration_config_sha256(
        load_campaign(ROOT / "configs" / "nvidia-campaign-v2-dev.toml")
    )
    from paper1.nvidia_calibration import (
        CalibrationConfig,
        DeadlineCalibrationRun,
        ProbeObservation,
        SkeletonSchedule,
        capacity_search,
        freeze_rates_and_deadlines,
    )
    from paper1.nvidia_evidence import build_main_manifest
    from paper1.nvidia_qualification import make_overhead_fixture, run_qualification

    t12_src_sha = "1" * 64
    t12_cfg_sha = "2" * 64
    t12_rt_sha = "3" * 64
    t12_raw_inv = {"qualification/overhead.json": "6" * 64}
    t12_qual_fix = make_overhead_fixture(
        cb_ratio=1.01,
        ba_ratio=1.00,
        source_sha256=t12_src_sha,
        config_sha256=t12_cfg_sha,
        runtime_sha256=t12_rt_sha,
        raw_file_inventory=t12_raw_inv,
    )
    t12_qual_rep = run_qualification(t12_qual_fix.config, t12_qual_fix.backend)

    class _T12SimpleProbe:
        def __init__(self, r0: float) -> None:
            self._r0 = r0

        def measure_closed_loop_r0(self) -> float:
            return self._r0

        def run_poisson_probe(self, rate_rps: float) -> ProbeObservation:
            return ProbeObservation(
                rate_rps=rate_rps,
                attempted_requests=1200,
                completed_requests=1200 if rate_rps <= self._r0 * 1.25 else 900,
                model_or_server_errors=0,
                safety_cap_reached=False,
                dispatch_lag_p99_s=0.001,
                window_mean_q=(1.0, 1.1, 1.2, 1.2)
                if rate_rps <= self._r0 * 1.25
                else (2.0, 8.0, 15.0, 30.0),
                resource_samples_count=120,
            )

    t12_cap_main = capacity_search(
        _T12SimpleProbe(12.0 / 1.25),
        CalibrationConfig(
            model_id="main7b",
            operator_cost_approved=True,
            source_sha256=t12_src_sha,
            config_sha256=t12_cfg_sha,
            runtime_sha256=t12_rt_sha,
            raw_file_inventory=t12_raw_inv,
        ),
    )
    t12_dl_main = DeadlineCalibrationRun(
        model_id="main7b",
        stage="DEADLINE-CAL",
        seed=101,
        attempted_requests=1100,
        completed_requests=1050,
        engine_total_ms=(500.0,) * 850 + (1000.0,) * 200,
        source_sha256="3" * 64,
    )
    t12_skel = SkeletonSchedule(
        run_id="E3-rho040-s11",
        model_id="main7b",
        stage="E3",
        rho_nominal=0.40,
        unit_arrival_offsets_s=(0.5, 1.5, 3.0),
        skeleton_sha256="a" * 64,
    )
    t12_freeze = freeze_rates_and_deadlines(
        {"main7b": t12_cap_main},
        {"main7b": t12_dl_main},
        (t12_skel,),
        operator_cost_approved=True,
    )
    valid_dev_main_manifest = build_main_manifest(
        campaign_id="nvidia-campaign-v2-dev",
        qualification_report=t12_qual_rep,
        capacity_reports={"main7b": t12_cap_main},
        scenario_freeze=t12_freeze,
        source_sha256=t12_src_sha,
        config_sha256=t12_cfg_sha,
        runtime_sha256=t12_rt_sha,
        raw_file_inventory=t12_raw_inv,
        max_seconds=36000.0,
        max_usd=100.0,
        contract_mode="DEVELOPMENT",
        shared_calibration_config_sha256=dev_shared_cal_sha,
    )

    # Verify fail-closed enforcement on extract_development_manifest_provenance:
    # 1. Stub dictionary missing schema/hash/evidence is rejected
    with pytest.raises(
        ValueError, match="unsupported or unverified manifest schema_version"
    ):
        extract_development_manifest_provenance(
            {
                "campaign_id": "nvidia-campaign-v2-dev",
                "contract_mode": "DEVELOPMENT",
                "shared_calibration_config_sha256": "a" * 64,
            }
        )
    # 2. Full manifest missing manifest_sha256 is rejected
    manifest_no_hash = {
        k: v for k, v in valid_dev_main_manifest.items() if k != "manifest_sha256"
    }
    with pytest.raises(ValueError, match="manifest.manifest_sha256"):
        extract_development_manifest_provenance(manifest_no_hash)
    # 3. Full manifest with tampered manifest_sha256 is rejected
    with pytest.raises(ValueError, match="manifest_sha256 mismatch"):
        extract_development_manifest_provenance(
            {**valid_dev_main_manifest, "manifest_sha256": "f" * 64}
        )
    # 4. Valid DEVELOPMENT manifest succeeds
    assert extract_development_manifest_provenance(valid_dev_main_manifest) == {
        "source_phase": "DEVELOPMENT",
        "source_campaign_id": "nvidia-campaign-v2-dev",
        "shared_calibration_config_sha256": dev_shared_cal_sha,
    }

    (manifest_dir / "main-manifest.json").write_text(
        json.dumps(valid_dev_main_manifest, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )

    queue_policy = QueuePolicy(
        mc_replications=10,
        base_seed=20261013,
        final_schedule_sha256_by_run=sched_map,
    )

    selection_evidence = t10_fixtures.make_selection_evidence_strong_reduction(
        n_runs=3, n_per_run=40, reduction=0.04
    )
    adequacy_report_path = (
        tmp_path / "results" / "nvidia-campaign-v1" / "selection-adequacy-main7b.json"
    )

    monkeypatch.chdir(tmp_path)

    # First verify all blocked cases BEFORE writing valid FINAL files:
    # poison sealed-final files and spy on freeze_models / evaluate_final_from_files
    # to prove that when blocked, neither freeze_models is called nor FINAL is read.
    for fn in ("e3-final.json", "e4-final.json", "e5-final.json"):
        (sealed_dir / fn).write_text("{UNREADABLE_POISON_FINAL", encoding="utf-8")

    import analysis.main.evaluate as eval_mod
    import analysis.main.service_model as svc_mod

    freeze_calls = 0
    final_eval_calls = 0
    orig_freeze_models = svc_mod.freeze_models
    orig_eval_final = eval_mod.evaluate_final_from_files

    def _spy_freeze_models(*args: object, **kwargs: object) -> object:
        nonlocal freeze_calls
        freeze_calls += 1
        return orig_freeze_models(*args, **kwargs)  # type: ignore[arg-type]

    def _spy_eval_final(*args: object, **kwargs: object) -> object:
        nonlocal final_eval_calls
        final_eval_calls += 1
        return orig_eval_final(*args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(svc_mod, "freeze_models", _spy_freeze_models)
    monkeypatch.setattr(eval_mod, "evaluate_final_from_files", _spy_eval_final)

    # Blocked 1: missing selection-adequacy-main7b.json artifact (when generation is not enabled)
    if adequacy_report_path.exists():
        adequacy_report_path.unlink()
    with pytest.raises(RuntimeError, match="Missing verifiable SELECTION adequacy report artifact"):
        exec(  # noqa: S102
            python_blocks[0],
            {
                "train_records": ds_t9.train_rows,
                "selection_records": selection_records,
                "expected_selection_adequacy_sha256": "c" * 64,
                "queue_policy": queue_policy,
                "selection_provenance": selection_provenance,
            },
        )

    # Blocked 2: generate valid selection-adequacy-main7b.json directly from SELECTION pipeline
    # (build_selection_adequacy_from_selection=True), verify it passes §16 adequacy, and halt at
    # Model B escalation gate BEFORE freeze_models or FINAL.
    with pytest.raises(RuntimeError, match="Model B escalation gate triggered on SELECTION"):
        exec(  # noqa: S102
            python_blocks[0],
            {
                "train_records": ds_t9.train_rows,
                "selection_records": selection_records,
                "build_selection_adequacy_from_selection": True,
                "expected_selection_adequacy_sha256": None,
                "selection_evidence": t10_fixtures.make_selection_evidence_strong_reduction(
                    n_runs=3, n_per_run=40, reduction=0.20
                ),
                "queue_policy": queue_policy,
                "selection_provenance": selection_provenance,
            },
        )
    assert adequacy_report_path.is_file()
    baseline_adequacy_payload = json.loads(adequacy_report_path.read_text(encoding="utf-8"))
    valid_adeq_sha = hashlib.sha256(adequacy_report_path.read_bytes()).hexdigest()

    def _write_mutated_adequacy_payload(mutator: object) -> str:
        payload = json.loads(json.dumps(baseline_adequacy_payload))
        if callable(mutator):
            mutator(payload)
        elif isinstance(mutator, dict):
            payload.update(mutator)
        raw_bytes = json.dumps(payload, indent=2, sort_keys=True).encode("utf-8")
        adequacy_report_path.write_bytes(raw_bytes)
        return hashlib.sha256(raw_bytes).hexdigest()

    # Blocked 3: SHA-256 anchor mismatches
    with pytest.raises(RuntimeError, match="SELECTION adequacy report SHA-256 mismatch"):
        exec(  # noqa: S102
            python_blocks[0],
            {
                "train_records": ds_t9.train_rows,
                "selection_records": selection_records,
                "expected_selection_adequacy_sha256": "0" * 64,
                "queue_policy": queue_policy,
                "selection_provenance": selection_provenance,
            },
        )

    # Blocked 4: report with bare {"status": "PASS"} targets (missing measured values and intervals)
    bare_pass_sha = _write_mutated_adequacy_payload(
        {
            "pipeline_targets": {
                "mean_latency": {"status": "PASS"},
                "p95_latency": {"status": "PASS"},
                "p99_latency": {"status": "PASS"},
                "deadline_completion_probability": {"status": "PASS"},
                "calibration_coverage": {"status": "PASS"},
                "residual_diagnostics": {"status": "PASS", "flagged": False, "adjacent_biased_strata": []},
            }
        }
    )
    with pytest.raises(RuntimeError, match="Model A SELECTION pipeline adequacy evidence failed"):
        exec(  # noqa: S102
            python_blocks[0],
            {
                "train_records": ds_t9.train_rows,
                "selection_records": selection_records,
                "expected_selection_adequacy_sha256": bare_pass_sha,
                "queue_policy": queue_policy,
                "selection_provenance": selection_provenance,
            },
        )

    # Blocked 5: report claims status=PASS and ADEQUATE_IN_DECLARED_REGION, but interval straddles threshold
    def _straddle_mean_interval(p: dict[str, object]) -> None:
        pt_map = p["pipeline_targets"]  # type: ignore[index]
        mean_entry = pt_map["mean_latency"]  # type: ignore[index]
        mean_entry["interval"]["lower"] = -0.04  # type: ignore[index]
        mean_entry["interval"]["upper"] = 0.14  # type: ignore[index]

    straddle_sha = _write_mutated_adequacy_payload(_straddle_mean_interval)
    with pytest.raises(RuntimeError, match="Model A SELECTION pipeline adequacy evidence failed"):
        exec(  # noqa: S102
            python_blocks[0],
            {
                "train_records": ds_t9.train_rows,
                "selection_records": selection_records,
                "expected_selection_adequacy_sha256": straddle_sha,
                "queue_policy": queue_policy,
                "selection_provenance": selection_provenance,
            },
        )

    # Blocked 6: report has the SAME winning_family, but belongs to a different fitted model (fitted_model_sha256 mismatch)
    diff_model_sha = _write_mutated_adequacy_payload(
        {
            "winning_family": pre_sel.winning_family,
            "fitted_model_sha256": "f" * 64,
        }
    )
    with pytest.raises(RuntimeError, match="Model A SELECTION pipeline adequacy evidence failed"):
        exec(  # noqa: S102
            python_blocks[0],
            {
                "train_records": ds_t9.train_rows,
                "selection_records": selection_records,
                "expected_selection_adequacy_sha256": diff_model_sha,
                "queue_policy": queue_policy,
                "selection_provenance": selection_provenance,
            },
        )

    # Blocked 7: report belongs to a different SELECTION dataset (selection_split_sha256 mismatch)
    diff_data_sha = _write_mutated_adequacy_payload({"selection_split_sha256": "e" * 64})
    with pytest.raises(RuntimeError, match="Model A SELECTION pipeline adequacy evidence failed"):
        exec(  # noqa: S102
            python_blocks[0],
            {
                "train_records": ds_t9.train_rows,
                "selection_records": selection_records,
                "expected_selection_adequacy_sha256": diff_data_sha,
                "queue_policy": queue_policy,
                "selection_provenance": selection_provenance,
            },
        )

    # Blocked 8: report bound to a different QueuePolicy (mc_replications=99 != 10)
    diff_qp_sha = _write_mutated_adequacy_payload(
        {
            "queue_policy": QueuePolicy(
                mc_replications=99,
                base_seed=20261013,
                final_schedule_sha256_by_run=sched_map,
            ).to_payload()
        }
    )
    with pytest.raises(RuntimeError, match="Model A SELECTION pipeline adequacy evidence failed"):
        exec(  # noqa: S102
            python_blocks[0],
            {
                "train_records": ds_t9.train_rows,
                "selection_records": selection_records,
                "expected_selection_adequacy_sha256": diff_qp_sha,
                "queue_policy": queue_policy,
                "selection_provenance": selection_provenance,
            },
        )

    assert freeze_calls == 0
    assert final_eval_calls == 0
    assert not (tmp_path / "results" / "nvidia-campaign-v1" / "frozen-models-main7b").exists()

    # Restore the pipeline-generated valid selection-adequacy-main7b.json and valid sealed-final files
    valid_adeq_sha = _write_mutated_adequacy_payload({})
    (sealed_dir / "e3-final.json").write_text(json.dumps(e3_bundles), encoding="utf-8")
    (sealed_dir / "e4-final.json").write_text(json.dumps(e4_bundles), encoding="utf-8")
    (sealed_dir / "e5-final.json").write_text(json.dumps(e5_bundles), encoding="utf-8")

    # Valid Path 1: Model B NOT_EVALUATED (selection_evidence omitted) + verified Model A adequacy
    gate_calls = 0
    orig_gate = eval_mod.check_model_b_escalation_gate

    def _spy_gate(*args: object, **kwargs: object) -> object:
        nonlocal gate_calls
        gate_calls += 1
        return orig_gate(*args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(eval_mod, "check_model_b_escalation_gate", _spy_gate)
    exec_ns_not_evaluated: dict[str, object] = {
        "train_records": ds_t9.train_rows,
        "selection_records": selection_records,
        "expected_selection_adequacy_sha256": valid_adeq_sha,
        "queue_policy": queue_policy,
        "selection_provenance": selection_provenance,
    }
    exec(python_blocks[0], exec_ns_not_evaluated)  # noqa: S102
    assert gate_calls == 0
    manifest_not_eval = json.loads(
        (tmp_path / "results" / "nvidia-campaign-v1" / "frozen-models-main7b" / "manifest.json").read_text(
            encoding="utf-8"
        )
    )
    assert (
        manifest_not_eval["freeze_context"]["selection_provenance"]["model_b_status"]
        == "NOT_EVALUATED"
    )
    assert (
        manifest_not_eval["freeze_context"]["selection_provenance"]["selection_adequacy_report_sha256"]
        == valid_adeq_sha
    )
    assert (
        manifest_not_eval["freeze_context"]["selection_provenance"]["fitted_model_sha256"]
        == baseline_adequacy_payload["fitted_model_sha256"]
    )

    shutil.rmtree(tmp_path / "results" / "nvidia-campaign-v1" / "frozen-models-main7b")
    shutil.rmtree(tmp_path / "results" / "nvidia-campaign-v1" / "eval-v3")
    shutil.rmtree(tmp_path / "results" / "nvidia-campaign-v1" / "reproduced-v3")

    # Valid Path 2: Model B INCONCLUSIVE (< 3 clusters -> escalate_to_model_b=False, decision=INCONCLUSIVE)
    # Must preserve INCONCLUSIVE and record limitation, never reinterpreting as NOT_SUPPORTED.
    exec_ns_inconclusive: dict[str, object] = {
        "train_records": ds_t9.train_rows,
        "selection_records": selection_records,
        "expected_selection_adequacy_sha256": valid_adeq_sha,
        "selection_evidence": t10_fixtures.make_selection_evidence_strong_reduction(
            n_runs=2, n_per_run=40, reduction=0.20
        ),
        "queue_policy": queue_policy,
        "selection_provenance": selection_provenance,
    }
    exec(python_blocks[0], exec_ns_inconclusive)  # noqa: S102
    assert gate_calls == 1
    manifest_inconc = json.loads(
        (tmp_path / "results" / "nvidia-campaign-v1" / "frozen-models-main7b" / "manifest.json").read_text(
            encoding="utf-8"
        )
    )
    assert (
        manifest_inconc["freeze_context"]["selection_provenance"]["model_b_status"]
        == "INCONCLUSIVE"
    )
    assert "INSUFFICIENT_CLUSTERS" in (
        manifest_inconc["freeze_context"]["selection_provenance"]["model_b_limitation"]
    )

    shutil.rmtree(tmp_path / "results" / "nvidia-campaign-v1" / "frozen-models-main7b")
    shutil.rmtree(tmp_path / "results" / "nvidia-campaign-v1" / "eval-v3")
    shutil.rmtree(tmp_path / "results" / "nvidia-campaign-v1" / "reproduced-v3")

    # Valid Path 3: Model B NOT_SUPPORTED (3 clusters, 4% < 10% reduction) + verified Model A adequacy
    exec_ns: dict[str, object] = {
        "train_records": ds_t9.train_rows,
        "selection_records": selection_records,
        "expected_selection_adequacy_sha256": valid_adeq_sha,
        "selection_evidence": selection_evidence,
        "queue_policy": queue_policy,
        "selection_provenance": selection_provenance,
    }
    exec(python_blocks[0], exec_ns)  # noqa: S102
    assert gate_calls == 2
    manifest_not_supp = json.loads(
        (tmp_path / "results" / "nvidia-campaign-v1" / "frozen-models-main7b" / "manifest.json").read_text(
            encoding="utf-8"
        )
    )
    assert (
        manifest_not_supp["freeze_context"]["selection_provenance"]["model_b_status"]
        == "NOT_SUPPORTED"
    )

    assert (
        tmp_path / "results" / "nvidia-campaign-v1" / "frozen-models-main7b" / "manifest.json"
    ).is_file()
    assert (
        tmp_path
        / "results"
        / "nvidia-campaign-v1"
        / "frozen-models-main7b"
        / "freeze-receipt.json"
    ).is_file()
    assert (
        tmp_path
        / "results"
        / "nvidia-campaign-v1"
        / "eval-v3"
        / "reports"
        / "nvidia-v1"
        / "evaluation_report.json"
    ).is_file()
    assert (
        tmp_path
        / "results"
        / "nvidia-campaign-v1"
        / "reproduced-v3"
        / "tables"
        / "rq1_to_rq4_summary.tex"
    ).is_file()
    assert getattr(exec_ns["report"], "schema_version", None) == (
        "paper1-final-evaluation-report-v3"
    )

    for doc_name, doc_text in (
        ("2026-10-16-nvidia-remediation-acceptance.md", acceptance_text),
        ("OPERATOR_HANDOFF.md", handoff_text),
    ):
        assert "write_frozen_model_bundle" in doc_text, (
            f"{doc_name} must document post-capture analysis model freeze via write_frozen_model_bundle"
        )
        assert "evaluate_final_from_files" in doc_text
        assert "expected_receipt_sha256=" in doc_text
        assert "generate_reproducible_tables_and_figures" in doc_text
        assert "reproduce_package_from_files" in doc_text
        assert "lognormal_q" in doc_text
        assert "check_model_b_escalation_gate" in doc_text
        assert "token_linear_q" not in doc_text, (
            f"{doc_name} must not reference non-existent token_linear_q or mislabel _q families as Model B"
        )
        assert "model_b_report" not in doc_text, (
            f"{doc_name} must not treat request-level select_service_family output as model_b_report"
        )

    # 4. Verify explicit Scope & Realism Boundary disclaimer in acceptance decision.
    assert "Scope & Realism Boundary" in acceptance_text
    assert (
        "does not guarantee that zero future code or configuration changes will ever be required"
        in acceptance_text
    )
    assert "ADEQUATE_IN_DECLARED_REGION" in acceptance_text

    # 5. Programmatic verification of OPERATOR_HANDOFF.md against three-phase TOML contracts:
    from paper1.nvidia_contract import expand_runs, load_campaign

    phase_campaign_files = {
        "PILOT_ONLY": ROOT / "configs" / "nvidia-campaign-v2-pilot.toml",
        "DEVELOPMENT": ROOT / "configs" / "nvidia-campaign-v2-dev.toml",
        "FINAL": ROOT / "configs" / "nvidia-campaign-v2-final.toml",
        "FULL_STUDY": ROOT / "configs" / "nvidia-campaign-v2-main.toml",
    }
    phase_stats: dict[str, dict[str, int]] = {}
    for phase_key, toml_path in phase_campaign_files.items():
        assert toml_path.is_file(), f"Missing phase contract TOML: {toml_path}"
        cfg = load_campaign(toml_path)
        assert cfg.hardware.gpu == "NVIDIA_A100_SXM_80GB"
        assert cfg.hardware.gpu_count == 1
        assert cfg.hardware.min_vcpu == 16
        assert cfg.hardware.min_ram_gb == 64
        assert cfg.hardware.container_disk_gb == 80
        assert cfg.hardware.persistent_volume_gb == 200
        runs = expand_runs(cfg)
        phase_stats[phase_key] = {
            "runs": len(runs),
            "target_completions": sum(r.completion_target for r in runs),
            "measured_attempts": sum(r.attempt_budget for r in runs),
            "warmup_min_completions": cfg.limits.warmup_min_completions,
            "warmup_max_completions": cfg.limits.warmup_max_completions,
            "warmup_attempt_ceiling": cfg.limits.warmup_attempt_ceiling,
        }

    assert phase_stats["PILOT_ONLY"] == {
        "runs": 30,
        "target_completions": 6300,
        "measured_attempts": 6930,
        "warmup_min_completions": 100,
        "warmup_max_completions": 200,
        "warmup_attempt_ceiling": 220,
    }
    assert phase_stats["DEVELOPMENT"] == {
        "runs": 135,
        "target_completions": 318000,
        "measured_attempts": 349800,
        "warmup_min_completions": 200,
        "warmup_max_completions": 400,
        "warmup_attempt_ceiling": 440,
    }
    assert phase_stats["FINAL"] == {
        "runs": 51,
        "target_completions": 174000,
        "measured_attempts": 191400,
        "warmup_min_completions": 200,
        "warmup_max_completions": 400,
        "warmup_attempt_ceiling": 440,
    }
    assert phase_stats["FULL_STUDY"] == {
        "runs": 186,
        "target_completions": 492000,
        "measured_attempts": 541200,
        "warmup_min_completions": 200,
        "warmup_max_completions": 400,
        "warmup_attempt_ceiling": 440,
    }

    # Verify locked hardware contract specifications in OPERATOR_HANDOFF.md match parsed contracts
    pilot_cfg = load_campaign(phase_campaign_files["PILOT_ONLY"])
    assert pilot_cfg.hardware.gpu in handoff_text
    assert f"{pilot_cfg.hardware.gpu_count}x NVIDIA A100 SXM 80 GB" in handoff_text
    assert f"{pilot_cfg.hardware.min_vcpu} vCPU" in handoff_text
    assert f"{pilot_cfg.hardware.min_ram_gb} GB RAM" in handoff_text
    assert f"{pilot_cfg.hardware.container_disk_gb} GB container disk" in handoff_text
    assert f"{pilot_cfg.hardware.persistent_volume_gb} GB persistent volume" in handoff_text

    # Verify exact phase run/completion/attempt numbers and warmup limits appear in OPERATOR_HANDOFF.md
    # and match expand_runs / cfg.limits on the loaded TOML contracts
    for phase_key, stats in phase_stats.items():
        assert (
            f"`{stats['runs']}` runs" in handoff_text
            or f"{stats['runs']} runs" in handoff_text
        ), f"OPERATOR_HANDOFF.md missing runs count {stats['runs']} for {phase_key}"
        assert f"{stats['target_completions']:,}" in handoff_text, (
            f"OPERATOR_HANDOFF.md missing completions {stats['target_completions']:,} for {phase_key}"
        )
        assert f"{stats['measured_attempts']:,}" in handoff_text, (
            f"OPERATOR_HANDOFF.md missing attempts {stats['measured_attempts']:,} for {phase_key}"
        )
        assert (
            f"warmup_min_completions = {stats['warmup_min_completions']}" in handoff_text
        ), f"OPERATOR_HANDOFF.md missing warmup_min_completions for {phase_key}"
        assert (
            f"warmup_max_completions = {stats['warmup_max_completions']}" in handoff_text
        ), f"OPERATOR_HANDOFF.md missing warmup_max_completions for {phase_key}"
        assert (
            f"warmup_attempt_ceiling = {stats['warmup_attempt_ceiling']}" in handoff_text
        ), f"OPERATOR_HANDOFF.md missing warmup_attempt_ceiling for {phase_key}"

    # Verify forbidden/misleading tokens do not appear anywhere in OPERATOR_HANDOFF.md
    forbidden_handoff_tokens = (
        "prepare-operator-inputs.py prepare-assets",
        "L40S",
        "A6000",
        "138,000",
        "160,200",
        "paper1-nvidia:2026-10-13",
    )
    for token in forbidden_handoff_tokens:
        assert token not in handoff_text, (
            f"OPERATOR_HANDOFF.md contains forbidden/misleading token: {token}"
        )

    # Verify strict calibration reuse ban and mandatory O13 billing stop requirement
    assert (
        "cannot reuse PILOT_ONLY qualification/calibration for DEVELOPMENT or FINAL"
        in handoff_text
    )
    assert (
        "manually stop/terminate the GPU pod/instance in the provider console to stop billing"
        in handoff_text
    )
    assert "PAPER1_MAX_RENTAL_SECONDS=14400" in handoff_text
    assert "PAPER1_MAX_RENTAL_USD=25.0" in handoff_text
    assert "max_seconds = 3600" in handoff_text
    assert "max_usd = 25.0" in handoff_text
    assert "--max-seconds" in handoff_text
    assert "--max-usd" in handoff_text
    assert "paper1-nvidia-harness:0.1.0" in handoff_text
    assert "/workspace/release-build-receipt.json" in handoff_text
    assert "verify_shared_calibration_reuse" in handoff_text

    # Verify command contracts for weight locking, asset prep, and campaign init
    assert 'prepare-operator-inputs.py" lock-weights' in handoff_text
    assert "paper1ctl prepare-assets" in handoff_text
    assert "--require-full-weights" in handoff_text
    assert 'prepare-operator-inputs.py" init-campaign' in handoff_text
    assert "--campaign" in handoff_text
    assert "--workload-root" in handoff_text

    # Verify ordered post-capture sequence
    idx_stop = handoff_text.index("paper1ctl stop-owned")
    idx_export = handoff_text.index("paper1ctl export")
    idx_verify = handoff_text.index("paper1ctl verify-copy")
    idx_term = handoff_text.index("manually stop/terminate the GPU pod/instance")
    assert idx_stop < idx_export < idx_verify < idx_term, (
        "Post-capture teardown sequence out of order in OPERATOR_HANDOFF.md"
    )


def test_p1_finding1_selection_adequacy_evaluates_queue_distribution_not_quantile_of_means() -> None:
    """Verify Finding 1: evaluate_selection_adequacy compares against Q1 simulated queue distribution,
    never defaults w_pred to w_obs, and never allows DIAGNOSTIC_REPLAY to pass predictive adequacy.
    """
    import random

    from analysis.main.evaluate import (
        _online_mixture_quantile,
        canonical_schedule_rows_sha256,
        compute_fitted_model_sha256,
        evaluate_selection_adequacy,
        verify_selection_adequacy_report,
    )
    from analysis.main.service_model import online_service_moments
    from tests.analysis import t9_fixtures

    ds_t9 = t9_fixtures.build_synthetic_t9_dataset(
        seq_rows_per_mode=200,
        concurrent_rows_per_mode=20,
    )
    len_m = fit_length(ds_t9.train_rows)
    sel_rep = select_service_family(
        ds_t9.train_rows,
        ds_t9.selection_rows,
        families=("gamma_q",),
        length_model=len_m,
    )
    s0_fit = fit_s0(
        ds_t9.train_rows,
        winning_family=sel_rep.winning_family,
        length_model=len_m,
    )
    win_m = sel_rep.winning_model
    x_cov = {
        "input_tokens": 128,
        "task_class": "SYNTHETIC_RETRIEVAL",
        "generation_mode": "FIXED_LENGTH",
    }
    z_cov = {"c_adm": 1, "q_adm": 0}
    es, _ = online_service_moments(win_m, len_m, x_cov, z_cov, 32)
    q05 = _online_mixture_quantile(win_m, len_m, x_cov, z_cov, 32, 0.05)
    q10 = _online_mixture_quantile(win_m, len_m, x_cov, z_cov, 32, 0.10)
    q50 = _online_mixture_quantile(win_m, len_m, x_cov, z_cov, 32, 0.50)
    q90 = _online_mixture_quantile(win_m, len_m, x_cov, z_cov, 32, 0.90)
    q95 = _online_mixture_quantile(win_m, len_m, x_cov, z_cov, 32, 0.95)

    # Build calibrated service_s cycle so service_mean and coverage_80/90 PASS,
    # while observed wait_s/total_s has a severe +80% queueing latency inflation
    # and NO predicted_wait_s field is present on any record.
    lam = 0.75 / es
    sched_map: dict[str, str] = {}
    records: list[dict[str, object]] = []
    for r_idx in range(3):
        rid = f"p1-f1-e3-r{r_idx + 1}"
        rng_s = random.Random(7100 + r_idx)
        cur_off = 0.0
        sched_rows: list[dict[str, object]] = []
        n_in80 = (79, 80, 81)[r_idx]
        vals: list[float] = []
        for k in range(100 - n_in80 - 10):
            vals.append(q05 * 0.72 if k % 2 == 0 else q95 * 1.18)
        for k in range(10):
            vals.append(0.5 * (q05 + q10) if k % 2 == 0 else 0.5 * (q90 + q95))
        rem_m = (100.0 * es * (1.0 + (-0.005, 0.0, 0.005)[r_idx]) - sum(vals)) / n_in80
        mid_v = min(q90 * 0.92, max(q10 * 1.08, rem_m if q10 < rem_m < q90 else q50))
        span_v = min(mid_v - q10 * 1.08, q90 * 0.92 - mid_v) * 0.5
        for k in range(n_in80):
            vals.append(mid_v + ((k / max(1, n_in80 - 1)) * 2.0 - 1.0) * span_v)
        cycle = [0.0] * 100
        for k, v in enumerate(vals):
            cycle[(k % 4) * 25 + (k // 4)] = round(float(v), 6)

        for idx in range(10000):
            if idx > 0:
                cur_off += rng_s.expovariate(lam)
            off_s = round(cur_off, 6)
            req_id = f"{rid}-req-{idx:05d}"
            sched_rows.append(
                {
                    "attempt_index": idx,
                    "request_id": req_id,
                    "phase": "MEASUREMENT",
                    "planned_offset_s": off_s,
                    "input_tokens": 128,
                    "output_max_tokens": 32,
                    "task_class": "SYNTHETIC_RETRIEVAL",
                    "generation_mode": "FIXED_LENGTH",
                }
            )
            s_v = cycle[(idx + (idx // 100) * 7) % 100]
            # Severe queueing wait inflation (+2.5 s + tail spikes) with NO predicted_wait_s:
            # under the old bug, w_pred defaulted to wait_s so w_pred + E[S] masked the wait error!
            w_obs = 2.50 + (1.50 if idx % 20 == 0 else 0.10 * (idx % 5)) + 0.02 * r_idx
            records.append(
                {
                    "attempt_index": idx,
                    "request_id": req_id,
                    "run_id": rid,
                    "model_id": "main7b",
                    "stage": "E3",
                    "arrival_mode": "POISSON_RHO",
                    "rho_target": 0.75,
                    "planned_rate_rps": lam,
                    "split": "SELECTION",
                    "phase": "MEASUREMENT",
                    "planned_offset_s": off_s,
                    "arrival_s": off_s,
                    # Gap 8B (8B-1): run-level drain evidence replicated on SELECTION records.
                    "drain_evidence": {"drained": True, "active_after_drain": 0, "waiting_after_drain": 0},
                    "generation_mode": "FIXED_LENGTH",
                    "task_class": "SYNTHETIC_RETRIEVAL",
                    "completed": True,
                    "state_qualified": True,
                    "input_tokens": 128,
                    "output_max_tokens": 32,
                    "output_tokens": 32,
                    "c_adm": 1,
                    "q_adm": 0,
                    "wait_s": round(w_obs, 6),
                    "service_s": s_v,
                    "total_s": round(s_v + w_obs, 6),
                }
            )
        sched_map[rid] = canonical_schedule_rows_sha256(sched_rows)

    q_pol = QueuePolicy(
        mc_replications=5,
        base_seed=20261013,
        final_schedule_sha256_by_run=sched_map,
    )
    u_pol = UncertaintyPolicy.default()
    fitted_sha = compute_fitted_model_sha256(sel_rep, len_m, s0_fit)

    report = evaluate_selection_adequacy(
        records,
        selection_report=sel_rep,
        length_model=len_m,
        s0_fit=s0_fit,
        queue_policy=q_pol,
        uncertainty_policy=u_pol,
        deadlines_s=(0.5, 1.0, 2.0),
        train_split_sha256="a" * 64,
        selection_split_sha256="b" * 64,
        fitted_model_sha256=fitted_sha,
        declared_operating_region=("E3:POISSON_RHO:rho=0.40..0.75",),
    )
    assert report["evaluation_mode"] == "PREDICTIVE_QUEUE_SIMULATION"
    assert report["pipeline_targets"]["mean_latency"]["status"] == "FAIL"
    assert report["pipeline_targets"]["p95_latency"]["status"] == "FAIL"
    assert report["pipeline_targets"]["p99_latency"]["status"] == "FAIL"
    assert report["adequacy_decision"] == "NOT_ADEQUATE"
    # Predicted p99 comes from Q1 queue simulation (> 2x predicted mean), NOT quantile of constant E[S]!
    pred_mean = float(report["pipeline_targets"]["mean_latency"]["predicted_point"])
    pred_p99 = float(report["pipeline_targets"]["p99_latency"]["predicted_point"])
    assert pred_p99 > pred_mean * 1.8

    # Also verify DIAGNOSTIC_REPLAY is labeled DIAGNOSTIC_ONLY_NOT_PREDICTIVE and rejected by verifier
    diag_q_pol = QueuePolicy(
        arrival_source="DIAGNOSTIC_REPLAY",
        mc_replications=5,
        base_seed=20261013,
    )
    diag_report = evaluate_selection_adequacy(
        records,
        selection_report=sel_rep,
        length_model=len_m,
        s0_fit=s0_fit,
        queue_policy=diag_q_pol,
        uncertainty_policy=u_pol,
        deadlines_s=(0.5, 1.0, 2.0),
        train_split_sha256="a" * 64,
        selection_split_sha256="b" * 64,
        fitted_model_sha256=fitted_sha,
        declared_operating_region=("E3:POISSON_RHO:rho=0.40..0.75",),
    )
    assert diag_report["evaluation_mode"] == "DIAGNOSTIC_ONLY_NOT_PREDICTIVE"
    assert diag_report["adequacy_decision"] == "DIAGNOSTIC_ONLY_NOT_PREDICTIVE"
    diag_sha = hashlib.sha256(json.dumps(diag_report, sort_keys=True).encode("utf-8")).hexdigest()
    with pytest.raises(RuntimeError, match="Model A SELECTION pipeline adequacy evidence failed"):
        verify_selection_adequacy_report(
            diag_report,
            actual_selection_adequacy_sha256=diag_sha,
            expected_selection_adequacy_sha256=diag_sha,
            selection_records=records,
            selection_report=sel_rep,
            length_model=len_m,
            s0_fit=s0_fit,
            queue_policy=diag_q_pol,
            uncertainty_policy=u_pol,
            deadlines_s=(0.5, 1.0, 2.0),
            actual_train_split_sha256="a" * 64,
            actual_selection_split_sha256="b" * 64,
            expected_fitted_model_sha256=fitted_sha,
        )


def test_p1_finding2_bootstrap_uses_resampled_block_indices_and_rejects_fake_completed_run_n() -> None:
    """Verify Finding 2: bootstrap callbacks evaluate the resampled block indices `idxs`
    (not full-run constants), and fake `completed_run_n` declarations or 24-row runs are rejected.
    """
    from analysis.main.evaluate import (
        _partition_selection_cells,
        _RunT10Data,
        compute_fitted_model_sha256,
        evaluate_selection_adequacy,
        verify_selection_adequacy_report,
    )
    from tests.analysis import t9_fixtures

    # Part A: _RunT10Data recomputes statistics on the actual resampled block indices `idxs`
    t_vals = [
        0.20 + 0.0001 * (idx % 10) if idx < 100 else 1.80 + 0.001 * (idx % 10)
        for idx in range(200)
    ]
    u_pol = UncertaintyPolicy.default()
    r_data = _RunT10Data(
        run_id="het-run-1",
        completed_flags=[True] * 200,
        s_obs_by_idx=[v * 0.5 for v in t_vals],
        onl_mean_by_idx=[v * 0.5 for v in t_vals],
        cov80_by_idx=[1.0 if idx < 100 else 0.0 for idx in range(200)],
        cov90_by_idx=[1.0] * 200,
        w_obs_by_idx=[v * 0.5 for v in t_vals],
        t_obs_by_idx=t_vals,
        dl_lo_by_idx={"0.500000": [1.0 if v <= 0.5 else 0.0 for v in t_vals]},
        dl_hi_by_idx={"0.500000": [1.0 if v <= 0.5 else 0.0 for v in t_vals]},
        group_keys=None,
    )
    block0_idxs = tuple(range(100))
    block1_idxs = tuple(range(100, 200))
    assert r_data.draw_mean(block0_idxs, "t") != r_data.draw_mean(block1_idxs, "t")
    assert float(r_data.draw_mean(block0_idxs, "t") or 0.0) < 0.25
    assert float(r_data.draw_mean(block1_idxs, "t") or 0.0) > 1.75
    assert r_data.draw_quantiles(block0_idxs, "t") != r_data.draw_quantiles(block1_idxs, "t")
    assert r_data.draw_deadline_bound(block0_idxs, "0.500000", "lower") == 1.0
    assert r_data.draw_deadline_bound(block1_idxs, "0.500000", "lower") == 0.0

    # Part B: 24-row run declaring fake completed_run_n = 10000 is rejected immediately
    fake_24_rows = [
        {
            "attempt_index": i,
            "split": "SELECTION",
            "request_id": f"r{r}-req-{i}",
            "run_id": f"fake-r{r}",
            "stage": "E2",
            "arrival_mode": "CONCURRENCY_CAP",
            "completed": True,
            "completed_run_n": 10000,
            "input_tokens": 128,
            "output_max_tokens": 32,
            "output_tokens": 32,
            "c_adm": 2,
            "q_adm": 0,
            "wait_s": 0.0,
            "service_s": 0.25,
            "total_s": 0.25,
        }
        for r in range(1, 4)
        for i in range(24)
    ]
    with pytest.raises(ValueError, match="completed_run_n"):
        _partition_selection_cells(fake_24_rows)

    # Part C: 24-row runs without fake completed_run_n have actual completion count 24 < 2000
    # and fail adequacy with INSUFFICIENT_COMPLETIONS (never ADEQUATE_IN_DECLARED_REGION)
    honest_24_rows = []
    for row in fake_24_rows:
        r_copy = dict(row)
        r_copy.pop("completed_run_n", None)
        honest_24_rows.append(r_copy)

    ds_t9 = t9_fixtures.build_synthetic_t9_dataset(
        seq_rows_per_mode=200,
        concurrent_rows_per_mode=20,
    )
    len_m = fit_length(ds_t9.train_rows)
    sel_rep = select_service_family(
        ds_t9.train_rows,
        ds_t9.selection_rows,
        families=("gamma_q",),
        length_model=len_m,
    )
    s0_fit = fit_s0(
        ds_t9.train_rows,
        winning_family=sel_rep.winning_family,
        length_model=len_m,
    )
    q_pol = QueuePolicy(mc_replications=5, base_seed=20261013)
    fitted_sha = compute_fitted_model_sha256(sel_rep, len_m, s0_fit)
    rep_24 = evaluate_selection_adequacy(
        honest_24_rows,
        selection_report=sel_rep,
        length_model=len_m,
        s0_fit=s0_fit,
        queue_policy=q_pol,
        uncertainty_policy=u_pol,
        deadlines_s=(0.5, 1.0, 2.0),
        train_split_sha256="a" * 64,
        selection_split_sha256="b" * 64,
        fitted_model_sha256=fitted_sha,
        declared_operating_region=("E2:CONCURRENCY_CAP:C=1..8",),
    )
    assert rep_24["completions_by_run"] == {"fake-r1": 24, "fake-r2": 24, "fake-r3": 24}
    assert rep_24["adequacy_decision"] == "INCONCLUSIVE"
    cov80_reasons = rep_24["cells"]["E2:CONCURRENCY_CAP:C=1..8"]["pipeline_targets"][
        "calibration_coverage"
    ]["by_level"]["coverage_80"]["reasons"]
    assert "INSUFFICIENT_COMPLETIONS" in cov80_reasons

    # Even if someone tampers with rep_24 to claim ADEQUATE_IN_DECLARED_REGION,
    # verify_selection_adequacy_report recomputes completion counts from honest_24_rows and rejects it
    rep_24_tampered = json.loads(json.dumps(rep_24))
    rep_24_tampered["adequacy_decision"] = "ADEQUATE_IN_DECLARED_REGION"
    t_sha = hashlib.sha256(json.dumps(rep_24_tampered, sort_keys=True).encode("utf-8")).hexdigest()
    with pytest.raises(RuntimeError, match="Model A SELECTION pipeline adequacy evidence failed"):
        verify_selection_adequacy_report(
            rep_24_tampered,
            actual_selection_adequacy_sha256=t_sha,
            expected_selection_adequacy_sha256=t_sha,
            selection_records=honest_24_rows,
            selection_report=sel_rep,
            length_model=len_m,
            s0_fit=s0_fit,
            queue_policy=q_pol,
            uncertainty_policy=u_pol,
            deadlines_s=(0.5, 1.0, 2.0),
            actual_train_split_sha256="a" * 64,
            actual_selection_split_sha256="b" * 64,
            expected_fitted_model_sha256=fitted_sha,
        )


def test_p1_finding3_coverage_deadlines_and_operating_region_cells_evaluated_separately() -> None:
    """Verify Finding 3:
    1) 70% coverage at 80%-level and 100% coverage at 90%-level (average = 85%) FAILS calibration_coverage.
    2) A single failing deadline in deadlines_s (with average error <= 0.05) FAILS deadline_completion_probability.
    3) Missing or failing cells in declared_operating_region prevent ADEQUATE_IN_DECLARED_REGION.
    """
    import random

    from analysis.main.evaluate import (
        _online_mixture_quantile,
        build_queue_scenario,
        canonical_schedule_rows_sha256,
        compute_fitted_model_sha256,
        evaluate_selection_adequacy,
    )
    from analysis.main.queue_models import simulate_scenario_serial
    from analysis.main.service_model import (
        online_service_moments,
        sample_distribution,
        service_distribution_spec,
    )
    from tests.analysis import t9_fixtures

    ds_t9 = t9_fixtures.build_synthetic_t9_dataset(
        seq_rows_per_mode=200,
        concurrent_rows_per_mode=20,
    )
    len_m = fit_length(ds_t9.train_rows)
    sel_rep = select_service_family(
        ds_t9.train_rows,
        ds_t9.selection_rows,
        families=("gamma_q",),
        length_model=len_m,
    )
    s0_fit = fit_s0(
        ds_t9.train_rows,
        winning_family=sel_rep.winning_family,
        length_model=len_m,
    )
    win_m = sel_rep.winning_model
    u_pol = UncertaintyPolicy.default()
    fitted_sha = compute_fitted_model_sha256(sel_rep, len_m, s0_fit)

    # 1. Counterexample: 70% coverage at 80%-level and 100% coverage at 90%-level (mean = 85%).
    # Both levels miss their nominal targets (0.80 and 0.90) by 10 pp (> 5 pp tolerance).
    x_f = {
        "input_tokens": 128,
        "task_class": "SYNTHETIC_RETRIEVAL",
        "generation_mode": "FIXED_LENGTH",
    }
    z_e2 = {"c_adm": 2, "q_adm": 0}
    _es_e2, _ = online_service_moments(win_m, len_m, x_f, z_e2, 32)
    q05 = _online_mixture_quantile(win_m, len_m, x_f, z_e2, 32, 0.05)
    q10 = _online_mixture_quantile(win_m, len_m, x_f, z_e2, 32, 0.10)
    q50 = _online_mixture_quantile(win_m, len_m, x_f, z_e2, 32, 0.50)
    q90 = _online_mixture_quantile(win_m, len_m, x_f, z_e2, 32, 0.90)
    q95 = _online_mixture_quantile(win_m, len_m, x_f, z_e2, 32, 0.95)

    cov_counterexample_rows: list[dict[str, object]] = []
    for r_idx in range(3):
        rid = f"p1-f3-cov-r{r_idx + 1}"
        # 69, 70, 71 inside [q10, q90] -> 70% coverage at 80% level (error = -0.10)
        # Remaining 31, 30, 29 in (q05, q10) or (q90, q95) -> 100% coverage at 90% level (error = +0.10)
        # Average of 80% and 90% coverage = (0.70 + 1.00) / 2 = 0.85!
        n_in80 = (69, 70, 71)[r_idx]
        n_band90 = 100 - n_in80
        vals: list[float] = []
        for k in range(n_band90):
            vals.append(0.5 * (q05 + q10) if k % 2 == 0 else 0.5 * (q90 + q95))
        for k in range(n_in80):
            vals.append(q50 * (0.98 + 0.04 * (k / max(1, n_in80 - 1))))
        cycle = [0.0] * 100
        for k, v in enumerate(vals):
            cycle[(k % 4) * 25 + (k // 4)] = round(float(v), 6)
        for idx in range(2000):
            sv = cycle[idx % 100]
            cov_counterexample_rows.append(
                {
                    "attempt_index": idx,
                    "request_id": f"{rid}-req-{idx:05d}",
                    "run_id": rid,
                    "model_id": "main7b",
                    "stage": "E2",
                    "arrival_mode": "CONCURRENCY_CAP",
                    "split": "SELECTION",
                    "generation_mode": "FIXED_LENGTH",
                    "task_class": "SYNTHETIC_RETRIEVAL",
                    "completed": True,
                    "state_qualified": True,
                    "input_tokens": 128,
                    "output_max_tokens": 32,
                    "output_tokens": 32,
                    "c_adm": 2,
                    "q_adm": 0,
                    "wait_s": 0.0,
                    "service_s": sv,
                    "total_s": sv,
                }
            )

    # Combine with a valid E3 cell where 1 deadline fails while 2 deadlines pass (average error <= 0.05)
    assert s0_fit.s0_model is not None
    es0, _ = online_service_moments(s0_fit.s0_model, len_m, x_f, {"c_adm": 1, "q_adm": 0}, 32)
    lam_e3 = 0.75 / es0
    sched_map: dict[str, str] = {}
    e3_runs: dict[str, list[dict[str, object]]] = {}
    for r_idx in range(3):
        rid = f"p1-f3-e3-r{r_idx + 1}"
        rng_s = random.Random(8200 + r_idx)
        cur_off = 0.0
        sched_rows: list[dict[str, object]] = []
        recs_r: list[dict[str, object]] = []
        for idx in range(10000):
            if idx > 0:
                cur_off += rng_s.expovariate(lam_e3)
            off_s = round(cur_off, 6)
            req_id = f"{rid}-req-{idx:05d}"
            sched_rows.append(
                {
                    "attempt_index": idx,
                    "request_id": req_id,
                    "phase": "MEASUREMENT",
                    "planned_offset_s": off_s,
                    "input_tokens": 128,
                    "output_max_tokens": 32,
                    "task_class": "SYNTHETIC_RETRIEVAL",
                    "generation_mode": "FIXED_LENGTH",
                }
            )
            recs_r.append(
                {
                    "attempt_index": idx,
                    "request_id": req_id,
                    "run_id": rid,
                    "model_id": "main7b",
                    "stage": "E3",
                    "arrival_mode": "POISSON_RHO",
                    "rho_target": 0.75,
                    "planned_rate_rps": lam_e3,
                    "split": "SELECTION",
                    "phase": "MEASUREMENT",
                    "planned_offset_s": off_s,
                    "arrival_s": off_s,
                    # Gap 8B (8B-1): run-level drain evidence replicated on SELECTION records.
                    "drain_evidence": {"drained": True, "active_after_drain": 0, "waiting_after_drain": 0},
                    "generation_mode": "FIXED_LENGTH",
                    "task_class": "SYNTHETIC_RETRIEVAL",
                    "completed": True,
                    "state_qualified": True,
                    "input_tokens": 128,
                    "output_max_tokens": 32,
                    "output_tokens": 32,
                    "c_adm": 1,
                    "q_adm": 0,
                    "wait_s": 0.0,
                    "service_s": round(es0, 6),
                    "total_s": round(es0, 6),
                }
            )
        sched_map[rid] = canonical_schedule_rows_sha256(sched_rows)
        e3_runs[rid] = recs_r

    q_pol = QueuePolicy(
        mc_replications=5,
        base_seed=20261013,
        final_schedule_sha256_by_run=sched_map,
    )
    s0_spec = service_distribution_spec(s0_fit.s0_model, x_f, {"c_adm": 1, "q_adm": 0}, 32)

    def _s0_sampler(_att: object, rng_i: random.Random) -> float:
        return float(sample_distribution(s0_spec, rng_i))

    e3_all_rows: list[dict[str, object]] = []
    for r_idx in range(3):
        rid = f"p1-f3-e3-r{r_idx + 1}"
        recs_r = e3_runs[rid]
        sc_r = build_queue_scenario(
            {
                "run_id": rid,
                "model_id": "main7b",
                "stage": "E3",
                "arrival_mode": "POISSON_RHO",
                "rho_target": 0.75,
                "planned_rate_rps": lam_e3,
                "schedule_sha256": sched_map[rid],
                "planned_schedule": [
                    {
                        "attempt_index": int(r["attempt_index"]),
                        "request_id": str(r["request_id"]),
                        "phase": "MEASUREMENT",
                        "planned_offset_s": float(r["planned_offset_s"]),
                        "input_tokens": 128,
                        "output_max_tokens": 32,
                        "task_class": "SYNTHETIC_RETRIEVAL",
                        "generation_mode": "FIXED_LENGTH",
                    }
                    for r in recs_r
                ],
                "records": recs_r,
            },
            queue_policy=q_pol,
        )
        q1_p = simulate_scenario_serial(
            sc_r, _s0_sampler, policy=q_pol, deadlines_s=(0.5, 1.0, 2.0)
        ).to_payload()
        dl_p = {
            float(k): 1.0 - float(v)
            for k, v in q1_p["miss_prob_by_deadline"].items()  # type: ignore[union-attr]
        }
        # Match deadlines 0.5 and 1.0 closely, but make deadline 1.0 fail by ~12 pp (> 0.05)
        # while deadlines 0.5 and 2.0 have ~0 error so average error across 3 deadlines is ~0.04 <= 0.05!
        c05 = min(90, max(1, round(dl_p[0.5] * 100.0) + (-1, 0, 1)[r_idx]))
        c10_bad = max(c05 + 1, round((dl_p[1.0] - 0.12) * 100.0) + (-1, 0, 1)[r_idx])
        c20 = min(99, max(c10_bad + 1, round(dl_p[2.0] * 100.0) + (-1, 0, 0)[r_idx]))
        t_sorted = [0.0] * 100
        for k in range(100):
            if k < c05:
                t_sorted[k] = 0.30
            elif k < c10_bad:
                t_sorted[k] = 0.75
            elif k < c20:
                t_sorted[k] = 1.35
            else:
                t_sorted[k] = 2.35
        t_cycle = [0.0] * 100
        for k, tv in enumerate(t_sorted):
            t_cycle[(k % 4) * 25 + (k // 4)] = tv
        for idx, rec in enumerate(recs_r):
            tv = t_cycle[idx % 100]
            rec["total_s"] = tv
            rec["wait_s"] = round(max(0.0, tv - float(rec["service_s"])), 6)
        e3_all_rows.extend(recs_r)

    rep_f3 = evaluate_selection_adequacy(
        [*cov_counterexample_rows, *e3_all_rows],
        selection_report=sel_rep,
        length_model=len_m,
        s0_fit=s0_fit,
        queue_policy=q_pol,
        uncertainty_policy=u_pol,
        deadlines_s=(0.5, 1.0, 2.0),
        train_split_sha256="a" * 64,
        selection_split_sha256="b" * 64,
        fitted_model_sha256=fitted_sha,
        declared_operating_region=(
            "E2:CONCURRENCY_CAP:C=1..8",
            "E3:POISSON_RHO:rho=0.40..0.75",
        ),
    )
    e2_cov = rep_f3["cells"]["E2:CONCURRENCY_CAP:C=1..8"]["pipeline_targets"][
        "calibration_coverage"
    ]
    assert abs(float(e2_cov["by_level"]["coverage_80"]["observed_point"]) - 0.70) < 1e-6
    assert abs(float(e2_cov["by_level"]["coverage_90"]["observed_point"]) - 1.00) < 1e-6
    # Even though 0.5 * (0.70 + 1.00) == 0.85, BOTH levels fail separately!
    assert e2_cov["by_level"]["coverage_80"]["status"] == "FAIL"
    assert e2_cov["by_level"]["coverage_90"]["status"] == "FAIL"
    assert e2_cov["status"] == "FAIL"

    # And in E3, deadline 1.0 fails even though deadlines 0.5 and 2.0 pass (mean error across 3 <= 0.05)
    e3_dl = rep_f3["cells"]["E3:POISSON_RHO:rho=0.75"]["pipeline_targets"][
        "deadline_completion_probability"
    ]
    assert e3_dl["by_deadline"]["deadline_0.500000"]["status"] == "PASS"
    assert e3_dl["by_deadline"]["deadline_1.000000"]["status"] == "FAIL"
    assert e3_dl["status"] == "FAIL"
    assert rep_f3["adequacy_decision"] == "NOT_ADEQUATE"


def test_selection_adequacy_edge_cases_and_source_data_cross_verification() -> None:
    """Verify edge cases:
    1) Out-of-range c_adm (C=16) or rho_target (0.92), duplicate attempt_index, and inconsistent
       rho_target across runs are rejected.
    2) Non-tail open-arrival cells (E3:0.40 with 2,000 completions/run) get p99_latency=NOT_TAIL_CELL
       and pass alongside tail cells (E3:0.75 with 10,000 completions/run).
    3) Out-of-support S0 marks in Q1-serial yield UNSUPPORTED_S0, and out-of-support (c_adm, q_adm)
       in Q1-state yield UNSUPPORTED_STATE_CONTRACT.
    4) verify_selection_adequacy_report rejects reports whose observed/predicted points or service_mean
       are tampered relative to selection_records.
    """
    import random

    from analysis.main.evaluate import (
        _match_declared_region_spec,
        _online_mixture_quantile,
        _partition_selection_cells,
        build_queue_scenario,
        canonical_schedule_rows_sha256,
        compute_fitted_model_sha256,
        evaluate_selection_adequacy,
        verify_selection_adequacy_report,
    )
    from analysis.main.queue_models import simulate_scenario_serial
    from analysis.main.service_model import (
        online_service_moments,
        sample_distribution,
        service_distribution_spec,
    )
    from tests.analysis import t9_fixtures

    # 1. Region matching and partition invariants
    assert not _match_declared_region_spec(
        "E2:CONCURRENCY_CAP:C=1..8",
        cell_id="E2:CONCURRENCY_CAP:C=1..8",
        stage="E2",
        arrival_mode="CONCURRENCY_CAP",
        rho_val=None,
        c_adm_values={16},
    )
    assert not _match_declared_region_spec(
        "E3:POISSON_RHO:rho=0.40..0.75",
        cell_id="E3:POISSON_RHO:rho=0.40..0.75",
        stage="E3",
        arrival_mode="POISSON_RHO",
        rho_val=0.92,
        c_adm_values={1},
    )
    with pytest.raises(ValueError, match="Duplicate attempt_index"):
        _partition_selection_cells(
            [
                {
                    "attempt_index": 0,
                    "split": "SELECTION",
                    "run_id": "dup-r1",
                    "stage": "E2",
                    "arrival_mode": "CONCURRENCY_CAP",
                    "input_tokens": 128,
                    "output_max_tokens": 32,
                    "service_s": 0.2,
                },
                {
                    "attempt_index": 0,
                    "split": "SELECTION",
                    "run_id": "dup-r1",
                    "stage": "E2",
                    "arrival_mode": "CONCURRENCY_CAP",
                    "input_tokens": 128,
                    "output_max_tokens": 32,
                    "service_s": 0.2,
                },
            ]
        )
    with pytest.raises(ValueError, match="Inconsistent stage/arrival_mode/rho_target"):
        _partition_selection_cells(
            [
                {
                    "attempt_index": 0,
                    "split": "SELECTION",
                    "run_id": "inc-r1",
                    "stage": "E3",
                    "arrival_mode": "POISSON_RHO",
                    "rho_target": 0.40,
                    "operating_region_cell": "E3:POISSON_RHO:rho=0.40..0.75",
                    "input_tokens": 128,
                    "output_max_tokens": 32,
                    "service_s": 0.2,
                },
                {
                    "attempt_index": 0,
                    "split": "SELECTION",
                    "run_id": "inc-r2",
                    "stage": "E3",
                    "arrival_mode": "POISSON_RHO",
                    "rho_target": 0.75,
                    "operating_region_cell": "E3:POISSON_RHO:rho=0.40..0.75",
                    "input_tokens": 128,
                    "output_max_tokens": 32,
                    "service_s": 0.2,
                },
            ]
        )

    ds_t9 = t9_fixtures.build_synthetic_t9_dataset(
        seq_rows_per_mode=200,
        concurrent_rows_per_mode=20,
    )
    len_m = fit_length(ds_t9.train_rows)
    sel_rep = select_service_family(
        ds_t9.train_rows,
        ds_t9.selection_rows,
        families=("gamma_q",),
        length_model=len_m,
    )
    s0_fit = fit_s0(
        ds_t9.train_rows,
        winning_family=sel_rep.winning_family,
        length_model=len_m,
    )
    win_m = sel_rep.winning_model
    assert s0_fit.s0_model is not None
    u_pol = UncertaintyPolicy.default()
    fitted_sha = compute_fitted_model_sha256(sel_rep, len_m, s0_fit)

    def _make_calibrated_service_cycle(c_adm_val: int, r_idx: int) -> list[float]:
        x_d = {
            "input_tokens": 128,
            "task_class": "SYNTHETIC_RETRIEVAL",
            "generation_mode": "FIXED_LENGTH",
        }
        z_d = {"c_adm": c_adm_val, "q_adm": 0}
        es_v, _ = online_service_moments(win_m, len_m, x_d, z_d, 32)
        q05_v = _online_mixture_quantile(win_m, len_m, x_d, z_d, 32, 0.05)
        q10_v = _online_mixture_quantile(win_m, len_m, x_d, z_d, 32, 0.10)
        q50_v = _online_mixture_quantile(win_m, len_m, x_d, z_d, 32, 0.50)
        q90_v = _online_mixture_quantile(win_m, len_m, x_d, z_d, 32, 0.90)
        q95_v = _online_mixture_quantile(win_m, len_m, x_d, z_d, 32, 0.95)
        n_out90 = (9, 10, 11)[r_idx]
        n_band = (9, 10, 11)[(r_idx + 1) % 3]
        n_in80 = 100 - n_out90 - n_band
        vals: list[float] = []
        for k in range(n_out90):
            vals.append(max(0.02, q05_v * 0.72) if k % 2 == 0 else q95_v * 1.28)
        for k in range(n_band):
            vals.append(0.5 * (q05_v + q10_v) if k % 2 == 0 else 0.5 * (q90_v + q95_v))
        rem_mean = (100.0 * es_v * (1.0 + (-0.003, 0.0, 0.003)[r_idx]) - sum(vals)) / n_in80
        lo_i = max(q10_v * 1.03, min(rem_mean * 0.95, q50_v * 0.95))
        hi_i = min(q90_v * 0.97, max(rem_mean * 1.05, 2.0 * rem_mean - lo_i))
        for k in range(n_in80):
            f_k = k / max(1, n_in80 - 1)
            vals.append(min(q90_v * 0.98, max(q10_v * 1.02, lo_i + (hi_i - lo_i) * f_k)))
        cyc = [0.0] * 100
        for k, v in enumerate(vals):
            cyc[(k % 4) * 25 + (k // 4)] = round(float(v), 6)
        return cyc

    # 2. Build E2 (2,000 rows/run) + non-tail E3:0.40 (2,000 rows/run) + tail E3:0.75 (10,000 rows/run)
    e2_rows: list[dict[str, object]] = []
    for r_idx in range(3):
        rid = f"ec-e2-r{r_idx + 1}"
        cyc = _make_calibrated_service_cycle(2, r_idx)
        for idx in range(2000):
            sv = cyc[(idx + (idx // 100) * 7) % 100]
            e2_rows.append(
                {
                    "attempt_index": idx,
                    "request_id": f"{rid}-req-{idx:05d}",
                    "run_id": rid,
                    "model_id": "main7b",
                    "stage": "E2",
                    "arrival_mode": "CONCURRENCY_CAP",
                    "split": "SELECTION",
                    "generation_mode": "FIXED_LENGTH",
                    "task_class": "SYNTHETIC_RETRIEVAL",
                    "completed": True,
                    "state_qualified": True,
                    "input_tokens": 128,
                    "output_max_tokens": 32,
                    "output_tokens": 32,
                    "c_adm": 2,
                    "q_adm": 0,
                    "wait_s": 0.0,
                    "service_s": sv,
                    "total_s": sv,
                }
            )

    x_s0 = {
        "input_tokens": 128,
        "task_class": "SYNTHETIC_RETRIEVAL",
        "generation_mode": "FIXED_LENGTH",
    }
    es0, _ = online_service_moments(s0_fit.s0_model, len_m, x_s0, {"c_adm": 1, "q_adm": 0}, 32)
    s0_spec = service_distribution_spec(s0_fit.s0_model, x_s0, {"c_adm": 1, "q_adm": 0}, 32)

    def _s0_sampler(_att: object, rng_i: random.Random) -> float:
        return float(sample_distribution(s0_spec, rng_i))

    sched_map: dict[str, str] = {}
    e3_all_rows: list[dict[str, object]] = []
    for rho_t, n_rows, seed_base in ((0.40, 2000, 9100), (0.75, 10000, 9200)):
        lam = rho_t / es0
        prelim_by_run: dict[str, list[dict[str, object]]] = {}
        for r_idx in range(3):
            rid = f"ec-e3-{int(rho_t * 100):03d}-r{r_idx + 1}"
            rng_s = random.Random(seed_base + r_idx)
            cur_off = 0.0
            s_cyc = _make_calibrated_service_cycle(1, r_idx)
            sched_rows: list[dict[str, object]] = []
            recs_r: list[dict[str, object]] = []
            for idx in range(n_rows):
                if idx > 0:
                    cur_off += rng_s.expovariate(lam)
                off_s = round(cur_off, 6)
                req_id = f"{rid}-req-{idx:05d}"
                sched_rows.append(
                    {
                        "attempt_index": idx,
                        "request_id": req_id,
                        "phase": "MEASUREMENT",
                        "planned_offset_s": off_s,
                        "input_tokens": 128,
                        "output_max_tokens": 32,
                        "task_class": "SYNTHETIC_RETRIEVAL",
                        "generation_mode": "FIXED_LENGTH",
                    }
                )
                sv = s_cyc[(idx + (idx // 100) * 7) % 100]
                recs_r.append(
                    {
                        "attempt_index": idx,
                        "request_id": req_id,
                        "run_id": rid,
                        "model_id": "main7b",
                        "stage": "E3",
                        "arrival_mode": "POISSON_RHO",
                        "rho_target": rho_t,
                        "planned_rate_rps": lam,
                        "split": "SELECTION",
                        "phase": "MEASUREMENT",
                        "planned_offset_s": off_s,
                        "arrival_s": off_s,
                        # Gap 8B (8B-1): run-level drain evidence replicated on SELECTION records.
                        "drain_evidence": {"drained": True, "active_after_drain": 0, "waiting_after_drain": 0},
                        "generation_mode": "FIXED_LENGTH",
                        "task_class": "SYNTHETIC_RETRIEVAL",
                        "completed": True,
                        "state_qualified": True,
                        "input_tokens": 128,
                        "output_max_tokens": 32,
                        "output_tokens": 32,
                        "c_adm": 1,
                        "q_adm": 0,
                        "wait_s": 0.0,
                        "service_s": sv,
                        "total_s": sv,
                    }
                )
            sched_map[rid] = canonical_schedule_rows_sha256(sched_rows)
            prelim_by_run[rid] = recs_r

        tmp_qp = QueuePolicy(
            mc_replications=10,
            base_seed=20261013,
            final_schedule_sha256_by_run=sched_map,
        )
        for r_idx in range(3):
            rid = f"ec-e3-{int(rho_t * 100):03d}-r{r_idx + 1}"
            recs_r = prelim_by_run[rid]
            sc_r = build_queue_scenario(
                {
                    "run_id": rid,
                    "model_id": "main7b",
                    "stage": "E3",
                    "arrival_mode": "POISSON_RHO",
                    "rho_target": rho_t,
                    "planned_rate_rps": lam,
                    "schedule_sha256": sched_map[rid],
                    "planned_schedule": [
                        {
                            "attempt_index": int(r["attempt_index"]),
                            "request_id": str(r["request_id"]),
                            "phase": "MEASUREMENT",
                            "planned_offset_s": float(r["planned_offset_s"]),
                            "input_tokens": 128,
                            "output_max_tokens": 32,
                            "task_class": "SYNTHETIC_RETRIEVAL",
                            "generation_mode": "FIXED_LENGTH",
                        }
                        for r in recs_r
                    ],
                    "records": recs_r,
                },
                queue_policy=tmp_qp,
            )
            q1_p = simulate_scenario_serial(
                sc_r, _s0_sampler, policy=tmp_qp, deadlines_s=(0.5, 1.0, 2.0)
            ).to_payload()
            r_shift = (-0.008, 0.0, 0.008)[r_idx]
            mean_t = float(q1_p["mean_total_s"]) * (1.0 + r_shift)
            p95_t = float(q1_p["p95_total_s"]) * (1.0 + r_shift)
            p99_t = float(q1_p["p99_total_s"]) * (1.0 + r_shift)
            dl_p = {
                float(k): 1.0 - float(v)
                for k, v in q1_p["miss_prob_by_deadline"].items()  # type: ignore[union-attr]
            }
            t_sorted = [0.0] * 100
            if p95_t < 1.0:
                c05 = min(92, max(1, round(dl_p[0.5] * 100.0) + (-1, 0, 1)[r_idx]))
                c10 = min(98, max(96, round(dl_p[1.0] * 100.0) + (-1, 0, 1)[r_idx]))
                for k in range(100):
                    if k < c05:
                        t_sorted[k] = 0.22 + 0.25 * (k / max(1, c05 - 1))
                    elif k < 94:
                        t_sorted[k] = 0.51 + max(0.01, p95_t - 0.52) * (
                            (k - c05) / max(1, 93 - c05)
                        )
                    elif k in (94, 95):
                        t_sorted[k] = p95_t
                    elif k < c10:
                        t_sorted[k] = min(0.985, p95_t + 0.02 * (k - 95))
                    elif k < 98:
                        t_sorted[k] = 1.02
                    else:
                        t_sorted[k] = max(1.02, p99_t)
            else:
                c05 = min(93, max(1, round(dl_p[0.5] * 100.0) + (-1, 0, 1)[r_idx]))
                c10 = min(94, max(c05 + 1, round(dl_p[1.0] * 100.0) + (-1, 0, 1)[r_idx]))
                for k in range(100):
                    if k < c05:
                        t_sorted[k] = 0.22 + 0.26 * (k / max(1, c05 - 1))
                    elif k < c10:
                        t_sorted[k] = 0.52 + 0.46 * ((k - c05) / max(1, c10 - c05 - 1))
                    elif k < 94:
                        t_sorted[k] = 1.02 + max(0.02, p95_t - 1.04) * (
                            (k - c10) / max(1, 93 - c10)
                        )
                    elif k in (94, 95):
                        t_sorted[k] = p95_t
                    elif k in (96, 97):
                        t_sorted[k] = 0.5 * (p95_t + p99_t)
                    else:
                        t_sorted[k] = p99_t
            cur_m = sum(t_sorted) / 100.0
            d_sum = (mean_t - cur_m) * 100.0
            n_adj = max(1, min(c05, 70))
            for k in range(n_adj):
                t_sorted[k] = min(0.485, max(0.15, t_sorted[k] + d_sum / n_adj))
            t_cyc = [0.0] * 100
            for k, tv in enumerate(t_sorted):
                t_cyc[(k % 4) * 25 + (k // 4)] = round(float(tv), 6)
            for idx, rec in enumerate(recs_r):
                s_v = float(rec["service_s"])
                t_v = t_cyc[idx % 100]
                if dl_p[2.0] > 0.99 and idx < (r_idx + 1) * 5:
                    t_v = max(t_v, 2.005)
                rec["total_s"] = round(t_v, 6)
                rec["wait_s"] = round(max(0.0, t_v - s_v), 6)
            e3_all_rows.extend(recs_r)

    q_pol = QueuePolicy(
        mc_replications=10,
        base_seed=20261013,
        final_schedule_sha256_by_run=sched_map,
    )
    multi_records = [*e2_rows, *e3_all_rows]
    rep_multi = evaluate_selection_adequacy(
        multi_records,
        selection_report=sel_rep,
        length_model=len_m,
        s0_fit=s0_fit,
        queue_policy=q_pol,
        uncertainty_policy=u_pol,
        deadlines_s=(0.5, 1.0, 2.0),
        train_split_sha256="a" * 64,
        selection_split_sha256="b" * 64,
        fitted_model_sha256=fitted_sha,
        declared_operating_region=(
            "E2:CONCURRENCY_CAP:C=1..8",
            "E3:POISSON_RHO:rho=0.40..0.75",
        ),
    )
    assert rep_multi["adequacy_decision"] == "ADEQUATE_IN_DECLARED_REGION"
    assert (
        rep_multi["cells"]["E3:POISSON_RHO:rho=0.40"]["pipeline_targets"]["p99_latency"]["status"]
        == "NOT_TAIL_CELL"
    )
    assert (
        rep_multi["cells"]["E3:POISSON_RHO:rho=0.75"]["pipeline_targets"]["p99_latency"]["status"]
        == "PASS"
    )
    multi_sha = hashlib.sha256(json.dumps(rep_multi, sort_keys=True).encode("utf-8")).hexdigest()
    # An unanchored schedule must not acquire predictive provenance merely by
    # hashing the rows supplied to the evaluator after measurements exist.
    with pytest.raises(ManifestIntegrityError, match="SELECTION schedule anchor"):
        evaluate_selection_adequacy(
            multi_records,
            selection_report=sel_rep,
            length_model=len_m,
            s0_fit=s0_fit,
            queue_policy=QueuePolicy(mc_replications=10, base_seed=20261013),
            uncertainty_policy=u_pol,
            deadlines_s=(0.5, 1.0, 2.0),
            train_split_sha256="a" * 64,
            selection_split_sha256="b" * 64,
            fitted_model_sha256=fitted_sha,
        )
    verified_multi = verify_selection_adequacy_report(
        rep_multi,
        actual_selection_adequacy_sha256=multi_sha,
        expected_selection_adequacy_sha256=multi_sha,
        selection_records=multi_records,
        selection_report=sel_rep,
        length_model=len_m,
        s0_fit=s0_fit,
        queue_policy=q_pol,
        uncertainty_policy=u_pol,
        deadlines_s=(0.5, 1.0, 2.0),
        actual_train_split_sha256="a" * 64,
        actual_selection_split_sha256="b" * 64,
        expected_fitted_model_sha256=fitted_sha,
    )
    assert verified_multi["adequacy_decision"] == "ADEQUATE_IN_DECLARED_REGION"

    # A re-hashed, numerically plausible report is not evidence if its bootstrap
    # interval was changed. Source/model metadata and point estimates stay valid.
    tampered_interval = json.loads(json.dumps(rep_multi))
    interval = tampered_interval["cells"]["E3:POISSON_RHO:rho=0.75"][
        "pipeline_targets"
    ]["mean_latency"]["interval"]
    interval["lower"] = (interval["lower"] + interval["point"]) / 2
    interval["upper"] = (interval["upper"] + interval["point"]) / 2
    tampered_interval_sha = hashlib.sha256(
        json.dumps(tampered_interval, sort_keys=True).encode("utf-8")
    ).hexdigest()
    with pytest.raises(RuntimeError, match="recomputed SELECTION"):
        verify_selection_adequacy_report(
            tampered_interval,
            actual_selection_adequacy_sha256=tampered_interval_sha,
            expected_selection_adequacy_sha256=tampered_interval_sha,
            selection_records=multi_records,
            selection_report=sel_rep,
            length_model=len_m,
            s0_fit=s0_fit,
            queue_policy=q_pol,
            uncertainty_policy=u_pol,
            deadlines_s=(0.5, 1.0, 2.0),
            actual_train_split_sha256="a" * 64,
            actual_selection_split_sha256="b" * 64,
            expected_fitted_model_sha256=fitted_sha,
        )

    # 3. Verify tampering with cell observed_point (even with matching interval.point) is caught
    tampered_cov = json.loads(json.dumps(rep_multi))
    c80_blk = tampered_cov["cells"]["E2:CONCURRENCY_CAP:C=1..8"]["pipeline_targets"][
        "calibration_coverage"
    ]["by_level"]["coverage_80"]
    c80_blk["observed_point"] = 0.82
    c80_blk["interval"]["point"] = 0.02
    c80_blk["interval"]["lower"] = 0.01
    c80_blk["interval"]["upper"] = 0.03
    tampered_cov_sha = hashlib.sha256(
        json.dumps(tampered_cov, sort_keys=True).encode("utf-8")
    ).hexdigest()
    with pytest.raises(RuntimeError, match="service_mean or coverage point mismatch"):
        verify_selection_adequacy_report(
            tampered_cov,
            actual_selection_adequacy_sha256=tampered_cov_sha,
            expected_selection_adequacy_sha256=tampered_cov_sha,
            selection_records=multi_records,
            selection_report=sel_rep,
            length_model=len_m,
            s0_fit=s0_fit,
            queue_policy=q_pol,
            uncertainty_policy=u_pol,
            deadlines_s=(0.5, 1.0, 2.0),
            actual_train_split_sha256="a" * 64,
            actual_selection_split_sha256="b" * 64,
            expected_fitted_model_sha256=fitted_sha,
        )

    # 4. Out-of-support S0 mark in Q1-serial -> UNSUPPORTED_S0
    unsupp_s0_rows = []
    for r in e3_all_rows[:6000]:
        rc = dict(r)
        rc["input_tokens"] = 512  # not in S0 support (128, 256)
        unsupp_s0_rows.append(rc)
    # Freeze the altered synthetic workload independently of adequacy evaluation.
    unsupp_schedule_hashes = {
        rid: canonical_schedule_rows_sha256([
            {
                "attempt_index": r["attempt_index"],
                "request_id": r["request_id"],
                "phase": "MEASUREMENT",
                "planned_offset_s": r["planned_offset_s"],
                "input_tokens": r["input_tokens"],
                "output_max_tokens": r["output_max_tokens"],
                "task_class": r["task_class"],
                "generation_mode": r["generation_mode"],
            }
            for r in unsupp_s0_rows if r["run_id"] == rid
        ])
        for rid in {str(r["run_id"]) for r in unsupp_s0_rows}
    }
    rep_unsupp_s0 = evaluate_selection_adequacy(
        unsupp_s0_rows,
        selection_report=sel_rep,
        length_model=len_m,
        s0_fit=s0_fit,
        queue_policy=QueuePolicy(
            mc_replications=2, base_seed=20261013,
            final_schedule_sha256_by_run=unsupp_schedule_hashes,
        ),
        uncertainty_policy=u_pol,
        deadlines_s=(0.5, 1.0, 2.0),
        train_split_sha256="a" * 64,
        selection_split_sha256="b" * 64,
        fitted_model_sha256=fitted_sha,
        declared_operating_region=("E3:POISSON_RHO:rho=0.40..0.75",),
    )
    assert (
        rep_unsupp_s0["cells"]["E3:POISSON_RHO:rho=0.40"]["cell_adequacy_decision"]
        == "UNSUPPORTED_S0"
    )
    assert rep_unsupp_s0["adequacy_decision"] == "INCONCLUSIVE"

    # 5. TOML-native stage/arrival names (E1:SEQUENTIAL, E2:CLOSED_LOOP, OPEN-DEV:POISSON_RHO)
    # including out-of-region stress cells (C=16, rho=0.92) alongside in-region cells
    e1_seq_rows: list[dict[str, object]] = []
    e2_closed_in_rows: list[dict[str, object]] = []
    e2_closed_c16_rows: list[dict[str, object]] = []
    for r_idx in range(3):
        rid_e1 = f"toml-e1-r{r_idx + 1}"
        rid_e2_in = f"toml-e2-c2-r{r_idx + 1}"
        rid_e2_c16 = f"toml-e2-c16-r{r_idx + 1}"
        cyc1 = _make_calibrated_service_cycle(1, r_idx)
        cyc2 = _make_calibrated_service_cycle(2, r_idx)
        for idx in range(2000):
            sv1 = cyc1[(idx + (idx // 100) * 7) % 100]
            sv2 = cyc2[(idx + (idx // 100) * 7) % 100]
            e1_seq_rows.append(
                {
                    "attempt_index": idx,
                    "request_id": f"{rid_e1}-req-{idx:05d}",
                    "run_id": rid_e1,
                    "model_id": "main7b",
                    "stage": "E1",
                    "arrival_mode": "SEQUENTIAL",
                    "split": "SELECTION",
                    "generation_mode": "FIXED_LENGTH",
                    "task_class": "SYNTHETIC_RETRIEVAL",
                    "completed": True,
                    "state_qualified": True,
                    "input_tokens": 128,
                    "output_max_tokens": 32,
                    "output_tokens": 32,
                    "c_adm": 1,
                    "q_adm": 0,
                    "wait_s": 0.0,
                    "service_s": sv1,
                    "total_s": sv1,
                }
            )
            e2_closed_in_rows.append(
                {
                    "attempt_index": idx,
                    "request_id": f"{rid_e2_in}-req-{idx:05d}",
                    "run_id": rid_e2_in,
                    "model_id": "main7b",
                    "stage": "E2",
                    "arrival_mode": "CLOSED_LOOP",
                    "client_concurrency": 2,
                    "split": "SELECTION",
                    "generation_mode": "FIXED_LENGTH",
                    "task_class": "SYNTHETIC_RETRIEVAL",
                    "completed": True,
                    "state_qualified": True,
                    "input_tokens": 128,
                    "output_max_tokens": 32,
                    "output_tokens": 32,
                    "c_adm": 2,
                    "q_adm": 0,
                    "wait_s": 0.0,
                    "service_s": sv2,
                    "total_s": sv2,
                }
            )
            # C=16 contention stress cell outside C=1..8 with +60% contention inflation
            e2_closed_c16_rows.append(
                {
                    "attempt_index": idx,
                    "request_id": f"{rid_e2_c16}-req-{idx:05d}",
                    "run_id": rid_e2_c16,
                    "model_id": "main7b",
                    "stage": "E2",
                    "arrival_mode": "CLOSED_LOOP",
                    "client_concurrency": 16,
                    "split": "SELECTION",
                    "generation_mode": "FIXED_LENGTH",
                    "task_class": "SYNTHETIC_RETRIEVAL",
                    "completed": True,
                    "state_qualified": True,
                    "input_tokens": 128,
                    "output_max_tokens": 32,
                    "output_tokens": 32,
                    "c_adm": 16,
                    "q_adm": 0,
                    "wait_s": 0.0,
                    "service_s": round(sv2 * 1.60, 6),
                    "total_s": round(sv2 * 1.60, 6),
                }
            )

    open_dev_rows: list[dict[str, object]] = []
    for r in e3_all_rows:
        rc = dict(r)
        rc["stage"] = "OPEN-DEV"
        open_dev_rows.append(rc)

    toml_full_records = [*e1_seq_rows, *e2_closed_in_rows, *e2_closed_c16_rows, *open_dev_rows]
    rep_toml = evaluate_selection_adequacy(
        toml_full_records,
        selection_report=sel_rep,
        length_model=len_m,
        s0_fit=s0_fit,
        queue_policy=q_pol,
        uncertainty_policy=u_pol,
        deadlines_s=(0.5, 1.0, 2.0),
        train_split_sha256="a" * 64,
        selection_split_sha256="b" * 64,
        fitted_model_sha256=fitted_sha,
        declared_operating_region=(
            "E2:CONCURRENCY_CAP:C=1..8",
            "E3:POISSON_RHO:rho=0.40..0.75",
        ),
    )
    assert rep_toml["adequacy_decision"] == "ADEQUATE_IN_DECLARED_REGION"
    assert rep_toml["cells"]["E1:SEQUENTIAL"]["in_declared_region"] is False
    assert (
        rep_toml["cells"]["E1:SEQUENTIAL"]["cell_adequacy_decision"]
        == "ADEQUATE_IN_DECLARED_REGION"
    )
    assert rep_toml["cells"]["E2:CLOSED_LOOP:C=2"]["in_declared_region"] is True
    assert rep_toml["cells"]["E2:CLOSED_LOOP:C=16"]["in_declared_region"] is False
    assert rep_toml["cells"]["E2:CLOSED_LOOP:C=16"]["cell_adequacy_decision"] == "NOT_ADEQUATE"
    assert rep_toml["cells"]["OPEN-DEV:POISSON_RHO:rho=0.40"]["in_declared_region"] is True
    assert (
        rep_toml["cells"]["OPEN-DEV:POISSON_RHO:rho=0.40"]["pipeline_targets"]["p99_latency"]["status"]
        == "NOT_TAIL_CELL"
    )
    assert rep_toml["cells"]["OPEN-DEV:POISSON_RHO:rho=0.75"]["in_declared_region"] is True
    assert (
        rep_toml["cells"]["OPEN-DEV:POISSON_RHO:rho=0.75"]["pipeline_targets"]["p99_latency"]["status"]
        == "PASS"
    )
    rep_toml_sha = hashlib.sha256(json.dumps(rep_toml, sort_keys=True).encode("utf-8")).hexdigest()
    verified_toml = verify_selection_adequacy_report(
        rep_toml,
        actual_selection_adequacy_sha256=rep_toml_sha,
        expected_selection_adequacy_sha256=rep_toml_sha,
        selection_records=toml_full_records,
        selection_report=sel_rep,
        length_model=len_m,
        s0_fit=s0_fit,
        queue_policy=q_pol,
        uncertainty_policy=u_pol,
        deadlines_s=(0.5, 1.0, 2.0),
        actual_train_split_sha256="a" * 64,
        actual_selection_split_sha256="b" * 64,
        expected_fitted_model_sha256=fitted_sha,
    )
    assert verified_toml["adequacy_decision"] == "ADEQUATE_IN_DECLARED_REGION"

    # 6. Direct programmatic gate-compatibility audit: load TOML -> expand_runs ->
    # count runs/replicates/completions per cell & split -> verify against adequacy gate
    from analysis.main.evaluate import verify_campaign_selection_gate_compatibility
    from paper1.nvidia_contract import (
        ContractMode,
        GenerationMode,
        SamplingConfig,
        Split,
        build_amended_development_campaign_toml,
        build_amended_final_campaign_toml,
        build_amended_main_campaign_toml,
        build_amended_pilot_campaign_toml,
        derive_phase_campaign_config,
        expand_runs,
        load_campaign,
        render_phase_campaign_toml,
    )

    repo_root = Path(__file__).resolve().parents[1]
    c_v1 = load_campaign(repo_root / "configs" / "nvidia-campaign-v1.toml")
    assert c_v1.resolved_contract_mode == ContractMode.LEGACY_V1
    compat_v1 = verify_campaign_selection_gate_compatibility(c_v1)
    assert compat_v1["compatible"] is False
    assert compat_v1["total_runs"] == 132
    assert compat_v1["split_run_counts"] == {"TRAIN": 54, "SELECTION": 27, "FINAL": 51}
    assert any(
        "INSUFFICIENT_SELECTION_REPLICATES:E1:P01:runs=2:seeds=1:required=3" in err
        for err in compat_v1["errors"]
    )
    assert any(
        "INSUFFICIENT_SELECTION_COMPLETION_TARGET:OPEN-DEV:RHO075:got=2000:required=10000" in err
        for err in compat_v1["errors"]
    )
    assert any(
        "INSUFFICIENT_SELECTION_COMPLETION_TARGET:OPEN-DEV:RHO092:got=2000:required=10000" in err
        for err in compat_v1["errors"]
    )

    # Phase 1: PILOT_ONLY (bounded smoke, dry-run, and runtime-sizing harness)
    c_pilot = load_campaign(repo_root / "configs" / "nvidia-campaign-v2-pilot.toml")
    assert c_pilot.resolved_contract_mode == ContractMode.PILOT_ONLY
    assert c_pilot.seeds == (11, 47)
    pilot_runs = expand_runs(c_pilot)
    assert len(pilot_runs) == 30
    assert sum(r.completion_target for r in pilot_runs) == 6300
    assert sum(r.attempt_budget for r in pilot_runs) == 6930
    compat_pilot_default = verify_campaign_selection_gate_compatibility(
        c_pilot, require_no_final_runs=True
    )
    assert compat_pilot_default["compatible"] is False
    assert (
        "PILOT_ONLY_CONTRACT_CANNOT_CERTIFY_SELECTION_ADEQUACY"
        in compat_pilot_default["errors"]
    )
    assert compat_pilot_default["total_runs"] == 30
    assert compat_pilot_default["split_run_counts"] == {"TRAIN": 15, "SELECTION": 15, "FINAL": 0}
    assert compat_pilot_default["split_completion_targets"] == {
        "TRAIN": 3000,
        "SELECTION": 3300,
        "FINAL": 0,
    }
    assert compat_pilot_default["final_cells"] == []
    assert compat_pilot_default["in_region_gating_cells"] == [
        "E1:P02",
        "E1:P03",
        "E1:P04",
        "E1:P05",
        "E2:Q01",
        "E2:Q03",
        "OPEN-DEV:RHO040",
        "OPEN-DEV:RHO075",
    ]
    assert compat_pilot_default["out_of_region_stress_cells"] == ["OPEN-DEV:RHO092"]

    # Phase 2: DEVELOPMENT (full TRAIN + SELECTION adequacy & model-freeze phase)
    c_dev = load_campaign(repo_root / "configs" / "nvidia-campaign-v2-dev.toml")
    assert c_dev.resolved_contract_mode == ContractMode.DEVELOPMENT
    compat_dev = verify_campaign_selection_gate_compatibility(
        c_dev, require_no_final_runs=True
    )
    assert compat_dev["compatible"] is True
    assert compat_dev["errors"] == []
    assert compat_dev["total_runs"] == 135
    assert compat_dev["split_run_counts"] == {"TRAIN": 54, "SELECTION": 81, "FINAL": 0}
    assert compat_dev["split_completion_targets"] == {
        "TRAIN": 108000,
        "SELECTION": 210000,
        "FINAL": 0,
    }
    assert compat_dev["final_cells"] == []
    assert compat_dev["in_region_gating_cells"] == [
        "E1:P01",
        "E1:P02",
        "E1:P03",
        "E1:P04",
        "E1:P05",
        "E1:P06",
        "E2:Q01",
        "E2:Q02",
        "E2:Q03",
        "E2:Q05",
        "OPEN-DEV:RHO040",
        "OPEN-DEV:RHO075",
    ]
    assert compat_dev["out_of_region_stress_cells"] == [
        "E2:Q04",
        "E2:Q06",
        "OPEN-DEV:RHO092",
    ]

    # Phase 3: FINAL (locked confirmatory phase)
    c_final = load_campaign(repo_root / "configs" / "nvidia-campaign-v2-final.toml")
    assert c_final.resolved_contract_mode == ContractMode.FINAL
    final_runs = expand_runs(c_final)
    assert len(final_runs) == 51
    assert all(r.split == Split.FINAL for r in final_runs)
    assert sum(r.completion_target for r in final_runs) == 174000
    assert sum(r.attempt_budget for r in final_runs) == 191400

    import tempfile

    # Verify Pilot and Development manifests structurally reject any FINAL cell at load time
    bad_pilot_toml = (
        build_amended_pilot_campaign_toml()
        + '\n[[cells]]\nstage = "E1"\ncell_id = "H01"\nmodel_id = "main7b"\n'
        "input_tokens = 128\noutput_max_tokens = 64\nclient_concurrency = 1\n"
        'generation_modes = ["FIXED_LENGTH", "NATURAL_EOS"]\n'
        'arrival_mode = "SEQUENTIAL"\nsampling_class = "ORDINARY"\n'
        'seed_splits = { "11" = "FINAL", "47" = "FINAL" }\n'
    )
    bad_dev_toml = (
        build_amended_development_campaign_toml()
        + '\n[[cells]]\nstage = "E1"\ncell_id = "H01"\nmodel_id = "main7b"\n'
        "input_tokens = 128\noutput_max_tokens = 64\nclient_concurrency = 1\n"
        'generation_modes = ["FIXED_LENGTH", "NATURAL_EOS"]\n'
        'arrival_mode = "SEQUENTIAL"\nsampling_class = "ORDINARY"\n'
        'seed_splits = { "11" = "FINAL", "29" = "FINAL", "47" = "FINAL" }\n'
    )
    with tempfile.TemporaryDirectory() as td:
        bad_pilot_path = Path(td) / "bad-pilot.toml"
        bad_pilot_path.write_text(bad_pilot_toml, encoding="utf-8")
        with pytest.raises(ValueError, match="forbids FINAL splits"):
            load_campaign(bad_pilot_path)
        bad_dev_path = Path(td) / "bad-dev.toml"
        bad_dev_path.write_text(bad_dev_toml, encoding="utf-8")
        with pytest.raises(ValueError, match="forbids FINAL splits"):
            load_campaign(bad_dev_path)

    c_main = load_campaign(repo_root / "configs" / "nvidia-campaign-v2-main.toml")
    assert c_main.resolved_contract_mode == ContractMode.FULL_STUDY
    compat_main = verify_campaign_selection_gate_compatibility(c_main)
    assert compat_main["compatible"] is True
    assert compat_main["errors"] == []
    assert compat_main["total_runs"] == 186
    assert compat_main["split_run_counts"] == {"TRAIN": 54, "SELECTION": 81, "FINAL": 51}
    assert compat_main["split_completion_targets"] == {
        "TRAIN": 108000,
        "SELECTION": 210000,
        "FINAL": 174000,
    }
    assert compat_main["final_cells"] == [
        "E1:H01",
        "E1:H02",
        "E3:RHO020",
        "E3:RHO040",
        "E3:RHO060",
        "E3:RHO075",
        "E3:RHO085",
        "E3:RHO092",
        "E4:MIX1-PERIODIC",
        "E5:MIX040",
        "E5:MIX085",
        "E5:S01",
        "E5:S02",
        "E5:S03",
        "E5:S04",
    ]
    # Verify exact partition of FULL_STUDY into DEVELOPMENT + FINAL and deterministic rendering
    assert (repo_root / "configs" / "nvidia-campaign-v2-pilot.toml").read_text(
        encoding="utf-8"
    ) == build_amended_pilot_campaign_toml()
    assert (repo_root / "configs" / "nvidia-campaign-v2-dev.toml").read_text(
        encoding="utf-8"
    ) == build_amended_development_campaign_toml()
    assert (repo_root / "configs" / "nvidia-campaign-v2-final.toml").read_text(
        encoding="utf-8"
    ) == build_amended_final_campaign_toml()
    assert (repo_root / "configs" / "nvidia-campaign-v2-main.toml").read_text(
        encoding="utf-8"
    ) == build_amended_main_campaign_toml()
    dev_keys = {
        (r.stage, r.cell_id, r.replicate_seed, r.generation_mode, r.split, r.completion_target)
        for r in expand_runs(c_dev)
    }
    final_keys = {
        (r.stage, r.cell_id, r.replicate_seed, r.generation_mode, r.split, r.completion_target)
        for r in expand_runs(c_final)
    }
    main_keys = {
        (r.stage, r.cell_id, r.replicate_seed, r.generation_mode, r.split, r.completion_target)
        for r in expand_runs(c_main)
    }
    assert dev_keys.isdisjoint(final_keys)
    assert dev_keys | final_keys == main_keys
    # Verify post-pilot sample budget adjustment on DEVELOPMENT
    c_dev_rescaled = derive_phase_campaign_config(
        c_main,
        ContractMode.DEVELOPMENT,
        sampling=SamplingConfig(
            ordinary_completion_target=2500,
            ordinary_attempt_budget=2750,
            tail_completion_target=12000,
            tail_attempt_budget=13200,
        ),
    )
    rescaled_runs = expand_runs(c_dev_rescaled)
    assert len(rescaled_runs) == 135
    assert sum(r.completion_target for r in rescaled_runs) == 129 * 2500 + 6 * 12000
    assert render_phase_campaign_toml(c_dev_rescaled).startswith(
        'schema_version = "1.1.0"\ncampaign_id = "nvidia-campaign-v2-dev"\ncontract_mode = "DEVELOPMENT"\n'
    )

    # Bind synthetic SELECTION records directly to RunPlan objects expanded from
    # configs/nvidia-campaign-v2-main.toml (preserving TOML cell_id, run_id, completion_target)
    main_sel_runs = [r for r in expand_runs(c_main) if r.split == Split.SELECTION]
    e1_p01_runs = [
        r
        for r in main_sel_runs
        if r.stage == "E1"
        and r.cell_id == "P01"
        and r.generation_mode == GenerationMode.FIXED_LENGTH
    ]
    e2_q01_runs = [
        r
        for r in main_sel_runs
        if r.stage == "E2"
        and r.cell_id == "Q01"
        and r.generation_mode == GenerationMode.FIXED_LENGTH
    ]
    e2_q04_runs = [
        r
        for r in main_sel_runs
        if r.stage == "E2"
        and r.cell_id == "Q04"
        and r.generation_mode == GenerationMode.FIXED_LENGTH
    ]
    open_040_runs = [
        r for r in main_sel_runs if r.stage == "OPEN-DEV" and r.cell_id == "RHO040"
    ]
    open_075_runs = [
        r for r in main_sel_runs if r.stage == "OPEN-DEV" and r.cell_id == "RHO075"
    ]
    assert len(e1_p01_runs) == 3
    assert len(e2_q01_runs) == 3
    assert len(e2_q04_runs) == 3
    assert len(open_040_runs) == 3
    assert len(open_075_runs) == 3
    assert all(r.completion_target == 10000 for r in open_075_runs)

    expanded_records: list[dict[str, object]] = []
    for r_idx, rp in enumerate(e1_p01_runs):
        for row in e1_seq_rows[r_idx * 2000 : (r_idx + 1) * 2000]:
            rc = dict(row)
            rc["run_id"] = rp.run_id
            rc["stage"] = rp.stage
            rc["cell_id"] = rp.cell_id
            rc["arrival_mode"] = rp.arrival_mode.value
            expanded_records.append(rc)
    for r_idx, rp in enumerate(e2_q01_runs):
        for row in e2_closed_in_rows[r_idx * 2000 : (r_idx + 1) * 2000]:
            rc = dict(row)
            rc["run_id"] = rp.run_id
            rc["stage"] = rp.stage
            rc["cell_id"] = rp.cell_id
            rc["arrival_mode"] = rp.arrival_mode.value
            rc["client_concurrency"] = rp.client_concurrency
            expanded_records.append(rc)
    for r_idx, rp in enumerate(e2_q04_runs):
        for row in e2_closed_c16_rows[r_idx * 2000 : (r_idx + 1) * 2000]:
            rc = dict(row)
            rc["run_id"] = rp.run_id
            rc["stage"] = rp.stage
            rc["cell_id"] = rp.cell_id
            rc["arrival_mode"] = rp.arrival_mode.value
            rc["client_concurrency"] = rp.client_concurrency
            expanded_records.append(rc)
    for r_idx, rp in enumerate(open_040_runs):
        src_rid = f"ec-e3-040-r{r_idx + 1}"
        for row in [r for r in open_dev_rows if r["run_id"] == src_rid]:
            rc = dict(row)
            rc["run_id"] = rp.run_id
            rc["stage"] = rp.stage
            rc["cell_id"] = rp.cell_id
            rc["arrival_mode"] = rp.arrival_mode.value
            rc["rho_target"] = rp.rho_nominal
            expanded_records.append(rc)
    for r_idx, rp in enumerate(open_075_runs):
        src_rid = f"ec-e3-075-r{r_idx + 1}"
        for row in [r for r in open_dev_rows if r["run_id"] == src_rid]:
            rc = dict(row)
            rc["run_id"] = rp.run_id
            rc["stage"] = rp.stage
            rc["cell_id"] = rp.cell_id
            rc["arrival_mode"] = rp.arrival_mode.value
            rc["rho_target"] = rp.rho_nominal
            expanded_records.append(rc)

    _, exp_comp_by_run, _, partitioned_expanded = _partition_selection_cells(
        expanded_records
    )
    assert set(partitioned_expanded.keys()) == {
        "E1:P01",
        "E2:Q01",
        "E2:Q04",
        "OPEN-DEV:RHO040",
        "OPEN-DEV:RHO075",
    }
    assert (
        sum(
            len(recs)
            for recs in partitioned_expanded["OPEN-DEV:RHO075"][
                "records_by_run"
            ].values()
        )
        == 30000
    )
    assert all(exp_comp_by_run[rp.run_id] == 10000 for rp in open_075_runs)
    assert partitioned_expanded["E1:P01"]["run_ids"] == [r.run_id for r in e1_p01_runs]
    assert partitioned_expanded["E2:Q01"]["run_ids"] == [r.run_id for r in e2_q01_runs]
    assert partitioned_expanded["E2:Q04"]["run_ids"] == [r.run_id for r in e2_q04_runs]
    assert partitioned_expanded["OPEN-DEV:RHO040"]["run_ids"] == [
        r.run_id for r in open_040_runs
    ]
    assert partitioned_expanded["OPEN-DEV:RHO075"]["run_ids"] == [
        r.run_id for r in open_075_runs
    ]

    open_040_calibrated_records: list[dict[str, object]] = []
    for r_idx, rp in enumerate(open_040_runs):
        src_rid = f"ec-e3-040-r{r_idx + 1}"
        for row in [r for r in open_dev_rows if r["run_id"] == src_rid]:
            rc = dict(row)
            rc["stage"] = rp.stage
            rc["cell_id"] = rp.cell_id
            rc["arrival_mode"] = rp.arrival_mode.value
            rc["rho_target"] = rp.rho_nominal
            open_040_calibrated_records.append(rc)

    e1_e2_open_expanded_records = [
        *[r for r in expanded_records if r["stage"] in {"E1", "E2"}],
        *open_040_calibrated_records,
    ]
    rep_expanded = evaluate_selection_adequacy(
        e1_e2_open_expanded_records,
        selection_report=sel_rep,
        length_model=len_m,
        s0_fit=s0_fit,
        queue_policy=q_pol,
        uncertainty_policy=u_pol,
        deadlines_s=(0.5, 1.0, 2.0),
        train_split_sha256="a" * 64,
        selection_split_sha256="b" * 64,
        fitted_model_sha256=fitted_sha,
    )
    # Without a tail open-loop cell (rho >= 0.75), overall decision stays INCONCLUSIVE
    # even though each included in-region cell (E1:P01, E2:Q01, OPEN-DEV:RHO040) passes
    assert rep_expanded["adequacy_decision"] == "INCONCLUSIVE"
    assert rep_expanded["cells"]["E1:P01"]["cell_adequacy_decision"] == "ADEQUATE_IN_DECLARED_REGION"
    assert rep_expanded["cells"]["E2:Q01"]["in_declared_region"] is True
    assert rep_expanded["cells"]["E2:Q01"]["cell_adequacy_decision"] == "ADEQUATE_IN_DECLARED_REGION"
    assert rep_expanded["cells"]["E2:Q04"]["in_declared_region"] is False
    assert rep_expanded["cells"]["E2:Q04"]["cell_adequacy_decision"] == "NOT_ADEQUATE"
    assert rep_expanded["cells"]["OPEN-DEV:RHO040"]["in_declared_region"] is True
    assert (
        rep_expanded["cells"]["OPEN-DEV:RHO040"]["cell_adequacy_decision"]
        == "ADEQUATE_IN_DECLARED_REGION"
    )


def test_t11_three_phase_campaign_end_to_end_pipeline_audit(tmp_path: Path) -> None:
    """Verify end-to-end 3-phase campaign pipeline (PILOT, DEVELOPMENT, FINAL) across all fixed integration boundaries."""
    import dataclasses
    import importlib.util
    from typing import Any

    from paper1.nvidia_calibration import (
        CalibrationConfig,
        DeadlineCalibrationRun,
        ProbeObservation,
        SkeletonSchedule,
        capacity_search,
        estimate_campaign_eta_from_probes,
        freeze_rates_and_deadlines,
    )
    from paper1.nvidia_campaign import (
        EXTENDED_MACROBLOCK_ORDER,
        MACROBLOCK_ORDER,
        CampaignRunner,
        CampaignState,
        build_macroblock_schedule,
        plan_cell_warmup,
    )
    from paper1.nvidia_commands import (
        _load_open_loop_skeletons_from_workload,
        _verify_existing_frozen_schedule_dir,
    )
    from paper1.nvidia_contract import (
        _validate_campaign,
        compute_shared_calibration_config_sha256,
        expand_runs,
        load_campaign,
    )
    from paper1.nvidia_evidence import (
        build_main_manifest,
        verify_final_model_freeze_bundle,
        verify_manifest_integrity,
        verify_shared_calibration_reuse,
    )
    from paper1.nvidia_qualification import make_overhead_fixture, run_qualification
    from paper1.nvidia_runtime import verify_warmup_result
    from paper1.nvidia_workload import (
        AssetBuildConfig,
        SnapshotFile,
        SnapshotPath,
        build_assets,
        freeze_schedules,
        verify_assets,
    )

    repo_root = Path(__file__).resolve().parents[1]
    isolated_transfer_dir = tmp_path / "isolated_transfer_bundle"
    transfer_receipt = package_release_transfer_bundle(
        repo_root=repo_root,
        out_dir=isolated_transfer_dir,
        release_json_path=repo_root / "environment" / "nvidia" / "release.json",
    )
    assert transfer_receipt["schema_version"] == "paper1-nvidia-transfer-receipt-v2"
    bundle_root = isolated_transfer_dir / "bundle"
    for v2_rel in (
        "configs/nvidia-campaign-v2-pilot.toml",
        "configs/nvidia-campaign-v2-dev.toml",
        "configs/nvidia-campaign-v2-final.toml",
        "configs/nvidia-campaign-v2-main.toml",
    ):
        assert (bundle_root / v2_rel).is_file(), f"Missing {v2_rel} in isolated bundle"
        assert v2_rel in transfer_receipt["files"]

    c_pilot = load_campaign(bundle_root / "configs" / "nvidia-campaign-v2-pilot.toml")
    c_dev = load_campaign(bundle_root / "configs" / "nvidia-campaign-v2-dev.toml")
    c_final = load_campaign(bundle_root / "configs" / "nvidia-campaign-v2-final.toml")
    c_main = load_campaign(bundle_root / "configs" / "nvidia-campaign-v2-main.toml")
    shared_cal_sha = compute_shared_calibration_config_sha256(c_dev)
    assert compute_shared_calibration_config_sha256(c_pilot) == shared_cal_sha
    assert compute_shared_calibration_config_sha256(c_final) == shared_cal_sha
    assert compute_shared_calibration_config_sha256(c_main) == shared_cal_sha

    # 1. Verify why PILOT must include all 4 MIX1 marks (P02..P05) in E1:
    # dropping P05 (4096, 512) causes load-time validation failure and unsupported S0 marks
    with pytest.raises(ValueError, match="pilot E1 cells must cover all 4 MIX1 marks"):
        bad_cells = tuple(c for c in c_pilot.cells if c.cell_id != "P05") + (
            dataclasses.replace(
                c_pilot.cells[0],
                cell_id="P01",
                input_tokens=64,
                output_max_tokens=16,
            ),
        )
        _validate_campaign(dataclasses.replace(c_pilot, cells=bad_cells))

    # 2. Build & verify assets + freeze schedules for PILOT
    class _FixtureTokenizer:
        def apply_chat_template(self, messages: Any, **kwargs: Any) -> list[int]:
            return list(range(4 + len(messages[0]["content"].split())))

    def _make_snapshot(root: Path, model_id: str) -> SnapshotPath:
        snap = root / model_id
        snap.mkdir(parents=True, exist_ok=True)
        files = {
            "tokenizer.json": b'{"fixture":true}\n',
            "LICENSE": b"Synthetic fixture license.\n",
            "REVISION": b"synthetic-fixture-v1\n",
        }
        for name, contents in files.items():
            (snap / name).write_bytes(contents)
        return SnapshotPath(
            path=snap,
            tokenizer=_FixtureTokenizer(),
            provenance_kind="SYNTHETIC_FIXTURE",
            revision="synthetic-fixture-v1",
            files=(
                SnapshotFile(
                    "tokenizer.json",
                    "TOKENIZER_INPUT",
                    hashlib.sha256(files["tokenizer.json"]).hexdigest(),
                ),
                SnapshotFile(
                    "LICENSE",
                    "LICENSE",
                    hashlib.sha256(files["LICENSE"]).hexdigest(),
                ),
                SnapshotFile(
                    "REVISION",
                    "REVISION",
                    hashlib.sha256(files["REVISION"]).hexdigest(),
                ),
            ),
        )

    source_root = tmp_path / "source"
    source_root.mkdir()
    (source_root / "harness.py").write_text("VALUE = 1\n", encoding="utf-8")
    snapshots = {
        m: _make_snapshot(tmp_path / "snapshots", m)
        for m in ("main7b", "external3b")
    }
    synth_toks = {m: _FixtureTokenizer() for m in ("main7b", "external3b")}

    pilot_wl_dir = tmp_path / "pilot_wl"
    pilot_manifest = build_assets(
        AssetBuildConfig(
            campaign=c_pilot,
            source_root=source_root,
            source_allowlist=("harness.py",),
            tokenizer_label="synthetic-test-fixture-not-qwen-evidence",
        ),
        snapshots,
        pilot_wl_dir,
    )
    assert verify_assets(pilot_manifest, synthetic_tokenizers=synth_toks).ok
    pilot_frozen_dir = tmp_path / "pilot_frozen"
    pilot_frozen = freeze_schedules(
        pilot_manifest,
        {"main7b": 12.0},
        pilot_frozen_dir,
        synthetic_tokenizers=synth_toks,
    )
    pilot_sched_raw = json.loads(pilot_frozen.manifest_path.read_text(encoding="utf-8"))
    assert len(pilot_sched_raw["run_schedule_sha256"]["MEASUREMENT"]) == 6  # 3 OPEN-DEV cells * 2 seeds
    _verify_existing_frozen_schedule_dir(
        pilot_frozen_dir,
        caps={"main7b": 12.0},
        asset_manifest=pilot_manifest,
        synthetic_tokenizers=synth_toks,
        open_loop_runs=[r for r in expand_runs(c_pilot) if r.rho_nominal is not None],
    )

    # Verify skeleton loader parity between nvidia_commands.py and prepare-operator-inputs.py
    spec = importlib.util.spec_from_file_location(
        "prepare_operator_inputs",
        bundle_root / "environment" / "nvidia" / "prepare-operator-inputs.py",
    )
    assert spec is not None and spec.loader is not None
    prep_mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(prep_mod)
    skels_cmd = _load_open_loop_skeletons_from_workload(pilot_wl_dir, as_records=False)
    skels_prep = prep_mod._parse_skeletons_from_jsonl(pilot_manifest.measurement_open_path)
    assert skels_cmd is not None and len(skels_cmd) == 6
    assert skels_cmd == skels_prep

    # Verify macroblock scheduling across single-model 2-seed PILOT, 5-seed DEV, 3-seed FINAL, 5-seed FULL_STUDY
    mb_pilot = build_macroblock_schedule(
        expand_runs(c_pilot), lambda_cap_by_model={"main7b": 12.0}
    )
    assert len(mb_pilot) == 30
    assert {(r.model_id, r.replicate_seed) for r in mb_pilot} == {
        ("main7b", 11),
        ("main7b", 47),
    }
    mb_dev = build_macroblock_schedule(
        expand_runs(c_dev), lambda_cap_by_model={"main7b": 12.0}
    )
    assert len(mb_dev) == 135
    assert {(r.model_id, r.replicate_seed) for r in mb_dev} == {
        ("main7b", s) for s in (11, 29, 47, 61, 79)
    }
    mb_final = build_macroblock_schedule(
        expand_runs(c_final),
        lambda_cap_by_model={"main7b": 12.0, "external3b": 12.0},
    )
    assert len(mb_final) == 51
    assert [
        mb for mb in EXTENDED_MACROBLOCK_ORDER if any((r.model_id, r.replicate_seed) == mb for r in mb_final)
    ] == list(MACROBLOCK_ORDER)
    mb_main = build_macroblock_schedule(
        expand_runs(c_main),
        lambda_cap_by_model={"main7b": 12.0, "external3b": 12.0},
    )
    assert len(mb_main) == 186

    # 3. Verify 2-window (100 completions) warmup verification for PILOT
    from paper1.nvidia_runtime import default_converged_warmup_windows

    pilot_run0 = mb_pilot[0]
    wp_pilot = plan_cell_warmup(pilot_run0, lambda_cap=12.0)
    assert wp_pilot["warmup_min"] == 100
    verified_wp = verify_warmup_result(
        {
            "run_id": pilot_run0.run_id,
            "warmup_completed": 100,
            "warmup_attempted": 100,
            "elapsed_s": 12.0,
            "warmup_load_mode": wp_pilot.get("warmup_load", "cell"),
            "phase_reset_to_zero": wp_pilot["reset_e4_phase_zero"],
            "windows": default_converged_warmup_windows()[:2],
        },
        wp_pilot,
    )
    assert verified_wp["converged"] is True

    # 4. Verify ETA estimation reflects real campaign budgets across PILOT, DEVELOPMENT, and FINAL
    def _budgets_and_offsets(cfg: Any) -> tuple[dict[str, int], dict[str, float]]:
        runs_exp = expand_runs(cfg)
        att: dict[str, int] = {}
        off: dict[str, float] = {}
        for r in runs_exp:
            if r.rho_nominal is not None and r.rho_nominal > 0:
                off[r.run_id] = float(r.attempt_budget) / (float(r.rho_nominal) * 10.0)
            elif r.stage == "E4":
                off[r.run_id] = float(r.attempt_budget) / (0.6 * 10.0)
            else:
                att[r.model_id] = att.get(r.model_id, 0) + int(r.attempt_budget)
        return att, off

    p_att, p_off = _budgets_and_offsets(c_pilot)
    d_att, d_off = _budgets_and_offsets(c_dev)
    f_att, f_off = _budgets_and_offsets(c_final)
    m_att, m_off = _budgets_and_offsets(c_main)
    eta_pilot = estimate_campaign_eta_from_probes(
        {"main7b": 10.0},
        attempt_budgets=p_att,
        open_loop_last_offsets_s=p_off,
        max_seconds=7200.0,
    )
    eta_dev = estimate_campaign_eta_from_probes(
        {"main7b": 10.0},
        attempt_budgets=d_att,
        open_loop_last_offsets_s=d_off,
        max_seconds=72000.0,
    )
    eta_final = estimate_campaign_eta_from_probes(
        {"main7b": 10.0, "external3b": 10.0},
        attempt_budgets=f_att,
        open_loop_last_offsets_s=f_off,
        max_seconds=72000.0,
    )
    eta_main = estimate_campaign_eta_from_probes(
        {"main7b": 10.0, "external3b": 10.0},
        attempt_budgets=m_att,
        open_loop_last_offsets_s=m_off,
        max_seconds=120000.0,
    )
    assert eta_pilot["within_budget"] is True
    assert eta_pilot["upper_planning_seconds"] < eta_dev["upper_planning_seconds"]
    assert eta_dev["upper_planning_seconds"] < eta_main["upper_planning_seconds"]
    assert eta_final["upper_planning_seconds"] < eta_main["upper_planning_seconds"]

    # 5. Verify shared calibration reuse between DEVELOPMENT and FINAL, hardware drift rejection,
    # and mandatory model_freeze_receipt_sha256 in FINAL manifest
    source_sha = "b" * 64
    pilot_cfg_sha = hashlib.sha256(
        (bundle_root / "configs" / "nvidia-campaign-v2-pilot.toml").read_bytes()
    ).hexdigest()
    dev_cfg_sha = hashlib.sha256(
        (bundle_root / "configs" / "nvidia-campaign-v2-dev.toml").read_bytes()
    ).hexdigest()
    final_cfg_sha = hashlib.sha256(
        (bundle_root / "configs" / "nvidia-campaign-v2-final.toml").read_bytes()
    ).hexdigest()
    from paper1.nvidia_qualification import (
        PINNED_BASE_IMAGE_DIGEST,
        PINNED_VLLM_COMMIT,
        PINNED_VLLM_MANIFEST_SHA256,
        PINNED_VLLM_VERSION,
        ReleaseExpectation,
        RuntimeEvidence,
        check_runtime,
        preflight_report_to_dict,
    )

    rel_exp_cli = ReleaseExpectation(
        release_id="p1-nv-rel-fixture",
        image_digest=PINNED_BASE_IMAGE_DIGEST,
        vllm_version=PINNED_VLLM_VERSION,
        vllm_commit=PINNED_VLLM_COMMIT,
        source_manifest_sha256=PINNED_VLLM_MANIFEST_SHA256,
        patch_sha256="1" * 64,
        model_revisions={"main7b": "r7", "external3b": "r3"},
    )
    rt_ev_cli = RuntimeEvidence(
        captured_on_gpu_host=True,
        image_digest=PINNED_BASE_IMAGE_DIGEST,
        gpu_count=1,
        gpu_name="NVIDIA A100-SXM4-80GB",
        gpu_uuid="GPU-1111",
        gpu_total_memory_mib=81920,
        mig_mode="Disabled",
        driver_version="550.54.15",
        cuda_runtime_version="12.4",
        torch_version="2.6.0",
        vllm_version=PINNED_VLLM_VERSION,
        harness_python_version="3.12.9",
        vcpu_count=16,
        ram_total_gb=128.0,
        workspace_free_disk_gb=250.0,
        listening_ports=(22,),
        foreign_gpu_pids=(),
        observed_model_revisions={"main7b": "r7", "external3b": "r3"},
        gpu_temperature_c=42.0,
        nvidia_smi_sha256="2" * 64,
        vllm_cli_help_sha256="3" * 64,
        effective_serving_config_sha256="4" * 64,
        sanitized_log_excerpt="ok",
        gpu_health_checked=True,
    )
    pre_rep_cli = check_runtime(rel_exp_cli, rt_ev_cli)
    rt_sha = pre_rep_cli.evidence_sha256
    raw_inv = {"qualification/overhead.json": "6" * 64}
    fix = make_overhead_fixture(
        cb_ratio=1.01,
        ba_ratio=1.00,
        source_sha256=source_sha,
        config_sha256=dev_cfg_sha,
        runtime_sha256=rt_sha,
        raw_file_inventory=raw_inv,
    )
    qual_rep = run_qualification(fix.config, fix.backend)

    class _SimpleProbe:
        def __init__(self, r0: float) -> None:
            self._r0 = r0

        def measure_closed_loop_r0(self) -> float:
            return self._r0

        def run_poisson_probe(self, rate_rps: float) -> ProbeObservation:
            return ProbeObservation(
                rate_rps=rate_rps,
                attempted_requests=1200,
                completed_requests=1200 if rate_rps <= self._r0 * 1.25 else 900,
                model_or_server_errors=0,
                safety_cap_reached=False,
                dispatch_lag_p99_s=0.001,
                window_mean_q=(1.0, 1.1, 1.2, 1.2)
                if rate_rps <= self._r0 * 1.25
                else (2.0, 8.0, 15.0, 30.0),
                resource_samples_count=120,
            )

    cap_main = capacity_search(
        _SimpleProbe(12.0 / 1.25),
        CalibrationConfig(
            model_id="main7b",
            operator_cost_approved=True,
            source_sha256=source_sha,
            config_sha256=dev_cfg_sha,
            runtime_sha256=rt_sha,
            raw_file_inventory=raw_inv,
        ),
    )
    cap_ext = capacity_search(
        _SimpleProbe(12.0 / 1.25),
        CalibrationConfig(
            model_id="external3b",
            operator_cost_approved=True,
            source_sha256=source_sha,
            config_sha256=dev_cfg_sha,
            runtime_sha256=rt_sha,
            raw_file_inventory=raw_inv,
        ),
    )
    dl_main = DeadlineCalibrationRun(
        model_id="main7b",
        stage="DEADLINE-CAL",
        seed=101,
        attempted_requests=1100,
        completed_requests=1050,
        engine_total_ms=(500.0,) * 850 + (1000.0,) * 200,
        source_sha256="3" * 64,
    )
    dl_ext = DeadlineCalibrationRun(
        model_id="external3b",
        stage="DEADLINE-CAL",
        seed=101,
        attempted_requests=1100,
        completed_requests=1050,
        engine_total_ms=tuple(float(100 + (i % 900)) for i in range(1050)),
        source_sha256="4" * 64,
    )
    skel = SkeletonSchedule(
        run_id="E3-rho040-s11",
        model_id="main7b",
        stage="E3",
        rho_nominal=0.40,
        unit_arrival_offsets_s=(0.5, 1.5, 3.0),
        skeleton_sha256="a" * 64,
    )
    freeze_all = freeze_rates_and_deadlines(
        {"main7b": cap_main, "external3b": cap_ext},
        {"main7b": dl_main, "external3b": dl_ext},
        (skel,),
        operator_cost_approved=True,
    )

    hw_dev = {
        "gpu_uuid": "GPU-1111",
        "image_digest": "sha256:" + "a" * 64,
        "source_sha256": source_sha,
        "runtime_sha256": rt_sha,
        "config_sha256": dev_cfg_sha,
    }
    hw_final_same = {
        "gpu_uuid": "GPU-1111",
        "image_digest": "sha256:" + "a" * 64,
        "source_sha256": source_sha,
        "runtime_sha256": rt_sha,
    }
    reuse_ok = verify_shared_calibration_reuse(
        source_calibration_fingerprint=hw_dev,
        target_fingerprint=hw_final_same,
    )
    assert reuse_ok["reuse_mode"] == "SHARED_CALIBRATION_REUSED"
    assert reuse_ok["drifted_keys"] == ()

    # Hardware or runtime/driver/vLLM/serving-config drift without calibration_amendment_receipt is rejected
    with pytest.raises(ValueError, match="silent calibration reuse forbidden"):
        verify_shared_calibration_reuse(
            source_calibration_fingerprint=hw_dev,
            target_fingerprint={**hw_final_same, "gpu_uuid": "GPU-2222"},
        )
    with pytest.raises(ValueError, match="silent calibration reuse forbidden"):
        verify_shared_calibration_reuse(
            source_calibration_fingerprint={**hw_dev, "driver_version": "550.54.15", "vllm_version": "0.25.0"},
            target_fingerprint={**hw_final_same, "driver_version": "560.35.03", "vllm_version": "0.25.0"},
        )
    # Post-FINAL amendment receipt (final_started=True) is rejected
    with pytest.raises(ValueError, match="must be recorded pre-FINAL"):
        verify_shared_calibration_reuse(
            source_calibration_fingerprint=hw_dev,
            target_fingerprint={**hw_final_same, "gpu_uuid": "GPU-2222"},
            calibration_amendment_receipt={
                "schema_version": "paper1-nvidia-calibration-amendment-v1",
                "final_started": True,
                "recalibrated_qualification_sha256": "9" * 64,
                "gpu_uuid": "GPU-2222",
                "image_digest": "sha256:" + "a" * 64,
                "source_sha256": source_sha,
                "runtime_sha256": rt_sha,
            },
        )
    amended_ok = verify_shared_calibration_reuse(
        source_calibration_fingerprint=hw_dev,
        target_fingerprint={**hw_final_same, "gpu_uuid": "GPU-2222"},
        calibration_amendment_receipt={
            "schema_version": "paper1-nvidia-calibration-amendment-v1",
            "final_started": False,
            "recalibrated_qualification_sha256": "9" * 64,
            "recalibrated_scenario_freeze_sha256": "8" * 64,
            "gpu_uuid": "GPU-2222",
            "image_digest": "sha256:" + "a" * 64,
            "source_sha256": source_sha,
            "runtime_sha256": rt_sha,
        },
    )
    assert amended_ok["reuse_mode"] == "AMENDED_RECALIBRATION"
    assert amended_ok["drifted_keys"] == ("gpu_uuid",)

    # PILOT_ONLY manifest must never carry model_freeze_receipt_sha256
    freeze_pilot = freeze_rates_and_deadlines(
        {"main7b": cap_main},
        {"main7b": dl_main},
        (skel,),
        operator_cost_approved=True,
    )
    with pytest.raises(ValueError, match="PILOT_ONLY manifest must not carry a model_freeze_receipt_sha256"):
        build_main_manifest(
            campaign_id="p1-nv-pilot",
            qualification_report=qual_rep,
            capacity_reports={"main7b": cap_main},
            scenario_freeze=freeze_pilot,
            source_sha256=source_sha,
            config_sha256=pilot_cfg_sha,
            runtime_sha256=rt_sha,
            raw_file_inventory=raw_inv,
            max_seconds=3600.0,
            max_usd=25.0,
            contract_mode="PILOT_ONLY",
            shared_calibration_config_sha256=shared_cal_sha,
            source_qualification_config_sha256=dev_cfg_sha,
            model_freeze_receipt_sha256="f" * 64,
        )

    # FINAL manifest requires both model_freeze_receipt_sha256 AND verified model_freeze_evidence
    with pytest.raises(ValueError, match="model_freeze_receipt_sha256"):
        build_main_manifest(
            campaign_id="p1-nv-final",
            qualification_report=qual_rep,
            capacity_reports={"main7b": cap_main, "external3b": cap_ext},
            scenario_freeze=freeze_all,
            source_sha256=source_sha,
            config_sha256=final_cfg_sha,
            runtime_sha256=rt_sha,
            raw_file_inventory=raw_inv,
            max_seconds=72000.0,
            max_usd=100.0,
            contract_mode="FINAL",
            shared_calibration_config_sha256=shared_cal_sha,
            source_qualification_config_sha256=dev_cfg_sha,
        )
    with pytest.raises(ValueError, match="model_freeze_evidence"):
        build_main_manifest(
            campaign_id="p1-nv-final",
            qualification_report=qual_rep,
            capacity_reports={"main7b": cap_main, "external3b": cap_ext},
            scenario_freeze=freeze_all,
            source_sha256=source_sha,
            config_sha256=final_cfg_sha,
            runtime_sha256=rt_sha,
            raw_file_inventory=raw_inv,
            max_seconds=72000.0,
            max_usd=100.0,
            contract_mode="FINAL",
            shared_calibration_config_sha256=shared_cal_sha,
            source_qualification_config_sha256=dev_cfg_sha,
            model_freeze_receipt_sha256="f" * 64,
        )

    # Produce a real DEVELOPMENT frozen model bundle via freeze_models + write_frozen_model_bundle
    from analysis.main.evaluate import compute_fitted_model_sha256
    from tests.analysis import t9_fixtures

    ds_dev_freeze = t9_fixtures.build_synthetic_t9_dataset(
        seq_rows_per_mode=200,
        concurrent_rows_per_mode=20,
    )
    dev_sel_rows_3runs = [
        {**dict(r), "run_id": f"dev-sel-r{(idx % 3) + 1}"}
        for idx, r in enumerate(ds_dev_freeze.selection_rows)
    ]
    dev_len_model = fit_length(ds_dev_freeze.train_rows)
    dev_sel_report = select_service_family(
        ds_dev_freeze.train_rows,
        dev_sel_rows_3runs,
        families=("gamma_q",),
        length_model=dev_len_model,
    )
    dev_s0_fit = fit_s0(
        ds_dev_freeze.train_rows,
        winning_family=dev_sel_report.winning_family,
        length_model=dev_len_model,
    )
    dev_fitted_sha = compute_fitted_model_sha256(
        dev_sel_report, dev_len_model, dev_s0_fit
    )
    dev_src_digests, dev_dep_sha = compute_analysis_source_digests()

    def _build_dev_frozen_bundle(
        target_dir: Path,
        *,
        source_phase: str = "DEVELOPMENT",
        adequacy: str = "ADEQUATE_IN_DECLARED_REGION",
        study_cal_sha: str = shared_cal_sha,
        selection_run_ids: list[str] | None = None,
    ) -> dict[str, str]:
        prov = {
            "train_split_sha256": "a" * 64,
            "selection_split_sha256": "b" * 64,
            "train_run_ids": sorted({str(r["run_id"]) for r in ds_dev_freeze.train_rows}),
            "selection_run_ids": selection_run_ids
            or ["dev-sel-r1", "dev-sel-r2", "dev-sel-r3"],
            "evidence_kind": "EMPIRICAL_GPU_VERIFIED",
            "source_phase": source_phase,
            "source_campaign_id": "nvidia-campaign-v2-dev",
            "shared_calibration_config_sha256": study_cal_sha,
            "model_a_selection_adequacy": adequacy,
            "declared_operating_region": [
                "E2:CONCURRENCY_CAP:C=1..8",
                "E3:POISSON_RHO:rho=0.40..0.75",
            ],
            "selection_adequacy_report_sha256": "c" * 64,
            "fitted_model_sha256": dev_fitted_sha,
        }
        f_ctx = FreezeContext(
            feature_policy=build_default_feature_policy(),
            selection_provenance=prov,
            source_file_digests=dev_src_digests,
            dependency_lock_sha256=dev_dep_sha,
            evaluation_policy=build_t10_evaluation_policy(
                deadlines_s=(0.5, 1.0, 2.0),
                queue_policy=QueuePolicy(mc_replications=5, base_seed=20261013),
                uncertainty_policy=UncertaintyPolicy.default(),
            ),
            s0_identity=s0_identity_payload(dev_s0_fit),
            crps_policy=dev_sel_report.crps_policy,
        )
        f_man = freeze_models(
            {"length": dev_len_model, "service": dev_sel_report.winning_model},
            dev_sel_report,
            freeze_context=f_ctx,
        )
        return write_frozen_model_bundle(f_man, target_dir)

    dev_frozen_bundle_dir = tmp_path / "dev_frozen_models_main7b"
    dev_bundle_info = _build_dev_frozen_bundle(dev_frozen_bundle_dir)
    real_freeze_evidence = verify_final_model_freeze_bundle(
        manifest_path=Path(dev_bundle_info["manifest_path"]),
        receipt_path=Path(dev_bundle_info["receipt_path"]),
        expected_shared_calibration_config_sha256=shared_cal_sha,
    )
    assert (
        real_freeze_evidence["receipt_sha256"]
        == dev_bundle_info["receipt_sha256"]
    )
    assert real_freeze_evidence["source_phase"] == "DEVELOPMENT"
    assert (
        real_freeze_evidence["model_a_selection_adequacy"]
        == "ADEQUATE_IN_DECLARED_REGION"
    )

    final_manifest = build_main_manifest(
        campaign_id="p1-nv-final",
        qualification_report=qual_rep,
        capacity_reports={"main7b": cap_main, "external3b": cap_ext},
        scenario_freeze=freeze_all,
        source_sha256=source_sha,
        config_sha256=final_cfg_sha,
        runtime_sha256=rt_sha,
        raw_file_inventory=raw_inv,
        max_seconds=72000.0,
        max_usd=100.0,
        contract_mode="FINAL",
        shared_calibration_config_sha256=shared_cal_sha,
        source_qualification_config_sha256=dev_cfg_sha,
        model_freeze_receipt_sha256=str(real_freeze_evidence["receipt_sha256"]),
        model_freeze_evidence=real_freeze_evidence,
    )
    verify_manifest_integrity(
        final_manifest, campaign_id="p1-nv-final", require_main_schema=True
    )
    assert final_manifest["contract_mode"] == "FINAL"
    assert final_manifest["shared_calibration_config_sha256"] == shared_cal_sha
    assert final_manifest["source_qualification_config_sha256"] == dev_cfg_sha
    assert (
        final_manifest["model_freeze_receipt_sha256"]
        == real_freeze_evidence["receipt_sha256"]
    )

    # 6. End-to-end 3-phase CLI pipeline execution from the isolated transfer bundle:
    # PILOT -> DEVELOPMENT -> FINAL (with negative checks for fake/corrupted/wrong-study
    # freeze receipts and calibration/fingerprint drift)
    from paper1.nvidia_calibration import (
        capacity_report_to_dict,
        deadline_calibration_to_dict,
    )
    from paper1.nvidia_commands import campaign_main, prepare_candidate_main_manifest
    from paper1.nvidia_qualification import qualification_report_to_dict

    class _PhaseBackend:
        def __init__(self) -> None:
            self.started_run_ids: list[str] = []
            self.server_restarts: list[tuple[str, int]] = []
            self.drains: list[str] = []

        def restart_server(self, model_id: str, replicate_seed: int) -> None:
            self.server_restarts.append((model_id, replicate_seed))

        def drain_queue(self, run_id: str) -> dict[str, object]:
            self.drains.append(run_id)
            return {
                "run_id": run_id,
                "active_after_drain": 0,
                "waiting_after_drain": 0,
                "drained": True,
            }

        def run_warmup(self, run_id: str, warmup_plan: dict[str, object]) -> dict[str, object]:
            w_min = int(warmup_plan.get("warmup_min", 200))
            n_win = 2 if w_min <= 100 else 4
            return {
                "run_id": run_id,
                "warmup_completed": w_min,
                "warmup_attempted": w_min,
                "elapsed_s": 5.0,
                "warmup_load_mode": warmup_plan.get("warmup_load", "cell"),
                "phase_reset_to_zero": warmup_plan["reset_e4_phase_zero"],
                "windows": default_converged_warmup_windows()[:n_win],
            }

        def execute_run(self, run_plan: Any, adapter_kind: str) -> dict[str, object]:
            rid = str(run_plan.run_id)
            self.started_run_ids.append(rid)
            return {
                "run_id": rid,
                "status": "COMPLETE",
                "reason": "OK",
                "completed_count": int(run_plan.completion_target),
                "attempted_count": int(run_plan.completion_target),
                "unsent_count": 0,
                "unsent_reason": None,
                "regime_label": "finite-window empty-start"
                if run_plan.arrival_mode.value in {"POISSON_RHO", "PERIODIC_POISSON"}
                else "controlled",
            }

    # Place campaigns under bundle_root / "campaigns" so _discover_config_dirs resolves
    # bundle_root / "configs" inside the isolated transfer bundle (never leaking to repo_root).
    cli_campaigns_root = bundle_root / "campaigns"
    bundle_release_json = bundle_root / "environment" / "nvidia" / "release.json"
    bundle_wl_seed_dir = bundle_root / "environment" / "nvidia" / "release-assets-v1"

    # --- Phase 1: PILOT_ONLY (single-model main7b calibration, 30 runs) ---
    pilot_cid = "nvidia-campaign-v2-pilot"
    prep_mod.init_campaign(
        campaign_id=pilot_cid,
        root=cli_campaigns_root,
        workload_root=bundle_wl_seed_dir,
        release_path=bundle_release_json,
        synthetic_tokenizers=synth_toks,
    )
    pilot_camp_dir = cli_campaigns_root / pilot_cid
    assert (pilot_camp_dir / "manifest" / f"{pilot_cid}.toml").is_file()
    pilot_rt_cfg_path = pilot_camp_dir / "manifest" / "runtime-config.json"
    pilot_rt_cfg = json.loads(pilot_rt_cfg_path.read_text(encoding="utf-8"))
    pilot_rt_cfg.pop("prepared_assets_receipt", None)
    pilot_rt_cfg_path.write_text(
        json.dumps(pilot_rt_cfg, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    pilot_qual_dir = pilot_camp_dir / "qualification"
    pre_dict_cli = preflight_report_to_dict(pre_rep_cli)
    pre_dict_cli["evidence_kind"] = "OFFLINE_FIXTURE"
    (pilot_qual_dir / "preflight-report.json").write_text(
        json.dumps(pre_dict_cli, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    fix_pilot = make_overhead_fixture(
        cb_ratio=1.01,
        ba_ratio=1.00,
        source_sha256=source_sha,
        config_sha256=pilot_cfg_sha,
        runtime_sha256=rt_sha,
        raw_file_inventory=raw_inv,
    )
    qual_rep_pilot = run_qualification(fix_pilot.config, fix_pilot.backend)
    cap_main_pilot = capacity_search(
        _SimpleProbe(12.0 / 1.25),
        CalibrationConfig(
            model_id="main7b",
            operator_cost_approved=True,
            source_sha256=source_sha,
            config_sha256=pilot_cfg_sha,
            runtime_sha256=rt_sha,
            raw_file_inventory=raw_inv,
        ),
    )
    (pilot_qual_dir / "qualification-report.json").write_text(
        json.dumps(qualification_report_to_dict(qual_rep_pilot), indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    (pilot_qual_dir / "capacity-main7b.json").write_text(
        json.dumps(capacity_report_to_dict(cap_main_pilot), indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    (pilot_qual_dir / "deadline-cal-main7b.json").write_text(
        json.dumps(deadline_calibration_to_dict(dl_main), indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    cand_pilot_manifest, _, _ = prepare_candidate_main_manifest(
        pilot_camp_dir,
        campaign_id=pilot_cid,
        max_seconds=3600.0,
        max_usd=25.0,
        operator_cost_approved=True,
        runtime_hooks={"synthetic_tokenizers": synth_toks},
        persist_schedules=False,
    )
    assert cand_pilot_manifest["contract_mode"] == "PILOT_ONLY"
    assert cand_pilot_manifest["shared_calibration_config_sha256"] == shared_cal_sha
    assert set(cand_pilot_manifest["capacity_evidence"].keys()) == {"main7b"}  # type: ignore[union-attr]
    approvals_file = tmp_path / "pilot_approvals_in.json"
    approvals_file.write_text(
        json.dumps(
            {
                "schema_version": "paper1-nvidia-approvals-v2",
                "campaign_id": pilot_cid,
                "manifest_sha256": str(cand_pilot_manifest["manifest_sha256"]),
                "operator_cost_approved": True,
                "researcher_approval": "sig-r",
                "supervisor_approval": "sig-s",
                "max_seconds": 3600.0,
                "max_usd": 25.0,
            },
            indent=2,
            sort_keys=True,
        )
        + "\n",
        encoding="utf-8",
    )
    rc_frz = campaign_main(
        [
            "freeze",
            "--campaign",
            pilot_cid,
            "--root",
            str(cli_campaigns_root),
            "--approvals",
            str(approvals_file),
        ],
        runtime_hooks={
            "assets_ready": True,
            "synthetic_tokenizers": synth_toks,
        },
    )
    assert rc_frz == 0
    main_auth_file = tmp_path / "pilot_main_auth.json"
    main_auth_file.write_text(
        json.dumps(
            {
                "schema_version": "paper1-nvidia-authorization-v1",
                "campaign_id": pilot_cid,
                "run_scope": pilot_cid,
                "stage_scope": "main",
                "manifest_sha256": str(cand_pilot_manifest["manifest_sha256"]),
                "max_seconds": 3600.0,
                "max_usd": 25.0,
                "operator_cost_approved": True,
            },
            indent=2,
            sort_keys=True,
        )
        + "\n",
        encoding="utf-8",
    )
    pilot_backend = _PhaseBackend()
    rc_col = campaign_main(
        [
            "collect",
            "--campaign",
            pilot_cid,
            "--root",
            str(cli_campaigns_root),
            "--manifest",
            str(main_auth_file),
        ],
        runtime_hooks={
            "assets_ready": True,
            "synthetic_tokenizers": synth_toks,
            "backend": pilot_backend,
        },
    )
    assert rc_col == 0
    assert len(pilot_backend.started_run_ids) == 30
    assert pilot_backend.server_restarts == [("main7b", 11), ("main7b", 47)]

    export_dir = tmp_path / "pilot_export"
    rc_exp = campaign_main(
        [
            "export",
            "--campaign",
            pilot_cid,
            "--root",
            str(cli_campaigns_root),
            "--destination",
            str(export_dir),
        ]
    )
    assert rc_exp == 0
    archive_path = export_dir / f"{pilot_cid}.tar"
    sums_path = export_dir / f"{pilot_cid}.SHA256SUMS"
    copy_receipt_path = tmp_path / "pilot_copy_receipt.json"
    rc_ver = campaign_main(
        [
            "verify-copy",
            "--archive",
            str(archive_path),
            "--sums",
            str(sums_path),
            "--receipt-out",
            str(copy_receipt_path),
        ]
    )
    assert rc_ver == 0
    receipt = json.loads(copy_receipt_path.read_text(encoding="utf-8"))
    assert receipt["state"] == CampaignState.COPY_VERIFIED.value
    assert receipt["completed_runs"] == 30

    # --- Phase 2: DEVELOPMENT (135 runs across 5 macroblocks on main7b) ---
    dev_cid = "nvidia-campaign-v2-dev"
    prep_mod.init_campaign(
        campaign_id=dev_cid,
        root=cli_campaigns_root,
        workload_root=bundle_wl_seed_dir,
        release_path=bundle_release_json,
        synthetic_tokenizers=synth_toks,
    )
    dev_camp_dir = cli_campaigns_root / dev_cid
    dev_rt_cfg_path = dev_camp_dir / "manifest" / "runtime-config.json"
    dev_rt_cfg = json.loads(dev_rt_cfg_path.read_text(encoding="utf-8"))
    dev_rt_cfg.pop("prepared_assets_receipt", None)
    dev_rt_cfg_path.write_text(
        json.dumps(dev_rt_cfg, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    dev_qual_dir = dev_camp_dir / "qualification"
    (dev_qual_dir / "preflight-report.json").write_text(
        (pilot_qual_dir / "preflight-report.json").read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    # Negative check: reusing PILOT_ONLY qualification for DEVELOPMENT must fail closed
    (dev_qual_dir / "qualification-report.json").write_text(
        (pilot_qual_dir / "qualification-report.json").read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    (dev_qual_dir / "capacity-main7b.json").write_text(
        (pilot_qual_dir / "capacity-main7b.json").read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    (dev_qual_dir / "deadline-cal-main7b.json").write_text(
        (pilot_qual_dir / "deadline-cal-main7b.json").read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="PILOT_ONLY"):
        prepare_candidate_main_manifest(
            dev_camp_dir,
            campaign_id=dev_cid,
            max_seconds=72000.0,
            max_usd=100.0,
            operator_cost_approved=True,
            runtime_hooks={"synthetic_tokenizers": synth_toks},
            persist_schedules=False,
        )

    # Install valid DEVELOPMENT qualification & calibration (both main7b and external3b)
    (dev_qual_dir / "qualification-report.json").write_text(
        json.dumps(qualification_report_to_dict(qual_rep), indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    (dev_qual_dir / "capacity-main7b.json").write_text(
        json.dumps(capacity_report_to_dict(cap_main), indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    (dev_qual_dir / "capacity-external3b.json").write_text(
        json.dumps(capacity_report_to_dict(cap_ext), indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    (dev_qual_dir / "deadline-cal-main7b.json").write_text(
        json.dumps(deadline_calibration_to_dict(dl_main), indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    (dev_qual_dir / "deadline-cal-external3b.json").write_text(
        json.dumps(deadline_calibration_to_dict(dl_ext), indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    cand_dev_manifest, _, _ = prepare_candidate_main_manifest(
        dev_camp_dir,
        campaign_id=dev_cid,
        max_seconds=72000.0,
        max_usd=100.0,
        operator_cost_approved=True,
        runtime_hooks={"synthetic_tokenizers": synth_toks},
        persist_schedules=False,
    )
    assert cand_dev_manifest["contract_mode"] == "DEVELOPMENT"
    assert cand_dev_manifest["config_sha256"] == dev_cfg_sha
    assert cand_dev_manifest["shared_calibration_config_sha256"] == shared_cal_sha
    dev_approvals_file = tmp_path / "dev_approvals_in.json"
    dev_approvals_file.write_text(
        json.dumps(
            {
                "schema_version": "paper1-nvidia-approvals-v2",
                "campaign_id": dev_cid,
                "manifest_sha256": str(cand_dev_manifest["manifest_sha256"]),
                "operator_cost_approved": True,
                "researcher_approval": "sig-r",
                "supervisor_approval": "sig-s",
                "max_seconds": 72000.0,
                "max_usd": 100.0,
            },
            indent=2,
            sort_keys=True,
        )
        + "\n",
        encoding="utf-8",
    )
    assert (
        campaign_main(
            [
                "freeze",
                "--campaign",
                dev_cid,
                "--root",
                str(cli_campaigns_root),
                "--approvals",
                str(dev_approvals_file),
            ],
            runtime_hooks={"assets_ready": True, "synthetic_tokenizers": synth_toks},
        )
        == 0
    )
    dev_main_auth_file = tmp_path / "dev_main_auth.json"
    dev_main_auth_file.write_text(
        json.dumps(
            {
                "schema_version": "paper1-nvidia-authorization-v1",
                "campaign_id": dev_cid,
                "run_scope": dev_cid,
                "stage_scope": "main",
                "manifest_sha256": str(cand_dev_manifest["manifest_sha256"]),
                "max_seconds": 72000.0,
                "max_usd": 100.0,
                "operator_cost_approved": True,
            },
            indent=2,
            sort_keys=True,
        )
        + "\n",
        encoding="utf-8",
    )
    dev_backend = _PhaseBackend()
    assert (
        campaign_main(
            [
                "collect",
                "--campaign",
                dev_cid,
                "--root",
                str(cli_campaigns_root),
                "--manifest",
                str(dev_main_auth_file),
            ],
            runtime_hooks={
                "assets_ready": True,
                "synthetic_tokenizers": synth_toks,
                "backend": dev_backend,
            },
        )
        == 0
    )
    assert len(dev_backend.started_run_ids) == 135
    assert dev_backend.server_restarts == [
        ("main7b", 11),
        ("main7b", 29),
        ("main7b", 47),
        ("main7b", 61),
        ("main7b", 79),
    ]

    # --- Inter-Phase CPU Step (Between DEVELOPMENT and FINAL):
    #     Execute the exact producer Python block from bundle_root/environment/nvidia/OPERATOR_HANDOFF.md
    #     against the real DEVELOPMENT main-manifest.json WITHOUT injecting source_phase,
    #     source_campaign_id, or shared_calibration_config_sha256 via any test helper. ---
    import os

    bundled_handoff_text = (
        bundle_root / "environment" / "nvidia" / "OPERATOR_HANDOFF.md"
    ).read_text(encoding="utf-8")
    handoff_py_blocks = re.findall(
        r"```python\n(.*?)```", bundled_handoff_text, flags=re.DOTALL
    )
    assert len(handoff_py_blocks) >= 1
    handoff_producer_code = handoff_py_blocks[0]

    cached_sel_fx = _get_cached_adequacy_passing_selection_fixture()
    handoff_selection_records = cached_sel_fx["selection_records"]
    handoff_e3_sched_map = dict(cached_sel_fx["e3_sched_map"])
    # Notice: handoff_base_provenance contains ONLY the 5 dataset/run keys and does NOT
    # include source_phase, source_campaign_id, or shared_calibration_config_sha256!
    handoff_base_provenance = dict(cached_sel_fx["base_selection_provenance"])
    assert "source_phase" not in handoff_base_provenance
    assert "source_campaign_id" not in handoff_base_provenance
    assert "shared_calibration_config_sha256" not in handoff_base_provenance
    handoff_queue_policy = QueuePolicy(
        mc_replications=10,
        base_seed=20261013,
        final_schedule_sha256_by_run=handoff_e3_sched_map,
    )
    handoff_declared_region = (
        "E2:CONCURRENCY_CAP:C=1..8",
        "E3:POISSON_RHO:rho=0.40..0.75",
    )

    handoff_workdir = tmp_path / "inter_phase_handoff_workdir"
    handoff_unpacked_man_dir = (
        handoff_workdir / "results" / "nvidia-campaign-v1" / "unpacked" / "manifest"
    )
    handoff_unpacked_man_dir.mkdir(parents=True, exist_ok=True)
    prev_cwd = Path.cwd()
    try:
        os.chdir(handoff_workdir)
        # Negative Inter-Phase Check: Running the handoff producer against PILOT_ONLY main-manifest.json
        # is rejected before freeze_models is ever called.
        shutil.copy2(
            pilot_camp_dir / "manifest" / "main-manifest.json",
            handoff_unpacked_man_dir / "main-manifest.json",
        )
        with pytest.raises(
            ValueError,
            match="Pre-FINAL model freeze requires DEVELOPMENT campaign manifest",
        ):
            exec(  # noqa: S102
                handoff_producer_code,
                {
                    "train_records": ds_dev_freeze.train_rows,
                    "selection_records": handoff_selection_records,
                    "build_selection_adequacy_from_selection": True,
                    "expected_selection_adequacy_sha256": None,
                    "declared_operating_region": handoff_declared_region,
                    "queue_policy": handoff_queue_policy,
                    "selection_provenance": dict(handoff_base_provenance),
                    "run_post_final_evaluation": False,
                },
            )

        # Negative Inter-Phase Check 2: Running the handoff producer against a stub manifest
        # missing manifest_sha256/schema/evidence is rejected before freeze_models is called.
        (handoff_unpacked_man_dir / "main-manifest.json").write_text(
            json.dumps(
                {
                    "campaign_id": "nvidia-campaign-v2-dev",
                    "contract_mode": "DEVELOPMENT",
                    "shared_calibration_config_sha256": shared_cal_sha,
                },
                indent=2,
                sort_keys=True,
            )
            + "\n",
            encoding="utf-8",
        )
        with pytest.raises(
            ValueError, match="unsupported or unverified manifest schema_version"
        ):
            exec(  # noqa: S102
                handoff_producer_code,
                {
                    "train_records": ds_dev_freeze.train_rows,
                    "selection_records": handoff_selection_records,
                    "build_selection_adequacy_from_selection": True,
                    "expected_selection_adequacy_sha256": None,
                    "declared_operating_region": handoff_declared_region,
                    "queue_policy": handoff_queue_policy,
                    "selection_provenance": dict(handoff_base_provenance),
                    "run_post_final_evaluation": False,
                },
            )

        # Negative Inter-Phase Check 3: Running the handoff producer against a DEVELOPMENT
        # main-manifest.json with a tampered manifest_sha256 is rejected.
        real_dev_man_dict = json.loads(
            (dev_camp_dir / "manifest" / "main-manifest.json").read_text(
                encoding="utf-8"
            )
        )
        (handoff_unpacked_man_dir / "main-manifest.json").write_text(
            json.dumps(
                {**real_dev_man_dict, "manifest_sha256": "f" * 64},
                indent=2,
                sort_keys=True,
            )
            + "\n",
            encoding="utf-8",
        )
        with pytest.raises(ValueError, match="manifest_sha256 mismatch"):
            exec(  # noqa: S102
                handoff_producer_code,
                {
                    "train_records": ds_dev_freeze.train_rows,
                    "selection_records": handoff_selection_records,
                    "build_selection_adequacy_from_selection": True,
                    "expected_selection_adequacy_sha256": None,
                    "declared_operating_region": handoff_declared_region,
                    "queue_policy": handoff_queue_policy,
                    "selection_provenance": dict(handoff_base_provenance),
                    "run_post_final_evaluation": False,
                },
            )

        # Positive Inter-Phase Check: Running the handoff producer against the real DEVELOPMENT
        # main-manifest.json extracts source_phase, source_campaign_id, and shared_calibration_config_sha256
        # directly from the manifest and writes a verified frozen model bundle that unlocks FINAL.
        shutil.copy2(
            dev_camp_dir / "manifest" / "main-manifest.json",
            handoff_unpacked_man_dir / "main-manifest.json",
        )
        handoff_exec_ns: dict[str, Any] = {
            "train_records": ds_dev_freeze.train_rows,
            "selection_records": handoff_selection_records,
            "build_selection_adequacy_from_selection": True,
            "expected_selection_adequacy_sha256": None,
            "declared_operating_region": handoff_declared_region,
            "queue_policy": handoff_queue_policy,
            "selection_provenance": dict(handoff_base_provenance),
            "run_post_final_evaluation": False,
        }
        exec(handoff_producer_code, handoff_exec_ns)  # noqa: S102
    finally:
        os.chdir(prev_cwd)

    handoff_produced_bundle_dir = (
        handoff_workdir / "results" / "nvidia-campaign-v1" / "frozen-models-main7b"
    )
    assert (handoff_produced_bundle_dir / "manifest.json").is_file()
    assert (handoff_produced_bundle_dir / "freeze-receipt.json").is_file()
    handoff_freeze_evidence = verify_final_model_freeze_bundle(
        manifest_path=handoff_produced_bundle_dir / "manifest.json",
        receipt_path=handoff_produced_bundle_dir / "freeze-receipt.json",
        expected_shared_calibration_config_sha256=shared_cal_sha,
    )
    assert handoff_freeze_evidence["source_phase"] == "DEVELOPMENT"
    assert handoff_freeze_evidence["source_campaign_id"] == dev_cid
    assert handoff_freeze_evidence["shared_calibration_config_sha256"] == shared_cal_sha

    # --- Phase 3: FINAL (51 runs across main7b & external3b, reusing DEVELOPMENT calibration
    #     and requiring the verified DEVELOPMENT frozen model bundle produced by OPERATOR_HANDOFF.md) ---
    final_cid = "nvidia-campaign-v2-final"
    prep_mod.init_campaign(
        campaign_id=final_cid,
        root=cli_campaigns_root,
        workload_root=bundle_wl_seed_dir,
        release_path=bundle_release_json,
        reuse_calibration_from=dev_qual_dir,
        synthetic_tokenizers=synth_toks,
    )
    final_camp_dir = cli_campaigns_root / final_cid
    final_qual_dir = final_camp_dir / "qualification"
    final_man_dir = final_camp_dir / "manifest"
    assert (final_qual_dir / "source-calibration-fingerprint.json").is_file()
    final_rt_cfg_path = final_man_dir / "runtime-config.json"
    final_rt_cfg = json.loads(final_rt_cfg_path.read_text(encoding="utf-8"))
    final_rt_cfg.pop("prepared_assets_receipt", None)
    final_rt_cfg_path.write_text(
        json.dumps(final_rt_cfg, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )

    # Negative 1: Missing freeze bundle in FINAL must fail closed
    with pytest.raises(ValueError, match="FINAL phase requires a real model freeze receipt file"):
        prepare_candidate_main_manifest(
            final_camp_dir,
            campaign_id=final_cid,
            max_seconds=72000.0,
            max_usd=100.0,
            operator_cost_approved=True,
            runtime_hooks={"synthetic_tokenizers": synth_toks},
            persist_schedules=False,
        )

    # Negative 2: Fake receipt {"receipt_sha256": "f" * 64} without manifest/valid schema must fail closed
    fake_receipt_path = final_man_dir / "model-freeze-receipt.json"
    fake_receipt_path.write_text(
        json.dumps({"receipt_sha256": "f" * 64}, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="FINAL phase requires a real frozen model manifest"):
        prepare_candidate_main_manifest(
            final_camp_dir,
            campaign_id=final_cid,
            max_seconds=72000.0,
            max_usd=100.0,
            operator_cost_approved=True,
            runtime_hooks={"synthetic_tokenizers": synth_toks},
            persist_schedules=False,
        )
    fake_receipt_path.unlink()

    # Negative 3: Frozen model bundle with source_phase="PILOT_ONLY" or adequacy="INCONCLUSIVE" must fail closed
    final_frozen_slot = final_man_dir / "frozen-models-main7b"
    _build_dev_frozen_bundle(final_frozen_slot, source_phase="PILOT_ONLY")
    with pytest.raises(ValueError, match="must originate from DEVELOPMENT phase"):
        prepare_candidate_main_manifest(
            final_camp_dir,
            campaign_id=final_cid,
            max_seconds=72000.0,
            max_usd=100.0,
            operator_cost_approved=True,
            runtime_hooks={"synthetic_tokenizers": synth_toks},
            persist_schedules=False,
        )
    shutil.rmtree(final_frozen_slot)

    _build_dev_frozen_bundle(final_frozen_slot, adequacy="INCONCLUSIVE")
    with pytest.raises(ValueError, match="ADEQUATE_IN_DECLARED_REGION"):
        prepare_candidate_main_manifest(
            final_camp_dir,
            campaign_id=final_cid,
            max_seconds=72000.0,
            max_usd=100.0,
            operator_cost_approved=True,
            runtime_hooks={"synthetic_tokenizers": synth_toks},
            persist_schedules=False,
        )
    shutil.rmtree(final_frozen_slot)

    # Negative 4: Frozen model bundle from another study (wrong shared_calibration_config_sha256) must fail closed
    _build_dev_frozen_bundle(final_frozen_slot, study_cal_sha="0" * 64)
    with pytest.raises(ValueError, match="shared_calibration_config_sha256"):
        prepare_candidate_main_manifest(
            final_camp_dir,
            campaign_id=final_cid,
            max_seconds=72000.0,
            max_usd=100.0,
            operator_cost_approved=True,
            runtime_hooks={"synthetic_tokenizers": synth_toks},
            persist_schedules=False,
        )
    shutil.rmtree(final_frozen_slot)

    # Install the frozen model bundle produced directly by the OPERATOR_HANDOFF.md snippet into final_camp_dir
    shutil.copytree(handoff_produced_bundle_dir, final_frozen_slot)

    # Negative 5: Calibration contract drift (wrong-study qualification config or mutated serving config) must fail closed
    final_toml_slot = final_man_dir / f"{final_cid}.toml"
    orig_final_toml_text = final_toml_slot.read_text(encoding="utf-8")
    final_toml_slot.write_text(
        orig_final_toml_text.replace(
            "gpu_memory_utilization = 0.90", "gpu_memory_utilization = 0.85"
        ),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="serving configuration is locked"):
        prepare_candidate_main_manifest(
            final_camp_dir,
            campaign_id=final_cid,
            max_seconds=72000.0,
            max_usd=100.0,
            operator_cost_approved=True,
            runtime_hooks={"synthetic_tokenizers": synth_toks},
            persist_schedules=False,
        )
    final_toml_slot.write_text(orig_final_toml_text, encoding="utf-8")

    v1_cfg_sha = hashlib.sha256(
        (bundle_root / "configs" / "nvidia-campaign-v1.toml").read_bytes()
    ).hexdigest()
    fix_v1 = make_overhead_fixture(
        cb_ratio=1.01,
        ba_ratio=1.00,
        source_sha256=source_sha,
        config_sha256=v1_cfg_sha,
        runtime_sha256=rt_sha,
        raw_file_inventory=raw_inv,
    )
    qual_rep_v1 = run_qualification(fix_v1.config, fix_v1.backend)
    orig_qual_text = (final_qual_dir / "qualification-report.json").read_text(
        encoding="utf-8"
    )
    (final_qual_dir / "qualification-report.json").write_text(
        json.dumps(qualification_report_to_dict(qual_rep_v1), indent=2, sort_keys=True)
        + "\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="shared calibration contract drift"):
        prepare_candidate_main_manifest(
            final_camp_dir,
            campaign_id=final_cid,
            max_seconds=72000.0,
            max_usd=100.0,
            operator_cost_approved=True,
            runtime_hooks={"synthetic_tokenizers": synth_toks},
            persist_schedules=False,
        )
    (final_qual_dir / "qualification-report.json").write_text(
        orig_qual_text, encoding="utf-8"
    )

    # Negative 6: Hardware fingerprint drift (gpu_uuid change without amendment receipt) must fail closed
    src_fp_file = final_qual_dir / "source-calibration-fingerprint.json"
    orig_src_fp_text = src_fp_file.read_text(encoding="utf-8")
    drifted_fp = json.loads(orig_src_fp_text)
    drifted_fp["gpu_uuid"] = "GPU-9999"
    src_fp_file.write_text(
        json.dumps(drifted_fp, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="silent calibration reuse forbidden"):
        prepare_candidate_main_manifest(
            final_camp_dir,
            campaign_id=final_cid,
            max_seconds=72000.0,
            max_usd=100.0,
            operator_cost_approved=True,
            runtime_hooks={"synthetic_tokenizers": synth_toks},
            persist_schedules=False,
        )
    src_fp_file.write_text(orig_src_fp_text, encoding="utf-8")

    # Positive FINAL: valid DEVELOPMENT frozen model bundle produced by OPERATOR_HANDOFF.md + valid calibration reuse
    cand_final_manifest, _, _ = prepare_candidate_main_manifest(
        final_camp_dir,
        campaign_id=final_cid,
        max_seconds=72000.0,
        max_usd=100.0,
        operator_cost_approved=True,
        runtime_hooks={"synthetic_tokenizers": synth_toks},
        persist_schedules=False,
    )
    assert cand_final_manifest["contract_mode"] == "FINAL"
    assert cand_final_manifest["config_sha256"] == final_cfg_sha
    assert cand_final_manifest["shared_calibration_config_sha256"] == shared_cal_sha
    assert cand_final_manifest["source_qualification_config_sha256"] == dev_cfg_sha
    assert (
        cand_final_manifest["model_freeze_receipt_sha256"]
        == handoff_freeze_evidence["receipt_sha256"]
    )
    assert (
        cand_final_manifest["model_freeze_evidence"]["source_campaign_id"]  # type: ignore[index]
        == dev_cid
    )
    assert (
        cand_final_manifest["calibration_reuse_verdict"]["reuse_mode"]  # type: ignore[index]
        == "SHARED_CALIBRATION_REUSED"
    )
    final_approvals_file = tmp_path / "final_approvals_in.json"
    final_approvals_file.write_text(
        json.dumps(
            {
                "schema_version": "paper1-nvidia-approvals-v2",
                "campaign_id": final_cid,
                "manifest_sha256": str(cand_final_manifest["manifest_sha256"]),
                "operator_cost_approved": True,
                "researcher_approval": "sig-r",
                "supervisor_approval": "sig-s",
                "max_seconds": 72000.0,
                "max_usd": 100.0,
            },
            indent=2,
            sort_keys=True,
        )
        + "\n",
        encoding="utf-8",
    )
    assert (
        campaign_main(
            [
                "freeze",
                "--campaign",
                final_cid,
                "--root",
                str(cli_campaigns_root),
                "--approvals",
                str(final_approvals_file),
            ],
            runtime_hooks={"assets_ready": True, "synthetic_tokenizers": synth_toks},
        )
        == 0
    )
    final_main_auth_file = tmp_path / "final_main_auth.json"
    final_main_auth_file.write_text(
        json.dumps(
            {
                "schema_version": "paper1-nvidia-authorization-v1",
                "campaign_id": final_cid,
                "run_scope": final_cid,
                "stage_scope": "main",
                "manifest_sha256": str(cand_final_manifest["manifest_sha256"]),
                "max_seconds": 72000.0,
                "max_usd": 100.0,
                "operator_cost_approved": True,
            },
            indent=2,
            sort_keys=True,
        )
        + "\n",
        encoding="utf-8",
    )

    # Negative 7: Corrupting freeze-receipt.json on disk after `freeze` blocks `collect` (rc == 2)
    frozen_rec_disk = final_frozen_slot / "freeze-receipt.json"
    orig_frozen_rec_bytes = frozen_rec_disk.read_bytes()
    frozen_rec_disk.write_text('{"corrupted": true}\n', encoding="utf-8")
    assert (
        campaign_main(
            [
                "collect",
                "--campaign",
                final_cid,
                "--root",
                str(cli_campaigns_root),
                "--manifest",
                str(final_main_auth_file),
            ],
            runtime_hooks={
                "assets_ready": True,
                "synthetic_tokenizers": synth_toks,
                "backend": _PhaseBackend(),
            },
        )
        == 2
    )
    frozen_rec_disk.write_bytes(orig_frozen_rec_bytes)

    final_backend = _PhaseBackend()
    assert (
        campaign_main(
            [
                "collect",
                "--campaign",
                final_cid,
                "--root",
                str(cli_campaigns_root),
                "--manifest",
                str(final_main_auth_file),
            ],
            runtime_hooks={
                "assets_ready": True,
                "synthetic_tokenizers": synth_toks,
                "backend": final_backend,
            },
        )
        == 0
    )
    assert len(final_backend.started_run_ids) == 51
    assert final_backend.server_restarts == list(MACROBLOCK_ORDER)
    final_export_dir = tmp_path / "final_export"
    assert (
        campaign_main(
            [
                "export",
                "--campaign",
                final_cid,
                "--root",
                str(cli_campaigns_root),
                "--destination",
                str(final_export_dir),
            ]
        )
        == 0
    )
    final_copy_receipt_path = tmp_path / "final_copy_receipt.json"
    assert (
        campaign_main(
            [
                "verify-copy",
                "--archive",
                str(final_export_dir / f"{final_cid}.tar"),
                "--sums",
                str(final_export_dir / f"{final_cid}.SHA256SUMS"),
                "--receipt-out",
                str(final_copy_receipt_path),
            ]
        )
        == 0
    )
    final_copy_receipt = json.loads(final_copy_receipt_path.read_text(encoding="utf-8"))
    assert final_copy_receipt["state"] == CampaignState.COPY_VERIFIED.value
    assert final_copy_receipt["completed_runs"] == 51

    # 7. Verify budget-ceiling graceful stop (max_seconds exceeded -> PARTIAL with BUDGET_CEILING_EXCEEDED)
    clock_now = [0.0]

    def _advancing_clock() -> float:
        clock_now[0] += 10.0
        return clock_now[0]

    budget_manifest = build_main_manifest(
        campaign_id="p1-nv-budget",
        qualification_report=qual_rep,
        capacity_reports={"main7b": cap_main},
        scenario_freeze=freeze_pilot,
        source_sha256=source_sha,
        config_sha256=pilot_cfg_sha,
        runtime_sha256=rt_sha,
        raw_file_inventory=raw_inv,
        max_seconds=35.0,
        max_usd=25.0,
        contract_mode="PILOT_ONLY",
        shared_calibration_config_sha256=shared_cal_sha,
        source_qualification_config_sha256=dev_cfg_sha,
    )
    budget_approvals = {
        "schema_version": "paper1-nvidia-approvals-v2",
        "campaign_id": "p1-nv-budget",
        "manifest_sha256": str(budget_manifest["manifest_sha256"]),
        "operator_cost_approved": True,
        "researcher_approval": "sig-r",
        "supervisor_approval": "sig-s",
    }
    budget_runner = CampaignRunner(
        campaign_id="p1-nv-budget",
        root_dir=tmp_path / "budget_campaign",
        runs=mb_pilot,
        backend=_PhaseBackend(),
        hardware_fingerprint={
            "gpu_uuid": "GPU-1111",
            "image_digest": "sha256:" + "a" * 64,
            "source_sha256": source_sha,
        },
        authorized_ceiling={
            "max_seconds": 35.0,
            "max_usd": 25.0,
            "manifest_sha256": budget_manifest["manifest_sha256"],
            "run_scope": "p1-nv-budget",
        },
        verified_manifest=budget_manifest,
        verified_approvals=budget_approvals,
        lambda_cap_by_model={"main7b": 12.0},
        clock=_advancing_clock,
    )
    budget_runner.initialize_ledger()
    budget_state = budget_runner.resume_collection()
    assert budget_state is CampaignState.PARTIAL
    budget_ledger = json.loads(budget_runner.ledger_path.read_text(encoding="utf-8"))
    assert budget_ledger["state"] == "PARTIAL"
    assert budget_ledger["stop_reason"] == "BUDGET_CEILING_EXCEEDED"

