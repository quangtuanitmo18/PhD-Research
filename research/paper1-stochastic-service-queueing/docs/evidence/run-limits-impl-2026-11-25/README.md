# Run-limits implementation evidence, 2026-11-25

Implementation of the signed record `docs/decisions/2026-11-25-paper1-v4-run-limits-and-continue-rule.md` (L1-L9, L2 = T-b).
Branch: `feature/paper1-v4-run-limits`, cut from `feature/paper1-pilot-rental1` at `3df604a`. Not pushed. Operator guidance: `docs/plans/2026-11-25-paper1-v4-run-limits-operator-addendum-plan.md`.

Section legend: "Verified by running" = a command was run and its result is quoted from the task report. "Inferred from reading" = not run.

## Commits (`git log --oneline 3df604a..HEAD`, oldest first)

- `d68ea7d` fix(paper1): clear the backend halt after a valid unconfirmed-stop resolution (3B served as main7b)
- `0837b8c` feat(paper1): warm-up failure reason codes per the signed run-limits record L3
- `cf062b7` feat(paper1): timing prior from warm-up evidence only (input to run-limits L2/L6)
- `9af02fc` refactor(paper1): share the archive-vs-SHA256SUMS check between verify-copy and the timing prior
- `f7f9188` feat(paper1): per-run warm-up timeout frozen at freeze (run-limits L2, T-b)
- `087fbfd` fix(paper1): conservative stage bound, prior provenance and candidate-main prior (L2 review round 1)
- `08f4a2f` feat(paper1): collect applies the frozen warm-up timeout; warm-up no longer clamped at 1800 s (L2)
- `28b91da` feat(paper1): feasibility report and freeze gate (run-limits L6)
- `5e10e35` feat(paper1): a local run failure no longer ends collect when quiescence is confirmed (run-limits L4)
- `f316f39` fix(paper1): L4 recovery review round 1 (signal stop, ancestor chain, stop without drain, stop reason)
- `5e1534c` feat(paper1): one end-of-campaign rerun for warm-up timeouts, every attempt kept (run-limits L5)
- `1490eb5` fix(paper1): an unconfirmed-stop resolution binds to the stop it resolves (run-limits L9)
- `458d035` fix(paper1): L9 review round 1, a resolution binds to the stop's own id (ruling R18)
- `33d5b86` feat(paper1): stage budgets checked in-stage, finished overruns kept, signals billed (run-limits L8)
- `647a1df` feat(paper1): rehearsal adds the slowest cell per family and both model switches (run-limits L7)
- `42b4bc0` fix(paper1): L7 review round 1, rehearsal cap sized from the real rental-1 prior with a rerun and a floor (ruling R20)

By task: T1 `d68ea7d` (halt clear, 404 fix); T2 `0837b8c` (L3 reason codes); T3 `cf062b7`, `9af02fc` (timing prior, shared verify); T4 `f7f9188`, `087fbfd` (L2 per-cell timeout); T5 `08f4a2f` (collect applies it); T6 `28b91da` (L6 feasibility); T7 `5e10e35`, `f316f39` (L4); T8 `5e1534c` (L5); T9 `1490eb5`, `458d035` (L9); T10 `33d5b86` (L8); T11 `647a1df`, `42b4bc0` (L7).

## Verified by running (per task; counts from `task-N-report.md` and the SDD ledger)

Every task also ran `ruff check` on its changed files and `git diff --check`: clean. From T4 on, tests ran with an absolute `PYTHONPATH` (ruling R8).

