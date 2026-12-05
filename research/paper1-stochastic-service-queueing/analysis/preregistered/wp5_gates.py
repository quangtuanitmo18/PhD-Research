"""WP5 Q1-state qualification gates from DEV data (signed WP5 record ``WP5_RECORD`` §3; sample-size record
2026-12-04 §6A.4, item 14).

- **G2 (K semantics)** from the admission traces of the OPEN-DEV runs of the main model (TRAIN and
  SELECTION): (a) the running set never exceeds the configured ceiling ``K_CONFIGURED``; (b) the pooled
  fraction of scheduler decisions that leave a request waiting while fewer than K requests run is at most
  ``DELTA_BLK``, else K is estimated as the largest running set seen and the record is re-signed; (c) per
  cell, the fraction of attempts with a preemption is at most ``DELTA_PRE``, else the cell is out of scope.
- **G3 support** (rule F3): the largest c such that every level 1..c has at least ``N_MIN`` completed
  NATURAL_EOS TRAIN rows (the rows of ``coverage_gates_v4.coverage_rows``).

Thresholds are the signed values (WP5 record §3, chosen 2026-11-11); nothing here changes them. Rows are
read through ``campaign_rows.load_rows`` with TRAIN and SELECTION only; ``sealed-final/`` is never opened
and nothing is fitted. Gate outcomes are one of ``PASS``, ``FAIL``, ``INCONCLUSIVE``, ``NOT_EVALUATED``.
"""

from __future__ import annotations

from collections.abc import Collection, Mapping, Sequence
from pathlib import Path
from typing import Any, Final

WP5_RECORD: Final = "docs/decisions/2026-11-11-paper1-wp5-q1-state-contract.md"
N_MIN: Final = 100
DELTA_BLK: Final = 0.05
DELTA_PRE: Final = 0.01
K_CONFIGURED: Final = 16
PASS, FAIL, INCONCLUSIVE, NOT_EVALUATED = "PASS", "FAIL", "INCONCLUSIVE", "NOT_EVALUATED"
OUTCOMES: Final = (PASS, FAIL, INCONCLUSIVE, NOT_EVALUATED)
OPEN_DEV_STAGE: Final = "OPEN-DEV"
MAIN_MODEL: Final = "main7b"
_JOIN_WAITING: Final = frozenset({"QUEUED", "PREEMPTED"})
_LEAVE_WAITING: Final = frozenset({"FIRST_SCHEDULED", "READMITTED", "COMPLETED", "CANCELLED", "FAILED"})


def k_semantics(
    events: Sequence[Mapping[str, Any]], *, initial_running_ids: Collection[str] = (), k: int = K_CONFIGURED,
) -> dict[str, int]:
    """Scheduler decisions, blocked decisions and the largest running set of one admission trace.

    A decision is a maximal run of consecutive events with equal ``monotonic_ns``; the running set
    after it is the group's last ``running_ids``. The waiting set gains QUEUED and PREEMPTED ids and
    loses FIRST_SCHEDULED, READMITTED, COMPLETED, CANCELLED and FAILED ids. A decision is blocked when,
    after the group, a request waits while fewer than ``k`` run. The initial running set counts toward
    ``max_running``.
    """
    waiting: set[str] = set()
    running_count = len(set(initial_running_ids))
    max_running = running_count
    decisions = blocked = 0
    previous: int | None = None
    i, n = 0, len(events)
    while i < n:
        t_ns = events[i].get("monotonic_ns")
        if isinstance(t_ns, bool) or not isinstance(t_ns, int):
            raise ValueError(f"event {i}: monotonic_ns must be an int, got {t_ns!r}")  # noqa: TRY004 (malformed trace)
        if previous is not None and t_ns < previous:
            raise ValueError(f"event {i}: monotonic_ns goes backwards")
        previous = t_ns
        j = i
        while j < n and events[j].get("monotonic_ns") == t_ns:
            event = events[j]
            kind = event.get("event_kind")
            rid = event.get("engine_request_id")
            if kind == "QUEUED" and rid is None:
                raise ValueError(f"event {j}: QUEUED event without engine_request_id")
            running = event.get("running_ids")
            if not isinstance(running, Sequence) or isinstance(running, str):
                raise ValueError(f"event {j}: running_ids must be a list")  # noqa: TRY004 (malformed trace)
            if kind in _JOIN_WAITING:
                waiting.add(str(rid))
            elif kind in _LEAVE_WAITING and rid is not None:
                waiting.discard(str(rid))
            running_count = len(set(running))
            j += 1
        decisions += 1
        max_running = max(max_running, running_count)
        if waiting and running_count < k:
            blocked += 1
        i = j
    return {"decisions": decisions, "blocked_decisions": blocked, "max_running": max_running}


