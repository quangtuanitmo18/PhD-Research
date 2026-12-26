# Paper 1 main campaign: code work before the campaign. Index, order and decisions needed (2026-12-05)

**Spec (signed):**
- `docs/decisions/2026-12-04-paper1-main-sample-size-draft.md` (rev 4: §6D.11 list of 18 items, §6D.12 closing rulings, appended note of 2026-12-05);
- `docs/decisions/2026-12-04-paper1-crps-b4-record.md` (rev 2 with the four points of §8).

**Status:** plans only. No code has been written. The six plans below were drafted by read-only subagents at `63302b6`. The main session checked selected findings by reading the code (marked "checked" below).

## 1. The plans

| Plan | §6D.11 items | Tasks | File |
|---|---|---|---|
| A1: pod contract, configs, sealed-FINAL path, top-ups | 1 (pod part), 2, 3, 4 | 11 | `2026-12-05-paper1-main-a1-contract-final-path-plan.md` |
| A2: session-trace seal, split fake server, spool, vLLM log, KV `t_mono_ns`, M8, rental scripts | 5–10, 18 | 17 | `2026-12-05-paper1-main-a2-evidence-integrity-spool-plan.md` |
| A3: PB2 per-chunk timing (droppable, last) | 11 | 6 | `2026-12-05-paper1-main-a3-pb2-chunk-timing-plan.md` |
| B: b4 CRPS in `analysis/main` | 16 | 8 | `2026-12-05-paper1-main-b-crps-b4-plan.md` |
| C: analysis floors, sealed-FINAL gate, pre-FINAL tools, S7 | 1 (analysis part), 13, 14, 15 | 14 | `2026-12-05-paper1-main-c-analysis-gate-s7-prefinal-plan.md` |
| D: S10 wiring and S11 (supersedes the task list of `2026-11-16-paper1-v4-s11-worlds-and-s10-wiring-plan.md`) | 17 | 16 | `2026-12-05-paper1-main-d-s10-s11-plan.md` |

Not planned here:
- **Item 12**, the release cut, image build and T9. The image build and T9 are billable and need the researcher's approval.
- The **workload-asset rebuild** for the new seeds and cells (E3 seeds 103 and 107, K01-S, K16-S, the top-up seed, the G5 extra seeds). It is local (no GPU) and belongs to the release cut. A1 flags it as a gap; it gets its own short plan before item 12.

## 2. Execution

- **Branch:** `feature/paper1-main-campaign-code`, cut from `63302b6`, in the new worktree `.worktrees/paper1-main-campaign-code`. Never pushed to main, never merged.
- **Order** (each step lands with its own tests):
  1. **B** (b4), all tasks. Item 16 must land before the analysis code hash is frozen. B and C task 5 both edit `service_model.py`; B goes first.
  2. **C** tasks 1–7: floors and the sealed-FINAL gate. These must land before A1 task 6, which removes C3 and C5 from the pod.
  3. **A1** tasks 1–10.
  4. **A2** tasks 1–17.
  5. **C** tasks 8–14: pre-FINAL tools and S7.
  6. **D** tasks 1–15. They need B and C. D task 16 freezes the analysis code hash and runs S11, then stops at the checkpoint.
  7. **A1** task 11: release-hash re-sync, once, after all source changes.
  8. **A3** only if time allows; otherwise dropped, and the record says so.
- **Test cadence:** affected files plus pins per commit. The full suite runs at the gate before the release cut.
- **Reviews:** a task review after each task. Per AGENTS.md, at most 3 review rounds per task.

## 3. Cross-plan interfaces, reconciled (binding for executors)

