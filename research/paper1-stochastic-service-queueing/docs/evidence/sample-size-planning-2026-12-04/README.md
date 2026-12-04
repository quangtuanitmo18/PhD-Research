# Sample-size planning evidence for the main campaign (2026-12-04)

Evidence for the draft record `docs/decisions/2026-12-04-paper1-main-sample-size-draft.md` (reviewer brief of 2026-12-04, Parts 1, 4 and 6).

**Label: PLANNING, from PILOT_ONLY data.**
- Every number here comes from pilot-2 TRAIN and SELECTION rows, or from a synthetic world calibrated to them.
- Nothing frozen is fitted or tuned on them.
- No FINAL row was read.
- No source file was changed (`src/paper1/`, `analysis/` untouched); the scripts live in `scripts/`.

Base commit: `adeebd1` (branch `feature/paper1-v4-run-limits`). Python: the main checkout's `.venv` (3.12).

## 0. A deviation to read first: this is not S11

The brief asks for an "S11 synthetic rehearsal (frozen analysis pipeline)". **The S11 chain does not exist in the repository.** The plan `docs/plans/2026-11-16-paper1-v4-s11-worlds-and-s10-wiring-plan.md` says so (§1: "The v4 chain itself does not exist"). `git log --all` has no `analysis/rehearsal/worlds_v4.py` and no `analysis/main/pipeline_v4.py` on any branch.

What was run instead is a **planning harness**, `scripts/s11_planning.py`. Pieces it uses:
- **Frozen code, called as is:**
  - `analysis.main.queue_models.simulate_lps_once` for L1, on the run's planned schedule from an empty start;
  - `analysis.main.queue_models.run_metrics` for every per-run metric, measured and predicted;
  - the frozen tolerances (`FROZEN_THRESHOLDS`: mean 0.10, p95 0.15, p99 0.20, deadline 0.05).
- **Re-implemented here:**
  - M3-online and M3-oracle, as a K = 16 slot FCFS simulation with service fixed at admission, S = work × tpot(C_adm). The frozen `simulate_scenario_state` needs a frozen WP5 contract object that does not exist before DEV.
  - The world itself.
- **Prediction rule:** the mean over R = 40 replications of each per-run metric, as in DR-2 R6.3. Production uses 200.

What this changes: the half-widths below measure how much the per-run errors vary across seeds in a world close to pilot 2. They are **not** the output of the frozen FINAL chain, and they do not test the chain.

## 1. Host comparison (brief Part 1 item 3) — `outputs/host-compare.txt`

Decode time per token at c = 1, median per run (`api_decode_ms / (N − 1)`), from the FIXED_LENGTH E1 cells. GPU UUIDs from the campaign ledgers:
- pilot 1: `GPU-6b20bf0e-…`;
- pilot 2: `GPU-6af0a43a-…`.

| Cell (input, output) | Pilot 1, seeds 11 / 47 (ms) | Pilot 2, seeds 11 / 47 (ms) | Pilot 2 / pilot 1 |
|---|---|---|---|
| P02 (64, 32) | 11.51 / 11.52 | 11.20 / 11.20 | 0.974 / 0.973 |
| P03 (256, 128) | 11.47 / 11.50 | 11.24 / 11.24 | 0.980 / 0.977 |
| P04 (1024, 256) | 11.39 / 12.04 | 11.29 / 11.30 | 0.991 / 0.939 |
| P05 (4096, 1024) | — (no completed pilot-1 run) | 11.51 / 11.57 | — |

- Step-2 probe (pod of 2026-11-25, phase b, c = 1, 100 requests): the slope of latency on N is **11.87 ms/token**.
- Reading: the two pilot hosts differ by about **2–3 % per token at c = 1**, with pilot 2 the faster. One pilot-1 run (P04 seed 47) is 6 % slower.
- This is far from the 15 % change in G between the pilots. That agrees with the reviewer: G moved with the output cap and the capacity estimator, not with the host.
- Not tested: the hosts at c > 1.

## 2. Pilot 2: actual against estimated duration, and where 1.22 comes from (Part 1 item 4) — `outputs/p2-actual-vs-est.md`

The estimator (`src/paper1/nvidia_calibration.py:667-720`) was reconstructed exactly: variable 15 275 s, equal to `estimate.json`. It computes:
- variable = Σ_closed attempts ÷ λ̂_cap(model) + Σ_open (last planned offset + 60 s);
- base = 1 200 s + variable;
- upper = 1 200 s + 1.5 × variable.

| Run kind | Estimate (s) | Actual (s) | Of which warm-up (s) | Actual / estimate |
|---|---|---|---|---|
| open loop (11 runs) | 13 309 | 13 993 | 1 155 | 1.05 |
| closed loop and sequential (15 runs) | 1 966 | 15 334 | 5 538 | 7.80 |
| all | 15 275 (base 16 475, upper 24 112) | 29 327 + first-run lead = 29 411 | 6 693 | 1.785 vs base, **1.220 vs upper** |

