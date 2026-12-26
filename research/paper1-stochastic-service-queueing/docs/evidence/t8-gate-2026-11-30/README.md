# T8 gate (before the D4 build), 2026-11-30: passed after a test-pin fix

Commit `ef2e299e68556ea2d0eb9783c5f559ffa5c38517`. Release descriptor `ea14a2cf…` (99 tracked files;
build code `b5ab83fe…`). Assets were prepared beforehand, offline, at
`~/paper1-builds/assets-ea14a2cf` (`execution_ready: true`, `full_weights_ready: true`).

Command (Mac, `.venv` Python 3.12):
`pytest -q --gate --tb=short -rfE -p no:cacheprovider --basetemp=/private/tmp/p1-gate-ea14 --junitxml=… tests`.

- First attempt: stopped at the `--gate` prerequisite check, because the prepared assets for
  `ea14a2cf` were missing. Assets were prepared, and the suite was run again.
- The output of that stop is at the end of `summary.txt`.

## Result

**20 failed, 4425 passed, 10 skipped**, 2 warnings, in 6817 s (1 h 54 min). Run 14:33–16:27 UTC.

### The 15 baseline ids

15 of the 20 failures are exactly the 15 ids of `tests/baseline-failures.txt`. The sorted lists were compared; see `summary.txt`.

### The 5 other failures: release file-count pins

The 5 other failures all come from one cause. Each asserts that the release tracks 98 files, but
re-cut `ea14a2cf` tracks 99: `src/paper1/budget_writer.py` was added for D4.

- `test_m4_2_adversarial_challenger.py::test_adversarial_release_check_clean_baseline`
- `test_nvidia_lock_weights.py::test_release_descriptor_read_only_verification`
- `test_nvidia_release_v4_campaigns.py::test_the_release_tracks_98_files_and_the_added_ones_are_named`
- `test_nvidia_remediation_audit.py::test_t12_protected_historical_checkpoints_and_readonly_release_digests`
- `test_nvidia_remediation_audit.py::test_t12_release_descriptor_and_clean_transfer_bundle_stage_verification`

These pins should have moved in the re-cut commit `1cffd57`, as at every earlier cut (87 → 92 → 93 → 98,
`ee589e3`). The fix follows that precedent:
- the count becomes 99;
- `test_the_release_tracks_99_files_…` names the added file (`added_2026_11_30 = ["src/paper1/budget_writer.py"]`);
- no digest pin changed. The digest assertions in these tests passed in the gate run; only the counts failed.

The 4 files were rerun with `--gate` after the fix: **56 passed** (`pin-rerun.txt`). ruff and
`git diff --check` are clean. The full suite was **not** rerun after the pin fix. The fix changes
only these assertions, and no source code.

## Separately, as asked by the reviewer (from `junit.xml.gz`)

| Group | Passed | Failed |
|---|---|---|
| R3 sweep (`tests/test_d4_r3_sweep.py`) | 13 | 0 |
| T-D4: `budget_writer` 20, `watchdog_persist` 13, `crash_resume` 2, `send_path` 6, `o4_confirmed_timeout` 15, `signals` 4, `readers` 5, `interrupt_race` 14, `closed_loop_stop` 11 | 90 | 0 |
| D3 reason order (`test_d3_capacity_reason_order.py`) | 9 | 0 |
| Signed pacing test (`test_nvidia_v4_send_pacing.py`, known to flake under load) | 11 | 0 |

No known-flaky id failed, so no file rerun under the flaky rule was needed.

### Other checks

- `test_t3_rental_day_chain.py::test_production_qualify_on_the_fake_engine` passed (783 s).
- `test_estimate_unresolved_on_a_forced_error_rate` passed (1080 s).

### The 10 skips, all allowed

- 3 are post-qualify stages that run on Linux only (decision 2026-11-21): `test_full_rental_day_chain_on_linux`, DISAGREE and PROBE_TIMEOUT.
- 5 need a real Linux `/proc`.
- 2 need the image's upstream Python with vLLM.

### The 2 warnings, both known

- the assert-rewrite of `operator_workflow_fixtures`;
- `record_property` under xunit2.

## Not covered here

These are covered at T9 and by the in-image checks of the D4 build instead:
- Linux;
- the real HTTP backend inside the image;
- the post-qualify chain;
- the R3 sweep on Linux;
- the Linux p99 < 1 ms bound of note §9;
- anything inside the image.
