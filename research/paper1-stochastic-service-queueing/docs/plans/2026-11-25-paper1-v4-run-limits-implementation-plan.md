# Run limits (L1–L9) and the 3B model-name fix — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Implement the signed run-limits record, so that a campaign no longer loses runs or stops because of limits whose only job is to protect time and money. Fix the bug that sent 3B requests under the name `main7b`.

**Architecture:**
- A new offline step builds a **timing prior** from the warm-up data of an earlier export. It reads no measurement data.
- `freeze` turns that prior into a **per-run warm-up timeout** and a **feasibility report**. Both are frozen into the scenario freeze and checked again at `collect`.
- At `collect`, when a run fails before measurement, the harness checks by itself that the engine is quiescent and goes on to the next run. A run that failed with `WARMUP_TIMEOUT` is rerun once at the end of the campaign.
- Stage budgets, unconfirmed-stop resolutions and the rehearsal set are tightened as the record says.

**Tech Stack:** Python 3.12, pytest, existing `paper1.nvidia_*` modules, fake-engine fixtures in `tests/v4_pilot_collect_fixtures.py`.

**Spec:** `docs/decisions/2026-11-25-paper1-v4-run-limits-and-continue-rule.md` (SIGNED 2026-11-25, L1–L9, L2 = T-b; file SHA-256 `787aa5f1…7547`, commit 666c006). Evidence: `docs/evidence/stage-c-collect-2026-11-24/`.

## Global Constraints

- **Branch.** Work on a new branch `feature/paper1-v4-run-limits`, cut from the tip of `feature/paper1-pilot-rental1` (which carries the signed record and this plan), in its own worktree. Never push to `main`.
- **Production code.** `src/paper1/` changes are authorized **only** for what this plan names (record L2–L9 and record §6). Image 2h, release `f054e2a9…be2c` and the frozen pilot campaign are not touched. The new release and image build are a later gate, which needs the researcher's approval.
- **No billable action.** No GPU run, no Docker build, no pod.
- **Not changed** (record §5):
  - `warmup_min` (100 / 200), the W-e gate (1.5, first and last 50 in dispatch order) and W-1 (at least 10 per window);
  - `request_timeout_s`, the sample targets and every estimator;
  - the TRAIN / SELECTION / FINAL splits;
  - the drain to empty;
  - `configs/nvidia-campaign-v4-*.toml`.
- **Data isolation.** The timing prior reads **only** `warmup-evidence.json` and `failure-artifact.json`. It never reads `observations.json`, `bundle.json`, `evidence/*` or anything under `sealed-final/`.
- **Changed test expectations.** Every changed expected value carries the comment `# by the signed run-limits record L<n> (2026-11-25)`. Never change an expected value for any other reason.
- **Old campaigns stay valid.** A campaign frozen before this change (no `warmup_timeouts` in its freeze, v1 resolution record, old reason codes) still resumes, exports, passes `verify-copy` and goes into the report. New optional freeze keys follow the `deadline_quantiles_ms` pattern (`nvidia_evidence.py:706`): absent means the payload and its digest are unchanged.
- **Constants from the record:**
  - warm-up timeout = `max(nominal, 2 × expected_warmup_s)`;
  - feasibility minimum ratio 1.5;
  - expected total at most 0.70 × the authorization (seconds and USD);
  - circuit breaker after 3 consecutive failed runs;
  - at most 1 rerun per run;
  - automatic rerun only for `WARMUP_TIMEOUT`.
- **Commands.** Run from `research/paper1-stochastic-service-queueing/` in the worktree. Worktrees have no `.venv`, so use the main checkout's interpreter:
  `PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src:tests:. /Users/quangtuan/Workspace/University/PhD/research/paper1-stochastic-service-queueing/.venv/bin/pytest -q --tb=short -p no:cacheprovider --basetemp=/private/tmp/p1-pytest-$(date +%s) <tests>`
  Lint with `…/.venv/bin/ruff check <files>`, then `git diff --check`.