Why the 1.22 appears:
1. **Closed-loop and sequential runs are divided by λ̂_cap**, which is the throughput at k = 16, even for k = 1 and k = 4. E1-P05 (c = 1) is estimated at 72 s and takes 2 532 s.
2. **Warm-up is not counted at all.** It is 100 requests per run, 6 693 s in total, 23 % of collect.
3. Open-loop runs are estimated well (1.05×).
4. The 1.5 × factor on the variable part hid most of this, so the upper value was exceeded by only 22 %.

## 3. Main-campaign time and cost (Part 6) — `scripts/cost_model.py`, `outputs/cost-model.txt`

The model is built bottom up from pilot-2 per-run measurements:
- closed loop: seconds per request at k = 1, 4, 16 measured, and k = 2, 8, 12 interpolated through latency(c);
- open loop: 1.1 n ÷ (ρ λ̂_cap) + 20 s;
- warm-up: 100 requests at the run's own rate;
- E1: per-request time per mark.

Check: the model reproduces pilot-2 collect at 29 552 s against 29 411 s measured (+0.5 %).

| Part | Runs | Completions | Hours |
|---|---|---|---|
| E1-min | 4 | 2 000 | 3.09 |
| CL-MIX1 K01 (S1) | 2 | 1 600 | 4.17 |
| CL-MIX1 K02–K12 | 16 | 16 000 | 10.55 |
| CL-MIX1 K16 (S5) | 4 | 10 000 | 2.22 |
| OPEN-DEV | 15 | 30 000 | 10.45 |
| CL-MIX1-3B | 10 | 10 000 | 7.72 |
| OPEN-DEV-3B | 2 | 4 000 | 0.72 |
| **DEV collect** | 53 | 73 600 | **38.9** |
| E3 0.20–0.60 (S2) | 18 | 18 000 | 12.19 |
| E3 0.75 (S3) | 6 | 30 000 | 8.22 |
| E3 0.85 / 0.92 (S4) | 16 | 165 328 | 37.96 |
| E5 (3B) | 12 | 24 000 | 5.93 |
| E6 | 6 | 12 000 | 3.41 |
| S6 closing capacity | 4 | 6 544 | 1.20 |
| **FINAL collect** | 62 | 255 872 | **68.9** |
| Setup, qualify, estimate, rehearsal (pilot-2 actuals: 0.6 + 2.6 + 2.65 + 0.35 h) | | | 6.2 |
| Pod waiting during the DEV→FINAL freeze (assumed) | | | 6 (3–12) |
| Exports and copies (2), FINAL gate | | | 1.4 |
| **Total, central** | **115** | **329 472** | **121 h ≈ 266 USD** at 2.19 USD/h |
| Low: λ̂_cap +5 %, freeze 3 h | | | 113 h ≈ 247 USD |
| High: λ̂_cap −5 %, freeze 12 h, 5 % reruns | | | 138 h ≈ 303 USD |

Comparison with the advisor's estimate (about 122 h, 267 USD, 113 runs, about 326 000 requests):
- the totals agree;
- the run count differs because the four S6 runs are counted here at 1 636 completions each, the attempts of the qualification capacity protocol.

Alternatives, in hours of E3:
- S2 fails at 0.20 / 0.40 / 0.60: +6.0 / +3.0 / +2.0 h.
- S3 fails, which gives the 218 000 design: +2.0 h.
- S4 with 6 seeds instead of 8: −9.5 h.
- (6 seeds, 20 000) at 0.85 and 0.92: +16.8 h. E3 would then total 288 000, **above the 220 000 cap**.

Not modelled: coverage top-ups, reruns after a stop, and a host change under R4.12. 3B closed-loop rates at k ≠ 4 are extrapolated, because pilot 2 measured only k = 4.

Past plans against bills:
| Rental | Central plan | Actual bill | Actual / central | Actual / caps |
|---|---|---|---|---|
| Pilot 1 | 35 USD | 21.29 USD | 0.61 | 0.25 (whole-rental cap 85 USD) |
| Pilot 2 | 38.3 USD | 30.65 USD | 0.80 | 0.44 (sum of hard caps about 69 USD) |

The pilot-1 plan came from an assumed model (G ≈ 3), not from measurements.

## 4. Synthetic planning rehearsal (Part 4) — `scripts/s11_planning.py`, `outputs/s11-planning-full.json`

**World (main7b), calibrated to pilot 2.**
- Requests are (input length, N) pairs resampled from 16 170 pilot-2 NATURAL_EOS rows (`outputs/world-cal-pilot2.json`, numbers only). Mean N is 675 and 30 % of requests hit the 1024 cap. By input-length mark, the cap share is 0.11 / 0.14 / 0.41 / 0.55.
- K = 16 slots, FCFS. While n requests are in service, each progresses at 1/tpot(n), with tpot = 11.34 / 11.80 / 15.34 ms per token at n = 1 / 4 / 16 (pilot-2 closed-loop medians, linear between).
- Prefill is added as TTFT at c = 1 by mark.
- World λ_cap = μ(16) = 1.527 rps. Pilot 2 gave 1.525.
- d₀ is the 0.90 quantile of T in a world DEADLINE-CAL run at ρ 0.40 (seed 101, 2 000 requests): 13.07 s.

