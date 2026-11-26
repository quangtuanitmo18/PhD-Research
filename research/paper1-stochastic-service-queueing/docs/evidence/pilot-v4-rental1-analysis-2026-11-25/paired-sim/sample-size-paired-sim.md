# E3 sample size: paired simulation of the per-seed error interval (planning, PILOT-derived)

Date: 2026-11-25. Status: planning evidence for the sample-size decision record. Nothing here is FINAL data,
nothing was committed, and no repository file was changed. Code: release f054e2a9 worktree
`.worktrees/paper1-v14-b3` (HEAD 3df604a). Scratch scripts:
`/private/tmp/claude-502/-Users-quangtuan-Workspace-University-PhD/4d5de379-1355-41f8-b2fe-e0a8a4a5a076/scratchpad/item5/`
(`world.py`, `calib.py`, `prep.py`, `campaign.py`, `models.py`, `analyse.py`, `validate.py`, `s9_in_world.py`, `cost.py`).
Raw numbers: `sample-size-paired-sim.json` next to this file.

## 0. Verdict

1. **Pairing helps M3 a lot and L1 not at all.** In the primary world, the per-seed t half-width of e for
   M3 is about 0.4 of the measured-only half-width at ρ 0.92 (p99, p95) and about 0.5-0.65 elsewhere. L1
   gets no benefit (ratio 0.8-1.4): its prediction ignores the marks, its error is relative to a
   moving denominator, and its large bias (+43 %) scales the spread up.
2. **At ρ 0.92 the p99 half-width does not shrink with n.** Measured-only: 0.21 / 0.20 / 0.18 at
   10k / 20k / 40k. M3-online paired: 0.082 / 0.081 / 0.077. L1 paired: 0.25 / 0.25 / 0.23. The
   between-seed SD of the measured p99 stays at about 6.2 s while its mean drifts up (25.3 → 29.0 s,
   empty start at ρ_true ≈ 0.96). In this world, longer runs buy nothing for p99 at 0.92. They do
   help P(T ≤ d0), where the half-width falls roughly as 1/√n, and everything at 0.85.
   In world B (capacity −3 %), the 0.92 p99 figures are 0.33 measured-only and 0.11-0.12 M3 paired,
   again flat in n.
3. **S9 does not model pairing, and it understates the unpaired spread.** It projects the measured p99
   alone (see §5). Applied to pilot-length runs of the world, S9's per-seed t projection is
   0.026 at 0.92 and n = 10k (median of 12 world pilots). The world's actual measured-only
   between-seed half-width is 0.21. S9 is therefore optimistic, not pessimistic, about the
   measured p99; the pilot's own S9 value of 0.078 also falls below the world's 0.21.
4. **Cost and cap.** Only n ≈ 10k at both 0.85 and 0.92 fits the signed 220 000 cap (216 000 with the
   other loads at their floors). 20k at 0.92 alone already needs 228 000, even with 0.85 at its
   2 000 floor.
5. **Biases dominate the verdicts in this world.** At ρ 0.92, M3 is about −25 to −33 % and L1 about
   +43 to +50 % on p99. The models therefore get FAIL or INCONCLUSIVE whatever n is. The biases come
   from the world's assumed mechanism and do not transfer to the real system. The variance ratios
   transfer better than the biases do, but they also depend on the world (§8).

## 1. Truth world (design and calibration)

**Structure** (`world.py`): a K = 16 slot continuous-batching server with FCFS admission. A slot is
held from admission to completion.
- Each admitted request first needs a prefill of p(L) = a_p + b_p·L seconds. Prefills run one at a
  time, FIFO, with priority over decode: decode of all requests pauses during a prefill (φ = 1, the
  fluid form of chunked prefill adding its cost to the shared step).
- Then come N − 1 decode tokens. All requests in decode advance one token per step, and the step
  time is s(c) = s1·c^θ for c requests in decode.
- The world is deterministic given the schedule (arrival times and marks L, M, N).
- The marks (L, M, N) are resampled as triples from the 7 920 request rows of the seed-11 TRAIN
  NATURAL_EOS 7B runs: CL-MIX1 K01/K04/K16, OPEN-DEV 0.40/0.75/0.92, OPEN-DEV-LONG 0.75 and
  PILOT-E6. This keeps the joint law of L and M, the cap share (M = 32: 95 %, 128: 93 %, 256: 90 %,
  512: 88 % stop at M) and N | M.
- Arrivals are Poisson with λ = ρ_nom · 3.71875 rps.

**Calibration (TRAIN seed 11 only)**
| parameter | value | source |
|---|---|---|
| a_p, b_p | 10.6 ms, 0.0597 ms/token | OLS of TTFT-after-schedule on L, CL-MIX1-K01 seed 11 |
| s1 | 11.68 ms | mean decode time per token, CL-MIX1-K01 seed 11 |
| θ | 0.0683 (s(16) = 14.1 ms) | bisection so that the pipeline's D₁₆/τ₁₆ in a closed-loop K = 16 replay of the CL-MIX1-K16 seed-11 run (its own 220 marks, in order) equals the pilot μ̂(16) = 3.265 |
| φ | 1 | grid {0, 0.25, 0.5, 0.75, 1}; φ = 1 gave the closest replay of the TRAIN long 0.75 run (others were 2-6 % slower) |

| check (TRAIN) | world | pilot |
|---|---|---|
| CL K01 mean T | 2.53 s | 2.55 s |
| CL K04 mean T | 3.08 s | 2.81 s (world 10 % slow) |
| CL K16 mean T / throughput | 4.79 s / 3.17 rps | 4.60 s / 3.23 rps |
| Replay of OPEN-DEV-LONG-RHO075 seed 11 (own schedule and marks): mean, p95, p99, τ̂ | 4.57, 10.86, 12.89 s, 6.45 | 4.25, 10.36, 12.21 s, 5.95 |

