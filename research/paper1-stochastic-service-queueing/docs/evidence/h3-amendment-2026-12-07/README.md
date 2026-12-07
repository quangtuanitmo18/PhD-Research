# H3 amendment: verification evidence (2026-12-07)

**Status: evidence for a DRAFT Category B amendment (pre-DEV), NOT signed.** PILOT_ONLY and synthetic. The rule was fixed before any Monte Carlo run. The Monte Carlo only characterises it; nothing was tuned. No GPU was used, no FINAL data was read, and no SELECTION row was used for fitting. Only numeric and structural fields were read: token counts, timings, ids and decision ids. No prompt or output text was read or stored.

## Verdict

- **No stop condition fired.** REJECTED is 0/2000 under Null A and 0/2000 under Null B (both well below 5 %). Under Alt C2 it is 2000/2000 (well above 50 %).
- **Alt C1 does not show the low power the external check expected.** The external check expected about 8–16 % REJECTED. Here Alt C1 is REJECTED in 2000/2000 replications. The likely reason: in this pilot-2 calibration the kernel residual is tight (σ ≈ 0.077 on the log scale), so the slowdown from requests admitted later dominates the residual.
- **Under both nulls, the 0.92 load has a mechanical negative bias:** mean per-run R is about −0.107. The likely cause: when the queue is non-empty, a request that finishes early frees its slot inside its own predicted window, so one more admission lands in that window. This pulls R̄ to about −0.043. The pooled 3-seed decision still gives HOLDS in about 92 % of replications and UNDECIDED in about 8 %.
- **Pilot 2:** the rule gives R between +0.06 and +0.63 in the open-loop runs (lognormal kernel). In all but two runs it is well above +0.10. The reviewer's near-zero predicted-window values were **not reproduced** (see "Comparison with the reviewer's replay").

## Rule as implemented (`scripts/h3_common.py`)

- S_hat_i = E[S_i | x_i, z_i, N_i] and r_i = ln S_i − E[ln S_i | ·].
- t_adm,i is the `monotonic_ns` of the FIRST_SCHEDULED event. The decision id comes from the same event.
- A_pred,i counts the requests j whose first schedule falls in (t_adm,i, t_adm,i + S_hat_i]. Requests with the same decision id are excluded, and only FIRST_SCHEDULED events are counted (never READMITTED).
- Interior filter: request i is kept only if t_adm,i + S_hat_i ≤ max_j t_adm,j.
- ΔA_i = A_pred,i − λ_r S_hat_i, with λ_r = ρ_nom × λ̂_cap.
- R is the Spearman correlation of r_i and ΔA_i, with average ranks for ties.
- R̄_s is the mean of R over the three loads. The 95 % t interval uses df = 2 (t = 4.3027).
- Decision against the ±0.10 margin:
  - HOLDS if the interval lies strictly inside (−0.10, +0.10);
  - REJECTED if it lies strictly outside [−0.10, +0.10];
  - UNDECIDED otherwise.

**Spearman ρ is unchanged by the family constant.** For every family, E[ln S] = η_i + c_family:
- lognormal: c = 0;
- gamma: c = ψ(k) − ln k;
- Weibull: c = −γ_E/k.

So r_i = ln S_i − η_i − c_family, and a constant shift does not change ranks. The family closed forms therefore do not change R. A family changes R only through S_hat (window length, ΔA) and through its own fitted η.

## Kernel parametrisation check (`analysis/main/service_model.py`, paper1-main-campaign-code worktree, read only)

`service_distribution_spec` (lines 1222–1270) matches the brief's closed forms. There is no mismatch:

| Family | What exp(η) is in the code | Parameters in the code | Closed forms used here |
|---|---|---|---|
| lognormal | the median | (μ = η, σ = dispersion) | E[S] = exp(μ + σ²/2), E[ln S] = μ |
| gamma | the mean | k = 1/disp², θ = exp(η)/k | E[S] = kθ, E[ln S] = ψ(k) + ln θ |
| weibull | the scale λ | k = 1/b | E[S] = λΓ(1 + 1/k), E[ln S] = ln λ − γ_E/k |