- **Commits.** End every commit message with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`. After the last code task, run `~/.local/bin/graphify update .`.
- **Greps.** Always pass `--exclude-dir=release-assets-v2 --exclude='*.jsonl'`.

## Review Focus

1. **An old frozen campaign is resumed or exported with the new code** (the rental-1 pilot shape). Expected: no refusal, the timeout comes from `LimitsConfig`, the v1 resolution stays valid, and old reason codes are accepted. Pinned in Task 4 (`test_campaign_frozen_without_timeouts_resumes_with_config_timeout`) and Task 9 (`test_v1_resolution_with_matching_stop_still_validates`).
2. **The L4 process scan finds the collect process itself, or its parent shell.** Expected: those are not counted as foreign. Pinned in Task 7 (`test_recovery_checks_ignore_own_process_tree`).
3. **The launcher lock during L4 recovery.** Expected: the runner keeps the lock, and recovery never calls `stop_owned_campaign`, which releases it. Pinned in Task 7 (`test_recovery_keeps_launcher_lock`).
4. **The remaining budget is smaller than a per-run warm-up timeout.** Expected: the effective timeout is the remaining budget. The failure is a budget stop, which ends the campaign; it is not a `WARMUP_TIMEOUT` that L4 continues past. Pinned in Task 5 (`test_budget_bound_warmup_stop_is_budget_not_timeout`).
5. **Three consecutive failures across a model switch.** Expected: the breaker counts across models and stops PARTIAL with `CONSECUTIVE_RUN_FAILURES`. Pinned in Task 7 (`test_breaker_counts_across_model_switch`).

---

### Task 0: Worktree and baseline

**Files:** none changed.

- [ ] **Step 1:** Create the worktree `.worktrees/paper1-v4-run-limits` on a new branch `feature/paper1-v4-run-limits` from `origin/feature/paper1-pilot-rental1` (`git fetch` first). Commit nothing in the shared main checkout.
- [ ] **Step 2: Baseline.** Run the tests these tasks touch:
  `tests/test_nvidia_campaign.py tests/test_nvidia_runtime.py tests/test_warmup_failure_detail.py tests/test_warmup_w1_measurability.py tests/test_warmup_clock_contract.py tests/test_unconfirmed_stop_resolution.py tests/test_resume_after_metrics_fault.py tests/test_export_refuses_started_run.py tests/test_signal_controlled_stop.py tests/test_nvidia_rehearsal.py tests/test_nvidia_rehearsal_collect_e2e.py tests/test_nvidia_v4_pilot_collect_e2e.py tests/test_nvidia_v4_freeze_estimate_e2e.py tests/test_nvidia_v4_execution_gates.py tests/test_nvidia_operator_workflow.py tests/test_nvidia_calibration.py tests/test_nvidia_config_key_guard.py`
  Record passed, failed and xfailed counts in the task log. Any failure that is not in `tests/baseline-failures.txt` stops the plan; report it first.

### Task 1: The 3B model-name bug (record §6)

**Files:**
- Modify: `src/paper1/nvidia_runtime.py`. Add the method `NvidiaRuntime.clear_halt_after_resolution`. Do not change the `restart_server` guard at about lines 5933–5938.
- Modify: `src/paper1/nvidia_campaign.py`, in `resume_collection` at about line 1023, after `watchdog.accept_unconfirmed_stop_resolution()`.
- Test: `tests/test_resume_model_switch_after_resolution.py` (new).

**Interfaces:**
- Produces: `NvidiaRuntime.clear_halt_after_resolution(self) -> None`.
  - It raises `UnconfirmedStopError` if `self.watchdog.unsafe_unconfirmed_stop` is still true.
  - Otherwise it sets `self._halted_by_watchdog = False`.
  - The KV wrapper (`KvSampledBackend`, `nvidia_commands.py` about line 6940) must forward it. Read how the wrapper forwards other methods; if it does not use `__getattr__`, add an explicit forwarding method.

- [ ] **Step 1: Write the failing test** `test_first_model_switch_after_resolved_stop_uses_the_new_model_name`.
  - Build the campaign with `seat_and_freeze`. Select one main7b run followed by one external3b run (runtime-config `run_ids`, as `test_resume_after_metrics_fault._faulted` does).
  - Before the first collect, write `budget-usage.json` with `unsafe_unconfirmed_stop: true` and set the ledger stop fields, as a warm-up timeout leaves them. Then call `resolve_unconfirmed_stop` with passing probes, then collect.
  - Assert: every `FakeEngine.requests` entry of the 3B run has `model == "external3b"`, and `("external3b", seed)` is in `backend.server_restarts`.
- [ ] **Step 2:** Run it. Expected: FAIL. The 3B requests carry `main7b`. This reproduces rental 1.
- [ ] **Step 3:** Implement `clear_halt_after_resolution`, and call it from `resume_collection` when the backend has it, right after the watchdog accepts the resolution.
- [ ] **Step 4:** Run the new test, `tests/test_unconfirmed_stop_resolution.py` and `tests/test_nvidia_v4_pilot_collect_e2e.py::test_each_model_is_served_under_its_own_name`. Expected: PASS.
- [ ] **Step 5:** Commit `fix(paper1): clear the backend halt after a valid unconfirmed-stop resolution (3B served as main7b)`.

### Task 2: Reason codes (L3)

**Files:**
- Modify: `src/paper1/nvidia_runtime.py`:
  - class `WarmupTimeoutError` (about line 4088);
  - the raises at about 7059 and 7365 (request failed);
  - about 7356 (`GENERATOR_CAP_REACHED`).
- Modify: `src/paper1/nvidia_campaign.py`, the fallback at about line 1215.
- Test: `tests/test_warmup_reason_codes.py` (new). In `tests/test_warmup_failure_detail.py`, change only the expectations that L3 changes, with the annotation.

**Interfaces:**
- Produces, in `nvidia_runtime.py`:
  - `WARMUP_REASON_TIMEOUT = "WARMUP_TIMEOUT"`
  - `WARMUP_REASON_REQUEST_FAILED = "WARMUP_REQUEST_FAILED"`
  - `WARMUP_REASON_ATTEMPT_CEILING = "WARMUP_ATTEMPT_CEILING"`
  - `LOCAL_RUN_FAILURE_REASONS: frozenset[str]` = these three, plus `"WARMUP_ENGINE_NOT_WARM"`, `"WARMUP_ENGINE_WARMTH_UNMEASURABLE"` and `"DRAIN_FAILED_BEFORE_MEASUREMENT"`. This is the class B/C set that L4 uses.
- `WarmupTimeoutError` has the class attribute `reason_code = "WARMUP_TIMEOUT"`. The fallback in the campaign loop becomes `"WARMUP_FAILED"`, never `WARMUP_CONVERGENCE_FAILED`.

- [ ] **Step 1: Write the failing tests.** Each drives `run_warmup` on the fake engine (`collect_hooks(..., real_warmup=True)`) and asserts the ledger `reason`:
  - `test_warmup_timeout_reason_is_warmup_timeout`: sequential, a 6.4 s fake request, `warmup_timeout_s` 600, `warmup_min` 100. Reason `WARMUP_TIMEOUT`.
  - `test_failed_warmup_request_reason_is_request_failed`: the engine returns HTTP 404. Reason `WARMUP_REQUEST_FAILED`.
  - `test_generator_cap_reason_is_attempt_ceiling`.
- [ ] **Step 2:** Run them. Expected: FAIL, each with `WARMUP_CONVERGENCE_FAILED`.
- [ ] **Step 3:** Set the reason codes and the fallback.
- [ ] **Step 4:** Run the new tests and `tests/test_warmup_failure_detail.py tests/test_warmup_w1_measurability.py`. Expected: PASS.
- [ ] **Step 5:** Commit `feat(paper1): warm-up failure reason codes per the signed run-limits record L3`.

### Task 3: The timing prior (input to L2 and L6)

**Files:**
- Create: `src/paper1/nvidia_timing_prior.py`.
- Modify: `src/paper1/nvidia_commands.py`. Add the subcommand `timing-prior --archive A --sums S --out PATH`. It verifies the archive with the same check `verify-copy` uses, and refuses on any mismatch.
- Test: `tests/test_nvidia_timing_prior.py` (new).

**Interfaces:**
- Produces: `build_timing_prior(archive: Path, sums: Path) -> dict[str, Any]` with:
  - `schema_version: "paper1-nvidia-timing-prior-v1"`;
  - `source_archive_sha256`, `campaign_id`;
  - `gpu_name`, from the ledger's `hardware_fingerprint`;
  - `cells: {"<model_id>/<stage>/<cell_id>": {"median_latency_s": float, "n_requests": int, "n_runs": int, "concurrency": int, "source": "WARMUP_DISPATCH" | "FAILURE_WINDOW"}}`.
- Medians:
  - `WARMUP_DISPATCH`: the median over all COMPLETED `dispatch_observations[].latency_ms` of the cell's `warmup-evidence.json` files, all seeds pooled.
  - `FAILURE_WINDOW`: when a cell has only failure artifacts, the **maximum** of its windows' `median_service_ms`.
  - Both are converted to seconds.
- Produces: `TIMING_PRIOR_ALLOWED_MEMBERS = ("warmup-evidence.json", "failure-artifact.json", "manifest/campaign-ledger.json")`. These are basename and path rules; any other member is never opened.

- [ ] **Step 1: Write the failing tests.**
  - `test_prior_reads_only_warmup_and_failure_members`: build an archive by collecting two fixture runs and exporting them. Wrap `tarfile.TarFile.extractfile` and assert that every opened member matches `TIMING_PRIOR_ALLOWED_MEMBERS`.
  - `test_prior_median_from_warmup_dispatch`: the fixture latencies are known, so assert the median equals the expected value to 1e-9.
  - `test_failed_cell_uses_max_window_median`: a cell with only a timeout failure artifact gets `source == "FAILURE_WINDOW"`.
  - `test_prior_refuses_mismatched_sums`.
- [ ] **Step 2:** Run them. Expected: FAIL (the module is missing).
- [ ] **Step 3:** Implement the module and the CLI subcommand.
- [ ] **Step 4:** Run them. Expected: PASS.
- [ ] **Step 5:** Commit `feat(paper1): timing prior from warm-up evidence only (input to run-limits L2/L6)`.

### Task 4: Per-run warm-up timeout, frozen (L2 = T-b)

**Files:**
- Create: `src/paper1/nvidia_feasibility.py`.
- Modify:
  - `src/paper1/nvidia_calibration.py`: `ScenarioFreeze` (about lines 102–117) gets the optional field `warmup_timeouts: Mapping[str, Mapping[str, Any]] | None = None`; update `scenario_freeze_from_dict` (about line 695);
  - `src/paper1/nvidia_evidence.py`: `scenario_freeze_payload` (about line 706) adds the key only when it is set;
  - `src/paper1/nvidia_commands.py`: `freeze` gets `--timing-prior PATH`, passed to `prepare_candidate_main_manifest` (about line 5996).
- Test: `tests/test_nvidia_warmup_timeouts.py` (new).

**Interfaces:**
- Consumes: `build_timing_prior` output (Task 3); `plan_cell_warmup(run, lambda_cap=...)` (`nvidia_campaign.py:274`) for the open-loop warm-up rate.
- Produces `compute_warmup_timeouts(runs: Sequence[RunPlan], *, timing_prior: Mapping[str, Any] | None, lambda_cap_by_model: Mapping[str, float], gpu_name: str) -> dict[str, dict[str, Any]]`, keyed by `run_id`. Each value is `{"expected_warmup_s": float, "timeout_s": int, "source": str, "t_hat_s": float | None}`.
  - `timeout_s = max(run.warmup_timeout_s, ceil(2 × expected_warmup_s))`.
  - `source` is taken in this order:
    1. `"PRIOR_SAME_CELL"`: the prior has the same `model/stage/cell_id` and the same `gpu_name`. Then `expected = warmup_min × t̂ / c`, with `c = run.client_concurrency` (1 for SEQUENTIAL).
    2. `"OPEN_LOOP_SCHEDULE"`: the cell is open-loop. Then `expected = warmup_min / warmup_rate_rps` from `plan_cell_warmup`.
    3. `"PRIOR_STAGE_BOUND"`: same model, stage and GPU. Then `expected = warmup_min × max over that stage's prior cells of (t̂ / c_prior)`. The slowest per-completion time is conservative for every concurrency.
  - With none of these sources it raises `ValueError("FEASIBILITY_NO_TIMING_SOURCE: <run_id>")`.
