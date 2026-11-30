# D4 R2 + R3 implementation evidence (2026-11-30)

Branch `feature/paper1-v4-run-limits`, base `df08d45`. Requirements: erratum
`docs/decisions/2026-11-30-paper1-v4-d4-erratum-o4-and-closed-loop.md` §2; signed note
`docs/decisions/2026-11-28-paper1-v4-persist-off-send-path-note.md` §2.1 (R-D4.1), §8 (T-D4.2, T-D4.5).

**Verdict: DONE.** R2 implemented (Category A, commit `c8c14e2`). The R3 sweep ran the extended guard over
all seven send paths. Its only finding was the R2 one (qualification closed loop). After the fix every path
passes. Nothing out of scope was found, so nothing is deferred.

## R2 design

`src/paper1/nvidia_capacity_qualification.py`, `TraceTailStop`:

- A poller thread (`start()`, name `paper1-trace-tail-stop`, daemon) reads the run's admission-trace
  segment from the last offset every `TRACE_POLL_INTERVAL_S = 0.02` s and publishes D16 as one int.
- The predicate (`__call__`, still called under `next_idx_lock` on the slot-claim path) reads that int
  only: no file I/O and no lock of its own (the former `self._lock` is removed).
- `close()` sets the stop event, joins the thread and reads the segment once more (final read).
  `run_qualification_replicate` calls `stop.start()` right before `execute_run` and `stop.close()` in a
  `finally`, so the thread is always joined.
- Stop rule unchanged: same `LiveD16Counter`, same condition `D16 >= target` (`target = n`), same "no
  segment mark yet: false, the run ends at its budget". Only *when* D16 is read changed.
- Errors: an OSError, ValueError or TypeError of a read is counted in `read_errors` and the run goes on, as
  before (`warmup_plan.live_stop.read_errors` in the bundle, as before). Any other poller error stops the
  poller. The next predicate call on the slot path raises it (the predicate raised it before too), and
  `raise_poller_error()` raises it after the run, so an error on the final read is not lost.
- `live_stop.d16_at_stop` keeps its meaning: the D16 that the last predicate call compared, not the value
  after the final read.
- `nvidia_runtime.py` is not changed.

**Interval 0.02 s.** The stop is late by at most one interval plus one read.
- At the pilot's measured capacity (rental 1, PILOT label: λ̂_cap 3.72 req/s for 7B, 6.04 req/s for 3B)
  that is 0.07–0.12 extra attempts, normally none.
- At the fake engine's 160–320 req/s it is 3–7 attempts. The existing bound of
  `test_real_path_stops_at_d16_equal_n` (D16 ≤ n + 16) still holds; its expected values are unchanged.
- Cost: one incremental tail read every 20 ms (about 50 small reads per second), in a separate thread, off
  the slot path.
- μ̂(16) is still computed from the full trace after the run (`mu16_from_trace`), so its definition does
  not change. The extra attempts only add completions after D16 = n. The drain allowance (16) and the
  attempt budget are unchanged.

## Tests: red before, green after

New files:
- `tests/d4_sweep.py`: the sweep tool;
- `tests/test_d4_r3_sweep.py`: one guard test per path, plus a positive control of the tool;
- `tests/test_d4_closed_loop_stop.py`: R2 (b) and (c), and the poller unit tests.

For red-before, the new tests were run against the `df08d45` code, before the source change.

| Test | At df08d45 | After |
|---|---|---|
| (a) `test_send_path_guard[qualification-closed-loop]` (T-D4.2 guard, qualification closed loop) | FAIL: 517 wrapped calls in slot windows, all `Path.open` in `_poll < __call__ < _closed_loop_worker`, under `next_idx_lock` (`nvidia_runtime.execute_run:9235`) and the predicate's lock (`nvidia_capacity_qualification.__init__:227`); 518 lock findings for each lock; 525 sends | PASS: 501 sends, 2004 windows, 0 window calls, 0 lock calls |
| (b) `test_qualification_ceiling_independent_of_the_trace_read` (read slowed to 100 ms; base/slowed interleaved; medians within 5 %) | FAIL: base 260.1 / 262.3 req/s, slowed 9.31 / 9.49 req/s | PASS in 3 of 3 runs: base 280.1/281.4, 281.0/279.1, 282.2/283.1 req/s; slowed 280.7/281.7, 281.2/281.0, 279.8/279.1 req/s |
| (c) `test_the_stop_fires_late_by_at_most_the_interval` (n = 400; bound ceil(rate × 0.02) + k) | PASS. The old predicate stops exactly; this test guards the new design against a late or missed stop | PASS in 3 of 3 runs: rate 288.0/289.2/288.4 req/s; sent after the live D16 reached n: 0/4/9; bound 22; D16 401/403/404; attempted 682/714/715 (budget 1 032) |
| `test_poll_interval_is_set` | FAIL (no constant) | PASS |
| `test_the_predicate_reads_memory_only_and_does_not_wait_for_a_slow_read` | FAIL (no `start`) | PASS |
| `test_the_poller_is_joined_with_a_final_read` | FAIL (no `interval_s`) | PASS |
| `test_read_errors_are_counted_and_keep_the_run_going` | FAIL (no `interval_s`) | PASS |
| `test_an_unexpected_poller_error_is_surfaced_on_the_slot_path` | FAIL (no `interval_s`) | PASS |
| `test_the_stop_rule_is_unchanged` | FAIL (no `start`) | PASS |

