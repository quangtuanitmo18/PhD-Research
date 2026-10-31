"""Unit tests for Task T10 hierarchical uncertainty and adequacy decision rules."""

from __future__ import annotations

import math
from collections import Counter

import pytest

from analysis.main.uncertainty import (
    IntervalSummary,
    UncertaintyPolicy,
    build_run_blocks,
    classify_deadline_with_censoring,
    classify_interval,
    classify_metric_with_sensitivity,
    combine_metric_labels,
    derive_bootstrap_seed,
    evaluate_near_zero_or_relative_metric,
    evaluate_residual_pattern_rule,
    evaluate_tail_p99_metric,
    expand,
    hierarchical_indices,
    hyndman_fan_type7_quantile,
    model_b_gate,
    paired_bootstrap,
)
from tests.analysis import t10_fixtures


def test_t10_whole_run_interval_not_pooled_blocks() -> None:
    """Master T10 RED/GREEN test: 3x1000 constant 1/1/10 -> [1.0, 10.0], matching 27-tuple oracle."""
    runs, values = t10_fixtures.constant_runs((1.0, 1.0, 10.0), n=1000)
    policy = UncertaintyPolicy()
    out = paired_bootstrap(
        runs,
        {"mean": t10_fixtures.equal_run_mean(values)},
        policy=policy,
        seed=20261013,
    )
    assert (out["mean"].lower, out["mean"].upper) == (1.0, 10.0)
    assert out["mean"].point == pytest.approx(4.0, abs=1e-12)
    assert "FEW_CLUSTERS_COVERAGE_NOT_GUARANTEED" in out["mean"].flags

    # Also verify empirical bootstrap frequencies against exact {1: 8/27, 4: 12/27, 7: 6/27, 10: 1/27}
    resamples = hierarchical_indices(runs, seed=20261013, repetitions=policy.bootstrap_repetitions)
    runs_map = {r.run_id: r for r in runs}
    stat_fn = t10_fixtures.equal_run_mean(values)
    counts: Counter[float] = Counter()
    for res in resamples:
        expanded = [(run_id, expand((run_id, bpos), runs_map)) for run_id, bpos in res.draws]
        val = stat_fn(expanded)
        assert val is not None
        counts[round(val, 12)] += 1

    exact = t10_fixtures.exact_three_run_equal_mean_distribution(1.0, 1.0, 10.0)
    n_rep = policy.bootstrap_repetitions
    for atom, p_exact in exact.items():
        p_hat = counts[atom] / n_rep
        se = math.sqrt(p_exact * (1.0 - p_exact) / n_rep)
        assert abs(p_hat - p_exact) <= 5.0 * se


def test_t10_hierarchical_indices_structure_seed_and_order_invariance() -> None:
    """Verify k run draws, m_r block draws, independent duplicate-run block draws, seed & order invariance."""
    cell_key = ("main7b", "E3", "c1", "BOUNDED_128", "POISSON_RHO", "0.4")
    r1 = build_run_blocks("run_01", cell_key, tuple(range(250)), block_size=100)
    r2 = build_run_blocks("run_02", cell_key, tuple(range(300)), block_size=100)
    r3 = build_run_blocks("run_03", cell_key, tuple(range(150)), block_size=100)
    runs_map = {"run_01": r1, "run_02": r2, "run_03": r3}

    seed = derive_bootstrap_seed(20261013, "c1", "b=100")
    res_a = hierarchical_indices([r1, r2, r3], seed=seed, repetitions=200)
    res_b = hierarchical_indices([r3, r1, r2], seed=seed, repetitions=200)
    assert res_a == res_b

    found_distinct_dup_run_draws = False
    for res in res_a:
        assert len(res.draws) == 3
        by_run: dict[str, list[tuple[int, ...]]] = {}
        for run_id, block_positions in res.draws:
            rb = runs_map[run_id]
            assert len(block_positions) == len(rb.blocks)
            assert all(0 <= pos < len(rb.blocks) for pos in block_positions)
            by_run.setdefault(run_id, []).append(block_positions)
        for positions_list in by_run.values():
            if len(positions_list) >= 2 and positions_list[0] != positions_list[1]:
                found_distinct_dup_run_draws = True
    assert found_distinct_dup_run_draws

    # Invalid inputs raise ValueError
    with pytest.raises(ValueError, match="empty"):
        hierarchical_indices([], seed=seed, repetitions=10)
    with pytest.raises(ValueError, match="run_id"):
        build_run_blocks("   ", cell_key, (0, 1), block_size=2)
    with pytest.raises(ValueError, match="empty"):
        build_run_blocks("run_x", cell_key, (), block_size=2)
    with pytest.raises(ValueError, match="duplicate"):
        build_run_blocks("run_x", cell_key, (0, 1, 1, 2), block_size=2)

    r_other_cell = build_run_blocks("run_04", ("other", "cell"), (0, 1, 2), block_size=2)
    with pytest.raises(ValueError, match="cell_key"):
        hierarchical_indices([r1, r2, r_other_cell], seed=seed, repetitions=10)
    with pytest.raises(ValueError, match="Duplicate run_id"):
        hierarchical_indices([r1, r1, r2], seed=seed, repetitions=10)


