# R2 run 4: three-campaign rehearsal on the fake vLLM engine (2026-12-15)

This is a fake-engine rehearsal on the Mac. It is engineering evidence only: not NVIDIA evidence and not a finding. The only FINAL opening was the one `evaluate` made, under the sealed gate; it was logged once.

- Branch `feature/paper1-main-campaign-code`, base `53a5671`.
  - The pod side ran at `53a5671`.
  - The closing resume and the Mac side ran at `8809f82` (driver fix below; test code only).
- Release descriptor `7038d171…` (interim re-sync `53a5671`). `verify_release_descriptor` gave 104 files, no errors, build_code `b42975f7…`.
- Assets: a new `~/paper1-builds/assets-7038d171` (20 GB), from `prepare-assets --require-full-weights`: FULL_WEIGHTS_READY, offline (`pod/prepare-assets.log`).
- Harness venv `<scratchpad>/t3-harness-venv-r2run4`. It is a copy of `t3-harness-venv-r2run3` with `src/paper1` re-copied byte-identical at `53a5671` (installed layout) and the shebangs re-pointed. The r2run3 copy was stale in `nvidia_commands.py` and `nvidia_evidence.py`.
- Profile `--service-profile scenario` (`a6a5ff5`): `FAKE_VLLM_BASE_MS=1000`, `FAKE_VLLM_PER_TOKEN_MS=0.4`.
  - Measured load-generator ceiling (`client_ceiling`, k = 16): probe 242.7 rps (`pod/service-profile-probe.json`), full run 259.2 rps, closing resume 254.9 rps.
  - The service time was not lengthened.
  - Motivation (run 2): 88 % of the DEV and DEV-3B collect time was the 200-completion warm-up at the estimate profile.
- Port 8000 was free at every start and at the end. Nothing was killed except my own processes (by PID; see "Attempts").

## Verdict

**PASS on the six pass points, with three findings for the reviewer.**

1. A driver defect (F1): `closing-check` was never authorized. It was fixed in test code, and S6 was completed by a resume on the same tree.
2. The lost run's partial admission trace is not available to G2 (F2).
3. The sheet's freeze line passes the wrong file to `--pre-final-gate` (F3).

No production code was changed.