| Between | Interface | Decision |
|---|---|---|
| B → D | per-row routine ids and counts | B's names win: `CrpsResult.routine_id` ∈ {`current`, `b4`, `current_after_b4_fallback`}; per-family `crps_routine_counts` and the fallback flag in the SelectionReport diagnostics; FINAL per-role counts in each stratum. D's assumed `numerical_diagnostics_by_family[f]["routine_counts"]` with id `"B4"` is replaced by B's names. |
| C → D | sealed-FINAL digest and the gate | C provides `sealed_final_inventory_sha256(campaign_dir)` and the sealed gate in `campaign_rows.py`. D's model-freeze receipt v2 carries exactly the field `sealed_final_inventory_sha256` that C's gate checks. D task 11 waits for C's final signature. |
| A1 → A2 | FINAL session logs | A1 writes the FINAL collect's admission and vLLM logs under `sealed-final/logs/` (`SEALED_FINAL_LOG_SUBDIRS`). A2's seal, export check and `SpoolWriter(session_dirs=…)` must include that directory. |
| C → A1 | C3 / C5 removal | A1 task 6 is blocked until C tasks 4–7 are committed on the branch. |
| A1 ↔ C | `V4_E3_FLOORS` | the values match (1 000 at 0.20–0.60, 5 000 at 0.75, 10 333 at 0.85 and 0.92). C task 3 reads A1's constant. |
| all → A1 task 11 | release descriptors | re-synced once, at the end. Until then, release-descriptor tests are left out of per-task runs and reported as stale. |

## 4. Decisions needed before the tasks they block

**4.1 For the reviewer** (they touch signed science or signed procedure):

1. **WP5 G5 cannot reach PASS as the code stands** (Plan C finding 1). Checked by reading; not run.
   - `evaluate_selection_adequacy` marks an open SELECTION cell as a tail cell when its load matches `E3:0.75` / `E3:0.92` (`analysis/main/evaluate.py:4078-4105`), and a tail cell needs `tail.min_completions_per_run` (10 000).
   - The OPEN-DEV SELECTION runs have 2 000 completions each (DR-4 `:39`, which also says "ORDINARY at every split (no TAIL at SELECTION)").
   - The overall decision also requires at least one tail open cell in the region (`evaluate.py:5258-5266`).
   - So G5 is INCONCLUSIVE by construction: the ρ 0.75 / 0.92 cells are insufficient, and after B1 the 0.40–0.75 region has no tail cell at all. H2 would never be tested.
   - The code contradicts DR-4. **Needs a ruling** (Category B) on how G5 adequacy treats OPEN-DEV SELECTION cells. **It blocks D tasks 4 and 10, and must be settled before DEV.**
2. **Removing C3 drops pod checks that the record does not move** (Plan C finding 2): DEVELOPMENT and no-pilot provenance, `shared_calibration_config_sha256`, and "the model must be adequate" (`src/paper1/nvidia_evidence.py:1612-1697`). The last one contradicts §6A.5, under which L1 and L1-const are scored even when M3 is not qualified. **Needs a ruling:** which checks move to the analysis gate and which are dropped. It blocks A1 task 6.
3. **Floor action has no mechanism** (Plan A2 finding).
   - "Stop at the end of the current run" (§6C, 6D.9, 6D.12 item 1 a) has no switch in collect, so today it would be a SIGTERM and the run in progress would be lost.
   - A2 proposes a "stop after the current run" file in the spool directory.
   - **Needs approval** (a new collect control; Claude Code reads it as implementing a signed rule, Category A). It blocks A2 task 14.
4. **S6 seed pairing** (Plan A1 open question 2):
   - §5 pairs the closing check with the opening "same seeds (1101, 1102)", but the main opening runs one replicate (`configs/nvidia-campaign-v4-dev.toml:68`).
   - Recommended: pair seed 1101 only, and run the closing check with `replicates = 2`, the second replicate unpaired and descriptive. **It blocks A1 tasks 2–4.**
5. **3B manifest refers to the 7B SelectionReport** (Plan D task 6; asked by the reviewer).
   - Proposal: a v2 manifest carrying the 7B report verbatim, with `scoring_mode = "CARRIED_FROM_7B"` and the parent digests; the 7B CRPS is never shown as a 3B value.
   - Proposed as **Category A** (it implements DR-2 R4.6 and chooses nothing on 3B data). **Needs the reviewer's yes.**
