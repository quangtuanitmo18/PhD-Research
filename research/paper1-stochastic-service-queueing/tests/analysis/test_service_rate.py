"""v4 S1: service-rate estimator mu_hat(c) from engine admission events (DR-2 section 2.1)."""

from __future__ import annotations

import json
import math
import random
from pathlib import Path
from typing import Any

import pytest

from analysis.main import service_rate as sr
from analysis.main.length_model import FinalSplitLeakageError, SplitIsolationError

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "v4_reference"
S = 1_000_000_000


class Log:
    """Builds an event log in the AdmissionEvent shape; one call is one scheduler step."""

    def __init__(self, domain: str = "clock-a") -> None:
        self.events: list[dict[str, Any]] = []
        self.running: list[str] = []
        self.domain = domain

    def step(self, t_s: float, *changes: tuple[str, str]) -> Log:
        for kind, rid in changes:
            if kind in ("FIRST_SCHEDULED", "READMITTED"):
                self.running.append(rid)
            elif kind != "QUEUED" and rid in self.running:
                self.running.remove(rid)
        snapshot = tuple(self.running)
        for kind, rid in changes:
            self.events.append(
                {
                    "event_kind": kind,
                    "monotonic_ns": round(t_s * S),
                    "clock_domain_id": self.domain,
                    "engine_request_id": rid,
                    "running_ids": snapshot,
                }
            )
        return self


def _simple_log() -> Log:
    # c(t): 0 on [0,1), 1 on [1,2), 2 on [2,4), 1 on [4,7), 0 after 7.
    return (
        Log()
        .step(0.5, ("QUEUED", "a"))
        .step(1.0, ("FIRST_SCHEDULED", "a"))
        .step(2.0, ("FIRST_SCHEDULED", "b"))
        .step(4.0, ("COMPLETED", "a"))
        .step(7.0, ("COMPLETED", "b"))
    )


def test_trajectory_and_counts_by_hand() -> None:
    log = _simple_log()
    window = sr.Window(0, 10 * S)
    assert sr.running_trajectory(log.events, window) == [
        (0.0, 0.5, 0), (0.5, 1.0, 0), (1.0, 2.0, 1), (2.0, 4.0, 2), (4.0, 7.0, 1), (7.0, 10.0, 0)
    ]
    counts = sr.occupancy_counts(log.events, window, 4)
    assert counts == {1: (1, pytest.approx(4.0)), 2: (1, pytest.approx(2.0)), 3: (0, 0.0), 4: (0, 0.0)}
    # Window (R2.3): only time and completions inside it count; the state at its start is replayed.
    inner = sr.occupancy_counts(log.events, sr.Window(3 * S, 6 * S), 4)
    assert inner == {1: (0, pytest.approx(2.0)), 2: (1, pytest.approx(1.0)), 3: (0, 0.0), 4: (0, 0.0)}
    # A completion exactly at the window end counts; one exactly at its start does not.
    edge = sr.occupancy_counts(log.events, sr.Window(4 * S, 7 * S), 4)
    assert edge[1] == (1, pytest.approx(3.0)) and edge[2] == (0, 0.0)


def test_preemption_cancel_and_failure_end_a_residence_without_a_death() -> None:
    log = (
        Log()
        .step(0.0, ("FIRST_SCHEDULED", "a"), ("FIRST_SCHEDULED", "b"), ("FIRST_SCHEDULED", "c"))
        .step(1.0, ("PREEMPTED", "a"))
        .step(2.0, ("READMITTED", "a"))
        .step(3.0, ("CANCELLED", "b"))
        .step(4.0, ("FAILED", "c"))
        .step(6.0, ("COMPLETED", "a"))
    )
    counts = sr.occupancy_counts(log.events, sr.Window(-1, 10 * S), 4)
    assert counts[3] == (0, pytest.approx(2.0))  # [0,1) and [2,3)
    assert counts[2] == (0, pytest.approx(2.0))  # [1,2) and [3,4)
    assert counts[1] == (1, pytest.approx(2.0))  # [4,6), the only death


def test_simultaneous_completions_belong_to_the_count_before_the_step() -> None:
    log = (
        Log()
        .step(0.0, ("FIRST_SCHEDULED", "a"), ("FIRST_SCHEDULED", "b"), ("FIRST_SCHEDULED", "c"))
        .step(2.0, ("COMPLETED", "a"), ("COMPLETED", "b"))
        .step(5.0, ("COMPLETED", "c"))
    )
    counts = sr.occupancy_counts(log.events, sr.Window(-1, 10 * S), 3)
    assert counts == {1: (1, pytest.approx(3.0)), 2: (0, 0.0), 3: (2, pytest.approx(2.0))}


