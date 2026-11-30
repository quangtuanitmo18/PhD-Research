# Task 3 report: request path (R-D4.1, R-D4.2) and D4 regression tests

**Status: DONE_WITH_CONCERNS.** Commit `976f378` (local only, not pushed), on top of b1f0b03.

## What changed
- `tests/d4_tracer.py` (new): `BlockingCallTracer`, a context manager. It wraps `builtins.open`, `os.open`, `os.replace`, `os.rename`, `os.stat`, `os.lstat`, `os.path.realpath`, `Path.write_text`, `Path.read_text`, `Path.open`, `subprocess.Popen.__init__`, `time.sleep` and `socket.socket.connect`. Each call records `TraceEvent(thread_name, thread_id, t_ns=perf_counter_ns, call, held_locks, stack)`.
  - `held_locks` comes from `RLock._is_owned()` on the watchdog lock and on `state_lock`.
  - `stack` holds frame function names from `sys._getframe`. It never uses traceback or linecache, so the tracer itself does no I/O.
  - Nested wrapped calls are recorded once.
  - An inherited class attribute (`socket.socket.connect`) is set on enter and deleted on exit.
  - `Path.open` and the metadata calls go beyond the brief's list. The metadata calls are the writer-review finding.
- `src/paper1/nvidia_runtime.py`: only the read-only hook. It is a class attribute `NvidiaRuntime._state_lock_for_tests = None`, set to the run's `state_lock` when `execute_run` creates it. Nothing in the runtime reads it.
  - **No other production change.** At HEAD the tracer reports no blocking call on O1–O3, so Step 3 had nothing to remove. No remaining metadata call was found on the request path either (the Task-2 `resolve()` fix holds).
- `tests/test_d4_send_path.py` (new): 4 tests.
  - `test_slow_write_does_not_delay_sends` (T-D4.1): `_write_record_file` slowed by 100 ms, `_collect_three_runs(attempts=110)`. In every run, `late_at_gate == 0` and `quantile_higher(lags, 0.99) < 1.0`.
  - `test_no_blocking_call_between_handover_and_send` (T-D4.2), attempts=30, write slowed:
    - Each request is attributed to its worker thread and its request thread through a spy on `_wrap_stage_callback` (`functools.wraps` keeps the cancel-token signature). The dispatch thread is the thread running `execute_run`.
    - For each request: no wrapped call in [handover_ns from run-timings gate rows, client_send_ns] on those three threads. The gate's `time.sleep` inside `wait_until_send_time` is excluded.
    - Plus: no wrapped call with either lock held in [first hand-over, last completion] of each run.
  - `test_outcomes_o2_o3_hold_no_lock_across_io`: one open-loop run and one E1 FIXED_LENGTH run, attempt_budget 16, completion target 10.
    - The fake engine produces the O2 cases: HTTP error (idx 1), usage missing (2), short FIXED_LENGTH (3).
    - The dispatcher wrapper produces the O3 cases: client timeout not sent (4), timeout with engine_stopped_confirmed (5). See finding 2.
    - Asserts: all 16 attempts made (no abort), the counters, the open-loop run COMPLETE/OK, and **no wrapped call under the locks during the whole collect**.
  - `test_closed_loop_ceiling_independent_of_write` (T-D4.5): K16 closed loop, 320 attempts, the fake engine with a 50 ms service time. Throughput is completions / (last completion − first send). Slowed must be within 5 % of base.

## Red before D4 (temporary worktree at 240bc13, removed afterwards; `_persist_unmeasured` slowed by 100 ms; same test file otherwise)
All 4 tests fail (`4 failed in 195.46s`):

