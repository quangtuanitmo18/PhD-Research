from __future__ import annotations

import pytest

from analysis.main.length_model import (
    AnalysisContract,
    FinalSplitLeakageError,
    fit_length,
    mixture_cdf,
    pmf,
)


def test_online_marginalizes_instead_of_using_test_length() -> None:
    def oracle(_s: float, n: int) -> float:
        return {1: 0.25, 2: 0.75}[n]

    assert mixture_cdf(1.0, oracle, {1: 0.4, 2: 0.6}) == pytest.approx(0.55)


def test_fixed_length_point_mass_recovers_oracle() -> None:
    def oracle(s: float, n: int) -> float:
        return min(1.0, s / (n + 1))

    assert mixture_cdf(2.0, oracle, {4: 1.0}) == oracle(2.0, 4)


def test_mixture_cdf_rejects_invalid_pmf_and_bounds() -> None:
    with pytest.raises(ValueError, match="negative"):
        mixture_cdf(1.0, lambda _s, _n: 0.5, {0: -0.1, 1: 1.1}, max_tokens=1)
    with pytest.raises(ValueError, match="normalized"):
        mixture_cdf(1.0, lambda _s, _n: 0.5, {0: 0.2, 1: 0.2}, max_tokens=1)
    with pytest.raises(ValueError, match="outside"):
        mixture_cdf(1.0, lambda _s, _n: 0.5, {5: 1.0}, max_tokens=4)


def test_capped_hazard_length_model_treats_right_censoring_at_cap_and_blocks_final() -> None:
    train_rows = [
        {
            "split": "TRAIN",
            "generation_mode": "NATURAL_EOS",
            "input_tokens": 64,
            "output_max_tokens": 8,
            "output_tokens": 4,
            "c_adm": 1,
            "task_class": "short_qa",
        },
        {
            "split": "TRAIN",
            "generation_mode": "NATURAL_EOS",
            "input_tokens": 64,
            "output_max_tokens": 8,
            "output_tokens": 8,
            "c_adm": 2,
            "task_class": "summarization",
        },
        {
            "split": "TRAIN",
            "generation_mode": "FIXED_LENGTH",
            "input_tokens": 64,
            "output_max_tokens": 8,
            "output_tokens": 8,
            "c_adm": 1,
            "task_class": "continuation",
        },
    ]
    contract = AnalysisContract()
    model = fit_length(train_rows, contract)
    dist_nat = pmf(
        model,
        {"input_tokens": 64, "task_class": "short_qa", "generation_mode": "NATURAL_EOS"},
        {"c_adm": 1, "q_adm": 0},
        8,
    )
    assert len(dist_nat) == 9
    assert sum(dist_nat) == pytest.approx(1.0)
    assert all(p >= 0.0 for p in dist_nat)
    assert dist_nat[8] > 0.0

    dist_fixed = pmf(
        model,
        {"input_tokens": 64, "task_class": "short_qa", "generation_mode": "FIXED_LENGTH"},
        {"c_adm": 1, "q_adm": 0},
        8,
    )
    assert dist_fixed == [0.0] * 8 + [1.0]

    with pytest.raises(FinalSplitLeakageError):
        fit_length([*train_rows, {**train_rows[0], "split": "FINAL"}], contract)


# ---------------------------------------------------------------------------
# Gap 1, Option 1-A (decision record 2026-11-09, open values fixed 2026-11-11):
# completed-request support N in {1..M}; hazard indexed by step n >= 1; the cap enters
# only as the truncation point (no log1p(cap_m) feature). Written RED before the change.
# ---------------------------------------------------------------------------


def _gap1_train_rows() -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for idx, (n_tok, cap, c_adm, task) in enumerate(
        [
            (1, 8, 1, "short_qa"),
            (3, 8, 2, "short_qa"),
            (8, 8, 1, "summarization"),
            (5, 16, 4, "summarization"),
            (16, 16, 1, "continuation"),
            (2, 4, 1, "continuation"),
        ]
    ):
        rows.append(
            {
                "split": "TRAIN",
                "run_id": f"run-{idx % 2}",
                "generation_mode": "NATURAL_EOS",
                "input_tokens": 64 + 32 * (idx % 3),
                "output_max_tokens": cap,
                "output_tokens": n_tok,
                "c_adm": c_adm,
                "task_class": task,
            }
        )
    return rows


def test_gap1_pmf_has_zero_mass_at_n_zero_and_sums_to_one_without_renormalisation() -> None:
    model = fit_length(_gap1_train_rows(), AnalysisContract())
    x = {"input_tokens": 64, "task_class": "short_qa", "generation_mode": "NATURAL_EOS"}
    z = {"c_adm": 1, "q_adm": 0}
    dist = pmf(model, x, z, 8)
    assert len(dist) == 9
    assert dist[0] == 0.0
    assert all(p > 0.0 for p in dist[1:])
    assert sum(dist) == pytest.approx(1.0, abs=1e-12)
    # P(N = M) is the survival product over steps 1..M-1, computed without a post-hoc rescale.
    # M = 1: no hazard step is evaluated, so the mass is a point mass at N = 1.
    assert pmf(model, x, z, 1) == [0.0, 1.0]


def test_gap1_cap_is_only_a_truncation_point() -> None:
    """P(N = n | M1) == P(N = n | M2) for 1 <= n < M1 <= M2: the cap is not a hazard feature."""
    model = fit_length(_gap1_train_rows(), AnalysisContract())
    assert len(model.feature_means) == 3 + len(model.task_classes)
    assert len(model.weights) == 1 + 3 + len(model.task_classes)
    x = {"input_tokens": 96, "task_class": "summarization", "generation_mode": "NATURAL_EOS"}
    z = {"c_adm": 2, "q_adm": 0}
    small = pmf(model, x, z, 4)
    large = pmf(model, x, z, 16)
    for n in range(1, 4):
        assert small[n] == pytest.approx(large[n], abs=1e-15)
    # Truncation: the cap cell absorbs the tail beyond M1.
    assert small[4] == pytest.approx(sum(large[4:]), abs=1e-12)


@pytest.mark.parametrize("bad_n", [0, 9])
def test_gap1_fit_length_rejects_completed_rows_outside_support(bad_n: int) -> None:
    rows = _gap1_train_rows()
    rows.append({**rows[0], "output_tokens": bad_n, "output_max_tokens": 8})
    with pytest.raises(ValueError, match="output_tokens"):
        fit_length(rows, AnalysisContract())
