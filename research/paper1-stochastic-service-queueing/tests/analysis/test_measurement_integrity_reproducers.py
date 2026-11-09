"""Measurement Integrity Reproducer & Regression Test Suite at Baseline 12a273c.

This module implements the Phase 1 ("Reproducer & Regression Tests First") directive
following the source-verified reconciliation audit of commit
``12a273c2e86ab865ef0ed695c2c95c43e8200194``.

Test organization:
1. ``TestConfirmedBugs`` (Gaps 2A, 2B, 6A, 8A — Category A):
   Asserts the target contract on unpatched ``12a273c`` without faking expected
   values. Each test is ``xfail(strict=True, raises=AssertionError)``: it is an
   expected failure that proves a confirmed bug, and becomes a hard XPASS failure
   once the bug is fixed so the marker must be removed in the fixing commit.
2. ``TestPendingMethodologyDecision`` (Gaps 1, 6B, 7A, 7B — Category B):
   Same strict-xfail mechanics, but the expected behaviour depends on a methodology
   decision that the researcher has not yet signed off. 6B encodes Option 6B-1 and
   7B encodes a boundary rule with floating-point tolerance; neither is a confirmed
   bug and neither may drive a code change before sign-off.
3. ``TestPassingUpstreamGuardsAndContractBehavior``:
   Verifies existing upstream/downstream guards, end-to-end reachability preconditions
   for Gaps 3–5, optional-vs-mandatory telemetry contract rules for Gap 6B, campaign
   schedule validation for Gap 8C, and the non-nested filtration separation
   ``I_Q1 = sigma(frozen schedule, fitted parameters, simulation RNG)``.
"""

from __future__ import annotations

import copy
from dataclasses import replace
from typing import Any

import pytest

from analysis.main.evaluate import (
    ManifestIntegrityError,
    build_queue_scenario,
    canonical_schedule_rows_sha256,
    compute_fitted_model_sha256,
    evaluate_final,
    evaluate_selection_adequacy,
)
from analysis.main.length_model import fit_length, pmf
from analysis.main.queue_models import (
    QueueScenario,
    simulate_scenario_serial,
    simulate_scenario_state,
)
from analysis.main.service_model import (
    FinalSplitLeakageError,
    ModelManifest,
    QueuePolicy,
    S0FitResult,
    S0Policy,
    SelectionReport,
    fit_s0,
    fit_service,
    freeze_models,
    online_mixture_components,
    online_service_moments,
    s0_identity_payload,
    sample_online_service,
    select_s0_training_rows,
    select_service_family,
    validate_output_token_count,
)
from analysis.main.uncertainty import (
    IntervalSummary,
    UncertaintyPolicy,
    classify_interval,
)
from paper1.e0 import E0Config, _validate_rows
from paper1.latency import apply_server_metrics, validate_request_timing
from paper1.nvidia_commands import _resolve_explicit_client_clock_domain_id
from paper1.nvidia_runtime import build_request_rows_from_observations
from paper1.records import (
    GenerationMode,
    MetricQualification,
    RequestRecord,
    RequestStatus,
    ServerTiming,
)
from paper1.telemetry import parse_vllm_metrics, qualify_server_timing
from paper1.vllm_admission import (
    AdmissionConfig,
    AdmissionEvent,
    RequestRow,
    join_state,
    validate_admission_trace,
)
from tests.analysis.t8_fixtures import make_t8_freeze_context, make_t8_selection_fixture

# ---------------------------------------------------------------------------
# Reusable Pytest Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def gap1_natural_eos_train_rows() -> list[dict[str, Any]]:
    """Completed NATURAL_EOS training rows where every observation has N = 4 >= 1."""
    return [
        {
            "split": "TRAIN",
            "generation_mode": "NATURAL_EOS",
            "input_tokens": 128,
            "output_tokens": 4,
            "output_max_tokens": 8,
            "c_adm": 1,
            "q_adm": 0,
            "task_class": "SYNTHETIC_RETRIEVAL",
            "service_s": 0.04 + 0.001 * i,
        }
        for i in range(10)
    ]


@pytest.fixture
def gap2_contaminated_s0_rows() -> list[dict[str, Any]]:
    """S0 candidate rows containing WARMUP phase, N > M overflow, and N == 0 rows."""
    return [
        {
            "run_id": "r-s0-1",
            "request_id": "warm-1",
            "split": "TRAIN",
            "phase": "WARMUP",
            "completed": True,
            "state_qualified": True,
            "arrival_mode": "SEQUENTIAL",
            "stage": "E1",
            "c_adm": 1,
            "q_adm": 0,
            "generation_mode": "FIXED_LENGTH",
            "input_tokens": 64,
            "output_max_tokens": 16,
            "output_tokens": 16,
            "service_s": 0.5,
            "task_class": "SYNTHETIC_RETRIEVAL",
        },
        {
            "run_id": "r-s0-1",
            "request_id": "meas-over-cap",
            "split": "TRAIN",
            "phase": "MEASUREMENT",
            "completed": True,
            "state_qualified": True,
            "arrival_mode": "SEQUENTIAL",
            "stage": "E1",
            "c_adm": 1,
            "q_adm": 0,
            "generation_mode": "NATURAL_EOS",
            "input_tokens": 64,
            "output_max_tokens": 32,
            "output_tokens": 100,
            "service_s": 1.2,
            "task_class": "SYNTHETIC_RETRIEVAL",
        },
        {
            "run_id": "r-s0-1",
            "request_id": "meas-zero",
            "split": "TRAIN",
            "phase": "MEASUREMENT",
            "completed": True,
            "state_qualified": True,
            "arrival_mode": "SEQUENTIAL",
            "stage": "E1",
            "c_adm": 1,
            "q_adm": 0,
            "generation_mode": "NATURAL_EOS",
            "input_tokens": 64,
            "output_max_tokens": 32,
            "output_tokens": 0,
            "service_s": 0.2,
            "task_class": "SYNTHETIC_RETRIEVAL",
        },
    ]


