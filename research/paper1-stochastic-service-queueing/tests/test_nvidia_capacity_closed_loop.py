"""Closed-loop mu_hat(16) capacity qualification in ``estimate`` (signed uniform-cap amendment B2).

lambda_cap := mu_hat(16) = D16 / tau16 from a closed-loop k = 16 qualification run per model and
replicate, with a mark-balanced order of the CAP-CAL TRAIN pool (blocks of 4, one prompt per mark),
an attempt budget of ceil(1.5 x (n + 116)) (reviewer R1) and a stop as soon as D16 reaches n. The
CAP-CAL bisection and R0 are not run in v4. ``replicates`` and ``qualification_completions`` come
from the signed ``[capacity_qualification]`` table through the runtime config (R5).

Two kinds of tests: the real path (``estimate`` -> ``NvidiaRuntime`` closed loop -> bundle and
admission-trace sidecar under ``qualification/capacity-cl/<model>/rep<r>/`` -> ``mu16_from_trace``)
on a concurrent fake engine, and the status logic on synthetic admission traces through the
``capacity_qualification_runner`` hook.
"""

from __future__ import annotations

import heapq
import json
import random
import re
import threading
import time
from collections import defaultdict
from pathlib import Path
from typing import Any

import pytest

from paper1 import nvidia_calibration as cal
from paper1 import nvidia_capacity_qualification as cq
from paper1 import nvidia_commands as cmds
from paper1.backends.base import BackendResult, stamp_send
from paper1.nvidia_calibration import DeadlineCalibrationRun, capacity_report_from_dict
from paper1.nvidia_contract import load_campaign, require_capacity_qualification
from paper1.nvidia_evidence import build_stage_manifest
from paper1.records import RequestStatus
from tests.conftest import gate_mode
from tests.operator_workflow_fixtures import REPO_ROOT
from tests.test_nvidia_v4_freeze_estimate_e2e import SKEL_7B, _Seeded

DEV = "nvidia-campaign-v4-dev"
PILOT = "nvidia-campaign-v4-pilot"
CLOCK = "host-monotonic:capacity-cl-test"
MARKS = ("64x1024", "256x1024", "1024x1024", "4096x1024")
RENTAL1 = Path.home() / "paper1-results" / "nvidia-campaign-v4-pilot-rental1"


# ---- the mark-balanced order -----------------------------------------------------------------


def _pool_by_mark(sizes: dict[str, int]) -> dict[str, list[str]]:
    return {mark: [f"{mark}-p{i:03d}" for i in range(size)] for mark, size in sizes.items()}


def test_mark_balanced_order_blocks() -> None:
    pool = _pool_by_mark({"64x1024": 5, "256x1024": 3, "1024x1024": 7, "4096x1024": 2})
    order = cq.mark_balanced_order(pool, 41, seed=1101)
    assert len(order) == 41
    mark_of = {pid: mark for mark, ids in pool.items() for pid in ids}
    for start in range(0, 40, 4):
        block = order[start : start + 4]
        assert sorted(mark_of[p] for p in block) == sorted(MARKS), block
    assert mark_of[order[40]] in MARKS  # the last, partial block
    # each mark draws a seeded permutation of its prompts, a new one on every pass (fix round 1)
    for mark, ids in pool.items():
        drawn = [p for p in order if mark_of[p] == mark]
        for start in range(0, len(drawn) - len(ids) + 1, len(ids)):
            assert sorted(drawn[start : start + len(ids)]) == sorted(ids)
        first = list(ids)
        random.Random(f"1101|{mark}").shuffle(first)
        assert drawn[: len(ids)] == first[: len(drawn)]
    # same seed, same order; another seed shuffles the blocks differently
    assert cq.mark_balanced_order(pool, 41, seed=1101) == order
    assert cq.mark_balanced_order(pool, 41, seed=1102) != order
    # within-block positions are not fixed (the shuffle is used)
    assert len({tuple(mark_of[p] for p in order[s : s + 4]) for s in range(0, 40, 4)}) > 1
    # reuse factor: the most reused mark, draws per distinct prompt of the attempts sent
    draws = {m: sum(1 for p in order if mark_of[p] == m) for m in MARKS}
    assert cq.mark_balanced_reuse_factor(pool, order) == pytest.approx(
        max(draws[m] / len(pool[m]) for m in MARKS)
    )
    assert cq.mark_balanced_reuse_factor(pool, order[:40]) == pytest.approx(5.0)  # 10 draws of 2
    assert cq.mark_balanced_reuse_factor(pool, order[:8]) == pytest.approx(1.0)
    with pytest.raises(ValueError, match="four marks"):
        cq.mark_balanced_order({"64x1024": ["a"]}, 4, seed=1)
    with pytest.raises(ValueError, match="no prompt"):
        cq.mark_balanced_order({**pool, "64x1024": []}, 4, seed=1)


def test_replicates_draw_independent_blocks() -> None:
    """Review of Task 5: the seed decides each mark's prompt order, so replicates 1101 and 1102 do
    not repeat the same 4-prompt blocks (with pool order, 643 of 643 blocks were identical)."""
    pool = _pool_by_mark(dict.fromkeys(MARKS, 55))
    budget = cq.qualification_attempt_budget(1600)
    one, two = (cq.mark_balanced_order(pool, budget, seed=seed) for seed in cq.QUALIFICATION_SEEDS)
    blocks = budget // 4
    same = sum(set(one[4 * b : 4 * b + 4]) == set(two[4 * b : 4 * b + 4]) for b in range(blocks))
    print(json.dumps({"blocks": blocks, "identical_blocks": same}))
    assert same / blocks < 0.05  # chance level is about 55 ** -3 per block
    assert cq.mark_balanced_reuse_factor(pool, one) == pytest.approx(858 / 55)


def test_attempt_budget_factor() -> None:
    """ceil(CAPACITY_QUALIFICATION_BUDGET_FACTOR x (n + 116)) in exact arithmetic. The stop at
    D16 = n is checked on the real path in ``test_real_path_stops_at_d16_equal_n``."""
    # by controller ruling P12 (R1 intent: never UNRESOLVED on a paid pod): factor 2.0, was 1.5
    assert cq.CAPACITY_QUALIFICATION_BUDGET_FACTOR == 2.0
    assert cq.qualification_attempt_budget(1600) == 3432
    assert cq.qualification_attempt_budget(3200) == 6632
    assert cq.qualification_attempt_budget(1) == 234
    assert cq.QUALIFICATION_SEEDS == (1101, 1102)


# ---- synthetic closed-loop traces (status logic) ---------------------------------------------

_REMOVALS = ("PREEMPTED", "COMPLETED", "CANCELLED", "FAILED")


