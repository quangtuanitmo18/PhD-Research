# D4 (budget record off the request path) and D3 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Take `persist()` of the budget record off the request path. Per-request accounting is persisted by a writer thread every 1.0 s, outside every lock the request path waits on. A confirmed client timeout (O4) ends the run PARTIAL. Plus the capacity-qualification reason order (D3).

**Architecture:**
- A new module, `src/paper1/budget_writer.py`, owns the writer thread, the `_write_lock` write procedure and the writer statistics.
- `BudgetWatchdog` (`src/paper1/nvidia_runtime.py`) keeps every cap check in memory. It calls `persist_soon()` for the per-request phases `dispatch` and `await`, and `persist_now()` for everything else.
- The O4 outcome becomes an abort with its own reason code. The campaign runner's L4 continue applies to it.

**Tech Stack:** Python 3.12 (project supports 3.11–3.12), `threading`, pytest 9.

**Spec:** `docs/decisions/2026-11-28-paper1-v4-persist-off-send-path-note.md`.
- SIGNED 2026-11-29; signed text SHA-256 `1b8e7815…`.
- Read it whole before any task. Its §-numbers are cited below as "note §x".
- Line numbers in the note are at commit `6fac00a`; re-find them with grep, since lines move.

## Global Constraints

- `PERSIST_INTERVAL_S = 1.0` (note §3.2, Q3).
- `budget-usage.json` keeps schema `BUDGET_USAGE_SCHEMA_V2`: no field added or removed (note §5).
- `run-timings.json` schema becomes `paper1-nvidia-run-timings-v2`. Readers accept v1 and v2 (note §7).
- New reason code, exact string: `CLIENT_TIMEOUT_CONFIRMED_STOP`. Run status PARTIAL, failure class B, L4 applies, never rerun (note §2.3, X1).
- A stale record never stops a run (Q1 = record-only). The 30 s threshold appears only as an operator-addendum line (note §7).
- **R-D4.1 / R-D4.2 (note §2.1).** On the request path, and in the completion of a request:
  - no blocking call: no file I/O, no subprocess, no `time.sleep`, no network call other than the request;
  - no wait on a lock held across such a call.
  - Allowed: the pacing wait on `abort_event`, and the send gate's `wait_until_send_time`.
- **The write procedure is exactly note §3.2 steps 1–5.** `_write_lock` first. Reload. The watchdog lock only for merge and snapshot. Write and rename. Stats.
- **Signal handlers never call `persist_now()`.** The final flush is on the unwinding path (note §3.4).
- Unchanged:
  - U1–U7 semantics, the ledger, the launcher lock;
  - the caps and their in-memory enforcement;
  - the ledger reload inside every write (S1–S2 depends on it).
- Paper 1 guardrails:
  - never touch `outputs/releases/*`, `configs/nvidia-campaign-v2-*.toml` or the v1–v3 configs;
  - no GPU, pod or Docker build;
  - greps use `--exclude-dir=release-assets-v2 --exclude='*.jsonl'`;
  - never print prompt text.
- Test command (run from `research/paper1-stochastic-service-queueing`):
  `PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=$PWD/src:$PWD/tests:$PWD /Users/quangtuan/Workspace/University/PhD/research/paper1-stochastic-service-queueing/.venv/bin/pytest -q --tb=short -p no:cacheprovider --basetemp=/private/tmp/p1-pytest-<task> <tests>`.
  Lint: the same venv's `ruff check <files>`.