**What the 12 % gap turned out to be.** The θ fit matches μ̂(16) = 3.265 on the K16 run's *own* marks.
That run is heavier than the population: its E[M] is 246, against 232 for a uniform mix of the four
M values. On the population mix the world's saturation throughput is 3.566 rps (closed-loop K = 16,
40 000 requests). The pipeline estimator `estimate_mu` on a world DEV-like TRAIN set gives μ̂(16) =
3.514 (QUALIFIED), a gap of 5.5 % to λ̂_cap. On pilot-shaped TRAIN sets drawn from the world (six runs
of 220, as in the pilot), the raw μ̂(16) has median 3.46 (5-95 %: 3.20-3.71). A value ≤ 3.265, as the
pilot found, occurs in 10 % of draws. So in this world the pilot's 12 % gap is partly mark-mix
sampling noise and partly the estimator's own downward bias.

**Deviation from the brief (stated reason).** The brief asked for saturation throughput = μ̂(16) =
3.265 on the population mix. That world is world C below (all step and prefill times × 1.0873). It
is rejected as the primary world because both pilot long runs contradict it (§2):
- At 0.75, the TRAIN pilot p99 (12.21) is below all 30 world runs.
- At 0.92, the pilot p99 (28.7) is below all 30 world runs, whose median is 85 s. That world is
  supercritical at 0.92 (λ = 3.42 > 3.27).

I kept the TRAIN-calibrated world as primary (**A**, saturation 3.566, ρ_true = 0.887 / 0.959 at
0.85 / 0.92). Two worlds are kept as sensitivities:
- **B**: capacity −3 %, scale 1.03, saturation 3.47, ρ_true 0.91 / 0.99. This is a round-number
  stress; it was not fitted to any data.
- **C**: the literal 3.265, scale 1.0873, ρ_true 0.97 / 1.05.

## 2. Validation against the pilot long runs

These are runs of 5 500 completions, 30 world runs per cell. "share ≤ pilot" is the fraction of world
runs at or below the pilot value. The 0.75 run is TRAIN (seed 11). The 0.92 run is seed 47
(SELECTION) and was used for this comparison only, never for fitting.

| world | ρ | world p99 median [min, max] | pilot p99 | share ≤ pilot | world τ̂ median [min, max] | pilot τ̂ | share ≤ pilot |
|---|---|---|---|---|---|---|---|
| A (primary) | 0.75 | 12.36 [11.26, 14.14] | 12.21 | 0.40 | 3.0 [1.4, 9.5] | 5.96 | 0.83 |
| A (primary) | 0.92 | 22.43 [15.13, 34.33] | 28.71 | 0.80 | 70.4 [9.0, 124.3] | 108.0 | 0.93 |
| B (−3 %) | 0.75 | 13.28 [12.03, 15.58] | 12.21 | 0.03 | 3.8 [1.7, 14.7] | 5.96 | 0.70 |
| B (−3 %) | 0.92 | 29.56 [17.03, 65.23] | 28.71 | 0.47 | 97.8 [14.9, 151.7] | 108.0 | 0.63 |
| C (literal 3.265) | 0.75 | 15.46 [13.55, 19.05] | 12.21 | 0.00 | 7.0 [2.9, 36.8] | 5.96 | 0.30 |
| C (literal 3.265) | 0.92 | 84.97 [30.72, 151.27] | 28.71 | 0.00 | 143.3 [52.0, 161.6] | 108.0 | 0.07 |

Reading:
- World A reproduces the TRAIN 0.75 p99 well.
- At 0.92, the pilot sits in the upper fifth of world A on p99 and τ̂. The real system may
  therefore be somewhat closer to saturation than world A. World B brackets that case.
- Both pilot τ̂ values carry the flag TAU_UNSTABLE, and the world shows the same instability
  (τ̂ ranges over an order of magnitude between runs).

## 3. Models scored

All models are simulated from the empty state on the same planned attempts A_s (arrival offsets and
marks) as the truth run they are scored against.
- **L1**: the repository's `simulate_lps_once` with μ̂(c) from `estimate_mu` (QUALIFIED; interpolated
  levels 13-15 in A). The TRAIN data are world runs shaped like DEV: CL K ∈ {1, 2, 4, 8, 12, 16} ×
  2 000 completions plus OPEN 0.40 / 0.75 / 0.92 × 2 000. I did not use the pilot μ̂(c), because it
  is NOT_QUALIFIED (D₁₆ = 231 < 1 600).
  - μ̂(c) in A, c = 1..16: 0.377, 0.693, 1.158, 1.255, 1.489, 1.678, 1.998, 2.258, 2.416, 2.541,
    2.964, 2.964, 3.102, 3.239, 3.377, 3.514.
- **M3-oracle**: the K-slot state simulator. Its semantics are identical to `simulate_state`, checked
  to 0.0 difference in T on a 3 000-request schedule. The lognormal kernel is
  ln S = β₀ + β₁ln(1+L) + β₂ln(1+N) + β₃ln C_adm + σε, fitted by Gaussian MLE (OLS) on the world
  TRAIN rows. In A: β = (−4.585, 0.0189, 0.999, 0.183), σ = 0.141, mean preservation on TRAIN 1.007.
  N is the realised N of the attempt.
- **M3-online**: the same kernel. N is drawn from the empirical N | M of the world TRAIN rows, as a
  stand-in for the frozen hazard.
- **Not done**: CRPS family selection, the ln ρ_nom or Q_adm terms, Duan smearing.
- **Replication seeds**: `derive_replication_seed(20261013, run_id, "main7b", queue_model, r)`.
- **Replication count**: R = 24 (L1) and 12 (M3) per seed in A, and 12 / 6 in B and C. The per-seed MC
  variance was corrected analytically to the pipeline's R = 200: the campaign variance s²_e minus
  mean(σ²_rep)·(1/R − 1/200). The correction changed the SD of e by at most 3 % (L1) and < 1 % (M3).