def _events_from_steps(steps: dict[int, list[tuple[str, str]]]) -> list[dict[str, Any]]:
    running: list[str] = []
    events: list[dict[str, Any]] = []
    for t_ns in sorted(steps):
        changes = sorted(
            steps[t_ns], key=lambda c: 0 if c[0] in _REMOVALS else (1 if c[0] == "QUEUED" else 2)
        )
        for kind, rid in changes:
            if kind in ("FIRST_SCHEDULED", "READMITTED"):
                running.append(rid)
            elif kind != "QUEUED" and rid in running:
                running.remove(rid)
        snapshot = list(running)
        for kind, rid in changes:
            events.append({"event_kind": kind, "monotonic_ns": t_ns, "clock_domain_id": "clock-a",
                           "engine_request_id": rid, "running_ids": snapshot})
    return events


def _synthetic_closed_loop(attempts: int, *, seed: int, service_ms: float, refill_ms: float,
                           slots: int = 16) -> list[dict]:
    """Closed loop (k = 16 slots by default): a completion's slot is refilled ``refill_ms`` later."""
    rng = random.Random(seed)
    steps: dict[int, list[tuple[str, str]]] = defaultdict(list)
    heap: list[tuple[int, str]] = []
    issued = 0

    def issue(t_ns: int) -> None:
        nonlocal issued
        rid = f"q-{issued:05d}"
        issued += 1
        steps[t_ns] += [("QUEUED", rid), ("FIRST_SCHEDULED", rid)]
        heapq.heappush(heap, (t_ns + int(service_ms * 1e6 * rng.uniform(0.8, 1.2)) + rng.randrange(997), rid))

    for slot in range(slots):
        issue(1_000_000 + slot * 1_000)
    while heap:
        t_ns, rid = heapq.heappop(heap)
        steps[t_ns].append(("COMPLETED", rid))
        if issued < attempts:
            issue(t_ns + int(refill_ms * 1e6) + 1)
    return _events_from_steps(steps)


class _SyntheticRunner:
    """The ``capacity_qualification_runner`` hook: one synthetic trace per replicate."""

    def __init__(self, *, service_ms: dict[int, float] | None = None, refill_ms: float = 0.001,
                 attempts: int | None = None, failed: int = 0, raise_on: int | None = None,
                 trace: Any = None) -> None:
        self.service_ms = service_ms or {}
        self.refill_ms, self.attempts, self.failed = refill_ms, attempts, failed
        self.raise_on, self.trace = raise_on, trace
        self.requests: list[Any] = []

    def __call__(self, request: Any) -> Any:
        self.requests.append(request)
        attempts = self.attempts or min(request.attempt_budget, request.qualification_completions + 120)
        events = self.trace if self.trace is not None else _synthetic_closed_loop(
            attempts, seed=request.seed, service_ms=self.service_ms.get(request.replicate, 50.0),
            refill_ms=self.refill_ms,
        )
        request.out_dir.mkdir(parents=True, exist_ok=True)
        (request.out_dir / "bundle.json").write_text("{}\n", encoding="utf-8")
        return cq.QualificationRunResult(
            run_id=f"synthetic-rep{request.replicate}", attempted=attempts, completed=attempts - self.failed,
            bundle_sha256="ab" * 32, trace_events=events, trace_problem=None,
            run_status="COMPLETE", run_reason="OK", stopped_early=False,
        )


class _PoolRunner:
    """A capacity runner with the label-free CAP-CAL pool. No R0 runs; the only Poisson probe is
    the X1 check probe (one, at 0.80 x lambda_cap_hat), which passes here."""

    def __init__(self) -> None:
        self.workload_fingerprint = {"schema_version": "fixture", "source_ref": "fixture"}
        self.replayed_segments: list[dict] = []
        self.probe_rates: list[float] = []

    def prompt_pool(self) -> tuple[dict[str, Any], ...]:
        pool = []
        for mark in MARKS:
            l_bin = int(mark.split("x")[0])
            for i in range(30):
                pool.append({"prompt_id": f"p-{l_bin}-{i:03d}", "prompt_text": f"prompt {l_bin} {i}",
                             "input_tokens": l_bin, "output_tokens_max": 1024, "l_bin": l_bin,
                             "split": "TRAIN"})
        return tuple(pool)

    def measure_closed_loop_r0(self) -> float:
        raise AssertionError("R0 is not run in v4 (B2)")

    def run_poisson_probe(self, rate_rps: float) -> Any:
        # by the signed uniform-cap amendment X1 (2026-11-25): one check probe runs after a RESOLVED
        # qualification (was: no probe may run); the CAP-CAL bisection still is not run (B2)
        if self.probe_rates:
            raise AssertionError("the CAP-CAL bisection is not run in v4 (B2): one check probe only")
        self.probe_rates.append(rate_rps)
        attempted = max(4, int(rate_rps * cal.CHECK_PROBE_WINDOW_S))
        return cal.ProbeObservation(rate_rps, attempted, attempted, 0, False, 0.0, (0.0, 0.0, 0.0, 0.0),
                                    int(cal.CHECK_PROBE_WINDOW_S))


def _deadline_runs() -> dict[str, DeadlineCalibrationRun]:
    return {
        model: DeadlineCalibrationRun(model, "DEADLINE-CAL", 101, 1100, 1050,
                                      tuple(float(100 + (i % 900)) for i in range(1050)), digit * 64)
        for model, digit in (("main7b", "3"), ("external3b", "4"))
    }


def _seat(tmp_path: Path, campaign_id: str = DEV, *, rt_cfg: dict[str, Any] | None = None):
    seeded = _Seeded(tmp_path)
    campaign_dir, toml = seeded.seat(campaign_id, drop_3b=True)
    cfg = {"capacity_qualification_replicates": 2, "capacity_qualification_completions": 1600}
    if rt_cfg is not None:
        cfg = rt_cfg
    (campaign_dir / "manifest" / "runtime-config.json").write_text(json.dumps(cfg), encoding="utf-8")
    stage = build_stage_manifest(
        campaign_id=campaign_id, stage_scope="estimate", source_sha256=seeded.fix.source_sha256,
        config_sha256=seeded.fix.config_sha256, runtime_sha256=seeded.fix.runtime_sha256,
        max_seconds=3600.0, max_usd=15.0,
    )
    auth = seeded.tmp / f"estimate-authorisation-{campaign_id}.json"
    from tests.v4_installed_vllm_fixture import write_stage_authorization

    write_stage_authorization(campaign_dir, stage, auth)
    return seeded, campaign_dir, toml, auth


def _run_estimate(seeded: _Seeded, campaign_dir: Path, toml: Path, auth: Path, **hooks: Any) -> int:
    all_hooks = {"capacity_runners": {"main7b": _PoolRunner()}, "deadline_calibrations": _deadline_runs(),
                 "skeletons": [], "campaign_config_path": str(toml),
                 # ruling X1 (2026-11-27): estimate of a v4 campaign takes its release as collect does
                 "release_manifest": seeded.fix.release_path, **hooks}
    return cmds.campaign_main(
        ["estimate", "--campaign", campaign_dir.name, "--root", str(seeded.root), "--authorization", str(auth)],
        runtime_hooks=all_hooks,
    )


