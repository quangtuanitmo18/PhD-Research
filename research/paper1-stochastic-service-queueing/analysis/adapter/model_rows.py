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


def split_sha256(rows: Sequence[Mapping[str, Any]]) -> str:
    """SHA-256 of the rows sorted by request id (``FreezeContext.selection_provenance``)."""
    ordered = sorted(rows, key=lambda r: (str(r["run_id"]), str(r["request_id"])))
    return hashlib.sha256(b"".join(canonical_bytes(dict(r)) for r in ordered)).hexdigest()
