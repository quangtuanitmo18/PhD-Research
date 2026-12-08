"""SELECTION records and bundles for the v4 G5 diagnostic (batch plan A4; audit D2).

The OPEN-DEV SELECTION runs that ``evaluate_selection_adequacy`` reads under the v4 contract
(pre-DEV note §1; record 2 of 2026-12-07 §1.2), built the way ``final_bundles`` builds FINAL
bundles (same ``_record`` rule C4, planned offsets C8, ``schedule_rows`` from design data only),
but from ``raw/`` with ``splits=["SELECTION"]``: no FINAL file is opened and no gate is needed.
Each record also carries the run fields the SELECTION evaluator partitions cells by.
"""

from __future__ import annotations

from collections.abc import Collection, Mapping
from pathlib import Path
from typing import Any

from analysis.adapter.common import OPEN_LOOP_MODES, plan_field, transfer_mode
from analysis.adapter.final_bundles import _record
from analysis.adapter.schedule import schedule_rows, schedule_sha256


def selection_bundles(
    campaign_dir: Path, asset_root: Path, *, plans: Mapping[str, Any], freeze: Any, run_ids: Collection[str],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], dict[str, Any]]:
    """``(records, bundles, report)`` of the named SELECTION runs. Every named run must be a usable
    open-loop SELECTION run of the plan; a missing or excluded run refuses (no partial G5)."""
    from analysis.preregistered.campaign_rows import load_rows

    wanted = sorted({str(r) for r in run_ids})
    if not wanted:
        raise ValueError("selection_bundles: no run ids")
    for rid in wanted:
        plan = plans.get(rid)
        if plan is None:
            raise ValueError(f"{rid}: run not in the campaign config")
        if plan_field(plan, "split") != "SELECTION" or plan_field(plan, "arrival_mode") not in OPEN_LOOP_MODES:
            raise ValueError(f"{rid}: not an open-loop SELECTION run")
    loaded = load_rows(campaign_dir, asset_root, splits=["SELECTION"])
    excluded = {e["run_id"]: e for e in loaded.excluded}
    missing = [rid for rid in wanted if rid not in set(loaded.used_runs)]
    if missing:
        raise ValueError(f"SELECTION runs not usable: {[excluded.get(r, {'run_id': r}) for r in missing]}")
    rows_by_run: dict[str, dict[int, Any]] = {}
    for r in loaded.rows:
        if r.run_id in wanted:
            rows_by_run.setdefault(r.run_id, {})[r.attempt_index] = r
    records: list[dict[str, Any]] = []
    bundles: list[dict[str, Any]] = []
    report_runs: dict[str, Any] = {}
    for run_id in wanted:
        plan = plans[run_id]
        meta = loaded.run_meta[run_id]
        for name in ("stage", "cell_id", "model_id"):
            if meta[name] != plan_field(plan, name):
                raise ValueError(f"{run_id}: bundle {name} differs from the campaign plan")
        sched = schedule_rows(plan, loaded.inventory_by_run[run_id], freeze)
        by_idx = rows_by_run.get(run_id, {})
        extra = sorted(set(by_idx) - {s["attempt_index"] for s in sched})
        if extra:
            raise ValueError(f"{run_id}: request rows for unscheduled attempts {extra[:5]}")
        arrival = str(plan_field(plan, "arrival_mode"))
        rate = float(freeze.concrete_schedules[run_id].actual_lambda)
        rho = plan_field(plan, "rho_nominal")
        run_fields = {
            "run_id": run_id, "split": "SELECTION", "stage": str(meta["stage"]), "cell_id": str(meta["cell_id"]),
            "model_id": str(meta["model_id"]), "arrival_mode": arrival,
            "rho_target": None if rho is None else float(rho), "planned_rate_rps": rate, "phase": "MEASUREMENT",
        }
        run_records = [{**_record(s, by_idx.get(s["attempt_index"])), **run_fields,
                        "planned_offset_s": s["planned_offset_s"]} for s in sched]
        unsent = sum(1 for s in sched if s["attempt_index"] not in by_idx)
        records.extend(run_records)
        bundles.append({
            "run_id": run_id, "model_id": run_fields["model_id"], "stage": run_fields["stage"],
            "cell_id": run_fields["cell_id"], "workload_id": plan_field(plan, "workload_id"), "split": "SELECTION",
            "arrival_mode": arrival, "generation_mode": str(plan_field(plan, "generation_mode")),
            "rho_target": run_fields["rho_target"], "planned_rate_rps": rate,
            "transfer_mode": transfer_mode(run_fields["stage"]), "drain_evidence": meta["drain_evidence"],
            "generator_limited": unsent > 0 or meta["unsent_count"] > 0, "schedule_sha256": schedule_sha256(sched),
            "planned_schedule": sched, "records": run_records,
        })
        report_runs[run_id] = {"scheduled": len(sched), "completed": sum(1 for r in run_records if r["completed"]),
                               "unsent": unsent}
    report = {"runs": report_runs, "ledger_sha256": loaded.ledger_sha256,
              "asset_manifest_sha256": loaded.asset_manifest_sha256, "inventory_sha256": loaded.inventory_sha256}
    return records, bundles, report