| Task | Commands and counts |
|---|---|
| T0 baseline | 17 files: 224 passed, 7 failed (worktree environment, ruling R4) |
| T1 | new test + `test_unconfirmed_stop_resolution.py` + `test_each_model_is_served_under_its_own_name`: 8 passed (223 s) |
| T2 | `test_warmup_reason_codes`, failure_detail, w1_measurability, rehearsal_collect_e2e: 18 passed; clock-contract subset 6 passed; later clock-contract rerun with reason_codes: 16 passed (143 s) |
| T3 | `test_nvidia_timing_prior.py` 6 passed; with campaign, operator_workflow, resolution, export suites 71 passed, 5 failed (baseline); after fix, extra verify-copy files 16 passed, 5 failed, 1 skipped (R7) |
| T4 | warmup_timeouts + freeze_estimate_e2e: 19 passed; wider freeze-related set: 226 passed, 16 failed (7 baseline, 9 `test_nvidia_release_integration` release-pin class); after fix round: `test_nvidia_warmup_timeouts.py` 21 passed; broader 79 passed, 7 failed (all baseline) |
| T5 | 113 passed (390 s); second list 137 passed, 5 failed (baseline) |
| T6 | `test_nvidia_feasibility.py` 11 passed; with warm-up 41 passed; broader 91 passed, 5 failed (baseline); every freeze-driving suite 280 passed, 1 failed (release pin, R7c) |
| T7 | `test_continue_after_local_failure.py` 15 passed; `test_unconfirmed_stop_resolution.py` 6 passed (unmodified); covering list 218 passed, 5 failed, 1 skipped; further set 313 passed; fix round 1 reruns |
| T8 | `test_rerun_after_warmup_timeout.py` 8 passed; covering 124 passed, 0 failed; second list 98 passed, 5 failed (baseline) |
| T9 | 67 passed (229 s) then, after fix round 1 (`458d035`), 77 passed (354 s), 0 failed |
| T10 | `test_stage_budget_overrun.py` 5 passed (RED was 5 failed), with budget_scope 12 passed; 151 passed, 6 failed and 265 passed, 7 failed, none from this task (release pins and baseline) |
| T11 | rehearsal + rehearsal_collect_e2e + budget_scope: 35 passed (170 s) after R20; earlier 107 passed across six files |
| Controller real-data check | see the last section |

## Rulings R1-R21 (one line each)

- R1: T4 entries carry `expected_drain_s`, so T6 keeps its signature.
- R2: `--timing-prior` optional at freeze; without it the old limits apply and `NO_TIMING_PRIOR` is printed. The addendum makes it mandatory for main.
- R3: missing `estimate.json` gives `eta_upper_seconds: null` and a `NO_ESTIMATE` warning.
- R4: 7 worktree failures are missing git-ignored release assets, not code; listed in `worktree-baseline-failures.txt`.
- R5: GPU name comes from `preflight.json`; the prior reads only `raw/<run>/` evidence.
- R6: run to cell mapping comes from the campaign TOML inside the archive, not run-id parsing.
- R7: remediation_audit digest failures are release-pin class, expected until a new release (and one environment failure from the editable install).
- R7b: 9 `test_nvidia_release_integration` failures presumed the same class; predate T4 (seen at `9af02fc`).
- R7c: `test_release_tracked_modules_import_closure` fails because the new modules are outside the release file set.
- R8: absolute `PYTHONPATH` for every test command from T4 on.
- R9: `candidate-main` passes `--timing-prior`; `timing_prior_sha256` stored in the freeze; `PRIOR_CONCURRENCY_MISMATCH` added.
- R10: conservative per-completion bound `max(max_{c_p<=c} t_p/c_p, max_{c_p>=c} t_p/c)` for runs below every prior cell.
- R11: one GPU-name lookup shared by producer and consumer.
- R12: outer watchdog margin 30 s (class C) so the inner warm-up deadline fires first; third 1800 s clamp raised to the plan timeout.
- R13: the feasibility report is computed inside `prepare_candidate_main_manifest`; its digest is bound only when a prior is used; total check applies with or without a prior.
- R14: T7 fix round includes signal handling in recovery, ancestor-chain exclusion, stop without drain, a production-branch test, `POST_FAILURE_CHECKS_FAILED`.
- R15: no code exception for rsync; the addendum forbids reading the live campaign dir during collect.
- R16: `rerun_runs` only in the verify-copy receipt, not in the export inventory.
- R17: v2 resolution records also bind `runs_status`; ledger history key and `STOP_REASON_MISSING` accepted.
- R18: each unsafe stop gets its own `unconfirmed_stop_id`; resolutions bind to it; v1 records keep reason-only validation; export passes usage.
- R19: accept the watchdog change in `nvidia_runtime.py` and the extra in-stage budget checks for L8.
- R20: rehearsal cap sized from the real rental-1 prior plus one P05 rerun, x1.5, floor 2700 s / 2.0 USD (result 4200 s / 3.0 USD; superseded by the final review I4 fix: 5400 s / 3.5 USD).
- R21: final review fix wave, one fix agent: C1, I1, I2, I3, I4, M1, M2, M3, M4, M5; M6 deferred.

## Deferred minor findings (not fixed)

