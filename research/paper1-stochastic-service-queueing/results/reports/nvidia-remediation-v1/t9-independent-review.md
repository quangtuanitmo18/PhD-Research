# Independent Code & Mathematical Review — Task T9 (`T9.0`–`T9.6`)

- **Date:** `2026-10-26`
- **Reviewer Role:** Independent Code & Mathematical Reviewer (Adversarial Read-Only Audit)
- **Executive Verdict:** **`APPROVED`** (Round 2 Delta Verified; 0 Open Issues)
- **Reviewed Worktree:** `/Users/quangtuan/Workspace/University/PhD/.worktrees/paper1-wp0-wp1/research/paper1-stochastic-service-queueing`
- **Plan Authority:** `docs/plans/2026-10-26-t9-queue-moments-baselines-implementation-plan.md`
- **Diff Artifacts Audited:**
  - Full Task Patch: `.superpowers/sdd/2026-10-26-t9-queue-moments-baselines/task-t9-queue-moments-baselines.diff` (`ab7b19eeb57fe0f22df7587194c7a38e5769db838beece0678e9401c0416cafa`)
  - Round-1 $\to$ Round-2 Delta Patch: `.superpowers/sdd/2026-10-26-t9-queue-moments-baselines/task-t9-r1-to-r2.diff` (`632c8c45c6b5099c5617a8dfd79742c0fde449fed9766bf199bb51a7ebdbc22d`)

---

## 1. Spec Compliance Matrix (`T9.0`–`T9.6` & `D1`–`D6`)

| Item | Requirement Summary | Status | Evidence (`file:line`) |
| --- | --- | --- | --- |
| **`T9.0`** | Immutable baseline snapshot, SHA-256 inventory, defect counterexamples (`T9-D1`..`T9-D9`), synthetic fixtures | ✅ | `.superpowers/sdd/2026-10-26-t9-queue-moments-baselines/baseline-sha256.json:1-195`, `results/reports/nvidia-remediation-v1/t9-baseline.md:1-79`, `tests/analysis/t9_fixtures.py:1-476` |
| **`T9.1`** | `ServiceMoments`, `distribution_moments`, `mixture_moments`, `service_moments`, `online_service_moments`, `distribution_quantile` (uncapped), `service_median`, `_predict_mean_service` removed, explicit-RNG `sample_*` | ✅ | `analysis/main/service_model.py:112-142,832-852,920-1221`, `tests/analysis/test_service_models.py:616-886` |
| **`T9.2`** | `S0Policy`, `select_s0_training_rows` (`FINAL` leakage guard, strict `c_adm==1, q_adm==0`, no imputation), `fit_s0` (strips `_q`, `min_rows=200`), `s0_identity_payload` (sorted unique `support_marks` & `source_run_ids`), `is_s0_mark_supported`, `FreezeContext` binding | ✅ | `analysis/main/service_model.py:144-286,2014-2473,2632-2708`, `tests/analysis/test_service_models.py:888-1081` |
| **`T9.3`** | `Q0Result`/`q0_mg1`, `simulate_scenario_serial`, `simulate_state`/`simulate_scenario_state`, tie-breaking, pooled `p50`/`p95`/`p99`, `mc_se_*`, and `mc_quantile_spread` | ✅ | `analysis/main/queue_models.py:64-162,184-319,376-818`, `tests/analysis/test_queue_models.py:81-327` |
| **`T9.4`** | `build_queue_scenario` verifies frozen `schedule_sha256`, validates prompt marks, uses `planned_offset_s`, enforces `FINAL` outcome/state leakage invariance | ✅ | `analysis/main/evaluate.py:161-430`, `tests/analysis/test_evaluation.py:265-287,356-383` |
| **`T9.5`** | Stratified `EvaluationReport` v2 (`paper1-final-evaluation-report-v2`), `Q2` labeled `EMPIRICAL_MEASUREMENT` (`Q2_MEASURED`), mean vs median separated, near-zero guard (`abs(observed) < 1e-3`), `PENDING_T10`, defective `test_c7_i4` replaced | ✅ | `analysis/main/evaluate.py:53-114,486-1280,1350-1515`, `tests/analysis/test_evaluation.py:289-498`, `results/reports/nvidia-remediation-v1/t9-implementation-report.md:26-55` |
| **`T9.6`** | Numerical validation report/JSON, read-only & historical checkpoint hashes unchanged, release descriptor updated, diff replay verified | ✅ | `results/reports/nvidia-remediation-v1/t9-numerical-validation.md:1-79`, `.superpowers/sdd/2026-10-26-t9-queue-moments-baselines/final-sha256.json:1-48` |
| **`D1`** | Arrival times from frozen concrete schedule (`FROZEN_CONCRETE_SCHEDULE`), SHA-verified before use | ✅ | `analysis/main/service_model.py:290,319`, `analysis/main/evaluate.py:250-277` |
| **`D2`** | Default `FINITE_WINDOW_EMPTY_START` on measurement attempts; optional `FROZEN_WARMUP_PREFIX_MIN` without observed warm-up length | ✅ | `analysis/main/service_model.py:291,329`, `analysis/main/queue_models.py:468-484` |
| **`D3`** | `S0` support key `(generation_mode, input_tokens, output_max_tokens)` + task in `S0` task set; winning base family (`_q` stripped) refit on eligible `SEQUENTIAL` `TRAIN` rows; `min_rows=200` per mode | ✅ | `analysis/main/service_model.py:147,2097,2105-2122,2180,2456-2473` |
| **`D4`** | `mc_replications=200`, `base_seed=20261013`, `SHA256(base_seed\|run_id\|model_id\|queue_model\|replication)[:16]` | ✅ | `analysis/main/service_model.py:294-296`, `analysis/main/queue_models.py:193-203` |
| **`D5`** | `Q1-state` defaults to `UNSUPPORTED_STATE_CONTRACT` unless `q1_state_contract.status == "FROZEN_WP5"` | ✅ | `analysis/main/service_model.py:299-301,378-407`, `analysis/main/queue_models.py:652-673` |
| **`D6`** | Remove pooled `ADEQUATE`/`INADEQUATE`; emit `PENDING_T10` and per-stratum point errors | ✅ | `analysis/main/evaluate.py:85-114,1067-1104,1185-1189,1212-1245` |