- **d0**: q0.90 of T in a 100 000-request world run at ρ 0.40 (DEADLINE-CAL by definition, DR-5
  R5.6). Values: A 8.02 s, B 8.35 s, C 8.92 s. The pilot RHO040 seed-11 run gave q0.90 = 7.50 s
  over 220 requests.
- **Errors**: as in `cell_errors`, e = (pred − meas)/meas for p95 and p99, and e = P̃ − P̂ for
  P(T ≤ d0). The half-width is t₀.₉₇₅,₅·s_e/√6, as in `per_seed_t_interval`. Verdict shares use the
  frozen tolerances (0.20 / 0.15 / 0.05).
- **Campaigns**: 200 per configuration in A (1 200 seeds per ρ) and 100 in B and C. A seed is one
  Poisson schedule of 40 000 attempts; the n = 10k and 20k runs use its first n attempts (common
  random numbers across n). Timeouts and unresolved requests are not modelled.

## 4. Results, primary world A (200 campaigns of 6 seeds per row)

"hw" is the half-width of the per-seed t interval of e. "measured-only" is the same half-width for
the measured metric alone, relative for quantiles. It is what S9 targets.

#### p99(T), relative error

| rho | n | model | hw median [p10, p90] | MC SE of median | bias = mean e (MC SE) | measured-only hw median [p10, p90] | ratio paired/unpaired (of medians; median of per-campaign ratios) | corr(pred, meas) | verdicts PASS/FAIL/INC |
|---|---|---|---|---|---|---|---|---|---|
| 0.85 | 10k | L1 | 0.110 [0.069, 0.172] | 0.004 | +0.431 (0.003) | 0.087 [0.051, 0.152] | 1.26; 1.26 | 0.40 | 0.00/0.93/0.07 |
| 0.85 | 10k | M3-oracle | 0.043 [0.025, 0.068] | 0.001 | -0.094 (0.001) | 0.087 [0.051, 0.152] | 0.49; 0.48 | 0.93 | 0.96/0.00/0.04 |
| 0.85 | 10k | M3-online | 0.045 [0.027, 0.071] | 0.001 | -0.096 (0.001) | 0.087 [0.051, 0.152] | 0.51; 0.52 | 0.92 | 0.95/0.00/0.05 |
| 0.85 | 20k | L1 | 0.089 [0.050, 0.136] | 0.003 | +0.425 (0.003) | 0.068 [0.037, 0.117] | 1.30; 1.26 | 0.40 | 0.00/0.97/0.03 |
| 0.85 | 20k | M3-oracle | 0.036 [0.018, 0.059] | 0.002 | -0.102 (0.001) | 0.068 [0.037, 0.117] | 0.53; 0.52 | 0.93 | 0.96/0.00/0.04 |
| 0.85 | 20k | M3-online | 0.038 [0.020, 0.058] | 0.001 | -0.104 (0.001) | 0.068 [0.037, 0.117] | 0.55; 0.55 | 0.91 | 0.96/0.00/0.04 |
| 0.85 | 40k | L1 | 0.068 [0.037, 0.106] | 0.002 | +0.429 (0.002) | 0.053 [0.032, 0.089] | 1.29; 1.25 | 0.40 | 0.00/0.99/0.01 |
| 0.85 | 40k | M3-oracle | 0.028 [0.016, 0.046] | 0.001 | -0.104 (0.001) | 0.053 [0.032, 0.089] | 0.53; 0.54 | 0.92 | 0.98/0.00/0.01 |
| 0.85 | 40k | M3-online | 0.030 [0.017, 0.048] | 0.001 | -0.106 (0.001) | 0.053 [0.032, 0.089] | 0.56; 0.55 | 0.89 | 0.98/0.00/0.01 |
| 0.92 | 10k | L1 | 0.253 [0.147, 0.363] | 0.007 | +0.429 (0.008) | 0.210 [0.129, 0.351] | 1.21; 1.16 | 0.52 | 0.00/0.47/0.54 |
| 0.92 | 10k | M3-oracle | 0.080 [0.049, 0.125] | 0.002 | -0.250 (0.002) | 0.210 [0.129, 0.351] | 0.38; 0.38 | 0.87 | 0.00/0.17/0.82 |
| 0.92 | 10k | M3-online | 0.082 [0.051, 0.128] | 0.002 | -0.255 (0.003) | 0.210 [0.129, 0.351] | 0.39; 0.39 | 0.85 | 0.00/0.20/0.80 |
| 0.92 | 20k | L1 | 0.247 [0.136, 0.381] | 0.009 | +0.451 (0.007) | 0.203 [0.116, 0.320] | 1.22; 1.12 | 0.48 | 0.00/0.50/0.50 |
| 0.92 | 20k | M3-oracle | 0.082 [0.044, 0.120] | 0.003 | -0.291 (0.002) | 0.203 [0.116, 0.320] | 0.40; 0.41 | 0.82 | 0.00/0.61/0.39 |
| 0.92 | 20k | M3-online | 0.081 [0.048, 0.124] | 0.002 | -0.296 (0.002) | 0.203 [0.116, 0.320] | 0.40; 0.41 | 0.82 | 0.00/0.66/0.34 |
| 0.92 | 40k | L1 | 0.233 [0.139, 0.365] | 0.008 | +0.499 (0.007) | 0.181 [0.117, 0.313] | 1.29; 1.19 | 0.45 | 0.00/0.67/0.34 |
| 0.92 | 40k | M3-oracle | 0.075 [0.047, 0.112] | 0.002 | -0.323 (0.002) | 0.181 [0.117, 0.313] | 0.42; 0.42 | 0.80 | 0.00/0.93/0.07 |
| 0.92 | 40k | M3-online | 0.077 [0.046, 0.121] | 0.002 | -0.328 (0.002) | 0.181 [0.117, 0.313] | 0.43; 0.42 | 0.78 | 0.00/0.93/0.07 |

