"""Measurement Integrity Reproducer & Regression Test Suite at Baseline 12a273c.

This module implements the Phase 1 ("Reproducer & Regression Tests First") directive
following the source-verified reconciliation audit of commit
``12a273c2e86ab865ef0ed695c2c95c43e8200194``.

Test organization:
1. ``TestConfirmedBugs`` (Gaps 2A, 2B, 6A, 8A — Category A):
   Asserts the target contract without faking expected values. These tests failed
   on unpatched ``12a273c`` and pass after the authorized Category A fixes
   (2026-11-09); they are now plain regression tests with no xfail marker.
2. ``TestPendingMethodologyDecision`` (Gaps 1, 6B, 7A, 7B — Category B, all decided):
   Originally strict-xfail tests whose expected behaviour depended on a methodology
   decision. Gap 1 (Option 1-A) and Gap 6B (6B-2) were signed on 2026-11-09, their open
   values fixed and both implemented on 2026-11-11; Gap 7 (option 7-1) was decided on
   2026-11-11. 1 and 7A are plain regression tests; 6B and 7B were rewritten to the signed
   contracts. The class name is kept for traceability to the reconciliation report.
2b. ``TestGap8bEmptyStartInitialCondition`` (Gap 8B, option 8B-1, signed 2026-11-11):
   the queueing initial condition of a campaign-valid scenario is the drained empty
   state verified by the run's drain evidence. Written RED before the implementation.
3. ``TestPassingUpstreamGuardsAndContractBehavior``:
   Verifies existing upstream/downstream guards, end-to-end reachability preconditions
   for Gaps 3–5, optional-vs-mandatory telemetry contract rules for Gap 6B, campaign
   schedule validation for Gap 8C, and the non-nested filtration separation
   ``I_Q1 = sigma(frozen schedule, fitted parameters, simulation RNG)``.
"""

from __future__ import annotations

import copy
from dataclasses import replace
from pathlib import Path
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
    PlannedAttempt,
    QueueScenario,
    initial_condition_support,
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
    build_t10_evaluation_policy,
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
from paper1.e0 import BackendKind, E0Config, _validate_rows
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
    # Gap 8B (option 8B-1, signed 2026-11-11): a campaign-valid scenario starts from the
    # drained empty state verified by drain evidence; the warm-up prefix condition is no
    # longer allowed with FROZEN_CONCRETE_SCHEDULE.
    bundle["drain_evidence"] = {
        "drained": True,
        "active_after_drain": 0,
        "waiting_after_drain": 0,
    }
    queue_policy = QueuePolicy(
        arrival_source="FROZEN_CONCRETE_SCHEDULE",
        initial_condition="FINITE_WINDOW_EMPTY_START",
        mc_replications=4,
        base_seed=20261013,
        final_schedule_sha256_by_run={run_id: sched_sha},
        q1_state_contract={"status": "FROZEN_WP5", "K": 1, "max_supported_c_adm": 16},
    )
    scenario = build_queue_scenario(bundle, queue_policy=queue_policy)
    return bundle, queue_policy, scenario


# ---------------------------------------------------------------------------
# PART I-A: Confirmed Bugs at 12a273c (Category A, strict xfail until fixed)
# ---------------------------------------------------------------------------