---

## 2. Mathematical & Leakage Audit Findings

1. **Probability Moments, Medians, Quantiles & Hierarchical Sampling (`T9.1`):**
   - `ServiceMoments` (`analysis/main/service_model.py:112-142`) subclasses `tuple[float, float]` so `(es, es2)` unpacking and `.mean_s`, `.second_moment_s2`, `.variance_s2`, `.scv` properties both work seamlessly.
   - `distribution_moments` (`analysis/main/service_model.py:920-1000`) computes exact analytical first and second moments for `point` ($a, a^2$), `lognormal` ($\exp(\mu + \sigma^2/2)$, $\exp(2\mu + 2\sigma^2)$), `gamma` ($k\theta$, $k(k+1)\theta^2$), `weibull` ($\lambda\Gamma(1+1/k)$, $\lambda^2\Gamma(1+2/k)$ via `math.lgamma`), and `empirical` (via `math.fsum`), enforcing $E[S^2] \ge E[S]^2 - 10^{-12}$ and raising `CrpsNumericalError` on overflow or invalid parameters.
   - `mixture_moments` and `online_service_moments` (`analysis/main/service_model.py:1003-1054`) compute $E[S] = \sum_n p_n E[S \mid N=n]$ and $E[S^2] = \sum_n p_n E[S^2 \mid N=n]$ over all positive PMF masses without reading observed `output_tokens`, preserving total variance $\text{Var}(S) = E[\text{Var}(S \mid N)] + \text{Var}(E[S \mid N])$ (`tests/analysis/test_service_models.py:737-744`).
   - `_predict_mean_service` is completely removed (`tests/analysis/test_service_models.py:699`), replaced by `_predict_log_location_median` (`analysis/main/service_model.py:832-852`) and public `service_median` (`analysis/main/service_model.py:1139-1146`).
   - `distribution_quantile` (`analysis/main/service_model.py:1060-1136`) uses closed forms for `point`, `lognormal`, `weibull`, and `empirical`, and uncapped bracket expansion (up to 200 doublings) + bisection for `gamma`. `_online_mixture_median` (`analysis/main/evaluate.py:117-142`) brackets the mixture median within $[\min_i m_i, \max_i m_i]$ of the component medians without any 60 s cap.
   - `sample_distribution`, `sample_service`, and `sample_online_service` (`analysis/main/service_model.py:1149-1221`) require an explicit `random.Random` instance, draw $(N_{\text{draw}}, S_{\text{draw}})$ hierarchically for `NATURAL_EOS`, and reject non-positive or non-finite draws with `CrpsNumericalError`.