**Validation on real data** (`scripts/pilot_replay.py`, `outputs/pilot-replay.txt`): replayed on the pilot-2 long runs with their own arrivals and N.

| Pilot-2 run | Mean T measured | World | 16-slot admission kernel | Correlation of per-request W, kernel / world |
|---|---|---|---|---|
| ρ 0.92 | 15.75 s | 15.30 s | 15.12 s | **0.988** / 0.990 |
| ρ 0.75 | 10.26 s | 10.13 s | 10.06 s | 0.957 / 0.977 |

**Method.** 16 simulated seeds per configuration. Half-width = t₀.₉₇₅,ₛ₋₁ × SD(per-run error) ÷ √s, for s = 6 and 8. With 16 seeds, the SD itself carries about ±18 % relative error.

### 4a. Loads 0.20, 0.40, 0.60: half-width with six seeds

Adoption bar (Part 5): at most half the tolerance, that is e_ET 0.05, e_p95 0.075, P(T ≤ d₀) 0.025.

| Load, n | L1 e_ET | L1 e_p95 | L1 P(T ≤ d₀) | M3-online e_ET | M3-online e_p95 | M3-online P(T ≤ d₀) |
|---|---|---|---|---|---|---|
| 0.20, 1 000 | 0.015 | 0.016 | 0.003 | 0.011 | 0.005 | 0.003 |
| 0.20, 2 000 | 0.011 | 0.015 | 0.003 | 0.010 | 0.003 | 0.002 |
| 0.40, 1 000 | 0.014 | 0.022 | 0.016 | 0.015 | 0.008 | 0.011 |
| 0.40, 2 000 | 0.015 | 0.019 | 0.018 | 0.014 | 0.007 | 0.011 |
| 0.60, 1 000 | 0.016 | 0.028 | 0.016 | 0.017 | 0.009 | 0.014 |
| 0.60, 2 000 | 0.015 | 0.028 | 0.018 | 0.014 | 0.011 | 0.013 |

Every half-width at 1 000 is below its bar, for both models. In this world the half-width barely changes from 1 000 to 2 000. The schedule is held fixed, so the per-run error comes mostly from how the model departs from the world, not from sampling noise.

The mean errors are not small everywhere, and they are not the question here. L1 has e_p95 ≈ +0.9 at every load: exponential service against a low-variance world. That is a bias, which more completions do not change.

### 4b. Load 0.75: half-width of e_p99 and e_ET

| n per run | Model | e_p99, 6 seeds | e_p99, 8 seeds | e_ET, 6 seeds |
|---|---|---|---|---|
| 5 000 | L1 | **0.081** | 0.064 | 0.010 |
| 5 000 | M3-online | 0.024 | 0.019 | 0.007 |
| 5 000 | M3-oracle | 0.013 | 0.010 | 0.002 |
| 10 000 | L1 | 0.117 | 0.093 | 0.011 |
| 10 000 | M3-online | 0.033 | 0.026 | 0.009 |
| 10 000 | M3-oracle | 0.008 | 0.006 | 0.001 |

Against the S3 bar of 10 %, the largest value at 5 000 is L1 at 8.1 %. With the ±18 % error of the SD, its upper end is about 9.6 %, so it is close to the bar. The 10 000 values are not smaller than the 5 000 values; with 16 seeds that difference is within noise.

### 4c. Loads 0.85 and 0.92: half-width of e_p99 and e_ET, and of the H2 contrast

The schedule is held fixed (R4.5) unless marked "not fixed". "Not fixed" means the models are given an independent Poisson schedule at the same rate.

| Load, design | Model | e_p99 | e_ET | Not fixed: e_p99 | Not fixed: e_ET |
|---|---|---|---|---|---|
| 0.85, (6, 10 333) | L1 | 0.134 | 0.022 | 0.151 | 0.039 |
| | M3-online | 0.076 | 0.015 | 0.093 | 0.032 |
| | M3-oracle | 0.006 | 0.002 | 0.096 | 0.031 |
| 0.85, (8, 10 333) | L1 | 0.107 | 0.018 | 0.120 | 0.031 |
| | M3-online | 0.061 | 0.012 | 0.074 | 0.026 |
| | M3-oracle | 0.005 | 0.001 | 0.076 | 0.024 |
| 0.85, (6, 20 000) | L1 | 0.105 | 0.014 | 0.133 | 0.028 |
| | M3-online | 0.035 | 0.007 | 0.094 | 0.026 |
| | M3-oracle | 0.005 | 0.001 | 0.103 | 0.028 |
| 0.92, (6, 10 333) | L1 | **0.245** | 0.055 | 0.363 | 0.152 |
| | M3-online | 0.096 | 0.037 | 0.374 | 0.138 |
| | M3-oracle | 0.007 | 0.002 | 0.412 | 0.139 |
| 0.92, (8, 10 333) | L1 | **0.195** | 0.044 | 0.289 | 0.121 |
| | M3-online | 0.076 | 0.029 | 0.298 | 0.110 |
| | M3-oracle | 0.005 | 0.001 | 0.328 | 0.111 |
| 0.92, (6, 20 000) | L1 | 0.155 | 0.035 | 0.237 | 0.075 |
| | M3-online | 0.078 | 0.028 | 0.168 | 0.059 |
| | M3-oracle | 0.003 | 0.002 | 0.159 | 0.059 |

