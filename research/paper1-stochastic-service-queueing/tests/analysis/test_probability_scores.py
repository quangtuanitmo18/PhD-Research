from __future__ import annotations

import math
from decimal import Decimal, localcontext
from fractions import Fraction

import pytest

from analysis.main.probability_scores import (
    CrpsNumericalError,
    CrpsPolicy,
    DistributionSpec,
    UnsupportedTailContractError,
    crps_distribution,
    crps_from_cdf,
    crps_mixture,
    distribution_tail_first_moment,
    regularized_gamma_pq,
)
from tests.analysis.t8_fixtures import (
    ORACLE_EXP_MIX_1_10_Y1,
    ORACLE_EXP_SCALE2_Y1,
    ORACLE_LN_MU0_SIGMA2_Y1,
    fraction_empirical_crps_double_sum,
    independent_equal_shape_weibull_mixture_energy_oracle,
    independent_exponential_mixture_energy_oracle,
    independent_gauss_legendre_crps_oracle,
    independent_lognormal_mixture_energy_oracle,
)


def test_t8_single_point_mass_and_scaling_identity() -> None:
    policy = CrpsPolicy()
    res_100 = crps_distribution(DistributionSpec("point", (100.0,)), 1.0, policy=policy)
    assert res_100.value_s == pytest.approx(99.0, abs=1e-12)
    assert res_100.tail_bound_s == 0.0
    assert res_100.converged is True

    res_1 = crps_distribution(DistributionSpec("point", (1.0,)), 1.5, policy=policy)
    assert res_1.value_s == pytest.approx(0.5, abs=1e-12)

    # Scaling identity: CRPS(c * X, c * y) == c * CRPS(X, y) for c > 0
    for c_scale in (0.25, 3.5, 10.0):
        y_base = 1.2
        # Lognormal: c * exp(N(mu, sigma^2)) ~ LN(mu + log(c), sigma)
        ln_base = crps_distribution(DistributionSpec("lognormal", (0.3, 0.7)), y_base, policy=policy)
        ln_scaled = crps_distribution(
            DistributionSpec("lognormal", (0.3 + math.log(c_scale), 0.7)),
            c_scale * y_base,
            policy=policy,
        )
        assert ln_scaled.value_s == pytest.approx(c_scale * ln_base.value_s, rel=1e-12, abs=1e-12)

        # Gamma: c * Gamma(k, theta) ~ Gamma(k, c * theta)
        ga_base = crps_distribution(DistributionSpec("gamma", (1.7, 0.8)), y_base, policy=policy)
        ga_scaled = crps_distribution(
            DistributionSpec("gamma", (1.7, c_scale * 0.8)),
            c_scale * y_base,
            policy=policy,
        )
        assert ga_scaled.value_s == pytest.approx(c_scale * ga_base.value_s, rel=1e-12, abs=1e-12)

        # Weibull: c * Weibull(k, lambda) ~ Weibull(k, c * lambda)
        wb_base = crps_distribution(DistributionSpec("weibull", (1.4, 0.9)), y_base, policy=policy)
        wb_scaled = crps_distribution(
            DistributionSpec("weibull", (1.4, c_scale * 0.9)),
            c_scale * y_base,
            policy=policy,
        )
        assert wb_scaled.value_s == pytest.approx(c_scale * wb_base.value_s, rel=1e-12, abs=1e-12)