- `freeze` without `--timing-prior` keeps today's behavior (`warmup_timeouts` absent) **only** for campaigns frozen before this change. A v4 pilot or main freeze made with the new code refuses with `TIMING_PRIOR_REQUIRED`.

- [ ] **Step 1: Write the failing tests.**
  - `test_p05_main_timeout_from_pilot_prior`: prior P05 `t̂` 6.394 s, `warmup_min` 200, `c` 1. Expect `expected_warmup_s` 1278.8, `timeout_s` 2558, source `PRIOR_SAME_CELL`.
  - `test_p05_pilot_timeout_from_prior`: `warmup_min` 100. Expect `timeout_s` 1279.
  - `test_short_cell_keeps_nominal`: P02 with `t̂` 0.4 s. Expect `timeout_s` equal to the nominal (600 for the pilot, 1800 for main).
  - `test_open_loop_cell_uses_schedule`.
  - `test_unpiloted_closed_loop_cell_uses_stage_bound`: main K08 with pilot K01, K04 and K16 only.
  - `test_gpu_mismatch_drops_prior_sources`.
  - `test_no_source_refuses`.
  - `test_freeze_payload_digest_unchanged_without_timeouts`: an old-shape payload has the same `freeze_sha256` as before.
  - `test_campaign_frozen_without_timeouts_resumes_with_config_timeout` (Review Focus 1).
