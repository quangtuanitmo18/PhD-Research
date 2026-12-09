# WP5 re-sign with values: template (Paper 1, 2026-12-09)

**Status:** TEMPLATE, DRAFT for the reviewer. Every DEV value is blank. Category A (reviewer ruling 2026-12-09 WP5 contract writer): it implements the decision table row "G1–G7 all pass" of the signed WP5 record `docs/decisions/2026-11-11-paper1-wp5-q1-state-contract.md` §4 ("Fill F2–F5, F11, F15, F16; compute F17; set `status = "FROZEN_WP5"`; re-sign this record with the values and the code commit"). It changes no field rule, threshold or decision rule of that record.

**Why a companion file (controller's choice, flagged to the reviewer).** The signed WP5 record is append-only. The values therefore live in a new decision file made from this template; the WP5 record's sign-off row "Values filled (re-sign)" is then filled by the researcher with that file's path, its SHA-256 and the `contract_sha256`. The signed record itself is not edited otherwise.

## How it is used on the rental day

Order: WP5 decision (`python -m analysis.preregistered.wp5_gates ... --winning-family <winner> --dev-fit ...`, decision `ELIGIBLE_FOR_FROZEN_WP5_AFTER_RESIGN`) → **dry run** → **re-sign** → **write the contract** → `pipeline_v4 freeze --wp5-contract`. Commands: section C.2 of `docs/plans/2026-12-09-paper1-main-rental-operator-sections-plan.md`.

1. **Dry run (Mac).** `python -m analysis.main.pipeline_v4 wp5-contract --dry-run ...` reads every value from the WP5 decision report, the DEV fit, the DEV campaign copy (and the replacement campaign copy) and prints the value rows below, filled. It writes nothing. No value comes from FINAL (FINAL is sealed and never opened by this command); DEV values may be printed.
2. **Re-sign (researcher).** Copy this template to a new decision file `docs/decisions/<date>-paper1-wp5-resign-values.md`. Replace the value rows by the printed rows exactly (never type a value by hand: the writer compares every row with the values it computes and refuses `WP5_RESIGN_VALUES_DIFFER`). Fill `code_commit` with `git rev-parse HEAD` of the checkout that ran the dry run (a JSON string, 40 hex). Fill the G1–G7 rows from the same output. The researcher signs the sign-off row (name string `Nguyen Quang Tuan (quangtuanitmo18)`, the date, a note with the quoted words of the signature). Commit the file.
3. **Write the contract (Mac).** `python -m analysis.main.pipeline_v4 wp5-contract --resign-record docs/decisions/<date>-paper1-wp5-resign-values.md ...` checks the sign-off row (`WP5_RESIGN_NOT_SIGNED` when it is empty or partial), checks every row against the recomputed values, sets `decision_record_sha256` = SHA-256 of the signed file, computes F17, validates the contract (`validate_frozen_wp5_contract`) and writes `<out>/wp5-contract.json` once. It prints only paths and SHA-256 values. That path is `MR_WP5_CONTRACT` for the freeze.
4. **Close the loop (researcher).** Fill the WP5 record's "Values filled (re-sign)" row with the decision file's path, its SHA-256 (= `decision_record_sha256`), the `contract_sha256` and the code commit.

`decision_record_sha256` and `contract_sha256` (F17) cannot be written into this file: the first is the SHA-256 of this file and the second covers the first. The writer prints both.

`freeze` then checks the contract's `release_json_sha256` and `capacity_workload_sha256` against the DEV campaign's records (`WP5_CONTRACT_RELEASE_MISMATCH`, `WP5_CONTRACT_CAPACITY_WORKLOAD_MISMATCH`), and refuses a contract labelled `synthetic` (S11) or `rehearsal` without `--rehearsal` (`WP5_CONTRACT_NOT_PRODUCTION`).

## Values (rows printed by the dry run; JSON in the third column)

Sources (code: `analysis/main/pipeline_v4.py`, `wp5_contract_values`): F2 `K` and F16 `k_origin` ← decision report `gates.G2`; F3 ← decision report `gates.G3.support` (counted on the winning kernel's fit rows, `WINNING_KERNEL_FIT_ROWS`; a provisional count refuses `WP5_SUPPORT_PROVISIONAL`); F4/F5 ← the DEV fit's winner (no `q_adm`: null and `["c_adm"]`, record 2 of 2026-12-07 §2.3); F11 ← the queue policy the freeze builds (`QueuePolicy().initial_condition`, Gap 8B option 8B-1); F15 split digests, `selection_run_ids`, `fitted_model_sha256` ← DEV fit provenance; `capacity_workload_sha256` ← the DEV scenario freeze's `raw_file_inventory["qualification/capacity-workload-main7b.json"]`; `admission_receipt_schema` ← the `admission-receipt.json` sidecar of every run of the fit; `release_json_sha256` ← SHA-256 of the DEV campaign's `manifest/release.json` (preflight's canonical copy); F16 `k_sensitivity` ← the signed set {8, 12, 16}; G1–G7 ← the decision report's outcomes; `analysis_code_hash` ← `pipeline_v4.analysis_code_hash()`.

| Field | Key | Value |
|---|---|---|
| F2 | `K` |  |
| F3 | `max_supported_c_adm` |  |
| F4 | `max_supported_q_adm` |  |
| F5 | `state_subset` |  |
| F11 | `initial_condition` |  |
| F15 | `calibration_provenance.train_split_sha256` |  |
| F15 | `calibration_provenance.selection_split_sha256` |  |
| F15 | `calibration_provenance.selection_run_ids` |  |
| F15 | `calibration_provenance.fitted_model_sha256` |  |
| F15 | `calibration_provenance.capacity_workload_sha256` |  |
| F15 | `calibration_provenance.admission_receipt_schema` |  |
| F15 | `calibration_provenance.release_json_sha256` |  |
| F15 | `calibration_provenance.decision_record_sha256` | (not in this file: printed by wp5-contract after signing) |
| F16 | `k_origin` |  |
| F16 | `k_sensitivity` |  |
| F17 | `contract_sha256` | (not in this file: printed by wp5-contract after signing) |
| G1 | `outcome.G1` |  |
| G2 | `outcome.G2` |  |
| G3 | `outcome.G3` |  |
| G4 | `outcome.G4` |  |
| G5 | `outcome.G5` |  |
| G6 | `outcome.G6` |  |
| G7 | `outcome.G7` |  |
| code | `analysis_code_hash` |  |
| code | `code_commit` |  |

G5 is a reported diagnostic here (record 2 of 2026-12-07 §1.2): it is computed on the frozen contract after the freeze, so its row normally reads `"NOT_EVALUATED"` at the re-sign. The TSV gates (G1–G4, G6, G7) are `"PASS"` whenever the decision is eligible.

## Sign-off

Format checked by machine (`wp5_contract.resign_signoff`): `| Researcher | Nguyen Quang Tuan (quangtuanitmo18) | YYYY-MM-DD | <note with "quoted words"> |`. The empty row below is refused. A rehearsal uses the stand-in signer `REHEARSAL_NOT_A_SIGNATURE` in a copy outside `docs/decisions/`; it is accepted only with `--rehearsal` and is not a signature.

| Role | Name | Date | Signature / note |
|---|---|---|---|
| Researcher | | | |