def test_t8_empirical_sorted_matches_exact_fraction_double_sum_and_duplicates() -> None:
    policy = CrpsPolicy()
    # Reference §5: support (0, 2), weights (1/4, 3/4), y=1 -> 5/8 = 0.625
    frac_ref = fraction_empirical_crps_double_sum(
        (Fraction(0), Fraction(2)),
        (Fraction(1, 4), Fraction(3, 4)),
        Fraction(1),
    )
    assert frac_ref == Fraction(5, 8)
    emp_spec = DistributionSpec("empirical", support=(0.0, 2.0), probabilities=(0.25, 0.75))
    emp_res = crps_distribution(emp_spec, 1.0, policy=policy)
    assert emp_res.value_s == pytest.approx(float(frac_ref), abs=1e-14)
    assert emp_res.value_s != pytest.approx(1.0)

    # Unsorted with duplicate support values
    raw_support = (Fraction(5, 2), Fraction(1, 2), Fraction(5, 2), Fraction(0, 1), Fraction(1, 2), Fraction(4, 1))
    raw_probs = (Fraction(1, 8), Fraction(1, 4), Fraction(1, 8), Fraction(1, 6), Fraction(1, 12), Fraction(1, 4))
    for y_frac in (Fraction(0, 1), Fraction(3, 4), Fraction(5, 2), Fraction(6, 1)):
        exact_val = float(fraction_empirical_crps_double_sum(raw_support, raw_probs, y_frac))
        dup_spec = DistributionSpec(
            "empirical",
            support=tuple(float(x) for x in raw_support),
            probabilities=tuple(float(p) for p in raw_probs),
        )
        assert dup_spec.support == (0.0, 0.5, 2.5, 4.0)
        got = crps_distribution(dup_spec, float(y_frac), policy=policy)
        assert got.value_s == pytest.approx(exact_val, abs=1e-14)

    # Point-law limit when all empirical mass is on one value
    deg_spec = DistributionSpec("empirical", support=(3.25, 3.25, 3.25), probabilities=(0.2, 0.3, 0.5))
    assert crps_distribution(deg_spec, 1.0, policy=policy).value_s == pytest.approx(2.25, abs=1e-14)


def test_t8_gamma_and_weibull_reduce_to_exponential() -> None:
    expected = ORACLE_EXP_SCALE2_Y1
    policy = CrpsPolicy()
    for law in (
        DistributionSpec("gamma", (1.0, 2.0)),
        DistributionSpec("weibull", (1.0, 2.0)),
    ):
        result = crps_distribution(law, 1.0, policy=policy)
        assert result.value_s == pytest.approx(expected, abs=1e-12)


