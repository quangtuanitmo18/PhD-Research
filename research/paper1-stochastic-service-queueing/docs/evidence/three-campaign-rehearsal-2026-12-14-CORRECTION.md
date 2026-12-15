# Correction to the R2 run 3 evidence bundle `three-campaign-rehearsal-2026-12-14/` (written 2026-12-15)

Reviewer round-17 ruling item 62 (F1), batch plan `docs/plans/2026-12-07-paper1-post-signature-batch-plan.md`. This file sits next to the run-3 bundle; no file inside that bundle was edited (its `SHA256SUMS` still holds).

## What run 3 said

`three-campaign-rehearsal-2026-12-14/README.md` line 17 (pass point 1): "`closing-check` REFUSED `AUTH_IS_NONE` (no ledger)".

## What was wrong

The `closing-check` refusal was not caused by the missing FINAL ledger. Its reason, in the same bundle's `outcomes.jsonl` line 167, is `AUTH_IS_NONE: no valid stage authorization with stage_scope 'closing'`, and the argv on that line has no `--authorization`. The rehearsal driver staged the closing scope (`stage --scope closing` PASS) but never installed the stage manifest nor signed the authorization, so `closing-check` had no authorization to read. It would have refused with or without a ledger.

Evidence that the cause is the driver:
- R2 run 4 (`three-campaign-rehearsal-2026-12-15/outcomes.jsonl` line 127): the same refusal, `AUTH_IS_NONE`, on a FINAL campaign whose ledger was present and whose sealed collects had passed.
- The resume on the same run-4 tree (lines 134-137): `stage-closing`, `install-closing`, `sign-closing` PASS, then `closing-check` PASS. The only change was the install and the signature (driver `8809f82`, option `--closing-auth`).

## What stays true

The FINAL `export` refusal of run 3 (line 168) did come from the missing ledger (`FileNotFoundError: missing campaign ledger`), because the FINAL `collect --model` was refused (D8) and wrote no ledger. Run 3's verdict (FAIL/STOPPED at D8) does not change.

## Fix

- Driver: `--closing-auth` is now the default (S6 = stage -> install -> sign -> `closing-check --authorization`); the pinned `DEFAULT_ORDER` (`tests/test_rehearsal_contingent_stages.py`) adds `install-closing` and `sign-closing`. `--no-closing-auth` reproduces the old refusal.
- Operator sheet (`docs/plans/2026-12-09-paper1-main-rental-operator-sections-plan.md`, section C): the stage, install and sign lines for the closing scope were missing (the sheet had only the `closing-check` line); they are added before it.
- Test: `tests/test_operator_sheet_campaign_set.py::test_the_sheet_stages_installs_and_signs_the_closing_scope_like_the_driver` compares the sheet's closing sequence with the driver's (order, files, flags).
