# Paper 1: adapter from collected v3 runs to the analysis inputs (D-R4) — implementation spec (2026-11-13)

**Status: §5 choices C1–C10 SIGNED by the researcher in chat on 2026-11-13 ("Ký theo đề xuất"),
as proposed, before any real data. No code written.** Implements D-R4 of the signed record
`docs/decisions/2026-11-13-paper1-analysis-chain-defects.md` (Category A unless §5 finds a choice no
signed record fixes; the choices in §5 are listed for signature before implementation).
Branch: `feature/paper1-pre-pilot-tools`. Stop point: researcher review of this spec and
signature of §5.

## 0. Problem

The analysis reads two formats that nothing produces from real v3 output:

- **Model rows** (TRAIN, SELECTION) for `fit_length`, `fit_service`, `select_service_family`,
  `fit_s0`: `run_id, split, stage, arrival_mode, model_id, generation_mode, task_class,
  input_tokens, output_max_tokens, output_tokens, c_adm, q_adm, service_s, completed,
  state_qualified, request_id` (`service_model.py:742-813`, `:2295-2433`, `length_model.py:151-`).
- **FINAL bundles** for `evaluate_final` / `build_queue_scenario`: `run_id, model_id, stage,
  arrival_mode, generation_mode, rho_target, planned_rate_rps, split, Deadlines,
  schedule_sha256, planned_schedule[], records[], drain_evidence, transfer_mode,
  generator_limited` (`evaluate.py:232-545`, `:1106-1460`).

The v3 runner writes `raw/<run>/bundle.json` (FINAL: `sealed-final/<run>/bundle.json`) with
`outcome.request_rows` (`request_id, generation_mode, output_tokens_max, output_tokens_actual,
request_status, finish_reason, C_adm, Q_adm, W_ms, S_ms, T_ms, preemption_count,
fixed_length_achieved, state_qualified, disqualification_reasons`; `nvidia_runtime.py:4283-4307`),
one row per **sent** request including non-completed ones (`vllm_admission.join_state`
`:3961-4050`); `observations.json` adds `prompt_id`, `arrival_s`, `client_send_ns`. Prompt id,
split, family, `l_bin` and `input_tokens` come from the asset tree's measurement inventory and
prompt bank; open-loop offsets from `concrete-open-loop-schedules.jsonl`
(`nvidia_workload.py:775-806`, `:1300-1320`).

Silent defaults on the analysis side make a wrong adapter pass every check: `build_queue_scenario`
defaults `model_id` to `main7b`, `stage` to `E3`, `task_class` to `SYNTHETIC_RETRIEVAL`, a missing
`completed` to `True` (`evaluate.py:333-336`, `:1289`). The adapter therefore writes every field
explicitly and never relies on a default.

## 1. Deliverables

Location `analysis/adapter/` (new package; no edit in `src/paper1/` or `analysis/main/`):

1. `schedule.py` — `schedule_rows(asset_root, run_id) -> list[dict]`: the canonical
   `planned_schedule` rows of one run (fields in §3.2), and `schedule_sha256(rows)` =
   `analysis.main.evaluate.canonical_schedule_rows_sha256`. **The single source** both for
   `QueuePolicy.final_schedule_sha256_by_run` at freeze time and for the FINAL bundles, so the
   two hashes cannot diverge.
2. `model_rows.py` — `model_rows(campaign_dir, asset_root, *, splits, receipt, main_config)`
   -> rows of §3.1 for TRAIN or SELECTION (never FINAL), plus a report of excluded runs and
   rows, and `split_sha256(rows)` for `FreezeContext.selection_provenance`.
3. `final_bundles.py` — `final_bundles(campaign_dir, asset_root, *, freeze_receipt,
   expected_receipt_sha256, receipt, main_config, deadlines_s)` -> one bundle per FINAL run
   (§3.2). It verifies the frozen model bundle first (`load_frozen_model_bundle`) and opens
   `sealed-final/` only after that succeeds, as `evaluate_final_from_files` does.
