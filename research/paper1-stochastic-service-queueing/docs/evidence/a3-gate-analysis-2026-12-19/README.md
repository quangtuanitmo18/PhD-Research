# Gate A3 = STOP on WP: analysis for the researcher's record (reviewer round 38 item 4), 2026-12-19

Synthetic rehearsal evidence only. All inputs are S11 outputs on synthetic worlds and the planning harness output. No chain
was run, no FINAL data of any real campaign was read, no source, gate, threshold or test was changed. This bundle feeds the
DRAFT record `docs/decisions/2026-12-19-paper1-a3-gate-stop-record.md` (records branch `feature/paper1-v4-run-limits`).

## 0. Verdict

- Gate A3 stays **STOP** as signed (32 of 74 ratios > 1.5). Nothing here re-reads the gate.
- (a) The reviewer's 14 medians are reproduced exactly (§1).
- (b) M3-oracle: verified from the planning code that its planned half-width is a deterministic replay with no service-time
  randomness and no fitted kernel; the chain's M3-oracle uses the fitted kernel with random draws. **Not comparable** (§2).
- (c) On WP, **no M3-online verdict and no H1/H2 result would change** if the chain's intervals had the planned half-width.
  The single cell where a wider-than-planned half-width turned a decisive verdict into INCONCLUSIVE is **M3-oracle p99 at
  0.92** (ratio 11.9). M3-online's departures from the planning expectation come from its mean error (bias of −0.09 to
  −0.36), not from the width (§3).
- (d) With the planning SD itself estimated from 16 seeds, P(ratio > 1.5 | true ratio 1) is 0.10 at n = 6 and 0.09 at n = 8;
  about 2.4 of the 24 L1 rows are expected above 1.5 by chance, and P(≥ 4) = 0.20. **The 4 L1 rows are consistent with
  noise; the 10 M3-online rows are not** (P(≥ 10) ≈ 4 × 10⁻⁵ under the same null) (§4).
- (e) Option (ii) (more seeds so that chain half-width ≤ 1.5 × planned) costs about **28.9 GPU-h / 63 USD** (M3-online rows
  only) to **39.3 GPU-h / 86 USD** (L1 + M3-online + H2), at 2.19 USD/h, E3 collect time only (§5).

## 1. Inputs, script, reproduce

| File | SHA-256 |
|---|---|
| `a3_analysis.py` (this bundle) | `6fe6f9c04e650317d086c2d2bd68cc800e033cf6f7b381984c2bf23655e0d014` |
| `outputs/a3-analysis.json` (this bundle) | `13e86bff7553dd885e26a343871125484c5dc9e43ad5c8bc8f484a8384ed0c52` |
| `../s11-frozen-chain-2026-12/outputs/WP/compare.json` (input, `a3.rows`) | `ecb8f2e348fd2c108fbaef27adfc387a31d6ae302344cf9da9118ea3d59264b0` |
| `../s11-frozen-chain-2026-12/outputs/WP/chain/evaluate/final-evaluation-v4.json` (input) | `22cb57e026f4d03cbcceb1d39d8166ea2c62a965d9acba133517598fa20efa00` |
| `../sample-size-planning-2026-12-04/outputs/s11-planning-full.json` (input; equals the pin in that README §6) | `c46fa4a40dac5343b8b41919539f618ea235f0b491ab5b8411388c6a57bb8a02` |

```
cd research/paper1-stochastic-service-queueing
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -I -B docs/evidence/a3-gate-analysis-2026-12-19/a3_analysis.py . docs/evidence/a3-gate-analysis-2026-12-19/outputs/a3-analysis.json
```

Run on 2026-12-19 at `d7b8847` (code branch), Python 3.12 of the main checkout's `.venv`; two runs gave the same output hash
(the Monte Carlo check uses a fixed seed). The script imports only constants and `student_t_quantile` from
`analysis/main/uncertainty.py`. `ruff check` passes.

