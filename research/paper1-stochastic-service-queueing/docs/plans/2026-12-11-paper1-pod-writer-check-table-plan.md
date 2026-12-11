# Paper 1: pod-side writer → check table (before R2 run 3)

Date: 2026-12-11. Branch `feature/paper1-main-campaign-code`, base `6b23e82`. Category A, reviewer ruling
2026-12-11 item 49 (batch plan `docs/plans/2026-12-07-paper1-post-signature-batch-plan.md`, items 46, 48, 49 and
"Round 11 answers"). Model: the D5 field-set table (pod-side fixes report of 2026-12-10, point 3).

## Scope and rule

- Files: those the pod-side commands added since image 2k (release `ea14a2cf`, commit `1cffd57`) write to or
  write new fields into: `manifest/runtime-config.json`, the workload manifest (`workload/manifest.json`), the
  campaign ledger (`manifest/campaign-ledger.json`), the qualify reports (plain qualify's
  `qualification/qualification-report.json` and `qualify --model`'s start-check reports), `manifest/server-sessions.jsonl`,
  the scenario freeze (`qualification/scenario-freeze.json`) and its DEV copies in `manifest/`, the candidate main
  manifest (`candidate-main`) and the main manifest (`manifest/main-manifest.json`).
- Paths: FINAL (`nvidia-campaign-v4-final`), top-up (`nvidia-campaign-v4-dev-topup`), replacement
  (`nvidia-campaign-v4-dev-replacement`).
- A mismatch of the D5/D7 kind is a writer that adds a key a reader check forbids (exact key set or allow-list).
  Those are fixed with a test each; anything needing a choice is listed.
- Verdict: **M** matched, **F** fixed here, **L** listed (needs a choice; not fixed).
- Evidence kinds: (a) a test whose input is built by the real writer and checked by the real reader;
  (b) the real-writer trees of R2 run 2 (`scratchpad/r2run2/run/scratch/campaigns`, release `1ada8dfe`, FINAL and
  top-up seated by the production tools; read only) run through the reader on this branch; (c) reading only.

Evidence (b), run on this branch (2026-12-11): for the FINAL and the top-up trees of R2 run 2,
`validate_v4_runtime_config` (the check that refused D7) now returns without error, and the new
`v4_dev_freeze_copy_binding_refusal` returns None (both copies are the freezes the DEV main manifests seal). Before
the fix the same validator refused both trees with `RUNTIME_CONFIG_KEY_NOT_ALLOWED` (R2 run 2 outcomes).

## Table

| # | file | key / field | writer (file:symbol) | reader checks (file:symbol) | FINAL | top-up | replacement | evidence |
|---|---|---|---|---|---|---|---|---|
| 1 | runtime-config.json | `dev_scenario_freeze_path`, `dev3b_scenario_freeze_path` | `environment/nvidia/prepare-operator-inputs.py:name_dev_scenario_freezes` (I5, `744f305`) | `nvidia_commands.validate_v4_runtime_config` allow-list (called by preflight, qualify, estimate, closing-check, `qualify --model`, collect) | **F** (D7) | **F** (D7) | **F** (D7) | (a) `tests/test_d7_dev_freeze_runtime_keys.py` (real init-campaign + real name-dev + real validator, all three targets; red before: `RUNTIME_CONFIG_KEY_NOT_ALLOWED`); (b) |
| 2 | runtime-config.json | same two keys outside `DEV_FREEZE_TARGETS` | none (the writer refuses other campaigns: "reads no DEV scenario freeze in the signed pod order") | `validate_v4_runtime_config`: `RUNTIME_CONFIG_DEV_FREEZE_KEY_OUTSIDE_TARGETS` (new, named) | n/a | n/a | n/a | (a) same file, DEV with the keys added by hand; one target set, `nvidia_commands.DEV_FREEZE_TARGETS`, imported by the script |
| 3 | runtime-config.json | content of the files the two keys name | `name_dev_scenario_freezes` (byte copy of each DEV campaign's `qualification/scenario-freeze.json`, receipt to the operator's receipts dir) | before: only `v4_dev_7b_copy_refusal` (copy recomputes `freeze_sha256`; 7B parts of the two copies equal) and `v4_final_freeze_equals_dev_refusal` (campaign freeze part equals the copy part). No digest bound the copy to the DEV campaign: the DEV-3B freeze in the DEV slot passed (freeze rc 0 on the base snapshot). Now also `nvidia_commands.v4_dev_freeze_copy_binding_refusal` in `prepare_candidate_main_manifest` (freeze and candidate-main): copy `freeze_sha256` = `scenario_freeze_sha256` of `<root>/<DEV or DEV-3B>/manifest/main-manifest.json` (verified by `nvidia_evidence.verify_manifest_integrity`) | **F** | **F** | **F** | (a) `test_the_dev3b_freeze_in_the_dev_slot_is_refused`, `test_a_copy_without_a_sealed_source_manifest_is_refused`, `test_a_tampered_source_manifest_is_refused`; (b) |
| 4 | runtime-config.json | init keys (`V4_INIT_WRITTEN_KEYS`) and the signed values (`signed_runtime_values`) | `prepare-operator-inputs.py:init_campaign` step 6 | `validate_v4_runtime_config` (missing, diverging, allow-list); `nvidia_commands._cli_v4_schema_gate` | M | M | M | (a) `test_the_real_writer_output_passes_the_real_validator` (the init-written config passes before name-dev, all three); (b) |
| 5 | runtime-config.json | `condition_{a,b,c}_source_dir` | `init_campaign` only with `--condition-*-source` | allow-list refuses them in v4 (by design, comment at `V4_REHEARSAL_INIT_KEYS`) | M (the rental guide passes none) | M | M | (c) |
| 6 | runtime-config.json | `rehearsal`, `rehearsal_source_campaign_dir` | `nvidia_rehearsal` init `--rehearsal` | allowed (`V4_REHEARSAL_INIT_KEYS`) | M | M | M | existing tests (`test_v4_runtime_config_allowlist.py`) |
| 7 | workload manifest | `capacity_measurement` | `nvidia_workload` builder via init-campaign (I1, `2641385`); FINAL-only | `nvidia_workload.manifest_field_set_errors(_for_tree)` (shared by `nvidia_commands._load_verified_asset_manifest`, `_check_manifest_header_v4`, `nvidia_release.workload_assets_v2_status`) | F (D5, `002a47c`) | M (no block; refused if present) | M (no block; refused if present) | (a) `tests/test_d5_manifest_field_set.py`; R2 run 2: FINAL plain qualify QUALIFIED |
| 8 | workload manifest | `files` map | same builder | `nvidia_campaign._verify_export_workload_chain` (freeze pin → manifest → the two inventories; reads two keys of `files`, not an exact set) | M | M | M | (c); DEV/DEV-3B exports PASS in R2 run 2 |
| 9 | campaign ledger | run entries (`status`, `reason`, `attempts`, ...) | `nvidia_campaign.CampaignRunner._write_ledger` (collect) | `per_model_block_open_runs`, `nvidia_replacement.v4_dev_complete_refusal` / `_replacement_eligibility_refusal`, export (`export_campaign_archive`), `pipeline_v4` F13 | M (no exact key-set check on a ledger entry: grep of `set(entry)`/`set(e)` in `src/paper1`, `analysis/main/pipeline_v4.py`) | M | M | (c); DEV ledger read by the R2 run 2 resume check and Mac side |
| 10 | qualify report (plain) | `qualification-report.json` | `nvidia_commands._run_qualify_cmd` | `qualification_report_from_dict`; freeze; FINAL "qualifies on itself" (`52539e1`) | M | M | M | R2 run 2: FINAL and top-up plain qualify PASS, their freezes PASS |
| 11 | qualify report (`--model`) | `final-start-capacity-<m>.json` (`final_block_may_start`), `topup-start-capacity-<m>.json` (`topup_collect_may_start`), `replacement-start-capacity-<m>.json` (`replacement_collect_may_start`) | `nvidia_capacity_qualification` report builders (`9a574d6`), written by `_run_qualify_model_cmd` | `nvidia_commands.per_model_block_refusal` (schema, `model_id`, the role's key); `pipeline_v4._replacement_start_may_collect` and the top-up gate (`TOPUP_START_CHECK_FILE`/`_SCHEMA`) | M (names and schemas are the same strings on both sides) | M | M | `tests/test_final_start_per_model_qualify.py` (FINAL, TOPUP); `tests/test_nvidia_v4_replacement.py` (REPLACEMENT). Not run end to end: R2 run 2 stopped at D7 before `qualify --model` wrote a report |
| 12 | server-sessions.jsonl | `schema`, `seq`, `event`, `command`, `model_ids`, `boot_id`, `utc` (+ `report`, `report_sha256`) | `nvidia_commands.append_server_session` / `record_server_session_if_per_model` (preflight, qualify, closing-check, collect, `qualify --model`) | `read_server_sessions` (schema, `seq` sequence only); `per_model_block_refusal` (last event, model, report name and SHA-256, boot id) | M | M | M | `tests/test_final_start_per_model_qualify.py`. Not shown end to end (D7 stopped R2 run 2 first) |
| 13 | server-sessions.jsonl | which campaigns write it | `per_model_start_role` returns FINAL, TOPUP **and REPLACEMENT** | the comment above `SERVER_SESSIONS_NAME` and `test_per_model_role_is_final_v4_and_topup_only` say "FINAL v4 and top-up" | — | — | **L** (wording only: the code includes the replacement, batch plan I3; no refusal; the comment/test name is out of date. Not changed: no mismatch of the D5/D7 kind) | (c) |
| 14 | scenario freeze | per-model calibration provenance (`calibration_config_sha256`, namespaced capacity inventories) | `prepare_candidate_main_manifest` → `nvidia_calibration.freeze_rates_and_deadlines` (A', `84a87ff`, `b7474c3`) | `nvidia_evidence` provenance check (`set(cal) != set(V4_CALIBRATING_CAMPAIGNS)`, entry keys exactly `{source_campaign_id, config_sha256, runtime_sha256}`), written and checked by the same functions | M | M | M | (a) `tests/test_nvidia_v4_three_campaign_freeze.py`, `test_nvidia_v4_topup.py`, `test_nvidia_v4_replacement.py` (real freeze command on ThreeCampaigns trees); R2 run 2: FINAL and top-up freeze PASS |
| 15 | scenario freeze copies | `manifest/dev-scenario-freeze.json`, `manifest/dev3b-scenario-freeze.json` | `name_dev_scenario_freezes` | rows 1-3 | F | F | F | rows 1-3 |
| 16 | candidate main manifest | the manifest `freeze` and `candidate-main` both sign | `prepare_candidate_main_manifest` (one function, ruling R13), `prepare-operator-inputs.py:_run_candidate_main_mode` | approvals' `manifest_sha256` = rebuilt candidate in `_run_freeze_cmd` | M (same builder both sides); the new binding check runs in it, so `candidate-main` refuses a bad copy too | M | M | (a) `final_named` fixture tests; R2 run 2 freezes PASS |
| 17 | main manifest | `scenario_freeze_sha256`, `config_sha256`, `calibration_config_sha256`, ... | `nvidia_evidence.build_main_manifest` (freeze) | `nvidia_evidence.verify_manifest_integrity` (recomputes `manifest_sha256`; no exact top-level key set), collect; new reader: `v4_dev_freeze_copy_binding_refusal` reads the DEV and DEV-3B main manifests | M | M | M | (a) row 3 tests (real DEV/DEV-3B main manifests from the real freeze); (b) |
| 18 | e3 sizes record (not in the brief's list; written by a post-2k tool) | `manifest/e3-final-sizes.json` | `prepare-operator-inputs.py:install_e3_sizes` | FINAL freeze (`[final_sample_size]` record digest) | M | n/a | n/a | (a) `tests/test_prepare_operator_inputs_copy_steps.py::test_the_three_tools_seat_final_and_its_freeze_passes` |

Counts (18 rows): matched 12 (rows 4, 5, 6, 8, 9, 10, 11, 12, 14, 16, 17, 18); fixed here 4 (rows 1, 2, 3, 15);
fixed before this batch 1 (row 7, D5); listed 1 (row 13).

## What is not shown here

- The replacement path end to end: the T3 harness cannot produce the replaceable loss (reviewer ruling 2026-12-11
  item 50 (D6)); rows 1-4 and 11-12 are shown for the replacement by unit tests and the real-writer test of row 1
  only.
- `qualify --model`, the sealed collect and S6 closing-check on a tree seated by the production tools (rows 11-12):
  R2 run 2 stopped at D7 before them. They are the next run's to show (fast chain, point 4 of the D7 brief, or
  R2 run 3).