Two code details to carry into the rule text:
1. η is clamped to [−20, 20].
2. The dispersion is floored per family: 0.05 for lognormal and gamma, 0.039 for Weibull. **In the Alt C1 world the fitted lognormal σ hits this floor (0.05)**, so S_hat there carries the floor's σ²/2.

Numeric check (`outputs/pilot2-h3.json`, `kernels.*.*.param_check`) on 10 TRAIN requests per family:
- Closed-form E[S] against `distribution_moments`: at most 3e-16 relative difference.
- Closed-form E[ln S] against a 4 000-point quantile integral using `distribution_quantile`:
  - lognormal: 0;
  - gamma: 3.5e-7;
  - Weibull: 1.0e-5 (quadrature error).

In the Monte Carlo, the closed form was checked against `service_distribution_spec` for the fitted kernels: the largest difference was 7e-16.

## (a) Pilot-2 open-loop check (`scripts/pilot2_check.py`)

### Data and capacity

- Data: `~/paper1-results/nvidia-campaign-v4-pilot-pilot2/analysis-extract-001/raw/<run>/`. The files read were `observations.json` (`request_rows` + `observations`, joined by `request_id`), `bundle.json` (split, `warmup_plan` ρ_nom and λ_cap) and `evidence/admission-trace.jsonl`.
- λ̂_cap comes from `qualification/capacity-{main7b,external3b}.json` (`lambda_cap_hat_rps`):
  - main7b: 1.5254128 rps;
  - 3B: 2.4228144 rps.

  Both equal `warmup_plan.lambda_cap` of every run (asserted in the script) and `manifest/main-manifest.json`.

### Service time and clock

- S_i = `request_rows.S_ms`. This is R4.4's native definition: `native_output_envelope_ns` (COMPLETED) − `native_scheduled_ns` (FIRST_SCHEDULED), per `src/paper1/vllm_admission.py` lines 4052–4085.
- I recomputed S from the trace's native fields and compared it with `S_ms`. The largest difference in any run is 0.0000 ms.

### Kernel fit

- Kernels were fitted with `analysis.main.service_model.fit_service` (`v4_contract()`, natural block). Features: [1, ln(1+L), ln(1+N), ln C_adm]. There is no task class, no ρ and no Q.
- Fit data: completed, state-qualified NATURAL_EOS rows of the **TRAIN** runs only.
- main7b: 7 920 rows from CL-MIX1 K01/K04/K16 s11, OPEN-DEV RHO040/075/092 s11, LONG-RHO075 s11 and E6-BURST075 s11.
- main7b lognormal fit: w = (−4.515, 0.0094, 0.9959, 0.0988), σ = 0.0767.
- 3B: fitted on its own TRAIN runs (CL-MIX1-3B-K04 s11 and OPEN-DEV-3B-RHO075 s11).
- **Every TRAIN run in the table below is in-sample for its kernel.**

### Trace audit (each analysed run)

- Event kinds are QUEUED, FIRST_SCHEDULED and COMPLETED only, with equal counts. There are no READMITTED events.
- The only `clock_domain_id` is `paper1-host-monotonic`. It is shared by `monotonic_ns` and the native fields.
- No event belongs to another run or to warm-up: every `external_request_id` is `chatcmpl-<run_id>-measurement-*`.
- FIRST_SCHEDULED engine ids and request rows match one to one (0 missing in either direction).
- Multi-request decision groups are present, for example 74 in LONG-RHO092; they are handled by the decision-id exclusion.

### Per-run results

Lognormal kernel unless a column says otherwise. Columns:
- **R (mono):** the rule's R with t_adm from `monotonic_ns`, as specified.
- **R (native):** the same rule with `native_scheduled_ns`.
- **unc A:** uncentred Spearman(r, A_pred) on kept requests.
- **unc A, all:** the same with no interior filter.
- **ρ(r, Ŝ):** Spearman(r, S_hat).
- **real, all / real, kept:** realised window (t_adm, t_adm + S_i].
- **perm ref:** the fixed-trace permutation diagnostic reference for the realised window, as mean [2.5 %, 97.5 %]. The trace is held fixed, residuals are permuted among kept requests, S_perm = exp(E[ln S] + r_perm), and the realised window is recomputed. 200 permutations, seed `sha256(20261207, run, family)`. It measures the window-length (mechanical) part of the realised-window correlation.

