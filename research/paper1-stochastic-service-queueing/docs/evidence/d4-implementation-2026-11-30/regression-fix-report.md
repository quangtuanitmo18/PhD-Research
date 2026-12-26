# D4 regression fix: signal stop and the run's worker

**Status: DONE.** Commit `4505730` on `feature/paper1-v4-run-limits`. It is local only and has not been pushed. Its parent is `e5cbbef`.

## Root cause: confirmed, with one addition

I checked this by running an instrumented copy of the flaky test. I wrapped `run_with_timeout` and `interrupt_active_worker` and logged the phase and thread of each call. The scratch file was outside the repo and was not committed. The failing order was:

```
rwt-enter stage_boundary thread=MainThread
rwt-enter request        thread=paper1-watchdog-stage_boundary
rwt-exit  stage_boundary thread=MainThread exc=SignalTerminated
interrupt thread=MainThread active_phase=request        <- held only the innermost (request) worker
interrupt-ret True                                       <- returned as soon as the request worker ended
rwt-exit  request thread=paper1-watchdog-stage_boundary exc=BudgetExceededError: watchdog cancelled operation at phase=request
```

This matches the brief's trace. `self._active_worker` was a single slot. The request-level `run_with_timeout` running on the run's worker thread overwrote it. `interrupt_active_worker` then cancelled only the request token and waited only on the request token.

That request surfaced as `BudgetExceededError` in the "cancelled" branch. `_execute_single_request` handled it as `BUDGET_DURING_AWAIT`: it set `_halted_by_watchdog`, called `_mark_lock_unconfirmed_stop`, and the run wrote `partial-observations.json` with `BUDGET_CEILING_EXCEEDED`. Meanwhile the main thread called `_ensure_failure_artifact`, which skipped because the partial file existed.

**Addition (from reading the code):** a request that completed normally set `self._active_worker = None`. So between two requests the slot was empty, and an interrupt arriving then returned True at once without stopping the run's worker. The timeout branch never cleared the slot either.

## Fix (src/paper1/nvidia_runtime.py, src/paper1/nvidia_campaign.py)

1. **Ruling 1: wait for the outermost worker.**
   - `BudgetWatchdog._active_workers` is now a stack, guarded by `_active_workers_lock`. The lock is memory-only and no I/O happens under it.
   - The entry is pushed before `worker.start()`. The worker thread removes it in its own `finally`, before `done.set()`. The timeout branch also removes it before it raises (the abandoned or unconfirmed worker).
   - An entry stays on the stack when a signal unwinds the waiting call. That is what lets the interrupt find the run's worker.
   - `interrupt_active_worker(grace_s=30.0, *, interrupt=None)` does three things:
     - it marks every token `interrupted`, with the signal number, before setting `cancel_event`;
     - it cancels all workers, innermost first, using the same cancel calls as before;
     - it waits up to `grace_s`, as before, for `stack[0]`, the outermost worker.
   - `_stop_interrupted_worker(exc)` passes the caught interrupt on. All four `KeyboardInterrupt` handlers do this.
2. **Ruling 2: an interrupt cancel is never a budget stop.**
   - After the worker finishes, if `token.interrupted` and the worker was cancelled or raised, `run_with_timeout` raises `SignalTerminated(signum)`, or a plain `KeyboardInterrupt` when there is no signal. It still calls `sync_clock()` and `persist()` first, as the old branch did.
   - The runtime's existing `except KeyboardInterrupt` branch then writes `failure-artifact.json` with `SIGNAL_TERMINATED` or `INTERRUPTED_DURING_COLLECTION`. It sets no `_halted_by_watchdog` and no unconfirmed-stop mark on the lock.
   - The startup, warmup and drain wrappers' `except BudgetExceededError` branches are no longer entered on an interrupt.
   - A genuine ceiling (the preempt branch) is unchanged: `BudgetExceededError` leads to `BUDGET_CEILING_EXCEEDED`.
   - **New guard (my addition, not in the ruling):**
     - While an interrupted run's workers are still running, `run_with_timeout` called from any thread other than the interrupting one raises the interrupt (`_refuse_if_interrupted`). So a run between two arrivals sends nothing more.
     - The flag clears when the stack empties.
     - The interrupting thread's own cleanup calls are never refused.
3. **Ruling 3: the failure artifact is always written for a signal stop.**
   - `_ensure_failure_artifact` still returns early when `failure-artifact.json` exists, so the runtime's own artifact, which holds the observations, is never rewritten.
   - It skips on an existing `partial-observations.json` only when the reason is not `SIGNAL_TERMINATED`.
   - The partial file is left untouched.

Kept unchanged:
- U1–U7: the marks and the quarantine before cleanup in the preempt branch, and the ids.
- The D4 rules: no file I/O under the watchdog lock, and `persist_now` is untouched.
- L8.4: the time is still credited by `sync_clock()` and `persist()` on the interrupt path and by the campaign handler's `sync_clock()` and `persist()`.
- The ledger outcome PARTIAL/SIGNAL_TERMINATED.

