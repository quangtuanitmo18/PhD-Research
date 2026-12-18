# S11 on the frozen chain (Plan D Task 16, reviewer round 37 items 2(a), 3, 4), 2026-12-18

Synthetic rehearsal evidence only (`data_label = "synthetic rehearsal"`). It is not NVIDIA, MLX or main-campaign evidence. No GPU or billable action was taken. No FINAL-split data of any real campaign was read; the FINAL trees used here are synthetic world trees written by `v4_tree`.

## 1. Verdict

| Item | Result |
|---|---|
| Analysis code hash (all four runs and the comparison) | `178c6d01f6947633025bd74ce10beea50ba01d15de2a26ae7bbd57bc12ba491c`, equal to every `source_inventory_sha256` in the outputs (W1 1 value, W2/W3/WP 2 values each) |
| W1 (BIRTH_DEATH, gates, reference design) | **Does not meet the round-37 conditions.** H1 key cell (L1, p99, 0.92) = INCONCLUSIVE, fixture PASS. One H4 cell (L1-const, mean, 0.60) = INCONCLUSIVE, fixture FAIL. 48 M3 cells NOT_COMPARABLE_NO_ELIGIBLE_KERNEL. |
| W2 (FROZEN, reference design) | `compare_reference` accepted = False: 21 mismatches (7 flag-only), H4 8/8 equal, H1 key cell INCONCLUSIVE (flag-only) |
| W3 (DYNAMIC, reference design) | `compare_reference` accepted = False: 33 mismatches (13 flag-only), H4 8/8 equal, H1 key cell INCONCLUSIVE, fixture FAIL. `mu_check` PASS |
| WP (signed design), gate A3 | **STOP**: 32 of 74 gated half-width ratios > 1.5 (max 26.8, M3-oracle mean at 0.92); 24 L1-const keys not gated |
| Two planning probabilities (stop line 0.8) | P(at least one eligible kernel) = 1.00, P(all TSV gates pass incl. c support to 16) = 1.00, Wilson 95 % [0.969, 1] for both: above the stop line |
| G5 (diagnostic only) | W2 FAIL, W3 FAIL, WP FAIL, W1 NOT_EVALUATED (no eligible kernel) |
| b4 fallback counts | 0 in every family, every selection and FINAL report; `flagged` false (W1: no families, no kernel) |
| WP wall time | 39 710 s = 11.03 h, under the 12 h cap; G5 = 30 304 s = 8.42 h of it |

No world, tolerance, threshold, estimator or test value was changed to obtain these results.

## 2. Code, commit, files

- Runs started 2026-12-18 12:49:31 MSK on commit `e23b37e835abadf9b11f63ff348dadecb13f514e` (branch `feature/paper1-main-campaign-code`), worktree `.worktrees/paper1-main-campaign-code`. `git diff e23b37e HEAD -- analysis src configs environment` is empty at the bundle commit; the hash recomputed at the end is still `178c6d01…`.
- Hash command: `python -I -B -c "import sys; sys.path[:0]=['.','src']; from analysis.main.pipeline_v4 import analysis_code_hash; print(analysis_code_hash())"` (cwd = `research/paper1-stochastic-service-queueing`). It covers `REQUIRED_ANALYSIS_SOURCE_FILES` (`analysis/main/service_model.py:83`, 39 files) plus `uv.lock`. Hash history and earlier pins: `docs/evidence/task16-hash-s11-2026-12-18/`.
- No file in `REQUIRED_ANALYSIS_SOURCE_FILES`, `src/` or the release `environment/nvidia/release.json` (`67d562f3…`) was edited.
- Python 3.12 (`research/paper1-stochastic-service-queueing/.venv/bin/python` of the main checkout). `HOME` was a scratch directory, so every `~/paper1-results/rehearsal/…` path the chain writes lives in scratch; the real `~/paper1-results` was not touched.

### Tools (round 37 item 3)

