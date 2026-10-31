# Task T10 Statistical Validation Report: Hierarchical Uncertainty, Block Sensitivity & Adequacy Gates

- **Date:** 2026-10-27
- **Task:** `T10` (`T10.0`–`T10.6`: Hierarchical Uncertainty and Adequacy Gates — `R14–R20`)
- **Validation Script:** [`.superpowers/sdd/2026-10-27-t10-hierarchical-uncertainty/generate_t10_validation.py`](file:///Users/quangtuan/Workspace/University/PhD/.worktrees/paper1-wp0-wp1/.superpowers/sdd/2026-10-27-t10-hierarchical-uncertainty/generate_t10_validation.py)
- **Raw Validation JSON:** [`.superpowers/sdd/2026-10-27-t10-hierarchical-uncertainty/t10-statistical-validation.json`](file:///Users/quangtuan/Workspace/University/PhD/.worktrees/paper1-wp0-wp1/.superpowers/sdd/2026-10-27-t10-hierarchical-uncertainty/t10-statistical-validation.json) and [`results/reports/nvidia-remediation-v1/t10-statistical-validation.json`](file:///Users/quangtuan/Workspace/University/PhD/.worktrees/paper1-wp0-wp1/research/paper1-stochastic-service-queueing/results/reports/nvidia-remediation-v1/t10-statistical-validation.json)
- **Interpreter & Platform:** Python `3.14.4 (main, Apr  7 2026, 13:13:20) [Clang 21.0.0 (clang-2100.0.123.102)]` on `macOS-26.5.2-arm64-arm-64bit-Mach-O` (stdlib only, fixed deterministic seeds)
- **Data Provenance:** 100% synthetic offline validation. Real `FINAL` data was never read or tuned upon; `scientific_acceptance=False`.

---

## 1. Exact 27-Point Enumeration vs Hierarchical Bootstrap (`3 × 1000` Constant-Run Fixture)

For three constant runs with values `(1.0, 1.0, 10.0)` and `1000` records per run (`b = 100`, `m_r = 10` blocks per run), the two-stage hierarchical bootstrap draws `k = 3` runs with replacement (`3^3 = 27` equally likely run-multisets) and `10` blocks with replacement inside each drawn run. Because each run is constant, the equal-run mean takes four distinct values `{1.0, 4.0, 7.0, 10.0}` with exact multinomial probabilities `{8/27, 12/27, 6/27, 1/27}`.

Running `paired_bootstrap` (`B = 2000`, `seed = 20261013`) in [`analysis/main/uncertainty.py`](file:///Users/quangtuan/Workspace/University/PhD/.worktrees/paper1-wp0-wp1/research/paper1-stochastic-service-queueing/analysis/main/uncertainty.py) yields:

| Resampled Cell Mean | Exact Probability | Bootstrap Frequency (`B=2000`) | Binomial SE | $\|z\|$-Score ($\le 5.0$) |
| --- | --- | --- | --- | --- |
| `1.0` | `8/27 = 0.296296` | `0.281500` | `0.010210` | `1.4491` |
| `4.0` | `12/27 = 0.444444` | `0.461500` | `0.011111` | `1.5350` |
| `7.0` | `6/27 = 0.222222` | `0.224500` | `0.009296` | `0.2450` |
| `10.0` | `1/27 = 0.037037` | `0.032500` | `0.004223` | `1.0744` |

### Legacy Pooled Block Bootstrap vs Hierarchical Interval Width

| Method | 95% Percentile Interval | Width | Narrowing Ratio (Legacy / Hierarchical) |
| --- | --- | --- | --- |
| Legacy pooled 100-record block bootstrap (`R14` defect) | `[2.500000, 5.500000]` | `3.000000` | `0.333333` (3× artificially narrow) |
| T10 two-stage hierarchical bootstrap (`uncertainty.py`) | `[1.000000, 10.000000]` | `9.000000` | `1.000000` (exact whole-run support) |

---

## 2. Empirical Coverage Study Across Cluster Counts (`k ∈ {3, 10, 30}`)

To document the finite-cluster behavior of the two-stage hierarchical percentile bootstrap (reported per `T10.6` as a characterization study, not a pass threshold), `generate_t10_validation.py:90-156` simulated **500 independent cells** for each cluster count `k ∈ {3, 10, 30}` under a random-effects + AR(1) data-generating process:
- True cell mean $\mu = 1.0$, between-run random effect $u_r \sim \mathcal{N}(0, \sigma_b^2)$ with $\sigma_b = 0.25$;
- Within-run autocorrelated series $e_{r,t} = \rho_{\text{AR}} e_{r,t-1} + \sqrt{1 - \rho_{\text{AR}}^2}\,\varepsilon_{r,t}$ with $\rho_{\text{AR}} = 0.50$, $\sigma_w = 0.15$, and $n_r = 600$ requests per run (`b = 100`, `B = 400` bootstrap repetitions per simulated cell).

| Cluster Count `k` | Simulated Cells | Empirical Coverage of Nominal 95% Interval | MC SE | Mean Interval Width | Reference Benchmark / Bound | Mandatory Flag at `k=3` |
| --- | --- | --- | --- | --- | --- | --- |
| `k = 3` | `500` | `0.7180` (71.8%) | `0.0201` | `0.4148` | `0.7500` ($k=3$ sign-convex-hull ceiling $1 - 2^{-(3-1)}$) | `FEW_CLUSTERS_COVERAGE_NOT_GUARANTEED` |
| `k = 10` | `500` | `0.9020` (90.2%) | `0.0133` | `0.2869` | Asymptotic nominal target `0.9500` (`all_one_side_bound = 0.9980`) | None |
| `k = 30` | `500` | `0.9200` (92.0%) | `0.0121` | `0.1721` | Asymptotic nominal target `0.9500` (`all_one_side_bound = 1.0000`) | None |

**Statistical interpretation:** With $k = 3$ independent runs, when between-run variance dominates within-run variance, the convex hull of 3 symmetric cluster means contains the true population mean with probability at most $1 - 2^{-(3-1)} = 0.75$ (and even for general $k$, a 95% percentile bootstrap interval trims the outer $2.5\%$ tails rather than spanning the full convex hull). The observed empirical coverage of `71.8%` (`MC SE = 2.01%`) at `k = 3` reflects this finite-cluster ceiling and increases toward the `95%` nominal target as $k$ grows (`90.2%` at `k = 10` and `92.0%` at `k = 30`). This confirms why T10-D4 requires `FEW_CLUSTERS_COVERAGE_NOT_GUARANTEED` on every 3-run cell and describes intervals as **"95% hierarchical bootstrap percentile intervals (3 runs; coverage not guaranteed at 95%)"**.

---

## 3. Block-Size Sensitivity (`b ∈ {1, 50, 100, 200}`) on Autocorrelated Within-Run Series

On a 3-run random-effects + AR(1) autocorrelated cell simulated via `t10_fixtures.simulate_ar1_random_effects_cell(k_runs=3, n_per_run=2000, true_mean=1.0, sigma_between=0.02, sigma_within=0.35, rho_ar1=0.80, block_size=100)` (`generate_t10_validation.py:160-189`, $B = 2000$), comparing naive request-level resampling (`b = 1`) against consecutive block resampling (`b ∈ {50, 100, 200}`) shows:

| Block Size `b` | Point Estimate | Lower Bound (`2.5%`) | Upper Bound (`97.5%`) | Interval Width | Ratio to `b = 100` |
| --- | --- | --- | --- | --- | --- |
| `b = 1` (naive i.i.d.) | `1.016144` | `0.996036` | `1.036351` | `0.040315` | `0.5924` (-40.8% too narrow) |
| `b = 50` (sensitivity) | `1.016144` | `0.987197` | `1.046113` | `0.058916` | `0.8657` |
| `b = 100` (primary) | `1.016144` | `0.980164` | `1.048219` | `0.068054` | `1.0000` |
| `b = 200` (sensitivity) | `1.016144` | `0.979935` | `1.049706` | `0.069771` | `1.0252` |

Ignoring within-run autocorrelation (`b = 1`) understates the interval width by `40.8%` compared to `b = 100`, while `b = 100` and `b = 200` agree within `2.5%`. Under D6 (`classify_metric_with_sensitivity`), any metric that is `PASS` at `b = 100` but `FAIL` or `INCONCLUSIVE` at `b = 50` or `b = 200` is downgraded to `INCONCLUSIVE` (`BLOCK_SIZE_SENSITIVE`), while `FAIL` is never upgraded to `PASS`.

---

## 4. Model B Escalation Gate Validation (`R20` Counterexample)

On the §6 `R20` 4-run counterexample (`generate_t10_validation.py:263-274`, `t10_fixtures.constant_runs((1e-6, 1.0, 1.0, 1.0), n=200)` for Model A vs `(0.0, 0.999, 0.999, 0.999)` for Model B):
- **Legacy defective flat-vector gate (`R20`):** Evaluated per-request relative gains `(1.0, 0.001, 0.001, 0.001)`, yielding unweighted average per-request relative gain `0.25075 >= 0.10` and `ci_lower_bound = min(improvements) = 0.001 > 0.0`, falsely returning `escalate_to_model_b = True`.
- **T10 paired hierarchical gate (`model_b_gate` / `check_model_b_escalation_gate`):**
  - Evaluates the ratio-of-means CRPS reduction $(\bar{S}_A - \bar{S}_B)/\bar{S}_A$: `point_relative_crps_reduction = 0.001000` (`0.1%`, well below `model_b["min_point_reduction"] = 0.10`),
  - `decision = "NOT_SUPPORTED"`,
  - `escalate_to_model_b = False`,
  - `n_clusters = 4`, `n_usable = 2000`.

---

## 5. Tail-Cell `3 × 10,000` Runtime Benchmark (`B = 2000`)

Evaluating a full `3 runs × 10,000 completions` tail cell (`30,000` records total) with `B = 2000` repetitions across primary `b = 100` and sensitivity `b ∈ {50, 200}` for `p95` and `p99` (including observed `p99` relative half-width precision check `0.021608 <= 0.20`, `generate_t10_validation.py:191-259`):
- **Elapsed wall time:** `9.4451 seconds`.

---

## 6. Degenerate Zero-Width Interval & Boundary-Probability Adequacy Validation (`D6-A2`)

To verify the Round-5 `D6-A2` amendment (`generate_t10_validation.py:276-322`), three degenerate zero-width (`L == U`) scenarios across $k = 3$ replicate runs are evaluated:

1. **Zero-Width Interval Wholly Outside Tolerance (`point = lower = upper = +0.25 > +0.10`):**
   - `classify_interval(iv_deg_out, lower_bound=-0.10, upper_bound=0.10, policy=policy_2000)` returns `label = "FAIL"`, `reasons = ("FEW_CLUSTERS_COVERAGE_NOT_GUARANTEED", "DEGENERATE_UNCERTAINTY", "INTERVAL_OUTSIDE_THRESHOLD")`,
   - `combine_metric_labels({"mean_wait_s": "FAIL"}, residual_flagged=False) == "NOT_ADEQUATE"` (preventing a deterministic violation from hiding behind `"INCONCLUSIVE"`).
2. **Boundary Probability at $0.0$ with $n_r = 2000$ Requests per Run Across $k = 3$ Clustered Runs ($\tau = 0.05$):**
   - Observed violation rate $= 0.0$ in every run ($r = 1, 2, 3$) and predicted violation rate $= 0.0$,
   - Under complete within-run cluster dependence (e.g., each run independently enters an all-miss state with probability $p_{\text{run}} = 0.10 > \tau = 0.05$), the probability of observing zero misses across $k = 3$ runs is $(1 - 0.10)^3 = 0.9^3 = 0.7290$ (`72.9%`), demonstrating that a request-level binomial Clopper–Pearson bound is invalid under within-run dependence,
   - `classify_deadline_with_censoring` therefore returns `label = "INCONCLUSIVE"`, `reasons = ("FEW_CLUSTERS_COVERAGE_NOT_GUARANTEED", "DEGENERATE_UNCERTAINTY", "INTERVAL_WITHIN_THRESHOLD")`.
3. **Boundary Probability at $0.0$ with Short Run $n_r = 40$ Requests per Run ($\tau = 0.05$):**
   - `classify_deadline_with_censoring` likewise returns `label = "INCONCLUSIVE"`, `reasons = ("FEW_CLUSTERS_COVERAGE_NOT_GUARANTEED", "DEGENERATE_UNCERTAINTY", "INTERVAL_WITHIN_THRESHOLD")`.

---

## 7. Corrections (Round 4 & Round 5)

- Aligned §2 simulation parameters with `generate_t10_validation.py:89-97` ($\sigma_b = 0.25$, $\sigma_w = 0.15$, $\rho_{\text{AR}} = 0.50$, $n_r = 600$, $B = 400$) and clarified the $k = 3$ sign-convex-hull ceiling vs asymptotic nominal 95% target at $k = 10, 30$.
- Aligned §3 simulation parameters with `generate_t10_validation.py:159-168` (`k_runs=3, n_per_run=2000, sigma_between=0.02, sigma_within=0.35, rho_ar1=0.80`).
- Aligned §4 description with `generate_t10_validation.py:262-273` (`constant_runs((1e-6, 1.0, 1.0, 1.0), n=200)` vs `(0.0, 0.999, 0.999, 0.999)`, `model_b["min_point_reduction"] = 0.10`).
- Aligned §6 (`D6-A2`, Round 5) with `generate_t10_validation.py:276-322` (`point=0.25, lower=0.25, upper=0.25` outside tolerance $\to$ `FAIL`; boundary probabilities at $n_r = 2000$ and $n_r = 40$ across $k = 3$ clustered runs $\to$ `INCONCLUSIVE` with `DEGENERATE_UNCERTAINTY`).
