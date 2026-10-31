# P1-NV-REM-T8 — Task T8 Baseline Snapshot & Mathematical Counterexamples (`T8.0`)

- **Date:** 2026-10-26
- **Worktree:** `codex/paper1-wp0-wp1` (`/Users/quangtuan/Workspace/University/PhD/.worktrees/paper1-wp0-wp1/research/paper1-stochastic-service-queueing`)
- **Execution Plan:** [`docs/plans/2026-10-26-t8-model-freeze-crps-implementation-plan.md`](../../../docs/plans/2026-10-26-t8-model-freeze-crps-implementation-plan.md)
- **Master Plan:** [`docs/plans/2026-10-16-paper1-nvidia-review-remediation-plan.md`](../../../docs/plans/2026-10-16-paper1-nvidia-review-remediation-plan.md)
- **SDD Snapshot Directory:** `/Users/quangtuan/Workspace/University/PhD/.worktrees/paper1-wp0-wp1/.superpowers/sdd/2026-10-26-t8-model-freeze-crps/`
- **Gate Status at Baseline:** `G0 SAFE_BLOCKED`, `G2` pending, `T7_OFFLINE_READY_FOR_EXTERNAL_REVIEW`, `T8` in progress, `T9`/`T10` pending.

## 1. Pre-Edit File SHA-256 Inventory (`baseline-files/` & `baseline-sha256.json`)

| File | Role in T8 | Pre-T8 SHA-256 |
| --- | --- | --- |
| `analysis/main/service_model.py` | Modified in T8 | `55a18e283438657df9de93afa8791c3d4bc940fa3687f18e6a4cb9f782dff17f` |
| `analysis/main/evaluate.py` | Modified in T8 | `f6b255b2d8015fc361bfeb780b4bc51fb86d5f7771c6d0f636308daac6b26fcc` |
| `analysis/main/length_model.py` | Read-only dependency (must not change) | `51aafdfd7760662f7cd5f0bacc572deb21afe2dbacd082e271a66671ef150ed8` |
| `analysis/main/queue_models.py` | Read-only dependency (must not change) | `60ea2aa21e57274354aeadf040c734b195914266c1a2532a2b2a7656de2a412a` |
| `tests/analysis/test_service_models.py` | Modified in T8 | `1e1063fe43f68c76b1cabaee40fb90e487884f0f684d64155f2d11c956e46259` |
| `tests/analysis/test_evaluation.py` | Modified in T8 | `64d4790b4dda6aa6065f5f293bcd0e9d0b12299828abe634c75d2f46f10eca9a` |
| `src/paper1/nvidia_release.py` | Modified in T8.6 (`REQUIRED_RELEASE_SOURCE_FILES` only) | `ebc0eadc59505cd2893bc4fbc90ce72810401a3a771c036987758cc8d26a39a1` |
| `environment/nvidia/release.json` | Regenerated in T8.6 | `f363753dfd65dc91d3ec1d625f8339dcfbec0f734df95da8bcc8d83dae902549` |
| `docs/plans/2026-10-16-paper1-nvidia-review-remediation-plan.md` | Updated in T8.6 | `7f0e2a8e0f80b9b1a8b0a97f4e72b54154ec37519551e4b6e18d6a8e461f1aaa` |
| `analysis/main/probability_scores.py` | New in T8.3 | *(absent pre-T8)* |
| `tests/analysis/test_probability_scores.py` | New in T8.3 | *(absent pre-T8)* |
| `tests/analysis/t8_fixtures.py` | New in T8.0 | *(absent pre-T8)* |

## 2. Protected Historical Checkpoints & Accepted T7 Hashes

All 8 protected historical checkpoints in `docs/decisions/2026-10-16-nvidia-remediation-baseline.md` match 100%:
- `configs/protocol-v1.toml`: `34fcbdb333fd5b1bb4eeeb62e702931a1bb250c9bb68d5e5373408a2e6dff1c0`
- `configs/wp2a-mac-pilot-v1.toml`: `1c7c6d6991c0af5529b6d7c704673084f576712ba3458db66621b9d339b282cc`
- `configs/nvidia-campaign-v1.toml`: `8c19724fdb20e79bb1918b65eb383486ce46af3ff303bba6bea2075577c62a21`
- `results/derived/mei-v10-mlx-instrumented-v1/timing-rows.jsonl`: `aa8d2e4e04d77fe51d39d3a5cac152645a673f27595f52f5f580dbaa79d04194`
- `results/derived/mei-v10-mlx-instrumented-v1/manifest.json`: `7e2f2df7bb40d76fde2fec90d5f499436505ca22fb1e85e3c7e7521bc75cd4a6`
- `results/reports/2026-10-12-v10-engine-residence-diagnostic/results.json`: `ea31f056da17e148e5d96bc350058ef16f7561620d1082ac5fbe005d3eb3518b`
- `results/reports/2026-10-12-v10-engine-residence-diagnostic/predictions.jsonl`: `578475951822057ddf98109de8dfb3af6577bfe573a830eb64d48a0c6bf0a151`
- `environment/nvidia/release-assets-v1/manifest.json`: `ae468d4dee39dae357166091bbae0f31d7f909d031c5148b896866ab7c640d1b`

