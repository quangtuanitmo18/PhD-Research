# Task 4 report: O4 = (b)

**Status: DONE_WITH_CONCERNS.** Commit `7665c70` on `feature/paper1-v4-run-limits`, based on 23180bf. Local only, not pushed.

## Files

- `src/paper1/nvidia_runtime.py`
  - New constants next to `LOCAL_RUN_FAILURE_REASONS`:
    - `CLIENT_TIMEOUT_CONFIRMED_STOP`;
    - `LOCAL_RUN_PARTIAL_REASONS = {CLIENT_TIMEOUT_CONFIRMED_STOP}`.
  - The client-timeout block (O4: the request was sent and the engine is not yet confirmed):
    1. sets `abort_event` first;
    2. then mark, `_quarantine_lock_if_present()` and `persist_now()`;
    3. captures `o4_stop_id`;
    4. runs the bounded cleanup (probe, else stop-owned).
  - On confirmation:
    - the flags are cleared under the watchdog lock, memory only;
    - the quarantine is cleared, then `persist_now()`;
    - `early_return_state` gets kind `CLIENT_TIMEOUT_CONFIRMED_STOP` and `confirmed_stop_id`, with the same CAP precedence as the other kinds.
  - Without confirmation: same as before (halt, re-mark, persist, lock mark, `CLIENT_TIMEOUT_UNCONFIRMED`). The only difference is that `abort_event` is now set earlier.
  - Early-return mapping: the new kind returns a PARTIAL result with `failure-artifact.json` (schema `paper1-nvidia-failure-artifact-v2`, like `CLIENT_DISCONNECTED`). It carries:
    - the stop flags as the cleanup confirmed them;
    - `confirmed_stop_id`;
    - the counts, the observations and the budget snapshot.
  - `BudgetWatchdog._quarantine_lock_if_present` and `_clear_lock_quarantine_if_present`:
    - the watchdog lock is now taken only to read the two flags;
    - the launcher-lock file I/O runs outside it;
    - the two methods are serialized by a new module lock, `_LAUNCHER_LOCK_QUARANTINE_IO_LOCK`.
- `src/paper1/nvidia_campaign.py`
  - `_recover_after_local_failure` accepts `LOCAL_RUN_FAILURE_REASONS` ∪ `LOCAL_RUN_PARTIAL_REASONS`.
  - In `resume_collection`, after the run's state is recorded: when the run is PARTIAL with `CLIENT_TIMEOUT_CONFIRMED_STOP`, it calls `_after_local_failure(run, reason)` and handles the result like the warm-up branch (`continue`, `breaker`/`interrupted` → PARTIAL, `stop` → break).
  - `RERUN_AUTOMATIC_REASONS` is unchanged.
- `tests/test_d4_o4_confirmed_timeout.py` (new, 5 tests).

## Tests

Command, run from `research/paper1-stochastic-service-queueing`, with the context.md form: `PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=$PWD/src:$PWD/tests:$PWD <main .venv>/bin/pytest -q --tb=short -p no:cacheprovider --basetemp=/private/tmp/p1-pytest-<x> <files>`.

**Red, before the implementation (at 23180bf plus the new test file):** 2 failed, 3 passed.
- `test_confirmed_client_timeout_ends_run_partial`: the result was `('PARTIAL', 'INSUFFICIENT_COMPLETIONS')`.
  - So today the run goes on to its last attempt.
  - It ends INSUFFICIENT_COMPLETIONS, not COMPLETE, only because the fixture's completion target equals its attempt budget (12).
- `test_campaign_continues_after_confirmed_timeout_per_l4`: the status was `('PARTIAL', 'INSUFFICIENT_COMPLETIONS')`.
- The three `test_late_stop_owned_s1_s2_repeated[before|after|direct6072]` cases passed already, as T-D4.4 expects ("same outcome as on 2i").

**Green after the implementation:**

| Selection | Result |
|---|---|
| New file | 5 passed |
| Step-4 selection plus related suites (below) | **113 passed, 1 skipped** (8 min 44 s) |
| `tests/test_nvidia_runtime.py`, `tests/test_d4_send_path.py` | **31 passed** |