class TestConfirmedBugs:
    """Regression tests for the Category A bugs confirmed at unpatched 12a273c.

    Each assertion encodes the required contract and failed on 12a273c. The fixes for
    2A/2B (select_s0_training_rows), 6A (validate_request_timing) and 8A
    (simulate_scenario_state tie order) make them pass; the xfail markers were removed in
    the fixing commit. Do NOT alter expected values to force a pass.
    """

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

    def test_gap6a_validate_request_timing_must_reject_qualified_server_with_none_submetrics(
        self,
        gap6a_qualified_record_missing_submetrics: RequestRecord,
        tmp_path: Path,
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
        # e0._validate_rows() returns rejection reasons (it does not raise); request_count
        # must match the number of rows or it stops at "request cardinality".
        # (Researcher-approved correction 2026-11-09 of the original call, which built
        # E0Config() without its six required arguments and expected a ValueError.)
        e0_config = E0Config(
            backend=None,
            backend_kind=BackendKind.VLLM,
            model="unit-test-model",
            protocol_path=Path("configs/protocol-v1.toml"),
            output_root=tmp_path,
            seed=42,
            request_count=1,
        )
        e0_reasons = _validate_rows([gap6a_qualified_record_missing_submetrics], e0_config)
        assert any("server" in reason for reason in e0_reasons)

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
    """Tests whose expected behaviour was fixed by a signed methodology decision (Category B).

    These were NOT confirmed bugs. Each test encoded one candidate contract and stayed strict
    xfail until the researcher signed the corresponding decision record (reconciliation
    report, section 7). Where the decision selected a different option (6B-2, 7-1), the
    expectation was rewritten as part of that approved amendment, not to make it pass.
    """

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

        # Scientific contract (Gap 1, Option 1-A, signed 2026-11-09): completed requests have
        # support N in {1, ..., M}, so no probability mass is allocated to N=0 and no online
        # mixture component is built for it. (The original `mix_probs[0] == 0.0` assertion was
        # wrong: online_mixture_components keeps only positive components, so index 0 is the
        # first positive component; replaced per record §1.7.)
        assert probs[0] == 0.0
        assert len(mix_probs) == sum(1 for p in probs[1:] if p > 0.0)
        assert all(p > 0.0 for p in mix_probs)

    def test_gap6b_core_only_qualification_sanitises_explicit_invalid_mean_itl_ms(self) -> None:
        """Gap 6B, Option 6B-2 (signed 2026-11-09, §2.3 scoped 2026-11-11): qualification depends on core fields only.

        The original reproducer encoded Option 6B-1 (UNQUALIFIED_SERVER). Under the signed
        6B-2 an explicitly invalid `mean_itl_ms` is sanitised to `tpot_ms = None` and does not
        downgrade qualification; anomalies are counted offline from the persisted raw
        metrics (`paper1.nvidia_evidence.count_raw_itl_anomalies`). Rewritten per record §2.4.
        """
        timing = parse_vllm_metrics(
            {
                "queue_time_ms": 1.0,
                "time_to_first_token_ms": 2.0,
                "generation_time_ms": 3.0,
                "mean_itl_ms": -5.0,
                "n": 1,
            }
        )

        assert timing.qualification is MetricQualification.QUALIFIED_SERVER
        assert timing.tpot_ms is None
        assert timing.queue_ms == 1.0 and timing.decode_ms == 3.0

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

        # Scientific contract (Gap 7, option 7-1, signed 2026-11-11): SELECTION and FINAL
        # evaluation apply the same inclusive, exact deadline rule `t <= d` on identical
        # (wait_s=0.1, service_s=0.2, deadline_s=0.3) data; the recomputed sum
        # 0.30000000000000004 is a miss under both.
        assert final_deadline_met == pytest.approx(selection_deadline_met, abs=1e-12)
        assert final_deadline_met == 0.0

    def test_gap7b_classify_interval_straddle_by_ieee754_rounding_is_inconclusive(self) -> None:
        """Gap 7B (option 7-1, signed 2026-11-11): the interval rule is inclusive and exact; a bound exceeded by 4e-17 straddles.

        The original reproducer expected PASS under a tolerance rule. The signed decision
        record (docs/decisions/2026-11-11-paper1-gap7-deadline-boundary-amendment.md §4.5)
        fixes the exact rule and authorizes this rewrite; the expectation is not changed to
        make a test pass but to encode the signed rule.
        """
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

        # Scientific contract: upper = 0.1 + 0.2 = 0.30000000000000004 > 0.3 straddles the
        # bound; design §16 classifies a straddling interval as INCONCLUSIVE, never PASS.
        assert label == "INCONCLUSIVE"
        assert "STRADDLES_THRESHOLD" in reasons
        exact = IntervalSummary(
            point=0.2,
            lower=0.1,
            upper=0.3,
            level=0.95,
            n_clusters=3,
            n_requested=100,
            n_usable=100,
            degenerate=False,
            flags=(),
        )
        label_exact, reasons_exact = classify_interval(exact, lower_bound=-0.3, upper_bound=0.3)
        assert label_exact == "PASS"
        assert "INTERVAL_WITHIN_THRESHOLD" in reasons_exact


# ---------------------------------------------------------------------------
# PART I-C: Signed methodology decisions of 2026-11-11 (Gap 8B option 8B-1)
# ---------------------------------------------------------------------------


_DRAIN_OK: dict[str, Any] = {"drained": True, "active_after_drain": 0, "waiting_after_drain": 0}


def _selection_rows_and_bundles(
    base_row: dict[str, Any], *, n_runs: int = 3
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], dict[str, str]]:
    """Three single-record open-arrival SELECTION runs with frozen schedules and verified drain evidence."""
    rows: list[dict[str, Any]] = []
    bundles: list[dict[str, Any]] = []
    anchors: dict[str, str] = {}
    for i in range(n_runs):
        rid = f"r-ic-{i}"
        row = {
            **base_row,
            "split": "SELECTION",
            "run_id": rid,
            "request_id": f"{rid}-measurement-00000",
            "total_s": 0.3,
            "wait_s": 0.1,
            "service_s": 0.2,
        }
        sched_rows = [
            {
                "attempt_index": 0,
                "request_id": row["request_id"],
                "phase": "MEASUREMENT",
                "planned_offset_s": 0.0,
                "input_tokens": row["input_tokens"],
                "output_max_tokens": row["output_max_tokens"],
                "task_class": row["task_class"],
                "generation_mode": row["generation_mode"],
            }
        ]
        sha = canonical_schedule_rows_sha256(sched_rows)
        anchors[rid] = sha
        rows.append(row)
        bundles.append(
            {
                "run_id": rid,
                "model_id": "main7b",
                "stage": "E3",
                "arrival_mode": "POISSON_RHO",
                "rho_target": 0.5,
                "planned_rate_rps": 1.0,
                "schedule_sha256": sha,
                "planned_schedule": sched_rows,
                "records": [row],
                "drain_evidence": dict(_DRAIN_OK),
            }
        )
    return rows, bundles, anchors


