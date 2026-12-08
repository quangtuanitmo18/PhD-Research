"""TRAIN / SELECTION rows for ``fit_length``, ``fit_service``, ``select_service_family``, ``fit_s0``.

Signed choices (spec §5): C1 constant task class; C2 ``input_tokens`` from the inventory (prompt
bank, tokenizer-gate recount), with the count of rows where the engine's usage differs reported;
C3 rows with N = 0 or N > M are passed through (``fit_length`` refuses them) and counted first;
C4 a row is usable when ``request_status == COMPLETED`` and ``S_ms`` is present; FIXED_LENGTH rows
whose fixed length was not achieved are excluded and counted. Only usable rows are returned
(the fitting functions require ``service_s > 0`` on every row); the rest are counted per run.
"""

from __future__ import annotations

import hashlib
import math
from collections import Counter
from collections.abc import Collection, Mapping, Sequence
from pathlib import Path
from typing import Any

from analysis.adapter.common import (
    OPEN_LOOP_MODES,
    TASK_CLASS,
    canonical_bytes,
    ms_to_s,
    plan_field,
)


def _check_plan(row: Any, plan: Any) -> None:
    for name, have in (("stage", row.stage), ("cell_id", row.cell_id), ("model_id", row.model_id)):
        want = plan_field(plan, name)
        if have != want:
            raise ValueError(f"{row.run_id}: bundle {name} {have!r} differs from the campaign plan {want!r}")