#### p95(T), relative error

| rho | n | model | hw median [p10, p90] | MC SE of median | bias = mean e (MC SE) | measured-only hw median [p10, p90] | ratio paired/unpaired (of medians; median of per-campaign ratios) | corr(pred, meas) | verdicts PASS/FAIL/INC |
|---|---|---|---|---|---|---|---|---|---|
| 0.85 | 10k | L1 | 0.063 [0.035, 0.099] | 0.003 | +0.235 (0.002) | 0.055 [0.033, 0.098] | 1.14; 1.03 | 0.48 | 0.00/0.68/0.33 |
| 0.85 | 10k | M3-oracle | 0.033 [0.019, 0.057] | 0.001 | -0.060 (0.001) | 0.055 [0.033, 0.098] | 0.60; 0.59 | 0.95 | 0.96/0.00/0.04 |
| 0.85 | 10k | M3-online | 0.034 [0.019, 0.059] | 0.001 | -0.062 (0.001) | 0.055 [0.033, 0.098] | 0.62; 0.60 | 0.94 | 0.96/0.00/0.04 |
| 0.85 | 20k | L1 | 0.050 [0.025, 0.076] | 0.002 | +0.239 (0.002) | 0.041 [0.024, 0.072] | 1.21; 1.09 | 0.48 | 0.00/0.94/0.07 |
| 0.85 | 20k | M3-oracle | 0.026 [0.014, 0.041] | 0.001 | -0.063 (0.001) | 0.041 [0.024, 0.072] | 0.62; 0.60 | 0.94 | 0.99/0.00/0.01 |
| 0.85 | 20k | M3-online | 0.026 [0.015, 0.042] | 0.001 | -0.064 (0.001) | 0.041 [0.024, 0.072] | 0.64; 0.62 | 0.94 | 0.99/0.00/0.01 |
| 0.85 | 40k | L1 | 0.033 [0.017, 0.054] | 0.001 | +0.242 (0.001) | 0.031 [0.018, 0.051] | 1.07; 1.06 | 0.50 | 0.00/1.00/0.00 |
| 0.85 | 40k | M3-oracle | 0.020 [0.011, 0.031] | 0.001 | -0.063 (0.001) | 0.031 [0.018, 0.051] | 0.63; 0.61 | 0.94 | 1.00/0.00/0.00 |
| 0.85 | 40k | M3-online | 0.020 [0.011, 0.031] | 0.001 | -0.065 (0.001) | 0.031 [0.018, 0.051] | 0.65; 0.62 | 0.93 | 1.00/0.00/0.00 |
| 0.92 | 10k | L1 | 0.246 [0.137, 0.389] | 0.007 | +0.401 (0.008) | 0.221 [0.123, 0.372] | 1.11; 1.12 | 0.54 | 0.00/0.53/0.47 |
| 0.92 | 10k | M3-oracle | 0.091 [0.056, 0.136] | 0.003 | -0.265 (0.003) | 0.221 [0.123, 0.372] | 0.41; 0.42 | 0.88 | 0.00/0.70/0.30 |
| 0.92 | 10k | M3-online | 0.094 [0.056, 0.141] | 0.003 | -0.269 (0.003) | 0.221 [0.123, 0.372] | 0.43; 0.43 | 0.87 | 0.00/0.70/0.29 |
| 0.92 | 20k | L1 | 0.244 [0.115, 0.403] | 0.010 | +0.464 (0.008) | 0.203 [0.099, 0.342] | 1.20; 1.19 | 0.51 | 0.00/0.67/0.34 |
| 0.92 | 20k | M3-oracle | 0.089 [0.051, 0.138] | 0.003 | -0.302 (0.003) | 0.203 [0.099, 0.342] | 0.44; 0.44 | 0.85 | 0.00/0.96/0.04 |
| 0.92 | 20k | M3-online | 0.091 [0.054, 0.135] | 0.003 | -0.307 (0.003) | 0.203 [0.099, 0.342] | 0.45; 0.45 | 0.83 | 0.00/0.96/0.04 |
| 0.92 | 40k | L1 | 0.221 [0.125, 0.356] | 0.012 | +0.536 (0.007) | 0.160 [0.094, 0.307] | 1.39; 1.30 | 0.49 | 0.00/0.89/0.12 |
| 0.92 | 40k | M3-oracle | 0.075 [0.050, 0.122] | 0.002 | -0.325 (0.002) | 0.160 [0.094, 0.307] | 0.47; 0.46 | 0.83 | 0.00/0.99/0.01 |
| 0.92 | 40k | M3-online | 0.077 [0.046, 0.125] | 0.003 | -0.330 (0.002) | 0.160 [0.094, 0.307] | 0.48; 0.46 | 0.81 | 0.00/1.00/0.00 |

#### P(T <= d0), absolute difference

