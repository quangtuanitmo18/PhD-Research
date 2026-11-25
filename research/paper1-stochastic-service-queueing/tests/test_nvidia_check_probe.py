"""Check probe and the X1 stop rule (signed uniform-cap amendment B2 / X1, 2026-11-25).

After a RESOLVED closed-loop mu_hat(16) qualification, ``estimate`` runs one Poisson probe at
0.80 x lambda_cap_hat with a 480 s window and 120 s sub-windows. The probe is recorded in
``capacity-<model>.json.probes`` (the digest still verifies). A fail is always recorded. It stops
the stage only on a completion ratio below 0.99, any timeout or other model/server error, or the
outstanding cap reached (``CHECK_PROBE_HARD_OVERLOAD``: evidence written, no DEADLINE-CAL, no
``estimate.json``, non-zero exit). A slope-only or drift-only fail is printed as
``CHECK_PROBE_FAIL_RECORDED: <reasons>`` and estimate continues. The probe never refuses the
qualification by itself: the capacity status stays RESOLVED.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from paper1 import nvidia_calibration as cal
from paper1 import nvidia_commands as cmds
from paper1.backends.base import BackendResult
from paper1.nvidia_calibration import ProbeEvaluation, ProbeObservation, capacity_report_from_dict
from paper1.records import RequestStatus
from tests.test_nvidia_capacity_closed_loop import (
    _capacity,
    _PoolRunner,
    _run_estimate,
    _seat,
    _SyntheticRunner,
)
from tests.test_nvidia_v4_freeze_estimate_e2e import SKEL_7B

HARD = ("COMPLETION_RATIO_BELOW_099", "MODEL_OR_SERVER_ERROR", "SAFETY_CAP_REACHED")


def _obs(rate: float = 2.0, **overrides: Any) -> ProbeObservation:
    fields: dict[str, Any] = {
        "rate_rps": rate, "attempted_requests": 960, "completed_requests": 960, "model_or_server_errors": 0,
        "safety_cap_reached": False, "dispatch_lag_p99_s": 0.0, "window_mean_q": (0.0, 0.0, 0.0, 0.0),
        "resource_samples_count": 480,
    }
    fields.update(overrides)
    return ProbeObservation(**fields)


def _evaluation(reasons: tuple[str, ...], obs: ProbeObservation | None = None) -> ProbeEvaluation:
    obs = obs or _obs()
    return ProbeEvaluation(rate_rps=obs.rate_rps, passed=not reasons, completion_ratio=1.0,
                           queue_slope_per_s=0.0, reasons=reasons, observation=obs)


# ---- the outcome rule ------------------------------------------------------------------------


def test_check_probe_constants() -> None:
    assert cal.CHECK_PROBE_RATE_FRACTION == 0.80
    assert cal.CHECK_PROBE_WINDOW_S == 480.0
    assert cal.CHECK_PROBE_SUBWINDOW_S == 120.0
    assert frozenset(HARD) == cal.HARD_OVERLOAD_REASONS


@pytest.mark.parametrize(
    ("reasons", "outcome"),
    [
        *[((reason,), "HARD_OVERLOAD") for reason in HARD],
        (("QUEUE_SLOPE_EXCEEDED",), "FAIL_RECORDED"),
        (("QUEUE_DRIFT_EXCEEDED",), "FAIL_RECORDED"),
        (("QUEUE_SLOPE_EXCEEDED", "QUEUE_DRIFT_EXCEEDED"), "FAIL_RECORDED"),
        *[(("QUEUE_SLOPE_EXCEEDED", reason), "HARD_OVERLOAD") for reason in HARD],
        ((), "PASS"),
    ],
)
def test_check_probe_outcome(reasons: tuple[str, ...], outcome: str) -> None:
    assert cal.check_probe_outcome(_evaluation(reasons)) == outcome


@pytest.mark.parametrize(
    "obs_overrides",
    [{"model_or_server_errors": 1, "completed_requests": 959}, {"safety_cap_reached": True},
     {"completed_requests": 900}],
)
def test_a_nonfinite_probe_still_stops_on_the_hard_observation(obs_overrides: dict[str, Any]) -> None:
    """evaluate_probe_pass returns early on NONFINITE_METRIC, before the completion, error and cap
    checks. The X1 rule reads them from the observation as well, so such a probe cannot hide a
    timeout or the outstanding cap behind a missing telemetry sub-window."""
    obs = _obs(**obs_overrides, window_mean_q=(0.0, float("nan"), 0.0, 0.0))
    ev = cal.evaluate_check_probe(obs)
    assert ev.reasons == ("NONFINITE_METRIC",)
    assert cal.check_probe_outcome(ev) == "HARD_OVERLOAD"
    assert cal.check_probe_hard_reasons(ev)


def test_check_probe_is_judged_on_480_s_and_120_s_subwindows() -> None:
    rate = 2.0
    # resource samples: int(480) are needed
    assert "INSUFFICIENT_RESOURCE_SAMPLES" in cal.evaluate_check_probe(_obs(rate, resource_samples_count=479)).reasons
    assert cal.evaluate_check_probe(_obs(rate, resource_samples_count=480)).passed
    # slope over 120 s sub-windows: a / 120 against 0.01 x rate (with 30 s sub-windows a = 0.009
    # x rate x 120 would fail, at 0.036 x rate)
    a_pass, a_fail = 0.009 * rate * 120.0, 0.011 * rate * 120.0
    assert cal.evaluate_check_probe(_obs(rate, window_mean_q=(0.0, a_pass, 2 * a_pass, 3 * a_pass))).passed
    slope_fail = cal.evaluate_check_probe(_obs(rate, window_mean_q=(0.0, a_fail, 2 * a_fail, 3 * a_fail)))
    assert slope_fail.reasons == ("QUEUE_SLOPE_EXCEEDED",)
    assert cal.check_probe_outcome(slope_fail) == "FAIL_RECORDED"


# ---- the v4 second source ----------------------------------------------------------------------


def test_v4_second_source_window_is_480_120() -> None:
    values = cmds.second_source_values()
    assert values["poisson_window_duration_s"] == 480.0
    assert values["poisson_window_seconds"] == 480.0
    assert values["poisson_subwindow_seconds"] == 120.0
    assert values["poisson_dispatch_duration_s"] == 480.0
    assert values["poisson_telemetry_samples"] == 480
    # v1-v3: the CAP-CAL probe keeps 120 s / 30 s
    assert cal.CalibrationConfig(model_id="m").window_seconds == 120.0
    assert cal.CalibrationConfig(model_id="m").subwindow_seconds == 30.0
    legacy = cmds._LiveCapProbe("main7b", "http://127.0.0.1:1/v1")
    assert (legacy.poisson_window_s, legacy.poisson_subwindow_s) == (120.0, 30.0)
    # v4 (label-free CAP-CAL pool): the probe built for estimate is the check probe
    built = cmds._build_production_estimate_probes({}, None, models=("main7b",), label_free_campaign_id="c")
    assert built is not None
    probe = built[0]["main7b"]
    assert (probe.poisson_window_s, probe.poisson_subwindow_s) == (480.0, 120.0)


# ---- estimate ----------------------------------------------------------------------------------


class _ScriptedProbeRunner(_PoolRunner):
    """The label-free pool plus a check probe whose observation is scripted from the rate."""

    def __init__(self, make_obs: Any) -> None:
        super().__init__()
        self.make_obs = make_obs
        self.rates: list[float] = []

    def run_poisson_probe(self, rate_rps: float) -> ProbeObservation:
        self.rates.append(rate_rps)
        return self.make_obs(rate_rps)


def test_estimate_continues_on_slope_only_fail(tmp_path: Path, capsys) -> None:
    def rising_queue(rate: float) -> ProbeObservation:
        a = 0.02 * rate * 120.0  # slope 0.02 x rate > 0.01 x rate; drift 3a < 0.02 x rate x 480
        return _obs(rate, attempted_requests=int(rate * 480), completed_requests=int(rate * 480),
                    window_mean_q=(0.0, a, 2 * a, 3 * a))

    seeded, campaign_dir, toml, auth = _seat(tmp_path)
    runner = _ScriptedProbeRunner(rising_queue)
    code = _run_estimate(seeded, campaign_dir, toml, auth, capacity_runners={"main7b": runner},
                         capacity_qualification_runner=_SyntheticRunner(service_ms={1: 50.0, 2: 50.5}, attempts=2400))
    assert code == 0
    cap = _capacity(campaign_dir)
    assert cap["status"] == "RESOLVED"  # X1: the probe never refuses the qualification by itself
    assert runner.rates == [pytest.approx(0.80 * cap["lambda_cap_hat_rps"])]
    assert cap["probe_count"] == 1 and len(cap["probes"]) == 1
    probe = cap["probes"][0]
    assert probe["passed"] is False and probe["reasons"] == ["QUEUE_SLOPE_EXCEEDED"]
    assert probe["rate_rps"] == pytest.approx(0.80 * cap["lambda_cap_hat_rps"])
    report = capacity_report_from_dict(cap)  # the digest covers the probe
    assert report.probes[0].reasons == ("QUEUE_SLOPE_EXCEEDED",)
    assert "CHECK_PROBE_FAIL_RECORDED: QUEUE_SLOPE_EXCEEDED" in capsys.readouterr().err
    assert (campaign_dir / "qualification" / "deadline-cal-main7b.json").is_file()
    estimate = json.loads((campaign_dir / "estimate.json").read_text(encoding="utf-8"))
    assert estimate["capacities"]["main7b"]["probes"] == cap["probes"]
    # freeze accepts a RESOLVED v3 file with a FAIL_RECORDED probe
    manifest = seeded.candidate(campaign_dir, toml, SKEL_7B)
    assert manifest["capacity_evidence"]["main7b"]["probes"] == cap["probes"]
    assert seeded.freeze(campaign_dir, toml, SKEL_7B, str(manifest["manifest_sha256"]), "v3") == 0


class _TimeoutOnceBackend:
    """Completes every request at once, except one, which times out."""

    def __init__(self, timeout_index: int) -> None:
        self.timeout_index = timeout_index
        self.calls = 0

    async def generate(self, spec: Any) -> BackendResult:
        self.calls += 1
        index = int(str(spec.request_id).rsplit("-", 1)[1])
        timed_out = index == self.timeout_index
        return BackendResult(
            request_id=str(spec.request_id), content="" if timed_out else "tok!", input_tokens=48,
            output_tokens_actual=0 if timed_out else 8, raw_metrics={}, client_send_ns=1, client_first_token_ns=None
            if timed_out else 2, client_received_ns=3, finish_reason=None if timed_out else "stop",
            request_status=RequestStatus.TIMED_OUT if timed_out else RequestStatus.COMPLETED,
            raw_usage={},
        )


class _LiveProbeOnPool(cmds._LiveCapProbe):
    """The production probe (``run_poisson_probe``) with the fixture pool and a fake engine."""

    def __init__(self, backend: _TimeoutOnceBackend) -> None:
        super().__init__(
            "main7b", "http://127.0.0.1:1/v1",
            runtime_cfg={"poisson_dispatch_duration_s": 0.0, "request_timeout_s": 300.0, "outstanding_cap": 512},
            poisson_window_s=cal.CHECK_PROBE_WINDOW_S, poisson_subwindow_s=cal.CHECK_PROBE_SUBWINDOW_S,
        )
        self.fake_backend = backend

    def prompt_pool(self) -> tuple[dict[str, Any], ...]:
        return _PoolRunner().prompt_pool()

    def _backend(self, seed: int) -> Any:
        return self.fake_backend


class _DeadlineRecorder:
    """A DEADLINE-CAL runner that records whether it ran (the seeded fixture's deadline-cal file is
    removed first, so its absence afterwards also shows that none was written)."""

    def __init__(self, campaign_dir: Path) -> None:
        (campaign_dir / "qualification" / "deadline-cal-main7b.json").unlink(missing_ok=True)
        self.calls: list[Any] = []

    def __call__(self, *args: Any) -> Any:
        self.calls.append(args)
        raise AssertionError("DEADLINE-CAL must not run after CHECK_PROBE_HARD_OVERLOAD")


def test_estimate_stops_on_timeout_in_probe(tmp_path: Path, monkeypatch, capsys) -> None:
    """One timed-out request of about 120 (completion ratio still above 0.99) is a model/server
    error: the stage stops with CHECK_PROBE_HARD_OVERLOAD after writing the evidence."""
    monkeypatch.setattr(cmds, "_fetch_prometheus_metrics",
                        lambda _url: {"drained": True, "waiting": 0.0, "running": 0.0})
    seeded, campaign_dir, toml, auth = _seat(tmp_path, rt_cfg={
        "capacity_qualification_replicates": 1, "capacity_qualification_completions": 1600,
    })
    deadline = _DeadlineRecorder(campaign_dir)
    backend = _TimeoutOnceBackend(timeout_index=3)
    runner = _LiveProbeOnPool(backend)
    # 50 s service: lambda_cap is about 0.32 rps, so the 480 s probe sends about 120 requests
    code = _run_estimate(seeded, campaign_dir, toml, auth, capacity_runners={"main7b": runner},
                         capacity_qualification_runner=_SyntheticRunner(service_ms={1: 50_000.0}, attempts=2400),
                         deadline_calibrations={}, deadline_runner=deadline)
    assert code != 0
    err = capsys.readouterr().err
    assert "CHECK_PROBE_HARD_OVERLOAD" in err and "MODEL_OR_SERVER_ERROR" in err
    cap = _capacity(campaign_dir)
    assert cap["status"] == "RESOLVED"  # X1: recorded, never a refused qualification
    assert cap["probe_count"] == 1
    probe = cap["probes"][0]
    obs = probe["observation"]
    assert backend.calls == obs["attempted_requests"] and obs["attempted_requests"] >= 100
    assert obs["model_or_server_errors"] == 1 and obs["completed_requests"] == obs["attempted_requests"] - 1
    assert probe["completion_ratio"] >= 0.99
    assert probe["reasons"] == ["MODEL_OR_SERVER_ERROR"]
    assert obs["resource_samples_count"] == 480
    assert probe["rate_rps"] == pytest.approx(0.80 * cap["lambda_cap_hat_rps"])
    capacity_report_from_dict(cap)  # the digest verifies with the probe
    failure = json.loads((campaign_dir / "qualification" / "estimate-failure.json").read_text(encoding="utf-8"))
    assert failure["reason"] == "CHECK_PROBE_HARD_OVERLOAD" and failure["model_id"] == "main7b"
    assert failure["capacity_report"]["probes"][0]["reasons"] == ["MODEL_OR_SERVER_ERROR"]
    assert not (campaign_dir / "estimate.json").exists()
    assert deadline.calls == []
    assert not (campaign_dir / "qualification" / "deadline-cal-main7b.json").exists()


@pytest.mark.parametrize(
    "obs_overrides",
    [{"completed_requests": 900}, {"safety_cap_reached": True}],
)
def test_estimate_stops_on_the_other_hard_reasons(tmp_path: Path, capsys, obs_overrides: dict[str, Any]) -> None:
    seeded, campaign_dir, toml, auth = _seat(tmp_path)
    deadline = _DeadlineRecorder(campaign_dir)
    runner = _ScriptedProbeRunner(lambda rate: _obs(rate, **obs_overrides))
    code = _run_estimate(seeded, campaign_dir, toml, auth, capacity_runners={"main7b": runner},
                         capacity_qualification_runner=_SyntheticRunner(service_ms={1: 50.0, 2: 50.5}, attempts=2400),
                         deadline_calibrations={}, deadline_runner=deadline)
    assert code != 0
    assert "CHECK_PROBE_HARD_OVERLOAD" in capsys.readouterr().err
    cap = _capacity(campaign_dir)
    assert cap["status"] == "RESOLVED" and cap["probe_count"] == 1
    assert not (campaign_dir / "estimate.json").exists()
    assert deadline.calls == []
    assert not (campaign_dir / "qualification" / "deadline-cal-main7b.json").exists()


def test_disagreeing_replicates_run_no_check_probe(tmp_path: Path) -> None:
    """Controller ruling P13: on CAPACITY_REPLICATES_DISAGREE estimate stops before any probe."""
    seeded, campaign_dir, toml, auth = _seat(tmp_path)
    runner = _ScriptedProbeRunner(lambda rate: _obs(rate))
    code = _run_estimate(seeded, campaign_dir, toml, auth, capacity_runners={"main7b": runner},
                         capacity_qualification_runner=_SyntheticRunner(service_ms={1: 50.0, 2: 60.0}, attempts=2400))
    assert code == 2
    assert runner.rates == []
    cap = _capacity(campaign_dir)
    assert cap["status"] == "CAPACITY_REPLICATES_DISAGREE" and cap["probes"] == []


# ---- fix round 1 ---------------------------------------------------------------------------------


def test_the_hard_thresholds_are_shared_with_the_pass_rule() -> None:
    """Minor review item: evaluate_probe_pass and the X1 rule use one set of hard checks."""
    for completed, hard in ((990, False), (989, True)):
        obs = _obs(attempted_requests=1000, completed_requests=completed)
        in_pass_rule = "COMPLETION_RATIO_BELOW_099" in cal.evaluate_check_probe(obs).reasons
        assert in_pass_rule is hard
        assert ("COMPLETION_RATIO_BELOW_099" in cal.check_probe_hard_reasons(cal.evaluate_check_probe(obs))) is hard
    assert cal.PROBE_COMPLETION_RATIO_FLOOR == 0.99


def test_an_exception_evaluation_is_a_hard_overload() -> None:
    ev = cal.check_probe_exception_evaluation(2.0, RuntimeError("boom"))
    assert ev.reasons[0] == "CHECK_PROBE_EXCEPTION: RuntimeError" and ev.passed is False
    assert ev.observation.attempted_requests == 0
    assert cal.check_probe_outcome(ev) == "HARD_OVERLOAD"
    assert cal.check_probe_hard_reasons(ev)[0] == "CHECK_PROBE_EXCEPTION: RuntimeError"
    clean = cal.check_probe_exception_evaluation(2.0, ValueError("x"), _obs())
    assert clean.reasons == ("CHECK_PROBE_EXCEPTION: ValueError",)  # the measured part was clean
    assert cal.check_probe_outcome(clean) == "HARD_OVERLOAD"


class _RaisingProbeRunner(_PoolRunner):
    def __init__(self) -> None:
        super().__init__()
        self.rates: list[float] = []

    def run_poisson_probe(self, rate_rps: float) -> ProbeObservation:
        self.rates.append(rate_rps)
        raise RuntimeError("client error before any observation")


def test_a_raising_check_probe_is_recorded_and_stops_the_stage(tmp_path: Path, capsys) -> None:
    """Ruling P19: an exception inside the check probe (here before any observation) is recorded
    with reason CHECK_PROBE_EXCEPTION: <type> and stops the stage as CHECK_PROBE_HARD_OVERLOAD."""
    seeded, campaign_dir, toml, auth = _seat(tmp_path)
    deadline = _DeadlineRecorder(campaign_dir)
    runner = _RaisingProbeRunner()
    code = _run_estimate(seeded, campaign_dir, toml, auth, capacity_runners={"main7b": runner},
                         capacity_qualification_runner=_SyntheticRunner(service_ms={1: 50.0, 2: 50.5}, attempts=2400),
                         deadline_calibrations={}, deadline_runner=deadline)
    assert code == 2 and len(runner.rates) == 1
    err = capsys.readouterr().err
    assert "CHECK_PROBE_HARD_OVERLOAD: CHECK_PROBE_EXCEPTION: RuntimeError" in err
    assert "client error before any observation" in err
    cap = _capacity(campaign_dir)
    assert cap["status"] == "RESOLVED" and cap["probe_count"] == 1
    probe = cap["probes"][0]
    assert probe["reasons"][0] == "CHECK_PROBE_EXCEPTION: RuntimeError" and probe["passed"] is False
    assert probe["observation"]["attempted_requests"] == 0
    assert "probes[0].observation.dispatch_lag_p99_s" in cap["nonfinite_fields"]
    capacity_report_from_dict(cap)  # strict JSON, digest verifies
    failure = json.loads((campaign_dir / "qualification" / "estimate-failure.json").read_text(encoding="utf-8"))
    assert failure["reason"] == "CHECK_PROBE_HARD_OVERLOAD"
    assert failure["detail"].startswith("RuntimeError: client error")
    assert not (campaign_dir / "estimate.json").exists()
    assert deadline.calls == []
    assert not (campaign_dir / "qualification" / "deadline-cal-main7b.json").exists()


def test_a_probe_that_does_not_drain_is_recorded_with_its_observation(tmp_path: Path, monkeypatch, capsys) -> None:
    """Ruling P19 on the production probe: 'server not drained' is raised after the observation is
    built, so the record carries what was measured."""
    monkeypatch.setattr(cmds, "_fetch_prometheus_metrics",
                        lambda _url: {"drained": False, "waiting": 0.0, "running": 0.0})
    seeded, campaign_dir, toml, auth = _seat(tmp_path, rt_cfg={
        "capacity_qualification_replicates": 1, "capacity_qualification_completions": 1600,
    })
    deadline = _DeadlineRecorder(campaign_dir)
    backend = _TimeoutOnceBackend(timeout_index=-1)  # no timeout: only the drain fails
    runner = _LiveProbeOnPool(backend)
    runner._runtime_cfg["poisson_drain_timeout_s"] = 0.5  # one drain poll, no sleep
    code = _run_estimate(seeded, campaign_dir, toml, auth, capacity_runners={"main7b": runner},
                         capacity_qualification_runner=_SyntheticRunner(service_ms={1: 50_000.0}, attempts=2400),
                         deadline_calibrations={}, deadline_runner=deadline)
    assert code == 2
    assert "CHECK_PROBE_HARD_OVERLOAD: CHECK_PROBE_EXCEPTION: ValueError" in capsys.readouterr().err
    probe = _capacity(campaign_dir)["probes"][0]
    assert probe["reasons"] == ["CHECK_PROBE_EXCEPTION: ValueError"]
    obs = probe["observation"]
    assert obs["attempted_requests"] == backend.calls >= 100
    assert obs["completed_requests"] == obs["attempted_requests"] and obs["resource_samples_count"] == 480
    failure = json.loads((campaign_dir / "qualification" / "estimate-failure.json").read_text(encoding="utf-8"))
    assert "server not drained" in failure["detail"]
    assert not (campaign_dir / "estimate.json").exists() and deadline.calls == []


# ---- fix round 2 ---------------------------------------------------------------------------------


def _stop_signals() -> list[Any]:
    from paper1.nvidia_runtime import (
        BudgetExceededError,
        OwnershipError,
        ProcessStopError,
        UnconfirmedStopError,
    )

    return [ProcessStopError("process group survived SIGKILL"), OwnershipError("lock owner mismatch"),
            UnconfirmedStopError("unconfirmed stop"), BudgetExceededError("max_seconds exceeded")]


@pytest.mark.parametrize("signal_exc", _stop_signals(), ids=lambda e: type(e).__name__)
def test_a_stop_signal_inside_the_probe_propagates_and_is_not_a_probe_record(
    tmp_path: Path, capsys, signal_exc: Exception
) -> None:
    """Re-review: stop and ownership signals are not CHECK_PROBE_EXCEPTION. They reach estimate's
    outer handler (ESTIMATE_EXCEPTION_<type>) like from any other step; no probe is recorded."""

    class _Signalling(_PoolRunner):
        def run_poisson_probe(self, rate_rps: float) -> ProbeObservation:
            raise signal_exc

    seeded, campaign_dir, toml, auth = _seat(tmp_path)
    deadline = _DeadlineRecorder(campaign_dir)
    code = _run_estimate(seeded, campaign_dir, toml, auth, capacity_runners={"main7b": _Signalling()},
                         capacity_qualification_runner=_SyntheticRunner(service_ms={1: 50.0, 2: 50.5}, attempts=2400),
                         deadline_calibrations={}, deadline_runner=deadline)
    assert code == 2
    err = capsys.readouterr().err
    assert "CHECK_PROBE" not in err
    assert f"estimate failed: {type(signal_exc).__name__}" in err
    cap = _capacity(campaign_dir)
    assert cap["status"] == "RESOLVED" and cap["probes"] == [] and cap["probe_count"] == 0
    failure = json.loads((campaign_dir / "qualification" / "estimate-failure.json").read_text(encoding="utf-8"))
    assert failure["reason"] == f"ESTIMATE_EXCEPTION_{type(signal_exc).__name__}"
    assert not (campaign_dir / "estimate.json").exists() and deadline.calls == []
