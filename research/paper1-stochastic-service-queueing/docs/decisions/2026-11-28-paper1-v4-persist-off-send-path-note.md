# Paper 1, campaign v4: D4 — the budget record off the request path. Note for signing

Status: **DRAFT 2026-11-28, not signed.** Category B: it changes how the budget record is kept when the process dies.
Order: this draft → reviewer → the researcher's signature → code. No code has been written for it.

- Signer when signed: Nguyen Quang Tuan (quangtuanitmo18).
- The signed text is this file at the commit that records the signature.
- Ruling: reviewer, 2026-11-28 ("N7 / T9b / N4"): R2, D4 before pilot 2; image 2j is not used for pilot 2.
- Evidence:
  - `docs/evidence/n1-n2-client-ceiling-2026-11-28/`, `docs/evidence/n7-persist-send-path-2026-11-28/`, `docs/evidence/t9b-2j-2026-11-28/`.
- Line numbers: `src/paper1/nvidia_runtime.py` at commit `6fac00a`, unless another file is named. "Read" means inferred from reading the code, not run.

## 1. What `persist()` writes, who calls it, and what is on the path of a request

### 1.1 What it does (read)

**`BudgetWatchdog.persist()` (`:1601-1612`).** It times `_persist_unmeasured()` and records `(start_ns, duration_ns)` for `run-timings.json`.

**`_persist_unmeasured()` (`:1623-1634`), all under the watchdog `RLock` `self._lock` (`:1045`):**
1. Checks `manifest/budget-usage.json` is a regular file.
2. Reloads the persisted elapsed time: `_load_persisted_elapsed_seconds(recover_uncheckpointed=False)`, `:1278-1511`. This **reads `budget-usage.json` and the ledger** (`manifest/campaign-ledger.json`, parsed once per file version, `:1260`), and merges `phase_checks` by maximum.
3. Sets `cumulative_elapsed_seconds = max(memory, persisted)`.
4. Builds `snapshot()` (`:1558-1599`).
5. Writes `budget-usage.json.tmp.<thread id>` and renames it over `budget-usage.json`.

**What the record holds:**
- the campaign cumulative and this authorization's elapsed seconds and USD (budget-scope note B1–B3, `by_authorization`);
- `last_clock_reading` and `clock_session_id`;
- `phase_checks`;
- the stop flags: `stop_confirmed`, `engine_quiescence_confirmed`, `unsafe_unconfirmed_stop`, `unconfirmed_stop_reason`, `unconfirmed_stop_id`;
- `budget_overrun`.

**Cost.** On the Runpod `/workspace` (MooseFS fuse) one call takes median 48 ms, p99 99 ms, max 106 ms (T9b). On a container overlay it takes 0.19 ms.

### 1.2 Callers (read)

**Inside the watchdog, holding `self._lock` while persisting:**
- `:1218`: after binding a clock.
- `:1653`: `record_budget_overrun`.
- `:1668`: `check_and_advance`, on **every call**.
- `:1710`: `effective_timeout`, only when no budget is left.
- `:1812`: the cleanup quarantine in `run_with_timeout` on a timeout.
- `:1994`, `:2012`, `:2022`: the cancelled and error exits of `run_with_timeout`.

