# Paper 1: `paper1.*` modules the v4 analysis chain reaches, and which the analysis code hash covers

Date: 2026-12-09. Branch `feature/paper1-main-campaign-code`. Category A, reviewer ruling 2026-12-09 Q42/Q43
(batch plan `docs/plans/2026-12-07-paper1-post-signature-batch-plan.md`, items 40, 42, 43 and "Round 8 answers").
For the reviewer before G1.

## Scope and rule

- Chain: the 8 v4 entry points of `tests/analysis/test_source_inventory_v4.py` (`analysis/main/pipeline_v4.py`,
  `analysis/main/evaluation_v4.py`, `analysis/adapter/{model_rows,selection_bundles,final_bundles}.py`,
  `analysis/preregistered/{wp5_gates,coverage_gates_v4,h1b_scv1}.py`) and every `analysis.*` / `paper1.*`
  module they import, at any depth, inside function bodies too (AST scan). It reaches 33 `src/paper1` modules
  outside `REQUIRED_ANALYSIS_SOURCE_FILES`: the 32 of the Q40 scan plus `nvidia_replacement` (new, Q43).
- Mechanical rule (Round 8): **COVERED** when a function's return value or a constant of the module enters a
  number, a conclusion, a row filter or a hash of the analysis output (at least `nvidia_contract`,
  `nvidia_calibration`, `storage` and the new replacement module); **EXEMPT_GUARD_IO** only for refusal guards
  and write-once IO; **TRANSITIVE_ONLY** for modules pulled in by imports whose functions the chain never calls.
  A genuinely unclear case is COVERED (conservative) and listed under "Questions".
- Method: the chain's direct `paper1` call sites (all lazy imports) were read, then the static call closure of
  each called function across `src/paper1` was taken (same-module calls and names imported from `paper1`
  modules, top level or in the function body). Inferred from reading code, not from a run trace.

Direct call sites of the chain (file:line, symbol):
`analysis/main/service_model.py:67` `storage._rename_no_replace`;
`analysis/adapter/common.py:27` `nvidia_contract.expand_runs/load_campaign` (`run_plans`);
`analysis/adapter/common.py:54` `nvidia_calibration.scenario_freeze_from_dict` (`load_scenario_freeze`);
`analysis/main/evaluate.py:6484` `nvidia_contract.expand_runs`;
`analysis/main/pipeline_v4.py:758` `nvidia_replacement.{REPLACEMENT_LOST_ACCEPTED, REPLACEMENT_NOT_REPLACED_REASON, replaceable_dev_runs, replacement_plan}` (`fewer_selection_runs_v4`);
`analysis/main/pipeline_v4.py:4155`, `analysis/preregistered/{wp5_gates.py:660, coverage_gates_v4.py:193, h1b_scv1.py:179, diagnostics_v4.py:303, s7_capacity_sensitivity.py:395, measurement_report_v4.py:693}` `nvidia_rehearsal.analysis_guard`;
`analysis/preregistered/{wp5_gates.py:714, coverage_gates_v4.py:214}` `nvidia_raw_evidence.write_once`;
`analysis/preregistered/measurement_report_v4.py:540` `nvidia_raw_evidence.{admission_segment_problems, admission_session_label, admission_session_status, admission_session_traces}`;
`analysis/preregistered/measurement_report_v4.py:513` `nvidia_runtime.VLLM_LOG_TRUNCATION_MARKER`.
Added 2026-12-11 (Q44, item 48 (b)): `nvidia_replacement._repo_root` → `nvidia_release.release_root`, reached from `replacement_plan`, `pipeline_v4.dev_config_campaign_copy_check` and `pipeline_v4.release_json_check`.

## Table