| rho | n | model | hw median [p10, p90] | MC SE of median | bias = mean e (MC SE) | measured-only hw median [p10, p90] | ratio paired/unpaired (of medians; median of per-campaign ratios) | corr(pred, meas) | verdicts PASS/FAIL/INC |
|---|---|---|---|---|---|---|---|---|---|
| 0.85 | 10k | L1 | 0.021 [0.012, 0.034] | 0.001 | +0.030 (0.001) | 0.021 [0.013, 0.034] | 1.00; 1.00 | 0.48 | 0.42/0.00/0.58 |
| 0.85 | 10k | M3-oracle | 0.011 [0.007, 0.019] | 0.000 | +0.048 (0.000) | 0.021 [0.013, 0.034] | 0.54; 0.53 | 0.93 | 0.12/0.00/0.88 |
| 0.85 | 10k | M3-online | 0.012 [0.007, 0.020] | 0.000 | +0.049 (0.000) | 0.021 [0.013, 0.034] | 0.58; 0.57 | 0.92 | 0.09/0.01/0.90 |
| 0.85 | 20k | L1 | 0.015 [0.008, 0.024] | 0.000 | +0.030 (0.000) | 0.015 [0.009, 0.024] | 0.95; 0.96 | 0.50 | 0.73/0.00/0.27 |
| 0.85 | 20k | M3-oracle | 0.009 [0.005, 0.013] | 0.000 | +0.049 (0.000) | 0.015 [0.009, 0.024] | 0.56; 0.54 | 0.93 | 0.09/0.00/0.91 |
| 0.85 | 20k | M3-online | 0.009 [0.005, 0.014] | 0.000 | +0.050 (0.000) | 0.015 [0.009, 0.024] | 0.57; 0.58 | 0.92 | 0.04/0.01/0.94 |
| 0.85 | 40k | L1 | 0.011 [0.006, 0.016] | 0.000 | +0.030 (0.000) | 0.011 [0.007, 0.018] | 0.94; 0.94 | 0.50 | 0.94/0.00/0.06 |
| 0.85 | 40k | M3-oracle | 0.006 [0.004, 0.010] | 0.000 | +0.049 (0.000) | 0.011 [0.007, 0.018] | 0.56; 0.55 | 0.94 | 0.08/0.01/0.91 |
| 0.85 | 40k | M3-online | 0.007 [0.004, 0.010] | 0.000 | +0.050 (0.000) | 0.011 [0.007, 0.018] | 0.59; 0.57 | 0.93 | 0.04/0.04/0.92 |
| 0.92 | 10k | L1 | 0.075 [0.041, 0.109] | 0.002 | -0.086 (0.002) | 0.086 [0.056, 0.140] | 0.87; 0.79 | 0.63 | 0.00/0.18/0.82 |
| 0.92 | 10k | M3-oracle | 0.056 [0.032, 0.088] | 0.002 | +0.171 (0.002) | 0.086 [0.056, 0.140] | 0.65; 0.64 | 0.88 | 0.00/0.99/0.01 |
| 0.92 | 10k | M3-online | 0.057 [0.034, 0.090] | 0.002 | +0.175 (0.002) | 0.086 [0.056, 0.140] | 0.66; 0.65 | 0.87 | 0.00/0.99/0.01 |
| 0.92 | 20k | L1 | 0.056 [0.032, 0.084] | 0.002 | -0.095 (0.002) | 0.067 [0.037, 0.098] | 0.84; 0.84 | 0.63 | 0.00/0.36/0.64 |
| 0.92 | 20k | M3-oracle | 0.042 [0.025, 0.062] | 0.001 | +0.179 (0.001) | 0.067 [0.037, 0.098] | 0.63; 0.63 | 0.88 | 0.00/1.00/0.00 |
| 0.92 | 20k | M3-online | 0.043 [0.024, 0.063] | 0.002 | +0.183 (0.001) | 0.067 [0.037, 0.098] | 0.64; 0.64 | 0.88 | 0.00/1.00/0.00 |
| 0.92 | 40k | L1 | 0.039 [0.023, 0.059] | 0.001 | -0.101 (0.001) | 0.049 [0.030, 0.074] | 0.80; 0.81 | 0.67 | 0.00/0.66/0.34 |
| 0.92 | 40k | M3-oracle | 0.032 [0.019, 0.046] | 0.001 | +0.182 (0.001) | 0.049 [0.030, 0.074] | 0.64; 0.64 | 0.88 | 0.00/1.00/0.00 |
| 0.92 | 40k | M3-online | 0.032 [0.020, 0.047] | 0.001 | +0.185 (0.001) | 0.049 [0.030, 0.074] | 0.65; 0.64 | 0.88 | 0.00/1.00/0.00 |

Campaigns per configuration: [200]

Measured value across seeds (mean, SD):
0.85|10000 {'p99': (15.957, 1.611), 'p95': (12.624, 0.831), 'P': (0.719, 0.023), 'mean': (5.464, 0.326)}
0.85|20000 {'p99': (16.104, 1.296), 'p95': (12.654, 0.601), 'P': (0.719, 0.017), 'mean': (5.476, 0.232)}
0.85|40000 {'p99': (16.115, 0.957), 'p95': (12.648, 0.43), 'P': (0.719, 0.012), 'mean': (5.474, 0.169)}
0.92|10000 {'p99': (25.27, 6.18), 'p95': (20.359, 5.404), 'P': (0.511, 0.095), 'mean': (8.999, 2.233)}
0.92|20000 {'p99': (27.375, 6.191), 'p95': (21.558, 5.151), 'P': (0.5, 0.069), 'mean': (9.21, 1.707)}
0.92|40000 {'p99': (29.044, 6.115), 'p95': (22.203, 4.6), 'P': (0.496, 0.051), 'mean': (9.287, 1.286)}

## 5. Does S9 account for pairing? (code reading)

No. `analysis/preregistered/sample_size_open_loop.py`:
- `projected_half_width` (lines 152-175) block-bootstraps the measured completion-ordered T of one
  pilot run and returns the spread of the bootstrap p99 relative to the pilot p99 (lines 160-175).
  No prediction enters.
- `seed_option` (lines 206-220) projects the per-seed t half-width as t₀.₉₇₅,ₛ₋₁ · SE_run / √s
  (line 215). SE_run is the bootstrap SD of the measured p99 (line 175).
- `choose_n` (lines 190-203) applies the 10 % target to the within-run half-width.
- `compute` (lines 322-352) takes only `pilot_runs` (measured T) as input.

It therefore treats Var(e) as Var(measured p99): no prediction term, no covariance between prediction
and measurement. This omission cuts both ways. It ignores the cancellation (−2·Cov), and it ignores
the prediction's own schedule-driven and MC variance (+Var(pred)).

