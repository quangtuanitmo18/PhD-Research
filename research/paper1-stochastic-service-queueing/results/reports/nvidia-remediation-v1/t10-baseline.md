# Task T10 Pre-Implementation Baseline & Counterexample Inventory (`T10.0`)

**Date:** 2026-10-27
**Task:** `T10` — Hierarchical Uncertainty, Paired Block Resampling, Tail/Censoring Guards, Adequacy Gates, and Paired Cluster-Resampled Model B Gate (`R20`)
**Implementation Plan:** `docs/plans/2026-10-26-t10-hierarchical-uncertainty-adequacy-implementation-plan.md`
**SDD Directory:** `/Users/quangtuan/Workspace/University/PhD/.worktrees/paper1-wp0-wp1/.superpowers/sdd/2026-10-27-t10-hierarchical-uncertainty/`
**Git HEAD:** `1fdec1afa06f303742ef4fa4b3ec9b8defa7aa10`

---

## 1. Prerequisite Verification: T9 External Acceptance

- **T9 Closeout & Round-3 Fix Verification:** T9 (`T9.0`–`T9.6`) plus the Round-3 `mc_quantile_spread` aggregation fix (`task-t9-r2-to-r3.diff`, `89 passed` in `tests/analysis` + `76 passed` in release/operator suites) was verified and externally accepted before initiating `T10`.
- **Approved Design Decisions (`D1`–`D10`):** All 10 design decisions in §8 of `docs/plans/2026-10-26-t10-hierarchical-uncertainty-adequacy-implementation-plan.md` are approved for implementation.

---

## 2. Pre-Edit Baseline Snapshot & File SHA-256 Hashes

All files scheduled for modification in `T10` were snapshotted verbatim to `.superpowers/sdd/2026-10-27-t10-hierarchical-uncertainty/baseline-files/` and recorded in `baseline-sha256.json` before any code edits.

### 2.1 Files in Scope for Editing (`edited_files`)

| File | Pre-T10 SHA-256 |
|---|---|
| `analysis/main/evaluate.py` | `730e4b939eb1c3ec42a4a58c2c308a4c58b507dc2f768bac7af3d68adc8b23cd` |
| `analysis/main/service_model.py` | `ee1b6cbca23a020c7f982209b8e11feb8444d1c18062a173a26eea931d9e610c` |
| `tests/analysis/test_evaluation.py` | `11716494cb1977a196ddf305bf8435ee283ba6cf4989cdd4a1407247f6c3d0c5` |
| `tests/analysis/test_service_models.py` | `8f3c7dacfe45e62f152df4f373abf03aa22d94a6e4894d60a0b9dc239602dbe4` |
| `src/paper1/nvidia_release.py` | `8791c801b4a3cef98d2d188f998917509bdc85ed4a6d62e5beebfa2a4aaa8ccc` |
| `environment/nvidia/release.json` | `dc65811e5bd61e921fd8a006059b35ffbcd764f380ee41fe5ecdb594720978dc` |
| `docs/plans/2026-10-16-paper1-nvidia-review-remediation-plan.md` | `47246e68f7ee25e4726db4d07824a215406176fa2b92bab969236560a4884f96` |

### 2.2 Read-Only Modules & Tests (`read_only_files`)