**Gate definition used.** `analysis/rehearsal/s11_v4.py:58-61` (`A3_RATIO` 1.5; `SIGNED_E3_N`; `EIGHT_SEED_LOADS` 0.85, 0.92)
and `:167-199` (`a3_compare`): ratio = (chain CI half-width) / (planning `hw8` at 0.85, 0.92, else `hw6`) of the same cell
`"<load>:<signed n>"`; H2 uses the paired-difference interval; STOP iff any ratio > 1.5. The rule is the signed sample-size
record `docs/decisions/2026-12-04-paper1-main-sample-size-draft.md:47` (records branch).

## 2. Table (a): the 74 rows by model × metric

Quartiles: `statistics.quantiles(method="inclusive")` (linear interpolation). Ratio per load in the last column.

| Model | Metric | Rows | Median | Q1 | Q3 | Max | > 1.5 | Ratio by load (0.20 / 0.40 / 0.60 / 0.75 / 0.85 / 0.92) |
|---|---|---|---|---|---|---|---|---|
| L1 | deadline (P_d0) | 6 | **0.98** | 0.69 | 1.42 | 1.55 | 1 | 1.50 / 1.55 / 0.66 / 1.18 / 0.78 / 0.59 |
| L1 | mean | 6 | **0.81** | 0.72 | 0.91 | 2.12 | 1 | 0.62 / 2.12 / 0.86 / 0.76 / 0.92 / 0.71 |
| L1 | p95 | 6 | **1.12** | 0.92 | 1.41 | 1.52 | 1 | 1.03 / 0.72 / 0.89 / 1.47 / 1.21 / 1.52 |
| L1 | p99 | 6 | **1.13** | 0.78 | 1.31 | 2.00 | 1 | 0.44 / 0.98 / 0.72 / 1.29 / 2.00 / 1.31 |
| M3-online | deadline | 6 | **1.39** | 0.90 | 1.90 | 2.03 | 3 | 1.98 / 2.03 / 0.82 / 1.14 / 0.76 / 1.65 |
| M3-online | mean | 6 | **1.17** | 1.05 | 1.61 | 2.08 | 2 | 1.08 / 1.72 / 0.91 / 1.27 / 1.04 / 2.08 |
| M3-online | p95 | 6 | **1.47** | 1.16 | 1.93 | 2.18 | 3 | 1.09 / 1.08 / 1.37 / 2.06 / 1.57 / 2.18 |
| M3-online | p99 | 6 | **1.43** | 1.37 | 1.51 | 1.68 | 2 | 1.43 / 1.68 / 0.99 / 1.43 / 1.35 / 1.53 |
| M3-oracle | deadline | 6 | **1.41** | 0.99 | 1.94 | 6.43 | 3 | 1.54 / 2.07 / 0.90 / 1.27 / 0.88 / 6.43 |
| M3-oracle | mean | 6 | **3.51** | 3.08 | 3.94 | 26.78 | 6 | 3.01 / 3.29 / 3.72 / 2.90 / 4.01 / 26.78 |
| M3-oracle | p95 | 6 | **1.49** | 0.76 | 4.80 | 25.78 | 3 | 0.58 / 0.69 / 0.97 / 2.01 / 5.72 / 25.78 |
| M3-oracle | p99 | 6 | **2.25** | 1.80 | 7.07 | 11.93 | 5 | 1.05 / 2.56 / 1.76 / 1.94 / 8.58 / 11.93 |
| H2 | p99 (Δ) | 2 | 1.20 | — | — | 1.51 | 1 | — / — / — / — / **0.88** / **1.51** |

By model: L1 24 rows, median 0.95, 4 > 1.5; M3-online 24, median 1.40, 10 > 1.5; M3-oracle 24, median 2.32, 17 > 1.5;
H2 2, 1 > 1.5. Total 32 of 74. **All 14 reviewer medians match** (L1 0.98 / 0.81 / 1.12 / 1.13; M3-online 1.39 / 1.17 /
1.47 / 1.43; M3-oracle 1.41 / 3.51 / 1.49 / 2.25; H2 0.88 and 1.51). The 24 L1-const keys are `not_gated` (no planning
counterpart).

## 3. Item (b): M3-oracle