- T1: no `rc` / `server_restarts` assertion; `getattr` skip residual risk.
- T2: duplicated `noqa`; cross-test import.
- T3: `re.match` with `$` should be `fullmatch` (`nvidia_timing_prior.py:122-139`); malformed evidence raises KeyError/AttributeError not ValueError; mixed-seed cells are optimistic when one seed timed out; duplicate tar member names, last wins; test re-implements `_allowed`.
- T4: `test_campaign_frozen_without_timeouts_resumes_with_config_timeout` is not a real resume (T5 added one); `test_no_source_refuses` misnames the run and lacks open-loop cases; `normalize_warmup_timeouts` drops unknown keys and does not check positivity; `t_hat_s` for `PRIOR_STAGE_BOUND` is derived; duplicated docstring item (`nvidia_feasibility.py:13-18`); no both-or-neither invariant for `warmup_timeouts` / `timing_prior_sha256`.
- T5: duplicated budget-stop branch (`nvidia_campaign.py:1266-1281` vs `:1295-1308`); `budget_caused` has no tolerance (`nvidia_runtime.py:6826-6829`); no NV-path collect test for the frozen timeout; dead 1800 s check (`nvidia_campaign.py:375`).
- T6: drain counted twice (conservative); per-run measurement time not in the report; `feasibility-report.refused.json` is overwritten and exported; re-freeze after `estimate.json` change refuses with a generic code; `estimate.json` provenance not bound.
- T7: `server_stop.passed` covers registered workers only; `_ensure_failure_artifact` can drop the checks when only `partial-observations.json` exists; ledger written directly, not via `_write_ledger`; breaker is per invocation; drain-phase outer preemption recorded as budget; GPU probe has no retry after SIGKILL (fixed in the final review wave, I2); signal window during artifact/ledger writes (`nvidia_campaign.py:~1455-1476`); 128+signal exit code and the no-`stop_without_drain` branch untested.
- T8: `rerun_runs` counts reruns never started; validator does not enforce the L5 rule; crash and guard paths untested; no per-attempt start time; timing prior ignores attempt-1 artifacts; signal window in `_begin_rerun`.
- T9 (fixed in the final review wave, I3): FLAG FOR FINAL REVIEW, latent fail-open: the loader overwrites the in-memory `unconfirmed_stop_id` from the ledger on every persist (`nvidia_runtime.py:1422-1424`); unreachable with the current call order. Also: ALREADY_RESOLVED check skips usage; export gate does not refuse on usage alone (pre-existing); orphan record on crash; CLI re-reads the ledger; `_gaps` shows only the latest resolution.
- T10: no estimate SIGTERM test; overrun plus failed gate not visible in the failure record (gate reasons win); inter-stage idle USD on the earlier authorization; estimate checks once per model; allowlist pins to Task 13.
- T11: half-nominal fallback for the 3B closed-loop cell is an assumption; move-last-base-run fallback branch untested; e2e test uses `_dev_prior`.

## Controller's real-data check (verified by running)

`paper1ctl timing-prior` on the real rental-1 export (archive `17ac2c82...8991`): rc 0, gpu `NVIDIA A100-SXM4-80GB`, 16 cells. P05 6.394 s (FAILURE_WINDOW), K01 1.614 s, P04 3.057 s. No external3b closed-loop cell. Saved as `tests/data/rental1-timing-prior.json` (warm-up-derived only). Consequence: a main freeze with this prior refuses `FEASIBILITY_NO_TIMING_SOURCE` for the CL-MIX1-3B runs (open issue, addendum section 5).

## NOT verified

- The real vLLM 404 path (T1): the fake engine accepts any model name. The fix is covered by the persisted-flag simulation and by `test_model_switch_after_recovered_failure_uses_new_name`.
- Real A100 timing of the new paths (per-cell timeouts, recovery checks, rerun, rehearsal cap). All numbers come from fixtures and the rental-1 prior.
- Release-pin suites are expected to fail until a new release: `test_nvidia_remediation_audit`, `test_nvidia_release_integration`, `test_nvidia_raw_evidence::test_release_tracked_modules_import_closure`, `test_v4_runtime_config_allowlist`. Not edited, not xfailed.
- The 7 worktree-baseline failures (R4) are environmental and are rechecked in Task 13 in a checkout that has the assets.
- Statements about behavior in the addendum that are not in the task reports (for example the exact stderr text) were taken from the ledger and the record, not re-run.

## Final review fix wave (ruling R21)

