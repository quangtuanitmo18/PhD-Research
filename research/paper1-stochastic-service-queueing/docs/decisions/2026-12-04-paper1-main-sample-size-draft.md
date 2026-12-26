# Paper 1 decision record (SIGNED, revision 4): main-campaign sample sizes after pilot 2 (2026-12-04)

- **Status:** **SIGNED** revision 4. Accepted by the reviewer with the closing rulings of §6D.12 (2026-12-04); signed by the researcher on 2026-12-05 (§12), after the erratum was completed. The signed text is this file at the commit that records the signature; any later change is an appended amendment. Category B: it changes n, seeds, floors and run tables of signed records.
  - Order: this draft → the reviewer → the researcher's signing phrase → code. **No code, config, image or pod** follows from this file before the signature.
  - **Nothing is signed until the erratum is complete** (`docs/decisions/2026-12-04-paper1-pilot2-delegation-erratum.md` §4): the erratum is complete (delegation 2026-12-04; C0 rule and supervisor e-mail date 2026-12-05).
  - Per DR-4 R4.11, the sample-size record is signed after the pilot and before DEV.
- **Revision 1:** commit `78705fd`. **Revision 2:** commit `68bc7e2`. **Revision 3:** commits `3fc7548` (§6A), `60abf39` (§6B), `8512e86` (§6C). **Revision 4:** the commit that adds §6D.
- **Revision 2** applies the reviewer ruling of 2026-12-04 ("Make revision 2 with the decisions below. Still no code"). **Revision 3** adds decision (e), sealed FINAL (§6A), as ruled on 2026-12-04, and recomputes time and cost without a pod-billed freeze. Its second commit adds the reviewer's Paper B provisions PB1–PB3 (§6B, no extra GPU time) and the correction of §6A.9; its third adds the rolling balance rule (§6C). **Revision 4** writes in the reviewer's ruling on revision 3 (§6D, "Make revision 4. Still no code"). The changes are listed in §11.
- **Evidence:** `docs/evidence/sample-size-planning-2026-12-04/` (README §1–§16). The planning harness is accepted by the reviewer as planning evidence. Pilot data are PILOT_ONLY: nothing frozen is fitted or tuned on them.
- **Unchanged:** hypotheses H1–H4, the six E3 loads, the frozen tolerances (mean 0.10, p95 0.15, p99 0.20, deadline 0.05), both models, E6.

## 1. Why

Pilot 2 (2026-12-03/04, 26/26 runs) gave two readings that bear on n:
- **τ̂ at 0.92 is unstable.** It is `TAU_UNSTABLE` at ρ 0.92 (86.5, n_eff 32), as in pilot 1, so rule 2 of the R4.6 allocation addendum would apply.
- **The seed-to-seed spread sets the interval, not the run length.** The planning rehearsal shows that per-run errors vary across seeds much less than the within-run p99 projection of R4.7 assumes, provided each model is simulated on the run's own schedule (R4.5). The per-request W correlation between a 16-slot model and the measured pilot-2 run at 0.92 is 0.988.

So completions move from long runs at low loads to more seeds at the top loads.

## 2. The design (researcher's choice; revision 2 as ruled by the reviewer)

| Item | Signed now | Adopted in this draft | Label |
|---|---|---|---|
| E3 loads 0.20, 0.40, 0.60 | 6 seeds × 2 000 | **6 seeds × 1 000** (A1 passed, §3) | S2 |
| E3 load 0.75 | 6 seeds × 10 000 | **6 seeds × 5 000** (A2 passed, §3) | S3 |
| E3 loads 0.85, 0.92 | rule 2: 6 seeds × 10 333 | **8 seeds (11, 29, 47, 83, 89, 97 + reserve 103, 107) × 10 333**. The remainder under the cap (6 672) is not used. | S4 |
| CL-MIX1 K01 (7B) | seeds 11, 29 TRAIN, 47, 61 SELECTION × 2 000 | **TRAIN seeds 11, 29 × 1 000; SELECTION seed 47 × 800** (kept so that the M3 selection and the R3.7 side check keep c = 1 rows); seed 61 removed | S1 |
| CL-MIX1 K16 (7B) | 4 seeds × 1 000 | **TRAIN seeds 11, 29 × 10 000; SELECTION seeds 47, 61 × 1 000** | S5 |
| Closing capacity check | none | §5 S6 | S6 |
| Capacity sensitivity | none | §5 S7 | S7 |

Everything else stays as signed: E1-min (1 750, P05 at 250 by A4), CL-MIX1 K02–K12, OPEN-DEV, DEV-3B, E5, E6.

Totals:

| Stage | Runs | Completions |
|---|---|---|
| E3 | 40 | 18 000 + 30 000 + 165 328 = **213 328** (≤ 220 000) |
| CL-MIX1 7B | 23 | 2 800 + 16 000 + 22 000 = 40 800 |
| Main campaign, contract count | **112** | **335 878** |
| S6 closing runs (outside the run table, like CAP-QUAL) | 4 | about 6 544 |

## 3. Adoption rules and their result

- **A1 (S2).** S2 holds at a load only if every half-width in evidence §4a at 1 000 per run is at most half its tolerance (e_ET 0.05, e_p95 0.075, P(T ≤ d₀) 0.025). **Result: holds at 0.20, 0.40, 0.60.** The largest values are 0.028, 0.017 and 0.016.
- **A2 (S3).** S3 holds only if the p99 half-width at 0.75 with 5 000 per run is at most 10 %. **Result: holds (L1 0.081), and S3 is adopted.** If it had failed: 0.75 at 10 000, 0.85 and 0.92 at 10 000 with eight seeds at 0.92 only, E3 218 000.
- **A3 (gate on S11, ruled 2026-12-04).** S11 on the frozen chain stays a gate before DEV. **If any S11 half-width exceeds the planning half-width of the same cell (evidence §4a–§4c) by more than 1.5 times, work stops and is reported** before DEV.

## 4. Floors and rule replacements (blocking conflicts B1, B2 resolved)

**B1, floors (option (a), ruled).**
- New values:
  - the ordinary per-run floor is **1 000 at E3 0.20, 0.40 and 0.60**, and stays 2 000 elsewhere;
  - **E3:0.75 leaves `tail_cells`** with a per-run floor of **5 000**;
  - the tail cells are E3:0.92 (10 000) and E4 (unused).
- Basis (planning evidence, `s11-planning-full.json`):
  - p99 half-width with 6 seeds: at most 0.084 at 1 000 per run (0.20–0.60), and 0.081 at 0.75 with 5 000;
  - the p99 tolerance is 0.20.
- Without this change, p99 at those loads would carry `INSUFFICIENT_COMPLETIONS`, a blocking flag (`analysis/main/uncertainty.py:80-98`, `:940-971`), and no model could be adequate there.
- This replaces the floor clauses of DR-4 R4.8 and of the R4.6 addendum rules 1, 3 and 6 for these cells. The signed files are not edited.

**B2, rule 2 and rule 7 of the R4.6 allocation addendum, replaced for this case.**
- When the pilot 0.92 is `TAU_UNSTABLE` (pilot 2), 0.85 and 0.92 take **8 seeds × 10 333**, and the remainder under the cap is not used.
- The choice is a judgment on the planning evidence (§5 S4), not the R4.8b projection.
- Reserve seeds 103 and 107 are **activated by this record before FINAL** (DR-4 R4.3).
- Wording that follows:
  - q = 8 at 0.85 and 0.92;
  - t₀.₉₇₅,₇ = 2.3646;
  - sign-flip minimum p = 2/2⁸;
  - A-1 Fig. 6 "pooled over the eight FINAL runs at 0.92".
- The FINAL assets have no runs for 103 and 107 yet; they are rebuilt from the signed record.

## 5. S4–S7, and the declarations before FINAL

**S4 (numbers, evidence §4c).** Half-widths with 8 seeds and the schedule held fixed:

| Load | L1 e_p99 | M3-online e_p99 | M3-oracle e_p99 | L1 e_ET | M3-online e_ET |
|---|---|---|---|---|---|
| 0.85 | 0.107 | 0.061 | 0.005 | 0.018 | 0.012 |
| 0.92 | 0.195 | 0.076 | 0.005 | 0.044 | 0.029 |

**S5 / μ̂(16) (ruled: K16 TRAIN seeds 11, 29 at 10 000 each).**
- About **16 000 completions at c = 16 in TRAIN**: 2 × (10 000 − 32) × 0.81, the share of K16 completions at c = 16 outside the ends in pilot 2.
- Wald relative SE 1/√16 000 = **0.79 %**; **95 % interval ±1.55 %**.
- Batch-means SE (descriptive, ruled to be reported beside the Wald one). In the planning world (evidence §9), with one run of 10 000 at k = 16:

| Measure | Relative SE |
|---|---|
| Wald | 1.00 % |
| batch means, 20 equal-time batches | 0.47 % |
| true spread over 40 runs | 0.50 % |

  - The world has regular departures and no server noise, so there Wald is conservative by about 2×.
  - On the real host, server noise and drift add to the batch-means value; the qualification replicates of pilot 2 differed by 2.4 % (3B).
- Effect on the errors at ±1.55 % (interpolated, evidence §4d), at 0.92:

| Model | −1.55 % | +1.55 % |
|---|---|---|
| L1 e_ET | about +19 pp | about −9 pp |
| M3-online e_ET | about +11 pp | about −7 pp |

  So some 0.92 verdicts can still be `CAPACITY_SENSITIVE`, far fewer than with S5 of revision 1 (±3.1 %).

**S6, closing capacity check (ruled).**
- Two closed-loop k = 16 replicates per model after the model's last FINAL run, in the same rental, before pod release.
- **Same seeds and protocol as the opening qualification replicates** (`nvidia_capacity_qualification.py` seeds 1101, 1102; TRAIN pool; mark-balanced; ≥ 1 600 at c = 16), so the drift is a **paired difference**.
- The reference is the opening value.
- Results go to their own path, never to the qualification files.
- Descriptive. A closing-versus-opening difference above 5 % is reported and never acted on: FINAL is kept and nothing is refitted.
- Authorized through the standing authorization, not in person.
- No FINAL prompt is used.
- The implementation plan compares two forms and takes the one with the smaller change:
  - (i) a post-FINAL stage with its own scope;
  - (ii) closing cells inside the FINAL collect.

**S7, capacity sensitivity (ruled).**
- **Interval:** Wald, μ̂(16)(1 ± 1.96/√D₁₆), stated as ignoring serial dependence and server noise. The batch-means SE is reported beside it, descriptive.
- **Perturbation:** a uniform speed factor applied to every model:
  - all μ̂(c) for L1 and L1-const;
  - the service-time kernel for M3 (online and oracle).
- Verdicts at 0.85 and 0.92 are recomputed at both ends of the interval, and again with the closing-to-opening capacity ratio of S6.
- Each verdict is labelled `ROBUST` (same verdict at every perturbation) or `CAPACITY_SENSITIVE`.
- The labels go to the reproducibility package and one sentence of the text. **A-1 is unchanged.** The primary verdict is never changed by S7.
- The stationary λ_max is not recomputed.

**Declarations before FINAL (written here):**
1. `TAU_UNSTABLE_AT_TOP_LOAD`: the pilot τ̂ at 0.92 is unstable in both pilots.
2. `P99_AT_TOP_LOAD_MAY_BE_INCONCLUSIVE`: p99 at 0.92 may come out INCONCLUSIVE. The planning half-width of L1 e_p99 there is 0.195 with eight seeds.
3. **H2 at 0.85 may be rejected for lack of precision.** The planning half-width of the H2 contrast at 0.85 with eight seeds is **0.044**. If the interval of Δ at 0.85 contains 0, the paper reports the interval and this planning half-width. There is no design change.
4. One descriptive figure at 0.92: windowed mean waiting time against time, measured and each model on the same schedule. Reproducibility package unless A-1 is amended.

## 6. Freeze wait, rehearsed (ruled: "state the expected wait from that, not 6 h assumed")

**Revision 3:** the rental no longer waits for the freeze. Decision (e) of §6A applies, and options (a)–(d) below are not taken. The 91 h stays the expected Mac time of the freeze.