def test_t10_build_run_blocks_disjoint_partial_and_group_keys() -> None:
    """Verify consecutive disjoint blocks, partial last block, contiguous group extension, and non-contiguous rejection."""
    cell_key = ("main7b", "E3", "c1")
    rb = build_run_blocks("run_01", cell_key, tuple(range(250)), block_size=100)
    assert [len(b) for b in rb.blocks] == [100, 100, 50]
    flattened = [idx for b in rb.blocks for idx in b]
    assert flattened == list(range(250))

    # Group key spanning block boundary 2 (block_size=3 on 6 items, group 'G1' spans indices 1,2,3)
    group_keys = ["G0", "G1", "G1", "G1", "G2", "G2"]
    rb_grouped = build_run_blocks(
        "run_01",
        cell_key,
        tuple(range(6)),
        block_size=3,
        group_keys=group_keys,
    )
    assert rb_grouped.blocks == ((0, 1, 2, 3), (4, 5))

    # Non-contiguous group key raises ValueError
    with pytest.raises(ValueError, match="contiguous"):
        build_run_blocks(
            "run_01",
            cell_key,
            tuple(range(4)),
            block_size=2,
            group_keys=["G1", "G2", "G1", "G3"],
        )


def test_t10_paired_bootstrap_structural_pairing_counting_wrapper() -> None:
    """Measured and predicted statistic callables receive the exact same expanded draws on every repetition."""
    runs, values_obs = t10_fixtures.constant_runs((2.0, 3.0, 4.0), n=120, block_size=50)
    _, values_pred = t10_fixtures.constant_runs((2.2, 3.3, 4.4), n=120, block_size=50)
    seen_obs: list[tuple[tuple[str, tuple[int, ...]], ...]] = []
    seen_pred: list[tuple[tuple[str, tuple[int, ...]], ...]] = []

    obs_fn = t10_fixtures.equal_run_mean(values_obs)
    pred_fn = t10_fixtures.equal_run_mean(values_pred)

    def wrapped_obs(draws):
        snap = tuple((rid, tuple(idxs)) for rid, idxs in draws)
        seen_obs.append(snap)
        return obs_fn(draws)

    def wrapped_pred(draws):
        snap = tuple((rid, tuple(idxs)) for rid, idxs in draws)
        seen_pred.append(snap)
        return pred_fn(draws)

    policy = UncertaintyPolicy()
    res = paired_bootstrap(
        runs,
        {"obs": wrapped_obs, "pred": wrapped_pred},
        policy=policy,
        seed=20261013,
    )
    # 1 full-sample call + 2000 bootstrap repetitions
    assert len(seen_obs) == 2001
    assert seen_obs == seen_pred
    assert res["obs"].n_usable == 2000
    assert res["pred"].n_usable == 2000


def test_t10_interval_flags_usable_degenerate_clusters_and_nonfinite() -> None:
    """Verify LOW_USABLE_RESAMPLES, DEGENERATE_UNCERTAINTY, FEW_CLUSTERS, INSUFFICIENT_CLUSTERS, and non-finite errors."""
    runs, values = t10_fixtures.constant_runs((5.0, 5.0, 5.0), n=100)
    policy = UncertaintyPolicy()

    # Degenerate zero-width interval (all 3 runs equal 5.0)
    deg = paired_bootstrap(
        runs, {"m": t10_fixtures.equal_run_mean(values)}, policy=policy, seed=42
    )["m"]
    assert deg.degenerate is True
    assert "DEGENERATE_UNCERTAINTY" in deg.flags
    assert "FEW_CLUSTERS_COVERAGE_NOT_GUARANTEED" in deg.flags

    # Low usable resamples (< 0.95 * B)
    call_counter = {"n": 0}

    def mostly_none(draws):
        call_counter["n"] += 1
        if call_counter["n"] == 1:
            return 1.0
        return 1.0 + 0.01 * call_counter["n"] if (call_counter["n"] % 2 == 0) else None

    low_u = paired_bootstrap(runs, {"m": mostly_none}, policy=policy, seed=42)["m"]
    assert low_u.n_usable < int(0.95 * 2000)
    assert "LOW_USABLE_RESAMPLES" in low_u.flags

    # Fewer than 3 clusters -> INSUFFICIENT_CLUSTERS
    runs_two = runs[:2]
    insuff = paired_bootstrap(
        runs_two, {"m": t10_fixtures.equal_run_mean(values)}, policy=policy, seed=42
    )["m"]
    assert insuff.n_clusters == 2
    assert insuff.lower is None and insuff.upper is None
    assert "INSUFFICIENT_CLUSTERS" in insuff.flags

    # Non-finite statistic raises ValueError
    with pytest.raises(ValueError, match="finite"):
        paired_bootstrap(runs, {"nan_stat": lambda _d: float("nan")}, policy=policy, seed=42)
    with pytest.raises(ValueError, match="finite"):
        paired_bootstrap(runs, {"inf_stat": lambda _d: float("inf")}, policy=policy, seed=42)