def test_t8_single_closed_forms_match_independent_gauss_legendre_grid() -> None:
    policy = CrpsPolicy()

    # Reference §5: LN(mu=0, sigma=2), y=1 -> ~0.826088662765524
    ln_broad = crps_distribution(DistributionSpec("lognormal", (0.0, 2.0)), 1.0, policy=policy)
    assert ln_broad.value_s == pytest.approx(ORACLE_LN_MU0_SIGMA2_Y1, abs=1e-12)

    # Lognormal boundary y=0 and sigma=0 point limit
    for mu, sigma in ((-0.4, 0.05), (0.0, 0.15), (0.2, 0.5), (0.0, 2.0)):
        m = math.exp(mu + 0.5 * sigma * sigma)
        expected_y0 = 2.0 * m * (0.5 * math.erfc(sigma / 2.0))
        got_y0 = crps_distribution(DistributionSpec("lognormal", (mu, sigma)), 0.0, policy=policy)
        assert got_y0.value_s == pytest.approx(expected_y0, abs=1e-12)

    ln_point_lim = crps_distribution(DistributionSpec("lognormal", (math.log(3.5), 0.0)), 1.25, policy=policy)
    assert ln_point_lim.value_s == pytest.approx(2.25, abs=1e-12)

    # Lognormal grid vs independent Gauss-Legendre integration of analytic CDF/SF
    sqrt2 = math.sqrt(2.0)
    for sigma in (0.05, 0.15, 0.5, 2.0):
        for mu in (-0.3, 0.4):
            spec = DistributionSpec("lognormal", (mu, sigma))
            u_top = math.exp(mu + max(12.0 * sigma, sigma * sigma + 10.0 * sigma))
            assert distribution_tail_first_moment(spec, u_top) < 1e-12
            cdf_fn = lambda s, mu=mu, sigma=sigma: 0.0 if s <= 0.0 else 0.5 * math.erfc(-(math.log(s) - mu) / (sigma * sqrt2))
            sf_fn = lambda s, mu=mu, sigma=sigma: 1.0 if s <= 0.0 else 0.5 * math.erfc((math.log(s) - mu) / (sigma * sqrt2))
            for y_obs in (0.25, 1.0, 2.5):
                closed_res = crps_distribution(spec, y_obs, policy=policy)
                gl_val, gl_diff = independent_gauss_legendre_crps_oracle(
                    cdf_fn, sf_fn, y_obs, max(u_top, y_obs + 1.0), panels=512 if sigma < 1.5 else 2048
                )
                assert gl_diff < 1e-7
                assert closed_res.value_s == pytest.approx(gl_val, abs=1e-6)

    # Gamma shapes k in {0.5, 1.0, 2.0} using exact analytic CDF/SF identities (erf, exp, Erlang-2)
    gamma_cases = [
        (
            0.5,
            1.6,
            lambda s: 0.0 if s <= 0.0 else math.erf(math.sqrt(s / 1.6)),
            lambda s: 1.0 if s <= 0.0 else math.erfc(math.sqrt(s / 1.6)),
        ),
        (
            1.0,
            1.6,
            lambda s: 0.0 if s <= 0.0 else -math.expm1(-s / 1.6),
            lambda s: 1.0 if s <= 0.0 else math.exp(-s / 1.6),
        ),
        (
            2.0,
            1.6,
            lambda s: 0.0 if s <= 0.0 else 1.0 - (1.0 + s / 1.6) * math.exp(-s / 1.6),
            lambda s: 1.0 if s <= 0.0 else (1.0 + s / 1.6) * math.exp(-s / 1.6),
        ),
    ]
    for k_shape, theta, g_cdf, g_sf in gamma_cases:
        spec = DistributionSpec("gamma", (k_shape, theta))
        u_top = 80.0 * theta
        assert distribution_tail_first_moment(spec, u_top) < 1e-12
        for y_obs in (0.3, 1.2, 3.5):
            closed_res = crps_distribution(spec, y_obs, policy=policy)
            gl_val, gl_diff = independent_gauss_legendre_crps_oracle(g_cdf, g_sf, y_obs, u_top, panels=512)
            assert gl_diff < 1e-8
            assert closed_res.value_s == pytest.approx(gl_val, abs=1e-7)

    # Weibull shapes k in {0.5, 1.0, 2.0} vs independent Gauss-Legendre integration
    for k_shape in (0.5, 1.0, 2.0):
        for lam in (0.7, 2.0):
            spec = DistributionSpec("weibull", (k_shape, lam))
            u_top = lam * (45.0 ** (1.0 / k_shape))
            assert distribution_tail_first_moment(spec, u_top) < 1e-12
            w_cdf = lambda s, k=k_shape, l=lam: 0.0 if s <= 0.0 else -math.expm1(-((s / l) ** k))
            w_sf = lambda s, k=k_shape, l=lam: 1.0 if s <= 0.0 else math.exp(-((s / l) ** k))
            for y_obs in (0.2, 1.0, 2.8):
                closed_res = crps_distribution(spec, y_obs, policy=policy)
                gl_val, gl_diff = independent_gauss_legendre_crps_oracle(
                    w_cdf, w_sf, y_obs, max(u_top, y_obs + 1.0), panels=1024 if k_shape == 0.5 else 512
                )
                assert gl_diff < 1e-7
                assert closed_res.value_s == pytest.approx(gl_val, abs=1e-6)


def test_t8_invalid_parameters_special_function_exhaustion_and_bool_rejection() -> None:
    with pytest.raises(UnsupportedTailContractError):
        DistributionSpec("cauchy", (0.0, 1.0))

    with pytest.raises(ValueError):
        DistributionSpec("point", (True,))  # type: ignore[arg-type]

    with pytest.raises(ValueError):
        DistributionSpec("point", (-0.1,))

    with pytest.raises(ValueError, match="non-negative"):
        DistributionSpec("empirical", support=(1.0, 2.0), probabilities=(-0.1, 1.1))

    with pytest.raises(ValueError, match="sum to 1"):
        DistributionSpec("empirical", support=(1.0, 2.0), probabilities=(0.2, 0.2))

    with pytest.raises(ValueError):
        DistributionSpec("lognormal", (0.0, -0.1))

    with pytest.raises(ValueError):
        DistributionSpec("gamma", (0.0, 1.0))

    with pytest.raises(ValueError):
        DistributionSpec("weibull", (1.0, 0.0))

    with pytest.raises(ValueError):
        CrpsPolicy(max_evaluations=True)  # type: ignore[arg-type]

    with pytest.raises(CrpsNumericalError):
        crps_distribution(DistributionSpec("point", (1.0,)), -0.5)

    with pytest.raises(CrpsNumericalError):
        crps_distribution(DistributionSpec("point", (1.0,)), math.nan)

    # Special function iteration exhaustion must raise CrpsNumericalError, never return unconverged values
    with pytest.raises(CrpsNumericalError, match="failed to converge"):
        regularized_gamma_pq(5.0, 3.0, max_iter=2)

    with pytest.raises(CrpsNumericalError, match="failed to converge"):
        regularized_gamma_pq(2.5, 4.0, max_iter=2)