@pytest.fixture
def gap3_and_5_engine_events() -> list[AdmissionEvent]:
    """Valid engine-side monotonic admission events (QUEUED -> FIRST_SCHEDULED -> COMPLETED)."""
    return [
        AdmissionEvent(
            "req-1",
            "eng-1",
            "QUEUED",
            None,
            1_000_000_000,
            "dom-1",
            (),
            ("eng-1",),
            (),
            None,
            external_request_id="resp-1",
            native_queued_ns=1_000_000_000,
            event_seq=0,
        ),
        AdmissionEvent(
            "req-1",
            "eng-1",
            "FIRST_SCHEDULED",
            "dec-1",
            1_001_000_000,
            "dom-1",
            ("eng-1",),
            (),
            (),
            None,
            external_request_id="resp-1",
            native_scheduled_ns=1_001_000_000,
            event_seq=1,
        ),
        AdmissionEvent(
            "req-1",
            "eng-1",
            "COMPLETED",
            None,
            1_005_000_000,
            "dom-1",
            (),
            (),
            (),
            "length",
            external_request_id="resp-1",
            native_output_envelope_ns=1_005_000_000,
            pre_finish_status="RUNNING",
            event_seq=2,
        ),
    ]


@pytest.fixture
def gap6a_qualified_record_missing_submetrics() -> RequestRecord:
    """QUALIFIED_SERVER RequestRecord with server_total_ms set but all 4 sub-metrics None."""
    return RequestRecord(
        schema_version="1.0",
        run_id="r-gap6",
        request_id="req-gap6-none",
        seed=42,
        workload_cell_id="cell-e0",
        input_tokens=64,
        expected_input_tokens=64,
        output_tokens_max=16,
        deadline_ms=100.0,
        output_tokens_actual=16,
        request_status=RequestStatus.COMPLETED,
        finish_reason="length",
        client_send_ns=100,
        client_first_token_ns=200,
        client_received_ns=300,
        metric_source="vllm.per_request_metrics",
        metric_qualification=MetricQualification.QUALIFIED_SERVER,
        server_total_ms=10.0,
        server_queue_ms=None,
        server_service_ms=None,
        server_ttft_after_schedule_ms=None,
        server_decode_ms=None,
    )


@pytest.fixture
def gap7_frozen_pipeline_fixture() -> tuple[
    ModelManifest,
    SelectionReport,
    Any,
    S0FitResult,
    dict[str, Any],
]:
    """Frozen manifest, selection report, length model, S0 fit, and IEEE-754 boundary row (0.1 + 0.2 vs 0.3)."""
    train, selection, lm = make_t8_selection_fixture()
    sel_rep = select_service_family(
        train,
        selection,
        families=("lognormal",),
        length_model=lm,
    )
    s0_train = [
        {
            **r,
            "completed": True,
            "state_qualified": True,
            "arrival_mode": "SEQUENTIAL",
            "stage": "E1",
            "c_adm": 1,
            "q_adm": 0,
        }
        for r in train
    ]
    s0_fit = fit_s0(
        s0_train,
        winning_family=sel_rep.winning_family,
        length_model=lm,
        policy=S0Policy(min_rows_per_mode=1),
    )
    ctx = make_t8_freeze_context(
        train,
        selection,
        deadlines_s=(0.3,),
        s0_identity=s0_identity_payload(s0_fit),
    )
    manifest = freeze_models(
        {"length": lm, "service": sel_rep.winning_model},
        sel_rep,
        freeze_context=ctx,
    )
    # Note: "total_s" is intentionally omitted so both evaluate_final (line 1399) and
    # evaluate_selection_adequacy (lines 4083-4085) compute w_val + s_val = 0.1 + 0.2 = 0.30000000000000004.
    boundary_record = {
        "attempt_index": 0,
        "request_id": "req-0000",
        "run_id": "r-dl-0",
        "model_id": "main7b",
        "stage": "E3",
        "arrival_mode": "POISSON_RHO",
        "rho_target": 0.5,
        "planned_rate_rps": 1.0,
        "phase": "MEASUREMENT",
        "planned_offset_s": 0.0,
        "arrival_s": 0.0,
        "generation_mode": "FIXED_LENGTH",
        "task_class": "SYNTHETIC_RETRIEVAL",
        "completed": True,
        "state_qualified": True,
        "input_tokens": 64,
        "output_max_tokens": 8,
        "output_tokens": 8,
        "c_adm": 1,
        "q_adm": 0,
        "wait_s": 0.1,
        "service_s": 0.2,
    }
    return manifest, sel_rep, lm, s0_fit, boundary_record


