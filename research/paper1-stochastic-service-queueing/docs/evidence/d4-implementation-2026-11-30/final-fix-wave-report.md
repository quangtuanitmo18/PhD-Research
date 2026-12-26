# Final fix wave report (FIX_BASE 3170062)

Status: **DONE.** All 11 items done. Commits (local only, not pushed), branch `feature/paper1-v4-run-limits`:

- `be1a906` fix: items 2, 3, 4, 5, 10 (src/paper1/nvidia_runtime.py, src/paper1/nvidia_campaign.py + D4 tests)
- `15d7e9d` fix: item 6 (D3 share, docstrings, addendum line)
- `8d28d36` fix: items 1, 7, 8, 11 (N7 tool, report guard, test-only flake fixes, rental-1 pin filter)
- `d9e510d` docs: item 9 (evidence-shape record)

Paths are relative to `research/paper1-stochastic-service-queueing/`. Line numbers at `d9e510d`.
Test command prefix (all runs): `PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=$PWD/src:$PWD/tests:$PWD <main .venv>/bin/pytest -q -p no:cacheprovider --basetemp=/private/tmp/p1-pytest-<tag>`.

## Per item

### 1. N7 tool (verified by running)
- `docs/evidence/n7-persist-send-path-2026-11-28/n7_persist_on_send_path.py`: docstring rewritten (:1-22: `_write_record_file` slowed, D4 §3.2 step 4, off the watchdog lock; v2 `calls` are record writes; `_persist_unmeasured` no longer exists). `PATCH_TARGET = "_write_record_file"` (:36); `run()` (:87-107) patches it with `def slow(self, snap): time.sleep(delay_s); return real(self, snap)` (no lock), restored in `finally`. The bundle README (historical evidence) is not edited.
- Tests (`tests/test_d4_readers.py`): `test_n7_tool_patch_target_exists_and_is_off_the_lock`, `test_n7_tool_smoke_run_at_delay_zero` (run(0.0) with ATTEMPTS=4 on tmp, 3 rows, schema v2, rc 0, patch restored).
- Red: `2 failed, 2 passed` (AttributeError `PATCH_TARGET` / `BudgetWatchdog has no attribute '_persist_unmeasured'`). Green: `3 passed, 1 deselected` (-k n7).