The parts of the freeze that exist as frozen code were rehearsed on this Mac with planning data (evidence §8, `scripts/freeze_bench.py`): an M4 with 10 cores, 8 workers, the v4 output cap M* = 1 024, synthetic rehearsal truth.

| Part | Measured | At DEV size |
|---|---|---|
| `fit_length` (1 920 TRAIN rows) | 0.70 s | seconds |
| `fit_service`, four families | 0.005–0.20 s each | seconds |
| Online CRPS per SELECTION row, in a pool of 8 | gamma 177 s, lognormal 32 s, token_linear 31 s, weibull 22 s; **262 s CPU per row for all four families** | — |
| SELECTION rows scored (b3: ≤ 500 per run) | — | OPEN-DEV 9 runs × 500 + CL-MIX1 K02–K16 10 runs × 500 + K01 seed 47 × 500 = **10 000 rows** |
| **Family selection, wall time** | 262 s ÷ 8 workers = 32.8 s per row | **≈ 91 h** |

**Expected freeze wait: about 91 h on this Mac**, not 6 h.
- It is dominated by online CRPS at M = 1 024. The gamma family alone is about 68 % of it.
- This is a lower bound for the family-selection step. A Duan-corrected second pass (`select_service_family_v4` step 2) or the round-6 re-score can add up to one more pass.
- The v4 glue between the steps (S10 wiring) does not exist and was not timed.

What this means for the rental: a pod held idle through the freeze costs about **91 h × 2.19 ≈ 200 USD**, more than DEV collect itself. That is a design decision this record does not make. The options, for the reviewer and the researcher:

| Option | Freeze wait billed on the pod | Risk / change |
|---|---|---|
| (a) pod waits | ≈ 91 h, ≈ 200 USD | none |
| (b) stop the pod during the freeze | disk only | the GPU may be taken. A new host runs E0 + CAP-CAL (≈ 5 h) and must pass the 5 % λ̂_cap test of R4.12, or be replaced before FINAL. |
| (c) run the CRPS selection on a rented many-core CPU machine | the pod still waits, but for less time: hours, if the machine is ≥ 64 cores | a new billable resource, and the code must run there (no source change). Not measured. |
| (d) a smaller b3 subsample, for example 192 rows per run | ≈ 37 h | changes the signed b3 (Category B). The CRPS record measured P(same winner) 0.976 at 192 rows under a misspecified truth. |

## 6A. Decision (e): sealed FINAL (reviewer ruling, 2026-12-04; revision 3)

**Decision (e), as ruled.**
- FINAL collection does not depend on the frozen models: loads, seeds, sizes and schedules are fixed before DEV.
- So FINAL is collected directly after DEV on the same pod.
- FINAL stays unread by any model analysis until the model manifest is frozen.
- The freeze then runs on the Mac at no GPU cost, however long it takes; about 91 h by §6.
- Options (a)–(d) of §6 are not taken.

The conflict table, with `path:line`, is in evidence `outputs/sealed-final-conflicts.md`. It was read-only at `14006f2`. The code gates C1, C3 and `open_final_gate` were re-read by the main session.

### 6A.1 Conflicts: rules and code that tie FINAL collection to the model freeze

**Records (signed files are not edited; each sentence is read through this record once signed):**

| Record | Says today | Under (e), read as |
|---|---|---|
| DR-1 common rules `:24`, `:184`; DR-2 Q2 `:47`; DR-4 §11 `:260` | "FINAL is opened once" | unchanged; "opened" is defined in 6A.2 |
| DR-1 H1b `:81` | the prediction is "written into the freeze record before FINAL" | "…before FINAL is **opened**". Better: SCV₁ (TRAIN CL-MIX1 k = 1, seeds 11, 29) is computed in the pre-FINAL gate (6A.4) and its predicted sign written down **before FINAL is collected**. That needs a few lines of code; H1b has none today. |
| DR-2 R4.6 `:165-168` | 3B parameters frozen "before E5 FINAL-3B is **run**" | "…before E5 FINAL-3B is **opened**" |
| DR-4 R4.12 `:205-213` | "Preferred: DEV, **freeze** and FINAL on one rented host" | "DEV and FINAL in one rental, without release"; the 5 % λ̂_cap requalification applies only if the pod is lost between DEV and FINAL |
| DR-4 §5 `:118-119` (top-ups "only before the freeze, never FINAL") | — | top-ups run **before FINAL collection** (6A.4); after FINAL collection there are none (6A.5) |
| WP5 G5 = INCONCLUSIVE `:126` ("one additional OPEN-DEV collection may be planned") | — | **Superseded by 6D.2 c (same pod only).** Revision 3 read: under (e) that collection would follow FINAL collection on a new host. **Rule proposed:** it is allowed only with an E0 + CAP-CAL requalification within 5 % of the DEV λ̂_cap; FINAL stays unread; otherwise M3 stays descriptive (6A.5) |
| Deadline-grid binding O2 `:110-117` | the frozen deadlines are checked against the FINAL grid **at collect** | checked at the analysis gate when FINAL is opened (code below) |
| Order A, chat decision 2026-11-15 (`docs/plans/2026-11-15-paper1-v4-s6-contract-plan.md:223-227`) and code comments `nvidia_commands.py:5375-5377`, `:7047-7048` | 7B MF → DEV 3B → 3B MF → one FINAL scenario freeze | **replaced by (e).** The new pod order is in the table below. "7B MF signed before any 3B fit" is kept on the Mac. |
| Sample-size draft §6 options (a)–(d) | — | superseded by (e) |

New pod order under (e):

| # | Step |
|---|---|
| 1 | qualify, estimate (CAP-CAL, DEADLINE-CAL, 7B) |
| 2 | scenario freeze (SF) dev, then collect DEV-7B |
| 3 | estimate 3B, SF dev-3b, then collect DEV-3B |
| 4 | DEV export and copy, then the pre-FINAL gate on the Mac (6A.4), then top-ups if any |
| 5 | FINAL SF (equal to the DEV SFs, existing check C8) |
| 6 | collect E3, E6, E5 |
| 7 | S6 closing check |
| 8 | export, `COPY_VERIFIED`, release |

Then, on the Mac: 7B MF (signed), then 3B θ fit, then 3B MF (signed), then FINAL is opened.

The 2026-10-13 runbook §10 (`:281-283`) already described a same-session sealed-FINAL workflow. It is precedent, not authority.

**Code that blocks (e) today (`src/paper1/`, guardrail 4; Category B; then a new image):**

| # | Where | What it does | Change under (e) |
|---|---|---|---|
| C1 | `nvidia_commands.py:6908-6931` (candidate main manifest) | a FINAL scenario freeze needs a verified 7B model-freeze bundle | removed from the pod side |
| C2 | `nvidia_evidence.py:2118-2131`, `:1854-1869` | the FINAL main manifest must carry `model_freeze_receipt_sha256` and the MF evidence | optional or removed for FINAL |
| C3 | `nvidia_commands.py:7441-7466` | FINAL collect re-verifies the MF and the O2 deadline equality | removed from collect; O2 moves to the analysis gate |
| C4 | `nvidia_commands.py:7035-7056` | the 3B MF receipt is sealed into the FINAL manifest | removed; the 3B receipt is bound on the analysis side |
| C5 | `nvidia_commands.py:5633-5662`, `nvidia_contract.py:1360-1368` | E5 runs are refused without the 3B receipt | removed; same binding on the analysis side |
| C12 | `tests/test_nvidia_v4_execution_gates.py:57, :105, :135`; `tests/test_nvidia_v4_dev_7b_copy_check.py:115, :164, :170`; `tests/test_nvidia_remediation_audit.py:3951` | pin today's order | change after signature |
| C13 | the image | C1–C5 are pod code | **a new image build and its T9 cycle** (billable; approval). It can ride the rebuild already needed for the sample-size code of §9. |

- Kept unchanged, because they are the (e) invariants:
  - C6: FINAL only from a SIGNED sample-size config;
  - C7: no scenario freeze once FINAL artefacts exist;
  - C8: the FINAL SF equals the DEV calibrations;
  - C10: FINAL runs are written to `sealed-final/`, and the release excludes it.
- Not a shortcut: the FULL_STUDY `nvidia-campaign-v4-main` campaign skips the MF checks, but it always refuses E5 and skips the DEV-equality check.
- Inferred, not verified: under today's order A, `evaluate_final` needs the FINAL schedule hashes inside the frozen MF bundle (`analysis/main/evaluate.py:374-378`), while those hashes come from the FINAL SF, which needs the MF. That is a cycle. Under (e) it disappears, because the FINAL SF exists before the MF. One fixture test would confirm it.

### 6A.2 Definition of "opened", and what may touch sealed data

**FINAL is opened** when any FINAL row is read by an analysis that involves a model, a fit, a selection or a hypothesis. FINAL is opened once, after the 7B and 3B model manifests are frozen and their receipts verified.

**Allowed on sealed FINAL data:**

| Operation | Allowed | Shows only |
|---|---|---|
| collect-side verification on the pod (`paper1ctl verify`, capture status) | yes | schema, ids, counts, status, timestamps, drain, errors |
| measurement checks M1–M9 per run | yes, as PASS / FAIL / NOT_COMPUTED with counts | no S, W, T, N statistics (no means, quantiles or CDFs) |
| export, copy, `verify-copy`, SHA-256 of the archive and inventory | yes | digests and sizes |
| backup and second copy | yes | — |
| any statistic of S, W, T or N; any fit, score, selection, verdict, figure | **no**, until opened | — |

Today `measurement_report_v4` and `diagnostics_v4` read TRAIN and SELECTION only. No tool runs M1–M9 on FINAL runs yet; a FINAL-mode measurement report that prints only outcomes and counts would be new code, and is optional. Not verified: whether `paper1ctl collect` or `status` prints any FINAL outcome statistic in its logs. It must be checked before FINAL, and silenced if it does.

### 6A.3 Seal mechanics

1. After the FINAL export, the FINAL archive is copied and verified (`COPY_VERIFIED`), and its SHA-256 and the `sealed-final/` inventory digest are recorded in the rental record.
2. The model-freeze record (7B, and 3B) cites that SHA-256 and states that no FINAL row was read before the freeze.
   - Proposed: the MF receipt **commits to the sealed-final inventory digest**, so that the data opened are provably the data sealed.
3. The analysis refuses FINAL without the frozen manifest. **It already does:**
   - `load_rows` reads FINAL only through `open_final_gate` (`analysis/preregistered/campaign_rows.py:73-82`, `:276-281`), which verifies the frozen bundle and the receipt digest;
   - every fit calls `require_split` (`analysis/main/length_model.py:23-37`), which raises on any FINAL row;
   - the adapter checks the FINAL schedule hashes before reading FINAL (`analysis/adapter/final_bundles.py:61-95`);
   - `evaluate_final_from_files` loads the frozen bundle first (`analysis/main/evaluate.py:3838-3850`).

   **Missing on the analysis side:** the O2 deadline check and the 3B-receipt binding for E5. Both are on the pod today (C3, C5) and must move to the analysis gate before the pod checks are removed.
4. Opening is logged once, with the time, the receipts and the archive SHA. A second opening is refused or recorded as such.

### 6A.4 Fast pre-FINAL gate (rehearsed)

Purpose: run every DEV check whose failure would need more DEV data, while the pod still exists, and run the top-ups **before FINAL starts**.

| Check | Tool today | Rehearsal |
|---|---|---|
| M1–M5, M7–M9, KV-sampler pair | `python -m analysis.preregistered.measurement_report_v4` | pilot 2 (26 runs): **2 s** |
| μ̂(c) precision R2.6, capacity consistency R2.7, M6 trajectory gate, G, τ̂ | `python -m analysis.preregistered.diagnostics_v4` | pilot 2: **58 s** |
| C_adm coverage, R3.12 distinct prompts, R3.8 hazard support | `analysis.preregistered.coverage_gates_v4.coverage_report`: library, **no CLI, no v4 row adapter** | 64 000 synthetic TRAIN rows: **0.02 s** |
| H1b SCV₁ (predicted sign written before FINAL) | none | — |
| WP5 G1–G7 | no gate-evaluation entry point | — |

