"""E[ln S] closed forms (H3 amendment 2026-12-07 §2 item 2, §9): checked against Monte Carlo."""

from __future__ import annotations

import math
import random

import pytest

from analysis.main import service_model as sm
from analysis.main.probability_scores import DistributionSpec

CASES = [
    DistributionSpec(kind="lognormal", parameters=(-1.2, 0.077)),
    DistributionSpec(kind="lognormal", parameters=(0.3, 0.6)),
    DistributionSpec(kind="gamma", parameters=(1.0 / 0.08**2, 0.4 * 0.08**2)),
    DistributionSpec(kind="gamma", parameters=(2.5, 0.2)),
    DistributionSpec(kind="weibull", parameters=(1.0 / 0.07, 0.35)),
    DistributionSpec(kind="weibull", parameters=(1.3, 2.0)),
]


@pytest.mark.parametrize("spec", CASES, ids=lambda s: f"{s.kind}{s.parameters}")
def test_expected_log_s_matches_monte_carlo(spec):
    rng = random.Random(20261207)
    n = 200_000
    logs = [math.log(sm.sample_distribution(spec, rng)) for _ in range(n)]
    mean = math.fsum(logs) / n
    sd = math.sqrt(math.fsum((v - mean) ** 2 for v in logs) / (n - 1))
    assert abs(sm.expected_log_s(spec) - mean) < 4.0 * sd / math.sqrt(n)


def test_expected_log_s_by_hand():
    assert sm.expected_log_s(DistributionSpec(kind="lognormal", parameters=(-0.7, 0.3))) == -0.7
    # gamma k = 1 (exponential, scale 2): psi(1) + ln 2 = -gamma_E + ln 2
    assert sm.expected_log_s(DistributionSpec(kind="gamma", parameters=(1.0, 2.0))) == pytest.approx(
        -0.5772156649015329 + math.log(2.0), abs=1e-10)
    # Weibull k = 1 is the same exponential
    assert sm.expected_log_s(DistributionSpec(kind="weibull", parameters=(1.0, 2.0))) == pytest.approx(
        -0.5772156649015329 + math.log(2.0), abs=1e-15)
    assert sm.expected_log_s(DistributionSpec(kind="point", parameters=(3.0,))) == math.log(3.0)
    emp = DistributionSpec(kind="empirical", parameters=(), support=(1.0, math.e), probabilities=(0.5, 0.5))
    assert sm.expected_log_s(emp) == pytest.approx(0.5)
