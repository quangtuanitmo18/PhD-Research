# Paper 1 — erratum to DR-2 R5.2: how the interval of the batching gain G is reported

**Status: SIGNED by the researcher in chat on 2026-11-16** ("G interval (R5.2): do not invent a
standard error for lambda_cap. Report G with two separate components: the per-mark-mean t
interval (delta method, stochastic part) and G at the two ends of the CAP-CAL bracket
(resolution part). Record as an erratum to DR-2 R5.2 in a new note; the paper will say the
interval reflects CAP-CAL resolution and S0 variability."). DR-2
(`docs/decisions/2026-11-14-paper1-dr2-model-set.md`) is not edited.

## What R5.2 says

"G = λ̂_cap · E[S₀], reported with a 95 % interval (delta method over the CAP-CAL estimate and
the per-mark means)."

## Why it cannot be done as written

λ̂_cap is the lower end of the bracket that CAP-CAL reaches by bisection
(`qualification/capacity-<model>.json`: `lambda_cap_hat_rps`, `bracket_rps`). It is not an
estimate with a sampling distribution, and the capacity report has no standard error for it. A
delta method "over the CAP-CAL estimate" would need one to be invented.

## What is reported instead

G = λ̂_cap · E[S₀] as the point value, with two components that are kept apart:

1. **Variability of S₀.** The 95 % t interval of E[S₀] = ¼ Σ_m Ê_m[S] (the equal-weight mean of
   the four per-mark means of the CL-MIX1 k = 1 TRAIN runs), with standard error
   ¼ · √(Σ_m s_m² / n_m) and Welch–Satterthwaite degrees of freedom, multiplied by λ̂_cap.
2. **Resolution of CAP-CAL.** G evaluated at the two ends of the CAP-CAL bracket.

Neither is a confidence interval of G in the full probabilistic sense, and they are not
combined into one. The paper says that the interval of G reflects the resolution of CAP-CAL
and the variability of S₀.

Implemented in `analysis/preregistered/diagnostics_v4.py` (`g_interval_95_s0_variability`,
`s0_interval_degrees_of_freedom`, `g_at_capacity_bracket`); test in
`tests/analysis/test_v4_diagnostics.py`. The value of G is unchanged by this erratum; R5.1,
R5.3 and R5.4 are unchanged.