| File | SHA-256 (Must Remain Byte-Identical) |
|---|---|
| `analysis/main/probability_scores.py` | `5b26666900f5ff754295522b54da589609fd60f82f801432a2bdec7b27d7a2b3` |
| `analysis/main/length_model.py` | `51aafdfd7760662f7cd5f0bacc572deb21afe2dbacd082e271a66671ef150ed8` |
| `analysis/main/queue_models.py` | `1778ae33d616ad86374fe8601f44a5eeb8b4ffe04ef518a13df1666950cfc737` |
| `tests/analysis/t8_fixtures.py` | `96967cda7266a64bf4891585086c97f270544428598eb225ba8504890ea4efd7` |
| `tests/analysis/t9_fixtures.py` | `73686c632ef0d2e8528b9502043564295cc5849cc0e008a6bc83392af5bdc32a` |
| `tests/analysis/test_length_model.py` | `8b733082a4e65571cf6460d2dc6fa80936b293e1bb90f555ba90d3cfd0c7badd` |
| `tests/analysis/test_probability_scores.py` | `af52fad6af29360a472afec29b861f48e881283f81dfb097f55c62de72a5f8ac` |
| `tests/analysis/test_queue_models.py` | `ee0ff92ef95100021e5b9afc0e6a193c8f5df4fdd36e4be867052fd2e9b37b42` |
| `environment/nvidia/OPERATOR_HANDOFF.md` | `db89f5e9c059d3d84c9b6ed1807d0572d4b647a80b5280838477494cecb5c86a` |
| `environment/nvidia/prepare-operator-inputs.py` | `c861adfb62423fe6f677cfd75122eef92c9b472e51cf06ef3fed8c35989b89e6` |
| `environment/nvidia/session.env` | `4884592ad6be9702f76e4b3549ea99f9c7fb0418e092e34268b74beb785fe210` |
| `src/paper1/nvidia_campaign.py` | `74694f746703fb11db2727b0e30742fa91356e6b5c5f6fea2f7e8545fad51006` |
| `src/paper1/nvidia_commands.py` | `7d1f6081ac79b8d8770ae44bb710440c20c1c74bdcdebdf09c77ff33f07b903d` |
| `tests/operator_workflow_fixtures.py` | `80025495006c2eb3c8a7c6fcf33990faa8de5156f836c793ba9444155a9063c5` |
| `tests/test_nvidia_operator_workflow.py` | `b2f859d0f0078b54dad4ee4933ac6dc6809e29eb1ec15003518667468d13a5d4` |

### 2.3 Protected Historical Checkpoints (`8/8`)

| Checkpoint File | SHA-256 |
|---|---|
| `configs/nvidia-campaign-v1.toml` | `8c19724fdb20e79bb1918b65eb383486ce46af3ff303bba6bea2075577c62a21` |
| `configs/protocol-v1.toml` | `34fcbdb333fd5b1bb4eeeb62e702931a1bb250c9bb68d5e5373408a2e6dff1c0` |
| `configs/wp2a-mac-pilot-v1.toml` | `1c7c6d6991c0af5529b6d7c704673084f576712ba3458db66621b9d339b282cc` |
| `environment/nvidia/release-assets-v1/manifest.json` | `ae468d4dee39dae357166091bbae0f31d7f909d031c5148b896866ab7c640d1b` |
| `results/derived/mei-v10-mlx-instrumented-v1/manifest.json` | `7e2f2df7bb40d76fde2fec90d5f499436505ca22fb1e85e3c7e7521bc75cd4a6` |
| `results/derived/mei-v10-mlx-instrumented-v1/timing-rows.jsonl` | `aa8d2e4e04d77fe51d39d3a5cac152645a673f27598f52f5f580dbaa79d04194` |
| `results/reports/2026-10-12-v10-engine-residence-diagnostic/predictions.jsonl` | `578475951822057ddf98109de8dfb3af6577bfe573a830eb64d48a0c6bf0a151` |
| `results/reports/2026-10-12-v10-engine-residence-diagnostic/results.json` | `ea31f056da17e148e5d96bc350058ef16f7561620d1082ac5fbe005d3eb3518b` |

---

## 3. Baseline Test Suite Execution

Command: `.venv/bin/pytest -v -rs -p no:cacheprovider tests/analysis`
Saved log: `.superpowers/sdd/2026-10-27-t10-hierarchical-uncertainty/baseline-pytest.log`

| Test File | Passed | Failed | Skipped |
|---|---:|---:|---:|
| `tests/analysis/test_evaluation.py` | 10 | 0 | 0 |
| `tests/analysis/test_length_model.py` | 4 | 0 | 0 |
| `tests/analysis/test_probability_scores.py` | 11 | 0 | 0 |
| `tests/analysis/test_queue_models.py` | 7 | 0 | 0 |
| `tests/analysis/test_service_models.py` | 57 | 0 | 0 |
| **Total** | **89** | **0** | **0** |

