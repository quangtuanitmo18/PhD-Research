# Task 2 report: the watchdog on the writer

**Status: DONE.** Commit `4996899` on `feature/paper1-v4-run-limits`. It is local only and was not pushed.

## Implementation (src/paper1/nvidia_runtime.py)

### Writer setup

- `BudgetWatchdog.__init__` creates `BudgetRecordWriter(write_once, clock=time.perf_counter_ns, name="paper1-budget-writer")` and starts it after the load and the authorization scope.
  - `perf_counter_ns` keeps the `"clock": "time.perf_counter_ns"` label in run-timings true.
- The thread reaches the watchdog through `weakref.WeakMethod`. A `weakref.finalize` calls `writer.stop(final_write=False)` when the watchdog is collected.
  - Without this, every watchdog would keep its thread alive forever. That would leak threads in the roughly 2,350-test suite. Nothing is written on collection.

### Write procedure

- `_write_once()` = note §3.2 steps 2–4:
  - step 2: the non-regular-file check, then `_load_persisted_elapsed_seconds(recover_uncheckpointed=False)`, with no lock held;
  - step 3: `with self._lock:` merge `max` and `snapshot()`;
  - step 4: `_write_record_file(snap)`, with no watchdog lock held;
  - then it stores `self._last_written_snapshot` (ruling).
  - Each call appends `(start_ns, duration_ns)` to `_persist_timings` (v1 `calls`). This covers every kind, including failed writes, as v1 did.
  - It never takes `_write_lock` and never calls `write_now`.
- `_write_record_file(snap)`: mkdir, temp `.tmp.<thread id>`, `write_text`, `replace`. This is the single patch point (ruling).

### Public methods

- `persist_now()`:
  - refuses with `RuntimeError` when the calling thread holds the watchdog lock. This turns a would-be deadlock with a 30 s TimeoutError into an immediate error;
  - otherwise calls `writer.write_now()` and returns `_last_written_snapshot`;
  - a watchdog built without `__init__` (existing test at `test_nvidia_run_limits_evidence.py:170`) writes in the caller.
- `persist_soon()` = `writer.mark_dirty()`. Without a writer it falls back to `persist_now()`.
- `persist()` = `persist_now()`.
- `close()`: guards the lock, then `writer.stop(final_write=True)`, then sets `_closed`.
  - It is idempotent. A failed final write leaves `_closed` False, so the next call retries.
  - It is not wired into any unwinding path. That is Task 5.