| File | SHA-256 | Role |
|---|---|---|
| `tools/s11_world_run.py` | `71df764bb75a48d64ed47d47704e53b2eb2be9ac6248b4db1ebb0ac1904e47ff` | Driver. Builds the world with `worlds_v4.make_reference_worlds()` / `worlds_v4.make_wp(repo)` and calls `s11_v4.run_world(world, root, design=…, wp5=…)`. It wraps existing functions (fit_dev_v4, freeze_v4, g5_report_from_campaign_v4, g5_selection_report_v4, evaluate_selection_adequacy, _online_coverage_quantiles, simulate_scenario_state, score_final_v4, score_e5_v4, …) with a timer only (call count, seconds, BEGIN/END lines, a 300 s heartbeat). It changes no argument or return value. This file was last modified at 12:49:19, before the launch. |
| `tools/s11_compare.py` | `4f46642a0b776beae825d9183c618e6a4c22866f6c681e4fb65bee1c896babef` | Comparison. Calls `s11_v4.compare_reference`, `s11_v4.mu_check`, `s11_v4.a3_compare` and `pipeline_v4.analysis_code_hash`. Additions are descriptive only and leave the comparator's status untouched: (a) W1 M3 cells with no chain value relabelled `NOT_COMPARABLE_NO_ELIGIBLE_KERNEL` (round 37 item 2(a)); (b) the chain's own interval flags and the geometric label (PASS/FAIL/INCONCLUSIVE from `INTERVAL_WITHIN/OUTSIDE/STRADDLES_THRESHOLD`) attached to each cell; a mismatch whose geometric label equals the fixture is `FLAG_ONLY`, else `GEOMETRIC`. |
| `tools/run_all.sh` | `415e53fcd4b2fe15e591a76a98bc468289fc7ce0ee9348b58d1fc940cc012f6e` | Launches the four runs in parallel with the fake HOME. |

Commands (cwd = `research/paper1-stochastic-service-queueing`, `HOME=<scratch>/home`, `PYTHONDONTWRITEBYTECODE=1`):

```
WP5_MODE=gates python -I -B tools/s11_world_run.py . W1 reference w1-reference-gates <log>
python -I -B tools/s11_world_run.py . W2 reference w2-reference <log>
python -I -B tools/s11_world_run.py . W3 reference w3-reference <log>
python -I -B tools/s11_world_run.py . WP signed   wp-signed <log>
python -I -B tools/s11_compare.py . <label>.run.json W1|W2|W3
python -I -B tools/s11_compare.py . wp-signed.run.json WP docs/evidence/sample-size-planning-2026-12-04/outputs/s11-planning-full.json
```

Seeds and sizes:
- Reference design (`s11_v4.design_sizes("reference")`): CL-MIX1:K01 2 000, CL-MIX1 1 000, OPEN-DEV 2 000, E3 2 000 per run, other stages the config's. E3 seeds overridden to (11, 29, 47, 1001, 1002, 1003) by `design_seeds("reference")`; the 0.85/0.92 cells keep 8 seeds.
- Signed design: `{"*": None}`, the signed configs' sizes and seeds, no override.
- World seeds: those built into `worlds_v4` (`moment_sample` 400 000).
- Planning probabilities: `python -B -m analysis.rehearsal.s11_v4 planning --repo-dir . --replications 30 --start s --out …` for s = 0, 30, 60, 90, then `merge`. These were run on 2026-12-18 at `bdacd38`, same analysis hash; they were not re-run at `e23b37e`. `outputs/planning/s11-planning-probabilities.json` sha `f16b1d1a…`.

## 3. World acceptance per cell

The full per-cell tables are in `outputs/<W>/compare.json` (`compare_reference.cells`, each with `reference`, `got`, `status`, `chain_flags`, `chain_ci95`, `mismatch_kind`).

### Cause shared by the key-cell mismatches

The frozen chain raises `INSUFFICIENT_COMPLETIONS` on p99 when any run has fewer completions than the signed B1 floor (`evaluation_v4.p99_completion_floor`, `V4_CAMPAIGN_CONTRACT`): 5 000 at E3 0.75 and 10 000 at E3 0.92. The reference design has 2 000 per E3 run. So every p99 cell at 0.75 and 0.92 becomes INCONCLUSIVE whatever its interval, and **at the reference design the H1 key cell cannot be PASS by construction**. The signed design (10 333 per run at 0.92) clears the floor. Whether to accept the geometric label at the reference design, or to rerun the H1 check at E3 ≥ 10 000 per run, is for the reviewer; nothing was changed here.

### W1 (BIRTH_DEATH), `wp5="gates"`, 602 s

- **No eligible kernel.** `mean_preservation` band [0.97, 1.03]; status NOT_QUALIFIED; `kernel_status` NOT_MEAN_PRESERVING_AFTER_SMEARING for all six families.
  - gamma: 0.992 [0.952; 1.032]; gamma_rho: 0.989 [0.955; 1.022]; weibull: 0.992 [0.952; 1.032]; weibull_rho: 0.989 [0.955; 1.022].
  - lognormal: 1.263 [1.211; 1.315] before smearing, 0.991 [0.950; 1.031] after; lognormal_rho: 0.990 [0.958; 1.021] after.
  - Drift with load (gamma, per SELECTION run): about 1.04–1.06 at 0.40, 0.95–1.02 at 0.75, 0.93–0.94 at 0.92.