| Test | 240bc13 (red) | HEAD |
|---|---|---|
| T-D4.1 RHO040 seed11 (4.3 req/s): late_at_gate / lag p99 | 97 / 2138.3 ms | 0 / 0.026, 0.024, 0.031, 0.024 ms |
| T-D4.1 RHO040 seed47 (4.6 req/s) | 87 / 1796.5 ms | 0 / 0.093, 0.169, 0.097, 0.036 ms |
| T-D4.1 RHO075 seed11 (6.7 req/s) | 108 / 8185.4 ms | 0 / 0.535, 0.023, 0.077, **1.126** ms |
| T-D4.2 wrapped calls in hand-over→send windows | 532 (first run). They are `_persist_unmeasured` under `['watchdog']` from `check_and_advance` in `_execute_single_request`: os.stat/lstat, sleep, write, replace | 0 |
| O2/O3 wrapped calls under locks | 1213 (e.g. `realpath` via `_unconfirmed_worker_key` and `os.stat` via `_persist_unmeasured`, under the watchdog lock) | 0 |
| T-D4.5 closed loop k=16, base / slowed | 291.4 / 4.7 req/s | 292.6/284.2, 293.0/281.5, 292.4/288.3, 287.6/283.1 req/s (−2.9 %, −3.9 %, −1.4 %, −1.6 %) |

The HEAD columns list 4 executions: 3 runs of the D4 file plus the Step-4 run.

## Tests run (verified by running)
Command from `research/paper1-stochastic-service-queueing`: `PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=$PWD/src:$PWD/tests:$PWD <main .venv>/bin/pytest -q --tb=short -p no:cacheprovider --basetemp=... <tests>`
- `tests/test_d4_send_path.py`, 3 times: **4 passed** each time (111.5 s each).
- Step 4, `tests/test_d4_send_path.py tests/test_nvidia_v4_send_pacing.py`: **14 passed, 1 failed** (361.5 s). The failure is T-D4.1 on RHO075 seed11, lag p99 1.126 ms, late_at_gate 0. See concern 1. All 11 pacing tests passed.
- `ruff check` on the 3 files: clean. `git diff --check`: clean. `graphify update .`: finished (rc 0; graphify-out is not committed).

## Concerns / findings
1. **The T-D4.1 p99 < 1 ms limit is flaky on this Mac.** 1 run of 12 failed it (4 executions × 3 runs), at 1.126 ms.
   - In that run two sends were late, at 1.126 and 4.661 ms. With 110 requests, two late sends make the 109th smallest late.
   - Checked against run-timings `persist.calls`: neither late send falls inside a writer write. The nearest write ended about 280 ms earlier. So this is machine jitter, not the persist path.
   - The existing pacing test uses < 2 ms for the same reason. I kept the signed 1 ms value and did not change it. **Controller decision needed:** keep it (and accept rare reruns), or tie the Mac test to the existing 2 ms bound and leave 1 ms to the T9 acceptance on the image.
2. **O3 cannot come from the production stream backend.** `_build_stream_dispatcher` calls `mark_request_sent` before the backend, and maps a backend TIMED_OUT to `request_sent=True, engine_stopped_confirmed=False`. That is O4-unconfirmed, an abort.
   - The test therefore drives O3 with a dispatcher wrapper. The engine still serves the request so that the admission trace joins; only the response dict is replaced with the timeout result.
   - A real "not sent" O3 with no server events would make `build_request_rows_from_observations` emit a row with no events. The run would then end FAILED `ADMISSION_TRACE_INVALID` (`MISSING_REQUEST_EVENTS`). This happens after the loop, in the evidence layer.
3. **A short FIXED_LENGTH request (O2) does not leave the run COMPLETE in production.** The loop goes on, but the admission join marks the completed row unqualified (`FIXED_LENGTH_SHORTFALL`), so the run ends FAILED `ADMISSION_TRACE_INVALID`. This is current behaviour and the test pins it. It conflicts with note §2.2's "run continues?" column only in the run's final status, not on the request path. Flag for the reviewer.
4. Through the stream dispatcher, HTTP error and missing usage come back `completed=False`. They count in `cancelled_count`, never in `usage_missing_count` (that branch is only reachable from hook dispatchers). The test asserts `cancelled_count`.
5. T-D4.5 margin: slowed throughput is 1.4–3.9 % below base, against the 5 % limit. It is consistently below base, probably from writer CPU and GIL time during each 100 ms write. Worth watching for flakiness.
6. Abort paths and O4 are untouched. Abort paths still call `persist()` under `state_lock`, but never under the watchdog lock (`persist_now` refuses that). O4 is excluded from the O1–O3 assertions (Task 4).

