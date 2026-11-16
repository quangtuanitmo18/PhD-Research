# Paper 1 decision record DR-4: campaign v4 — cells, seeds, sample sizes, measurement checks (2026-11-14)

**Status: SIGNED by the researcher (quangtuanitmo18) in chat on 2026-11-14 ("kí đi"), with the choices of the signature sheet `paper1_chot_truoc_khi_thue_may.md` §A, before any pilot v4 run. Contains no data.** Prepared before pilot v4. Values that depend on
pilot or DEV data are marked **[PILOT]** / **[DEV]**; values proposed in the draft are marked
**[SIGNED 2026-11-14]** (signed as written unless the Sign-off section says otherwise).

- Category B: replaces the v3 campaign design (cells, seeds, seed counts, sample sizes) and adds
  pre-registered measurement checks and a top-up rule. Sign-off required before configs v4 are
  written, before any contract code change, and before pilot v4 (D-I1; guardrail 5).
- Authority: decision document D-B4, D-B5, D-B6, D-C1–D-C7, §D (retention rules), D-F4, budget
  table §2-B; plan v2.1 §3, §5, §5.1, §7, §8.4, §12 DR-4.
- Depends on: DR-1 (scope), DR-2 (what the calibration data feed), DR-3 (workload), DR-5 (inference).
- Amends: `configs/nvidia-campaign-v3-*.toml` are **not** edited; v4 configs are new files.
  Amends the methodology-revisions record D-series cell list, the 12b rule's cell list (E1 P01, P06,
  H01, H02 and E5 S01, S02 removed; R1–R9 otherwise unchanged), and the v3 "TAIL at SELECTION" rule
  for OPEN-DEV MIX1 cells at ρ ≥ 0.75 (`src/paper1/nvidia_contract.py:762-769`).
- Unchanged: hardware, serving and generation locks (A100 SXM 80 GB, vLLM 0.25.0, K = 16, chunked
  prefill, FCFS, temperature 0, `max_model_len` 8192; `nvidia_contract.py:823-834`); request
  timeout 300 s; drain then empty start (Gap 8B); DEADLINE-CAL (seed 101, ρ = 0.40,
  `src/paper1/nvidia_calibration.py:311-331`, `:1197`); CAP-CAL; the WP5 contract; Task 12b R1–R9.

## 0. Why this record exists

1. In v3, E1 NATURAL_EOS and E2 duplicate information: at temperature 0 a prompt always gives the
   same N, and sequential S nearly repeats, so the effective sample size of E1 and of the length
   model is the number of distinct prompts, not of completions (plan §5 note).
2. L1 and L1-const need μ(c) at every c = 1..16 on the MIX1 workload; v3 E2 measured four
   concurrencies on two fixed marks, not MIX1.
3. A per-seed interval needs six FINAL seeds (DR-5); v3 FINAL has three.
4. The new models need checks that v3 does not record per run (preemption, KV peak, generator
   lag, the W + S = T identity, EOS counting).

## 1. Campaign v4 (main study)

