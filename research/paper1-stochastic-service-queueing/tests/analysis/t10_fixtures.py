"""Synthetic fixtures and analytical oracles for Task T10 unit tests."""

from __future__ import annotations

import math
import random
from collections.abc import Callable, Mapping, Sequence
from typing import Any

from analysis.main.uncertainty import RunBlocks, build_run_blocks


def constant_runs(
    run_constants: Sequence[float],
    *,
    n: int = 1000,
    block_size: int = 100,
    cell_key: tuple[str, ...] = ("main7b", "E3", "cell_040", "BOUNDED_128", "POISSON_RHO", "0.4"),
) -> tuple[tuple[RunBlocks, ...], dict[str, tuple[float, ...]]]:
    """Build k synthetic runs where each run r has n records all equal to run_constants[r]."""
    runs: list[RunBlocks] = []
    values: dict[str, tuple[float, ...]] = {}
    for idx, val in enumerate(run_constants):
        run_id = f"run_{idx + 1:02d}"
        ordered_indices = tuple(range(n))
        rb = build_run_blocks(
            run_id,
            cell_key,
            ordered_indices,
            block_size=block_size,
        )
        runs.append(rb)
        values[run_id] = tuple(float(val) for _ in range(n))
    return tuple(runs), values


def equal_run_mean(
    values_by_run: Mapping[str, Sequence[float]],
) -> Callable[[Sequence[tuple[str, tuple[int, ...]]]], float | None]:
    """Return a statistic callable computing the equal-run mean across drawn runs."""

    def _stat(expanded_draws: Sequence[tuple[str, tuple[int, ...]]]) -> float | None:
        if not expanded_draws:
            return None
        run_means: list[float] = []
        for run_id, indices in expanded_draws:
            if not indices:
                return None
            arr = values_by_run[run_id]
            run_means.append(sum(arr[i] for i in indices) / len(indices))
        return sum(run_means) / len(run_means)

    return _stat


def exact_three_run_equal_mean_distribution(
    c1: float = 1.0,
    c2: float = 1.0,
    c3: float = 10.0,
) -> dict[float, float]:
    """Exact 27-tuple sampling distribution of the equal-run mean for 3 constant runs."""
    vals = (c1, c2, c3)
    counts: dict[float, int] = {}
    for a in vals:
        for b in vals:
            for c in vals:
                mean_val = round((a + b + c) / 3.0, 12)
                counts[mean_val] = counts.get(mean_val, 0) + 1
    return {k: v / 27.0 for k, v in sorted(counts.items())}


def make_selection_evidence_r20_counterexample(
    *,
    n_per_run: int = 200,
) -> list[dict[str, Any]]:
    """Construct the §6 R20 4-run counterexample:
    - Run 1: baseline A = 1e-6, candidate B = 0.0 (100% per-request ratio, tiny absolute CRPS)
    - Runs 2..4: baseline A = 1.0, candidate B = 0.999 (0.1% reduction)
    Legacy per-request ratio mean = 0.25075, min = 0.001 -> True;
    Ratio-of-means = ~0.0010 < 0.10 -> NOT_SUPPORTED.
    """
    rows: list[dict[str, Any]] = []
    specs = [
        ("sel_run_01", 1e-6, 0.0),
        ("sel_run_02", 1.0, 0.999),
        ("sel_run_03", 1.0, 0.999),
        ("sel_run_04", 1.0, 0.999),
    ]
    for run_id, crps_a, crps_b in specs:
        for attempt_idx in range(n_per_run):
            rows.append(
                {
                    "run_id": run_id,
                    "split": "SELECTION",
                    "attempt_index": attempt_idx,
                    "cell_key": ("main7b", "SELECTION", "sel_cell"),
                    "crps_model_a": crps_a,
                    "crps_model_b": crps_b,
                }
            )
    return rows


def make_selection_evidence_strong_reduction(
    *,
    n_runs: int = 4,
    n_per_run: int = 200,
    reduction: float = 0.20,
) -> list[dict[str, Any]]:
    """Construct a multi-run SELECTION fixture with consistent 20% CRPS reduction."""
    rows: list[dict[str, Any]] = []
    for r_idx in range(n_runs):
        run_id = f"sel_run_{r_idx + 1:02d}"
        base_a = 1.0 + 0.02 * r_idx
        run_red = reduction + 0.004 * (r_idx - (n_runs - 1) / 2.0)
        base_b = base_a * (1.0 - run_red)
        for attempt_idx in range(n_per_run):
            wobble_a = 1.0 + 0.01 * math.sin(attempt_idx + r_idx)
            wobble_b = 1.0 + 0.01 * math.cos(attempt_idx + r_idx)
            rows.append(
                {
                    "run_id": run_id,
                    "split": "SELECTION",
                    "attempt_index": attempt_idx,
                    "cell_key": ("main7b", "SELECTION", "sel_cell"),
                    "crps_model_a": base_a * wobble_a,
                    "crps_model_b": base_b * wobble_b,
                }
            )
    return rows


def simulate_ar1_random_effects_cell(
    *,
    k_runs: int,
    n_per_run: int,
    true_mean: float,
    sigma_between: float,
    sigma_within: float,
    rho_ar1: float,
    rng: random.Random,
    block_size: int = 100,
) -> tuple[tuple[RunBlocks, ...], dict[str, tuple[float, ...]]]:
    """Simulate k_runs with random run effect + stationary AR(1) within-run noise."""
    runs: list[RunBlocks] = []
    values: dict[str, tuple[float, ...]] = {}
    cell_key = ("main7b", "E3", f"sim_k{k_runs}", "BOUNDED_128", "POISSON_RHO", "0.75")
    innovation_sd = sigma_within * math.sqrt(max(0.0, 1.0 - rho_ar1 * rho_ar1))
    for r in range(k_runs):
        run_id = f"run_{r + 1:02d}"
        u_r = rng.gauss(0.0, sigma_between)
        eps = rng.gauss(0.0, sigma_within)
        seq: list[float] = []
        for _ in range(n_per_run):
            seq.append(true_mean + u_r + eps)
            eps = rho_ar1 * eps + rng.gauss(0.0, innovation_sd)
        runs.append(
            build_run_blocks(
                run_id,
                cell_key,
                tuple(range(n_per_run)),
                block_size=block_size,
            )
        )
        values[run_id] = tuple(seq)
    return tuple(runs), values