6. **E5 transfer mode in the adapter** (Plan D; checked).
   - `analysis/adapter/common.py:34-36` still says "Signed D9: … RQ4a only (zero-shot)", and `final_bundles.py:95` applies the 7B deadline grid to E5.
   - DR-2 R4.6 replaced the D9 deferral (the recalibrated mode is primary).
   - Plan D task 8 aligns the adapter with DR-2 as a defect against a signed record (Category A). **The reviewer should confirm.**
7. **Six `_rho` kernels would drop silently** (Plan D; checked). `select_service_family_v4` has one `train` argument (`service_model.py:1924-1962`), so R4.4 point 1 (ρ candidates fitted on OPEN-DEV TRAIN only) cannot be expressed; `log_rho_nom` raises and the family is recorded as an ordinary failure. Plan D task 2 adds a `train_rho` set, as a defect against a signed record (Category A). The reviewer should confirm.
8. **FINAL scoring omits `rho_target`** (Plan B finding; checked; Plan D task 3, Category A). A `*_rho` winner would raise in FINAL, and the mixture caches ignore the load. To be fixed. Reported for the record.
9. **Top-up seed 113** (Plan A1 open question 3) is in no signed record. It must be pre-declared before DEV, together with the G5 extra-collection seeds (6D.12 item 4: written before DEV and shown to the reviewer).

**4.2 Engineering questions with a recommended answer** (adopted unless the researcher or the reviewer objects):

- **A1:**
  - S6 form (i) with a new `paper1ctl closing-check`;
  - one top-up campaign with a selection file;
  - SELECTION cells renamed `K01-S` / `K16-S`;
  - the §9 pin `-main.toml :224, :276` is read as a line-number slip;
  - the v2 audit test stays unchanged (v4-scoped change);
  - the descriptor re-sync goes at the end.
- **A2:**
  - vLLM log cap raised to 256 MiB instead of roll-over (one file per server start);
  - M8 via the report (manifest by path), not the export;
  - a stop without drain keeps the seal `SEALED`, with requests without a terminal event listed;
  - export refuses on any admission defect, with no override;
  - in FINAL, `mr-error.sh` prints no vLLM line at all (6D.12 item 5 governs);
  - a separate `spool-status` instead of spool age in `status` (stop rule 13).
- **A3:**
  - the flag is `PAPER1_CHUNK_TIMING=1`;
  - only COMPLETED requests carry chunk times;
  - "within spread" = ON max lag p99 ≤ OFF max + (OFF max − OFF min), with at least 12 reps per arm at 64 req/s;
  - the L1 thresholds come from the pilot-2 sheet until the main sheet states them.
- **B:**
  - b4 lives inside `probability_scores.py` (it is in the frozen source set);
  - the b4 target is min(`abs_tol_s`, `selection_abs_cap_s`);
  - per-row routine ids are kept in the b1 store;
  - S10 sets `PAPER1_CRPS_CACHE_DIR`.
- **C:**
  - the scalar 2 000 floor at `evaluate.py:933`, `:1044` stays unless v4 FINAL routes through `evaluate_final`;
  - one timed pre-FINAL run on the pilot-2 extract, to be approved in chat;
  - the pod-lost digest waits for the spool format;
  - the record SHA pin is updated with each appended note;
  - the SCV₁ bootstrap choices are fixed before any K01 TRAIN row exists.
- **D:**
  - non-ρ kernels and the hazard are fitted on CL-MIX1 + OPEN-DEV NATURAL_EOS TRAIN, without E1;
  - the 3B Duan factor is re-estimated on 3B TRAIN if the 7B winner needed smearing;
  - the sensitivity bootstrap covers the measured side only;
  - A3 is judged on the planning world WP at the signed sizes, while W1–W3 run at the reference sizes without the A3 gate.

## 5. Not verified

- None of the plans has been executed.
- The findings marked "checked" were read in code; none was run.
- The line numbers in the plans were verified by their writers at `63302b6` and drift as tasks land.