- [ ] **Step 2:** Run them. Expected: FAIL.
- [ ] **Step 3:** Implement `compute_warmup_timeouts`, the freeze field and the payload key, and the `--timing-prior` plumbing.
- [ ] **Step 4:** Run the new tests and `tests/test_nvidia_v4_freeze_estimate_e2e.py tests/test_nvidia_calibration.py`. Expected: PASS.
- [ ] **Step 5:** Commit `feat(paper1): per-run warm-up timeout frozen at freeze (run-limits L2, T-b)`.

### Task 5: Apply the frozen timeout at collect and lift the 1800 s clamp (L2)

**Files:**
- Modify `src/paper1/nvidia_commands.py`, about line 6738. After `build_macroblock_schedule(...)`, replace each run's timeout with the frozen one: `dataclasses.replace(run, warmup_timeout_s=frozen[run.run_id]["timeout_s"])`. Do this only when `warmup_timeouts` is present.
- Modify `src/paper1/nvidia_campaign.py`:
  - `CampaignRunner.__init__` (about lines 527–534): next to the capacity check, refuse with `WARMUP_TIMEOUT_NOT_FROZEN` when a run's `warmup_timeout_s` differs from its frozen entry;
  - the non-NV warm-up call (about line 1176): pass `nominal_timeout_s=warmup_plan["warmup_timeout_s"]`.
- Modify `src/paper1/nvidia_runtime.py`:
  - `run_warmup` (about line 6672): `phase_cap = plan_timeout`, still bounded by the remaining budget;
  - `BudgetWatchdog.effective_timeout` (about lines 1599–1634): for `phase == "warmup"` with an explicit `nominal_timeout_s`, return `min(nominal_timeout_s, remaining)` and no 1800 cap. Other phases are unchanged.
