# Task T9 Baseline Snapshot & Defect Counterexamples (`T9.0`)

- **Date:** 2026-10-26
- **Worktree:** `/Users/quangtuan/Workspace/University/PhD/.worktrees/paper1-wp0-wp1/research/paper1-stochastic-service-queueing`
- **Git `HEAD`:** `1fdec1afa06f303742ef4fa4b3ec9b8defa7aa10`
- **SDD Snapshot Directory:** `/Users/quangtuan/Workspace/University/PhD/.worktrees/paper1-wp0-wp1/.superpowers/sdd/2026-10-26-t9-queue-moments-baselines/`
- **Execution Mode:** `OFFLINE_SYNTHETIC` (`G0: SAFE_BLOCKED`, `G2: PENDING_LIVE_HOST_AND_NETWORK`, `G5: PENDING_LIVE_EXECUTION`)

---

## 1. Pre-T9 File SHA-256 Manifest

### 1.1 Files in T9 Edit Whitelist (Saved in `baseline-files/`)

| Relative Path | Pre-T9 SHA-256 |
|---|---|
| `analysis/main/service_model.py` | `8d06ef4463ccc9f5642a2a8ffb8bb39aeb11f64fb6d1188eca3751e537532fea` |
| `analysis/main/queue_models.py` | `60ea2aa21e57274354aeadf040c734b195914266c1a2532a2b2a7656de2a412a` |
| `analysis/main/evaluate.py` | `d829a25c2fde3b901c29c5eb6c8fa086370204a33ee85a4941653537c010ebea` |
| `tests/analysis/test_service_models.py` | `a8a836b63bb4cc5d77fb0e5aa92e0bbe5ae9927440c81c2e261398668756a9a2` |
| `tests/analysis/test_queue_models.py` | `efc2a2ca421a9ea9f0a8d86959aad8205965780274a1a20b00e551f7c6ddf244` |
| `tests/analysis/test_evaluation.py` | `760852ce166f5a9dcacdc9bc14ef8c70225093552c326008db6bb152b770c970` |
| `environment/nvidia/release.json` | `1b36ad9bde6b09ae961abd75b2f766cbe0391c77c4835d33327f56e876102cda` |
| `docs/plans/2026-10-16-paper1-nvidia-review-remediation-plan.md` | `744d166268d0332b6ba439045b7a23f615219320928cd7df5e1823ec50b4e101` |

### 1.2 Read-Only Modules (Must Remain Byte-Identical Throughout T9)

| Relative Path | Locked SHA-256 |
|---|---|
| `analysis/main/probability_scores.py` | `5b26666900f5ff754295522b54da589609fd60f82f801432a2bdec7b27d7a2b3` |
| `analysis/main/length_model.py` | `51aafdfd7760662f7cd5f0bacc572deb21afe2dbacd082e271a66671ef150ed8` |
| `src/paper1/nvidia_release.py` | `8791c801b4a3cef98d2d188f998917509bdc85ed4a6d62e5beebfa2a4aaa8ccc` |

---

## 2. Baseline Test Suite Execution

Command:

```bash
.venv/bin/pytest -q -rs -p no:cacheprovider tests/analysis
```

Result:

```text
........................................................................ [ 97%]
..                                                                       [100%]
74 passed in 24.04s
```
(Re-measured in Round 3 by replaying `baseline-files/` into a clean temp tree without `t9_fixtures.py`. Breakdown by collection: `8` in `test_evaluation.py`, `4` in `test_length_model.py`, `11` in `test_probability_scores.py`, `4` in `test_queue_models.py`, `47` in `test_service_models.py`. The Round-2 edit to "77 passed" was incorrect and is withdrawn.)

---

## 3. Baseline Defect Counterexamples (`T9-D1` through `T9-D9`)

1. **`T9-D1` (`_predict_mean_service` and `_median_from_cdf` return medians instead of means for LogNormal):**
   - For $\text{LogNormal}(\mu=0, \sigma=1)$, `_predict_mean_service(model_ln, x_fixed, z_iso, 256)` returns `1.0` ($\exp(\mu)$, the median) and `evaluate._median_from_cdf` returns `1.000000003259629`, whereas the true first moment is $\mathbb{E}[S] = e^{1/2} = 1.6487212707001282$ and true second moment is $\mathbb{E}[S^2] = e^2 = 7.38905609893065$.