**Verbatim, planning README** (`docs/evidence/sample-size-planning-2026-12-04/README.md`):
- line 23: "M3-online and M3-oracle, as a K = 16 slot FCFS simulation with service fixed at admission, S = work × tpot(C_adm)."
- line 27: "They are **not** the output of the frozen FINAL chain, and they do not test the chain."
- line 248: "M3 in production is fitted, not the correct-by-construction kernel used here."

**Verified from the planning code** (`docs/evidence/sample-size-planning-2026-12-04/scripts/s11_planning.py`, SHA-256
`28f8c64f…` as pinned in that README §6):
- `:174-176`: the world is run on the seed's schedule `arr` and requests `reqs` (realised N and input mark).
- `:178`: `arr_m = arr` (schedule held fixed).
- `:193-195`: M3-oracle = `works_o = [nt + PREFILL_TOK[m] for m, nt in reqs]` (the world's own realised N), then **one**
  `m3_run(arr_m, works_o, sp)`; no replication, no random number.
- `:126-153` (`m3_run`): service is deterministic, `works[i] * tpot(c) / speed` (`:140`, `:152`).
- `:198`: the error uses that single deterministic run (`errors(meas, orc)`), unlike L1 and M3-online (`mean_pred` over R = 40).
- So the planning M3-oracle differs from the world only by processor sharing against service fixed at admission (per-request
  W correlation 0.992–0.998, README line 200). Its seed-to-seed spread contains no service-kernel randomness and no fit
  error, which is why `hw8` is 0.0013 (mean) to 0.0054 (p99) at 0.92.

**The chain's M3-oracle** (`analysis/main/pipeline_v4.py:2848-2877`): the fitted, frozen `*_rho` kernel at the run's load
(`CachedServiceSampler(svc, …, rho_target=…)`, `:2848`), called as `smp.oracle(att, c_adm, q_adm, rng, n_real)` (`:2860`)
with random draws, through `simulate_scenario_state` (`:2877`). Its per-seed error includes the kernel's fit error and its
service-time randomness.

**Conclusion: not comparable.** The planning M3-oracle half-width is not an estimate of the chain M3-oracle's half-width; the
17 M3-oracle STOP rows compare different quantities. This is verified for M3-oracle only. M3-online in the planning harness
also uses the deterministic `work × tpot(C_adm)` service with a correct length model (`:189-192`), so its planned half-width
also omits the fitted-kernel component; that is **inferred**, not tested, and it makes the M3-online ratios a mix of a
precision shortfall and a different estimand.

## 4. Item (c): consequences for the verdicts on WP

Source: `final-evaluation-v4.json` `rq2_cells` (E3 only; the E6:0.75 cells carry no verdict).

**Counts PASS / FAIL / INCONCLUSIVE by model and load** (4 metrics each: mean, p95, p99, P_d0):

| Model | 0.20 | 0.40 | 0.60 | 0.75 | 0.85 | 0.92 | Total |
|---|---|---|---|---|---|---|---|
| L1 | 1 / 1 / 2 | 1 / 1 / 2 | 1 / 1 / 2 | 1 / 3 / 0 | 1 / 3 / 0 | 0 / 3 / 1 | 5 / 12 / 7 |
| L1-const | 0 / 1 / 3 | 0 / 3 / 1 | 1 / 3 / 0 | 0 / 3 / 1 | 0 / 4 / 0 | 0 / 2 / 2 | 1 / 16 / 7 |
| M3-online | 3 / 0 / 1 | 3 / 0 / 1 | 4 / 0 / 0 | 4 / 0 / 0 | 1 / 2 / 1 | 0 / 4 / 0 | 15 / 6 / 3 |
| M3-oracle | 4 / 0 / 0 | 3 / 0 / 1 | 4 / 0 / 0 | 4 / 0 / 0 | 4 / 0 / 0 | 0 / 1 / 3 | 19 / 1 / 4 |

L1's INCONCLUSIVE at 0.20–0.60 are p95/p99 with `MC_ERROR_NOT_NEGLIGIBLE` and an interval wholly outside the tolerance (L1's
bias is about +0.9 on p95, +1.8 on p99).

