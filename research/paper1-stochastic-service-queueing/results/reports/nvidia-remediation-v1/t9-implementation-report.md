# Task T9 Implementation Report (`T9.0`–`T9.6`: Service Moments, Isolated `S0`, and Separated Queue Baselines)

- **Date:** `2026-10-26`
- **Plan Authority:** `docs/plans/2026-10-26-t9-queue-moments-baselines-implementation-plan.md`
- **Master Remediation Plan:** `docs/plans/2026-10-16-paper1-nvidia-review-remediation-plan.md` (`R23`, `R24`, `R25`)
- **Worktree:** `/Users/quangtuan/Workspace/University/PhD/.worktrees/paper1-wp0-wp1/research/paper1-stochastic-service-queueing`
- **SDD Evidence Directory:** `/Users/quangtuan/Workspace/University/PhD/.worktrees/paper1-wp0-wp1/.superpowers/sdd/2026-10-26-t9-queue-moments-baselines/`
- **Gate & Data Scope:** `G0: SAFE_BLOCKED` — 100% synthetic data only (`tests/analysis/t9_fixtures.py`). Zero real `FINAL` reads, zero live `S0` fits, zero GPU/Docker/network/provider actions, zero git commits/stages.

---

## 1. Executive Summary of Work Packages (`T9.0`–`T9.6`)

| Work Package | Scope | Key Deliverables & Verification |
| --- | --- | --- |
| **`T9.0`** | Baseline snapshot, counterexample reproduction (`T9-D1` to `T9-D9`), fixtures | Pre-T9 file copies in `baseline-files/`, hashes in `baseline-sha256.json`, counterexamples in `results/reports/nvidia-remediation-v1/t9-baseline.md`, deterministic builders/oracles in `tests/analysis/t9_fixtures.py`. |
| **`T9.1`** | Analytical service law moments, quantiles, medians, and hierarchical sampling | `ServiceMoments` (with tuple unpacking `(es, es2)`), `distribution_moments`, `mixture_moments`, `service_moments`, `online_service_moments`, `distribution_quantile` (closed-form for `point`/`lognormal`/`weibull`/`empirical`, uncapped monotone bracket + bisection for `gamma`), `service_median` (replacing `_predict_mean_service`), `sample_distribution`, `sample_service`, `sample_online_service`. |
| **`T9.2`** | Isolated `S0` eligibility, fitting, support verification, and freeze binding | `S0Policy`, `S0Eligibility`, `S0FitReport`, `QueuePolicy`, `select_s0_training_rows`, `fit_s0` (strips `_q` suffix so `uses_q_adm=False` at `c_adm=1, q_adm=0`), `s0_identity_payload`, `is_s0_mark_supported`, `build_t9_evaluation_policy`, and `FreezeContext` / `verify_model_manifest` v2 binding of `s0_identity` and `queue_policy` before any `FINAL` access. |
| **`T9.3`** | Queue primitives: `Q0`, `Q1-serial`, `Q1-state` | `Q0Result`, `q0_mg1` (analytical Pollaczek–Khinchine for stationary `POISSON_RHO` with `rho0 < 1`, returning `NO_STATIONARY_MEAN` with `None` means at `rho0 >= 1` and `NOT_APPLICABLE_ARRIVALS` for `PERIODIC_POISSON`, never substituting `max(services)`), `PlannedAttempt`, `QueueScenario`, `QueuePrediction`, `derive_replication_seed`, `simulate_scenario_serial` (draw-once stochastic `S0` simulation across `R` replications), `simulate_state` (deterministic tie-breaking by `(arrival_time, tie_keys[idx], idx)`), and `simulate_scenario_state` (fail-closed `UNSUPPORTED_STATE_CONTRACT` without verified WP5 contract). |
| **`T9.4`** | Scenario construction & `FINAL` leakage boundary | `canonical_schedule_rows_sha256` and `build_queue_scenario` in `analysis/main/evaluate.py`: verifies `schedule_sha256` against `queue_policy.final_schedule_sha256_by_run`, validates prompt marks between frozen schedules and `FINAL` rows, and constructs arrival times exclusively from `planned_offset_s` (`FROZEN_CONCRETE_SCHEDULE`, `FINITE_WINDOW_EMPTY_START`). |
| **`T9.5`** | Stratified `EvaluationReport` v2, `PENDING_T10` boundaries, and tables | `EvaluationReport` v2 (`paper1-final-evaluation-report-v2`) stratified by `(model_id, stage, arrival_mode, generation_mode, rho_target)`, separating `Q0`, `Q1-serial`, `Q1-state`, and `Q2` (`EMPIRICAL_MEASUREMENT`), reporting `online_predicted_mean_s` separately from `online_predicted_median_s`, replacing pooled `ADEQUATE`/`INADEQUATE` labels with `PENDING_T10`, guarding near-zero references (`abs(observed) < 1e-3` -> `relative_error=None, near_zero_reference=True`), and rendering `tables/queue_strata.json` and `tables/queue_strata.md`. |
| **`T9.6`** | Numerical validation, release descriptor update, diff replay, independent review | Regenerated `environment/nvidia/release.json` (`build_code_sha256 = 70af7297...`), generated `t9-numerical-validation.md` / `.json`, verified byte-identical read-only modules and 8 historical checkpoints, replayed `task-t9-queue-moments-baselines.diff` and `task-t9-r1-to-r2.diff` cleanly in temporary directories, and completed independent review. |