| module (`src/paper1/`) | what the chain uses | class | reason |
|---|---|---|---|
| `nvidia_contract.py` | `load_campaign`, `expand_runs` (adapter `common.run_plans`, `evaluate.py:6484`); via `nvidia_replacement`: `v4_cell_table`, `Split`, `V4_REPLACEMENT_CELLS/STAGE/SEEDS/CAMPAIGN_ID` | COVERED | run plans and the replaceable-run set are row filters and numbers of the output (reviewer minimum) |
| `nvidia_calibration.py` | `scenario_freeze_from_dict` (adapter `common.load_scenario_freeze`) | COVERED | the freeze's capacities, deadline grids and schedules enter the fit and evaluation (reviewer minimum) |
| `storage.py` | `_rename_no_replace` (`service_model.py:67`, used at `service_model.py:4574`) | COVERED | reviewer minimum; by the mechanical rule alone it would be write-once IO (see Questions) |
| `nvidia_replacement.py` | `REPLACEMENT_LOST_ACCEPTED`, `REPLACEMENT_NOT_REPLACED_REASON`, `replaceable_dev_runs`, `replacement_plan` (`pipeline_v4.fewer_selection_runs_v4`) | COVERED | decides which lost SELECTION runs are replaced or reported as FEWER_SELECTION_RUNS (row filter, conclusion; reviewer minimum) |
| `nvidia_campaign.py` | `RERUN_AUTOMATIC_REASONS` (via `nvidia_replacement._replacement_eligibility_refusal`), `SEALED_FINAL_LOG_SUBDIRS` (via `nvidia_raw_evidence.admission_session_traces`) | COVERED | constants that filter which runs are replaceable and which traces the measurement report scans |
| `nvidia_raw_evidence.py` | `admission_segment_problems`, `admission_session_label/status/traces` (`measurement_report_v4.py:540`); `write_once` (gate CLIs) | COVERED | return values become the measurement report's `segment_problems`, `admission_sessions` and `failures` (conclusions); `write_once` alone would be IO |
| `nvidia_runtime.py` | `VLLM_LOG_TRUNCATION_MARKER` (`measurement_report_v4._vllm_logs_truncated`) | COVERED | the constant decides which vLLM logs the report lists as truncated (a conclusion) |
| `vllm_admission.py` | `load_admission_seal`, `verify_collector_trace`, `collector_receipt_path`, `_read_regular` (via the `nvidia_raw_evidence` admission functions) | COVERED | their results set each admission session's status and segment problems in the measurement report (see Questions) |
| `nvidia_evidence.py` | `normalize_warmup_timeouts`, `verify_scenario_freeze` (via `nvidia_calibration.scenario_freeze_from_dict`); `count_raw_itl_anomalies` (`train_only_report_v4`, 6B-2, since 2026-12-11) | COVERED | unclear: `verify_scenario_freeze` is a refusal guard, but `normalize_warmup_timeouts` shapes a field of the freeze object the chain holds; conservative (see Questions) |
| `nvidia_rehearsal.py` | `analysis_guard` (pipeline_v4 and the gate/report CLIs) | EXEMPT_GUARD_IO | refuses rehearsal/real mismatches and outputs outside `~/paper1-results/rehearsal/`; returns None, calls no other project module |
| `nvidia_commands.py` | nothing (reached only through lazy imports in functions the chain never calls: `nvidia_raw_evidence.py:523` raw-evidence rebuild, `nvidia_calibration.py:1480` skeleton loader) | TRANSITIVE_ONLY | after Q43 the chain imports the replacement rule from `nvidia_replacement`; no `nvidia_commands` function runs in the chain |
| `arrow_schemas.py` | nothing | TRANSITIVE_ONLY | top-level import of `storage` (`storage.py:19`); the chain calls only `storage._rename_no_replace`, which uses no other module |
| `artifacts.py` | nothing | TRANSITIVE_ONLY | top-level import of `storage` (`storage.py:20`); no function called |
| `backends/base.py` | nothing | TRANSITIVE_ONLY | top-level import of `nvidia_runtime` and `backends/openai_stream`; the chain uses one `nvidia_runtime` constant only |
| `backends/openai_stream.py` | nothing | TRANSITIVE_ONLY | lazy imports in `nvidia_commands` functions (pod-side streaming client) that the chain never calls |
| `budget_writer.py` | nothing | TRANSITIVE_ONLY | top-level import of `nvidia_runtime`; no function called |
| `engine_event_source.py` | nothing | TRANSITIVE_ONLY | lazy import in an `nvidia_release` function the chain never calls |
| `generation_evidence.py` | nothing | TRANSITIVE_ONLY | top-level import of `nvidia_runtime` and `backends/openai_stream`; no function called |
| `nvidia_capacity_cl.py` | nothing | TRANSITIVE_ONLY | lazy import in `nvidia_capacity_qualification` (pod-side closed-loop qualification) |
| `nvidia_capacity_qualification.py` | nothing | TRANSITIVE_ONLY | lazy imports in `nvidia_commands` functions; `pipeline_v4` names its reason strings as its own constants |
| `nvidia_feasibility.py` | nothing | TRANSITIVE_ONLY | lazy imports in `nvidia_commands` functions (pod-side feasibility) |
| `nvidia_qualification.py` | nothing | TRANSITIVE_ONLY | lazy imports in `nvidia_campaign` / `nvidia_commands` functions the chain never calls |
| `nvidia_release.py` | `release_root` only, since Q44 (`nvidia_replacement._repo_root`, called by `replacement_plan` in `pipeline_v4.fewer_selection_runs_v4`, by `pipeline_v4.dev_config_campaign_copy_check` and by `pipeline_v4.release_json_check`); `service_model.py:69` names `src.paper1.nvidia_release` only as an ImportError fallback | EXEMPT_GUARD_IO (reasoned exemption, reviewer ruling 2026-12-11 item 48 (b) option (ii); was TRANSITIVE_ONLY) | `release_root` only locates the release tree (`PAPER1_RELEASE_ROOT`, else the checkout, else `RELEASE_ROOT_NOT_FOUND`); the content of the file it locates is bound by the `file_digests` check (`nvidia_replacement._recorded_dev_config_sha256`) and by the DEV campaign's config copy (`pipeline_v4.dev_config_campaign_copy_check`, item 48 (b) (ii)); every other function is a lazy import the chain never calls |
| `nvidia_spool.py` | nothing | TRANSITIVE_ONLY | lazy imports in `nvidia_campaign` / `nvidia_commands` functions (safety-copy spool, pod-side) |
| `nvidia_timing_prior.py` | nothing | TRANSITIVE_ONLY | lazy imports in `nvidia_commands` functions (pod-side timing prior) |
| `nvidia_workload.py` | nothing | TRANSITIVE_ONLY | lazy imports in `nvidia_calibration` / `nvidia_commands` functions the chain never calls |
| `pilot_config.py` | nothing | TRANSITIVE_ONLY | top-level import of `pilot_workload`; no function called |
| `pilot_workload.py` | nothing | TRANSITIVE_ONLY | lazy imports in `nvidia_contract` / `nvidia_release` functions the chain never calls (`load_campaign`, `expand_runs` do not) |
| `protocol.py` | nothing | TRANSITIVE_ONLY | top-level import of `pilot_config`; no function called |
| `records.py` | nothing | TRANSITIVE_ONLY | top-level import of `backends/base` and `backends/openai_stream`; no function called |
| `telemetry.py` | `parse_vllm_metrics` (`wp5_attest.client_only_check`, G1 (d)), since 2026-12-11 | COVERED (was TRANSITIVE_ONLY; reviewer ruling 2026-12-11 round 10 Q47 (5)) | its qualification of each kernel-fit row's `raw_metrics` decides the G1 (d) count of `CLIENT_ONLY` rows, an input of the WP5 decision |
| `tokenization.py` | nothing | TRANSITIVE_ONLY | top-level import of `nvidia_workload` and `pilot_workload`; no function called |
| `workload.py` | nothing | TRANSITIVE_ONLY | top-level import of `backends/base` and `backends/openai_stream`; no function called |