## Not verified
- The full suite (not in this task's Step 4).
- Behaviour on Linux or the image (the timing numbers are Mac, fake engine, engineering evidence only).

## Addendum (controller rulings, 2026-11-29): commit `91e96e6`

**Changes in `tests/test_d4_send_path.py`:**
- **T-D4.1.**
  - The lag p99 limit is `LAG_P99_LIMIT_MS`: 2.0 ms when `sys.platform == "darwin"` (the bound of the signed pacing test), 1.0 ms otherwise (signed, used by T9). The comment cites the ruling.
  - New causal assertion, on every platform: for each send that left ≥ 1 ms after its due time, the delay interval [due, sent] overlaps no record write. Write intervals come from run-timings `persist.calls` ([start_ns, duration_ns], perf_counter_ns; writer and persist_now writes). The check requires `dropped_count == 0` and at least 3 writes per run, so it is never empty.
  - `late_at_gate == 0` everywhere, unchanged.
- **T-D4.5.** 960 requests per closed-loop run (3× the earlier 320). Threshold unchanged at 5 %. The test takes 14 s.

**Runs (verified by running, Mac):**
- **First run after the edit:** 1 failed / 3 passed. RHO040 seed47 had lag p99 8.43 ms; the other two runs were 0.037 and 0.104 ms. The causal assertion passed, so the late sends overlapped no write.
  - Three sends were late: 1.68, 8.43 and 127.5 ms, with late_at_gate 0. A 127 ms stall after the gate with no write in progress points to OS scheduling on a loaded machine (load average about 2–2.6, other sessions active).
  - This run counts against the 2 ms macOS bound and is recorded here. It is not evidence against D4.
- **Then 3× `tests/test_d4_send_path.py`:** 4 passed each time (116.7 s, 117.0 s, 116.6 s).

| Rep | T-D4.1 p99, RHO040 s11 / RHO040 s47 / RHO075 s11 (ms) | late_at_gate | T-D4.5 base / slowed (req/s) |
|---|---|---|---|
| 1 | 0.022 / 0.146 / 0.089 | 0 | 299.4 / 295.0 (−1.5 %) |
| 2 | 0.024 / 0.080 / 0.448 | 0 | 298.5 / 297.4 (−0.4 %) |
| 3 | 0.038 / 0.066 / 0.207 | 0 | 298.3 / 291.9 (−2.1 %) |

- `tests/test_nvidia_v4_send_pacing.py`: 11 passed (251.4 s).
- `ruff check` on both test files: clean. `git diff --check`: clean.

**Remaining concern:** rare stalls after the gate (up to 127 ms) still happen on this Mac. The causal check shows they are not caused by the write, but a cluster of 2 or more stalls in one run can still exceed the 2 ms p99. Not verified: Linux and the image.

**Addendum 2 (ruling 2026-11-29), commit 04f04fa:** on macOS T-D4.1 now asserts only late_at_gate == 0 plus the write-overlap check. The p99 is printed, not asserted. Linux keeps p99 < 1 ms. One run of the D4 file: 4 passed (116.6 s); macOS p99 0.020 / 0.076 / 0.073 ms, late_at_gate 0 in all 3 runs. ruff and diff-check clean.

**Addendum 3 (review I1/M1/M2), commit ccdba9e:**
- **I1:** `_assert_tracer_live` is now called in T-D4.2 and in the O2/O3 test. It asserts that the tracer recorded events, a gate `time.sleep` inside `wait_until_send_time`, an os.replace or Path.write_text on `paper1-budget-writer`, and that `_state_lock_for_tests` is set. It also asserts `held_locks_now()` gives () with no lock held, ("state_lock",) under the run's real state_lock and ("watchdog",) under the run's watchdog lock. A new tracer self-test was added (`test_tracer_records_calls_and_the_locks_held`).
- **M1:** the tracer now also wraps os.fsync, os.unlink, os.remove, os.mkdir, os.makedirs, os.listdir and os.scandir.
- **M2:** the comment is added at the pinned FAILED/ADMISSION_TRACE_INVALID assertion.
- **Run (1×):** 4 passed, 1 failed (116.7 s). All new and changed checks pass: the self-test, T-D4.2 with the positive control and the new targets, O2/O3, and T-D4.5. ruff and diff-check are clean.
- **The failure is the T-D4.1 write-overlap assertion from ruling 1 (commit 91e96e6).** In RHO040 seed11, request 66 was 1.172 ms late. It was due 60.2 ms into a 108.9 ms write and sent 61.3 ms in, i.e. inside the test's 100 ms sleep. That sleep releases the GIL and holds no lock.
  - Within that run, the 11 sends that left during a write had median lag 0.004 ms and max 1.17 ms. The 99 sends outside writes had median 0.004 ms and max 13.8 ms.
  - So this is a coincidental overlap: writes cover about 10 % of run time, and late sends of 1–14 ms happen outside writes anyway. It is not a delay caused by the write.
  - Any-overlap with a 1 ms lag threshold is therefore a coin toss per run. The earlier passes were luck.
  - **Needs a ruling, so I did not change it:**
    - (a) Raise the causal threshold to a lag the write could actually cause, e.g. ≥ 50 ms (half the slowed write; pre-D4 lags were 1.8–8.2 s). Jitter of 127 ms has been seen once, so a rare false failure remains.
    - (b) A distributional check: the fraction of sends ≥ 1 ms late among sends inside writes is not larger than outside, plus a small tolerance. This is noisy with about 11 sends inside writes per run.
    - (c) Make the write itself the slow part (e.g. a slow file object) instead of a pre-write sleep. This does not remove the coincidence.
    - My recommendation is (a).

**Addendum 4 (ruling 2026-11-30), commit 23180bf:**
- **Change:** the T-D4.1 any-overlap check is replaced by a write-blocked signature check, on every platform. A send is flagged iff lag ≥ 20 ms and write_start ≤ scheduled ≤ write_end ≤ sent ≤ write_end + 5 ms. Zero flagged sends are allowed.
- **Reason:** the 1.172 ms send of request 66 (RHO040 seed11) was due 60 ms into a 109 ms write, inside the slowed write's sleep. It failed the old check by chance: writes cover about 10 % of a run, and late sends of 1–14 ms also occur outside writes.
- **Unchanged:** the non-vacuity guards (dropped_count 0, at least 3 writes per run).
- **Added:**
  - a checker self-test on synthetic data: a send 1 ms after a write end with 60 ms lag is flagged; a 1.2 ms late send inside a write is not; a 127 ms stall with no write ending near it is not;
  - a per-run diagnostic printout of max lag during writes vs outside writes.
- **Thresholds:** Linux keeps p99 < 1 ms. macOS checks late_at_gate == 0 plus the new check.
- **Runs (3× tests/test_d4_send_path.py):** 6 passed each time (116.4, 116.9, 117.0 s). Flagged sends: 0 in all 9 runs. late_at_gate: 0 in all 9 runs. p99 ranged 0.03–0.76 ms.

| Rep | Run | p99 (ms) | Max lag during writes (ms) | Sends during writes | Max lag outside writes (ms) |
|---|---|---|---|---|---|
| 1 | RHO040 s11 | 0.037 | 0.061 | 10 | 0.037 |
| 1 | RHO040 s47 | 0.045 | 0.097 | 9 | 0.045 |
| 1 | RHO075 s11 | 0.106 | 0.055 | 11 | 0.740 |
| 2 | RHO040 s11 | 0.032 | 0.017 | 12 | 3.30 |
| 2 | RHO040 s47 | 0.757 | 0.094 | 9 | 5.23 |
| 2 | RHO075 s11 | 0.301 | 0.302 | 12 | 0.301 |
| 3 | RHO040 s11 | 0.036 | 0.037 | 12 | 0.036 |
| 3 | RHO040 s47 | 0.101 | 0.101 | 9 | 0.120 |
| 3 | RHO075 s11 | 0.521 | 0.157 | 11 | 2.78 |

- ruff and diff-check are clean.
- **Not verified:** that the new check flags the pre-D4 code. 240bc13 was not re-run with it; the red evidence for T-D4.1 there remains late_at_gate and p99.

**Addendum 5 (re-review), commit d83f904 on top of 7665c70:**
- Changes:
  - T-D4.1 now asserts per run that at least one send was scheduled inside a record write (start ≤ due ≤ end), so the write-blocked check has a case to test.
  - The tracer self-test now filters events to its own thread before the exact comparison.
  - The extra blank lines before `_write_intervals` are removed.
- One run of `tests/test_d4_send_path.py`: 6 passed (116.6 s). In all 3 runs late_at_gate was 0; p99 was 0.027, 0.086 and 0.448 ms. ruff and diff-check are clean.
