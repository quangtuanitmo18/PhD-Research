"""``planned_schedule`` rows of one run: the single source of the FINAL schedule hash (spec §1.1).

The same function serves the freeze (``QueuePolicy.final_schedule_sha256_by_run``, before FINAL
is collected) and the FINAL bundles, so the two hashes cannot diverge. Inputs are design data
only: the measurement inventory (prompt marks) and the verified scenario freeze (offsets).
No outcome is read.

Offsets: open-loop runs (POISSON_RHO, PERIODIC_POISSON, GAMMA_RENEWAL; ``common.OPEN_LOOP_MODES``) take ``arrival_offsets_s`` of the
scenario freeze, one per measurement attempt in attempt order (the count must match). Other
arrival modes have no planned offsets; their rows carry 0.0 (the queue models are not
applicable to them, and ``build_queue_scenario`` needs a number).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any, Final

from analysis.adapter.common import OPEN_LOOP_MODES, TASK_CLASS, plan_field

ROW_KEYS: Final = (
    "attempt_index",
    "generation_mode",
    "input_tokens",
    "output_max_tokens",
    "phase",
    "planned_offset_s",
    "request_id",
    "task_class",
)


def schedule_rows(
    plan: Any, inventory_rows: Sequence[Mapping[str, Any]], freeze: Any
) -> list[dict[str, Any]]:
    run_id = plan.run_id
    rows = sorted(
        (r for r in inventory_rows if r.get("phase", "MEASUREMENT") == "MEASUREMENT"),
        key=lambda r: int(r["attempt_index"]),
    )
    if not rows:
        raise ValueError(f"{run_id}: no measurement attempts in the inventory")
    if [int(r["attempt_index"]) for r in rows] != list(range(len(rows))):
        raise ValueError(f"{run_id}: measurement attempt indices are not 0..n-1")
    arrival = plan_field(plan, "arrival_mode")
    if arrival in OPEN_LOOP_MODES:
        sched = freeze.concrete_schedules.get(run_id)
        if sched is None:
            raise ValueError(f"{run_id}: open-loop run has no schedule in the scenario freeze")
        offsets = list(sched.arrival_offsets_s)
        if len(offsets) != len(rows):
            raise ValueError(
                f"{run_id}: scenario freeze has {len(offsets)} offsets for {len(rows)} measurement attempts"
            )
    else:
        offsets = [0.0] * len(rows)
    mode = plan_field(plan, "generation_mode")
    out = []
    for row, off in zip(rows, offsets, strict=True):
        if row.get("input_tokens") is None:
            raise ValueError(f"{run_id}: inventory row {row['request_id']} has no input_tokens")
        out.append(
            {
                "attempt_index": int(row["attempt_index"]),
                "generation_mode": str(mode),
                "input_tokens": int(row["input_tokens"]),
                "output_max_tokens": int(row["output_tokens_max"]),
                "phase": "MEASUREMENT",
                "planned_offset_s": float(off),
                "request_id": str(row["request_id"]),
                "task_class": TASK_CLASS,
            }
        )
    return out


def schedule_sha256(rows: Sequence[Mapping[str, Any]]) -> str:
    from analysis.main.evaluate import canonical_schedule_rows_sha256

    if any(tuple(sorted(r)) != ROW_KEYS for r in rows):
        raise ValueError(f"schedule rows must have exactly the keys {list(ROW_KEYS)}")
    return canonical_schedule_rows_sha256(rows)


def final_schedule_hashes(
    plans: Mapping[str, Any],
    inventory_by_run: Mapping[str, Sequence[Mapping[str, Any]]],
    freeze: Any,
    *,
    splits: Sequence[str] = ("FINAL",),
    open_loop_only: bool = False,
) -> dict[str, str]:
    """Schedule hashes of every run of ``splits`` in ``plans``, from design data only.

    For ``QueuePolicy.final_schedule_sha256_by_run``: FINAL runs (``evaluate_final``) and, with
    ``splits=("SELECTION",), open_loop_only=True``, the open-loop SELECTION runs that
    ``evaluate_selection_adequacy`` also requires. A planned run without inventory rows raises.
    """
    out = {}
    for run_id, plan in sorted(plans.items()):
        if plan_field(plan, "split") not in splits:
            continue
        if open_loop_only and plan_field(plan, "arrival_mode") not in OPEN_LOOP_MODES:
            continue
        rows = inventory_by_run.get(run_id)
        if not rows:
            raise ValueError(f"{run_id}: planned run has no measurement inventory rows")
        out[run_id] = schedule_sha256(schedule_rows(plan, rows, freeze))
    return out