H2 contrast, Δ_r = |e_p99(M3-online)| − |e_p99(M3-oracle)|:

| Load | Mean Δ in this world | Half-width (6, 10 333) | (8, 10 333) | (6, 20 000) | Not fixed (8, 10 333) |
|---|---|---|---|---|---|
| 0.85 | +0.035 (+0.020 at 20 000) | 0.055 | 0.044 | 0.020 | 0.033 |
| 0.92 | +0.066 (+0.048 at 20 000) | 0.055 | 0.044 | 0.047 | 0.075 |

Per-request W correlation, M3-oracle against the world, on the same schedule: 0.992 at 0.85 and 0.998 at 0.92.

Reading:
- **Holding the schedule fixed is what makes 0.92 decidable.** Without it the half-widths are 3 to 50 times larger. For M3-oracle, whose error otherwise tracks the world almost exactly, the factor is about 50.
- **L1's p99 half-width at 0.92 is 20–25 %**, wider than the 20 % tolerance. L1's error here is large, about +0.8, and its spread grows with it. A verdict on L1 p99 at 0.92 can still be decided, because the whole interval lies above the tolerance, but only because the bias is large. The flag P99_AT_TOP_LOAD_MAY_BE_INCONCLUSIVE stays appropriate for a model whose error is near ±20 %.
- **H2 at 0.85 with (8, 10 333):** in this world the mean Δ (+0.035) is below the half-width (0.044). H2 would be rejected for lack of precision, which is the bias the R4.6 addendum (§1) warned about. At 0.92 the interval excludes 0. With (6, 20 000) at 0.85 the half-width (0.020) equals the mean. The world's H2 effect size is a property of this world, not a prediction; only the half-widths transfer.

### 4d. Shift of the mean error when μ(16) is wrong

Models get μ × (1 + δ); the world is unchanged. Eight seeds at n = 10 333, the same seeds for every δ. Values are percentage points of mean error.

| Load, model, metric | −3.5 % | −2 % | −1 % | +1 % | +2 % | +3.5 % |
|---|---|---|---|---|---|---|
| 0.85 L1 e_ET | +11.0 | +6.2 | +2.5 | −3.7 | −6.2 | −9.1 |
| 0.85 L1 e_p99 | +14.5 | +7.9 | +3.6 | −5.1 | −8.5 | −13.6 |
| 0.85 M3-online e_ET | +9.4 | +4.9 | +2.3 | −2.1 | −4.1 | −6.8 |
| 0.85 M3-online e_p99 | +13.9 | +7.2 | +3.4 | −3.1 | −5.8 | −9.6 |
| 0.92 L1 e_ET | +51.1 | +24.1 | +11.8 | −5.7 | −12.4 | −19.7 |
| 0.92 L1 e_p99 | +47.8 | +24.8 | +11.3 | −5.4 | −13.5 | −20.6 |
| 0.92 M3-online e_ET | +32.4 | +14.5 | +6.2 | −4.8 | −8.8 | −13.7 |
| 0.92 M3-online e_p99 | +44.8 | +20.9 | +9.1 | −7.2 | −12.9 | −19.8 |
| 0.92 M3-oracle e_ET | +34.0 | +15.4 | +6.6 | −4.9 | −8.8 | −13.6 |
| 0.92 M3-oracle e_p99 | +38.5 | +18.0 | +8.0 | −6.5 | −11.9 | −18.6 |

The effect is asymmetric. An underestimated μ(16) (the true load above nominal) shifts the errors about twice as far as an overestimate.

At 0.92 the shift is about 5–7 pp per +1 % and 6–12 pp per −1 %. The advisor's "about 5 pp per 1 %" holds for +1 % and understates −1 %.

### 4e. Completions at c = 16 in TRAIN and the precision of μ̂(16) with S5

- The S5 TRAIN runs are seeds 11 and 29 at k = 16, 2 500 completions each.
- In pilot 2, 306 of the 440 K16 completions were departures at c = 16, about 0.81 of the completions outside the first and last 16.
- Applied to 2 × 2 500, this gives **about 4 000 completions at c = 16 in TRAIN** (range 3 500 to 4 400). TRAIN OPEN-DEV runs at 0.92 add a few more.
- Relative SE of μ̂(16) with the birth-death MLE used by `diagnostics_v4` (rel SE = 1 ÷ √D): **about 1.6 %**, so the 95 % interval is about ±3.1 %.
- By 4d (interpolated), ±3.1 % of μ(16) moves e_ET at 0.92 by about −18 to +44 pp for L1 and −12 to +28 pp for M3-online. That is more than the 10 % tolerance on its own. At 0.85 it moves e_ET by about −8 to +10 pp.
- So S7 will label most verdicts at 0.92 capacity-sensitive unless μ̂(16) is much more precise. About 1 % relative SE needs about 10 000 completions at c = 16 (about five TRAIN K16 runs of 2 500); about 0.5 % needs 40 000.