### 2. Clear-order race (verified by running)
- `src/paper1/nvidia_campaign.py:1400-1451` `_clear_stop_flags_after_checks`: flags + prior_reason/prior_id read under `wd._lock` (memory only); ledger read OUTSIDE the lock (D4: no file I/O under the watchdog lock — I read the brief's "read ledger ... under wd._lock" as the memory read only); write cleared ledger → `wd.persist_now()` (:1443) → clear memory flags under `wd._lock` → `wd.persist_now()` (:1450) → `_clear_lock_quarantine_if_present()`.
- Test: `tests/test_d4_watchdog_persist.py::test_clear_after_checks_survives_a_writer_reload_of_the_old_ledger` — a writer-thread reload (patched `_load_persisted_elapsed_seconds` with an Event; its `_read_ledger_once_per_version` returns the pre-clear ledger) paused across the clear; asserts memory and budget-usage.json both end confirmed, ledger clearance names the stop id.
- Red: `1 failed` (`(True, False, False) == (False, True, True)`: memory re-set unsafe). Green: 1 passed, 5/5 + 3/3 repeats.

### 3. Interrupt-stack atomicity (verified by running)
- `src/paper1/nvidia_runtime.py`: the early `_refuse_if_interrupted()` at the top of `run_with_timeout` removed; `require_stop_confirmed`/`effective_timeout` stay first; refusal now `_refuse_if_interrupted_locked()` inside the same `with self._active_workers_lock:` as the append (:1964-1966); helper :2228-2235 (no lock of its own).
- Test: `tests/test_d4_interrupt_race.py::test_an_interrupt_between_the_checks_and_the_push_refuses_the_request` (interrupt injected inside `require_stop_confirmed` of the request call).
- Red: `([1], [])` — the request was sent. Green: passed (5/5 repeats).

### 4. Timeout-branch stack removal (verified by running)
- `src/paper1/nvidia_runtime.py:2158-2186`: the mark/register/quarantine (or confirmed clear) and `self.persist()` in `try`, `finally: self._remove_active_worker(entry)`.
- Test: `test_a_failed_persist_on_the_timeout_branch_still_takes_the_worker_off_the_stack` (persist raises after the final mark, worker still alive in a 1 s C sleep).
- Red: entry left on `_active_workers`. Green: passed (5/5).

### 5. Ruling 3 for Ctrl-C (verified by running)
- `src/paper1/nvidia_campaign.py:1299-1303`: `reason not in {"SIGNAL_TERMINATED", "INTERRUPTED_DURING_COLLECTION"}`, comment updated.
- Tests (`tests/test_d4_interrupt_race.py`): `test_a_keyboard_interrupted_run_gets_its_failure_artifact_even_when_a_partial_exists` (red: FileNotFoundError for failure-artifact.json; green after); `test_collect_keyboard_interrupt_with_the_worker_winning_leaves_the_interrupt_artifact` (production collect, `_thread.interrupt_main()` in run 2, main path slowed 0.4 s; ledger PARTIAL/INTERRUPTED_DURING_COLLECTION, artifact reason matches; this one passed before the fix too — the worker writes its own artifact on this path, so it is regression coverage); `test_an_interrupt_with_two_pool_requests_in_flight_cancels_both_and_records_every_observation` (closed loop c=2, 3 stack entries, both cancelled with SIGNAL_TERMINATED, artifact on disk when interrupt returns, observations 0-3 all present, stack empty, pending cleared; passed at first run — after items 3/4 were applied, so no red recorded for it).

### 6. D3 share detail (verified by running)
- `src/paper1/nvidia_capacity_qualification.py:393-397`: `if est is None:` → `with suppress(ValueError): entry["share_time_at_k"] = float(share_time_at_c(trace, 16))`, before the reason chain; reason order unchanged. Module docstring :18-26 states the order. `src/paper1/nvidia_capacity_cl.py:19-23` and :43-45 name `NeverAtKError` and the `sys.maxsize` replay of `share_time_at_c`.
- Addendum `docs/plans/2026-11-25-paper1-v4-run-limits-operator-addendum-plan.md:308`: "Sau D3, trường hợp T9-2j (tỷ lệ hoàn tất 0,95) có lý do `COMPLETION_RATIO_BELOW_099`; vẫn đọc `share_time_at_k` ở đó."
- Tests (`tests/test_d3_capacity_reason_order.py`): ratio-low + failing replay → share present (0.999); evidence errors beat failing replay, share kept; unreplayable trace → share None; exact `share_time_at_c` = 0.5 / 0.75 / 0.0 on a hand-built trace.
- Red: `2 failed, 7 passed` (`None == 0.999`). Green: `9 passed`.

### 7. Gate flake reduction (test-only; no red applicable)
- `tests/test_d4_budget_writer.py::test_writer_coalesces_and_respects_interval`: elapsed measured; `4 <= writes <= math.ceil(elapsed/0.2) + 1`.
- `tests/test_d4_send_path.py::test_closed_loop_ceiling_independent_of_write`: base, slowed, base, slowed (slowdown via `monkeypatch.context()`), medians compared, 5 % unchanged. Runtime of this test roughly doubles.

### 8. Report symlink guard (verified by running)
- `analysis/preregistered/measurement_report_v4.py:436-450` `_budget_record`: returns the None values when run-timings.json is a symlink or not a regular file.
- Test: `tests/test_d4_readers.py::test_budget_record_ignores_a_symlinked_or_non_regular_run_timings`. Red: 1 failed (symlink followed, 99.0). Green: passed.

### 9. Evidence-shape record (no code)
- `docs/decisions/2026-11-30-paper1-v4-d4-evidence-shape-record.md`: Category A, status "for the researcher's acknowledgement before the release re-cut". Lists aborted_at_gate (aborted results only), send_pacing in PARTIAL early returns, markers request_sent / aborted_at_gate / aborted_at_stop_check (aborted_at_interrupt: **not present in the code**, stated), interrupt labels, failure artifact next to a partial (SIGNAL_TERMINATED and INTERRUPTED_DURING_COLLECTION), v2 calls = record writes, confirmed_stop_id, CLIENT_TIMEOUT_CONFIRMED_STOP / LOCAL_RUN_PARTIAL_REASONS, D3 labels + share detail; findings (a)–(h).

### 10. aborted_at_gate only in aborted results (verified by running)
- `src/paper1/nvidia_runtime.py:9334-9351` `_send_pacing_block(*, aborted)`; early return `aborted=True` (:9359), final result `aborted=False` (:9400). A non-zero count is still emitted on a final result (read: unreachable; never drop a count).
- New D4 test `tests/test_d4_o4_confirmed_timeout.py::test_complete_bundles_keep_the_pre_d4_send_pacing_block` (pre-D4 7-key set confirmed from `git show 240bc13`). Red: key set included aborted_at_gate. Green: `15 passed` (whole file). No existing test needed a change.

### 11. Rental-1 report pin (verified by running)
- `tests/test_nvidia_capacity_closed_loop.py:911-915`: `budget_record` added to the strip filter next to `send_to_queued`, with the required comment. Only change to a pre-existing test.
- Red: the HEAD copy of the test fails (`1 failed`). Green: `1 passed`.

## Verification (verified by running, at the working tree that became be1a906..8d28d36; the only later edit was the ruff import-order fix in nvidia_capacity_qualification.py)

One pytest run, `-v`, 18 min 38 s: **246 passed, 0 failed, 0 skipped, 0 xfailed.** Per file:
- tests/test_d4_budget_writer.py 20, test_d4_crash_resume.py 2, test_d4_interrupt_race.py 14, test_d4_o4_confirmed_timeout.py 15, test_d4_readers.py 5, test_d4_send_path.py 6, test_d4_signals.py 4, test_d4_watchdog_persist.py 13
- tests/test_d3_capacity_reason_order.py 9
- tests/test_signal_controlled_stop.py 5
- tests/test_nvidia_capacity_closed_loop.py 40 (rental-1 pin ran, not skipped)
- tests/test_nvidia_runtime.py 25
- tests/test_unconfirmed_stop_resolution.py 16, test_budget_scope.py 7, test_continue_after_local_failure.py 24
- tests/test_nvidia_v4_send_pacing.py 11, test_nvidia_v4_pilot_collect_e2e.py 26
- tests/analysis/test_v4_send_queued_gap.py 4

`tests/test_signal_controlled_stop.py::test_collect_marks_the_run_in_progress_partial_with_signal_terminated` ×10: **10 passed, 0 failed.**

ruff check on all 14 changed .py files: All checks passed. `git diff --check`: clean. `graphify update .`: code graph updated (graphify-out left uncommitted, as before).

N7 smoke: `PYTHONPATH=src:.:tests <venv>/python docs/evidence/n7-persist-send-path-2026-11-28/n7_persist_on_send_path.py --root /private/tmp/p1-n7-smoke 0` (no prompt text printed):

| run | rc | req | rate | schema | record_age_max_ms | writes/req | persist ms med/p99 | late_at_gate | min slack ms | lag ms med/p99/max | overlap share |
|---|---|---|---|---|---|---|---|---|---|---|---|
| RHO040 seed11 | 0 | 110 | 4.61 | v2 | 1004.36 | 0.22 | 0.77 / 2.44 | 0 | 225.38 | 0.002 / 0.235 / 2.815 | 0.009 |
| RHO040 seed47 | 0 | 110 | 4.27 | v2 | 1006.08 | 0.24 | 1.93 / 2.91 | 0 | 245.17 | 0.004 / 0.057 / 0.073 | 0.009 |
| RHO075 seed11 | 0 | 110 | 6.73 | v2 | 999.14 | 0.15 | 2.24 / 2.77 | 0 | 244.89 | 0.004 / 0.023 / 0.758 | 0.0 |

(run ids `nvidia-campaign-v4-pilot-main7b-OPEN-DEV-<rho>-NATURAL_EOS-<seed>`.)

## Not verified / concerns

- Expected PREFLIGHT_RELEASE_DIGEST_MISMATCH (estimate scenario setup, src changed vs the frozen release): **not observed in this test set** (no listed test exercises that setup); not run separately, not fixed. Still expected until the release re-cut.
- Item 2: the ledger is read outside the watchdog lock (D4 rule), not "under wd._lock" literally.
- Item 3: a pending interrupt with an unconfirmed stop now raises `require_stop_confirmed`'s error first (the brief's ordering); both refuse.
- Item 5 collect-level and 2-pool tests were green before the item-5 change (regression coverage; red only for the unit-level partial case).
- Final review's M2 `aborted_at_interrupt` and M3 (pacing wait watches the pending interrupt) were not in the 11 items; not implemented; the record states the marker is absent.
- Untouched as instructed: TraceTailStop / next_idx_lock, cancel_grace_s / production deadlines, releases, configs.
- Not pushed. Full suite not run (gate rule: only at T8 / before image build).