def test_t10_classify_interval_boundaries_straddling_and_flag_overrides() -> None:
    """Verify §5.1 equivalence classification table including inclusive boundaries and flag overrides."""
    policy = UncertaintyPolicy()

    def _mk(
        lo: float | None,
        hi: float | None,
        *,
        pt: float = 0.0,
        deg: bool = False,
        flags: tuple[str, ...] = (),
    ) -> IntervalSummary:
        return IntervalSummary(
            point=pt,
            lower=lo,
            upper=hi,
            level=0.95,
            n_clusters=4,
            n_requested=2000,
            n_usable=2000,
            degenerate=deg,
            flags=flags,
        )

    # Inside [-0.10, +0.10] and inclusive boundaries -> PASS
    assert (
        classify_interval(_mk(-0.08, 0.09), lower_bound=-0.10, upper_bound=0.10, policy=policy)[0]
        == "PASS"
    )
    assert (
        classify_interval(_mk(-0.10, 0.10), lower_bound=-0.10, upper_bound=0.10, policy=policy)[0]
        == "PASS"
    )

    # Straddling -> INCONCLUSIVE (STRADDLES_THRESHOLD)
    lbl, reasons = classify_interval(
        _mk(-0.05, 0.12), lower_bound=-0.10, upper_bound=0.10, policy=policy
    )
    assert lbl == "INCONCLUSIVE"
    assert "STRADDLES_THRESHOLD" in reasons

    # Outside -> FAIL
    assert (
        classify_interval(_mk(0.11, 0.30), lower_bound=-0.10, upper_bound=0.10, policy=policy)[0]
        == "FAIL"
    )
    assert (
        classify_interval(_mk(-0.30, -0.11), lower_bound=-0.10, upper_bound=0.10, policy=policy)[0]
        == "FAIL"
    )

    # FAIL with only FEW_CLUSTERS_COVERAGE_NOT_GUARANTEED remains FAIL (D4)
    lbl_fail_fc, reasons_fail_fc = classify_interval(
        _mk(0.12, 0.25, flags=("FEW_CLUSTERS_COVERAGE_NOT_GUARANTEED",)),
        lower_bound=-0.10,
        upper_bound=0.10,
        policy=policy,
    )
    assert lbl_fail_fc == "FAIL"
    assert "FEW_CLUSTERS_COVERAGE_NOT_GUARANTEED" in reasons_fail_fc

    # PASS with only FEW_CLUSTERS_COVERAGE_NOT_GUARANTEED remains PASS with flag preserved (D4)
    lbl_pass_fc, reasons_pass_fc = classify_interval(
        _mk(-0.04, 0.05, flags=("FEW_CLUSTERS_COVERAGE_NOT_GUARANTEED",)),
        lower_bound=-0.10,
        upper_bound=0.10,
        policy=policy,
    )
    assert lbl_pass_fc == "PASS"
    assert "FEW_CLUSTERS_COVERAGE_NOT_GUARANTEED" in reasons_pass_fc

    # Blocking flags force INCONCLUSIVE even when bounds are inside or outside
    for flag in (
        "LOW_USABLE_RESAMPLES",
        "DEGENERATE_UNCERTAINTY",
        "INSUFFICIENT_CLUSTERS",
        "MC_ERROR_NOT_NEGLIGIBLE",
        "INSUFFICIENT_COMPLETIONS",
        "INSUFFICIENT_TAIL_PRECISION",
        "CENSORED_TAIL",
        "CENSORED_MEAN",
    ):
        lbl_f, reasons_f = classify_interval(
            _mk(-0.02, 0.02, deg=(flag == "DEGENERATE_UNCERTAINTY"), flags=(flag,)),
            lower_bound=-0.10,
            upper_bound=0.10,
            policy=policy,
        )
        assert lbl_f == "INCONCLUSIVE"
        assert flag in reasons_f


def test_t10_near_zero_classification_once_from_full_sample() -> None:
    """Near-zero rule (D1): classified once from full-sample observed value; 1ms/1ms/2ms tolerances."""
    policy = UncertaintyPolicy()
    # Observed cell mean is 0.0005s (< 0.001s), even though one run has 0.0011s (> 0.001s)
    runs, obs_vals = t10_fixtures.constant_runs((0.0001, 0.0003, 0.0011), n=100)
    # Predicted cell mean has small positive errors within [-0.001, +0.001]s
    _, pred_vals = t10_fixtures.constant_runs((0.0004, 0.0009, 0.0018), n=100)

    res_mean = evaluate_near_zero_or_relative_metric(
        runs,
        observed_fn=t10_fixtures.equal_run_mean(obs_vals),
        predicted_fn=t10_fixtures.equal_run_mean(pred_vals),
        metric_kind="mean",
        policy=policy,
        seed=20261013,
    )
    assert res_mean["near_zero_reference"] is True
    assert res_mean["tolerance_kind"] == "absolute_s"
    assert res_mean["tolerance"] == pytest.approx(0.001)
    assert res_mean["label"] == "PASS"

    # p99 near-zero uses 0.002s tolerance
    res_p99 = evaluate_near_zero_or_relative_metric(
        runs,
        observed_fn=t10_fixtures.equal_run_mean(obs_vals),
        predicted_fn=t10_fixtures.equal_run_mean(pred_vals),
        metric_kind="p99",
        policy=policy,
        seed=20261013,
    )
    assert res_p99["near_zero_reference"] is True
    assert res_p99["tolerance"] == pytest.approx(0.002)

    # Exact zero point error with nonzero spread inside [-0.001, +0.001] -> PASS
    _, pred_zero_mean_spread = t10_fixtures.constant_runs(
        (0.0001 - 0.0003, 0.0003 + 0.0003, 0.0011), n=100
    )
    res_zero_spread = evaluate_near_zero_or_relative_metric(
        runs,
        observed_fn=t10_fixtures.equal_run_mean(obs_vals),
        predicted_fn=t10_fixtures.equal_run_mean(pred_zero_mean_spread),
        metric_kind="mean",
        policy=policy,
        seed=20261013,
    )
    assert res_zero_spread["interval"].point == pytest.approx(0.0, abs=1e-12)
    assert res_zero_spread["interval"].degenerate is False
    assert res_zero_spread["label"] == "PASS"

    # Zero-width interval (all runs have identical 0.0 error) -> INCONCLUSIVE (DEGENERATE_UNCERTAINTY)
    res_zero_deg = evaluate_near_zero_or_relative_metric(
        runs,
        observed_fn=t10_fixtures.equal_run_mean(obs_vals),
        predicted_fn=t10_fixtures.equal_run_mean(obs_vals),
        metric_kind="mean",
        policy=policy,
        seed=20261013,
    )
    assert res_zero_deg["interval"].degenerate is True
    assert res_zero_deg["label"] == "INCONCLUSIVE"
    assert "DEGENERATE_UNCERTAINTY" in res_zero_deg["reasons"]


