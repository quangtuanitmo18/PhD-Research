"""Tests for Task 5 bounded capacity search, deadline calibration, and schedule freeze."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest

from paper1.nvidia_calibration import (
    CalibrationConfig,
    DeadlineCalibrationRun,
    ProbeObservation,
    SkeletonSchedule,
    capacity_search,
    evaluate_probe_pass,
    freeze_rates_and_deadlines,
)


def calibration_config(**overrides: object) -> CalibrationConfig:
    base = CalibrationConfig(
        model_id="main7b",
        window_seconds=120.0,
        subwindow_seconds=30.0,
        bisection_steps=3,
        operator_cost_approved=True,
    )
    return replace(base, **overrides)


def make_probe_obs(
    rate_rps: float,
    *,
    attempted: int = 1200,
    completed: int = 1200,
    errors: int = 0,
    safety_cap_reached: bool = False,
    dispatch_lag_p99_s: float = 0.001,
    window_mean_q: tuple[float, float, float, float] = (1.0, 1.1, 1.2, 1.2),
) -> ProbeObservation:
    return ProbeObservation(
        rate_rps=rate_rps,
        attempted_requests=attempted,
        completed_requests=completed,
        model_or_server_errors=errors,
        safety_cap_reached=safety_cap_reached,
        dispatch_lag_p99_s=dispatch_lag_p99_s,
        window_mean_q=window_mean_q,
        resource_samples_count=120,
    )


@pytest.fixture
def always_stable_probe():
    class _AlwaysStableProbe:
        def measure_closed_loop_r0(self) -> float:
            return 10.0

        def run_poisson_probe(self, rate_rps: float) -> ProbeObservation:
            return make_probe_obs(rate_rps)

    return _AlwaysStableProbe()


def test_unbracketed_capacity_is_not_promoted(always_stable_probe) -> None:
    report = capacity_search(always_stable_probe, calibration_config())
    assert report.status == "CAPACITY_UNRESOLVED"
    assert report.probe_count <= 7
    assert report.lambda_cap_hat is None


def test_bracketed_capacity_runs_ladder_and_three_step_bisection() -> None:
    # r0 = 10.0; ladder tests 5.0 (pass), 10.0 (pass), 15.0 (fail -> stops ladder early at 3 probes!)
    # bisection 3 steps on [10.0, 15.0]: 12.5 (pass), 13.75 (fail), 13.125 (pass) -> total 6 probes <= 7
    class _BracketedProbe:
        def measure_closed_loop_r0(self) -> float:
            return 10.0

        def run_poisson_probe(self, rate_rps: float) -> ProbeObservation:
            if rate_rps <= 13.2:
                return make_probe_obs(rate_rps)
            return make_probe_obs(
                rate_rps,
                completed=1100,
                attempted=1200,  # completion ratio 0.9167 < 0.99
                window_mean_q=(2.0, 10.0, 25.0, 45.0),
            )

    report = capacity_search(_BracketedProbe(), calibration_config())
    assert report.status == "RESOLVED"
    assert report.probe_count == 6
    assert report.probe_count <= 7
    assert report.lambda_cap_hat == pytest.approx(13.125)
    assert report.bracket == pytest.approx((13.125, 13.75))


def test_probe_pass_inequalities_reject_saturation_lag_queue_slope_and_errors() -> None:
    lam = 10.0
    assert evaluate_probe_pass(make_probe_obs(lam)).passed is True

    # 1. Completion ratio < 0.99
    low_comp = evaluate_probe_pass(make_probe_obs(lam, attempted=1000, completed=989))
    assert low_comp.passed is False
    assert "COMPLETION_RATIO_BELOW_099" in low_comp.reasons

    # 2. Server/model error or safety cap
    err_obs = evaluate_probe_pass(make_probe_obs(lam, errors=1))
    assert err_obs.passed is False
    assert "MODEL_OR_SERVER_ERROR" in err_obs.reasons

    # 3. Dispatch lag p99 > max(5ms, 0.05/lambda = 5ms)
    lag_obs = evaluate_probe_pass(make_probe_obs(lam, dispatch_lag_p99_s=0.006))
    assert lag_obs.passed is False
    assert "DISPATCH_LAG_EXCEEDED" in lag_obs.reasons

    # 4. Queue slope > 0.01 * lambda (= 0.10 req/s) across 30s windows or final window drift
    slope_obs = evaluate_probe_pass(
        make_probe_obs(lam, window_mean_q=(1.0, 5.0, 10.0, 26.0))
    )
    assert slope_obs.passed is False
    assert (
        "QUEUE_SLOPE_EXCEEDED" in slope_obs.reasons
        or "QUEUE_DRIFT_EXCEEDED" in slope_obs.reasons
    )


def test_freeze_rates_and_deadlines_binds_both_models_and_forbids_open_dev_or_final_reads() -> None:
    class _BracketedProbe:
        def __init__(self, r0: float) -> None:
            self._r0 = r0

        def measure_closed_loop_r0(self) -> float:
            return self._r0

        def run_poisson_probe(self, rate_rps: float) -> ProbeObservation:
            if rate_rps <= self._r0 * 1.25:
                return make_probe_obs(rate_rps)
            return make_probe_obs(rate_rps, completed=900, attempted=1200)

    cap_7b = capacity_search(_BracketedProbe(8.0), calibration_config(model_id="main7b"))
    cap_3b = capacity_search(
        _BracketedProbe(16.0), calibration_config(model_id="external3b")
    )

    # DEADLINE-CAL requires seed=101, attempted=1100, completed>=1000, stage="DEADLINE-CAL"
    dl_7b = DeadlineCalibrationRun(
        model_id="main7b",
        stage="DEADLINE-CAL",
        seed=101,
        attempted_requests=1100,
        completed_requests=1050,
        engine_total_ms=tuple(float(100 + (i % 900)) for i in range(1050)),
        source_sha256="1" * 64,
    )
    dl_3b = DeadlineCalibrationRun(
        model_id="external3b",
        stage="DEADLINE-CAL",
        seed=101,
        attempted_requests=1100,
        completed_requests=1040,
        engine_total_ms=tuple(float(50 + (i % 450)) for i in range(1040)),
        source_sha256="2" * 64,
    )
    skeletons = (
        SkeletonSchedule(
            run_id="E3-rho040-s11",
            model_id="main7b",
            stage="E3",
            rho_nominal=0.40,
            unit_arrival_offsets_s=(0.5, 1.5, 3.0),
            skeleton_sha256="a" * 64,
        ),
        SkeletonSchedule(
            run_id="E5-rho085-s11",
            model_id="external3b",
            stage="E5",
            rho_nominal=0.85,
            unit_arrival_offsets_s=(0.4, 1.2, 2.0),
            skeleton_sha256="b" * 64,
        ),
    )

    frozen = freeze_rates_and_deadlines(
        capacities={"main7b": cap_7b, "external3b": cap_3b},
        deadline_calibrations={"main7b": dl_7b, "external3b": dl_3b},
        skeletons=skeletons,
        operator_cost_approved=True,
    )
    assert len(frozen.deadline_grids["main7b"]) == 4
    assert list(frozen.deadline_grids["main7b"]) == sorted(
        frozen.deadline_grids["main7b"]
    )
    assert frozen.concrete_schedules["E3-rho040-s11"].actual_lambda == pytest.approx(
        0.40 * cap_7b.lambda_cap_hat
    )

    # Reject OPEN-DEV or FINAL stage disguised as deadline calibration
    with pytest.raises(ValueError, match="DEADLINE-CAL"):
        freeze_rates_and_deadlines(
            capacities={"main7b": cap_7b, "external3b": cap_3b},
            deadline_calibrations={
                "main7b": replace(dl_7b, stage="OPEN-DEV"),
                "external3b": dl_3b,
            },
            skeletons=skeletons,
            operator_cost_approved=True,
        )

    # Reject missing operator cost approval
    with pytest.raises(ValueError, match="operator_cost_approved"):
        freeze_rates_and_deadlines(
            capacities={"main7b": cap_7b, "external3b": cap_3b},
            deadline_calibrations={"main7b": dl_7b, "external3b": dl_3b},
            skeletons=skeletons,
            operator_cost_approved=False,
        )


def test_c4_i1_i2_e4_periodic_mapping_operator_approval_nan_rejection_and_final_invariance(
    always_stable_probe,
) -> None:
    from paper1.nvidia_calibration import estimate_campaign_eta_from_probes
    from paper1.nvidia_workload import map_e4_integrated_intensity

    # I1: NaN in probe metrics must fail evaluate_probe_pass
    bad_nan = make_probe_obs(10.0, dispatch_lag_p99_s=float("nan"))
    ev_nan = evaluate_probe_pass(bad_nan)
    assert ev_nan.passed is False
    assert "NONFINITE_METRIC" in ev_nan.reasons

    # I2: unapproved operator cost in capacity_search must raise
    with pytest.raises(ValueError, match="operator_cost_approved"):
        capacity_search(always_stable_probe, calibration_config(operator_cost_approved=False))

    # C4 & I2: Positional call to freeze_rates_and_deadlines + E4 periodic piecewise mapping
    class _BracketedProbe:
        def __init__(self, r0: float) -> None:
            self._r0 = r0

        def measure_closed_loop_r0(self) -> float:
            return self._r0

        def run_poisson_probe(self, rate_rps: float) -> ProbeObservation:
            if rate_rps <= self._r0 * 1.25:
                return make_probe_obs(rate_rps)
            return make_probe_obs(rate_rps, completed=900, attempted=1200)

    cap_7b = capacity_search(_BracketedProbe(8.0), calibration_config(model_id="main7b"))
    cap_3b = capacity_search(_BracketedProbe(12.0), calibration_config(model_id="external3b"))
    deadlines = {
        "main7b": DeadlineCalibrationRun(
            model_id="main7b",
            stage="DEADLINE-CAL",
            seed=101,
            attempted_requests=1100,
            completed_requests=1050,
            engine_total_ms=tuple(float(100 + (i % 900)) for i in range(1050)),
            source_sha256="1" * 64,
        ),
        "external3b": DeadlineCalibrationRun(
            model_id="external3b",
            stage="DEADLINE-CAL",
            seed=101,
            attempted_requests=1100,
            completed_requests=1040,
            engine_total_ms=tuple(float(50 + (i % 450)) for i in range(1040)),
            source_sha256="2" * 64,
        ),
    }
    skeletons = (
        SkeletonSchedule(
            run_id="run-e4-main7b",
            model_id="main7b",
            stage="E4",
            rho_nominal=None,
            unit_arrival_offsets_s=(1.0, 25.0, 60.0),
            skeleton_sha256="c" * 64,
        ),
    )
    freeze1 = freeze_rates_and_deadlines(
        {"main7b": cap_7b, "external3b": cap_3b},
        deadlines,
        skeletons,
        operator_cost_approved=True,
    )
    expected_e4 = tuple(
        map_e4_integrated_intensity(u, lambda_cap=freeze1.capacities["main7b"])
        for u in (1.0, 25.0, 60.0)
    )
    assert freeze1.concrete_schedules["run-e4-main7b"].arrival_offsets_s == pytest.approx(
        expected_e4
    )

    # ETA estimator from 32-request cell probes
    eta = estimate_campaign_eta_from_probes(
        cell_probe_rps={"E1": 2.0, "E2": 8.0},
        attempt_budgets={"E1": 2200, "E2": 2200},
        open_loop_last_offsets_s={"E3": 300.0},
        drain_s=60.0,
        fixed_overhead_s=1200.0,
        hourly_rate_usd=1.79,
    )
    assert eta["upper_planning_seconds"] > eta["base_seconds"] > 0.0


def test_t5_runtime_capacity_probe_deadline_calibration_and_serialization_roundtrips() -> None:
    from paper1.nvidia_calibration import (
        RuntimeCapacityProbe,
        capacity_report_from_dict,
        capacity_report_to_dict,
        deadline_calibration_from_dict,
        deadline_calibration_to_dict,
        run_deadline_calibration,
        scenario_freeze_from_dict,
        scenario_freeze_to_dict,
        skeleton_schedule_from_dict,
    )

    probe = RuntimeCapacityProbe(
        closed_loop_runner=lambda: {"completed_requests": 300, "elapsed_seconds": 30.0},
        poisson_window_runner=lambda rate_rps, window_s, subwindow_s: {
            "attempted_requests": int(rate_rps * window_s),
            "completed_requests": int(rate_rps * window_s)
            if rate_rps <= 12.5
            else int(rate_rps * window_s * 0.90),
            "model_or_server_errors": 0,
            "safety_cap_reached": rate_rps > 14.0,
            "dispatch_lag_p99_s": 0.001,
            "window_mean_q": (1.0, 1.1, 1.2, 1.2)
            if rate_rps <= 12.5
            else (2.0, 10.0, 20.0, 40.0),
            "resource_samples_count": int(window_s),
        },
        window_seconds=120.0,
        subwindow_seconds=30.0,
    )
    assert probe.measure_closed_loop_r0() == pytest.approx(10.0)
    cap_7b = capacity_search(
        probe,
        calibration_config(
            model_id="main7b",
            source_sha256="1" * 64,
            config_sha256="2" * 64,
            runtime_sha256="3" * 64,
            raw_file_inventory={"calibration/capacity-main7b.json": "4" * 64},
        ),
    )
    assert cap_7b.status == "RESOLVED"
    assert capacity_report_from_dict(capacity_report_to_dict(cap_7b)) == cap_7b

    cap_3b = capacity_search(
        probe,
        calibration_config(
            model_id="external3b",
            source_sha256="1" * 64,
            config_sha256="2" * 64,
            runtime_sha256="3" * 64,
            raw_file_inventory={"calibration/capacity-external3b.json": "5" * 64},
        ),
    )

    dl_7b = run_deadline_calibration(
        model_id="main7b",
        runner=lambda model_id, seed, attempted: {
            "stage": "DEADLINE-CAL",
            "model_id": model_id,
            "seed": seed,
            "attempted_requests": attempted,
            "completed_requests": 1050,
            "engine_total_ms": [float(100 + (i % 900)) for i in range(1050)],
        },
        seed=101,
        attempted_requests=1100,
    )
    assert dl_7b.stage == "DEADLINE-CAL"
    assert dl_7b.completed_requests == 1050
    assert deadline_calibration_from_dict(deadline_calibration_to_dict(dl_7b)) == dl_7b

    dl_3b = run_deadline_calibration(
        model_id="external3b",
        runner=lambda model_id, seed, attempted: {
            "stage": "DEADLINE-CAL",
            "model_id": model_id,
            "seed": seed,
            "attempted_requests": attempted,
            "completed_requests": 1040,
            "engine_total_ms": [float(50 + (i % 450)) for i in range(1040)],
        },
        seed=101,
        attempted_requests=1100,
    )

    skel = skeleton_schedule_from_dict(
        {
            "run_id": "E3-rho040-s11",
            "model_id": "main7b",
            "stage": "E3",
            "rho_nominal": 0.40,
            "unit_arrival_offsets_s": [0.5, 1.5, 3.0],
            "skeleton_sha256": "a" * 64,
        }
    )
    frozen = freeze_rates_and_deadlines(
        {"main7b": cap_7b, "external3b": cap_3b},
        {"main7b": dl_7b, "external3b": dl_3b},
        (skel,),
        operator_cost_approved=True,
    )
    assert scenario_freeze_from_dict(scenario_freeze_to_dict(frozen)) == frozen

    # Verify Runbook §9 upper_planning_seconds = fixed_overhead_s + 1.5 * variable_seconds
    from paper1.nvidia_calibration import (
        PilotRunEvidence,
        estimate_campaign_eta_from_probes,
        run_pilot_calibration,
    )

    eta = estimate_campaign_eta_from_probes(
        {"main7b": 10.0, "external3b": 20.0},
        total_requests_by_model={"main7b": 1000, "external3b": 2000},
        fixed_overhead_s=300.0,
        max_seconds=3600.0,
        max_usd=10.0,
        hourly_rate_usd=2.0,
    )
    # variable_seconds = 1000/10 + 2000/20 = 200.0s
    # base_seconds = 300 + 200 = 500.0s
    # upper_planning_seconds = 300 + 1.5 * 200 = 600.0s
    assert eta["variable_seconds"] == pytest.approx(200.0)
    assert eta["base_seconds"] == pytest.approx(500.0)
    assert eta["upper_planning_seconds"] == pytest.approx(600.0)
    assert eta["within_budget"] is True

    pilot_cap, pilot_dl = run_pilot_calibration(
        config=calibration_config(
            model_id="main7b",
            source_sha256="1" * 64,
            config_sha256="2" * 64,
            runtime_sha256="3" * 64,
            raw_file_inventory={"calibration/pilot.json": "6" * 64},
        ),
        r0_runner=lambda: PilotRunEvidence(
            requests=[{"completed": True} for _ in range(100)],
            elapsed_seconds=10.0,
        ),
        poisson_runner=lambda rate_rps: probe.run_poisson_probe(rate_rps),
        deadline_runner=lambda model_id, seed, attempted: PilotRunEvidence(
            requests=(
                [{"completed": True, "engine_total_ms": float(100 + (i % 900))} for i in range(1050)]
                + [{"completed": False} for _ in range(50)]
            ),
            elapsed_seconds=120.0,
            stage="DEADLINE-CAL",
            model_id=model_id,
            seed=seed,
        ),
    )
    assert pilot_cap.status == "RESOLVED"
    assert pilot_dl.completed_requests == 1050

    # [P1 #7] Deadline calibration rejects mismatched stage, model_id, seed, or attempted_requests != 1100
    cal_cfg = calibration_config(
        model_id="main7b",
        source_sha256="1" * 64,
        config_sha256="2" * 64,
        runtime_sha256="3" * 64,
        raw_file_inventory={"calibration/pilot.json": "6" * 64},
    )
    with pytest.raises(ValueError, match="DEADLINE-CAL"):
        run_pilot_calibration(
            config=cal_cfg,
            r0_runner=lambda: PilotRunEvidence(requests=[{"completed": True} for _ in range(100)], elapsed_seconds=10.0),
            poisson_runner=lambda rate_rps: probe.run_poisson_probe(rate_rps),
            deadline_runner=lambda model_id, seed, attempted: PilotRunEvidence(
                requests=[{"completed": True, "engine_total_ms": 200.0} for _ in range(1100)],
                elapsed_seconds=120.0,
                stage="E3",
                model_id=model_id,
                seed=seed,
            ),
        )
    with pytest.raises(ValueError, match="1100"):
        run_pilot_calibration(
            config=cal_cfg,
            r0_runner=lambda: PilotRunEvidence(requests=[{"completed": True} for _ in range(100)], elapsed_seconds=10.0),
            poisson_runner=lambda rate_rps: probe.run_poisson_probe(rate_rps),
            deadline_runner=lambda model_id, seed, attempted: PilotRunEvidence(
                requests=[{"completed": True, "engine_total_ms": 200.0} for _ in range(1050)],
                elapsed_seconds=120.0,
                stage="DEADLINE-CAL",
                model_id=model_id,
                seed=seed,
            ),
        )
    with pytest.raises(ValueError, match="model_id"):
        run_pilot_calibration(
            config=cal_cfg,
            r0_runner=lambda: PilotRunEvidence(requests=[{"completed": True} for _ in range(100)], elapsed_seconds=10.0),
            poisson_runner=lambda rate_rps: probe.run_poisson_probe(rate_rps),
            deadline_runner=lambda _model_id, seed, attempted: PilotRunEvidence(
                requests=[{"completed": True, "engine_total_ms": 200.0} for _ in range(1100)],
                elapsed_seconds=120.0,
                stage="DEADLINE-CAL",
                model_id="external3b",
                seed=seed,
            ),
        )
    with pytest.raises(ValueError, match="seed"):
        run_pilot_calibration(
            config=cal_cfg,
            r0_runner=lambda: PilotRunEvidence(requests=[{"completed": True} for _ in range(100)], elapsed_seconds=10.0),
            poisson_runner=lambda rate_rps: probe.run_poisson_probe(rate_rps),
            deadline_runner=lambda model_id, _seed, attempted: PilotRunEvidence(
                requests=[{"completed": True, "engine_total_ms": 200.0} for _ in range(1100)],
                elapsed_seconds=120.0,
                stage="DEADLINE-CAL",
                model_id=model_id,
                seed=999,
            ),
        )

    # [Measurement Bug #1] _probe_observation_from_raw_evidence uses waiting only (not running + waiting) for Q_adm
    from paper1.nvidia_calibration import _probe_observation_from_raw_evidence

    obs_q = _probe_observation_from_raw_evidence(
        rate_rps=4.0,
        raw=PilotRunEvidence(
            requests=[{"completed": True} for _ in range(40)],
            elapsed_seconds=120.0,
            telemetry_samples=[
                {"elapsed_s": 5.0, "running": 12.0, "waiting": 2.0, "kv_cache_usage_perc": 0.4},
                {"elapsed_s": 15.0, "running": 16.0, "waiting": 4.0, "kv_cache_usage_perc": 0.5},
                {"elapsed_s": 35.0, "running": 20.0, "waiting": 5.0, "kv_cache_usage_perc": 0.6},
                {"elapsed_s": 45.0, "running": 24.0, "waiting": 7.0, "kv_cache_usage_perc": 0.7},
                {"elapsed_s": 65.0, "running": 30.0, "waiting": 8.0, "kv_cache_usage_perc": 0.7},
                {"elapsed_s": 95.0, "running": 32.0, "waiting": 10.0, "kv_cache_usage_perc": 0.7},
            ],
        ),
    )
    # Subwindows: w0=(2+4)/2=3.0, w1=(5+7)/2=6.0, w2=8.0, w3=10.0 (ignoring running)
    assert obs_q.window_mean_q == (
        pytest.approx(3.0),
        pytest.approx(6.0),
        pytest.approx(8.0),
        pytest.approx(10.0),
    )

    # [Blocker 4] run_deadline_calibration must reject bare sequences and incomplete dicts missing provenance/accounting
    with pytest.raises(ValueError, match="missing required field"):
        run_deadline_calibration(
            model_id="main7b",
            runner=lambda _m, _s, _a: {"engine_total_ms": [100.0] * 1000},
            seed=101,
            attempted_requests=1100,
        )
    with pytest.raises(ValueError, match="PilotRunEvidence or a Mapping"):
        run_deadline_calibration(
            model_id="main7b",
            runner=lambda _m, _s, _a: [100.0] * 1000,
            seed=101,
            attempted_requests=1100,
        )
    with pytest.raises(ValueError, match="completed_requests"):
        run_deadline_calibration(
            model_id="main7b",
            runner=lambda model_id, seed, attempted: {
                "stage": "DEADLINE-CAL",
                "model_id": model_id,
                "seed": seed,
                "attempted_requests": attempted,
                "completed_requests": 1001,
                "engine_total_ms": [100.0] * 1000,
            },
            seed=101,
            attempted_requests=1100,
        )
    # PilotRunEvidence with a request missing explicit boolean 'completed' fails closed
    with pytest.raises(ValueError, match="completed"):
        run_deadline_calibration(
            model_id="main7b",
            runner=lambda model_id, seed, _attempted: PilotRunEvidence(
                requests=tuple({"engine_total_ms": 100.0} for _ in range(1100)),
                elapsed_seconds=120.0,
                stage="DEADLINE-CAL",
                model_id=model_id,
                seed=seed,
            ),
            seed=101,
            attempted_requests=1100,
        )
    # Mapping with requests whose completed count mismatches completed_requests fails closed
    with pytest.raises(ValueError, match="completed count"):
        run_deadline_calibration(
            model_id="main7b",
            runner=lambda model_id, seed, attempted: {
                "stage": "DEADLINE-CAL",
                "model_id": model_id,
                "seed": seed,
                "attempted_requests": attempted,
                "completed_requests": 1000,
                "engine_total_ms": [100.0] * 1000,
                "requests": [{"completed": True, "engine_total_ms": 100.0} for _ in range(999)]
                + [{"completed": False} for _ in range(101)],
            },
            seed=101,
            attempted_requests=1100,
        )


def test_live_cap_probe_request_scaling_worker_sizing_and_override(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Validate _LiveCapProbe request scaling, test override, dynamic pool workers, and arrival spacing."""
    import concurrent.futures
    import time
    from typing import Any

    from paper1.backends.openai_stream import OpenAIStreamingBackend
    from paper1.nvidia_commands import _LiveCapProbe
    from paper1.records import RequestStatus
    from paper1.workload import RequestSpec

    captured_pool_workers: list[int] = []
    orig_tpe = concurrent.futures.ThreadPoolExecutor

    def _mock_tpe(*args: Any, **kwargs: Any) -> concurrent.futures.ThreadPoolExecutor:
        mw = kwargs.get("max_workers", args[0] if args else None)
        if mw is not None:
            captured_pool_workers.append(mw)
        return orig_tpe(*args, **kwargs)

    monkeypatch.setattr(concurrent.futures, "ThreadPoolExecutor", _mock_tpe)

    dispatched_requests: list[RequestSpec] = []

    class _MockBackend:
        def __init__(self, **kwargs: object) -> None:
            pass

        async def generate(self, spec: RequestSpec) -> Any:
            dispatched_requests.append(spec)
            now_ns = time.time_ns()

            class _MockRes:
                def __init__(self) -> None:
                    self.request_status = RequestStatus.COMPLETED
                    self.raw_metrics = {
                        "client_send_ns": now_ns,
                        "client_received_ns": now_ns + 10_000_000,
                        "api_queue_ms": 1.0,
                        "api_ttft_after_schedule_ms": 5.0,
                        "api_decode_ms": 4.0,
                        "frontend_e2e_wall_ms": 10.0,
                    }
                    self.client_send_ns = now_ns
                    self.client_received_ns = now_ns + 10_000_000
                    self.output_tokens_actual = 16
                    self.finish_reason = "stop"

            return _MockRes()

        def get_observed_response_id(self, req_id: str) -> str:
            return f"resp-{req_id}"

        @classmethod
        def from_generation_contract(cls, **kwargs: object) -> _MockBackend:
            return cls(**kwargs)

    monkeypatch.setattr(
        OpenAIStreamingBackend,
        "from_generation_contract",
        _MockBackend.from_generation_contract,
    )
    monkeypatch.setattr(
        "paper1.nvidia_commands._fetch_prometheus_metrics",
        lambda base_url, timeout_s=5.0: {
            "drained": True,
            "waiting": 0.0,
            "running": 0.0,
            "vllm:gpu_cache_usage_perc": 0.1,
        },
    )

    dummy_bundles = {
        "cap_cal": [
            {
                "prompt_text": f"Sample prompt for testing capacity probe {in_tok}x{out_tok}",
                "input_tokens": in_tok,
                "output_tokens_max": out_tok,
            }
            for in_tok, out_tok in ((64, 32), (256, 128), (1024, 256), (4096, 512))
        ]
    }

    # 1. Default Poisson arrival process (seed=101, rate_rps=5.0, window_s=1.0 -> 3 arrivals)
    dispatched_requests.clear()
    captured_pool_workers.clear()
    probe = _LiveCapProbe(
        model_name="main7b",
        base_url="http://127.0.0.1:8000/v1",
        runtime_cfg={
            "workload_bundles": dummy_bundles,
            "poisson_dispatch_duration_s": 1.0,
            "poisson_window_duration_s": 1.0,
            "poisson_telemetry_samples": 2,
            "poisson_drain_timeout_s": 1.0,
        },
    )
    obs = probe.run_poisson_probe(rate_rps=5.0)
    assert obs.attempted_requests == 3
    assert len(dispatched_requests) == 3
    # Open-loop dispatcher pool is sized to the campaign outstanding cap (default 512),
    # never to a small blocking pool that would turn the probe into a closed loop.
    assert captured_pool_workers[-1] == 512
    assert all(spec.generation_mode.value == "NATURAL_EOS" for spec in dispatched_requests)

    # 2. Low rate*duration is NOT clamped or rescaled; < 4 arrivals fails evaluate_probe_pass with INSUFFICIENT_PROBE_ARRIVALS
    dispatched_requests.clear()
    obs_low = probe.run_poisson_probe(rate_rps=0.01)
    assert obs_low.attempted_requests == 0
    assert len(dispatched_requests) == 0
    ev_low = evaluate_probe_pass(obs_low, window_seconds=1.0, subwindow_seconds=0.25)
    assert ev_low.passed is False
    assert "INSUFFICIENT_PROBE_ARRIVALS" in ev_low.reasons
    ev_three = evaluate_probe_pass(obs, window_seconds=1.0, subwindow_seconds=0.25)
    assert ev_three.passed is False
    assert "INSUFFICIENT_PROBE_ARRIVALS" in ev_three.reasons
    for n_arr in (0, 1, 2, 3):
        ev_n = evaluate_probe_pass(
            ProbeObservation(
                rate_rps=1.0,
                attempted_requests=n_arr,
                completed_requests=n_arr,
                model_or_server_errors=0,
                safety_cap_reached=False,
                dispatch_lag_p99_s=0.0,
                window_mean_q=(0.0, 0.0, 0.0, 0.0),
                resource_samples_count=120,
            )
        )
        assert ev_n.passed is False
        assert "INSUFFICIENT_PROBE_ARRIVALS" in ev_n.reasons
    ev_four = evaluate_probe_pass(
        ProbeObservation(
            rate_rps=1.0,
            attempted_requests=4,
            completed_requests=4,
            model_or_server_errors=0,
            safety_cap_reached=False,
            dispatch_lag_p99_s=0.0,
            window_mean_q=(0.0, 0.0, 0.0, 0.0),
            resource_samples_count=120,
        )
    )
    assert ev_four.passed is True
    assert ev_four.reasons == ()


    # 3. High rate keeps the outstanding-cap-sized pool (no rate-dependent shrinking)
    captured_pool_workers.clear()
    _ = probe.run_poisson_probe(rate_rps=25.0)
    assert captured_pool_workers[-1] == 512

    # 4. Explicit outstanding_cap override (campaign [limits].outstanding_cap)
    probe_custom_workers = _LiveCapProbe(
        model_name="main7b",
        base_url="http://127.0.0.1:8000/v1",
        runtime_cfg={
            "workload_bundles": dummy_bundles,
            "poisson_dispatch_duration_s": 0.1,
            "poisson_window_duration_s": 0.1,
            "poisson_telemetry_samples": 2,
            "poisson_drain_timeout_s": 1.0,
            "outstanding_cap": 64,
        },
    )
    captured_pool_workers.clear()
    _ = probe_custom_workers.run_poisson_probe(rate_rps=5.0)
    assert captured_pool_workers[-1] == 64

    # 5. Explicit test override: poisson_probe_requests
    probe_override = _LiveCapProbe(
        model_name="main7b",
        base_url="http://127.0.0.1:8000/v1",
        runtime_cfg={
            "workload_bundles": dummy_bundles,
            "poisson_probe_requests": 8,
            "poisson_dispatch_duration_s": 0.0,
            "poisson_window_duration_s": 0.1,
            "poisson_telemetry_samples": 2,
            "poisson_drain_timeout_s": 1.0,
        },
    )
    dispatched_requests.clear()
    obs_override = probe_override.run_poisson_probe(rate_rps=20.0)
    assert obs_override.attempted_requests == 8
    assert len(dispatched_requests) == 8

    # 6. Override below 4 is preserved without clamping and reported as INSUFFICIENT_PROBE_ARRIVALS
    probe_override_small = _LiveCapProbe(
        model_name="main7b",
        base_url="http://127.0.0.1:8000/v1",
        runtime_cfg={
            "workload_bundles": dummy_bundles,
            "poisson_probe_requests": 2,
            "poisson_dispatch_duration_s": 0.0,
            "poisson_window_duration_s": 1.0,
            "poisson_subwindow_seconds": 0.25,
            "poisson_telemetry_samples": 4,
            "poisson_drain_timeout_s": 1.0,
        },
    )
    dispatched_requests.clear()
    obs_override_small = probe_override_small.run_poisson_probe(rate_rps=20.0)
    assert obs_override_small.attempted_requests == 2
    assert len(dispatched_requests) == 2
    ev_small = evaluate_probe_pass(obs_override_small, window_seconds=1.0, subwindow_seconds=0.25)
    assert ev_small.passed is False
    assert "INSUFFICIENT_PROBE_ARRIVALS" in ev_small.reasons