@pytest.fixture
def gap8_campaign_poisson_rho_fixture() -> tuple[dict[str, Any], QueuePolicy, QueueScenario]:
    """Campaign-valid E3 POISSON_RHO bundle and QueueScenario built via build_queue_scenario().

    Uses the exact request_id naming convention from ``src/paper1/nvidia_workload.py:1243``
    (inside ``_iter_attempt_rows`` at lines ``1202-1271``):
    - Warmup: ``f"{run_id}-warmup-00000"``
    - Measurement: ``f"{run_id}-measurement-00000"``
    Constructed through ``build_queue_scenario()`` (``analysis/main/evaluate.py:264-477``,
    ``FROZEN_CONCRETE_SCHEDULE`` branch at ``298-414``).
    """
    run_id = "e3-main7b-poisson-rho-050-r1"
    planned_schedule = [
        {
            "attempt_index": 0,
            "request_id": f"{run_id}-warmup-00000",
            "phase": "WARMUP",
            "planned_offset_s": 0.0,
            "input_tokens": 64,
            "output_max_tokens": 8,
            "task_class": "SYNTHETIC_RETRIEVAL",
            "generation_mode": "FIXED_LENGTH",
        },
        {
            "attempt_index": 0,
            "request_id": f"{run_id}-measurement-00000",
            "phase": "MEASUREMENT",
            "planned_offset_s": 0.0,
            "input_tokens": 64,
            "output_max_tokens": 8,
            "task_class": "SYNTHETIC_RETRIEVAL",
            "generation_mode": "FIXED_LENGTH",
        },
    ]
    sched_sha = canonical_schedule_rows_sha256(planned_schedule)
    bundle: dict[str, Any] = {
        "run_id": run_id,
        "model_id": "main7b",
        "stage": "E3",
        "split": "FINAL",
        "arrival_mode": "POISSON_RHO",
        "generation_mode": "FIXED_LENGTH",
        "rho_target": 0.5,
        "planned_rate_rps": 1.0,
        "schedule_sha256": sched_sha,
        "planned_schedule": planned_schedule,
        "records": [
            {
                "attempt_index": 0,
                "request_id": f"{run_id}-measurement-00000",
                "split": "FINAL",
                "phase": "MEASUREMENT",
                "input_tokens": 64,
                "output_max_tokens": 8,
                "output_tokens": 8,
                "task_class": "SYNTHETIC_RETRIEVAL",
                "generation_mode": "FIXED_LENGTH",
                "completed": True,
                "state_qualified": True,
                "c_adm": 1,
                "q_adm": 0,
                "wait_s": 5.0,
                "service_s": 5.0,
                "total_s": 10.0,
            }
        ],
    }
    queue_policy = QueuePolicy(
        arrival_source="FROZEN_CONCRETE_SCHEDULE",
        initial_condition="FROZEN_WARMUP_PREFIX_MIN",
        mc_replications=4,
        base_seed=20261013,
        warmup_min_s=0.0,
        warmup_min_completions=1,
        final_schedule_sha256_by_run={run_id: sched_sha},
        q1_state_contract={"status": "FROZEN_WP5", "K": 1, "max_supported_c_adm": 16},
    )
    scenario = build_queue_scenario(bundle, queue_policy=queue_policy)
    return bundle, queue_policy, scenario


# ---------------------------------------------------------------------------
# PART I-A: Confirmed Bugs at 12a273c (Category A, strict xfail until fixed)
# ---------------------------------------------------------------------------


class TestConfirmedBugs:
    """Strict-xfail reproducers for confirmed Category A bugs at unpatched 12a273c.

    IMPORTANT: Do NOT alter expected values to force these tests to pass on 12a273c.
    Each assertion encodes the required contract; each test is marked
    ``xfail(strict=True, raises=AssertionError)`` so that (a) the suite stays green
    while the bug exists, (b) an unrelated crash is not hidden as an expected failure,
    and (c) the test turns into a hard XPASS failure once the bug is fixed, forcing the
    marker to be removed in the fixing commit.
    """

    @pytest.mark.xfail(
        strict=True,
        raises=AssertionError,
        reason=(
            "Confirmed bug (Gap 2A, Category A) at 12a273c: select_s0_training_rows() "
            "admits phase='WARMUP' rows into S0 training. Remove this marker in the "
            "same commit as the authorized code fix."
        ),
    )
    def test_gap2a_select_s0_training_rows_must_reject_warmup_phase_rows(
        self,
        gap2_contaminated_s0_rows: list[dict[str, Any]],
    ) -> None:
        """Priority P0 (Gap 2A): select_s0_training_rows() must exclude phase='WARMUP' rows."""
        policy = S0Policy(min_rows_per_mode=1)
        elig = select_s0_training_rows(gap2_contaminated_s0_rows, policy=policy)
        eligible_ids = [r["request_id"] for r in elig.eligible_rows]

        # Scientific contract: WARMUP rows must never be admitted into S0 training.
        assert "warm-1" not in eligible_ids

    @pytest.mark.xfail(
        strict=True,
        raises=AssertionError,
        reason=(
            "Confirmed bug (Gap 2B, Category A) at 12a273c: select_s0_training_rows() "
            "admits NATURAL_EOS rows with N=0 and N>M, and fit_s0() returns status OK on "
            "them. Remove this marker in the same commit as the authorized code fix."
        ),
    )
    def test_gap2b_select_s0_training_rows_and_fit_s0_must_reject_n_zero_and_n_gt_m_in_natural_eos(
        self,
        gap2_contaminated_s0_rows: list[dict[str, Any]],
    ) -> None:
        """Priority P0 (Gap 2B): select_s0_training_rows() and fit_s0() must require 1 <= N <= M in NATURAL_EOS."""
        natural_eos_invalid_rows = [
            r for r in gap2_contaminated_s0_rows if r["generation_mode"] == "NATURAL_EOS"
        ]
        policy = S0Policy(min_rows_per_mode=1)
        elig = select_s0_training_rows(natural_eos_invalid_rows, policy=policy)
        eligible_ids = [r["request_id"] for r in elig.eligible_rows]

        # Also invoke fit_s0() across the mixed rows: because the only NATURAL_EOS rows
        # have N=100 > M=32 and N=0, fit_s0() must not freeze an S0 model on them
        # (and must never fit s0_model on unclamped N=100 while clamping s0_length to M=32).
        s0_res = fit_s0(gap2_contaminated_s0_rows, winning_family="lognormal", policy=policy)

        # Scientific contract: neither N=100 > M=32 ('meas-over-cap') nor N=0 ('meas-zero')
        # is a valid completed NATURAL_EOS observation, so eligible_ids must be empty and
        # s0_res.status must be "UNSUPPORTED".
        assert eligible_ids == []
        assert s0_res.status == "UNSUPPORTED"

    @pytest.mark.xfail(
        strict=True,
        raises=AssertionError,
        reason=(
            "Confirmed bug (Gap 6A, Category A) at 12a273c: validate_request_timing() "
            "and e0._validate_rows() accept QUALIFIED_SERVER rows whose server sub-metrics "
            "are None. Remove this marker in the same commit as the authorized code fix."
        ),
    )
    def test_gap6a_validate_request_timing_must_reject_qualified_server_with_none_submetrics(
        self,
        gap6a_qualified_record_missing_submetrics: RequestRecord,
    ) -> None:
        """Priority P0 (Gap 6A): QUALIFIED_SERVER rows missing any core sub-metric must fail validation."""
        errors_all_none = validate_request_timing(gap6a_qualified_record_missing_submetrics)
        partial_none_record = gap6a_qualified_record_missing_submetrics.model_copy(
            update={
                "server_queue_ms": 3.0,
                "server_service_ms": 7.0,
                "server_ttft_after_schedule_ms": 2.0,
                "server_decode_ms": None,
            }
        )
        errors_partial_none = validate_request_timing(partial_none_record)

        # Scientific contract: a QUALIFIED_SERVER record with all four sub-metrics None
        # or with a single missing sub-metric (server_decode_ms=None) must report timing
        # decomposition errors and fail e0._validate_rows().
        assert errors_all_none != []
        assert errors_partial_none != []
        with pytest.raises(ValueError, match="server"):
            _validate_rows([gap6a_qualified_record_missing_submetrics], E0Config())

    @pytest.mark.xfail(
        strict=True,
        raises=AssertionError,
        reason=(
            "Confirmed bug (Gap 8A, Category A) at 12a273c: at K=1 on a campaign-valid "
            "POISSON_RHO scenario, Q1-state reports mean_wait_s=0.0 while Q1-serial "
            "reports 5.0. Remove this marker in the same commit as the authorized code fix."
        ),
    )
    def test_gap8a_k1_serial_and_state_simulators_must_agree_on_campaign_poisson_rho_scenario(
        self,
        gap8_campaign_poisson_rho_fixture: tuple[dict[str, Any], QueuePolicy, QueueScenario],
    ) -> None:
        """Priority P1 (Gap 8A): At K=1 on a campaign-valid POISSON_RHO scenario, Q1-serial and Q1-state must agree."""
        _bundle, queue_policy, scenario = gap8_campaign_poisson_rho_fixture

        assert scenario.stage == "E3"
        assert scenario.arrival_mode == "POISSON_RHO"
        assert scenario.arrival_mode in queue_policy.q0_applicable_arrival_modes

        pred_serial = simulate_scenario_serial(
            scenario,
            lambda att, rng: 5.0,
            policy=queue_policy,
            deadlines_s=(6.0,),
        )
        pred_state = simulate_scenario_state(
            scenario,
            lambda att, c_adm, q_adm, rng: 5.0,
            policy=queue_policy,
            deadlines_s=(6.0,),
        )

        # Scientific contract: for K=1 and deterministic service S=5.0 s, Q1-serial and
        # Q1-state represent the exact same single-server FCFS queue and must yield
        # identical mean waiting time, mean total latency, and deadline miss probability.
        assert pred_state.mean_wait_s == pytest.approx(pred_serial.mean_wait_s, abs=1e-12)
        assert pred_state.mean_total_s == pytest.approx(pred_serial.mean_total_s, abs=1e-12)
        assert pred_state.miss_prob_by_deadline == pred_serial.miss_prob_by_deadline


