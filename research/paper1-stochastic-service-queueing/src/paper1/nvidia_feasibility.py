"""Feasibility of a campaign's run limits (signed run-limits record, 2026-11-25).

L2, option T-b: the warm-up timeout of each run is computed at ``freeze`` and frozen into the
scenario freeze::

    timeout_s = max(nominal, ceil(2 * expected_warmup_s))

``nominal`` is the run's ``warmup_timeout_s`` from ``LimitsConfig``. ``expected_warmup_s`` comes
from the first source that exists:

1. ``PRIOR_SAME_CELL``: the timing prior has the same ``model/stage/cell_id`` and the same GPU name;
   ``expected = warmup_min * t_hat / c`` with ``c`` the client concurrency (1 for SEQUENTIAL).
2. ``OPEN_LOOP_SCHEDULE``: an open-loop cell warms up on its arrival schedule;
   ``expected = warmup_min / warmup_rate_rps`` from ``plan_cell_warmup``.
   A same-cell prior entry whose ``concurrency`` differs from the run's non-zero
   ``client_concurrency`` is refused (``PRIOR_CONCURRENCY_MISMATCH``).
2. ``OPEN_LOOP_SCHEDULE``: an open-loop cell warms up on its arrival schedule;
   ``expected = warmup_min / warmup_rate_rps`` from ``plan_cell_warmup``.
3. ``PRIOR_STAGE_BOUND`` (ruling R10): same model, stage and GPU in the prior. For a run at
   concurrency ``c`` the per-completion bound is::

       bound(c) = max( max over prior cells with c_p <= c of t_hat_p / c_p,
                       max over prior cells with c_p >= c of t_hat_p / c )

   (prior cells with ``c_p = 0`` are skipped), and ``expected = warmup_min * bound(c)``.
   Assumption: request latency is non-decreasing in ``c`` (so a cell at ``c_p >= c`` bounds the
   run's latency, and ``t_hat_p / c`` bounds its time per completion) and throughput is
   non-decreasing in ``c`` (so a cell at ``c_p <= c`` bounds it by ``t_hat_p / c_p``). For this
   source ``t_hat_s = bound(c) * c`` is derived, not a measured median.

B4 guard (post-pilot amendment draft §B4, 2026-11-25): the prior records, per cell, the output cap in force
when it was measured (``output_max_tokens``: an int for a fixed-mark cell, a sorted list of the MIX
marks' caps for a workload cell). A run whose cap differs from that of any prior cell it uses (the same
cell for ``PRIOR_SAME_CELL``, every stage cell for ``PRIOR_STAGE_BOUND``) is refused with
``PRIOR_OUTPUT_CAP_MISMATCH: <run_id>``; a prior cell with no recorded cap is refused with
``PRIOR_OUTPUT_CAP_UNKNOWN: <run_id>`` unless the caller passes the source campaign's caps
(``legacy_prior_output_caps``, only for a v1 prior). Open-loop runs sourced from the schedule are not
affected.

Open-loop cells have no client concurrency, so source 1 and source 3 apply to SEQUENTIAL and
CLOSED_LOOP cells only. The timing prior holds warm-up timings only (``build_timing_prior``); no
model parameter or estimator sees it.
"""

from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from paper1.nvidia_contract import RunPlan

# v2 (B4 guard): every cell carries ``output_max_tokens``. v1 priors (no caps) still load; they are
# usable only with ``legacy_prior_output_caps``.
TIMING_PRIOR_SCHEMA_VERSION = "paper1-nvidia-timing-prior-v2"
TIMING_PRIOR_LEGACY_SCHEMA_VERSION = "paper1-nvidia-timing-prior-v1"
_TIMING_PRIOR_SCHEMAS = (TIMING_PRIOR_SCHEMA_VERSION, TIMING_PRIOR_LEGACY_SCHEMA_VERSION)
WARMUP_TIMEOUT_SOURCES = ("PRIOR_SAME_CELL", "OPEN_LOOP_SCHEDULE", "PRIOR_STAGE_BOUND")
_CLIENT_DRIVEN_MODES = frozenset({"SEQUENTIAL", "CLOSED_LOOP"})


def _positive_finite(value: Any, *, label: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"TIMING_PRIOR_INVALID: {label} must be a number")  # noqa: TRY004 (freeze refuses on ValueError)
    out = float(value)
    if not math.isfinite(out) or out <= 0.0:
        raise ValueError(f"TIMING_PRIOR_INVALID: {label} must be positive and finite")
    return out