def test_t8_online_mixture_is_not_average_component_crps() -> None:
    laws = (DistributionSpec("point", (0.0,)), DistributionSpec("point", (2.0,)))
    got = crps_mixture(laws, (0.25, 0.75), 1.0, policy=CrpsPolicy())
    assert got.value_s == pytest.approx(0.625, abs=1e-12)
    assert got.value_s != pytest.approx(1.0)

    # One-component mixture must match crps_distribution
    single_law = DistributionSpec("gamma", (1.5, 0.8))
    single_res = crps_distribution(single_law, 1.1)
    mix_res = crps_mixture((single_law,), (1.0,), 1.1)
    assert mix_res.value_s == pytest.approx(single_res.value_s, abs=1e-15)


def test_t8_exponential_lognormal_and_weibull_mixtures_match_independent_energy_oracles() -> None:
    policy = CrpsPolicy()

    # Reference §5: Exp mixture scales (1, 10), weights (1/4, 3/4), y=1 -> 2.4411600820342057
    exp_oracle = independent_exponential_mixture_energy_oracle((1.0, 10.0), (0.25, 0.75), 1.0)
    assert exp_oracle == pytest.approx(ORACLE_EXP_MIX_1_10_Y1, abs=1e-14)

    gamma_exp_mix = crps_mixture(
        (DistributionSpec("gamma", (1.0, 1.0)), DistributionSpec("gamma", (1.0, 10.0))),
        (0.25, 0.75),
        1.0,
        policy=policy,
    )
    weibull_exp_mix = crps_mixture(
        (DistributionSpec("weibull", (1.0, 1.0)), DistributionSpec("weibull", (1.0, 10.0))),
        (0.25, 0.75),
        1.0,
        policy=policy,
    )
    assert gamma_exp_mix.value_s == pytest.approx(ORACLE_EXP_MIX_1_10_Y1, abs=1e-8)
    assert weibull_exp_mix.value_s == pytest.approx(ORACLE_EXP_MIX_1_10_Y1, abs=1e-8)
    assert gamma_exp_mix.tail_bound_s <= 0.25 * policy.abs_tol_s
    assert gamma_exp_mix.error_estimate_s <= policy.abs_tol_s + policy.rel_tol * gamma_exp_mix.value_s

    # Broad-tail Lognormal mixtures (including sigma=2, widely separated scales, and low-prob distant component)
    ln_cases = [
        ([(0.0, 0.5), (1.2, 2.0)], [0.4, 0.6], 1.0),
        ([(-2.0, 0.25), (3.5, 1.2)], [0.5, 0.5], 0.8),
        ([(0.0, 0.2), (4.5, 0.5)], [0.98, 0.02], 1.0),
    ]
    for params, weights, y_obs in ln_cases:
        oracle_val = independent_lognormal_mixture_energy_oracle(params, weights, y_obs)
        specs = tuple(DistributionSpec("lognormal", p) for p in params)
        got = crps_mixture(specs, weights, y_obs, policy=policy)
        assert got.value_s == pytest.approx(oracle_val, abs=1e-7)
        # Verify refinement stability
        tighter = CrpsPolicy(abs_tol_s=1e-9, rel_tol=1e-8, selection_abs_cap_s=1e-9)
        got_tight = crps_mixture(specs, weights, y_obs, policy=tighter)
        assert abs(got.value_s - got_tight.value_s) <= got.error_estimate_s

    # Heavy-tail Weibull k=0.5 mixture vs independent equal-shape Weibull energy oracle
    wb_scales = (0.5, 4.0, 12.0)
    wb_weights = (0.5, 0.3, 0.2)
    wb_oracle = independent_equal_shape_weibull_mixture_energy_oracle(0.5, wb_scales, wb_weights, 1.5)
    wb_specs = tuple(DistributionSpec("weibull", (0.5, sc)) for sc in wb_scales)
    wb_got = crps_mixture(wb_specs, wb_weights, 1.5, policy=policy)
    assert wb_got.value_s == pytest.approx(wb_oracle, rel=1e-6, abs=1e-7)