| Stage | Model | Cells | Seeds → split | Runs | Completions (ceiling) | Feeds |
|---|---|---|---|---|---|---|
| **E1-min** (changed 2026-11-14, R4.0) | 7B | SEQUENTIAL, FIXED_LENGTH only, the four MIX1 marks P02 (64, 32), P03 (256, 128), P04 (1024, 256), P05 (4096, 512) | 11 → TRAIN only | 4 | 2 000 (500/run fixed; 12b R1 and R5 not applied, R4.0) | FIXED-mode rows for the S₀ fit gate; per-token cost description (RQ1); cross-mode check |
| **CL-MIX1** | 7B | closed loop on MIX1, NATURAL_EOS, k ∈ {1, 2, 4, 8, 12, 16} | 11, 29 → TRAIN; 47, 61 → SELECTION | 24 | 28 000 (k = 1: 2 000/run; other k: 1 000/run) | μ̂(c) (with OPEN-DEV); S₀ for L0 (k = 1); C_adm coverage for M3 |
| **OPEN-DEV** | 7B | Poisson MIX1, NATURAL_EOS, ρ_nom ∈ {0.40, 0.75, 0.92}; ORDINARY at every split (no TAIL at SELECTION) | 11, 29 → TRAIN; 47, 61, 79 → SELECTION | 15 | 30 000 (2 000/run) | M3 fit/selection; WP5 G2–G6; μ̂(c) |
| **E3 FINAL** | 7B | Poisson MIX1, ρ_nom ∈ {0.20, 0.40, 0.60, 0.75, 0.85, 0.92} | six FINAL seeds (§2) | 36 | 168 000 before §6 (10 000/run at 0.75 and 0.92; 2 000/run elsewhere); ≤ 220 000 after §6 | Table 3, Figs. 3–6 |
| **CL-MIX1-3B** | 3B | closed loop on MIX1, k ∈ {1, 2, 4, 8, 16} | 11, 29 → TRAIN | 10 | 10 000 (1 000/run) | μ̂_3B(c) |
| **OPEN-DEV-3B** | 3B | Poisson MIX1, ρ_nom = 0.75 | 11, 29 → TRAIN | 2 | 4 000 (2 000/run) | M3 kernel recalibration for 3B |
| **E5 FINAL-3B** | 3B | Poisson MIX1, ρ_nom ∈ {0.40, 0.85} | the same six FINAL seeds | 12 | 24 000 (2 000/run, fixed) | Table 4 (RQ4) |
| **E6 FINAL-burst** (added 2026-11-14, R4.9b) | 7B | Gamma-renewal MIX1 (α = 0.5, SCV_a = 2), ρ_nom = 0.75; descriptive | the six FINAL seeds | 6 | 12 000 (2 000/run, fixed) | one descriptive paragraph |
| **Total** | | | | **109** | **≤ 278 000** before §6 (calibration 74 000; FINAL 204 000) | |

Arithmetic (checked): runs 4 + 24 + 15 + 36 + 10 + 2 + 12 + 6 = 109; completions 2 000 + 28 000 +
30 000 + 168 000 + 10 000 + 4 000 + 24 000 + 12 000 = 278 000; calibration (all non-FINAL stages) 74 000;
FINAL 204 000 (E3 168 000, E5 24 000, E6 12 000). The E3 figure 168 000 = 12 runs × 10 000 (the v3 TAIL cells 0.75 and 0.92) + 24 runs
× 2 000; §6 may raise it up to 220 000, so the campaign ceiling after §6 is 330 000.

Removed relative to v3: E1 P01, P06 and the E1 NATURAL_EOS mode (D-B4); E1 H01, H02; E2 Q01–Q06
(replaced by CL-MIX1); OPEN-DEV and E3 MIX2 cells; E4; E5 S01–S04. Qualification (E0, CAP-CAL and
DEADLINE-CAL for each model) is outside the 109 runs and unchanged.

**R4.0 E1-min (added 2026-11-14).** E1 no longer feeds any model scored on FINAL: L1 and L1-const use
μ̂(c) from CL-MIX1 and OPEN-DEV; M3 scores FINAL with `weights_natural` only (`analysis/main/service_model.py:112-113`,
mode switch at `:1124`); S₀ and G come from CL-MIX1 k = 1 (R4.2). E1 is kept in minimal form because the
pinned S₀ fit requires at least `min_rows_per_mode` TRAIN rows in **both** generation modes
(`select_s0_training_rows`, `analysis/main/service_model.py:2383`, threshold check after `:2466`), and because a
controlled N = M grid gives the cleanest description of per-token cost (RQ1). Design: seed 11 only, the four
MIX1 marks, 500 completions per run. Task 12b R1 (choice of n) and R5 (seed 11 at 2 000) are **not applied**
to E1-min: its p99 of S is not used by any test, and the R5 tail anchor guarded a role (isolated-S
baseline for scoring) that E1 no longer has. The cross-mode check (coefficients fitted on NATURAL_EOS
rows predicting the FIXED_LENGTH rows) is descriptive and is **not** out-of-sample: both come from TRAIN.
Cost under the planning model (not measured): about 1.6 / 2.0 / 2.6 GPU-h (fast / central / slow).