def test_reconstruction_gate() -> None:
    window = sr.Window(0, 10 * S)
    good = _simple_log().events
    assert sr.occupancy_counts(good, window, 2, known_ids={"a", "b"})[2][0] == 1

    with pytest.raises(sr.TrajectoryIntegrityError, match="unknown request id"):
        sr.occupancy_counts(good, window, 2, known_ids={"a"})

    mixed = [dict(e) for e in good]
    mixed[3]["clock_domain_id"] = "clock-b"
    with pytest.raises(sr.TrajectoryIntegrityError, match="second clock domain"):
        sr.occupancy_counts(mixed, window, 2)

    # A missing COMPLETED event: the next snapshot no longer matches the replayed set.
    missing = [e for e in good if not (e["event_kind"] == "COMPLETED" and e["engine_request_id"] == "a")]
    with pytest.raises(sr.TrajectoryIntegrityError, match="does not match"):
        sr.occupancy_counts(missing, window, 2)

    wrong = [dict(e) for e in good]
    wrong[2]["running_ids"] = ("a",)
    with pytest.raises(sr.TrajectoryIntegrityError, match="does not match"):
        sr.occupancy_counts(wrong, window, 2)

    backwards = [good[1], good[0]]
    with pytest.raises(sr.TrajectoryIntegrityError, match="backwards"):
        sr.running_trajectory(backwards, window)

    with pytest.raises(sr.TrajectoryIntegrityError, match="exceeds K"):
        sr.occupancy_counts(good, window, 1)

    odd = [dict(good[0], event_kind="SOMETHING_ELSE")]
    with pytest.raises(sr.TrajectoryIntegrityError, match="unknown event_kind"):
        sr.running_trajectory(odd, window)

    twice = Log().step(0.0, ("FIRST_SCHEDULED", "a")).events
    twice.append(dict(twice[0], monotonic_ns=S))
    with pytest.raises(sr.TrajectoryIntegrityError, match="admitted while running"):
        sr.running_trajectory(twice, window)

    with pytest.raises(ValueError):
        sr.Window(5, 5)


def _run(run_id: str, counts: dict[int, tuple[int, float]], split: str = "TRAIN") -> dict[str, Any]:
    return {"run_id": run_id, "split": split, "counts": counts}


def test_pooling_sums_completions_and_time() -> None:
    a = _run("r1", {1: (2000, 1000.0), 2: (1800, 500.0)})
    b = _run("r2", {1: (1000, 520.0), 2: (1500, 400.0)})
    est = sr.estimate_mu([a, b], 2)
    assert est.completions == (3000, 3300) and est.time_s == (1520.0, 900.0)
    assert est.raw == (pytest.approx(3000 / 1520.0), pytest.approx(3300 / 900.0))
    assert est.rel_se == (pytest.approx(1 / math.sqrt(3000)), pytest.approx(1 / math.sqrt(3300)))
    assert est.status == "QUALIFIED" and est.n_runs == 2 and not est.isotonic_changed
    assert est.rates() == est.raw
    assert est.to_payload()["levels"][1]["used"] == est.used[1]  # type: ignore[index]


def test_isotonic_regression_on_a_hand_case() -> None:
    assert sr.pava_non_decreasing([1.0, 3.0, 2.0, 4.0], [1.0, 1.0, 1.0, 1.0]) == [1.0, 2.5, 2.5, 4.0]
    assert sr.pava_non_decreasing([3.0, 1.0], [3.0, 1.0]) == [2.5, 2.5]  # weighted mean
    assert sr.pava_non_decreasing([1.0, 2.0, 3.0], [5.0, 1.0, 2.0]) == [1.0, 2.0, 3.0]
    with pytest.raises(ValueError):
        sr.pava_non_decreasing([1.0], [0.0])
    # mu_hat = (2.0, 4.0, 3.0, 5.0) with times (1000, 500, 1500, 800): levels 2 and 3 pool to 3.25.
    counts = {1: (2000, 1000.0), 2: (2000, 500.0), 3: (4500, 1500.0), 4: (4000, 800.0)}
    est = sr.estimate_mu([_run("r1", counts)], 4)
    assert est.isotonic_changed
    assert est.isotonic == (2.0, pytest.approx(3.25), pytest.approx(3.25), 5.0)
    assert est.used == est.isotonic and est.raw[1] == 4.0