Evidence: `outputs/pre-final-gate-timing.txt`. Projected to DEV (54 runs, 86 550 completions), the computing part takes about 5 minutes (cap 15 minutes).

The pod waits for:
1. the DEV export and copy (DEV is about 4.6 times pilot 2, so a few GB; minutes);
2. the gate;
3. the reading.

Expected pod idle is **about 0.5 h**, with a cap of 2 h. Top-ups, if a gate fails, follow DR-4 §5: at most one per gate and cell (`MAX_TOP_UPS_PER_GATE_AND_CELL = 1`).

| Top-up | Size | Time |
|---|---|---|
| OPEN-DEV TRAIN seed | 2 000 | ≤ about 1 h |
| CL-MIX1 TRAIN seed | at the cell's size | ≤ about 2.5 h |

Expected 0 h; cap 6 h.

Needed before (e) can run, all of it code after signature:
- a coverage-gate CLI with a v4 row adapter;
- SCV₁ for H1b;
- top-up campaign ids. The v4-dev seeds are fixed (`nvidia_contract.py:1072-1074`), so a top-up needs a new campaign id and config.

### 6A.5 What can still go wrong after FINAL is collected, and what the record says then

| Event (found on the Mac, FINAL sealed) | What the record says |
|---|---|
| M3 not qualified (no eligible kernel, `select_service_family_v4` step 3) or WP5 not `FROZEN_WP5` | M3 is descriptive only; **H2 is not tested** (reported as "not tested", never as rejected); L1 and L1-const are scored as planned |
| WP5 G5 INCONCLUSIVE | **Superseded by 6D.2 c (same pod only, after FINAL and S6; otherwise H2 not tested).** Revision 3 read: the extra OPEN-DEV collection of WP5 `:126` needs a new rental and host. Allowed only with requalification within 5 % of the DEV λ̂_cap. Otherwise M3 stays descriptive. FINAL stays unread either way. |
| R2.7 capacity inconsistency or an R2.6 failure missed by the gate | stated as a limitation of L1 / L1-const at the affected levels; no new FINAL |
| a measurement check fails on a FINAL run (M1, M5, M9) | the run's verdict contribution follows the signed check consequences (DR-4 §4); no rerun of FINAL |
| a defect in the frozen chain found after opening | the fix is reported and both results are shown; no model is refitted on FINAL (DR-1 `:132`) |
| the 3B MF fails to freeze | E5 / Table 4 is reported as not evaluated; the 7B results stand |
| the pod is lost during FINAL | runs already collected stay sealed. A new host requalifies within 5 % (R4.12), and the missing FINAL runs are collected from the same schedules. |

Nothing in this table reads FINAL to decide what to do.

### 6A.6 Time, cost, caps and balance under (e)

These replace §7 for the rental.

| Part | Expected h |
|---|---|
| Setup, qualify, estimate, rehearsal (pilot-2 actuals) | 6.2 |
| DEV collect (7B and 3B) | 43.6 |
| DEV export and copy, pre-FINAL gate (pod idle) | 0.5 |
| Top-ups | 0 (contingent) |
| FINAL collect (E3 58.4, E5 5.9, E6 3.4, S6 1.2) | 68.9 |
| FINAL export, copy, verify, terminate | 1.0 |
| **Total** | **≈ 120.2 h ≈ 263 USD** at 2.19 USD/h |
| Model freeze and FINAL scoring | on the Mac, no GPU cost (6A.7) |

| Stage | Cap h | Cap USD |
|---|---|---|
| setup C1–C5 | 2.5 | 5.5 |
| qualify | 5.2 | 11.4 |
| estimate | 5.3 | 11.6 |
| rehearsal (code) | 4.33 | 9.5 |
| DEV collect | 56.7 | 124.2 |
| DEV export and pre-FINAL gate | 2.0 | 4.4 |
| top-ups | 6.0 | 13.1 |
| FINAL collect | 89.6 | 196.2 |
| export reserve | 3.0 | 6.6 |
| **Whole rental** | **174.6** | **≈ 382 USD** |

**Balance checks per stage: replaced (revision 4, ruling item 9).** The only binding balance rule is the rolling rule of §6C with the amendments of 6D.9. The figures that stood here (≈ 162.1 USD before DEV; ≈ 202.8 USD before FINAL, ≈ 216.0 USD with top-ups; a starting balance of ≈ 313 USD) are kept in the history of this file and no longer bind. The stage spend caps in the table above stay.

### 6A.7 FINAL online CRPS on the Mac at M = 1 024 (projection; off the critical path)

Rows: b3 scores at most 500 rows per run.

| Stage | Runs | Rows |
|---|---|---|
| E3 | 40 | 20 000 |
| E5 | 12 | 6 000 |
| E6 | 6 | 3 000 |
| **Total** | 58 | **≈ 29 000** |

FINAL scores the winner and B0, and B0 is `token_linear` (`analysis/main/service_model.py:598`). Per-row cost is from the freeze bench (pool of 8; evidence §8).

| Winning family | Winner alone | Winner + B0 |
|---|---|---|
| gamma | 178 h | **209 h** |
| lognormal | 32 h | 63 h |
| weibull | 23 h | 53 h |
| token_linear (= B0) | 31 h | 31 h |

Not verified: real rows, E5 scored with the 3B kernel at the same cost, and the Duan or round-6 extra passes.

### 6A.8 Faster CRPS prototype (option b4; off the critical path; no adoption)

Evidence: `crps-b4/` (README with method, error budget, reproduce commands and SHA-256 of every file). The code lives outside `analysis/main/`; nothing under `src/`, `analysis/`, `tests/` or `configs/` changed.

**Method.**
- CRPS = ∫F² + ∫S², in t = log s, on a fixed composite Gauss–Kronrod 7/15 grid, with a breakpoint at log y.
- Every online mixture is a scale mixture (one shape; the scale varies with N). So each component is the same base CDF shifted in log s. Only the components whose CDF is not yet 0 or 1 at a node are evaluated (truncation 1e-17); the parts outside the support are added in closed form.
- Gamma uses a cubic-Hermite table of P(k, e^v), checked at every cell midpoint (largest error 3.5e-14).
- Error budget per row: Σ|K15 − G7| + the current routine's tail bound + truncation + table term, against the 1e-8 s selection cap. The largest budget seen was 4.1e-12 s (gamma).

**Result** (synthetic rehearsal rows built exactly as `scripts/freeze_bench.py` builds them, M = 1 024, 100 rows per family; the current routine is `crps_mixture(..., for_selection=True)`; no pilot or FINAL row is read):

| Family | Current, s per row (single process, 4 rows) | b4, s per row | Speed-up | Largest abs difference | Current error estimate, largest |
|---|---|---|---|---|---|
| token_linear | 19.2 | 0.019 | ≈ 1 000× | 3.5e-13 s | 3.7e-12 s |
| lognormal | 20.3 | 0.019 | ≈ 1 050× | 3.5e-13 s | 3.5e-12 s |
| weibull | 13.7 | 0.054 | ≈ 250× | **3.7e-10 s** | 3.0e-11 s |
| gamma | 105.2 | 0.109 | ≈ 970× | 5.6e-13 s | 3.4e-11 s |

Against the in-pool times of §6 the speed-ups are 440–1 730×. The current routine failed on no row.

**Checked by the main session** (scratchpad script, not part of the evidence):
- b4 re-run on 12 rows per family: bit-identical to the stored values; same per-row times.
- Current routine re-run on row 3: token_linear differs from b4 by 3.46e-13 s (19.1 s per row); weibull by 3.657e-10 s (13.7 s per row).
- Largest differences recomputed from the raw row files: equal to the table.
- File SHA-256 values match the `crps-b4/README.md` table.

**Finding: the current routine is biased on weibull.**
- Its weibull value is higher than b4 on every one of the 100 rows, by 0.85 to 3.66 × 10⁻¹⁰ s (median 1.85 × 10⁻¹⁰ s). That is up to 12× its own error estimate.
- A brute-force check (production CDFs, no windowing, fine grid) on the 10 worst rows agrees with b4 to ≤ 1e-15 s. The current routine is the one that is off.
- The bias is 27× below the 1e-8 s cap and about 10⁻⁹ of a typical CRPS (≈ 0.3 s), so it cannot change a family ranking. But the current routine's error estimate is not a bound for weibull. Root cause not looked for. It is reported here; no change to `analysis/main/` is proposed by this record.

**What b4 would change** (projection only, single process, same synthetic rows):

| Step | Current (§6, §6A.7) | With b4 |
|---|---|---|
| Freeze family selection, 10 000 SELECTION rows × 4 families | ≈ 91 h (pool of 8) | ≈ 0.56 h single process |
| FINAL scoring, 29 000 rows, winner + B0 | 31–209 h (pool of 8) | 0.15–1.0 h single process (gamma winner: ≈ 1.0 h) |

**No adoption.** b4 is option b4 of the 2026-11-13 CRPS runtime record (`docs/decisions/2026-11-13-paper1-crps-runtime.md:85`, marked "not now"). That record defines b4 for lognormal mixtures with a fixed Gauss–Legendre rule; the prototype is wider (all four families, Gauss–Kronrod 7/15), because the ruling asks for every family. Adopting it changes the estimator code path of a signed selection step: Category B, with its own record, tests against the current routine, and sign-off. Before any adoption:
- b4's error estimate needs the roundoff term that the current routine has (16 · ulp); at y = 1 000 b4 reports 2e-14 s against an actual 6.8e-13 s;
- small shapes (weibull or gamma k near 1), other caps, the oracle and `FIXED_LENGTH` paths, the rho families and mixed-shape mixtures must be covered (b4 raises `NotImplementedError` on the last; it has no fallback);
- real rows, and determinism across machines.

Under (e) none of this is on the critical path: the 91 h freeze runs on the Mac at no GPU cost.

### 6A.9 Correction from the PB1 audit: FINAL data that sits outside `sealed-final/`

The retention audit of §6B (evidence `outputs/pb1-retention-audit.md`, gap G7) found FINAL-derived data that §6A.1–6A.3 did not list. Read by the main session at `nvidia_campaign.py:568-582` and `:1984-1990`:
- every run bundle is written twice: to `sealed-final/<run>/` (or `raw/<run>/`) and as a mirror under `runs/<run>/`, which includes `observations.json` (S, W, T, N per request). The mirror of a FINAL run is outside the seal;
- the session admission traces (`logs/admission/`, one per server start, not per split), the vLLM logs (`logs/vllm/`) and the KV sampler files (`logs/kv-sampler/<run>.jsonl`) of FINAL runs are under `logs/`;
- the pilot `post` step extracts the whole archive on the Mac (`p2-mac.sh:357`, as the audit reads it).

So under (e), "sealed" must cover these too. Proposed (code after signature, Category B with the C1–C5 change):
- no `runs/` mirror for FINAL runs, or the mirror written under `sealed-final/`;
- FINAL runs' KV sampler files under `sealed-final/<run>/`;
- a server restart at the DEV/FINAL boundary, so that no session trace or vLLM log mixes DEV and FINAL, and the FINAL ones are moved under the seal;
- on the Mac, extract with `--exclude sealed-final` (and the FINAL logs) until FINAL is opened; the analysis gate of §6A.3 then reads FINAL only from the sealed archive.

Until then, the operations allowed by §6A.2 apply to these files as well: no statistic of S, W, T or N from `runs/<FINAL run>/` or from FINAL logs before opening.

## 6B. Provisions for Paper B (reviewer addition to revision 3, 2026-12-04; no extra GPU time)

**Context, as ruled.** Paper B models how a request's speed changes while other requests join and leave the batch after its admission. Its FINAL is the sealed VAULT-B prompt partition. It may reuse Paper A's data, FINAL included, as TRAIN / SELECTION. Its design follows Paper A's FINAL outcomes, so **no VAULT-B measurement is made in this campaign, and the vault stays sealed.**

### 6B.1 PB1: retention

Evidence: `outputs/pb1-retention-audit.md`. It was produced read-only by a subagent of this session at `3fc7548`. The main session re-checked the items marked "checked" below.

**What the export keeps per run** (pilot 2, measured on the extract: 26 runs, 19 030 completions):