def _capacity(campaign_dir: Path, model: str = "main7b") -> dict[str, Any]:
    return json.loads((campaign_dir / "qualification" / f"capacity-{model}.json").read_text("utf-8"))


def test_closed_loop_capacity_unresolved_when_d16_short(tmp_path: Path, capsys) -> None:
    """Slow refills keep the running count below 16 most of the time: within the attempt budget
    D16 stays below n, the run is UNRESOLVED and estimate refuses to write lambda_cap."""
    seeded, campaign_dir, toml, auth = _seat(tmp_path)
    runner = _SyntheticRunner(refill_ms=20.0, attempts=cq.qualification_attempt_budget(1600))
    code = _run_estimate(seeded, campaign_dir, toml, auth, capacity_qualification_runner=runner)
    assert code == 2
    cap = _capacity(campaign_dir)
    assert cap["schema_version"] == "paper1-nvidia-capacity-v3" and cap["method"] == "CLOSED_LOOP_MU16"
    assert cap["status"] == "UNRESOLVED" and cap["lambda_cap_hat_rps"] is None
    rep = cap["replicates"][0]
    assert rep["status"] == "UNRESOLVED" and rep["reason"] == "D16_BELOW_TARGET"
    assert rep["d16"] < 1600 and rep["attempted_requests"] == cq.qualification_attempt_budget(1600)
    assert not (campaign_dir / "estimate.json").exists()
    failure = json.loads((campaign_dir / "qualification" / "estimate-failure.json").read_text("utf-8"))
    assert failure["reason"] == "CAPACITY_UNRESOLVED" and failure["capacity_report"]["status"] == "UNRESOLVED"
    assert "D16_BELOW_TARGET" in capsys.readouterr().err


def test_closed_loop_capacity_unresolved_when_completion_ratio_below_099(tmp_path: Path) -> None:
    """Failed, cancelled or timed-out requests are not completions; below 0.99 the run is UNRESOLVED."""
    seeded, campaign_dir, toml, auth = _seat(tmp_path)
    runner = _SyntheticRunner(attempts=2000, failed=21)  # 1979 / 2000 = 0.9895
    assert _run_estimate(seeded, campaign_dir, toml, auth, capacity_qualification_runner=runner) == 2
    cap = _capacity(campaign_dir)
    assert cap["status"] == "UNRESOLVED"
    rep = cap["replicates"][0]
    assert rep["reason"] == "COMPLETION_RATIO_BELOW_099"
    assert rep["completion_ratio"] == pytest.approx(1979 / 2000) and rep["d16"] >= 1600


def test_unreplayable_trace_is_unresolved_with_the_reason(tmp_path: Path) -> None:
    """Task 4 minor ruling: a raising estimator (here a running count above k) is UNRESOLVED with
    the reason; estimate does not crash and the capacity file is written first."""
    seeded, campaign_dir, toml, auth = _seat(tmp_path)
    # a timeout-then-refill race: the engine runs 17 requests at once
    events = _synthetic_closed_loop(400, seed=3, service_ms=50.0, refill_ms=0.001, slots=17)
    runner = _SyntheticRunner(trace=events, attempts=400)
    assert _run_estimate(seeded, campaign_dir, toml, auth, capacity_qualification_runner=runner) == 2
    rep = _capacity(campaign_dir)["replicates"][0]
    assert rep["status"] == "UNRESOLVED" and rep["reason"].startswith("TRACE_UNREPLAYABLE")
    assert "exceeds k=16" in rep["reason"] and rep["d16"] is None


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
def test_a_stop_signal_in_a_replicate_propagates_and_is_not_run_failed(
    tmp_path: Path, capsys, signal_exc: Exception
) -> None:
    """Task 6 re-review: stop and ownership signals from the runtime are not QUALIFICATION_RUN_FAILED.
    They reach estimate's outer handler (ESTIMATE_EXCEPTION_<type>); no further replicate runs."""
    calls: list[Any] = []

    def runner(request: Any) -> Any:
        calls.append(request)
        raise signal_exc

    seeded, campaign_dir, toml, auth = _seat(tmp_path)
    assert _run_estimate(seeded, campaign_dir, toml, auth, capacity_qualification_runner=runner) == 2
    assert len(calls) == 1  # the second replicate is not run
    err = capsys.readouterr().err
    assert f"estimate failed: {type(signal_exc).__name__}" in err and cq.REASON_RUN_FAILED not in err
    failure = json.loads((campaign_dir / "qualification" / "estimate-failure.json").read_text("utf-8"))
    assert failure["reason"] == f"ESTIMATE_EXCEPTION_{type(signal_exc).__name__}"
    assert cq.REASON_RUN_FAILED not in json.dumps(failure)
    assert not (campaign_dir / "estimate.json").exists()


class _StoppingRunner(_SyntheticRunner):
    """Replicate ``stop_on`` ends as the runtime returns a run that hit the budget ceiling
    (PARTIAL, BUDGET_CEILING_EXCEEDED) or an unconfirmed stop. Its trace alone would resolve; any
    later replicate raises, as the next ``execute_run`` would on the spent budget."""

    def __init__(self, *, kind: str, stop_on: int) -> None:
        super().__init__(attempts=2400)
        self.kind, self.stop_on = kind, stop_on

    def __call__(self, request: Any) -> Any:
        from dataclasses import replace

        from paper1.nvidia_runtime import BudgetExceededError

        if request.replicate > self.stop_on:
            self.requests.append(request)
            raise BudgetExceededError("campaign max_seconds ceiling exceeded at phase=drain")
        result = super().__call__(request)
        if request.replicate < self.stop_on:
            return result
        if self.kind == "budget":
            return replace(result, run_status="PARTIAL", run_reason="BUDGET_CEILING_EXCEEDED")
        return replace(result, run_status="PARTIAL", run_reason="WORKER_TIMEOUT",
                       unsafe_unconfirmed_stop=True, unconfirmed_stop_reason="WORKER_STILL_ALIVE")


