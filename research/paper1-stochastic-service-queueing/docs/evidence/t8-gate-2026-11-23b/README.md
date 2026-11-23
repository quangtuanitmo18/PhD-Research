# T8 gate (before build 2h), 2026-11-23: passed

Commit `6ad140826b46ac3bf50ba09252f43d96235864ca`. Release descriptor `f054e2a9…`
(build code `21140285…`). Assets prepared beforehand, offline, at `~/paper1-builds/assets-f054e2a9`.

Command (Mac, `.venv` Python 3.12):
`pytest -q --tb=line -p no:cacheprovider -rfEs --gate --junitxml=… tests`.
The early `--gate` prerequisite check passed before the suite started.

## Result

**15 failed, 4042 passed, 8 skipped** in 4539 s (76 min); 17:36–18:52 UTC.

- The 15 failures are exactly the 15 ids of `tests/baseline-failures.txt` (sorted lists compared,
  diff empty; `summary.txt`).
- `tests/test_t3_rental_day_chain.py::test_production_qualify_on_the_fake_engine` **passed** (783 s,
  `junit.xml.gz`).
- `test_full_rental_day_chain_on_linux` skipped on Darwin, the one skip the CPU-pod sheet §5 allows.
  It must pass on the CPU pod (T9), now including the SIGTERM/resume and SIGKILL stages of D-1.
- The other 7 skips need a real Linux `/proc` or the image's upstream Python (as at the 2g gate).
- 2 warnings, both known and unrelated (assert-rewrite of `operator_workflow_fixtures`;
  `record_property` under xunit2).

So the gate's conditions hold: only the 15 baseline ids fail, and the T3 qualify test passed.
22 more tests pass than at the 2g gate (4020): the D-1, G-1 and W-1 tests.

## What changed since the pass-2g gate (`t8-gate-2026-11-23/`, commit f0f4b42)

- `c3c38be`: D-1 signal-controlled stop (SIGTERM/SIGHUP -> PARTIAL `SIGNAL_TERMINATED`, worker
  stopped before the ledger write, ledger and budget-usage from one snapshot) and G-1 workload
  inventory in the export (freeze pin -> manifest -> inventories; report refuses another asset root).
- `6ad1408`: W-1 (signed amendment 738e78f): at least 10 per-token times in each 50-window; counts
  recorded per run and listed in the pilot report (diagnostic).
- Documentation and evidence only: d94f7d7, c6a9a28, f7e14f7, d942475, b863fec, d53f7f8, 738e78f,
  c6c18b3, 2fd8423.

## Not covered here

The full rental-day chain after qualify (Linux only), the Linux `/proc` tests, and anything inside
the image. Those are T9 and the in-image checks of build 2h.