2. **`T9-D2` (Gamma and Weibull predicted service values in `evaluate_final` use 0.5-quantile medians instead of analytical first/second moments):**
   - For $\text{Gamma}(k=1, \theta=e^{1/2})$, `evaluate_final` uses `_median_from_cdf` = `1.142806496936828` instead of $\mathbb{E}[S] = k\theta = 1.6487212707001282$ and $\mathbb{E}[S^2] = k(k+1)\theta^2 = 5.436563656918091$.
   - For $\text{Weibull}(k=2, \lambda=1.2786211076671143)$, `evaluate_final` uses `_median_from_cdf` = `1.064521896187216` instead of $\mathbb{E}[S] = \lambda \Gamma(1+1/k) = 1.1331484530668263$ and $\mathbb{E}[S^2] = \lambda^2 \Gamma(1+2/k) = 1.6348719369718785$.
3. **`T9-D3` (Online service moments are missing; `evaluate_final` inverts `online_cdf` at `0.5` and squares per-request medians):**
   - In `analysis/main/evaluate.py:216-245`, `evaluate_final` computes `pred_s = _median_from_cdf(online_cdf(...))` and then computes `es = sum(s_svc) / len(s_svc)` and `es2 = sum(v * v for v in s_svc) / len(s_svc)` from the medians `s_svc`, omitting within-distribution variance $\text{Var}(S \mid N=n)$ and mixture second-moment law $\mathbb{E}[S^2] = \sum_n p(n) \mathbb{E}[S^2 \mid N=n]$.
4. **`T9-D4` (No isolated `S0` fit or freeze binding):**
   - `FreezeContext.s0_identity` is fixed at `{"status": "PENDING_T9", "notes": "Isolated S0 law binding is deferred to T9."}`, and `evaluate_final` uses the concurrent `frozen_manifest.service_model` conditioned on realized `FINAL` `(c_adm, q_adm)` rather than an isolated `S0` fitted on `SEQUENTIAL` rows with $C_{\text{adm}}=1, Q_{\text{adm}}=0$.
5. **`T9-D5` (`Q0` `mg1_mean` lacks structured applicability/status and `evaluate_final` fabricates fallback waits on $\rho \ge 1$):**
   - `mg1_mean(1.0, 1.0, 2.0)` raises `NoStationaryMean: M/G/1 unstable: rho=1.000000 >= 1.0`, and `evaluate_final` catches `NoStationaryMean` at line 248 (`q0_waits.append(sim.waits[-1] if sim.waits else 0.0)`) and substitutes the last simulated `Q1-serial` wait as the `Q0` analytical mean wait. It also estimates $\lambda$ from observed `FINAL` arrival timestamps (`(len(s_arr) - 1) / span`) and runs `mg1_mean` on non-stationary `E4` (`PERIODIC_POISSON`) and `E1`/`E2` (`SEQUENTIAL`/`CLOSED_LOOP`) runs.
6. **`T9-D6` (`Q1-serial` in `evaluate_final` is a deterministic single trajectory of medians with `seed=20261013`):**
   - `evaluate_final` passes `lambda i, _rng, _sv=s_svc: _sv[i]` into `simulate_serial`, turning `Q1-serial` into a deterministic D/D/1 trajectory driven by median predictions rather than Monte Carlo replications drawing from the service law.
7. **`T9-D7` (`simulate_state` lacks request-ID tie-breaking and scenario-level replication wrapper):**
   - `simulate_state` takes raw `arrivals: Sequence[float]` without `(planned_offset_s, request_id)` deterministic tie-breaking, and `evaluate_final` does not expose `Q1-state` status (`UNSUPPORTED_STATE_CONTRACT` when no frozen WP5 contract exists).
8. **`T9-D8` (`evaluate_final` pools all `FINAL` bundles into one unstratified metric dictionary and leaks `FINAL` outcomes):**
   - `evaluate_final` pools `all_services`, `all_waits`, `all_totals`, `q0_waits`, and `q1_totals` across all bundles regardless of `(model_id, stage, arrival_mode, rho_nominal)` and reads `rec["c_adm"]`, `rec["q_adm"]`, and `rec["arrival_s"]` from `FINAL` records without verifying frozen schedule hashes.
9. **`T9-D9` (`evaluate_final` emits premature pooled `ADEQUATE` / `INADEQUATE` / `INCONCLUSIVE` labels before T10):**
   - Baseline `evaluate_final` returns `adequacy={"service_mean": "INADEQUATE", "tail_p99": "INCONCLUSIVE"}` using pooled point comparisons and an inline bootstrap loop before T10's hierarchical bootstrap / Wilson interval gates exist.

### Audit of Existing Test to Replace in `T9.5`
- `tests/analysis/test_evaluation.py::test_c7_i4_evaluate_final_runs_q0_q1_queue_models_checks_p99_error_and_hierarchical_bootstrap` currently asserts the buggy baseline behavior (`report.adequacy["tail_p99"] == "INADEQUATE"` on unstratified pooled `FINAL` records without schedule hashes or isolated `S0`). Per §7 `T9.0`/`T9.5`, this test will be replaced by `test_t9_queue_ladder_is_stratified_and_leakage_free`.