**S9's own premise fails in the world as well.** I ran the repository's `iact_batch_means` and
`projected_half_width` (300 draws) on 12 world-A runs of 5 500 completions.
| ρ | world τ̂ (median) | S9 per-seed t hw, n = 10k: median [min, max] | S9, n = 20k | actual measured-only hw in world A (10k / 20k) |
|---|---|---|---|---|
| 0.85 | 18.0 | 0.032 [0.012, 0.064] | 0.022 [0.010, 0.048] | 0.087 / 0.068 |
| 0.92 | 61.9 | 0.026 [0.014, 0.076] | 0.017 [0.010, 0.050] | 0.210 / 0.203 |

The pilot's S9 values at 0.92 are a within-run hw of 0.149 / 0.088 and a per-seed t hw of
2.571·0.074/√6 = 0.078 at 10k and 2.571·0.050/√6 = 0.052 at 20k. They sit at the top of the range
the world produces for S9.

A bootstrap of one run with block length 2τ̂ cannot reproduce run-to-run differences in the size of
the congestion episodes that set p99 near saturation. S9 understates the unpaired between-seed spread
by a factor of about 3-10 here. The flags TAU_UNSTABLE on both pilot runs already warned of this.

## 6. Sensitivity: worlds B (capacity −3 %) and C (literal μ̂(16) = 3.265), 100 campaigns each

**World B (capacity -3 %, rho_true 0.91 / 0.99).** hw median [p10, p90]; bias = mean e; ratio = paired/unpaired (ratio of medians).

| rho | n | metric | measured mean | measured-only hw | L1 hw (bias) | M3-oracle hw (bias) | M3-online hw (bias) | M3-online ratio |
|---|---|---|---|---|---|---|---|---|
| 0.85 | 10k | p99 | 18.686 | 0.131 [0.078, 0.215] | 0.152 [0.086, 0.228] (+0.33) | 0.061 [0.036, 0.090] (-0.15) | 0.060 [0.035, 0.091] (-0.15) | 0.46 |
| 0.85 | 10k | p95 | 14.639 | 0.096 [0.055, 0.186] | 0.095 [0.047, 0.157] (+0.18) | 0.051 [0.030, 0.094] (-0.13) | 0.053 [0.029, 0.096] (-0.13) | 0.55 |
| 0.85 | 10k | P | 0.680 | 0.036 [0.023, 0.054] | 0.028 [0.016, 0.049] (+0.03) | 0.020 [0.013, 0.034] (+0.07) | 0.020 [0.014, 0.034] (+0.07) | 0.56 |
| 0.85 | 20k | p99 | 19.049 | 0.108 [0.065, 0.182] | 0.123 [0.068, 0.207] (+0.31) | 0.052 [0.029, 0.089] (-0.16) | 0.051 [0.029, 0.090] (-0.16) | 0.47 |
| 0.85 | 20k | p95 | 14.705 | 0.072 [0.041, 0.134] | 0.071 [0.031, 0.139] (+0.18) | 0.040 [0.023, 0.075] (-0.13) | 0.041 [0.026, 0.074] (-0.13) | 0.58 |
| 0.85 | 20k | P | 0.678 | 0.027 [0.017, 0.041] | 0.024 [0.013, 0.034] (+0.03) | 0.016 [0.010, 0.025] (+0.08) | 0.017 [0.010, 0.025] (+0.08) | 0.64 |
| 0.85 | 40k | p99 | 19.222 | 0.094 [0.046, 0.159] | 0.099 [0.056, 0.169] (+0.31) | 0.046 [0.023, 0.074] (-0.17) | 0.048 [0.025, 0.082] (-0.17) | 0.51 |
| 0.85 | 40k | p95 | 14.660 | 0.052 [0.035, 0.085] | 0.053 [0.027, 0.085] (+0.19) | 0.031 [0.019, 0.051] (-0.13) | 0.031 [0.020, 0.050] (-0.13) | 0.60 |
| 0.85 | 40k | P | 0.679 | 0.019 [0.011, 0.027] | 0.016 [0.008, 0.022] (+0.04) | 0.011 [0.006, 0.017] (+0.08) | 0.012 [0.006, 0.018] (+0.08) | 0.62 |
| 0.92 | 10k | p99 | 39.429 | 0.332 [0.225, 0.521] | 0.290 [0.164, 0.443] (+0.27) | 0.119 [0.072, 0.157] (-0.39) | 0.121 [0.074, 0.157] (-0.39) | 0.37 |
| 0.92 | 10k | p95 | 33.961 | 0.371 [0.249, 0.569] | 0.303 [0.167, 0.491] (+0.25) | 0.120 [0.078, 0.167] (-0.43) | 0.120 [0.077, 0.163] (-0.43) | 0.32 |
| 0.92 | 10k | P | 0.288 | 0.135 [0.086, 0.190] | 0.098 [0.054, 0.145] (-0.02) | 0.087 [0.054, 0.127] (+0.31) | 0.088 [0.047, 0.126] (+0.31) | 0.65 |
| 0.92 | 20k | p99 | 47.248 | 0.339 [0.215, 0.476] | 0.296 [0.175, 0.457] (+0.29) | 0.114 [0.076, 0.155] (-0.46) | 0.112 [0.079, 0.154] (-0.46) | 0.33 |
| 0.92 | 20k | p95 | 40.573 | 0.376 [0.236, 0.537] | 0.333 [0.183, 0.523] (+0.30) | 0.116 [0.078, 0.162] (-0.50) | 0.119 [0.079, 0.161] (-0.50) | 0.32 |
| 0.92 | 20k | P | 0.255 | 0.109 [0.069, 0.159] | 0.081 [0.048, 0.122] (-0.03) | 0.073 [0.047, 0.103] (+0.34) | 0.070 [0.046, 0.107] (+0.34) | 0.65 |
| 0.92 | 40k | p99 | 56.346 | 0.291 [0.194, 0.464] | 0.312 [0.160, 0.490] (+0.31) | 0.106 [0.077, 0.145] (-0.53) | 0.108 [0.075, 0.145] (-0.53) | 0.37 |
| 0.92 | 40k | p95 | 47.874 | 0.330 [0.210, 0.503] | 0.354 [0.193, 0.514] (+0.34) | 0.107 [0.075, 0.150] (-0.57) | 0.108 [0.075, 0.150] (-0.57) | 0.33 |
| 0.92 | 40k | P | 0.234 | 0.085 [0.062, 0.121] | 0.063 [0.036, 0.085] (-0.04) | 0.060 [0.040, 0.076] (+0.36) | 0.060 [0.039, 0.077] (+0.36) | 0.70 |

