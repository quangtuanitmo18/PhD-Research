# Paper 1: FINAL-dependent branches and campaign v4 FINAL (table, batch plan item 55 (4))

Date: 2026-12-15. Requested by the reviewer's round-16 ruling, item 55 (4) (batch plan
`docs/plans/2026-12-07-paper1-post-signature-batch-plan.md`, "Round-16 answers"): before R2 run 4, every
FINAL-dependent branch on collect -> stop-owned -> stage closing -> closing-check -> export -> verify-copy, and on
the analysis side from the sealed digest to evaluate: location, what it does, how a campaign v4 FINAL is handled,
and whether that matches the signed rules.

Rule the v4 FINAL handling is checked against: sample-size record 2026-12-04 §6A.1 C1/C2 and decision (e) (the model
freezes come after the sealed FINAL collect and its export; a v4 FINAL main manifest carries no model-freeze key),
§6A.1 C4 (the 3B receipt is not sealed into any main manifest), §6A.3 / §6A.9 (sealed-final layout, one opening
log), record 1 of 2026-12-07 §9 (FINAL qualifies on itself, per-model blocks).

Line numbers are those of commit fcf9752 (D8 4f2ab34, D9 0d3571b, D10 fcf9752; round 16). "Verified" names a
test or a run; everything else is read from the code.

## Result

**Rows: 33 (27 pod side, 6 analysis side). Match: 31. Do not match: 2 (rows P10 and P14).**

**Update 2026-12-15 (later the same night):** P10 and P14 are fixed as Category A, decided overnight by the controller under the researcher's delegation, for reviewer re-check. P10: `v4_e5_receipt_refusal` returns None for a v4 FINAL (shared `v4_final_contract`) and collect passes it only the block's runs. P14: `init-campaign --frozen-model-bundle` refuses a v4 FINAL (`FROZEN_MODEL_BUNDLE_REFUSED_V4_FINAL`) before anything is created. Tests: `tests/test_v4_final_collect_model_freeze.py` (in-image list) and `tests/test_final_qualifies_on_itself.py`. With these, all 33 rows match. Per the round-16 brief, the two rows are listed and not
fixed; the interim re-sync and the tiny byte-compare were not run. Both need a ruling.

- **P10 (blocks R2 run 4):** `collect` of a v4 FINAL refuses every block (`--model main7b` and `--model external3b`)
  in `v4_e5_receipt_refusal`, because the FINAL config has E5 runs and the gate demands
  `model_freeze_receipt_sha256_external3b` in the main manifest, which the v4 FINAL manifest build and check refuse
  (C2, C4). Same class as D8. Verified by running (scratch probe, not committed): with the session check, the
  `e3-final-sizes` config gate and the per-model `qualify --model` gate replaced on a FINAL seated and frozen by the
  production `freeze` (`tests/v4_three_campaign_fixture.ThreeCampaigns`), both blocks stop with "the main manifest
  does not seal model_freeze_receipt_sha256_external3b; E5 runs need the 3B model freeze before the scenario freeze";
  with this gate also replaced, both reach the next check (`v4_measurement_schedule_refusal`). The gate passes `runs`
  (all FINAL runs) rather than the block's runs, so the 7B block is refused too.
- **P14 (not on the rental path):** `prepare-operator-inputs.py init-campaign --frozen-model-bundle` verifies and
  installs a 7B DEV model-freeze bundle into `manifest/frozen-models-main7b/` of any campaign, a v4 FINAL included,
  before the FINAL collect (against C1/C2). No v4 code reads it after D8, and neither the operator sheet nor the
  rehearsal driver passes the flag; it would ride in the FINAL export.

## Pod side

