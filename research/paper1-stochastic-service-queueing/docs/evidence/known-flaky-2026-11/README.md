# Flaky dry-run campaign in tests/test_nvidia_raw_evidence.py — evidence (2026-11-21)

**Why:** in the T5+T6 full suite (3d6ca8d), `test_live_and_replay_share_join_on_invalid_trace`
failed with `dry-run estimate rc=2`. It had not failed in the earlier full suites of this branch.
The review of 2026-11-21 did not accept "load-dependent" without evidence. It asked for the rc=2
reason, and for whole-file runs at 3de5ceb and at HEAD.

**Method:** `run_compare.sh` ran the whole file 5 times at HEAD (`3d6ca8d`) and 5 times at
`3de5ceb`, alternating, on the same Mac and in the same session, with `-rA`. The scratch plugin
`rc2_trace_plugin.py` logs the line and value of every `return` of `_run_estimate_cmd`. It makes
no source change.

| | HEAD 3d6ca8d | 3de5ceb (pass 2d) |
|---|---|---|
| whole-file runs | 5/5 pass | 4/5; run 3 failed |
| failing test | — | `test_late_trace_append_does_not_change_captured_bytes`: `dry-run collect rc=2` |
| estimate returns (21 per run) | all 0 (line 4145) | all 0 (line 4006) |

Files: `compare-summary.txt`, `3de5ceb-run3-failed.log`, `estimate-returns.txt`.

**Conclusion:** the dry-run campaign harness (`tests/raw_evidence_dryrun.py`) has a flaky rc=2 that
predates pass 2e. In both observed cases it was silent, with no stderr from the refusing step. The
pass-2e failure (estimate) and the 3de5ceb failure (collect) are the same harness and the same
symptom. They were not shown to be the same cause.

**Not found:** the root cause. Neither failure printed a reason. At HEAD, estimate and collect
print the reason of an exception. Both failures were silent, so the refusal comes from one of the
early `return 2` paths (authorization, files) or from the dry-run's own CLI step. A fix needs a
reason printed on every refusal path; that is left open and is not part of pass 2e.

Also seen once, not verified at 3de5ceb and so **not** listed as known-flaky:
`tests/test_nvidia_qualification.py::test_t5_qualification_rejects_duplicates_bad_parity_and_serializes_roundtrip`.
Its peak burst concurrency was 31 against 32 in the T1 full suite. It passed 3/3 alone.

## Loaded rerun after T11 (2026-11-21, HEAD 4122679)

4 whole-file runs of `tests/test_nvidia_raw_evidence.py`, each with `tests/test_nvidia_remediation_audit.py`
running in parallel as load: **4/4 passed** (104 each). The only refusal lines printed were the expected
`collect refused: CAMPAIGN_NOT_COMPLETE` of tests that fail a campaign on purpose. The flaky rc=2 did not
reappear, so its reason is still not captured. With T11, any recurrence will now print its reason.