Counts: COVERED 9, EXEMPT_GUARD_IO 2, TRANSITIVE_ONLY 22 (33 rows). Update 2026-12-11 (reviewer ruling 2026-12-11 item 48 (b), option (ii)): `nvidia_release.py` moved from TRANSITIVE_ONLY to a reasoned exemption (EXEMPT_GUARD_IO, `release_root` only), because Q44 made the chain call `nvidia_release.release_root` through `nvidia_replacement._repo_root`; the scan test's allow-list carries the same class and reason. Update 2026-12-11 (wp5-attest and the Gap 1/6B TRAIN-only report, reviewer ruling 2026-12-11 round 10 Q47 (5) and round 13): `telemetry.py` moved from TRANSITIVE_ONLY to COVERED (`wp5_attest` G1 (d) calls `parse_vllm_metrics`); `nvidia_evidence.py` stays COVERED and now also gives `count_raw_itl_anomalies` (the TRAIN-only report's 6B-2 section). Counts: COVERED 10, EXEMPT_GUARD_IO 2, TRANSITIVE_ONLY 21 (33 rows). The analysis entry points gain `analysis/preregistered/wp5_attest.py` and `analysis/preregistered/train_only_report_v4.py`; with `analysis/preregistered/length_checks.py` they are in `REQUIRED_ANALYSIS_SOURCE_FILES`.

## Enforcement

- `analysis/main/service_model.py` `REQUIRED_ANALYSIS_SOURCE_FILES` gains the 9 COVERED modules.
- `tests/analysis/test_source_inventory_paper1_v4.py`: every `analysis.*` / `paper1.*` module the 8 entry points
  reach (AST, function bodies included, transitive) is in the inventory or in the test's allow-list, whose
  entries carry the class (EXEMPT_GUARD_IO / TRANSITIVE_ONLY) and the reason of this table; anything else is red,
  and a stale allow-list entry (no longer reached, or now in the inventory) is red too.

## Questions for the reviewer

1. `storage` is COVERED because the ruling names it; by the mechanical rule alone its one used function
   (`_rename_no_replace`) is write-once IO. Keep it COVERED?
2. `vllm_admission` and `nvidia_evidence` are large pod-side modules. They are COVERED conservatively: the first
   because the measurement report's admission-session status comes from its seal/trace verification; the second
   because `normalize_warmup_timeouts` shapes a field of the freeze object. Any change to either now moves the
   analysis code hash. Accept, or narrow (for example by moving the few functions into small modules as Q43 did)?
3. `measurement_report_v4` is reached from the 8 roots (its outputs are integrity reports, "visible, never
   blocking"). If its integrity rows are not "analysis output" under the rule, `nvidia_runtime`,
   `vllm_admission` and most of `nvidia_raw_evidence` would move to EXEMPT_GUARD_IO.