4. CLI `python -m analysis.adapter` with `model-rows` and `final-bundles` subcommands; outputs
   written once into a new directory with a manifest (input SHA-256s: ledger, receipt, asset
   manifest, inventories, concrete schedules, main config; code commit; argv; counts).
5. Tests `tests/analysis/adapter/` on synthetic v3 campaign trees (extending
   `tests/analysis/campaign_fixture.py`), plus one test that feeds adapter output into the
   production chain (`fit_length`, `select_service_family`, `evaluate_final`) end to end.

It reuses `analysis/preregistered/campaign_rows.py` for the ledger, bundle and inventory join
(asset-manifest hash check, receipt binding, FINAL refusal), extended with an explicit
`allow_final_after_freeze` path used only by `final_bundles.py`.

## 2. Guards

- FINAL: `model_rows` refuses FINAL; `final_bundles` refuses unless the frozen-model receipt
  verifies (guardrail 7). No FINAL row is read before that check (test with a spy, as in
  `test_campaign_rows.py`).
- Every input hash is recorded; outputs are write-once; a dirty tree for `analysis/adapter`
  refuses to run (as `mix2_weights`).
- A run whose ledger or bundle status is not COMPLETE, or whose raw evidence is not CAPTURED,
  is excluded and listed (signed raw-evidence spec).
- Units: `*_ms` -> seconds by `/ 1000.0` exactly once; a test checks magnitudes.

## 3. Field mapping

### 3.1 Model rows (TRAIN, SELECTION)

| Analysis field | Source | Note |
|---|---|---|
| `run_id`, `split` | ledger (`SELECT` -> `SELECTION`) | |
| `stage`, `model_id` | bundle | |
| `arrival_mode` | main config cell (`cell_id` -> `arrival_mode`) | the bundle has none |
| `generation_mode` | request row | |
| `request_id` | request row | `{run}-measurement-{index:05d}` |
| `input_tokens` | measurement inventory row (= prompt bank, tokenizer-gate recount) | see C2 |
| `output_max_tokens` | request row `output_tokens_max`; must equal inventory | |
| `output_tokens` | request row `output_tokens_actual` | Gap 1 support enforced by `fit_length` |
| `c_adm`, `q_adm` | `C_adm`, `Q_adm` | |
| `service_s` | `S_ms / 1000` | |
| `completed` | `request_status == "COMPLETED"` and `S_ms` present | see C4 |
| `state_qualified` | request row | |
| `task_class` | see C1 | |

### 3.2 FINAL bundles

Bundle: `run_id, model_id, stage, split="FINAL", arrival_mode, generation_mode` (cell);
`workload_id` (cell; needed by D-R2); `rho_target` (config nominal load); `planned_rate_rps`
(C5); `transfer_mode` (C6); `Deadlines` = frozen `deadlines_s`; `drain_evidence` = the bundle's
drain evidence unchanged (Gap 8B; `_parse_drain_evidence` classifies it); `generator_limited`
(C7); `schedule_sha256` and `planned_schedule` from §1 item 1.

`planned_schedule` row: `phase, attempt_index, request_id, planned_offset_s, input_tokens,
output_max_tokens, task_class, generation_mode` — exactly these keys (the hash covers the whole
row). Offsets from the concrete schedule (open loop) or the inventory (`scheduled_offset_s`).

`records` row: `request_id, attempt_index, arrival_s, wait_s = W_ms/1000, service_s =
S_ms/1000, total_s = T_ms/1000, input_tokens, output_max_tokens, output_tokens, c_adm, q_adm,
generation_mode, task_class, completed` (C4, C7, C8).

## 4. Tests

- Round trip: synthetic v3 tree -> adapter -> `fit_length` / `fit_service` / `evaluate_final`
  run without error and see the values put in (e.g. `service_s` equals `S_ms/1000`).
- Schedule hash: freeze-side and FINAL-side calls give the same hash; changing one offset
  changes it; key set fixed.
- FINAL guard: no `sealed-final` read before a valid freeze receipt; wrong receipt -> refusal.
- Every field written explicitly: a test deletes each default-able key from the output and
  checks that the adapter would have written it (no reliance on `evaluate.py` defaults).
