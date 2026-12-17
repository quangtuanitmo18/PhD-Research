"""Qualify overhead gate with 12 blocks per cell (signed Category B addendum 2026-12-17, §1 item 1 and §4).

Each model x regime cell runs the six permutations of ``OVERHEAD_BLOCK_ORDERS`` twice (blocks 0-5, then 6-11 in
the same order). The bounds are exp(mean +/- t(0.95; 11) * sd / sqrt(12)) of the per-block log ratio. Thresholds,
the 90 % level, 64 measured / 20 setup requests, regimes and models are unchanged. The overlap / queue-while-active
coverage minimum keeps the source design's proportion (5 of 6 -> 10 of 12).
"""

from __future__ import annotations

import math
import statistics

import pytest

import paper1.nvidia_qualification as qual
from paper1.nvidia_qualification import (
    ConditionBlockMeasurement,
    make_overhead_fixture,
    overhead_bounds_diagnostics,
    run_qualification,
    run_runtime_qualification,
)

SIX_PERMUTATIONS = (
    ("A", "B", "C"),
    ("A", "C", "B"),
    ("B", "A", "C"),
    ("B", "C", "A"),
    ("C", "A", "B"),
    ("C", "B", "A"),
)


def _student_t_cdf(x: float, df: int, steps: int = 200_000) -> float:
    """CDF of Student's t by Simpson's rule on [0, x] (pure Python; no scipy in the venv)."""
    c = math.gamma((df + 1) / 2) / (math.sqrt(df * math.pi) * math.gamma(df / 2))

    def pdf(t: float) -> float:
        return c * (1 + t * t / df) ** (-(df + 1) / 2)

    h = x / steps
    s = pdf(0.0) + pdf(x)
    for i in range(1, steps):
        s += (4 if i % 2 else 2) * pdf(i * h)
    return 0.5 + s * h / 3


def test_block_count_and_schedule_are_the_six_permutations_twice() -> None:
    assert qual.OVERHEAD_BLOCK_ORDERS == SIX_PERMUTATIONS  # unchanged
    assert qual.OVERHEAD_BLOCK_COUNT == 12
    assert qual.OVERHEAD_BLOCK_SCHEDULE == SIX_PERMUTATIONS + SIX_PERMUTATIONS
    for blk in range(6):
        assert qual.OVERHEAD_BLOCK_SCHEDULE[blk + 6] == qual.OVERHEAD_BLOCK_SCHEDULE[blk]


def test_attempt_counts_scale_with_twelve_blocks() -> None:
    assert qual.SETUP_REQUESTS_PER_CONDITION == 20  # unchanged
    assert qual.MEASURED_REQUESTS_PER_CONDITION == 64  # unchanged
    assert qual.ATTEMPTS_PER_MODEL == 2 * 12 * 3 * 84 == 6048
    assert qual.TOTAL_OVERHEAD_ATTEMPTS == 2 * 6048 == 12096


def test_t_critical_df11_constant() -> None:
    assert qual._T_CRIT_DF11_90_TWO_SIDED == 1.7958848187040437
    assert _student_t_cdf(qual._T_CRIT_DF11_90_TWO_SIDED, 11) == pytest.approx(0.95, abs=1e-10)


def test_coverage_minimum_keeps_five_of_six_proportion() -> None:
    assert qual.OVERHEAD_COVERAGE_MIN_BLOCKS == 10
    assert qual.OVERHEAD_COVERAGE_MIN_BLOCKS / qual.OVERHEAD_BLOCK_COUNT == 5 / 6


def test_bounds_at_n12_match_hand_computation() -> None:
    logs = [0.01, -0.02, 0.03, 0.0, 0.015, -0.005, 0.02, -0.01, 0.025, 0.005, -0.015, 0.01]
    den = [100.0 + i for i in range(12)]
    num = [d * math.exp(x) for d, x in zip(den, logs, strict=True)]
    mean = sum(logs) / 12
    sd = statistics.stdev(logs)
    half = 1.7958848187040437 * sd / math.sqrt(12)
    lower, upper = qual._paired_log_ratio_bounds(num, den)
    assert lower == pytest.approx(math.exp(mean - half), rel=1e-12)
    assert upper == pytest.approx(math.exp(mean + half), rel=1e-12)


def test_bounds_refuse_six_blocks() -> None:
    with pytest.raises(ValueError, match="12"):
        qual._paired_log_ratio_bounds([1.0] * 6, [1.0] * 6)