**Existing Test Scheduled for Replacement in `T10.5`:**
- `tests/analysis/test_evaluation.py:155-165` (`test_escalation_gate_and_reproducible_tables_generation`) calls `check_model_b_escalation_gate([1.0, 1.0, 1.0, 1.0], [0.80, 0.82, 0.79, 0.81])` and `check_model_b_escalation_gate([1.0, 1.0, 1.0, 1.0], [0.96, 0.97, 0.95, 0.96])` and asserts `gate_pass["ci_lower_bound"] > 0.0` on a flat 4-element vector (`min(improvements)`). This encodes the pre-T10 `R20` defect (`T10-D5`) and is replaced in `T10.5` with paired cluster-resampled `SELECTION` gate tests.

---

## 4. Reproduced Pre-T10 Counterexamples (`baseline-counterexamples.json`)

| Defect ID | Location | Reproduced Pre-T10 Behavior | Target T10 Behavior |
|---|---|---|---|
| `T10-D1` / `T10-D2` | `analysis/main/evaluate.py:1098-1122, 2096-2122` | Three runs ($1000$ records each) with constant totals `1.0`, `1.0`, `10.0` s are concatenated into a flat 3000-element vector and block-bootstrapped in 100-record blocks, yielding `bootstrap_ci["mean_total_s"] == [2.5, 5.5]` instead of whole-run exact `[1.0, 10.0]` (`8/27` at `1`, `12/27` at `4`, `6/27` at `7`, `1/27` at `10`). | Hierarchical two-stage bootstrap (`hierarchical_indices`, `paired_bootstrap`) resampling `k` whole runs with replacement then `m_r = ceil(n_r / b)` consecutive within-run blocks, paired across measured and predicted quantities; `legacy_pooled_*` and `bootstrap_ci["mean_total_s"]` removed from v3. |
| `T10-D3` | `analysis/main/evaluate.py:1244-1251` | Stratum `adequacy` map hardcodes `PENDING_T10` for `service`, `Q0`, `Q1-serial`, and `Q1-state`; no metric or cell adequacy classifier exists. | Full per-metric (`PASS`, `FAIL`, `INCONCLUSIVE`, `NOT_APPLICABLE`, `NOT_TAIL_CELL`) and per-cell (`ADEQUATE_IN_DECLARED_REGION`, `NOT_ADEQUATE`, `INCONCLUSIVE`, `UNSUPPORTED_STATE_CONTRACT`, `NOT_APPLICABLE_ARRIVALS`, `NOT_APPLICABLE_CLOSED_OR_SEQUENTIAL`) interval adequacy classification under §16 thresholds, near-zero floors, straddling/degeneracy/MC-error/block-sensitivity/residual-pattern rules. |
| `T10-D4` | `analysis/main/evaluate.py:514-573, 1218-1243` | Three runs of `6,000` completions (`18,000` pooled) with $2\%$ (`120`/run) unresolved attempts still emit numerical `p99` (`1.7` s) with no `INSUFFICIENT_COMPLETIONS`, `CENSORED_TAIL`, or `INSUFFICIENT_TAIL_PRECISION` gating. | Per-run $\ge 10,000$ completed attempts required for `p99` (never pooled across shorter runs); relative half-width $\le 20\%$; unresolved share $\ge 1 - q$ blocks `q`-quantile (`CENSORED_TAIL`); $>1\%$ unresolved blocks mean (`CENSORED_MEAN`). |
| `T10-D5` | `analysis/main/evaluate.py:1343-1384` | `check_model_b_escalation_gate` computes `ci_lower = min(improvements)` over a flat list. On 4 selection runs (`+100%` on 1 run with tiny `1e-6` baseline, `+0.1%` on 3 runs), it returns `mean=0.25075`, `ci_lower_bound=0.001`, and `escalate_to_model_b=True`. | Paired cluster resampling on `SELECTION` runs (`k >= 3` runs required; 95% interval lower bound $L > 0$ AND ratio-of-means point estimate $\ge 0.10$). The 4-run outlier counterexample returns `decision="NOT_SUPPORTED"`, `escalate_to_model_b=False`. |
| `T10-D6` | `analysis/main/evaluate.py:514-540` | Equal-run means of per-run quantiles are named `p50_wait_s`, `p95_wait_s`, `p99_wait_s`, `p50_total_s`, `p95_total_s`, `p99_total_s`, conflating equal-run mean of per-run quantiles with a pooled quantile. | Explicit `equal_run_mean_p50_*`, `equal_run_mean_p95_*`, `equal_run_mean_p99_*` fields emitted on both observed (`Q2`) and predicted (`Q1-serial`, `Q1-state`) sides while retaining per-run quantiles in `by_run`. |
| `T10-D7` | `analysis/main/evaluate.py:1145-1215` | Only mean CRPS is computed; 80% and 90% online predictive interval empirical coverage are absent. | 80% (`[q_0.10, q_0.90]`) and 90% (`[q_0.05, q_0.95]`) online predictive interval empirical coverage (`equal_run_mean_coverage_80`, `equal_run_mean_coverage_90`) computed per run and per stratum using `_online_mixture_quantile`. |
| `T10-D8` | `analysis/main/evaluate.py:1387-1495` | `adequacy_cells.json` and `adequacy_cells.md` are absent from generated report tables. | `generate_reproducible_tables_and_figures` writes `adequacy_cells.json` and `adequacy_cells.md` alongside the existing report tables. |
| `T10-D9` | `analysis/main/service_model.py:57-63, 2445-2498` | `evaluation_policy` lacks a frozen `uncertainty_policy` block; bootstrap repetitions, seed, block sizes, thresholds, and tail/censoring rules are not validated before `FINAL` access; `analysis/main/uncertainty.py` is not in `REQUIRED_ANALYSIS_SOURCE_FILES`. | `build_t10_evaluation_policy` freezes `uncertainty_policy` (`paper1-uncertainty-policy-v1`) into `model-manifest.json` (`manifest_sha256`), `"analysis/main/uncertainty.py"` is bound in `REQUIRED_ANALYSIS_SOURCE_FILES`, and `_validate_freeze_context` / `verify_model_manifest` / `evaluate_final` verify both before reading any `FINAL` record. |