@pytest.mark.parametrize(
    ("kind", "stop_on", "error"),
    [("budget", 1, "BudgetExceededError"), ("budget", 2, "BudgetExceededError"),
     ("unsafe", 1, "UnconfirmedStopError")],
)
def test_a_budget_or_unsafe_stopped_replicate_writes_the_unresolved_file_then_raises(
    tmp_path: Path, capsys, kind: str, stop_on: int, error: str
) -> None:
    """Final review item 2: a replicate that ends PARTIAL on BUDGET_CEILING_EXCEEDED or with an
    unconfirmed stop ends the qualification. No further replicate starts, the UNRESOLVED v3 file
    is written (its digest verifies), then BudgetExceededError or UnconfirmedStopError reaches
    estimate's outer handler; there is no estimate.json."""
    seeded, campaign_dir, toml, auth = _seat(tmp_path)
    runner = _StoppingRunner(kind=kind, stop_on=stop_on)
    assert _run_estimate(seeded, campaign_dir, toml, auth, capacity_qualification_runner=runner) == 2
    assert [r.replicate for r in runner.requests] == list(range(1, stop_on + 1))
    cap = _capacity(campaign_dir)
    report = capacity_report_from_dict(cap)  # the digest verifies, whatever the status
    assert report.status == cap["status"] == "UNRESOLVED" and cap["lambda_cap_hat_rps"] is None
    assert cap["schema_version"] == "paper1-nvidia-capacity-v3" and len(cap["replicates"]) == stop_on
    stopped = cap["replicates"][-1]
    signal = "BUDGET_CEILING_EXCEEDED" if kind == "budget" else "UNSAFE_UNCONFIRMED_STOP"
    assert stopped["status"] == "UNRESOLVED"
    assert stopped["reason"].startswith(f"{cq.REASON_RUN_STOPPED}: {signal}")
    assert stopped["d16"] >= 1600  # the trace alone would have resolved
    if stop_on == 2:
        assert cap["replicates"][0]["status"] == "RESOLVED"
    assert not (campaign_dir / "estimate.json").exists()
    failure = json.loads((campaign_dir / "qualification" / "estimate-failure.json").read_text("utf-8"))
    assert failure["reason"] == f"ESTIMATE_EXCEPTION_{error}"
    err = capsys.readouterr().err
    assert f"estimate failed: {error}" in err and "CAPACITY_QUALIFICATION_STOPPED" in err


def test_unsafe_stop_of_an_outcome() -> None:
    """The runtime outcome fields that make a replicate an unconfirmed stop (as collect reads them)."""
    assert cq.outcome_unsafe_stop({"unsafe_unconfirmed_stop": True, "unconfirmed_stop_reason": "X"}) == (True, "X")
    assert cq.outcome_unsafe_stop({"stop_confirmed": False}) == (True, None)
    assert cq.outcome_unsafe_stop({"unsafe_unconfirmed_stop": False, "stop_confirmed": True}) == (False, None)
    assert cq.outcome_unsafe_stop({}) == (False, None)


def test_qualification_runtime_gets_the_lifecycle_manager(tmp_path: Path, monkeypatch) -> None:
    """Final review item 3: the qualification NvidiaRuntime gets the same server lifecycle as collect
    (``server_switcher`` or ``lifecycle_manager`` with a stop), so the L4 stop of a local run failure
    terminates the server through the manager."""
    import paper1.nvidia_runtime as nrt

    captured: list[dict[str, Any]] = []

    class _Built(Exception):
        pass

    class _Runtime:
        def __init__(self, **kwargs: Any) -> None:
            captured.append(kwargs)
            raise _Built

    class _Manager:
        def stop_without_drain(self, **_k: Any) -> None:
            raise AssertionError("not called here")

        def switch_model(self, model_id: str) -> str:
            return "http://127.0.0.1:8000"

    monkeypatch.setattr(nrt, "NvidiaRuntime", _Runtime)
    request = cq.QualificationRequest(
        campaign_id=DEV, model_id="main7b", replicate=1, seed=1101, qualification_completions=16,
        attempt_budget=cq.qualification_attempt_budget(16),
        prompts=({"prompt_id": "p", "prompt_text": "t", "input_tokens": 64, "output_tokens_max": 1024,
                  "generation_mode": "NATURAL_EOS"},),
        out_dir=tmp_path / "rep1",
    )
    hooks = {"release_manifest": {"schema_version": "paper1-nvidia-release-v1"},
             "capacity_qualification_backends": {"main7b": object()}, "drain_runner": _drain_runner,
             "admission_collector": object(), "client_clock_domain_probe": lambda: CLOCK}
    limits = {"request_timeout_s": 300, "drain_timeout_s": 600, "outstanding_cap": 512}
    managers = [("lifecycle_manager", _Manager()), ("server_switcher", _Manager()), (None, None),
                ("lifecycle_manager", object())]  # the last has no stop: none, as in collect
    for key, manager in managers:
        rt_cfg = {key: manager} if key else {}
        runner = cmds._make_qualification_runner(
            campaign_id=DEV, campaign_dir=tmp_path, release=hooks["release_manifest"],
            authorization=tmp_path / "auth.json", rt_cfg=rt_cfg,
            runtime_hooks=hooks, watchdog=None, model_id="main7b", base_url=None, limits=limits,
        )
        with pytest.raises(_Built):
            runner(request)
    assert captured[0]["server_lifecycle"] is managers[0][1]
    assert captured[1]["server_lifecycle"] is managers[1][1]
    assert captured[2]["server_lifecycle"] is None
    assert captured[3]["server_lifecycle"] is None


def test_estimate_json_is_strict_json_with_a_non_finite_value(tmp_path: Path, monkeypatch) -> None:
    """Final review item 6: a NaN in the estimate summary (here in the ETA block) is written as null;
    estimate.json stays strict JSON and the paid estimate does not fail at its last step."""
    original = cal.estimate_campaign_eta_from_probes

    def with_nan(*args: Any, **kwargs: Any) -> Any:
        out = dict(original(*args, **kwargs))
        out["probe_nan_fixture"] = float("nan")
        return out

    monkeypatch.setattr(cal, "estimate_campaign_eta_from_probes", with_nan)
    _seeded, campaign_dir, _toml, _auth, out = _resolved_v3(tmp_path, service_ms={1: 50.0, 2: 50.2})
    assert out["code"] == 0

    def refuse(token: str) -> Any:
        raise AssertionError(f"non-strict JSON constant {token}")

    summary = json.loads((campaign_dir / "estimate.json").read_text("utf-8"), parse_constant=refuse)
    assert "probe_nan_fixture" in summary["eta_estimate"]
    assert summary["eta_estimate"]["probe_nan_fixture"] is None


def _rel(d: float) -> float:
    return (2.0 + d) / (2.0 - d)  # b / a for |a - b| / mean(a, b) = d


@pytest.mark.parametrize(
    ("diff", "status", "next_n"),
    [(0.029, "RESOLVED", 1600), (0.031, "RESOLVED", 3200), (0.049, "RESOLVED", 3200),
     (0.051, "CAPACITY_REPLICATES_DISAGREE", 3200)],
)
def test_replicate_agreement_boundaries(diff: float, status: str, next_n: int) -> None:
    def entry(mu: float, seed: int) -> dict[str, Any]:
        return {"status": "RESOLVED", "mu16_rps": mu, "seed": seed}

    out = cq.aggregate_replicates([entry(3.0, 1101), entry(3.0 * _rel(diff), 1102)], qualification_completions=1600)
    assert out["status"] == status
    assert out["replicate_relative_diff"] == pytest.approx(diff)
    assert out["next_qualification_completions"] == next_n
    assert out["lambda_cap_hat_rps"] == pytest.approx((3.0 + 3.0 * _rel(diff)) / 2)
    single = cq.aggregate_replicates([entry(3.0, 1101)], qualification_completions=1600)
    assert single["status"] == "RESOLVED" and single["replicate_relative_diff"] is None
    # fix round 1: one replicate keeps the qualification size
    assert single["next_qualification_completions"] == 1600 and single["lambda_cap_hat_rps"] == 3.0