### 4f. The advisor's numbers (to reproduce, not to adopt)

| Advisor | This evidence |
|---|---|
| per-request W correlation 0.98 (16-slot model replayed on the pilot 0.92 long run) | **0.988** on the pilot-2 run at 0.92 (0.957 at 0.75) |
| e_p99 half-width at 0.92 about 11 % with 6 seeds, 9 % with 8 | M3-online 9.6 % / 7.6 %; **L1 24.5 % / 19.5 %**; M3-oracle 0.7 % / 0.5 % |
| about 5 pp of error per 1 % of μ(16) | 5–7 pp per +1 %, 6–12 pp per −1 % at 0.92; 2–5 pp at 0.85 |

## 5. Not verified

- The frozen FINAL chain does not exist, so it was not exercised (§0).
- M3 in production is fitted, not the correct-by-construction kernel used here. Its errors and their spread on real FINAL data may be larger.
- The world has no host drift, no time-of-day effect and no preemption. Real seed-to-seed spread may be larger, so the half-widths are a lower bound.
- R = 40 replications, not 200. The Monte Carlo error is included in the per-run SD, so the half-widths are slightly pessimistic for that reason.
- 3B (E5) was not simulated.

## 6. File digests (SHA-256, revision 2)

```
ef75a5521df3c87df05e07d6e6769ed79c4d26e14fbe87f48b7d44168a86c428  scripts/cost_model.py
21201989f04ff7e437990aa3d239d17b27de8d632e037af5a0378cf9ae9fda2d  scripts/freeze_bench.py
049a1b7c2d58b2cc8b238ca9ee52de69dfe9a54c1a8b04cdbd8f59cf8e42dc02  scripts/host_compare.py
3831f350a5f6f85dba484ffdfe064176d15a013b38b8fabc689cb89fa26fae71  scripts/mu16_se.py
e327aaa282859a6cbd047dd6de8f2fd71981d8f6fbd0c588532173dd4d4d1420  scripts/pilot_replay.py
28f8c64f84f624dc4738710324968000db77290ec69f87ee9c6aa8c9b7cf7518  scripts/s11_planning.py
5dd7d909b24c98c76cc5798fef509ee81d7392795802105505df4f139b3f9365  outputs/conflict-check.md
c9c28a380c6190326848f2ea8d0b3a21a4afd66358b77c171ff2520e5651f38b  outputs/cost-main-by-stage.json
6f2ce85b9a63e7d4acd617dcdc80f74dce8f711b512a1e6a52db6346ade63cf9  outputs/cost-model.txt
10b604a9f21ebf0fe69eaee6e86d4dc4cddca9b5076aadbe149007d9e109ea8c  outputs/freeze-bench.json
068862203c994d548042bec8477532e06876d0a24684147c11e3dbc7a70b7c25  outputs/host-compare.txt
83f2f4ee9f6790ee8b7fe292bb0a18a75d4f3b1147c220adb8b1a9f6acfd08ef  outputs/mu16-se.txt
81a956566f6d6945dcc9c1376d262a01191487292bbed88720b274269744fd99  outputs/p2-actual-vs-est.md
ee62d6ab126e99cacfa5c3cb599a5787ddde8c024345605721272fbc8647a5a0  outputs/pilot-replay.txt
c46fa4a40dac5343b8b41919539f618ea235f0b491ab5b8411388c6a57bb8a02  outputs/s11-planning-full.json
330696804a50fea8a544df330abd4580fd3d531bd3c58ecbe6a54e916a7d3930  outputs/world-cal-pilot2.json
```

## 7. Reproduce

From this worktree's Paper 1 directory, with the main checkout's `.venv`:

```bash
python -I docs/evidence/sample-size-planning-2026-12-04/scripts/cost_model.py 0 /tmp/cost.json
python -I docs/evidence/sample-size-planning-2026-12-04/scripts/s11_planning.py "$PWD" /tmp/s11.json docs/evidence/sample-size-planning-2026-12-04/outputs/world-cal-pilot2.json
```

`host_compare.py` and `pilot_replay.py` read the pilot data under `~/paper1-results/`, which is read-only since 2026-12-04.

## 8. Revision 2 (reviewer ruling of 2026-12-04): freeze-step rehearsal — `scripts/freeze_bench.py`, `outputs/freeze-bench.json`

Timed on this Mac (M4, 10 cores, 8 workers, load average about 2), synthetic rehearsal truth, v4 output cap M* = 1 024. Only frozen code was timed (`fit_length`, `fit_service`, `score_service_observation` for selection); the v4 glue (S10 wiring) does not exist.

- `fit_length` on 1 920 TRAIN rows: 0.70 s. `fit_service`: 0.005–0.20 s per family.
- Online CRPS per SELECTION row, in a pool of 8 (16 rows per family): gamma 177 s, lognormal 32 s, token_linear 31 s, weibull 22 s.
  - That is 262 s of CPU per row for all four families, and 32.9 s of wall time per row.
  - A first run with 4 rows per family gave 222 s; the gamma cost varies most.
