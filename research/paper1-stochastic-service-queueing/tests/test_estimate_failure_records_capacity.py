"""A failed estimate records the capacity numbers (decision of 2026-11-21, Category A).

T3 stage 3 found an estimate that refused with CAPACITY_UNRESOLVED and left nothing on disk. Now
``qualification/estimate-failure.json`` carries the unresolved model's capacity report, with R0 and
every probe evaluation (observation and reasons), plus the models that resolved before it. A later
successful estimate renames the record. Diagnostic only: the verdict is unchanged.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
from pathlib import Path
from unittest.mock import patch

from paper1.nvidia_calibration import DeadlineCalibrationRun, ProbeObservation
from paper1.nvidia_commands import ESTIMATE_FAILURE_NAME, _run_estimate_cmd
from tests.operator_workflow_fixtures import PREPARE_INPUTS_SCRIPT, OperatorWorkflowFixture
from tests.test_nvidia_commands import MockSingleGpuLifecycleHarness


def _strict(text: str):
    def refuse(token: str):
        raise ValueError(f"non-JSON constant {token}")

    return json.loads(text, parse_constant=refuse)


def _obs(rate: float, *, ok: bool, lag: float = 0.001, last_q: float = 30.0) -> ProbeObservation:
    return ProbeObservation(
        rate_rps=rate, attempted_requests=1200, completed_requests=1200 if ok else 900, model_or_server_errors=0,
        safety_cap_reached=False, dispatch_lag_p99_s=lag,
        window_mean_q=(1.0, 1.1, 1.2, 1.2) if ok else (2.0, 8.0, 15.0, last_q), resource_samples_count=120,
    )


class _Runner:
    def __init__(self, *, resolves: bool, explode: bool = False) -> None:
        self.resolves, self.explode = resolves, explode
        self.base_url = "http://127.0.0.1:8000/v1"
        self.last_r0_evidence = {"r0_rps": 10.0, "window_s": 120.0}

    def set_base_url(self, url: str) -> None:
        self.base_url = url

    def measure_closed_loop_r0(self) -> float:
        if self.explode:
            raise ValueError("probe server vanished")
        return 10.0

    def run_poisson_probe(self, rate_rps: float) -> ProbeObservation:
        if self.resolves:
            return _obs(rate_rps, ok=rate_rps <= 12.5)
        return _obs(rate_rps, ok=False, lag=0.0062, last_q=float("nan"))


def _deadline(model: str, sha: str) -> DeadlineCalibrationRun:
    return DeadlineCalibrationRun(model_id=model, stage="DEADLINE-CAL", seed=101, attempted_requests=10,
                                  completed_requests=10, engine_total_ms=(10.0, 20.0), source_sha256=sha)


def _estimate(fix: OperatorWorkflowFixture, runners: dict, tag: str) -> int:
    spec = importlib.util.spec_from_file_location("prepare_operator_inputs", PREPARE_INPUTS_SCRIPT)
    helper = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(helper)
    if not (fix.campaign / "qualification" / "qualification-report.json").is_file():
        qual_prep = fix.run_input_script("stage", scope="qualify")
        helper.install_active_stage_manifest(fix.campaign, campaign_id=fix.campaign_id, stage_scope="qualify",
                                             candidate_stage_manifest=qual_prep / "stage-manifest.json")
        fix.seed_qualification_and_calibration()
        est_prep = fix.run_input_script("stage", scope="estimate")
        helper.install_active_stage_manifest(fix.campaign, campaign_id=fix.campaign_id, stage_scope="estimate",
                                             candidate_stage_manifest=est_prep / "stage-manifest.json")
        payload = json.loads((est_prep / "authorization.request.json").read_text(encoding="utf-8"))
        payload["schema_version"] = "paper1-nvidia-authorization-v1"
        payload["request_status"] = "HUMAN_APPROVED_OFFLINE_FIXTURE"
        payload["evidence_kind"] = "OFFLINE_FIXTURE"
        (fix.tmp_path / "est-auth.json").write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    args = argparse.Namespace(campaign=fix.campaign_id, root=str(fix.root), authorization=fix.tmp_path / "est-auth.json")
    hooks = {
        "capacity_runners": runners,
        "deadline_calibrations": {m: _deadline(m, fix.source_sha256) for m in ("main7b", "external3b")},
        "lifecycle_manager": MockSingleGpuLifecycleHarness(port=8000),
        "skeletons": [{"run_id": f"r-{tag}", "model_id": "main7b", "stage": "S1", "rho_nominal": 0.5,
                       "unit_arrival_offsets_s": [0.1, 0.2], "skeleton_sha256": "a" * 64}],
    }
    with patch("paper1.nvidia_commands._check_http_health", return_value=True):
        return _run_estimate_cmd(args, runtime_hooks=hooks)


def test_an_unresolved_capacity_search_leaves_its_numbers_and_a_later_success_retires_them(tmp_path: Path, capsys) -> None:
    fix = OperatorWorkflowFixture(tmp_path)
    rc = _estimate(fix, {"main7b": _Runner(resolves=True), "external3b": _Runner(resolves=False)}, "a")
    assert rc == 2
    record = fix.campaign / "qualification" / ESTIMATE_FAILURE_NAME
    body = _strict(record.read_text(encoding="utf-8"))
    assert body["reason"] == "CAPACITY_UNRESOLVED" and body["model_id"] == "external3b"
    cap = body["capacity_report"]
    assert cap["status"] == "CAPACITY_UNRESOLVED" and cap["initial_r0_rps"] == 10.0 and cap["probe_count"] == 1
    probe = cap["probes"][0]
    assert probe["passed"] is False and "NONFINITE_METRIC" in probe["reasons"]
    assert probe["observation"]["dispatch_lag_p99_s"] == 0.0062
    assert probe["observation"]["window_mean_q"][3] is None  # non-finite -> null, the file stays JSON
    assert body["r0_evidence"] == {"r0_rps": 10.0, "window_s": 120.0}
    assert set(body["completed_models"]["capacities"]) == {"main7b"}
    assert set(body["completed_models"]["deadline_calibrations"]) == {"main7b"}
    err = capsys.readouterr().err
    assert "estimate capacity search:" in err and "external3b: capacity CAPACITY_UNRESOLVED, r0 10.0 rps" in err
    assert "estimate refused: CAP_REP_STATUS_RESOLVED" in err

    rc = _estimate(fix, {"main7b": _Runner(resolves=True), "external3b": _Runner(resolves=True)}, "b")
    assert rc == 0
    assert not record.exists()
    assert (record.parent / "estimate-failure.superseded-1.json").is_file()


def test_an_exception_during_estimate_is_recorded_with_its_reason(tmp_path: Path, capsys) -> None:
    fix = OperatorWorkflowFixture(tmp_path)
    rc = _estimate(fix, {"main7b": _Runner(resolves=True, explode=True), "external3b": _Runner(resolves=True)}, "c")
    assert rc == 2
    body = _strict((fix.campaign / "qualification" / ESTIMATE_FAILURE_NAME).read_text(encoding="utf-8"))
    assert body["reason"] == "ESTIMATE_EXCEPTION_ValueError" and body["detail"] == "probe server vanished"
    assert body["completed_models"] == {"capacities": {}, "deadline_calibrations": {}}
    assert "estimate failed: ValueError" in capsys.readouterr().err


class _NaNOnFailRunner(_Runner):
    """Resolves; every failing probe carries a non-finite queue value (as a probe with 0 completions can)."""

    def run_poisson_probe(self, rate_rps: float) -> ProbeObservation:
        if rate_rps <= 12.5:
            return _obs(rate_rps, ok=True)
        return _obs(rate_rps, ok=False, last_q=float("nan"))


def test_a_resolved_search_with_a_nonfinite_failing_probe_does_not_crash(tmp_path: Path) -> None:
    """Decision of 2026-11-21: the digest used to refuse NaN, so a RESOLVED search whose failing probe
    had a non-finite value crashed estimate. Now the value is null and listed in nonfinite_fields."""
    from paper1.nvidia_calibration import capacity_report_from_dict
    from paper1.nvidia_evidence import canonical_sha256, capacity_report_payload

    fix = OperatorWorkflowFixture(tmp_path)
    rc = _estimate(fix, {"main7b": _NaNOnFailRunner(resolves=True), "external3b": _Runner(resolves=True)}, "n")
    assert rc == 0
    assert not (fix.campaign / "qualification" / ESTIMATE_FAILURE_NAME).exists()
    raw = (fix.campaign / "qualification" / "capacity-main7b.json").read_text(encoding="utf-8")
    payload = _strict(raw)
    assert payload["status"] == "RESOLVED" and payload["nonfinite_fields"]
    failing = [p for p in payload["probes"] if not p["passed"]]
    assert failing and all("NONFINITE_METRIC" in p["reasons"] for p in failing)
    assert all(p["queue_slope_per_s"] is None and p["observation"]["window_mean_q"][3] is None for p in failing)
    report = capacity_report_from_dict(payload)  # verifies the digest on the round trip
    assert canonical_sha256(capacity_report_payload(report)) == payload["evidence_sha256"]
    # a report with only finite values has no nonfinite_fields key (its digest is unchanged)
    assert "nonfinite_fields" not in _strict((fix.campaign / "qualification" / "capacity-external3b.json").read_text())