# ---------------------------------------------------------------------------
# PART I-B: Pending Methodology Decision (Category B, strict xfail until signed off)
# ---------------------------------------------------------------------------


class TestPendingMethodologyDecision:
    """Strict-xfail tests whose expected behaviour depends on an unsigned methodology decision.

    These are NOT confirmed bugs. Each test encodes one candidate contract (named in its
    xfail reason) and must not drive a code change until the researcher signs off the
    corresponding decision record (reconciliation report, section 7). If the decision
    selects a different option, the test's expectation must be rewritten as part of that
    approved amendment, not to make it pass.
    """

    @pytest.mark.xfail(
        strict=True,
        raises=AssertionError,
        reason=(
            "Pending methodology decision (Gap 1, Category B, decision record 7.1): "
            "encodes completed-request support N in {1..M}, i.e. P(N=0)=0, which is common "
            "to Options 1-A and 1-B. Awaiting the researcher's sign-off; do not change "
            "length_model.py before it."
        ),
    )
    def test_gap1_length_model_pmf_and_online_mixture_must_assign_zero_mass_to_n_equals_zero(
        self,
        gap1_natural_eos_train_rows: list[dict[str, Any]],
    ) -> None:
        """Priority P1 (Gap 1): Under completed-request support N in {1..M}, P(N=0 | X, Z, M) must be 0."""
        lm = fit_length(gap1_natural_eos_train_rows)
        sm = fit_service(gap1_natural_eos_train_rows, family="lognormal")
        x = {
            "input_tokens": 128,
            "task_class": "SYNTHETIC_RETRIEVAL",
            "generation_mode": "NATURAL_EOS",
        }
        z = {"c_adm": 1, "q_adm": 0}
        probs = pmf(lm, x, z, 8)
        _specs, mix_probs = online_mixture_components(sm, lm, x, z, 8)

        # Scientific contract: completed requests have support N in {1, ..., M}, so
        # zero probability mass may be allocated to N=0.
        assert probs[0] == 0.0
        assert mix_probs[0] == 0.0

    @pytest.mark.xfail(
        strict=True,
        raises=AssertionError,
        reason=(
            "Pending methodology decision (Gap 6B, analysis 7.2): this test ENCODES "
            "Option 6B-1 (strict rejection: an explicit invalid mean_itl_ms must yield "
            "UNQUALIFIED_SERVER). Under Option 6B-2 (core-only qualification) this "
            "expectation is wrong. Awaiting the researcher's decision between 6B-1 and 6B-2."
        ),
    )
    def test_gap6b_strict_policy_parse_vllm_metrics_must_not_qualify_explicit_negative_mean_itl_ms(
        self,
    ) -> None:
        """Priority P0 (Gap 6B — Strict Policy Option 6B-1): corrupted negative mean_itl_ms must not silently qualify."""
        timing = parse_vllm_metrics(
            {
                "queue_time_ms": 1.0,
                "time_to_first_token_ms": 2.0,
                "generation_time_ms": 3.0,
                "mean_itl_ms": -5.0,
                "n": 1,
            }
        )

        # Under Strict Corrupted-Telemetry Rejection Policy (Option 6B-1), an explicitly
        # present negative duration (-5.0 ms) in raw vLLM telemetry must downgrade
        # qualification to UNQUALIFIED_SERVER rather than being silently erased to None.
        assert timing.qualification is MetricQualification.UNQUALIFIED_SERVER

    @pytest.mark.xfail(
        strict=True,
        raises=AssertionError,
        reason=(
            "Pending methodology decision (Gap 7A, Category B): evaluate_final() "
            "(strict t <= d) and evaluate_selection_adequacy() (t <= d + 1e-12) disagree "
            "at w=0.1, s=0.2, d=0.3. The test requires agreement only, not which rule. "
            "Awaiting the researcher's decision on the unified deadline boundary rule."
        ),
    )
    def test_gap7a_evaluate_final_and_selection_adequacy_must_agree_on_ieee754_deadline_boundary(
        self,
        gap7_frozen_pipeline_fixture: tuple[
            ModelManifest,
            SelectionReport,
            Any,
            S0FitResult,
            dict[str, Any],
        ],
    ) -> None:
        """Priority P1 (Gap 7A): evaluate_final() and evaluate_selection_adequacy() must agree on w=0.1, s=0.2, d=0.3."""
        manifest, sel_rep, lm, s0_fit, boundary_record = gap7_frozen_pipeline_fixture

        final_bundles = [
            {
                "run_id": f"r-dl-{i}",
                "stage": "E3",
                "split": "FINAL",
                "Deadlines": [0.3],
                "records": [
                    {
                        **boundary_record,
                        "split": "FINAL",
                        "run_id": f"r-dl-{i}",
                        "request_id": f"req-{i}",
                    }
                ],
            }
            for i in range(3)
        ]
        final_report = evaluate_final(
            manifest,
            final_bundles,
            expected_manifest_sha256=str(manifest.manifest_sha256),
        )
        final_deadline_met = float(final_report.metrics["deadline_d1_prob_lower"])

        selection_rows = [
            {
                **boundary_record,
                "split": "SELECTION",
                "run_id": f"r-dl-{i}",
                "request_id": f"req-{i}",
            }
            for i in range(3)
        ]
        selection_report = evaluate_selection_adequacy(
            selection_rows,
            selection_report=sel_rep,
            length_model=lm,
            s0_fit=s0_fit,
            queue_policy=QueuePolicy(
                arrival_source="DIAGNOSTIC_REPLAY",
                mc_replications=2,
                base_seed=42,
            ),
            uncertainty_policy=UncertaintyPolicy.default(),
            deadlines_s=(0.3,),
            train_split_sha256="a" * 64,
            selection_split_sha256="b" * 64,
            fitted_model_sha256=compute_fitted_model_sha256(sel_rep, lm, s0_fit),
            declared_operating_region=("E3:POISSON_RHO:rho=0.40..0.75",),
        )
        selection_deadline_met = float(
            selection_report["pipeline_targets"]["deadline_completion_probability"]["by_deadline"][
                "deadline_0.300000"
            ]["observed_point"]
        )

        # Scientific contract: SELECTION and FINAL evaluation must apply the exact same
        # deadline boundary rule on identical (wait_s=0.1, service_s=0.2, deadline_s=0.3) data.
        assert final_deadline_met == pytest.approx(selection_deadline_met, abs=1e-12)

    @pytest.mark.xfail(
        strict=True,
        raises=AssertionError,
        reason=(
            "Pending methodology decision (Gap 7B, Category B): this test ENCODES a "
            "boundary rule WITH floating-point tolerance (upper=0.1+0.2 against bound 0.3 "
            "must be PASS). Under a strict no-tolerance rule this expectation is wrong. "
            "Awaiting the researcher's decision on the interval boundary rule."
        ),
    )
    def test_gap7b_classify_interval_must_not_straddle_on_ieee754_boundary_sum(self) -> None:
        """Priority P1 (Gap 7B): classify_interval() must tolerate IEEE-754 0.1 + 0.2 == 0.30000000000000004."""
        iv = IntervalSummary(
            point=0.2,
            lower=0.1,
            upper=0.1 + 0.2,
            level=0.95,
            n_clusters=3,
            n_requested=100,
            n_usable=100,
            degenerate=False,
            flags=(),
        )
        label, reasons = classify_interval(iv, lower_bound=-0.3, upper_bound=0.3)

        # Scientific contract: upper = 0.1 + 0.2 against upper_bound = 0.3 should be PASS,
        # not INCONCLUSIVE ('STRADDLES_THRESHOLD') due to 4e-17 binary64 rounding.
        assert label == "PASS"
        assert "INTERVAL_WITHIN_THRESHOLD" in reasons