Accepted T7 files (frozen during T8):
- `src/paper1/nvidia_commands.py`: `7d1f6081ac79b8d8770ae44bb710440c20c1c74bdcdebdf09c77ff33f07b903d`
- `src/paper1/nvidia_campaign.py`: `74694f746703fb11db2727b0e30742fa91356e6b5c5f6fea2f7e8545fad51006`
- `environment/nvidia/OPERATOR_HANDOFF.md`: `db89f5e9c059d3d84c9b6ed1807d0572d4b647a80b5280838477494cecb5c86a`
- `environment/nvidia/prepare-operator-inputs.py`: `c861adfb62423fe6f677cfd75122eef92c9b472e51cf06ef3fed8c35989b89e6`
- `environment/nvidia/session.env`: `4884592ad6be9702f76e4b3549ea99f9c7fb0418e092e34268b74beb785fe210`
- `tests/test_nvidia_operator_workflow.py`: `b2f859d0f0078b54dad4ee4933ac6dc6809e29eb1ec15003518667468d13a5d4`
- `tests/operator_workflow_fixtures.py`: `80025495006c2eb3c8a7c6fcf33990faa8de5156f836c793ba9444155a9063c5`

## 3. Baseline Test Execution (`T8.0`)

Command:
```sh
PYTHONDONTWRITEBYTECODE=1 .venv/bin/pytest -q -rs -p no:cacheprovider tests/analysis/test_service_models.py tests/analysis/test_evaluation.py
```
Result:
```text
......                                                                   [100%]
6 passed in 1.16s
```
No real `FINAL` or `sealed-final` data was accessed.

## 4. Reproduced Pre-T8 Mathematical & Integrity Counterexamples (`R21`)

1. **Observation-Only CRPS Truncation (`analysis/main/service_model.py:338-359`):**
   - For deterministic point forecast at $a = 100\,\text{s}$ ($F(s) = \mathbf{1}\{s \ge 100\}$) and observation $y_{\text{obs}} = 1\,\text{s}$, the true CRPS is $|100 - 1| = 99.0\,\text{s}$.
   - Pre-T8 `crps_from_cdf(lambda s: float(s >= 100.0), 1.0)` defaults to `upper = max(4.0 * y_obs, 2.0) = 4.0` with `steps = 400` ($h = 0.01$) and returns **`3.005`**, truncating $95.995\,\text{s}$ of the forecast tail.
   - Even for point forecast at $a = 1.0\,\text{s}$ and $y_{\text{obs}} = 1.5\,\text{s}$ (inside $[0, 6]$), pre-T8 `crps_from_cdf(lambda s: float(s >= 1.0), 1.5)` returns **`0.495`** instead of `0.5` due to unsplit trapezoidal steps across the step discontinuities at $s=1.0$ and $s=1.5$.
2. **Incomplete Manifest Hash & Unchecked Winner (`analysis/main/service_model.py:432-469`):**
   - Pre-T8 `freeze_models` hashes only `winning_family`, `mean_crps_by_family`, `per_run_crps_by_family`, `candidate_failures`, a partial subset of `service_model` (`weights`, `dispersion`, `feature_names`, `uses_q`, `empirical_samples`), and a partial subset of `length_model` (`weights`, `feature_names`, `converged`, `feature_means`, `feature_stds`).
   - It omits `service_model.family`, `service_model.contract`, `length_model.contract`, feature/selection/evaluation/CRPS policies, `S0` identity, and source file digests, and does not verify `models["service"] == selection_report.winning_model`.
3. **Optional External Anchor & Missing Content Re-Verification (`analysis/main/evaluate.py:57-75`):**
   - Pre-T8 `evaluate_final` makes `expected_manifest_sha256` optional (`None` by default) and only compares `frozen_manifest.manifest_sha256 != expected_manifest_sha256` without recomputing the canonical payload hash or checking source/policy digests before iterating `final_bundles`.
4. **Silent Non-Convergence & Subtraction Cancellation in `_regularized_gamma_p` (`analysis/main/service_model.py:238-276`):**
   - Fixed 200-iteration loops exit silently without raising when unconverged, and upper tail $Q(a, x)$ is computed indirectly by subtracting $P(a, x)$ from $1$, losing significance in the far upper tail.

## 5. Reference Sources & Synthetic Oracle Values (§5 of T8 Plan)

- **Reference A:** `scoringrules` CRPS representations and empirical-distribution scoring (`https://github.com/frazane/scoringrules/blob/main/docs/crps_estimators.md`).
- **Reference B:** `scoringrules` maintained closed-form implementation (`https://raw.githubusercontent.com/frazane/scoringrules/main/scoringrules/core/crps/_closed.py`, functions `lognormal`, `gamma`, `exponential`).
- **Reference C:** Jordan, Krüger, and Lerch (2019), *Evaluating Probabilistic Forecasts with scoringRules*, JSS 90(12), `doi:10.18637/jss.v090.i12`.
- **Synthetic Oracle Values (`OFFLINE_SYNTHETIC`):**
  - Point mass $a=100$, $y=1 \implies \text{CRPS} = 99.0$
  - Point mass $a=1$, $y=1.5 \implies \text{CRPS} = 0.5$
  - Two-point empirical/mixture support $(0, 2)$ with weights $(1/4, 3/4)$ at $y=1 \implies \text{CRPS} = 5/8 = 0.625$ (whereas the incorrect weighted average of component CRPS scores is $\frac{1}{4}|0-1| + \frac{3}{4}|2-1| = 1.0$)
  - $\text{Exp}(\text{scale}=2)$, $y=1$ (tested at both $\text{Gamma}(k=1, \theta=2)$ and $\text{Weibull}(k=1, \lambda=2)$) $\implies 0.4261226388505336944151981399647218138$
  - Exponential mixture scales $(1, 10)$, weights $(1/4, 3/4)$, $y=1 \implies 2.441160082034205667352406867686370661$
  - $\text{Lognormal}(\mu=0, \sigma=2)$, $y=1 \implies \approx 0.826088662765524$
