# Decision: binding the evaluation deadlines to the calibration grid (2026-11-13)

**Status: SIGNED by the researcher in chat on 2026-11-13 ("Ký O2, cùng v14"): option O2,
implemented with the v14 source batch. No code has been changed yet; O3 is the interim
rule until then.** Category B under guardrail 5,
because every option except O3 changes a file whose SHA-256 is pinned in the release
descriptor. The researcher approved "fix it in code" in chat on 2026-11-13 ("oke sửa trong
code"); that approval was given before the pinning consequence below was known, so this
record is written first and the implementation waits for the signature.

Origin: addendum A4 of `docs/decisions/2026-11-13-paper1-headline-display-items.md`.
Evidence in this record comes from reading code; nothing was run.

## 1. The defect

- The calibration produces a deadline grid per model, in milliseconds:
  `_compute_deadline_grid` (`src/paper1/nvidia_calibration.py:311-331`), stored as
  `deadline_grids_ms` in the scenario freeze (`src/paper1/nvidia_evidence.py:702-703`).
- The evaluation uses `evaluation_policy.deadlines_s`, in seconds, taken from the model
  freeze manifest (`analysis/main/evaluate.py:1120-1137`).
- The transfer from the first to the second is described only in prose
  (`docs/decisions/2026-10-16-nvidia-remediation-acceptance.md:162`). No code in `src/`,
  `analysis/` or `scripts/` (tests excluded) reads `deadline_grids_ms` for it.
- `build_t9_evaluation_policy` and `build_t10_evaluation_policy`
  (`analysis/main/service_model.py:2766-2800`) default to `deadlines_s = (0.5, 1.0, 2.0)`.
- The freeze-context validation checks only that the list is positive and strictly
  increasing (`service_model.py:2921-2933`). The FINAL-side checks compare supplied
  deadlines with the frozen ones, not the frozen ones with the calibration grid
  (`evaluate.py:1132-1136`, `:1195-1208`; `nvidia_evidence.py:1279-1301` compares units only).

Failure modes that pass every existing check:

1. The freeze is run without deadlines: the report is computed at 0.5, 1 and 2 seconds.
2. The grid is passed in milliseconds: deadlines of thousands of "seconds", every
   deadline probability equal to 1.
3. The grid of the other model is passed (3B for 7B or the reverse).

Each one silently changes the deadline column of Table R and the RQ4a row, and (design §16)
the deadline target of the adequacy verdict.

## 2. Why this needs a record before the fix

`analysis/main/service_model.py` and `analysis/main/evaluate.py` are tracked release
sources: `environment/nvidia/release.json` pins their SHA-256 under `file_digests`
(lines 26 and 30), and bundle v13 carries a copy
(`outputs/releases/2026-11-11-transfer-bundle-v13/bundle/analysis/main/`). Editing either
file changes `build_code_sha256` and requires the hash cascade of
`scripts/sync_release_hashes.py` (release descriptor, acceptance ledger, two test files,
the T12 audit digest). The frozen v13 bundle is not modified by this, but it stops matching
the repository head, so the fix belongs to the next release (v14).

Whether a test already asserts the default value was not checked. All 15 test call sites
found by search pass `deadlines_s` explicitly in the first lines of the call; that was
checked by pattern for `tests/analysis/test_evaluation.py` (11 of 11) and not for the other
four call sites.

## 3. Options

| | Change | Catches | Cost |
|---|---|---|---|
| **O1** | Make `deadlines_s` a required keyword in both policy builders (remove the default). | Failure 1 | Two signatures in `service_model.py`; re-pin; tests that rely on the default, if any, pass the value explicitly. |
| **O2** | O1, plus: a pure function that converts a calibration grid (ms) to `deadlines_s`, and a check at freeze verification that `deadlines_s` equals the converted grid of the manifest's own model, with the scenario-freeze digest recorded in the freeze context. | Failures 1, 2, 3 | Touches `analysis/main/service_model.py`, `src/paper1/nvidia_evidence.py` and the freeze-context schema; new tests; re-pin; a schema version step. |
| **O3** | No code change. Add one line to the freeze checklist: the two lists side by side in the freeze evidence. | None mechanically; relies on the operator | No digest change. |

Rounding rule for O2, to be fixed here so it is not tuned later: the grid is already rounded
to six decimals in milliseconds; `deadlines_s[i]` must equal `grid_ms[i] / 1000.0` as
computed in double precision, compared exactly, same length and order.

## 4. Recommendation

**O2, implemented with the next authorised source batch for release v14, not as a
separate re-pin.** Reasons:

- The deadline is one of the four pre-declared adequacy targets and, since A2, the second
  column of the paper's main table. A check that depends on the operator remembering a
  prose step is weaker than every other binding in this pipeline.
- O1 alone leaves failures 2 and 3, which are the more likely ones once a value has to be
  passed by hand (unit and model mix-ups).
- Nothing before the DEVELOPMENT freeze uses `deadlines_s`. The pilot (PILOT_ONLY) can run
  on v13 unchanged. A separate re-pin now would produce a release that differs from v13 in
  one check and would have to be rebuilt again for the v3 assets.

Until O2 lands, O3 applies as the interim rule.

## 5. What signing authorises

- The option chosen below and its rounding rule.
- Production-code changes limited to: `analysis/main/service_model.py`,
  `src/paper1/nvidia_evidence.py` (O2 only), their tests, and the hash cascade through
  `scripts/sync_release_hashes.py`.
- Test-first implementation on a dedicated branch from the commit named when the work
  starts; a reproducer test for each failure mode in §1 that fails before the change.

It does not authorise modifying bundle v13, any campaign config, or any expected value in an
existing test.

## 6. Sign-off

- Option: O2, with the rounding rule of §3.
- Timing: with the v14 source batch (no separate re-pin).
- Researcher: signed in chat on 2026-11-13, words used: "Ký O2, cùng v14".
- Reproducers (written before the implementation, 2026-11-13): class
  `TestDeadlineGridBinding` in `tests/analysis/test_measurement_integrity_reproducers.py`,
  five tests marked `xfail(strict=True, raises=AssertionError)`. They cover the pure
  contract (no default, exact conversion, same-model match, unit mix-up, model mix-up);
  the wiring into freeze verification still needs its own tests. The two helper names they
  use are a proposal and may be renamed by the implementing commit.
- Implementation commit: `1f58ba9` on `feature/paper1-v14-analysis-fixes` (2026-11-13), with the v14 source batch; the five TestDeadlineGridBinding reproducers pass without markers; new tests in `tests/analysis/test_o2_deadline_binding.py`.
- Implementation correction (2026-11-14, researcher chose option A in chat: "Check the grid (A)"):
  `1f58ba9` also required `deadline_source.scenario_freeze_sha256` to equal the FINAL campaign's
  scenario-freeze digest. That goes beyond this record ("digest recorded") and is wrong across
  phases: the model freeze (handoff Step 1) reads the DEVELOPMENT campaign's freeze, and FINAL has
  its own freeze file with other schedules, so the digests never match. It broke
  `test_t11_three_phase_campaign_end_to_end_pipeline_audit` (bisected: passes at `4bfea9e`, fails
  at `1f58ba9`; the `1f58ba9` message wrongly blamed missing gitignored data). Now the FINAL check
  requires the recorded `deadline_grid_ms` (and model) to equal the FINAL campaign's grid; the
  digest stays as provenance only. No change to estimators, deadlines, or the rounding rule.
