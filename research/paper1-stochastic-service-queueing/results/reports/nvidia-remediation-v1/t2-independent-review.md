# Task T2 Independent Review Record

- **Task:** `T2 — Thực thi budget, ownership và dừng an toàn` (`R02`, `R03`, `R16`)
- **Plan Reference:** `docs/plans/2026-10-16-paper1-nvidia-review-remediation-plan.md` (lines 124–138)
- **Reviewer Role:** `Task T2 Independent Reviewer` (`research` subagent, read-only)
- **Reviewer Conversation ID:** `d9c9be77-8f8c-46d8-b3ef-243fd40715a1`
- **Reviewer Transcript URI:** `file:///Users/quangtuan/.gemini/antigravity/brain/d9c9be77-8f8c-46d8-b3ef-243fd40715a1/.system_generated/logs/transcript.jsonl`
- **Final Verdict:** **Approved (Round 5)**

---

## Round 1 Findings & Remediation Summary

During the Round 1 adversarial audit, `Task T2 Independent Reviewer` (`d9c9be77-8f8c-46d8-b3ef-243fd40715a1`) identified 1 Critical (`C1`), 3 Important (`I1`, `I2`, `I3`), and 2 Minor (`M1`, `M2`) issues, all of which were fixed and regression-tested before Round 2 sign-off:

1. **C1 — Process-group liveness check on macOS/BSD (`ps -g`) and non-leader `pgid` signaling (`src/paper1/nvidia_runtime.py`):**
   - *Finding:* `is_process_group_alive(pid, pgid)` invoked `["ps", "-o", "state=", "-g", str(pgid)]` after leader `pid` exited; on macOS/BSD `ps`, `-g` is an invalid flag (`returncode == 1`), causing `is_process_group_alive` to return `False` even when a grandchild in `pgid` was still alive after `os.killpg(pgid, 0)` succeeded. Additionally, `stop_owned_campaign` set `use_pg = t_pgid > 0 and t_pgid != os.getpgid(os.getpid())` without requiring `t_pgid == t_pid`.
   - *Fix:* Replaced `ps -g` with POSIX-portable group member inspection and restricted `use_pg` to `t_pgid > 0 and t_pgid == t_pid and t_pgid != os.getpgid(os.getpid())`.
2. **I1 — `CampaignRunner.release_lock()` and `owned-processes.json` status (`src/paper1/nvidia_campaign.py`, `src/paper1/nvidia_runtime.py`):**
   - *Finding:* `CampaignRunner.release_lock()` unlinked `launcher.lock.json` without updating `manifest/owned-processes.json` from `"ACTIVE"` to `"STOPPED"`, causing a subsequent `paper1ctl stop-owned` to raise `OwnershipError`.
   - *Fix:* `CampaignRunner.release_lock()` now marks `manifest/owned-processes.json` `"status": "STOPPED"` after verifying no owned child process group is alive; `stop_owned_campaign` also validates and stops/confirms dead any entries in an `"ACTIVE"` `owned-processes.json` when `launcher.lock.json` is absent.
3. **I2 — Final billing quantum boundary in `BudgetWatchdog.check_and_advance` (`src/paper1/nvidia_runtime.py`):**
   - *Finding:* Checking `self.cumulative_estimated_usd >= self.max_usd - 1e-9` raised `BudgetExceededError` immediately upon entering the final paid billing quantum because `billed_seconds` uses `math.ceil` to the end of the quantum.
   - *Fix:* Changed the condition to `self.cumulative_estimated_usd > self.max_usd + 1e-9 or self.cumulative_elapsed_seconds >= self.max_affordable_seconds() - 1e-9` and added an explicit `60s`-quantum boundary test in `tests/test_nvidia_runtime.py`.
4. **I3 — Fail-closed cross-check between `budget-usage.json` and `campaign-ledger.json` (`src/paper1/nvidia_runtime.py`, `tests/test_nvidia_runtime.py`):**
   - *Finding:* `BudgetWatchdog.persist()` only called `_load_persisted_elapsed_seconds()` when `self.usage_path.exists()` was true, and `_load_persisted_elapsed_seconds()` only rejected a missing `budget-usage.json` when `ledger_elapsed > 0.0`.
   - *Fix:* `persist()` now unconditionally calls `persisted = self._load_persisted_elapsed_seconds()` and clamps `self.cumulative_elapsed_seconds = max(self.cumulative_elapsed_seconds, persisted)`. `_load_persisted_elapsed_seconds()` fails closed whenever `campaign-ledger.json` has `budget_usage` or any non-`PLANNED_NOT_STARTED` run (or active/terminal campaign state) while `budget-usage.json` is missing, or if `budget_usage` was stripped from `campaign-ledger.json` after runs started.