def g2_k_semantics(cells: Mapping[str, Sequence[Mapping[str, int]]]) -> dict[str, Any]:
    """WP5 G2 (a)-(c) on per-run summaries grouped by cell."""
    runs = [r for cell_runs in cells.values() for r in cell_runs]
    decisions = sum(int(r["decisions"]) for r in runs)
    blocked = sum(int(r["blocked_decisions"]) for r in runs)
    max_running = max((int(r["max_running"]) for r in runs), default=None)
    preempted_fraction: dict[str, float | None] = {}
    for cell, cell_runs in sorted(cells.items()):
        attempts = sum(int(r["attempts"]) for r in cell_runs)
        pre = sum(int(r["preempted_attempts"]) for r in cell_runs)
        preempted_fraction[cell] = pre / attempts if attempts else None
    base = {"thresholds": {"k_configured": K_CONFIGURED, "delta_blk": DELTA_BLK, "delta_pre": DELTA_PRE},
            "decisions": decisions, "blocked_decisions": blocked, "max_running": max_running,
            "preempted_fraction_by_cell": preempted_fraction, "record": WP5_RECORD}
    if max_running is None or decisions == 0 or any(v is None for v in preempted_fraction.values()):
        return {**base, "outcome": NOT_EVALUATED, "k_origin": None, "K": None, "resign_required": None,
                "blocked_fraction": None, "out_of_scope_cells": [],
                "reason": "no OPEN-DEV decisions or attempts to evaluate"}
    a_holds = max_running <= K_CONFIGURED
    blocked_fraction = blocked / decisions
    configured = blocked_fraction <= DELTA_BLK
    out_of_scope = [c for c, f in preempted_fraction.items() if f is not None and f > DELTA_PRE]
    return {
        **base,
        "outcome": PASS if a_holds else FAIL,
        "a_running_within_ceiling": a_holds,
        "blocked_fraction": blocked_fraction,
        "k_origin": "CONFIGURED" if configured else "ESTIMATED",
        "K": K_CONFIGURED if configured else max_running,
        "resign_required": not configured,
        "out_of_scope_cells": out_of_scope,
    }


def g3_support(train_rows: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Rule F3: the largest c with at least ``N_MIN`` completed NATURAL_EOS TRAIN rows at every level 1..c."""
    counts: dict[int, int] = dict.fromkeys(range(1, K_CONFIGURED + 1), 0)
    for row in train_rows:
        if str(row.get("generation_mode", "NATURAL_EOS")) != "NATURAL_EOS" or row.get("c_adm") is None:
            continue
        level = int(row["c_adm"])
        counts[level] = counts.get(level, 0) + 1
    supported = 0
    while counts.get(supported + 1, 0) >= N_MIN:
        supported += 1
    return {"max_supported_c_adm": supported, "counts": dict(sorted(counts.items())), "n_min": N_MIN,
            "rule": "WP5 record F3 (contiguous coverage)"}


def dev_wp5_inputs(campaign_dir: Path, asset_root: Path) -> dict[str, Any]:
    """G2 from the main model's OPEN-DEV traces (TRAIN and SELECTION) and G3 support from TRAIN rows."""
    from analysis.preregistered.campaign_rows import load_rows
    from analysis.preregistered.coverage_gates_v4 import coverage_rows
    from analysis.preregistered.raw_bundle_fields_v4 import read_raw_fields

    campaign_dir, asset_root = Path(campaign_dir), Path(asset_root)
    loaded = load_rows(campaign_dir, asset_root, splits=["TRAIN", "SELECTION"])
    raws = read_raw_fields(campaign_dir, loaded)
    split_of = {row.run_id: row.split for row in loaded.rows}
    cells: dict[str, list[dict[str, int]]] = {}
    runs: dict[str, dict[str, Any]] = {}
    rejected: list[dict[str, str]] = []
    for run_id in loaded.used_runs:
        meta = loaded.run_meta[run_id]
        if meta.get("stage") != OPEN_DEV_STAGE or meta.get("model_id") != MAIN_MODEL:
            continue
        raw = raws[run_id]
        if raw.trace_events is None:
            rejected.append({"run_id": run_id, "reason": raw.trace_problem or "no admission trace"})
            continue
        if raw.preempted_rows is None:
            rejected.append({"run_id": run_id, "reason": "a request row has no preemption_count"})
            continue
        try:
            summary = k_semantics(raw.trace_events, initial_running_ids=raw.initial_running_ids)
        except ValueError as exc:
            rejected.append({"run_id": run_id, "reason": f"admission trace: {exc}"})
            continue
        entry = {**summary, "attempts": raw.request_rows, "preempted_attempts": raw.preempted_rows}
        cell = str(meta.get("cell_id"))
        cells.setdefault(cell, []).append(entry)
        runs[run_id] = {"cell_id": cell, "split": split_of.get(run_id), **entry}
    g2 = g2_k_semantics(cells)
    if rejected:
        g2 = {**g2, "outcome": NOT_EVALUATED, "reason": "an OPEN-DEV run could not be evaluated"}
    g2["runs"] = runs
    g2["rejected_runs"] = rejected
    g2["excluded_runs"] = list(loaded.excluded)
    train = coverage_rows(loaded, model_id=MAIN_MODEL)
    return {
        "g2": g2,
        "g3_support": g3_support(train),
        "ledger_sha256": loaded.ledger_sha256,
        "asset_manifest_sha256": loaded.asset_manifest_sha256,
    }