def model_rows(
    campaign_dir: Path, asset_root: Path, *, splits: Collection[str], plans: Mapping[str, Any]
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    from analysis.preregistered.campaign_rows import load_rows

    if "FINAL" in {str(s).upper() for s in splits}:
        raise ValueError("model rows are TRAIN or SELECTION only")
    loaded = load_rows(campaign_dir, asset_root, splits=splits)
    return _rows_from_loaded(loaded, splits=splits, plans=plans)


def _rows_from_loaded(
    loaded: Any, *, splits: Collection[str], plans: Mapping[str, Any]
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    out: list[dict[str, Any]] = []
    dropped: Counter[str] = Counter()
    usage_mismatch = 0
    support_violations = 0
    for r in loaded.rows:
        plan = plans.get(r.run_id)
        if plan is None:
            raise ValueError(f"{r.run_id}: run not in the campaign config")
        _check_plan(r, plan)
        if r.request_status != "COMPLETED":
            dropped[f"{r.run_id}|status {r.request_status}"] += 1
            continue
        if r.s_ms is None:
            dropped[f"{r.run_id}|S_ms missing"] += 1
            continue
        if r.generation_mode == "FIXED_LENGTH" and r.fixed_length_achieved is not True:
            dropped[f"{r.run_id}|fixed length not achieved"] += 1
            continue
        if r.input_tokens is None or r.c_adm is None:
            raise ValueError(f"{r.run_id}: attempt {r.attempt_index} lacks input_tokens or C_adm")
        if r.q_adm is None:
            # WP5 F4/F12 (reviewer ruling 2026-12-07 C.3): a missing Q_adm is refused like a
            # missing C_adm, never read as 0 (that would invent support at q = 0).
            raise ValueError(f"{r.run_id}: attempt {r.attempt_index} lacks Q_adm")
        n = r.output_tokens_actual
        if n is None or n < 1 or n > r.output_tokens_max:
            support_violations += 1
        if r.usage_input_tokens is not None and r.usage_input_tokens != r.input_tokens:
            usage_mismatch += 1
        arrival_mode = str(plan_field(plan, "arrival_mode"))
        # DR-2 R4.4 point 1 (reviewer ruling 2026-12-07 C.2 A4): the planned load of an open-loop
        # row is the run plan's rho_nominal; a closed-loop or sequential row has no planned load.
        rho_target = plan_field(plan, "rho_nominal") if arrival_mode in OPEN_LOOP_MODES else None
        out.append(
            {
                "run_id": r.run_id,
                "request_id": f"{r.run_id}-measurement-{r.attempt_index:05d}",
                "split": r.split,
                "stage": r.stage,
                "cell_id": r.cell_id,
                "seed": r.seed,
                "model_id": r.model_id,
                "arrival_mode": arrival_mode,
                "rho_target": None if rho_target is None else float(rho_target),
                "generation_mode": r.generation_mode,
                "task_class": TASK_CLASS,
                "input_tokens": r.input_tokens,
                "output_max_tokens": r.output_tokens_max,
                "output_tokens": n,
                "c_adm": r.c_adm,
                "q_adm": r.q_adm,
                "service_s": ms_to_s(r.s_ms),
                "completed": True,
                "state_qualified": r.state_qualified is True,
            }
        )
    report = {
        "splits": sorted({str(s).upper() for s in splits}),
        "runs_used": loaded.used_runs,
        "runs_excluded": loaded.excluded,
        "rows_returned": len(out),
        "rows_dropped": dict(sorted(dropped.items())),
        "gap1_support_violations": support_violations,
        "usage_input_tokens_mismatch": usage_mismatch,
        "ledger_sha256": loaded.ledger_sha256,
        "asset_manifest_sha256": loaded.asset_manifest_sha256,
        "inventory_sha256": loaded.inventory_sha256,
    }
    return out, report


# ------------------------------------------------------------------------------------------------
# v4 (Plan D Task 1; H3 amendment 2026-12-07 §2.3, §8 point 2, §9; reviewer ruling 2026-12-08)

FIRST_SCHEDULED = "FIRST_SCHEDULED"
COMPLETED = "COMPLETED"


def _attempt_of(request_id: str) -> int:
    return int(str(request_id).rsplit("-", 1)[-1])


def _run_admissions(raw: Any) -> tuple[dict[int, dict[str, Any]], list[dict[str, Any]], dict[str, Any]]:
    """Engine admission and finish times of one run's measurement requests, from its trace segment.

    Returns (times by attempt index, the run's FIRST_SCHEDULED admissions, an audit record). Only
    FIRST_SCHEDULED and COMPLETED events count; READMITTED never sets an admission time (H3 §2.4).
    Events of engine requests that are not this run's measurement requests (warm-up, other runs) are
    counted in the audit and never used (H3 §2.4).
    """
    audit: dict[str, Any] = {"trace_problem": raw.trace_problem}
    if raw.trace_events is None:
        return {}, [], audit
    engine_by_attempt: dict[int, str] = {}
    measurement: set[str] = set()
    for attempt, engine in raw.engine_request_id_by_attempt:
        if attempt in engine_by_attempt or engine in measurement:
            raise ValueError(f"{raw.run_id}: request rows repeat attempt {attempt} or engine request {engine}")
        engine_by_attempt[attempt] = engine
        measurement.add(engine)
    first: dict[str, tuple[int | None, str | None]] = {}
    finish: dict[str, int | None] = {}
    foreign = 0
    for event in raw.trace_events:
        kind = event.get("event_kind")
        if kind not in (FIRST_SCHEDULED, COMPLETED):
            continue
        engine = str(event.get("engine_request_id"))
        if engine not in measurement:
            foreign += 1
            continue
        if kind == FIRST_SCHEDULED:
            if engine in first:
                raise ValueError(f"{raw.run_id}: engine request {engine} has two FIRST_SCHEDULED events")
            ns = event.get("native_scheduled_ns")
            decision = event.get("decision_id")
            first[engine] = (ns if type(ns) is int else None, None if decision is None else str(decision))
        else:
            if engine in finish:
                raise ValueError(f"{raw.run_id}: engine request {engine} has two COMPLETED events")
            ns = event.get("native_output_envelope_ns")
            finish[engine] = ns if type(ns) is int else None
    times: dict[int, dict[str, Any]] = {}
    for attempt, engine in engine_by_attempt.items():
        sch, decision = first.get(engine, (None, None))
        times[attempt] = {"native_scheduled_ns": sch, "native_output_envelope_ns": finish.get(engine),
                          "decision_id": decision}
    admissions = sorted(
        ({"engine_request_id": engine, "native_scheduled_ns": sch, "decision_id": decision}
         for engine, (sch, decision) in first.items() if sch is not None),
        key=lambda a: (a["native_scheduled_ns"], a["engine_request_id"]),
    )
    audit.update(
        first_scheduled=len(admissions),
        events_not_of_this_run_measurement=foreign,
        requests_without_first_scheduled=sum(1 for t in times.values() if t["native_scheduled_ns"] is None),
    )
    return times, admissions, audit


def model_rows_v4(
    campaign_dir: Path, asset_root: Path, *, splits: Collection[str], plans: Mapping[str, Any]
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """The rows of ``model_rows`` (same loader and drop rules, same keys and values) plus, per row,
    ``attempt_index`` and the engine times of DR-4 R4.4 on the engine's single monotonic clock:
    ``native_scheduled_ns`` and ``decision_id`` of the request's FIRST_SCHEDULED event and
    ``native_output_envelope_ns`` of its COMPLETED event (H3 amendment 2026-12-07 §2.3; §8 point 2
    replaces the client-clock ``arrival_s + W`` / ``arrival_s + T`` of Plan D Task 1). A row whose
    run has no readable trace, or whose request has no such event, carries ``None``.

    The report adds ``admissions_by_run`` (every FIRST_SCHEDULED admission of the run's measurement
    requests, completed or not: the j of H3 §2.4) and ``admission_trace`` (per-run audit). A row whose
    engine S differs from its ``service_s`` is refused (a join defect, not data). FINAL is refused.
    """
    from analysis.preregistered.campaign_rows import load_rows
    from analysis.preregistered.raw_bundle_fields_v4 import read_raw_fields

    if "FINAL" in {str(s).upper() for s in splits}:
        raise ValueError("model rows are TRAIN or SELECTION only")
    loaded = load_rows(campaign_dir, asset_root, splits=splits)
    rows, report = _rows_from_loaded(loaded, splits=splits, plans=plans)
    raws = read_raw_fields(campaign_dir, loaded)
    per_run = {run_id: _run_admissions(raw) for run_id, raw in raws.items()}
    out: list[dict[str, Any]] = []
    for row in rows:
        attempt = _attempt_of(row["request_id"])
        times = per_run[row["run_id"]][0].get(attempt) or {
            "native_scheduled_ns": None, "native_output_envelope_ns": None, "decision_id": None}
        sch, fin = times["native_scheduled_ns"], times["native_output_envelope_ns"]
        if sch is not None and fin is not None:
            engine_s = (fin - sch) / 1e9
            if not math.isclose(engine_s, float(row["service_s"]), rel_tol=1e-9, abs_tol=1e-9):
                raise ValueError(
                    f"{row['run_id']}: attempt {attempt}: engine S {engine_s!r} s differs from service_s "
                    f"{row['service_s']!r} s (trace join defect)"
                )
        out.append({**row, "attempt_index": attempt, **times})
    report = {
        **report,
        "admissions_by_run": {run_id: admissions for run_id, (_t, admissions, _a) in sorted(per_run.items())},
        "admission_trace": {run_id: audit for run_id, (_t, _adm, audit) in sorted(per_run.items())},
    }
    return out, report


def split_sha256(rows: Sequence[Mapping[str, Any]]) -> str:
    """SHA-256 of the rows sorted by request id (``FreezeContext.selection_provenance``)."""
    ordered = sorted(rows, key=lambda r: (str(r["run_id"]), str(r["request_id"])))
    return hashlib.sha256(b"".join(canonical_bytes(dict(r)) for r in ordered)).hexdigest()