Red-before runs:
- `tests/test_d4_closed_loop_stop.py`: 7 failed, 1 passed (229.98 s).
- `tests/test_d4_r3_sweep.py`: qualification FAIL; the other six paths PASS. DEADLINE-CAL first errored on
  a fixture mistake (150 attempts, where production requires 1 100). The test was corrected, then it passed.

## R3 sweep (by running the extended guard)

**The tool** (`tests/d4_sweep.py`, `SendPathSweep`) is the T-D4.2 `BlockingCallTracer` plus these run-time
records:
- every `ThreadPoolExecutor.submit`: task, submitter, start, end;
- every `threading.Thread.start`: parent, child, end;
- every send of the fake engine: `client_send_ns` and `client_received_ns`;
- every lock created by `paper1` code during the sweep: a tracked re-entrant lock named by its creation
  site, which records which thread holds it and every acquisition attempt.

**Windows.** A request's carriers are the sending thread, the threads started for it, and the submitter
of its task.
- On a carrier the window runs from the latest of (its start, its task start, the completion of the
  previous request it carried) to the send. On the submitter it runs from the submit to the send.
- Closed loop (task `_closed_loop_worker`): the sending thread's work after the completion also counts.

**Findings.** A finding is either a wrapped call inside a window, or a wrapped call under a tracked lock
that a carrier tried to acquire inside one of its windows.

**Intended waits** are not findings: `time.sleep` in `wait_until_send_time` (the send gate) and in
`dispatch_scheduled_requests` (pacing to the scheduled send; note 2).

**Positive control** (`test_sweep_tool_finds_a_call_in_a_window_and_under_a_send_path_lock`): the same
two-slot loop is clean without a read, and flagged both in the window and under the lock with a read
under its claim lock.

| Path | What was traced | Sends | Wrapped calls on the send path or under a send-path lock | Verdict | Fixed? |
|---|---|---|---|---|---|
| collect open loop | production `collect`, pilot v4, 3 open-loop runs × 30, FakeEngine, lead gate | 90 (270 windows) | none | PASS | – |
| collect closed loop | production `collect`, K16 closed-loop run, 96 attempts | 96 (384 windows) | none | PASS | – |
| qualification closed loop | production `estimate` → `run_qualification_replicate` → `NvidiaRuntime` closed loop k = 16, n = 200, ConcurrentFakeEngine | 525 before, 501 after (2004 windows) | Before: `Path.open` in `TraceTailStop._poll < __call__ < _closed_loop_worker` on every slot thread, under `next_idx_lock` (`execute_run:9235`) and `TraceTailStop._lock` (`:227`), 517 in windows. After: none | FAIL before, PASS after | yes (R2, `c8c14e2`) |
| check probe | production `_LiveCapProbe.run_poisson_probe` (`dispatch_scheduled_requests`); 480 s window paced in 1.5 s; stamping fake engine; metrics stubbed | 134 (268 windows) | none (the pacing `time.sleep` is the intended pacing wait) | PASS | – |
| DEADLINE-CAL | production `_LiveDeadlineProbe` via `run_deadline_calibration`; 1 100 attempts at 0.40 × 10 req/s; time scale 0.005 | 1100 (2200 windows) | none (same pacing wait) | PASS | – |
| warm-up | production `collect` of one open-loop run with the real `run_warmup` on the fake engine (W-e); warm-up sends only | 100 (200 windows) | none | PASS | – |
| rehearsal | production `collect` on a rehearsal campaign (`init_rehearsal_from_frozen`, 4 runs, real warm-up) | 554 (1284 windows) | none | PASS | – |

**Locks the send path waited on** (across the paths): `state_lock` (`execute_run:8485`), `next_idx_lock`
(`:9235`), `gate_stats_lock` (`:8402`), the watchdog lock (`nvidia_runtime.__init__:1065`), the
active-workers lock (`:1077`), the cancellation-token lock (`:313`), the budget writer's condition lock
(`budget_writer.__init__:63`), the warm-up `obs_lock` (`:7182`) and the `dispatch_scheduled_requests` lock
(`nvidia_calibration:2251`). No wrapped call was made under any of them.