- Test: append to `tests/test_nvidia_warmup_timeouts.py`; check `tests/test_warmup_clock_contract.py`.

- [ ] **Step 1: Write the failing tests.**
  - `test_effective_warmup_timeout_above_1800_when_budget_allows`: `effective_timeout("warmup", 2558)` returns 2558 with 10 000 s left.
  - `test_budget_bound_warmup_stop_is_budget_not_timeout` (Review Focus 4): with 300 s of budget left and a timeout of 2558, the run stops with a budget reason and the campaign ends PARTIAL.
  - `test_sequential_p05_warmup_completes_under_frozen_timeout`: a fake 6.4 s request, `warmup_min` 100, timeout 1279. The warm-up passes. Use the fake clock of `test_warmup_clock_contract.py`, not real sleeps.
  - `test_unfrozen_timeout_is_refused`.
  - `test_hung_request_still_trips_timeout` (record §7, item 1): one request never returns. The run fails `WARMUP_TIMEOUT` at the frozen timeout. It does not wait for the budget.
- **Reason rule for Step 3.** When `_raise_warmup_timeout_with_evidence` gets `unsent_reason == "CAMPAIGN_BUDGET_EXCEEDED"`, or the `WarmupTimeoutError` wraps a `BudgetExceededError` from the watchdog, the reason code is `BUDGET_CEILING_EXCEEDED`. That code is not in `LOCAL_RUN_FAILURE_REASONS`, so L4 stops the campaign.
- [ ] **Step 2:** Run them. Expected: FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Run the new tests and `tests/test_warmup_clock_contract.py tests/test_nvidia_runtime.py`. Expected: PASS. A test that asserted the 1800 s clamp for warm-up is changed with the L2 annotation; tests for any other phase are not touched.
- [ ] **Step 5:** Commit `feat(paper1): collect applies the frozen warm-up timeout; warm-up no longer clamped at 1800 s (L2)`.

### Task 6: Feasibility report and freeze gate (L6)

**Files:**
- Modify `src/paper1/nvidia_feasibility.py`.
- Modify `src/paper1/nvidia_commands.py`. `freeze` reads `estimate.json`, from the path `_run_estimate_cmd` writes it to (about line 4417). It writes `qualification/feasibility-report.json` and refuses before writing any other freeze file.
- Modify `src/paper1/nvidia_calibration.py` and `src/paper1/nvidia_evidence.py`: the optional freeze key `feasibility_report_sha256`.
- Test: `tests/test_nvidia_feasibility.py` (new).

**Interfaces:**
- Produces `build_feasibility_report(runs: Sequence[RunPlan], timeouts: Mapping[str, Mapping[str, Any]], *, eta_upper_seconds: float, max_seconds: float, max_usd: float, hourly_rate_usd: float) -> dict[str, Any]`. It contains:
  - `schema_version: "paper1-nvidia-feasibility-v1"`;
  - per run: `expected_warmup_s`, `warmup_timeout_s`, `warmup_ratio`, `expected_drain_s` (= `t̂`, or 1/λ for open-loop cells), `drain_timeout_s`, `drain_ratio`, `source`;
  - `expected_total_seconds = eta_upper_seconds + Σ expected_warmup_s + Σ expected_drain_s`, and `expected_total_usd`;
  - `bound_sourced_runs`: the runs whose source is `PRIOR_STAGE_BOUND`.
- Produces `feasibility_refusal(report: Mapping[str, Any], *, min_ratio: float = 1.5, max_share: float = 0.70) -> str | None`. Codes:
  - `FEASIBILITY_WARMUP_RATIO:<run_id>`;
  - `FEASIBILITY_DRAIN_RATIO:<run_id>`;
  - `FEASIBILITY_TOTAL_SECONDS`;
  - `FEASIBILITY_TOTAL_USD`.

- [ ] **Step 1: Write the failing tests.**
  - `test_rental1_p05_under_old_limit_is_refused`: timeout 1800, expected 1278.8. Refused with `FEASIBILITY_WARMUP_RATIO`.
  - `test_t_b_timeout_passes`.
  - `test_total_over_70_percent_refused`.
  - `test_drain_ratio_refused`.
  - `test_freeze_writes_report_and_binds_digest`.
  - `test_freeze_refusal_writes_no_freeze_files`.
- [ ] **Step 2:** Run them. Expected: FAIL.
- [ ] **Step 3:** Implement, and call it from `freeze`.
- [ ] **Step 4:** Run the new tests and `tests/test_nvidia_v4_freeze_estimate_e2e.py tests/test_nvidia_v4_execution_gates.py tests/test_nvidia_operator_workflow.py`. Expected: PASS.
- [ ] **Step 5:** Commit `feat(paper1): feasibility report and freeze gate (run-limits L6)`.

### Task 7: Continue after a local run failure (L4)

