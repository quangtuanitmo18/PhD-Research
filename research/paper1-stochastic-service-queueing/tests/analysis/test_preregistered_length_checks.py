"""Pre-registered TRAIN-only checks of the length model (Gap 1 record §1.4 and §1.5).

Values fixed on 2026-11-11 (record §4a): TOST on OR_2 = exp(beta * ln 2) with delta = 0.05,
alpha = 0.05 (central 90 % cluster-bootstrap CI over runs, B = 2000); cap-invariance
threshold 0.95 on P02/P06 pairs. Written RED before the implementation.
"""

from __future__ import annotations

import math
import random
from typing import Any

import pytest

from analysis.main.length_model import AnalysisContract, SplitIsolationError
from analysis.preregistered.length_checks import (
    CAP_INVARIANCE_THRESHOLD,
    TOST_ALPHA,
    TOST_B,
    TOST_DELTA,
    c_adm_equivalence_tost,
    cap_invariance_check,
)


def _pair_rows(n_pairs: int, n_mismatch: int) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for i in range(n_pairs):
        n_high = 10 + (i * 37) % 300  # some below 32, some above
        n_low = min(n_high, 32)
        if i < n_mismatch:
            n_low = max(1, n_low - 1)
        for cell, cap, n_val in (("P02", 32, n_low), ("P06", 1024, n_high)):
            rows.append(
                {
                    "split": "TRAIN",
                    "cell_id": cell,
                    "replicate_seed": 11 + (i % 2) * 18,
                    "prompt_id": f"prompt-{i:04d}",
                    "generation_mode": "NATURAL_EOS",
                    "input_tokens": 64,
                    "output_max_tokens": cap,
                    "output_tokens": n_val,
                    "c_adm": 1,
                    "task_class": "SYNTHETIC_RETRIEVAL",
                    "completed": True,
                }
            )
    return rows


def test_cap_invariance_pass_at_threshold_and_fail_below() -> None:
    assert CAP_INVARIANCE_THRESHOLD == 0.95
    rep_pass = cap_invariance_check(_pair_rows(20, 1))
    assert rep_pass["n_pairs"] == 20
    assert rep_pass["match_rate"] == pytest.approx(0.95)
    assert rep_pass["decision"] == "PASS"
    assert rep_pass["threshold"] == 0.95
    assert rep_pass["rule"].startswith("N(cap 32) == min(N(cap 1024), 32)")
    assert set(rep_pass["per_seed"]) == {11, 29}

    rep_fail = cap_invariance_check(_pair_rows(20, 2))
    assert rep_fail["match_rate"] == pytest.approx(0.90)
    assert rep_fail["decision"] == "FAIL"
    assert rep_fail["mismatched_prompt_ids"] == ["prompt-0000", "prompt-0001"]


def test_cap_invariance_insufficient_and_train_only() -> None:
    rep = cap_invariance_check(_pair_rows(20, 0)[:1])
    assert rep["decision"] == "INSUFFICIENT_PAIRS"
    assert rep["n_pairs"] == 0
    bad = _pair_rows(4, 0)
    bad[0]["split"] = "SELECTION"
    with pytest.raises(SplitIsolationError):
        cap_invariance_check(bad)


def _hazard_rows(*, n_runs: int, per_run: int, per_doubling_or: float, seed: int) -> list[dict[str, Any]]:
    """Geometric N with per-step hazard odds scaled by per_doubling_or ** log2(c_adm)."""
    rng = random.Random(seed)
    rows: list[dict[str, Any]] = []
    base_h = 0.25
    for r in range(n_runs):
        for i in range(per_run):
            c_adm = (1, 2, 4, 8, 16)[(r + i) % 5]
            odds = (base_h / (1 - base_h)) * (per_doubling_or ** math.log2(c_adm))
            h = odds / (1 + odds)
            cap = 64
            n = 1
            while n < cap and rng.random() >= h:
                n += 1
            rows.append(
                {
                    "split": "TRAIN",
                    "run_id": f"run-{r}",
                    "generation_mode": "NATURAL_EOS",
                    "input_tokens": (64, 256, 1024)[i % 3],
                    "output_max_tokens": cap,
                    "output_tokens": n,
                    "c_adm": c_adm,
                    "task_class": ("SYNTHETIC_RETRIEVAL", "BOUNDED_SUMMARIZATION")[i % 2],
                    "completed": True,
                }
            )
    return rows


def test_tost_constants_match_signed_values() -> None:
    assert (TOST_DELTA, TOST_ALPHA, TOST_B) == (0.05, 0.05, 2000)


def test_tost_report_structure_and_null_effect_ci_contains_one() -> None:
    rows = _hazard_rows(n_runs=6, per_run=30, per_doubling_or=1.0, seed=7)
    rep = c_adm_equivalence_tost(rows, B=20, seed=20261013)
    assert rep["delta"] == 0.05 and rep["alpha"] == 0.05 and rep["B"] == 20
    assert rep["n_runs"] == 6 and rep["n_rows"] == 180
    assert rep["equivalence_bounds"] == pytest.approx((1 / 1.05, 1.05))
    assert rep["ci_level"] == pytest.approx(0.90)
    assert rep["point_converged"] is True
    lo, hi = rep["or2_ci"]
    assert lo <= rep["or2_point"] <= hi
    assert lo < 1.0 < hi
    assert rep["decision"] in {"EQUIVALENT", "NOT_EQUIVALENT", "INCONCLUSIVE"}
    assert rep["n_usable"] == 20
    sec = rep["secondary_expected_n"]
    assert sec["reference"] == {"input_tokens": 256, "output_max_tokens": 128, "task_class": "SYNTHETIC_RETRIEVAL"}
    assert sec["c_adm_1"]["point"] > 0 and sec["c_adm_16"]["point"] > 0
    assert len(sec["difference_ci"]) == 2
    assert rep["decision_is_reporting_only"] is True


def test_tost_detects_a_large_concurrency_effect() -> None:
    rows = _hazard_rows(n_runs=6, per_run=40, per_doubling_or=0.7, seed=3)
    rep = c_adm_equivalence_tost(rows, B=20, seed=20261013)
    assert rep["or2_point"] < 0.9
    assert rep["decision"] == "NOT_EQUIVALENT"


def test_tost_refuses_non_train_rows_and_unconverged_fit() -> None:
    rows = _hazard_rows(n_runs=3, per_run=10, per_doubling_or=1.0, seed=1)
    rows[0] = {**rows[0], "split": "SELECTION"}
    with pytest.raises(SplitIsolationError):
        c_adm_equivalence_tost(rows, B=5, seed=1)
    good = _hazard_rows(n_runs=3, per_run=10, per_doubling_or=1.0, seed=1)
    rep = c_adm_equivalence_tost(good, B=5, seed=1, contract=AnalysisContract(l2_penalty=0.0, max_iter=1))
    assert rep["point_converged"] is False
    assert rep["decision"] == "INCONCLUSIVE"
    assert "NOT_CONVERGED" in rep["flags"]
