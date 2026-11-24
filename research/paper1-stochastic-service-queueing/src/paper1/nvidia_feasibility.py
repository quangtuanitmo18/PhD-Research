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

TIMING_PRIOR_SCHEMA_VERSION = "paper1-nvidia-timing-prior-v1"
WARMUP_TIMEOUT_SOURCES = ("PRIOR_SAME_CELL", "OPEN_LOOP_SCHEDULE", "PRIOR_STAGE_BOUND")
_CLIENT_DRIVEN_MODES = frozenset({"SEQUENTIAL", "CLOSED_LOOP"})


def _positive_finite(value: Any, *, label: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"TIMING_PRIOR_INVALID: {label} must be a number")  # noqa: TRY004 (freeze refuses on ValueError)
    out = float(value)
    if not math.isfinite(out) or out <= 0.0:
        raise ValueError(f"TIMING_PRIOR_INVALID: {label} must be positive and finite")
    return out


def validate_timing_prior(prior: Any) -> dict[str, Any]:
    """Check the shape of a ``timing-prior`` file and return a normalized copy."""
    if not isinstance(prior, Mapping):
        raise ValueError("TIMING_PRIOR_INVALID: the timing prior must be a JSON object")  # noqa: TRY004 (freeze refuses on ValueError)
    if prior.get("schema_version") != TIMING_PRIOR_SCHEMA_VERSION:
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
) -> dict[str, dict[str, Any]]:
    """Return ``{run_id: {expected_warmup_s, timeout_s, source, t_hat_s, expected_drain_s}}``.

    ``expected_drain_s`` is ``t_hat`` for prior-sourced runs and ``1 / warmup_rate_rps`` for
    open-loop runs. Raises ``FEASIBILITY_NO_TIMING_SOURCE: <run_id>`` for a run with no source.
    """
    from paper1.nvidia_campaign import plan_cell_warmup

    prior_cells: dict[str, dict[str, Any]] = {}
    if timing_prior is not None:
        prior = validate_timing_prior(timing_prior)
        # A prior measured on another GPU class is no source at all (exact string match).
        if prior["gpu_name"] == gpu_name:
            prior_cells = prior["cells"]

    # (t_hat_p, c_p) per model/stage, over client-driven prior cells (c_p = 0 is skipped).
    stage_cells: dict[str, list[tuple[float, int]]] = {}
    for key, cell in prior_cells.items():
        if cell["concurrency"] < 1:
            continue
        model, stage, _cell_id = key.split("/")
        stage_cells.setdefault(f"{model}/{stage}", []).append(
            (cell["median_latency_s"], cell["concurrency"])
        )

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
            per_completion = _stage_bound(stage_cells[stage_key], c)
            t_hat = per_completion * c
            out[run.run_id] = _entry(
                run, expected=warmup_min * per_completion, source="PRIOR_STAGE_BOUND", t_hat=t_hat,
                drain=t_hat,
            )
            continue
        raise ValueError(f"FEASIBILITY_NO_TIMING_SOURCE: {run.run_id}")
    return out