def test_fixture_qualifies_with_144_rows_72_per_model_and_36_per_cell() -> None:
    fixture = make_overhead_fixture(cb_ratio=1.01, ba_ratio=1.00)
    rows = list(fixture.backend())
    assert len(rows) == 144  # 2 models x 2 regimes x 12 blocks x 3 conditions (was 72)
    for model in ("main7b", "external3b"):
        assert sum(r.model_id == model for r in rows) == 72
        for regime, *_ in qual.OVERHEAD_REGIMES:
            cell = [r for r in rows if (r.model_id, r.regime_id) == (model, regime)]
            assert len(cell) == 36
            assert sorted({r.block_index for r in cell}) == list(range(12))
            for blk in range(12):
                order = tuple(r.condition for r in cell if r.block_index == blk)
                assert order == SIX_PERMUTATIONS[blk % 6]
    report = run_qualification(fixture.config, fixture.backend, fixture.evidence_sink)
    assert report.status == "QUALIFIED", report.reasons
    assert report.attempts_per_model == 6048 and report.total_overhead_attempts == 12096


def _six_block_rows() -> list[ConditionBlockMeasurement]:
    return [r for r in make_overhead_fixture().backend() if r.block_index < 6]


def test_a_six_block_report_is_refused() -> None:
    rows = _six_block_rows()
    report = run_qualification({"models": ("main7b", "external3b")}, lambda: rows, [])
    assert report.status == "FAILED"
    assert "TOTAL_MEASUREMENT_ROWS_MISMATCH" in report.reasons
    assert any(r.startswith("MISSING_BLOCKS_") for r in report.reasons)


def test_block_index_twelve_is_invalid_and_eleven_is_valid() -> None:
    rows = list(make_overhead_fixture().backend())
    assert not any(r.startswith("INVALID_BLOCK_INDEX") for r in run_qualification(
        {"models": ("main7b", "external3b")}, lambda: rows, []).reasons)
    first = rows[0]
    bad = type(first)(**{**{f: getattr(first, f) for f in first.__slots__}, "block_index": 12})
    report = run_qualification({"models": ("main7b", "external3b")}, lambda: [bad, *rows[1:]], [])
    assert "INVALID_BLOCK_INDEX_12" in report.reasons


def test_second_pass_order_is_checked() -> None:
    rows = list(make_overhead_fixture().backend())
    # swap the order of two conditions in block 7 of one cell (A,C,B expected)
    idx = [i for i, r in enumerate(rows)
           if (r.model_id, r.regime_id, r.block_index) == ("main7b", "burst4", 7)]
    rows[idx[1]], rows[idx[2]] = rows[idx[2]], rows[idx[1]]
    report = run_qualification({"models": ("main7b", "external3b")}, lambda: rows, [])
    assert "BLOCK_ORDER_MISMATCH_main7b_burst4_7" in report.reasons


@pytest.mark.parametrize(("blocks", "status"), [(12, "QUALIFIED"), (10, "QUALIFIED"), (9, "INCONCLUSIVE")])
def test_coverage_needs_ten_of_twelve(blocks: int, status: str) -> None:
    fixture = make_overhead_fixture(overlap_blocks=blocks, burst32_queued_blocks=blocks)
    rep = run_qualification(fixture.config, fixture.backend, fixture.evidence_sink)
    assert rep.status == status, rep.reasons
    if status == "INCONCLUSIVE":
        assert any(r.startswith("INSUFFICIENT_OVERLAP_") for r in rep.reasons)
        assert any(r.startswith("INSUFFICIENT_QUEUE_WHILE_ACTIVE_") for r in rep.reasons)


def test_diagnostics_use_all_twelve_blocks() -> None:
    fixture = make_overhead_fixture(cb_ratio=1.01, ba_ratio=1.00)
    rows = list(fixture.backend())
    diag = overhead_bounds_diagnostics(rows)
    assert len(diag) == 4 and all(e["complete"] for e in diag)
    # dropping a second-pass block makes the group incomplete
    rows = [r for r in rows if not (r.model_id == "main7b" and r.regime_id == "burst4" and r.block_index == 11)]
    diag = {(e["model_id"], e["regime_id"]): e for e in overhead_bounds_diagnostics(rows)}
    assert diag[("main7b", "burst4")]["complete"] is False


def test_runtime_qualification_runs_twelve_blocks_in_schedule_order() -> None:
    calls: list[tuple[str, str, int, str]] = []
    by_key = {(r.model_id, r.regime_id, r.block_index, r.condition): r for r in make_overhead_fixture().backend()}

    def runner(model_id, regime_id, blk_idx, cond, _setup, _measured):
        calls.append((model_id, regime_id, blk_idx, cond))
        return by_key[(model_id, regime_id, blk_idx, cond)]

    report = run_runtime_qualification(block_runner=runner)
    assert report.status == "QUALIFIED", report.reasons
    assert len(calls) == 144
    cell = [(b, c) for m, r, b, c in calls if (m, r) == ("main7b", "burst4")]
    assert [b for b, _ in cell] == [b for b in range(12) for _ in range(3)]
    assert [c for _, c in cell] == [c for perm in SIX_PERMUTATIONS * 2 for c in perm]