| # | Step | Location | What it does | v4 FINAL handling | Match |
|---|---|---|---|---|---|
| P1 | freeze (manifest build) | `src/paper1/nvidia_commands.py:8478-8489` | FINAL: shared calibration digest must equal the FINAL contract | all FINAL; v4 provenance via `v4_verdict` (option A', `:8099`) | yes |
| P2 | freeze (manifest build) | `nvidia_commands.py:8518-8547` | model-freeze receipt and evidence of a FINAL | `v4_final = v4_final_contract(...)`: none resolved, a named receipt refused (D8 (1)); v2/v3 FINAL verify the bundle | yes (verified: `tests/test_nvidia_v4_freeze_estimate_e2e.py`) |
| P3 | freeze (manifest build) | `nvidia_commands.py:8639-8656` | FINAL (and top-up/replacement) freeze binds the DEV freeze copy and equals the DEV scenario freeze | shared `v4_final` (round 16) | yes |
| P4 | freeze (manifest build) | `nvidia_commands.py:8657-8665` | E5-bearing FINAL: the DEV 7B copy must be present | shared `v4_final` (round 16) | yes |
| P5 | freeze (command) | `nvidia_commands.py:8728-8736` | same E5 copy refusal before the freeze runs | `v4_final_contract(frz_cfg.resolved_contract_mode, ...)` (round 16) | yes |
| P6 | freeze (seating) | `nvidia_commands.py:7926-7937` | FINAL freeze seats both DEV capacity reports | v4 only (guarded by `is_v4_campaign`) | yes |
| P7 | manifest check / build | `src/paper1/nvidia_evidence.py` `verify_manifest_integrity` (`v4_final = v4_final_contract(...)`), `build_main_manifest` (same) | a v4 FINAL manifest carrying any of `model_freeze_receipt_sha256`, `model_freeze_evidence`, `model_freeze_receipt_sha256_external3b` is refused; non-v4 FINAL requires the receipt and evidence | the one shared predicate (round 16 moved it here; `nvidia_commands` re-exports it) | yes (verified: `tests/test_nvidia_evidence.py`, `tests/test_v4_final_collect_model_freeze.py`) |
| P8 | collect | `nvidia_commands.py:6846` (`v4_collect_session_refusal`) | v4 FULL_STUDY never collected; v4 FINAL starts its own server | v4 FINAL-specific | yes (verified: `tests/test_nvidia_v4_sealed_final_path.py`) |
| P9 | collect | `nvidia_commands.py:9033-9110` | FINAL: shared calibration reuse checked before collect | v4 branch inside `_verify_cli_shared_calibration_reuse` (`:8099`, option A') | yes (D8 test reaches the session check past it) |
| P10 | collect | `nvidia_commands.py:9282-9287`, `v4_e5_receipt_refusal` `:7054-7085` | E5 runs need the 3B receipt sealed in the main manifest | **demands `model_freeze_receipt_sha256_external3b`, which P7 refuses for v4 FINAL (C2) and C4 removes from every main manifest; gets all FINAL runs, so both blocks are refused** | **no** (verified by the scratch probe above) |
| P11 | collect | `nvidia_commands.py:9111-9146` | FINAL model freeze at collect | v4 FINAL: none resolved, a carried receipt/evidence refused (D8); v2/v3 FINAL unchanged | yes (verified: `tests/test_v4_final_collect_model_freeze.py`) |
| P12 | collect | `nvidia_commands.py:9125` | `allow_sibling_fallback=not is_v4_campaign(...)` | unreachable for v4 FINAL since D8 (inside the v2/v3 branch); kept, v2/v3 unchanged | yes |
| P13 | collect | `nvidia_commands.py:9147-9151`, `v4_final_session_paths` `:6816` | FINAL session logs under the seal | shared predicate | yes (verified: `tests/test_nvidia_v4_sealed_final_path.py`) |
| P14 | init-campaign (operator tool) | `environment/nvidia/prepare-operator-inputs.py:1336-1356` | `--frozen-model-bundle`: verify a 7B freeze bundle and copy it into `manifest/frozen-models-main7b/` | **no v4 handling: accepted for a v4 FINAL, against C1/C2; inert after D8** | **no** |
| P15 | collect | `nvidia_commands.py:9182-9205` | `v4_final_config_refusal` (signed FINAL config, `e3-final-sizes`), top-up before FINAL | v4-specific | yes |
| P16 | collect | `nvidia_commands.py:9264-9280` | per-model block after that model's `qualify --model` | v4 FINAL and top-up | yes (verified: `tests/test_final_start_per_model_qualify.py`) |
| P17 | collect | `nvidia_commands.py:9431`, `:9491`, `:10202` | KV sampler and runner: FINAL files under `sealed-final/` | by split | yes |
| P18 | collect (writer) | `src/paper1/nvidia_campaign.py:2071-2074` | FINAL run bundle under `sealed-final/`; v4 FINAL has no `runs/` mirror | v4 by id prefix | yes (verified: `tests/test_nvidia_v4_sealed_final_path.py`) |
| P19 | collect (writers) | `nvidia_campaign.py:1183`, `:1299`, `:1939`; `nvidia_runtime.py:8052`; `nvidia_spool.py:307`; `nvidia_raw_evidence.py:1092` | `sealed-final` vs `raw` target by split | by split, v4 like v2/v3 | yes |
| P20 | stop-owned | `nvidia_commands.py:10901-10927`; `nvidia_runtime.py:3070` (`stop_owned_campaign`), `:3022` (`stop_lifecycle_servers`), `:3118` | stop owned processes and lifecycle servers; seal left-over Condition C sessions | no FINAL-dependent branch; reads the runtime config only | yes |
| P21 | stage closing | `prepare-operator-inputs.py:314-348`, `:511-513` | `stage --scope closing` bound to the verified qualification report; transition from qualify or estimate | v4 FINAL qualifies on itself: qualify -> closing (record 1 §9) | yes (verified: `tests/test_prepare_operator_inputs_closing_stage.py::test_final_shaped_closing_from_qualify`) |
| P22 | closing-check | `nvidia_commands.py:5300-5305` | runs only in a v4 campaign with contract mode FINAL | v4 FINAL only | yes (verified: `tests/test_nvidia_v4_closing_check.py`) |
| P23 | closing-check | `nvidia_commands.py:5199-5230` | after each model's last FINAL run, no launcher lock | v4 FINAL ledger | yes |
| P24 | closing-check | `nvidia_commands.py:5505` (`role == "FINAL"`) | FINAL's own labelled CAPACITY_MEASUREMENT set; opening value from the DEV opening campaign | v4 FINAL | yes |
| P25 | export | `nvidia_campaign.py:2877-2889` (`_validate_ledger_and_runs_for_transfer`) | each run's bundle looked up under `sealed-final/` (FINAL) or `raw/` | by split; v4 FINAL has no `runs/` mirror and is not asked for one | yes |
| P26 | export | `nvidia_campaign.py:3165-3205` | inventory of every member (incl. `sealed-final/`), admission defects, vLLM log truncation (FINAL included) | split-independent | yes |
| P27 | verify-copy | `nvidia_campaign.py:3317-3530` | copy receipt v2: `archive_sha256`, `export_inventory_sha256`, `source_ledger_sha256` | split-independent; read by A1 and A3 | yes |

## Analysis side

| # | Step | Location | What it does | v4 FINAL handling | Match |
|---|---|---|---|---|---|
| A1 | sealed digest | `analysis/preregistered/sealed_final.py:219-231` (`digest` command), `:68` | D over the `sealed-final/` members of the export inventory, checked against the copy receipt | v4 only (sealed layout) | yes |
| A2 | 7B freeze | `analysis/main/pipeline_v4.py:2067-2123` | the 7B freeze receipt carries D (§6D.2 a) | after the sealed export (C1) | yes |
| A3 | sealed gate | `analysis/preregistered/campaign_rows.py:193-305` | receipt (A1/P27 keys), inventory, D, 7B and 3B freezes committed to D, O2 (`_check_o2`, `:255`), extracted tree, per-model schedules, ledger, then the opening line | v4 only (refuses other ids, `:226`) | yes (verified: `tests/analysis/test_sealed_final_gate.py`, incl. `[o2]` before the log line) |
| A4 | rows | `campaign_rows.py:536-543` (`load_rows`) | FINAL rows only through the sealed gate of this ledger | v4 by ledger id | yes |
| A5 | v3 gate | `campaign_rows.py:96` (`open_final_gate`) | v3 frozen-bundle gate | not usable for v4 (A4 refuses a v4 FINAL without the sealed gate) | yes |
| A6 | evaluate | `pipeline_v4.py:4979-5015`, `_evaluate_pre_opening_checks` `:5019` | refusals needing no FINAL content (G5 receipt, 3B deadlines = O2 for 3B, lambda-cap, S7/M8 inputs, `--out`) before the gate opens; then bundles, scoring; DEV rows re-read via `_dev_rows_of_provenance` (FEWER block recomputed also without a replacement campaign, D10) | v4 | yes |

## Not covered by this table

- Steps after the measurement-schedule check of `collect` (server start, warm-up, runner) were not probed for v4 FINAL
  here: R2 run 3 stopped before them (D8) and P10 stops them now. R2 run 4 is their first exercise.
- The rows are read from the code except where a test or the probe is named.
