# SELECTION adequacy closeout — 2026-10-29

Scope: complete the user's requested statistical evidence-boundary fix on the
existing evaluator. No runtime reopening, GPU execution, provider actions, or
real FINAL data access. Historical checkpoints are not edited.

## Contract

- Preserve distributional queue simulation, exact service-mixture quantiles,
  separate deadlines/coverage levels/cells, and cluster/block uncertainty.
- Reject explicitly non-SELECTION input, non-boolean completion flags and
  duplicate request identities. Legacy typed records without a split/completion
  field retain their SELECTION/completed defaults; raw imports must supply them.
- Compute fitted-model identity from actual objects, checking any supplied digest.
- Require pre-capture open-arrival SELECTION schedule hashes in the frozen queue
  policy; never manufacture a predictive trust anchor from the evaluated rows.
- Bind the full uncertainty policy. Independently regenerate the deterministic
  SELECTION report before freeze, comparing all predictions, intervals and cell
  summaries, rather than only checking plausible PASS labels or point estimates.
- Pass the same optional SELECTION bundles to generation and verification to
  preserve complete frozen warm-up schedules.

## Verification record

RED: explicit TRAIN/DEVELOPMENT/invalid splits, non-boolean completion flags and
duplicate request IDs were accepted. A numerically plausible narrowed interval
with a freshly matched report hash was also accepted. The missing-schedule-anchor
counterexample separately failed as expected before the fix.

GREEN: input contracts plus all four statistical/source-data counterexample tests
passed together: `15 passed, 7 deselected` (221.70 s). This includes rejection of
a narrowed but still numerically passing interval with a freshly matched report
hash, and rejection of a missing frozen schedule anchor.

Independent read-only reviewer `/root/selection_closeout_review` approved the
scoped baseline diff with no demonstrated critical/important issue, and separately
ran the 11 input-contract cases successfully. The reviewer did not rerun the
lengthy suite or a dedicated optional warm-up-bundle roundtrip. Remaining broader
verification is recorded below. Original repository-wide pass counts must not be
represented as rerun here.

Final verification (same source snapshot; only this log updated afterward):

- `PYTHONDONTWRITEBYTECODE=1 .venv/bin/pytest -q --tb=short -p no:cacheprovider tests/analysis`
  — **130 passed**, 343.93 s.
- `PYTHONDONTWRITEBYTECODE=1 .venv/bin/pytest -q --tb=short -p no:cacheprovider tests/analysis/test_selection_input_contract.py tests/test_nvidia_remediation_audit.py -k 'selection_adequacy or p1_finding or selection_partition'`
  — **15 passed, 7 deselected**, 221.70 s (11 input cases + 4 statistical cases).
- `PYTHONDONTWRITEBYTECODE=1 .venv/bin/pytest -q --tb=short -p no:cacheprovider tests/test_nvidia_remediation_audit.py tests/test_m4_2_adversarial_challenger.py -k 'not p1_finding and not selection_adequacy_edge_cases'`
  — **34 passed, 4 deselected**, 193.86 s. Together with the 4 statistical cases,
  this covers all **38** audit/adversarial tests; deselection partitions the work,
  it does not omit a case from the combined run.
- Ruff on evaluator and modified/new tests: clean. `git diff --check`: clean.
- Release digest synchronization and descriptor self-check: passed. The audit
  verified all 8 protected historical checkpoints and manuscript hashes.
- `graphify update .`: AST update completed; semantic document indexing was not
  rerun, and automatic community labels changed as reported by Graphify.

Disposition: scoped offline implementation closeout accepted. No staging,
commit, push, GPU/model download, provider action or real FINAL read performed.

Scientific boundary: synthetic tests validate software contracts, not predictive
adequacy on NVIDIA/vLLM. Live qualification, measurements, held-out empirical
evaluation and any resulting model rejection remain required.