def test_t8_crps_from_cdf_tail_contract_and_work_exhaustion_failures() -> None:
    # Unannotated callback or upper_s=4.0 alone must fail closed with UnsupportedTailContractError
    with pytest.raises(UnsupportedTailContractError):
        crps_from_cdf(lambda s: float(s >= 100.0), 1.0)

    with pytest.raises(UnsupportedTailContractError):
        crps_from_cdf(lambda s: float(s >= 100.0), 1.0, upper_s=4.0)

    with pytest.raises(UnsupportedTailContractError):
        crps_from_cdf(lambda s: float(s >= 100.0), 1.0, upper_s=4.0, support_upper_s=100.0)

    # Explicit support_upper_s=100 and breakpoint at 100 scores 99.0 at y=1
    got_99 = crps_from_cdf(
        lambda s: float(s >= 100.0),
        1.0,
        upper_s=101.0,
        support_upper_s=100.0,
        breakpoints_s=(100.0,),
        steps=40400,
    )
    assert got_99 == pytest.approx(99.0, abs=1e-9)

    # Callback that does not reach 1.0 by declared support_upper_s is rejected
    with pytest.raises(UnsupportedTailContractError, match="violates declared finite support_upper_s"):
        crps_from_cdf(lambda s: float(s >= 100.0), 1.0, support_upper_s=50.0)

    # Out-of-bounds or non-monotone CDF callbacks raise CrpsNumericalError (never silently clipped)
    with pytest.raises(CrpsNumericalError, match="out-of-range"):
        crps_from_cdf(lambda s: -0.2 if s < 1.0 else 1.0, 0.5, support_upper_s=2.0)

    with pytest.raises(CrpsNumericalError, match="monotonicity"):
        crps_from_cdf(
            lambda s: 0.8 if 0.2 < s < 0.8 else (0.2 if s < 1.5 else 1.0),
            0.5,
            support_upper_s=2.0,
            breakpoints_s=(0.2, 0.8, 1.5),
        )

    # Work exhaustion and tail doubling exhaustion raise CrpsNumericalError
    tiny_budget_policy = CrpsPolicy(max_evaluations=16, max_depth=2, max_tail_doublings=2)
    with pytest.raises(CrpsNumericalError):
        crps_mixture(
            (DistributionSpec("lognormal", (0.0, 2.0)), DistributionSpec("lognormal", (5.0, 2.0))),
            (0.5, 0.5),
            1.0,
            policy=tiny_budget_policy,
        )


@pytest.mark.parametrize("weights", [("0.25", "0.75"), ("0.5", "0.5")])
def test_closeout_exponential_mixture_report_weights(weights):
    # Independent energy form in Decimal50; no production CDF/scorer in the oracle.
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
    result = crps_mixture(
        (DistributionSpec("gamma", (1.0, 1.0)), DistributionSpec("gamma", (1.0, 10.0))),
        tuple(float(p) for p in weights), 1.0, policy=CrpsPolicy(),
    )
    assert result.value_s == pytest.approx(expected, abs=1e-8)


def test_closeout_weibull_zero_and_tail_bound_not_stop_loss():
    # At y=0, CRPS for Weibull(k=2, lambda=1) is integral exp(-2*s*s) ds.
    expected = math.sqrt(math.pi) / (2 * math.sqrt(2))
    result = crps_distribution(DistributionSpec("weibull", (2.0, 1.0)),
                               0.0, policy=CrpsPolicy())
    assert result.value_s == pytest.approx(expected, abs=1e-12)
    # E[X 1{X>U}] = (U+theta)*exp(-U/theta), NOT theta*exp(-U/theta).
    theta, upper = 2.0, 4.0
    first_moment = distribution_tail_first_moment(DistributionSpec("gamma", (1.0, theta)),
                                                 upper)
    assert first_moment == pytest.approx((upper + theta) * math.exp(-upper / theta), abs=1e-12)
    assert first_moment > theta * math.exp(-upper / theta)