- DEV SELECTION rows under b3 (at most 500 per run): 10 000. **Family selection: about 91 h of wall time.** With 192 rows per run: about 37 h.
- These are lower bounds for that step: a Duan-corrected second pass or the round-6 re-score can add up to one more pass.

## 9. Revision 2: precision of μ̂(16) — `scripts/mu16_se.py`, `outputs/mu16-se.txt`

Planning world, closed loop k = 16, 40 runs of 10 000 completions:

| Measure | Value |
|---|---|
| true relative SD per run | 0.50 % |
| Wald 1/√D | 1.00 % |
| batch means (20 equal-time batches) | 0.47 % |

- With D = 16 000 (two TRAIN runs of 10 000 with real ramp and gaps), Wald gives 0.79 % and a 95 % half-width of 1.55 %.
- The world has no server noise, so on the real host the batch-means SE will be larger than here.

## 10. Revision 2: cost model update

`scripts/cost_model.py` now carries the revision-2 run table:
- K01: TRAIN 2 × 1 000 + SELECTION 1 × 800;
- K16: TRAIN 2 × 10 000 + SELECTION 2 × 1 000;
- E1 P05 at 250, as in the contract (A4).

`outputs/cost-model.txt` and `outputs/cost-main-by-stage.json` were regenerated. The table in §3 is revision 1; the revision-2 figures are:

| Part | Runs | Completions | Hours |
|---|---|---|---|
| DEV collect | 54 | 86 550 | 43.6 |
| FINAL collect | 62 | 255 872 | 68.9 |
| Total collect | 116 | 342 422 | 112.5 |

The whole-rental figures are in the draft record §7.

## 11. Revision 3 (reviewer ruling of 2026-12-04, decision (e) "sealed FINAL")

Draft record §6A. Still no FINAL row read and no source file changed.

### 11.1 Conflict check — `outputs/sealed-final-conflicts.md`

- Read-only, by a subagent of this session at `14006f2`. The main session re-read the code gates C1 (`src/paper1/nvidia_commands.py:6908-6931`), C3 (`:7441-7466`) and `open_final_gate` (`analysis/preregistered/campaign_rows.py:73-82`). The other rows are as the subagent read them; the file's header says so.
- Result: the signed records mostly say "before FINAL is opened"; four places need rewording. The pod code blocks (e) today (C1–C5, a new image needed). The analysis-side FINAL guard already has the shape (e) needs, except the O2 deadline check and the 3B-receipt binding.

### 11.2 Pre-FINAL gate rehearsal — `outputs/pre-final-gate-timing.txt`

- On the pilot-2 extract (26 runs, read-only): `measurement_report_v4` 2 s, `diagnostics_v4` 58 s. `coverage_report` on 64 000 synthetic TRAIN rows: 0.02 s (library only; no CLI, no v4 row adapter).
- Projection to DEV (about 4.6× pilot 2): about 5 min of computing; cap 15 min. The outputs went to the session scratchpad and were not kept.

### 11.3 FINAL online CRPS projection (draft §6A.7)

- Arithmetic on the freeze bench of §8, no new run: b3 rows at most 500 per run, E3 40 runs, E5 12, E6 6, so about 29 000 rows; per-row in-pool cost / 8 workers.
- Winner + B0 (`token_linear`): gamma 209 h, lognormal 63 h, weibull 53 h, token_linear 31 h.

### 11.4 Faster CRPS prototype b4 — `crps-b4/`

- Built by a subagent of this session; method, error budget, results, reproduce commands and the SHA-256 of every file are in `crps-b4/README.md`. Synthetic rehearsal rows only (the same generator as `scripts/freeze_bench.py`), M = 1 024, 100 rows per family.
- Speed-up against the current `crps_mixture` (single process): token_linear ≈ 1 000×, lognormal ≈ 1 050×, weibull ≈ 250×, gamma ≈ 970×. Largest absolute differences: 3.5e-13, 3.5e-13, 3.7e-10 and 5.6e-13 s.
- The weibull difference is a bias of the current routine (0.85–3.66 × 10⁻¹⁰ s, always positive; up to 12× its own error estimate), confirmed by a brute-force check on 10 rows (`outputs/weibull_arbiter.json`).
- Checked by the main session with a scratchpad script (not kept here): b4 re-run on 12 rows per family is bit-identical to `outputs/proto_rows.json`; the current routine re-run on row 3 gives the same differences (token_linear 3.46e-13 s, weibull 3.657e-10 s); the largest differences recomputed from the raw row files match `outputs/summary.json`; the file hashes match the table in `crps-b4/README.md`.
- No adoption (Category B). Not verified: see `crps-b4/README.md`.

## 12. File digests (SHA-256, revision 3 additions)

The `crps-b4/` files are listed in `crps-b4/README.md`; only that README is listed here.

