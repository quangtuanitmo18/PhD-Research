# F4 item 7: a stop_owned that finishes after its cleanup deadline (2026-11-27)

**Question.** Reviewer review of F1–F4, 2026-11-27.
- A stop of owned processes runs in a bounded helper thread. It can outlive its deadline and then write after the main thread has decided "unconfirmed stop".
- Does that clear the open unconfirmed stop on disk?
- After that, does `collect` resume without a resolution record, or does `resolve-unconfirmed-stop` refuse?

**Code.** `feature/paper1-v4-run-limits` at `cdb5ba7`, release `83dd821e`. No source change.

**Verdict: case A.**
- Resume is refused until a resolution record exists.
- After the documented `stop-owned` step, `resolve-unconfirmed-stop` succeeds and binds to the stop's own id.
- No change for image 2i. Condition D2 below is recorded for the DEV image.

## Correction to F4 item 7 (from reading the code)

F4 item 7 said that `NvidiaRuntime.stop_owned` (`nvidia_runtime.py:6061`, the write at `:6072`) is passed in as `stop_owned_fn`. That is true only for a backend that is **not** `NvidiaRuntime`.

1. `nvidia_campaign.py:1538-1542` sets `backend_stop_owned`, but only when the backend has a public `stop_owned_on_timeout`.
   - `NvidiaRuntime` keeps that flag private (`_stop_owned_on_timeout`, `:5593`).
   - So for `NvidiaRuntime`, `backend_stop_owned` is `None`.
2. The four call sites that pass it (`:1608`, `:1668`, `:1686`, `:1827`) are all inside `if not is_nv_runtime`.
3. In production, the watchdog-timeout path passes `_get_stop_owned_callback()` (`:8539`).
   - That callback calls `_stop_owned_on_watchdog_timeout` (`:5878`).
   - That function calls `stop_owned_campaign` and rewrites the launcher lock from a snapshot. It never writes `stop_confirmed`.
4. No module calls `NvidiaRuntime.stop_owned()`. The CLI `stop-owned` calls the function `stop_owned_campaign`, not the method.

The reproduction therefore drives the production path. It also includes a variant that calls `:6072` directly, after the decision.

## Method (S1, S2: scratchpad only, nothing of the reproduction committed)

**S1** runs the real `CampaignRunner` with the real `NvidiaRuntime` (request phase) on a v1 fixture campaign. Settings:
- authorization of 0.3 s;
- `cancel_grace_s` of 0.3 s;
- a dispatcher that sleeps 0.4 s. So the request worker has ended before the decision and is not registered as an unconfirmed worker. This is the reviewer's case: no worker left, the lock released late.

It uses two stubs:
- `_has_recorded_owned_processes` returns True, so the stop step runs.
- `stop_owned_campaign` waits on an event, then deletes the launcher lock (as the real function releases it) and returns `lock_released: True` with one stopped pid.

Variants:

| Variant | When the late stop_owned thread finishes |
|---|---|
| before | Right after the final `mark_unconfirmed_stop`, before the main thread quarantines the lock, persists and writes the ledger |
| after | After `resume_collection` has returned (all main-thread writes done) |
| direct6072 | As in "after"; then `rt.stop_owned()` is called in the same process. This is the `:6072` writer, run after the decision |

**S2** runs in a fresh process, on a copy of each final state, in this order:
1. `resume_collection` (collect);
2. `resolve_unconfirmed_stop` as found;
3. the real `stop_owned_campaign` (the `stop-owned` step);
4. `resolve_unconfirmed_stop` again;
5. `resume_collection` again.

For the resolve steps, the four checks are given valid preconditions:
- an empty GPU probe and an empty ports probe;
- an empty `proc_root`, since the Mac has no `/proc`.

## S1: final state on disk

Each cell is (`stop_confirmed`, `unsafe_unconfirmed_stop`, `unconfirmed_stop_id`, reason).
- `<id>` is the stop's id: the same value in every file of a variant, minted at the first `CLEANUP_IN_PROGRESS` mark.
- The ledger's `budget_usage` block equals `budget-usage.json`.
- The ledger state is `PARTIAL`, with `stop_reason` `BUDGET_CEILING_EXCEEDED`.

