# Uniform output cap amendment (M* = 1 024) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** implement the signed step-3 amendment on `feature/paper1-v4-run-limits` and cut a new release, stopping before the Docker build. The amendment covers:
- one output cap of 1 024 for MIX1;
- E1 P05 = (4 096, 1 024);
- λ̂_cap = μ̂(16) from a closed-loop qualification run;
- a check probe with the X1 stop rule;
- the B3 time values;
- reporting of the send-to-QUEUED gap.

**Architecture:**
- The cap and cell changes are constants and config edits, with the decoupling the code map found: E1 and MIX1 currently share one constant. The workload assets are rebuilt from those edits.
- Capacity becomes a new estimate step. A closed-loop c = 16 run executed by `NvidiaRuntime` writes the admission trace, so the ordinary collect evidence applies. A pure μ̂(16) estimator in `src/paper1` reads that trace. One Poisson check probe follows. The output keeps the `capacity-<model>.json` contract that freeze already consumes, with a new schema version.
- The release descriptor is then re-cut with the three untracked modules added, and gates G1–G3 run.

**Tech Stack:** Python 3.12 (shared `.venv`); pytest with `--gate`; the repository's own release tooling (`scripts/sync_release_hashes.py`, `paper1ctl build-assets-v3`, `paper1ctl prepare-assets`).

**Spec:** `docs/decisions/2026-11-25-paper1-v4-uniform-output-cap-amendment-draft.md`, SIGNED 2026-11-25, revision 2 with X1–X2. It is on branch `feature/paper1-pilot-rental1` (worktree `paper1-v14-b3`); the implementation branch does not contain it, so read it there. Evidence: `docs/evidence/post-pilot-b1-b3-2026-11-25/` (B1 simulation, B3 audit) on the same branch. The code map behind this plan was produced 2026-11-25 by an exploration agent; line numbers are ±30.

## Reviewer amendments to this plan (2026-11-25, accepted)

The plan is approved, to be executed subagent-driven, with a separate review of Tasks 4, 5 and 6. Open decisions 1, 2, 4, 5 and 7 are accepted. Decision 3 is replaced by R1. Decision 6 is accepted on the proof of R3.

- **R1. Attempt budget.**
  - In the pilot-1 K16 run, only 151 of 220 completions (69 %) had a pre-event running count of 16.
  - The budget becomes `ceil(1.5 × (n + 116))`. The run still stops as soon as D₁₆ reaches n.
  - The capacity file reports the share of completions and the share of time at c = 16 (Tasks 4 and 5).
- **R2. Stationarity.** For each replicate, report μ̂(16) for the first and second halves of the window, and their relative difference. Report only (Task 4).
- **R3. Cap on the wire.**
  - State every reader of `_V4_OUTPUT_MAX_BY_L` (Task 1 report).
  - In the T3 chain and at T9, assert from the D1 evidence (`generation-params.json`):
    - every MIX1 NATURAL_EOS request carried `max_tokens` 1024, `ignore_eos` false and no `min_tokens`;
    - every E1 request carried its fixed pair.
  - Task 9.
- **R4. Chain coverage of the new estimate path.** It runs through the real subprocess path: closed-loop capacity (two replicates in pilot mode) → check probe → DEADLINE-CAL → `estimate.json` → freeze reading the v3 file. Add one scenario each for `UNRESOLVED`, `CAPACITY_REPLICATES_DISAGREE` and `CHECK_PROBE_HARD_OVERLOAD`. Task 9; T9 runs the same to the end of the chain.
- **R5. Configuration sources.**
  - `replicates` and `qualification_completions` come from the signed TOML / runtime config, with no silent default.
  - A missing key refuses.
  - Task 5.
- **R6. Operator documents** describe the new estimate step, its three new statuses and the operator's action for each, before T9 (Task 10).
- **NOTE.** Run sizes change again in step 6, after pilot 2. That is a config change, so DEV and FINAL need one more release cut and gate run after pilot 2. This is planned, not avoided.

## Global Constraints

- **Branch.** Work in `/Users/quangtuan/Workspace/University/PhD/.worktrees/paper1-v4-run-limits` on `feature/paper1-v4-run-limits`. Never push to `main`. No Docker build, image push, pod or other billable action without the researcher's approval in chat.
- **Values copied from the spec, verbatim:**
  - M* = 1 024 output tokens for all four MIX1 marks (L 64 / 256 / 1 024 / 4 096) and both models.
  - L marks and their weights, K = 16, `max_model_len` 8 192, splits, seeds, model set, tolerances, H1–H4 and temperature 0 are unchanged.
  - E1: P02–P04 keep their (L, output) pairs. P05 becomes (4 096, 1 024) with n per run halved. The A/B/C qualification regimes keep their caps.
  - λ̂_cap := μ̂(16) = D₁₆/τ₁₆ from a closed-loop k = 16 qualification run per model, with at least 1 600 completions at c = 16 and a mark-balanced order (blocks of 4, one prompt per mark, randomized within the block, fixed seed). The order is used only in the qualification run.
  - Pilot-2 acceptance: two independent qualification runs per model (different seeds, each at least 1 600) must agree within 5 %. If they differ by more than 3 %, the qualification size becomes 3 200 for DEV and FINAL.
  - Check probe: one Poisson probe at 0.80 × λ̂_cap, with a 480 s window and 120 s sub-windows. A fail is always recorded. It stops the stage only on completion ratio < 0.99, any timeout, or the outstanding cap reached. A slope-only or drift-only fail does not stop the stage. A fail never refuses the qualification by itself. The CAP-CAL bisection and its R0 step are no longer run to set λ̂_cap.
  - B3: nominal warm-up floors pilot 1 800 s and main 3 600 s; pilot `drain_timeout_s` 600 s; `WARMUP_WATCHDOG_MARGIN_S` 60 s; rehearsal cap 15 600 s / 10 USD.
  - C: T, W and S keep the engine QUEUED origin. Report per run the send-to-QUEUED gap (median, p99, share above 100 ms, share of mean T) and T_client = T + gap.