**World C (saturation 3.27 = literal pilot mu_hat(16); rho_true 0.97 / 1.05, 0.92 supercritical).** hw median [p10, p90]; bias = mean e; ratio = paired/unpaired (ratio of medians).

| rho | n | metric | measured mean | measured-only hw | L1 hw (bias) | M3-oracle hw (bias) | M3-online hw (bias) | M3-online ratio |
|---|---|---|---|---|---|---|---|---|
| 0.85 | 10k | p99 | 28.961 | 0.248 [0.136, 0.392] | 0.224 [0.111, 0.356] (+0.26) | 0.090 [0.048, 0.133] (-0.25) | 0.089 [0.045, 0.140] (-0.25) | 0.36 |
| 0.85 | 10k | p95 | 23.550 | 0.251 [0.121, 0.415] | 0.212 [0.120, 0.341] (+0.20) | 0.104 [0.050, 0.147] (-0.27) | 0.104 [0.054, 0.153] (-0.27) | 0.41 |
| 0.85 | 10k | P | 0.487 | 0.105 [0.063, 0.174] | 0.077 [0.039, 0.117] (-0.00) | 0.060 [0.033, 0.099] (+0.18) | 0.061 [0.032, 0.100] (+0.18) | 0.57 |
| 0.85 | 20k | p99 | 31.740 | 0.244 [0.134, 0.349] | 0.218 [0.121, 0.290] (+0.24) | 0.084 [0.049, 0.119] (-0.30) | 0.082 [0.053, 0.122] (-0.29) | 0.34 |
| 0.85 | 20k | p95 | 25.247 | 0.256 [0.145, 0.379] | 0.211 [0.117, 0.292] (+0.21) | 0.098 [0.058, 0.137] (-0.31) | 0.096 [0.057, 0.134] (-0.31) | 0.37 |
| 0.85 | 20k | P | 0.476 | 0.081 [0.051, 0.120] | 0.055 [0.034, 0.087] (-0.00) | 0.047 [0.028, 0.075] (+0.19) | 0.049 [0.031, 0.073] (+0.19) | 0.60 |
| 0.85 | 40k | p99 | 34.063 | 0.204 [0.141, 0.312] | 0.220 [0.121, 0.289] (+0.22) | 0.078 [0.042, 0.114] (-0.33) | 0.082 [0.045, 0.119] (-0.33) | 0.40 |
| 0.85 | 40k | p95 | 26.274 | 0.192 [0.122, 0.324] | 0.182 [0.097, 0.284] (+0.21) | 0.083 [0.048, 0.125] (-0.34) | 0.086 [0.051, 0.131] (-0.34) | 0.45 |
| 0.85 | 40k | P | 0.473 | 0.059 [0.032, 0.084] | 0.044 [0.026, 0.062] (-0.01) | 0.036 [0.022, 0.051] (+0.19) | 0.037 [0.023, 0.052] (+0.19) | 0.63 |
| 0.92 | 10k | p99 | 140.318 | 0.277 [0.163, 0.381] | 0.196 [0.110, 0.372] (+0.13) | 0.077 [0.043, 0.107] (-0.56) | 0.069 [0.043, 0.105] (-0.56) | 0.25 |
| 0.92 | 10k | p95 | 131.809 | 0.291 [0.168, 0.405] | 0.209 [0.110, 0.399] (+0.13) | 0.079 [0.049, 0.107] (-0.59) | 0.071 [0.043, 0.109] (-0.59) | 0.24 |
| 0.92 | 10k | P | 0.043 | 0.028 [0.014, 0.053] | 0.022 [0.010, 0.039] (+0.00) | 0.099 [0.052, 0.142] (+0.11) | 0.099 [0.050, 0.145] (+0.11) | 3.56 |
| 0.92 | 20k | p99 | 265.698 | 0.206 [0.113, 0.296] | 0.154 [0.099, 0.239] (+0.11) | 0.074 [0.047, 0.098] (-0.66) | 0.072 [0.047, 0.097] (-0.66) | 0.35 |
| 0.92 | 20k | p95 | 252.609 | 0.211 [0.121, 0.307] | 0.156 [0.104, 0.257] (+0.11) | 0.076 [0.050, 0.103] (-0.67) | 0.075 [0.047, 0.100] (-0.67) | 0.35 |
| 0.92 | 20k | P | 0.021 | 0.014 [0.007, 0.026] | 0.011 [0.005, 0.021] (+0.00) | 0.061 [0.034, 0.101] (+0.07) | 0.057 [0.033, 0.103] (+0.07) | 4.09 |
| 0.92 | 40k | p99 | 519.796 | 0.144 [0.100, 0.206] | 0.114 [0.053, 0.154] (+0.08) | 0.068 [0.044, 0.096] (-0.72) | 0.068 [0.044, 0.095] (-0.72) | 0.47 |
| 0.92 | 40k | p95 | 497.413 | 0.145 [0.101, 0.214] | 0.111 [0.057, 0.158] (+0.09) | 0.071 [0.047, 0.100] (-0.73) | 0.070 [0.046, 0.098] (-0.73) | 0.49 |
| 0.92 | 40k | P | 0.011 | 0.007 [0.003, 0.013] | 0.006 [0.002, 0.010] (+0.00) | 0.037 [0.020, 0.059] (+0.04) | 0.036 [0.018, 0.060] (+0.04) | 5.16 |