| Run | Split | ρ_nom | n kept | excl. | R (mono) | R (native) | unc A | unc A, all | ρ(r, Ŝ) | real, all | real, kept | perm ref | R gamma / Weibull |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| external3b-OPEN-DEV-3B-RHO075-seed11 | TRAIN | 0.75 | 1093 | 7 | +0.504 | +0.504 | +0.272 | +0.280 | +0.017 | +0.364 | +0.357 | +0.105 [+0.052, +0.160] | +0.504 / +0.493 |
| main7b-OPEN-DEV-LONG-RHO075-seed11 | TRAIN | 0.75 | 5488 | 12 | +0.487 | +0.487 | +0.305 | +0.307 | +0.063 | +0.390 | +0.388 | +0.116 [+0.094, +0.139] | +0.487 / +0.438 |
| main7b-OPEN-DEV-LONG-RHO092-seed47 | SELECTION | 0.92 | 5484 | 16 | +0.120 | +0.120 | +0.087 | +0.088 | +0.028 | +0.190 | +0.189 | +0.149 [+0.122, +0.171] | +0.118 / +0.041 |
| main7b-OPEN-DEV-NOSAMPLER-RHO092-seed47 | SELECTION | 0.92 | 1085 | 15 | +0.060 | +0.060 | +0.079 | +0.095 | +0.040 | +0.205 | +0.191 | +0.162 [+0.109, +0.218] | +0.057 / −0.001 |
| main7b-OPEN-DEV-RHO040-seed11 | TRAIN | 0.40 | 213 | 7 | +0.540 | +0.540 | +0.360 | +0.366 | +0.000 | +0.439 | +0.435 | +0.086 [−0.052, +0.222] | +0.539 / +0.397 |
| main7b-OPEN-DEV-RHO040-seed47 | SELECTION | 0.40 | 214 | 6 | +0.612 | +0.612 | +0.393 | +0.411 | −0.008 | +0.476 | +0.461 | +0.111 [−0.033, +0.247] | +0.613 / +0.506 |
| main7b-OPEN-DEV-RHO075-seed11 | TRAIN | 0.75 | 210 | 10 | +0.628 | +0.628 | +0.346 | +0.376 | −0.030 | +0.436 | +0.410 | +0.103 [−0.025, +0.248] | +0.626 / +0.448 |
| main7b-OPEN-DEV-RHO075-seed47 | SELECTION | 0.75 | 207 | 13 | +0.236 | +0.236 | +0.230 | +0.214 | +0.065 | +0.283 | +0.306 | +0.120 [−0.030, +0.254] | +0.226 / +0.043 |
| main7b-OPEN-DEV-RHO092-seed11 | TRAIN | 0.92 | 207 | 13 | +0.491 | +0.491 | +0.370 | +0.408 | +0.184 | +0.484 | +0.456 | +0.128 [−0.031, +0.251] | +0.478 / +0.228 |
| main7b-OPEN-DEV-RHO092-S-seed47 | SELECTION | 0.92 | 538 | 12 | +0.280 | +0.280 | +0.109 | +0.143 | −0.030 | +0.241 | +0.212 | +0.128 [+0.062, +0.202] | +0.276 / +0.203 |
| main7b-PILOT-E6-BURST075-seed11 | TRAIN | 0.75 | 1090 | 10 | +0.571 | +0.571 | +0.349 | +0.357 | −0.013 | +0.435 | +0.427 | +0.123 [+0.070, +0.181] | +0.570 / +0.475 |