**Off the send path** (listed, not findings): the budget-writer thread holds its `_write_lock`
(`budget_writer.__init__:62`) across the record write (`os.stat`, `os.mkdir`, `Path.read_text`,
`Path.write_text`, `os.replace`). No carrier thread acquired that lock inside a window on any path. This is
the D4 design: the write is off the request path.

### Notes

1. Locks created before the sweep starts are not tracked: module-level locks, and the admission collector
   that the fixture builds before `collect`. The runtime, watchdog, writer and run locks are created inside
   the sweep and are tracked.
2. `dispatch_scheduled_requests` (check probe, DEADLINE-CAL) paces with `time.sleep` until the scheduled
   send, not with a wait on an abort event. It is counted as the intended pacing wait: it delays no send
   beyond its schedule. It cannot be interrupted by an abort; that is outside R-D4.1 and is not changed here.
3. The warm-up uses the hand-over window (submit to send). The pilot's production warm-up is open loop; a
   warm-up in `closed_loop` mode was not exercised by the fixtures.
4. The production streaming backend (`OpenAIStreamingBackend`, real HTTP) was not run. The fake engines
   stamp the send at the same position (the send gate, `stamp_send`), so the R-D4.1 exception for the
   request's own `connect` after the send stamp is not exercised here.

## Tests run after the change

Command, from `research/paper1-stochastic-service-queueing/`, Python 3.12 on macOS:
`PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=$PWD/src:$PWD/tests:$PWD <main checkout>/.venv/bin/pytest -q --tb=short -p no:cacheprovider --basetemp=/private/tmp/p1-pytest-<tag> <tests>`

| Run | Result |
|---|---|
| `tests/test_d4_closed_loop_stop.py tests/test_d4_r3_sweep.py` | 16 passed (124.3 s) |
| Timing tests (b) and (c), 3 times | 2 passed each time (14.4 / 14.5 / 14.9 s); values in the table above |
| Regression: `tests/test_d4_*.py`, `tests/test_nvidia_capacity_closed_loop.py`, `tests/test_d3_capacity_reason_order.py`, `tests/test_nvidia_check_probe.py`, `tests/test_cap_cal_construct_validity.py`, `tests/test_nvidia_v4_send_pacing.py`, `tests/test_nvidia_rehearsal_collect_e2e.py` (includes the new files) | 223 passed, 0 failed (963.8 s) |
| `ruff check` on the changed files | clean |
| `git diff --check` | clean |
| `graphify update .` | completed ("Code graph updated"); graph files not committed |

Not verified: Linux; a real vLLM server and the real streaming backend; the full suite (not a gate in this
cut).

## Review round 2 (review of df08d45..edbf6db)

All six items fixed. Red-before was run against `edbf6db`, before each change.