OutputCap = int | tuple[int, ...]


def normalize_output_cap(value: Any, *, label: str) -> OutputCap:
    """An int cap, or a non-empty list of int caps (a workload cell's marks) as a sorted unique tuple."""
    if isinstance(value, bool):
        raise ValueError(f"TIMING_PRIOR_INVALID: {label} must be a positive integer or a list of them")  # noqa: TRY004
    if isinstance(value, int):
        if value < 1:
            raise ValueError(f"TIMING_PRIOR_INVALID: {label} must be >= 1")
        return value
    if isinstance(value, (list, tuple)) and value and all(
        isinstance(v, int) and not isinstance(v, bool) and v >= 1 for v in value
    ):
        return tuple(sorted(set(value)))
    raise ValueError(f"TIMING_PRIOR_INVALID: {label} must be a positive integer or a list of them")


def effective_output_cap(run: RunPlan) -> OutputCap | None:
    """The output cap a run is measured at: its ``output_max_tokens``, else (a workload cell) the caps of
    the MIX marks the run draws from. None for a run with neither.

    The MIX branch reads the current (v4, uniform-1024) ``_MIX_MARKS`` for any workload cell, v1-v3
    included; that is correct only because the B4 guard that uses this function is v4-only."""
    if run.output_max_tokens is not None:
        return int(run.output_max_tokens)
    if getattr(run, "workload_id", None) is not None:
        # the marks' caps: read at call time, never copied
        from paper1.nvidia_workload import _MIX_MARKS

        return tuple(sorted({int(out) for _inp, out in _MIX_MARKS}))
    return None


def validate_timing_prior(prior: Any) -> dict[str, Any]:
    """Check the shape of a ``timing-prior`` file and return a normalized copy."""
    if not isinstance(prior, Mapping):
        raise ValueError("TIMING_PRIOR_INVALID: the timing prior must be a JSON object")  # noqa: TRY004 (freeze refuses on ValueError)
    if prior.get("schema_version") not in _TIMING_PRIOR_SCHEMAS:
        raise ValueError(
            f"TIMING_PRIOR_SCHEMA_MISMATCH: expected {TIMING_PRIOR_SCHEMA_VERSION!r}, "
            f"got {prior.get('schema_version')!r}"
        )
    gpu_name = prior.get("gpu_name")
    if not isinstance(gpu_name, str) or not gpu_name:
        raise ValueError("TIMING_PRIOR_INVALID: gpu_name must be a non-empty string")
    cells_raw = prior.get("cells")
    if not isinstance(cells_raw, Mapping):
        raise ValueError("TIMING_PRIOR_INVALID: cells must be an object")  # noqa: TRY004 (freeze refuses on ValueError)
    cells: dict[str, dict[str, Any]] = {}
    for key, cell in cells_raw.items():
        if not isinstance(key, str) or len(key.split("/")) != 3 or not all(key.split("/")):
            raise ValueError(f"TIMING_PRIOR_INVALID: cell key {key!r} is not model/stage/cell_id")
        if not isinstance(cell, Mapping):
            raise ValueError(f"TIMING_PRIOR_INVALID: cell {key!r} must be an object")  # noqa: TRY004 (freeze refuses on ValueError)
        conc = cell.get("concurrency")
        if isinstance(conc, bool) or not isinstance(conc, int) or conc < 0:
            raise ValueError(f"TIMING_PRIOR_INVALID: cells[{key!r}].concurrency must be an integer >= 0")
        cells[key] = {
            **dict(cell),
            "median_latency_s": _positive_finite(
                cell.get("median_latency_s"), label=f"cells[{key!r}].median_latency_s"
            ),
            "concurrency": conc,
        }
        if prior["schema_version"] == TIMING_PRIOR_SCHEMA_VERSION:
            if "output_max_tokens" not in cell:
                raise ValueError(f"TIMING_PRIOR_INVALID: cells[{key!r}] has no output_max_tokens (schema v2)")
            cells[key]["output_max_tokens"] = normalize_output_cap(
                cell["output_max_tokens"], label=f"cells[{key!r}].output_max_tokens"
            )
        elif "output_max_tokens" in cell:
            cells[key]["output_max_tokens"] = normalize_output_cap(
                cell["output_max_tokens"], label=f"cells[{key!r}].output_max_tokens"
            )
    return {**dict(prior), "gpu_name": gpu_name, "cells": cells}