def test_precision_gate_interpolation_and_qualification() -> None:
    assert sr.CL_LEVELS == (1, 2, 4, 8, 12, 16)
    assert (sr.MIN_COMPLETIONS_CL_LEVEL, sr.MIN_COMPLETIONS_OTHER_LEVEL) == (1600, 200)
    # Level 3 (not a CL level) has 150 < 200 completions; level 2 (CL) has 1500 < 1600.
    counts = {1: (1600, 1600.0), 2: (1500, 750.0), 3: (150, 50.0), 4: (1600, 400.0)}
    est = sr.estimate_mu([_run("r1", counts)], 4, lambda_cap_rps=4.2)
    assert est.min_completions == (1600, 1600, 200, 1600)
    assert est.passes_precision == (True, False, False, True)
    assert est.interpolated_levels == (2, 3) and est.status == "QUALIFIED"
    assert est.used == (1.0, pytest.approx(2.0), pytest.approx(3.0), 4.0)  # linear between 1 and 4
    assert est.raw[2] == pytest.approx(3.0)
    assert est.capacity_relative_gap == pytest.approx(0.2 / 4.2) and est.capacity_consistent is True
    assert sr.estimate_mu([_run("r1", counts)], 4, lambda_cap_rps=5.0).capacity_consistent is False
    assert sr.estimate_mu([_run("r1", counts)], 4).capacity_consistent is None
    # Below the lowest passing level the lower anchor is mu(0) = 0.
    low = {1: (100, 100.0), 2: (1600, 800.0)}
    assert sr.estimate_mu([_run("r1", low)], 2).used == (pytest.approx(1.0), 2.0)
    # Level K failing: not qualified, no rates.
    top = {1: (1600, 1600.0), 2: (1599, 800.0)}
    bad = sr.estimate_mu([_run("r1", top)], 2)
    assert bad.status == "NOT_QUALIFIED" and bad.used == (None, None)
    with pytest.raises(ValueError, match="not qualified"):
        bad.rates()


def test_estimation_refuses_selection_and_final_runs() -> None:
    counts = {1: (1600, 1600.0)}
    with pytest.raises(SplitIsolationError):
        sr.estimate_mu([_run("r1", counts, split="SELECTION")], 1)
    with pytest.raises(FinalSplitLeakageError):
        sr.estimate_mu([_run("r1", counts), _run("r2", counts, split="FINAL")], 1)
    with pytest.raises(SplitIsolationError):
        sr.estimate_mu([{"run_id": "r1", "counts": counts}], 1)
    with pytest.raises(ValueError):
        sr.estimate_mu([], 1)
    with pytest.raises(ValueError, match="unique"):
        sr.estimate_mu([_run("r1", counts), _run("r1", counts)], 1)
    with pytest.raises(ValueError, match="levels"):
        sr.estimate_mu([_run("r1", counts)], 2)


@pytest.mark.parametrize("world", ["W1", "W2", "W3"])
def test_raw_and_isotonic_estimates_match_the_reference(world: str) -> None:
    table = json.loads((FIXTURES / "mu_hat.json").read_bytes())
    rows = [dict(zip(table["columns"], r, strict=True)) for r in table["rows"] if r[0] == world]
    rows.sort(key=lambda r: r["c"])
    counts = {r["c"]: (int(r["D_c"]), float(r["tau_c_s"])) for r in rows}
    est = sr.estimate_mu([_run("pooled", counts)], 16)
    for row, raw, rel, iso in zip(rows, est.raw, est.rel_se, est.isotonic, strict=True):
        assert raw == pytest.approx(row["mu_hat"], rel=1e-12)
        assert rel == pytest.approx(row["rel_se"], rel=1e-12)
        assert iso == pytest.approx(row["mu_iso"], rel=1e-12)
    if est.status == "QUALIFIED" and not est.interpolated_levels:
        for row, used in zip(rows, est.used, strict=True):
            assert used == pytest.approx(row["mu_used"], rel=1e-12)


def test_recovers_known_rates_from_a_simulated_birth_death_log() -> None:
    """A closed-loop birth-death chain with known mu(c) and exponential think times (competing
    clocks): the event-level estimate is within 3 SE at every level with enough completions."""
    truth = (1.0, 1.7, 2.2, 2.5)
    rng = random.Random(20261115)
    runs = []
    for run_index, level in enumerate((1, 2, 3, 4, 1, 2, 3, 4)):
        log, now, next_id = Log(), 0.0, 0
        active: list[str] = []
        changes = []
        for _ in range(level):
            active.append(f"q{next_id}")
            changes.append(("FIRST_SCHEDULED", f"q{next_id}"))
            next_id += 1
        log.step(now, *changes)
        pending = 0  # replacements in their think time (rate 50 each)
        completed = 0
        while completed < 2500:
            death_rate = truth[len(active) - 1] if active else 0.0
            total = death_rate + 50.0 * pending
            now += rng.expovariate(total)
            if rng.random() * total < death_rate:
                leaving = active.pop(rng.randrange(len(active)))
                log.step(now, ("COMPLETED", leaving))
                completed += 1
                pending += 1
            else:
                pending -= 1
                active.append(f"q{next_id}")
                log.step(now, ("FIRST_SCHEDULED", f"q{next_id}"))
                next_id += 1
        counts = sr.occupancy_counts(log.events, sr.Window(-1, round(now * S) + 1), 4)
        runs.append(_run(f"cl-{run_index}", counts))
    est = sr.estimate_mu(runs, 4)
    for c, true_rate in enumerate(truth, start=1):
        d_c = est.completions[c - 1]
        if d_c < 200:
            continue
        estimate = est.raw[c - 1]
        assert abs(estimate - true_rate) <= 3.0 * estimate / math.sqrt(d_c), (c, estimate, true_rate)
    assert est.completions[3] >= 1600 and est.status == "QUALIFIED"
