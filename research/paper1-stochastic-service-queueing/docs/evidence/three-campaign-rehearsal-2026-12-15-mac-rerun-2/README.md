# R2 run 4: Mac-side rerun 2, commands from the operator sheet (2026-12-15)

**Fake-engine rehearsal on a Mac. This is engineering evidence only: not NVIDIA evidence and not a scientific result.**

- **Verdict: PASS.** `evaluate` wrote one opening-log line (`OPENED`); run completeness is CONSISTENT for 7B and E5; the model states are the same as in the round-17 rerun (`../three-campaign-rehearsal-2026-12-15-mac-rerun/`). The FINAL schedule hashes come from the production command.
- **Code:** `b849cf9`, branch `feature/paper1-main-campaign-code` (reviewer round-19 items 66, 67, 68, 70 and round-18 item 5). Release descriptor still `7038d171…` (104 files verified; no release file changed).
- **Brief:** reviewer round-19 ruling, item 68.4.
- **Input:** fresh copies of run 4's pod-side trees (`copies/*.tar` and `receipts/`, 15 files), each checked byte-identical to its original by SHA-256 before use. The originals and the earlier bundles were not modified. Pod side not rerun.

## How the commands were made

`scripts/mac_side_sheet.py` (a copy of `tests/t3_fake_vllm/mac_side_sheet.py` at `b849cf9`) reads every `python -m analysis.*` line of the operator sheet (`docs/plans/2026-12-09-paper1-main-rental-operator-sections-plan.md`), orders them by the sheet's ranks and substitutes `${MR_*}` from the sheet's "Mac-side values" table. The only changes to a line are the sheet's named rules (here: no replacement campaign, so the replacement flags are left out; the decision is not ELIGIBLE, so only the C.2 UNSUPPORTED line runs). `tests/test_operator_sheet_mac_side.py` checks that every argv is a sheet line changed only by those rules (item 68.2). Each step's exact argv is in `mac/mac-outcomes.jsonl` and at the top of its log in `mac/logs/`.

Not a sheet line: the display (no production command exists; the R2 inline renderer, labelled `display-NOT-A-SHEET-LINE`). Run 4's 3B coverage report has no sheet line and was not run.

Order note: the 7B `fit-dev` line appears in A.6 and C.1; the runner runs it once at the earlier rank, so it ran before the coverage and H1b lines. The steps do not read each other's output.

## Results

| Check | Round-17 rerun | This rerun |
|---|---|---|
| fit-dev 7B | PASS | PASS (`MU_HAT_USED_HAS_NULL` warning, as before) |
| coverage 7B, 7B with top-up | rc 1 | rc 1 (same) |
| `h1b_scv1` | written, schema `paper1-h1b-scv1-v1` | written; **computed** (both K01 runs complete): direction `L1_OVER_PREDICTS_P99_AT_0_92`, CI95 [0.00379, 0.00689]; no `status` key |
| wp5-attest G1 / G3 / G4 / G6 / G7 | PASS / FAIL / PASS / INCONCLUSIVE / PASS | same |
| WP5 decision | UNSUPPORTED_SUPPORT_OR_TELEMETRY | same |
| G2 lost-run trace | read; preempted `null` with a note | read; **preempted 0**, labelled "trace-derived; not the definition of G2 (c)" (item 67); decisions 22, blocked 0, max_running 11 |
| `wp5-contract --unsupported` | PASS | PASS (sheet has no dry run for this branch) |
| sealed-FINAL digest | PASS | PASS (sheet C.3 line) |
| FINAL schedule hashes | inline script | **production `analysis.adapter schedule-hashes`** (sheet C.3), `--expected-asset-manifest-sha256` = the FINAL copy's `workload/manifest.json` (`6360847d…`); 58 runs; file SHA-256 `ce61f8f4…b228`, byte-identical to run 4's; `code_state.dirty` empty |
| 7B freeze | PASS | PASS |
| 3B fit-dev, G1-3B, freeze-3b | PASS | PASS (sheet C.4 lines) |
| TRAIN-only report | PASS, 1 335 s | PASS, 1 323 s (other tests ran at the same time; not a timing measurement) |
| evaluate | PASS | PASS: 1 opening-log line, OPENED; CONSISTENT 7B and E5 |
| H1b at evaluate | NOT_EVALUATED | NOT_EVALUATED, reason "L1 has no p99 verdict at 0.92" (μ̂ null at tiny size, not the item-66 path) |
| display | PASS | PASS |

Model states, 7B: H1, H1b, H4 NOT_EVALUATED; H2 NOT_TESTED; L1, L1-const NOT_EVALUATED_NO_MU_HAT (53); M3-empPMF UNSUPPORTED_STATE_CONTRACT (16); M3-online, M3-oracle UNSUPPORTED_STATE_CONTRACT (53). E5: L1 NOT_EVALUATED_NO_MU_HAT (28), M3-online UNSUPPORTED_STATE_CONTRACT (28). Identical to the round-17 rerun.

## Files

- `mac/mac-outcomes.jsonl`: one row per step, with its argv and sheet section.
- `mac/`: gate and decision reports, run files of fit-dev and freezes, attest files, contract, `final-schedule-hashes/` (file and manifest), `run.log`, `logs/` (stdout/stderr of each step).
- `opening-logs/rerun2-final-opening-log.jsonl`: this rerun's FINAL opening log (1 line).
- `scripts/mac_side_sheet.py`: the runner.
- `disk.log`: free space before the rerun.

Absolute paths are replaced by `<P>` (code worktree), `<scratchpad>` and `<main .venv python>`; trailing spaces and trailing blank lines of `mac/logs/*.log` and `mac/run.log` are stripped (repository whitespace check); so `final-schedule-hashes/manifest.json` differs from the written file only in those paths. FINAL evaluate reports and display files are not copied (as in the round-17 bundle).
