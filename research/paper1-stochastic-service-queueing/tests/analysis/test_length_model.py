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