Reading of §6:
- **World B.** A 3 % loss of capacity raises the measured-only p99 hw at 0.92 from 0.21 to 0.33-0.34.
  M3-online paired rises from 0.08 to 0.11-0.12. The ratio stays about 0.35, and p99 at 0.92 is
  again flat in n. The measured p99 mean drifts 39 → 56 s over 10k → 40k because ρ_true ≈ 0.99.
- **World C.** At 0.92 the system is supercritical: the measured p99 grows linearly with n (140 → 520
  s) and P(T ≤ d0) → 0. Half-widths there describe a transient, not a stationary quantity; the
  M3 "ratio" > 1 for P only reflects that P̂ ≈ 0. World C at 0.85 resembles world B at 0.92.
- **Robust across A-C.** The M3 paired/unpaired ratio stays at 0.25-0.65. L1 never gains from
  pairing. The p99 hw at the top load is close to flat in n in every world.

## 7. Time and cost

- Assumptions: hourly_rate_usd = 2.19 (analysis-extract-001/main.json); λ = ρ·3.71875.
- Run time = n/λ + 90 s. The 90 s covers warm-up (41 s and 35 s in the two pilot long runs) plus
  drain and the end-of-run tail.
- These are planning numbers and exclude DEV, freezing and idle pod time.

| ρ | n | per run (h) | 6 seeds (h) | 6 seeds (USD) |
|---|---|---|---|---|
| 0.85 | 10k | 0.90 | 5.42 | 11.88 |
| 0.85 | 20k | 1.78 | 10.70 | 23.42 |
| 0.85 | 40k | 3.54 | 21.24 | 46.52 |
| 0.92 | 10k | 0.84 | 5.02 | 11.00 |
| 0.92 | 20k | 1.65 | 9.89 | 21.67 |
| 0.92 | 40k | 3.27 | 19.64 | 43.00 |

Totals use the other E3 loads at their floors: 0.20 / 0.40 / 0.60 at 2 000 and 0.75 at 10 000, all
× 6 seeds, which is 96 000 completions.

| n at 0.85 | n at 0.92 | E3 total | ≤ 220 000 cap? | GPU-h (0.85 + 0.92) | USD (0.85 + 0.92) |
|---|---|---|---|---|---|
| 10k | 10k | 216 000 | yes | 10.4 | 22.9 |
| 2k (floor) | 20k | 228 000 | **no** | 11.1 | 24.3 |
| 10k | 20k | 276 000 | no | 15.3 | 33.5 |
| 20k | 20k | 336 000 | no | 20.6 | 45.1 |
| 10k | 40k | 396 000 | no | 25.1 | 54.9 |
| 40k | 40k | 576 000 | no | 40.9 | 89.5 |

The current allocation (10 333 at both loads, 219 996 in total) is the only option of this family
under the cap. Anything with n ≥ 20k at 0.92 needs a cap amendment (Category B).

## 8. Limitations: what the world assumes rather than measures, and which conclusions depend on it

1. **Distance to saturation (ρ_true) is the dominant unknown.** The world's capacity rests on one
   CL-K16 run of 220 requests (θ fitted to it) and on the replay of the TRAIN long 0.75 run.
   - Between A and B (−3 % capacity), measured-only and paired half-widths at 0.92 change
     materially (§6). In C the 0.92 cell is supercritical and nothing converges.
   - Every statement about 0.92 is conditional on ρ_true ≈ 0.96 ± 0.03.
   - The pilot's 0.92 long run sits in the upper fifth of world A on p99 and τ̂, so A may be on the
     optimistic side.
2. **Service mechanism.** Prefill priority with a full decode stall (φ = 1), a power-law step time
   (one θ), no KV-cache preemption, no step-time jitter, and N fixed per attempt (no resampling of N
   for the same prompt).
   - The world is 10 % slow at CL K04 and 7.5 % slow in mean T on the 0.75 replay. Its
     intermediate-load dynamics are therefore approximate.
   - The *biases* of L1 and M3 (§4) come from this mechanism (M3 misses the post-admission slowdown;
     L1 has exponential service) and must not be read as forecasts for the real system.
3. **The pairing ratio depends on how well a model tracks the schedule.**
   - M3 sees the marks and the admission state, so its prediction correlates 0.8-0.95 with the
     measured value across seeds, and the ratio is about 0.4-0.65.
   - L1 sees only the arrivals, correlates 0.4-0.65, and gains nothing.
   - A better specified model would gain more. A world with extra noise the models cannot see
     (step jitter, N resampling, preemptions) would gain less.
   - In this deterministic world the truth carries no idiosyncratic noise, so the M3 ratios are best
     read as a lower bound on the real paired half-width.
4. **Marks** are resampled i.i.d. from the TRAIN pool. FINAL schedules draw from a fixed prompt
   slice. If seeds reuse the same prompts, the between-seed mark variability (part of the unpaired
   variance) is smaller than modelled here.
5. **Model fits.** M3 has no CRPS family selection, no ln ρ_nom term (which could absorb part of
   the load-dependent bias), and no Duan correction. M3-online uses the empirical N | M, not the
   frozen hazard. μ̂(c) comes from a world DEV-like TRAIN set, not from the real DEV.
6. **MC correction.** The variance was corrected analytically from R = 24 / 12 (A) to R = 200; the
   correction was ≤ 3 %.
7. **Timeouts and unresolved requests** are not modelled. At 0.92 in world B or C, the long tails
   would interact with the pipeline's timeout and censoring flags.
8. **The p99 floor at 0.92 is a property of near-critical empty-start runs.** The flat p99
   half-width in n arises because the size of the largest congestion episode does not average out
   within a run, and the empty-start bias drifts with n. This holds for any near-saturated queue, but
   its magnitude depends on ρ_true (item 1).
9. **Run time** uses an assumed 90 s overhead per run.