- **Clock choice:** the largest |R(mono) − R(native)| over all runs and all three families is 2.0e-4. The excluded counts are identical under both clocks.
- **Scope of the 3-seed verdict:** pilot 2 has at most two seeds per load, so no 3-seed verdict is computed. The values above are per-run only.
- BURST075 is not a Poisson run. Its λ_r is the planned mean rate (ρ_nom × λ̂_cap).

### Comparison with the reviewer's replay

The reviewer's replay used a simple OLS kernel, no centring and no censoring filter. It reported:
- realised window: 0.08–0.13;
- predicted window: −0.038 at LONG-RHO092 s47 (band −0.067 to −0.010), −0.011 at LONG-RHO075 s11, and about 0 in the 220-request runs.

These numbers are **not reproduced** here. With the M3 kernel:
- The realised window is 0.19–0.48.
- Uncentred predicted-window values with no filter are +0.088 at LONG-RHO092 s47, +0.307 at LONG-RHO075 s11 and +0.21 to +0.41 in the 220-request runs.

`scripts/reviewer_style.py` (`outputs/reviewer-style-crosscheck.json`) tries two simpler kernels:
- **K-lin:** S linear in (N, L), fitted by OLS on S.
- **K-logN:** log-linear in (N, L) with no ln C_adm.

Neither gives the reviewer's values. K-lin changes sign with load: −0.43 at RHO040 s11 and +0.55 at LONG-RHO092 s47. So the statistic depends strongly on the kernel, and the reviewer's exact kernel and S definition are needed to reconcile.

## (b) Monte Carlo (`scripts/calibrate_worlds.py`, `scripts/mc_h3.py`)

### Design

- **Calibration** (`outputs/world-cal.json`, pilot-2 main7b **TRAIN** rows only):
  - Marks: 7 920 (L, N) pairs. Mean N is 670 and mean L is 1 280.
  - Null A kernel: as in part (a).
  - Null B: ln TTFT on [1, ln(1+L), ln C_adm] (σ 0.337) and ln TPOT on [1, ln C_adm, ln(1+L)] (σ 0.076), with TPOT = decode/(N − 1).
  - tpot(c) medians from CL-MIX1 K01/K04/K16 s11: 11.27, 11.78 and 15.30 ms. The planning harness used 11.34, 11.80 and 15.34 ms from TRAIN + SELECTION.
  - Prefill P(L) = exp(−6.907 + 0.634 ln(1+L)) s, from the CL-MIX1-K01 s11 TTFT.
- **Replication:**
  - Seeds 47, 61 and 79 × loads 0.40, 0.75 and 0.92.
  - Each run is open-loop Poisson with 2 000 requests. This is the signed OPEN-DEV `completion_target` from `configs/nvidia-campaign-v4-dev.toml` in the code worktree.
  - Every run starts empty (the DEV runs drain before measurement), uses K = 16 FCFS slots, and every request completes.
- **Kernel fitting:**
  - Null B, C1 and C2 fit the M3 lognormal kernel in every replication. `fit_service` runs on synthetic TRAIN runs from the same world: seeds 11 and 29 × 3 loads × 2 000 requests.
  - Null A uses the true kernel.
- **λ̂_cap per world:** closed-loop K = 16 throughput with all requests at t = 0, 22 000 requests, measured over completions 2 000 to 20 000 with a fixed seed. The rule's λ_r = ρ × λ̂_cap.
- **C1:** `world_run` from `docs/evidence/sample-size-planning-2026-12-04/scripts/s11_planning.py`, copied with attribution. It was adapted to record t_adm and C_adm and to use per-request prefill work P(L)/tpot(1) in place of mark buckets.
- **C2:** admitted requests enter a prefill FIFO. While any prefill is pending, all decodes pause. Otherwise the decoding requests share at 1/tpot(n_decoding) per token, for N − 1 tokens.
- **Seeds:** master seed 20261207. The per-run RNG is `sha256(repr((20261207, world, rep, seed_label, rho)))`; the capacity run uses `(20261207, world, 'capacity')`.
- **Size:** 2 000 replications per world (the brief requires at least 200). Wall time was 27–53 s per world with 8 spawn workers, all exited.