**Claims (WP):**
- **H1 HOLDS**: L1 mean PASS at 0.20, 0.40, 0.60, 0.75; L1 p99 at 0.92 FAIL (e_bar +0.68, CI [0.43, 0.94]).
- **H2 HOLDS**: Δ at 0.85 CI [0.031, 0.108]; at 0.92 [0.102, 0.235]. With the planned half-width (0.044 at both loads) the
  intervals would be [0.026, 0.113] and [0.125, 0.212]: still above 0, so H2 is unchanged.
- **H4 HOLDS**: Δ below 0 at all 4 loads 0.20–0.75 (CIs from [−0.317, −0.294] to [−0.095, −0.086]). Not gated: L1-const has
  no planning half-width.
- **RQ3 REPORTED** (descriptive, no hypothesis).
- G5 FAIL (diagnostic), so no M3 region is labelled adequate (record 2 of 2026-12-07 §1.3).

**Did a wider-than-planned half-width change a verdict?** Counterfactual per gated cell: the chain's own e_bar with the
planned half-width, classified by the frozen rule (`classify_interval`, `uncertainty.py:969-1021`), the MC-error flag
recomputed against the planned half-width (`mc_error_fraction` of the default policy), other flags kept. Five cells differ:

| Cell | Ratio | Chain verdict (flags) | With planned hw | Reading |
|---|---|---|---|---|
| **0.92 M3-oracle p99** | 11.93 | INCONCLUSIVE (straddles; e_bar −0.194, hw 0.064) | PASS | the only cell where the wider half-width blocked a decisive verdict; M3-oracle is not comparable (§3) |
| 0.20 L1 P_d0 | 1.50 | FAIL | INCONCLUSIVE (`MC_ERROR_NOT_NEGLIGIBLE`) | narrower hw would trip the MC rule; not a width loss |
| 0.20 M3-oracle mean | 3.01 | PASS | INCONCLUSIVE (`MC_ERROR_NOT_NEGLIGIBLE`) | same |
| 0.92 L1 P_d0 | 0.59 | FAIL | INCONCLUSIVE | the chain's hw is narrower than planned |
| 0.92 L1 mean | 0.71 | INCONCLUSIVE (MC flag) | FAIL | the chain's hw is narrower than planned |

**No M3-online cell changes.** Against the planning *expectation* (planning world mean error ± planned half-width) the chain
differs in 19 cells; for M3-online these are 0.20 mean, 0.40 P_d0 (INCONCLUSIVE) and 0.85 mean, P_d0, p99 and all four 0.92
metrics (FAIL or INCONCLUSIVE), where the planning world expected PASS. In every one of them the verdict is the same with the
planned half-width: they come from the chain's mean error (−0.118 at 0.85 mean; −0.246 / −0.329 / −0.363 for mean / p95 /
p99 at 0.92), which the planning world (a correct-by-construction M3) does not have. The L1 differences at 0.20–0.60 (FAIL
expected, INCONCLUSIVE found) come from the MC-error flag, not from the width.

## 5. Item (d): spread of the half-width ratio when the true ratio is 1

Both sides use the t interval: the chain `e_bar ± t_{0.975, q−1} · s / √q` (`analysis/main/uncertainty.py:1120-1160`,
`per_seed_t_interval`), the planning `T975[s−1] · SD / √s` with `T975 = {5: 2.5706, 7: 2.3646}` (`s11_planning.py:204-208`),
for the same s = q = 6 or 8 (checked: the t factors agree to 10⁻⁵). So

    ratio = [t_{n−1} · S_n / √n] / [t_{n−1} · SD_plan / √n] = S_n / SD_plan.

Assumptions: per-seed errors normal and independent; true per-seed SD equal in the chain and the planning world (the null).

- **Variant A** (planning SD taken as exact σ): ratio² ~ χ²_{n−1} / (n−1).
- **Variant B** (planning SD estimated from its 16 simulated seeds, `simulated_seeds_per_config` 16, independent of the
  chain): ratio² ~ F(n−1, 15). This is the right null for the A3 ratio as computed.

| n | Variant | 2.5 % | median | 97.5 % | P(ratio > 1.5) | P(ratio > 2.0) |
|---|---|---|---|---|---|---|
| 6 | A | 0.41 | 0.93 | 1.60 | 0.047 | 0.001 |
| 6 | **B** | 0.39 | 0.95 | **1.89** | **0.103** | 0.017 |
| 8 | A | 0.49 | 0.95 | 1.51 | 0.028 | 0.0002 |
| 8 | **B** | 0.47 | 0.97 | **1.81** | **0.089** | 0.012 |

