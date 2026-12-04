"""Descriptive b4 vs current CRPS cross-check on DEV SELECTION rows (b4 record section 8 point 4).

Descriptive only: it is run, if at all, on about 50 real DEV SELECTION rows after DEV, for the
reproducibility package. It never reads FINAL rows (``require_split`` refuses them), never feeds
selection, writes no files and is not imported from ``analysis/main``. The b4 side is computed as
production computes it (``crps_mixture_dispatch`` under the b4 id, for selection), so it is the value
of record: a mixture b4 does not cover (one component, as for FIXED_LENGTH rows) gets the current
closed form, and a b4 failure falls back to the current routine; each row records its routine id.
The current routine is shown beside it. A failure on either side is recorded as text, never raised.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

import analysis.main.probability_scores as ps
from analysis.main.length_model import LengthModel, require_split
from analysis.main.probability_scores import CrpsPolicy
from analysis.main.service_model import (
    ServiceModel,
    default_task_class,
    family_parts,
    online_mixture_components,
    validate_output_token_count,
)

CROSSCHECK_SCHEMA_VERSION = "paper1-crps-b4-crosscheck-v2"
_DEFAULT_POLICY = CrpsPolicy()


def crps_b4_crosscheck(
    model: ServiceModel,
    length_model: LengthModel,
    selection_rows: Sequence[Mapping[str, Any]],
    *,
    max_rows: int = 50,
    policy: CrpsPolicy = _DEFAULT_POLICY,
) -> dict[str, Any]:
    require_split(selection_rows, "SELECTION", caller="crps_b4_crosscheck")
    chosen = sorted(
        selection_rows,
        key=lambda r: ps.crps_subsample_rank(str(r["run_id"]), str(r["request_id"])),
    )[: max(0, int(max_rows))]
    uses_rho = family_parts(model.family)[1]

    out_rows: list[dict[str, Any]] = []
    for row in chosen:
        x: dict[str, Any] = {
            "input_tokens": int(row["input_tokens"]),
            "task_class": str(row.get("task_class", default_task_class(model.task_classes))),
            "generation_mode": str(row.get("generation_mode", "NATURAL_EOS")),
        }
        if uses_rho:
            x["rho_target"] = row.get("rho_target")
        z = {"c_adm": int(row["c_adm"]), "q_adm": int(row.get("q_adm", 0))}
        cap = validate_output_token_count(row["output_max_tokens"], cap=True)
        y = float(row["service_s"])
        specs, probs = online_mixture_components(model, length_model, x, z, cap)
        entry: dict[str, Any] = {
            "run_id": row["run_id"],
            "request_id": row["request_id"],
            "routine_id": None,
            "b4_value_s": None,
            "b4_error_estimate_s": None,
            "b4_error": None,
            "current_value_s": None,
            "current_error_estimate_s": None,
            "current_error": None,
            "abs_diff_s": None,
        }
        try:
            rec = ps.crps_mixture_dispatch(specs, probs, y, policy=policy, for_selection=True,
                                           implementation=ps.CRPS_IMPLEMENTATION_VERSION_B4)
            entry["routine_id"] = rec.routine_id
            entry["b4_value_s"] = rec.value_s
            entry["b4_error_estimate_s"] = rec.error_estimate_s
        except Exception as exc:  # noqa: BLE001 - recorded as text, never raised (descriptive tool)
            entry["b4_error"] = f"{type(exc).__name__}: {exc}"
        try:
            cur = ps.crps_mixture(specs, probs, y, policy=policy, for_selection=True)
            entry["current_value_s"] = cur.value_s
            entry["current_error_estimate_s"] = cur.error_estimate_s
        except Exception as exc:  # noqa: BLE001 - recorded as text, never raised (descriptive tool)
            entry["current_error"] = f"{type(exc).__name__}: {exc}"
        if entry["b4_value_s"] is not None and entry["current_value_s"] is not None:
            entry["abs_diff_s"] = abs(entry["b4_value_s"] - entry["current_value_s"])
        out_rows.append(entry)

    diffs = [r["abs_diff_s"] for r in out_rows if r["abs_diff_s"] is not None]
    return {
        "schema_version": CROSSCHECK_SCHEMA_VERSION,
        "family": model.family,
        "rows": out_rows,
        "max_abs_diff_s": max(diffs) if diffs else None,
        "values_of_record": "b4",
        "changes_selection": False,
    }