def test_t10_tail_rules_completions_precision_and_non_tail_cell() -> None:
    """Tail rules (D7): 9999 in one run -> INSUFFICIENT_COMPLETIONS; 3x6000 not pooled; precision > 0.20 -> INCONCLUSIVE; non-tail -> NOT_TAIL_CELL."""
    policy = UncertaintyPolicy()

    # 1) Non-tail cell -> NOT_TAIL_CELL
    runs_small, vals = t10_fixtures.constant_runs((1.0, 1.1, 1.2), n=200)
    non_tail = evaluate_tail_p99_metric(
        runs_small,
        observed_p99_fn=t10_fixtures.equal_run_mean(vals),
        predicted_p99_fn=t10_fixtures.equal_run_mean(vals),
        is_tail_cell=False,
        completions_by_run={"run_01": 10000, "run_02": 10000, "run_03": 10000},
        unresolved_by_run={"run_01": 0, "run_02": 0, "run_03": 0},
        policy=policy,
        seed=20261013,
    )
    assert non_tail["label"] == "NOT_TAIL_CELL"

    # 2) 9,999 completions in one run of a tail cell -> INCONCLUSIVE (INSUFFICIENT_COMPLETIONS)
    short_one = evaluate_tail_p99_metric(
        runs_small,
        observed_p99_fn=t10_fixtures.equal_run_mean(vals),
        predicted_p99_fn=t10_fixtures.equal_run_mean(vals),
        is_tail_cell=True,
        completions_by_run={"run_01": 10000, "run_02": 9999, "run_03": 10000},
        unresolved_by_run={"run_01": 0, "run_02": 0, "run_03": 0},
        policy=policy,
        seed=20261013,
    )
    assert short_one["label"] == "INCONCLUSIVE"
    assert "INSUFFICIENT_COMPLETIONS" in short_one["reasons"]

    # 3) 3 x 6,000 completions (18,000 pooled) -> INCONCLUSIVE (INSUFFICIENT_COMPLETIONS)
    pooled_18k = evaluate_tail_p99_metric(
        runs_small,
        observed_p99_fn=t10_fixtures.equal_run_mean(vals),
        predicted_p99_fn=t10_fixtures.equal_run_mean(vals),
        is_tail_cell=True,
        completions_by_run={"run_01": 6000, "run_02": 6000, "run_03": 6000},
        unresolved_by_run={"run_01": 0, "run_02": 0, "run_03": 0},
        policy=policy,
        seed=20261013,
    )
    assert pooled_18k["label"] == "INCONCLUSIVE"
    assert "INSUFFICIENT_COMPLETIONS" in pooled_18k["reasons"]

    # 4) Observed p99 = 10.0 with interval [7.5, 12.5] (relative half-width 0.25 > 0.20)
    # Even when predicted matches observed closely so error interval is inside [-0.20, 0.20]
    runs_wide, obs_wide = t10_fixtures.constant_runs((7.5, 10.0, 12.5), n=200)
    _, pred_wide = t10_fixtures.constant_runs((7.6, 10.0, 12.4), n=200)
    imprecise = evaluate_tail_p99_metric(
        runs_wide,
        observed_p99_fn=t10_fixtures.equal_run_mean(obs_wide),
        predicted_p99_fn=t10_fixtures.equal_run_mean(pred_wide),
        is_tail_cell=True,
        completions_by_run={"run_01": 10000, "run_02": 10000, "run_03": 10000},
        unresolved_by_run={"run_01": 0, "run_02": 0, "run_03": 0},
        policy=policy,
        seed=20261013,
    )
    assert imprecise["observed_relative_half_width"] == pytest.approx(0.25, rel=1e-6)
    assert imprecise["label"] == "INCONCLUSIVE"
    assert "INSUFFICIENT_TAIL_PRECISION" in imprecise["reasons"]


