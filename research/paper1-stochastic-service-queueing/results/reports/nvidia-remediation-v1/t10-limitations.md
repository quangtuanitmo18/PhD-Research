# Task T10 Limitations & Scope Boundaries: Hierarchical Uncertainty and Adequacy Gates

- **Date:** 2026-10-27
- **Task:** `T10` (`T10.0`–`T10.6`: Hierarchical Uncertainty and Adequacy Gates — `R14–R20`)
- **Status:** `Round 5 fixes implemented — pending delta review and external acceptance` (`G0 SAFE_BLOCKED`, `G2` pending, `G5` pending, `scientific_acceptance=False`)

---

## 1. Offline Synthetic Scope Only (`G0 SAFE_BLOCKED`, `G2` & `G5` Pending)

1. **No Real `FINAL` Data Read or Tuned:** All T10 implementation, statistical validation, and tests use 100% synthetic offline fixtures. Real NVIDIA `A100 SXM 80 GB` (`Qwen2.5-7B-Instruct` BF16 / `Qwen2.5-3B-Instruct` BF16) `FINAL` data has not been captured or opened, and `validation_scope["scientific_acceptance"]` remains `False`.
2. **Hardware, Docker & Weight Gates Remain Pending (`G2` / `G3`):** T10 does not build live Linux/amd64 Docker images, download multi-GB model weights, or execute live GPU runs on the locked `A100 SXM 80 GB` configuration.

---

## 2. Statistical & Methodological Limitations Recorded in Report v3