| Variant | launcher.lock.json | budget-usage.json | campaign-ledger.json |
|---|---|---|---|
| before | (False, True, no key, `CLEANUP_DEADLINE_EXCEEDED_AT_PHASE_REQUEST`) | (False, True, `<id>`, `CLEANUP_DEADLINE_EXCEEDED…`) | (False, True, `<id>`, `CLEANUP_DEADLINE_EXCEEDED…`) |
| after | (False, True, no key, **`CLEANUP_IN_PROGRESS_AT_PHASE_REQUEST`**) | (False, True, `<id>`, `CLEANUP_DEADLINE_EXCEEDED…`) | (False, True, `<id>`, `CLEANUP_DEADLINE_EXCEEDED…`) |
| direct6072 | **absent** | (False, True, `<id>`, `CLEANUP_DEADLINE_EXCEEDED…`) | (False, True, `<id>`, `CLEANUP_DEADLINE_EXCEEDED…`) |

**Observations:**
- **The unconfirmed stop and its id survive in `budget-usage.json` and in the ledger in all three variants.**
- **direct6072:**
  - `:6072` did set `watchdog.stop_confirmed = True` in memory (logged at `nvidia_runtime.py:6072`).
  - Its own `persist()` reloaded the ledger and re-quarantined the watchdog. The in-memory state after the call was again (False, True, `<id>`, `CLEANUP_DEADLINE_EXCEEDED…`).
  - So no confirmed state reached the disk. The launcher lock is gone, because the stub released it as the real function does.
- **after:** the late `_stop_owned_on_watchdog_timeout` rewrote the lock from the snapshot it took at the start of the stop step.
  - The lock therefore names the stop's earlier reason, `CLEANUP_IN_PROGRESS…`, not the final one.
  - It stays quarantined (`unsafe_unconfirmed_stop: True`).
  - The lock carries no stop id in any variant. Only `budget-usage.json` and the ledger do.

## S2: fresh process, from each final state

| Step | before | after | direct6072 |
|---|---|---|---|
| 1 resume, no record | refused: `UnconfirmedStopError … (CLEANUP_DEADLINE_EXCEEDED_AT_PHASE_REQUEST)` | same | same |
| 2 resolve as found | refused `LAUNCHER_LOCK_PRESENT` | refused `LAUNCHER_LOCK_PRESENT` | **rc 0** (lock already absent), `1.json`, bound to `<id>` |
| 3 stop-owned | rc ok, lock released (`ALREADY_DEAD`) | same | lock already absent (`NONE`) |
| 4 resolve | **rc 0**, `1.json`, bound to `<id>` | **rc 0**, `1.json`, bound to `<id>` | refused `ALREADY_RESOLVED` (correct: step 2 resolved it) |
| 5 resume | passes the unconfirmed-stop gate; then stops at `stage_boundary` on the fixture's 0.3 s budget (`BudgetExceededError`) | same | same |

**Notes on S2:**
- In step 5, `budget-usage.json` becomes confirmed with no id: `accept_unconfirmed_stop_resolution` (U7).
- The ledger keeps the flags and the id, as U4 says (append only).
- `LAUNCHER_LOCK_PRESENT` before `stop-owned` is the documented behaviour (operator addendum §6). It is not a stranding: `stop-owned` releases the lock and resolve then succeeds.
- **No variant produced `STOP_ID_MISSING`.**

## Not covered

- The real `stop_owned_campaign` was stubbed in S1. Real processes and real signals were not used.
- The window between the late thread's lock delete and its lock rewrite was not raced against the main thread's `_quarantine_lock_if_present`. The orders tested were "finished before the quarantine" and "finished after everything".
- A late stop together with a request worker that is still alive at the decision was not tested. That worker is registered as unconfirmed, which blocks the late confirmation by construction (`:6070`).

## Condition for the DEV image (D2)

1. A late `stop_owned` must not clear an open unconfirmed stop. This applies both to the method's write at `:6072-6076` and to the late lock rewrite of `_stop_owned_on_watchdog_timeout`.
2. It should instead record its late completion as evidence: the time, the report, and the stop id it belongs to.
3. The late lock rewrite should not restore a stale reason (`CLEANUP_IN_PROGRESS…`) over the final one.