- `drain_writer_stats()` returns `by_kind` (`writer`/`now`/`now_in_caller`, each `{count,total_ns,max_ns}`, built from the writer's `durations_ns`), plus `record_age_max_ms`, `writes_coalesced`, `writer_errors`, `writer_error_first/last` and `writer_dead`.
  - `_empty_writer_stats()` covers a watchdog without a writer.

### Callers restructured

- `check_and_advance`:
  - **dispatch/await:** clock, counter, cap check (via the new `_cap_exceeded_error`, memory only) and in-memory `snapshot()` under the lock. Then `persist_soon()` and return the snapshot. If a cap is crossed: `persist_now()`, then raise.
  - **Other phases:** state under the lock, then `persist_now()`, then the cap check under the lock, then raise. This keeps the old order (write with merge, then check) and the same return value (the written snapshot).
- `effective_timeout`: the exhausted check under the lock. Then `persist_now()` outside it, then raise. The remaining computation runs in a separate `with self._lock`.
- `record_budget_overrun`: `persist_now()` after the lock is released.
- `accept_unconfirmed_stop_resolution` (the old `:1218` "clock rebind" line): already outside the lock; now calls `persist_now()`. `bind_clock` itself never persisted.
- `run_with_timeout` persist sites: unchanged. They already ran without the lock, and `persist()` is the alias.

### Schema and runtime

- `RUN_TIMINGS_SCHEMA = "paper1-nvidia-run-timings-v2"`. The `persist` block keeps the v1 keys and adds the v2 keys.
- `NvidiaRuntime` calls `drain_writer_stats()` (via getattr, for fake watchdogs) at run start, next to `drain_persist_timings()`, and before writing run-timings.
- `budget-usage.json` schema is unchanged: `snapshot()` is untouched. The ledger reload stays in every write. Caps are compared with the same expressions, which were moved verbatim into `_cap_exceeded_error`.

### Addition beyond the brief (please review)

`_load_persisted_elapsed_seconds` changes watchdog state:
- the `phase_checks` max-merge;
- the usage-file re-quarantine, on the recover path only;
- the ledger re-quarantine (the S1–S2 mechanism).

The reload now runs on the writer thread without the lock (per the brief). So I wrapped only those in-memory assignment blocks in `with self._lock:`. File reads stay outside the lock.

The reason: without it, a writer reload races `check_and_advance`'s `+1` (a lost increment) and `mark_unconfirmed_stop` / `accept_…` flag writes.

This is synchronization only. No estimator, threshold or value changes.

## Tests

### New files

- **`tests/test_d4_watchdog_persist.py`** (9 tests):
  - `test_dispatch_and_await_do_not_write`;
  - `test_caps_still_enforced_in_memory`;
  - `test_other_phases_write_synchronously` (stage_boundary, startup, record_budget_overrun, mark+persist, effective_timeout);
  - `test_persist_now_returns_the_snapshot_it_wrote`;
  - `test_no_caller_holds_watchdog_lock_during_write`;
    - It wraps `os.replace` and checks both `not _is_owned()` and a successful non-blocking acquire, so no thread holds the lock.
    - It exercises check_and_advance (sync and over-cap dispatch), record_budget_overrun, persist, accept_unconfirmed_stop_resolution, persist_now, the run_with_timeout error exit, a timeout with cleanup quarantine and its exit, effective_timeout exhausted, and close.
  - `test_persist_now_under_the_watchdog_lock_is_refused`;
  - `test_write_reloads_ledger_each_time`: a late clear is undone by a synchronous write and by a writer-thread write;
  - `test_drain_writer_stats_shape`: also checks one v1 entry per write;
  - `test_close_is_idempotent_and_final`.
- **`tests/test_d4_crash_resume.py`**:
  - `test_kill9_resume_never_undercounts`: a child process with `_write_record_file` slowed by 0.3 s, a SIGKILL, record age ≤ 1.5 s, a planted `budget-usage.json.tmp.999999` ignored, and resume bounds as in the brief;
  - `test_resume_refuses_on_clock_session_change`.

### Extended test

`tests/test_nvidia_run_limits_evidence.py::test_a_run_writes_generation_params_and_gate_and_persist_timings` adds the v2 schema and key checks. No existing expected value was changed.

I left one assertion out of this end-to-end test on purpose: sum(by_kind counts) == recorded_count. A writer write can straddle the two drains, so it would be flaky. The deterministic version is in `test_drain_writer_stats_shape`.

### RED (before implementation)

Command, from the project root: `PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=$PWD/src:$PWD/tests:$PWD <venv>/pytest -q --tb=line -p no:cacheprovider --basetemp=/private/tmp/p1-pytest-t2red tests/test_d4_watchdog_persist.py tests/test_d4_crash_resume.py tests/test_nvidia_run_limits_evidence.py::test_a_run_writes_generation_params_and_gate_and_persist_timings`

Result: **9 failed, 3 passed.**

The tests the brief names fail for the expected reasons:
- `test_dispatch_and_await_do_not_write`: `the calling thread wrote during dispatch/await: (400, 400)`.
- The v2 test: `'paper1-nvidia-run-timings-v1' == 'paper1-nvidia-run-timings-v2'`.
- `test_no_caller_holds_watchdog_lock_during_write`: AttributeError, no `persist_now`. It reached that line after the old synchronous writes had already recorded violations.

The other red tests fail because the new API is missing:
- `persist_now` / `close`: 4 tests;
- `test_kill9…`: the child patches the missing `_write_record_file` and dies before printing (JSONDecodeError).

The tests that passed on the old code: caps, other-phases-sync, clock-session.

### GREEN (all run after the implementation)

| Run | Result |
|---|---|
| `tests/test_d4_watchdog_persist.py tests/test_d4_crash_resume.py` | 11 passed, 5.1 s (rerun after the final lint fix: 11 passed) |
| `tests/test_d4_watchdog_persist.py tests/test_d4_crash_resume.py tests/test_nvidia_run_limits_evidence.py` | 25 passed, 189 s |
| Step 4: `… tests/test_nvidia_run_limits_evidence.py tests/test_nvidia_runtime.py -k "budget or watchdog or persist or …"` | 32 passed, 18 deselected |
| Full `tests/test_nvidia_runtime.py tests/test_nvidia_run_limits_evidence.py` (no -k), after the final lint fix | 39 passed, 189 s |
| Extra watchdog suites: `tests/test_budget_scope.py tests/test_unconfirmed_stop_resolution.py tests/test_stage_budget_overrun.py tests/test_resume_after_metrics_fault.py tests/test_d4_budget_writer.py` | 47 passed, 208 s |

Notes on the runs:
- In the Step 4 run, `-k` also filtered the D4 files. They were also run in full, as the first two rows show.
- The Step 4 run and the extra-suites run used the code before two lint-only fixes: the import order in nvidia_runtime and a `%` format replaced with `.replace` in the crash test.

Other checks:
- `ruff check src/paper1/nvidia_runtime.py tests/test_d4_watchdog_persist.py tests/test_d4_crash_resume.py tests/test_nvidia_run_limits_evidence.py`: All checks passed.
- `git diff --check`: clean.
- `graphify update .`: finished, code graph updated. graphify-out is not committed.

### Not verified

- Full suite: not run. Under the test-cadence rule, the full suite runs only at gates.
- The `nvidia_campaign.py` / `nvidia_commands.py` tests beyond the suites listed above.
- Python 3.11.
- Any MooseFS-like slow filesystem other than the 0.3 s sleep patch.

## Self-review and concerns

1. **Lock wrap in the reload.** Outside the brief's literal text; see the addition section above. I believe it is needed for correctness under the new concurrency. Please confirm.
2. **The `persist_now()` guard.** It raises if the caller holds the watchdog lock. A grep found no external caller that holds `watchdog._lock`. If a path I could not see does this, it now fails fast instead of deadlocking for 30 s.
3. **Caps on dispatch/await are checked before any merge with the persisted total.** Before, the per-request persist merged first. The two differ only if another process advanced the same file. The next write merges it in, and the following request's check sees it (note §4: "in memory, the same values").
4. **Daemon threads:**
   - Until Task 5 wires `close()` in, a run's last deferred dirty state is flushed by the next synchronous write. The stage boundary at run end is one.
   - A watchdog dropped while still dirty loses at most one interval of `phase_checks`. This matches note §4.
   - The tests close every watchdog they create. Existing tests do not, and rely on the weakref finalizer.
5. **v1 `calls` and `by_kind` come from two clocks of the same write.** v1 `calls` is timed inside `_write_once`; `by_kind` is the writer's own timing around it. They agree in count once the writes are quiescent. They can differ by one when a write straddles the drains.

---

# Fix round 1 (writer review of Tasks 1–2)

**Status: DONE.** Commit `c23442b`. It is local only and was not pushed.

## Items

### I1: `write_now` waits for a write in flight

`budget_writer.py` has a new flag, `_in_flight`. It is set and cleared under `_cond` around every write, of every kind.

`write_now` behaviour:
- **Write in flight:** while the writer is alive and a write is in flight, it keeps waiting in slices of 0.05 s or less and re-checks liveness. The deadline restarts while writes run.
- **Stuck hand-off:** `TimeoutError` is raised only when nothing is in flight and the target write has not started.
- **Dead writer:** falls back to the caller, as before.

Tests:
- New: `test_write_now_waits_for_a_write_in_flight_past_its_timeout`. A 2 s write with `timeout_s=0.5` returns after the write and does not time out.
- Replaced: the old `test_write_now_times_out_loudly`. Its scenario was a write in flight, which the signed note now requires to be waited for, so it cannot be kept as is. It is replaced by `test_write_now_times_out_loudly_on_a_stuck_hand_off`: the thread is alive, `_next_write_kind` is blocked, nothing is in flight, and the result is `TimeoutError` in under 2 s. The "times out loudly" guarantee is kept for the case where it still applies.

### I2: no path resolution on the request path

- `BudgetWatchdog.__init__` computes `self._unconfirmed_key` once.
- `_has_active_unconfirmed_workers` takes a keyword `key=`. Other callers behave exactly as before.
- `require_stop_confirmed` passes the cached key.
- Test: `test_request_path_stop_check_does_not_resolve_the_campaign_dir`. With `os.path.realpath` and `Path.resolve` counted, 200 calls make 0 resolves.

### M1: the finalizer never blocks

- New `BudgetRecordWriter.request_stop_nowait()`. It sets `_stop_requested` without the lock, then notifies only if a non-blocking acquire of `_cond` succeeds. Otherwise the thread sees the flag at its next bounded wake (1 s or less).
- The watchdog's `weakref.finalize` now calls it.
- New `stop_requested` property.
- Tests:
  - `test_finalizer_stop_never_blocks_on_the_condition` (writer): it returns while `_cond` is held, and the thread ends.
  - `test_watchdog_finalizer_uses_the_nonblocking_stop`: a collected watchdog's writer stops.

### M2: memory-only updates under the watchdog lock

Wrapped:
- the `run_with_timeout` uncredited `+=` and the `phase_checks` increment;
- the `run_with_timeout` flag clears in the confirmed-stop branch;
- the runtime's client-timeout flag clears (`self.watchdog._lock`);
- the same pattern in `stop_owned` (~:6239).

The lock quarantine file I/O stays outside these blocks.

**Not wrapped:** `nvidia_campaign.py` ~:1402. It has the same flag clears, but that file is outside the permitted files. It is the S1–S2 path and is followed by `wd.persist()`. Flagged for the coordinator.

**Test:** none. This is a data race with no deterministic reproduction. Covered only by review and by the existing suites.

### M4: `persist_soon()` after close

- When the writer has a stop requested, `persist_soon()` falls back to `persist_now()`. That writes in the caller as `now_in_caller`, not `writer_dead`.
- Test: `test_persist_soon_after_close_writes_in_the_caller`.

### M5: non-`Exception` errors are not counted

- Only `Exception` instances are counted as `writer_errors`. A `KeyboardInterrupt` / `SignalTerminated` is still kept dirty, still completes the bookkeeping, and is still re-raised.
- Test: `test_base_exception_in_caller_write_is_not_a_writer_error`.

### P1: `_describe` never raises

- `_describe` falls back to the type name if `__str__` raises.
- Test: `test_error_whose_str_raises_is_counted_by_type_name`. `write_now` raises the original error, the next write succeeds, and the counted message is `_BadStr`.

### P2: `_run`'s outer except is covered

- Test: `test_run_outer_except_counts_a_scheduling_clock_error`. The writer thread's 3rd clock read is `_next_write_kind`'s scheduling read; calls 1 and 2 time the first write. The error is counted, the thread survives, and the next write happens.

## RED

Writer file before the fix: **4 failed, 16 passed.**
- Failed: in-flight wait (TimeoutError), finalizer (no `request_stop_nowait`), BaseException counted, BadStr.
- The stuck-hand-off and P2 tests passed already. They pin behaviour that already worked.

Watchdog file before the fix: **2 failed, 10 passed.**
- Failed: M4 (record not updated after close) and I2 (resolve and realpath calls on every request).
- The finalizer test passed already.

## GREEN (run after the fix)

- `tests/test_d4_budget_writer.py` 5 times in a row: 20 passed each time, about 8 s per run.
- `tests/test_d4_watchdog_persist.py tests/test_d4_crash_resume.py`: 14 passed.
- `tests/test_nvidia_runtime.py tests/test_nvidia_run_limits_evidence.py`: 39 passed.
- `tests/test_budget_scope.py tests/test_unconfirmed_stop_resolution.py tests/test_stage_budget_overrun.py tests/test_resume_after_metrics_fault.py`: 32 passed.
- ruff on all changed files: clean. `git diff --check`: clean. `graphify update .`: exit 0.
- Full suite: not run.

## Fix round 1, addendum: M2 in nvidia_campaign.py (coordinator permission)

Commit is listed in the status reply. The grep found two sites in `src/paper1/nvidia_campaign.py` that assign watchdog state directly:

- **Local-failure stop clearance (~:1398).** The flag reads (`was_unconfirmed`, prior reason and id) and the five flag clears are now inside `with wd._lock:`. This is memory only. The ledger write, `wd.persist()` and `_clear_lock_quarantine_if_present()` stay outside the lock.
- **Clock reset before the first persist (~:966).** The `_last_clock = _clock()` reset and its in-memory conditions are now inside `with self.watchdog._lock:`. The `usage_path.exists()` check moved before the lock, because it is file I/O. `persist()` runs after the lock is released. I included this site because it is the same unlocked-update pattern on the clock reading.

No other direct assignments were found: the grep covered stop_confirmed, engine_quiescence_confirmed, unsafe_unconfirmed_stop, unconfirmed_stop_reason, unconfirmed_stop_id, cumulative_elapsed_seconds, _last_clock, phase_checks and budget_overrun.

There is no committed S1–S2 test. The reproduction in `docs/evidence/f4-late-stop-owned-2026-11-27/` was scratchpad-only. The nearest committed tests are `tests/test_continue_after_local_failure.py`, which exercises this clearance path, and `test_d4_watchdog_persist.py::test_write_reloads_ledger_each_time`, the S1–S2 mechanism in miniature.

Checks run:
- `tests/test_unconfirmed_stop_resolution.py tests/test_budget_scope.py tests/test_continue_after_local_failure.py tests/test_d4_budget_writer.py tests/test_d4_watchdog_persist.py tests/test_d4_crash_resume.py`: **81 passed**, 263 s.
- `ruff check src/paper1/nvidia_campaign.py`: clean.
- `git diff --check`: clean.
- `graphify update .`: exit 0.