- Commits end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`. Never push to `main`. No release re-cut in this plan; that waits for the researcher's approval.

## Review Focus

- **A `persist_now()` called while the caller holds the watchdog lock or `state_lock` must not deadlock or wait on I/O under that lock.** Callers restructured in Task 2; pinned by Task 2's `test_no_caller_holds_watchdog_lock_during_write`.
- **A write that fails mid-rename (an `OSError` from `os.replace`) leaves the old file intact and the record dirty.** Retried, counted, no exception into a request thread. Pinned in Task 1's `test_writer_retries_after_write_error`.
- **A `SIGTERM` arriving while `_write_lock` is held by the writer must still produce a final record with the stage's elapsed time.** Pinned in Task 5.
- **Resume after `kill -9` with a writer write in flight** (temp file left behind) reads the last complete file and never a partial one. Pinned in Task 2's crash test; the temp file is ignored.
- **A v1 `run-timings.json` from rental 1 or T9 read by the new readers** gives `record_age_max_ms = None`, not an error. Pinned in Task 6.

---

### Task 1: The writer module

**Files:**
- Create: `src/paper1/budget_writer.py`
- Test: `tests/test_d4_budget_writer.py`

**Interfaces:**
- Produces:

```python
PERSIST_INTERVAL_S: float = 1.0

class BudgetRecordWriter:
    def __init__(self, write_once: Callable[[], None], *, interval_s: float = PERSIST_INTERVAL_S,
                 clock: Callable[[], int] = time.monotonic_ns, name: str = "paper1-budget-writer") -> None
    def start(self) -> None
    def mark_dirty(self) -> None                      # persist_soon(): no I/O, no blocking; records dirty_since_ns
    def write_now(self, *, timeout_s: float = 30.0) -> None
        # persist_now(): returns after a write that STARTED after the call finished;
        # if the thread is not alive, runs write_once in the caller (counts writer_dead);
        # re-raises the error of that write, if any
    def stop(self, *, final_write: bool = True) -> None
    def is_alive(self) -> bool
    def stats(self) -> dict[str, Any]
        # keys: writes, writes_coalesced, writer_errors, writer_error_first, writer_error_last,
        #       writer_dead, record_age_max_ms, durations_ns: list[tuple[int, int, str]]  # (start, dur, kind)
    def drain_stats(self) -> dict[str, Any]           # stats() then reset counters (per run)
```

- `write_once` is the procedure of note §3.2 steps 2–4. The watchdog provides it in Task 2. `BudgetRecordWriter` owns step 1 (`_write_lock`) and step 5 (stats).
- `record_age_max_ms` = the largest (time of the end of the write that cleared dirty) − (first `mark_dirty` since the previous write). It is also updated while a write is outstanding (age at `drain_stats`).

- [ ] **Step 1: Write the failing tests** (`tests/test_d4_budget_writer.py`). Use a fake `write_once` that records calls and can sleep or raise.
  - `test_mark_dirty_never_blocks`: with `write_once` sleeping 0.5 s inside a write, 1 000 `mark_dirty()` calls finish in < 50 ms.
  - `test_writer_coalesces_and_respects_interval`: with `interval_s=0.2`, 100 `mark_dirty()` over 1 s → between 4 and 7 writes, `writes_coalesced > 0`.
  - `test_write_now_waits_for_a_write_started_after_the_call`: a write is in progress (sleep 0.3 s); `write_now()` returns only after a second write began after the call. Assert by call timestamps.
  - `test_writes_are_serialized_and_never_go_backwards`: 8 threads calling `write_now()` and `mark_dirty()` concurrently; `write_once` copies a shared sequence counter. The sequence of persisted values is non-decreasing, and no two `write_once` calls overlap.
  - `test_writer_retries_after_write_error`: `write_once` raises `OSError` 3 times, then succeeds. Then `writer_errors == 3`, first and last messages are kept, the record ends clean, and `mark_dirty` callers never see the exception.
  - `test_write_now_raises_the_error_of_its_write`: `write_once` raises `OSError` on the write that `write_now()` waits for, and `write_now()` raises it.
  - `test_dead_writer_falls_back_to_caller`: stop the thread, `write_now()` runs `write_once` in the calling thread, and `writer_dead == 1`.
  - `test_record_age_is_reported_while_a_write_is_stuck`: `write_once` blocks 2 s, then `drain_stats()["record_age_max_ms"] >= 1500` (scaled form of note T-D4.7 (iii)).
  - `test_stop_does_a_final_write`: `stop(final_write=True)` after `mark_dirty()` → one more write.
- [ ] **Step 2: Run them; expect ImportError (module missing).**
- [ ] **Step 3: Implement `budget_writer.py`.**
  - One `threading.Lock` `_write_lock`; a `threading.Condition` for dirty, requests and completed-write generation.
  - Daemon thread; bounded waits only (`Condition.wait(timeout)`); re-check liveness on every wake.
  - Catch `BaseException` from `write_once` in the thread: count it, keep dirty, retry after `interval_s`. Never let the thread die silently. If it does die, `is_alive()` is false and `write_now` falls back.
- [ ] **Step 4: Run Task 1 tests; all pass.** Ruff clean.
- [ ] **Step 5: Commit** `feat(paper1): D4 writer module - BudgetRecordWriter (write lock, interval 1.0 s, coalescing, failure and dead-writer handling)`.

### Task 2: The watchdog on the writer

**Files:**
- Modify: `src/paper1/nvidia_runtime.py`:
  - `BudgetWatchdog`: `__init__` around `:1045`; `persist` `:1601`; `_persist_unmeasured` `:1623`; `check_and_advance` `:1656`; `effective_timeout` `:1704`; `record_budget_overrun` `:1647`; clock rebind `:1218`; `drain_persist_timings` `:1614`;
  - `run-timings.json` writer near `:9046`; `RUN_TIMINGS_SCHEMA` `:2063`.
- Test: `tests/test_d4_watchdog_persist.py`, `tests/test_d4_crash_resume.py`.

**Interfaces:**
- Consumes: `BudgetRecordWriter` (Task 1).
- Produces:

```python
class BudgetWatchdog:
    def persist_now(self) -> dict[str, object]   # synchronous; returns the snapshot written
    def persist_soon(self) -> None               # deferred; no I/O
    def persist(self) -> dict[str, object]       # kept as an alias of persist_now() for every existing caller
    def close(self) -> None                      # final persist_now() and writer stop; idempotent
    def drain_persist_timings(self) -> tuple[list[tuple[int, int]], int]  # unchanged shape (v1 readers)
    def drain_writer_stats(self) -> dict[str, Any]
