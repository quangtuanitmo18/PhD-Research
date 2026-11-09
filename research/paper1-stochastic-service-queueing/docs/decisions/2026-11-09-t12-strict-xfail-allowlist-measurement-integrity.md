# T12 audit: narrow strict-xfail allowlist for measurement-integrity reproducers — 2026-11-09

Status: approved by the researcher in chat on 2026-11-09 (option "narrow allowlist in T12").
Branch: `audit/paper1-gap-reconciliation-12a273c` (from `07cc459`). Test-governance change
only: no change to `src/paper1/`, `analysis/main/`, estimators, splits, thresholds, source
digests, campaign configs, release bundles or raw data.

## Conflict

- `CLAUDE.md` guardrail 6 requires known baseline failures to be marked
  `@pytest.mark.xfail(strict=True, reason=...)` instead of left as plain failures.
- The T12 release audit forbids any decorator containing `skip` or `xfail` in every file
  under `tests/`
  (`tests/test_nvidia_remediation_audit.py::test_t12_complete_test_collection_and_legacy_mac_mlx_suite_integrity`).
  It does this so that a green suite cannot hide unrun or failing counterexamples
  (`docs/plans/2026-10-27-t12-independent-release-audit-gpu-gate-implementation-plan.md`,
  Review Focus item 1).
- Marking the 8 Phase 1 reproducers in
  `tests/analysis/test_measurement_integrity_reproducers.py` as strict xfail therefore
  failed the T12 test.

## Decision

Add `STRICT_XFAIL_ALLOWLIST` to `tests/test_nvidia_remediation_audit.py`, containing only
`tests/analysis/test_measurement_integrity_reproducers.py`. For allowlisted files, a
test-function decorator is accepted only in exactly this form:

```python
@pytest.mark.xfail(strict=True, raises=AssertionError, reason="<non-empty string literal>")
```

These remain forbidden:

- `skip`/`skipif` anywhere, including in allowlisted files;
- non-strict xfail, xfail without `raises=AssertionError`, a broader `raises`, an
  empty or non-literal `reason`, positional conditions, extra keywords such as `run=False`;
- class-level and module-level (`pytestmark`) skip/xfail in any file;
- any skip/xfail on the R01–R21 regression registry tests (that check is unchanged).

A stale allowlist entry fails the audit. A new test,
`test_t12_strict_xfail_allowlist_accepts_only_the_fully_specified_strict_form`, pins
the accepted form and 11 rejected forms.

## Why this preserves the T12 intent

- `strict=True`: as soon as code satisfies a reproducer's contract, XPASS fails the
  suite. The marker cannot outlive the bug, and it has to be removed in the fixing commit.
- `raises=AssertionError`: an unrelated crash (import error, `TypeError`, fixture
  breakage) is reported as a failure, not as an expected failure.
- The 8 xfails show up in every run (`8 xfailed`) and each carries a reason naming its gap
  and category. This is visibility, not masking.

## Exit condition

When each gap is fixed (Category A) or its methodology decision is signed off and implemented
(Category B), its xfail marker is removed in that commit. Once no xfail remains in an
allowlisted file, its allowlist entry is removed. When the allowlist is empty, T12 is back
to its original strictness.