@pytest.fixture
def gap8b_t9_frozen_fixture(
    gap7_frozen_pipeline_fixture: tuple[ModelManifest, SelectionReport, Any, S0FitResult, dict[str, Any]],
    gap8_campaign_poisson_rho_fixture: tuple[dict[str, Any], QueuePolicy, QueueScenario],
) -> tuple[ModelManifest, dict[str, Any]]:
    """T9/T10-frozen manifest (FROZEN_CONCRETE_SCHEDULE, K=1 state contract) and a campaign-valid FINAL bundle."""
    _manifest_t8, sel_rep, lm, s0_fit, _row = gap7_frozen_pipeline_fixture
    bundle, _policy, _scenario = gap8_campaign_poisson_rho_fixture
    train, selection, _lm = make_t8_selection_fixture()
    qp = QueuePolicy(
        mc_replications=2,
        base_seed=20261013,
        final_schedule_sha256_by_run={bundle["run_id"]: bundle["schedule_sha256"]},
        q1_state_contract={"status": "FROZEN_WP5", "K": 1, "max_supported_c_adm": 16},
    )
    ctx = make_t8_freeze_context(
        train,
        selection,
        deadlines_s=(6.0,),
        s0_identity=s0_identity_payload(s0_fit),
    )
    ctx = replace(
        ctx,
        evaluation_policy=build_t10_evaluation_policy(
            deadlines_s=(6.0,),
            queue_policy=qp,
            uncertainty_policy=UncertaintyPolicy.default(),
        ),
    )
    manifest = freeze_models(
        {"length": lm, "service": sel_rep.winning_model},
        sel_rep,
        freeze_context=ctx,
    )
    final_bundle = {**copy.deepcopy(bundle), "Deadlines": [6.0]}
    return manifest, final_bundle