**R4.1 3B structure.** For 3B only θ_H is re-estimated (DR-2 R4.6); there is no 3B SELECTION.
The 3B deadline d₀ is the 0.90 quantile of the 3B DEADLINE-CAL run (DR-5 R5.6).

**R4.2 CL-MIX1 k = 1 as S₀ source.** The S₀ row filter accepts only `arrival_mode == "SEQUENTIAL"`
rows (`analysis/main/service_model.py:2372-2380`). The k = 1 cell is therefore declared as a
SEQUENTIAL cell with workload MIX1 and client concurrency 1 (physically the same execution), so
that the existing filter applies without change. **[SIGNED 2026-11-14]** The alternative (extend the filter
to CLOSED_LOOP with k = 1) changes `analysis/main/` and is not proposed.

## 2. FINAL seeds

**R4.3** FINAL seeds = {11, 29, 47, **83, 89, 97**} for E3 and E5. **[SIGNED 2026-11-14 — 83, 89, 97;
never changed afterwards.]** **Reserve seeds 103, 107**
(E3 at ρ_nom 0.85 and 0.92 only) are fixed now and used only if the sample-size record (R4.8)
activates them; they are never added after FINAL numbers are seen. Checks done while drafting:
none of 83, 89, 97 appears as a seed in any v3 config (all v3 cells use 11, 29, 47, 61, 79;
DEADLINE-CAL uses 101). Re-using 11, 29, 47 in both DEV and FINAL is valid because FINAL prompts
come from the FINAL split (plan §5 note).

Code consequence (needs authorisation, guardrail 4): the contract accepts only
{(11, 29, 47), (11, 29, 47, 61, 79)} as FINAL seed sets (`src/paper1/nvidia_contract.py:821-822`)
and the CLI restricts `--seed` to (11, 29, 47) (`src/paper1/cli.py:106`, `:115`).

## 3. Measurement definitions (D-C1, D-C3)

**R4.4 Engine time only.** W = t_adm − t_arr, S = t_fin − t_adm, T = W + S on the engine's single
monotonic clock. In the runner's request rows these are `W_ms`, `S_ms`, `T_ms`
(`src/paper1/nvidia_runtime.py:4300-4302`); the decision document's names `server_queue_ms`,
`server_service_ms`, `server_total_ms` refer to the same quantities. Client-side times are
descriptive only. Conversion ms → s happens once, when the data are read (D-E8).

**R4.5 Arrival times for prediction.** Models are given the run's planned schedule (planned
offsets); measured metrics use the engine arrival time.

## 4. Per-run measurement checks

| # | Check | Pass criterion | Source | Consequence of failure |
|---|---|---|---|---|
| M1 | Identity W + S = T | \|W + S − T\| ≤ 1 µs on every completed row | request rows | the run is not usable until the cause is found (infrastructure defect) |
| M2 | Preemptions | count per run; expected 0 | `preemption_count` (`nvidia_runtime.py:4303`) and PREEMPTED events | reported, run kept. WP5 G2(c) (`δ_pre` = 0.01 of attempts) governs Q1-state scope; above 0.1 % of requests in any cell, a separate record reviews the configuration (plan §13) |
| M3 | KV-cache peak | peak `kv_cache_usage_perc` per run reported | Prometheus metrics; **today sampled only in the Poisson probe** (`src/paper1/nvidia_commands.py:2422`, `:2515-2520`) | per-run sampling must be added before pilot v4 |
| M4 | Generator lag at ρ_nom = 0.92 and in every E6 run | p99 of (client send time − planned send time) < 5 ms | `observations.json` `client_send_ns` and the planned offset (adapter C8) | fix before DEV; no field exists today, it is computed offline |
| M5 | Drain evidence | `drained = True`, no active or waiting request at the origin | `drain-evidence.json` (Gap 8B) | the run has no empty-start reference (`UNSUPPORTED_INITIAL_CONDITION`) |
| M6 | Trajectory reconstruction | DR-2 R2.2 | admission event log | the run contributes nothing to μ̂ |
| M7 | EOS counting | DR-3 R3.10 | vLLM source or pilot request | recorded in the freeze record |
| M8 | N repeatability | DR-3 R3.11 | repeat subset at every load | reported |
| M9 | Unresolved requests | share per run | request rows | > 1 % in a run → p99 of that run reported as a lower bound (D-C7) |