1. **Few-Cluster Coverage Ceiling at $k = 3$ Runs (`FEW_CLUSTERS_COVERAGE_NOT_GUARANTEED`):**
   - Each cell in the frozen campaign has $k = 3$ independent replicate runs (`seeds 11, 29, 47`). As demonstrated in [`t10-statistical-validation.md`](file:///Users/quangtuan/Workspace/University/PhD/.worktrees/paper1-wp0-wp1/research/paper1-stochastic-service-queueing/results/reports/nvidia-remediation-v1/t10-statistical-validation.md), the convex hull of 3 symmetric cluster means has a theoretical sign-convex-hull upper bound of $1 - 2^{-(3-1)} = 0.75$ when between-run variance dominates within-run variance (empirical coverage `71.8%` at $k = 3$, rising to `90.2%` at $k = 10$ and `92.0%` at $k = 30$).
   - Every 3-run interval is therefore tagged `FEW_CLUSTERS_COVERAGE_NOT_GUARANTEED` and must be described in prose and tables as a **"95% hierarchical bootstrap percentile interval (3 runs; coverage not guaranteed at 95%)"**, never as an exact 95% frequentist confidence interval.
2. **Equal-Run Mean Cell Estimands (`equal_run_mean_*`):**
   - Per T10-D2 and §3.2, multi-run cell tail metrics (`p50`, `p95`, `p99` of `W` and `T_server`) are defined on both observed (`Q2`) and predicted (`Q1-serial`, `Q1-state`) sides as the equal-run mean of per-run quantiles $\frac{1}{k}\sum_{r=1}^k q_r$, not the quantile of a pooled multi-run mixture distribution.
3. **Simulation Uncertainty vs Empirical Resampling Uncertainty (`D5`):**
   - `Q1-serial` and `Q1-state` predictions are scenario-level Monte Carlo outputs (`QueuePolicy.mc_replications`, default `25` in `analysis/main/queue_models.py:56`). Rather than inventing an aggregate multi-run `mc_quantile_spread` or conflating MC spread with empirical run/block uncertainty, T10 passes the cell-level combined Monte Carlo standard error (`mc_se_wait_s` and `mc_se_total_s`, computed as $\sqrt{\sum_{r=1}^k \text{se}_r^2}/k$ in `evaluate.py:560-571, 2325-2334`) into `evaluate_near_zero_or_relative_metric` (`uncertainty.py:1089-1092`), flagging `MC_ERROR_NOT_NEGLIGIBLE` (`INCONCLUSIVE`) whenever `mc_se_s > mc_error_fraction * tolerance * abs(obs_full)` for relative metrics (or `mc_se_s > mc_error_fraction * tolerance` under the near-zero absolute floor).
4. **Sibling-Burst Grouping Key (`group_key`):**
   - In the current T5/T7 `FINAL` record schema, requests are ordered by `attempt_index` / `arrival_s` without a separate explicit burst-group field (`group_keys=None` in `evaluate.py:1294`), so consecutive arrival-order blocks of size $b = 100$ (with sensitivity $b \in \{50, 200\}$) preserve burst locality directly. When an explicit `group_keys` sequence is supplied to `build_run_blocks`, contiguous groups are kept in the same block without splitting across block boundaries.
5. **State-Dependent `Q1-state` Remains Gated on WP5 (`UNSUPPORTED_STATE_CONTRACT`):**
   - Without a frozen WP5 state-support contract in `FreezeContext`, `Q1-state` remains `UNSUPPORTED_STATE_CONTRACT` and is never coerced into `PASS` or `FAIL`.
6. **Degenerate Zero-Width Intervals & Boundary-Probability Adequacy (`D6-A2`):**
   - When all bootstrap resamples collapse to a single value (`L == U`), T10 never returns `PASS` solely because `L == U == 0`: zero-width intervals wholly outside `[-\tau, +\tau]` (`U < -\tau` or `L > +\tau`) with no non-degenerate blocking flag return `FAIL` (`NOT_ADEQUATE`), keeping `DEGENERATE_UNCERTAINTY`; all zero-width intervals inside or straddling `[-\tau, +\tau]` (`-\tau \le L = U \le +\tau`)—including boundary probabilities (`0.0` or `1.0` across clustered/dependent runs)—remain `INCONCLUSIVE` (`DEGENERATE_UNCERTAINTY`), because a request-level binomial Clopper–Pearson bound requires independent Bernoulli trials and does not bound cluster-correlated failures across $k = 3$ runs.
7. **Per-Model Residual-Pattern Gating (`D9`):**
   - Residual-pattern checks (`evaluate_residual_pattern_rule` in `analysis/main/uncertainty.py:1390-1425`) are evaluated independently per model (`service` on the within-stratum $C_{\text{adm}}$ axis; `Q0`, `Q1-serial`, and `Q1-state` on the $\rho$ axis across both `mean_wait_s` and `mean_total_s` in `analysis/main/evaluate.py:1923-2062`). When building per-run relative bias entries `(rel_bias, n_c)`, individual runs with observed mean below `ref_cutoff_s` (`0.001 s` on the $\rho$ axis at `evaluate.py:1967-1969` and on the within-stratum $C_{\text{adm}}$ axis at `evaluate.py:2030-2031`) are omitted for that run rather than dropping the entire stratum; $\rho$-axis groups with fewer than `2` strata are skipped at `evaluate.py:1973`, and `evaluate_residual_pattern_rule` returns `{"flagged": bool(flagged_pairs), "adjacent_biased_strata": [...]}` (`flagged=False, adjacent_biased_strata=[]` when fewer than 2 entries are supplied). Other diagnostic axes ($L_{\text{in}}$, $N$, task class, time) remain deferred to `T11` per `D9`.
8. **Manuscript & Package Synchronization Deferred to `T11`:**
   - Updating `README.md`, `manuscript/paper1_ru.tex`, and full paper-package narrative synchronization belongs to Task `T11`.

---

## 3. Corrections (Round 4 & Round 5)

- Corrected Item 3 to cite `QueuePolicy.mc_replications` (default `25` in `queue_models.py:56`), cell-level `mc_se_wait_s` / `mc_se_total_s` (`evaluate.py:2325-2334`), and the exact relative vs near-zero MC error comparison (`uncertainty.py:1089-1092`).
- Updated Item 6 (`D6-A2`, Round 5) to remove the request-level Clopper–Pearson binomial boundary `PASS` upgrade under within-run cluster dependence so all zero-width intervals inside `[-\tau, +\tau]` remain `INCONCLUSIVE` (`DEGENERATE_UNCERTAINTY`).
- Corrected Item 7 (Round 5) to describe the actual per-run `ref_cutoff_s` omission (`evaluate.py:1967-1969, 2030-2031`), `< 2` $\rho$-stratum skip (`evaluate.py:1973`), and exact return dictionary `{"flagged": ..., "adjacent_biased_strata": [...]}` of `evaluate_residual_pattern_rule` (`uncertainty.py:1390-1425`).
