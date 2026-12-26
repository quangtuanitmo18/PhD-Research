# Task 1 report: D4 writer module

Status: DONE_WITH_CONCERNS (the concerns are minor interpretation points, listed below)

Commit: `aae7dba` feat(paper1): D4 writer module - BudgetRecordWriter (write lock, interval 1.0 s, coalescing, failure and dead-writer handling)

## Files
- created `research/paper1-stochastic-service-queueing/src/paper1/budget_writer.py`
- created `research/paper1-stochastic-service-queueing/tests/test_d4_budget_writer.py`
- `nvidia_runtime.py` not touched (that is Task 2).

## What I implemented
- `PERSIST_INTERVAL_S = 1.0`; `BudgetRecordWriter(write_once, *, interval_s, clock, name)` with `start`, `mark_dirty`, `write_now(timeout_s)`, `stop(final_write)`, `is_alive`, `stats`, `drain_stats`. Signatures follow the brief exactly.
- `_write_lock` (threading.Lock) = note §3.2 step 1. Every write, from the thread or from the caller, goes through `_perform_write`. That method takes `_write_lock`, gives the write a sequence number under `_cond`, calls `write_once` (steps 2–4), then records the stats (step 5). `_cond` is never held while `write_once` runs or while `_write_lock` is being acquired.
- `mark_dirty`: takes `_cond` only (memory). A mark that finds the record already dirty counts in `writes_coalesced`. If the writer is not alive, the mark records `writer_dead` once.
- `write_now`: the target is `started_seq + 1`, so the write it waits for started after the call registered. It waits on `_cond` in steps of 0.05 s at most and re-checks liveness on every wake. If the deadline passes it raises `TimeoutError`. If that write failed, it re-raises the write's exception. If the writer was not alive at the call, or dies during the wait, the write runs in the calling thread (kind `now_in_caller`) and `writer_dead` is recorded.
- Writer thread (daemon, named `paper1-budget-writer`): it serves a write requested by `write_now` at once (kind `now`). A dirty record is written at most once per interval, counted from the start of the last attempt (kind `writer`). Every wait is bounded: 1.0 s when idle, otherwise until the next due time. A `BaseException` from `write_once` is caught, counted (`writer_errors`, first and last message as `"Type: msg"`), and the record is set dirty again; the earliest dirty time is kept. The write is then retried after the interval.
- A failed write also re-marks dirty when it was a `write_now` write with nothing dirty before it. That way the writer retries changes that were made in memory without a `mark_dirty`.
- `record_age_max_ms` = the maximum of (end of a successful write − the dirty time that write cleared). It also includes the current outstanding age (in-flight or dirty) at the moment `stats()` or `drain_stats()` is called.
- `drain_stats` = `stats()`, then resets every counter, the durations and the once-per-run dead flag.
- `stop(final_write=True)` = `write_now()`, then set stop, notify and join (30 s bound). The stop flag is set even when the final write raises.

## Tests (13): the 9 from the brief plus 4 extras
The 9 from the brief: mark_dirty_never_blocks, coalesces_and_respects_interval (4–7 writes), write_now_waits_for_a_write_started_after_the_call (checked by call timestamps), serialized_and_never_go_backwards (8 threads, no overlap, persisted values non-decreasing, last value = 200), retries_after_write_error (3 errors, then 1 success, no further write: proves the record is clean), write_now_raises_the_error_of_its_write, dead_writer_falls_back_to_caller (caller thread id, `writer_dead == 1`, kind `now_in_caller`), record_age_is_reported_while_a_write_is_stuck (≥ 1500 ms), stop_does_a_final_write.

The 4 extras: the interval constant, write_now times out with `TimeoutError`, a never-started writer falls back, drain_stats resets.

## TDD evidence
Command (from `research/paper1-stochastic-service-queueing`):
`PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=$PWD/src:$PWD/tests:$PWD /Users/quangtuan/Workspace/University/PhD/research/paper1-stochastic-service-queueing/.venv/bin/pytest -q --tb=short -p no:cacheprovider --basetemp=/private/tmp/p1-pytest-t1 tests/test_d4_budget_writer.py`
- RED (before the module existed): `ModuleNotFoundError: No module named 'paper1.budget_writer'`, 1 error during collection.
- GREEN: `13 passed in 4.58s`, run 3 times in a row before formatting and once more after `ruff format`: 0 failed, 0 xfailed each time.
- `ruff check` on both files: All checks passed. `ruff format` applied to the module (one line). `git diff --check` clean.