- Exclusions: PARTIAL / FAILED / RAW_CAPTURE_MISSING runs listed; non-completed and unjoined
  rows carried as `completed=False` where §5 says so.
- Units, write-once, dirty-tree refusal, determinism (byte-identical output).
- The rehearsal (`analysis/rehearsal`) gains a mode that writes synthetic data as v3 trees and
  goes through the adapter, so the whole chain is rehearsed from the runner's format.

## 5. Choices no signed record fixes (SIGNED 2026-11-13, "Ký theo đề xuất")

| # | Question | Proposal | Why it matters |
|---|---|---|---|
| C1 | `task_class` for real prompts. The contract's classes are the v2 synthetic ones (`SYNTHETIC_RETRIEVAL`, ...); real prompts have a family (F1–F5), which is not a model feature. | Constant `SYNTHETIC_RETRIEVAL` (the contract's first class) for every row, stated as "no task-class feature"; family is not added (that would be an estimator change, Category B). | A per-row value would silently add a feature; a missing value is defaulted anyway. |
| C2 | `input_tokens`: inventory / prompt bank count (tokenizer-gate recount) or the engine's `usage.prompt_tokens`? | Inventory / bank value, because `build_queue_scenario` requires records to match the schedule mark exactly; report the count of rows where usage differs. | Mismatch with the schedule is a hard refusal in `evaluate_final`. |
| C3 | Rows with N = 0 or N > M (Gap 1 contract violations). | Passed through; `fit_length` refuses them as signed ("rejected, not dropped"); the adapter reports their count first so the refusal is explained. | Keeps the signed rule; no silent drop. |
| C4 | Which rows count as `completed` for fitting and for FINAL: `request_status == COMPLETED` only, or also `S_ms` present (identity join succeeded), `state_qualified`, and for FIXED_LENGTH `fixed_length_achieved`? | `completed = COMPLETED and S_ms present`. `state_qualified` passed through (S0 uses it). FIXED_LENGTH rows with `fixed_length_achieved` false: excluded from model rows and counted. In FINAL, a COMPLETED row without `S_ms` is `completed=False` (unresolved). | Decides the denominators of every FINAL metric and the censoring bounds. |
| C5 | `planned_rate_rps`: from the concrete schedule's frozen rate (scenario freeze) or the realised rate? | Frozen planned rate from the scenario freeze (`freeze_rates_and_deadlines`), never the realised one. | The realised rate depends on the outcome. |
| C6 | `transfer_mode` for E5 (3B) bundles. | Copy the value the evaluator expects from the cell definition; to be confirmed by reading `evaluate.py` transfer logic during implementation; if the cell does not define it, stop and ask. | Wrong value changes strata (`evaluate.py:1263-1280`). |
| C7 | Scheduled measurement attempts that were never sent (`unsent_count`). | One record each with `completed=False`; bundle `generator_limited=True` if any exist. | Otherwise they vanish from the denominators. |
| C8 | `arrival_s` origin. | Seconds from the measurement origin (`observations.arrival_s`), checked against `planned_offset_s` within a tolerance that is reported, not used. | `evaluate_final` uses the schedule, not `arrival_s`, for prediction; `arrival_s` is diagnostic. |
| C9 | Output layout and the handoff's `sealed-final/{e3,e4,e5}-final.json`. | Adapter writes `evaluation-inputs/<campaign>/final/<stage>-final.json` (new directory, write-once); `OPERATOR_HANDOFF.md` is updated to point there in the implementing commit. | The handoff names files nothing creates. |
| C10 | Binding the asset tree to the campaign (the campaign does not record which tree it ran with; `campaign_rows` notes this). | Require the asset manifest SHA-256 from the release/bundle descriptor as an argument and compare; additionally compare with any asset receipt found under the campaign's `manifest/` (`nvidia_commands.py:402-430`). | Without it, a rebuilt tree can relabel prompts silently. |

## 6. Not verified (reading only)