| Item | Kept | Pilot 2 |
|---|---|---|
| admission events (QUEUED, FIRST_SCHEDULED, COMPLETED) with `running_ids`, `waiting_ids`, `preempted_ids`, monotonic ns | per-run segment in `<raw|sealed-final>/<run>/evidence/admission-trace.jsonl`, and the session trace in `logs/admission/` | 57 090 events = 3 × 19 030; every segment byte-equal to its slice of the session trace and to its `bundle.json` digest; `event_seq` contiguous |
| client send, first-token and completion times | `observations.json` | 19 030 of 19 030 |
| input and output token counts, server metrics (`mean_itl_ms` and others) | `observations.json` | 19 030 of 19 030 |
| prompt ids | `observations.json` | 19 030 of 19 030 |
| output text | `evidence/output-text.jsonl.gz` | 19 030 records, all `STREAM_CONTENT` |
| vLLM logs | `logs/vllm/`, **capped at 20 MiB per server start** | under the cap |
| KV sampler | `logs/kv-sampler/<run>.jsonl`, 1 Hz, **wall-clock ns only** | present |

**FINAL path:** FINAL bundles go to `sealed-final/<run>/` through the same writers. The export packs `raw`, `logs`, `manifest`, `qualification`, `sealed-final` and `runs` with no size cap, rotation or sampling (`nvidia_campaign.py:2063-2070`). **Nothing found is dropped at FINAL scale**, with two exceptions that can bite.

**Storage:** about 24.5 KB per completion at the pilot-2 mix, about 30 KB at ρ 0.92. That gives FINAL 6.3–7.7 GB and the campaign 8.4–10.3 GB. The export tar is staged on the same disk, so the peak is about 21 GB of data against the 200 GB pod disk. Not a constraint.

**Gaps.** None needs GPU time. Code changes after signature:

| # | Gap | Effect | Proposed |
|---|---|---|---|
| G3 | **The session admission traces are never sealed.** In pilot 2 all 33 receipts are the initial snapshot: `flush_status IN_PROGRESS`, `complete false`, `captured_count 0`, `trace_sha256 null` (checked by the main session on the extract). The 33 `.confirmed.json` markers are empty. The trace is closed only by `Scheduler.shutdown`; the servers are stopped by SIGTERM / SIGKILL (inferred cause, not tested). | `dropped_count` is never attested. Completeness rests on `event_seq` contiguity and 3 events per request, which held in pilot 2. **This also concerns Paper 1** (the raw-evidence spec's receipt anchor, `docs/plans/2026-11-09-nvidia-raw-evidence-persistence-spec.md:520-522`, does not exist in practice). | Seal each session trace after server stop (receipt from the file: line count, contiguity, SHA-256), and add the export-time check that each segment equals its session slice (the spec's open follow-up; it passed 26 of 26 by hand). Category A if it only implements the spec; the record for it decides. |
| G4 | **vLLM log cap 20 MiB per server start** (`nvidia_runtime.py:2398-2399`, checked); no report check looks for the truncation marker. | At pilot rates (0.55–0.9 MB/h) a session longer than about 23–38 h truncates. The E3 block (about 38 h) may. | Roll over to further parts instead of truncating, or raise the cap to ≥ 200 MiB; add a report check. |
| G5 | **KV sampler rows carry `time.time_ns()` only** (`nvidia_commands.py:8378`, checked). | Cannot be joined exactly to the monotonic engine and client times. | Add `t_mono_ns = time.monotonic_ns()` per row; keep 1 Hz. |
| G7 | FINAL data outside `sealed-final/` | see §6A.9 | see §6A.9 |
| G1 | no per-chunk client times | see PB2 | see PB2 |
| G2 | no per-scheduler-step events (step times, tokens per step, prefill progress) | per-step service rate against batch composition cannot be fitted | optional STEP event per `schedule()` call; size it first, as it can exceed the admission trace. Category B. **Not proposed for this campaign**: it touches the vLLM patch on the measurement path. |
| G6 | warm-up requests appear in `running_ids` of a segment, but their own events are only in the session trace | reconstruction must read the session trace | document it; or record the in-flight ids at the segment mark |
| G8 | output token ids are not kept, only text and counts | re-tokenizing may not round-trip | optional, low priority |

**Two physical copies after the rental:** written into the rental plan as a requirement, not deferred (unlike the pilot-2 second copy, §10 point 3). The Mac has 85 GiB free; the tar, an extract and a backup come to about 30 GB.

### 6B.2 PB2: per-chunk token timing (feasibility; evidence only)

**Today** only the first-token and completion times are recorded (`backends/openai_stream.py:231-270`). The audit confirmed that no per-chunk time is stored anywhere.

**Where it would go** (inferred from reading, at `3fc7548`):

| Step | Where | Change |
|---|---|---|
| record | `src/paper1/backends/openai_stream.py:266-269`, the loop that already stamps the first token | append `perf_counter_ns()` and the cumulative token count per content chunk to two `array('q')` buffers on the request's own thread; no I/O, no lock |
| carry | `src/paper1/backends/base.py:53-69` (`BackendResult`) | one optional field |
| keep | `src/paper1/nvidia_runtime.py:8059-8070` (request worker) | keep the buffers per observation in memory, as `output_texts` is kept (`:8978`, `:9011`, `:9227`) |
| write | `src/paper1/nvidia_runtime.py:5284-5333`, beside `_attach_output_text_evidence` | build a `chunk-times` sidecar **at run end**, delta-encoded and compressed, in `evidence/` |
| verify | `src/paper1/nvidia_raw_evidence.py` (encoder/decoder and verify, after the output-text pattern `:65-150`, `:429-447`, `:740-750`) | optional sidecar: absent in old bundles is not an error |
| export | none | `evidence/` is already packed; FINAL ones land under `sealed-final/` |

Size: about 150–250 lines of source plus tests (sidecar round trip, verify with and without it, the request path, the client-ceiling arm). It is pod code, so it enters the next release cut, a new image and its T9.

**R-D4.1:** nothing is added between a completion and the next send except appending two integers per chunk on the request's own thread; the sidecar is written at run end, off the request path. This is closer to R-D4.1 than the "writer thread after completion" of the ruling, and the benchmark below measured both.

**Storage** (`scripts/pb2_storage_estimate.py`, `outputs/pb2-storage-estimate.txt`): pilot 2 has 641.7 output tokens per completion. With one SSE chunk per token (vLLM streams one per step; inferred) and int64 receive-time deltas plus cumulative counts, compressed with zlib, a jittered simulation gives 6.0 bytes per chunk (16.0 raw):

| Scope | Chunks | Raw | Compressed |
|---|---|---|---|
| DEV | 56 M | 0.89 GB | 0.33 GB |
| FINAL | 164 M | 2.63 GB | 0.99 GB |
| Campaign | 220 M | 3.52 GB | 1.32 GB |
| Largest run (10 333 completions) | 6.6 M | 106 MB in memory | 40 MB sidecar |

That adds about 15 % to the campaign's 8.4–10.3 GB. Not a constraint on disk or copy.

**Measured effect on the client ceiling and dispatch lag** (`scripts/pb2_chunk_timing_bench.py`, `outputs/pb2-chunk-timing-ab.json`):

Setup: the harness's own client (`OpenAIStreamingBackend`, vLLM mode, HTTP SSE) against the T3 fake vLLM server with the step-L1 tool, on this Mac (M4, 10 cores, load average 1.4–3.3). Four arms, patched at runtime with no source change:
- `base`;
- `wrap`: one extra pass-through async generator, the cost of the patching method alone;
- `rec`: recording per chunk, buffers kept in memory, encoded after the arm (the proposed shape);
- `rec_writer`: as `rec`, with a writer thread encoding during the run.

3 reps, arm order reversed on the middle rep. Results:

| Measure | base | wrap | rec | rec_writer |
|---|---|---|---|---|
| **closed loop k = 16, 1 024 tokens, req/s (the L1 ceiling)** | 243.7 / 256.7 / 257.6 | 248.0 / 246.0 / 253.7 | **237.2 / 237.8 / 238.6** | 236.0 / 234.7 / 236.8 |
| closed loop, 32 tokens, req/s | 691.8 / 554.3 / 546.0 | 566.4 / 528.9 / 553.9 | 548.1 / 555.8 / 531.7 | 554.9 / 543.9 / 527.0 |
| open loop, highest OK rate, 1 024 / 32 tokens | 128 / 256 (all reps) | 128 / 512, 256, 256 | 128 / 512, 256, 256 | 128 / 256 (all reps) |
| dispatch lag p99 at 16 req/s, 1 024 tokens, ms | 10.9 / 10.6 / 13.0 | 13.3 / 12.0 / 11.9 | 12.9 / 12.4 / 12.4 | 12.6 / 11.1 / 13.7 |
| dispatch lag p99 at 64 req/s, 1 024 tokens, ms | 13.7 / 14.7 / 15.1 | 14.2 / 15.2 / 14.3 | 15.9 / 15.3 / **99.1, retry passed** | 14.6 / 13.7 / 12.7 |
| client latency median, 1 024 tokens, ms | 4.0 / 3.9 / 3.8 | 4.0 / 3.9 / 3.9 | 4.1 / 4.1 / 4.1 | 4.2 / 4.2 / 4.2 |

**Reading:**
- The L1 ceiling (closed loop, 1 024 tokens) is **not unchanged**. `rec` averages 237.9 req/s against 252.7 for `base` (−5.9 %), and all three `rec` reps lie below the lowest `base` rep (243.7). The wrapper alone costs −1.4 %, within the spread, so most of the drop is the recording: about 0.2 µs of client CPU per chunk, or about +0.2 ms per 1 024-token request.
- Dispatch lag and the open-loop ceiling are unchanged within the spread. The one exception is a single 99 ms lag spike in `rec` at 64 req/s, whose retry passed. Every arm, `base` included, needed the retry at 256 req/s.
- The run-end encoding costs about 5 s per 10 M chunks (after the arm, off the window); the largest main run has 6.6 M chunks.

**Verdict under the ruled adoption rule ("only if the ceiling and lag are unchanged within their run-to-run spread; otherwise it is dropped"): on this evidence PB2 is dropped**, because the closed-loop ceiling moved by more than its spread. This record applies the rule as written.

Caveats the reviewer may weigh. None of them changes the verdict without a new ruling:
- It is a stand-in: `rec` loops over the chunk's choices a second time to count tokens, which production code would do in the loop that already runs. It ran on the Mac (arm64) with a fake server, not on the pod at L1 with the real code. A real implementation could cost less.
- The criterion tests the ceiling at about 240 req/s, while the campaign runs at about 3–10 req/s. L1's own pass rule is "ceiling ≥ 3 × planned rate", which `rec` still meets by a wide margin. If the reviewer prefers a criterion at the operating point (dispatch lag p99 at 3 × the planned rate, and the per-request client overhead), the evidence above passes it. That is a change of the rule and the reviewer's call; this record does not make it.
- If PB2 is reconsidered, the decisive test is L1 on the pod with the real code, with and without the recording, before any campaign run. It would ride the image that the (e) change C13 needs anyway.

### 6B.3 PB3

No reserve FINAL seed for Paper B on Paper A prompts. That idea is withdrawn: a paper's FINAL comes only from its own vault. Nothing in this record reserves FINAL data for Paper B.

## 6C. Balance and progress: rolling top-ups (reviewer, 2026-12-04; for the standing authorization)

**Source.** The reviewer's rule as the researcher relayed it in chat on 2026-12-04, in Vietnamese. The reviewer's English block "balance and progress" was not pasted to Claude Code; this section is transcribed from the relayed text and needs the reviewer's check. It takes effect only with the researcher's signature of this record, and then enters the standing authorization.

**Rule** (at 2.19 USD/h):

| When | Balance | Equals |
|---|---|---|
| at pod creation | **≥ 79 USD** | 36 h of rental |
| during the rental | **must not fall below 53 USD**. Claude Code reads the balance **every 3 h** and tells the researcher when it is close to this level. | 24 h |
| floor | **at 26 USD without a top-up, Claude Code stops at the end of the current run, then exports and copies the data** | 12 h |

