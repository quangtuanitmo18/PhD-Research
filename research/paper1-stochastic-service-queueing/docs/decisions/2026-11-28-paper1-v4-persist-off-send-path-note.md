# Paper 1, campaign v4: D4 — the budget record off the request path. Note for signing

Status: **SIGNED 2026-11-29.** The researcher signed in chat ("Ký D4", Nguyen Quang Tuan (quangtuanitmo18), 2026-11-29). That answers the reviewer's approval of revision 2 + X1 on 2026-11-28, with its rulings: Q1 = record-only; Q2 = yes, scope by outcome; interval = 1.0 s; Q4 = (b). Signer: Nguyen Quang Tuan (quangtuanitmo18). Category B: it changes how the budget record is kept when the process dies. The signed text is this file at the commit that records the signature; any later change is an appended amendment.
Order: draft → reviewer → the researcher's signature → code. No code has been written for it.

- Signer when signed: Nguyen Quang Tuan (quangtuanitmo18).
- The signed text is this file at the commit that records the signature.
- Ruling: reviewer, 2026-11-28 ("N7 / T9b / N4"): R2, D4 before pilot 2; image 2j is not used for pilot 2.
- **Revision 2** answers the review of revision 1 (`6a6f82b`):
  - E1–E8;
  - Q1 = record-only, Q2 = yes with E3, Q3 = 1.0 s;
  - one new point, **Q4** (§2.3).
- Evidence:
  - `docs/evidence/n1-n2-client-ceiling-2026-11-28/`, `docs/evidence/n7-persist-send-path-2026-11-28/`, `docs/evidence/t9b-2j-2026-11-28/`.
- Line numbers: `src/paper1/nvidia_runtime.py` at commit `6fac00a`, unless another file is named. "Read" means inferred from reading the code, not run.

## 1. What `persist()` writes, who calls it, and what is on the path of a request

### 1.1 What it does (read)

**`BudgetWatchdog.persist()` (`:1601-1612`).** It times `_persist_unmeasured()` and records `(start_ns, duration_ns)` for `run-timings.json`.

**`_persist_unmeasured()` (`:1623-1634`), all under the watchdog `RLock` `self._lock` (`:1045`):**
1. Checks `manifest/budget-usage.json` is a regular file.
2. Reloads the persisted elapsed time: `_load_persisted_elapsed_seconds(recover_uncheckpointed=False)`, `:1278-1511`. This **reads `budget-usage.json` and the ledger** (parsed once per file version, `:1260`), and merges `phase_checks` by maximum.
3. Sets `cumulative_elapsed_seconds = max(memory, persisted)`.
4. Builds `snapshot()` (`:1558-1599`).
5. Writes `budget-usage.json.tmp.<thread id>` and renames it over `budget-usage.json`.

**What the record holds:**
- campaign cumulative, and this authorization's elapsed seconds and USD (budget-scope B1–B3, `by_authorization`);
- `last_clock_reading` and `clock_session_id`;
- `phase_checks`;
- the stop flags and `unconfirmed_stop_id`;
- `budget_overrun`.

**Cost.** On Runpod `/workspace` (MooseFS fuse): median 48 ms, p99 99 ms, max 106 ms (T9b). On a container overlay: 0.19 ms.

### 1.2 Callers (read)

**Inside the watchdog, holding `self._lock` while persisting:**
- `:1218` (clock rebind);
- `:1653` (`record_budget_overrun`);
- `:1668` (`check_and_advance`, every call);
- `:1710` (`effective_timeout`, only with no budget left);
- `:1812` (cleanup quarantine on a timeout in `run_with_timeout`);
- `:1994`, `:2012`, `:2022` (cancelled and error exits of `run_with_timeout`).

