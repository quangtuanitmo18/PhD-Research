# Task T9 Numerical Validation Report (`T9.6`)

- **Date:** `2026-10-26`
- **Python Interpreter:** `3.12.14 (main, Sep  1 2026, 14:09:38) [Clang 22.1.3 ]` (`CPython` on `macOS-26.5.2-arm64-arm-64bit`)
- **Reproducible Script:** `.superpowers/sdd/2026-10-26-t9-queue-moments-baselines/generate_t9_validation.py`
- **Machine-Readable Output:** `.superpowers/sdd/2026-10-26-t9-queue-moments-baselines/t9-numerical-validation.json`
- **Data Scope:** Synthetic data only (zero reads of real `FINAL` data; `G0 SAFE_BLOCKED`).

## 1. Analytical Service Law Moments & Quantiles (§6 Oracles)

| Case | Computed `E[S]` (s) | Oracle `E[S]` (s) | Computed `E[S²]` (s²) | Oracle `E[S²]` (s²) | Notes / Verification |
| --- | ---: | ---: | ---: | ---: | --- |
| `LN(μ=0, σ=1)` | `1.6487212707001282` | `1.6487212707001282` | `7.3890560989306504` | `7.3890560989306504` | `median = 1.000000000000 s` (`rel_err = 0.00e+00`) |
| `Gamma(k=2, θ=3)` | `6.0000000000000000` | `6.0000000000000000` | `54.0000000000000000` | `54.0000000000000000` | Exact `kθ`, `k(k+1)θ²` |
| `Weibull(k=2, λ=1)` | `0.8862269254527578` | `0.8862269254527578` | `1.0000000000000000` | `1.0000000000000000` | `Γ(1.5)`, `Γ(2)` |
| `Weibull(k=0.5, λ=1)` | `1.9999999999999993` | `2.0000000000000000` | `23.9999999999999716` | `24.0000000000000000` | Heavy-tailed `Γ(3)=2`, `Γ(5)=24` |
| `Empirical(1, 2, 6)` | `3.0000000000000000` | `3.0000000000000000` | `13.6666666666666661` | `13.6666666666666661` | Exact uniform `41/3` |
| `Online mixture a=(1,3), p=(1/4,3/4)` | `2.5000000000000000` | `2.5000000000000000` | `7.0000000000000000` | `7.0000000000000000` | `invariant_to_observed_N = True` |

### 1.1 Lognormal Mean vs. Median Ratio (`T9-D1` Fix Verification)

| `σ` | `E[S]` (s) | `median(S)` (s) | `E[S] / median(S)` | Oracle `exp(σ²/2)` | Relative Error |
| ---: | ---: | ---: | ---: | ---: | ---: |
| `0.15` | `1.011313519224` | `1.000000000000` | `1.011313519224` | `1.011313519224` | `0.00e+00` |
| `0.50` | `1.133148453067` | `1.000000000000` | `1.133148453067` | `1.133148453067` | `0.00e+00` |
| `1.00` | `1.648721270700` | `1.000000000000` | `1.648721270700` | `1.648721270700` | `0.00e+00` |

### 1.2 Weibull Closed-Form Quantile vs. Bisection & Uncapped Tail Quantile

- **Uncapped large lognormal median (`LN(μ=6.0, σ=0.5)`):** computed `403.428793492735 s` vs. oracle `403.428793492735 s` (`exceeds_legacy_60s_cap = True`).

| Quantile `p` | Closed-Form `λ(-ln(1-p))^(1/k)` | 100-Step Bisection | Absolute Difference |
| ---: | ---: | ---: | ---: |
| `0.01` | `0.300754090049517` | `0.300754090049517` | `1.11e-16` |
| `0.10` | `0.973778537923504` | `0.973778537923504` | `2.22e-16` |
| `0.50` | `2.497663833473093` | `2.497663833473093` | `4.44e-16` |
| `0.90` | `4.552281388155439` | `4.552281388155439` | `0.00e+00` |
| `0.99` | `6.437898078868042` | `6.437898078868036` | `5.33e-15` |

## 2. Fixed-Seed Sampling Validation (`200,000` Draws per Law)