---

## 2. Record of Replaced Defective Test (`T9.5` Mandate)

Per §7 `T9.5` of the approved T9 plan, the legacy test `test_c7_i4_evaluate_final_runs_q0_q1_queue_models_and_checks_adequacy_criteria` in `tests/analysis/test_evaluation.py` was **replaced** (not weakened) by `test_t9_queue_ladder_is_stratified_and_leakage_free`.

### 2.1 Exact Assertions Replaced from `test_c7_i4_evaluate_final_runs_q0_q1_queue_models_and_checks_adequacy_criteria`
The pre-T9 test asserted:
```python
assert "q0_mean_wait_s" in report.metrics
assert "q1_serial_mean_wait_s" in report.metrics
assert "q1_state_mean_wait_s" in report.metrics
assert report.adequacy["RQ2"] in {"ADEQUATE", "INADEQUATE"}
assert report.adequacy["RQ3"] in {"ADEQUATE", "INADEQUATE"}
assert len(report.rq_rows) >= 3
assert all(row["adequacy"] in {"ADEQUATE", "INADEQUATE"} for row in report.rq_rows)
```
on a synthetic `FINAL` bundle that had no frozen schedule (`planned_schedule` absent), no isolated `S0` model, no frozen `QueuePolicy`, and no verified WP5 state contract.

### 2.2 Why Those Assertions Encoded Defective Behavior (`T9-D1` to `T9-D9`)
1. **Unconditional Pooled Queue Metrics (`q0_mean_wait_s`, `q1_serial_mean_wait_s`, `q1_state_mean_wait_s` in top-level `report.metrics`):**
   - Pre-T9 `evaluate_final` pooled all `FINAL` rows across runs, stages, arrival modes, and load levels (`rho`), synthesized fake arrival times `i / lambda_rps` when `arrival_s` was missing, substituted the lognormal **median** (`_predict_mean_service`) for `E[S0]`, used `es0_2 = mean(s_pred^2)` (ignoring within-request service variance `Var(S|x,N)`), and fell back to `max(services)` when `rho0 >= 1` (`T9-D1`, `T9-D2`, `T9-D3`, `T9-D7`, `T9-D8`, `T9-D9`).
   - Furthermore, pre-T9 `q1_state_mean_wait_s` ran `simulate_state(..., max_concurrency=1)` using a deterministic closure `_state_law(idx, c_adm, q_adm, rng)` that ignored `rng` and had no verified WP5 `StateSimulationContract` (`T9-D3`, `T9-D5`, `T9-D6`).
2. **Premature Pooled `ADEQUATE` / `INADEQUATE` Labels (`report.adequacy` and `rq_rows`):**
   - Pre-T9 `evaluate_final` emitted hard `"ADEQUATE"` / `"INADEQUATE"` pass/fail judgments from pooled, leakage-contaminated point estimates without multi-run replicate uncertainty or stratified `T10` tolerance calibration (`D6`, `T9-D9`).