**Runtime and campaign:**
- `:6080` (stop-owned);
- `:7572`, `:7644`, `:7700` (warmup and startup, and their budget stops);
- `:8568`, `:8608` (request worker: interrupt, disconnect);
- `:8698`, `:8736`, `:8744` (request worker: client timeout with the request on the server);
- `nvidia_campaign.py:972, 1040, 1430, 1447, 1460, 1590, 1621` (run and stage transitions, the ledger's budget copy).

**`check_and_advance` callers:**
- `:5986`, `:6158`, `:7030`, `:7644`, `:7700` (startup, warmup);
- `:8055`, `:8944` (stage boundary);
- **`:8499` (`"dispatch"`, every request)**;
- **`:8557` (`"await"`, every completion)**;
- `nvidia_campaign.py:1533, 1598, 1611` (stage boundary).

### 1.3 The path of one open-loop request today (read; measured in N7 and T9b)

| Step | Where | Lock held | Blocking call |
|---|---|---|---|
| Pacing of the hand-over | dispatch loop `:8901-8907`: `sync_clock` `:8902`, then `abort_event.wait(≤ 10 ms)` until the hand-over time | watchdog lock, briefly. **Waits while any thread is inside persist()** | none besides the intended pacing wait |
| Hand-over stamp | `:8912` | — | — |
| Worker enters | `_execute_single_request` `:8460`, `with state_lock` `:8469` (`:8216`) | `state_lock`. **Completion handlers hold it during their own persist (`:8546-8558`)** | none itself |
| Fingerprint check | `_verify_live_fingerprint()` `:8474` → `:6174` | `state_lock` | **none in production.** It returns at its first line when `_fingerprint_probe` is `None` (`:6175-6176`). The real CLI calls `campaign_main(argv)` with no hooks (`nvidia_commands.py:9237`). `hooks = runtime_hooks or {}` (`:8732`). The string `"fingerprint_probe"` occurs in `src/paper1` only in the two `.get()` calls (`nvidia_commands.py:4376`, `:7657`). So both production estimate and collect pass `None`. Only in-process test fixtures set it |
| Budget check | `effective_timeout("request")` `:8498`; `check_and_advance("dispatch")` `:8499` | `state_lock` + watchdog lock | **persist(): read usage + ledger, write + rename** |
| Request start | `sync_clock` `:8530`; `run_with_timeout` `:1743`: `require_stop_confirmed` `:1756` (in-memory thread list, `:215-231`), `effective_timeout` `:1757`, `sync_clock` `:1758`, thread start | watchdog lock, briefly | none |
| Request thread | `_wrap_stage_callback` → dispatcher `:7740-7790`: prompt from memory (`_resolve_workload_prompt` `:6229`); client clock probe. In production a constant lambda or `None` (`nvidia_commands.py:4361-4363`, `:7571`, `:7600`). `mark_request_sent` (in-memory, `:365-384`); `RequestSpec`; `SendGate` pop `:7778` | — | none |
| Send gate, then `urlopen` | `backends/openai_stream.py`: `stamp_send()` `:396` / `:481`, last before `urlopen` `:639` | — | the gate's intended wait until the send time; then the request itself |
| Poll while in flight | `run_with_timeout` loop `:1792`, every ≤ 5 ms | watchdog lock, briefly | none |
| Completion | `with state_lock` `:8546`: `sync_clock` `:8555`, `check_and_advance("await")` `:8557`; the outcome block `with state_lock` `:8661` (§2.2) | `state_lock` + watchdog lock | **persist()**; more for outcome O4 (§2.2) |

**Off the per-request path, checked:**
- the admission collector is called at the run's start (`mark_run_start`, `:8209`) and end (`:9103-9129`), not per request;
- no `logging` call, subprocess or socket other than the request in `openai_stream.generate` before `urlopen`.

**Result.**
- Each request does two persists.
- Every hand-over waits behind any persist in progress.
- Only the 250 ms lead (`SEND_LEAD_S`, `:4848`) absorbs it.
- The closed loop shares `_execute_single_request`, so its throughput is bounded by persist: about 10.5 req/s on MooseFS.

## 2. Requirement and scope

### 2.1 Requirement

**R-D4.1 (E2).** On the request path, **no blocking call**:
- no file-system I/O;
- no subprocess;
- no sleep;
- no network call other than the request itself;
- **no wait on a lock that any thread can hold across such a call**.

The path:
- the dispatch loop's pacing (`:8886-8907`);
- from the hand-over stamp (`:8912`) to `urlopen`;
- for the closed loop, from a slot's completion to its next send.

"Lock" means the watchdog lock, `state_lock` and any lock either of them waits on.

**Two intended waits are not blocking calls in this sense:**
- the pacing wait on `abort_event`;
- the send gate's wait until the scheduled send time (`wait_until_send_time`).

**R-D4.2.** The completion of a request makes none of those calls while holding `state_lock` or the watchdog lock.

### 2.2 Scope by outcome (E3)

**In scope:** every request outcome after which the run can still end COMPLETE. Only outcomes that set `abort_event` stay out.

| Outcome | Where | Run continues? | Blocking calls today, on the request path or under `state_lock` | After D4 |
|---|---|---|---|---|
| **O1** completed | `:8754-8781` | yes | persist at dispatch (`:8499`) and at await (`:8557`) | none (§3) |
| **O2** not completed, run goes on: HTTP error (`http_error` in the result), usage missing (`:8758-8760`), FIXED_LENGTH not reaching its length (`:8762-8775`), NATURAL_EOS with an invalid count (`:8776-8779`); counted in `cancelled_count` `:8783` | `:8754-8783` | yes | the same two persists | none |
| **O3** client timeout, request not sent or engine already stopped (`engine_stopped_confirmed`) | `:8684-8690`, then `:8752` | yes | the same two persists | none |
| **O4** client timeout with the request still on the server, then the engine confirmed stopped within the grace | `:8690-8736` | **yes, today** | all under `state_lock` (`:8661`): `mark_unconfirmed_stop`; launcher-lock quarantine (file write, `_quarantine_lock_if_present` `:1160`); **persist** `:8698`; the bounded cleanup (`_engine_quiescence_probe`; else `_stop_owned_on_watchdog_timeout`, which signals and waits for owned processes); quarantine cleared (file write); **persist** `:8736` | **Q4** |
| Out: interrupt or signal | `:8562-8604` | no, abort | persist; failure artifact under `state_lock` | unchanged; sync, without the watchdog lock across I/O |
| Out: client disconnect | `:8605-8628` | no, abort | persist | same |
| Out: budget during await | `:8629-8656` | no, abort | — | same |
| Out: cap after dispatch | `:8678-8683` | no, abort | — | same |
| Out: O4 with the engine **not** confirmed | `:8737-8751` | no, abort | persist `:8744`, lock mark | same |

### 2.3 Q4: outcome O4 (new; for the reviewer)

**What production does in O4 (read).**
- No `engine_quiescence_probe` is passed: neither constructor call in `nvidia_commands.py` (`:4365-4383`, `:7640-7680`) has one, so it is `None`.
- `stop_owned_on_timeout` keeps its default `True` (`:5532`).
- So in production the engine is "confirmed stopped" in O4 **only by stopping the run's own server processes** (`:8711-8726`). The run then goes on sending to a server that was just stopped.
- Under D4 its synchronous work cannot stay under `state_lock`: R-D4.2. The stop must also be durable before cleanup (U-note).
- Releasing `state_lock` during that work would let other workers pass `require_stop_confirmed` while the stop is marked. They would raise `UnconfirmedStopError`, a `BudgetExceededError`, and the run would end anyway (`:8629`).

**Options:**
- **(a) Hold.** O4 sets a `dispatch_hold` event. New hand-overs wait for it to clear, at most the cleanup bound (grace + one `persist_now()` + stop-owned bound). The work runs outside both locks.
  - Sends due during the hold leave late. They are counted (`late_at_gate`, M4).
  - This is a deliberate, recorded exception to R-D4.1 for O4 only.
- **(b) Abort.** O4 sets `abort_event`, like O4 without confirmation. The run ends PARTIAL, `CLIENT_TIMEOUT_CONFIRMED_STOP`, and leaves the scope.
  - In production a "confirmed" O4 means the run's server was stopped, so no valid measurement can follow it in that run.
  - L5: a FINAL run is not rerun. But a run whose server was stopped mid-way is lost either way.

**Recommendation: (b).** It matches what production can confirm, keeps R-D4.1 without an exception, and removes a path that today measures against a stopped server.

**Ruling: (b)** (reviewer, 2026-11-28). How the run is classified (X1):
- **Reason code `CLIENT_TIMEOUT_CONFIRMED_STOP`, run status PARTIAL, failure class B** under run-limits §2 and L1. Why class B: the run's server was stopped mid-measurement, so its data cannot be trusted. `request_timeout_s` itself stays class A, the censoring threshold.
  - The code is new. Like L3, it is a label: it adds a reason code to the ledger schema and changes no data.
- **Run-limits L4 applies.** The stop is confirmed, so the reason is not in L4's "still stop at once" list.
  - The harness runs the L4 checks: no launcher lock or stop fence, no GPU compute process, port closed, no process on the campaign directory, `stop-owned` rc 0.
  - If they pass, it continues with the next run, restarting the server. If any fails, the campaign stops PARTIAL, as today.
- **Run-limits L5: the run is not rerun.** Measurement had started.
  - The missing seed falls under the data-sufficiency rule (step 6: minimum seeds, reserve seeds).
  - The reports list every such run by cell, so an exclusion that clusters at high ρ is visible, not silent.

**Sentence for the Methods notes.** A run in which a request times out at the client (300 s) while still on the server is excluded as PARTIAL (`CLIENT_TIMEOUT_CONFIRMED_STOP`, or the unconfirmed variant). In production, the analysis's rule of at most 1 % censored requests per run is therefore never reached through this outcome. The B3 review puts P(T > 300 s) at ρ = 0.92 at about 1e-13.

## 3. Design

### 3.1 Two kinds of persist

**Synchronous (`persist_now()`), unchanged meaning: the record is on disk when the call returns.** Used for:
- every stop mark: `mark_unconfirmed_stop`, quarantine, `require_stop_confirmed` failures, stop-owned (`:6080`), the abort outcomes of §2.2;
- `record_budget_overrun` (`:1653`), and any budget ceiling being crossed. `check_and_advance` and `effective_timeout` call `persist_now()` before raising `BudgetExceededError`;
- phase and run transitions: startup, warmup, stage boundary, the run's start and end, every `nvidia_campaign.py` call;
- the end of a run and of the process, as a final flush on the unwinding path (§3.4).

**Deferred (`persist_soon()`), for the per-request accounting only.**
- `check_and_advance("dispatch")` and `check_and_advance("await")` update the clock and `phase_checks` in memory.
- They still enforce every cap **in memory**, exactly as now.
- They mark the record dirty, with no blocking call.

### 3.2 The writer and the write procedure (E1)

**The writer.**
- One daemon thread per watchdog, `paper1-budget-writer`. It is started with the watchdog and stopped with a final `persist_now()`.
- It wakes when the record is dirty, at most once per **`PERSIST_INTERVAL_S = 1.0`** (Q3), and at once when `persist_now()` asks.

**One write, the only procedure for every write** (writer and `persist_now()` alike), in this order:
1. **Take `_write_lock`** (a `threading.Lock`, separate from the watchdog lock). It is never taken while holding the watchdog lock or `state_lock`.
2. Inside `_write_lock`: **reload** the persisted record (§1.1 step 2: usage and ledger), with no other lock held.
3. Inside `_write_lock`: **take the watchdog lock only for the merge and the snapshot.** `cumulative = max(memory, persisted)`, merge `phase_checks`, copy `snapshot()`. Memory only. Release the watchdog lock.
4. Inside `_write_lock`: **write** the temporary file and **rename** it.
5. Record the write's duration and sequence number. Release `_write_lock`.

**Consequences:**
- Writes are serialized. Each snapshot is taken after every earlier write has finished, so the file never goes backwards.
- The ledger reload stays in every write, so S1–S2 holds (§5).
- **`persist_now()`** = request a write and wait until a write that **started after the request** has finished.
  - It never holds the watchdog lock or `state_lock` while waiting.
  - The internal callers that hold `self._lock` today (`:1218`, `:1653`, `:1668`, `:1710`) are restructured: state changes under the lock; `persist_now()` after release.

**Why 1.0 s:**
- **(a) Writes cannot fall behind.** At the measured MooseFS p99 of 99 ms, the writer is under about 10 % busy. A write slower than the interval is coalesced, not queued.
- **(b) The worst staleness is a negligible share of any budget.** It is about interval + one write, about 1.1 s. The smallest signed cap is 7 200 s, so this is 0.015 %.
- **(c) Elapsed time does not depend on it** (§4).
- (d) A shorter interval buys nothing for the measurement and costs writes on a shared filesystem.

### 3.3 Writer failure (E5)

**An exception inside a write** (`OSError`, a corrupted-file `ValueError` from the reload, anything else):
- is caught;
- is counted in `run-timings.json` (`writer_errors`, with the first and last message);
- is retried at the next interval.
- A writer that keeps failing still leaves the record dirty. The next `persist_now()` raises the error to its caller as today. So a failing filesystem still stops a synchronous transition, as now.

**The writer thread not alive** (it died, or was never started):
- `persist_now()` detects it before waiting, writes **in the calling thread** with the same procedure, and records `writer_dead` in `run-timings.json`.
- `persist_soon()` also checks liveness and records it once.

**Neither case may wait silently.**
- `persist_now()` waits on a condition with a bounded timeout and re-checks liveness on each wake.
- No wait in this design is unbounded except the `_write_lock` acquisition, which only a running write holds.

### 3.4 Signals (E4)

- **The signal handlers do not call `persist_now()`.** They keep what they do today: raise `SignalTerminated`, and set the abort and stop paths.
- **The final flush happens on the unwinding path:** the `finally` of the run and of the command, which already runs stop-owned and the ledger writes. That flush is a `persist_now()`.
- A signal during a writer write leaves `_write_lock` held until the rename returns. The unwinding flush then waits for it (bounded by one write) and writes after it.
- This keeps run-limits L8.4: a stage stopped by a signal is billed at its elapsed time.

### 3.5 What the request path does after D4 (target)

- Pacing and every `sync_clock`: the watchdog lock, for memory work only.
- `check_and_advance("dispatch")` / `("await")`: memory work and `persist_soon()`.
- O1–O3: no blocking call under `state_lock`. O4: per Q4.
- From hand-over to `urlopen`: no blocking call, and no wait on a lock held across one.

## 4. What changes on a crash (kill -9, OOM, host stop)

**How stale the record can be.**
- `budget-usage.json` can be older than memory by at most the interval plus the write in progress: about 1.1 s at MooseFS p99.
- If the filesystem stalls, the age grows until a write succeeds (Q1, §7). The run reports the realised maximum.

**Elapsed time and cost are not under-counted (read):**
- **Resume in the same boot session.**
  - `_load_persisted_elapsed_seconds(recover_uncheckpointed=True)` (`:1486-1511`) adds `now − last_clock_reading` on the monotonic clock to the persisted total.
  - So every second since the last successful write counts, including the time lost to the crash and the downtime until resume (an over-count, as today).
  - This holds whatever the record's age.
  - USD follows elapsed (`estimate_usd` `:1522`), and recovered seconds are billed (run-limits L8.4, `_init_authorization_scope` `:1055-1107`).
- **Resume across a reboot or a new container** (`clock_session_id` changed). Unchanged: the watchdog **refuses** (`:1499-1503`). The N4 chain met this after the Mac slept. No under-count is possible on this path.
- **Lost on a crash:** up to one interval of `phase_checks` increments (diagnostic counters, merged by maximum).
  - Stop flags, overruns and transitions are synchronous, so they are never lost.

**Unchanged:**
- the signed caps (budget-scope B1–B5; run-limits L8);
- their **enforcement in memory**: `check_and_advance` and `effective_timeout` compare the same values with the same caps on every request.

## 5. What does not change

- **Unconfirmed-stop semantics U1–U7** (`docs/decisions/2026-11-21-paper1-v4-unconfirmed-stop-resolution-note.md`).
  - Every mark is a synchronous write.
  - The ledger reload stays in every write. The S1–S2 reproduction (`docs/evidence/f4-late-stop-owned-2026-11-27/`) depends on it: a late in-memory clear is undone by the next persist.
- **The ledger:** its writes, its budget copy, its schema.
- **The launcher lock and its quarantine** (O4 per Q4).
- **The schema of `budget-usage.json`** (`BUDGET_USAGE_SCHEMA_V2`): no field added or removed.
- **Every evidence file**, except `run-timings.json` (§7).

## 6. What this amends (E7)

**No signed sentence states when or how often `budget-usage.json` is written.** Searched: the budget-scope note (2026-11-23), the run-limits and continue rule (2026-11-25), and the unconfirmed-stop note (2026-11-21).

**Signed sentences that depend on the record, and why each still holds:**
- **Budget-scope B1:** the sign helper "prints the campaign's cumulative elapsed seconds and estimated USD so far, from `budget-usage.json`, at the moment of signing". Signing happens between stages, after the synchronous stage-boundary flush, so the value is exact.
- **Run-limits L8.2:** stages check the budget during the stage. The check is in memory on every request, unchanged.
- **Run-limits L8.3:** an overrun found at the final check is recorded. Synchronous, unchanged.
- **Run-limits L8.4:** a stage stopped by a signal is billed at its elapsed time. Final flush on the unwinding path (§3.4), and the same-boot recovery (§4).
- **U-note U2–U4:** the stop's state in `budget-usage.json` and the ledger. Synchronous, unchanged.

**What this note amends:**
- the per-request synchronous write, which no signed text required;
- **Q4 = (b): the continuation after a confirmed O4 ends.** The run becomes PARTIAL, `CLIENT_TIMEOUT_CONFIRMED_STOP`, class B (§2.3).
  - No signed text required that continuation.
  - Run-limits L4 then applies to the campaign: next run after the checks pass.
  - L5 forbids a rerun, because measurement had started.
  - The new reason code is a ledger-schema label, like L3.

## 7. Evidence and reporting (E6 = Q1 record-only)

**Q1 (signed as record-only).** A stale record alone **never stops a run**:
- after D4 it does not affect the measurement;
- the caps are enforced in memory;
- same-boot resume recomputes elapsed from the monotonic clock;
- a stopped FINAL run cannot be rerun (L5).

A filesystem that stays down still blocks the next synchronous write (a transition, a stop mark, the final flush), as today.

**`run-timings.json` → schema `paper1-nvidia-run-timings-v2` (diagnostic):**
- persist durations as now, split by kind (`writer`, `now`, `now_in_caller`);
- **`record_age_max_ms`**: the largest time the in-memory record was ahead of the file during the run;
- `writes_coalesced`, `writer_errors` (count, first and last message), `writer_dead`.

**Readers accept v1 and v2:**
- the N7 tool;
- the T9 post-checks and the N1 scripts' reader;
- the measurement report and diagnostics, where they read the file.

**The measurement report** shows `record_age_max_ms` per run, as information, not a gate.

**The operator addendum** gets one line: an age above **30 s** in a run is a finding to report after the run, not a reason to stop it.

**L1 on the pilot-2 day** (addendum §11.6) stays in the run table as the on-the-day check. With D4 its lag acceptance no longer depends on the disk. Its persist numbers describe the pod.

## 8. Tests (red before, green after, where stated)

**T-D4.1 (regression, the N7 tool):**
- Setup: production `collect`, lead gate, fake engine. The write step (§3.2 step 4) slowed by **100 ms**.
- Pass: at **6.7 req/s**, `late_at_gate == 0` and **dispatch lag p99 < 1 ms** in every run. Also at 4.3 and 4.6 req/s.
- **Red today:** N7, 70 of 110 late at 61 ms.

**T-D4.2 (guard, E2).**
- A tracer active for the run wraps:
  - `builtins.open`, `os.open`, `os.replace`, `os.rename`, `Path.write_text` / `read_text`;
  - `subprocess.Popen`;
  - `time.sleep`;
  - `socket.socket.connect`.
- It records thread, time and call.
- **Fails** if any wrapped call happens between a request's hand-over stamp and its send stamp:
  - on the dispatch thread, the request's worker, or its request thread;
  - except the request's own `connect` after the send stamp, and the two intended waits of §2.1.
- **Fails** if any wrapped call happens while `state_lock` or the watchdog lock is held on the O1–O3 paths. Outcomes O2 and O3 are driven by the fake engine (HTTP error, missing usage, short FIXED_LENGTH, client timeout not sent).
- **Red today** (`:8499`).

**T-D4.3 (crash, resume).**
- Collect in a subprocess, `kill -9` mid-run, resume in a fresh process with the same clock session.
- Pass:
  - resumed elapsed **≥ true elapsed at the kill** (independent monotonic stamp just before the kill);
  - over-count ≤ downtime + 1 s;
  - file age at the kill ≤ `PERSIST_INTERVAL_S` + the slowed write.
- With the clock session changed: resume refuses, as today.

**T-D4.4.** The S1–S2 late-`stop_owned` reproduction (both orders, plus the direct `stop_owned` call), repeated. Same outcome as on 2i.

**T-D4.5 (closed loop).** Throughput at k = 16 on the fake engine with the write slowed to 100 ms is within 5 % of the same run with no slowdown. Today it is bound to about 5 req/s.

**T-D4.6 (ordering and signals, E4):**
- concurrent writer and `persist_now()` calls never leave an older snapshot on disk;
- `persist_now()` returns only after a write that started after the call;
- no deadlock with `state_lock` or the watchdog lock held elsewhere (bounded stress test);
- **SIGTERM during a writer write**, and **SIGTERM during a `persist_now()` wait**: the process unwinds, the final flush is on disk, the stage is billed at its elapsed time, no deadlock.

**T-D4.7 (writer failure, E5):**
- **(i)** the write raises `OSError` 3 times, then succeeds: `writer_errors == 3`, the record catches up, and no request waits.
- **(ii)** the writer thread is killed: the next `persist_now()` writes in the caller, and `writer_dead` is recorded.
- **(iii)** a write blocked for 40 s on the writer: requests unaffected (lag as T-D4.1), `record_age_max_ms ≥ 40 000`, the run not stopped (Q1), the age reported.

**T-D4.8 (Q4).**
- (b): a confirmed O4 ends the run PARTIAL with `CLIENT_TIMEOUT_CONFIRMED_STOP`, the stop is durable before the cleanup, and the stop id is preserved.
- (a): sends during the hold are counted late, and no blocking call is under a lock.

**Kept green:** the full suite under `--gate`, including run-limits, budget-scope, unconfirmed-stop, send pacing, and T3.

## 9. Acceptance at the next image's T9 (E8)

On the CPU pod, with the campaign on the network volume (`/workspace`, as the preflight requires):

1. **The N7 tool on the network volume:** 0 late sends and **dispatch lag p99 < 1 ms at 6.7 req/s**, in every run. Also at 4.3 and 4.6 req/s.
2. **Closed-loop ceiling on the network volume within 5 % of the container disk** (`client_ceiling` on both).
3. **`record_age_max_ms` reported per run** in `run-timings.json` v2, and read by the report.
4. **The full chain and the three estimate scenarios pass**, at their designed rate (about 13 req/s; no longer capped near 10).
5. Cap on the wire, T6, and the Mac-side steps on the copied export pass.

## 10. In the same cut, Category A (no signature needed): D3

The reason order of the capacity qualification's UNRESOLVED outcome:
1. `COMPLETION_RATIO_BELOW_099` first, whenever the completion ratio is below 0.99.
2. A run that never holds k = 16 is reported as `D16_BELOW_TARGET`, with the share of time at c = 16 in its details.
3. `TRACE_UNREPLAYABLE` only for a trace that cannot be replayed.

Found in T9 on 2j. Nothing else enters this cut.

## Signature

Approved by the reviewer 2026-11-28. The researcher writes in chat:

> Ký D4 (Q1 = record-only; Q2 = yes; interval = 1.0 s; Q4 = b) — Nguyen Quang Tuan (quangtuanitmo18), <date>
