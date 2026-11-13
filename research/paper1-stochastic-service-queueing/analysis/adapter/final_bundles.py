"""FINAL bundles for ``evaluate_final`` (spec §3.2), opened only through a verified freeze gate.

Signed choices: C4 a FINAL record is completed when ``request_status == COMPLETED`` and S, W and
T are present, otherwise ``completed=False`` (unresolved); C5 ``planned_rate_rps`` = the scenario
freeze's frozen rate; C6 transfer mode by stage (D9); C7 every scheduled measurement attempt
without a request row gets a ``completed=False`` record and the bundle ``generator_limited=True``;
C8 ``arrival_s`` from the observations, its gap to ``planned_offset_s`` reported only; where no
observation exists (unsent attempts) the planned offset is used and ``arrival_source`` says so,
because ``evaluate_final`` sorts records by it after ``attempt_index``. Every field
the evaluator would otherwise default is written explicitly.
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

from analysis.adapter.common import (
    OPEN_LOOP_MODES,
    TASK_CLASS,
    frozen_deadlines_s,
    ms_to_s,
    plan_field,
    transfer_mode,
)
from analysis.adapter.schedule import schedule_rows, schedule_sha256


def _record(sched: Mapping[str, Any], row: Any | None) -> dict[str, Any]:
    done = (
        row is not None
        and row.request_status == "COMPLETED"
        and row.s_ms is not None
        and row.w_ms is not None
        and row.t_ms is not None
    )
    return {
        "request_id": sched["request_id"],
        "attempt_index": sched["attempt_index"],
        # evaluate_final orders records by (attempt_index, arrival_s, request_id) and needs a
        # number: the observed send time when present, else the planned offset (source recorded).
        "arrival_s": row.arrival_s if (row is not None and row.arrival_s is not None) else sched["planned_offset_s"],
        "arrival_source": "OBSERVED" if (row is not None and row.arrival_s is not None) else "PLANNED",
        "wait_s": ms_to_s(row.w_ms) if done else None,
        "service_s": ms_to_s(row.s_ms) if done else None,
        "total_s": ms_to_s(row.t_ms) if done else None,
        "input_tokens": sched["input_tokens"],
        "output_max_tokens": sched["output_max_tokens"],
        "output_tokens": row.output_tokens_actual if done else None,
        "c_adm": row.c_adm if done else None,
        "q_adm": (0 if row.q_adm is None else row.q_adm) if done else None,
        "generation_mode": sched["generation_mode"],
        "task_class": TASK_CLASS,
        "completed": bool(done),
    }


def final_bundles(
    campaign_dir: Path, asset_root: Path, *, gate: Any, plans: Mapping[str, Any], freeze: Any
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    from analysis.preregistered.campaign_rows import load_rows

    loaded = load_rows(campaign_dir, asset_root, splits=["FINAL"], final_gate=gate)
    deadlines = list(frozen_deadlines_s(freeze, "main7b"))
    rows_by_run: dict[str, dict[int, Any]] = {}
    for r in loaded.rows:
        rows_by_run.setdefault(r.run_id, {})[r.attempt_index] = r
    bundles = []
    report_runs = {}
    for run_id in loaded.used_runs:
        plan = plans.get(run_id)
        if plan is None:
            raise ValueError(f"{run_id}: run not in the campaign config")
        meta = loaded.run_meta[run_id]
        for name in ("stage", "cell_id", "model_id"):
            if meta[name] != plan_field(plan, name):
                raise ValueError(f"{run_id}: bundle {name} differs from the campaign plan")
        sched = schedule_rows(plan, loaded.inventory_by_run[run_id], freeze)
        by_idx = rows_by_run.get(run_id, {})
        extra = sorted(set(by_idx) - {s["attempt_index"] for s in sched})
        if extra:
            raise ValueError(f"{run_id}: request rows for unscheduled attempts {extra[:5]}")
        records = [_record(s, by_idx.get(s["attempt_index"])) for s in sched]
        unsent = sum(1 for s in sched if s["attempt_index"] not in by_idx)
        arrival = str(plan_field(plan, "arrival_mode"))
        rate = None
        if arrival in OPEN_LOOP_MODES:
            rate = float(freeze.concrete_schedules[run_id].actual_lambda)
        gaps = [
            abs(rec["arrival_s"] - s["planned_offset_s"])
            for rec, s in zip(records, sched, strict=True)
            if rec["arrival_source"] == "OBSERVED" and arrival in OPEN_LOOP_MODES
        ]
        bundles.append(
            {
                "run_id": run_id,
                "model_id": str(meta["model_id"]),
                "stage": str(meta["stage"]),
                "cell_id": str(meta["cell_id"]),
                "workload_id": plan_field(plan, "workload_id"),
                "split": "FINAL",
                "arrival_mode": arrival,
                "generation_mode": str(plan_field(plan, "generation_mode")),
                "rho_target": plan_field(plan, "rho_nominal"),
                "planned_rate_rps": rate,
                "transfer_mode": transfer_mode(str(meta["stage"])),
                "Deadlines": deadlines,
                "drain_evidence": meta["drain_evidence"],
                "generator_limited": unsent > 0 or meta["unsent_count"] > 0,
                "schedule_sha256": schedule_sha256(sched),
                "planned_schedule": sched,
                "records": records,
            }
        )
        report_runs[run_id] = {
            "scheduled": len(sched),
            "completed": sum(1 for r in records if r["completed"]),
            "unresolved": sum(1 for r in records if not r["completed"]) - unsent,
            "unsent": unsent,
            "max_arrival_minus_planned_s": max(gaps) if gaps else None,
        }
    report = {
        "freeze_gate": {"manifest_sha256": gate.manifest_sha256, "receipt_sha256": gate.receipt_sha256},
        "runs_used": loaded.used_runs,
        "runs_excluded": loaded.excluded,
        "runs": report_runs,
        "deadlines_s": deadlines,
        "ledger_sha256": loaded.ledger_sha256,
        "asset_manifest_sha256": loaded.asset_manifest_sha256,
        "inventory_sha256": loaded.inventory_sha256,
    }
    return bundles, report