## 5. Coverage gates and targeted top-up (plan §5.1)

Checked on TRAIN unless stated. A top-up uses only new TRAIN (or SELECTION) seeds, only before the
freeze, never FINAL. Each top-up is reported.

| Coverage | Gate | If it fails |
|---|---|---|
| Four MIX1 marks | ≥ 200 distinct prompts per mark in TRAIN (DR-3 R3.12) | limitation stated; no top-up possible |
| C_adm = 1..16 (WP5, `n_min` = 100) | ≥ 100 completed NATURAL_EOS TRAIN rows per level, contiguous | one more TRAIN seed for the OPEN-DEV cell nearest to the missing level (nearest in mean running count) |
| μ̂(c) precision | DR-2 R2.6 at every c | one more TRAIN seed for the CL-MIX1 k nearest to the failing c (ties to the larger k) |
| Hazard of N | ≥ 50 cap hits and ≥ 50 natural stops per mark (DR-3 R3.8) | limitation stated for that mark |
| Loads | OPEN-DEV 3 loads; FINAL 6 loads (0.20, 0.60, 0.85 FINAL-only on purpose, to test interpolation in load) | not changed |
| Tail near saturation | within-run p99 relative half-width ≤ 10 % (§6) | raise n within the E3 cap; otherwise declared before FINAL |

Top-ups are capped at one extra seed per gate and cell. **[SIGNED 2026-11-14]** Pre-pilot model projections
(≥ 270 rows per C_adm level in the sparsest level) come from a model, not from measurements
(decision document, closing limitations).

## 6. Open-loop sample-size rule (D-F4, plan §8.4)

**R4.6 IACT.** From the two long pilot runs (about 5 000 completions at ρ_nom = 0.75 and 0.92),
estimate the integrated autocorrelation time τ̂ of the completion-ordered series T by
non-overlapping batch means; n_eff = n / (2τ̂).

**R4.7 Projection.** For n ∈ {2 000, 5 000, 10 000, 20 000}, project the 95 % relative half-width of
the within-run p99 of T: moving-block bootstrap of the pilot long run with block length ⌈2τ̂⌉,
2 000 draws of length n, p99 by Hyndman–Fan type 7, half-width (q₀.₉₇₅ − q₀.₀₂₅)/2 divided by the
pilot p99. **[SIGNED 2026-11-14 method]** Loads without a
long pilot run (0.20, 0.40, 0.60, 0.85) use the nearest load's τ̂ at or above them (0.85 uses
0.92). **[SIGNED 2026-11-14]**

**R4.8 Choice.** Per E3 load, n = the smallest value meeting ≤ 10 %, and never below the floor of
the existing tail policy: 10 000 per run in the tail cells E3 0.75 and 0.92
(`analysis/main/uncertainty.py:45-49`; below it p99 is flagged `INSUFFICIENT_COMPLETIONS`,
`:1219-1224`), 2 000 elsewhere.