def test_disagreeing_replicates_stop_estimate_with_the_file_written(tmp_path: Path) -> None:
    seeded, campaign_dir, toml, auth = _seat(tmp_path)
    runner = _SyntheticRunner(service_ms={1: 50.0, 2: 60.0}, attempts=2400)
    assert _run_estimate(seeded, campaign_dir, toml, auth, capacity_qualification_runner=runner) == 2
    cap = _capacity(campaign_dir)
    assert cap["status"] == "CAPACITY_REPLICATES_DISAGREE"
    assert [r["seed"] for r in cap["replicates"]] == [1101, 1102]
    assert cap["replicate_relative_diff"] > 0.05 and cap["next_qualification_completions"] == 3200
    failure = json.loads((campaign_dir / "qualification" / "estimate-failure.json").read_text("utf-8"))
    assert failure["reason"] == "CAPACITY_REPLICATES_DISAGREE"


def _resolved_v3(tmp_path: Path, *, service_ms: dict[int, float]) -> tuple[Any, Path, Path, Path, dict]:
    seeded, campaign_dir, toml, auth = _seat(tmp_path)
    runner = _SyntheticRunner(service_ms=service_ms, attempts=2400)
    code = _run_estimate(seeded, campaign_dir, toml, auth, capacity_qualification_runner=runner)
    return seeded, campaign_dir, toml, auth, {"code": code, "runner": runner}


def test_closed_loop_capacity_from_the_hook_writes_v3_and_freezes(tmp_path: Path) -> None:
    seeded, campaign_dir, toml, _auth, out = _resolved_v3(tmp_path, service_ms={1: 50.0, 2: 50.5})
    assert out["code"] == 0
    cap = _capacity(campaign_dir)
    assert cap["status"] == "RESOLVED" and cap["bracket_rps"] is None
    # by the signed uniform-cap amendment X1 (2026-11-25): the check probe is recorded (was: probes == [])
    assert cap["probe_count"] == 1 and len(cap["probes"]) == 1 and cap["probes"][0]["passed"] is True
    assert cap["probes"][0]["rate_rps"] == pytest.approx(0.80 * cap["lambda_cap_hat_rps"])
    assert cap["lambda_cap_hat_rps"] == pytest.approx(
        sum(r["mu16_rps"] for r in cap["replicates"]) / 2
    )
    assert [r.seed for r in out["runner"].requests] == [1101, 1102]
    assert {r.attempt_budget for r in out["runner"].requests} == {3432}  # by controller ruling P12 (R1 intent: never UNRESOLVED on a paid pod)
    report = capacity_report_from_dict(cap)
    assert report.lambda_cap_hat == cap["lambda_cap_hat_rps"]
    # freeze reads the v3 file and binds its digest
    manifest = seeded.candidate(campaign_dir, toml, SKEL_7B)
    assert manifest["scenario_freeze"]["capacities_rps"]["main7b"] == cap["lambda_cap_hat_rps"]
    assert manifest["capacity_evidence"]["main7b"]["schema_version"] == "paper1-nvidia-capacity-v3"
    assert seeded.freeze(campaign_dir, toml, SKEL_7B, str(manifest["manifest_sha256"]), "v3") == 0


def test_freeze_refuses_disagreeing_replicates(tmp_path: Path) -> None:
    seeded, campaign_dir, toml, _auth, out = _resolved_v3(tmp_path, service_ms={1: 50.0, 2: 60.0})
    assert out["code"] == 2
    assert _capacity(campaign_dir)["status"] == "CAPACITY_REPLICATES_DISAGREE"
    with pytest.raises(ValueError, match="CAPACITY_REPLICATES_DISAGREE"):
        seeded.candidate(campaign_dir, toml, SKEL_7B)
    # a hand-edited status does not pass either: the digest binds it
    cap = _capacity(campaign_dir)
    cap["status"] = "RESOLVED"
    (campaign_dir / "qualification" / "capacity-main7b.json").write_text(json.dumps(cap), encoding="utf-8")
    with pytest.raises(ValueError, match="digest mismatch"):
        seeded.candidate(campaign_dir, toml, SKEL_7B)


def test_freeze_refuses_an_unresolved_v3_file(tmp_path: Path) -> None:
    """Fix round 1: the status is checked before lambda_cap_hat (null) is used."""
    seeded, campaign_dir, toml, auth = _seat(tmp_path)
    runner = _SyntheticRunner(refill_ms=20.0, attempts=cq.qualification_attempt_budget(1600))
    assert _run_estimate(seeded, campaign_dir, toml, auth, capacity_qualification_runner=runner) == 2
    assert _capacity(campaign_dir)["status"] == "UNRESOLVED"
    with pytest.raises(ValueError, match=r"freeze refused: capacity-main7b.json status UNRESOLVED is not RESOLVED"):
        seeded.candidate(campaign_dir, toml, SKEL_7B)


def test_null_halves_are_written_and_verified(tmp_path: Path) -> None:
    """P10: a replicate with an empty half window has null halves and HALF_WINDOW_EMPTY, the file
    is strict JSON and its digest verifies on the way back."""
    from tests.test_nvidia_capacity_cl import _cycle_trace

    events, _ends = _cycle_trace([(100, 0.8, 0.2), (1, 0.8, 100.0), (10, 0.8, 0.2)])
    seeded, campaign_dir, toml, auth = _seat(tmp_path, rt_cfg={
        "capacity_qualification_replicates": 1, "capacity_qualification_completions": 11,
    })
    runner = _SyntheticRunner(trace=events, attempts=127)
    assert _run_estimate(seeded, campaign_dir, toml, auth, capacity_qualification_runner=runner) == 0
    text = (campaign_dir / "qualification" / "capacity-main7b.json").read_text(encoding="utf-8")
    assert "NaN" not in text
    cap = json.loads(text)
    rep = cap["replicates"][0]
    assert rep["status"] == "RESOLVED" and rep["d16"] == 11
    assert rep["halves_note"] == "HALF_WINDOW_EMPTY"
    assert rep["mu16_first_half_rps"] is None and rep["mu16_second_half_rps"] is None
    assert rep["halves_relative_diff"] is None
    assert capacity_report_from_dict(cap).replicates[0]["halves_note"] == "HALF_WINDOW_EMPTY"