```
4f6a1f856f3c878d895278977756a2588802db85f8da6f54a388a74c7671012a  outputs/pre-final-gate-timing.txt
c87a306b0ecc2f7feea4736a2081cb1c0f2c80dce86241ff2803aa260032f3ac  outputs/sealed-final-conflicts.md
a2855320d7be5f998f19b330a81aecc0cb8c39cf87edd2bcc599b2feb237973a  crps-b4/README.md
```

## 13. Revision 3, second commit: Paper B provisions (reviewer addition, 2026-12-04)

Draft record §6A.9 and §6B. No GPU time, no source change, no FINAL row read.

### 13.1 PB1 retention audit — `outputs/pb1-retention-audit.md`

- Read-only, by a subagent of this session at `3fc7548`: the item table, caps and drops, storage arithmetic and gaps G1–G8, each tagged measured / read / inferred.
- The pilot-2 extract (`~/paper1-results/nvidia-campaign-v4-pilot-pilot2/analysis-extract-001/`, read-only) was read for counts, sizes and field names only; no prompt or output text was printed.
- Checked by the main session: the vLLM log cap (`src/paper1/nvidia_runtime.py:2398-2399`), the KV row clock (`src/paper1/nvidia_commands.py:8378`), the `runs/` mirror of every bundle (`src/paper1/nvidia_campaign.py:568-582`, `:1984-1990`), and the 33 admission receipts on the extract (all `flush_status IN_PROGRESS`, `complete false`, `captured_count 0`, `trace_sha256 null`; no non-empty `.confirmed.json`).
- A note on the audit's "figures do not add up": the brief gave 112 runs / about 336 000 completions (the contract count) next to DEV 54 + FINAL 62 runs (which include the 4 S6 runs). 116 runs / 342 422 completions is the count with S6. The audit projected with 342 550; the difference is below 0.1 %.

### 13.2 PB2 storage — `scripts/pb2_storage_estimate.py`, `outputs/pb2-storage-estimate.txt`

- Pilot-2 extract: 19 030 completions, 12 212 067 output tokens (641.7 per completion); median `mean_itl_ms` 14.40.
- Simulated encoding (one chunk per token, gaps = sampled `mean_itl_ms` × lognormal(0, 0.3), int64 deltas + cumulative counts, zlib 6): 6.03 bytes per chunk (16.0 raw). Campaign: 220 M chunks, 1.32 GB compressed (3.52 GB raw).

### 13.3 PB2 client A/B — `scripts/pb2_chunk_timing_bench.py`, `outputs/pb2-chunk-timing-ab.json`

The harness's own client against the T3 fake vLLM server (the step-L1 tool `tests/t3_fake_vllm/client_ceiling.py`), four arms patched at runtime (no source change): `base`; `wrap` (an extra pass-through async generator, the cost of the patching method only); `rec` (per-chunk recording, buffers kept in memory, encoded after the arm); `rec_writer` (as `rec`, plus a writer thread encoding during the run). 3 reps, arm order reversed on odd reps, 15 s closed loops at 1 024 and 32 tokens (k = 16), open-loop doubling sweeps at 1 024 and 32 tokens (7.5 s per step, OK = achieved ≥ 95 % and lag p99 < 50 ms, one retry).

Machine: this Mac (M4, 10 cores), load average 1.4–3.3 at the arm starts.

| Arm | closed 1 024 tok, req/s (3 reps) | mean | closed 32 tok, req/s | open OK 1 024 / 32 | lag p99 @ 16 req/s, 1 024 tok, ms |
|---|---|---|---|---|---|
| base | 243.7, 256.7, 257.6 | 252.7 | 691.8, 554.3, 546.0 | 128 / 256 | 10.9, 10.6, 13.0 |
| wrap | 248.0, 246.0, 253.7 | 249.2 | 566.4, 528.9, 553.9 | 128 / 512, 256, 256 | 13.3, 12.0, 11.9 |
| rec | 237.2, 237.8, 238.6 | 237.9 | 548.1, 555.8, 531.7 | 128 / 512, 256, 256 | 12.9, 12.4, 12.4 |
| rec_writer | 236.0, 234.7, 236.8 | 235.8 | 554.9, 543.9, 527.0 | 128 / 256 | 12.6, 11.1, 13.7 |

