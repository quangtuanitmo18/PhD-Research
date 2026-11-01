"""Family-specific estimation tests (methodology revision 2026-11-01).

Each parametric service family must be fitted by its own maximum likelihood on TRAIN, so the
family comparison on SELECTION is not biased by a lognormal-derived parameter mapping.
"""

from __future__ import annotations

import math
import random

import pytest

from analysis.main.length_model import AnalysisContract, FinalSplitLeakageError, SplitIsolationError
from analysis.main.service_model import fit_service, service_distribution_spec

TASKS = ("SYNTHETIC_RETRIEVAL", "BOUNDED_SUMMARIZATION", "TEXT_CONTINUATION")
TRUE_W = (-3.0, 0.15, 0.55, 0.10)  # intercept, log1p(Lin), log1p(N), log(C_adm)


def _features(rng: random.Random) -> dict[str, object]:
    lin = rng.choice((64, 256, 1024, 4096))
    n_tok = rng.randint(8, 512)
    c_adm = rng.randint(1, 16)
    return {
        "input_tokens": lin,
        "output_tokens": n_tok,
        "c_adm": c_adm,
        "q_adm": 0,
        "task_class": TASKS[0],
        "generation_mode": "NATURAL_EOS",
        "split": "TRAIN",
    }


def _eta(row: dict[str, object]) -> float:
    return (
        TRUE_W[0]
        + TRUE_W[1] * math.log1p(int(row["input_tokens"]))
        + TRUE_W[2] * math.log1p(int(row["output_tokens"]))
        + TRUE_W[3] * math.log(int(row["c_adm"]))
    )


def _sample(family: str, n: int, seed: int, param: float) -> list[dict[str, object]]:
    rng = random.Random(seed)
    rows = []
    for _ in range(n):
        row = _features(rng)
        loc = math.exp(_eta(row))
        if family == "lognormal":
            s_val = rng.lognormvariate(math.log(loc), param)
        elif family == "gamma":  # loc = mean, param = shape k
            s_val = rng.gammavariate(param, loc / param)
        else:  # weibull: loc = scale, param = shape k
            s_val = rng.weibullvariate(loc, param)
        rows.append({**row, "service_s": max(1e-6, s_val)})
    return rows


def _log_pdf(spec_kind: str, params: tuple[float, ...], y: float) -> float:
    if spec_kind == "lognormal":
        mu, sigma = params
        z = (math.log(y) - mu) / sigma
        return -math.log(y * sigma * math.sqrt(2.0 * math.pi)) - 0.5 * z * z
    if spec_kind == "gamma":
        k, theta = params
        return (k - 1.0) * math.log(y) - y / theta - math.lgamma(k) - k * math.log(theta)
    k, lam = params
    return math.log(k / lam) + (k - 1.0) * math.log(y / lam) - (y / lam) ** k


def _mean_loglik(family: str, rows: list[dict[str, object]], test: list[dict[str, object]]) -> float:
    model = fit_service(rows, family, AnalysisContract())
    total = 0.0
    for r in test:
        spec = service_distribution_spec(model, r, r, int(r["output_tokens"]))
        total += _log_pdf(spec.kind, tuple(spec.parameters), float(r["service_s"]))
    return total / len(test)


@pytest.mark.parametrize(
    ("family", "param", "expected_dispersion"),
    [
        ("lognormal", 0.6, 0.6),  # sigma
        ("gamma", 4.0, 0.5),  # CV = 1/sqrt(k)
        ("weibull", 2.0, 0.5),  # b = 1/k
    ],
)
def test_each_family_recovers_its_own_dispersion(
    family: str, param: float, expected_dispersion: float
) -> None:
    rows = _sample(family, 1500, seed=7, param=param)
    model = fit_service(rows, family, AnalysisContract())
    assert model.dispersion == pytest.approx(expected_dispersion, rel=0.08)
    # Location weights recover the generating log-location (mean / scale / median).
    for got, want in zip(model.weights_natural[:4], TRUE_W, strict=True):
        assert got == pytest.approx(want, abs=0.25)


def test_weibull_shape_is_not_the_lognormal_residual_heuristic() -> None:
    """Old mapping k = 1/sigma_log gave ~1.56 for k=2 data (sd(log S) = pi/(k sqrt 6))."""
    rows = _sample("weibull", 1500, seed=11, param=2.0)
    model = fit_service(rows, "weibull", AnalysisContract())
    shape_k = 1.0 / model.dispersion
    assert shape_k == pytest.approx(2.0, rel=0.08)
    legacy_k = math.sqrt(6.0) * 2.0 / math.pi
    assert abs(shape_k - legacy_k) > 0.3


@pytest.mark.parametrize("true_family", ["lognormal", "gamma", "weibull"])
def test_true_family_wins_held_out_likelihood(true_family: str) -> None:
    param = {"lognormal": 0.6, "gamma": 4.0, "weibull": 2.0}[true_family]
    train = _sample(true_family, 1500, seed=21, param=param)
    test = [{**r, "split": "SELECTION"} for r in _sample(true_family, 1500, seed=22, param=param)]
    scores = {fam: _mean_loglik(fam, train, test) for fam in ("lognormal", "gamma", "weibull")}
    assert max(scores, key=scores.__getitem__) == true_family, scores


def test_fit_service_rejects_selection_and_unlabelled_rows() -> None:
    rows = _sample("lognormal", 50, seed=3, param=0.5)
    with pytest.raises(SplitIsolationError):
        fit_service([*rows, {**rows[0], "split": "SELECTION"}], "lognormal")
    unlabelled = {k: v for k, v in rows[0].items() if k != "split"}
    with pytest.raises(SplitIsolationError):
        fit_service([*rows, unlabelled], "gamma")
    with pytest.raises(FinalSplitLeakageError):
        fit_service([*rows, {**rows[0], "split": "FINAL"}], "weibull")


def test_dispersion_floor_is_family_neutral_on_log_scale() -> None:
    """Review round 1 (P1-b): at the floor, Weibull must not be forced wider than lognormal/gamma."""
    rows = _sample("lognormal", 800, seed=5, param=0.01)
    ln = fit_service(rows, "lognormal", AnalysisContract())
    wb = fit_service(rows, "weibull", AnalysisContract())
    assert ln.dispersion == pytest.approx(0.05)
    # Weibull log-sd = pi * b / sqrt(6) equals the lognormal floor of 0.05
    assert math.pi * wb.dispersion / math.sqrt(6.0) == pytest.approx(0.05, rel=1e-9)