| Law | `E[S]` True | Sample Mean | `z(Mean)` | `E[S²]` True | Sample `M2` | `z(M2)` | KS Statistic | KS 1% Crit (`1.63/√n`) | Pass (`≤5·SE` & KS) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| `lognormal(0.0, 0.6)` | `1.197217` | `1.198223` | `0.616` | `2.054433` | `2.059619` | `0.859` | `0.001513` | `0.003645` | `True` |
| `gamma(2.0, 3.0)` | `6.000000` | `5.988973` | `1.412` | `54.000000` | `53.841928` | `1.249` | `0.002217` | `0.003645` | `True` |
| `weibull(2.0, 1.0)` | `0.886227` | `0.885536` | `0.431` | `1.000000` | `0.998486` | `0.466` | `0.001735` | `0.003645` | `True` |
| `empirical(1,2,6)` | `3.000000` | `3.004240` | `1.141` | `13.666667` | `13.698720` | `1.169` | `N/A (discrete)` | `N/A` | `True` |

- **Discrete Support `χ²` Check (`200,000` draws on `(1.0, 2.0, 6.0)`):** observed counts `{'1.0': 66903, '2.0': 66801, '6.0': 66296}` vs. expected `{'1.0': 66666.66666666666, '2.0': 66666.66666666666, '6.0': 66666.66666666666}`, `χ² = 3.169390 < 9.21034` (`df=2`, 1% critical value; `passes_1pct = True`).
- **Online Mixture Hierarchical Sampling (`20000` draws):** sample mean `0.145136 s` vs. analytical mixture mean `0.145274 s` (`SE_batch = 0.000193 s`, `z = 0.713 <= 5.0`, `passes_5se = True`).

## 3. Queue Oracles (`Q0` Pollaczek–Khinchine, `Q1-serial` & `Q1-state` Monte Carlo)

### 3.1 Analytical `Q0` Oracles and Applicability Boundaries

| Case | Status | `ρ0` | Computed `E[W]` (s) | Oracle `E[W]` (s) | Computed `E[T]` (s) | Oracle `E[T]` (s) |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| `M/G/1 (λ=0.2, E[S]=2, E[S²]=8)` | `STATIONARY_MEAN` | `0.40` | `1.333333333333` | `1.333333333333` | `3.333333333333` | `3.333333333333` |
| `M/M/1 (λ=0.5, μ=1)` | `STATIONARY_MEAN` | `0.50` | `1.000000000000` | `1.000000000000` | `2.000000000000` | `2.000000000000` |
| `M/D/1 (λ=0.5, S=1)` | `STATIONARY_MEAN` | `0.50` | `0.500000000000` | `0.500000000000` | `1.500000000000` | `1.500000000000` |
| `Boundary ρ0 = 1.0 (λ=0.5, E[S]=2)` | `NO_STATIONARY_MEAN` | `1.00` | `None` | `None` | `None` | `None` |
| `PERIODIC_POISSON (E4)` | `NOT_APPLICABLE_ARRIVALS` | `None` | `None` | `None` | `None` | `None` |

### 3.2 Monte Carlo Stationary Delay Checks (`200,000` Arrivals, `20,000` Warm-up Discarded, `20` Batches)

| Model / Regime | Oracle `E[W]` (s) | MC Estimate `E[W]` (s) | `SE_batch` (s) | `|Est - Oracle|` (s) | `4·SE_batch + 0.02` (s) | `z`-score | Pass |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| `Q1-serial` M/M/1 (`λ=0.5, μ=1`) | `1.000000` | `0.999488` | `0.011802` | `0.000512` | `0.067210` | `0.043` | `True` |
| `Q1-serial` M/D/1 (`λ=0.5, S=1`) | `0.500000` | `0.500273` | `0.003383` | `0.000273` | `0.033532` | `0.081` | `True` |
| `Q1-state` M/M/2 (`λ=1.0, μ=1, K=2`, Erlang-C) | `0.333333` | `0.340607` | `0.006656` | `0.007273` | `0.046622` | `1.093` | `True` |

## 4. Leakage Invariance & Stratification Verification (`T9.4`–`T9.5`)

- **Strata emitted on synthetic multi-regime bundle:** `4` (`main7b:E1:SEQUENTIAL:MIXED:norho, main7b:E3:POISSON_RHO:MIXED:rho0.40, main7b:E3:POISSON_RHO:MIXED:rho0.85, main7b:E4:PERIODIC_POISSON:MIXED:rho0.60`)
- **Queue predictions SHA-256 before `FINAL` outcome/state mutation:** `b28b4bf1441dd893464070c7b6a2733e4611d2cf0970bc7f10976411ec320912`
- **Queue predictions SHA-256 after `FINAL` outcome/state mutation:** `b28b4bf1441dd893464070c7b6a2733e4611d2cf0970bc7f10976411ec320912`
- **Byte-identical queue predictions across `FINAL` `c_adm/q_adm/wait_s/total_s/output_tokens` mutation:** `True`
- **Admission-conditioned service mean changed when `FINAL` `(c_adm, q_adm)` mutated:** `True`