5. **M1 & M2 — Cost parameter clamping across manifest/authorization/watchdog and disconnect handling (`src/paper1/nvidia_runtime.py`, `src/paper1/nvidia_campaign.py`):**
   - *Fix:* Clamped `hourly_rate_usd`, `billing_quantum_seconds`, and `storage_reserve_usd` using `max(...)` across manifest, authorization, and `backend.watchdog`; re-verified `storage_reserve_usd < max_usd`; propagated `clock` in `CampaignRunner.__init__`; and synced/persisted the watchdog on exception across `restart_server`, `run_warmup`, `drain_queue`, and `(ConnectionError, EOFError, BrokenPipeError)` in `CampaignRunner.resume_collection`.

---

## Round 2 External Audit Findings (5 P1 Blockers + Seatbelt Sandbox) & Remediation

Following external review of Round 2, 5 P1 blockers and macOS Seatbelt sandbox compatibility were remediated and covered by 5 dedicated regression tests in `tests/test_nvidia_runtime.py`:

1. **[P1 #1] Watchdog Preemption of Hanging Operations (`src/paper1/nvidia_runtime.py`, `src/paper1/nvidia_campaign.py`):**
   - *Finding:* Callbacks (`restart_server`, `run_warmup`, `drain_queue`, request dispatch) were invoked synchronously and only checked after returning (`0.1s` budget vs `0.35s` blocking callback took `0.36s`).
   - *Fix:* Added `BudgetWatchdog.run_with_timeout(phase, fn, *, nominal_timeout_s=None, check_phase=None)` which runs `fn(timeout_s)` on a daemon worker thread and polls with a `threading.Event` against both `self.sync_clock()` and real elapsed time, crediting elapsed time, persisting `budget-usage.json`, and raising `BudgetExceededError` immediately upon hitting `timeout_s` or remaining campaign time/USD ceilings (`0.10s` budget preempts a `0.35s` blocking callback in `~0.101s`). Wired into `restart_server`, `run_warmup`, `drain_queue`, `execute_run`, and `CampaignRunner.resume_collection`.
   - *Regression Test:* `test_p1_watchdog_preempts_blocking_callbacks_across_all_phases`.
2. **[P1 #2] Crash/Restart Uncheckpointed Elapsed Time Recovery (`src/paper1/nvidia_runtime.py`):**
   - *Finding:* On crash/restart, `BudgetWatchdog` initialized `_last_clock = clock()` at the restart timestamp and only loaded checkpointed `cumulative_elapsed_seconds`, losing time elapsed since the last checkpoint (`10s` checkpoint + `120s` uncheckpointed gap reported `10s` elapsed, `90s` remaining).
   - *Fix:* Persisted `clock_session_id` (Linux `/proc/stat` `btime`, Darwin `sysctl(CTL_KERN, KERN_BOOTTIME)`, or custom clock `session_id`) and `last_clock_reading` in `manifest/budget-usage.json` and `manifest/campaign-ledger.json`. On initialization and `bind_clock()` (`recover_uncheckpointed=True`), `_load_persisted_elapsed_seconds` verifies `persisted_session == self._clock_session_id` (failing closed if the clock session changed/rebooted) and `self._last_clock + 1e-6 >= persisted_clock` (failing closed on rollback), and adds `uncheckpointed_delta = max(0.0, self._last_clock - persisted_clock)` to `base_elapsed`.
   - *Regression Test:* `test_p1_watchdog_recovers_uncheckpointed_elapsed_time_after_crash_restart`.
3. **[P1 #3] Atomic Single-Instance Lock & Stale-Lock CAS Recovery (`src/paper1/nvidia_runtime.py`, `src/paper1/nvidia_campaign.py`):**
   - *Finding:* Non-atomic `exists()` + `write_text()` allowed interleaved or concurrent launchers to overwrite each other's `launcher.lock.json`.
   - *Fix:* Added `acquire_launcher_lock_atomic` using `os.open(lock_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)` (`_write_exclusive_json`) and an exclusive stale-lock CAS claim file (`manifest/.launcher.lock.json.claim`) that verifies `lock_path.read_bytes() == snapshot_bytes` before unlinking and recreating a confirmed-stale lock.
   - *Regression Test:* `test_p1_atomic_single_instance_lock_contention_and_interleaved_stale_recovery`.
4. **[P1 #4] Dead Leader Requires Verified Ownership of Surviving Process Group Members (`src/paper1/nvidia_runtime.py`):**
   - *Finding:* When `is_process_alive(pid)` was `False`, `_verify_live_process_matches_record` accepted the process group solely because `recorded_pgid == recorded_pid`, without proving ownership of surviving group members.
   - *Fix:* `spawn_owned_process` stamps `PAPER1_CAMPAIGN_ID` and `PAPER1_OWNERSHIP_TOKEN` into child environments, and `_verify_live_process_matches_record` snapshots `(member_pid, start_identity)` while the leader is verified alive. When `is_process_alive(pid)` is `False`, `_verify_live_process_matches_record` requires `expected_pgid == pid`, enumerates `live_members = get_process_group_members(expected_pgid)`, requires `verified_members_count > 0`, and verifies that every surviving `m_pid` matches either a previously verified `(m_pid, start_identity)` snapshot or carries matching `PAPER1_CAMPAIGN_ID` and `PAPER1_OWNERSHIP_TOKEN` in `get_process_environ(m_pid)`.
   - *Regression Test:* `test_p1_dead_leader_requires_verified_group_member_ownership_and_preserves_grandchild_kill`.
5. **[P1 #5] Race Synchronization Between `stop_owned_campaign` and `spawn_owned_process` (`src/paper1/nvidia_runtime.py`):**
   - *Finding:* `stop_owned_campaign` took a one-time snapshot and stopped the launcher last, allowing a child spawned mid-stop to survive after `launcher.lock.json` was removed and `owned-processes.json` was marked `"STOPPED"`.
   - *Fix:* Coordinated `spawn_owned_process` and `stop_owned_campaign` via `fcntl.flock` on `manifest/.ownership.flock` and a `manifest/stop-in-progress.json` fence (`"status": "STOPPING"`). Ordered launcher PID before children, added multi-pass re-reads of `launcher.lock.json` and `owned-processes.json`, and enforced a final quiescence check under `.ownership.flock` before unlinking `launcher.lock.json` and writing `"status": "STOPPED"`.
   - *Regression Test:* `test_p1_stop_owned_blocks_concurrent_spawn_and_catches_late_registered_child`.
6. **macOS Seatbelt Sandbox Compatibility (`src/paper1/nvidia_runtime.py`):**
   - *Fix:* Added Darwin `libSystem.B.dylib` (`proc_pidinfo(PROC_PIDTBSDINFO)`, `proc_listpids(PROC_PGRP_ONLY)`, `sysctl(CTL_KERN, KERN_PROCARGS2)`, `sysctl(CTL_KERN, KERN_PROC, KERN_PROC_PID)`, `sysctl(CTL_KERN, KERN_BOOTTIME)`) alongside Linux `/proc` inspection so process liveness, zombie detection, group member enumeration, kernel environment inspection, and start-time fingerprinting work inside Seatbelt sandboxes where `/bin/ps` is blocked.

---

## Round 3 Verdict (`d9c9be77-8f8c-46d8-b3ef-243fd40715a1`)

- **Critical:** None.
- **Important:** None.
- **Minor:** Aligned `_load_persisted_elapsed_seconds` clock rollback tolerance to `1e-6` (`src/paper1/nvidia_runtime.py:771`) to match `round(self._last_clock, 6)` serialization.
- **Assessment:** **Approved**

---

## Round 4 Remediation (External Audit P1: Timeout Cancellation & Unconfirmed-Stop Quarantine)

1. **Real Cancellation Path (`src/paper1/nvidia_runtime.py`, `src/paper1/nvidia_campaign.py`):**
   - *Finding:* `BudgetWatchdog.run_with_timeout()` previously ran `fn(timeout_s)` in a daemon thread and raised `BudgetExceededError` in the caller thread upon timeout without cancelling or confirming that the worker/engine had stopped, allowing post-wait side effects to execute after timeout.
   - *Fix:* Bound `WatchdogCancellationToken` to the worker thread via `_WATCHDOG_TLS.current_token`, executed cooperative/transport cancellation (`token.trigger_cancel()`, `fn.cancel()`, `cancel_fn()`, and `_engine_abort_callbacks`) and owned campaign process termination via `stop_owned_fn` (`NvidiaRuntime._stop_owned_on_watchdog_timeout`), and verified worker termination and server/engine quiescence (`confirm_stopped_fn` / `token.verify_engine_quiescence()`).
2. **Unsafe State Quarantine When Stop Is Not Confirmed (`src/paper1/nvidia_runtime.py`, `src/paper1/nvidia_campaign.py`):**
   - *Fix:* When a worker thread remains alive after cancellation or an in-flight server request is not confirmed stopped/quiescent, `mark_unconfirmed_stop()` sets `stop_confirmed = False`, `engine_quiescence_confirmed = False` (when applicable), and `unsafe_unconfirmed_stop = True`, retaining `manifest/launcher.lock.json` and blocking `resume_collection()` and `acquire_lock()` with `UnconfirmedStopError`.

---

## Round 5 Remediation (External Audit: 2 P1 Fixes in Cancellation/Cleanup + Design Constraint)

1. **[P1 #1] Bounded Cleanup & Pre-Cleanup Quarantine Persistence (`src/paper1/nvidia_runtime.py:160-194, 971-1015, 1499-1682`):**
   - *Finding:* `token.trigger_cancel()`, `cancel_fn()`, `stop_owned_fn()`, and `confirm_stopped_fn()` were invoked synchronously without a shared cleanup deadline (`0.03s` budget + `0.01s` grace + `0.20s` `cancel_fn` took `~0.237s`), and `unsafe_unconfirmed_stop` was only persisted after cleanup returned.
   - *Fix:*
     - `BudgetWatchdog.run_with_timeout` immediately persists `unsafe_unconfirmed_stop = True`, `stop_confirmed = False` to both `manifest/budget-usage.json` and `manifest/launcher.lock.json` (if present, via `_quarantine_lock_if_present()`) **before** starting any cleanup callback.
     - All cleanup steps (`token.trigger_cancel`, `fn.cancel`, `cancel_fn`, worker wait/join, `stop_owned_fn`, and `confirm_stopped_fn` / `token.verify_engine_quiescence`) are bounded by a single shared `cleanup_deadline = time.monotonic() + grace_s` via `_run_bounded_cleanup_step`.
     - If any cleanup step exceeds `cleanup_deadline` or fails to confirm both worker termination and engine quiescence, `run_with_timeout` stops waiting immediately, retains `launcher.lock.json` in quarantined state, and blocks `resume_collection()`.
   - *Regression Test:* `test_p1_hanging_cancel_stop_and_probe_callbacks_are_bounded_and_quarantine_before_cleanup` (`tests/test_nvidia_runtime.py:1653-1771`).
2. **[P1 #2] Single Callback Invocation Without Fallback Retry on `ValueError`/`TypeError` (`src/paper1/nvidia_runtime.py:349-410`):**
   - *Finding:* `_call_with_optional_cancel_token()` wrapped both `inspect.signature(fn)` and `fn(...)` inside `try ... except (TypeError, ValueError)`, causing callbacks that performed a side effect and then raised `ValueError` or `TypeError` to be invoked a second time via fallback `fn(timeout_s)`.
   - *Fix:* Extracted `_inspect_cancel_token_param(fn, prefix_arg_count=...)` which catches `(TypeError, ValueError)` **only** around `inspect.signature(fn)`. Both `_call_with_optional_cancel_token` and `_wrap_stage_callback` invoke the callback strictly once outside any `try/except (TypeError, ValueError)` block and propagate callback errors directly.
   - *Regression Test:* `test_p1_cancel_token_helper_never_reinvokes_callback_on_value_or_type_error` (`tests/test_nvidia_runtime.py:1774-1860`).
3. **Design Constraint on `PyThreadState_SetAsyncExc` and Process-Wide `time.sleep`:**
   - Removed process-wide `time.sleep` monkeypatching (`_watchdog_aware_sleep`, `_ensure_watchdog_sleep_hook_installed`) from `src/paper1/nvidia_runtime.py`.
   - Best-effort `_inject_async_cancellation` (`PyThreadState_SetAsyncExc`) is never treated as a verified confirmed stop (`has_verified_cancel_path` requires `token.cooperative_used or has_fn_cancel or has_cancel_fn or owned_server_killed`).

## Round 5 Verdict (`d9c9be77-8f8c-46d8-b3ef-243fd40715a1`)

- **Critical:** None.
- **Important:** None.
- **Minor:** Gated pre-wait `_inject_async_cancellation(worker)` on `and not has_fn_cancel and not has_cancel_fn` (`src/paper1/nvidia_runtime.py:1575`) so async injection never races an explicit `fn.cancel` / `cancel_fn` callback before `done.wait`.
- **Assessment:** **Approved**