## 6. Reviewer ruling on this index (2026-12-05; binding for executors)

**Source.** Relayed by the researcher in chat on 2026-12-05, in English: "Plan B (b4) may start now, subagent-driven as proposed. The other plans follow the order of §2, with the rulings below." Where §1–§5 differ, this section governs.

**A. One short Category B note before DEV.** It is drafted by Claude Code (`docs/decisions/2026-12-05-paper1-pre-dev-note.md`) and sent to the reviewer first, then signed by the researcher. It holds exactly:
1. **WP5 G5 under v4:**
   - DR-4 governs: OPEN-DEV is ORDINARY at every split;
   - in SELECTION adequacy no OPEN-DEV cell is a tail cell, and p99 is NOT_TAIL_CELL at 0.40, 0.75 and 0.92;
   - the "at least one tail open cell" requirement does not apply;
   - G5 judges the remaining §16 metrics at the three loads, over the region 0.40–0.92;
   - M3's p99 is judged on FINAL only.

   The note quotes the signed lines it relies on, and reports any signed text that fixes another region instead of choosing. **It blocks D tasks 4 and 10.**
2. **C3 removal:**
   - the provenance checks (source phase DEVELOPMENT, no pilot run ids, `shared_calibration_config_sha256`) move to the analysis gate and are **required before FINAL is opened**: the gate refuses without them;
   - "model must be adequate" is dropped as a gate, §6A.5 applies, and the adequacy status is written in the receipt;
   - A1 task 6 may proceed once this is in plan C or D.
3. **S6 pairing:** seed 1101 is paired. The closing check runs with replicates = 2; the second is unpaired and descriptive. This clarifies §5.
4. **Seeds:** the top-up seed and the G5 extra-collection seeds are all unused anywhere (not 11, 29, 47, 61, 79, 83, 89, 97, 103, 107, 1101, 1102), with the pool partition they draw from. The workload-asset plan follows this note.

**B. Category A, confirmed** (no signature needed; each commit cites the signed line):
- **Point 3 → plan A2:** the "stop after the current run" file in the spool directory.
  - The file carries a fixed token and a reason.
  - The stop is logged in the ledger as a **planned stop, not a failure**.
  - The campaign stays exportable.
  - It is tested.
- **Point 5 → plan D task 6:** the 3B manifest carries the 7B SelectionReport, with `scoring_mode = "CARRIED_FROM_7B"`.
- **Point 6 → plan D task 8:** the E5 adapter follows DR-2 R4.6. The commit quotes the signed rule for the E5 deadline grid.
- **Point 7 → plan D task 2:** `train_rho` for the six `_rho` kernels. In addition:
  - the SelectionReport lists **all 12 kernels with a status**;
  - a kernel that raises for a programming reason is an **error**, not an "ordinary failure";
  - S11 must show the 12 kernels scored, or excluded with a stated reason.
- **Point 8 → plan D task 3:** `rho_target` in FINAL scoring, and caches keyed by load.

**C. §4.2, one objection, which replaces the A2 answer.**
- Export **never refuses** to copy data out because of an evidence defect. It exports, marks the archive with the defect, and the report check fails visibly.
- The stop at qualify (6D.12 item 3) stays.
- All other §4.2 answers are accepted.
- The timed pre-FINAL run on the pilot-2 extract is approved: engineering timing only, PILOT_ONLY, outputs not kept.
- For D's fit set (CL-MIX1 + OPEN-DEV NATURAL_EOS TRAIN, without E1), the commit cites the signed line.

**D. S11, plan D task 16, added output:** the probability that G5 = PASS in the planning world WP at the signed sizes, per load and overall. **If it is below 0.8, stop and report to the reviewer before DEV**, with the option of collecting the G5 extra seeds inside DEV (about 6.3 h ≈ 14 USD).

**Effect on the order of §2:** unchanged. B starts now. C tasks 4–7 gain the three provenance checks, so A1 task 6 waits for them. D tasks 4 and 10 wait for the signed pre-DEV note.