### Results

| World | λ̂_cap (rps) | HOLDS | UNDECIDED | REJECTED | Mean R̄ (sd) [2.5 %, 97.5 %] | Mean CI half-width |
|---|---|---|---|---|---|---|
| Null A | 1.601 | 1832/2000 = 0.916 [0.903, 0.928] | 168 = 0.084 [0.072, 0.097] | 0 = 0.000 [0, 0.0018] | −0.044 (0.008) [−0.061, −0.027] | 0.031 |
| Null B | 1.595 | 1839 = 0.920 [0.907, 0.931] | 161 = 0.081 [0.069, 0.093] | 0 = 0.000 [0, 0.0018] | −0.043 (0.008) [−0.059, −0.028] | 0.031 |
| Alt C1 | 1.542 | 0 = 0.000 [0, 0.0018] | 0 = 0.000 [0, 0.0018] | 2000 = 1.000 [0.998, 1] | +0.426 (0.016) [+0.395, +0.457] | 0.058 |
| Alt C2 | 1.397 | 0 = 0.000 [0, 0.0018] | 0 = 0.000 [0, 0.0018] | 2000 = 1.000 [0.998, 1] | +0.553 (0.013) [+0.527, +0.577] | 0.045 |

Brackets are Clopper–Pearson 95 % bounds.

Per-load mean R over 6 000 runs, with the per-run sd and the [2.5 %, 97.5 %] range:

| World | 0.40 | 0.75 | 0.92 |
|---|---|---|---|
| Null A | +0.000 (0.022) [−0.044, +0.044] | −0.023 (0.023) [−0.068, +0.021] | −0.108 (0.027) [−0.161, −0.053] |
| Null B | −0.000 (0.022) [−0.043, +0.042] | −0.022 (0.022) [−0.067, +0.022] | −0.106 (0.027) [−0.158, −0.054] |
| Alt C1 | +0.443 (0.029) [+0.384, +0.500] | +0.566 (0.029) [+0.507, +0.619] | +0.269 (0.068) [+0.122, +0.393] |
| Alt C2 | +0.542 (0.026) [+0.491, +0.591] | +0.667 (0.022) [+0.621, +0.710] | +0.451 (0.053) [+0.340, +0.545] |

Mean excluded per run: about 6–7 at 0.40, 12 at 0.75 and 14–15 at 0.92. Further per-load diagnostics (uncentred ρ(r, A_pred), ρ(r, Ŝ), mean S) are in `outputs/mc-*.summary.txt`.

**Stop conditions:**
- REJECTED > 5 % under Null A or Null B: no (0 %, upper CP bound 0.18 %).
- REJECTED < 50 % under Alt C2: no (100 %).
- **Neither fired.**

**Observations for the reviewer:**
1. Under the nulls, the per-run R at 0.92 is centred near −0.11. This is a mechanical effect of K-slot admission, not interference. Any per-load reading of R at 0.92 would be biased. The pooled R̄ absorbs it, at the cost of about 8 % UNDECIDED.
2. Null B is almost identical to Null A. With this calibration, TTFT is a small share of S and TPOT varies little, so the log-linear kernel is barely misspecified. Null B is therefore a weak test of misspecification.
3. Alt C1 has full power here, against the external check's expected 8–16 %. Its result is a property of this tight-residual calibration and should not be read as a power claim for DEV.
4. Pilot-2 R values (+0.06 to +0.63) sit in the Alt-world range, not the null range. They are per-run and PILOT_ONLY, and several are in-sample.

## Commands (from this folder; Python 3.12 project venv; read-only inputs)

