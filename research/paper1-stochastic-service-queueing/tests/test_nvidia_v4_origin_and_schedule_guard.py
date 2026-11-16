"""Decisions D1 and D2 (signed 2026-11-16) for campaign v4 open-loop runs.

D1: the runtime records the measurement origin on the clock of the sends; adding the field does
not change when requests are sent. D2: a run without a frozen measurement schedule covering its
attempts is refused by ``freeze`` (the two schedule sources disagree), by ``collect`` and by the
runtime, instead of being spaced 10 ms apart (finding F2).
"""

from __future__ import annotations

import dataclasses
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from paper1 import nvidia_commands as cmds
from paper1.backends.base import BackendResult
from paper1.nvidia_contract import ArrivalMode, expand_runs, load_campaign
from paper1.nvidia_raw_evidence import measurement_schedule_evidence
from paper1.nvidia_runtime import MeasurementScheduleMissingError, NvidiaRuntime
from paper1.records import MetricQualification, RequestStatus
from tests.test_nvidia_runtime import FakeMonotonicClock
from tests.test_warmup_clock_contract import _make_runtime_context, _make_workload_bundle
from tests.v4_pilot_collect_fixtures import (
    PILOT,
    FakeEngine,
    SamplerLog,
    collect_hooks,
    seat_and_freeze,
)

CONFIGS = Path(__file__).resolve().parents[1] / "configs"
OFFSETS = [0.125, 0.5, 0.5625, 1.75, 2.0, 3.25, 3.3125, 4.0]


def _poisson_run():
    runs = expand_runs(load_campaign(CONFIGS / f"{PILOT}.toml"))
    run = next(r for r in runs if r.arrival_mode is ArrivalMode.POISSON_RHO and r.model_id == "main7b")
    return dataclasses.replace(run, attempt_budget=len(OFFSETS), completion_target=len(OFFSETS))


def _execute(tmp_path: Path, campaign_id: str, schedules: dict[str, Any]) -> tuple[dict[str, Any], list[float]]:
    """One open-loop run on a fake clock; returns the outcome and the send times from the origin."""
    run = _poisson_run()
    tmp_path.mkdir(parents=True, exist_ok=True)
    release_path, main_manifest, approvals, auth = _make_runtime_context(tmp_path, campaign_id)
    clock = FakeMonotonicClock(initial=5000.0)
    sends: list[float] = []

    class _Backend:
        async def generate(self, spec: Any) -> BackendResult:
            now = clock()
            sends.append(now)
            ns = int(now * 1e9)
            return BackendResult(
                request_id=spec.request_id, content="tok", input_tokens=spec.expected_input_tokens,
                output_tokens_actual=4, raw_metrics={"queue_time": 0.001, "prefill_time": 0.002, "decode_time": 0.007},
                client_send_ns=ns, client_first_token_ns=ns + 1, client_received_ns=ns + 2,
                finish_reason="stop", request_status=RequestStatus.COMPLETED,
                metric_qualification=MetricQualification.UNQUALIFIED_SERVER,
            )

    bundle = _make_workload_bundle(run.run_id, run.cell_id, count=len(OFFSETS))
    runtime = NvidiaRuntime(
        campaign_id=campaign_id, root_dir=tmp_path / "root", release_manifest=release_path,
        verified_manifest=main_manifest, verified_approvals=approvals, authorization=auth,
        clock=clock, stream_backend=_Backend(), workload_bundles={run.run_id: bundle},
        concrete_schedules=schedules,
    )
    start = clock()
    outcome = runtime.execute_run(run, "open_loop_precomputed")
    return outcome, [t - start for t in sends]


def test_recording_the_origin_does_not_change_the_send_times(tmp_path: Path) -> None:
    run = _poisson_run()
    schedules = {run.run_id: {"arrival_offsets_s": OFFSETS}}
    # an earlier campaign takes the path without the new fields: the behaviour before D1
    before, sends_before = _execute(tmp_path / "v3", "nvidia-campaign-v3-dev", schedules)
    after, sends_after = _execute(tmp_path / "v4", PILOT, schedules)
    assert "measurement_origin_ns" not in before and "measurement_schedule" not in before
    assert type(after["measurement_origin_ns"]) is int and after["measurement_origin_ns"] > 0
    assert sends_after == sends_before == pytest.approx(OFFSETS, abs=1e-9)
    planned = [o["scheduled_offset_s"] for o in after["observations"]]
    assert planned == [o["scheduled_offset_s"] for o in before["observations"]] == OFFSETS
    assert after["measurement_schedule"] == measurement_schedule_evidence(OFFSETS, source="CONCRETE_SCHEDULE")
    assert after["status"] == before["status"] == "COMPLETE"
    assert after["completed_count"] == before["completed_count"] == len(OFFSETS)