def test_t10_censoring_rules_quantiles_mean_and_deadlines() -> None:
    """Censoring rules (D8): >=1% unresolved blocks p99, 0.5% does not; >1% blocks mean; deadline both-bounds rule."""
    policy = UncertaintyPolicy()
    runs, obs_vals = t10_fixtures.constant_runs((10.0, 10.2, 10.4), n=200)
    _, pred_vals = t10_fixtures.constant_runs((10.1, 10.2, 10.3), n=200)

    # 1.2% unresolved in run_02 -> blocks p99 with CENSORED_TAIL
    cens_p99 = evaluate_tail_p99_metric(
        runs,
        observed_p99_fn=t10_fixtures.equal_run_mean(obs_vals),
        predicted_p99_fn=t10_fixtures.equal_run_mean(pred_vals),
        is_tail_cell=True,
        completions_by_run={"run_01": 10000, "run_02": 10000, "run_03": 10000},
        unresolved_by_run={"run_01": 0, "run_02": 122, "run_03": 0},
        policy=policy,
        seed=20261013,
    )
    assert cens_p99["label"] == "INCONCLUSIVE"
    assert "CENSORED_TAIL" in cens_p99["reasons"]

    # 0.5% unresolved in run_02 -> p99 is identified and PASSES
    ok_p99 = evaluate_tail_p99_metric(
        runs,
        observed_p99_fn=t10_fixtures.equal_run_mean(obs_vals),
        predicted_p99_fn=t10_fixtures.equal_run_mean(pred_vals),
        is_tail_cell=True,
        completions_by_run={"run_01": 10000, "run_02": 10000, "run_03": 10000},
        unresolved_by_run={"run_01": 0, "run_02": 50, "run_03": 0},
        policy=policy,
        seed=20261013,
    )
    assert ok_p99["label"] == "PASS"
    assert "CENSORED_TAIL" not in ok_p99["reasons"]

    # Mean with > 1% censored share -> CENSORED_MEAN -> INCONCLUSIVE
    cens_mean = evaluate_near_zero_or_relative_metric(
        runs,
        observed_fn=t10_fixtures.equal_run_mean(obs_vals),
        predicted_fn=t10_fixtures.equal_run_mean(pred_vals),
        metric_kind="mean",
        completions_by_run={"run_01": 2000, "run_02": 2000, "run_03": 2000},
        unresolved_by_run={"run_01": 0, "run_02": 25, "run_03": 0},
        policy=policy,
        seed=20261013,
    )
    assert cens_mean["label"] == "INCONCLUSIVE"
    assert "CENSORED_MEAN" in cens_mean["reasons"]

    # Deadline both-bounds rule:
    # Lower bound (unresolved as misses) and upper bound (unresolved as met)
    # When both PASS -> PASS; when both FAIL -> FAIL; when they disagree -> INCONCLUSIVE
    pass_summary = IntervalSummary(0.01, -0.02, 0.03, 0.95, 4, 200, 200, False, ())
    fail_summary = IntervalSummary(0.08, 0.06, 0.12, 0.95, 4, 200, 200, False, ())
    assert classify_deadline_with_censoring(pass_summary, pass_summary, policy=policy)[0] == "PASS"
    assert classify_deadline_with_censoring(fail_summary, fail_summary, policy=policy)[0] == "FAIL"
    lbl_dis, rsn_dis = classify_deadline_with_censoring(pass_summary, fail_summary, policy=policy)
    assert lbl_dis == "INCONCLUSIVE"
    assert "DEADLINE_CENSORING_BOUNDS_DISAGREE" in rsn_dis


def test_t10_combine_metric_labels_and_block_size_sensitivity() -> None:
    """Verify combine_metric_labels truth table and block-sensitivity downgrade (only PASS downgraded)."""
    assert (
        combine_metric_labels({"m1": "PASS", "m2": "PASS", "q": "NOT_APPLICABLE"})
        == "ADEQUATE_IN_DECLARED_REGION"
    )
    assert (
        combine_metric_labels({"m1": "PASS", "m2": "PASS"}, residual_flagged=True) == "INCONCLUSIVE"
    )
    assert combine_metric_labels({"m1": "PASS", "m2": "FAIL"}) == "NOT_ADEQUATE"
    assert combine_metric_labels({"m1": "INCONCLUSIVE", "m2": "FAIL"}) == "NOT_ADEQUATE"
    assert (
        combine_metric_labels({"mean_wait_s": "FAIL", "deadline": "NOT_APPLICABLE_ARRIVALS"})
        == "NOT_ADEQUATE"
    )
    assert combine_metric_labels({"m1": "PASS", "m2": "INCONCLUSIVE"}) == "INCONCLUSIVE"

    # Block sensitivity rule:
    # Primary PASS + sensitivity INCONCLUSIVE -> downgraded to INCONCLUSIVE with BLOCK_SIZE_SENSITIVE
    lbl_p, rsn_p = classify_metric_with_sensitivity(
        primary_label="PASS",
        primary_reasons=("INTERVAL_WITHIN_THRESHOLD",),
        sensitivity_labels={50: "PASS", 200: "INCONCLUSIVE"},
    )
    assert lbl_p == "INCONCLUSIVE"
    assert "BLOCK_SIZE_SENSITIVE" in rsn_p

    # Primary FAIL is unchanged even if sensitivity is INCONCLUSIVE or PASS
    lbl_f, rsn_f = classify_metric_with_sensitivity(
        primary_label="FAIL",
        primary_reasons=("INTERVAL_OUTSIDE_THRESHOLD",),
        sensitivity_labels={50: "INCONCLUSIVE", 200: "PASS"},
    )
    assert lbl_f == "FAIL"
    assert "BLOCK_SIZE_SENSITIVE" not in rsn_f


def test_t10_hyndman_fan_type7_quantile_oracle() -> None:
    """Verify Hyndman-Fan type 7 quantile against known analytical positions."""
    vals = [10.0, 20.0, 30.0, 40.0, 50.0]
    assert hyndman_fan_type7_quantile(vals, 0.0) == pytest.approx(10.0)
    assert hyndman_fan_type7_quantile(vals, 0.5) == pytest.approx(30.0)
    assert hyndman_fan_type7_quantile(vals, 0.25) == pytest.approx(20.0)
    assert hyndman_fan_type7_quantile(vals, 0.125) == pytest.approx(15.0)
    assert hyndman_fan_type7_quantile(vals, 1.0) == pytest.approx(50.0)