**Files:**
- Modify `src/paper1/nvidia_campaign.py`:
  - `resume_collection`: the `except WarmupConvergenceError` branch (about lines 1213–1230) and the `except DrainFailureError` branch (about lines 1231–1238);
  - split out the check part of `resolve_unconfirmed_stop` (about lines 1781–1854).
- Modify `src/paper1/nvidia_runtime.py`: add `NvidiaRuntime.stop_server_after_local_failure`.
- Test: `tests/test_continue_after_local_failure.py` (new).

**Interfaces:**
- Produces `quiescence_checks(campaign_root: Path, campaign_id: str, *, gpu_probe, ports_probe, proc_root: Path, exclude_pids: frozenset[int], expect_lock_held_by_self: bool) -> dict[str, Any]`.
  - Its keys are the `CHECKS` names (`nvidia_campaign.py` about line 1697) plus `all_passed`.
  - `resolve_unconfirmed_stop` calls it with `expect_lock_held_by_self=False` and empty `exclude_pids`, so its behavior does not change.
  - L4 calls it with `expect_lock_held_by_self=True` and `exclude_pids = {os.getpid(), os.getppid()}`. With `expect_lock_held_by_self=True`, the lock check passes when the lock names this runner's ownership token and no `stop-in-progress.json` exists.
- Produces `NvidiaRuntime.stop_server_after_local_failure(self) -> dict[str, Any]`.
  - It stops this process's own vLLM server with `stop_lifecycle_servers(campaign_dir, port=...)`. It **never** calls `stop_owned_campaign`, so the lock stays held.
  - It waits for in-flight requests within the cancel grace.
  - It returns the stop report.