@pytest.mark.parametrize("schedules", [{}, {"short": True}])
def test_runtime_refuses_a_v4_open_loop_run_without_a_schedule_for_all_attempts(tmp_path: Path, schedules) -> None:
    run = _poisson_run()
    given = {run.run_id: {"arrival_offsets_s": OFFSETS[:-1]}} if schedules else {}
    with pytest.raises(MeasurementScheduleMissingError, match="refusing the 10 ms fallback spacing"):
        _execute(tmp_path, PILOT, given)


def test_an_earlier_campaign_keeps_its_fallback_behaviour(tmp_path: Path) -> None:
    outcome, sends = _execute(tmp_path, "nvidia-campaign-v3-dev", {})
    assert outcome["status"] == "COMPLETE"
    assert sends == pytest.approx([0.01 * i for i in range(len(OFFSETS))], abs=1e-9)


def test_collect_refusal_lists_runs_without_or_with_a_short_schedule() -> None:
    runs = [SimpleNamespace(run_id=f"r{i}", attempt_budget=4) for i in range(3)]
    freeze = {"schedules": {"r0": {"arrival_offsets_s": [0.1, 0.2, 0.3, 0.4]}, "r1": {"arrival_offsets_s": [0.1]}}}
    assert cmds.v4_measurement_schedule_refusal(PILOT, None, runs[:1], freeze) is None
    message = cmds.v4_measurement_schedule_refusal(PILOT, None, runs, freeze)
    assert message.startswith("collect refused: open-loop runs without a frozen measurement schedule")
    assert "r1: 1 offsets for 4 attempts" in message and "r2: no schedule" in message and "r0" not in message
    assert cmds.v4_measurement_schedule_refusal("nvidia-campaign-v3-dev", None, runs, {}) is None


def test_f2_stale_skeletons_are_refused_by_freeze(tmp_path: Path, capsys) -> None:
    """Finding F2 reproduced: qualification/skeletons.json is not the asset tree's."""
    _seeded, campaign_dir, *_rest = seat_and_freeze(tmp_path, stale_skeletons=True, expect_freeze_rc=2)
    err = capsys.readouterr().err
    assert "freeze refused: the measurement schedules of the scenario freeze disagree with" in err
    assert "not in the scenario freeze" in err
    assert not (campaign_dir / "manifest" / "main-manifest.json").exists()
    assert not (campaign_dir / "qualification" / "scenario-freeze.json").exists()


def test_f2_a_freeze_from_stale_skeletons_is_refused_by_collect_before_any_request(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    """The same state reaching collect (the freeze check switched off, as before D2)."""
    monkeypatch.setattr(cmds, "v4_freeze_schedule_agreement_refusal", lambda *_a, **_k: None)
    seeded, campaign_dir, _toml, runs, hooks, trace_path = seat_and_freeze(tmp_path, stale_skeletons=True)
    schedules = json.loads((campaign_dir / "manifest" / "main-manifest.json").read_text("utf-8"))[
        "scenario_freeze"]["schedules"]
    assert not {r.run_id for r in runs} & set(schedules)  # no pilot run has a measurement schedule
    engine, sampler = FakeEngine(trace_path), SamplerLog()
    rc = cmds.campaign_main(
        ["collect", "--campaign", PILOT, "--root", str(seeded.root), "--manifest", str(campaign_dir / "main.json")],
        runtime_hooks=collect_hooks(seeded, campaign_dir, runs, hooks, engine, sampler),
    )
    assert rc == 2
    err = capsys.readouterr().err
    assert "collect refused: open-loop runs without a frozen measurement schedule" in err
    assert "and 6 more" in err  # eleven open-loop runs, five shown
    assert engine.requests == [] and sampler.events == []
    assert not (campaign_dir / "raw").exists() or not any((campaign_dir / "raw").iterdir())