def test_t10_uncertainty_policy_from_payload_strict_validation() -> None:
    """T10.3 & P1-4: UncertaintyPolicy enforces exact §4 / §16 policy constants and rejects any deviation."""
    base_payload = UncertaintyPolicy.default().to_payload()
    roundtrip = UncertaintyPolicy.from_payload(base_payload)
    assert roundtrip == UncertaintyPolicy.default()
    assert roundtrip.to_payload() == base_payload

    # bootstrap_repetitions >= 2000 succeeds; < 2000 raises ValueError
    pol_2500 = UncertaintyPolicy(bootstrap_repetitions=2500)
    assert pol_2500.bootstrap_repetitions == 2500
    with pytest.raises(ValueError, match="bootstrap_repetitions"):
        UncertaintyPolicy(bootstrap_repetitions=500)
    with pytest.raises(ValueError, match="bootstrap_repetitions"):
        UncertaintyPolicy.from_payload({**base_payload, "bootstrap_repetitions": 1999})

    # P1-4: Direct constructor and from_payload reject deviations on every §4 / §16 constant
    with pytest.raises(ValueError, match="base_seed"):
        UncertaintyPolicy(base_seed=42)
    with pytest.raises(ValueError, match="primary_block_size"):
        UncertaintyPolicy(primary_block_size=50)
    with pytest.raises(ValueError, match="sensitivity_block_sizes"):
        UncertaintyPolicy(sensitivity_block_sizes=(25, 400))
    with pytest.raises(ValueError, match="interval_level"):
        UncertaintyPolicy(interval_level=0.90)
    with pytest.raises(ValueError, match="min_usable_fraction"):
        UncertaintyPolicy(min_usable_fraction=0.50)
    with pytest.raises(ValueError, match="mc_error_fraction"):
        UncertaintyPolicy(mc_error_fraction=0.50)
    with pytest.raises(ValueError, match="ordinary_min_completions"):
        UncertaintyPolicy(ordinary_min_completions=100)

    # Missing key
    missing = dict(base_payload)
    missing.pop("bootstrap_repetitions")
    with pytest.raises(ValueError, match="missing"):
        UncertaintyPolicy.from_payload(missing)

    # Extra key
    extra = {**base_payload, "unexpected_key": 123}
    with pytest.raises(ValueError, match="extra"):
        UncertaintyPolicy.from_payload(extra)

    # Bool masquerading as number
    with pytest.raises(ValueError, match="strict int"):
        UncertaintyPolicy.from_payload({**base_payload, "bootstrap_repetitions": True})
    with pytest.raises(ValueError, match="not bool"):
        UncertaintyPolicy.from_payload({**base_payload, "interval_level": False})

    # NaN / Inf
    with pytest.raises(ValueError, match="finite"):
        UncertaintyPolicy.from_payload({**base_payload, "interval_level": float("nan")})
    with pytest.raises(ValueError, match="finite"):
        UncertaintyPolicy.from_payload({**base_payload, "mc_error_fraction": float("inf")})

    # Level not in (0, 1)
    for bad_lvl in (0.0, 1.0, -0.1, 1.2):
        with pytest.raises(ValueError, match="interval_level"):
            UncertaintyPolicy.from_payload({**base_payload, "interval_level": bad_lvl})

    # Unsorted / duplicate sensitivity sizes or equal to primary
    for bad_sens in ([200, 50], [50, 50], [50, 100, 200]):
        with pytest.raises(ValueError, match="sensitivity_block_sizes"):
            UncertaintyPolicy.from_payload({**base_payload, "sensitivity_block_sizes": bad_sens})

    # Thresholds differing from §16
    bad_thr = dict(base_payload["thresholds"])
    bad_thr["mean"] = 0.12
    with pytest.raises(ValueError, match="thresholds.mean"):
        UncertaintyPolicy.from_payload({**base_payload, "thresholds": bad_thr})

    # Near-zero tolerances differing from §16
    for nz_key, bad_nz_val in (
        ("reference_cutoff_s", 0.005),
        ("mean_s", 0.005),
        ("p95_s", 0.005),
        ("p99_s", 0.0),
        ("p99_s", 0.005),
    ):
        bad_nz = dict(base_payload["near_zero"])
        bad_nz[nz_key] = bad_nz_val
        with pytest.raises(ValueError, match=f"near_zero.{nz_key}"):
            UncertaintyPolicy.from_payload({**base_payload, "near_zero": bad_nz})

    # Tail policy differing from §4.7 / §16
    for tail_key, bad_tail_val in (
        ("min_completions_per_run", 100),
        ("max_p99_relative_half_width", 0.50),
        ("tail_cells", ["E3:0.75"]),
    ):
        bad_tail = dict(base_payload["tail"])
        bad_tail[tail_key] = bad_tail_val
        with pytest.raises(ValueError, match=f"tail.{tail_key}"):
            UncertaintyPolicy.from_payload({**base_payload, "tail": bad_tail})

    # Censoring policy differing from §4.8
    for cens_key, bad_cens_val in (
        ("quantile_unresolved", "drop"),
        ("mean_max_censored_share", 0.05),
        ("mean_max_censored_share", 0.0),
    ):
        bad_cens = dict(base_payload["censoring"])
        bad_cens[cens_key] = bad_cens_val
        with pytest.raises(ValueError, match=f"censoring.{cens_key}"):
            UncertaintyPolicy.from_payload({**base_payload, "censoring": bad_cens})
    with pytest.raises(ValueError, match="deadline_censoring"):
        UncertaintyPolicy.from_payload({**base_payload, "deadline_censoring": "ignore_unresolved"})

    # Coverage policy differing from §16
    for cov_key, bad_cov_val in (
        ("levels", [0.80, 0.95]),
        ("tolerance", 0.20),
    ):
        bad_cov = dict(base_payload["coverage"])
        bad_cov[cov_key] = bad_cov_val
        with pytest.raises(ValueError, match=f"coverage.{cov_key}"):
            UncertaintyPolicy.from_payload({**base_payload, "coverage": bad_cov})

    # Residual rule differing from §4.9
    for res_key, bad_res_val in (
        ("min_replicates", 3),
        ("bias_threshold", 0.25),
        ("min_stratum_n", 500),
    ):
        bad_res = dict(base_payload["residual_rule"])
        bad_res[res_key] = bad_res_val
        with pytest.raises(ValueError, match=f"residual_rule.{res_key}"):
            UncertaintyPolicy.from_payload({**base_payload, "residual_rule": bad_res})

    # Model B policy differing from §6
    for mb_key, bad_mb_val in (
        ("metric", "other_metric"),
        ("min_point_reduction", 0.05),
        ("min_lower_bound", -0.05),
        ("min_selection_clusters", 2),
    ):
        bad_mb = dict(base_payload["model_b"])
        bad_mb[mb_key] = bad_mb_val
        with pytest.raises(ValueError, match=f"model_b.{mb_key}"):
            UncertaintyPolicy.from_payload({**base_payload, "model_b": bad_mb})