The step-4 selection was:
- the new file;
- `test_unconfirmed_stop_resolution.py`, `test_nvidia_run_limits_evidence.py`, `test_lifecycle_server_stop.py`. The brief's globs `test_nvidia_unconfirmed_stop*.py` match no file; these three are the ones that exist;
- added: `test_continue_after_local_failure.py`, `test_warmup_reason_codes.py`, `test_rerun_after_warmup_timeout.py`, `test_d4_watchdog_persist.py`, `test_d4_budget_writer.py`, `test_d4_crash_resume.py`.

**Negative control (run, then reverted; the file was restored and checked):** I put the quarantine file I/O back under the watchdog lock. The new watchdog-lock assertion of test 1 then failed. It reported `os.stat` / `os.open` in `_quarantine_lock_if_present` on the O4 worker thread. So that check is live.

**Lint and diff:** `ruff check` on the three files is clean. `git diff --check` is clean.

## What the new tests check

- **`test_confirmed_client_timeout_ends_run_partial` (T-D4.8 (b)).** Production `collect` on the pilot fixture, two open-loop runs (RHO040/RHO075, main7b seed 11). In the first executed run, request 3 is served by the fake engine. Its response is then replaced by the client-timeout result with the request still on the server: the stream backend cannot produce that result, same approach as the O3 test. The runtime's quiescence probe is the in-process hook; it returns True and records state. Checks:
  - the result is PARTIAL with the new reason, and the flags are confirmed;
  - the order is mark → quarantine → `persist_now` returned → cleanup;
  - at cleanup, `budget-usage.json` has unsafe/unconfirmed with the O4 reason and the minted stop id, and the launcher lock is quarantined;
  - `confirmed_stop_id` equals that id, in both the result and the failure artifact;
  - no `_execute_single_request` hand-over (`ThreadPoolExecutor.submit` spy) for that run came after detection;
  - no traced blocking call ran with the watchdog lock held between detection and the run's return.