Exact values from the regularised incomplete beta/gamma functions; Monte Carlo check of variant B (200 000 draws): 0.104 and
0.090.

Reading the 24-row blocks (16 rows at n = 6, 8 at n = 8; rows treated as independent, which they are not: the metrics of one
load share seeds, so the true spread of the count is wider than this):
- Expected rows > 1.5 under the null: 1.0 (A), **2.4 (B)**.
- P(≥ 4 rows > 1.5): 0.015 (A), **0.20 (B)**. The 4 L1 rows (0.40 mean 2.12, 0.40 P_d0 1.55, 0.85 p99 2.00, 0.92 p95 1.52)
  are consistent with the noise of two estimated SDs. Two of them (2.12 at n = 6, 2.00 at n = 8) are at or above the 98.3 % and 98.8 % points of B.
- P(≥ 10): 1.2 × 10⁻⁸ (A), 4.4 × 10⁻⁵ (B). The 10 M3-online rows are not noise under this null: a real difference in spread
  (or estimand, §3) is indicated.
- P(≥ 17): 10⁻¹² or smaller. Same for M3-oracle, which is not comparable anyway.

## 6. Item (e) arithmetic: cost of option (ii)

Rule assumed: per load, enough seeds s′ that the chain half-width falls to ≤ 1.5 × the planned half-width at the largest
gated ratio r of that load, holding the chain's per-seed SD at its WP value:
r · k(s′) / k(s₀) ≤ 1.5 with k(s) = t_{0.975, s−1} / √s. Run time from `sample-size-planning-2026-12-04/scripts/cost_model.py`
`open_run` (λ̂_cap 7B 1.5254 rps, 100 warm-up, 1.1 attempts per completion, overhead 0), at the signed n per run, 2.19 USD/h
(pre-authorization record §3.2). M3-oracle excluded (r = 26.8 would need hundreds of seeds; not comparable, §3).

| Load (signed seeds × n) | Max r, M3-online only | Seeds needed | Max r, L1 + M3-online + H2 | Seeds needed |
|---|---|---|---|---|
| 0.20 (6 × 1 000) | 1.98 | 9 (+3, 3.3 h) | 1.98 | 9 (+3, 3.3 h) |
| 0.40 (6 × 1 000) | 2.03 | 9 (+3, 1.7 h) | 2.12 | 10 (+4, 2.2 h) |
| 0.60 (6 × 1 000) | 1.37 | 6 (0) | 1.37 | 6 (0) |
| 0.75 (6 × 5 000) | 2.06 | 10 (+4, 5.5 h) | 2.06 | 10 (+4, 5.5 h) |
| 0.85 (8 × 10 333) | 1.57 | 9 (+1, 2.5 h) | 2.00 | 13 (+5, 12.3 h) |
| 0.92 (8 × 10 333) | 2.18 | 15 (+7, 16.0 h) | 2.18 | 15 (+7, 16.0 h) |
| **Total** | | **+18 runs, 28.9 h, 63.2 USD** | | **+23 runs, 39.3 h, 86.1 USD** |

Not in these figures: the E3 completion total would rise from 213 328 to about 322 000 (M3-online only) or 364 000 (with L1),
above the signed E3 ceiling of 220 000 (sample-size record `:38`); new FINAL seeds and assets, configs, cap table and balance
schedule; a sample-size amendment (Category B) and its review; an S11 re-run on the frozen chain (about 11 h of Mac CPU,
s11 README §5). The rule assumes the synthetic WP world's per-seed SD transfers to real data, which is not known.

## 7. Not verified

- Whether the real campaign's per-seed SD resembles WP's or the planning world's (synthetic only).
- That M3-online's planned half-width omits a fitted-kernel component of the size observed (inferred from the code, §3).
- Row independence in §5 (rows share seeds within a load).
- No test suite was run (no code under `analysis/`, `src/` or `tests/` changed).