- **M3 cells: 48 `NOT_COMPARABLE_NO_ELIGIBLE_KERNEL`** (M3-oracle and M3-online × mean/p95/p99/P_d0 × 6 loads). The fixture has all 48. It says:
  - FAIL at every load for mean/p95/p99. e_bar mean ranges from +0.37 at 0.20 to +27.1 at 0.92; p99 from +1.57 to +13.3.
  - P_d0 is INCONCLUSIVE at 0.20–0.60 (about −0.05) and FAIL at 0.75–0.92 (−0.21 to −0.73).
  - So in the reference numerics a birth-death world rejects M3 everywhere, consistent with "no eligible kernel" in the chain.
- The fixture also has 24 `L1(mu true)` cells (all PASS). The chain does not produce this model, so they are not compared.
- L1 / L1-const: 33 EQUAL, 15 MISMATCH (4 FLAG_ONLY, 11 GEOMETRIC).
  - **H1 key cell (L1, p99, 0.92)** is INCONCLUSIVE against fixture PASS (FLAG_ONLY). Its CI is [−0.196, −0.026], inside ±0.20, with flags `INSUFFICIENT_COMPLETIONS`, `INTERVAL_WITHIN_THRESHOLD`.
  - **H4**: 7 of 8 equal. **L1-const mean 0.60** is INCONCLUSIVE against fixture FAIL. e = 0.139 with CI [0.089, 0.188], which straddles 0.10; the fixture has e_bar 0.152. Not near threshold by the comparator's MC-SE rule.
  - The GEOMETRIC mismatches sit at 0.60–0.92. At 0.92 the chain's errors are 0.08–0.18 lower than the fixture's for both L1 and L1-const: for L1 mean, −0.200 (FAIL) against −0.023.
- `mu_check` FAIL at c = 4 (−3.02 %, 1.8 SE; a CL level, so the < 3 % rule binds) and c = 16 (+3.89 %, 2.6 SE; CL level). SE = `used × rel_se` from `mu_hat.estimate.levels[]` of the 7B DEV fit; that SE definition is this tool's assumption. The fixture's own μ̂(16) is 4.899, against a true 4.797 and the chain's 4.979.

### W2 (FROZEN), 10 855 s

- Kernel eligible (winner gamma_rho). 74 EQUAL, 1 NEAR_THRESHOLD_ACCEPTED, 21 MISMATCH (7 FLAG_ONLY, 14 GEOMETRIC).
- H4: 8 of 8 equal. H1 key cell is INCONCLUSIVE against fixture PASS (FLAG_ONLY; CI [0.021, 0.193] inside ±0.20).
- Geometric mismatches are mostly M3-online at 0.75–0.92 (mean e about −0.09 to −0.31, straddling) and L1-const p95/p99. `mu_check` is not applied to W2 (s11_v4 applies it to W1 and W3).

### W3 (DYNAMIC), 6 485 s

- Kernel eligible (winner weibull_rho). 63 EQUAL, 33 MISMATCH (13 FLAG_ONLY — `MC_ERROR_NOT_NEGLIGIBLE` at 0.20/0.40, `INSUFFICIENT_COMPLETIONS` at 0.75/0.92 — and 20 GEOMETRIC).
- H4: 8 of 8 equal. H1 key cell is INCONCLUSIVE (CI [−0.035, 0.316], straddles) against fixture FAIL.
- Up to 0.85 the chain's mean errors match the fixture closely (within about 0.05). At 0.92 every model is lower than the fixture by 0.03–0.16: L1 mean −0.089 against +0.063, M3-oracle mean −0.201 against −0.099.
- `mu_check` PASS.

### Pattern (inferred, not tested)

In W1 and W3 the high-load shift has the same sign and similar size for L1, L1-const and M3-oracle. Those models use different service inputs, so the shift is more likely on the measured-reference side than in any one model. Candidate causes are the E3 run length (2 000 requests at 0.92) or the seed set ({11, 29, 47, 83, 89, 97, 103, 107} at 0.85/0.92) against the fixture's 200-replication numerics. μ̂ bias alone would not move M3-oracle. Not verified.

## 4. Gate A3 (WP, signed design)

`s11_v4.a3_compare` against `docs/evidence/sample-size-planning-2026-12-04/outputs/s11-planning-full.json`: hw8 at 0.85/0.92, hw6 elsewhere; STOP iff any ratio > 1.5. **Status: STOP**, 32 of 74 rows. Per model:

