# T8 gate (pass 2e), 2026-11-22 — passed

Commit `37fb9c643354f26bd405c7f81b28c94c2ca3eea6`. Release descriptor `dd44037e…b553`.

Command (Mac, `.venv` Python 3.12):
`pytest -q --tb=line -p no:cacheprovider -rfEs --gate --junitxml=… tests`.

## Result

**3941 passed, 7 skipped, 15 failed** in 4145 s (1 h 9 min).

- The 15 failures are exactly the 15 ids of `tests/baseline-failures.txt`: none outside the list, none
  missing (`summary.txt`).
- No `tests/known-flaky.txt` id failed.
- The T3 qualify test `tests/test_t3_rental_day_chain.py::test_production_qualify_on_the_fake_engine`
  is **passed** (785 s).
- The full chain `::test_full_rental_day_chain_on_linux` is skipped on Darwin. This is the one skip
  the CPU-pod sheet §5 allows, and it must pass on the CPU pod (T9).
- The other 6 skips are the pass-2d preflight tests that need a real Linux `/proc` or the image's
  upstream Python. They run in the image.

## History of the gate

- The first T8 run (2026-11-21, `90ee6e9`) failed on
  `test_nvidia_rehearsal_collect_e2e.py::test_rehearsal_resume_after_the_cap`, flaky at about 2/9.
  It was made deterministic in `6968b6b`.
- A second run was stopped by decision, because U1–U7 were about to change `src`.
- This run is the gate for the image build of pass 2e.

`junit.xml.gz` holds the per-test outcome and time.