---

## 5. T5/T7 `FINAL` Record Schema Inspection (`D3` & Censoring Inputs)

1. **Sibling-Burst / Group Key (`D3`):**
   - Inspected `src/paper1/nvidia_workload.py` (`_iter_attempt_rows`, `_concrete_schedule_row`, lines 1065–1405) and `src/paper1/nvidia_runtime.py` (`_build_stream_dispatcher`, lines 5535–5715).
   - `prompt_group_id` exists only on `prompt-bank.json` rows (grouping prompt templates across input token lengths). Neither `concrete-open-loop-schedules.jsonl` nor `FINAL` measurement records emit a sibling-burst or arrival-group key.
   - Therefore, `FINAL` measurement records use consecutive within-run blocks over `range(len(run_records))` in arrival (`attempt_index`) order (`group_keys=None`), retaining `completed=False` records in block indices, while `build_run_blocks(run_id, cell_key, ordered_indices, block_size=..., group_keys=...)` in `analysis/main/uncertainty.py` supports an optional `group_keys` sequence when supplied explicitly (extending block boundaries so contiguous groups are never split across blocks, and raising `ValueError` on non-contiguous duplicate group keys).
2. **Unresolved-Attempt Accounting (`D8`):**
   - In `src/paper1/nvidia_runtime.py` (lines 5572–5609, 5684–5715), every dispatched measurement attempt is persisted with `completed: True` on normal completion and `completed: False` on non-completed outcomes (`TIMED_OUT`, `CANCELLED`, `FAILED`, `UNRESOLVED_IN_FLIGHT`, `MISSING_USAGE_METADATA`).
   - In `evaluate_final`, per-run total attempts are `n_total_attempts = len(run_records)`, `n_completed = sum(1 for r in run_records if r.get("completed", True))`, and `n_unresolved = n_total_attempts - n_completed`, with unresolved attempts retained in within-run blocks as $+\infty$ in empirical quantiles and bounded in $[0, 1]$ for deadline probabilities.

---

## 6. Corrections (Round 4)

- Corrected the pre-T10 `test_escalation_gate_and_reproducible_tables_generation` call quote (`baseline-files/tests/analysis/test_evaluation.py:155-165`), the pre-T10 `check_model_b_escalation_gate` line range (`baseline-files/analysis/main/evaluate.py:1343-1384`), the pre-T10 pooled block size (`100-record blocks` at `evaluate.py:2102`), the stratum `adequacy` key and metric vs cell label separation, `_online_mixture_quantile` (`evaluate.py:424-454`), and the `build_run_blocks(run_id, cell_key, ordered_indices, ...)` signature.
