"""Reproduce synthetic closeout values; no real data, network or model fitting."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import sys
from dataclasses import asdict
from decimal import Decimal, localcontext
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))

from analysis.main.probability_scores import (
    CrpsPolicy,
    DistributionSpec,
    crps_distribution,
    crps_mixture,
    distribution_tail_first_moment,
)
from tests.analysis.t8_fixtures import independent_gauss_legendre_crps_oracle


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    policy = CrpsPolicy()
    rows = []

    def add(name, result, expected, tolerance, inputs, reference):
        error = abs(result.value_s - expected)
        assert error <= tolerance, (name, error, tolerance)
        rows.append({"case": name, "inputs": inputs, "observed": result.value_s,
                     "expected": expected, "absolute_error": error,
                     "test_tolerance_s": tolerance, "reference": reference,
                     "diagnostics": asdict(result)})

    add("point", crps_distribution(DistributionSpec("point", (100.0,)), 1.0, policy=policy),
        99.0, 1e-12, {"location": 100, "y": 1}, "absolute error")
    add("empirical", crps_distribution(DistributionSpec("empirical", support=(0.0, 2.0),
        probabilities=(0.25, 0.75)), 1.0, policy=policy), 5 / 8, 1e-12,
        {"support": [0, 2], "weights": [0.25, 0.75], "y": 1}, "exact rational energy form")
    with localcontext() as ctx:
        ctx.prec = 50
        exp_ref = float(-Decimal(2) + 4 * Decimal("-0.5").exp())
    add("exponential", crps_distribution(DistributionSpec("gamma", (1.0, 2.0)),
        1.0, policy=policy), exp_ref, 1e-12, {"scale": 2, "y": 1}, "Decimal50 closed form")
    add("weibull_y0", crps_distribution(DistributionSpec("weibull", (2.0, 1.0)),
        0.0, policy=policy), math.sqrt(math.pi) / (2 * math.sqrt(2)), 1e-12,
        {"shape": 2, "scale": 1, "y": 0}, "integral exp(-2*s*s) over nonnegative support")
    for weights in (("0.25", "0.75"), ("0.5", "0.5")):
        with localcontext() as ctx:
            ctx.prec = 50
            means = (Decimal(1), Decimal(10))
            probs = tuple(Decimal(p) for p in weights)
            first = sum(p * (1 - m + 2 * m * (-1 / m).exp())
                        for p, m in zip(probs, means, strict=True))
            pair = sum(probs[i] * probs[j] * (means[i] + means[j]
                       - 2 * means[i] * means[j] / (means[i] + means[j]))
                       for i in range(2) for j in range(2))
            expected = float(first - pair / 2)
        probs_float = tuple(float(p) for p in weights)
        result = crps_mixture((DistributionSpec("gamma", (1.0, 1.0)),
                              DistributionSpec("gamma", (1.0, 10.0))),
                             probs_float, 1.0, policy=policy)
        add("exponential_mixture", result, expected, 1e-8,
            {"scales": [1, 10], "weights": probs_float, "y": 1}, "Decimal50 energy form")

    def ln_cdf(s):
        return 0.0 if s <= 0 else 0.5 * math.erfc(-math.log(s) / (2 * math.sqrt(2)))

    def ln_sf(s):
        return 1.0 if s <= 0 else 0.5 * math.erfc(math.log(s) / (2 * math.sqrt(2)))

    reference, refinement = independent_gauss_legendre_crps_oracle(
        ln_cdf, ln_sf, 1.0, math.exp(24), panels=2048)
    assert refinement < 1e-7
    add("lognormal", crps_distribution(DistributionSpec("lognormal", (0.0, 2.0)),
        1.0, policy=policy), reference, 1e-6, {"mu": 0, "sigma": 2, "y": 1},
        {"method": "independent GL8 analytic CDF/SF", "refinement_difference": refinement,
         "upper_s": math.exp(24), "panels": 2048})
    tail_actual = distribution_tail_first_moment(DistributionSpec("gamma", (1.0, 2.0)), 4.0)
    tail_expected = 6 * math.exp(-2)
    assert abs(tail_actual - tail_expected) < 1e-12
    source_files = ("analysis/main/probability_scores.py", "tests/analysis/t8_fixtures.py")
    payload = {"evidence_kind": "OFFLINE_SYNTHETIC", "policy": asdict(policy),
               "cases": rows, "exponential_tail_check": {
                   "scale": 2, "upper_s": 4, "first_tail_moment": tail_actual,
                   "expected_first_tail_moment": tail_expected,
                   "stop_loss_for_comparison_only": 2 * math.exp(-2)},
               "source_sha256": {p: hashlib.sha256((ROOT / p).read_bytes()).hexdigest()
                                 for p in source_files}}
    with args.output.open("x", encoding="utf-8") as stream:
        json.dump(payload, stream, indent=2, sort_keys=True, allow_nan=False)
        stream.write("\n")
    print(json.dumps({"checked_cases": len(rows), "output": str(args.output)}, indent=2))


if __name__ == "__main__":
    main()