def load_timing_prior_file(path: Path) -> tuple[dict[str, Any], str]:
    """Read and validate a ``timing-prior`` file; return it with the SHA-256 of its bytes."""
    path = Path(path)
    if path.is_symlink() or not path.is_file():
        raise ValueError(f"TIMING_PRIOR_NOT_A_FILE: {path}")
    data = path.read_bytes()
    return validate_timing_prior(json.loads(data)), hashlib.sha256(data).hexdigest()


def _client_concurrency(run: RunPlan) -> int:
    if run.arrival_mode.value == "SEQUENTIAL":
        return 1
    conc = run.client_concurrency
    if isinstance(conc, bool) or not isinstance(conc, int) or conc < 1:
        raise ValueError(f"closed-loop run {run.run_id} has no positive client_concurrency")
    return conc


def _entry(run: RunPlan, *, expected: float, source: str, t_hat: float | None, drain: float) -> dict[str, Any]:
    return {
        "expected_warmup_s": float(expected),
        "timeout_s": max(int(run.warmup_timeout_s), math.ceil(2.0 * expected)),
        "source": source,
        "t_hat_s": None if t_hat is None else float(t_hat),
        "expected_drain_s": float(drain),
    }


def _stage_bound(cells: Sequence[tuple[float, int]], c: int) -> float:
    """Ruling R10: the conservative per-completion time at concurrency ``c`` from prior cells."""
    lower = [t / cp for t, cp in cells if cp <= c]  # throughput non-decreasing in c
    upper = [t / c for t, cp in cells if cp >= c]  # latency non-decreasing in c
    return max(lower + upper)


def compute_warmup_timeouts(
    runs: Sequence[RunPlan],
    *,
    timing_prior: Mapping[str, Any] | None,
    lambda_cap_by_model: Mapping[str, float],
    gpu_name: str,
    legacy_prior_output_caps: Mapping[str, Any] | None = None,
) -> dict[str, dict[str, Any]]:
    """Return ``{run_id: {expected_warmup_s, timeout_s, source, t_hat_s, expected_drain_s}}``.

    ``expected_drain_s`` is ``t_hat`` for prior-sourced runs and ``1 / warmup_rate_rps`` for
    open-loop runs. Raises ``FEASIBILITY_NO_TIMING_SOURCE: <run_id>`` for a run with no source, and the
    B4 guard's ``PRIOR_OUTPUT_CAP_MISMATCH`` / ``PRIOR_OUTPUT_CAP_UNKNOWN: <run_id>`` (module docstring).

    ``legacy_prior_output_caps`` maps ``model/stage/cell_id`` to the output cap the prior's source campaign
    had; it fills in the cells of a prior that records none (a v1 prior), and nothing else.
    """
    from paper1.nvidia_campaign import plan_cell_warmup

    prior_cells: dict[str, dict[str, Any]] = {}
    if timing_prior is not None:
        prior = validate_timing_prior(timing_prior)
        # A prior measured on another GPU class is no source at all (exact string match).
        if prior["gpu_name"] == gpu_name:
            prior_cells = prior["cells"]

    for key, cell in prior_cells.items():
        if "output_max_tokens" not in cell and legacy_prior_output_caps and key in legacy_prior_output_caps:
            cell["output_max_tokens"] = normalize_output_cap(
                legacy_prior_output_caps[key], label=f"legacy_prior_output_caps[{key!r}]"
            )

    def _check_cap(run: RunPlan, keys: Sequence[str]) -> None:
        run_cap = effective_output_cap(run)
        for key in keys:
            prior_cap = prior_cells[key].get("output_max_tokens")
            if run_cap is None or prior_cap is None:
                raise ValueError(f"PRIOR_OUTPUT_CAP_UNKNOWN: {run.run_id}")
            if prior_cap != run_cap:
                raise ValueError(f"PRIOR_OUTPUT_CAP_MISMATCH: {run.run_id}")

    # (t_hat_p, c_p) per model/stage, over client-driven prior cells (c_p = 0 is skipped).
    stage_cells: dict[str, list[tuple[float, int]]] = {}
    stage_keys: dict[str, list[str]] = {}
    for key, cell in prior_cells.items():
        if cell["concurrency"] < 1:
            continue
        model, stage, _cell_id = key.split("/")
        stage_cells.setdefault(f"{model}/{stage}", []).append(
            (cell["median_latency_s"], cell["concurrency"])
        )
        stage_keys.setdefault(f"{model}/{stage}", []).append(key)

    out: dict[str, dict[str, Any]] = {}
    for run in runs:
        client_driven = run.arrival_mode.value in _CLIENT_DRIVEN_MODES
        warmup_min = float(run.warmup_min)
        cell_key = f"{run.model_id}/{run.stage}/{run.cell_id}"
        if client_driven and cell_key in prior_cells:
            c = _client_concurrency(run)
            prior_c = prior_cells[cell_key]["concurrency"]
            if run.client_concurrency and prior_c != run.client_concurrency:
                raise ValueError(f"PRIOR_CONCURRENCY_MISMATCH: {run.run_id}")
            _check_cap(run, [cell_key])
            t_hat = prior_cells[cell_key]["median_latency_s"]
            out[run.run_id] = _entry(
                run, expected=warmup_min * t_hat / c, source="PRIOR_SAME_CELL", t_hat=t_hat, drain=t_hat
            )
            continue
        if not client_driven:
            lam = lambda_cap_by_model.get(run.model_id)
            if lam is not None and float(lam) > 0.0:
                rate = plan_cell_warmup(run, lambda_cap=float(lam)).get("warmup_rate_rps")
                if rate is not None and float(rate) > 0.0:
                    rate = float(rate)
                    out[run.run_id] = _entry(
                        run, expected=warmup_min / rate, source="OPEN_LOOP_SCHEDULE", t_hat=None,
                        drain=1.0 / rate,
                    )
                    continue
        stage_key = f"{run.model_id}/{run.stage}"
        if client_driven and stage_key in stage_cells:
            c = _client_concurrency(run)
            _check_cap(run, stage_keys[stage_key])  # every cell of the bound must match the run's cap
            per_completion = _stage_bound(stage_cells[stage_key], c)
            t_hat = per_completion * c
            out[run.run_id] = _entry(
                run, expected=warmup_min * per_completion, source="PRIOR_STAGE_BOUND", t_hat=t_hat,
                drain=t_hat,
            )
            continue
        raise ValueError(f"FEASIBILITY_NO_TIMING_SOURCE: {run.run_id}")
    return out