Commits (oldest first): `06d18a4` (C1, M1, M4, I2), `9653921` (I3, M5), `d03ab52` (I4), `7a0bcde` (I1), and the docs
commit that adds this section (addendum sections 5 to 10, this README). Fix report:
`.superpowers/sdd/2026-11-25-paper1-v4-run-limits-implementation-plan/final-fix-report.md` (in the worktree, not tracked).

| Finding | Change | Tests (RED before the fix, GREEN after) |
|---|---|---|
| C1 (critical, fail-open) | Failed L4 post-failure checks now call `mark_unconfirmed_stop("POST_FAILURE_CHECKS_FAILED:<run_id>")`: the stop gets its own `unconfirmed_stop_id` (L9) and the ledger and `budget-usage.json` record it. A plain `collect` is refused; the operator runs `stop-owned` (the lock stays quarantined) and `resolve-unconfirmed-stop`, which re-runs the four checks with no lock held | `test_failed_post_failure_checks_gate_the_next_collect` |
| M1 | `stop_reason` is cleared on entering COLLECTING; every stop reason is appended to `stop_history` (`utc`, `reason`) when set; a pre-history ledger keeps its old reason with `utc: null`; finalize sets `BUDGET_CEILING_EXCEEDED` only when no stop reason was set in this invocation | `test_resumed_campaign_clears_stale_stop_reason_and_keeps_history` |
| M4 | `local_failure_stop_clearances` entries carry the cleared stop's `unconfirmed_stop_id` | `test_recovery_keeps_launcher_lock` (extended) |
| I2 | L4 path only: the GPU and port probes are polled for up to `QUIESCENCE_PROBE_WAIT_S` = 60 s at `QUIESCENCE_PROBE_INTERVAL_S` = 1 s (injectable sleep and clock), pass as soon as both are clean, record `polls`; never clear: fail closed; a probe error fails at once. `resolve-unconfirmed-stop` stays single-shot | `test_gpu_released_within_the_probe_wait_lets_recovery_continue`, `test_gpu_never_released_stops_after_the_probe_wait`, `test_probe_error_fails_closed_without_waiting`; `test_failed_checks_stop_partial` expects `polls: 61` |
| I3 (latent fail-open) | (a) the watchdog loader keeps its own stop when already unsafe with an id; (b) resolve's `ALREADY_RESOLVED` check reads `budget-usage.json`; (c) when `budget-usage.json` records a stop the ledger does not, resolve binds the record to it, keeps the ledger's stale stop in the record (`ledger_stop_superseded`) and brings the ledger's current-stop reason and id up to it | `test_a_resolved_old_stop_in_the_ledger_never_covers_a_new_stop_in_usage` |
| M5 | resolve refuses `STOP_ID_MISSING` for a stop without an id unless the ledger is pre-R18 (no `unconfirmed_stop_id` key in the ledger or its budget block) | `test_resolve_refuses_a_stop_without_id_unless_the_ledger_is_pre_r18`; two fixtures that injected an id-less stop into a post-R18 ledger now inject it with an id from the real marking path (no expected value changed) |
| I4 | The rehearsal worst case counts the rerun run's attempt 1 at `timeout_s + 30 s` instead of its expected warm-up: 1948.5 + 669.6 + 833.7 = 3451.8 s; x1.5 = 5177.7 -> 5400 s; 3.285 -> 3.5 USD. Floor 2700 s / 2.0 USD kept | `test_rehearsal_cap_covers_expected_time_with_margin` |
| I1 | A rehearsal from a freeze without `warmup_timeouts` prints `REHEARSAL_L7_NOT_APPLIED: no frozen warm-up timeouts; rehearsal uses the 4 base runs` on stderr and records `rehearsal_selection` (`l7_applied`, `run_ids`) in the rehearsal ledger; no refusal | `test_rehearsal_without_frozen_timeouts_reports_l7_not_applied`; L7 e2e asserts `l7_applied: true`; `test_rental1_prior_has_no_source_for_the_3b_closed_loop_cell` documents the known gap |
| M2, M3 | Addendum: the ancestor-chain exclusion does not cover a `paper1ctl status` from a second SSH session; `watch`/`status` loops fold into section 7. The L4 row describes what runs (`stop_server_after_local_failure`, then `quiescence_checks` with the bounded probe wait), not "`stop-owned` rc 0" | docs only |