@pytest.mark.parametrize(("seed", "refill_ms", "attempts"), [(1, 0.001, 600), (2, 5.0, 600), (3, 40.0, 900)])
def test_live_d16_counter_agrees_with_mu16_from_trace(seed: int, refill_ms: float, attempts: int) -> None:
    """The live counter, fed the whole trace and closed at its end, gives the estimator's D16; fed a
    prefix it never counts more than the final D16 (so the stop never overshoots the evidence)."""
    from paper1.nvidia_capacity_cl import mu16_from_trace

    events = _synthetic_closed_loop(attempts, seed=seed, service_ms=50.0, refill_ms=refill_ms)
    final = mu16_from_trace(events, k=16, skip_first_completions=100).d16
    counter = cq.LiveD16Counter()
    previous = 0
    for index, event in enumerate(events):
        counter.feed(event)
        if index % 97 == 0:
            assert previous <= counter.d16 <= final
            previous = counter.d16
    assert counter.finish() == final
    # the last D16 completion is the last counted one: the trace ends in the drain
    assert final > 0


def test_v4_estimate_no_longer_runs_capacity_search(tmp_path: Path, monkeypatch) -> None:
    def forbidden(*_a: Any, **_k: Any) -> Any:
        raise AssertionError("capacity_search must not run in v4 (B2)")

    monkeypatch.setattr(cal, "capacity_search", forbidden)
    _seeded, campaign_dir, _toml, _auth, out = _resolved_v3(tmp_path, service_ms={1: 50.0, 2: 50.2})
    assert out["code"] == 0
    summary = json.loads((campaign_dir / "estimate.json").read_text("utf-8"))
    assert summary["capacities"]["main7b"]["method"] == "CLOSED_LOOP_MU16"
    workload = json.loads((campaign_dir / "qualification" / "capacity-workload-main7b.json").read_text("utf-8"))
    assert workload["r0"] is None and workload["bracket_rps"] is None
    assert workload["capacity_method"] == "CLOSED_LOOP_MU16"


# ---- configuration (R5) ----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("name", "expected"),
    [("pilot", (2, 1600)), ("dev", (2, 1600)), ("dev-3b", (2, 1600)), ("main", (2, 1600)),
     ("final", (2, 1600))],  # final: the S6 closing check, sample-size record 2026-12-04 §5;
    # dev, dev-3b, main: two replicates by record 1 of 2026-12-07 §2
)
def test_capacity_qualification_config_values(name: str, expected: tuple[int, int]) -> None:
    cfg = load_campaign(REPO_ROOT / "configs" / f"nvidia-campaign-v4-{name}.toml")
    got = require_capacity_qualification(cfg)
    assert (got.replicates, got.qualification_completions) == expected
    values = cmds.signed_runtime_values(cfg)
    assert values["capacity_qualification_replicates"] == expected[0]
    assert values["capacity_qualification_completions"] == expected[1]


def test_capacity_qualification_config_required(tmp_path: Path) -> None:
    text = (REPO_ROOT / "configs" / "nvidia-campaign-v4-pilot.toml").read_text(encoding="utf-8")
    table = re.compile(r"\[capacity_qualification\]\nreplicates = 2\nqualification_completions = 1600\n")
    assert table.search(text)
    without = tmp_path / "without.toml"
    without.write_text(table.sub("", text), encoding="utf-8")
    cfg = load_campaign(without)  # the loader keeps old v4 contracts readable (rental 1)
    with pytest.raises(ValueError, match="CAPACITY_QUALIFICATION_CONFIG_MISSING"):
        require_capacity_qualification(cfg)
    with pytest.raises(ValueError, match="CAPACITY_QUALIFICATION_CONFIG_MISSING"):
        cmds.signed_runtime_values(cfg)
    for keep in ("replicates = 2\n", "qualification_completions = 1600\n"):
        partial = tmp_path / "partial.toml"
        partial.write_text(table.sub(f"[capacity_qualification]\n{keep}", text), encoding="utf-8")
        with pytest.raises(ValueError, match="CAPACITY_QUALIFICATION_CONFIG_MISSING"):
            load_campaign(partial)
    # the runtime config: no silent default
    for missing in ("capacity_qualification_replicates", "capacity_qualification_completions"):
        rt = {"capacity_qualification_replicates": 2, "capacity_qualification_completions": 1600}
        del rt[missing]
        with pytest.raises(ValueError, match="CAPACITY_QUALIFICATION_CONFIG_MISSING"):
            cq.capacity_qualification_from_runtime_config(rt)
    # a wrong value is INVALID, not MISSING (fix round 1)
    for bad in ({"capacity_qualification_replicates": 3}, {"capacity_qualification_completions": 0},
                {"capacity_qualification_replicates": True}, {"capacity_qualification_completions": "1600"}):
        rt = {"capacity_qualification_replicates": 2, "capacity_qualification_completions": 1600, **bad}
        with pytest.raises(ValueError, match="CAPACITY_QUALIFICATION_CONFIG_INVALID"):
            cq.capacity_qualification_from_runtime_config(rt)
    invalid = tmp_path / "invalid.toml"
    invalid.write_text(table.sub(
        "[capacity_qualification]\nreplicates = 2\nqualification_completions = 1700\n", text), encoding="utf-8")
    with pytest.raises(ValueError, match="CAPACITY_QUALIFICATION_CONFIG_INVALID"):
        load_campaign(invalid)
    assert cq.capacity_qualification_from_runtime_config(
        {"capacity_qualification_replicates": 2, "capacity_qualification_completions": 1600}
    ) == (2, 1600)
    # a production v4 runtime config without the keys is refused with the code
    (tmp_path / "manifest").mkdir()
    (tmp_path / "manifest" / "pilot.toml").write_text(text, encoding="utf-8")
    full = {
        "schema_version": "paper1-nvidia-runtime-config-v1", "campaign_id": PILOT,
        "campaign_config_path": "manifest/pilot.toml", **cmds.signed_runtime_values(load_campaign(
            REPO_ROOT / "configs" / "nvidia-campaign-v4-pilot.toml")),
    }
    cmds.validate_v4_runtime_config(full, tmp_path)
    for missing in ("capacity_qualification_replicates", "capacity_qualification_completions"):
        short = {k: v for k, v in full.items() if k != missing}
        with pytest.raises(ValueError, match="CAPACITY_QUALIFICATION_CONFIG_MISSING"):
            cmds.validate_v4_runtime_config(short, tmp_path)


def test_estimate_refuses_without_the_runtime_config_keys(tmp_path: Path, capsys) -> None:
    seeded, campaign_dir, toml, auth = _seat(tmp_path, rt_cfg={"capacity_qualification_replicates": 1})
    runner = _SyntheticRunner()
    assert _run_estimate(seeded, campaign_dir, toml, auth, capacity_qualification_runner=runner) == 2
    assert "CAPACITY_QUALIFICATION_CONFIG_MISSING" in capsys.readouterr().err
    assert runner.requests == []
    assert not (campaign_dir / "qualification" / "capacity-cl").exists()


# ---- the real path: NvidiaRuntime closed loop on a concurrent fake engine --------------------


