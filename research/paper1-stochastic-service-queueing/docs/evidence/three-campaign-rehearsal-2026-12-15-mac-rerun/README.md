# R2 run 4: Mac-side rerun with the round-17 fixes (2026-12-15)

**Fake-engine rehearsal on a Mac. This is engineering evidence only: not NVIDIA evidence and not a scientific result.**

- **Verdict: PASS.** The run-4 pass criteria still hold. Both round-17 criteria pass:
  - the G2 report shows the lost run's descriptive counts;
  - the sheet's freeze line is accepted.
- **Code:** `4c38cc1`, branch `feature/paper1-main-campaign-code`. It contains round-17 items 60, 62, 63 and 64.
- **Brief:** reviewer round-17 ruling, step 7.
- **Input:** fresh copies of run 4's pod-side trees: `copies/*.tar` and `receipts/` of the full run, 15 files. Before use, every copy was checked byte-identical to its original by SHA-256. The originals were not modified.
- **Pod side:** not rerun. No `src/paper1` file changed in round 17.

## Path

Same path as run 4 (`../three-campaign-rehearsal-2026-12-15/`):

1. Extract and verify the copies.
2. Coverage gates (7B, 7B with the top-up, 3B).
3. 7B fit-dev with the FEWER flag.
4. Start the TRAIN-only report (Gap 1/6B TOST, B = 2000, `--workers 8`) in the background.
5. wp5-attest (G1, G3, G6, G4, G7).
6. WP5 decision UNSUPPORTED_SUPPORT_OR_TELEMETRY.
7. `wp5-contract --unsupported`, then the sealed-FINAL digest and the schedule hashes.
8. `h1b_scv1` writes `$MR_PRE_FINAL_GATE`, then the 7B freeze reads it. This is the sheet line as now written.
9. 3B fit, G1-3B, freeze-3b.
10. Wait for the TOST, then evaluate and display.

Changes from run 4's script: see the docstring of `scripts/mac_side.py`. In short:

- the coverage-report probe of the freeze is dropped;
- the freeze step is named `freeze-main7b-sheet-line`;
- a G2 lost-run pass criterion is added.

## Results

| Check | Run 4 | This rerun |
|---|---|---|
| fit-dev 7B (FEWER flag, addendum 2 cause `LOST_NOT_REPLACEABLE_NO_RERUN_DUE`) | PASS | PASS; `unconfirmed_stop_reason` `CLEANUP_DEADLINE_EXCEEDED_AT_PHASE_REQUEST` (a matching record exists, so no "not recorded" note, item 60) |
| wp5-attest G1 / G3 / G4 / G6 / G7 | PASS / FAIL / PASS / INCONCLUSIVE / PASS | same |
| WP5 decision | UNSUPPORTED_SUPPORT_OR_TELEMETRY | same |
| G2 lost-run trace (descriptive, gate False) | `read: false`, "no admission-trace sidecar" | `read: true`, from the sealed session log `logs/admission/admission-main7b-c-16.jsonl` (seal and export inventory checked; trace SHA-256 `41fe4543…f77b`); segment event_seq 19248–19313 (66 lines); decisions 22, blocked 0, max_running 11, initial running 0; preempted attempts `null` with a note (item 63) |
| `wp5-contract --unsupported` (dry run, then real) | PASS | PASS |
| Sheet freeze line (`--pre-final-gate $MR_PRE_FINAL_GATE`) | REFUSED (coverage report, wrong schema) | **PASS** (`h1b-scv1.json`, `paper1-h1b-scv1-v1`; item 64) |
| fit-dev 3B, G1-3B, freeze-3b | PASS | PASS |
| TRAIN-only report | PASS, 1,253 s | PASS, 1,335 s. A tiny v2/v3 rehearsal ran at the same time, so this wall time is not comparable. |
| evaluate pass criteria | PASS | PASS: one opening-log line (OPENED); run completeness CONSISTENT for 7B and E5 |
| display | PASS | PASS |

### Compared with run 4's Mac outputs (field by field, JSON)

These files are identical: the coverage reports, the attest outcomes, and the DEV fit apart from its `timing_s` fields. `h1b-scv1.json` differs only in `computed_at_utc`.

The other differences are paths and digests that follow from the new code state:

- the `analysis_code_hash`;
- the DEV-fit SHA-256 (its only differing fields are `timing_s`);
- the gate-file digests;
- the release commit in G4/G7;
- the freeze receipts. In the opening log the 7B receipt changes from `de0094ff…` to `1295d2f5…` and the 3B receipt from `77821983…` to `4aabaaf4…`.

The sealed-FINAL inventory and the archive SHA-256 in the opening log are unchanged.

### Attempt 1 (kept, tag `mac-rerun-attempt1`)

The script was first started with run 4's release commit `8809f82`. `wp5-attest --gate G4` correctly refused it with `WP5_ATTEST_G4_NOT_AT_COMMIT`, because the checkout is at `4c38cc1`. As a result:

- the decision was INCOMPLETE;
- `wp5-contract` refused it (`WP5_DECISION_INCOMPLETE`);
- the script stopped.

I stopped my orphaned TOST process. The rerun then used release commit `4c38cc1` with a new label and a fresh extraction. The refusal is in `mac/logs/attempt1-wp5-attest-G4.log`.

## Opening logs (evidence question 3 of round 17)

- `opening-logs/run4-final-opening-log.jsonl` is a byte copy of run 4's FINAL opening log, `<scratchpad>/r2run4/home/paper1-results/rehearsal/r2run4b/copies/nvidia-campaign-v4-final.final-opening-log.jsonl`. The run-4 bundle itself is not edited. It has 1 line, 913 bytes, SHA-256 `43c35df2d810444657b4af5b74551f20e3985791d07cbb4b78c05a3408bc5ff7`, and one event `OPENED` at 2026-12-15T04:44:28Z.
- `opening-logs/rerun-final-opening-log.jsonl` is this rerun's opening log. It has 1 line and one event `OPENED`.

## Files

- `outcomes.jsonl`: one row per step of both attempts, every refusal included.
- `mac/`:
  - coverage reports;
  - `attest/`;
  - `wp5-decision.json` and `g2-excerpt.json`;
  - the UNSUPPORTED contract and its run record;
  - fit and freeze run records;
  - `h1b-scv1.json` and `gap1-6b-train-report.json`;
  - logs: the Mac stdout of both attempts, wp5-gates, h1b-scv1, the sheet-line freeze, and attempt 1's G4 refusal.
- `opening-logs/`: see above.
- `scripts/mac_side.py`: the rerun script.
- `disk.log`: free space before each attempt (98 GiB, then 95 GiB).
- `SHA256SUMS`: every file of this bundle except itself.

Paths are written as `<scratchpad>`, `<P>`, `<main-checkout P>` and `~`. Because of that rewrite, the digests quoted inside the copied files are those of the originals under the scratch HOME. The two opening logs hold no paths, so their bytes are unchanged.

Not included:

- prompt or output text;
- `sealed-final/` content;
- the evaluate report.
