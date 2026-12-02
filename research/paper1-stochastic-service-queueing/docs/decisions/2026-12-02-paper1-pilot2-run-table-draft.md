# Paper 1, campaign v4: pilot 2 run table, stage caps and stop rules — DRAFT

- **Status: DRAFT for reviewer, not signed. Nothing here is authorised.**
- **Date:** 2026-12-02. Written in parallel with K1–K5 (Category B). Nothing is signed before the review.
- **Class:** B. It sets the pilot-2 cells, run sizes, stage caps, the whole-rental cap and the stop rules. It changes no estimator, split, threshold or source digest. It does contain one proposal that needs code (Option A, §5.0).
- **Spec:** the reviewer's request "PILOT-2 RUN TABLE" (items 1–8), relayed by the researcher on 2026-12-02.
- **Data that exist now:**
  - the rental-1 pilot (TRAIN seed 11 and SELECTION seed 47; old caps);
  - the step-2 natural-length probe (no queueing);
  - T9 on image 2k (fake engine, CPU pod).
  - No queueing data under M* = 1 024 exist. No DEV or FINAL data exist.
- **Every duration below is a planning number derived from the sources in §0.** None is measured under M*. Where a value could not be derived, it says TO DETERMINE and how.

## 0. Sources and planning rates

### 0.1 Source keys

| Key | File (and key/section) |
|---|---|
| AMD | `docs/decisions/2026-11-25-paper1-v4-uniform-output-cap-amendment-draft.md`, SIGNED 2026-11-25. Present only on branch `feature/paper1-pilot-rental1` |
| LOG | `docs/decisions/2026-11-25-paper1-v4-post-pilot-amendment-log.md` (same branch), entries 10–11 |
| B3 | `docs/evidence/post-pilot-b1-b3-2026-11-25/b3-time-scale-audit.md` (same branch), §0 table and §1 items |
| PROBE | `docs/evidence/step2-natural-length-probe-2026-11-25/mstar-table.txt` and `README.md` (same branch) |
| DR4 | `docs/decisions/2026-11-14-paper1-dr4-campaign-v4.md` (§4 M4, §6 R4.6, §7) |
| RT1 | `docs/decisions/2026-11-16-paper1-dr4-pilot-v4-run-table.md` (rental-1 run table; §3 Q5 sampler rule) |
| RL | `docs/decisions/2026-11-25-paper1-v4-run-limits-and-continue-rule.md` (L2, L4–L8) |
| BS | `docs/decisions/2026-11-23-paper1-v4-budget-scope-note.md` (B1–B5) |
| D4 | `docs/decisions/2026-11-28-paper1-v4-persist-off-send-path-note.md` (§7, §9) |
| ERR | `docs/decisions/2026-11-30-paper1-v4-d4-erratum-o4-and-closed-loop.md` (§1) |
| ADD | `docs/plans/2026-11-25-paper1-v4-run-limits-operator-addendum-plan.md` (§2, §5–§11.6) |
| GUIDE | `docs/plans/2026-11-18-paper1-pilot-v4-rental1-operator-guide-plan.md` ("Giá trị hiện hành" table) |
| CHK | `docs/plans/2026-11-24-paper1-rental-day-checklist-plan.md` (§4) |
| SHEET | `docs/plans/2026-11-21-paper1-pass2e-t3-cpu-pod-sheet-plan.md` (§16, M1–M8) |
| T9 | `docs/evidence/t9-2k-2026-12-01/README.md` and `step1/ceiling-*.json` |
| CFG | `configs/nvidia-campaign-v4-pilot.toml` (read only) |
| CON | `src/paper1/nvidia_contract.py` (read only): `v4_pilot_cell_table` `:1156-1217`, `_validate_v4` `:1233-1297`, `V4_PILOT_RUNS` / `V4_PILOT_COMPLETIONS` `:1060-1061` |
| REH | `src/paper1/nvidia_rehearsal.py:37-50` (read only): `REHEARSAL_MAX_SECONDS`, `REHEARSAL_MAX_USD`, `REHEARSAL_CELLS` |
| CAL | `src/paper1/nvidia_calibration.py` (read only): `CHECK_PROBE_WINDOW_S = 480.0` `:246`, `DEADLINE_CAL_SEGMENT_ROWS = 1100` `:1944` |
| R1-DIAG | `~/paper1-results/nvidia-campaign-v4-pilot-rental1/reports-001/diagnostics_v4.json` |
| R1-MR | same folder, `measurement_report_v4.json` (`campaign_checks`) |
| R1-ITEMS | same folder, `pilot-items-1-4.md` (§2.3, §4.2) |
| R1-LOGS | `~/paper1-results/nvidia-campaign-v4-pilot-rental1/pod-c-logs/c-logs/c6-qualify.log`, `c7-estimate.log` |
| R1-COLLECT | `docs/evidence/stage-c-collect-2026-11-24/README.md` (Context, Collect timeline, Cost) |
| R1-REH | `docs/evidence/stage-c-rehearsal-2026-11-24/README.md` (Context, C8R8 table) |

### 0.2 Fixed inputs