class ConcurrentFakeEngine:
    """Stream backend that serves up to 16 requests at once and writes the admission trace.

    A request is QUEUED and FIRST_SCHEDULED in one scheduler step when it arrives and COMPLETED
    a service time later: uniform in 0.2-1.8 x ``service_s``, drawn from the request index (a
    constant time would let the 16 slots complete in waves; the index makes both replicates see
    the same sequence). The running set of every event is the engine's at that step.

    The trace is written by one writer thread, as the real admission collector does (reviewer ruling of
    2026-12-03, after K4 of docs/evidence/k1-k5-2026-12-02): under the engine lock an event only gets its
    ``event_seq`` and is queued, so a slow disk under ``trace_path`` no longer serialises the 16 slots on file
    I/O (K4: 43 req/s with open/append/close under the lock, 295 req/s with a writer). The event order and the
    seq numbers are those of the lock, as before. ``generate`` returns as soon as its COMPLETED event is queued,
    as with the real collector, whose trace lags the response by the writer's flush. Waiting for the event to
    reach disk would leave the slot outside the running set for one flush on a slow disk, so c = 16 would
    almost never be reached (found 2026-12-03: D16 19 of 1 032 on the K1 slow-disk shim).
    """

    honours_send_gate = True

    def __init__(self, trace_path: Path, *, service_s: float = 0.012) -> None:
        self.trace_path = Path(trace_path)
        self.trace_path.write_text("", encoding="utf-8")
        self.service_s = service_s
        self._lock = threading.Lock()
        self._seq = 0
        self._last_ns = 0
        self._count = 0
        self._running: list[str] = []
        self._ids: dict[str, str] = {}
        self.max_running = 0
        self._trace_cv = threading.Condition()
        self._pending: list[str] = []
        self._writer = threading.Thread(target=self._write_trace, name="fake-engine-trace-writer", daemon=True)
        self._writer.start()

    def get_observed_response_id(self, request_id: str) -> str | None:
        with self._lock:
            return self._ids.get(request_id)

    def _now(self) -> int:
        self._last_ns = max(time.perf_counter_ns(), self._last_ns + 1)
        return self._last_ns

    def _write(self, rows: list[dict[str, Any]]) -> None:
        """Queue ``rows`` for the writer thread (called under ``self._lock``, which fixes their order and seq)."""
        lines = []
        for row in rows:
            lines.append(json.dumps({**row, "event_seq": self._seq}, sort_keys=True) + "\n")
            self._seq += 1
        with self._trace_cv:
            self._pending.extend(lines)
            self._trace_cv.notify_all()

    def _write_trace(self) -> None:
        """The writer thread: appends every queued batch, in queue order."""
        while True:
            with self._trace_cv:
                self._trace_cv.wait_for(lambda: bool(self._pending))
                batch, self._pending = self._pending, []
            with self.trace_path.open("a", encoding="utf-8", newline="") as handle:
                handle.write("".join(batch))

    async def generate(self, spec: Any) -> BackendResult:
        request_id = str(spec.request_id)
        send_ns = stamp_send() or time.perf_counter_ns()
        with self._lock:
            self._count += 1
            eng, resp = f"eng-{self._count:07d}", f"chatcmpl-{self._count:07d}"
            self._ids[request_id] = resp
            t_ns = self._now()
            base = {"request_id": request_id, "engine_request_id": eng, "clock_domain_id": CLOCK,
                    "preempted_ids": [], "external_request_id": resp, "log_stats_enabled": True,
                    "monotonic_ns": t_ns, "native_output_envelope_ns": None, "pre_finish_status": None,
                    "terminal_reason": None}
            index = int(request_id.rsplit("-", 1)[1])
            service_s = self.service_s * random.Random(7919 * index + 7).uniform(0.2, 1.8)
            self._running.append(eng)
            self.max_running = max(self.max_running, len(self._running))
            self._write([
                {**base, "event_kind": "QUEUED", "decision_id": None, "running_ids": list(self._running),
                 "waiting_ids": [], "native_queued_ns": t_ns, "native_scheduled_ns": None},
                {**base, "event_kind": "FIRST_SCHEDULED", "decision_id": f"dec-{self._count:07d}",
                 "running_ids": list(self._running), "waiting_ids": [], "native_queued_ns": None,
                 "native_scheduled_ns": t_ns},
            ])
        time.sleep(service_s)  # noqa: ASYNC251 - the runtime runs each request in its own event loop
        with self._lock:
            c_ns = self._now()
            self._running.remove(eng)
            self._write([{**base, "monotonic_ns": c_ns, "event_kind": "COMPLETED", "decision_id": None,
                          "running_ids": list(self._running), "waiting_ids": [], "terminal_reason": "stop",
                          "native_queued_ns": None, "native_scheduled_ns": None,
                          "native_output_envelope_ns": c_ns, "pre_finish_status": "RUNNING"}])
        done_ns = time.perf_counter_ns()
        q_ms, dec_ms = 0.001, self.service_s * 1e3
        return BackendResult(
            request_id=request_id, content="tok!", input_tokens=48, output_tokens_actual=8,
            raw_metrics={"queue_time_ms": q_ms, "time_to_first_token_ms": 1.0, "generation_time_ms": dec_ms},
            client_send_ns=send_ns, client_first_token_ns=done_ns, client_received_ns=done_ns,
            finish_reason="stop", request_status=RequestStatus.COMPLETED,
            raw_usage={"prompt_tokens": 48, "completion_tokens": 8, "total_tokens": 56},
        )


def _drain_runner(run_id: str, _timeout: float) -> dict[str, Any]:
    return {"run_id": run_id, "active_after_drain": 0, "waiting_after_drain": 0, "drained": True}


def _real_path(tmp_path: Path, *, replicates: int, completions: int, service_s: float = 0.012):
    trace = tmp_path / "condition-c-admission.jsonl"
    rt_cfg = {
        "capacity_qualification_replicates": replicates, "capacity_qualification_completions": completions,
        "clock_domain_id": CLOCK, "client_clock_domain_id": CLOCK, "c_admission_log_path": str(trace),
        "a_source_manifest": {"core.py": "a" * 64}, "b_source_manifest": {"core.py": "b" * 64},
        "c_source_manifest": {"core.py": "b" * 64},
    }
    seeded, campaign_dir, toml, auth = _seat(tmp_path, rt_cfg=rt_cfg)
    engine = ConcurrentFakeEngine(trace, service_s=service_s)
    code = _run_estimate(
        seeded, campaign_dir, toml, auth,
        capacity_qualification_backends={"main7b": engine}, drain_runner=_drain_runner,
        release_manifest=seeded.fix.release_path, client_clock_domain_probe=lambda: CLOCK,
    )
    return seeded, campaign_dir, toml, engine, code