## Tests: red before, green after

New file: `tests/test_d4_interrupt_race.py`, 9 tests.

**Red at e5cbbef: 6 failed, 3 passed.**
- `..._outermost_worker_...`: `AssertionError: []`. The interrupt returned before the run's worker finished.
- `..._keyboard_interrupt_...`: `TypeError`, because the `interrupt=` keyword did not exist.
- `..._no_new_request_...`: no interrupt was raised; the request was sent.
- `test_execute_run_interrupted_mid_request_...`: `AssertionError: []`.
- `..._failure_artifact_even_when_a_partial_exists`: `FileNotFoundError`.
- `test_collect_signal_with_the_worker_winning_the_race_...`: `FileNotFoundError` on `failure-artifact.json`.
  - This is the deterministic race test. The main thread's `_ensure_failure_artifact` is slowed by 0.4 s for `SIGNAL_TERMINATED`, so the worker always wins.

The 3 tests that passed at HEAD are guard tests that must stay green:
- a genuine await ceiling raises `BudgetExceededError`, at watchdog level;
- a genuine ceiling in `execute_run` records `partial-observations.json` with `BUDGET_CEILING_EXCEEDED` and no failure artifact;
- an existing failure artifact or a budget partial is left unchanged.

**Green after the fix: 9 of 9.**

**Flaky test** `tests/test_signal_controlled_stop.py::test_collect_marks_the_run_in_progress_partial_with_signal_terminated`:
- At e5cbbef (baseline, before the fix): 15/20 failed in one loop, and 47/60 failed in a second loop run in a temporary worktree (since removed). Every failure was mode 1 (`FileNotFoundError`).
- After the fix: **20 runs in a row, 0 failures (20/20 passed).**
- In a passing run, the stopped run's directory holds only `failure-artifact.json`, with:
  - reason and unsent_reason SIGNAL_TERMINATED;
  - attempted 1, cancelled 1, unsent 11, 1 observation.
- It has no partial file.

**Requested suites**, run once after the fix:

```
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=$PWD/src:$PWD/tests:$PWD <main .venv>/bin/pytest -q --tb=short -p no:cacheprovider \
  --basetemp=/private/tmp/p1-pytest-regfix-suite tests/test_signal_controlled_stop.py tests/test_d4_*.py \
  tests/test_lifecycle_server_stop.py tests/test_nvidia_runtime.py tests/test_unconfirmed_stop_resolution.py \
  tests/test_budget_scope.py tests/test_continue_after_local_failure.py
```

- Result: **154 passed, 1 skipped, 0 failed** (655 s).
- I did not identify which test was skipped.
- After `ruff --fix` sorted one import block in the new test file, I re-ran `tests/test_d4_interrupt_race.py` and `tests/test_signal_controlled_stop.py`: 14 passed.
- `ruff check` on the 3 changed files: clean. `git diff --check`: clean.
- No existing test was edited, and no expected value was changed.
- `graphify update .` finished (code graph). The `graphify-out/` changes are not committed; they were already dirty before this task.

## Second failure mode (resume: third run FAILED, rc2=2)

**Not reproduced.** Across 80 runs at e5cbbef, every failure was mode 1. Across 20 runs after the fix, there were 0 failures.

**Likely the same race (inferred from reading the code, not shown by a run).**
- At HEAD, the interrupt returned once the request worker ended, so the run's worker could still be running after `collect` returned.
- That leftover worker then:
  - ran the budget branch (`_halted_by_watchdog`, `_mark_lock_unconfirmed_stop`);
  - wrote `partial-observations.json`;
  - called `persist()` on the first command's watchdog.
- All of this could overlap the second `campaign_main`, which is what the resume step in the test starts. That fits a third run that fails only sometimes.
- After the fix, the interrupt waits (bounded by 30 s) for the run's own worker, and an interrupted request no longer enters the budget branch. So in the normal case no worker of the first command outlives it.

## Concerns / not verified

- **New guard beyond the ruling.** The refusal of new `run_with_timeout` calls while an interrupted run's workers still run (ruling 2's "nothing more is sent") is my addition. Please review it.
- **Grace expiry.** If `grace_s` runs out, a stuck worker keeps the flag set, so its later calls are refused. This is intended.
- **INTERRUPTED_DURING_COLLECTION and partials.** Ruling 3 is applied only to `SIGNAL_TERMINATED`. A KeyboardInterrupt (`INTERRUPTED_DURING_COLLECTION`) whose run already has a partial still gets no campaign-level failure artifact. With ruling 1, its request now writes the runtime's failure artifact itself, so this should not arise in practice.
- **Open-loop interrupts.** With several requests in flight, each cancelled request takes the runtime's `KeyboardInterrupt` branch and rewrites `failure-artifact.json` under `state_lock`. The last write holds all the observations. This was existing behaviour, now reached by more than one request.
- **Not run:** the full suite (~2,350 tests); real NVIDIA or pod runs.
