# Known-flaky: budget spent before the request phase (2026-11-27)

**Test:** `tests/test_nvidia_runtime.py::test_p1_hanging_cancel_stop_and_probe_callbacks_are_bounded_and_quarantine_before_cleanup`,
part 2. Line 1818: `assert rt.watchdog.stop_confirmed is False`.

**Why this bundle exists:**
- Gate B3 is the full suite with `--gate` on release `83dd821e`, at HEAD `9643df1`. Started 2026-11-26.
- Result: 16 failed, 4303 passed, 10 skipped. That is the 15 baseline ids plus this test.
- The reviewer ruling of 2026-11-27 (B3 RULING, F1–F4) accepts the known-flaky rule only if the mechanism is shown by running, not inferred.

## Counts

Load means 20 `yes` processes on a 10-core Mac. Same machine and session for every row.

| Code | Test | Runs | Failed at :1818 |
|---|---|---|---|
| run-limits `9643df1` | original, idle | 10 | 0 |
| run-limits `9643df1` | original, under load | 20 | 2 |
| pilot branch `23a6476` (before every run-limits change) | original, under load | 40 | 1 |
| run-limits `9643df1` | local instrumented copy (F1), under load | 56 | 3 |

In every run, the two asserts before :1818 passed: `elapsed_runner < 0.15` and `state is PARTIAL`.

## Mechanism (F1, by running, no source change)

**Method:**
- A local copy of part 2 of the test was run, with instrumentation. It was not committed.
- The copy wraps four things through pytest `monkeypatch`:
  - `BudgetExceededError.__init__`: message, keyword fields, raising frames.
  - `BudgetWatchdog.__setattr__` for `stop_confirmed`: value and writing frame.
  - `BudgetWatchdog.run_with_timeout`: phase, and whether `confirm_stopped_fn` is set.
  - The engine quiescence probe, which records each call.
- One JSON line per run:
  - `f1-under-load.jsonl`: 56 runs.
  - `f1-idle.jsonl`: 1 run.

### Passing runs (53/53 under load, 1/1 idle)

- The 0.03 s budget runs out while the request runs (`run_with_timeout` at `nvidia_runtime.py:1995`).
- Message: `watchdog preempted hanging operation at phase=request ... stop_confirmed=False, engine_quiescence_confirmed=False`.
- `unconfirmed_stop_reason`: `CLEANUP_DEADLINE_EXCEEDED_AT_PHASE_REQUEST`.
- `stop_confirmed` is written False at `:1149` (`mark_unconfirmed_stop`).
- The probe is not called in any run, because the cleanup deadline expires first.

### Failing runs (3/3)

**Where the budget ran out:**
- Every failing run has one `BudgetExceededError`, raised by the pre-check in `effective_timeout` (`:1711`). No operation had started:

| Run | elapsed_runner | Phase | Raised via |
|---|---|---|---|
| 1 | 0.035 s | startup | `restart_server` `:6155` |
| 2 | 0.056 s | drain | `run_with_timeout` `:1757` |
| 3 | 0.035 s | drain | `run_with_timeout` `:1757` |

- Message: `no remaining campaign budget for phase=<startup|drain>`.
- Fields: `stop_confirmed=True`, `engine_quiescence_confirmed=True`, `unconfirmed_stop_reason=None`.

**What happened to the stop state:**
- The probe was called 0 times.
- `stop_confirmed` was written once: the constructor default `True` at `:1035`. No later write occurred.
- Nothing was dispatched, so no request was in flight.
- Final state: `stop_confirmed=True`, `engine_quiescence_confirmed=True`, `unsafe_unconfirmed_stop=False`, `unconfirmed_stop_reason=None`.

**Why the budget ran out early:** under load, setup is slower, and the 0.03 s authorization is spent before the request phase.

**Correct behaviour:**
- With no worker and nothing in flight, there is nothing to stop.
- A confirmed stop state is therefore correct.

**Verdict: H1, a test artefact.**
- Unlike the ruling's wording of H1, the stop path is not reached at all. The pre-check raises before any worker starts, and `stop_confirmed` keeps its initial value.
- H2 is not supported:
  - the probe never ran;
  - no `stop_confirmed = True` write followed an unconfirmed decision.

## File rerun (F2)

`tests/test_nvidia_runtime.py` was run whole three times, with no load processes running:

- 25 passed in each run.
- Logs: `f2-file-rerun-{1,2,3}.txt`.
- The 1-minute load average was still decaying from the F1 load, at about 12. No `yes` process was alive.

## Deferred (DEV image)

Make the test deterministic. Gate the phase with an event, so the budget is known to expire during the request, instead of relying on a 0.03 s budget. Until then: no xfail and no wider timing.
