# T8 gate (pass 2g), 2026-11-23: passed

Commit `f0f4b42ef944c318e8076997a4679f5d0ba72c4c`. Release descriptor `8ab788a6…`
(build code `bea2f0bd…`). Assets prepared beforehand, offline, at `~/paper1-builds/assets-8ab788a6`
(the lesson of the 2026-11-22 gate).

Command (Mac, `.venv` Python 3.12):
`pytest -q --tb=line -p no:cacheprovider -rfEs --gate --junitxml=… tests`.
The early `--gate` prerequisite check (15f0470) passed before the suite started.

## Result

**15 failed, 4020 passed, 8 skipped** in 4528 s (75 min); 11:02–12:17 UTC.

- The 15 failures are exactly the 15 ids of `tests/baseline-failures.txt` (sorted lists compared,
  diff empty; `summary.txt`).
- `tests/test_t3_rental_day_chain.py::test_production_qualify_on_the_fake_engine` **passed** (785 s).
- `test_full_rental_day_chain_on_linux` skipped on Darwin, the one skip the CPU-pod sheet §5 allows.
  It must pass on the CPU pod (T9).
- The other 7 skips need a real Linux `/proc` or the image's upstream Python (pass-2d preflight
  tests, 6; the lifecycle port-owner test from 9375062, 1). They run in the image or on the pod.
- 2 warnings, both known and unrelated (assert-rewrite of `operator_workflow_fixtures`;
  `record_property` under xunit2).

So the gate's conditions hold: only the 15 baseline ids fail, and the T3 qualify test passed.

## What changed since the pass-2f gate (`t8-gate-2026-11-22b/`, commit 9e64e45)

- `9375062`: no vLLM server outlives its command (T9 D2/D3/F2); warm-up failures record their numbers.
- `c6d79ef`: budget scope per authorization, fresh rehearsal budget, cost printed at signing
  (signed note B1–B4).
- `f0f4b42`: warm-up rule W-e (signed note): fixed `warmup_min`, drifts diagnostic only,
  engine-warmth gate in dispatch order. The e2e fixtures now run the real warm-up path.
- Documentation and evidence only: 15f0470 (gate fail-fast, test code), 22e8b05, 8b532de, f93c75b,
  80023bc, a1794ab, 0a1dda2, c49cb47, 8638d9d.

## Not covered here

The full rental-day chain after qualify (Linux only), the Linux `/proc` tests, and anything inside
the image. Those are T9 and the in-image checks of build 2g.