**Runtime and campaign:**
- `:6080` (stop-owned);
- `:7572`, `:7644`, `:7700` (warmup and startup, and their budget stops);
- `:8568`, `:8608` (request worker: interrupt and disconnect exits);
- `:8698`, `:8736`, `:8744` (request worker: a client timeout with the request still on the server);
- `nvidia_campaign.py:972, 1040, 1430, 1447, 1460, 1590, 1621` (run and stage transitions, the ledger's budget copy).

**`check_and_advance` callers:**
- `:5986` (startup);
- `:6158`, `:7030`, `:7644`, `:7700` (startup, warmup);
- `:8055`, `:8944` (stage boundary);
- **`:8499` (`"dispatch"`, every request)**;
- **`:8557` (`"await"`, every completion)**;
- `nvidia_campaign.py:1533, 1598, 1611` (stage boundary).

### 1.3 The path of one open-loop request today (read; measured in N7 and T9b)

| Step | Where | Lock held | File I/O |
|---|---|---|---|
| Pacing of the hand-over | dispatch loop `:8902` (`sync_clock`; `:8896` with a fake clock) | watchdog lock, briefly. **Waits while any thread is inside persist()** | none itself |
| Hand-over stamp | `:8912` | — | — |
| Worker enters | `_execute_single_request` `:8460`, `with state_lock` `:8469` (`state_lock`, `:8216`); `_verify_live_fingerprint` `:8474` (a no-op unless a `fingerprint_probe` hook is passed; the production commands pass `runtime_hooks.get("fingerprint_probe")`, to be confirmed by T-D4.2) | `state_lock`. **Completion handlers hold it during their own persist (`:8546-8558`)** | none itself |
| Budget check | `effective_timeout("request")` `:8498`; `check_and_advance("dispatch")` `:8499` | `state_lock` + watchdog lock | **persist(): read usage + ledger, write + rename** |
| Request start | `sync_clock` `:8530`; `run_with_timeout` `:1743`: `require_stop_confirmed` `:1756`, `effective_timeout` `:1757`, `sync_clock` `:1758`, request thread start | watchdog lock, briefly | none (unless budget exhausted) |
| Request thread | `_wrap_stage_callback` → dispatcher: prompt from memory (`_resolve_workload_prompt` `:6229`), `RequestSpec`, `SendGate` pop (`:7778`) | — | none found (prompt, spec and gate are in memory) |
| Send gate, then `urlopen` | backend `generate` → `stamp_send()` → transport | — | — |
| Poll while in flight | `run_with_timeout` loop `:1792`, every ≤ 5 ms | watchdog lock, briefly | none |
| Completion | `with state_lock` `:8546`: `sync_clock` `:8555`, `check_and_advance("await")` `:8557` | `state_lock` + watchdog lock | **persist()** |

**Result.**
- Each request does two persists: dispatch and await.
- Every hand-over waits behind any persist in progress, both in the dispatch loop (watchdog lock) and in the worker (`state_lock`, then the watchdog lock).
- Only the 250 ms lead (`SEND_LEAD_S`, `:4848`) absorbs this.
- The closed loop goes through the same `_execute_single_request`, so its throughput is bounded by persist: about 10.5 req/s on MooseFS.

## 2. Requirement

**R-D4.1.** On the request path of a measurement run's normal course, **no file-system I/O, and no lock that any thread can hold across file-system I/O**. This covers:
- between the hand-over stamp (`:8912`) and `urlopen`;
- in the dispatch loop's pacing (`:8886-8907`);
- for the closed loop, between a slot's completion and its next send.

"Lock" here means the watchdog lock, `state_lock` and any lock either of them waits on.

**R-D4.2.** The completion path of a request does no file-system I/O while holding `state_lock` or the watchdog lock.

**Scope (for the reviewer to confirm).** Paths taken **after `abort_event` is set** are out of scope for R-D4.1: interrupt, disconnect, client timeout with an unconfirmed stop, budget stop. The run is then PARTIAL and is never kept. They keep their synchronous writes, including the failure artifact under `state_lock` (`:8600`). They must still not hold the watchdog lock across I/O.

## 3. Design

### 3.1 Two kinds of persist

**Synchronous (`persist_now()`), unchanged meaning: the record is on disk when the call returns.** Used for:
- every stop mark: `mark_unconfirmed_stop` and the quarantine (`:1812`, `:8698`, `:8736`, `:8744`), `require_stop_confirmed` failures, stop-owned (`:6080`);
- `record_budget_overrun` (`:1653`) and any budget ceiling being crossed. `check_and_advance` and `effective_timeout` call `persist_now()` before they raise `BudgetExceededError`;
- phase and run transitions: startup, warmup, stage boundary (`check_and_advance` with any phase other than `"dispatch"` and `"await"`), the run's start and end, and every `nvidia_campaign.py` call;
- the clean end of a run and of the process, including the signal handlers' path, as a final flush.

**Deferred (`persist_soon()`), for the per-request accounting only.**
- `check_and_advance("dispatch")` and `check_and_advance("await")` update the clock and `phase_checks` in memory.
- They still enforce every cap **in memory**, exactly as now.
- They then mark the record dirty, with no I/O.

### 3.2 The writer

- One daemon thread per watchdog: `paper1-budget-writer`. It is started when the watchdog is created and stopped with a final `persist_now()`.
- It wakes when the record is dirty, at most once per **interval `PERSIST_INTERVAL_S = 1.0`**, and immediately when `persist_now()` is requested.
- **Each write:**
  1. read the persisted elapsed time (the read in §1.1 step 2) **outside the watchdog lock**;
  2. take the watchdog lock only to merge it (`max`) and copy `snapshot()`. Memory only, microseconds;
  3. release the lock;
  4. write the temporary file and rename it, holding only a separate **`_write_lock`**.
- **`_write_lock`** serializes all writes, both writer and `persist_now()`. It is never taken while the watchdog lock or `state_lock` is held.
  - A write takes its snapshot after acquiring `_write_lock`. So a later write always carries a snapshot at least as new as an earlier one; the file never goes backwards.
  - A sequence number in memory records which snapshot is on disk. It is not added to the file schema.
- **`persist_now()`** = request a write and wait until a write that started after the request has finished.
  - It never holds the watchdog lock while waiting.
  - The internal callers that hold `self._lock` today (`:1218`, `:1653`, `:1668`, `:1710`) are restructured: state changes under the lock; the call after the lock is released.

**Why 1.0 s:**
- **(a) Writes cannot fall behind.** At the measured MooseFS p99 of 99 ms, a 1 s interval keeps the writer under about 10 % busy. A write slower than the interval is coalesced, not queued.
- **(b) The worst staleness is a negligible share of any budget.** It is about interval + one write, about 1.1 s. The smallest signed cap is 7 200 s, so this is 0.015 %.
- **(c) Elapsed time does not depend on it at all** (§4).
- (d) A shorter interval buys nothing for the measurement and costs more writes on a shared filesystem.

### 3.3 What the request path does after D4 (target)

- Dispatch-loop pacing and every `sync_clock`: the watchdog lock, held only for memory work.
- `check_and_advance("dispatch")` / `("await")`: memory work and `persist_soon()`.
- No step between the hand-over and `urlopen` touches the filesystem, and none waits on a lock held across I/O.

## 4. What changes on a crash (kill -9, OOM, host stop)

**How stale the record can be.**
- `budget-usage.json` can be older than memory by at most the interval plus the duration of the write in progress: about 1.1 s at MooseFS p99.
- The run records the realised maximum age (§7).
- Today it is at most one request's distance.

**Elapsed time and cost are not under-counted (read):**
- **Resume in the same boot session.**
  - `_load_persisted_elapsed_seconds(recover_uncheckpointed=True)` (`:1486-1511`) adds `now − last_clock_reading` on the monotonic clock to the persisted total.
  - So every second since the last write counts, including the interval lost to the crash and the downtime until resume (an over-count, as today).
  - USD follows elapsed (`estimate_usd`, `:1522`), and recovered seconds are billed (run-limits L8.4, `_init_authorization_scope` `:1055-1107`).
- **Resume across a reboot or a new container** (`clock_session_id` changed). Unchanged: the watchdog **refuses** (`:1499-1503`, "failing closed because uncheckpointed elapsed time cannot be verified"). The N4 chain met this after the Mac slept. No under-count is possible on this path.
- **Lost on a crash: up to about 1 s of `phase_checks` increments.** These are diagnostic counters, merged by maximum.
  - Stop flags, overruns and transitions are synchronous, so they are never lost.

**Unchanged:**
- the signed caps (run-limits and continue rule, 2026-11-25; budget-scope B1–B5);
- their **enforcement in memory**: `check_and_advance` and `effective_timeout` compare the same in-memory values against the same caps on every request, as now.

## 5. What does not change

- **Unconfirmed-stop semantics U1–U7** (`docs/decisions/2026-11-21-paper1-v4-unconfirmed-stop-resolution-note.md`).
  - Every mark is a synchronous write.
  - The reload of the ledger in each persist is kept in both kinds of write. The S1–S2 reproduction (`docs/evidence/f4-late-stop-owned-2026-11-27/`) depends on it: a late in-memory clear is undone by the next persist.
- **The ledger:** its writes, its budget copy, its schema.
- **The launcher lock and its quarantine.**
- **The schema of `budget-usage.json`** (`BUDGET_USAGE_SCHEMA_V2`): no field is added or removed.
- **Every evidence file** (bundle, observations, traces, output-text sidecar), except the two diagnostic fields in §7.

## 6. Tests (red before, green after, where stated)

**T-D4.1 (regression, the N7 tool):**
- Setup: production `collect`, lead gate, fake engine. `_persist_unmeasured` slowed by **100 ms held inside the write**, as a slow disk does.
- Pass: at **6.7 req/s**, `late_at_gate == 0` and **dispatch lag p99 < 1 ms** in every run. Also at 4.3 and 4.6 req/s.
- **Red on today's code:** N7 measured 70 of 110 late and p99 869 ms at 61 ms.

**T-D4.2 (guard):**
- A file-system tracer (`open`/`os.replace`/`os.rename`/`Path.write_text` wrapped for the duration of a run) records which thread did I/O at what time.
- Fails if any write or read happens between a request's hand-over stamp and its send stamp, on the hand-over thread or the request's worker or request thread.
- Fails if any I/O is done while holding the watchdog lock or `state_lock` on the normal path.
- **Red today** (`:8499`).

**T-D4.3 (crash, resume):**
- Run a collect in a subprocess, `kill -9` it mid-run, resume in a fresh process with the same clock session.
- Pass:
  - resumed `cumulative_elapsed_seconds` is **≥ the true elapsed** time at the kill (from an independent monotonic stamp taken just before the kill), with no under-count;
  - the over-count stays within the downtime plus 1 s;
  - the file's age at the kill is ≤ `PERSIST_INTERVAL_S` + the slowed write duration.
- Also with the clock session changed: resume refuses as today.

**T-D4.4.** The S1–S2 late-`stop_owned` reproduction (both orders, plus the direct `stop_owned` call) repeated on the new code. Same outcome: the stop id and flags survive in `budget-usage.json` and the ledger; resume refuses without a record.

**T-D4.5 (closed loop).** The closed-loop throughput at k = 16 on the fake engine with persist slowed to 100 ms is within 5 % of the same run with persist at 0 ms. Today it is bound to about 1 / (2 × 100 ms) = 5 req/s.

**T-D4.6 (ordering).**
- Concurrent writer and `persist_now()` calls never leave an older snapshot on disk.
- `persist_now()` returns only after a write that started after the call.
- No deadlock with `state_lock` or the watchdog lock held by other threads (`threading` stress test, bounded time).

**Kept green:** the full suite under `--gate`, including the run-limits, budget-scope, unconfirmed-stop and send-pacing tests, and T3.

## 7. Evidence kept per run

**`run-timings.json` (diagnostic, schema `paper1-nvidia-run-timings-v1` → `-v2`):**
- persist durations as now, split by kind (`writer`, `now`);
- plus `record_age_max_ms`: the largest time the in-memory record was ahead of the file during the run;
- plus `writes_coalesced`.

The N7 tool prints these with the lag.

**L1 on the pilot-2 day.** L1 (operator addendum §11.6) stays in the run table as the on-the-day check. With D4, its acceptance on dispatch lag no longer depends on the disk. Its persist numbers remain as a description of the pod.

## 8. In the same cut, Category A (no signature needed): D3

The reason order of the capacity qualification's UNRESOLVED outcome:
1. `COMPLETION_RATIO_BELOW_099` first, whenever the completion ratio is below 0.99.
2. A run that never holds k = 16 is reported as `D16_BELOW_TARGET`, with the share of time at c = 16 in its details.
3. `TRACE_UNREPLAYABLE` only for a trace that cannot be replayed.

This was found in T9 on 2j. Nothing else enters this cut.

## 9. Open points for the reviewer

- **Q1. A stuck writer.** For example, the fuse mount hangs.
  - Proposal: if `record_age` exceeds **30 s** during a measurement run, the run stops fail-closed with reason `BUDGET_RECORD_STALE` (PARTIAL, not kept).
  - Alternative: record it only.
  - Recommendation: stop. The record is a safety record, and 30 s is about 30 intervals.
- **Q2. The abort-path scope of R-D4.1** (§2). Confirm.
- **Q3. Interval.** 1.0 s is proposed (§3.2).

## Signature

To sign, the researcher writes in chat:

> Ký D4 (Q1 = stop / record-only; Q2 = yes / no; interval = 1.0 s) — Nguyen Quang Tuan (quangtuanitmo18), <date>
