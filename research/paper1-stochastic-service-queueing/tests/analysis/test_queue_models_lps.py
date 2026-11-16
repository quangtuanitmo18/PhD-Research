"""v4 S4 (stationary part): L1 = M/M/1-LPS_K with state-dependent total rate, L1-const = M/M/K.

Oracle values come from the synthetic reference fixtures (tests/analysis/fixtures/v4_reference);
the reference implementation is never imported. Closed forms (M/M/1, Erlang C) are checked
independently of the fixtures.
"""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

import pytest

from analysis.main.queue_models import (
    LPS_POISSON_EPS,
    LPS_TAIL_EPS,
    NoStationaryMean,
    erlang_c,
    l1_const_rates,
    lps_mean_T,
    lps_mean_W,
    lps_sojourn_cdf,
    lps_stationary,
    lps_wait_ccdf,
    mmk_sojourn_cdf,
    mmk_wait_ccdf,
)

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "v4_reference"
# The reference truncates the stationary law at 1e-10 and the Poisson series and the count of
# arrivals behind the tagged request at 1e-12.
REFERENCE_TRUNCATION = {"tail_eps": 1e-10, "poisson_eps": 1e-12, "behind_eps": 1e-12}
WORLDS = ("W1", "W2", "W3")


def _rows(name: str) -> list[dict[str, Any]]:
    table = json.loads((FIXTURES / name).read_bytes())
    return [dict(zip(table["columns"], row, strict=True)) for row in table["rows"]]


def _summary() -> dict[str, Any]:
    return json.loads((FIXTURES / "summary.json").read_bytes())


def _mu(world: str) -> tuple[float, ...]:
    return tuple(_summary()["worlds"][world]["mu_l1"][1:])


def test_default_truncations_are_the_spec_values() -> None:
    assert LPS_TAIL_EPS == 1e-8
    assert LPS_POISSON_EPS == 1e-10