- **`test_campaign_continues_after_confirmed_timeout_per_l4`.** Checks:
  - rc 2 (campaign PARTIAL);
  - the second run executed and completed;
  - the statuses are `[("PARTIAL", REASON), ("COMPLETE", "OK")]`;
  - `post_failure_checks.all_passed` is true, and each check passed;
  - the server was restarted (`starts` has 2 entries);
  - no `stop_reason`, and the ledger flags are confirmed;
  - no rerun: `attempts` is absent (the ledger's convention for one attempt; `attempts` is only written when a rerun begins), and the run is not in `rerun_order`.
- **`test_late_stop_owned_s1_s2_repeated` (T-D4.4)**, three variants rebuilt from the README:
  - S1 runs in its own subprocess, with the README's stubs, budget 0.3 s, grace 0.3 s and dispatch 0.4 s.
  - The test then asserts on S1's final state:
    - `budget-usage.json`, the ledger and the ledger's budget block all show (False, True, same id) with reason `CLEANUP_DEADLINE_EXCEEDED…`;
    - the ledger is PARTIAL with `BUDGET_CEILING_EXCEEDED`;
    - the lock is quarantined (before/after) or absent (direct6072).
  - S2 runs in a fresh subprocess on a copy:
    - resume is refused (`UnconfirmedStopError` with the reason);
    - resolve as found gives `LAUNCHER_LOCK_PRESENT` (before/after), or rc 0 bound to the id (direct6072);
    - then the real `stop_owned_campaign`;
    - resolve then gives rc 0 bound to the id (or `ALREADY_RESOLVED`);
    - resume passes the gate;
    - record `1.json` carries the id.
  - **Why S1 runs in a subprocess.** In the first attempt S1 ran in-process. S2's real `stop-owned` then signalled the lock's recorded owner, which was the live pytest process, and pytest died (rc 143). In the README, S1's process had exited before S2 ran. So S1 now runs in its own process too.
  - I do not pin the stale `CLEANUP_IN_PROGRESS` reason in the "after" lock, because condition D2 item 3 wants it changed later.

## Concerns / deviations (for the reviewer)

1. **Reason set.** `CLIENT_TIMEOUT_CONFIRMED_STOP` is in a new `LOCAL_RUN_PARTIAL_REASONS`, not in `LOCAL_RUN_FAILURE_REASONS`.
   - `tests/test_warmup_reason_codes.py::test_the_constants_and_the_local_failure_set` pins the exact set. Changing that expected value is forbidden (guardrail 6).
   - The L3 "label list" is these constants in `nvidia_runtime.py`. No other reason-label list exists in `analysis/` or `src/` (grep `WARMUP_REQUEST_FAILED`).
   - If the reviewer wants a single set, that test's expected value must change. That needs the researcher's approval.
2. **`abort_event` is set at detection, before the mark**, not "then" after the cleanup as the brief's Step 3 orders it.
   - Reason: otherwise the dispatch loop can still hand over requests during `persist_now()` and the cleanup (up to the grace). That would break the brief's own check "no request handed over after the timeout was detected".
   - The unconfirmed O4 branch now also aborts at detection; its result is unchanged.
   - A residual race of a few µs remains between the loop's `abort_event` check and its hand-over stamp.
3. **Lock quarantine I/O moved off the watchdog lock.** This is outside the brief's named lines, but required by "the I/O of this abort path must not run under the watchdog lock".
   - It also affects the `run_with_timeout` cleanup paths, which use the same two methods. Those are abort paths that note §2.2 says should run "without the watchdog lock across I/O".
   - Serialization between quarantine and clear keeps a dedicated lock.
   - `NvidiaRuntime._mark_lock_unconfirmed_stop` still writes the lock file without that new lock. This is unchanged and not under the watchdog lock.
4. **Stop id.** "Kept" means the failure artifact's and the result's `confirmed_stop_id`.
   - The watchdog, `budget-usage.json` and the ledger carry no id after a confirmed stop: `mark_unconfirmed_stop` semantics clear the id with a confirmed stop.
   - `confirmed_stop_id` is a new key in the run's failure artifact and bundle outcome. Neither has a strict schema validator (grep). `budget-usage.json` (schema V2) is untouched.
   - No `failure_class` field was added; class B is stated in the code comments only.
5. **How the O4 response is produced.** The fake engine does not hold the request past a real client deadline. The wrapper replaces the served response with the timeout result, as Task 3's O3 test does.

## Not verified

- **Full suite not run.** Per the test-cadence rule it runs only at gates.
- **Production confirmation path not exercised.** In production the "confirmation" is the stop-owned branch (`_stop_owned_on_watchdog_timeout` with recorded owned processes). It was not exercised in a test; the probe hook drove the confirmed branch.
- **`graphify update .` not run.** `graphify-out/` was already dirty from other sessions and is not part of this commit.

---

# Fix round 1 (review M2–M5)

**Status: DONE_WITH_CONCERNS.** Commit `12f011d`, on top of d83f904. Local only, not pushed. The cleanup deadline and `cancel_grace_s` in production code are unchanged (I1 ruling pending).

## Changes

- **M5, behavioural, TDD.** Done in `nvidia_runtime.py`:
  - After a confirmed O4, a second client timeout with the request on the server that is **not** confirmed now overrides kind `CLIENT_TIMEOUT_CONFIRMED_STOP`: it sets kind `CLIENT_TIMEOUT_UNCONFIRMED` and drops `confirmed_stop_id`.
  - Same pattern, fixed in the same pass: a budget preemption (`BUDGET_DURING_AWAIT`) after a confirmed O4 also overrides that kind.
  - The result then carries `PARTIAL`, `BUDGET_CEILING_EXCEEDED`, unsafe flags, reason `CLIENT_TIMEOUT_WITH_IN_FLIGHT_SERVER_REQUEST` and `partial-observations.json`. Flags and reason agree.
  - `nvidia_campaign.py` (defence in depth): the L4 branch for `CLIENT_TIMEOUT_CONFIRMED_STOP` runs only while `watchdog.stop_confirmed` is true and `unsafe_unconfirmed_stop` is false. Otherwise the run falls through to the existing stop. This guard has no dedicated test: M5's run reaches the campaign with reason `BUDGET_CEILING_EXCEEDED`, not this one.
  - Test: `test_second_unconfirmed_timeout_overrides_the_confirmed_kind`.
    - Request 2 is served, then held until the first cleanup ends, and comes back as a timeout.
    - The probe answers True, then False.
    - It checks: two O4 marks, the second after the first cleanup; `timed_out_count == 2`; the result above; no `failure-artifact.json`; the campaign stops after this run (one run only); the ledger run is `PARTIAL BUDGET_CEILING_EXCEEDED` with unsafe ledger flags.
    - **Red before the fix:** the result reason was `CLIENT_TIMEOUT_CONFIRMED_STOP`. **Green after.**
- **M2.**
  - The probe now sleeps `PROBE_SLEEP_S = 0.3` s.
  - For these tests the runtime's `_cancel_grace_s` is set to 2.0 s through the same in-process hook as the probe. Without it the probe would miss the O4 deadline, which is 0.05 s when the grace is `None`, as in the production `collect`.
  - Non-vacuity check added: from the frozen offsets, anchored at the timed-out request's own hand-over, some later request fell due between detection and the end of the cleanup.
  - **Negative control (run, then reverted):** `abort_event.set()` moved from detection to after the cleanup. `test_confirmed_client_timeout_ends_run_partial` was red in **2/2** runs: request 4 was handed over about 23 ms (23.4 ms and 22.3 ms) after detection. The source was restored from a copy, and grep confirms the marker is gone.
- **M3.** S2 step 5 is pinned to the README:
  - `BudgetExceededError` with `phase=stage_boundary`;
  - `budget-usage.json` flags `[True, False, None]` (U7);
  - the ledger flags `[False, True, <stop id>]` (U4);
  - the ledger is `PARTIAL / BUDGET_CEILING_EXCEEDED`.
  - These were the observed values in all three variants before pinning.
- **M4.**
  - `test_local_run_partial_reasons_pinned`: the set equals `{"CLIENT_TIMEOUT_CONFIRMED_STOP"}` and is disjoint from `RERUN_AUTOMATIC_REASONS` and `LOCAL_RUN_FAILURE_REASONS`.
  - `test_confirmed_timeouts_count_toward_the_consecutive_failure_breaker`: four open-loop runs (plan positions 14, 16, 18, 23); the first three end with a confirmed O4. Result: the statuses are 3 × `PARTIAL CLIENT_TIMEOUT_CONFIRMED_STOP` plus one `PLANNED_NOT_STARTED`; the ledger is `PARTIAL / CONSECUTIVE_RUN_FAILURES`; each failure artifact has its L4 checks passed.
  - Both passed at first run: the behaviour was already there. They are pins, not red-first.

## New finding (not fixed; needs a decision): `SendAbortedError` escapes `execute_run`

- **When.** In an open-loop lead-gate run, a request is handed over up to `SEND_LEAD_S` = 0.25 s before its send time. It then waits at its gate in `wait_until_send_time`. If `abort_event` is set during that wait, the gate raises `SendAbortedError`.
- **The defect.** No handler in `_execute_single_request` catches it. Only `KeyboardInterrupt`, `ConnectionError`/`EOFError`/`BrokenPipeError` and `BudgetExceededError` are caught. So `fut.result()` re-raises it and `collect` fails with `collect failed: SendAbortedError: run aborted before the request's scheduled send time`. The ledger is left `COLLECTING`, the run `STARTED`, and no result is recorded.
- **How it was seen.** The first version of the M4 breaker test (RHO092, dense arrivals) failed exactly this way.
- **Scope.**
  - It applies to every abort path that can fire while a request waits at the gate: cap, budget during await, client disconnect, both O4 branches.
  - Under (b) a confirmed O4 now aborts, so this path is newly exposed. Before Task 4 the confirmed O4 did not abort.
- **Test workaround (documented in the test).** The O4 tests return the timeout response only once no request is at the gate. The gate occupancy is counted through a wrapper of `nrt.wait_until_send_time`. This keeps the O4 tests deterministic, but it hides the defect from them.
- **Why I did not fix it.** It is on the measurement path: how a request aborted at the gate is counted (unsent vs cancelled, `attempted_count`/`unsent_count`). By the fix-without-asking rule, that needs a ruling. A likely shape: catch `SendAbortedError` in the worker, take back `attempted_count`/in-flight, and add no observation, so it counts as unsent.

## Tests (run)

| Run | Result |
|---|---|
| `tests/test_d4_o4_confirmed_timeout.py` after the fix | 8 passed |
| That file + `test_unconfirmed_stop_resolution.py`, `test_nvidia_run_limits_evidence.py`, `test_lifecycle_server_stop.py`, `test_continue_after_local_failure.py`, `test_warmup_reason_codes.py`, `test_rerun_after_warmup_timeout.py` | **82 passed, 1 skipped** (8 min 36 s) |
| Before the fix, with the new tests | 1 failed (M5), 7 passed |

- `ruff check` on the three files is clean (one import-order autofix in the test file). `git diff --check` is clean.
- Not re-run this round: `test_nvidia_runtime.py`, `test_d4_send_path.py`, the `test_d4_*` writer suites. The only production change is the O4/budget kind precedence plus the campaign guard.
- Full suite not run.

---

# Fix round 2: `SendAbortedError` at the send gate (coordinator ruling 2026-11-30)

**Status: DONE_WITH_CONCERNS.** Commit `fbdb34e`, on top of 12f011d. Local only, not pushed. Only `nvidia_runtime.py` and the test file changed in this round. The campaign file is unchanged here (its M5 guard landed in 12f011d).

## What the defect was, more precisely (read while fixing)

- **Rehearsal `FakeEngine`.** `stamp_send()` raises `SendAbortedError` into the dispatcher. Nothing catches it, so `collect` fails and the ledger is left `COLLECTING` with the run `STARTED`. This is the case I reported in round 1.
- **Production `OpenAIStreamBackend`.** Its `except Exception` catch-all (`openai_stream.py:288`) turns the error into a `FAILED` result with `error_type` `SendAbortedError`. That result carries `client_send_ns = sent_ns(fallback)`, a stamp taken *before* the gate, not a real send. So in production the ledger was not corrupted. Instead, a never-sent request was recorded as a cancelled observation with a fake send stamp.
- **The fix covers both shapes.**

## Change (`nvidia_runtime.py`, `execute_run`)

- **`_record_aborted_at_gate`**, under `state_lock`, records one observation:
  - `cancelled_count += 1` (the request was already counted attempted, so attempted = completed + cancelled + timed out still holds);
  - `gate_stats["aborted_at_gate"] += 1`;
  - the observation has `completed False`, `timed_out False`, `cancelled True`, `http_error False`, `request_sent False`, `client_send_ns None` and `aborted_at_gate True`;
  - `abort_reason` = the run's abort kind at that moment. A worker blocked on `state_lock` reads it after the aborting path has set it.
- **The worker calls it in two places:**
  - `except SendAbortedError` around `run_with_timeout` (the raised shape);
  - right after the response, when `resp["error_reason"] == "SendAbortedError"` and the request did not complete (the production shape; the fallback stamp is dropped).
- **`send_pacing` block.**
  - It is built by one helper and now includes `aborted_at_gate`, in the lead-gate mode only (dispatch-at-target has no gate).
  - Early-return results of v4 open-loop runs now also carry `send_pacing`. Before, aborted runs had no `send_pacing` block. Nothing outside the runtime reads it (grep of `src` and `analysis`).
- **Unchanged:** the run's kind, reason and artifact, and how the campaign handles them.

## Do readers tolerate `client_send_ns` None? (read, not run)

- `analysis/preregistered/raw_bundle_fields_v4.py`: `_int_or_none(o.get("client_send_ns", ...))`. `None` sends are excluded from the run span; in the queue-gap join they count as unjoined.
- `nvidia_raw_evidence.py:295` (the origin check): `type(o.get("client_send_ns")) is int`. Raw-evidence verification runs only for COMPLETE runs.
- `campaign_rows.py` does not read send stamps.
- The existing cancelled-before-send observations (budget and interrupt paths) leave the key out entirely. Per the ruling, these carry it as `None`.

## Tests

- **New, red first:**
  - `test_confirmed_o4_abort_meets_a_request_at_its_gate[raised|swallowed]`.
  - `test_client_disconnect_abort_meets_a_request_at_its_gate`.
  - In each, the faulted request comes back only once at least one later request waits at its gate.
  - They assert:
    - no `SendAbortedError` in stderr;
    - the run is PARTIAL with its original reason (`CLIENT_TIMEOUT_CONFIRMED_STOP` / `CLIENT_DISCONNECTED`);
    - `send_pacing.aborted_at_gate` ≥ 1, equal to the number of flagged observations, each with the fields above;
    - the count invariant holds;
    - the bundle outcome has the same count;
    - the ledger is not COLLECTING and the run is PARTIAL with the reason;
    - for O4, L4 goes on to a COMPLETE second run.
  - **Red before the fix:** `raised` and disconnect failed with `collect failed: SendAbortedError`; `swallowed` failed with `KeyError: 'send_pacing'`.
- **Workaround removed.** The "return the timeout only once no request is at the gate" wait is gone. The breaker test, which depended on it, failed red without it and passes after the fix.
- **M5 campaign guard:** `test_l4_path_only_while_the_stop_is_confirmed`.
  - The first run's result is tampered at the runtime/campaign boundary: unsafe flags with reason `CLIENT_TIMEOUT_CONFIRMED_STOP`.
  - Expected: rc 2, one run, the ledger unsafe, no `post_failure_checks`, one server start.
  - **Negative control (guard conditions removed, then restored; grep checked):** red. L4 continued into the second run.
- **Runs:**
  - O4 file: 12 passed.
  - O4 file + `test_d4_send_path.py` + `test_nvidia_v4_send_pacing.py` + `test_nvidia_runtime.py` + the Step-4 selection (`test_unconfirmed_stop_resolution`, `test_nvidia_run_limits_evidence`, `test_lifecycle_server_stop`, `test_continue_after_local_failure`, `test_warmup_reason_codes`, `test_rerun_after_warmup_timeout`): **1 failed, 127 passed, 1 skipped** (15 min).
- **The one failure.** `test_nvidia_v4_send_pacing.py::test_open_loop_runs_are_paced_by_the_gate_and_sent_on_time`, the signed timing test: RHO040 seed 47 had two late sends of 3.65 ms and 5.32 ms, so its p99 (the second-largest lag) exceeded 2 ms.
  - Rerun alone: **3/3 passed** (69 s each).
  - That run aborted nothing, so the gate-abort code never ran. The only normal-path change is one dict lookup after the response arrives, and the end-of-run block.
  - I read it as a load-dependent timing flake during the 15-minute run, not a regression. Not proven.
- `ruff check` on the three files is clean (import-order autofix). `git diff --check` is clean.

## Concerns

1. **Pacing-test failure.** One failure of the signed pacing timing test in the long combined run; it passed 3/3 alone. Reported, not explained.
2. **Observation shape.** Gate-aborted observations carry `client_send_ns: None` (per the ruling), while the older cancelled-before-send observations leave the key out. Both shapes are tolerated by the readers listed above.
3. **`send_pacing` on aborted runs.** It is new on early-return results of v4 open-loop runs, which changes the shape of their bundle outcome. Nothing outside the runtime reads it.
4. **Not covered by a test:** a budget-during-await abort that meets a request at its gate. It uses the same worker path as the two abort paths tested here.

---

# Fix round 3 (final allowed): two Minor items touching U-semantics

**Status: DONE_WITH_CONCERNS.** Commit `d49369f`, on top of fbdb34e. Local only, not pushed. Only `nvidia_runtime.py` and the test file changed.

## Item 1: a confirmed O4 after an unconfirmed one (R18, one stop one id)

- **Change.**
  - Before its own mark, the O4 reads `open_stop_before = watchdog.unsafe_unconfirmed_stop` under the watchdog lock (memory only).
  - `keep_open_stop` = `open_stop_before`, or the run's kind is already `CLIENT_TIMEOUT_UNCONFIRMED` or `BUDGET_DURING_AWAIT`.
  - Only a confirmed O4 **without** `keep_open_stop` clears the flags, id and quarantine and takes kind `CLIENT_TIMEOUT_CONFIRMED_STOP`.
  - A confirmed O4 **with** it takes the existing unconfirmed branch: halt, re-mark (the open stop keeps its id), `persist_now`, lock mark, kind `CLIENT_TIMEOUT_UNCONFIRMED` unless an earlier kind is kept.
- **Test:** `test_confirmed_o4_after_an_unconfirmed_one_keeps_the_first_stop`. This is the reviewer's scratch test: probe answers (False, True), held request 2. It asserts:
  - every `budget-usage.json` written after the first mark is (False, True, first id);
  - the lock quarantine is never cleared;
  - the result is `PARTIAL / BUDGET_CEILING_EXCEEDED`, unsafe, and `result.budget_usage` carries the first id;
  - `budget-usage.json`, the ledger and the lock end unsafe with the first id;
  - rc 2, and the campaign stops after this run.
  - **Red before the fix:** the records went to (False, True, id1), then a confirmed record, then (False, True, **id2**).
- **Edge, not tested.** Suppose the open stop was another worker's budget cleanup (`CLEANUP_IN_PROGRESS`) that later confirms. The run then still ends `CLIENT_TIMEOUT_UNCONFIRMED`, whose mapping hard-codes unsafe flags, while the watchdog is confirmed. The campaign marks the stop unconfirmed and stops, and a resolution is then needed. This is fail-closed, not fail-open.

## Item 2: a transient `UnconfirmedStopError` during an abort

- **Change.**
  - In the worker's `except BudgetExceededError` handler, under `state_lock`: if the exception is an `UnconfirmedStopError` and the run already has an abort kind, the request is recorded as aborted and never sent. It gets the same shape as the gate abort, with the marker `aborted_at_stop_check: True` (cancelled, `request_sent False`, `client_send_ns None`, `abort_reason` = kind). The kind is kept.
  - Real budget stops still set `BUDGET_DURING_AWAIT`. So does an `UnconfirmedStopError` with no abort kind yet, e.g. a budget cleanup in progress, which the budget worker labels anyway.
  - A shared `_append_aborted_unsent` helper now builds both kinds of observation. The `aborted_at_gate` counter stays gate-only.
- **Test:** `test_transient_stop_check_during_a_confirmed_o4_is_not_a_budget_stop`.
  - Request 4 is admitted (counted attempted) and waits before `run_with_timeout` until the O4 cleanup has started. Request 3 times out only once request 4 is waiting. The probe takes 0.3 s and confirms.
  - It asserts: the run is `PARTIAL / CLIENT_TIMEOUT_CONFIRMED_STOP` with confirmed flags; the count invariant holds; request 4's observation has the shape above; L4 goes on (`[PARTIAL REASON, COMPLETE OK]`, rc 2).
  - **Red before the fix:** the reason was `BUDGET_CEILING_EXCEEDED`.

## Tests (run)

- O4 file: 14 passed. That includes S1/S2 in subprocesses, as before.
- O4 file + `test_nvidia_runtime.py` + the Step-4 selection (`test_unconfirmed_stop_resolution`, `test_nvidia_run_limits_evidence`, `test_lifecycle_server_stop`, `test_continue_after_local_failure`, `test_warmup_reason_codes`, `test_rerun_after_warmup_timeout`): **113 passed, 1 skipped** (9 min 05 s).
- `ruff check` on the three files is clean. `git diff --check` is clean.
- Not re-run this round: `test_d4_send_path.py` and `test_nvidia_v4_send_pacing.py`. The send path is unchanged this round: the changes are in the response/except handling and the O4 block only.
- Full suite not run.

## Review rounds

This was round 3 of 3 under AGENTS.md. Anything still open goes to the coordinator, not to another patch round.
