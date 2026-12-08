"""FINAL bundles for ``evaluate_final`` (spec §3.2), opened only through a verified freeze gate.

Signed choices: C4 a FINAL record is completed when ``request_status == COMPLETED`` and S, W and
T are present, otherwise ``completed=False`` (unresolved); C5 ``planned_rate_rps`` = the scenario
freeze's frozen rate; C6 transfer mode by stage (D9; v4: E5 ``CALIBRATED``, DR-2 R4.6); C7 every
scheduled measurement attempt without a request row gets a ``completed=False`` record and the
bundle ``generator_limited=True``; C8 (corrected, spec §7): ``arrival_s`` in every record is the planned offset
(``arrival_source = "PLANNED"``), because the observed ``arrival_s`` is a raw ``perf_counter``
clock with an arbitrary zero; the observed send lateness relative to the run's own first send is
reported per run, never used. Binding (guardrail 7): before any FINAL file is read, the frozen
``final_schedule_sha256_by_run`` carried by the gate must equal the design hashes of this
campaign's FINAL runs, keys and values. Whole FINAL runs that are not usable (not COMPLETE, raw
evidence missing) refuse the conversion unless ``allow_excluded_runs`` is set. Every field
the evaluator would otherwise default is written explicitly.

v4 (Plan D Task 8; a campaign opened through the sealed gate, ``gate.sealed`` set): each bundle's
``Deadlines`` is the scenario freeze grid of the run's own ``model_id`` (O2; DR-2 R4.6 "the 3B
DEADLINE-CAL deadline grid"), never the main7b grid for a 3B run, and E5 is ``CALIBRATED``. v3
keeps the main7b grid for every run and ``ZERO_SHOT`` (old plan Q10). ``models`` restricts the
conversion to those models' FINAL runs; the other runs are not read. Gate binding by model is
Plan C's change to ``_bind_gate``.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Collection, Mapping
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
        "arrival_s": sched["planned_offset_s"],
        "arrival_source": "PLANNED",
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


def _bind_gate(gate: Any, plans: Mapping[str, Any], asset_root: Path, freeze: Any) -> dict[str, str]:
    from analysis.adapter.schedule import final_schedule_hashes
    from analysis.preregistered.campaign_rows import inventory_rows

    final_ids = [rid for rid, p in plans.items() if plan_field(p, "split") == "FINAL"]
    by_run, _ = inventory_rows(asset_root, final_ids)
    design = final_schedule_hashes(plans, by_run, freeze)
    # The frozen map also holds the open-loop SELECTION anchors of the DEVELOPMENT campaign
    # (evaluate_selection_adequacy, evaluate.py:4043-4051); only this campaign's FINAL runs bind.
    frozen = {k: v for k, v in getattr(gate, "schedule_hashes", {}).items() if k in set(final_ids)}
    if frozen != design:
        missing = sorted(set(design) - set(frozen))[:3]
        differ = sorted(k for k in set(design) & set(frozen) if design[k] != frozen[k])[:3]
        raise ValueError(
            "frozen final_schedule_sha256_by_run does not match this campaign's design schedules "
            f"(missing {missing}, different {differ}): the frozen bundle is not for this campaign"
        )
    return design


def final_bundles(
    campaign_dir: Path, asset_root: Path, *, gate: Any, plans: Mapping[str, Any], freeze: Any,
    allow_excluded_runs: bool = False, models: Collection[str] | None = None,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    from analysis.preregistered.campaign_rows import load_rows

    v4 = getattr(gate, "sealed", None) is not None
    wanted = _model_filter(models, plans)
    design_hashes = _bind_gate(gate, plans, asset_root, freeze)  # before any FINAL file is read
    loaded = load_rows(
        campaign_dir, asset_root, splits=["FINAL"], final_gate=gate,
        run_filter=lambda entry: _in_models(entry, plans, wanted),
    )
    not_opened = {e["run_id"] for e in loaded.not_opened}  # E5 without a bound 3B freeze (record §6A.5)
    planned_final = {
        rid for rid, p in plans.items()
        if plan_field(p, "split") == "FINAL" and (wanted is None or plan_field(p, "model_id") in wanted)
    } - not_opened
    accounted = set(loaded.used_runs) | {e["run_id"] for e in loaded.excluded}
    for rid in sorted(planned_final - accounted):
        loaded.excluded.append({"run_id": rid, "reason": "planned FINAL run absent from the ledger"})
    if loaded.excluded and not allow_excluded_runs:
        raise ValueError(f"FINAL runs not usable: {loaded.excluded}; set allow_excluded_runs to record them")
    deadlines_by_model: dict[str, list[float]] = {}

    def deadlines_for(model_id: str) -> list[float]:
        key = model_id if v4 else "main7b"  # v3: the main7b grid for every run (D9)
        if key not in deadlines_by_model:
            deadlines_by_model[key] = list(frozen_deadlines_s(freeze, key))
        return deadlines_by_model[key]

    deadlines = None if v4 else deadlines_for("main7b")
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
        sent = [by_idx[s["attempt_index"]] for s in sched if s["attempt_index"] in by_idx]
        sent = [r for r in sent if r.arrival_s is not None]
        gaps: list[float] = []
        if sent and arrival in OPEN_LOOP_MODES:
            origin = min(sent, key=lambda r: r.attempt_index)
            plan_off = {s["attempt_index"]: s["planned_offset_s"] for s in sched}
            gaps = [
                (r.arrival_s - origin.arrival_s) - (plan_off[r.attempt_index] - plan_off[origin.attempt_index])
                for r in sent
            ]
        if design_hashes.get(run_id) != schedule_sha256(sched):
            raise ValueError(f"{run_id}: schedule hash differs from the bound design hash")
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
                "transfer_mode": transfer_mode(str(meta["stage"]), campaign_version=4 if v4 else 3),
                "Deadlines": deadlines_for(str(meta["model_id"])),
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
            "max_send_lateness_s": max(gaps) if gaps else None,
        }
    report = {
        "freeze_gate": {"manifest_sha256": gate.manifest_sha256, "receipt_sha256": gate.receipt_sha256},
        "runs_used": loaded.used_runs,
        "runs_excluded": loaded.excluded,
        "runs_not_opened": loaded.not_opened,
        "sealed": None if getattr(gate, "sealed", None) is None else dataclasses.asdict(gate.sealed),
        # the opening-log line the sealed gate wrote (record §6A.3 step 4); None for v3 gates
        "opening": None if getattr(gate, "opening_event", None) is None else {
            "event": gate.opening_event,
            "time_utc": gate.opening_time_utc,
            "line_sha256": gate.opening_line_sha256,
        },
        "runs": report_runs,
        # v3 key, in its v3 position (report bytes unchanged); v4 uses deadlines_s_by_model
        **({} if v4 else {"deadlines_s": deadlines}),
        "ledger_sha256": loaded.ledger_sha256,
        "asset_manifest_sha256": loaded.asset_manifest_sha256,
        "inventory_sha256": loaded.inventory_sha256,
    }
    if v4:
        report["campaign_version"] = 4
        report["models"] = None if wanted is None else sorted(wanted)
        report["deadlines_s_by_model"] = {k: deadlines_by_model[k] for k in sorted(deadlines_by_model)}
    return bundles, report


def _in_models(entry: Mapping[str, Any], plans: Mapping[str, Any], wanted: frozenset[str] | None) -> bool:
    """Ledger entry filter by the campaign plan's ``model_id`` (design data, not the bundle).

    A run absent from the plan is kept, so the "run not in the campaign config" error still fires;
    a ledger/bundle model that disagrees with the plan is refused later by the meta check.
    """
    plan = plans.get(str(entry.get("run_id")))
    return wanted is None or plan is None or str(plan_field(plan, "model_id")) in wanted


def _model_filter(models: Collection[str] | None, plans: Mapping[str, Any]) -> frozenset[str] | None:
    """``None`` (every model) or a non-empty set of model ids that occur in the campaign plan."""
    if models is None:
        return None
    if isinstance(models, str) or not models:
        raise ValueError("models must be None or a non-empty collection of model ids")
    known = {str(plan_field(p, "model_id")) for p in plans.values()}
    wanted = frozenset(str(m) for m in models)
    unknown = sorted(wanted - known)
    if unknown:
        raise ValueError(f"models {unknown} are not models of this campaign plan ({sorted(known)})")
    return wanted