class TestGap8bEmptyStartInitialCondition:
    """Gap 8B, option 8B-1 (docs/decisions/2026-11-11-paper1-gap8b-measurement-origin-amendment.md).

    The queueing initial condition of a campaign-valid scenario is the drained empty state
    verified by the run's drain evidence. These tests were written before the implementation
    and failed on commit cdd7336 (RED), as required by the decision record §5.
    """

    def test_gap8b_queue_policy_rejects_warmup_prefix_with_frozen_concrete_schedule(self) -> None:
        """§4.3: FROZEN_WARMUP_PREFIX_MIN is a diagnostic-only condition."""
        with pytest.raises(ValueError, match="FROZEN_WARMUP_PREFIX_MIN"):
            QueuePolicy(
                arrival_source="FROZEN_CONCRETE_SCHEDULE",
                initial_condition="FROZEN_WARMUP_PREFIX_MIN",
                warmup_min_completions=1,
            )
        diag = QueuePolicy(
            arrival_source="DIAGNOSTIC_REPLAY",
            initial_condition="FROZEN_WARMUP_PREFIX_MIN",
            warmup_min_completions=1,
        )
        assert diag.initial_condition == "FROZEN_WARMUP_PREFIX_MIN"

    def test_gap8b_build_queue_scenario_binds_drain_evidence(
        self,
        gap8_campaign_poisson_rho_fixture: tuple[dict[str, Any], QueuePolicy, QueueScenario],
    ) -> None:
        """§4.2: the scenario records whether the run's drain evidence verifies the empty start."""
        bundle, policy, scenario = gap8_campaign_poisson_rho_fixture

        assert scenario.initial_condition_evidence == "DRAIN_VERIFIED"
        assert isinstance(scenario.drain_evidence_sha256, str)
        assert len(scenario.drain_evidence_sha256) == 64
        assert set(scenario.drain_evidence_sha256) <= set("0123456789abcdef")

        missing = {k: v for k, v in bundle.items() if k != "drain_evidence"}
        sc_missing = build_queue_scenario(missing, queue_policy=policy)
        assert sc_missing.initial_condition_evidence == "DRAIN_EVIDENCE_MISSING"
        assert sc_missing.drain_evidence_sha256 is None

        failed = {**bundle, "drain_evidence": {**_DRAIN_OK, "active_after_drain": 1}}
        assert build_queue_scenario(failed, queue_policy=policy).initial_condition_evidence == "DRAIN_FAILED"

        # Type strictness mirrors paper1.nvidia_runtime.verify_drain_evidence: bool is not int.
        bool_typed = {**bundle, "drain_evidence": {**_DRAIN_OK, "waiting_after_drain": False}}
        assert build_queue_scenario(bool_typed, queue_policy=policy).initial_condition_evidence == "DRAIN_FAILED"

        with pytest.raises(ManifestIntegrityError, match="drain_evidence"):
            build_queue_scenario({**bundle, "drain_evidence": "drained"}, queue_policy=policy)

    def test_gap8b_initial_condition_support_helper(
        self,
        gap8_campaign_poisson_rho_fixture: tuple[dict[str, Any], QueuePolicy, QueueScenario],
    ) -> None:
        """A FROZEN_CONCRETE_SCHEDULE scenario is an empty-start reference only with verified drain evidence."""
        bundle, policy, scenario = gap8_campaign_poisson_rho_fixture
        ok, reason = initial_condition_support(scenario)
        assert ok is True
        assert reason is None

        missing = {k: v for k, v in bundle.items() if k != "drain_evidence"}
        sc_missing = build_queue_scenario(missing, queue_policy=policy)
        ok_m, reason_m = initial_condition_support(sc_missing)
        assert ok_m is False
        assert "DRAIN_EVIDENCE_MISSING" in str(reason_m)

        diag = replace(
            sc_missing,
            arrival_source="DIAGNOSTIC_REPLAY",
            initial_condition_evidence="NOT_APPLICABLE_DIAGNOSTIC",
        )
        assert initial_condition_support(diag)[0] is True

    def test_gap8b_evaluate_final_reports_unsupported_initial_condition_without_drain_evidence(
        self,
        gap8b_t9_frozen_fixture: tuple[ModelManifest, dict[str, Any]],
    ) -> None:
        """§4.2: a FINAL bundle without passing drain evidence yields no Q0/Q1 number."""
        manifest, bundle = gap8b_t9_frozen_fixture

        report_ok = evaluate_final(
            manifest,
            [copy.deepcopy(bundle)],
            expected_manifest_sha256=str(manifest.manifest_sha256),
        )
        (stratum_ok,) = tuple(dict(report_ok.strata).values())
        ladder_ok = stratum_ok["queue_ladder"]
        assert ladder_ok["Q1-serial"]["status"] == "SIMULATED"
        assert ladder_ok["Q1-state"]["status"] == "SIMULATED"
        assert ladder_ok["Q0"]["status"] != "UNSUPPORTED_INITIAL_CONDITION"
        # Empty start: the single measurement arrival at offset 0 never waits.
        assert ladder_ok["Q1-serial"]["mean_wait_s"] == 0.0
        assert ladder_ok["Q1-state"]["mean_wait_s"] == 0.0

        no_evidence = {k: v for k, v in copy.deepcopy(bundle).items() if k != "drain_evidence"}
        report_missing = evaluate_final(
            manifest,
            [no_evidence],
            expected_manifest_sha256=str(manifest.manifest_sha256),
        )
        (stratum_missing,) = tuple(dict(report_missing.strata).values())
        ladder = stratum_missing["queue_ladder"]
        for model_key in ("Q0", "Q1-serial", "Q1-state"):
            assert ladder[model_key]["status"] == "UNSUPPORTED_INITIAL_CONDITION", model_key
            assert ladder[model_key]["mean_wait_s"] is None, model_key
        assert stratum_missing["adequacy"]["Q1-serial"] == "UNSUPPORTED_INITIAL_CONDITION"

        failed = {**copy.deepcopy(bundle), "drain_evidence": {**_DRAIN_OK, "waiting_after_drain": 2}}
        report_failed = evaluate_final(
            manifest,
            [failed],
            expected_manifest_sha256=str(manifest.manifest_sha256),
        )
        (stratum_failed,) = tuple(dict(report_failed.strata).values())
        assert stratum_failed["queue_ladder"]["Q1-serial"]["status"] == "UNSUPPORTED_INITIAL_CONDITION"

    def test_gap8b_selection_adequacy_reports_unsupported_initial_condition_without_drain_evidence(
        self,
        gap7_frozen_pipeline_fixture: tuple[ModelManifest, SelectionReport, Any, S0FitResult, dict[str, Any]],
    ) -> None:
        """§4.2 on SELECTION: open-arrival runs without drain evidence are not an empty-start reference."""
        _manifest, sel_rep, lm, s0_fit, base_row = gap7_frozen_pipeline_fixture
        rows, bundles_ok, anchors = _selection_rows_and_bundles(base_row)
        common = {
            "selection_report": sel_rep,
            "length_model": lm,
            "s0_fit": s0_fit,
            "queue_policy": QueuePolicy(
                arrival_source="FROZEN_CONCRETE_SCHEDULE",
                mc_replications=2,
                base_seed=42,
                final_schedule_sha256_by_run=anchors,
            ),
            "uncertainty_policy": UncertaintyPolicy.default(),
            "deadlines_s": (0.3,),
            "train_split_sha256": "a" * 64,
            "selection_split_sha256": "b" * 64,
            "fitted_model_sha256": compute_fitted_model_sha256(sel_rep, lm, s0_fit),
            "declared_operating_region": ("E3:POISSON_RHO:rho=0.40..0.75",),
        }
        cell_key = "E3:POISSON_RHO:rho=0.50"

        rep_ok = evaluate_selection_adequacy(rows, selection_bundles=bundles_ok, **common)
        assert (
            rep_ok["cells"][cell_key]["pipeline_targets"]["mean_latency"]["status"]
            != "UNSUPPORTED_INITIAL_CONDITION"
        )

        bundles_missing = [{k: v for k, v in b.items() if k != "drain_evidence"} for b in bundles_ok]
        rep_missing = evaluate_selection_adequacy(rows, selection_bundles=bundles_missing, **common)
        assert (
            rep_missing["cells"][cell_key]["pipeline_targets"]["mean_latency"]["status"]
            == "UNSUPPORTED_INITIAL_CONDITION"
        )
        assert rep_missing["cells"][cell_key]["cell_adequacy_decision"] == "UNSUPPORTED_INITIAL_CONDITION"
        assert rep_missing["adequacy_decision"] != "ADEQUATE_IN_DECLARED_REGION"

    def test_gap8b_diagnostic_prefix_origin_is_anchored_at_warmup_departure(self) -> None:
        """§4.4: in the diagnostic variant the measurement origin follows the last warm-up departure, so the system is empty."""
        warm = PlannedAttempt(
            attempt_index=0,
            request_id="diag-warmup-00000",
            phase="WARMUP",
            planned_offset_s=0.0,
            input_tokens=64,
            output_max_tokens=8,
            task_class="SYNTHETIC_RETRIEVAL",
            generation_mode="FIXED_LENGTH",
        )
        meas = replace(warm, request_id="diag-measurement-00000", phase="MEASUREMENT")
        scenario = QueueScenario(
            run_id="diag-prefix",
            model_id="main7b",
            stage="E3",
            arrival_mode="POISSON_RHO",
            generation_mode="FIXED_LENGTH",
            rho_target=0.5,
            planned_rate_rps=1.0,
            schedule_sha256="c" * 64,
            arrival_source="DIAGNOSTIC_REPLAY",
            initial_condition="FROZEN_WARMUP_PREFIX_MIN",
            warmup_attempts=(warm,),
            measurement_attempts=(meas,),
            initial_condition_evidence="NOT_APPLICABLE_DIAGNOSTIC",
        )
        for warmup_min_s in (0.0, 7.0):
            policy = QueuePolicy(
                arrival_source="DIAGNOSTIC_REPLAY",
                initial_condition="FROZEN_WARMUP_PREFIX_MIN",
                mc_replications=3,
                base_seed=20261013,
                warmup_min_s=warmup_min_s,
                warmup_min_completions=1,
                q1_state_contract={"status": "FROZEN_WP5", "K": 1, "max_supported_c_adm": 16},
            )
            serial = simulate_scenario_serial(
                scenario, lambda _att, _rng: 5.0, policy=policy, deadlines_s=(6.0,)
            )
            state = simulate_scenario_state(
                scenario, lambda _att, _c, _q, _rng: 5.0, policy=policy, deadlines_s=(6.0,)
            )
            assert serial.status == "SIMULATED" and state.status == "SIMULATED"
            # The warm-up request departs at 5.0 s; the measurement origin is max(5.0, warmup_min_s),
            # so the first measurement arrival finds an empty server in both simulators.
            assert serial.mean_wait_s == 0.0, warmup_min_s
            assert state.mean_wait_s == 0.0, warmup_min_s
            assert serial.mean_total_s == pytest.approx(5.0)
            assert state.mean_total_s == pytest.approx(serial.mean_total_s, abs=1e-12)
            assert state.miss_prob_by_deadline == serial.miss_prob_by_deadline == {"6": 0.0}