| Model | rows | ratio > 1.5 | max ratio |
|---|---|---|---|
| L1 | 24 | 4 (0.40 mean 2.12, 0.40 deadline 1.55, 0.85 p99 2.00, 0.92 p95 1.52) | 2.12 |
| M3-online | 24 | 10 | 2.18 (0.92 p95) |
| M3-oracle | 24 | 17 | 26.8 (0.92 mean) |
| H2 p99 | 2 | 1 (0.92: 1.51; 0.85: 0.88) | 1.51 |

`not_gated`: 24 L1-const keys (no planning counterpart). Every row is in `outputs/WP/compare.json` (`a3.rows`).

Reading (inferred): the planning README (`sample-size-planning-2026-12-04/README.md` lines 23, 27, 203, 249) says its half-widths come from a fixed-schedule K = 16 simulation with service fixed at admission. It says they are "not the output of the frozen FINAL chain" and that they are a lower bound. For M3-oracle this makes the planning half-width almost zero: 0.0013 for mean at 0.92, against the chain's 0.035. The M3-oracle STOP rows therefore compare unlike quantities. The L1 and M3-online rows near 1.5–2.2 are closer to a real precision shortfall. The gate is as signed and STOP stands; any re-reading is for the reviewer.

Other WP results:
- H1 HOLDS (mean PASS at 0.20–0.75; p99 at 0.92 FAIL).
- H2 at 0.85: CI [0.031, 0.108].
- G5 FAIL (diagnostic).
- `oracle_fallback_attempts` 0.

## 5. b4 fallbacks, runtime, not verified

**b4 fallback counts** (`b4_fallback_rows_by_family`, b4 record §8 point 4):
- W2 selection: 6 families × 0; final gamma_rho 0, token_linear 0.
- W3 selection: weibull_rho 0; final weibull_rho 0, token_linear 0.
- WP selection: gamma_rho 0, lognormal_rho 0; final gamma_rho 0, token_linear 0.
- W1: empty (no kernel).
- `flagged` false everywhere.

**Runtime.** All four ran in parallel from 12:49:31 MSK. **CPU was shared** with other agents' work: a full pytest part 1 plus a serial part, and a 30-seed μ̂ fit study. Every time below is therefore an upper estimate for an idle Mac. Each run is single-threaded (about 98–99 % of one core).

| Sub-step (seconds) | W1 | W2 | W3 | WP signed |
|---|---|---|---|---|
| fit-dev 7B | 179 | 1 010 | 326 | 2 062 |
| wp5 attest/gates/contract | 11 | — | — | — |
| freeze 7B (all but < 10 s is G5) | 0.2 | 7 960 | 4 592 | 30 310 |
| of which `_online_coverage_quantiles` (18 000 calls) | — | 7 871 | 4 490 | 30 178 |
| fit-dev 3B | — | 41 | 52 | 135 |
| freeze-3b | — | 1.3 | 1.3 | 1.3 |
| evaluate (score_final_v4 + score_e5_v4) | 397 | 1 827 | 1 497 | 7 175 (6 678 + 486) |
| total wall | 602 | 10 855 | 6 485 | 39 710 |

- **G5** = `evaluate_selection_adequacy`. It calls `_online_coverage_quantiles` once per SELECTION request: 9 OPEN-DEV runs × 2 000 = 18 000 calls. The cache key includes `input_tokens`, `c_adm`, `q_adm` and `m_cap`, and a miss costs four mixture quantiles. On WP (prompt lengths from the real-prompt pool) almost every call misses, at about 3.4 s per call early and about 1.3 s later as the cache warms. On W3 it is 0.25 s per call. The analysis code has no progress logging; the timings above come from the driver's wrapper.
- **Pre-FINAL gate on the WP signed DEV tree** (`--rehearsal`): `coverage_gates_v4` 2 s (all passed, 45 750 rows), `h1b_scv1` 4 s. Outputs are in `outputs/prefinal-wp/`.

**Not verified:**
- Any timing on an idle Mac, or on real DEV data. Real prompt diversity could change the G5 cache hit rate.
- The causes named as inferred in §3 and §4.
- The planning probabilities at `e23b37e` (run at `bdacd38`, same hash).
- `mu_check` SE definition (tool assumption).
- The W1–W3 world trees (3.5 GB) were deleted after comparison to free disk. They are regenerable from the commands above. `chain/NOT-COPIED-SHA256.txt` lists the SHA-256 of the large `dev-fit.json` and model-freeze `manifest.json` files that are not copied here.
- No test suite was run for this bundle (no code changed).