- `rec` against `base`: −5.9 % on the closed-loop 1 024-token ceiling, all reps below the lowest base rep. The wrapper alone: −1.4 % (within the spread).
- Open-loop ceilings and dispatch lag at matched rates: within the spread. One 99 ms lag spike in `rec` (rep 2, 64 req/s), whose retry passed. Every arm needed the retry at 256 req/s (1 024 tokens), as base did.
- Run-end encoding of the kept buffers (`rec`): 4.9–5.3 s per about 10.5 M chunks. The writer arm's file: 3.0 bytes per chunk on the fake server's uniform timing (the jittered estimate of §13.2, 6.0, is the one used for storage).
- Under the ruled adoption rule this is a drop (draft §6B.2), with the caveats stated there.
- The scratch work directory (fake-server log, the writer's file) was not kept.

## 14. File digests (SHA-256, revision 3 second commit)

`ruff check` on the two PB2 scripts reports only RUF100 (unused `noqa` directives); left as is so that the hashes match the code that produced the outputs.

```
2bdc61a3918be04fdda0f4da6a55795e5ff39e8e3d8c498a2c2d7d1b6b8b9ca1  scripts/pb2_chunk_timing_bench.py
631c1b7b618221d2f841f12c1bac05970fcd7d357f3ec1f95974e46f23668b2c  scripts/pb2_storage_estimate.py
34968ecb14fc026b72733824c66a0394ab64a7e49efbcf1a0252f716ce847871  outputs/pb1-retention-audit.md
874ffc36e42e3123677e59a073a920c03c74ab4b7cf79dc227a67b513746247a  outputs/pb2-chunk-timing-ab.json
685322d5fafe34febf0043b29a22b1e2ea2d95d501cbffd3032d6a2c590049f9  outputs/pb2-storage-estimate.txt
```

## 15. Revision 3, third commit: rolling balance rule (draft §6C)

- `outputs/runpod-balance-autopay-check.md`: read-only Runpod reads of 2026-12-04 (balance 35.52 USD, prepaid; auto-pay and low-balance notification exist; at 0 USD a pod without a network volume is terminated with its data). No setting was changed.
- The floor-margin check of draft §6C point 4 uses the per-stage run counts and seconds of `outputs/cost-main-by-stage.json` (longest planned runs about 2.4–2.5 h).

```
3fe848b5a2edbf387c83624e3765812cea8d492550fab054a12b18cd3f297a86  outputs/runpod-balance-autopay-check.md
```

## 16. Revision 4 (reviewer ruling on revision 3): evidence

Draft record §6D; b4 record `docs/decisions/2026-12-04-paper1-crps-b4-record.md`. No source change, no GPU, no FINAL row read.

- **`g3-receipt/`** (item 5): G3 root cause found by test. vLLM 0.25.0's timeout-0 force kill of EngineCore prevents `collector.close()`. The real collector, stopped by an emulated API server, reproduces the pilot receipts in 10 of 10 runs; a clean close gives `COMPLETE` in 20 of 20. The main session re-checked the pilot-2 vLLM logs: 75 of 76 contain `mode=abort timeout=0s` and `force killing remaining processes count=1`; teardown starts and nothing follows. File digests are inside `g3-receipt/README.md`.
- **`outputs/final-stat-leak-check.md`** (item 2b): `collect` prints nothing per run; `status`, `verify`, `export` and `verify-copy` print state and counts only. One leak: the error tail of `c11-error.sh`. The main session re-read `status` and the script.
- **`outputs/safety-copy-design.md`** (item 7): per-run spool written by collect (M1), cost and size. The main session re-read the export refusal (`nvidia_campaign.py:2655-2690`). Mac free space was 86 GiB on 2026-12-04 (`df`); the 56 GiB in the design file is the C12 reading of pilot 2.
- **`crps-b4/VALIDATION-R4.md`, `crps-b4/*_r4.py`, `crps-b4/outputs-r4/`** (item 4): brute force on all four families; an exact closed-form check; determinism; the round-off term; coverage; small shapes. The main session re-ran `closed_form_arbiter_r4.py`: its output is identical to the stored JSON, including +2.1e-8 s at weibull k = 1.2. Digests of the new b4 files are inside `VALIDATION-R4.md`; the original b4 files are unchanged.

```
0efefb4a5960d232b95d311030f13f451df94d9a2c29b78ddefa8b01ed73a71c  g3-receipt/README.md
e4bf7353e3ebebde77aa3c107d8f678fdb43a715a6fdd3cced588bfad22e56fd  outputs/final-stat-leak-check.md
85d83d324f2a36a56760839f9d820e774a7224142b898aab9aafe12340e3af51  outputs/safety-copy-design.md
fee163d5447ad7ebc94cd36d750347041439acd35fdf9805ab441dd3623c7534  crps-b4/VALIDATION-R4.md
```

## 17. b4 pre-signature checks (reviewer's closing ruling, §6D.12 item 6)

- **`crps-b4/VALIDATION-R5.md`, `crps-b4/*_r5.py`, `crps-b4/outputs-r5/`** (a subagent of this session):
  - the v4-contract timing of all 13 variants for selection and FINAL;
  - shapes down to the fit clamps;
  - the gamma large-y fix;
  - fallback counts (0 of 2 020);
  - the family list and the 3B question, from code.
- File digests of the new b4 files are inside `VALIDATION-R5.md`. The earlier b4 files are unchanged.
- The main session re-checked:
  - the freeze and FINAL hours from the raw timing files (98.5 h, 357.6 h, 237.0 h);
  - the family-list code lines and DR-2 `:144-150`;
  - DR-4 `:41-42` (3B seeds to TRAIN);
  - the fallback counts in `outputs-r5/summary_r5.json`.

```
d3dd4192633b046acd230508dd760c4235e5f299d6749b8f7ef4aa4bfa0c2c16  crps-b4/VALIDATION-R5.md
```