class TestWp5ActivationCondition:
    """WP5 Q1-state record §5 item 1, option (b), decided 2026-11-11.

    Q1-state is the pipeline abstraction whenever ``q1_state_contract.status == "FROZEN_WP5"``;
    the frozen winner's feature set (with or without ``q_adm``) is the state subset (F5).
    Written RED: before the change a winner without ``q_adm`` was scored under Q1-serial.
    """

    def test_wp5_frozen_contract_activates_q1_state_for_winner_without_q_adm(
        self,
        gap7_frozen_pipeline_fixture: tuple[ModelManifest, SelectionReport, Any, S0FitResult, dict[str, Any]],
    ) -> None:
        _manifest, sel_rep, lm, s0_fit, base_row = gap7_frozen_pipeline_fixture
        assert sel_rep.winning_model.uses_q_adm is False
        rows, bundles, anchors = _selection_rows_and_bundles(base_row)
        q_pol = QueuePolicy(
            arrival_source="FROZEN_CONCRETE_SCHEDULE",
            mc_replications=2,
            base_seed=42,
            final_schedule_sha256_by_run=anchors,
            q1_state_contract={"status": "FROZEN_WP5", "K": 1, "max_supported_c_adm": 16},
        )
        u_pol = UncertaintyPolicy.default()
        fitted_sha = compute_fitted_model_sha256(sel_rep, lm, s0_fit)
        rep = evaluate_selection_adequacy(
            rows,
            selection_report=sel_rep,
            length_model=lm,
            s0_fit=s0_fit,
            queue_policy=q_pol,
            uncertainty_policy=u_pol,
            deadlines_s=(0.3,),
            train_split_sha256="a" * 64,
            selection_split_sha256="b" * 64,
            fitted_model_sha256=fitted_sha,
            declared_operating_region=("E3:POISSON_RHO:rho=0.40..0.75",),
            selection_bundles=bundles,
        )
        assert rep["pipeline_abstraction"] == "Q1-state"
        # The per-run predictions are Q1-state simulations (K=1), not Q1-serial.
        cell = rep["cells"]["E3:POISSON_RHO:rho=0.50"]
        assert cell["pipeline_targets"]["mean_latency"]["status"] != "UNSUPPORTED_STATE_CONTRACT"
        # verify_selection_adequacy_report() derives its expected abstraction from the same
        # expression; it cannot be exercised here because it also requires an
        # ADEQUATE_IN_DECLARED_REGION report, which this three-record fixture does not produce.

        # Without a frozen contract the abstraction stays Q1-serial, whatever the winner uses.
        rep_serial = evaluate_selection_adequacy(
            rows,
            selection_report=sel_rep,
            length_model=lm,
            s0_fit=s0_fit,
            queue_policy=replace(q_pol, q1_state_contract={"status": "UNSUPPORTED"}),
            uncertainty_policy=u_pol,
            deadlines_s=(0.3,),
            train_split_sha256="a" * 64,
            selection_split_sha256="b" * 64,
            fitted_model_sha256=fitted_sha,
            declared_operating_region=("E3:POISSON_RHO:rho=0.40..0.75",),
            selection_bundles=bundles,
        )
        assert rep_serial["pipeline_abstraction"] == "Q1-serial"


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


