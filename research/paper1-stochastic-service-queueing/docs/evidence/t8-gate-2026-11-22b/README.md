# T8 gate (pass 2f), 2026-11-22: passed, after one prerequisite rerun

Commit `9e64e454714abb83e6d43bac1f770a1da2f5e91a`. Release descriptor `93aa54ac…b3a1`.

Command (Mac, `.venv` Python 3.12):
`pytest -q --tb=line -p no:cacheprovider -rfEs --gate --junitxml=… tests`.

## Result

**Full run: 3999 passed, 7 skipped, 16 failed** in 3396 s (56 min); 18:15–19:11 UTC.

- 15 failures are exactly the 15 ids of `tests/baseline-failures.txt`: none of those ids is missing
  (`summary.txt`).
- The 16th is `tests/test_t3_rental_day_chain.py::test_production_qualify_on_the_fake_engine`.
  It failed in 0.007 s on a **missing prerequisite**, not on code
  (`t3-prerequisite-failure.txt`):
  - there was no prepared-assets receipt for the new release `93aa54ac`;
  - the Mac had assets only for `dd44037e`, the pass-2e release;
  - under `--gate` a missing prerequisite is a failure (decision of 2026-11-21).
- The prerequisite was then created **offline** from the local weight cache. No download: 29 s,
  `verified`, `full_weights_ready` and `execution_ready` true. The command was
  `HF_HUB_OFFLINE=1 paper1ctl prepare-assets --release … --asset-root ~/paper1-builds/assets-93aa54ac --hf-cache ~/paper1-builds/hf-weights --require-full-weights`.
- **T3 rerun under `--gate`**, same commit, 19:13–19:26 UTC (`t3-rerun-junit.xml.gz`):
  - `test_production_qualify_on_the_fake_engine` **passed** (778 s);
  - `test_full_rental_day_chain_on_linux` skipped on Darwin, the one skip the CPU-pod sheet §5
    allows. It must pass on the CPU pod (T9).
- The other 6 skips are the pass-2d preflight tests that need a real Linux `/proc` or the image's
  upstream Python. They run in the image.

So the gate's conditions hold: only the 15 baseline ids fail, and the T3 qualify test passed.

## What changed since the pass-2e gate (`t8-gate-2026-11-22/`, commit 37fb9c6)

- `6f61c6f`: open-file limit raised and fail-closed (T9 EMFILE).
- `772cef2`: `outstanding_cap` has one source (signed TOML).
- `7526678`: v4 runtime-config allowlist (config-read sweep).
- `30ed031`: v4 preflight refuses GPU-loosening environment variables; records `PAPER1_*`.
- `9e64e45`: CLI-path v4 schema gate.

## Lesson for the next gate

Any change to release-tracked files changes the release digest. The T3 assets folder is named by
that digest, so prepare the assets for the new digest before a gate run.