# --- L6: the feasibility report and the freeze gate --------------------------------------------------

FEASIBILITY_SCHEMA_VERSION = "paper1-nvidia-feasibility-v1"
FEASIBILITY_REPORT_NAME = "feasibility-report.json"
# Written on refusal only, for the operator; never read by freeze and never a freeze file.
FEASIBILITY_REFUSED_REPORT_NAME = "feasibility-report.refused.json"
FEASIBILITY_MIN_RATIO = 1.5
FEASIBILITY_MAX_SHARE = 0.70
_USD_BASIS = (
    "expected_total_seconds * authorization.hourly_rate_usd / 3600. The ETA seconds come from "
    "estimate.json eta_estimate.upper_planning_seconds; its USD figure used the estimate "
    "authorization's rate and is not used."
)


def _nonneg_finite(value: Any, *, label: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"FEASIBILITY_ESTIMATE_INVALID: {label} must be a number")  # noqa: TRY004 (freeze refuses on ValueError)
    out = float(value)
    if not math.isfinite(out) or out < 0.0:
        raise ValueError(f"FEASIBILITY_ESTIMATE_INVALID: {label} must be non-negative and finite")
    return out


def _ratio(limit: float, expected: float) -> float | None:
    return float(limit) / float(expected) if expected > 0.0 else None


def load_estimate_eta_upper_seconds(campaign_dir: Path) -> float | None:
    """``eta_estimate.upper_planning_seconds`` of ``<campaign>/estimate.json``; None if the file is absent.

    Ruling R3: a missing estimate is not a refusal. A present but unreadable one is.
    """
    path = Path(campaign_dir) / "estimate.json"
    if not path.exists() and not path.is_symlink():
        return None
    if path.is_symlink() or not path.is_file():
        raise ValueError(f"FEASIBILITY_ESTIMATE_INVALID: {path} is not a regular file")
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except ValueError as exc:
        raise ValueError(f"FEASIBILITY_ESTIMATE_INVALID: {path} is not JSON") from exc
    eta = payload.get("eta_estimate") if isinstance(payload, Mapping) else None
    if not isinstance(eta, Mapping):
        raise ValueError("FEASIBILITY_ESTIMATE_INVALID: estimate.json has no eta_estimate object")  # noqa: TRY004 (freeze refuses on ValueError)
    return _nonneg_finite(eta.get("upper_planning_seconds"), label="eta_estimate.upper_planning_seconds")