Verified by running: the covering set (16 files) after the last code commit; counts in the fix report. Not verified: real
A100 timing of the probe wait (how long a killed vLLM's 80 GB takes to be released); the 60 s bound is a judgement.

## Full suite (Task 13)

- **Checkout:** this worktree at `a75ea3d` (the last commit of the final fix wave), Python 3.12 from the shared `.venv`, with an absolute `PYTHONPATH` to this worktree (the venv's editable install points at another worktree).
- **Command:** `PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=$P/src:$P/tests:$P .venv/bin/pytest -q --tb=no -rfE -p no:cacheprovider --basetemp=/private/tmp/p1-pytest-t13-<ts> --junitxml=<junit>`. It ran 2026-11-25 07:49–08:57Z (1:07:36). Two earlier attempts at the same commit did not finish: the data volume was full (ENOSPC).
- **Result:** 3 535 passed, 138 failed, 500 errors, 7 skipped, 2 deselected, 0 xfailed.
- **Comparison with the base:** all 638 failing or erroring test ids were rerun at the branch base `3df604a`, in a fresh temporary worktree with the same command.
  - **636 fail there too** (136 failed, 500 errors, 2 passed). In a fresh worktree they lack untracked inputs: the pinned engine source of the engine-overhead and engine-event suites, `release-assets-v1`, workload skeletons, and `.venv-mlx`. The release-descriptor checks also already fail at the base. None of these is caused by this branch.
  - **2 fail only on this branch, both of the release-pin class listed above:**
    - `test_nvidia_remediation_audit::test_t12_protected_historical_checkpoints_and_readonly_release_digests` (release-tracked file digest mismatch);
    - `test_nvidia_raw_evidence::test_release_tracked_modules_import_closure` (the new modules `nvidia_feasibility` and `nvidia_timing_prior` are not in the release file set).
  - Both are expected until the new release is built (a separate step that needs the researcher's approval). They are not xfailed and not edited.
- **Not verified:** whether the 636 pass in a fully provisioned checkout (main checkout with release assets and `.venv-mlx`); the real vLLM 404 path; real A100 warm-up timing.
- **After the full suite:** `afa550c` adds the CPU identity (model, sockets, physical cores, logical CPUs, kernel) to the qualification evidence and to each run's `cpu-accounting.json`. This is Category A, evidence only, and the reviewer asked for it after the pilot. It was covered by targeted tests only, not by a full-suite rerun: `tests/test_nvidia_host_cpu.py` (10 passed), the evidence and preflight suites (225 passed, 6 skipped, 1 known release-pin failure), and the review's own run (23 passed). Evidence written before the change keeps its digest.

## Gate run C2 (reviewer review of PR #18, 2026-11-25)

- **Checkout and assets.** This worktree at `4cc6547`, provisioned with the git-ignored assets of the release worktree (`.venv-mlx`, `data/interim`, `release-assets-v1/v2` subtrees, copied from `paper1-v14-b3`). It therefore runs like the earlier T8 gates, not like the fresh-worktree run above.
- **Command.** `pytest -q --gate --tb=no -rfE -p no:cacheprovider`, with an absolute `PYTHONPATH`. Ran 12:49–13:59Z (1:09:55).
- **Result.** 4 131 passed, 77 failed, 8 skipped, 0 xfailed, 0 errors.
  - **15** are exactly the ids in `tests/baseline-failures.txt`. All of them fail; none passes.
  - **62** are outside the baseline:
    - **59 are release-descriptor class.** The descriptor `environment/nvidia/release.json` still pins the old file digests and file set. They show up as `FILE_DIGEST_MISMATCH`, `PREFLIGHT_RELEASE_DIGEST_MISMATCH`, "unverified release", the import-closure test, and the release-integration and adversarial-challenger cascades.
    - **2** are `test_nvidia_operator_workflow`. Its release extract lacks the new module `paper1.generation_evidence` (`ModuleNotFoundError`): the same cause, an outdated release file set.
    - **1** is `test_t3_rental_day_chain::test_production_qualify_on_the_fake_engine`. The shared `.venv`'s editable install points at `paper1-v14-b3` (environment, ruling R7).
- **T8 condition ("only the 15 baseline ids").** **Not met yet.** It cannot be met before the release descriptor is cut for the new image, with the new modules `nvidia_feasibility`, `nvidia_timing_prior` and `generation_evidence` and the new digests. That cut is the first step of the image build, after the step-3 amendment is signed. The gate must then be rerun.

## Uniform-cap amendment: notes before the gate

Recorded in the fix wave after the final whole-branch review of the uniform-cap amendment (2026-11-26).

- **(a) `_select_prompt_item` always uses the caller's cap.** `src/paper1/nvidia_commands.py` (`_select_prompt_item`, the
  `out_max = target_out` lines, about 2160-2165) no longer takes the chosen prompt's own cap. This also changes the v1-v3
  qualify and the preflight E0/state probes, not only v4. The effect is correct: E0 can no longer send 1 024 output tokens,
  and the A/B/C qualification regimes keep their caps (A1, ruling P4).
- **(b) The signed `docs/decisions/2026-10-16-nvidia-remediation-acceptance.md`.** `scripts/sync_release_hashes.py`
  rewrote its digests when the release was re-cut. Its label still says "87 tracked files" (the addenda at the end record
  87 -> 92 -> 93), while the set is now 98. The signed record is not edited further; this note is where the count is kept.
- **(c) The C3 sensitivity analyses** (verdicts on T_client; models simulated on the realised QUEUED times) belong to the
  S10 analysis chain, not to the image. Nothing in the image computes them.
- **(d) P15, open for the reviewer.** The closed-loop qualification uses the CAP-CAL TRAIN pool. Its L = 4 096 bin has
  about 258 prompts, so at 3 432 attempts per replicate (about 858 per mark) each prompt of that bin is reused about 3-6
  times, in both replicates. The two replicates therefore share most of their L = 4 096 prompts, and the 5 % agreement
  test understates the between-pool variance: agreement shows the run is repeatable on this pool, not that μ̂(16) holds on
  another draw of prompts.

## Uniform-cap amendment: implementation and gates

Gate run of 2026-11-25/26 (Task 12 of the uniform-cap amendment plan), at `4523f55`.

- **Commits** (`git log --oneline 78b85f9..4523f55`, oldest first): `f8d76ed` (A1), `0e1552a` (A4), `689ec08`,
  `37b7c48` (B3), `4233dec`, `283da44`, `6fc7cf0`, `bda34da` (B2), `d35f7f3`, `0075915`, `041b1d4`, `4f79142` (X1),
  `8d22b9d` (C2), `86d3731`, `eb19468` (workload assets for M* = 1 024), `6fe0f34` (T3 chain, R3/R4), `dc3fa9f`,
  `2e7a6d4` (addendum, R6), `ee589e3` (release cut), `561bdd2`, `7a5440b`, `fb40ed4`, `cce301c`, `9b94eb4`, `071ef76`
  (final-review fix wave), `4523f55` (release re-cut, 98 tracked files).
- **Release at G1.** `environment/nvidia/release.json` sha256 `034f7cf0d23d6126587470080e7c01c96ebb73d61ce85c034e3fa7ae6f2c096f`.
  After the guard fix below: `83dd821e1040196ebbdb163e2061bae696baa83c6a5125921b268f6a72415ff3` (build_code
  `110375d8e80eaa9ccfae14dc8b79f8a7f7eb43aac5d41380bc22d19d3f0ac1ac`).

### G2 prerequisites (local, no download)

- **Shared harness venv repointed.** `~/paper1-builds/t3-harness-venv` has no pip (it is a uv venv), so the offline
  uv equivalent was used: `uv pip install --python ~/paper1-builds/t3-harness-venv/bin/python --no-deps --offline -e
  <this worktree's project>`. `import paper1` now resolves to this worktree's `src/paper1/__init__.py` (before: the
  `paper1-v14-b3` worktree). **This venv is shared**: any other worktree's T3 run now tests this branch's code until it
  is repointed.
- **Prepared assets.** `paper1ctl prepare-assets --release environment/nvidia/release.json --asset-root
  ~/paper1-builds/assets-034f7cf0 --hf-cache ~/paper1-builds/hf-weights --require-full-weights` (shared `.venv`,
  `HF_HUB_OFFLINE=1`, no `--download-pinned-snapshot`): rc 0, `execution_ready` and `full_weights_ready` true for
  `main7b` and `external3b`, `local_files_only` true, no missing or mismatched files. Output:
  `~/paper1-builds/prepare-assets-034f7cf0.json`.
- `tests/t3_fake_vllm/chain.py` `missing_prerequisites()` returns `[]` on this Mac.

### G1: full suite under `--gate` (verified by running)

- **Command.** `PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=$P/src:$P/tests:$P .venv/bin/pytest -q --gate --tb=no -rfE -p
  no:cacheprovider --basetemp=/private/tmp/p1-pytest-g1-<ts> --junitxml=<junit>` (shared `.venv`, Python 3.12), run
  2026-11-25 21:18Z - 23:03Z (1:44:49).
- **Result.** 4 303 passed, **16 failed**, 10 skipped, 0 errors, 0 xfailed.
  - **15** are exactly the ids in `tests/baseline-failures.txt` (`comm`: none missing).
  - **1 is outside the baseline:** `tests/test_cli_refusals_are_explained.py::test_no_cli_refusal_is_silent[nvidia_commands.py]`,
    `nvidia_commands.py:4691: silent return 2`. Cause: the `CHECK_PROBE_HARD_OVERLOAD` stop added by `d35f7f3` /
    `0075915` (amendment X1) returns 2 right after `_write_estimate_failure(...)`, which is not in the guard's
    `REPORT_WRITERS`. The reason is in fact printed on stderr earlier, inside `_v4_check_probe`
    (`nvidia_commands.py:4415`, `CHECK_PROBE_HARD_OVERLOAD: <reasons> ...`), and the Linux-only chain scenario asserts
    that line, so the operator is not left without a reason; but the static rule of pass 2e T11 is broken. Not fixed in
    this task (fix = code or guard change, for the researcher to rule on).
- **Against gate run C2.** All 62 non-baseline ids of C2 pass now (release-descriptor class and the qualify
  environment failure, cleared by the re-cut and the venv repoint): 18 `test_m4_2_adversarial_challenger`, 9
  `test_nvidia_digest_pull_gate`, 9 `test_nvidia_release_integration`, 7 `test_nvidia_release_v2`, 5
  `test_v4_runtime_config_allowlist`, 4 `test_nvidia_remediation_audit`, 2 `test_nvidia_operator_workflow`, 2
  `test_nvidia_release_v4_campaigns`, and one each in `test_nvidia_lock_weights`, `test_nvidia_qualification`,
  `test_nvidia_raw_evidence`, `test_nvidia_release`, `test_release_hash_sync_tool`, `test_t3_rental_day_chain`.
- **T8 condition ("only the 15 baseline ids"): not met**, by the one guard failure above.

### Fix after G1: the silent `return 2` (controller, verified by running)

- **Change.** `src/paper1/nvidia_commands.py`: the `CHECK_PROBE_HARD_OVERLOAD` stop now ends with
  `return _refuse('estimate', 'CHECK_PROBE_HARD_OVERLOAD', ...)`, the same pattern as the `CAPACITY_UNRESOLVED` branch
  ten lines above. The exit code stays 2; one more stderr line (`estimate refused: CHECK_PROBE_HARD_OVERLOAD: ...`). No
  measurement path changes. The guard was not changed.
- **Release re-cut.** `scripts/sync_release_hashes.py`, run twice (idempotent): release.json `034f7cf0...` ->
  `83dd821e...`, build_code `454f4268...` -> `110375d8...`. As before, it rewrote the digest rows of the signed
  2026-10-16 acceptance record and the pins in the audit and challenger tests. 98 tracked files.
- **Assets for the new release.** `HF_HUB_OFFLINE=1 paper1ctl prepare-assets ... --asset-root
  ~/paper1-builds/assets-83dd821e --require-full-weights`: rc 0, `execution_ready`, `full_weights_ready` and
  `local_files_only` true for both models; nothing downloaded.
- **Targeted re-run** (shared `.venv`, `--gate`), not a second full suite:
  - the guard, `test_nvidia_check_probe.py`, and the 12 other files that held the 62 release-descriptor ids of C2
    (`test_m4_2_adversarial_challenger`, `test_nvidia_digest_pull_gate`, `test_nvidia_release_integration`,
    `test_nvidia_release_v2`, `test_v4_runtime_config_allowlist`, `test_nvidia_remediation_audit`,
    `test_nvidia_operator_workflow`, `test_nvidia_release_v4_campaigns`, `test_nvidia_lock_weights`,
    `test_nvidia_qualification`, `test_nvidia_raw_evidence`, `test_nvidia_release`, `test_release_hash_sync_tool`):
    **415 passed**, 0 failed (16:54);
  - `tests/test_t3_rental_day_chain.py`: **1 passed** (`test_production_qualify_on_the_fake_engine`), 1 skipped
    (Linux-only) (13:05).
  - A first attempt of this re-run failed with `ENOSPC` (disk full, pytest could not create temp dirs); not a code
    failure. The session's pytest temp dirs were deleted and it was run again.
- **Reading.** With the fix, the failures of the G1 run reduce to the 15 baseline ids. This is inferred from G1 plus the
  targeted re-run; the full suite was **not** re-run on `83dd821e`.

### G2: T3 chain (verified by running, in the G1 run)

- `tests/test_t3_rental_day_chain.py::test_production_qualify_on_the_fake_engine`: **passed** (787 s), not skipped.
- `tests/t3_fake_vllm/test_estimate_v4_chain_scenarios.py::test_estimate_unresolved_on_a_forced_error_rate` (the
  Mac-runnable `UNRESOLVED` chain scenario): **passed** (1 082 s). `test_forced_error_rate_is_unresolved_through_the_real_runtime`: passed.
- Skipped on macOS by the 2026-11-21 decision (run in-image and at T9): `test_full_rental_day_chain_on_linux`,
  `test_estimate_replicates_disagree_when_replicate_2_is_slower`, `test_estimate_stops_on_a_check_probe_timeout`.
- **Run-limits coverage (inferred from reading the tests, not separately run beyond G1).** The T3 chain does not
  exercise L4-L7 or the 7B -> 3B switch after a resolved stop: its freeze has no `--timing-prior` (so L6 takes the
  no-prior path and the rehearsal reports `REHEARSAL_L7_NOT_APPLIED`, 4 base runs), and no run fails in its collect.
  These exist **only as in-process unit / e2e tests** (fake engine, no subprocess chain):
  - L4: `test_continue_after_local_failure.py` (e.g. `test_warmup_timeout_on_run_2_runs_the_rest`,
    `test_three_consecutive_failures_stop_partial`, `test_failed_post_failure_checks_gate_the_next_collect`,
    `test_production_lifecycle_branch`);
  - L5: `test_rerun_after_warmup_timeout.py` (e.g. `test_timeout_run_is_rerun_once_at_the_end_and_completes`,
    `test_rerun_pass_runs_once_across_a_resume`, `test_rerun_of_3b_after_7b_uses_external3b_name`);
  - L6: `test_nvidia_feasibility.py` (e.g. `test_rental1_p05_under_old_limit_is_refused`,
    `test_total_over_70_percent_refused`, `test_freeze_refusal_writes_no_freeze_files`);
  - L7: `test_nvidia_rehearsal.py` (`test_rehearsal_adds_slowest_cell_per_family`,
    `test_rehearsal_order_has_both_model_switches`, `test_rehearsal_cap_covers_expected_time_with_margin`) and
    `test_nvidia_rehearsal_collect_e2e.py::test_rehearsal_of_a_prior_frozen_pilot_adds_the_extremes_and_both_switches`;
  - 7B -> 3B after a resolved stop: `test_resume_model_switch_after_resolution.py::test_first_model_switch_after_resolved_stop_uses_the_new_model_name`,
    with `test_continue_after_local_failure.py::test_model_switch_after_recovered_failure_uses_new_name`.

### G3: skips (verified by running, from the G1 junit)

10 skipped. T3: only the three Linux-only tests above (2026-11-21 decision). Others (pre-existing, need a real Linux
`/proc` or the image's vLLM; run in the Docker exercise and on the pod): `test_lifecycle_server_stop::test_the_vllm_holding_the_port_is_found_without_a_registry`;
`test_nvidia_preflight_pass2d::` `test_real_linux_default_mounts_source_is_readable`,
`test_real_linux_workspace_disk_probe_returns_a_number`, `test_real_linux_listening_sockets_probe_parses_this_host`,
`test_real_linux_cgroup_cpu_accounting_reads_this_host`, `test_in_image_vllm_source_exposes_the_pinned_kv_metric`,
`test_in_image_vllm_request_logging_is_off_by_default`.
**Open point for the reviewer:** `test_full_rental_day_chain_on_linux` and the two Linux-only estimate scenarios run
only in the in-image check and at T9.

### Push

Pushed after the fix and the targeted re-run (see above). G1 itself showed 15 baseline ids plus the one guard failure that the fix removes.

### NOT verified

- The full Linux chain (estimate v4 path with two replicates, check probe, freeze, rehearsal, reduced pilot) and the
  `CAPACITY_REPLICATES_DISAGREE` / `CHECK_PROBE_HARD_OVERLOAD` chain scenarios: Linux only, not run here.
- Real vLLM on an A100: none of the new paths has met a real engine.
- The main-chain estimate time with M* = 1 024 and two 1 600-completion replicates, and the replicate-to-replicate
  noise that decides `CAPACITY_REPLICATES_DISAGREE`: only fake-engine numbers exist.