def test_live_cap_probe_drain_polling_and_timeout(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Validate _LiveCapProbe drain polling loop retry behavior and timeout failure for both R0 and Poisson probes."""
    import time
    from typing import Any

    from paper1.backends.openai_stream import OpenAIStreamingBackend
    from paper1.nvidia_commands import _LiveCapProbe
    from paper1.records import RequestStatus
    from paper1.workload import RequestSpec

    class _MockBackend:
        def __init__(self, **kwargs: object) -> None:
            pass

        async def generate(self, spec: RequestSpec) -> Any:
            now_ns = time.time_ns()

            class _MockRes:
                def __init__(self) -> None:
                    self.request_status = RequestStatus.COMPLETED
                    self.raw_metrics = {
                        "client_send_ns": now_ns,
                        "client_received_ns": now_ns + 1_000_000,
                        "frontend_e2e_wall_ms": 1.0,
                    }
                    self.client_send_ns = now_ns
                    self.client_received_ns = now_ns + 1_000_000
                    self.output_tokens_actual = 16
                    self.finish_reason = "stop"

            return _MockRes()

        def get_observed_response_id(self, req_id: str) -> str:
            return f"resp-{req_id}"

        @classmethod
        def from_generation_contract(cls, **kwargs: object) -> _MockBackend:
            return cls(**kwargs)

    monkeypatch.setattr(
        OpenAIStreamingBackend,
        "from_generation_contract",
        _MockBackend.from_generation_contract,
    )

    dummy_bundles = {
        "cap_cal": [
            {
                "prompt_text": f"Sample prompt {in_tok}x{out_tok}",
                "input_tokens": in_tok,
                "output_tokens_max": out_tok,
            }
            for in_tok, out_tok in ((64, 32), (256, 128), (1024, 256), (4096, 512))
        ]
    }

    # Case A: Drain succeeds after 2 polling retries
    poll_calls = 0

    def _mock_metrics_eventual_drain(
        base_url: str, timeout_s: float = 5.0
    ) -> dict[str, Any]:
        nonlocal poll_calls
        poll_calls += 1
        drained_status = poll_calls >= 3
        return {
            "drained": drained_status,
            "waiting": 0.0,
            "running": 0.0,
            "vllm:gpu_cache_usage_perc": 0.0,
        }

    monkeypatch.setattr(
        "paper1.nvidia_commands._fetch_prometheus_metrics",
        _mock_metrics_eventual_drain,
    )
    monkeypatch.setattr(time, "sleep", lambda _s: None)

    probe = _LiveCapProbe(
        model_name="main7b",
        base_url="http://127.0.0.1:8000/v1",
        runtime_cfg={
            "workload_bundles": dummy_bundles,
            "poisson_probe_requests": 4,
            "poisson_dispatch_duration_s": 0.0,
            "poisson_window_duration_s": 0.1,
            "poisson_telemetry_samples": 1,
            "poisson_drain_timeout_s": 2.0,
        },
    )
    obs = probe.run_poisson_probe(rate_rps=5.0)
    assert obs.attempted_requests == 4
    assert poll_calls >= 3

    # Case B: Poisson probe drain timeout raises ValueError
    monkeypatch.setattr(
        "paper1.nvidia_commands._fetch_prometheus_metrics",
        lambda base_url, timeout_s=5.0: {
            "drained": False,
            "waiting": 1.0,
            "running": 1.0,
        },
    )
    with pytest.raises(ValueError, match="server not drained after capacity probe"):
        probe.run_poisson_probe(rate_rps=5.0)

    # Case C: R0 probe drain timeout raises ValueError
    probe_r0 = _LiveCapProbe(
        model_name="main7b",
        base_url="http://127.0.0.1:8000/v1",
        runtime_cfg={
            "workload_bundles": dummy_bundles,
            "r0_max_requests": 2,
            "r0_warmup_s": 0.0,
            "r0_drain_timeout_s": 1.0,
        },
    )
    with pytest.raises(ValueError, match="server not drained after R0 probe"):
        probe_r0.measure_closed_loop_r0()


def test_stateful_poisson_capacity_search_ladder_and_bisection() -> None:
    """Validate capacity_search with stateful probe simulating queue overload, ladder bracket, and bisection."""

    class StatefulCapacityProbe:
        def __init__(self, capacity_limit_rps: float, r0: float) -> None:
            self.capacity_limit_rps = capacity_limit_rps
            self.r0 = r0
            self.probed_rates: list[float] = []

        def measure_closed_loop_r0(self) -> float:
            return self.r0

        def run_poisson_probe(self, rate_rps: float) -> ProbeObservation:
            self.probed_rates.append(rate_rps)
            if rate_rps <= self.capacity_limit_rps:
                return make_probe_obs(rate_rps)
            return make_probe_obs(
                rate_rps,
                attempted=1200,
                completed=800,
                window_mean_q=(1.0, 5.0, 15.0, 30.0),
            )

    cfg = CalibrationConfig(model_id="main7b", operator_cost_approved=True)

    # 1. Normal resolution: limit = 12.0, R0 = 10.0
    # Ladder: 5.0 (pass), 10.0 (pass), 15.0 (fail) -> bracket [10.0, 15.0]
    # Bisection: 12.5 (fail), 11.25 (pass), 11.875 (pass) -> result 11.875
    probe = StatefulCapacityProbe(capacity_limit_rps=12.0, r0=10.0)
    rep = capacity_search(probe, cfg)
    assert rep.status == "RESOLVED"
    assert rep.lambda_cap_hat is not None
    assert rep.lambda_cap_hat == pytest.approx(11.875, abs=1e-3)
    assert rep.bracket == (
        pytest.approx(11.875, abs=1e-3),
        pytest.approx(12.5, abs=1e-3),
    )
    assert rep.probe_count == 6
    assert probe.probed_rates == [5.0, 10.0, 15.0, 12.5, 11.25, 11.875]

    # 2. Ladder early failure: limit = 1.0, R0 = 10.0 -> rate 5.0 fails immediately
    probe_fail = StatefulCapacityProbe(capacity_limit_rps=1.0, r0=10.0)
    rep_fail = capacity_search(probe_fail, cfg)
    assert rep_fail.status == "CAPACITY_UNRESOLVED"
    assert rep_fail.lambda_cap_hat is None
    assert rep_fail.probe_count == 1

    # 3. Ladder underloading: limit = 100.0, R0 = 10.0 -> all 4 ladder rates pass
    probe_underload = StatefulCapacityProbe(capacity_limit_rps=100.0, r0=10.0)
    rep_underload = capacity_search(probe_underload, cfg)
    assert rep_underload.status == "CAPACITY_UNRESOLVED"
    assert rep_underload.lambda_cap_hat is None
    assert rep_underload.probe_count == 4


def test_load_open_loop_skeletons_from_workload_and_records(
    tmp_path: Path,
) -> None:
    """Validate load_open_loop_skeletons_from_workload extracts 36 runs with SHA-256 digests and integrates with freeze."""
    import shutil
    from pathlib import Path

    from paper1.nvidia_calibration import (
        CapacityReport,
        load_open_loop_skeletons_from_workload,
    )
    from paper1.nvidia_evidence import canonical_sha256, capacity_report_payload

    repo_root = Path(__file__).resolve().parents[1]
    skel_source = (
        repo_root
        / "environment"
        / "nvidia"
        / "release-assets-v1"
        / "workloads"
        / "measurement-open-skeleton.jsonl"
    )
    assert skel_source.is_file(), f"Workload skeleton source missing at {skel_source}"

    # Setup campaign directory structure
    campaign_dir = tmp_path / "campaign_test"
    workloads_dir = campaign_dir / "workload" / "workloads"
    workloads_dir.mkdir(parents=True)
    shutil.copy2(skel_source, workloads_dir / "measurement-open-skeleton.jsonl")

    # 1. Load as records
    skeletons_records = load_open_loop_skeletons_from_workload(
        campaign_dir, as_records=True
    )
    assert len(skeletons_records) == 36
    assert isinstance(skeletons_records[0], SkeletonSchedule)
    main7b_count = sum(1 for s in skeletons_records if s.model_id == "main7b")
    ext3b_count = sum(1 for s in skeletons_records if s.model_id == "external3b")
    assert main7b_count == 30
    assert ext3b_count == 6

    # Verify SHA-256 digest integrity
    for skel in skeletons_records:
        assert len(skel.skeleton_sha256) == 64
        assert len(skel.unit_arrival_offsets_s) in (2200, 11000)
        for i in range(len(skel.unit_arrival_offsets_s) - 1):
            assert skel.unit_arrival_offsets_s[i] <= skel.unit_arrival_offsets_s[i + 1]

    # 2. Load as dictionaries
    skeletons_dicts = load_open_loop_skeletons_from_workload(
        campaign_dir, as_records=False
    )
    assert len(skeletons_dicts) == 36
    assert isinstance(skeletons_dicts[0], dict)
    for d in skeletons_dicts:
        payload = {k: v for k, v in d.items() if k != "skeleton_sha256"}
        expected_sha = canonical_sha256(payload)
        assert d["skeleton_sha256"] == expected_sha

    # 3. Test freeze_rates_and_deadlines with the loaded skeletons
    def _make_valid_cap(
        m_id: str, r0: float, cap_hat: float, br: tuple[float, float]
    ) -> CapacityReport:
        prov = CapacityReport(
            model_id=m_id,
            status="RESOLVED",
            initial_r0=r0,
            lambda_cap_hat=cap_hat,
            bracket=br,
            probe_count=6,
            probes=(),
            evidence_sha256="",
        )
        digest = canonical_sha256(capacity_report_payload(prov))
        return replace(prov, evidence_sha256=digest)

    cap_7b = _make_valid_cap("main7b", 10.0, 11.5, (11.0, 12.0))
    cap_3b = _make_valid_cap("external3b", 16.0, 18.0, (17.0, 19.0))
    deadlines = {
        "main7b": DeadlineCalibrationRun(
            model_id="main7b",
            stage="DEADLINE-CAL",
            seed=101,
            attempted_requests=1100,
            completed_requests=1100,
            engine_total_ms=tuple([200.0 + (i % 50) for i in range(1100)]),
            source_sha256="d" * 64,
        ),
        "external3b": DeadlineCalibrationRun(
            model_id="external3b",
            stage="DEADLINE-CAL",
            seed=101,
            attempted_requests=1100,
            completed_requests=1100,
            engine_total_ms=tuple([150.0 + (i % 50) for i in range(1100)]),
            source_sha256="e" * 64,
        ),
    }

    freeze_res = freeze_rates_and_deadlines(
        capacities={"main7b": cap_7b, "external3b": cap_3b},
        deadline_calibrations=deadlines,
        skeletons=skeletons_records,
        operator_cost_approved=True,
    )
    assert len(freeze_res.concrete_schedules) == 36
    for c_sched in freeze_res.concrete_schedules.values():
        assert c_sched.actual_lambda > 0.0
        assert len(c_sched.arrival_offsets_s) in (2200, 11000)


def test_estimate_cmd_auto_materializes_skeletons(tmp_path: Path) -> None:
    """Validate automatic materialization of qualification/skeletons.json and manifest/skeletons.json."""
    import json
    import shutil
    from pathlib import Path

    from paper1.nvidia_calibration import load_open_loop_skeletons_from_workload

    repo_root = Path(__file__).resolve().parents[1]
    skel_source = (
        repo_root
        / "environment"
        / "nvidia"
        / "release-assets-v1"
        / "workloads"
        / "measurement-open-skeleton.jsonl"
    )

    campaign_dir = tmp_path / "campaign_auto_mat"
    workloads_dir = campaign_dir / "workload" / "workloads"
    workloads_dir.mkdir(parents=True)
    shutil.copy2(skel_source, workloads_dir / "measurement-open-skeleton.jsonl")

    qual_skel_file = campaign_dir / "qualification" / "skeletons.json"
    man_skel_file = campaign_dir / "manifest" / "skeletons.json"
    assert not qual_skel_file.exists()
    assert not man_skel_file.exists()

    records = load_open_loop_skeletons_from_workload(campaign_dir, as_records=True)
    assert len(records) == 36

    # Both qualification/skeletons.json and manifest/skeletons.json should be materialized
    assert qual_skel_file.is_file(), "qualification/skeletons.json must be materialized"
    assert man_skel_file.is_file(), "manifest/skeletons.json must be materialized"

    qual_data = json.loads(qual_skel_file.read_text(encoding="utf-8"))
    man_data = json.loads(man_skel_file.read_text(encoding="utf-8"))
    assert len(qual_data) == 36
    assert len(man_data) == 36
    assert qual_data == man_data