def test_closed_loop_capacity_resolves_and_writes_v3(tmp_path: Path) -> None:
    from paper1 import nvidia_raw_evidence as raw_evidence

    _seeded, campaign_dir, _toml, engine, code = _real_path(tmp_path, replicates=2, completions=150,
                                                          service_s=0.06)
    cap = _capacity(campaign_dir)
    assert engine.max_running == 16
    # Two replicates at D16 ~ 150 differ by a few percent from thread timing alone, so agreement
    # is not assumed here (the 3 % / 5 % boundaries are tested on fixed values above): the report
    # status must follow the rule for the measured difference, and estimate must follow the status.
    diff = cap["replicate_relative_diff"]
    assert diff == pytest.approx(cq.relative_difference(*(r["mu16_rps"] for r in cap["replicates"])))
    assert cap["status"] == ("CAPACITY_REPLICATES_DISAGREE" if diff > 0.05 else "RESOLVED")
    assert cap["next_qualification_completions"] == (3200 if diff > 0.03 else 150)
    assert code == (0 if cap["status"] == "RESOLVED" else 2)
    assert (campaign_dir / "estimate.json").exists() == (code == 0)
    assert cap["schema_version"] == "paper1-nvidia-capacity-v3"
    assert cap["method"] == "CLOSED_LOOP_MU16" and cap["qualification_completions"] == 150
    assert [r["seed"] for r in cap["replicates"]] == [1101, 1102]
    budget = cq.qualification_attempt_budget(150)
    for index, rep in enumerate(cap["replicates"], start=1):
        assert rep["status"] == "RESOLVED" and rep["d16"] >= 150
        assert rep["attempted_requests"] < budget  # stopped at D16 = n, not at the budget
        assert rep["completion_ratio"] == 1.0
        assert set(rep) >= {
            "seed", "d16", "tau16_s", "mu16_rps", "completions", "completion_ratio", "reuse_factor",
            "share_completions_at_k", "share_time_at_k", "mu16_first_half_rps", "mu16_second_half_rps",
            "halves_relative_diff", "halves_note", "evidence_sha256",
        }
        rep_dir = campaign_dir / "qualification" / "capacity-cl" / "main7b" / f"rep{index}"
        for name in ("bundle.json", "observations.json", "drain-evidence.json", "warmup-evidence.json",
                     "boot-id.json", "generation-params.json", "run-timings.json",
                     "evidence/admission-trace.jsonl", "evidence/output-text.jsonl.gz"):
            assert (rep_dir / name).is_file(), name
        import hashlib

        assert rep["evidence_sha256"] == hashlib.sha256((rep_dir / "bundle.json").read_bytes()).hexdigest()
        assert raw_evidence.verify_run_evidence(rep_dir).ok
        bundle = json.loads((rep_dir / "bundle.json").read_text("utf-8"))
        assert bundle["outcome"]["adapter_kind"] == "closed_loop"
        assert bundle["outcome"]["concurrency_target"] == 16
    # nothing of the qualification is in the collect trees
    assert not (campaign_dir / "raw").exists() or not any((campaign_dir / "raw").iterdir())
    assert not (campaign_dir / "manifest" / "launcher.lock.json").exists()
    # the mark-balanced order really went to the engine: every block of 4 has the four marks
    rep_dir = campaign_dir / "qualification" / "capacity-cl" / "main7b" / "rep1"
    obs = json.loads((rep_dir / "observations.json").read_text("utf-8"))["observations"]
    prompts = [o["prompt_id"] for o in sorted(obs, key=lambda o: int(o["request_index"]))]
    for start in range(0, len(prompts) - 3, 4):
        assert len({p.split("-")[1] for p in prompts[start : start + 4]}) == 4
    report = capacity_report_from_dict(cap)  # digest verified, whatever the status
    assert report.status == cap["status"]


def test_real_path_stops_at_d16_equal_n(tmp_path: Path) -> None:
    """n = 1 600, budget 3 432 (ruling P12), and the run stops as soon as D16 reaches n.

    The budget needs a share of completions at c = 16 of at least 1600 / 3316 = 0.483. The fake
    engine's share depends on its service time against the runtime's refill gap (about 0.64 at
    0.1 s, close to the pilot's 0.69)."""
    _seeded, campaign_dir, _toml, _engine, code = _real_path(tmp_path, replicates=1, completions=1600,
                                                             service_s=0.10)
    cap = _capacity(campaign_dir)
    assert code == 0, cap
    rep = cap["replicates"][0]
    assert rep["attempt_budget"] == 3432  # by controller ruling P12 (R1 intent: never UNRESOLVED on a paid pod)
    assert 1600 <= rep["d16"] <= 1600 + 16
    assert rep["attempted_requests"] < 3432 and rep["stopped_early"] is True


# ---- old artifacts (review focus 2) ----------------------------------------------------------


def _rental1_or_skip() -> Path:
    if not (RENTAL1 / "analysis-extract-001").is_dir():
        if gate_mode():
            pytest.fail(f"rental-1 export missing under --gate: {RENTAL1}")
        pytest.skip(f"rental-1 export not present: {RENTAL1}")
    return RENTAL1


def test_v2_capacity_reports_still_load() -> None:
    root = _rental1_or_skip() / "analysis-extract-001" / "qualification"
    for model in ("main7b", "external3b"):
        body = json.loads((root / f"capacity-{model}.json").read_text(encoding="utf-8"))
        assert body["schema_version"] == "paper1-nvidia-capacity-v2"
        report = capacity_report_from_dict(body)
        assert report.status == "RESOLVED" and report.lambda_cap_hat == body["lambda_cap_hat_rps"]
        assert cal.capacity_report_to_dict(report) == body


def test_rental1_measurement_report_unchanged() -> None:
    from analysis.preregistered import measurement_report_v4 as report_mod

    root = _rental1_or_skip()
    report = report_mod.build_report(root / "analysis-extract-001", root / "analysis-extract-001" / "workload")
    expected = json.loads((root / "reports-001" / "measurement_report_v4.json").read_text(encoding="utf-8"))

    # New sections added after the export was written (reviewer ruling 2026-12-08 (second) Q21):
    # evidence_integrity (top level): sample-size record §6D.5 (F3) and §6D.6 (G4);
    # summary.integrity_failures: sample-size record §6D.5 (F3) and §6D.6 (G4).
    new_paths = {("evidence_integrity",), ("summary", "integrity_failures")}

    def strip(value: Any, path: tuple[str, ...] = ()) -> Any:  # code hashes may differ between the export and this tree
        if isinstance(value, dict):
            # send_to_queued: by the signed uniform-cap amendment C2 (2026-11-25), a new per-run section
            # budget_record: a new per-run information section by the signed D4 note §7 (2026-11-29)
            return {k: strip(v, (*path, k)) for k, v in value.items()
                    if "code_sha" not in k and "source_sha" not in k
                    and k not in {"send_to_queued", "budget_record"}
                    and (*path, k) not in new_paths}
        if isinstance(value, list):
            return [strip(v, path) for v in value]
        return value

    new = json.loads(json.dumps(report))
    # the two new sections exist in the new report and not in the old one, so skipping them hides
    # no old value
    assert "evidence_integrity" in new and "integrity_failures" in new["summary"]
    assert "evidence_integrity" not in expected and "integrity_failures" not in expected["summary"]
    # every other old value is identical
    assert strip(new) == strip(expected)