2. **Isolated `S0` Eligibility, Fitting, Support & Freeze Binding (`T9.2`):**
   - `select_s0_training_rows` (`analysis/main/service_model.py:2014-2131`) raises `FinalSplitLeakageError` on any `FINAL` row (`line 2023`), rejects missing `c_adm` or `q_adm` (`line 2051`, never imputing 0), requires `c_adm == 1`, `q_adm == 0`, `completed is True`, `state_qualified is True`, and sequential arrival/stage (`lines 2034-2063`), and returns `status="UNSUPPORTED"` when either generation mode has `< min_rows_per_mode` (`200` default) eligible rows (`lines 2105-2122`).
   - `fit_s0` (`analysis/main/service_model.py:2146-2211`) strips `_q` (`base_family = winning_family.removesuffix("_q")`, `line 2180`) so `s0_model.uses_q_adm` is `False`, and returns null hashes and `s0_model=None` when unsupported.
   - `_validate_t9_s0_identity_payload` and `_validate_freeze_context` (`analysis/main/service_model.py:2276-2447, 2632-2708`) bind `s0_identity` and `evaluation_policy.queue_policy` into `manifest_sha256` and validate them before `evaluate_final` accesses any `FINAL` bundle (`tests/analysis/test_evaluation.py:487-537`).

3. **Queue Primitives: `Q0`, `Q1-serial`, `Q1-state` (`T9.3`):**
   - `q0_mg1` (`analysis/main/queue_models.py:226-319`) computes Pollaczek–Khinchine mean wait and response time for `POISSON_RHO` when $\rho_0 = \lambda E[S_0] < 1$, returns `NO_STATIONARY_MEAN` with `mean_wait_s=None, mean_total_s=None` when $\rho_0 \ge 1$ (never falling back to `max(services)` or simulated waits), returns `NOT_APPLICABLE_ARRIVALS` for `PERIODIC_POISSON`, `NOT_APPLICABLE_CLOSED_OR_SEQUENTIAL` for `SEQUENTIAL`/`CONCURRENCY_CAP`/`CLOSED_LOOP`, and `UNSUPPORTED_S0` when `s0_supported=False`.
   - `simulate_scenario_serial` (`analysis/main/queue_models.py:487-646`) draws service once per request per replication from isolated `S0` via `derive_replication_seed`, computes `p50`/`p95`/`p99` over pooled measurement-index latencies across replications (`pooled_waits`, `pooled_totals`), and reports `mc_se_wait_s`, `mc_se_total_s`, and `mc_quantile_spread` (`(2.5%, 97.5%)` per-replication quantile range).
   - `simulate_state` and `simulate_scenario_state` (`analysis/main/queue_models.py:376-465, 649-818`) break arrival ties deterministically by `(arrival_time, str(request_ids[idx]), idx)`, enforce `StateSimulationContract`, and return `UNSUPPORTED_STATE_CONTRACT` unless `q1_state_contract.status == "FROZEN_WP5"`.

4. **Scenario Builder, Leakage Boundary & Stratified Report v2 (`T9.4`–`T9.5`):**
   - `build_queue_scenario` (`analysis/main/evaluate.py:216-366`) verifies `canonical_schedule_rows_sha256` against `queue_policy.final_schedule_sha256_by_run`, checks prompt marks between `records` and `planned_schedule`, rejects missing offsets (`ManifestIntegrityError`), and uses `planned_offset_s` (`FROZEN_CONCRETE_SCHEDULE`) and `FINITE_WINDOW_EMPTY_START`.
   - Mutating `FINAL` `c_adm`, `q_adm`, `wait_s`, `service_s`, `total_s`, `arrival_s`, or `output_tokens` leaves `Q0`, `Q1-serial`, and `Q1-state` predictions 100% byte-identical (`tests/analysis/test_evaluation.py:358-383`).
   - `EvaluationReport` v2 (`paper1-final-evaluation-report-v2`) stratifies by `(model_id, stage, arrival_mode, generation_mode, rho_target)`, labels `Q2` as `EMPIRICAL_MEASUREMENT` (`Q2_MEASURED`), separates `online_predicted_mean_s` from `online_predicted_median_s`, protects near-zero references (`abs(observed) < 1e-3`) with `relative_error=None, near_zero_reference=True`, sets `adequacy="PENDING_T10"` and `scientific_acceptance=False`, and emits zero `"ADEQUATE"` or `"INADEQUATE"` strings.

