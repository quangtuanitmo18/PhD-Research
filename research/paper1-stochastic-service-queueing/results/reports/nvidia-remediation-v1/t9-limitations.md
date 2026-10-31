# Task T9 Scope Boundaries & Limitations (`T9.6`)

- **Date:** `2026-10-26`
- **Task:** `T9 — Service Moments, Isolated S0, and Separated Queue Baselines (R23, R24, R25)`
- **Operational Gate Status:** `G0: SAFE_BLOCKED` (offline synthetic verification only; zero reads of real `FINAL` data, zero live GPU/vLLM/Docker execution, zero network downloads).

## 1. Offline Synthetic Data Scope & Unfitted Real `S0`

1. **No Real `FINAL` Data Access:** All `T9.0`–`T9.6` verification was performed strictly on deterministic synthetic datasets (`tests/analysis/t9_fixtures.py`). No real `FINAL` campaign bundles were opened, and no real isolated `S0` model has been fitted on live NVIDIA A100 SXM 80 GB (`configs/nvidia-campaign-v1.toml`: `NVIDIA_A100_SXM_80GB`) `E1` sequential capture data (`G3`/`G4` remain unexecuted while `G0` is `SAFE_BLOCKED`).
2. **Minimum Isolated `S0` Evidence Rule (`D3`):** Real `S0` fitting requires at least `min_rows_per_mode = 200` eligible isolated `SEQUENTIAL` `TRAIN` rows (`c_adm == 1`, `q_adm == 0`, `completed == True`, `state_qualified == True`) per generation mode (`FIXED_LENGTH` and `NATURAL_EOS`) and exact prompt-mark support `(generation_mode, input_tokens, output_max_tokens)`. Any shortfall or out-of-support mark produces `status = "UNSUPPORTED"` (`UNSUPPORTED_S0` in `Q0`/`Q1-serial`) rather than extrapolating across marks or evaluating a concurrent service model at `c_adm = 1`.

## 2. Queue Baseline Applicability Boundaries (`D1`–`D5`)

1. **`Q0` Analytical Pollaczek–Khinchine M/G/1 (`D1`):**
   - Emitted only for stationary open-loop `POISSON_RHO` runs (`E3`, `E5`, `OPEN_DEV`) with `rho0 = lambda * E[S0] < 1.0`.
   - Reports analytical mean waiting time `E[W]` and mean response time `E[T]` only; never emits tail quantiles (`p50`/`p95`/`p99`) or deadline violation probabilities.
   - At `rho0 >= 1.0`, `Q0` returns `status = "NO_STATIONARY_MEAN"` with `mean_wait_s = None` and `mean_total_s = None` (never substituting `max(services)` or simulated values).
   - For time-varying `PERIODIC_POISSON` (`E4`), `Q0` returns `status = "NOT_APPLICABLE_ARRIVALS"`. For closed-loop (`E2`) or sequential (`E1`) runs, `Q0` returns `status = "NOT_APPLICABLE_CLOSED_OR_SEQUENTIAL"`.
2. **`Q1-serial` Finite-Horizon FCFS Single-Server Simulation (`D1`, `D2`, `D4`):**
   - Driven exclusively by frozen concrete schedule `planned_offset_s` (`FROZEN_CONCRETE_SCHEDULE`) and empty initial system state (`FINITE_WINDOW_EMPTY_START`), drawing `S0` once per request per Monte Carlo replication (`mc_replications = 200`, `base_seed = 20261013`, SHA-256 seed derivation).
   - Monte Carlo standard errors (`mc_se_*`) quantify simulation noise across fixed-seed replications of a single run; they do **not** represent multi-run experimental uncertainty (`T10`).
   - **Multi-run strata (Round 3):** stratum-level `mean_*` values are the equal-run mean of per-run MC means, and stratum `mc_se_*` is the MC standard error of that equal-run mean, `sqrt(Σ se_i²) / k` (runs use independent derived seeds). Stratum `mc_quantile_spread` is `null` with `mc_quantile_spread_status = "NOT_SUPPORTED_MULTI_RUN_AGGREGATE"`, because averaging per-run 2.5%/97.5% bounds is not a percentile range of the aggregate; per-run spreads are kept verbatim in `per_run_mc_quantile_spread` keyed by `run_id`. Stratum `p50`/`p95`/`p99` remain the equal-run mean of per-run pooled MC quantiles (a descriptive point summary, not a quantile of the pooled multi-run distribution). This is simulation variability only, not T10 experimental uncertainty.
3. **`Q1-state` Admission-State-Conditioned K-Slot Simulation (`D5`):**
   - Remains `status = "UNSUPPORTED_STATE_CONTRACT"` unless an explicit `StateSimulationContract` with `state_support_verified = True` and a frozen WP5 decision document (`decision_doc_relpath`, `decision_doc_sha256`) is bound in `QueuePolicy`. Setting `K = 16` from `max_num_seqs` without verified vLLM running-set semantics is forbidden by Runbook §16.1 item 6.
4. **`Q2` Empirical Measurement Reference:**
   - Labeled strictly as `status = "EMPIRICAL_MEASUREMENT"` (`estimation_mode = "EMPIRICAL_MEASUREMENT"`). `Q2` summarizes realized `FINAL` delays for comparison and is never treated as a predictive queue model.

## 3. Deferred `T10` Scope (Uncertainty, Adequacy Thresholds, and Provenance)

1. **No Adequacy `PASS`/`FAIL` Labels in `T9` (`D6`):**
   - `EvaluationReport` v2 (`paper1-final-evaluation-report-v2`) removes all pooled `ADEQUATE`/`INADEQUATE` strings and sets `adequacy = {"RQ1": "PENDING_T10", "RQ2": "PENDING_T10", "RQ3": "PENDING_T10", "RQ4": "PENDING_T10"}`, `validation_scope.uncertainty_validation_status = "PENDING_T10"`, and `validation_scope.scientific_acceptance = False`.
2. **Legacy Pooled Bootstrap & Near-Zero Reference Guard:**
   - The legacy pooled block-bootstrap helper is retained solely under `legacy_pooled_block_bootstrap_mean_total_s` with `status = "LEGACY_PENDING_T10"`. Per-stratum multi-run replicate uncertainty, stratified bootstrap CIs, formal adequacy thresholds (including near-zero reference thresholds where `abs(observed) < 1e-3` (1 ms) currently sets `relative_error = None, near_zero_reference = True`), and full live provenance verification belong to **Task `T10` (`R21, R22, R26–R28`)**.