## Self-review
- Lock order: `_write_lock` → `_cond` only. The thread never holds `_cond` across I/O. `mark_dirty` cannot block behind a write (checked by the test: 1000 calls take < 50 ms while a 0.5 s write runs).
- Serialization: all writes go through `_write_lock`, and sequence numbers are assigned inside it, so "started after the call" is exact.
- The result dict is pruned to the last 1024 sequence numbers, so it stays bounded.
- Not verified: behaviour with an injected non-advancing `clock` (the waits stay bounded, but interval scheduling would stall). Only the default clock is tested.
- Not run: the full suite and `graphify update .`. Task 1 is a standalone new module, and the test-cadence rule keeps the full suite for gates.

## Concerns / interpretation choices for the controller
1. `writer_dead` is recorded once per run (a flag reset by `drain_stats`), not once per fallback write. A `mark_dirty` and a fallback in the same run give 1. If Task 2 wants the number of fallback writes instead, it is a two-line change.
2. `writes` counts successful writes only. Failed attempts are counted in `writer_errors`. Both appear in `durations_ns`.
3. `stop(final_write=True)` on a writer that was never started, or has already died, does the final write in the caller and so records `writer_dead`.
4. `writes_coalesced` = marks absorbed by an already-pending dirty state. It does not count `write_now` requests that share one write.

---

# Fix report (review round 1, three Minor findings)

Commit: `a52ffe8` fix(paper1): D4 writer - stop is not writer_dead; writer survives errors outside write_once; wider timing bounds

1. **A stop is no longer counted as writer_dead.**
   - New `_thread_died()` returns True only when there is no stop request and the thread is None or not alive.
   - `mark_dirty` and the caller fallback record `writer_dead` only when `_thread_died()` is True.
   - After `stop()`, `write_now` still writes in the caller, as kind `now_in_caller`, without `writer_dead`, so a late persist_now stays durable.
   - `test_dead_writer_falls_back_to_caller` now simulates a real death: `writer._run` is replaced by a no-op before `start()`, so the thread ends without a stop request.
   - New test `test_stopped_writer_is_not_counted_dead`: after `stop()`, `mark_dirty` and `write_now` give `writer_dead == 0`, and the write runs in the caller.
2. **The writer thread survives errors outside write_once.**
   - Clock failures inside a write: `_perform_write_detail` catches them, counts them in `writer_errors`, keeps the record dirty, and always marks the started sequence number as completed. So no `write_now` waits in vain on that write.
   - The body of `_run` is wrapped in `try/except BaseException`, which also catches a clock failure in the scheduling wait. The error is counted with its message and the record stays dirty.
   - When the clock cannot schedule a retry, the thread waits one `interval_s` in real time (`Condition.wait`, which a stop request interrupts) and then continues.
   - The thread exits only on a stop request.
   - New test `test_writer_survives_a_clock_error_outside_write_once`: the clock raises once on the writer thread. Then `writer_errors == 1` with the message `"RuntimeError: clock broke"`, the thread is still alive, the write catches up, `writer_dead == 0`, and a later `write_now` is served by the thread, not the caller.
3. **Wider timing bounds.** The coalescing test now allows 4–8 writes; the mark_dirty test now allows < 100 ms.

Evidence (same command as above; basetemp `/private/tmp/p1-pytest-t1fix-N`):
- RED: the new tests run against the pre-fix module from aae7dba (the module file was swapped in temporarily and restored, checked with `cmp`). Result: 2 failed (`test_stopped_writer_is_not_counted_dead`, `test_writer_survives_a_clock_error_outside_write_once`), 13 passed.
- GREEN: 15 passed, 5 runs in a row (about 4.9 s each), then 1 more run before the commit.
- `ruff check` and `ruff format` are clean on both files. `git diff --check` is clean.
- Not run: the full suite and graphify update (unchanged from round 1).

Design note: `_perform_write_detail` returns (error, clock_failed) instead of setting a shared flag. A caller fallback that runs during `stop()` therefore cannot corrupt the thread's backoff decision.