| Pass point | Result |
|---|---|
| 1. Default path through FINAL's end + item 54 check | **Met, with F1.** Every step PASSES: DEV, DEV-3B, the pre-FINAL gate, FINAL plain qualify, `qualify --model main7b/external3b`, `collect --model main7b` (E3, E6; 1 684 s) and `collect --model external3b` (E5; 435 s), stop-owned, export and verify-copy. D8 and P10 no longer refuse. In the driver run, `closing-check` REFUSED `AUTH_IS_NONE` (F1). The resume on the same tree (`--closing-resume`, `8809f82`) did stage, install and sign the closing scope, then `closing-check` PASS (549 s), stop-owned, export and verify-copy PASS. Item 54 admission-defect check: `admission_evidence_defects: 0`, rc 0, on the DEV, DEV-3B, top-up and FINAL archives (both FINAL exports). |
| 2. D6 (d) | **Met.** Details below. |
| 3. Top-up reaches its gate | **Met.** Pod side: selection (1 run, RHO092 seed 113), qualify 813 s, `qualify --model main7b` 277 s, collect 34 s (COMPLETE, SEALED), export and verify-copy. Gate before/after (D9 fixed: the top-up rows are read through the top-up export's own `workload/`, manifest `7e71357a…`; DEV `6fd1cf25…`, as recorded in DevFit provenance): before, 528 rows and gates DISTINCT_PROMPTS_PER_MARK, C_ADM_LEVELS, HAZARD_SUPPORT all fail; after, +22 top-up rows, the same three fail. At tiny size the gate does not flip, as expected. |
| 4. Mac side to `evaluate` | **Met (G2 lost-run trace: F2).** Steps in order: coverage gates; 7B `fit-dev` with the top-up (PASS, FEWER block present); wp5-attest G1 PASS, G3 FAIL, G4 PASS, G6 INCONCLUSIVE, G7 PASS (no stand-in, all five computed); `wp5_gates` → **UNSUPPORTED_SUPPORT_OR_TELEMETRY** (G2 PASS with FEWER_SELECTION_RUNS); `wp5-contract --unsupported` (dry run, then write); `freeze` (no M3); 3B `fit-dev`; wp5-attest G1-3B PASS; `freeze-3b`; `evaluate` opening the pod-exported sealed FINAL (E3, E6, E5); display. Pass criteria: **opening log 1 line, OPENED 1**; run completeness 7B CONSISTENT and E5 CONSISTENT, `runs_not_given` empty; every model is in a set state (L1/L1-const NOT_EVALUATED_NO_MU_HAT, M3-* UNSUPPORTED_STATE_CONTRACT, H1/H1b/H4 NOT_EVALUATED, H2 NOT_TESTED). The DevFit carries FEWER_SELECTION_RUNS (below). |
| 5. Gap 1/6B TRAIN-only report, production B = 2000 | **Met.** Production command, `--workers 8`, in the background, started right after the 7B fit, with the top-up and `--dev-fit`. Measured **1 253 s**; `evaluate` waited 1 231 s for it. §1.4 TOST INCONCLUSIVE (B = 2000; reporting only), §1.5 NOT_APPLICABLE, 6B-2 COMPUTED (0 anomalies / 550 observations); TRAIN rows: 462. |
| 6. Session-status counts | **Met.** DEV `{SEALED: 43, SESSION_NOT_RECORDED: 1}` (the 1 is the lost run); DEV-3B `{SEALED: 20}`; top-up `{SEALED: 1}`; FINAL `{FINAL_NOT_OPENED: 58}` (after the driver run and after the closing resume). |

### D6 (d) (pass point 2)
- The stall was on the first measured request of `OPEN-DEV-RHO040-…-seed47` (`--loss-request-infix measurement`).
- DEV `collect` rc 2 CAMPAIGN_NOT_COMPLETE; unconfirmed stop `CLEANUP_DEADLINE_EXCEEDED_AT_PHASE_REQUEST`.
- Then `stop-owned-at-stop` PASS, `resolve-unconfirmed-stop` PASS, and all four L4 checks PASS (`pod/dev-unconfirmed-stop-resolution-1.json`).
- **Pre-resume probe: ALREADY_RESOLVED.** The resume collect gave rc 2 (one PARTIAL run, as expected). **Post-resume probe: NOTHING_TO_RESOLVE.**
- `loss-check` PASS. DEV ends 43 COMPLETE + 1 PARTIAL `BUDGET_CEILING_EXCEEDED`, and no replacement ran (`replacement.*` NOT_RUN: not a client-timeout loss).
- **FEWER (signed addendum 2, `docs/decisions/2026-12-14-paper1-fewer-selection-runs-addendum-2.md`)**, as in the DevFit `fewer_selection_runs` block:
  - 9 planned, 8 present;
  - `lost_run_id` = that run, `dev_status` PARTIAL, `dev_reason` BUDGET_CEILING_EXCEEDED;
  - `reason` LOST_NOT_REPLACEABLE_NO_RERUN_DUE, `unconfirmed_stop_reason` CLEANUP_DEADLINE_EXCEEDED_AT_PHASE_REQUEST.
- G2 ran on the runs present (PASS) and flags FEWER_SELECTION_RUNS (`mac/g2-excerpt.json`, `mac/wp5-decision.json`).

### Mac stand-ins (reviewer item 58)
The production `resolve-unconfirmed-stop` ran through the driver's `resolve-seam` (`c7a54d1`, Mac host only).

| Check | Status |
|---|---|
| Process scan | **Real**: a `/proc`-shaped snapshot of the real `ps` table |
| Listening ports | **Real**: `lsof` |
| GPU compute-process probe | **Faked**: answered "no compute process" (FAKED_ON_MAC; the Mac has no NVIDIA GPU) |

The lock check is the production check. On the pod (Linux), none of these stand-ins is used.

## Findings (none fixed in production code)

### F1 (driver defect, fixed in test code `8809f82`): `closing-check` was never authorized
- `Rehearsal.closing()` staged the `closing` scope but never installed the stage manifest nor wrote the test signature. So `closing-check` ran without `--authorization` and refused `AUTH_IS_NONE`.
- Run 3 attributed the same refusal to the missing ledger. The real cause is this gap; the ledger was complete here.
- The sheet (C.4) runs `closing-check --authorization …/closing-authorization.json`, the same stage → install → sign as qualify/estimate.
- The fix adds one option and one mode:
  - `--closing-auth` uses `stage_auth(FINAL, "closing")`. It is default off, so the pinned `DEFAULT_ORDER` (test_rehearsal_contingent_stages) does not move; no expected value was changed.
  - `run … --closing-resume` completes S6 on a finished tree. It renames the unsigned `prepared-closing` and the first FINAL export, copy and receipt aside (`*.unauthorized-1`, `nvidia-campaign-v4-final.before-closing-1`; nothing deleted). Then it runs stage, install, sign, closing-check, stop-owned, export and verify-copy.
- TDD: `tests/test_rehearsal_closing_authorization.py`, red 4 failed / 1 passed, then 5 passed. Driver suites: 81 passed.
- **Deviation:** in this run, S6 ran after the first FINAL export (that export is kept aside). The Mac side read the second export, which contains the closing-check result.

### F2 (gap for a ruling): the lost run's partial admission trace is not readable by G2
- G2's descriptive `lost_run_traces_descriptive` gives `read: false, reason "no admission-trace sidecar"` for the lost run.
- The run's raw tree has no `evidence/admission-trace.jsonl` segment: its session ended at the unconfirmed stop (SESSION_NOT_RECORDED), so no segment was cut.
- The session log `logs/admission/admission-main7b-c-16.jsonl` does contain events for it: 666 lines name the run id.
- G2's outcome is unaffected (descriptive, not a gate; addendum §3).
- Making the partial trace readable needs either a pod-side segment cut at an unconfirmed stop, or a G2 reader of the sealed session log. Both are production code, so this needs a ruling.

### F3 (sheet inconsistency): the freeze line's `--pre-final-gate` gets the coverage report
- Sheet E.1 item 3 sets `MR_PRE_FINAL_GATE` to the `coverage_gates_v4` report, and the C.3 freeze line passes it to `--pre-final-gate`.
- `pipeline_v4 freeze` wants a `paper1-h1b-scv1-v1` report there (`analysis.preregistered.h1b_scv1`). The sheet line as written REFUSED (`mac/logs/freeze-main7b-sheet-pre-final-gate.log`).
- The rehearsal then ran `h1b_scv1` (direction L1_OVER_PREDICTS_P99_AT_0_92, SCV1 0.0054; fake engine) and froze with it.
- The sheet has no `h1b_scv1` line. This is a docs fix, not done here.

### Also noted
- `mu_hat_check` MU_HAT_USED_HAS_NULL (NOT_QUALIFIED at every c) for 7B and 3B. It is a reported stop-and-ask point (Q33 (f)), not a refusal; it is expected at tiny size on the fake engine. It is why L1 is NOT_EVALUATED_NO_MU_HAT.

## Per-stage times (s): run 2 (estimate profile), run 3 (scenario, attempt 2), run 4 (scenario)

| Step | Run 2 | Run 3 | Run 4 |
|---|---|---|---|
| DEV qualify | 839 | 824 | 823 |
| DEV estimate | 2 643 | 981 | 982 |
| DEV collect (44 runs) | 14 801 | 3 066 + resume 877 | 3 068 + resume 877 |
| DEV-3B qualify | 803 | 799 | 802 |
| DEV-3B estimate | 2 634 | 979 | 978 |
| DEV-3B collect (20 runs) | 6 372 | 1 464 | 1 467 |
| Top-up qualify | 814 | 811 | 813 |
| Top-up `qualify --model` + collect | refused (D7) | 277 + 34 | 277 + 34 |
| FINAL qualify | 1 031 | 1 030 | 1 026 |
| FINAL `qualify --model` 7B / 3B | refused (D7) | 278 / 278 | 280 / 276 |
| FINAL `collect --model` 7B / 3B | not reached | refused (D8) | 1 684 / 435 |
| FINAL closing-check | not reached | refused | 549 (resume) |
| Whole pod order | about 8.5 h | 3.4 h (stopped at D8) | 14 317 s + 555 s ≈ 4.1 h |
| Mac side (attempt 2) | — | (stopped at D9/D10) | about 22 min wall, bounded by the TRAIN-only report (1 253 s) |
| Tiny loss probe | — | ≈ 42 min | ≈ 41 min (DEV only) |

## Attempts
- **Probe** (`scripts/loss_probe.py`, the resolve seam on from the start): DEV only. It gave unconfirmed stop, resolve PASS, L4 PASS, ALREADY_RESOLVED, loss-check PASS; `dev_ok=True`.
- **Full run** (`53a5671`):
  ```
  run … --all-planned-runs --lose-open-dev-selection-run --loss-request-infix measurement --topup OPEN-DEV/RHO092 --service-profile scenario
  ```
  `closing-check` refused AUTH_IS_NONE (F1).
- **Closing resume** (`8809f82`): `run … --closing-resume --service-profile scenario`, then the item 54 check (`scripts/admission_check.sh`).
- **Mac attempt 1** (label r2run4): it stopped on a bug in my script (`record()` got a `reason` key twice from the attest summary), after `wp5-attest-G1`. Its background TRAIN-only report (PID 64555) and its 9 pool workers were mine; I stopped them by PID. The fix renamed the summary keys only.
- **Mac attempt 2** (label r2run4b): the full chain, as above.

## Deviations from signed G2 addendum §5 (stated as required)
1. "Through FROZEN_WP5" is shown by the world ELIGIBLE run (`run_world(wp5="gates")`), not by R2 (ruling Q47 (3)). Here the decision is UNSUPPORTED.
2. The replacement path is shown only by the installed-layout probes and unit tests. With this harness the replacement rule cannot trigger (ruling item 50 (c)(2)-(3)). Here `replacement.*` is NOT_RUN.

Other deviations:
- The TRAIN-only report and the whole Mac side ran after the pod side ended, not while FINAL collected. This keeps the fake engine's timing gates free of CPU contention.
- The 3B fit, G1-3B and `freeze-3b` took no top-up (the only top-up is main7b).

## Files
- `outcomes.jsonl`: 204 rows, one per step, every refusal included. Each row has an `attempt` tag: `probe`, `full`, `closing-resume`, `mac-attempt1` or `mac`.
- `pod/`:
  - service-profile files (ceiling and env) and session-status files;
  - `admission-defects.jsonl`;
  - the D6 resolution record;
  - the three driver logs;
  - `prepare-assets.log`.
- `mac/`:
  - coverage reports (7B, 7B with the top-up, 3B);
  - `attest/` (G1, G3, G4, G6, G7, G1-3B);
  - `wp5-decision.json`, `g2-excerpt.json`;
  - the UNSUPPORTED contract and its run record (bindings);
  - fit and freeze run records;
  - `h1b-scv1.json`, `gap1-6b-train-report.json`;
  - logs (Mac stdout of both attempts, wp5-gates, the sheet-line freeze refusal).
- `scripts/`: `mac_side.py` (run 4), `loss_probe.py`, `admission_check.sh` (sheet E.1 item 6 line).
- `disk.log`: free space before each long step: 87 GB at the start, 58 GB at the end.
- `SHA256SUMS`: every file of this bundle except itself.

Paths are written as `<scratchpad>`, `<P>`, `<main-checkout P>` and `~`. Because of that rewrite, the digests quoted inside the copied files (for example `dev_fit_sha256 5bd392f9…`, the contract `cb28f487…`, the decision `600e68cc…`) are those of the originals under the scratch HOME, not of these copies. No prompt or output text, and no `sealed-final/` content or evaluate report, is included.