- That every request of a run appears in `request_rows` (inferred from `join_state` iterating
  all request rows; unsent attempts are absent).
- The exact location and format of concrete open-loop schedules in a collected campaign versus
  the asset tree.
- The evaluator's use of `transfer_mode` (C6) and `generator_limited`.

## 7. Implementation notes (2026-11-13)

- C6 needed no question: the signed D9 (methodology revisions 2026-11-01) fixes Paper 1 to RQ4a,
  zero-shot transfer; `transfer_mode` is `ZERO_SHOT` for E5 and `NOT_APPLICABLE` otherwise, the
  two values `evaluate.py:1223-1245` accepts.
- C5 and offsets: both come from the verified scenario freeze
  (`<campaign>/qualification/scenario-freeze.json`, `actual_lambda_rps`, `arrival_offsets_s`,
  recomputed SHA-256 via `scenario_freeze_from_dict`). The same file gives the `main7b` deadline
  grid; every FINAL bundle carries it in s as `Deadlines`, and `evaluate_final` refuses a bundle
  whose `Deadlines` differ from the frozen `deadlines_s` (`evaluate.py:1199-1208`), which is the
  O2 equality check at FINAL time.
- C8 correction (round-trip test, then review round 1): `evaluate_final` sorts records by
  `(attempt_index, arrival_s, request_id)` and needs a number (`evaluate.py:1422-1431`); the
  observed `arrival_s` is a raw `perf_counter` value with an arbitrary zero
  (`nvidia_runtime.py:6841,6892`), not seconds from the measurement origin. Every record therefore
  carries the planned offset (`arrival_source = "PLANNED"`); the observed send lateness relative to
  the run's first send is reported per run (`max_send_lateness_s`). Order and metrics are
  unaffected (`attempt_index` is unique and sorted first).

Review round 1 (2026-11-13) fixes:

- Guardrail 7 binding: the gate carries the frozen `final_schedule_sha256_by_run`; before any
  FINAL file is read, it must equal the design hashes of this campaign's FINAL runs (keys and
  values). A frozen bundle of another campaign is refused.
- The bundle file must hash to the ledger's `bundle_sha256` (required for COMPLETE runs);
  observations are read from `bundle.outcome.observations`, never from the overwritable
  `observations.json` copy. The usage counter reads `usage.prompt_tokens`.
- `schedule-hashes --splits SELECTION` gives the open-loop SELECTION anchors that
  `evaluate_selection_adequacy` requires (`evaluate.py:4043-4051`); a planned run without
  inventory rows raises instead of being left out.
- A FINAL run excluded for its outcome refuses the conversion unless `--allow-excluded-runs` is
  given (recorded in the output manifest); `final-bundles` records the scenario-freeze SHA-256.
- Run identity comes from the campaign config (`paper1.nvidia_contract.expand_runs`), not from
  the main config by cell id: cell ids repeat across stages (`RHO075` is both OPEN-DEV and E3).
- Non-open-loop runs (SEQUENTIAL, CONCURRENCY_CAP, CLOSED_LOOP) get `planned_offset_s = 0.0`;
  the queue models are not applicable to them.
- C9 handoff edit deferred: `environment/nvidia/OPERATOR_HANDOFF.md` is pinned in
  `environment/nvidia/release.json` (line 42) and in `scripts/sync_release_hashes.py`; editing it
  now breaks the release-digest tests. It moves to the v14 source batch with the D-R1 to D-R3 fixes
  (the handoff also still describes the v2 campaigns).

Review round 2 (2026-11-13, diff of `ff00a5a`) found that the binding compared the whole frozen
map, which legitimately also holds the DEVELOPMENT open-loop SELECTION anchors, so every real
manifest would have been refused. Round 3 fix: only this campaign's planned FINAL run ids bind
(keys and values). Map entries for other runs are not rejected, because those anchors belong to
the frozen policy; the binding is therefore to the design (config, assets, scenario freeze), not
to a campaign id. A planned FINAL run absent from the ledger is now listed as excluded.