**Planned top-ups.** The plan assumes a rental of about 120 h and about 26.5 USD left before it, after the image check on a CPU pod.

| When | Top-up | Balance after |
|---|---|---|
| before pod creation | 53 USD | 79 USD |
| at about 12 h | 53 USD | 105 USD |
| at about 36 h | 53 USD | 105 USD |
| at about 60 h | 53 USD | 105 USD |
| at about 84 h (last) | 35 USD | about 88 USD |

Total about 247 USD, with about 10 USD left at the end. Alternative: twice the amount every two days.
- Checked: 26.5 + 53 = 79.5; after 12 h, 79.5 − 26.3 = 53.2, so the 53 level is reached at about 12 h. Each later 24 h step costs 52.6 USD. At 84 h, 52.5 + 35 = 87.5; after 36 h more, 87.5 − 78.8 = 8.7 USD. The table holds.
- Balance read on 2026-12-04: **35.52 USD** (evidence `outputs/runpod-balance-autopay-check.md`). The 26.5 USD premise assumes about 9 USD for the CPU-pod image check.

**Checks and points for the reviewer** (Claude Code's reading; they change nothing until ruled):

1. **This replaces the stage balance checks of §6A.6 and §7** (162.1 USD before DEV, 202.8 USD before FINAL). Those assumed a stage's whole cap was in the account at its start; under this rule the account holds 79–105 USD at any time. The stage **spend caps** (hours and USD) of §6A.6 stay. Stated here so that both are not read as binding; the reviewer should confirm.
2. **Why the floor matters more than the plan says.** Per Runpod's billing documentation, at 0 USD all running pods stop, and **a pod without a network volume is terminated with its data unrecoverable.** The main pod has no network volume. A missed floor therefore loses every run not yet exported and copied, not just time.
3. **Read interval against the alert level.** With reads every 3 h (6.6 USD apart), a read can land up to 6.6 USD below 53. Proposed: alert at the first read below **53 + 6.6 ≈ 60 USD**, so the alert is never late. In the same way, the floor action starts at the first read at or below **26 + 6.6 ≈ 33 USD**.
4. **Floor margin, checked.** The longest planned runs take about 2.4–2.5 h (K01 at k = 1, E3 at ρ 0.85; cost model, evidence `outputs/cost-main-by-stage.json`), about 3.2 h at their 1.3× cap. From 26 USD: read lag ≤ 6.6 USD, plus finishing the run ≤ 7.0 USD, plus export, copy and terminate about 1 h (2.2 USD), leaves about 10 USD above 0. It holds, but only if the reads happen. If the Mac sleeps or the session ends, nothing reads the balance. Hence point 5.
5. **"Campaign cannot continue on another machine"** is stronger than the signed rules. Under R4.12 and §6A.5, a new host may continue after E0 + CAP-CAL requalification (about 5 h, about 11 USD) within 5 % of the DEV λ̂_cap. If it fails, the campaign cannot be continued as one.
6. **Export during FINAL** is not in the rule. Under (e) FINAL is exported only at the end, about 69 h of collection. An intermediate export and copy after each E3 block would bound the loss if the floor is ever missed. Proposed, not decided. It would need the export to handle a partial `sealed-final/` (not checked).

**Runpod auto-pay** (asked by the reviewer; evidence `outputs/runpod-balance-autopay-check.md`, read-only):
- **It exists.** In the console Billing page, with a saved card, you set a threshold and an amount, and Runpod charges the card when the balance nears the threshold. **At most one charge per hour.** It **turns itself off after 10 consecutive declined charges**.
- A separate **low-balance notification** sends a daily e-mail below a chosen threshold.
- Setting either is the researcher's own action in the console. Claude Code cannot add a card or change billing settings.
- Suggested settings if he enables it (proposal):
  - top up to 79 USD by hand before creation;
  - auto-pay **threshold 60 USD, amount 55 USD**, so the balance moves between about 60 and 115 USD and never reaches the 53 alert level while auto-pay works;
  - a low-balance notification at **53 USD** as a second channel.
- With auto-pay working, the planned top-up table above is not needed. The 3-hourly reads and the floor rule stay, because auto-pay can fail on a declined card.

## 6D. Revision 4: the reviewer's ruling on revision 3, written in

**Source.** The reviewer's ruling on revision 3 (`3fc7548` + `60abf39`), relayed by the researcher in chat on 2026-12-04, in English: "Make revision 4. Still no code. Revision 3 is accepted in substance." Each item below is written as ruled; where Claude Code adds a finding or a proposal, it is marked. Sections 6A–6C stay as they are, read through this section where it changes them.

### 6D.1 Decision (e) stays (item 1)

Accepted: C1–C5, C12, C13, the pre-FINAL gate (§6A.4), and moving the O2 deadline check and the 3B-receipt binding to the analysis gate (§6A.3).

### 6D.2 Open points of §10.1 (item 2)

**a. The model-freeze receipt MUST commit to the sealed-final inventory digest** (ruled). The 7B and 3B MF receipts carry the SHA-256 of the sealed-final inventory recorded in §6A.3 step 1. The analysis gate refuses to open FINAL unless the inventory digest of the archive being opened equals the one in both receipts.

**b. FINAL statistics in collect, status and logs.** Evidence: `outputs/final-stat-leak-check.md` (read-only, a subagent of this session). The main session re-read `status` (`nvidia_commands.py:8912-8918`) and `c11-error.sh:17-21`. Pilot 2 has no FINAL run, so the FINAL verdict rests on reading the code plus pilot 2's DEV-type runs.

**What prints what today:**
- **`paper1ctl collect` prints nothing per run.** In pilot 2 it wrote no line over 26 runs and 29 411 s (measured). Its console sites are refusal codes, error texts, the signal notice and one budget line (`nvidia_commands.py:907`, `:1104`, `:1148`, `:7760`).
  - The budget line gives the stage's total elapsed time. It is kept: run-limits L8.3 needs it. It is an elapsed time, not an outcome statistic.
- **`status`, `verify`, `export`, `verify-copy` and `timing-prior`** show state, digests and counts only. `status` prints `"final_outcomes_exposed": false`.

**One console leak, found:**
- On a run failure, the rental-day script `c11-error.sh:19-20` (and rental-1 guide `:626`) prints the last 80 lines of the vLLM log.
- These include vLLM's periodic stats lines: generation tokens/s, running and waiting counts, KV usage. That is an outcome statistic.
- **Silenced (proposed, script only; it is not pod code):**
  - the tail is filtered to error lines;
  - for a failed FINAL run, only `reason`, `status` and `post_failure_checks` from the failure artifact are pasted.

**Stored, not printed (outside `sealed-final/` today; covered by §6A.9 / 6D.3):**
- the `runs/` mirror, which includes `drain-evidence.json`. That file holds vLLM's cumulative request-duration sum and count, so a mean latency.
- **Borderline:**
  - achieved arrival rate, dispatch lag, drain time and per-run wall time: shown only as PASS / FAIL or counts for FINAL runs;
  - per-member sizes in `export-inventory.json`: the size of `output-text.jsonl.gz` tracks total output tokens. Used only for SHA checks, never tabulated.

**c. WP5 G5 = INCONCLUSIVE under (e)** (ruled):
- The one additional OPEN-DEV collection of WP5 §4 (`:126`; new seeds, same cells, versioned as an amendment) is allowed **only on the same pod, after FINAL and S6, before the pod is released, with FINAL still sealed.**
- It is never run on another host.
- If the G5 outcome is not known by the end of FINAL collection, M3 stays descriptive and **H2 is reported as not tested**.

**Explicit dependency on item 4 (b4):** G5 needs the SELECTION adequacy report of the frozen Q1-state chain, and that needs the M3 kernel and the service family. With the current CRPS routine, the family-selection step alone takes about 91 h on the Mac (§6), which is longer than DEV export plus FINAL collection plus S6, about 70 h. So without b4, G5 is not known in time, and the fallback above applies. With b4 that step takes about 0.6 h, and G5 can be known during FINAL collection.

Size, for the standing authorization (Claude Code's estimate): the OPEN-DEV SELECTION part is 9 of its 15 runs, about 6.3 h. Cap 1.3 × = 8.2 h, about 18 USD. Its seeds and the amendment are written before DEV, so that nothing is chosen after seeing G5.

Rows 182 of §6A.1 and 292 of §6A.5 (G5 on a new host with requalification) are **superseded** by this item.

### 6D.3 §6A.9 accepted (item 3)

Accepted as proposed, Category B with C1–C5:
- no FINAL mirror outside the seal, or the mirror under the seal;
- KV files of FINAL runs under `sealed-final/<run>/`;
- a server restart at the DEV/FINAL boundary;
- Mac extraction with `sealed-final` excluded until opening.

### 6D.4 CRPS b4 (item 4)

A separate Category B record is drafted in parallel: `docs/decisions/2026-12-04-paper1-crps-b4-record.md` (DRAFT). **What the validation shows:**
- b4 agrees with brute force on all four families at M = 1 024 (60 of 60 rows, ≤ 2.7e-15 s).
- It is deterministic across processes and pool orders.
- With the round-off term, its error estimate bounds its error on every edge case.
- Its paths cover every multi-component online mixture of v4. The one-component cases stay with the current routine's closed form.

**New finding, disclosed in the b4 record §5 (it strengthens the ruled disclosure):**
- **The current routine's weibull error can exceed the 1e-8 s selection cap without raising.** Against an exact closed form it is off by +2.1 × 10⁻⁸ s at k = 1.2, while it reports 2.5 × 10⁻⁹ s. The main session re-ran this check: same output.
- At the fitted shape (k = 8.3) the error is 3.7 × 10⁻⁹ s, within the cap but 3× its estimate.
- An offset of this size cannot change a family ranking (typical CRPS ≈ 0.3 s). But the current routine does not meet the cap it states for weibull.
- **If b4 is adopted,** b4 replaces that path for every v4 mixture.
- **If not,** the defect stays in the frozen chain. It needs its own defect record (a fix changes `analysis/main/` values, so Category B), or a stated limitation in the reproducibility package.

**Caveat on two earlier numbers:** the 100-row b4 benchmark and the 91 h freeze projection (§6) both used the v1 `AnalysisContract()`. A v4-contract timing at the fitted shapes is part of the b4 record's open work.

**Adoption rule (ruled):** b4 is adopted only if that record is signed **before the analysis code hash is frozen (before S11)**. Otherwise the current routine stays, and the fallback of 6D.2 c applies.

### 6D.5 G3: unsealed session admission-trace receipts (item 5)

**Ruled:**
- find the root cause by test;
- fix it in the new image, so that every session trace is sealed after server stop (line count, `event_seq` contiguity, SHA-256);
- add a report check that fails visibly on an unsealed receipt;
- T9 must show sealed receipts.

**Pilot-2 completeness (stated as ruled, also for the reproducibility package):** the pilot-2 session receipts are unsealed. Completeness of the pilot-2 admission data rests on `event_seq` contiguity and on three events per request (QUEUED, FIRST_SCHEDULED, COMPLETED). Both hold for all 19 030 requests, and every per-run segment is byte-equal to its slice of the session trace (evidence `outputs/pb1-retention-audit.md`).

**Root cause, by test:** Evidence: `g3-receipt/README.md` (a subagent of this session; tests run on this Mac with the real collector module, no GPU).

**Root cause.** vLLM 0.25.0 kills its own EngineCore process before the patch's `Scheduler.shutdown` hook runs, so `collector.close()` never commits:
- On SIGTERM, the API server stops the engine client with `mode=abort timeout=0s`.
- Its process manager then force-kills the remaining process.
- The collector rewrites its receipt only at three points: the claim at server start, a health failure, and `close()` (`src/paper1/vllm_admission.py:1068-1071`, `:956-973`, `:1612-1693`). So the start-up snapshot stays on disk.
- This corrects the earlier inference: the killer is vLLM's own timeout-0 process manager, not the harness's SIGTERM → SIGKILL. The harness never reached its SIGKILL.

**Verified by running:**
- All real-vLLM Condition C sessions on disk are unsealed: 89 sessions, from pilot 2, rental 1, the rehearsals and stage C.
- The main session re-checked the pilot-2 vLLM logs:
  - 75 of 76 contain `stopping engine client mode=abort timeout=0s` and `force killing remaining processes count=1`;
  - 74 show `EngineCore: request processing complete; starting resource teardown`, then `exiting busy loop`, and nothing after.
- The real collector, stopped by an emulated API server that force-kills its engine child after 0 s, reproduces the pilot receipt field for field in 10 of 10 runs. A clean close, or a 10 s timeout, gives `COMPLETE` with the receipt SHA equal to the file SHA in 20 of 20.
- The T3 fake server runs in one process and calls `close()` on SIGTERM. That is why T3 and T9 never showed the defect.

**Still inferred** (no vLLM source here):
- that "force killing" is SIGKILL;
- that `Scheduler.shutdown` lies after the point where the kill lands;
- whether vLLM 0.25.0 has a shutdown-timeout option.

One pod check settles them: `vllm serve --help`, then one C-server stop with debug logging. It can ride the first server stop of the next rental's qualify step, or T9 if T9 runs real vLLM. It needs no separate billable run.

**Fix (proposed; the code comes after signature):**

| # | Change | Category |
|---|---|---|
| F1 | After each Condition C server stops, the harness seals the trace from the file into a `.seal.json`: line count, `event_seq` contiguous from 0, one terminal event per request, SHA-256 of the file | A |
| F3 | A post-stop check and an export / report check that **fail visibly** on an unsealed session, plus the segment-equals-slice check the spec leaves open (`docs/plans/2026-11-09-nvidia-raw-evidence-persistence-spec.md:527-528`) | A |
| F4 | Split the T3 fake server into an API-server process and an engine process with the same stop path, so that T3 and T9 reproduce production. **T9 must show sealed receipts on this split server**; a single-process fake would pass without testing anything. | A (test fixture) |
| F2 | Give EngineCore time to close, through a vLLM shutdown timeout if 0.25.0 has one, or the patch | not B, but it touches the signed serving contract (expected flags) and the patch. Explicit approval and T9 needed. **Optional**: F1 and F3 suffice. |

**Category A, and why.** F1 and F3 restore what the signed spec already requires: "The final trace file of each server start stays in `logs/admission/`, and its receipt SHA-256 covers that file" (spec `:520-522`). They change no estimator, split, threshold, source digest or measured value; they only add a seal and a check.

One limit, stated: a seal written from the file cannot attest the collector's in-memory `dropped_count`. It does not need to. An overflow makes the collector write a health-failure receipt and raise (`vllm_admission.py:2074-2094`, PB1 audit), and every pilot-2 receipt still shows the start-up snapshot, so no overflow occurred. With contiguous `event_seq` and three events per request, that covers what `dropped_count` would attest.

**The first real-vLLM check:** the first server stop at qualify on the A100 must produce a sealed receipt, or the campaign stops before DEV.

### 6D.6 G4, G5, G2, G8, G6 (item 6)

- **G4:** the vLLM log rolls over to further parts instead of truncating (or the cap is raised to ≥ 200 MiB), and a report check looks for the truncation marker.
- **G5:** every KV-sampler row gets `t_mono_ns`.
- **G2 and G8:** not in this campaign.
- **G6:** documented only. Paper B reconstruction reads the session trace for warm-up requests that appear in a segment's `running_ids`.

### 6D.7 Safety copies (item 7, new requirement)

**Ruled:** at no time may more than 12 h of collected data exist only on the pod, in DEV and in FINAL. FINAL copies stay sealed on the Mac: they are stored with SHA-256, not extracted and not read. The mechanism must not break stop rule 13.

This item reverses the trade-off of the operator addendum ADD §7, ruling R15 (`docs/plans/2026-11-25-paper1-v4-run-limits-operator-addendum-plan.md:115-123`): "rely on the final export; no mid-way copy". The wording of stop rule 13 stays: no `rsync`, `tail -f` or `status` on the campaign directory from another session during collect (`docs/decisions/2026-12-02-paper1-pilot2-run-table-draft.md:313`).

Evidence: `outputs/safety-copy-design.md` (a subagent of this session). The main session re-read the export refusal at `nvidia_campaign.py:2655-2690`.

**Today's export cannot meet the rule:**
- it refuses a `COLLECTING` campaign, or one with a launcher lock or a stop fence;
- it always packs the whole campaign, with no run subset;
- it puts `sealed-final/` in the same tar as `raw/`;
- collect has no clean stop between runs.

**Proposed mechanism, M1: a per-run spool written by collect itself.**
- **Pod side.** After each run reaches a terminal ledger status, and after its bundle, its verification and the ledger write, collect writes one unit to `/workspace/spool/`, **outside the campaign directory**: `<seq>-<run_id>.tar`, `.sha256` and `.inventory.json`. It writes `.part`, then fsync, then renames.
  - Members: the run's bundle; its `runs/` mirror while one exists; its KV file; its failure artifact; a ledger and budget snapshot; and byte-range segments of the open session files (admission trace, vLLM log) from the last spooled offset.
  - FINAL units are marked `sealed: true`.
- **Mac side.** A `spool-pull` (rsync of the spool path only) every 30–60 min. Each tar's SHA-256 is checked and the file is made read-only. A receipt line is appended.
  - **FINAL units are stored and never extracted.** Only the SHA is checked, and the inventory is never tabulated.
  - DEV units may be extracted for the pre-FINAL gate.
  - The DEV and final exports stay the evidence of record.
  - After `COPY_VERIFIED`, every spool member's SHA is checked against the final export inventory, by hashing, not extracting.
- **Stop rule 13 and R-D4.1:**
  - The writer is collect itself, so no foreign process touches the campaign directory.
  - The pull's server-side `rsync` names only the spool path. That it passes the L4 process scan (`nvidia_campaign.py:2365-2400`) is inferred from rsync's argv; it is to be tested.
  - The write runs on the collect thread between runs: after the D4 writer has drained, before the next warm-up. So it is never in a measured window or on a request path.
- **The 12 h bound.** Pod-only data is at most the run in progress (longest planned run about 2.4 h), plus the time to the next pull (≤ 1 h), plus the transfer (≤ 1 min). So **≤ about 4 h**.

**Cost:**

| | Value |
|---|---|
| Unit size | DEV about 39 MB per run on average; FINAL about 101 MB; largest about 312 MB (E3 ρ 0.92, high) |
| Data per 12 h | FINAL 1.1–1.3 GB on average; up to about 2 GB in short stages |
| Pod time to write | ≥ 77 MB/s measured (pilot-2 C8S snapshot): about 4 s for the largest unit, about 3 min for the campaign (≈ 0.1 USD) |
| Transfer | about 10 MB/s measured (pilot-2 copy of 641 MB in ≤ 64 s): about 31 s for the largest unit, about 2.7 min per 12 h of E3 at ρ 0.85/0.92 |
| Pod disk | + 2.6 GB (DEV) + 7.7 GB (FINAL, high) on 200 GB |
| Mac disk | archive plus spool plus backup plus a DEV extract: about 42–52 GB at the high figure. 86 GiB free today (`df`, 2026-12-04). The spool folder is kept outside the folder the backup copies, and the free-space check rises from about 3 × to about 5 × the export size. |

**Points for the ruling** (Claude Code's proposals):
1. **Spool write fails:** fail-open for the run, with an alarm (`spool-errors.jsonl` and a count in `status`). If no unit has been pulled for 12 h of collection, the floor action of §6C applies (stop at the end of the current run, export, copy). Stopping at the first failure would cost more than the risk.
2. **Pull during a measured window:** the pull reads the same network file system the campaign writes to. Proposed: allowed, with `rsync --bwlimit` and `nice`, and tested once with the PB2 method on the pod. The L1 dispatch-lag check is run with a pull in progress, and the result must be within the spread of a run without one; if not, pulls only between runs.
3. **Pod lost before the final export:** the spool units become the evidence of the runs they hold. That needs an offline `verify-spool` (the verify-copy checks per unit, plus the ledger-chain check) and this sentence in the record.

Rejected: M2 (stop collect at a run boundary and export, about 1 h of pod time per export, plus a new stop switch) and an external snapshot process during collect (it breaks rule 13).

### 6D.8 PB2: the adoption rule replaced by the reviewer (item 8)

**Reviewer rule change, recorded as such.** The reviewer replaces the reviewer's own adoption rule of the PB2 addition **after seeing the result** (the closed-loop ceiling fell 5.9 %, §6B.2).

**Reason (as ruled):** the old rule tested the client at about 240 req/s, while the campaign runs at 3–10 req/s. It is an engineering rule, not a signed criterion of Paper 1.

**New rule**, all with the real code:
- a. the signed L1 thresholds (ceiling and dispatch-lag limits) are met with recording ON;
- b. dispatch lag at 3 × the planned rate is within the run-to-run spread of recording OFF. The 64 req/s arm is repeated enough times to say whether the 99 ms spike of §6B.2 is related;
- c. a failure in recording or in the sidecar never fails or delays a request (tested by injection);
- d. with the flag OFF, observations are identical to today's;
- e. peak memory and sidecar size are measured on a fake run of 10 333 requests;
- f. **kill switch:** L1 on the A100 pod runs with the flag ON. If it fails, the flag goes OFF, L1 is rerun, and the campaign proceeds without chunk timing. No human decision is needed.

PB2 is the lowest-priority item. If it delays the image, it is dropped, and the record says so.

### 6D.9 Balance (item 9)

**One binding rule.** The rolling rule of §6C replaces the stage balance checks of §6A.6 and §7; those lines are struck through there. The stage spend caps stay. Accepted from Claude Code's points:
- alert at the **first read below about 60 USD**;
- floor action at the **first read at or below about 33 USD** (stop at the end of the current run, export, copy).

**Host change (point 5):** R4.12 governs; a new host may continue after requalification within 5 % of the DEV λ̂_cap. Added as ruled:
- verdicts at 0.85 and 0.92 from runs after a host change are **marked**, and they fall under S7 (§5);
- per the reviewer, a 1 % capacity error moves the 0.85/0.92 errors by 5–12 percentage points, so a host change is allowed but to be avoided.

**Point 6** is answered by 6D.7.

**Auto-pay (ruled as a recommendation to the researcher):**
- threshold 60 USD, amount 55 USD, low-balance e-mail at 53 USD;
- switched off when the remaining expected cost is below the balance;
- without auto-pay, the researcher tops up at the clock times of the §6C table, and the 3-hourly reads are the second line.

**Finding (Claude Code), for the reviewer.** The fixed floor and the end of the rental conflict.
- In the §6C plan the balance after the last top-up is about 87.5 USD at 84 h and falls to about 9 USD at 120 h. It would cross the 60 USD alert at about 96 h and the 33 USD floor action at about 108 h, so the floor rule would stop the campaign about 12 h before its end.
- Auto-pay switched off "when the remaining expected cost is below the balance" does the same: the balance then runs toward 0 and crosses 33 USD.
- Two consistent ways out; choosing is the reviewer's call:
  - **(A) Recommended:** keep the levels fixed. Make the last top-up 53 USD, like the others. Switch auto-pay off only when the balance ≥ remaining expected cost + 33 USD. The rental ends with about 26–33 USD left. Credits are not lost: they stay for the next rental, though they are non-refundable. Simple to apply and to check.
  - **(B)** Taper the levels in the last day: alert at 2.19 × min(24 h, remaining h) + 6.6 USD, floor action at 2.19 × min(12 h, remaining h) + 6.6 USD. Less money left over, but the rule is harder to apply by hand and easier to get wrong.

**If the Mac sleeps or the session ends** (asked):
- The 3-hourly reads are made by Claude Code in the operator session on the Mac (Runpod MCP `get-balance`). They stop if the Mac sleeps, loses the network, or the session ends. Nothing on the pod reads the balance: that would need a Runpod API key on the pod, which is not proposed.
- Measures, in order:
  1. auto-pay, or the clock-time top-ups, as the first line;
  2. Runpod's low-balance e-mail at 53 USD, which does not depend on the Mac;
  3. the Mac kept awake for the whole rental (`caffeinate -ims`, as in pilot 2, plus the app's keep-awake), on mains power;
  4. each read is logged with its time. If the gap since the last read exceeds 3 h, the next read applies the floor action at 26 + 2.19 × (hours since the last read) USD, not at 33 USD;
  5. the safety copies of 6D.7 bound any loss to at most 12 h of data.
- Not proposed: a cloud scheduled agent that reads the balance. Whether the Runpod connector works there is not verified.

### 6D.10 Erratum (item 10)

The researcher is asked once, in chat, for the two missing lines: the C0 rule in his own words, and the date the supervisor e-mail was sent. Claude Code does not write them for him.

### 6D.11 Ordered list of code work before the campaign (item 11)

All code below comes after signature: this record, and the b4 record for item 16. Category A means it restores or implements a signed rule and changes no estimator, split, threshold or source digest. Category B means it changes one of these, or a signed procedure. "Blocks the image" means it is pod code, a config or an asset in the release cut, so the image and its T9 cannot be built without it. The order is the order of work.

| # | Work | Where | Cat. | Record | Blocks image |
|---|---|---|---|---|---|
| 1 | Sample-size run tables, floors, seeds, E3 sizes, K01 / K16 cells, S6 | `nvidia_contract.py`, `configs/nvidia-campaign-v4-*.toml`, `analysis/preregistered/sample_size_open_loop.py`, `analysis/main/uncertainty.py`, `evaluation_v4.py`; tests of §9 | B | this record (§2–§5, §9) | yes (pod contract and configs); the analysis part does not |
| 2 | (e): remove the model-freeze dependence of the FINAL scenario freeze and collect (C1–C5); tests C12 | `nvidia_commands.py`, `nvidia_evidence.py`, `nvidia_contract.py` | B | this record (§6A, 6D.1) | yes |
| 3 | §6A.9 seal: no FINAL `runs/` mirror outside the seal; FINAL KV files under `sealed-final/<run>/`; server restart at the DEV/FINAL boundary | `nvidia_campaign.py:568-582`, `:1984-1990`; `nvidia_commands.py` KV path; campaign sequencing | B (with 2) | this record (6D.3) | yes |
| 4 | Top-up campaign ids and configs (DR-4 §5) | `nvidia_contract.py:1072-1074`, configs | B | this record (§6A.4) | yes |
| 5 | G3: seal each session trace after server stop (F1); visible post-stop and export check, and the segment-equals-slice check (F3) | `nvidia_runtime.py` server stop, `vllm_admission.py`, export / report | **A** (restores the spec's anchor, 6D.5) | this record (6D.5) | yes |
| 6 | G3: split the T3 fake server into API and engine processes (F4), so that T9 shows sealed receipts | `tests/t3_fake_vllm/` | A (test fixture) | this record (6D.5) | yes (T9 acceptance) |
| 7 | Safety copies M1: per-run spool written by collect, `collect --spool-dir`, `verify-spool` | `nvidia_campaign.py`, new `nvidia_spool.py`, `nvidia_commands.py`; tests | B (reverses ADD §7 / R15; touches the collect loop) | this record (6D.7) | yes |
| 8 | G4: vLLM log roll-over (or cap ≥ 200 MiB) plus a report check for the marker | `nvidia_runtime.py:2398-2421`, measurement report | A | this record (6D.6) | yes |
| 9 | G5: `t_mono_ns` in every KV-sampler row | `nvidia_commands.py:8378` | A | this record (6D.6) | yes |
| 10 | M8: export copies the slice manifest, or the report verifies it by path | export or `measurement_report_v4.py` | A | this record (§8) | yes if in the export; no if in the report |
| 11 | PB2 per-chunk timing, flag and kill switch, tests a–e of 6D.8 | `backends/openai_stream.py`, `backends/base.py`, `nvidia_runtime.py`, `nvidia_raw_evidence.py` | B | this record (6D.8) | **no: lowest priority; it rides the image only if ready, else it is dropped and the record says so** |
| 12 | Release cut, image build, T9 (C13). T9 must show: sealed admission receipts on the split fake server, spool units with a clean L4 scan, KV `t_mono_ns`, vLLM roll-over | release, image | — | approval (billable) | — (this is the image) |
| 13 | Analysis FINAL gate: O2 deadline check; 3B-receipt binding for E5; the MF receipt commits to the sealed-final inventory digest; the single opening logged | `analysis/preregistered/campaign_rows.py`, `analysis/adapter/final_bundles.py`, MF receipt writer | B | this record (§6A.3, 6D.2 a) | no; before the analysis code hash is frozen |
| 14 | Pre-FINAL gate tooling: coverage-gate CLI with a v4 row adapter; SCV₁ for H1b; a WP5 G1–G7 evaluation entry point | `analysis/preregistered/` | A (implements signed gates) | this record (§6A.4) | no; needed before the rental (it runs between DEV and FINAL) |
| 15 | S7 wrapper (perturbation, labels, the host-change marking of 6D.9); batch-means SE of μ̂(16) | new analysis wrapper | B | this record (§5, 6D.9) | no; before FINAL is opened |
| 16 | CRPS b4 with its dispatch rule, round-off term, per-row routine id, cache-key separation, tests | `analysis/main/probability_scores.py`, `service_model.py` | B | **separate record** `2026-12-04-paper1-crps-b4-record.md` | no; must be signed and merged **before the analysis code hash is frozen (before S11)**, else not adopted |
| 17 | v4 freeze glue (S10 wiring), then S11 on the frozen chain (gate A3) | analysis | per the existing plan | existing plan; this record (A3) | no; before DEV |
| 18 | Rental and Mac scripts: FINAL-safe error tail (6D.2 b); `spool-pull`, the spool age in `status`, free-space check about 5 ×; the balance-read log with the missed-read floor rule (6D.9) | `docs/plans/…rental-day-scripts/` (new copies for the main rental) | A | this record | no; before the rental |

**Critical path:** signatures → 1–10 (with 11 if ready) → tests → release cut → image → T9 (12) → standing authorization → rental. Items 13–17 run in parallel on the Mac and must be done before the analysis code hash is frozen and S11 runs. Item 18 is due before the rental.

### 6D.12 Closing rulings on revision 4 (reviewer, 2026-12-04)

**Source.** The reviewer's ruling on revision 4 (`616690c`, `d6935b1`), relayed by the researcher in chat on 2026-12-04, in English: "Revision 4 is accepted. No revision 5. Write the closing rulings below in as §6D.12, update §10, then the researcher signs." Where 6D.1–6D.11 differ from this section, this section governs. Still no code before the signature.

**1. Safety copies (6D.7): mechanism M1 accepted.**
- a. **Spool write failure:** fail-open for the run, with the alarm. It never changes a run's status. If no unit has been pulled for 12 h of collection, the floor action of §6C applies.
- b. **Pulls during a measured window:** allowed, with `rsync --bwlimit` and `nice`.
  - Interval about every 2 h, not 30–60 min.
  - Every pull's start and end time is logged.
  - The L1 test with a pull in progress is required. If it is outside the spread, pulls run only between runs.
  - The reproducibility package reports the share of requests that overlap a pull.
- c. **Pod lost before the final export:** the verified spool units are the evidence of the runs they hold (offline `verify-spool`, ledger-chain check). The loss is reported as a deviation. Any continuation follows R4.12 and the host-change marking of 6D.9.
- d. **FINAL spool inventories** are never printed or tabulated before the opening.

With pulls every 2 h, the bound of 6D.7 becomes: the run in progress (≤ about 2.4 h) + up to 2 h + the transfer, so **≤ about 5 h** of data held only on the pod. That is still inside 12 h.

**2. End of rental (6D.9): option A.**
- Levels stay fixed; the last top-up is 53 USD.
- Auto-pay is switched off only when the balance ≥ the remaining expected cost + 33 USD.
- **Expected leftover: about 26–33 USD of Runpod credit**, which cannot be withdrawn and is kept for the next rental.
- The missed-read rule (6D.9, measure 4) is accepted.

**3. G3 (6D.5): root cause accepted as tested.**
- F1, F3 and F4 are Category A.
- **F2 is not done in this campaign.**
- The "still inferred" items are settled at the first server stop at qualify. An unsealed receipt there stops the campaign before DEV.

**4. G5 (6D.2 c), clarified by the reviewer** (the reviewer's correction of the reviewer's own wording):
- **A G5 PASS freezes M3 normally, whenever it arrives.**
- The fallback (M3 descriptive, H2 not tested) applies only to a G5 INCONCLUSIVE whose outcome arrives after the pod is released.
- The pod may wait **at most 2 h after S6** for a G5 outcome that is in progress.
- The extra OPEN-DEV collection (about 6.3 h, cap 8.2 h) **must fit inside the whole-rental cap of 174.6 h**; otherwise it is not run. Checked before it starts: rental hours so far + 8.2 h + the export reserve ≤ 174.6 h. The balance rule of §6C applies throughout.
- **Its seeds and amendment are written before DEV and shown to the reviewer.**

**5. FINAL statistics (6D.2 b):** the error-tail filter is accepted. Added:
- the 3-hourly progress line is built **from the spool listing only**: unit count, elapsed time, balance;
- during FINAL the operator session opens **no vLLM log, no drain-evidence file and no bundle content**.

**6. b4 record: not signable yet.** Before signature, on the prototype (outside `analysis/main/`):
- a. timing under the v4 analysis contract at the fitted shapes, for the freeze selection and for FINAL scoring, with the 91 h and the b4 figures restated from it;
- b. shapes below k = 1.2, down to the fit bounds (gamma 0.25, weibull 0.64), against brute force and the exact value;
- c. the gamma large-y fix, re-validated;
- d. a count, per family, of the rows that fell back to the current routine.

Then the revised b4 record goes to the reviewer. **The weibull defect of the current routine goes into the reproducibility package whichever routine is used.** If b4 is not adopted, it is a stated limitation, not a fix.

**7. The ordered list of 6D.11** (18 items) and its order are accepted. Item 11 (PB2) stays droppable.

## 7. Time, cost, caps and balance (revision 2; superseded for the rental by §6A.6)

Basis: the bottom-up model of evidence §3, revision 2 run table, 2.19 USD/h. It reproduces pilot-2 collect within 0.5 %.

| Part | Hours |
|---|---|
| Setup, qualify, estimate, rehearsal (pilot-2 actuals) | 6.2 |
| DEV collect (E1 2.17, K01 7.18, K02–K12 10.55, K16 4.78, OPEN-DEV 10.45, CL-3B 7.72, OPEN-DEV-3B 0.72) | **43.6** |
| Freeze wait | **91** with option (a); about 0 with (b) plus about 5 h if the host changes |
| FINAL collect (E3 58.4, E5 5.9, E6 3.4, S6 1.2) | **68.9** |
| Exports and copies (2), FINAL gate | 1.4 |
| **Total, option (a)** | **≈ 211 h ≈ 462 USD** |
| **Total without a pod-billed freeze** | **≈ 120 h ≈ 263 USD** |

**Caps** (proposals for the standing authorization, drafted only after this record is signed):

| Stage | Expected h | Cap h | Cap USD | Basis |
|---|---|---|---|---|
| setup C1–C5 | 0.6 | 2.5 | 5.5 | pilot-2 run table |
| qualify | 2.6 | 5.2 | 11.4 | 2 × pilot-2 actual |
| estimate | 2.65 | 5.3 | 11.6 | 2 × pilot-2 actual |
| rehearsal | 0.35 | 4.33 | 9.5 | fixed in code (15 600 s) |
| DEV collect | 43.6 | 56.7 | 124.2 | 1.3 × expected |
| freeze wait, option (a) only | 91 | 118.3 | 259.1 | 1.3 × rehearsed |
| FINAL collect | 68.9 | 89.6 | 196.2 | 1.3 × expected |
| export reserve | 1.4 | 3.0 | 6.6 | — |

**Whole-rental cap.**
- The reviewer ruled that the 110 GPU-h figure was the advisor's guard on the whole rental and that the whole-rental cap of the standing authorization replaces it.
- Sum of the caps: **166.6 h ≈ 365 USD without a pod-billed freeze**, or **284.9 h ≈ 624 USD with option (a)**.

**Balance checks per stage: replaced** by the rolling rule of §6C and 6D.9 (revision 4, ruling item 9). The caps above stay.

The estimator's ETA (`paper1ctl estimate`) understates closed-loop and sequential runs about 7.8× and ignores warm-up (evidence §2). It must not be the only check against these caps.

## 8. M8 (repeatability of N): keep (ruled)

Keep, with the Category A export fix:
- either the export copies `workloads/slice/slice-manifest.json`;
- or the measurement report takes the slice manifest by path and verifies it against the campaign asset manifest's `slice_manifest_sha256`.

No runs are needed. M8 can then be computed for pilots 1 and 2. An "across loads" M8 on FINAL needs a post-FINAL N-only report, which does not exist (open, not part of this record).

## 9. Code and test pins to change after signature (guardrails 4 and 6)

| Where | What changes |
|---|---|
| `analysis/main/uncertainty.py:26` (`DEFAULT_ORDINARY_MIN_COMPLETIONS`), `:50-54` (`DEFAULT_TAIL_POLICY`), `:290-299`, `:322-325` (validation pins), `:1232-1236` (bootstrap floor), `:1385-1390` | per-cell ordinary floor (1 000 at E3 0.20–0.60); E3:0.75 out of `tail_cells` with floor 5 000 |
| `analysis/main/evaluation_v4.py:128-137` (`p99_completion_floor`) | the per-cell floors above |
| `src/paper1/nvidia_contract.py:1047-1049` (`V4_E3_FLOORS`), `:1053-1055` (`V4_MAIN_RUNS` 109 → 112, `V4_MAIN_COMPLETIONS` 277 750 → 335 878), `:1102`, `:1134` (CL-MIX1 per-k splits and targets: K01 and K16 per split), `:1268-1273`, `:1299-1304` (message "278 000"), `:1307-1325` (`load_signed_e3_sizes`, `seeds_by_cell` 8 at RHO085 / RHO092) | run table of §2 |
| `analysis/preregistered/sample_size_open_loop.py:66-69`, `:186-203`, `:261-304` | floors, `FINAL_SEEDS`, rule-2 split replaced for this case, flags |
| `configs/nvidia-campaign-v4-dev.toml`, `-main.toml` (`:146`, `:211`, `:224`, `:276`), `-final.toml` (`:9`, `:74-76`) | K01 / K16 cells, E3 sizes and seeds, S6 table |
| `src/paper1/nvidia_commands.py:5409-5445`, `src/paper1/nvidia_evidence.py:148-151`, `src/paper1/nvidia_capacity_qualification.py` | S6 (form (i) or (ii), §5) |
| new analysis wrapper (outside `analysis/main/` if possible) | S7 perturbation and labels; batch-means SE of μ̂(16) |
| `analysis/preregistered/measurement_report_v4.py:246-276`, `:570-575` or the export | M8 Category A fix |
| tests: `tests/test_nvidia_contract_v4_rules.py:35-37`, `:57-76`, `:159-160`, `:187-209`; `tests/test_uniform_output_cap.py:49`, `:60`; `tests/test_nvidia_release_v4_campaigns.py:40`; `tests/analysis/test_v4_sample_size_and_gates.py` (10 333 × 6 pins, floors); `tests/test_nvidia_v4_execution_gates.py:94-95`; `tests/test_nvidia_workload_v4.py:329-343` (re-run on the new plans) | follow the signed record, citing it |
| records, one line each (signed files not edited): the E6 reuse note ("at least 11 000" → "at least 5 500"), DR-5 wording for q = 8 | — |
| (e), revision 3: `src/paper1/nvidia_commands.py:6908-6931` (C1), `:7441-7466` (C3), `:7035-7056` (C4), `:5633-5662` (C5); `src/paper1/nvidia_evidence.py:2118-2131`, `:1854-1869` (C2); `src/paper1/nvidia_contract.py:1360-1368` (C5), `:1072-1074` (top-up campaign ids) | remove the model-freeze dependence of the FINAL scenario freeze and collect; then a new image (C13) |
| (e): `analysis/preregistered/campaign_rows.py` / `analysis/adapter/final_bundles.py` (FINAL gate) | add the O2 deadline check and the 3B-receipt binding for E5; log the single opening; optionally bind the sealed-final inventory digest |
| (e): new CLI for `analysis/preregistered/coverage_gates_v4.coverage_report` with a v4 row adapter; SCV₁ for H1b | pre-FINAL gate |
| (e) tests: `tests/test_nvidia_v4_execution_gates.py:57, :105, :135`; `tests/test_nvidia_v4_dev_7b_copy_check.py:115, :164, :170`; `tests/test_nvidia_remediation_audit.py:3951` | follow the signed (e) record |
| (e), §6A.9: `src/paper1/nvidia_campaign.py:568-582`, `:1984-1990` (`runs/` mirror of FINAL runs); `src/paper1/nvidia_commands.py:8378` area (KV file path of FINAL runs); server restart at the DEV/FINAL boundary; Mac extract excluding `sealed-final` | keep FINAL-derived data under the seal |
| Paper B, §6B.1: admission session-trace receipt after server stop and the segment-equals-slice export check (G3); vLLM log roll-over and report check (G4, `src/paper1/nvidia_runtime.py:2398-2421`); `t_mono_ns` in KV rows (G5, `src/paper1/nvidia_commands.py:8378`) | retention for Paper B; G3 also for Paper 1 |
| Paper B, §6B.2 (dropped under the ruled rule; only if the reviewer rules otherwise): `src/paper1/backends/openai_stream.py:266-269`, `backends/base.py:53-69`, `nvidia_runtime.py:5284-5333`, `:8059-8070`, `nvidia_raw_evidence.py` | per-chunk timing sidecar |

## 10. Open points

Revision 4 is accepted with the closing rulings of 6D.12. Still open:

1. **The researcher:**
   - ~~the two missing erratum lines~~ given 2026-12-05;
   - whether to enable Runpod auto-pay (6D.9, 6D.12 item 2; his own console action);
   - ~~his signature of this record~~ signed 2026-12-05.
2. **The b4 record** (`2026-12-04-paper1-crps-b4-record.md`): checks a–d done, accepted by the reviewer with four points, **signed 2026-12-05**, before any analysis code hash was frozen. b4 is adopted; its code and tests follow that record's §7 and item 16 of 6D.11.
3. **Before DEV:**
   - the G5 extra-collection seeds and amendment, written and shown to the reviewer (6D.12 item 4);
   - S11 on the frozen chain (gate A3).
4. **On the pod:**
   - the first server stop at qualify must give a sealed receipt (6D.12 item 3);
   - the L1 test with a spool pull in progress (6D.12 item 1 b).
5. **Second physical copy of the pilot-2 data:** deferred by the researcher on 2026-12-04 ("dữ liệu pilot2 cứ để đay đã ko cần cắm ngoài": keep it here for now, no external disk). The data and its backup stay on the same internal disk, read-only, so a single-disk risk remains; the researcher accepted it. If a copy is made later, check the export SHA-256 `a44144016f31d73c4becd4102ae214fb08d7e385c81f8ec750e772e4ec2acf7f`.

## 11. Changes

**Revision 3 → revision 4 (reviewer ruling on `3fc7548` + `60abf39`):**

| § | Revision 3 | Revision 4 |
|---|---|---|
| status | revision 3 | revision 4; accepted with the closing rulings of 6D.12 |
| 6A.1 row WP5 G5, 6A.5 row G5 | G5 collection on a new host with requalification | superseded by 6D.2 c: same pod only, after FINAL and S6 |
| 6A.6, 7 | stage balance checks | replaced by §6C and 6D.9; caps stay |
| 6D | — | new: the ruling written in. MF receipt binds the sealed-final inventory digest; FINAL-statistic leak check (one script leak, silenced); G5 dependency on b4; §6A.9 accepted; b4 separate record; G3 root cause by test (vLLM's timeout-0 force kill) and fix (Category A); G4, G5; safety copies (per-run spool, ≤ about 4 h pod-only); PB2 rule replaced by the reviewer; balance rule amendments and the end-of-rental finding; reads when the Mac sleeps; the erratum question; the ordered code-work list |
| 10 | revision-3 open points | revision-4 open points |

**Revision 2 → revision 3:**

| § | Revision 2 | Revision 3 |
|---|---|---|
| status | revision 2 | revision 3; adds (e) and the Paper B provisions |
| 6 | options (a)–(d), none chosen | not taken; (e) applies; 91 h = Mac freeze time |
| 6A | — | new: conflicts (records, code C1–C13), definition of "opened" and allowed operations, seal mechanics, pre-FINAL gate rehearsed (2 s + 58 s on pilot 2; about 5 min at DEV), post-FINAL failure cases, time and cost (120.2 h, 263 USD; caps 174.6 h, 382 USD; balance before DEV 162.1 USD, before FINAL 202.8 USD), FINAL CRPS projection, b4 prototype |
| 7 | the rental table | kept for the record; superseded by 6A.6 |
| 9 | pins of revision 2 | plus the (e) pins of 6A.1 |
| 10 | open point 1: freeze strategy | open point 1: (e) prerequisites |
| 6A.9 | — | addition (PB1 audit): FINAL data outside `sealed-final/` (`runs/` mirror, logs) and how to seal it |
| 6B | — | addition (reviewer, Paper B): PB1 retention audit and gaps G1–G8; PB2 per-chunk timing feasibility, storage and A/B benchmark (dropped under the ruled rule: closed-loop ceiling −5.9 %); PB3 reserve seed withdrawn |
| 6C | — | addition (reviewer, relayed): rolling balance rule (79 / 53 / 26 USD), top-up plan, checks, Runpod auto-pay facts |

**Revision 1 → revision 2 (78705fd → 68bc7e2):**

| § | Revision 1 | Revision 2 |
|---|---|---|
| 2, S1 | K01 TRAIN 11, 29 × 800; SELECTION K01 removed | TRAIN 11, 29 × 1 000; SELECTION 47 × 800 kept; 61 removed |
| 2, S5 | K16 2 500 per run, scope open | TRAIN 11, 29 × 10 000; SELECTION 47, 61 × 1 000 |
| 2 | totals 111 / 322 678 (contract) | 112 / 335 878 |
| 3 | A1, A2 result; no S11 gate | A1, A2 adopted; A3 gate (S11 > 1.5 × planning half-width → stop) |
| 4 | blocking conflicts B1–B4 with options | B1 option (a) written with values; B2 replacement written; B3, B4 resolved in §5 |
| 5 | numbers only | S6 and S7 specified as ruled; μ̂(16) ±1.55 % with batch-means SE; H2 declaration; flags declared |
| 6 | freeze wait assumed 6 h | freeze rehearsed: **≈ 91 h**; options (a)–(d) |
| 7 | 121 h / 266 USD; caps; 110 GPU-h question | 211 h / 462 USD with (a), 120 h / 263 USD without; caps; whole-rental cap replaces 110 GPU-h; balance figures before DEV and before FINAL |
| 8 | M8 keep (proposed) | M8 keep (ruled), Category A fix |
| 9 | pins inside §4 | own section, updated to revision 2 |

## 12. Sign-off

| Role | Name | Date | Words used |
|---|---|---|---|
| Reviewer | (reviewer) | 2026-12-04 | "Revision 4 accepted with the closing rulings of §6D.12, 2026-12-04." (relayed by the researcher in chat, 2026-12-04) |
| Researcher (only after the erratum line is typed) | Nguyen Quang Tuan (quangtuanitmo18) | 2026-12-05 | "đã kí và gửi email" (chat), then "Cả hai bản ghi" in a chat question (the signature covers this record and the b4 record). The erratum lines were given in the same exchange. |

## Appended note, 2026-12-05 (after signature; it changes no signed text)

**Runpod auto-pay: not enabled.** The researcher's decision in chat on 2026-12-05: "ko bật auto-pay" ("auto-pay not enabled").

Per 6D.9 and 6D.12 item 2, the binding balance rule applies:
- the researcher tops up by hand at the clock times of the §6C table, with the last top-up at 53 USD (option A);
- the 3-hourly balance reads are the second line, with the missed-read rule;
- Runpod's low-balance e-mail at 53 USD is recommended as an independent channel. Setting it is the researcher's console action.