### 2.3 What `test_t9_queue_ladder_is_stratified_and_leakage_free` Verifies Instead
- Verifies `report.schema_version == "paper1-final-evaluation-report-v2"`, `validation_scope["queue_validation_status"] == "STRATIFIED_QUEUE_EVALUATED_T9"`, `validation_scope["uncertainty_validation_status"] == "PENDING_T10"`, and `validation_scope["scientific_acceptance"] is False`.
- Verifies zero `"ADEQUATE"` or `"INADEQUATE"` strings appear anywhere in the serialized v2 report or rendered tables, and all adequacy statuses are `"PENDING_T10"`.
- Verifies separate strata for `(E3, POISSON_RHO, 0.40)`, `(E3, POISSON_RHO, 0.85)`, `(E4, PERIODIC_POISSON, 0.60)`, and `(E1, SEQUENTIAL, None)`, with `Q0` `STATIONARY_MEAN` on `E3`, `NOT_APPLICABLE_ARRIVALS` on `E4`, `NOT_APPLICABLE_CLOSED_OR_SEQUENTIAL` on `E1`, `Q1-serial` `SIMULATED` on open-loop strata, `Q1-state` `UNSUPPORTED_STATE_CONTRACT`, and `Q2` `EMPIRICAL_MEASUREMENT`.
- Verifies that mutating every `FINAL` outcome and realized admission state (`c_adm`, `q_adm`, `wait_s`, `service_s`, `total_s`, `arrival_s`, `output_tokens`) leaves all `Q0`, `Q1-serial`, and `Q1-state` predictions 100% byte-identical while changing admission-conditioned service metrics.

---

## 3. File Inventory & SHA-256 Digest Audit

### 3.1 Modified & Added T9 Files
| File Path | Pre-T9 Baseline SHA-256 | Post-T9 Final SHA-256 |
| --- | --- | --- |
| `analysis/main/service_model.py` | `8d06ef4463ccc9f5642a2a8ffb8bb39aeb11f64fb6d1188eca3751e537532fea` | `ee1b6cbca23a020c7f982209b8e11feb8444d1c18062a173a26eea931d9e610c` |
| `analysis/main/queue_models.py` | `60ea2aa21e57274354aeadf040c734b195914266c1a2532a2b2a7656de2a412a` | `1778ae33d616ad86374fe8601f44a5eeb8b4ffe04ef518a13df1666950cfc737` |
| `analysis/main/evaluate.py` | `d829a25c2fde3b901c29c5eb6c8fa086370204a33ee85a4941653537c010ebea` | `730e4b939eb1c3ec42a4a58c2c308a4c58b507dc2f768bac7af3d68adc8b23cd` |
| `tests/analysis/test_service_models.py` | `a8a836b63bb4cc5d77fb0e5aa92e0bbe5ae9927440c81c2e261398668756a9a2` | `8f3c7dacfe45e62f152df4f373abf03aa22d94a6e4894d60a0b9dc239602dbe4` |
| `tests/analysis/test_queue_models.py` | `efc2a2ca421a9ea9f0a8d86959aad8205965780274a1a20b00e551f7c6ddf244` | `ee0ff92ef95100021e5b9afc0e6a193c8f5df4fdd36e4be867052fd2e9b37b42` |
| `tests/analysis/test_evaluation.py` | `760852ce166f5a9dcacdc9bc14ef8c70225093552c326008db6bb152b770c970` | `11716494cb1977a196ddf305bf8435ee283ba6cf4989cdd4a1407247f6c3d0c5` |
| `tests/analysis/t9_fixtures.py` | *(new file)* | `73686c632ef0d2e8528b9502043564295cc5849cc0e008a6bc83392af5bdc32a` |
| `docs/plans/2026-10-16-paper1-nvidia-review-remediation-plan.md` | `744d166268d0332b6ba439045b7a23f615219320928cd7df5e1823ec50b4e101` | `47246e68f7ee25e4726db4d07824a215406176fa2b92bab969236560a4884f96` |
| `environment/nvidia/release.json` | `1b36ad9bde6b09ae961abd75b2f766cbe0391c77c4835d33327f56e876102cda` | `dc65811e5bd61e921fd8a006059b35ffbcd764f380ee41fe5ecdb594720978dc` |