# ---------------------------------------------------------------------------
# PART II: Passing Contract, Upstream Guard & Filtration Verification Tests
# ---------------------------------------------------------------------------


class TestPassingUpstreamGuardsAndContractBehavior:
    """Passing verification tests confirming upstream/downstream guards and contract invariants."""

    def test_gap1_upstream_records_and_token_validator_contract_boundaries(self) -> None:
        """Verify RequestRecord rejects N > M and validate_output_token_count enforces cap>=1 vs N>=0."""
        with pytest.raises(
            ValueError,
            match="completed output_tokens_actual cannot exceed output_tokens_max",
        ):
            RequestRecord(
                schema_version="1.0",
                run_id="r1",
                request_id="q1",
                seed=42,
                workload_cell_id="c1",
                input_tokens=64,
                expected_input_tokens=64,
                output_tokens_max=16,
                deadline_ms=100.0,
                output_tokens_actual=17,
                request_status=RequestStatus.COMPLETED,
                finish_reason="stop",
                client_send_ns=100,
                client_first_token_ns=200,
                client_received_ns=300,
                metric_source="vllm.per_request_metrics",
                metric_qualification=MetricQualification.CLIENT_ONLY,
            )

        with pytest.raises(ValueError, match="cap M must be a positive integer"):
            validate_output_token_count(0, cap=True)

        assert validate_output_token_count(0, cap=False) == 0
        assert validate_output_token_count(1, cap=True) == 1

    def test_gap2_select_s0_training_rows_blocks_final_split_and_admits_valid_rows(self) -> None:
        """Verify select_s0_training_rows() raises FinalSplitLeakageError on FINAL split rows and admits valid MEASUREMENT rows."""
        final_row = {
            "run_id": "r-final",
            "request_id": "req-final",
            "split": "FINAL",
            "phase": "MEASUREMENT",
            "completed": True,
            "state_qualified": True,
            "arrival_mode": "SEQUENTIAL",
            "stage": "E1",
            "c_adm": 1,
            "q_adm": 0,
            "generation_mode": "FIXED_LENGTH",
            "input_tokens": 64,
            "output_max_tokens": 16,
            "output_tokens": 16,
            "service_s": 0.4,
            "task_class": "SYNTHETIC_RETRIEVAL",
        }
        with pytest.raises(FinalSplitLeakageError):
            select_s0_training_rows([final_row])

        valid_rows = [
            {
                **final_row,
                "split": "TRAIN",
                "attempt_index": 0,
                "request_id": "req-valid-fixed",
            },
            {
                **final_row,
                "split": "TRAIN",
                "attempt_index": 1,
                "request_id": "req-valid-eos",
                "generation_mode": "NATURAL_EOS",
                "output_max_tokens": 32,
                "output_tokens": 12,
                "service_s": 0.35,
            },
        ]
        elig = select_s0_training_rows(valid_rows, policy=S0Policy(min_rows_per_mode=1))
        assert elig.status == "ELIGIBLE"
        assert [r["request_id"] for r in elig.eligible_rows] == [
            "req-valid-eos",
            "req-valid-fixed",
        ]

    def test_gap3_reachability_explicit_non_length_finish_reason_is_rejected_while_none_passes(
        self,
        gap3_and_5_engine_events: list[AdmissionEvent],
    ) -> None:
        """Verify Gap 3 end-to-end reachability: explicit finish_reason='stop' is caught, while None passes if N==M."""
        adm_cfg = AdmissionConfig(clock_domain_id="dom-1", require_bc_source_identity=False)

        # 1. Explicit early stop (finish_reason="stop" in FIXED_LENGTH) is rejected
        row_early_stop = RequestRow(
            request_id="req-1",
            response_id="resp-1",
            engine_request_id="eng-1",
            generation_mode=GenerationMode.FIXED_LENGTH,
            output_tokens_max=16,
            output_tokens_actual=16,
            request_status=RequestStatus.COMPLETED,
            finish_reason="stop",
            api_queue_ms=1.0,
            api_ttft_after_schedule_ms=1.0,
            api_decode_ms=3.0,
        )
        val_stop = validate_admission_trace(gap3_and_5_engine_events, [row_early_stop], adm_cfg)
        joined_stop = join_state([row_early_stop], val_stop)
        assert val_stop.valid is False
        assert "FIXED_LENGTH_EARLY_STOP" in val_stop.errors
        assert joined_stop[0].fixed_length_achieved is False

        # 2. Explicit finish_reason=None is preserved by build_request_rows_from_observations()
        # and accepted when output_tokens_actual == output_tokens_max and engine terminal_reason == "length"
        obs_none = build_request_rows_from_observations(
            [
                {
                    "request_id": "req-1",
                    "response_id": "resp-1",
                    "engine_request_id": "eng-1",
                    "generation_mode": "FIXED_LENGTH",
                    "completed": True,
                    "max_tokens": 16,
                    "output_tokens": 16,
                    "finish_reason": None,
                    "api_queue_ms": 1.0,
                    "api_ttft_after_schedule_ms": 1.0,
                    "api_decode_ms": 3.0,
                }
            ]
        )
        assert obs_none[0].finish_reason is None
        val_none = validate_admission_trace(gap3_and_5_engine_events, obs_none, adm_cfg)
        joined_none = join_state(obs_none, val_none)
        assert val_none.valid is True
        assert joined_none[0].fixed_length_achieved is True

    def test_gap4_reachability_upstream_validators_reject_t_ne_w_plus_s_while_evaluate_trusts_bundle(
        self,
        gap7_frozen_pipeline_fixture: tuple[
            ModelManifest,
            SelectionReport,
            Any,
            S0FitResult,
            dict[str, Any],
        ],
    ) -> None:
        """Verify Gap 4: upstream telemetry & latency validators enforce T=W+S, while evaluate_final reads total_s."""
        bad_server_timing = ServerTiming(
            queue_ms=100.0,
            ttft_after_schedule_ms=50.0,
            decode_ms=150.0,
            service_ms=200.0,
            total_ms=9900.0,
            tpot_ms=10.0,
            source="vllm.per_request_metrics",
            qualification=MetricQualification.QUALIFIED_SERVER,
        )
        assert qualify_server_timing(bad_server_timing) is MetricQualification.UNQUALIFIED_SERVER

        bad_record = RequestRecord(
            schema_version="1.0",
            run_id="r1",
            request_id="q1",
            seed=42,
            workload_cell_id="c1",
            input_tokens=64,
            expected_input_tokens=64,
            output_tokens_max=16,
            deadline_ms=1000.0,
            output_tokens_actual=16,
            request_status=RequestStatus.COMPLETED,
            finish_reason="length",
            client_send_ns=100,
            client_first_token_ns=200,
            client_received_ns=300,
            metric_source="vllm.per_request_metrics",
            metric_qualification=MetricQualification.QUALIFIED_SERVER,
            server_queue_ms=100.0,
            server_ttft_after_schedule_ms=50.0,
            server_decode_ms=150.0,
            server_service_ms=200.0,
            server_total_ms=9900.0,
        )
        assert "server_total_ms != server_queue_ms + server_service_ms" in validate_request_timing(
            bad_record
        )

        # Direct bundle injection into evaluate_final() bypasses upstream telemetry validation:
        manifest, _sel_rep, _lm, _s0_fit, boundary_record = gap7_frozen_pipeline_fixture
        corrupted_bundle = {
            "run_id": "r-corrupt-total",
            "stage": "E3",
            "split": "FINAL",
            "Deadlines": [0.3],
            "records": [
                {
                    **boundary_record,
                    "split": "FINAL",
                    "wait_s": 0.1,
                    "service_s": 0.2,
                    "total_s": 9.9,
                }
            ],
        }
        report = evaluate_final(
            manifest,
            [corrupted_bundle],
            expected_manifest_sha256=str(manifest.manifest_sha256),
        )
        assert report.metrics["mean_wait_s"] == pytest.approx(0.1)
        assert report.metrics["mean_service_s"] == pytest.approx(0.2)
        assert report.metrics["mean_total_s"] == pytest.approx(9.9)

    def test_gap5_reachability_clock_domain_is_dormant_by_default_and_active_only_when_explicit(
        self,
        gap3_and_5_engine_events: list[AdmissionEvent],
    ) -> None:
        """Verify Gap 5: client_clock_domain_id defaults to None and never spoofs engine clock_domain_id."""
        assert _resolve_explicit_client_clock_domain_id({"clock_domain_id": "dom-1"}) is None
        assert (
            _resolve_explicit_client_clock_domain_id(
                {"clock_domain_id": "dom-1", "client_clock_domain_id": "dom-1"}
            )
            == "dom-1"
        )

        adm_cfg = AdmissionConfig(clock_domain_id="dom-1", require_bc_source_identity=False)
        # Default (client_clock_domain_id=None): cross-clock comparison is dormant
        row_default = RequestRow(
            request_id="req-1",
            response_id="resp-1",
            engine_request_id="eng-1",
            generation_mode=GenerationMode.FIXED_LENGTH,
            output_tokens_max=16,
            output_tokens_actual=16,
            request_status=RequestStatus.COMPLETED,
            finish_reason="length",
            api_queue_ms=1.0,
            api_ttft_after_schedule_ms=1.0,
            api_decode_ms=3.0,
            client_send_ns=1_005_000_000,
            client_clock_domain_id=None,
        )
        val_default = validate_admission_trace(gap3_and_5_engine_events, [row_default], adm_cfg)
        assert val_default.valid is True

        # Explicit same clock domain: client_send_ns > queued_ns triggers INVALID_TIMESTAMP_ORDER
        row_same_domain = replace(row_default, client_clock_domain_id="dom-1")
        val_same = validate_admission_trace(gap3_and_5_engine_events, [row_same_domain], adm_cfg)
        assert val_same.valid is False
        assert "INVALID_TIMESTAMP_ORDER" in val_same.errors

    def test_gap6b_contract_tpot_is_optional_when_absent_or_single_token(
        self,
        gap6a_qualified_record_missing_submetrics: RequestRecord,
    ) -> None:
        """Verify Gap 6B qualification contract: mean_itl_ms / tpot_ms is optional when absent/None or N=1."""
        # 1. Absent or explicit None mean_itl_ms is legitimately QUALIFIED_SERVER when all 3 core fields are valid
        timing_no_itl = parse_vllm_metrics(
            {
                "queue_time_ms": 3.0,
                "time_to_first_token_ms": 20.0,
                "generation_time_ms": 70.0,
            }
        )
        timing_null_itl = parse_vllm_metrics(
            {
                "queue_time_ms": 3.0,
                "time_to_first_token_ms": 20.0,
                "generation_time_ms": 70.0,
                "mean_itl_ms": None,
            }
        )
        assert timing_no_itl.tpot_ms is None
        assert timing_no_itl.qualification is MetricQualification.QUALIFIED_SERVER
        assert timing_null_itl.tpot_ms is None
        assert timing_null_itl.qualification is MetricQualification.QUALIFIED_SERVER

        # 2. qualify_server_timing() directly rejects a ServerTiming with non-None invalid tpot_ms (-5.0)
        unsafe_neg_tpot = object.__new__(ServerTiming)
        for field_name, field_val in {
            "queue_ms": 3.0,
            "ttft_after_schedule_ms": 20.0,
            "decode_ms": 70.0,
            "service_ms": 90.0,
            "total_ms": 93.0,
            "tpot_ms": -5.0,
            "source": "vllm.per_request_metrics",
            "qualification": MetricQualification.QUALIFIED_SERVER,
        }.items():
            object.__setattr__(unsafe_neg_tpot, field_name, field_val)
        assert qualify_server_timing(unsafe_neg_tpot) is MetricQualification.UNQUALIFIED_SERVER

        # 3. For N=1, apply_server_metrics sets server_tpot_ms=None; for N>1, it derives decode_ms / (N - 1)
        rec_n1 = gap6a_qualified_record_missing_submetrics.model_copy(
            update={"output_tokens_actual": 1, "output_tokens_max": 1}
        )
        populated_n1 = apply_server_metrics(rec_n1, timing_no_itl)
        assert populated_n1.server_tpot_ms is None
        assert validate_request_timing(populated_n1) == []

        rec_n11 = gap6a_qualified_record_missing_submetrics.model_copy(
            update={"output_tokens_actual": 11, "output_tokens_max": 16}
        )
        populated_n11 = apply_server_metrics(rec_n11, timing_no_itl)
        assert populated_n11.server_tpot_ms == pytest.approx(70.0 / 10.0)
        assert validate_request_timing(populated_n11) == []

    def test_gap8c_build_queue_scenario_rejects_warmup_rows_in_bundle_records(
        self,
        gap8_campaign_poisson_rho_fixture: tuple[dict[str, Any], QueuePolicy, QueueScenario],
    ) -> None:
        """Verify Gap 8C: build_queue_scenario accepts WARMUP in planned_schedule but rejects WARMUP in records."""
        bundle, queue_policy, scenario = gap8_campaign_poisson_rho_fixture
        assert len(scenario.warmup_attempts) == 1
        assert len(scenario.measurement_attempts) == 1

        bundle_with_warmup_record = copy.deepcopy(bundle)
        bundle_with_warmup_record["records"].insert(
            0,
            {
                "attempt_index": 0,
                "request_id": f"{bundle['run_id']}-warmup-00000",
                "split": "FINAL",
                "phase": "WARMUP",
                "input_tokens": 64,
                "output_max_tokens": 8,
                "output_tokens": 8,
                "task_class": "SYNTHETIC_RETRIEVAL",
                "generation_mode": "FIXED_LENGTH",
                "completed": True,
                "c_adm": 1,
                "q_adm": 0,
                "wait_s": 0.0,
                "service_s": 5.0,
                "total_s": 5.0,
            },
        )
        with pytest.raises(ManifestIntegrityError, match="not found in frozen planned_schedule"):
            build_queue_scenario(bundle_with_warmup_record, queue_policy=queue_policy)

    def test_filtration_separation_q1_is_invariant_to_measured_holdout_admission_and_outcomes(
        self,
        gap8_campaign_poisson_rho_fixture: tuple[dict[str, Any], QueuePolicy, QueueScenario],
        gap7_frozen_pipeline_fixture: tuple[
            ModelManifest,
            SelectionReport,
            Any,
            S0FitResult,
            dict[str, Any],
        ],
    ) -> None:
        """Verify non-nested filtration: I_adm,i != I_Q1 and I_Q1 = sigma(frozen schedule, theta_hat, simulation RNG)."""
        bundle, queue_policy, scen_clean = gap8_campaign_poisson_rho_fixture
        _manifest, sel_rep, lm, _s0_fit, _boundary_record = gap7_frozen_pipeline_fixture
        sm = sel_rep.winning_model

        # 1. Non-inclusion I_adm,i not subset of I_Q1:
        # Admission-time predictor S1-online (I_adm,i) depends on measured (c_adm, q_adm),
        # while Q1-state (I_Q1) uses simulated admission state and is invariant to measured records.
        x_mark = {
            "input_tokens": 64,
            "task_class": "SYNTHETIC_RETRIEVAL",
            "generation_mode": "FIXED_LENGTH",
        }
        adm_mean_low_c = online_service_moments(sm, lm, x_mark, {"c_adm": 1, "q_adm": 0}, 8).mean_s
        adm_mean_high_c = online_service_moments(
            sm, lm, x_mark, {"c_adm": 16, "q_adm": 10}, 8
        ).mean_s
        assert adm_mean_low_c != adm_mean_high_c

        # Mutate all measured holdout state and outcome fields in bundle["records"]
        bundle_mutated = copy.deepcopy(bundle)
        bundle_mutated["records"][0].update(
            {
                "c_adm": 999,
                "q_adm": 888,
                "arrival_s": 12345.0,
                "wait_s": 777.0,
                "service_s": 666.0,
                "total_s": 1443.0,
                "output_tokens": 1,
            }
        )
        scen_mutated = build_queue_scenario(bundle_mutated, queue_policy=queue_policy)
        assert scen_clean == scen_mutated

        def _s1_sampler(att: Any, c_sim: int, q_sim: int, rng: Any) -> float:
            _n_sim, s_sim = sample_online_service(
                sm,
                lm,
                {
                    "input_tokens": att.input_tokens,
                    "task_class": att.task_class,
                    "generation_mode": att.generation_mode,
                },
                {"c_adm": c_sim, "q_adm": q_sim},
                att.output_max_tokens,
                rng,
            )
            return float(s_sim)

        ser_clean = simulate_scenario_serial(
            scen_clean,
            lambda att, rng: _s1_sampler(att, 1, 0, rng),
            policy=queue_policy,
            deadlines_s=(6.0,),
        )
        ser_mut = simulate_scenario_serial(
            scen_mutated,
            lambda att, rng: _s1_sampler(att, 1, 0, rng),
            policy=queue_policy,
            deadlines_s=(6.0,),
        )
        sta_clean = simulate_scenario_state(
            scen_clean,
            _s1_sampler,
            policy=queue_policy,
            deadlines_s=(6.0,),
        )
        sta_mut = simulate_scenario_state(
            scen_mutated,
            _s1_sampler,
            policy=queue_policy,
            deadlines_s=(6.0,),
        )

        assert ser_clean == ser_mut
        assert sta_clean == sta_mut

        # 2. Non-inclusion I_Q1 not subset of I_adm,i:
        # Changing simulation RNG (base_seed) changes I_Q1 trajectory without altering I_adm,i moments.
        queue_policy_alt_seed = replace(queue_policy, base_seed=99999999)
        sta_alt_seed = simulate_scenario_state(
            scen_clean,
            _s1_sampler,
            policy=queue_policy_alt_seed,
            deadlines_s=(6.0,),
        )
        assert sta_alt_seed.mean_service_s != sta_clean.mean_service_s
