# Paper 1, campaign v4: D4 and D3 — evidence-shape changes beyond the signed note §7. Record

Status: **for the researcher's acknowledgement before the release re-cut.** Category A (no signature needed): it changes no estimator, split, threshold or source digest. It records what the evidence files of a run now hold, beyond what the signed D4 note (`docs/decisions/2026-11-28-paper1-v4-persist-off-send-path-note.md`, §7) lists, and the findings the Methods section and the measurement report must carry. Acknowledgement is asked in chat; no code waits for it.

- Branch: `feature/paper1-v4-run-limits` (D4 commits `aae7dba`..`4505730`, D3 `3170062`, final review fix wave after it).
- Line numbers: `src/paper1/nvidia_runtime.py` at the fix-wave commit, unless another file is named. "Read" means inferred from reading the code; "tested" names the test.
- The signed note §7 already covers: `run-timings.json` schema v2 (writer evidence: `by_kind`, `record_age_max_ms`, `writes_coalesced`, `writer_errors`, `writer_error_first`/`_last`, `writer_dead`), readers of v1 and v2, the report's per-run `record_age_max_ms`, and the operator-addendum line (30 s). Everything below is in addition.

## 1. Evidence changes beyond note §7

### 1.1 `send_pacing` (open-loop v4 runs, lead-gate pacing)

- **`send_pacing.aborted_at_gate`** (new key, `_send_pacing_block`, `:9334`): the number of requests that were waiting at their send gate when the run was aborted and were never sent (gate wait ended in `SendAbortedError`). By the controller ruling of 2026-11-30 (final review item 10) it is emitted **only in an aborted (early-return) result**. A COMPLETE run's `send_pacing` block keeps exactly its pre-D4 keys (`mode`, `lead_s`, `coarse_margin_s`, `step_s`, `spin_s`, `late_at_gate`, `min_gate_slack_s`), so COMPLETE bundles stay schema-identical (tested: `tests/test_d4_o4_confirmed_timeout.py::test_complete_bundles_keep_the_pre_d4_send_pacing_block`). A non-zero count is never dropped (read: unreachable on a non-aborted result).
- **`send_pacing` in PARTIAL early returns** (`:9359`): an aborted open-loop v4 run's result now carries its `send_pacing` block (with `aborted_at_gate`). Before, only the final result had it.

### 1.2 Observation markers (per request, in `observations`)

- **`request_sent: false`** and **`client_send_ns: null`**: only on a request the run's abort stopped before it was sent (`_append_aborted_unsent`, `:8778`). It is counted cancelled (the invariant attempted = completed + cancelled + timed out holds) and never enters a lag or M4 computation. Sent requests carry no `request_sent` key, as before.
- **`aborted_at_gate: true`** (`:8810`): stopped while waiting at its send gate. With **`abort_reason`**: the run's abort kind (for example `CLIENT_TIMEOUT_CONFIRMED_STOP`, `CLIENT_DISCONNECTED`).
- **`aborted_at_stop_check: true`** (`:8990`): stopped by a transient stop-check refusal during an abort (D4 O4 review round 3, `d49369f`); an unsent request, not a budget stop.
- **`aborted_at_interrupt`**: **not present.** The final review listed it as an option (M2); the code does not emit it. A request refused by an interrupt (never sent) or cancelled by one is recorded by the interrupt branch of `_execute_single_request` as cancelled, with no marker and **no `request_sent: false`**. So in an interrupted run a never-sent request cannot be told apart from a sent-then-cancelled one. This concerns interrupted runs only, which are PARTIAL and never kept. See 1.3.

### 1.3 Interrupts (SIGTERM / SIGHUP and Ctrl-C)

- **Interrupt labels on cancelled requests.** A request cancelled by an interrupt raises the interrupt (`_interrupt_exception`, `:133`), never a `BudgetExceededError`. The run's failure artifact then has `reason` and `unsent_reason` = `SIGNAL_TERMINATED` (a terminating signal) or `INTERRUPTED_DURING_COLLECTION` (Ctrl-C). Before the regression fix (`4505730`) such a request could be recorded as `BUDGET_CEILING_EXCEEDED` in `partial-observations.json`.
- **The failure artifact is written next to a partial.** A run ended by `SIGNAL_TERMINATED` or `INTERRUPTED_DURING_COLLECTION` always gets `failure-artifact.json` with that reason, even when the run's worker wrote `partial-observations.json` first; the partial is kept unchanged (`src/paper1/nvidia_campaign.py:1303`; ruling 3, extended to Ctrl-C by final review item 5). A run directory can therefore hold both files. Every other reason keeps the partial as the run's only artifact, as before.