**R4.8b Seeds versus run length (added 2026-11-14).** At 0.85 and 0.92 the record may choose 8 seeds
(adding 103, 107) instead of longer runs. Choice: the smallest total completions meeting the R4.7
target, with the interval half-width projected as t₀.₉₇₅,ₛ₋₁ · SE_run / √s, where SE_run comes from
the R4.7 bootstrap and s ∈ {6, 8}. Rationale: from 6 to 8 seeds the half-width shrinks by about
20 % (t₀.₉₇₅ falls from 2.571 to 2.365 and √s grows) for about 33 % more completions at that load,
whereas doubling the run length shrinks it by about 29 % for 100 % more. Total E3 stays ≤ 220 000.

**R4.9 Cap.** Total E3 ≤ 220 000. If the chosen n exceed the cap, **[SIGNED 2026-11-14: option (a)]**:
(a) keep the chosen n at the lower loads and give 0.92 the remainder, declaring before FINAL that
p99 at 0.92 may come out `INCONCLUSIVE`; (b) scale every load above its floor down proportionally.
Draft recommendation: (a), because it keeps the quantities that can be decided and concentrates
the declared risk where the plan already expects it. The quantity reported is never changed after
the numbers are seen.

**R4.9b Descriptive cell E6 — bursty arrivals (ADOPTED 2026-11-14; replaces the pending option).**
Purpose: show how the frozen 7B models behave when arrivals are bursty rather than Poisson; it answers
the expected reviewer question "Poisson is unrealistic". It is **descriptive**: no hypothesis, not part of
Table 3, never used to fit, select or recalibrate anything, and it cannot change any FINAL conclusion.
- *Arrival process.* Renewal process with Gamma inter-arrival times, shape α = 0.5 (squared coefficient of
  variation of the inter-arrival time SCV_a = 1/α = 2), mean 1/λ with λ = ρ_nom · λ̂_cap, ρ_nom = 0.75.
  The shape follows the initial setting of the BurstGPT workload generator (Wang et al., KDD 2025,
  https://doi.org/10.1145/3711896.3737413). Gamma with α = 1 is the Poisson case, so the arrival process of E6 differs from that
  of the E3 cell at 0.75 only in burstiness; the run length differs (E3 at 0.75 runs ≥ 10 000 completions,
  R4.8), and the contrast below removes that difference by truncation. Real timestamps are **not** replayed: a replayed trace has a
  time-varying rate, so its load level would not be defined.
- *Workload.* MIX1, NATURAL_EOS, FINAL prompts, the six FINAL seeds (R4.3); arrival schedules drawn from a
  separate stream (cell id `E6`) so they do not coincide with E3 schedules.
- *Size.* 2 000 completions per run, 6 runs, 12 000 completions. Reserve seeds (R4.8b) do not apply.
- *Metrics reported.* Mean, 0.95 quantile and R(t₀) of T with the per-seed t interval (DR-5 §3), shown
  against the tolerances for reading only. The 0.99 quantile is **not** reported: 2 000 completions per
  run are below the tail floor (`analysis/main/uncertainty.py:45-49`).
- *Predictions.* L1, L1-const and M3-online exactly as frozen for 7B, each simulated on the run's own
  arrival schedule from an empty system (DR-2 §6). Stationary formulas and λ_max are not computed for
  E6 (they assume Poisson arrivals).
- *Extra descriptive contrast.* Measured burstiness effect, per seed: ΔR_r = R_r(E6) − R_r(E3≤2000, 0.75)
  and the relative change of mean T, with the per-seed t interval. E3≤2000 denotes the same E3 run restricted
  to its first 2 000 measured requests **by arrival index** (not by completion order, which would favour short
  requests), with the same warm-up exclusion as E6; both sides then start from an empty system and have the
  same length. The full-length E3 value is not used in this contrast. (Fixed 2026-11-14 after review: the
  first draft compared runs of different length.)
- *Checks.* M4 (generator lag) applies to E6 as at 0.92, because Gamma(0.5) produces many very short gaps.
- *Pilot.* One E6 run (seed 11, 1 000 completions) is added to pilot v4 to check M4 and the schedule
  generator; diagnostic only.
- *Code consequence (needs authorisation).* New arrival mode `GAMMA_RENEWAL` with `interarrival_shape` in
  the v4 schema (spec S6); schedule generator and contract tests.
- *Cost.* About 1.5–2 GPU-h (central planning model, not measured). MIX2 remains excluded: it is defined
  by task-family weights, which v4 removed (DR-3).

**R4.10 E5.** 2 000 completions per run, fixed (ρ ≤ 0.85).

**R4.11 Timing.** The sample-size record (values of τ̂ and n) is signed after the pilot and before
DEV (decision §5).

**R4.12 Host identity across phases (added 2026-11-14).** All 7B cells of DEV (CL-MIX1, OPEN-DEV, E1-min) and
FINAL (E3, E6) run on the hardware class locked in the config (`NVIDIA_A100_SXM_80GB`, 81 920 MiB, driver ≥ 550,
≥ 16 vCPU, ≥ 64 GB RAM, ≥ 100 GB free disk; `src/paper1/nvidia_qualification.py:95-100`). Preferred: DEV, freeze
and FINAL on one rented host without release. If the host changes (new pod, new physical GPU), the new session
runs E0 qualification and CAP-CAL before any FINAL run, and FINAL may start only if
|λ̂_cap(new) − λ̂_cap(DEV)| / λ̂_cap(DEV) ≤ 5 %; otherwise the host is replaced before any FINAL data exist.
The GPU UUID, driver and image digest are recorded per run, and the DEV–FINAL λ̂_cap difference is reported in
the paper. The 3B cells (CL-MIX1-3B, OPEN-DEV-3B, E5) follow the same rule with their own λ̂_cap. CAP-CAL is
calibration, not FINAL data, so this check cannot bias a verdict.

## 7. Pilot v4 (diagnostic only)

- Pilot v3 cells as configured (31 runs; plan figure of 6 500 completions, not recomputed here),
  plus CL-MIX1 with k ∈ {1, 4, 16} × seeds 11, 47 × 200 completions (6 runs), plus two long
  Poisson MIX1 runs of about 5 000 completions at ρ_nom = 0.75 (seed 11) and 0.92 (seed 47)
  **[SIGNED 2026-11-14 seeds; the pilot contract allows only 11 and 47, `nvidia_contract.py:817-818`]**.
  plus one E6 run (Gamma α = 0.5, ρ_nom = 0.75, seed 11, 1 000 completions; R4.9b).
  About 40 runs and 18 700 completions in total (plan: "~39 runs, ~17 500" before E6).
- The pilot measures: G, μ̂(c), τ̂, preemptions, KV peak, generator lag, N repeatability, EOS
  counting, λ̂_cap consistency. Every pilot number is labelled PILOT and is never used to fit or
  select a model (D-G3); the full analysis chain is run on pilot data to prove that every table
  and figure can be produced.

## 8. Retention rules (decision §D; fixed before data)

- **Run.** Excluded only for a pre-listed infrastructure fault: out-of-memory, node loss, failed
  drain, connection loss. A fault before the measurement window → rerun with the same seed. A
  fault inside the window → replaced once with the same seed and schedule, and reported. Any other
  reason (slowness, drift) → kept and reported.
- **Request.** Slow requests are never removed. Failed or timed-out requests count as misses.
  Degenerate requests (repetition up to M) are kept; their share is reported.
- **State records.** Rows with `state_qualified = False` are excluded from the M3 kernel fit
  (no C_adm) but kept in every measured metric.
- **Warm-up.** Never in any metric; the window starts after the drain.

## 9. GPU time (not a criterion)

Decision document estimate for the main campaign: 31 / 59 / 113 GPU-h (fast / central / slow);
pilot 7 / 12 / 21 GPU-h. These come from an assumed model, not from measurements; if the batching
gain G is about 3, the open-loop part takes about three times longer. The pilot replaces them.

## 10. Consequences (applied only after signature)

1. New configs `configs/nvidia-campaign-v4-{pilot,dev,main,final}.toml` written from the v3 files;
   v3 files untouched (guardrail 3).
2. Contract code (`src/paper1/`): FINAL seed set, CLI seed choices, v4 schema version, stage names
   CL-MIX1, CL-MIX1-3B, OPEN-DEV-3B, the v3 TAIL-at-SELECTION rule — under separate authorisation
   (implementation spec items S6, S8).
3. 12b rule: cell list reduced to E1 P02–P05; mapping R7 for removed cells no longer needed.
4. WP5 G2 data set is unchanged (OPEN-DEV loads 0.40, 0.75, 0.92, seeds 11/29/47/61/79).

## 11. What this record does not change

- Hardware, serving, generation locks; timeouts; drain; DEADLINE-CAL and CAP-CAL procedures.
- The 12b rule R1–R9 (only its cell list shrinks); WP5 thresholds.
- Split isolation; FINAL opened once; no FINAL top-up.
- Frozen releases v12/v13, v2/v3 configs, raw data. No code or config is changed by this record.

## 12. Verification performed for this draft

Read only, baseline `feature/paper1-v14-analysis-fixes` at `f0dab73`: all four v3 configs parsed
with `tomllib` (cells, seed splits, sampling classes, sampling targets 2 000 / 10 000);
`src/paper1/nvidia_contract.py:740-835`, `:862-885`; `src/paper1/cli.py` (grep for seed choices);
`src/paper1/nvidia_calibration.py:311-331`, `:788-797`, `:1197`; `src/paper1/nvidia_runtime.py:4283-4307`,
`:4355-4380`; `src/paper1/nvidia_commands.py:2422`, `:2500-2535`; `src/paper1/nvidia_workload.py:1243-1342`;
`analysis/main/uncertainty.py:18-95`, `:1157-1245`; `analysis/main/service_model.py:2344-2400`. Arithmetic of
§1 recomputed in Python. No test was run.

## 13. Sign-off

| Role | Name | Date | Signature / words used |
|---|---|---|---|
| Researcher — §1–§8 | Thanh (quangtuanitmo18) | | |
| Researcher — FINAL seeds 83, 89, 97 (R4.3) | Thanh (quangtuanitmo18) | | |
| Researcher — cap rule R4.9 option | Thanh (quangtuanitmo18) | | |
| Committed after signing (branch, commit) | | | |

## Sign-off (2026-11-14)

- Signed by the researcher (quangtuanitmo18) in chat on 2026-11-14 ("1 kí đi"), before any pilot v4 or campaign v4 run; no v4 data exist.
- Choices made at signature: R4.2; R4.3 FINAL seeds {11, 29, 47, 83, 89, 97}, reserve 103, 107; R4.5; R4.7 projection method; R4.8b; R4.9 option (a); R4.9b E6 with ΔR against E3≤2000; R4.12 host identity (5 % λ̂_cap rule); top-up cap one seed per gate and cell; pilot seeds 11 and 47.
- **Supervisor.** Prof. V.A. Bogatyrev replied to the memo of 2026-11-14 (question, hypotheses H1–H4, model set, novelty statement, optional non-Poisson descriptive series): «да, я поддерживаю направление для статьи, жду статью». Items marked [SUPERVISOR] are covered by that reply at the level of direction; changes made after the memo (E6 adopted, R4.12, campaign 109 runs / ≤ 278 000) are reported to him in the next update and do not need re-signature unless he objects.
- **Supersedes.** Where this record conflicts with a record listed in its *Amends* line, this record prevails from 2026-11-14; the amended records are not edited (their signed text and digests stay as committed).
- To be committed verbatim to `docs/decisions/` (same file name); the SHA-256 of this file is listed in `2026-11-14-paper1-v4-signature-record.md`.