- **Tests.**
  - Never change an expected value just to make a test pass.
  - An expectation that the amendment itself changes is edited, with the comment `# by the signed uniform-cap amendment <item> (2026-11-25)`. `<item>` is one of A1, A4, B2, B3, X1 or C2.
- **Commits.** English messages, ending with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.
- **Test command** (absolute PYTHONPATH; the shared venv's editable install points at another worktree):
  `P=/Users/quangtuan/Workspace/University/PhD/.worktrees/paper1-v4-run-limits/research/paper1-stochastic-service-queueing; cd $P && PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=$P/src:$P/tests:$P /Users/quangtuan/Workspace/University/PhD/research/paper1-stochastic-service-queueing/.venv/bin/pytest -q --tb=short -p no:cacheprovider --basetemp=/private/tmp/p1-pytest-<task>-$(date +%s) <tests>`
  Delete the basetemp afterwards (`chmod -R u+rwx` first). Do not use `-n`.
- **Searching and processes.** Grep with `--exclude-dir=release-assets-v2 --exclude='*.jsonl'`. Never print prompt text. Never `pkill`.
- **Frozen.** Never touch `outputs/releases/*`, signed decision records, or raw data. Release-pin failures (digest mismatch, import closure) are expected until Task 11.

## Review Focus

1. **Context limit.** A MIX1 attempt at the top of the L 4 096 bin (5 461 tokens) plus M* 1 024 = 6 485 must pass an explicit check against `max_model_len`. Today no code checks MIX1 attempts against it. Task 1 adds the check and its test.
2. **Old artifacts.** The rental-1 export, its capacity reports (schema `paper1-nvidia-capacity-v2`) and the v2 timing prior must still load, verify and report. Task 5 includes a test that reruns `measurement_report_v4` on the rental-1 export and compares it with `reports-001`.
3. **Failures in the closed-loop run.**
   - Failed, cancelled or timed-out requests are not completions. D₁₆ counts COMPLETED events only.
   - The run is `UNRESOLVED` (estimate refuses to write λ̂_cap) if D₁₆ < 1 600 within the attempt budget, or if its completion ratio is below 0.99.
   - Task 5 tests both.
4. **Replicates disagree.** Two replicates more than 5 % apart give status `CAPACITY_REPLICATES_DISAGREE`, and freeze refuses it. Between 3 % and 5 % the report records `next_qualification_completions: 3200`. Task 5 tests the boundaries 2.9 %, 3.1 %, 4.9 % and 5.1 %.
5. **Check-probe stop rule.**
   - A check probe failing only on `QUEUE_SLOPE_EXCEEDED` or `QUEUE_DRIFT_EXCEEDED` lets estimate continue, with the fail recorded.
   - A fail with `COMPLETION_RATIO_BELOW_099`, `MODEL_OR_SERVER_ERROR` (timeouts land here) or `SAFETY_CAP_REACHED` stops the stage with `CHECK_PROBE_HARD_OVERLOAD`.
   - Task 6 tests each reason.

---

### Task 0: Baseline

**Files:** none (ledger only).

- [ ] **Step 1.** Record BASE = `git rev-parse HEAD` (expected `78b85f9` or later).
- [ ] **Step 2.** Confirm the worktree is provisioned: `.venv-mlx`, `data/interim` and the `release-assets-v1/v2` subtrees exist (copied 2026-11-25 from `paper1-v14-b3`).

### Task 1: Uniform MIX1 cap, E1 decoupled, context check (A1)

**Files:**
- Modify:
  - `src/paper1/nvidia_workload.py:52` (`_MIX_MARKS`);
  - `src/paper1/nvidia_contract.py:329-337` (`PILOT_E1_CELL_IDS`, `PILOT_MIX1_REQUIRED_MARKS`) and :1021, :1083 (the cell tables);
  - `src/paper1/nvidia_calibration.py:1408-1437, 1506, 1839-1906` (pool and mark-share keys use the pair set);
  - `analysis/preregistered/coverage_gates_v4.py:19` (`MIX1_MARKS`).
- Test: the files listed in Step 4.

**Interfaces:**
- Produces:
  - `nvidia_workload.MIX1_OUTPUT_CAP: int = 1024`;
  - `_MIX_MARKS = ((64, 1024), (256, 1024), (1024, 1024), (4096, 1024))`;
  - `nvidia_contract.E1_CELL_MARKS = ((64, 32), (256, 128), (1024, 256), (4096, 1024))`, zipped with `PILOT_E1_CELL_IDS` in both cell tables;
  - `nvidia_contract.MIX1_REQUIRED_MARKS = _MIX_MARKS`, the name used by the CAP-CAL pool checks and by `nvidia_commands.py:1975-1985`;
  - `coverage_gates_v4.MIX1_MARKS = ("64x1024", "256x1024", "1024x1024", "4096x1024")`.
- Unchanged: `_V4_OUTPUT_MAX_BY_L` (the bank table; keeps `prompt_bank_v2_sha256`), and `analysis/workload/slice_p1a.py:42` (the sealed slice is not rebuilt; its `mix_marks` field stays historical).

- [ ] **Step 1: Write the failing tests** in `tests/test_uniform_output_cap.py`:
  - `test_mix1_marks_share_one_cap`: every `_MIX_MARKS` entry has cap 1024, and the L values are (64, 256, 1024, 4096).
  - `test_e1_cells_keep_p02_p04_and_move_p05`: the v4 cell tables give P02 (64, 32), P03 (256, 128), P04 (1024, 256) and P05 (4096, 1024).
  - `test_mix1_attempt_context_limit`: `check_mix1_context(l_upper=5461, cap=1024, max_model_len=8192)` passes. With `cap=4096` it raises `ValueError("MIX1_CONTEXT_EXCEEDS_MAX_MODEL_LEN: …")`.
  - `test_v4_build_refuses_context_overflow`: a built v4 workload whose L bin edge plus cap exceeds 8 192 is refused.
- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Implement.**
  - Add `check_mix1_context(l_upper: int, cap: int, max_model_len: int) -> None` in `nvidia_workload.py`.
  - Call it in `_build_assets_v4` for every MIX1 mark, using the slice manifest's `l_bins` upper edge for that L.
  - Change the constants as listed in Interfaces. Calibration keys derive from the pair set, so no literal `"4096x512"` may remain in src.
- [ ] **Step 4: Update the pinning tests.** Use the marker `# by the signed uniform-cap amendment A1 (2026-11-25)`; P05 changes take the marker A4.
  - `tests/test_nvidia_workload_v4.py:45-46, 307, 348`. It uses `tests/test_nvidia_workload_v2.py:36` `MIX_MARKS`; give v4 its own constant rather than editing the v3 test.
  - `tests/test_cap_cal_construct_validity.py:33, 88, 137, 644-661, 799-892`.
  - `tests/test_nvidia_v4_cap_cal_label_free.py:34, 142-161`.
  - `tests/test_nvidia_v4_pilot.py:148-149`.
  - `tests/test_nvidia_calibration.py:692, 877`.
  - `tests/test_calibration_boundary_regressions.py:66`.
  - `tests/test_nvidia_campaign.py:2626`.
  - `tests/raw_evidence_dryrun.py:854`.
  - `tests/test_m2_challenger_adversarial.py:124`.
  - `tests/analysis/test_v4_sample_size_and_gates.py:263-287`.
  - `tests/analysis/test_sample_size_12b.py:178-179, 227`. These take E1 P05 as (4096, 1024).
  - v3-path tests that use `_MIX_MARKS` (`tests/test_nvidia_workload_v2.py`) keep the v3 caps. If they read the src constant, make v3 keep its own `_MIX_MARKS_V3` copy of the old tuple, and say so in the report.
- [ ] **Step 5: Run.** Run the new file and every file in Step 4. Expected: PASS, apart from known release-pin failures.
- [ ] **Step 6: List the readers (R3).** In the task report, list every reader of `_V4_OUTPUT_MAX_BY_L` (file:line), and show that none sets the `max_tokens` of a MIX1 attempt.
- [ ] **Step 7: Commit.** `feat(paper1): uniform MIX1 output cap 1024 (amendment A1), E1 marks decoupled, MIX1 context check`.

### Task 2: E1 P05 at (4 096, 1 024) with n halved (A4)

**Files:**
- Modify:
  - `configs/nvidia-campaign-v4-pilot.toml:86-146`;
  - `configs/nvidia-campaign-v4-dev.toml:76-133`;
  - `configs/nvidia-campaign-v4-main.toml:83-140`;
  - `src/paper1/nvidia_contract.py:955-963, 996-1118` (the cell tables and `V4_*` counts).
- Test: `tests/test_nvidia_contract_v4_rules.py:39, 58-60, 77-80`, `tests/test_nvidia_v4_pilot.py:60, 66`, `tests/test_nvidia_workload_v4.py:340-352`.

**Interfaces:**
- P05 `output_max_tokens = 1024`.
- Pilot P05: completion_target 100, attempt_budget 110.
- Dev and main P05: 250 / 275.
- `V4_PILOT_COMPLETIONS = 17300`, `V4_MAIN_COMPLETIONS = 277750`. Run counts are unchanged.
- Dev total: 59 750 completions and 65 725 attempts. Main attempts: 305 525.

- [ ] **Step 1: Write the failing test** `test_p05_is_4096_1024_with_half_n` in `tests/test_uniform_output_cap.py`. For each of pilot, dev and main, assert P05's (L, M, target, budget). Assert the pilot totals (26 runs, 17 300 completions) and main (109 runs, 277 750 completions, 305 525 attempts).
- [ ] **Step 2: Run it.** Expected: FAIL.
- [ ] **Step 3: Implement.** Edit the three TOMLs, the signed cell tables and the `V4_*` constants. The cell-level `input + output ≤ max_model_len` check (`nvidia_contract.py:1341-1342`) must pass for 4 096 + 1 024.
- [ ] **Step 4: Update the pinning tests** listed under Files, with marker A4.
- [ ] **Step 5: Run.** The new test plus the pinning files. Expected: PASS.
- [ ] **Step 6: Commit.** `feat(paper1): E1 P05 at (4096, 1024) with halved n (amendment A4)`.

### Task 3: B3 time values

**Files:**
- Modify:
  - `src/paper1/nvidia_contract.py:299-317` (`DEFAULT_LIMITS`, `PILOT_LIMITS`);
  - `[limits]` in `configs/nvidia-campaign-v4-{pilot,dev,dev-3b,main,final}.toml`;
  - `src/paper1/nvidia_runtime.py:63` (`NOMINAL_WARMUP_TIMEOUT_S`) and its uses at :1725 and :6889;
  - `src/paper1/nvidia_campaign.py:268` (`WARMUP_WATCHDOG_MARGIN_S`) and :288-294 (`warmup_elapsed_ceiling_s`), and the 1 800 s convergence ceiling near :391;
  - `src/paper1/nvidia_rehearsal.py:37-38`.
- Test: `tests/test_nvidia_warmup_timeouts.py` (:83, 96, 103, 138, 313-314, 564, 579, 586-589, 797, 831-832), `tests/test_nvidia_feasibility.py:68-69, 115-123`, `tests/test_nvidia_rehearsal.py:377-413`, `tests/test_continue_after_local_failure.py:590`.

**Interfaces:**
- `PILOT_LIMITS`: `warmup_timeout_s = 1800`, `drain_timeout_s = 600`.
- `DEFAULT_LIMITS`: `warmup_timeout_s = 3600`.
- `NOMINAL_WARMUP_TIMEOUT_S = 3600`.
- The elapsed ceiling and the convergence ceiling become `max(NOMINAL_WARMUP_TIMEOUT_S, plan.warmup_timeout_s)`, with no literal 1 800 left.
- `WARMUP_WATCHDOG_MARGIN_S = 60.0`.
- `REHEARSAL_MAX_SECONDS = 15600.0`, `REHEARSAL_MAX_USD = 10.0`.

- [ ] **Step 1: Write the failing test** `test_b3_values` in `tests/test_uniform_output_cap.py`. Assert each constant above, and that every v4 TOML's `[limits]` equals the matching contract limits.
- [ ] **Step 2: Run it.** Expected: FAIL.
- [ ] **Step 3: Implement** the constants and TOML edits. `grep -n "1800" src/paper1/nvidia_{runtime,campaign,feasibility}.py` must show no warm-up literal afterwards.
- [ ] **Step 4: Update the pinning tests** with marker B3. In `tests/test_nvidia_rehearsal.py:411-413`, recompute the expected 1 948.5 s and worst case 3 451.8 s from the code under the new margin and floors. Record the new values in the commit message.
- [ ] **Step 5: Run.** The listed files plus `tests/test_rerun_after_warmup_timeout.py` and `tests/test_stage_budget_overrun.py`. Expected: PASS.
- [ ] **Step 6: Commit.** `feat(paper1): B3 time values for M* (warm-up floors, pilot drain, watchdog margin, rehearsal cap)`.

### Task 4: Pure μ̂(16) estimator in src

**Files:**
- Create: `src/paper1/nvidia_capacity_cl.py`.
- Test: `tests/test_nvidia_capacity_cl.py`.

**Interfaces:**
- Produces:
  - `@dataclass(frozen=True) class Mu16Estimate: d16: int; tau16_s: float; mu16_rps: float; completions: int; window_start_ns: int; window_end_ns: int; share_completions_at_k: float; share_time_at_k: float; mu16_first_half_rps: float; mu16_second_half_rps: float; halves_relative_diff: float`. The window halves are split at the time midpoint. The relative difference is `|a − b| / mean(a, b)`.;
  - `def mu16_from_trace(events: Sequence[Mapping[str, Any]], *, k: int = 16, skip_first_completions: int = 100) -> Mu16Estimate`.
- Semantics:
  - Replay the admission-trace events (`QUEUED`, `FIRST_SCHEDULED`, `READMITTED`, `PREEMPTED`, `COMPLETED`, `CANCELLED`, `FAILED`; times from `native_*_ns`, as `analysis/main/service_rate.py` `_replay` / `occupancy_counts` do).
  - The window opens at the `skip_first_completions`-th COMPLETED event and closes at the last COMPLETED event before the running count first drops below k after the client stops refilling.
  - D₁₆ counts COMPLETED events whose pre-event running count is k. τ₁₆ is the time with exactly k running.
  - It raises `ValueError` on an unreplayable trace.
- Consumes: nothing from earlier tasks.

- [ ] **Step 1: Write the failing tests.**
  - `test_mu16_matches_analysis_occupancy_counts`: on a synthetic trace of 2 000 requests at k = 16, D₁₆ and τ₁₆ equal `analysis.main.service_rate.occupancy_counts` at c = 16 for the same window, to 1e-9.
  - `test_mu16_counts_only_completed`: CANCELLED and FAILED events are not counted in D₁₆.
  - `test_mu16_window_skips_warmup`: the first 100 completions are excluded.
  - `test_mu16_refuses_broken_trace`: a COMPLETED event without QUEUED raises.
  - `test_mu16_shares_and_halves` (R1, R2): on a synthetic trace with a known 20 % of time at 15 running, `share_time_at_k` is about 0.80. A rate step between the halves shows in `halves_relative_diff`.
- [ ] **Step 2: Run them.** Expected: FAIL (module missing).
- [ ] **Step 3: Implement** `mu16_from_trace`. Do not import `analysis.*` in src: `service_rate.py` is not in the release set.
- [ ] **Step 4: Run them.** Expected: PASS.
- [ ] **Step 5: Commit.** `feat(paper1): pure mu_hat(16) estimator from the admission trace (amendment B2)`.

### Task 5: Closed-loop capacity qualification in `estimate` (B2)

**Files:**
- Modify:
  - `src/paper1/nvidia_commands.py`: `_run_estimate_cmd` around :4085-4356, the `capacity_search` call at :4290, `_LiveCapProbe`;
  - `src/paper1/nvidia_calibration.py`: `capacity_report_to_dict` / `_from_dict` / `verify_capacity_report` around :630-639;
  - `src/paper1/nvidia_evidence.py:720-782` (capacity payload).
- Test: `tests/test_nvidia_capacity_closed_loop.py`, plus the freeze tests that read capacity reports.

**Interfaces:**
- Consumes: `mu16_from_trace` (Task 4); the CAP-CAL TRAIN pool (`select_cap_cal_prompt_pool_label_free`, `nvidia_calibration.py:1931`); `NvidiaRuntime` closed-loop execution with the admission-trace sidecar (`nvidia_runtime.py:3900, 4959-4988`).
- Produces:
  - `def mark_balanced_order(pool_by_mark: Mapping[str, Sequence[str]], n_attempts: int, seed: int) -> list[str]`. It builds blocks of 4, one prompt per mark, shuffled within the block with `random.Random(seed)`, cycling a mark's prompts when it runs out. It records `reuse_factor`.
  - A closed-loop run per model and replicate:
    - concurrency 16;
    - attempts until D₁₆ ≥ `qualification_completions` (1 600 by default; 3 200 when set) or until an attempt budget of `ceil(1.5 × (qualification_completions + 116))` (R1);
    - seeds `[1101, 1102]` for replicates 1 and 2 (pilot 2 runs both; DEV and FINAL run replicate 1 only);
    - `replicates` and `qualification_completions` are read from a new signed TOML table `[capacity_qualification]` (pilot: `replicates = 2`, `qualification_completions = 1600`; dev, dev-3b, main and final: `replicates = 1`, `qualification_completions = 1600`). They are carried into the runtime config by `signed_runtime_values`. A missing key refuses with `CAPACITY_QUALIFICATION_CONFIG_MISSING` (R5).
    - raw evidence under `qualification/capacity-cl/<model>/rep<r>/`, with the same files as a collect run.
  - `capacity-<model>.json`, schema `paper1-nvidia-capacity-v3`. Fields:
    - `method: "CLOSED_LOOP_MU16"`, `status` (`RESOLVED`, `UNRESOLVED` or `CAPACITY_REPLICATES_DISAGREE`);
    - `lambda_cap_hat_rps`: the mean of the replicates' `mu16_rps`;
    - `replicates[]`: per replicate `{seed, d16, tau16_s, mu16_rps, completions, completion_ratio, reuse_factor, share_completions_at_k, share_time_at_k, mu16_first_half_rps, mu16_second_half_rps, halves_relative_diff, evidence_sha256}` (R1, R2);
    - `replicate_relative_diff`, `next_qualification_completions` (1 600 or 3 200), `bracket_rps: null`;
    - `probes[]`: the check probe from Task 6, or empty;
    - the existing provenance fields and `evidence_sha256`.
  - `capacity_report_from_dict` accepts v2 (unchanged path) and v3. Freeze reads `lambda_cap_hat_rps` from either and refuses any status other than `RESOLVED`.
  - The CAP-CAL bisection and R0 are not called in v4.
  - DEADLINE-CAL still runs at 0.40 × λ̂_cap.

- [ ] **Step 1: Write the failing tests** (fake engine and fake clock, following `tests/test_nvidia_v4_cap_cal_label_free.py` and the rehearsal fake engine):
  - `test_mark_balanced_order_blocks`: every block of 4 has one prompt per mark; the same seed gives the same order; `reuse_factor` is computed.
  - `test_closed_loop_capacity_resolves_and_writes_v3`.
  - `test_closed_loop_capacity_unresolved_when_d16_short`.
  - `test_closed_loop_capacity_unresolved_when_completion_ratio_below_099`.
  - `test_replicate_agreement_boundaries`: relative differences 0.029, 0.031, 0.049 and 0.051 give, in order, `RESOLVED` with next size 1 600; `RESOLVED` with 3 200; `RESOLVED` with 3 200; `CAPACITY_REPLICATES_DISAGREE`.
  - `test_freeze_refuses_disagreeing_replicates`.
  - `test_v2_capacity_reports_still_load`: the rental-1 export's capacity files load through `capacity_report_from_dict`.
  - `test_rental1_measurement_report_unchanged`: running `measurement_report_v4` on `~/paper1-results/nvidia-campaign-v4-pilot-rental1/analysis-extract-001` gives a report equal to `reports-001/measurement_report_v4.json`, apart from code hashes. Skip with a reason if the export is absent, but **fail under `--gate`**.
  - `test_v4_estimate_no_longer_runs_capacity_search`.
  - `test_capacity_qualification_config_required` (R5): a v4 config or runtime config without `[capacity_qualification]`, or without either key, refuses. Pilot reads 2 / 1 600; main reads 1 / 1 600.
  - `test_attempt_budget_is_1_5x` (R1): for n = 1 600 the budget is `ceil(1.5 × 1 716)` = 2 574, and the run stops at D₁₆ = n.
- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Implement** to the interfaces. The replicate relative difference is `|a − b| / mean(a, b)`.
- [ ] **Step 4: Run them**, plus `tests/test_nvidia_calibration.py`, `tests/test_nvidia_v4_cap_cal_label_free.py`, `tests/test_cap_cal_construct_validity.py`, and every test that reads `capacity-<model>.json` (grep `capacity_report_from_dict`). Expected: PASS. Update obsolete expectations with marker B2.
- [ ] **Step 5: Commit.** `feat(paper1): closed-loop mu_hat(16) capacity qualification replaces the CAP-CAL bisection in v4 (amendment B2)`.

### Task 6: Check probe and X1 stop rule

**Files:**
- Modify:
  - `src/paper1/nvidia_calibration.py`: add the constants;
  - `src/paper1/nvidia_commands.py`: `second_source_values` around :700-745, `_LiveCapProbe.run_poisson_probe` around :2920-3095, `_run_estimate_cmd`.
- Test: `tests/test_nvidia_check_probe.py`, `tests/test_runtime_config_second_sources.py:19-37`, `tests/test_nvidia_config_key_guard.py:104-112`.

**Interfaces:**
- Produces:
  - `CHECK_PROBE_RATE_FRACTION = 0.80`, `CHECK_PROBE_WINDOW_S = 480.0`, `CHECK_PROBE_SUBWINDOW_S = 120.0`;
  - `HARD_OVERLOAD_REASONS = frozenset({"COMPLETION_RATIO_BELOW_099", "MODEL_OR_SERVER_ERROR", "SAFETY_CAP_REACHED"})`;
  - `def check_probe_outcome(evaluation: ProbeEvaluation) -> Literal["PASS", "FAIL_RECORDED", "HARD_OVERLOAD"]`.
- In v4, `second_source_values` derives `poisson_window_*` = 480 and `poisson_subwindow_seconds` = 120 from these constants; v3 keeps 120 / 30. Telemetry samples become `int(480)`.
- Estimate behaviour:
  - It runs one probe at 0.80 × λ̂_cap after Task 5's run.
  - It records the probe in `capacity-<model>.json.probes`.
  - On `HARD_OVERLOAD` it stops the stage with `CHECK_PROBE_HARD_OVERLOAD`, writing the evidence first and no `estimate.json`.
  - On `FAIL_RECORDED` it prints `CHECK_PROBE_FAIL_RECORDED: <reasons>` and continues.

- [ ] **Step 1: Write the failing tests.** `test_check_probe_outcome` is parametrized over:
  - each hard reason → `HARD_OVERLOAD`;
  - `QUEUE_SLOPE_EXCEEDED` alone → `FAIL_RECORDED`;
  - `QUEUE_DRIFT_EXCEEDED` alone → `FAIL_RECORDED`;
  - slope together with a hard reason → `HARD_OVERLOAD`;
  - no reasons → `PASS`.

  Also:
  - `test_estimate_continues_on_slope_only_fail`;
  - `test_estimate_stops_on_timeout_in_probe`;
  - `test_v4_second_source_window_is_480_120`.
- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Implement** to the interfaces.
- [ ] **Step 4: Update** `tests/test_runtime_config_second_sources.py:36-37` and `tests/test_nvidia_config_key_guard.py:104-112` for v4 with marker X1, then run all files. Expected: PASS.
- [ ] **Step 5: Commit.** `feat(paper1): check probe at 0.80 lambda_cap with 480/120 s windows and the X1 stop rule`.

### Task 7: Send-to-QUEUED gap reporting (C2)

**Files:**
- Modify: `analysis/preregistered/raw_bundle_fields_v4.py:44-183`, `analysis/preregistered/measurement_report_v4.py:432-505`.
- Test: `tests/analysis/test_v4_send_queued_gap.py`.

**Interfaces:**
- `RunRawFields` gains `send_to_queued_ms: tuple[float, ...]`.
  - The join: observation `request_id` → `request_rows[*].engine_request_id` → trace `QUEUED.native_queued_ns`.
  - The gap is `(native_queued_ns − client_send_ns) / 1e6`.
  - Rows that do not join are counted in `send_to_queued_unjoined`.
- The report's per-run section `send_to_queued`: `{median_ms, p99_ms, share_above_100ms, share_of_mean_t, joined, unjoined}`.
- Per row, `t_client_ms = t_ms + gap_ms` is available to `campaign_rows` consumers.
- The section is reported only; it is not a check outcome.

- [ ] **Step 1: Write the failing tests.**
  - `test_gap_join_and_stats` on a hand-made run of 5 requests with known stamps.
  - `test_gap_missing_trace_counts_unjoined`.
  - `test_rental1_gap_matches_items_1_4`: on the rental-1 export, the median and p99 for the run `main7b-OPEN-DEV-LONG-RHO075` equal the values in `docs/evidence/pilot-v4-rental1-analysis-2026-11-25/items-1-4/pilot-items-1-4.md`, within 0.01 ms. Skip if the export is absent; fail under `--gate`.
- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Implement** to the interfaces.
- [ ] **Step 4: Run them**, plus `tests/analysis/test_v4_measurement_checks.py` and `tests/analysis/test_v4_diagnostics.py`. Expected: PASS.
- [ ] **Step 5: Commit.** `feat(paper1): report the send-to-QUEUED gap and T_client per run (amendment C2)`.

The C3 sensitivity analyses (verdicts on T_client; models on realised QUEUED times) belong to the S10 analysis chain, not the image. Record this in the evidence README.

### Task 8: Rebuild the workload assets for M*

**Files:**
- Modify (generated): `environment/nvidia/release-assets-v2/manifest.json` (tracked) and the ignored `workloads/` tree.

- [ ] **Step 1: Rebuild.** Run `paper1ctl build-assets-v3 --config configs/nvidia-campaign-v4-main.toml --slice-dir environment/nvidia/release-assets-v2/workloads/slice --snapshots main7b=<…> external3b=<…> --out environment/nvidia/release-assets-v2 --dropped-from <the recount manifest named in the current manifest>`.
  - The snapshots are the tokenizer snapshot directories under `release-assets-v2/snapshots/`.
  - Back up the old tree to `/private/tmp/assets-v2-before-mstar/` first.
- [ ] **Step 2: Check the result.**
  - Every MIX1 row has `output_tokens_max == 1024`. E1 P05 rows are (4096, 1024).
  - `prompt_bank_v2_sha256`, `slice_bindings` and the dropped lists are unchanged.
  - `attempt_counts.MEASUREMENT == 305525`.
  - Print only counts and digests.
- [ ] **Step 3: Commit** `manifest.json`: `build(paper1): workload assets v2 rebuilt for M* = 1024 and P05 (4096, 1024)`.

### Task 9: T3 chain coverage of the new estimate path and the cap on the wire (R3, R4)

**Files:**
- Modify: `tests/test_t3_rental_day_chain.py`, `tests/t3_fake_vllm/chain.py` and the fake vLLM it uses.
- Create: `tests/t3_fake_vllm/test_estimate_v4_chain_scenarios.py`, if a separate module keeps the chain readable.

**Interfaces:** it consumes the estimate behaviour of Tasks 5 and 6, and the D1 file `raw/<run>/generation-params.json` (fields `first_request_params`, `deviation_counts`, `per_mode`).

- [ ] **Step 1: Extend the Linux chain.** `test_full_rental_day_chain_on_linux` runs estimate through the real subprocess path:
  - closed-loop capacity, two replicates (pilot config);
  - the check probe;
  - DEADLINE-CAL;
  - `estimate.json`;
  - freeze reading the v3 capacity file.

  Its assertions: `capacity-<model>.json` has schema v3, status `RESOLVED`, and two replicates. Freeze succeeds.
- [ ] **Step 2: Add three chain scenarios.** The fake vLLM is configured to produce each outcome:
  - `UNRESOLVED`: too few completions, through a forced error rate;
  - `CAPACITY_REPLICATES_DISAGREE`: the second replicate is about 8 % slower;
  - `CHECK_PROBE_HARD_OVERLOAD`: timeouts in the probe.

  Assert the status, that no `estimate.json` is written where the stage stops, and the printed codes.
- [ ] **Step 3: Assert the cap on the wire (R3).** After the chain's collect, `generation-params.json` of every MIX1 NATURAL_EOS run has `max_tokens` = 1024 with zero deviations, `ignore_eos` false and `min_tokens` absent. Every E1 run has its fixed pair (`max_tokens` = `min_tokens` = the cell cap, `ignore_eos` true).
- [ ] **Step 4: Run what can run on the Mac.**
  - These chain stages are post-qualify, so on macOS they skip by the 2026-11-21 decision. Run them on the Mac only to the extent the test file allows (collection, the qualify stage).
  - Execution happens in the in-image check and at T9 (Linux). State this in the report; it is not a pass.
  - If a scenario can run on the Mac without timing sensitivity (`UNRESOLVED` through a forced error rate), make it Mac-runnable and run it.
- [ ] **Step 5: Commit.** `test(paper1): T3 chain covers the v4 estimate path, its three failure statuses and the cap on the wire (R3, R4)`.

### Task 10: Operator documents (R6)

**Files:**
- Modify: `docs/plans/2026-11-25-paper1-v4-run-limits-operator-addendum-plan.md` (Vietnamese) and the rental-day checklist it references, on this branch.

- [ ] **Step 1: Describe the new estimate step**: closed-loop capacity per model (replicates from the config), then the check probe, then DEADLINE-CAL. Give its expected duration as a formula of λ̂_cap and n; the exact number goes in the pilot-2 run table.
- [ ] **Step 2: Give the operator's action for each new status:**
  - `UNRESOLVED`: stop; copy the evidence; report to the reviewer; no rerun without approval.
  - `CAPACITY_REPLICATES_DISAGREE`: stop before freeze; report.
  - `CHECK_PROBE_HARD_OVERLOAD`: stop; report.
  - `CHECK_PROBE_FAIL_RECORDED`: continue; note it in the log.
- [ ] **Step 3: Commit.** `docs(paper1): operator addendum - v4 estimate with closed-loop capacity, check probe and their statuses (R6)`.

### Task 11: Release cut

**Files:**
- Modify: `src/paper1/nvidia_release.py:296-396` (`REQUIRED_RELEASE_SOURCE_FILES`), `environment/nvidia/release.json` (by the script only), and the count tests.

**Interfaces:** the tracked set grows from 93 to **97** files, adding:
- `src/paper1/generation_evidence.py`;
- `src/paper1/nvidia_feasibility.py`;
- `src/paper1/nvidia_timing_prior.py`.

- `src/paper1/nvidia_capacity_cl.py` (Task 4).

- [ ] **Step 1: Add the four modules** to the tuple. Update the literal counts in:
  - `tests/test_nvidia_remediation_audit.py:828, 866, 903`;
  - `tests/test_nvidia_release_v4_campaigns.py:104-124` (the `added` lists);
  - `tests/test_nvidia_lock_weights.py:318`;
  - `tests/test_m4_2_adversarial_challenger.py:137`.

  Use marker B2 for the capacity module and `release cut` for the other three.
- [ ] **Step 2: Sync.** Run `scripts/sync_release_hashes.py`. It must end with `verify_release_descriptor`, and `verified_file_count == 97`.
- [ ] **Step 3: Check.** `paper1ctl release-check --descriptor-only` passes, and `tests/test_nvidia_raw_evidence.py::test_release_tracked_modules_import_closure` passes.
- [ ] **Step 4: Commit** the tuple, `release.json`, the synced docs/tests and the count tests: `release(paper1): cut for the uniform-cap amendment (97 tracked files)`.

### Task 12: Gates G1–G3, evidence, push, stop

**Files:**
- Modify: `docs/evidence/run-limits-impl-2026-11-25/README.md` (new section "Amendment implementation and gates").

- [ ] **Step 1: G2 prerequisites.**
  - Reinstall the T3 harness venv `~/paper1-builds/t3-harness-venv` as an editable install of this worktree.
  - Run `paper1ctl prepare-assets --release environment/nvidia/release.json --asset-root ~/paper1-builds/assets-<sha8> --hf-cache ~/paper1-builds/hf-weights --require-full-weights`.
  - These are local and need no download if the weights are already cached. If a download would be needed, **stop and ask**.
- [ ] **Step 2: G1.** Run the full suite with `--gate`. Expected: failures are exactly the 15 ids of `tests/baseline-failures.txt`. List the ids that disappeared against the 62 of gate run C2.
- [ ] **Step 3: G2.** `tests/test_t3_rental_day_chain.py::test_production_qualify_on_the_fake_engine` must pass, not skip. Map L4, L5, L6, L7 and the 7B→3B switch after a resolved stop to the chain scenarios or unit tests that cover them (grep the test names), and say which exist only as unit tests.
- [ ] **Step 4: G3.** List the skipped tests with their reasons. `test_full_rental_day_chain_on_linux` skips on macOS by the 2026-11-21 decision; it runs in the in-image check and T9. State that open point for the reviewer.
- [ ] **Step 5: Wrap up.** Write the README section, run `graphify update .`, push the branch, and **stop**. The Docker build, in-image checks, image push and T9 need the researcher's approval.

## Self-review notes

- **Spec coverage.**

  | Amendment item | Task |
  |---|---|
  | A1 | 1 |
  | A4 | 2 |
  | A5 (oracle definition) | none: analysis-side, already in `evaluate.py:1140-1170`, no change |
  | B2 | 4, 5 |
  | X1 | 6 |
  | B3 | 3 (constants) |
  | B3 budget caps | none: the estimate, qualify and whole-rental caps go into the pilot-2 run table (step 5) |
  | B4 | done (`6ec49ef`, `4cc6547`) |
  | C1 | no change |
  | C2 | 7 |
  | C3 | S10 (noted) |
  | D1–D3 | done (D3 is a pilot-2 action) |

- **Open decisions made in this plan, for the reviewer:**
  1. Seeds 1101 and 1102 for the qualification replicates.
  2. The μ̂(16) window skips the first 100 completions.
  3. The attempt budget is 1.15 × (n + 116).
  4. λ̂_cap is the mean of the replicates when two are run.
  5. The sealed slice and its `mix_marks` field are not rebuilt.
  6. The bank table `_V4_OUTPUT_MAX_BY_L` is unchanged.
  7. The v3 path keeps the old caps.
