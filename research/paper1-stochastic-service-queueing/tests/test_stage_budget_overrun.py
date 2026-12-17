"""Run-limits record L8 (signed 2026-11-25): stage budgets.

- L8.2: ``qualify`` checks its budget at the top of every measurement, not only at the stage start
  and end. A cap reached mid-stage stops the stage, and no result is written (the work did not finish).
- L8.3: a stage that finished its work and is found over its cap only at the final check keeps its
  result. The result carries ``budget_overrun``, the command exits 0 and prints
  ``BUDGET_OVERRUN_KEPT``, and ``budget-usage.json`` records the overrun under its authorization.
- L8.4: a stage stopped by a signal is billed at its elapsed time (rental 1, authorization
  ``3cf2a43c…``: 3767 s recorded at 0.0006 USD).
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import signal
import time
from pathlib import Path
from typing import Any
from unittest.mock import patch

from paper1 import nvidia_commands as cmds
from paper1.nvidia_qualification import make_overhead_fixture
from tests.v4_installed_vllm_fixture import FIXTURE_HOURLY_RATE_USD

QUALIFY_MEASUREMENTS = 144  # 2 models x 2 regimes x 12 blocks x 3 conditions (addendum 2026-12-17)
# the over-cap test's cap (2000 s) sits between the work (144 x 10 s = 1440 s) and work + final overrun (2440 s)


class _Clock:
    """A watchdog clock the test moves by hand (one session, whole seconds: exact USD)."""

    session_id = "stage-budget-test-clock"

    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def _usage(campaign_dir: Path) -> dict[str, Any]:
    return json.loads((campaign_dir / "manifest" / "budget-usage.json").read_text(encoding="utf-8"))


def _own_entry(campaign_dir: Path) -> dict[str, Any]:
    usage = _usage(campaign_dir)
    return usage["by_authorization"][usage["authorization_sha256"]]


def _block_runner(clock: _Clock, calls: list[int], *, on_call: Any = None):
    rows = {(r.model_id, r.regime_id, r.block_index, r.condition): r
            for r in make_overhead_fixture(cb_ratio=1.01, ba_ratio=1.00).backend()}

    def run(model_id: str, regime_id: str, blk_idx: int, cond: str, _setup: int, _measured: int):
        calls.append(1)
        clock.now += 10.0  # every measurement takes 10 s
        if on_call is not None:
            on_call(len(calls))
        return rows[(model_id, regime_id, blk_idx, cond)]

    return run


def _qualify(tmp_path: Path, hooks: dict, *, max_seconds: float) -> tuple[int, Path]:
    from paper1.nvidia_evidence import build_stage_manifest
    from tests.test_nvidia_v4_freeze_estimate_e2e import DEV, _Seeded
    from tests.v4_installed_vllm_fixture import write_stage_authorization

    seeded = _Seeded(tmp_path)
    campaign_dir, toml = seeded.seat(DEV)
    for name in ("qualification/qualification-report.json", "qualification.json"):
        (campaign_dir / name).unlink()  # this attempt must write them itself
    stage = build_stage_manifest(
        campaign_id=DEV, stage_scope="qualify", source_sha256=seeded.fix.source_sha256,
        config_sha256=seeded.fix.config_sha256, runtime_sha256=seeded.fix.runtime_sha256,
        max_seconds=max_seconds, max_usd=100.0,
    )
    auth = tmp_path / "qualify-authorisation.json"
    write_stage_authorization(campaign_dir, stage, auth)
    rc = cmds.campaign_main(
        ["qualify", "--campaign", DEV, "--root", str(seeded.root), "--authorization", str(auth)],
        runtime_hooks={"campaign_config_path": str(toml), **hooks},
    )
    return rc, campaign_dir


def test_qualify_finished_over_cap_keeps_result(tmp_path: Path, capsys) -> None:
    clock, calls = _Clock(), []

    def last_measurement_overruns(n: int) -> None:
        if n == QUALIFY_MEASUREMENTS:  # the work is done; only the final check sees the overrun
            clock.now += 1000.0

    runner = _block_runner(clock, calls, on_call=last_measurement_overruns)
    rc, camp = _qualify(tmp_path, {"qualify_block_runner": runner, "watchdog_clock": clock}, max_seconds=2000.0)
    assert rc == 0  # by the signed run-limits record L8 (2026-11-25)
    assert len(calls) == QUALIFY_MEASUREMENTS
    report = json.loads((camp / "qualification" / "qualification-report.json").read_text(encoding="utf-8"))
    assert report["status"] == "QUALIFIED" and report["main_allowed"] is True
    elapsed = 10.0 * QUALIFY_MEASUREMENTS + 1000.0
    expected = {
        "elapsed_seconds": elapsed, "max_seconds": 2000.0,
        "estimated_usd": round(elapsed * FIXTURE_HOURLY_RATE_USD / 3600.0, 6), "max_usd": 100.0,
    }
    assert report["budget_overrun"] == expected  # by the signed run-limits record L8 (2026-11-25)
    legacy = json.loads((camp / "qualification.json").read_text(encoding="utf-8"))
    assert legacy == report
    assert not (camp / "qualification" / "qualification-failure.json").exists()
    assert "BUDGET_OVERRUN_KEPT" in capsys.readouterr().err
    entry = _own_entry(camp)
    assert entry["budget_overrun"] == {**expected, "stage": "qualify"}
    assert entry["elapsed_seconds"] == elapsed
    # the kept report still loads and verifies (its digest covers the measurements, not the file)
    from paper1.nvidia_qualification import qualification_report_from_dict

    assert qualification_report_from_dict(report).status == "QUALIFIED"


def test_qualify_stops_mid_stage_when_cap_reached(tmp_path: Path, capsys) -> None:
    clock, calls = _Clock(), []
    runner = _block_runner(clock, calls)
    # 10 s per measurement under a 100 s cap: the check before measurement 11 sees 100 s and stops
    rc, camp = _qualify(tmp_path, {"qualify_block_runner": runner, "watchdog_clock": clock}, max_seconds=100.0)
    assert rc == 2
    assert len(calls) == 10  # by the signed run-limits record L8 (2026-11-25)
    assert not (camp / "qualification" / "qualification-report.json").exists()
    assert not (camp / "qualification.json").exists()
    failure = json.loads((camp / "qualification" / "qualification-failure.json").read_text(encoding="utf-8"))
    assert failure["reasons"] == ["QUALIFY_EXCEPTION_BudgetExceededError"]
    assert "BUDGET_OVERRUN_KEPT" not in capsys.readouterr().err
    assert _own_entry(camp)["elapsed_seconds"] == 100.0
    assert "budget_overrun" not in _own_entry(camp)


def test_sigterm_during_qualify_records_elapsed_usd(tmp_path: Path) -> None:
    clock, calls = _Clock(), []

    def operator_stops(n: int) -> None:
        if n == 5:
            clock.now += 3767.0 - 50.0  # 5 x 10 s already counted: 3767 s in all, as on rental 1
            os.kill(os.getpid(), signal.SIGTERM)
            time.sleep(1)

    runner = _block_runner(clock, calls, on_call=operator_stops)
    rc, camp = _qualify(tmp_path, {"qualify_block_runner": runner, "watchdog_clock": clock}, max_seconds=7200.0)
    assert rc == 128 + signal.SIGTERM
    assert len(calls) == 5
    entry = _own_entry(camp)
    assert entry["elapsed_seconds"] == 3767.0  # by the signed run-limits record L8 (2026-11-25)
    assert entry["elapsed_seconds"] > 0.0
    assert entry["estimated_usd"] == round(entry["elapsed_seconds"] * FIXTURE_HOURLY_RATE_USD / 3600.0, 6)
    assert not (camp / "qualification" / "qualification-report.json").exists()


def test_a_later_stage_bills_the_unrecorded_time_of_an_earlier_authorization(tmp_path: Path) -> None:
    """The rental-1 pattern: the earlier authorization's time is recovered at the next start, so its USD
    must follow its seconds (the recovered entry kept the USD of its last persist before)."""
    from paper1.nvidia_runtime import BudgetWatchdog

    clock = _Clock()
    first = BudgetWatchdog(campaign_id="nvidia-campaign-v4-dev", campaign_dir=tmp_path, authorization_sha256="a" * 64,
                           max_seconds=7200.0, max_usd=5.0, hourly_rate_usd=2.0, clock=clock)
    first.check_and_advance("stage_boundary")  # the start check: then killed without a persist
    clock.now += 3767.0
    second = BudgetWatchdog(campaign_id="nvidia-campaign-v4-dev", campaign_dir=tmp_path, authorization_sha256="b" * 64,
                            max_seconds=14400.0, max_usd=9.0, hourly_rate_usd=2.0, clock=clock)
    second.persist()
    earlier = _usage(tmp_path)["by_authorization"]["a" * 64]
    assert earlier["elapsed_seconds"] == 3767.0
    assert earlier["estimated_usd"] == round(3767.0 * 2.0 / 3600.0, 6)  # by the signed run-limits record L8 (2026-11-25)


# ---- estimate ---------------------------------------------------------------------------------------


def _estimate(fix: Any, tmp_path: Path, clock: _Clock, runners: dict) -> int:
    from tests.operator_workflow_fixtures import PREPARE_INPUTS_SCRIPT
    from tests.test_estimate_failure_records_capacity import _deadline
    from tests.test_nvidia_commands import MockSingleGpuLifecycleHarness

    spec = importlib.util.spec_from_file_location("prepare_operator_inputs", PREPARE_INPUTS_SCRIPT)
    helper = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(helper)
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
    (tmp_path / "est-auth.json").write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    args = argparse.Namespace(campaign=fix.campaign_id, root=str(fix.root), authorization=tmp_path / "est-auth.json")
    hooks = {
        "capacity_runners": runners,
        "deadline_calibrations": {m: _deadline(m, fix.source_sha256) for m in ("main7b", "external3b")},
        "lifecycle_manager": MockSingleGpuLifecycleHarness(port=8000),
        "skeletons": [{"run_id": "r-overrun", "model_id": "main7b", "stage": "S1", "rho_nominal": 0.5,
                       "unit_arrival_offsets_s": [0.1, 0.2], "skeleton_sha256": "a" * 64}],
        "watchdog_clock": clock,
        "release_manifest": fix.release_path,  # ruling X1 (2026-11-27): a v4 estimate takes its release
    }
    with patch("paper1.nvidia_commands._check_http_health", return_value=True):
        return cmds._run_estimate_cmd(args, runtime_hooks=hooks)


def test_estimate_finished_over_cap_keeps_result(tmp_path: Path, capsys) -> None:
    from tests.operator_workflow_fixtures import OperatorWorkflowFixture
    from tests.test_estimate_failure_records_capacity import _Runner

    clock = _Clock()
    fix = OperatorWorkflowFixture(tmp_path)
    camp = fix.campaign
    cap: dict[str, float] = {}

    class _SlowLastRunner(_Runner):
        def run_poisson_probe(self, rate_rps: float):
            if not cap:  # the per-model checks ran; only the final check sees the overrun
                cap["max_seconds"] = float(_usage(camp)["max_seconds"])
                clock.now += cap["max_seconds"] + 60.0
            return super().run_poisson_probe(rate_rps)

    rc = _estimate(fix, tmp_path, clock, {"main7b": _Runner(resolves=True),
                                          "external3b": _SlowLastRunner(resolves=True)})
    assert rc == 0  # by the signed run-limits record L8 (2026-11-25)
    estimate = json.loads((camp / "estimate.json").read_text(encoding="utf-8"))
    assert estimate["schema_version"] == "paper1-nvidia-estimate-v2" and "eta_estimate" in estimate
    usage = _usage(camp)
    entry = usage["by_authorization"][usage["authorization_sha256"]]
    elapsed = entry["elapsed_seconds"]
    assert elapsed >= cap["max_seconds"]
    expected = {
        "elapsed_seconds": elapsed, "max_seconds": cap["max_seconds"],
        "estimated_usd": entry["estimated_usd"], "max_usd": float(usage["max_usd"]),
    }
    assert estimate["budget_overrun"] == expected  # by the signed run-limits record L8 (2026-11-25)
    assert entry["budget_overrun"] == {**expected, "stage": "estimate"}
    assert not (camp / "qualification" / cmds.ESTIMATE_FAILURE_NAME).exists()
    assert "BUDGET_OVERRUN_KEPT" in capsys.readouterr().err
    # Task 6's feasibility reader still reads the kept estimate
    from paper1.nvidia_feasibility import load_estimate_eta_upper_seconds

    assert load_estimate_eta_upper_seconds(camp) is not None