@pytest.mark.parametrize("world", WORLDS)
def test_sojourn_cdf_matches_reference_for_l1_and_l1_const(world: str) -> None:
    mu = _mu(world)
    mu_const = l1_const_rates(mu[-1], len(mu))
    rows = [r for r in _rows("analytic_curves.json") if r["world"] == world]
    lams = sorted({r["lam"] for r in rows})
    assert len(lams) >= 30
    for lam in (lams[0], lams[len(lams) // 3], lams[len(lams) // 2], lams[-1]):
        at = sorted((r for r in rows if r["lam"] == lam), key=lambda r: r["d"])
        ds = [r["d"] for r in at]
        l1 = lps_sojourn_cdf(ds, lam, mu, **REFERENCE_TRUNCATION)
        const = lps_sojourn_cdf(ds, lam, mu_const, **REFERENCE_TRUNCATION)
        for row, got_l1, got_const in zip(at, l1.cdf, const.cdf, strict=True):
            assert got_l1 == pytest.approx(row["P_L1"], abs=1e-9)
            assert got_const == pytest.approx(row["P_L1const"], abs=1e-9)


@pytest.mark.parametrize("world", WORLDS)
def test_stationary_mean_and_primary_deadline_probability_match_reference(world: str) -> None:
    mu = _mu(world)
    d0 = _summary()["worlds"][world]["deadlines_s"]["0.9"]
    rows = [r for r in _rows("stationary_vs_window.json") if r["world"] == world]
    assert [r["rho_nom"] for r in rows] == [0.2, 0.4, 0.6, 0.75, 0.85, 0.92]
    for row in rows:
        st = lps_stationary(row["lam"], mu, tail_eps=1e-10)
        assert st.mean_total_s == pytest.approx(row["ET_stationary"], rel=1e-9)
        assert lps_mean_T(row["lam"], mu) == pytest.approx(row["ET_stationary"], rel=1e-9)
        got = lps_sojourn_cdf([d0], row["lam"], mu, **REFERENCE_TRUNCATION).cdf[0]
        assert got == pytest.approx(row["P_d0_stationary"], abs=1e-9)


def test_stationary_law_is_normalised_and_obeys_little() -> None:
    mu = _mu("W1")
    lam = 0.85 * mu[-1]
    st = lps_stationary(lam, mu)
    assert st.k == 16
    assert math.fsum(st.pi) + st.tail_mass == pytest.approx(1.0, abs=1e-12)
    assert 0.0 < st.tail_mass < LPS_TAIL_EPS
    assert st.utilisation == pytest.approx(0.85)
    assert st.mean_total_s == pytest.approx(st.mean_in_system / lam)
    assert st.mean_wait_s == pytest.approx(st.mean_waiting / lam)
    assert lps_mean_W(lam, mu) == st.mean_wait_s
    assert st.p_wait == pytest.approx(math.fsum(st.pi[16:]) + st.tail_mass, abs=1e-12)
    # The truncated sums agree with the exact moments up to the truncated tail.
    assert math.fsum(n * p for n, p in enumerate(st.pi)) == pytest.approx(st.mean_in_system, abs=1e-5)


def test_k_equal_one_is_mm1() -> None:
    lam, mu = 0.5, 1.0
    st = lps_stationary(lam, [mu])
    assert st.mean_total_s == pytest.approx(1.0 / (mu - lam), rel=1e-12)
    assert st.mean_wait_s == pytest.approx(lam / (mu * (mu - lam)), rel=1e-12)
    assert st.p_wait == pytest.approx(lam / mu, rel=1e-12)
    ds = (0.25, 1.0, 3.0, 8.0)
    got = lps_sojourn_cdf(ds, lam, [mu]).cdf
    for d, value in zip(ds, got, strict=True):
        assert value == pytest.approx(1.0 - math.exp(-(mu - lam) * d), abs=1e-7)


def test_l1_const_is_erlang_c() -> None:
    k, mu_k = 16, 4.8
    mu_server = mu_k / k
    rates = l1_const_rates(mu_k, k)
    assert rates == tuple(c * mu_server for c in range(1, k + 1))
    for lam in (1.0, 3.0, 4.4):
        st = lps_stationary(lam, rates, tail_eps=1e-10)
        c = erlang_c(k, lam / mu_server)
        assert st.p_wait == pytest.approx(c, rel=1e-12)
        assert st.mean_wait_s == pytest.approx(c / (k * mu_server - lam), rel=1e-12)
        assert st.mean_total_s == pytest.approx(c / (k * mu_server - lam) + 1.0 / mu_server, rel=1e-12)
        ds = (1.0, 4.0, 9.0)
        got = lps_sojourn_cdf(ds, lam, rates, **REFERENCE_TRUNCATION).cdf
        for d, value in zip(ds, got, strict=True):
            assert value == pytest.approx(mmk_sojourn_cdf(d, lam, mu_server, k), abs=1e-9)
            assert lps_wait_ccdf(d, lam, rates, tail_eps=1e-12) == pytest.approx(
                mmk_wait_ccdf(d, lam, mu_server, k), abs=1e-10
            )
    # Erlang C with one server is the M/M/1 utilisation.
    assert erlang_c(1, 0.3) == pytest.approx(0.3, rel=1e-12)
    assert mmk_wait_ccdf(0.0, 3.0, mu_server, k) == pytest.approx(erlang_c(k, 3.0 / mu_server))
    assert mmk_sojourn_cdf(0.0, 3.0, mu_server, k) == 0.0


def test_wait_ccdf_is_the_geometric_closed_form() -> None:
    mu = _mu("W3")
    for rho in (0.4, 0.75, 0.92):
        lam = rho * mu[-1]
        st = lps_stationary(lam, mu, tail_eps=1e-12)
        for t in (0.0, 0.5, 2.0, 6.0):
            closed = st.p_wait * math.exp(-(mu[-1] - lam) * t)
            assert lps_wait_ccdf(t, lam, mu, tail_eps=1e-12) == pytest.approx(closed, abs=1e-10)


def test_truncation_errors_are_reported_and_small_with_defaults() -> None:
    mu = _mu("W1")
    lam = 0.92 * mu[-1]
    out = lps_sojourn_cdf((2.0, 6.0), lam, mu)
    assert out.deadlines_s == (2.0, 6.0)
    assert 0.0 <= out.poisson_truncation <= LPS_POISSON_EPS
    assert 0.0 < out.initial_tail_mass < LPS_TAIL_EPS
    assert out.n_states > 0 and out.n_terms > 0 and out.behind_cap > 0
    assert 0.0 < out.cdf[0] < out.cdf[1] < 1.0
    tight = lps_sojourn_cdf((2.0, 6.0), lam, mu, **REFERENCE_TRUNCATION)
    for loose_value, tight_value in zip(out.cdf, tight.cdf, strict=True):
        assert loose_value == pytest.approx(tight_value, abs=5e-8)
    assert lps_sojourn_cdf((0.0, -1.0), lam, mu).cdf == (0.0, 0.0)


def test_no_stationary_mean_and_invalid_inputs() -> None:
    mu = (1.0, 1.8, 2.4)
    for lam in (2.4, 2.5):
        with pytest.raises(NoStationaryMean):
            lps_stationary(lam, mu)
        with pytest.raises(NoStationaryMean):
            lps_sojourn_cdf((1.0,), lam, mu)
    with pytest.raises(NoStationaryMean):
        erlang_c(4, 4.0)
    for bad_lam in (0.0, -1.0, float("nan"), True):
        with pytest.raises(ValueError):
            lps_stationary(bad_lam, mu)
    for bad_mu in ((), (1.0, 0.0), (1.0, float("inf"))):
        with pytest.raises(ValueError):
            lps_stationary(0.5, bad_mu)
    with pytest.raises(ValueError):
        lps_stationary(0.5, mu, tail_eps=0.0)
    with pytest.raises(ValueError):
        lps_sojourn_cdf((), 0.5, mu)
    with pytest.raises(ValueError):
        l1_const_rates(4.8, 0)
    with pytest.raises(ValueError):
        erlang_c(0, 0.5)