| Item | Value | Source |
|---|---|---|
| Image | `tuanquang1811/paper1-nvidia-harness@sha256:ff1e9ef0…9528` (image 2k) | GUIDE; T9 |
| Release descriptor | `ea14a2cf…24ff`, 99 files | GUIDE; T9 |
| Template | `w2dkxotzfs` (`paper1-harness-2k`) | GUIDE; T9 |
| Output cap | M* = 1 024 for all four MIX1 marks and both models | AMD A1 |
| λ̂_cap | μ̂(16) from closed-loop k = 16 qualification on the TRAIN pool, mark-balanced, at least 1 600 completions, 2 replicates in pilot 2 | AMD B2; LOG entry 11; CFG `[capacity_qualification]` |
| Check probe | 0.80 × λ̂_cap, 480 s window, 120 s sub-windows; a diagnostic, stops only on hard overload | AMD B2 (X1); CAL `:246` |
| DEADLINE-CAL | ρ 0.40, 1 100 rows, seed 101 | DR4 header; CAL `:1944`; B3 item 14 |
| Pilot limits | warm-up min 100; warm-up timeout floor 1 800 s; drain 600 s; request timeout 300 s; outstanding cap 512 | CFG `[limits]`; AMD B3 |
| Timing prior | none at M*; pilot 2 runs on the warm-up floor; the B4 guard refuses a rental-1 prior | AMD B3–B4; ADD §11.4 |
| Seeds | 11 → TRAIN, 47 → SELECTION; 3B runs TRAIN only | CFG; CON `:1290-1291` |
| Signed records in force | RL (L1–L9, T-b), BS (B1–B5 = (a)), D4 (Q4 = b) and ERR, AMD (A–E) | as listed |

### 0.3 Planning rates under M* (derived, not measured)

The scale factor is the mean MIX1 output tokens at M* = 1 024 over the old caps: 7B 662 / 222 = 2.98; 3B 660 / 221 = 2.99 (PROBE, "MIX1 mean output tokens" lines).