5. **Read-Only Modules & Protected Historical Checkpoints (`T9.6`):**
   - Verified in `.superpowers/sdd/2026-10-26-t9-queue-moments-baselines/final-sha256.json:19-46` that `analysis/main/probability_scores.py`, `analysis/main/length_model.py`, `src/paper1/nvidia_release.py`, all T7/T8 accepted files, and all 8 protected historical checkpoints are 100% byte-identical to baseline.

---

## 3. Round-1 Findings & Round-2 Delta Verification (`task-t9-r1-to-r2.diff`)

| ID | Severity | Round-1 Finding | Round-2 Resolution & Verification (`file:line`) | Status |
| --- | --- | --- | --- | --- |
| **`P1-1`** | Critical (`P1`) | `QueuePrediction` and `simulate_scenario_*` omitted `p50_wait_s`, `p50_total_s`, and `mc_quantile_spread`, and averaged per-replication quantiles instead of pooling measurement-index latencies across replications | Added `p50_wait_s`, `p50_total_s`, and `mc_quantile_spread` to `QueuePrediction` (`analysis/main/queue_models.py:129-135,146-161`) and `_average_queue_predictions` (`analysis/main/evaluate.py:489-519`); updated `simulate_scenario_serial` (`queue_models.py:521-645`) and `simulate_scenario_state` (`queue_models.py:727-817`) to compute `p50`/`p95`/`p99` on `pooled_waits`/`pooled_totals` and report `(0.025, 0.975)` per-replication quantile ranges in `mc_quantile_spread`; verified in `tests/analysis/test_queue_models.py:200-214`. | ✅ Resolved |
| **`P2-1`** | Important (`P2`) | `_validate_t9_s0_identity_payload` did not enforce non-empty `source_run_ids` or sorted-unique `support_marks` | Enforced sorted-unique `source_run_ids` (`analysis/main/service_model.py:2351-2352`), sorted-unique `support_marks` (`service_model.py:2388-2392`), and non-empty `source_run_ids` and `support_marks` for `FROZEN_S0` (`service_model.py:2410-2413`); verified in `tests/analysis/test_service_models.py:1064-1081`. | ✅ Resolved |
| **`P3-1`** | Minor (`P3`) | `q0_mg1` and `simulate_scenario_*` checked `("SEQUENTIAL", "CONCURRENCY_CAP")` but omitted `"CLOSED_LOOP"` | Added `"CLOSED_LOOP"` to `q0_mg1` (`analysis/main/queue_models.py:256`), `simulate_scenario_serial` (`queue_models.py:495`), and `simulate_scenario_state` (`queue_models.py:678`); verified in `tests/analysis/test_queue_models.py:118-121`. | ✅ Resolved |
| **`P3-2`** | Minor (`P3`) | `_point_error` checked `observed < 1e-3` without `abs()`, and `t9-baseline.md` / `t9-implementation-report.md` / `t9-limitations.md` had minor prose/hash discrepancies | Updated `_point_error` and `_point_error_detail` (`analysis/main/evaluate.py:86-105`) to use `abs(observed) < 1e-3` and `abs(observed)`; aligned `t9-baseline.md:30-32,49-51`, `t9-implementation-report.md:21-22,63-71`, and `t9-limitations.md:32`. | ✅ Resolved |

---

## 4. Final Assessment

Task T9 (`T9.0`–`T9.6`) is complete, mathematically rigorous, leakage-free, and 100% compliant with the approved implementation plan. **Approved for handoff.**

---

## 5. Round 3 — External Codex Review (Fix-Only Delta; Pending External Verification)

The Round-2 `APPROVED` verdict above is **superseded**. External Round-3 review found:

- **R3-P2:** `analysis/main/evaluate.py:508` (Round-2 tree) averaged per-run MC percentile bounds and labeled the result `mc_quantile_spread`. Reproduced by the external reviewer: averaged bounds `[3, 98]` vs. the 2.5–97.5% range of the equal-run mean `[11.5, 89.5]`.
- Notes: `t9-limitations.md:9` said H100 instead of the locked A100; patch replay warned about a new blank line at EOF.

This reviewer's Round 2 also missed two handoff errors, now corrected: the "77 passed" baseline (true value 74) and RED/GREEN logs that were listed but never saved.

The fix is in `task-t9-r2-to-r3.diff` (see `t9-implementation-report.md` §4). Per the three-round limit, no further internal review round was run; **Round-3 verification of this delta is left to the external reviewer.** Status: `ROUND3_FIX_PENDING_USER_REVIEW`.