def build_feasibility_report(
    runs: Sequence[RunPlan],
    timeouts: Mapping[str, Mapping[str, Any]] | None,
    *,
    eta_upper_seconds: float | None,
    max_seconds: float,
    max_usd: float,
    hourly_rate_usd: float,
) -> dict[str, Any]:
    """Run-limits record L6: expected time per phase, its limit and their ratio, and the campaign total.

    ``timeouts`` is the output of ``compute_warmup_timeouts``; None (no timing prior, ruling R13)
    gives ``timing: "NONE"``, no per-run rows and totals from the ETA only. ``eta_upper_seconds``
    None (no ``estimate.json``, ruling R3) gives totals from warm-up and drain only.
    """
    rows: dict[str, dict[str, Any]] = {}
    if timeouts is not None:
        for run in runs:
            entry = timeouts.get(run.run_id)
            if not isinstance(entry, Mapping):
                raise ValueError(f"FEASIBILITY_NO_TIMING_SOURCE: {run.run_id}")  # noqa: TRY004 (freeze refuses on ValueError)
            expected_warmup = float(entry["expected_warmup_s"])
            expected_drain = float(entry["expected_drain_s"])
            warmup_timeout = int(entry["timeout_s"])
            drain_timeout = int(run.drain_timeout_s)
            rows[run.run_id] = {
                "expected_warmup_s": expected_warmup,
                "warmup_timeout_s": warmup_timeout,
                "warmup_ratio": _ratio(warmup_timeout, expected_warmup),
                "expected_drain_s": expected_drain,
                "drain_timeout_s": drain_timeout,
                "drain_ratio": _ratio(drain_timeout, expected_drain),
                "source": str(entry["source"]),
                "t_hat_s": None if entry.get("t_hat_s") is None else float(entry["t_hat_s"]),
            }
    sum_warmup = math.fsum(r["expected_warmup_s"] for r in rows.values())
    sum_drain = math.fsum(r["expected_drain_s"] for r in rows.values())
    eta = None if eta_upper_seconds is None else float(eta_upper_seconds)
    total_s = (eta or 0.0) + sum_warmup + sum_drain
    rate = float(hourly_rate_usd)
    total_usd = total_s * rate / 3600.0
    return {
        "schema_version": FEASIBILITY_SCHEMA_VERSION,
        "timing": "TIMING_PRIOR" if timeouts is not None else "NONE",
        "runs": rows,
        "bound_sourced_runs": sorted(k for k, r in rows.items() if r["source"] == "PRIOR_STAGE_BOUND"),
        "eta_upper_seconds": eta,
        "sum_expected_warmup_s": sum_warmup,
        "sum_expected_drain_s": sum_drain,
        "expected_total_seconds": total_s,
        "expected_total_usd": total_usd,
        "usd_basis": _USD_BASIS,
        "authorization": {
            "max_seconds": float(max_seconds),
            "max_usd": float(max_usd),
            "hourly_rate_usd": rate,
        },
        "share_of_max_seconds": total_s / float(max_seconds),
        "share_of_max_usd": total_usd / float(max_usd),
        "limits": {"min_ratio": FEASIBILITY_MIN_RATIO, "max_share": FEASIBILITY_MAX_SHARE},
    }


def feasibility_refusal(
    report: Mapping[str, Any],
    *,
    min_ratio: float = FEASIBILITY_MIN_RATIO,
    max_share: float = FEASIBILITY_MAX_SHARE,
) -> str | None:
    """The first L6 refusal code of ``report``, or None. Runs are checked in run_id order."""
    rows = report.get("runs") or {}
    for run_id in sorted(rows):
        row = rows[run_id]
        if row.get("warmup_ratio") is not None and float(row["warmup_ratio"]) < min_ratio:
            return f"FEASIBILITY_WARMUP_RATIO:{run_id}"
        if row.get("drain_ratio") is not None and float(row["drain_ratio"]) < min_ratio:
            return f"FEASIBILITY_DRAIN_RATIO:{run_id}"
    auth = report["authorization"]
    if float(report["expected_total_seconds"]) > max_share * float(auth["max_seconds"]):
        return "FEASIBILITY_TOTAL_SECONDS"
    if float(report["expected_total_usd"]) > max_share * float(auth["max_usd"]):
        return "FEASIBILITY_TOTAL_USD"
    return None


def serialize_feasibility_report(report: Mapping[str, Any]) -> bytes:
    """The bytes ``freeze`` and ``candidate-main`` write; ``feasibility_report_sha256`` is their SHA-256."""
    return (json.dumps(report, indent=2, sort_keys=True) + "\n").encode("utf-8")