# ---------------------------------------------------------------------------
# PART IV: Deadline-grid binding (Category B, option O2, strict xfail until implemented)
# ---------------------------------------------------------------------------


_DEADLINE_BINDING_GRIDS_MS: dict[str, tuple[float, ...]] = {
    "main7b": (1500.0, 4200.123456, 5100.5, 10201.0),
    "external3b": (700.0, 1900.0, 2300.25, 4600.5),
}


def _deadline_binding_api(name: str) -> Any:
    from analysis.main import service_model as sm

    fn = getattr(sm, name, None)
    assert callable(fn), (
        f"analysis.main.service_model.{name} does not exist: the evaluation deadlines are "
        "not bound to the calibration grid"
    )
    return fn


def _assert_rejected_as_manifest_integrity_error(fn: Any, **kwargs: Any) -> None:
    try:
        fn(**kwargs)
    except ManifestIntegrityError:
        return
    raise AssertionError(f"{fn.__name__} accepted {kwargs!r}")


class TestDeadlineGridBinding:
    """Reproducers for docs/decisions/2026-11-13-paper1-deadline-grid-binding-amendment.md.

    Signed 2026-11-13, option O2, to be implemented with the v14 source batch. Written
    RED before the implementation; no production code was changed with these tests.

    The calibration yields ``deadline_grids_ms[model_id]`` (milliseconds); the evaluation
    reads ``evaluation_policy.deadlines_s`` (seconds). Nothing binds the two, and the policy
    builders default to ``(0.5, 1.0, 2.0)``. The three failure modes of the record are:
    no deadlines passed, a grid passed in milliseconds, and the other model's grid passed.

    The two helper names used below are the proposed pure contract in
    ``analysis.main.service_model``:

    - ``deadlines_s_from_calibration_grid_ms(grid_ms) -> tuple[float, ...]``;
    - ``require_deadlines_match_calibration_grid(*, deadlines_s, deadline_grids_ms,
      model_id) -> None``, raising ``ManifestIntegrityError`` on any mismatch.

    The implementer may rename them in the commit that removes the xfail markers. The
    wiring of the check into freeze verification (record §3, O2) needs its own tests.
    """

    @pytest.mark.xfail(
        strict=True,
        raises=AssertionError,
        reason="Deadline binding O2 (Category B, signed 2026-11-13): policy builders still default deadlines_s to (0.5, 1.0, 2.0)",
    )
    def test_deadline_binding_policy_builders_must_not_default_deadlines(self) -> None:
        from analysis.main import service_model as sm

        for builder in (sm.build_t9_evaluation_policy, sm.build_t10_evaluation_policy):
            try:
                policy = builder()
            except TypeError:
                continue
            raise AssertionError(
                f"{builder.__name__}() silently returned deadlines_s={policy['deadlines_s']!r}"
            )

    @pytest.mark.xfail(
        strict=True,
        raises=AssertionError,
        reason="Deadline binding O2 (Category B, signed 2026-11-13): no conversion from the calibration grid in ms to deadlines_s",
    )
    def test_deadline_binding_conversion_is_exact_division_by_1000(self) -> None:
        convert = _deadline_binding_api("deadlines_s_from_calibration_grid_ms")

        for grid_ms in _DEADLINE_BINDING_GRIDS_MS.values():
            converted = convert(grid_ms)
            assert isinstance(converted, tuple)
            # Record §3 rounding rule: double-precision x / 1000.0, compared exactly.
            assert converted == tuple(x / 1000.0 for x in grid_ms)

        for bad_grid in ((), (1500.0, 1500.0), (4200.0, 1500.0), (0.0, 1500.0), (-1.0, 2.0)):
            _assert_rejected_as_manifest_integrity_error(convert, grid_ms=bad_grid)

    @pytest.mark.xfail(
        strict=True,
        raises=AssertionError,
        reason="Deadline binding O2 (Category B, signed 2026-11-13): default or unrelated deadlines are not checked against the calibration grid",
    )
    def test_deadline_binding_accepts_only_the_converted_grid_of_the_same_model(self) -> None:
        require = _deadline_binding_api("require_deadlines_match_calibration_grid")
        grid_s = tuple(x / 1000.0 for x in _DEADLINE_BINDING_GRIDS_MS["main7b"])

        assert (
            require(
                deadlines_s=grid_s,
                deadline_grids_ms=_DEADLINE_BINDING_GRIDS_MS,
                model_id="main7b",
            )
            is None
        )

        # Failure mode 1 of the record: the builders' former default.
        _assert_rejected_as_manifest_integrity_error(
            require,
            deadlines_s=(0.5, 1.0, 2.0),
            deadline_grids_ms=_DEADLINE_BINDING_GRIDS_MS,
            model_id="main7b",
        )
        # A prefix of the grid, a value off by one ulp-scale step, and an unknown model.
        _assert_rejected_as_manifest_integrity_error(
            require,
            deadlines_s=grid_s[:3],
            deadline_grids_ms=_DEADLINE_BINDING_GRIDS_MS,
            model_id="main7b",
        )
        _assert_rejected_as_manifest_integrity_error(
            require,
            deadlines_s=(grid_s[0], grid_s[1] + 1e-9, grid_s[2], grid_s[3]),
            deadline_grids_ms=_DEADLINE_BINDING_GRIDS_MS,
            model_id="main7b",
        )
        _assert_rejected_as_manifest_integrity_error(
            require,
            deadlines_s=grid_s,
            deadline_grids_ms=_DEADLINE_BINDING_GRIDS_MS,
            model_id="not-a-calibrated-model",
        )

    @pytest.mark.xfail(
        strict=True,
        raises=AssertionError,
        reason="Deadline binding O2 (Category B, signed 2026-11-13): a grid left in milliseconds passes as deadlines_s",
    )
    def test_deadline_binding_rejects_grid_left_in_milliseconds(self) -> None:
        require = _deadline_binding_api("require_deadlines_match_calibration_grid")

        # Failure mode 2: strictly increasing and positive, so today's validation accepts it.
        _assert_rejected_as_manifest_integrity_error(
            require,
            deadlines_s=_DEADLINE_BINDING_GRIDS_MS["main7b"],
            deadline_grids_ms=_DEADLINE_BINDING_GRIDS_MS,
            model_id="main7b",
        )

    @pytest.mark.xfail(
        strict=True,
        raises=AssertionError,
        reason="Deadline binding O2 (Category B, signed 2026-11-13): the other model's grid passes as deadlines_s",
    )
    def test_deadline_binding_rejects_grid_of_the_other_model(self) -> None:
        require = _deadline_binding_api("require_deadlines_match_calibration_grid")

        # Failure mode 3: a correctly converted grid, but calibrated for the other model.
        _assert_rejected_as_manifest_integrity_error(
            require,
            deadlines_s=tuple(x / 1000.0 for x in _DEADLINE_BINDING_GRIDS_MS["external3b"]),
            deadline_grids_ms=_DEADLINE_BINDING_GRIDS_MS,
            model_id="main7b",
        )