```bash
PY="/Users/quangtuan/Workspace/University/PhD/research/paper1-stochastic-service-queueing/.venv/bin/python -I -B"
EX=~/paper1-results/nvidia-campaign-v4-pilot-pilot2/analysis-extract-001
CODE=/Users/quangtuan/Workspace/University/PhD/.worktrees/paper1-main-campaign-code/research/paper1-stochastic-service-queueing
$PY scripts/pilot2_check.py "$EX" "$CODE" outputs/pilot2-h3.json 200
$PY scripts/reviewer_style.py "$EX" outputs/reviewer-style-crosscheck.json
$PY scripts/calibrate_worlds.py "$EX" outputs/pilot2-h3.json outputs/world-cal.json
for w in nullA nullB altC1 altC2; do $PY scripts/mc_h3.py "$CODE" outputs/world-cal.json outputs/mc-$w.json $w 2000 8 > outputs/mc-$w.summary.txt; done
```

The code worktree was at commit 59c98f2 when it was read. `-B` was used so that no `__pycache__` was written into it.

## SHA-256

```
dce602879fc811c430411599e61a4a6fa5b44a2bedda7b4b82e041e4073f18b2  outputs/pilot2-h3.json
e1556cd0e8e6b6efb244d796ce6eb430b92ba12a4a07f57b9c9e8661c178fce2  outputs/reviewer-style-crosscheck.json
054f0f9acdd8907398cda0003b4aab7b3cc3180645c60a84e2d1a77610998b26  outputs/world-cal.json
b24eced2f2387ff649c6a310bf0b7773914056ac2a5858a40f8dd902a66f9768  outputs/mc-nullA.json
38bd2fc4bc6e626d72877387ac221c0c29f164653f4655f7ee3837889f8b61ae  outputs/mc-nullA.summary.txt
9726ce9aad9fe61ebefb371cbd121708ea4a01966194982e63e327abaf763ffd  outputs/mc-nullB.json
8d2b8be2db252f1f9f253bcd46524f79e15e2960e4f45da44358aa0c403f3efe  outputs/mc-nullB.summary.txt
07deebca1d653fb39e8330395f35f8bd1fd046bb75b5147968bc42678181ea22  outputs/mc-altC1.json
a23834922353941d3083cd4c8a80d4ff7b320aba80c4262d0dba216f3e0d52d6  outputs/mc-altC1.summary.txt
a7b811930c71e4aa1c394668947ebc5203d2a38d4d5cfbcc96e0dfad12520dc5  outputs/mc-altC2.json
8276fd600e7b7f3f3d329c26077388f00dc925e2fb63c6fffeee1727cb9fcd96  outputs/mc-altC2.summary.txt
20e4ca35adda9a03261f7dc3a038ff97e437584359ee30ce41b3269cee494568  scripts/calibrate_worlds.py
43a7116a4f2dcc5a40c666e03f3b20f86c0effc1dd7718724115d6a45dbfd115  scripts/h3_common.py
4e5e31b5f815ea424a40b2b1b1a74c0c18d70b4f8217fd37a78ef091a3fb2633  scripts/mc_h3.py
0d347ce1d33a29051ef63c27816bccd7df08cc4fae80621f3d66c8b84b88107f  scripts/pilot2_check.py
7231d4ada14bf2adf3da493c101641ce1d18493680accd3d15b0ce0e7820c1cd  scripts/reviewer_style.py
```

## Not verified

- **Reviewer's numbers:** not reproduced. Their kernel, residual scale and S definition are unknown to me.
- **DEV pipeline:** the rule is implemented here as standalone code, not in `analysis/main`. Its agreement with any future production implementation is not checked.
- **λ̂_cap noise:** each world uses its exact capacity. The real λ̂_cap comes from a 1 600-completion qualification and carries noise. A biased λ̂_cap leaves a term proportional to S_hat in ΔA, and that was not simulated.
- **Simulator realism:** no simulator has host drift, preemption, KV pressure, chunked-prefill overlap or seed-to-seed server variation. The C2 prefill-pause model is a stylised one (full pause, FIFO prefill, deterministic P(L)). In C2, t_adm is slot admission, not the start of prefill.
- **Null B noise:** TTFT and TPOT noise are drawn independently. Their residual correlation in pilot 2 was not modelled.
- **3B kernel:** fitted on two TRAIN runs, one of which is the analysed run itself.
- **Not done:** no commit, no tests run, no `graphify update` (no repository code changed).