def test_t10_d6_a1_zero_width_outside_tolerance_and_boundary_probability() -> None:
    """D6-A2 (P1): (a) zero-width outside tolerance -> FAIL; (b) all zero-width intervals inside tolerance (including boundary probabilities across clustered runs with n=2000 or n=40) -> INCONCLUSIVE with DEGENERATE_UNCERTAINTY."""
    policy = UncertaintyPolicy()

    # (a) 3 runs with constant observed 1.5 and predicted 1.0 -> relative error -1/3 outside [-0.10, +0.10] -> FAIL
    runs_a, obs_a = t10_fixtures.constant_runs((1.5, 1.5, 1.5), n=2000)
    _, pred_a = t10_fixtures.constant_runs((1.0, 1.0, 1.0), n=2000)
    res_a = evaluate_near_zero_or_relative_metric(
        runs_a,
        observed_fn=t10_fixtures.equal_run_mean(obs_a),
        predicted_fn=t10_fixtures.equal_run_mean(pred_a),
        metric_kind="mean",
        completions_by_run={"run_01": 2000, "run_02": 2000, "run_03": 2000},
        policy=policy,
        seed=20261013,
    )
    assert res_a["interval"].degenerate is True
    assert res_a["label"] == "FAIL"
    assert "DEGENERATE_UNCERTAINTY" in res_a["reasons"]
    assert "INTERVAL_OUTSIDE_THRESHOLD" in res_a["reasons"]
    assert combine_metric_labels({"mean_total_s": res_a["label"]}) == "NOT_ADEQUATE"

    # Non-degenerate blocking flag still forces INCONCLUSIVE even when zero-width interval is outside tolerance
    deg_out = IntervalSummary(
        point=-0.333333,
        lower=-0.333333,
        upper=-0.333333,
        level=0.95,
        n_clusters=3,
        n_requested=2000,
        n_usable=2000,
        degenerate=True,
        flags=("DEGENERATE_UNCERTAINTY", "FEW_CLUSTERS_COVERAGE_NOT_GUARANTEED"),
    )
    lbl_blocked, rsn_blocked = classify_interval(
        deg_out,
        lower_bound=-0.10,
        upper_bound=0.10,
        extra_flags=("CENSORED_MEAN",),
        policy=policy,
    )
    assert lbl_blocked == "INCONCLUSIVE"
    assert "CENSORED_MEAN" in rsn_blocked

    # (b) Boundary probability with 3 runs x 2000 requests (Codex counterexample):
    # Under within-run cluster dependence, binomial request-level bound is invalid -> INCONCLUSIVE with DEGENERATE_UNCERTAINTY
    deg_zero = IntervalSummary(
        point=0.0,
        lower=0.0,
        upper=0.0,
        level=0.95,
        n_clusters=3,
        n_requested=2000,
        n_usable=2000,
        degenerate=True,
        flags=("DEGENERATE_UNCERTAINTY", "FEW_CLUSTERS_COVERAGE_NOT_GUARANTEED"),
    )
    lbl_b, rsn_b = classify_interval(
        deg_zero,
        lower_bound=-0.05,
        upper_bound=0.05,
        boundary_probability=True,
        min_run_n=2000,
        policy=policy,
    )
    assert lbl_b == "INCONCLUSIVE"
    assert "DEGENERATE_UNCERTAINTY" in rsn_b
    assert "BOUNDARY_PROBABILITY" not in rsn_b

    lbl_dl_b, rsn_dl_b = classify_deadline_with_censoring(
        deg_zero,
        deg_zero,
        boundary_probability_lower=True,
        boundary_probability_upper=True,
        min_run_n=2000,
        policy=policy,
    )
    assert lbl_dl_b == "INCONCLUSIVE"
    assert "DEGENERATE_UNCERTAINTY" in rsn_dl_b
    assert "BOUNDARY_PROBABILITY" not in rsn_dl_b

    # (b-short) Boundary probability with n = 40 -> also INCONCLUSIVE with DEGENERATE_UNCERTAINTY
    lbl_b40, rsn_b40 = classify_interval(
        deg_zero,
        lower_bound=-0.05,
        upper_bound=0.05,
        boundary_probability=True,
        min_run_n=40,
        policy=policy,
    )
    assert lbl_b40 == "INCONCLUSIVE"
    assert "DEGENERATE_UNCERTAINTY" in rsn_b40
    assert "BOUNDARY_PROBABILITY" not in rsn_b40

    # (c) Zero-width non-boundary latency error [0.0, 0.0] -> INCONCLUSIVE with DEGENERATE_UNCERTAINTY
    lbl_c, rsn_c = classify_interval(
        deg_zero,
        lower_bound=-0.10,
        upper_bound=0.10,
        boundary_probability=False,
        policy=policy,
    )
    assert lbl_c == "INCONCLUSIVE"
    assert "DEGENERATE_UNCERTAINTY" in rsn_c