# ---------------------------------------------------------------------------
# D-R1 to D-R3: defects found by the end-to-end rehearsal (decision record
# docs/decisions/2026-11-13-paper1-analysis-chain-defects.md, signed 2026-11-13).
# One small rehearsal chain on simulated data with known parameters, FINAL runs at the
# 64|32 mark only (cheap online CRPS). Fixes go to the v14 source batch; each marker is
# removed in the commit that fixes its defect.
# ---------------------------------------------------------------------------


@pytest.fixture(scope="class")
def _rehearsal_chain():
    import dataclasses

    from analysis.rehearsal import headline
    from analysis.rehearsal import pipeline as pl
    from analysis.rehearsal import run as rr

    cfg = dataclasses.replace(
        pl.TINY, rows=(("MIX1", 0.40), ("MIX2", 0.40)), final_records=40, final_marks=((64, 32),)
    )
    chain = pl.run_chain(cfg)
    rows = [
        (wl, rho, [b["run_id"] for b in chain.bundles if b["workload_id"] == wl and b["rho_target"] == rho])
        for wl, rho in cfg.rows
    ]
    records = headline.table_r(chain.report.strata, rows, chain.primary_deadline_s)
    checks = {c["check"]: c for c in rr.structural_checks(records, chain.report)}
    return chain, checks


