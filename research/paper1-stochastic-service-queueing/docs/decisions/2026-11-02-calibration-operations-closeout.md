# Calibration and operator boundary closeout — 2026-11-02

Scope: user-authorized bounded completion of calibration review findings and
operator handoff prerequisites. No GPU run, model download, Docker build, real
FINAL read, commit, push or change to statistical acceptance thresholds.

## Baseline and changes

While work resumed, HEAD had advanced from `be58fce` to `abe9db2`, including
`ef4b54e`. Those commits already corrected missing engine telemetry handling,
worker-start dispatch timestamps and MIX1 pool composition. They were preserved,
not overwritten. Independent boundary tests confirm:

- Invalid engine timing remains null and flagged; `run_deadline_calibration`
  rejects the evidence instead of using client latency for the engine grid.
- Worker startup delay appears in the recorded dispatch offset.
- Incomplete or strongly skewed MIX1 inventories are rejected.

This turn additionally fixes `init_campaign`: an existing workload directory with
missing, malformed or null campaign identity now fails rather than creating a
successful runtime configuration with zero skeletons. Four counterexamples failed
before the fix and passed after it. Source files in that directory are preserved.

The handoff now distinguishes a fresh-host weights download from cached weights,
places the image build **after** weight-digest locking, explicitly supplies the
O05 build receipt path, and uses the active phase for the default O13 copy receipt.
Pilot cell count and FINAL replicate-seed prose were corrected. O06's existing
`init-campaign` fix from `abe9db2` was retained.

## Verification

- Calibration boundary, construct-validity and family-fit tests: **37 passed**.
- Broader calibration/CLI/qualification group: **75 passed, 1 failed** in sandbox;
  the failing localhost lifecycle test passed outside sandbox (**1 passed**, 3.21 s).
- Operator workflow/audit/adversarial group: **80 passed, 4 failed**. The four
  failures compared hashes loaded before the handoff ordering fix with the updated
  descriptor. No assertions were weakened. The final-snapshot integrity/adversarial
  group was rerun: **33 passed, 6 deselected**, 9.95 s.
- Ruff on modified helper/new tests and `git diff --check`: clean.
- `graphify update .` completed AST extraction (791 uncached files), but the
  subsequent large-graph rebuild remained CPU-bound. The owned indexing process
  was interrupted after verification/package completion; final graph refresh is
  not claimed. This does not modify release sources or affect bundle verification.
- Full repository suite was **not** rerun in this turn. Historical 2,351-test
  success is another run's result, not this turn's independent verification.
- Independent reviewer `/root/calibration_ops_closeout_review` identified the
  build-before-weight-lock ordering defect. It was corrected, then the reviewer
  approved the ordering-only recheck with no further finding in scope.

Reproduction commands (run from this project with its `.venv`):

```text
PYTHONDONTWRITEBYTECODE=1 .venv/bin/pytest -q --tb=short -p no:cacheprovider tests/test_calibration_boundary_regressions.py tests/test_cap_cal_construct_validity.py tests/analysis/test_service_family_mle.py
PYTHONDONTWRITEBYTECODE=1 .venv/bin/pytest -q --tb=short -p no:cacheprovider tests/test_nvidia_init_workload_boundary.py
```

Use a fresh dedicated `--basetemp` under `/private/tmp` to avoid pytest's attempts
to clean old temporary trees left by unrelated adversarial filesystem tests.

## Release handoff

New, non-overwriting transfer package:
`outputs/releases/2026-11-02-transfer-bundle-v8/`.

Descriptor verification: **81/81 files**, no errors. The packaged handoff,
initialization helper, calibration/command modules and service model were compared
byte-for-byte with current source. The bundle's release descriptor also matches
the final source descriptor.

`build_code_sha256`:
`e0160ee57ee055f15aa431f509f4c2cfc3d48b34dfb0962c08ad5a89f4a1cec3`.

Use v8 for this closeout; v6/v7 are retained as historical packages. This is an
offline source/packaging verification, **not** proof of Linux image readiness,
full-weights readiness, live telemetry qualification, empirical adequacy, or
publication readiness. All live operations still require explicit authorization.