def test_t10_model_b_gate_r20_counterexample_and_cluster_rules() -> None:
    """T10.5: §6 R20 counterexample -> NOT_SUPPORTED; <3 runs -> INCONCLUSIVE; 20% over 4 runs -> ESCALATION_SUPPORTED."""
    policy = UncertaintyPolicy()
    cell_key = ("main7b", "SELECTION", "sel_cell")

    # 1) §6 R20 counterexample: A = (1e-6, 1, 1, 1), B = (0, 0.999, 0.999, 0.999)
    runs_r20, vals_a_r20 = t10_fixtures.constant_runs(
        (1e-6, 1.0, 1.0, 1.0), n=200, cell_key=cell_key
    )
    _, vals_b_r20 = t10_fixtures.constant_runs((0.0, 0.999, 0.999, 0.999), n=200, cell_key=cell_key)
    out_r20 = model_b_gate(
        runs_r20,
        values_a_by_run=vals_a_r20,
        values_b_by_run=vals_b_r20,
        policy=policy,
    )
    assert out_r20["decision"] == "NOT_SUPPORTED"
    assert out_r20["escalate_to_model_b"] is False
    assert out_r20["point_relative_crps_reduction"] == pytest.approx(0.001, rel=1e-3)
    assert "ci_lower_bound" not in out_r20

    # 2) Only 2 selection runs -> INCONCLUSIVE (INSUFFICIENT_CLUSTERS)
    out_two = model_b_gate(
        runs_r20[:2],
        values_a_by_run={k: vals_a_r20[k] for k in ("run_01", "run_02")},
        values_b_by_run={k: vals_b_r20[k] for k in ("run_01", "run_02")},
        policy=policy,
    )
    assert out_two["decision"] == "INCONCLUSIVE"
    assert out_two["escalate_to_model_b"] is False
    assert "INSUFFICIENT_CLUSTERS" in out_two["flags"]

    # 3) Consistent ~20% reduction across 4 runs with non-degenerate run variation -> ESCALATION_SUPPORTED
    runs_strong, vals_a_strong = t10_fixtures.constant_runs(
        (1.00, 1.02, 1.04, 1.06), n=200, cell_key=cell_key
    )
    _, vals_b_strong = t10_fixtures.constant_runs(
        (0.81, 0.80, 0.82, 0.83), n=200, cell_key=cell_key
    )
    out_strong = model_b_gate(
        runs_strong,
        values_a_by_run=vals_a_strong,
        values_b_by_run=vals_b_strong,
        policy=policy,
    )
    assert out_strong["decision"] == "ESCALATION_SUPPORTED"
    assert out_strong["escalate_to_model_b"] is True
    assert out_strong["point_relative_crps_reduction"] >= 0.10
    assert out_strong["interval"]["lower"] > 0.0
    assert "ci_lower_bound" not in out_strong


def test_t10_residual_pattern_rule_d9() -> None:
    """D9: >=2 replicates with same-sign bias > 10% in adjacent strata with n >= 100 flags residual rule."""
    policy = UncertaintyPolicy()
    flagged = evaluate_residual_pattern_rule(
        [
            ("rho=0.25", [(0.02, 150), (-0.01, 150), (0.03, 150)]),
            ("rho=0.40", [(0.12, 150), (0.14, 150), (0.04, 150)]),
            ("rho=0.60", [(0.13, 150), (0.11, 150), (-0.02, 150)]),
        ],
        policy=policy,
    )
    assert flagged["flagged"] is True
    assert len(flagged["adjacent_biased_strata"]) == 1

    not_flagged = evaluate_residual_pattern_rule(
        [
            ("rho=0.25", [(0.12, 150), (0.14, 150), (0.04, 150)]),
            ("rho=0.40", [(-0.12, 150), (-0.14, 150), (0.04, 150)]),
            ("rho=0.60", [(0.13, 90), (0.11, 90), (0.15, 90)]),  # n < 100
        ],
        policy=policy,
    )
    assert not_flagged["flagged"] is False