| Item | Change | Red at edbf6db | After |
|---|---|---|---|
| 1. Signal during the final read | `_read_once` catches `Exception` only, so a `SignalTerminated` or `KeyboardInterrupt` during the final read in `close()` (caller's thread) propagates unchanged and keeps the 128 + n exit. The poller thread's `_run` keeps a `BaseException` catch, so the thread never dies silently. | `test_a_signal_during_the_final_read_propagates_unchanged`: DID NOT RAISE `SignalTerminated` (stored, later re-raised as `RuntimeError`) | PASS |
| 2. Bounded join (signed note §3.3) | `close()` joins for at most `POLLER_JOIN_TIMEOUT_S = 5.0` s (constructor `join_timeout_s`). On timeout it skips the final read (a final read would race the poller still inside its read), sets `poller_join_timed_out = True` and writes a WARNING to stderr. `live_stop_record()` adds `"poller_join_timed_out": true` to `live_stop` only then, so a normal bundle keeps the keys `d16_at_stop` and `read_errors`. | `test_close_does_not_hang_on_a_blocked_read`: TypeError (no `join_timeout_s`); `test_live_stop_record_keeps_its_keys_on_a_normal_close`: AttributeError | PASS: `close()` returns within the 0.2 s test timeout while `_poll` is blocked on an Event; no final read on the caller's thread |
| 3. Closed-loop warm-up | New path `warm-up-closed-loop`: a K16 collect run with the real `run_warmup`; `warmup_mode` closed_loop, 16 slots, `_execute_attempt` tasks; warm-up sends (`warmup-<run>-aNNNN`) only. Analyser: `analyse(refill=True)` opens the dispatcher's window at the latest completion of the analysed sends before the submit (the harvest-then-refill gap of `run_warmup`, `nvidia_runtime.py` ~:7715ff). Positive control: a file read injected on the dispatcher right after `concurrent.futures.wait` returns in `run_warmup`. | Path test and control: TypeError (no `refill`) | Path PASS: 100 sends, 200 windows, no window calls, no lock calls. Control flags 65 injected reads with the refill window, against 36–40 with the hand-over window alone. Nothing to fix in production. |
| 4. Lock tracking live | `test_send_path_guard` asserts `result.send_path_locks` is not empty on every path | – (assertion added) | PASS on all 8 paths |
| 5. Module-level locks | While the sweep is active, every module-level `_thread.lock` / `_thread.RLock` attribute of a loaded `paper1.*` module is swapped for a tracked lock named `module.ATTRIBUTE` and restored on exit. This covers `nvidia_runtime._UNCONFIRMED_WORKERS_LOCK`, `_LAUNCHER_LOCK_QUARANTINE_IO_LOCK`, `_PERSIST_TIMINGS_FALLBACK_LOCK` and the `vllm_admission` locks. | `test_module_level_paper1_locks_are_tracked_during_the_sweep`: assert False (untracked) | PASS. All 8 paths rerun: still PASS. `nvidia_runtime._UNCONFIRMED_WORKERS_LOCK` now appears among the send-path locks, with no wrapped call under it. The only lock held across I/O is still the budget writer's `_write_lock` (off path). |
| 6. `read_errors` meaning | Documented in the `TraceTailStop` docstring and at the attribute: `read_errors` now counts failed polls (one per 20 ms interval, plus the final read), not failed claims. `poll_interval_s` is NOT added to `live_stop`, because it would change the key set of normal bundles. The interval is recorded here (0.02 s) and in the code constant. | – | documented |

Updated sweep table (8 paths, module-level locks tracked):

| Path | Sends | Findings | Verdict |
|---|---|---|---|
| collect open loop | 90 | none | PASS |
| collect closed loop | 96 | none | PASS |
| qualification closed loop | 487 | none | PASS |
| check probe | 134 | none | PASS |
| DEADLINE-CAL | 1100 | none | PASS |
| warm-up (open loop) | 100 | none | PASS |
| warm-up closed loop (new) | 100 | none | PASS |
| rehearsal | 554 | none | PASS |

Note 3 of the first round no longer applies: the closed-loop warm-up is now swept.

### Round 2 test runs

| Run | Result |
|---|---|
| `tests/test_d4_r3_sweep.py tests/test_d4_closed_loop_stop.py` | 22 passed (128.2 s) |
| Timing tests (b) and (c), 3 times | all passed. (b) base 279.5/279.7, 282.3/279.8, 280.4/280.0 req/s; slowed 281.3/280.9, 279.6/279.1, 280.4/279.7 req/s. (c) rate 288.8/289.1/287.9 req/s; sent after the crossing 3/6/3; bound 22 |
| Regression set (same files as round 1) | 229 passed, 0 failed (968.3 s) |
| `ruff check` on the changed files | clean |
| `git diff --check` | clean |

## Review round 3 (b324bb3 approved; test-only hardening)

| Item | Change | Red / result |
|---|---|---|
| 1. Exception-safe sweep | `SendPathSweep.__enter__` installs the patches in `_install()`. If any step fails, `_uninstall()` undoes everything installed so far and re-raises. `__exit__` calls `_uninstall()`, which runs the tracer's `__exit__` and then, in a `finally`, restores every other patch (lock factories, module-level locks, `submit`, `Thread.start`, the backend wraps). | New `test_the_sweep_restores_every_patch_when_the_tracer_fails[enter / exit]`: both red at b324bb3 (the patches stayed installed), green after |
| 2. Blocked-read close test | `join_timeout_s` stays 0.2 s; the assertion is now `elapsed < 3.0 s` (far below the 5 s production default, tolerant to load) | green |
| 3. Refill positive control | Not done as worded, because "the hand-over window has no injected hit" is false by construction. When the dispatcher reads right after `wait`, another attempt it already submitted may still be unsent, and the read lies inside that attempt's (submit, send) window. The hand-over window flags such reads correctly (33–40 of 60–66 per run). The sharper assertion used instead: the refill window catches injected reads that the hand-over window misses (set difference not empty: 26, 21, 29 in the three runs), and every hand-over hit is also a refill hit. | green |

Runs:
- `tests/test_d4_r3_sweep.py tests/test_d4_closed_loop_stop.py`, 3 times: 24 passed each time (128.8 / 128.0 / 128.3 s). The full R3 sweep is in each run: all 8 paths PASS.
- Timing tests in the same runs:
  - (b) medians within 5 %. Base 282.8/281.5, 281.0/282.8, 281.8/279.6 req/s; slowed 281.9/270.7, 279.1/279.8, 280.4/280.4 req/s. In run 1 the medians differ by 2.1 %.
  - (c) attempts sent after the crossing 2/2/7, bound 22.
- `ruff check` and `git diff --check`: clean.