| Quantity | Value used | Derivation and source |
|---|---|---|
| 7B S at c = 1 | 7.9 s → X(1) = 0.127 rps | B3 §0 ("about 7.9 s") |
| 7B X(4) | 0.459 rps (slow 0.392) | rental-1 X(4) 1.37 (R1-ITEMS §2.3) ÷ 2.98 |
| 7B X(16) | 1.083 rps (slow 0.924) | rental-1 X(16) 3.23 (R1-ITEMS §2.3) ÷ 2.98 |
| 7B λ̂_cap | **1.29 rps central**, 1.10 slow, 1.50 fast | AMD A2 (1.29 the reviewer's value, 1.50 the B1 world-A value); B3 §0 (1.1) |
| 3B λ̂_cap | 2.02 rps (slow 1.72) | rental-1 6.0417 (R1-DIAG `mu_hat.models.external3b.lambda_cap_hat_rps`) ÷ 2.99; B3 §0 "about 2.0". Slow = × 1.10/1.29 (assumption: same relative spread as 7B) |
| 3B X(4), X(16) | 0.745 and 1.757 rps (slow 0.636, 1.498) | **Assumption.** No 3B closed-loop run was measured on rental 1 (the K04 run failed, R1-COLLECT). Ratios X/λ̂_cap of 7B on rental 1 (1.37/3.719, 3.23/3.719) applied to 2.02 |
| E1-P05 S, (4 096, 1 024) FIXED_LENGTH | 12.4 s | B3 item 7 (100 warm-up = 1 240 s) and item 17 (12.1–12.4 s) |
| Per-run overhead | 60 s per run, plus 40 s per model switch | B3 item 23 (`drain_s` 60 s); R1-REH C8R8 (startup 38.2 and 38.8 s) |
| A100 hourly price | **TO DETERMINE** (read at pod creation, C1). Reference only: 2.19 USD/h | Rental 1 pod at 2.19 USD/h (R1-COLLECT Context; PROBE README pod line). Rental 1 lived 9 h 45 min; 9.75 × 2.19 = 21.35 USD, consistent with the 21.29 USD bill in the reviewer's context |

Cross-check of the method against rental 1 (inferred):
- Rental-1 collect ran 12 973 s over its four invocations (R1-COLLECT timeline: 4 782 + 1 683 + 2 369 + 4 139 s).
- Minus the two failed P05 warm-ups of about 600 s each (RL §1), that is about 11 770 s for 23 completed runs.
- The same arithmetic at the old caps (warm-up + attempts ÷ rate, E1 service times approximated) gives about 11 000 s.
- So the real overhead was about 33 s per run. The 60 s used here is conservative.

Run time formula used throughout: `(100 warm-up + attempt budget) ÷ rate + 60 s`. The attempt budget is 1.1 × the completion target (CFG). Rental 1 sent every attempt in open-loop runs (R1-DIAG `tau_hat`: n 5 500 for a 5 000 target).

## 1. L1 on the A100 pod, before qualify (item 1)

**Condition named before the rental (N7, ADD §11.6):** the campaign directory is on `/workspace` of the A100 pod, as the preflight requires (`nvidia_qualification.py:486-550`, cited in SHEET §15.1). Rental 1's `/workspace` was a distributed FUSE filesystem (D4 §1.1, "Runpod `/workspace` (MooseFS fuse)"). **The storage type of pilot 2 is TO DETERMINE at step L1-a and is recorded as a condition of the measurement.** If L1-a shows a type other than the one named in the signed version of this table: stop.

| Step | What it measures | Size / duration | Expected time (source) | Acceptance | Stop rule |
|---|---|---|---|---|---|
| L1-a | `findmnt -T` and `df -h` of `${PAPER1_REMOTE_CAMPAIGN_ROOT}` | 2 commands | under 1 min | type equals the named type | stop, report; no qualify |
| L1-b | `persist()` median / p99 / max on that directory (`client_ceiling` `persist` block) | 200 calls | in L1-c | reported (no gate after D4, see Open point 3) | — |
| L1-c | Client ceiling, closed and open loop, 1 024 tokens (and 32), one SSE chunk per token | as ADD §11.6 (b–c) | about 10 min: T9 step 1 took 27 min for 6 ceiling runs and 2 N7 runs on two disks (T9 timeline 19:01:42–19:28:54); one directory once ≈ a third to a half | `harness_ceiling_requests_per_s` and chunks/s ≥ **3 ×** the highest planned open-loop rate | stop, report; no qualify |
| L1-d | Dispatch lag through the harness send path (N7 tool, 3 runs × 110 requests at 4.3–6.7 req/s) | 330 requests | about 5 min (inferred from T9 M1) | `late_at_gate` = 0 and lag p99 **< 5 ms (M4, DR4 §4)** in every run | stop, report; no qualify |
| L1-e | `lag_probe.py` baseline on the A100 pod (item 2, AMD D3) | as T9 P5 | about 2 min (inferred) | reported | — |
| L1 total | | | **≈ 1 200 s expected** (inferred) | | |

**The highest planned open-loop rate is TO DETERMINE before qualify**, because λ̂_cap is measured only in estimate. Planning value (§0.3):
- 3B check probe 0.80 × 2.02 = **1.62 rps** (fast bound 0.80 × 2.35 = 1.88 rps, with 2.35 = 2.02 × 1.50/1.29);
- 7B ρ 0.92: 0.92 × 1.29 = 1.19 rps (fast 1.38).
- So 3 × the highest ≈ 4.9–5.6 rps. Chunks/s at 1 024 tokens per request: 3 × 1.88 × 1 024 ≈ 5 800/s.

What T9 on the CPU pod gives for comparison (not the A100):
- open-loop client `highest_rate_ok` at 1 024 tokens 128 rps on both disks; closed loop 201–211 rps (T9 `step1/ceiling-network-volume-*.json`, `client`);
- **`harness_ceiling_requests_per_s` 6.6 rps on the network volume** (the persist-bound field), 202.87 on the container disk (`ceiling-*-1.json`, `harness`). 6.6 ≥ 5.6 passes, by a factor of only 1.2 over the 3× threshold. See Open point 3.
- N7 lag p99 0.058–0.316 ms with 0 late sends at 4.3–6.7 req/s (T9 M1). The planned rates are below the tool's 6.7 req/s, so the ADD §11.6 "above 6.7" case does not arise.

## 2. qualify (A/B/C) for both models, and `lag_probe` on the pod (item 2)

| Stage | What it measures | Size | Expected time (source) | Acceptance | Stop rule |
|---|---|---|---|---|---|
| `paper1ctl qualify` | E0 overhead regimes A/B/C, both models; the regimes keep their caps (AMD A4; B3 item 16) | as image 2k (B3 item 16: 3 024 attempts per model) | **9 780 s** = 2 h 43 min (R1-LOGS `c6-qualify.log`: 13:26:41Z → 16:09:41Z). B3 item 16: not changed by M*. The reviewer's "72 condition runs, 1.7–3.7 min each" was not re-verified here | QUALIFIED report for both models | any failure record (every exit writes one with a reason, RT1 §4): stop and report |
| `lag_probe` | L1-e above | — | — | reported | — |
| KV cache check (C5, before qualify) | `GPU KV cache size` line in the vLLM log | — | — | ≥ 104 000 tokens (CHK §4: 16 × 6 485) | stop and ask before qualify |

## 3. estimate (item 3)

The order is fixed by ADD §11.1: capacity (2 replicates per model), check probe, DEADLINE-CAL, `estimate.json`.

| Step per model | What it measures | Size | 7B expected (central / slow) | 3B expected (central / slow) | Acceptance | Stop rule |
|---|---|---|---|---|---|---|
| Capacity replicate 1 and 2 | μ̂(16) = D₁₆/τ₁₆, mark-balanced TRAIN pool | ≥ 1 600 completions each; attempt budget 3 432 (ADD §11.2) | (1 600 + 116) ÷ 0.99 ÷ λ̂ = 1 344 / 1 576 s each | 857 / 1 005 s each | the two agree within **5 %**; if more than 3 % apart, DEV and FINAL use **3 200** (AMD B2) | `CAPACITY_REPLICATES_DISAGREE`: estimate stops before DEADLINE-CAL, freeze refuses; stop and report, no rerun without approval (ADD §11.3). `UNRESOLVED`: stop, copy evidence, read `share_time_at_k` (ADD §11.6) |
| Check probe | Poisson at 0.80 × λ̂_cap | 480 s window + drain | 480 s + drain | 480 s + drain | reported diagnostic (AMD B2 X1) | `CHECK_PROBE_HARD_OVERLOAD` (completion ratio < 0.99, any timeout, outstanding cap reached), including `CHECK_PROBE_EXCEPTION`: stop and report, no rerun without approval. `CHECK_PROBE_FAIL_RECORDED`: continue, log it |
| DEADLINE-CAL | T quantiles for the deadline grid | 1 100 rows at ρ 0.40 (CAL `:1944`) | 1 100 ÷ (0.40 × λ̂) = 2 132 / 2 500 s | 1 359 / 1 594 s | rc 0 | failure record: stop and report |
| Per model | | | 5 299 / 6 132 s | 3 553 / 4 084 s | | |

- **Estimate total: about 9 150 s central, about 10 500 s slow** (8 852 / 10 215 s from the rows above, plus about 300 s for server starts and drains, inferred).
- 0.99 is the share of time at c = 16 seen in T9 (0.98–0.99, T9 M4). On a real engine it is TO DETERMINE.
- Cross-check: B3 §0 gives 2 218 s and 1 375 s for DEADLINE-CAL at 1.24 and 2.0 rps. Rental-1 estimate took 3 346 s at the old caps (R1-LOGS `c7-estimate.log`: 16:11:14Z → 17:07:00Z).
- Also reported (AMD B2): μ̂(16) from CL-MIX1 K16 against both replicates (R2.7).

## 4. freeze, rehearsal, export, Mac-side verify before collect (item 4)

| Step | What | Expected time (source) | Acceptance | Stop rule |
|---|---|---|---|---|
| `candidate-main`, `freeze` | No timing prior at M*: warm-up limits on the floor (1 800 s pilot); feasibility report written | 200 s (rental 1: 17:13:52Z–17:16:31Z, R1-REH Context) | freeze rc 0; read `feasibility-report.json` (ADD §4) | any `freeze refused`: stop, no hand edit |
| Warm-up margins on the floor | K01: 100 × 7.9 s = 790 s vs 1 800 s, **2.28×**. E1-P05: 100 × 12.4 s = 1 240 s vs 1 800 s, **1.45×**, below the 1.5× rule of RL L6/L8 (B3 item 7). Without a prior, the feasibility gate skips the warm-up ratio check (ADD §3) | — | — | see Open point 6 |
| Rehearsal (C8R1–C8R7) | Without a prior, L7 is not applied: the 4 base cells of REH (OPEN-DEV RHO092, NOSAMPLER RHO092, PILOT-E6 BURST075, CL-MIX1-3B K04) | about 1 800 s including the Mac copy (inferred: 6 min at the old caps on rental 1, R1-REH; × 3 for M*; plus about 10 min copy and verify) | go/no-go table reads `attempts`, `rerun_order`, `rehearsal_selection.l7_applied = false` (ADD §9) | stopped by its cap = INCONCLUSIVE; no PARTIAL run is rerun; no stage restart (ADD §9) |
| Export the rehearsal; Mac `verify-copy`, report, diagnostics (C8R6–C8R7) | Mac side, before C9 | included above | `COPY_VERIFIED`, `RELEASE-OK`, negative checks rc 2 | stop before collect |

## 5. collect (item 5)

### 5.0 What image 2k can run: two options

**Finding (verified by reading CON and REH, not run).** Image 2k cannot run the reviewer's list as written.
- The pilot contract accepts only the 26-cell table of 2026-11-16 (with P05 halved). `_validate_v4` refuses any other cell set (CON `:1236-1240`). It also refuses any total other than 26 runs and 17 300 completions (CON `:1293-1297`).
- `CL-MIX1-3B/K16` is not in the pilot table (CON `:1214-1215`; CFG).
- The rehearsal's base cells include NOSAMPLER and PILOT-E6 (REH `:45-50`).

So the choice is:
- **Option A (the reviewer's list).** It needs a signed amendment of the pilot run table, changes to `src/paper1` (contract, config, rehearsal), a new image, T8 and T9. GUIDE says any `src` change means rebuild, then T8 and T9. T9 on 2k cost 6.71 USD (T9 Cost row) from the same RunPod balance.
- **Option B (image 2k as frozen).** The 26-run table with no code change. It has every cell of Option A except 3B K16, plus E1 P02–P04, OPEN-DEV-LONG RHO075, NOSAMPLER RHO092 and PILOT-E6.

Both are sized below. This draft does not choose between them (Open point 1).

### 5.1 Option A, per run (18 runs)

Arithmetic per row: `(100 + attempts) ÷ rate + 60 s`, with rates from §0.3. Central uses λ̂_cap(7B) 1.29 and λ̂_cap(3B) 2.02. Slow uses 1.10 and 1.72.

| # | Run (seed → split) | Completions (attempts) | Rate (central) | Expected, central | Expected, slow | Why it is in pilot 2 |
|---|---|---|---|---|---|---|
| 1 | main7b-CL-MIX1-K01-seed11 (TRAIN) | 200 (220) | X(1) 0.127 | 320 ÷ 0.127 + 60 = **2 588 s** | 2 588 s | μ̂(1), S₀, G under M* |
| 2 | main7b-CL-MIX1-K01-seed47 (SELECTION) | 200 (220) | 0.127 | 2 588 s | 2 588 s | as 1 |
| 3 | main7b-CL-MIX1-K04-seed11 | 200 (220) | X(4) 0.459 | 320 ÷ 0.459 + 60 = 757 s | 877 s | X(4), μ̂(c) |
| 4 | main7b-CL-MIX1-K04-seed47 | 200 (220) | 0.459 | 757 s | 877 s | as 3 |
| 5 | main7b-CL-MIX1-K16-seed11 | 200 (220) | X(16) 1.083 | 320 ÷ 1.083 + 60 = 355 s | 406 s | X(16), R2.7 against qualification |
| 6 | main7b-CL-MIX1-K16-seed47 | 200 (220) | 1.083 | 355 s | 406 s | as 5 |
| 7 | main7b-OPEN-DEV-RHO040-seed11 | 200 (220) | 0.40 × 1.29 = 0.516 | 320 ÷ 0.516 + 60 = 680 s | 787 s | ρ_nom → λ/μ̂(16); send-to-QUEUED gap |
| 8 | main7b-OPEN-DEV-RHO040-seed47 | 200 (220) | 0.516 | 680 s | 787 s | as 7 |
| 9 | main7b-OPEN-DEV-RHO075-seed11 | 200 (220) | 0.75 × 1.29 = 0.968 | 320 ÷ 0.968 + 60 = 391 s | 448 s | as 7 |
| 10 | main7b-OPEN-DEV-RHO075-seed47 | 200 (220) | 0.968 | 391 s | 448 s | as 7 |
| 11 | main7b-OPEN-DEV-RHO092-seed11 | 200 (220) | 0.92 × 1.29 = 1.187 | 320 ÷ 1.187 + 60 = 330 s | 376 s | as 7; M4 at 0.92 |
| 12 | main7b-OPEN-DEV-RHO092-S-seed47 | 500 (550) | 1.187 | 650 ÷ 1.187 + 60 = 608 s | 702 s | as 11 |
| 13 | main7b-OPEN-DEV-LONG-RHO092-seed47 | 5 000 (5 500) | 1.187 | 5 600 ÷ 1.187 + 60 = **4 779 s** | 5 594 s | τ̂ at 0.92 (DR4 R4.6) |
| 14 | main7b-E1-P05-FIXED_LENGTH-seed11 | 100 (110) | 1 ÷ 12.4 s | 210 × 12.4 + 60 = **2 664 s** | 2 664 s | the cell lost on rental 1 (RL §4) |
| 15 | main7b-E1-P05-FIXED_LENGTH-seed47 | 100 (110) | 1 ÷ 12.4 s | 2 664 s | 2 664 s | as 14 |
| 16 | external3b-CL-MIX1-3B-K04-seed11 | 200 (220) | X₃B(4) 0.745 (assumption) | 320 ÷ 0.745 + 60 = 489 s | 564 s | the cell lost on rental 1; timing prior for DEV (ADD §5) |
| 17 | external3b-CL-MIX1-3B-K16-seed11 | 200 (220) | X₃B(16) 1.757 (assumption) | 320 ÷ 1.757 + 60 = 242 s | 274 s | 3B R2.7 (not in image 2k) |
| 18 | external3b-OPEN-DEV-3B-RHO075-seed11 | 1 000 (1 100) | 0.75 × 2.02 = 1.517 | 1 200 ÷ 1.517 + 60 = 851 s | 987 s | 3B ρ_nom → λ/μ̂(16) |
| | Model switches | — | — | 2 × 40 = 80 s | 80 s | |
| | **Total Option A** | **9 300 completions** | | **22 248 s ≈ 6.2 h** | **24 118 s ≈ 6.7 h** | |

Notes:
- The two E1-P05 runs and the two K01 runs take 10 504 s, which is 47 % of the central total.
- Run 13 is the only source of τ̂. Option A has **no long run at 0.75**, so item 6's "τ̂ at 0.75" cannot come from pilot 2 (Open point 4).
- Seeds for CL-MIX1 and OPEN-DEV follow RT1 (11 and 47). The reviewer's text says "two seeds" only for OPEN-DEV; this draft keeps two seeds for CL-MIX1 too, as in RT1 (Open point 5).

### 5.2 Option B (image 2k, frozen 26 runs): the difference from Option A

| Run | Completions (attempts) | Rate | Expected, central |
|---|---|---|---|
| minus external3b-CL-MIX1-3B-K16-seed11 | — | — | −242 s |
| main7b-E1-P02 seeds 11, 47 (64, 32) | 200 (220) each | 1 ÷ 0.4 s (assumption: 32 tokens × 11.8 ms + prefill; per-token value B3 §0) | 188 s each |
| main7b-E1-P03 seeds 11, 47 (256, 128) | 200 (220) each | 1 ÷ 1.6 s (same assumption) | 572 s each |
| main7b-E1-P04 seeds 11, 47 (1 024, 256) | 200 (220) each | 1 ÷ 3.1 s (same assumption) | 1 052 s each |
| main7b-OPEN-DEV-LONG-RHO075-seed11 | 5 000 (5 500) | 0.968 | 5 600 ÷ 0.968 + 60 = **5 848 s** |
| main7b-OPEN-DEV-NOSAMPLER-RHO092-seed47 | 1 000 (1 100) | 1.187 | 1 200 ÷ 1.187 + 60 = 1 071 s |
| main7b-PILOT-E6-BURST075-seed11 | 1 000 (1 100) | 0.968 | 1 200 ÷ 0.968 + 60 = 1 300 s |
| **Total Option B** | **17 300 completions** (CON `:1061`) | | **33 849 s ≈ 9.4 h** central; 37 076 s ≈ 10.3 h slow |

### 5.3 The sampler pair (OPEN-DEV-NOSAMPLER RHO092 against OPEN-DEV-LONG RHO092): keep or drop

**Facts:**
- Signed rule (RT1 §3 Q5): PASS if the upper bound of `p99(on) − p99(off)` is at most 1 ms; FAIL if the lower bound is above 1 ms; otherwise INCONCLUSIVE, which is reported, and the sampler stays on.
- Rental 1: **INCONCLUSIVE**. Difference 0.903 ms, 95 % interval [−1.226, 2.663] ms, 1 100 paired requests (R1-MR `campaign_checks` `SAMPLER_PAIR`).
- No DEV or main config has a sampler-off run (`git grep -i sampler` over `configs/nvidia-campaign-v4-{dev,dev-3b,main}.toml` finds nothing). So the pilot is the only place this pair is ever measured.
- Cost to keep it under M*: 1 071 s central (§5.2), about 0.65 USD at 2.19 USD/h. Its source run 13 is in both options.

**Option B:** kept. The contract requires it.

**Option A: proposal to drop, reviewer decides.**
- With the same n, an interval about 3.9 ms wide against a 1 ms limit is unlikely to become decisive. This is inferred; it was not simulated.
- Under every outcome except FAIL, the signed consequence is the same: the sampler stays on.
- M4 (p99 lag < 5 ms) is checked on every sampler-on open-loop run, and it is the quantity that guards the measurement.
- **Against dropping:**
  - the request-rate regime under M* is new (about 3× slower);
  - without the pair, no campaign v4 run ever has the sampler off.

## 6. Report after the rental (item 6)

| Item | Where it comes from | Produced by | Status |
|---|---|---|---|
| Truncation per mark and model under M* | request rows (`finish_reason`, N) per mark | offline script in the style of the rental-1 items-1-4 §1 (`docs/evidence/pilot-v4-rental1-analysis-2026-11-25/items-1-4/scripts/`, branch `feature/paper1-pilot-rental1`) | script exists for the old export; rerun on the pilot-2 export TO DETERMINE |
| μ̂(c), X(k), R2.7 gap | `diagnostics_v4.json` `mu_hat`; X(k) as R1-ITEMS §2.3 | `diagnostics_v4` + offline d2 scripts | as rental 1 |
| ρ_nom → λ/μ̂(16) | λ = ρ_nom × λ̂_cap; μ̂(16) from both qualification replicates and from CL-MIX1 K16 | offline | TO DETERMINE: which script |
| Send-to-QUEUED gap table and T_client | AMD C2: median, p99, share above 100 ms, share of mean T, per run and load | offline, as R1-ITEMS §3 | as rental 1 |
| N reproducibility | M8 needs a repeat-subset slice. On rental 1 it was NOT_COMPUTED (R1-MR). Offline `nrepro.py` instead (`docs/evidence/pilot-v4-rental1-step1-2026-11-25/`, same branch) | offline | how many prompts recur across Option A or B runs: TO DETERMINE (count from the frozen workload skeleton before the rental) |
| τ̂ at 0.75 and 0.92 | `diagnostics_v4.json` `tau_hat` | `diagnostics_v4` | 0.92 from run 13. 0.75 only in Option B (Open point 4) |
| W-e check | `warmup-evidence.json` per run (engine warmth gate) | runtime | as rental 1 (R1-REH C8R8) |
| Feasibility report and the timing prior for DEV | `paper1ctl timing-prior` on the pilot-2 export (ADD §3), then `feasibility-report.json` at the DEV freeze (ADD §4) | CLI | main must freeze with this prior (AMD B3; ADD §11.4) |
| Host identity | GPU UUID per run (DR4 R4.12); CPU model, sockets, cores, kernel (LOG entry 2, `afa550c`); `cpu.max` (P2b-style read, as T9 Host row) | runtime + operator | the `cpu.max` read on the A100 pod is not yet in the rental-day sheet (TO DETERMINE) |
| `record_age_max_ms` | `run-timings.json` v2 per run; shown in the measurement report (D4 §7) | runtime | above 30 000 ms is a finding, not a stop (ADD §11.6) |
| Also | M4 per open-loop run (rental 1 failed M4 once, OPEN-DEV RHO040 seed 11: p99 326 ms from 4 consecutive late sends, R1-ITEMS §4.2); SAMPLER_PAIR if kept; L1 numbers (ADD §11.6: "reported in the paper") | report | — |

## 7. Budget caps and stop rules (item 7)

### 7.1 Rules applied

- Size each cap before its stage starts.
- Checkpoint at about 1.5× expected: report and continue if the logs advance.
- Hard cap at about 2–2.5× expected, as a hang guard; at least 1.5× (RL L8.1).
- Never restart a running stage over a cap (RL L8.1). A stage that finished but is over its cap at the final check keeps its result (`BUDGET_OVERRUN_KEPT`), and the next authorization must cover the overrun (RL L8.3; ADD §2).
- Each authorization counts only its own time (BS B1). Idle time between stages is billed to the previous stage's authorization (ADD §2).

### 7.2 Cap table (Option A; Option B in the last rows)

The USD column is at the reference rate 2.19 USD/h. **The real rate is TO DETERMINE at C1**, and every USD figure is recomputed then.

| Stage | Expected | Checkpoint (1.5×) | Hard cap | Hard cap × expected | USD at hard cap (2.19/h) | Enforced by |
|---|---|---|---|---|---|---|
| Setup C1–C5 (pod, weights, assets, preflight) | 4 526 s (rental 1: pod 12:11:15Z → qualify 13:26:41Z, R1-COLLECT; R1-LOGS) | 6 800 s | 9 000 s | 2.0× | 5.5 | researcher (no paper1 authorization) |
| L1 + `lag_probe` | 1 200 s (§1, inferred) | 1 800 s | 2 700 s | 2.25× | 1.6 | operator |
| qualify | 9 780 s (R1-LOGS) | 14 700 s | **19 800 s** | 2.0× (B3 item 26: at least 1.5 × 9 900) | 12.0 | qualify authorization (checked during the stage, RL L8.2) |
| estimate | 9 150 s central, 10 500 s slow (§3) | 15 750 s | **21 600 s / 14 USD** | 2.36× central, 2.06× slow | 13.1 (signed USD floor 14) | estimate authorization; AMD B3 minimum |
| freeze | 200 s | 300 s | 600 s | 3× | 0.4 | billed to the previous authorization (ADD §2) |
| rehearsal + Mac verify | 1 800 s (§4, inferred) | 2 700 s | 15 600 s / 10 USD, fixed in code (REH `:37-38`) | 8.7× | 9.5 | rehearsal (code). In practice the whole-rental cap binds first |
| collect, Option A | 22 248 s central, 24 118 s slow (§5.1) | 33 400 s | **48 600 s** | 2.18× central, 2.02× slow | 29.6 | collect authorization. L6: expected ≤ 70 % of the authorization (24 118 ÷ 48 600 = 50 %) |
| export, copy, `verify-copy`, terminate (C10–C13) | 2 400 s (rental 1: 21:16:39Z → 21:56:03Z, R1-COLLECT) | 3 600 s | 4 800 s | 2.0× | 2.9 | operator |
| **Sum, Option A** | **51 304 s ≈ 14.3 h ≈ 31.2 USD** central; 54 524 s ≈ 15.1 h ≈ 33.2 USD slow | | sum of hard caps 122 700 s ≈ 74.6 USD | | | |
| collect, Option B | 33 849 s central, 37 076 s slow (§5.2) | 50 800 s | 74 200 s | 2.19× central | 45.1 | |
| **Sum, Option B** | **62 905 s ≈ 17.5 h ≈ 38.3 USD** central; 67 482 s ≈ 18.7 h ≈ 41.1 USD slow | | | | | |

### 7.3 Whole-rental cap against the balance

- RunPod balance 41.81 USD (reviewer context; also the T9 Cost row, "41.81 USD after deletion"). That is **19.1 h at 2.19 USD/h**.
- **Option A expected 31.2–33.2 USD.** A whole-rental cap with at least 50 % margin would be 46.8–49.8 USD. **That is above the balance.**
- **Option B expected 38.3–41.1 USD**: about the whole balance, with no margin.
- If Option A needs a new image, its T9 costs about 6.7 USD more from the same balance (T9 on 2k: 6.71 USD).
- What RunPod does to a running pod at zero balance: TO DETERMINE (read the RunPod documentation before the rental). The risk is losing the campaign directory before export.
- **Proposal, not chosen:**
  - a whole-rental hard stop at **38 USD** (≈ 17.4 h at 2.19), leaving 3.8 USD ≈ 1.7 h for export and copy (C10–C12 took 0.66 h on rental 1);
  - against Option A central this is only a 1.22× margin, **below the ≥ 50 % rule**;
  - meeting the rule needs a top-up to about 55 USD (1.5 × 33.2 + 5 USD export reserve; arithmetic), or a smaller run table (Open point 2).
- **Enforcement.** BS B5 = (a) assumed that "the sum of the signed caps" bounds the rental. Here that sum (≈ 74.6 USD) is above the balance, so (a) no longer bounds anything. The cap is either watched by the researcher (as in GUIDE, "anh tự theo dõi") or enforced by `PAPER1_MAX_RENTAL_USD` under BS B5 (b), which needs code (Open point 2).

### 7.4 Stop rules

Each rule: stop, keep the evidence, report. **No rerun without approval** unless the rule itself allows one.

1. **L1 not met** (any acceptance of §1, or a storage type other than the named one): stop; no qualify (ADD §11.6).
2. **KV cache below 104 000 tokens** at C5: stop and ask before qualify (CHK §4).
3. **qualify** writes any failure record: stop and report (RT1 §4).
4. **`UNRESOLVED`** capacity: stop. Copy `estimate-failure.json`, `capacity-<m>.json` and the replicate bundles, and read `share_time_at_k`. A low share means the client could not hold k = 16: a load-generator limit, not a server number (ADD §11.3, §11.6).
5. **`CAPACITY_REPLICATES_DISAGREE`** (replicates more than 5 % apart): estimate stops before DEADLINE-CAL and freeze refuses. Stop and report; B2 is not confirmed, and the reviewer decides before DEV (AMD B2; ADD §11.3).
6. **`CHECK_PROBE_HARD_OVERLOAD`**, including `CHECK_PROBE_EXCEPTION: <type>`: no `estimate.json`; stop and report. `CHECK_PROBE_FAIL_RECORDED`: continue and log (AMD B2 X1; ADD §11.3).
7. **`CLIENT_TIMEOUT_UNCONFIRMED`**: the campaign stops. Do not resume. Report λ/μ̂(16), the admission trace and the timed-out request's timings. Run `resolve-unconfirmed-stop` only after the reviewer has read them (ERR §1; ADD §11.6).
8. **`CLIENT_TIMEOUT_CONFIRMED_STOP`**: the run is PARTIAL, class B. L4 continues if the checks pass. Not rerun (D4 §2.3; RL L5).
9. **Local run failure** (warm-up timeout, warm-up request failed, attempt ceiling, engine not warm, drain failed): L4 quiescence checks; continue if they pass. **3 consecutive failures**: PARTIAL stop (`CONSECUTIVE_RUN_FAILURES`). `POST_FAILURE_CHECKS_FAILED`: `stop-owned`, then `resolve-unconfirmed-stop` (rc 0, a new `<n>.json`) before any `collect` (ADD §6, §8).
10. **Rerun (RL L5):** only `WARMUP_TIMEOUT`, once, at the end of the campaign, same seed. Never a run that failed after measurement started.
11. **Budget:** `BUDGET_CEILING_EXCEEDED` stops the stage. Never restart a running stage over a cap. An overrun found at the final check is kept, and the next authorization covers it (RL L8; ADD §2). A rehearsal stopped by its cap is INCONCLUSIVE (ADD §9).
12. **Whole-rental cap reached (proposed):** stop the running stage (SIGTERM, billed at its elapsed time, RL L8.4). Go straight to C10–C12 (export, copy, `verify-copy`). Terminate only after `COPY_VERIFIED`.
13. **During collect:** no `rsync`, `tail -f` or `paper1ctl status` on the campaign directory from another session. A process that refers to it at the moment a run fails makes the quiescence checks fail (ADD §7).
14. **Not stops (report after the run):** `record_age_max_ms` above 30 000 ms (D4 §7); an M4 FAIL on a run (DR4 §4: "fix before DEV"); a SAMPLER_PAIR INCONCLUSIVE (RT1 §3).

## 8. Before the rental: dry-run of the whole rental-day sheet (item 8)

| Step | What | Where | Expected time (source) | Acceptance |
|---|---|---|---|---|
| D0 | Write the pilot-2 rental-day sheet: every command from C1 to C13, L1 a–e, and the item-6 offline scripts, as one script set (as SHEET §16, "One script set") | Mac | TO DETERMINE | reviewed before the dry-run |
| D1 | Dry-run of every command, with its exact flags and paths, in the image container against the T3 fake vLLM, as for T9 (`docs/evidence/t9-2k-dryrun-2026-11-30/`) | Mac, image 2k container (Option B) or the **new image** (Option A) | T9 dry-run: 3 h 54 min (its README, "Hard-cap path" line). A rental-day dry-run with qualify, estimate, freeze, rehearsal, reduced collect and export: TO DETERMINE | every step rc as expected; M8 rule: any manual step is a finding |
| D2 | Mac-side steps on the dry-run export: `verify-copy`, report, diagnostics, the item-6 scripts, `timing-prior` | Mac | TO DETERMINE | rc 0; negative checks rc 2 |
| D3 | The renting rule of 2026-11-30 (SHEET §16) | — | — | the researcher's "go" |

Cost: 0 USD (Mac). Option A adds a build, T8 and T9 before D1.

## 9. Total time and cost against the reviewer's estimate

| | Expected time | USD at 2.19/h | Reviewer's estimate |
|---|---|---|---|
| Before collect (setup, L1, qualify, estimate, freeze, rehearsal) | 26 656 s ≈ 7.4 h central (sum of §7.2 rows) | 16.2 | — |
| Option A, whole rental | 14.3 h central / 15.1 h slow | 31.2 / 33.2 | **about 7 h, 15–20 USD** |
| Option B, whole rental | 17.5 h / 18.7 h | 38.3 / 41.1 | |

**The reviewer's ~7 h is about the time before collect alone.**
- qualify is measured at 2 h 43 min, and B3 item 16 says M* does not change it.
- estimate at M* is about 2.5–2.9 h (§3).
- Setup was 1 h 15 min on rental 1.
- Any collect then adds 4.7–10.3 h.

To fit 15–20 USD the table would have to lose most of collect; that is a design change, so this draft does not propose it. Sizes of possible cuts in Option A, for the reviewer only (central):
- K01 seed 47: −2 588 s;
- E1-P05 seed 47: −2 664 s;
- single-seed RHO040 and RHO075: −1 071 s together.

## 10. Open points for the reviewer

1. **Option A needs code; Option B does not.** The image-2k contract accepts only the 26-run table (CON `:1236-1240`, `:1293-1297`). 3B K16 is not in it. The rehearsal base cells need NOSAMPLER and PILOT-E6 (REH `:45-50`). Option A = a run-table amendment + `src` change + new image + T8 + T9 (about 6.7 USD). Option B = the 26 frozen runs, about 17.5 h.
2. **Budget versus balance.** Option A is expected to cost 31–33 USD and Option B 38–41 USD, against a 41.81 USD balance. A whole-rental cap with at least 50 % margin is not possible without a top-up (to about 55 USD for Option A) or a smaller table. BS B5 (a) no longer bounds the rental (the sum of the hard caps is about 75 USD). Choose: researcher watch, or B5 (b) enforcement, which needs code.
3. **L1 acceptance after D4.** ADD §11.6 has a third condition: 2 × rate × persist p99 ≤ 0.25. On T9's network volume (p99 95–376 ms) it would fail at 1.6 rps (0.31–1.22). D4 §7 says that with D4 the lag acceptance no longer depends on the disk. Confirm that condition 3 is dropped. Also say which "ceiling" counts: `harness_ceiling_requests_per_s` is a persist-bound 6.6 rps on the network volume (T9), only 1.2× above 3 × 1.88; the client ceiling is 128 rps.
4. **τ̂ at 0.75.** Item 6 asks for it, but item 5 has no long run at 0.75. DR4 R4.6 takes τ̂ from two long runs (0.75 and 0.92). The ways out:
   - add OPEN-DEV-LONG RHO075 (+5 848 s; it also makes PILOT-E6 possible, +1 300 s);
   - reuse rental-1 τ̂ = 5.96 (old caps; B3 item 19 says τ in completions is not changed by stretching time, but the distribution of S changes);
   - drop it from item 6.
5. **Seeds.** For CL-MIX1, item 5 does not say two seeds; this draft keeps 11 and 47 as in RT1. E1-P05 has two seeds in the contract; one seed would save 2 664 s.
6. **E1-P05 warm-up margin is 1.45×** (1 240 s expected against the 1 800 s floor; B3 item 7), below the 1.5× of RL L6/L8. Without a prior the gate does not check it. Accept it (a timeout gets one L5 rerun at the end, at a cost of about 2 600 s more)? Or does it need a signed floor change before the rental?
7. **Highest planned open-loop rate** for L1 is unknown before estimate. This draft uses 0.80 × λ̂_cap(3B) at 2.02–2.35 rps (scaled from rental 1). If 3B at M* turns out faster than about 2.75 rps, the 6.6 rps persist-bound field would fail the 3× test (0.80 × 2.75 × 3 = 6.6). Fix the planning bound before the rental.
8. **3B closed-loop rates are assumptions** (no measured 3B closed-loop run). 7B λ̂_cap at M* is a range (1.10–1.50, AMD A2 and B3 §0), not a measurement.
9. **Sampler pair** (§5.3): kept in Option B by the contract; drop proposed in Option A. It is the only sampler-off measurement in campaign v4.
10. **Sources that conflict or are out of date:**
    - GUIDE "Giá trị hiện hành" still lists qualify 7 200 s / 5 USD, estimate 14 400 s / 10 USD, rehearsal 2 700 s / 2 USD and a balance of at least 90 USD. AMD B3, ADD §9 and REH replace these: 15 600 s / 10 USD for the rehearsal, at least 21 600 s / 14 USD for estimate, and at least 1.5 × 9 900 s for qualify.
    - The 21.29 USD bill of rental 1 is in the reviewer's context. The evidence note has only 19.23 USD (a lagging read) and "about 21.3 USD" (9 h 45 min × 2.19).
    - The rental-1 qualify duration: 2 h 43 min from the log against the reviewer's "~3 h".
11. **Collect authorization value.** This draft proposes 48 600 s for Option A, below the signed pilot authorization of 86 400 s / 55 USD (GUIDE; AMD B3 keeps that per-authorization value for collect). Confirm that a lower authorization is wanted.
12. **Not verified:** the share of time at c = 16 on a real engine (0.99 assumed from T9); the per-run overhead under M* (60 s assumed; about 33 s on rental 1); how many prompts recur across runs for N reproducibility. (The T9 M5 limit of about 59 rps was located by K4, `docs/evidence/k1-k5-2026-12-02/`: it is the test's fake engine writing its trace under a lock, not the client path or the admission collector; it does not bound pilot 2.)

## Sign-off

| Role | Name | Date | Choice |
|---|---|---|---|
| Reviewer | | | |
| Researcher | Nguyen Quang Tuan (quangtuanitmo18) | | |