### 3.2 Read-Only Modules & Protected Historical Checkpoints (100% Byte-Identical)
- `analysis/main/probability_scores.py`: `5b26666900f5ff754295522b54da589609fd60f82f801432a2bdec7b27d7a2b3` (unchanged)
- `analysis/main/length_model.py`: `51aafdfd7760662f7cd5f0bacc572deb21afe2dbacd082e271a66671ef150ed8` (unchanged)
- `src/paper1/nvidia_release.py`: `8791c801b4a3cef98d2d188f998917509bdc85ed4a6d62e5beebfa2a4aaa8ccc` (unchanged)
- All T7/T8 accepted runtime/test files and all 8 protected historical checkpoints in `baseline-sha256.json`: 100% unchanged (`read_only_and_checkpoints_unchanged = true` in `final-sha256.json`).

---

## 4. Round 3 (External Codex Review) — Fix-Only Delta

- **Snapshot before edits:** `.superpowers/sdd/2026-10-26-t9-queue-moments-baselines/reviewed-r2-files/` + `reviewed-r2-sha256.txt` (matches Round-2 `final-sha256.json`).
- **Fix-only diff:** `task-t9-r2-to-r3.diff` (`86a69406e79daa5c7d3218da90867d918aad5fd0940f9b3244131090d4f65f2b`), replayed onto `reviewed-r2-files/` with 0 patch warnings. `task-t9-r1-to-r2.diff` is now frozen as `reviewed-r1-files -> reviewed-r2-files` (SHA unchanged).

| ID | Finding | Fix |
| --- | --- | --- |
| **R3-P2** | `_average_queue_predictions` averaged per-run 2.5%/97.5% bounds and still called the result `mc_quantile_spread`; that is not a percentile range of the multi-run aggregate. | Multi-run aggregate now emits `mc_quantile_spread = null`, `mc_quantile_spread_status = "NOT_SUPPORTED_MULTI_RUN_AGGREGATE"`, a `mc_quantile_spread_reason`, `run_ids`, and `per_run_mc_quantile_spread` keyed by `run_id` (verbatim per-run spreads). Single-run strata are unchanged. `run_ids` must align one-to-one with predictions (`ValueError` otherwise). |
| **R3-P2 (same pattern)** | Aggregate `mc_se_*` was the arithmetic mean of per-run SEs, which is not the SE of the equal-run mean. | Aggregate `mc_se_*` = `sqrt(Σ se_i²) / k` (runs use independent SHA-256-derived seeds). |
| **R3-note-1** | `t9-limitations.md` said H100. | Corrected to A100 SXM 80 GB (`configs/nvidia-campaign-v1.toml`: `NVIDIA_A100_SXM_80GB`). |
| **R3-note-2** | Patch replay warned about a new blank line at EOF. | Removed trailing blank lines from `analysis/main/queue_models.py`, `tests/analysis/test_queue_models.py`, `tests/analysis/test_service_models.py`; the diff script now fails on any `patch` warning for the full and R2->R3 diffs. |

**Regression tests (RED -> GREEN):** `test_t9_multi_run_aggregate_does_not_average_mc_percentile_bounds` (two synthetic runs, per-run spreads `[1, 96]` / `[5, 100]`; asserts no averaged `[3, 98]` aggregate, per-run spreads preserved, exact SE) and `test_t9_evaluate_final_keeps_per_run_mc_spread_for_multi_run_stratum` (end-to-end via `evaluate_final` on the two-run E3 rho=0.40 stratum). RED log: `red-r3-pytest.log` (2 failed); GREEN: `green-r3-analysis-pytest.log` (89 passed), `green-r3-release-pytest.log` (76 passed).

**Corrections to earlier handoffs found during Round 3:**
- Pre-T9 baseline is **74 passed** (re-measured from `baseline-files/` in a clean temp tree). The Round-2 change to "77 passed" and its per-module breakdown were wrong and are withdrawn in `t9-baseline.md`.
- Per-stage logs `red-t9-1-2`, `green-t9-1-2`, `red-t9-3`, `green-t9-3`, `red-t9-4-5` were listed earlier but never saved; `t9-test-results.json` now lists only logs that exist.
- `analysis/main/` and `tests/analysis/` are untracked, so `git diff --check` never covered them. A separate whitespace/EOF scan of the 7 T9 Python files now reports 0 issues.

**Not changed (open decision, out of R3 scope):** stratum-level `p50`/`p95`/`p99` remain the equal-run mean of per-run pooled MC quantiles. This is documented in `t9-limitations.md` as a descriptive point summary, not a quantile of the pooled multi-run distribution.