### 1.4 `run-timings.json` v2: `persist.calls` are record writes

In v1, `persist.calls` were `persist()` calls (about two per request, each on the request path). In v2 they are **record writes** by the writer (coalesced, off the request path) and synchronous writes. The key name is unchanged; the meaning changed. See finding (e).

### 1.5 O4 (a confirmed client timeout) and its stop id

- **New reason `CLIENT_TIMEOUT_CONFIRMED_STOP`** (`:4492`), in the new set **`LOCAL_RUN_PARTIAL_REASONS`** (`:4495`): run status PARTIAL, failure class B, L4 applies, never rerun (signed note §2.3, X1).
- **`confirmed_stop_id`** in the O4 artifacts (`:8643`, `:8664`): the id of the stop the O4 confirmation belongs to (L9, ruling R18).

### 1.6 D3 (capacity qualification, `capacity-<model>.json`)

- **Reason labels** in the new order (signed note §10; `src/paper1/nvidia_capacity_qualification.py` module docstring): no trace sidecar; evidence errors; `COMPLETION_RATIO_BELOW_099`; a running count that never reaches k (`NeverAtKError`) → `D16_BELOW_TARGET`; any other estimator error → `TRACE_UNREPLAYABLE: <message>`; D16 < n → `D16_BELOW_TARGET`.
- **`share_time_at_k` detail**: whenever the estimator raised, `share_time_at_k` is still read from the trace with `share_time_at_c` (a replay with no cap on the running count), whatever the reason; `None` only when that replay raises too (final review item 6, `:397`). T9-2j (completion ratio 0.95) now reads `COMPLETION_RATIO_BELOW_099` with its share present.

## 2. Findings for the Methods section and the measurement report

**(a) Not-sent and short requests end at the admission join, not in the request loop.** An O2 short FIXED_LENGTH answer (a completed request with a shortfall) and a real not-sent O3 request let the request loop go on, as note §2.2 says; but after the loop the admission join does not qualify them, and the run ends **FAILED, `ADMISSION_TRACE_INVALID`** (pinned in `tests/test_d4_send_path.py`, the O1–O3 case). Note §2.2's "run continues" column is about the request loop only.

**(b) Production O4 nearly always ends unconfirmed (decision pending).** With `cancel_grace_s` = None the cleanup deadline is 50 ms, while the stop-owned step takes 0.5–1 s. A production O4 therefore ends `CLIENT_TIMEOUT_UNCONFIRMED`, and the campaign stops (fail-closed). No code was changed; the option is to give the O4 stop-owned step a realistic bound. **Decision pending (researcher / reviewer).** The Methods sentence covers "or the unconfirmed variant".

**(c) Pre-existing gate-abort defect, fixed (`fbdb34e`).** Before: an abort that met a request waiting at its send gate let `SendAbortedError` escape `execute_run`, and the production stream backend's catch-all stamped a fake send time on it. After: the request is a cancelled, never-sent observation (1.2) counted in `send_pacing.aborted_at_gate`, and the run ends with its own abort reason.

**(d) Signal-stop regression, fixed (`4505730`).** Bisect: first bad commit `4996899` (D4 watchdog). D4 made the request path faster, so the run's worker usually won the race against the main thread's interrupt path and left a `BUDGET_CEILING_EXCEEDED` partial with no failure artifact. Fixed by rulings 1–3 (the interrupt waits for the outermost worker; an interrupt cancel is never a budget stop; the signal failure artifact is always written), and in the final fix wave: the refusal check and the stack push made atomic, the stack entry removed on every timeout-branch exit, and ruling 3 extended to Ctrl-C.

**(e) v1 and v2 `calls` are not comparable.** v1 counts `persist()` calls on the request path; v2 counts record writes. The N7 tool reports `persist_calls_per_request` for v1 and `record_writes_per_request` for v2 and never mixes them.

**(f) FINAL runs' `record_age_max_ms` is not in the report.** It is in each FINAL run's `run-timings.json` under `sealed-final/`, which the measurement report never opens (split isolation). It is read only when FINAL is unsealed.

