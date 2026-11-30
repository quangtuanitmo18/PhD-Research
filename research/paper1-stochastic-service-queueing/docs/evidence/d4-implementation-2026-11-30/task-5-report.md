# Task 5 report - signals and the final flush

Status: DONE_WITH_CONCERNS. Commit: see `git log -1` (feat(paper1): D4 signals ...).

Change (src/paper1/nvidia_commands.py only): new `_close_watchdogs(*candidates)` (dedup by id, sync_clock then
close(), failures reported on stderr, never replace the command's result). Called in the `finally` of
`_run_qualify_cmd` and `_run_estimate_cmd` (their single command-owned watchdog, after `_bill_interrupted_stage`
which stays) and `_run_collect_cmd` (runner.watchdog and backend.watchdog, closed once if the same object).
Signal handler untouched (it already never wrote). Only one BudgetWatchdog is created per qualify/estimate; the
campaign runner's watchdog is closed only in collect's finally (the end of the command).

Tests (tests/test_d4_signals.py, 3): subprocess collect on the rehearsal fake engine, writer write slowed 0.5 s.
- test_sigterm_during_writer_write, test_sigterm_during_persist_now_wait: RED without the src change
  (final record not newer than the in-flight write marker), GREEN with it; child exits rc 143 well within 30 s;
  record elapsed within 1 s of signal..final write span.
- test_signal_handler_never_writes: GREEN already before the change (handler never wrote).
First attempt of the elapsed assertion exposed that close() alone did not advance the clock (elapsed 0.0 when the
signal ended the command outside the runner's interrupt branch), so `_close_watchdogs` calls sync_clock first.

Runs: tests/test_d4_*.py + tests/test_signal_controlled_stop.py + tests/test_nvidia_v4_pilot_collect_e2e.py:
87 passed, 1 failed (below). ruff clean on the two files.

CONCERN: tests/test_signal_controlled_stop.py::test_collect_marks_the_run_in_progress_partial_with_signal_terminated
is FLAKY and already so at HEAD d49369f (without my change: 4 of 6 runs fail; with: 2 of 6 fail). Failure:
FileNotFoundError raw/<second run>/failure-artifact.json (ledger assertions before it pass). Not caused by Task 5;
looks like a race (the in-process os.kill signal vs which run is "second"). Not touched (existing test).

## Fix report (review Minor items)
1. _close_watchdogs: sync_clock and close() now have separate try blocks; close() always runs. New test
   test_close_still_flushes_when_sync_clock_raises (backwards clock).
2. `runner: Any = None; backend: Any = None` initialised before collect's try; locals().get dropped.
3. Case B: the armed persist_now wrapper writes marker in_write_now right before the real call (asserted);
   both cases assert record last_clock_reading >= the signal's CLOCK_MONOTONIC reading (flush after signal).
tests/test_d4_signals.py 4 passed, 3 runs; ruff clean. test_signal_controlled_stop.py untouched.