RUN_TIMINGS_SCHEMA = "paper1-nvidia-run-timings-v2"
```

- `run-timings.json` v2 `persist` block keeps v1 keys (`call_count`, `recorded_count`, `dropped_count`, `total_ns`, `max_ns`, `calls`) and adds:
  - `by_kind`: `{writer|now|now_in_caller: {count, total_ns, max_ns}}`;
  - `record_age_max_ms`, `writes_coalesced`, `writer_errors`, `writer_error_first`, `writer_error_last`, `writer_dead`.

- [ ] **Step 1: Write the failing tests:**
  - `test_dispatch_and_await_do_not_write` (`tests/test_d4_watchdog_persist.py`): patch `Path.write_text` and `os.replace` to count calls. 200 × `check_and_advance("dispatch")` and `("await")` on a watchdog in a tmp dir → **0 writes during the calls**, and at most `ceil(elapsed/1.0) + 1` writes by the writer.
  - `test_caps_still_enforced_in_memory`: a watchdog with `max_seconds` reached raises `BudgetExceededError` from `check_and_advance("dispatch")`, **and** the over-cap state is on disk before the raise (`persist_now` path).
  - `test_other_phases_write_synchronously`: `check_and_advance("stage_boundary")`, `record_budget_overrun`, `mark_unconfirmed_stop` + `persist()` each leave the file updated when the call returns.
  - `test_no_caller_holds_watchdog_lock_during_write`: wrap `os.replace` to assert `not wd._lock._is_owned()` (RLock). Exercise every synchronous caller listed in note §1.2 that lives in `BudgetWatchdog`.
  - `test_write_reloads_ledger_each_time`: an in-memory flag cleared after an external ledger write is restored by the next write. This is the S1–S2 mechanism in miniature.
  - `test_run_timings_v2_fields` (in `tests/test_nvidia_run_limits_evidence.py`, extend the existing test at its `:201`): schema v2, the v1 keys present, plus the new keys.
  - `tests/test_d4_crash_resume.py::test_kill9_resume_never_undercounts`:
    - a subprocess runs a watchdog with a slow `write_once` (0.3 s) and calls `check_and_advance("dispatch")` in a loop;
    - the parent records `time.monotonic()` just before `SIGKILL`;
    - a fresh `BudgetWatchdog` (same `time.monotonic` clock session) loads the file. Resumed `cumulative_elapsed_seconds` ≥ (kill stamp − subprocess start stamp) − 0.05, and ≤ that + (resume delay) + 1.5.
    - The file at kill has age ≤ 1.0 + 0.3 + 0.2 s.
    - A leftover `*.tmp.*` file is ignored.
  - `tests/test_d4_crash_resume.py::test_resume_refuses_on_clock_session_change`: unchanged behaviour (`ValueError`, "clock session changed").
- [ ] **Step 2: Run them; the first, fourth and v2 tests fail on today's code.**
- [ ] **Step 3: Implement.**
  - The watchdog creates a `BudgetRecordWriter(self._write_once)` and starts it.
  - `_write_once` follows note §3.2 steps 2–4:
    1. reload via `_load_persisted_elapsed_seconds(recover_uncheckpointed=False)`, no lock;
    2. `with self._lock:` merge `max` and copy `snapshot()`;
    3. temp file + `replace`, no watchdog lock.
  - `check_and_advance(phase)`: for `phase in {"dispatch", "await"}` → `persist_soon()`; else `persist_now()`. If a cap is crossed, `persist_now()` then raise. The state changes stay under `self._lock`; the `persist_now()` comes after the `with` block.
  - Do the same lock release before `persist_now()` in `effective_timeout`, `record_budget_overrun` and the clock rebind.
  - `persist()` = `persist_now()`.
  - Write timings feed both `_persist_timings` (v1) and `by_kind`.
  - `NvidiaRuntime` calls `drain_writer_stats()` where it drains persist timings, and writes v2.
- [ ] **Step 4: Run Task 2 tests plus `tests/test_nvidia_run_limits_evidence.py tests/test_nvidia_runtime.py -k "budget or watchdog or persist"`; all pass.**
- [ ] **Step 5: Commit** `feat(paper1): D4 watchdog - persist_soon for dispatch/await, persist_now elsewhere, no write under the watchdog lock; run-timings v2`.

### Task 3: The request path (R-D4.1, R-D4.2) and the regression tests

**Files:**
- Modify: `src/paper1/nvidia_runtime.py`: `_execute_single_request` (`:8460-8860`) and the dispatch loop (`:8880-8920`). Only what the tests show still blocks.
- Test: `tests/test_d4_send_path.py`.

**Interfaces:**
- Consumes: Task 2.
- Produces: `tests/d4_tracer.py` with `BlockingCallTracer`, a context manager. It wraps `builtins.open`, `os.open`, `os.replace`, `os.rename`, `pathlib.Path.write_text`, `Path.read_text`, `subprocess.Popen.__init__`, `time.sleep` and `socket.socket.connect`, and records `(thread_name, perf_counter_ns, call, held_locks)`. `held_locks` comes from an RLock `_is_owned()` check on the watchdog lock and on `state_lock`; the runtime test hook gives access to the latter.
- Test hook: `NvidiaRuntime._state_lock_for_tests`, set to the run's `state_lock` when the run starts. Read-only, for the tracer.

- [ ] **Step 1: Write the failing tests** (`tests/test_d4_send_path.py`, built on `tests.test_nvidia_v4_send_pacing._collect_three_runs` with `attempts=110`):
  - `test_slow_write_does_not_delay_sends` (note T-D4.1). Monkeypatch the write step (Task 2's temp-file write) to `time.sleep(0.100)` first. Then, for every run, `outcome["send_pacing"]["late_at_gate"] == 0` and `quantile_higher(lags_ms, 0.99) < 1.0`. The runs are at 4.3, 4.6 and 6.7 req/s; lags are computed as in the existing pacing test.
  - `test_no_blocking_call_between_handover_and_send` (note T-D4.2):
    - for each request, the tracer events between its `handover_ns` (`run-timings.json` gate rows) and its `client_send_ns`, on the dispatch thread and the request's worker and request threads, contain no wrapped call;
    - allowed: the gate's own `time.sleep` inside `wait_until_send_time` (filter by the call stack containing `wait_until_send_time`);
    - also, no wrapped call with the watchdog lock or `state_lock` held during O1–O3.
  - `test_outcomes_o2_o3_hold_no_lock_across_io`: a fake engine returns an HTTP error, missing usage, a short FIXED_LENGTH and a not-sent client timeout. Assert the run continues (COMPLETE) and the tracer finds no wrapped call under the locks.
  - `test_closed_loop_ceiling_independent_of_write` (note T-D4.5): closed loop k = 16 on the fake engine. Throughput with the write slowed to 100 ms is within 5 % of the throughput with no slowdown.
- [ ] **Step 2: Run them; the first two are red on the Task-2 code only if something blocking remains.** Record which calls the tracer reports, and also run the tests against `HEAD~` of Task 2 to show red before D4. Note the result in the commit message.
- [ ] **Step 3: Remove what the tracer reports.** Expected none after Task 2 for O1–O3; fix any that appear. Do not touch the abort paths beyond not holding the watchdog lock across their I/O.
- [ ] **Step 4: Run Task 3 tests plus `tests/test_nvidia_v4_send_pacing.py`; all pass.**
- [ ] **Step 5: Commit** `test(paper1): D4 send path - slowed write keeps sends on time, no blocking call between hand-over and send, closed loop independent of persist`.

### Task 4: O4 = (b)

**Files:**
- Modify:
  - `src/paper1/nvidia_runtime.py`: the client-timeout block (`:8684-8752`) and the early-return mapping (`:8358`, next to `CLIENT_TIMEOUT_UNCONFIRMED`);
  - `src/paper1/nvidia_campaign.py`: where a runtime result with status PARTIAL is recorded (near `:1800-1870`); `_after_local_failure` (`:1433`).
- Test: `tests/test_d4_o4_confirmed_timeout.py`.

**Interfaces:**
- Produces:
  - runtime result `{"status": "PARTIAL", "reason": "CLIENT_TIMEOUT_CONFIRMED_STOP", ...}` with a failure artifact;
  - `CLIENT_TIMEOUT_CONFIRMED_STOP` added to the ledger reason labels wherever L3 labels are listed. Grep `WARMUP_REQUEST_FAILED` for the list.

- [ ] **Step 1: Write the failing tests** (note T-D4.8 (b), T-D4.4):
  - `test_confirmed_client_timeout_ends_run_partial`:
    - a fake engine keeps one request past the client timeout; a quiescence probe returns True (in-process hooks);
    - the run ends PARTIAL with reason `CLIENT_TIMEOUT_CONFIRMED_STOP`;
    - the unconfirmed mark was durable (in `budget-usage.json`, with the stop id) before the cleanup step ran (record order with a spy);
    - no request was handed over after the timeout was detected.
  - `test_campaign_continues_after_confirmed_timeout_per_l4`: in the campaign runner, the L4 checks pass, the next run starts, the run's ledger entry is PARTIAL with that reason, and no rerun is scheduled (`attempts` has 1 entry).
  - `test_late_stop_owned_s1_s2_repeated` (note T-D4.4). Rebuild the three cases of `docs/evidence/f4-late-stop-owned-2026-11-27/README.md`: late `stop_owned` before the main thread's quarantine and persist; after everything; a direct `NvidiaRuntime.stop_owned` after the decision. In each, the stop id and the unconfirmed flags survive in `budget-usage.json` and the ledger, fresh-process resume refuses without a resolution record, and `resolve-unconfirmed-stop` succeeds bound to the stop id.
- [ ] **Step 2: Run them; the first two fail today** (the run continues COMPLETE).
- [ ] **Step 3: Implement.**
  - In the confirmed branch: mark, quarantine, `persist_now()`, then cleanup. Then set `abort_event` and `early_return_state["kind"] = "CLIENT_TIMEOUT_CONFIRMED_STOP"`.
  - Keep the stop flags as the cleanup confirmed them.
  - The I/O of this abort path must not run under the watchdog lock; it may run under `state_lock` (abort path, note §2.2).
  - Map the kind to the PARTIAL result and failure artifact. In the runner, record the run PARTIAL with that reason and call `_after_local_failure(run, "CLIENT_TIMEOUT_CONFIRMED_STOP")`. Do not add it to `RERUN_AUTOMATIC_REASONS`.
- [ ] **Step 4: Run Task 4 tests plus `tests/test_nvidia_unconfirmed_stop*.py tests/test_nvidia_run_limits*.py tests/test_lifecycle_server_stop.py`; all pass.**
- [ ] **Step 5: Commit** `feat(paper1): D4 Q4=(b) - a confirmed client timeout ends the run PARTIAL (CLIENT_TIMEOUT_CONFIRMED_STOP, class B), L4 continues, no rerun; S1-S2 repeated`.

### Task 5: Signals and the final flush

**Files:**
- Modify: `src/paper1/nvidia_runtime.py` and `src/paper1/nvidia_campaign.py`, only where the run and the command unwind. Find where `SignalTerminated` is handled and the ledger is written on the way out; add `watchdog.close()` in the `finally`.
- Test: `tests/test_d4_signals.py`.

- [ ] **Step 1: Write the failing tests** (note T-D4.6, E4):
  - `test_sigterm_during_writer_write`: a subprocess collect on the fake engine with the write slowed to 0.5 s. Send `SIGTERM` while a writer write is in progress (detect it via a marker file the slowed write creates). The process exits, the final `budget-usage.json` is newer than the marker, the stage's elapsed equals the run's elapsed within 1 s, and there is no deadlock (process exits within 30 s).
  - `test_sigterm_during_persist_now_wait`: the same, with `SIGTERM` while a `persist_now()` (a stage-boundary call) waits for the writer.
  - `test_signal_handler_never_writes`: install the handlers, and patch `os.replace` to record the thread and stack. Raise `SIGTERM`; no `os.replace` happens from inside the handler frame.
- [ ] **Step 2: Run them; record red or green.** The handler test may already be green; say so.
- [ ] **Step 3: Implement** `watchdog.close()` on every unwinding path of a run and of `collect`, `estimate` and `qualify`. Idempotent.
- [ ] **Step 4: Run Task 5 tests plus `tests/test_signal_controlled_stop.py`; all pass.**
- [ ] **Step 5: Commit** `feat(paper1): D4 signals - final flush on the unwinding path, never from a handler`.

### Task 6: Readers, report and docs

**Files:**
- Modify:
  - `docs/evidence/n7-persist-send-path-2026-11-28/n7_persist_on_send_path.py`: print `record_age_max_ms`; accept v1 and v2;
  - `analysis/preregistered/measurement_report_v4.py`: per run, `runs[run_id]["budget_record"] = {"run_timings_schema": ..., "record_age_max_ms": ...}`, read from `raw/<run_id>/run-timings.json`. Information only, not a check row;
  - `tests/t3_fake_vllm/t9_post_checks.py`: if it reads `run-timings.json`, accept both;
  - `docs/plans/2026-11-25-paper1-v4-run-limits-operator-addendum-plan.md`: one line in §11.6 (Vietnamese, as the file): `record_age_max_ms` above 30 000 ms in a run is a finding to report after the run, not a reason to stop.
- Test: `tests/test_d4_readers.py`.

- [ ] **Step 1: Write the failing tests:**
  - `test_report_shows_record_age_v2_and_none_for_v1`: build a rehearsal tree (`tests.v4_pilot_collect_fixtures.run_pilot_rehearsal`). The report has `budget_record.record_age_max_ms` as a number for every run with v2. Rewrite one run's file as v1: the value is `None`, and the report does not fail.
  - `test_n7_tool_reads_v1_and_v2`: call its row builder on a v1 and on a v2 `run-timings.json`.
- [ ] **Step 2: Run; fail.**
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run Task 6 tests plus `tests/test_measurement_report_v4*.py`; all pass.**
- [ ] **Step 5: Commit** `feat(paper1): D4 readers - report shows record_age_max_ms (v1 and v2), N7 tool, addendum line`.

### Task 7: D3, the reason order of the capacity qualification

**Files:**
- Modify:
  - `src/paper1/nvidia_capacity_cl.py`: `mu16_from_trace`; the raise at `:182`, "the running count never reaches k";
  - `src/paper1/nvidia_capacity_qualification.py`: `evaluate_replicate` (`:330-395`).
- Test: `tests/test_d3_capacity_reason_order.py`.

**Interfaces:**
- Produces:
  - `class NeverAtKError(ValueError)` in `nvidia_capacity_cl`, raised in place of the plain `ValueError` at the "never reaches k" line. Its message is unchanged.
  - `share_time_at_c(trace_events, c: int) -> float` in `nvidia_capacity_cl`: the share of the trace's span with running count ≥ c, using the same event replay as `mu16_from_trace`.
- Order in `evaluate_replicate`, after the unchanged evidence-integrity reasons (`REASON_NO_TRACE`, `REASON_EVIDENCE` stay first):
  1. completion ratio < `MIN_COMPLETION_RATIO` → `COMPLETION_RATIO_BELOW_099`, whether or not the trace replays. Still fill the trace fields when it does.
  2. `NeverAtKError`, or `d16 < qualification_completions` → `D16_BELOW_TARGET`, with `share_time_at_k` set (from `share_time_at_c(..., 16)` when `mu16_from_trace` raised).
  3. any other `ValueError` from the replay, or mu16 not positive → `TRACE_UNREPLAYABLE: <message>`.

- [ ] **Step 1: Write the failing tests:**
  - `test_ratio_first_even_when_trace_does_not_replay`: ratio 0.95 and a trace that raises "no completions between …" → `COMPLETION_RATIO_BELOW_099`. This is the T9-on-2j UNRESOLVED case, which today gives `TRACE_UNREPLAYABLE`.
  - `test_never_at_k_is_d16_below_target_with_share`: a trace with max running count 10, ratio 1.0 → `D16_BELOW_TARGET`, `share_time_at_k == 0.0`. This is the in-process forced-error case on T9-2j.
  - `test_unreplayable_trace_keeps_its_reason`: a trace with an event before its QUEUED, ratio 1.0 → `TRACE_UNREPLAYABLE: …`.
  - `test_evidence_errors_still_first`: unchanged.
  - Existing: `tests/test_nvidia_capacity_closed_loop.py` and the scenario-file unit tests stay green. If any asserts the old order, **stop and report**; do not edit its expected values (guardrail 6).
- [ ] **Step 2: Run; the first two fail.**
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run Task 7 tests plus `tests/test_nvidia_capacity_closed_loop.py tests/test_nvidia_capacity_qualification*.py tests/t3_fake_vllm/test_estimate_v4_chain_scenarios.py -k "not linux"`; all pass.**
- [ ] **Step 5: Commit** `fix(paper1): D3 capacity reason order - completion ratio first, never-at-k as D16_BELOW_TARGET with share, TRACE_UNREPLAYABLE only for an unreplayable trace`.

---

**After Task 7 (controller, not a task):**
- a separate review of `budget_writer.py` + Task 2, and of Task 4 (reviewer ruling);
- a whole-branch review;
- the affected-file suites;
- `graphify update .`.

Then **stop**: report to the researcher with red-before and green-after per T-D4.x. Release re-cut, full suite `--gate`, build and T9 each wait for the researcher's approval.