@pytest.mark.usefixtures("_rehearsal_chain")
class TestRehearsalDefects:
    @pytest.mark.xfail(
        strict=True,
        raises=AssertionError,
        reason="D-R1 (Category B, signed 2026-11-13): fit_length gradient descent (lr 0.15, max_iter 80) does not converge for long outputs",
    )
    def test_dr1_length_model_converges(self, _rehearsal_chain) -> None:
        chain, _checks = _rehearsal_chain
        assert chain.length_model.converged is True

    @pytest.mark.xfail(
        strict=True,
        raises=AssertionError,
        reason="D-R2 (Category B, signed 2026-11-13): the v3 stratum key has no workload, MIX1 and MIX2 at one load are pooled",
    )
    def test_dr2_mix1_and_mix2_have_separate_strata(self, _rehearsal_chain) -> None:
        _chain, checks = _rehearsal_chain
        assert checks["each_table_r_row_has_its_own_stratum"]["status"] == "PASS"

    @pytest.mark.xfail(
        strict=True,
        raises=AssertionError,
        reason="D-R3 (Category B, signed 2026-11-13): report v3 lacks B0 CRPS and the oracle-kernel queue prediction of Figure R2",
    )
    def test_dr3_figure_r2_inputs_in_report(self, _rehearsal_chain) -> None:
        _chain, checks = _rehearsal_chain
        assert checks["figure_r2_inputs_in_report"]["status"] == "PASS"