- Produces `CampaignRunner._recover_after_local_failure(self, run: RunPlan, reason: str) -> bool`. True means continue with the next run. On True:
  - it clears the watchdog stop flags and the backend halt (Task 1 method);
  - it forces the next run to restart the server (clears the loop's current `(model_id, replicate_seed)`);
  - it writes the checks into the run's failure artifact under `post_failure_checks`. The artifact was written moments earlier, so it is rewritten with that key added.
- Constant `CONSECUTIVE_FAILURE_LIMIT = 3`. At 3, the ledger gets `stop_reason = "CONSECUTIVE_RUN_FAILURES"` and the campaign returns PARTIAL.
- Only reasons in `LOCAL_RUN_FAILURE_REASONS` (Task 2) continue. Budget stops, signals, disconnects, fingerprint changes, failed server starts and checks that fail all stop the campaign, as today. A run that failed during measurement (the break at about lines 1385–1395) still stops it.

- [ ] **Step 1: Write the failing tests** (fixtures with 5 selected runs; fault injection through `h["warmup_runner"]` / `h["drain_runner"]`):
  - `test_warmup_timeout_on_run_2_runs_the_rest`: final ledger 4 COMPLETE, 1 FAILED `WARMUP_TIMEOUT`, campaign `FAILED`, one `collect` invocation, and the artifact has `post_failure_checks.all_passed == True`.
  - `test_drain_failure_continues`.
  - `test_failed_checks_stop_partial`: the GPU probe reports a foreign pid. PARTIAL, the remaining runs PLANNED.
  - `test_three_consecutive_failures_stop_partial`.
  - `test_breaker_counts_across_model_switch` (Review Focus 5): runs 7B, 7B, 3B fail in a row.
  - `test_recovery_checks_ignore_own_process_tree` (Review Focus 2).
  - `test_recovery_keeps_launcher_lock` (Review Focus 3): the lock file still holds the runner's token after recovery.
  - `test_measurement_failure_still_stops`.
  - `test_model_switch_after_recovered_failure_uses_new_name`: 7B fails warm-up and is recovered, then a 3B run. Its requests carry `external3b`.
- [ ] **Step 2:** Run them. Expected: FAIL.
- [ ] **Step 3:** Implement `quiescence_checks` first. Run `tests/test_unconfirmed_stop_resolution.py` and expect PASS (resolve is unchanged). Then implement recovery and the breaker.
- [ ] **Step 4:** Run the new tests and `tests/test_nvidia_campaign.py tests/test_resume_after_metrics_fault.py tests/test_export_refuses_started_run.py tests/test_signal_controlled_stop.py tests/test_nvidia_v4_pilot_collect_e2e.py`. Expected: PASS.
- [ ] **Step 5:** Commit `feat(paper1): a local run failure no longer ends collect when quiescence is confirmed (run-limits L4)`.

### Task 8: One rerun at the end for `WARMUP_TIMEOUT` (L5)

**Files:**
- Modify `src/paper1/nvidia_campaign.py`: `resume_collection` gets a rerun pass after the main loop; `_ensure_failure_artifact` (about line 978); `_finalize_campaign_state` (about line 1507); and the transfer validation `_validate_ledger_and_runs_for_transfer`.
- Modify `src/paper1/nvidia_commands.py`: the `verify-copy` counts.
- Test: `tests/test_rerun_after_warmup_timeout.py` (new).

**Interfaces:**
- Ledger run entry, new optional key: `attempts: list[{"attempt": int, "status": str, "reason": str | None, "failure_artifact": str | None, "boot_id_start": str}]`.
  - The run's top-level `status` and `reason` are those of its last attempt.
  - Attempt 1's artifact moves to `raw/<run_id>/attempt-1/failure-artifact.json` before attempt 2 starts.
  - Entries without `attempts` stay valid.
- `RERUN_AUTOMATIC_REASONS = frozenset({"WARMUP_TIMEOUT"})` and `MAX_ATTEMPTS = 2`.
- The rerun pass takes the FAILED runs whose last reason is in that set and whose attempt count is below 2, in their original order. It reruns them with the same seed and request sequence. Each attempt goes through the L4 recovery first.
- Order is reported: the ledger records `rerun_order` (run ids, in order).
- `verify-copy` and the export inventory count a run by its final status and add `rerun_runs: int`.

- [ ] **Step 1: Write the failing tests.**
  - `test_timeout_run_is_rerun_once_at_the_end_and_completes`: both attempts are in the ledger, the run ends COMPLETE, and `rerun_order` lists it.
  - `test_rerun_that_fails_again_stays_failed_with_two_attempts`.
  - `test_request_failed_is_not_rerun`.
  - `test_measurement_phase_failure_is_never_rerun`.
  - `test_export_and_verify_copy_accept_attempts`.
  - `test_ledger_without_attempts_still_transfers`.
- [ ] **Step 2:** Run them. Expected: FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Run the new tests and the Task 7 test list. Expected: PASS.
- [ ] **Step 5:** Commit `feat(paper1): one end-of-campaign rerun for warm-up timeouts, every attempt kept (run-limits L5)`.

### Task 9: A resolution covers one stop (L9)

**Files:**
- Modify `src/paper1/nvidia_campaign.py`: `resolve_unconfirmed_stop` (about line 1781), `valid_unconfirmed_stop_resolution` (about line 1718) and the constants (about lines 1695–1697).
- Modify `src/paper1/nvidia_runtime.py`: in `BudgetWatchdog._load_persisted_elapsed_seconds` (about lines 1294–1305), an unconfirmed flag in `budget-usage.json` counts as resolved only when the ledger's resolution is valid for the current stop.
- Test: extend `tests/test_unconfirmed_stop_resolution.py`.

**Interfaces:**
- New record schema `paper1-nvidia-unconfirmed-stop-resolution-v2`. It adds `run_id`, `stop_reason` (the same text as the ledger's `unconfirmed_stop_reason`) and `ledger_sha256_at_resolution`.
- Records are written to `manifest/unconfirmed-stop-resolutions/<n>.json`, with n = 1, 2, …. The ledger key `unconfirmed_stop_resolved` points to the latest one.
- `valid_unconfirmed_stop_resolution(...)` is true only if the record's `stop_reason` equals the ledger's current `unconfirmed_stop_reason`.
- A v1 record (`manifest/unconfirmed-stop-resolution.json`) still validates by the same rule, using its `original_unconfirmed_stop_reason`. That is the rental-1 shape.
- `ALREADY_RESOLVED` is refused only when the current stop already has a valid record.

- [ ] **Step 1: Write the failing tests.**
  - `test_second_unsafe_stop_needs_new_resolution`: after resolving stop 1, a new unsafe stop with a different reason refuses resume.
  - `test_second_resolution_is_written_and_resume_proceeds`.
  - `test_v1_resolution_with_matching_stop_still_validates` (Review Focus 1).
  - `test_export_gate_uses_current_stop`.
- [ ] **Step 2:** Run them. Expected: FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Run `tests/test_unconfirmed_stop_resolution.py tests/test_export_refuses_started_run.py` and the Task 7 list. Expected: PASS.
- [ ] **Step 5:** Commit `fix(paper1): an unconfirmed-stop resolution binds to the stop it resolves (run-limits L9)`.

### Task 10: Stage budgets (L8.2–L8.4)

**Files:**
- Modify `src/paper1/nvidia_commands.py`:
  - `_run_qualify_cmd` (about lines 3481–3662): a budget check per measurement iteration; keep the finished result on an end-check overrun (about lines 3652–3654);
  - `_run_estimate_cmd` (about lines 4004–4425): the same at the end check (about line 4417);
  - both: on `KeyboardInterrupt`, which includes `SignalTerminated`, call `watchdog.sync_clock(); watchdog.persist()` and re-raise.
- Test: `tests/test_stage_budget_overrun.py` (new).

**Interfaces:**
- A kept result carries `budget_overrun: {"elapsed_seconds": float, "max_seconds": float, "estimated_usd": float, "max_usd": float}`. The command exits 0 and prints `BUDGET_OVERRUN_KEPT` on stderr. `budget-usage.json` records the overrun under its authorization.
- In-stage checks call `watchdog.check_and_advance("stage_boundary")` at the top of each qualify measurement iteration. A stop there leaves the result unwritten, as today: the work did not finish.

- [ ] **Step 1: Write the failing tests.**
  - `test_qualify_finished_over_cap_keeps_result`.
  - `test_estimate_finished_over_cap_keeps_result`.
  - `test_qualify_stops_mid_stage_when_cap_reached`.
  - `test_sigterm_during_qualify_records_elapsed_usd`: elapsed time is more than 0 and USD equals elapsed × rate / 3600. Follow `tests/test_signal_controlled_stop.py`.
- [ ] **Step 2:** Run them. Expected: FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Run the new tests and the qualify and estimate e2e tests (`tests/test_nvidia_v4_freeze_estimate_e2e.py tests/test_nvidia_operator_workflow.py`). Expected: PASS.
- [ ] **Step 5:** Commit `feat(paper1): stage budgets checked in-stage, finished overruns kept, signals billed (run-limits L8)`.

### Task 11: The rehearsal includes the extremes (L7)

**Files:**
- Modify `src/paper1/nvidia_rehearsal.py`: `select_rehearsal_runs` (about line 127), `REHEARSAL_CELLS` (about lines 31–36) and `REHEARSAL_MAX_SECONDS` / `REHEARSAL_MAX_USD` (about lines 23–24).
- Modify `src/paper1/nvidia_commands.py`, about lines 6740–6743, to pass the frozen timeouts.
- Test: extend `tests/test_nvidia_rehearsal.py` and `tests/test_nvidia_rehearsal_collect_e2e.py`.

**Interfaces:**
- `select_rehearsal_runs(runs: Sequence[RunPlan], *, expected_warmup_s: Mapping[str, float] | None = None) -> list[RunPlan]`. It returns:
  - today's 4 cells;
  - plus, per stage family (the stage name up to its first `-` plus the model), the run with the largest `expected_warmup_s`, if not already included;
  - ordered so that, within one process, the set holds at least one main7b→external3b switch and one external3b→main7b switch, each after an earlier run.
- With `expected_warmup_s=None` (an old freeze), the result is today's 4 runs.
- Sizing rule L8.1: `REHEARSAL_MAX_SECONDS` = 1.5 × the expected rehearsal time computed by the test below, rounded up to 300 s. `REHEARSAL_MAX_USD` = that × 2.19 / 3600, rounded up to 0.5. Record both values and their computation in the commit message.

- [ ] **Step 1: Write the failing tests.**
  - `test_rehearsal_adds_slowest_cell_per_family`: with the pilot runs and the timeouts of Task 4 test data, E1-P05 is selected.
  - `test_rehearsal_order_has_both_model_switches`.
  - `test_old_freeze_keeps_four_runs`.
  - `test_rehearsal_cap_covers_expected_time_with_margin`.
- [ ] **Step 2:** Run them. Expected: FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Run `tests/test_nvidia_rehearsal.py tests/test_nvidia_rehearsal_collect_e2e.py tests/test_rehearsal*.py`. Expected: PASS.
- [ ] **Step 5:** Commit `feat(paper1): rehearsal adds the slowest cell per family and both model switches (run-limits L7)`.

### Task 12: Operator guide and evidence (L1, L8.1)

**Files:**
- Create the operator guide for the next rental, `docs/plans/2026-11-25-paper1-v4-run-limits-operator-addendum-plan.md`. The rental-1 guide stays as the historical record. The addendum covers:
  - the class table (record §2);
  - the stage cap sizing rule (at least 1.5× the worst case, never restart a running stage);
  - the new `timing-prior` step before freeze, with its exact command;
  - how to read `feasibility-report.json`;
  - what L4 / L5 do on a failure;
  - the removal of the manual C11 resume steps.
- Create `docs/evidence/run-limits-impl-2026-11-25/README.md`: the test commands, the counts, and what was not verified (the real vLLM 404 path, and the real A100 timing).

- [ ] **Step 1:** Write both files.
- [ ] **Step 2:** Run `git diff --check`.
- [ ] **Step 3:** Commit `docs(paper1): run-limits operator addendum and implementation evidence`.

### Task 13: Gate

- [ ] **Step 1:** `ruff check` on every changed `src`/`tests` file. Expected: clean.
- [ ] **Step 2:** Run every test named in Tasks 1–11, plus the guards and the release and audit pins (test cadence rule). Expected: no new failure beyond `tests/baseline-failures.txt`.
- [ ] **Step 3:** Full suite, run in the background (it takes several minutes). Report passed, failed and xfailed. Compare with the Task 0 baseline and list every difference.
- [ ] **Step 4:** Run `~/.local/bin/graphify update .`. If it does not finish, say so.
- [ ] **Step 5:** Push the branch and open a draft PR against `feature/paper1-pilot-rental1`, not `main`. **Stop here.** A new release, a new image and their checks are a separate gate that needs the researcher's approval.