**(g) Test scale differs from the note.** T-D4.7(iii) (a stalled file system blocks the synchronous write) is tested at unit scale with a 2 s block, not with a real stalled mount. T-D4.3's over-count bound is +1.5 s, against the note's +1 s.

**(h) Pending ruling, not changed: file I/O under `next_idx_lock` in the qualification closed loop.** The closed-loop `TraceTailStop` (`src/paper1/nvidia_capacity_qualification.py:215-250`) reads the admission-trace segment on every slot claim, called under `next_idx_lock` (`:9235-9246`). That is file I/O between a completion and the next send, and on a network volume it could bias μ̂16 low. Pre-existing; not changed in this cut. **Ruling pending (researcher / reviewer).**

## 3. Reviewer rulings of 2026-11-30 (R1, R2, R3) added before the acknowledgement

**R1, production O4: no code change.**
- Finding (b) is decided: a production O4 ends `CLIENT_TIMEOUT_UNCONFIRMED` and the campaign stops, fail-closed, until `resolve-unconfirmed-stop`. This is kept.
- The signed note's X1 sentence "L4 continues with the next run" holds only when the stop is confirmed inside the cleanup deadline. That correction is in the erratum record `docs/decisions/2026-11-30-paper1-v4-d4-erratum-o4-and-closed-loop.md` §1, together with the corrected Methods sentence.
- The operator addendum §11.6 now says: on `CLIENT_TIMEOUT_UNCONFIRMED` do not resume; report to the reviewer with λ / μ̂(16), the admission trace and the request's timings.

**R2, finding (h): fixed in this cut** (`c8c14e2`, `b324bb3`; Category A; implements the signed R-D4.1 closed-loop clause). The erratum record §2 corrects the omission in note §1.3.
- `TraceTailStop` no longer reads the trace on the slot-claim path. A poller thread reads the new tail of the admission-trace segment every `TRACE_POLL_INTERVAL_S` = 0.02 s, and the predicate under `next_idx_lock` reads two in-memory fields only.
- The stop is late by at most one interval plus one read: about 0.1 extra attempts at the pilot's λ̂_cap (3.7–6.0 req/s). μ̂(16) is computed from the full trace after the run, so its definition is unchanged. The stop condition is unchanged.
- Measured (Mac, fake engine, trace read slowed to 100 ms), qualification closed-loop ceiling:
  - before: 9.4 req/s against 261 unslowed;
  - after: about 280 against 280 (within 1 %).
- **Evidence changes from R2:**
  - **`live_stop.poller_join_timed_out: true`**, present only if the poller did not stop within `POLLER_JOIN_TIMEOUT_S` = 5 s at the run's end. The final read is then skipped and a warning goes to stderr. Normal bundles keep their keys.
  - **`live_stop.read_errors`** now counts failed polls (one per 20 ms poll), not failed slot claims. A persistent trace problem therefore grows with run time rather than with attempts. It is still raised as before.

**R3, sweep by running the guard, not by reading** (`edbf6db`, `b324bb3`; committed as `tests/test_d4_r3_sweep.py`, so it re-runs at the gate and at T9). Every production path with a send was run under the blocking-call tracer. The `paper1.*` module-level locks were swapped for tracked locks during the sweep, and a positive control per path asserts lock tracking is live.

| Path | Sends | Blocking calls on the send path or under a send-path lock |
|---|---|---|
| collect, open loop | 90 | none |
| collect, closed loop | 96 | none |
| qualification, closed loop | 487 | before R2: 517 trace reads under `next_idx_lock`; after: none |
| check probe | 134 | none |
| DEADLINE-CAL | 1 100 | none |
| warm-up, open loop | 100 | none |
| warm-up, closed loop (K16 runs, refill window) | 100 | none |
| rehearsal | 554 | none |

- Only one lock is held across I/O: the budget writer's own `_write_lock`, which no send-path thread waits on.
- The pacing waits of `dispatch_scheduled_requests` (check probe, DEADLINE-CAL) are intended waits until a scheduled send. They are not R-D4.1 findings; an abort waits at most one inter-arrival gap.
- **Not covered:** the real HTTP backend and Linux. Both are T9 items, where the sweep runs again.

## Acknowledgement

- [x] **Acknowledged by the researcher in chat on 2026-11-30 ("xác nhận", Nguyen Quang Tuan (quangtuanitmo18)).** This covers the evidence shape above, including §3 (R1–R3). It answers the reviewer's acceptance of R1–R4 at `0ee2c10`.
