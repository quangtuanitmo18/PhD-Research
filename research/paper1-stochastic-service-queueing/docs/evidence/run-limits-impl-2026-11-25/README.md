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

## Rulings R1-R20 (one line each)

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
- R20: rehearsal cap sized from the real rental-1 prior plus one P05 rerun, x1.5, floor 2700 s / 2.0 USD (result 4200 s / 3.0 USD).

## Deferred minor findings (not fixed)

- T1: no `rc` / `server_restarts` assertion; `getattr` skip residual risk.
- T2: duplicated `noqa`; cross-test import.
- T3: `re.match` with `$` should be `fullmatch` (`nvidia_timing_prior.py:122-139`); malformed evidence raises KeyError/AttributeError not ValueError; mixed-seed cells are optimistic when one seed timed out; duplicate tar member names, last wins; test re-implements `_allowed`.
- T4: `test_campaign_frozen_without_timeouts_resumes_with_config_timeout` is not a real resume (T5 added one); `test_no_source_refuses` misnames the run and lacks open-loop cases; `normalize_warmup_timeouts` drops unknown keys and does not check positivity; `t_hat_s` for `PRIOR_STAGE_BOUND` is derived; duplicated docstring item (`nvidia_feasibility.py:13-18`); no both-or-neither invariant for `warmup_timeouts` / `timing_prior_sha256`.
- T5: duplicated budget-stop branch (`nvidia_campaign.py:1266-1281` vs `:1295-1308`); `budget_caused` has no tolerance (`nvidia_runtime.py:6826-6829`); no NV-path collect test for the frozen timeout; dead 1800 s check (`nvidia_campaign.py:375`).
- T6: drain counted twice (conservative); per-run measurement time not in the report; `feasibility-report.refused.json` is overwritten and exported; re-freeze after `estimate.json` change refuses with a generic code; `estimate.json` provenance not bound.
- T7: `server_stop.passed` covers registered workers only; `_ensure_failure_artifact` can drop the checks when only `partial-observations.json` exists; ledger written directly, not via `_write_ledger`; breaker is per invocation; drain-phase outer preemption recorded as budget; GPU probe has no retry after SIGKILL; signal window during artifact/ledger writes (`nvidia_campaign.py:~1455-1476`); 128+signal exit code and the no-`stop_without_drain` branch untested.
- T8: `rerun_runs` counts reruns never started; validator does not enforce the L5 rule; crash and guard paths untested; no per-attempt start time; timing prior ignores attempt-1 artifacts; signal window in `_begin_rerun`.
- T9: FLAG FOR FINAL REVIEW, latent fail-open: the loader overwrites the in-memory `unconfirmed_stop_id` from the ledger on every persist (`nvidia_runtime.py:1422-1424`); unreachable with the current call order. Also: ALREADY_RESOLVED check skips usage; export gate does not refuse on usage alone (pre-existing); orphan record on crash; CLI re-reads the ledger; `_gaps` shows only the latest resolution.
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

## Full suite (Task 13)

PLACEHOLDER for the controller. To fill: the exact command, the checkout used, passed / failed / xfailed counts, the comparison of the failure list with the baseline and the release-pin list above.
