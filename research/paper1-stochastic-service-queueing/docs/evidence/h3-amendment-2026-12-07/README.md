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

## Sensitivity sweep (reviewer 2026-12-07)

**What was run.** The rule is unchanged (`h3_common.rule_run`, `mc_h3.replication`). The master seed is the same (20261207). The per-run seeds are the same as in the base runs, because the world names `altC1` and `nullA` are kept. So the arrivals and marks are the same random numbers; only the service noise changes.

- **Alt C1:** each request's work (N + P(L)/tpot(1) tokens) is multiplied by mean-one lognormal noise exp(sZ − s²/2), with Z drawn from the run's RNG. The M3 lognormal kernel is refitted in every replication on that world's synthetic TRAIN runs.
- **Choosing s:** for each target fitted σ, s was set by bisection on the mean fitted σ of 8 calibration replications (rep indices ≥ 1 000 000, disjoint from the reported replications). Results are in `outputs/sweep-calibration.json` and `outputs/sweep-calibration-extra.json`.
- **Null A:** the true σ is set to the level, and the analysis kernel is the true kernel.
- **Capacity:** λ̂_cap is recomputed for each world and level.
- **Size:** 2 000 replications per level. Wall time was about 45 s per Alt C1 level and about 21 s per Null A level.
- **Extra levels:** the levels requested were σ 0.077, 0.15 and 0.25. I added 0.35 and 0.50 (both worlds), and 0.10, 0.11 and 0.12 (Alt C1 only) to locate where power falls.

Brackets in the tables are Clopper–Pearson 95 % bounds.

**Alt C1 by fitted kernel σ**

| Target σ | Noise s | Achieved fitted σ, mean (sd) | λ̂_cap (rps) | HOLDS | UNDECIDED | REJECTED | Mean R̄ (sd) | Mean R at 0.40 / 0.75 / 0.92 |
|---|---|---|---|---|---|---|---|---|
| base (no noise) | 0 | 0.0500 (floor) | 1.542 | 0 | 0 | 2000 (1.000) [0.998, 1] | +0.426 (0.016) | +0.443 / +0.566 / +0.269 |
| 0.077 | 0.0621 | 0.0771 (0.0006) | 1.542 | 0 (0.000) [0, 0.002] | 74 (0.037) [0.029, 0.046] | 1926 (0.963) [0.954, 0.971] | +0.201 (0.012) | +0.254 / +0.294 / +0.054 |
| 0.10 | 0.0890 | 0.1000 (0.0007) | 1.543 | 0 (0.000) [0, 0.002] | 967 (0.483) [0.461, 0.506] | 1033 (0.516) [0.494, 0.539] | +0.141 (0.011) | +0.196 / +0.217 / +0.011 |
| 0.11 | 0.1001 | 0.1100 (0.0007) | 1.543 | 0 (0.000) [0, 0.002] | 1505 (0.752) [0.733, 0.771] | 495 (0.247) [0.229, 0.267] | +0.124 (0.011) | +0.178 / +0.194 / −0.001 |
| 0.12 | 0.1109 | 0.1199 (0.0008) | 1.543 | 9 (0.004) [0.002, 0.009] | 1833 (0.916) [0.904, 0.928] | 158 (0.079) [0.068, 0.092] | +0.109 (0.011) | +0.163 / +0.175 / −0.011 |
| 0.15 | 0.1427 | 0.1498 (0.0010) | 1.543 | 494 (0.247) [0.228, 0.267] | 1506 (0.753) [0.733, 0.772] | 0 (0.000) [0, 0.002] | +0.077 (0.010) | +0.130 / +0.134 / −0.032 |
| 0.25 | 0.2455 | 0.2497 (0.0016) | 1.544 | 1932 (0.966) [0.957, 0.974] | 68 (0.034) [0.026, 0.043] | 0 (0.000) [0, 0.002] | +0.027 (0.009) | +0.076 / +0.068 / −0.064 |
| 0.35 | 0.3465 | 0.3495 (0.0022) | 1.545 | 1994 (0.997) [0.993, 0.999] | 6 (0.003) [0.001, 0.007] | 0 (0.000) [0, 0.002] | +0.004 (0.009) | +0.052 / +0.038 / −0.078 |
| 0.50 | 0.4970 | 0.4991 (0.0032) | 1.547 | 1989 (0.995) [0.990, 0.997] | 11 (0.005) [0.003, 0.010] | 0 (0.000) [0, 0.002] | −0.014 (0.009) | +0.033 / +0.015 / −0.090 |

The base row is taken from `outputs/mc-altC1.json`.

**Null A by true (= analysis) kernel σ**

| σ | λ̂_cap (rps) | HOLDS | UNDECIDED | REJECTED | Mean R̄ (sd) | Mean R at 0.40 / 0.75 / 0.92 |
|---|---|---|---|---|---|---|
| 0.077 | 1.601 | 1832 (0.916) [0.903, 0.928] | 168 (0.084) [0.072, 0.097] | 0 (0.000) [0, 0.002] | −0.044 (0.008) | +0.000 / −0.023 / −0.108 |
| 0.15 | 1.588 | 1818 (0.909) [0.896, 0.921] | 182 (0.091) [0.079, 0.104] | 0 (0.000) [0, 0.002] | −0.044 (0.008) | +0.000 / −0.024 / −0.109 |
| 0.25 | 1.557 | 1821 (0.910) [0.897, 0.923] | 179 (0.089) [0.077, 0.103] | 0 (0.000) [0, 0.002] | −0.045 (0.008) | +0.000 / −0.025 / −0.109 |
| 0.35 | 1.512 | 1807 (0.903) [0.890, 0.916] | 193 (0.097) [0.084, 0.110] | 0 (0.000) [0, 0.002] | −0.045 (0.008) | +0.000 / −0.026 / −0.110 |
| 0.50 | 1.421 | 1773 (0.886) [0.872, 0.900] | 227 (0.114) [0.100, 0.128] | 0 (0.000) [0, 0.002] | −0.046 (0.008) | +0.000 / −0.028 / −0.112 |

**Stop condition (REJECTED > 5 % in any Null A level): did not fire.** REJECTED is 0/2000 at every σ (upper CP bound 0.18 %).

**Findings:**
1. **Power falls steeply with kernel σ.** In Alt C1, the share REJECTED is:
   - 100 % at σ 0.05 (the floor);
   - 96 % at σ 0.077;
   - 52 % at σ 0.10;
   - 25 % at σ 0.11;
   - 8 % at σ 0.12;
   - 0 % from σ 0.15 upward.

   The external check's 8–16 % REJECTED lies between fitted σ 0.11 and 0.12 in this world. Its result is therefore consistent with a fitted residual σ of about 0.115–0.12. I cannot confirm that this was its σ; its calibration is not available here.
2. **Above σ ≈ 0.15 the rule returns HOLDS under Alt C1, which has real decode-sharing interference.** HOLDS is 25 % at 0.15, 97 % at 0.25 and above 99 % at 0.35 and 0.50.

   The reason: the interference signal in r stays the same size while the residual noise grows, so ρ(r, ΔA) shrinks toward the null value. The null's mechanical negative bias at 0.92 (about −0.11) partly offsets the remaining positive signal.

   So HOLDS is evidence of no interference **only when the fitted kernel σ is small enough for the effect to show**. In this world that means σ ≲ 0.10. This is a property of the fixed rule. It is reported, not tuned.
3. **Null A is insensitive to σ.** Under Null A, R̄ ≈ −0.044 to −0.046 at every σ, and UNDECIDED rises only slightly, from 8.4 % to 11.4 %. The 0.92 bias of about −0.11 does not depend on σ.
4. **Pilot-2 σ is in the high-power region.** The pilot-2 main7b lognormal σ is 0.077, so if DEV's σ is similar, the rule would have high power against C1-type interference.

**Commands** (from this folder, same `PY` and `CODE` as above):

```bash
$PY scripts/mc_h3_sweep.py calibrate "$CODE" outputs/world-cal.json outputs/sweep-calibration.json 0.077,0.15,0.25,0.35,0.5 8
$PY scripts/mc_h3_sweep.py calibrate "$CODE" outputs/world-cal.json outputs/sweep-calibration-extra.json 0.10,0.11,0.12 8
# altC1: s = 0.0621 (s077), 0.089 (s100), 0.1001 (s110), 0.1109 (s120), 0.1427 (s150), 0.2455 (s250), 0.3465 (s350), 0.497 (s500)
# nullA: sigma = 0.077, 0.15, 0.25, 0.35, 0.5
$PY scripts/mc_h3_sweep.py run "$CODE" outputs/world-cal.json outputs/sweep-<world>-<tag>.json <world> <level> 2000 8 > outputs/sweep-<world>-<tag>.summary.txt
```

**Not verified in the sweep:**
- The noise is mean-one and independent across requests. It does not model correlated noise or noise that depends on the marks.
- Null B and Alt C2 were not swept.
- The rule's behaviour at σ ≥ 0.15 under other alternatives is not characterised.

**SHA-256 of the new files.** README.md before this section was appended: see the line below. The earlier text is unchanged.

```
e323a729277a8d65786fa0c711f2931b7161733b7a8984f49a47de51bdc6aebc  scripts/mc_h3_sweep.py
9865a38c0a89066c0f795eea00c8e10ea4e8529b11fab161245bded228898078  outputs/sweep-calibration.json
31182f11c4fa134f89837553a710b3fdfde7977b346f510ac24e423756b1f841  outputs/sweep-calibration-extra.json
6f28c2e1e8683aad5dcd5a88a1e1d1651def167a4c4e8731ec5ccec678672879  outputs/sweep-altC1-s077.json
9ff7dc023e1be5f55f8df1eabb623302d6b6be8e06ba2764dccf1bafc3b54afe  outputs/sweep-altC1-s077.summary.txt
42d226e99b318aa62f120fd1907ae627eefe2911fecca8030d3f21a757790ec5  outputs/sweep-altC1-s100.json
0fdbb66df70dccaa45c23bb3601a7714293f3fba44ef60b7a527318eaa5b8b41  outputs/sweep-altC1-s100.summary.txt
b8b67a0decc8ad44957f8f107ce22f319a11a3cee717f4eee7e6a64d79e40f99  outputs/sweep-altC1-s110.json
73fc334afaade1311be4eded7b399a1d62b8a0329d17c152e71f3f91b29ef759  outputs/sweep-altC1-s110.summary.txt
2e0ef08a887f713d603c586add2d26a8dab1a78e4db3dd19d0f62c42b5011348  outputs/sweep-altC1-s120.json
8acd65b08eda49b38749bff8d53c37effe0a8e822637b4390dd51b2bac421a12  outputs/sweep-altC1-s120.summary.txt
6c149f881efc3172afac220be8110b20754e5f8232915bff0964a07aabfde65f  outputs/sweep-altC1-s150.json
d48630e9e1652a4cd0d1491d5abd2f2d0d27261f19e370114a33339a29d63a65  outputs/sweep-altC1-s150.summary.txt
ca1d46115c6985c3e4801e8f2c9c97c15b4ebec3807c3c11a810a078923b1642  outputs/sweep-altC1-s250.json
30842805ddf00162a1fbafc986f45d4b691b5dfca675f7e9ccd542a76b400770  outputs/sweep-altC1-s250.summary.txt
db7d4290cbce617f6e93806ff53f278a8af1e3432228f4a0c2c2174d39445912  outputs/sweep-altC1-s350.json
f69461bfdc9ef50ef3cdba0fee58c3a67cc3136ce5635977fa2d23777d6e4e95  outputs/sweep-altC1-s350.summary.txt
4cf576715f608167ff1e0d94bd16e42dc3e593b7bae3cd3f10d2bae2a9dc8580  outputs/sweep-altC1-s500.json
42e446675a22c26957d33ff816ecd3fb691233f5c2b2ad802a6043492b44cebd  outputs/sweep-altC1-s500.summary.txt
3cf9d074dfd4d86230ced7743ada9e482fe6c73cf316a6f3587b0f20488dd834  outputs/sweep-nullA-s077.json
255a44f4109e02684575139691e1d604ebd8ee76c15255d9d990ecf6241de1ed  outputs/sweep-nullA-s077.summary.txt
31021b670b148d335653a49d70986669992ed91005e78351658f3226d0ddcdd1  outputs/sweep-nullA-s150.json
909264744902168f61e6f630df894044c23788a7ff04a5e1bdfaad9733f7e463  outputs/sweep-nullA-s150.summary.txt
f99d4f6028f66facbe519db34c3a9faf989485f29509cf963adc3534a04198b2  outputs/sweep-nullA-s250.json
a489a4683f02881d624cbf97939a67ed295a854f554e885819dab2e99732c65c  outputs/sweep-nullA-s250.summary.txt
0c5e990bda8ef016a9c471837227957fb28feac4deb2a38b6b8cb098394799f5  outputs/sweep-nullA-s350.json
2646eb46b69b1a1d1a52d2c3cf99ff8110e38887dcd607b7d3d615b890104caa  outputs/sweep-nullA-s350.summary.txt
2eb15f4d170cb3261ab29ddb2d62395f5785ac7bde3d561f8ccb58918106d5e2  outputs/sweep-nullA-s500.json
799d3d0283a3289a9e9383de5a2ecb38c758569d1c4b748444e2ce20e3dfdfb5  outputs/sweep-nullA-s500.summary.txt
```

README.md before this section was appended (SHA-256): `b84520c67090833048a2795d84c69e243b536fc6779a747b2a0d7267233c569c`.

## Slope diagnostic (reviewer 2026-12-07)

**This diagnostic is DESCRIPTIVE only and is not used for any verdict. The rule is unchanged.**

**What b is.** For each run, b is the OLS slope of r_i on ΔA_i over the interior (kept) requests. It is the change in the ln S residual per admission above nominal. The tables also give it as 100·(exp(b) − 1) % per admission.

**How it was computed** (`scripts/slope_diag.py`):
- `rule_run_slope` is `h3_common.rule_run` line for line, plus the slope.
- It is installed in place of `h3_common.rule_run` at run time. No existing script or output was edited.
- Master seed 20261207, the same per-run seeds, 2 000 replications per world and level.

**R reproduction check: R reproduces exactly.**
- Pilot 2: max |ΔR| = 0 across all runs and the three families, against `outputs/pilot2-h3.json`.
- Monte Carlo: max |ΔR| = 0 over 18 000 runs per world and level (2 000 replications × 9 runs), against `mc-*.json` and `sweep-*.json`.

### Pilot 2, per run

Lognormal kernel unless a column says otherwise. Pilot 2 has at most two seeds per load, so per-load t intervals are not computed.

| Run | Split | ρ_nom | n kept | R | b | % per admission | b gamma | b Weibull |
|---|---|---|---|---|---|---|---|---|
| external3b-OPEN-DEV-3B-RHO075-seed11 | TRAIN | 0.75 | 1093 | +0.504 | +0.01001 | +1.006 % | +0.01002 | +0.01009 |
| main7b-OPEN-DEV-LONG-RHO075-seed11 | TRAIN | 0.75 | 5488 | +0.487 | +0.00990 | +0.995 % | +0.00995 | +0.01183 |
| main7b-OPEN-DEV-LONG-RHO092-seed47 | SELECTION | 0.92 | 5484 | +0.120 | +0.00415 | +0.416 % | +0.00405 | +0.00093 |
| main7b-OPEN-DEV-NOSAMPLER-RHO092-seed47 | SELECTION | 0.92 | 1085 | +0.060 | +0.00311 | +0.312 % | +0.00301 | −0.00036 |
| main7b-OPEN-DEV-RHO040-seed11 | TRAIN | 0.40 | 213 | +0.540 | +0.01445 | +1.456 % | +0.01447 | +0.01341 |
| main7b-OPEN-DEV-RHO040-seed47 | SELECTION | 0.40 | 214 | +0.612 | +0.01746 | +1.762 % | +0.01762 | +0.01847 |
| main7b-OPEN-DEV-RHO075-seed11 | TRAIN | 0.75 | 210 | +0.628 | +0.01296 | +1.304 % | +0.01282 | +0.01036 |
| main7b-OPEN-DEV-RHO075-seed47 | SELECTION | 0.75 | 207 | +0.236 | +0.00745 | +0.748 % | +0.00704 | −0.00021 |
| main7b-OPEN-DEV-RHO092-seed11 | TRAIN | 0.92 | 207 | +0.491 | +0.01500 | +1.512 % | +0.01479 | +0.00640 |
| main7b-OPEN-DEV-RHO092-S-seed47 | SELECTION | 0.92 | 538 | +0.280 | +0.00629 | +0.631 % | +0.00620 | +0.00494 |
| main7b-PILOT-E6-BURST075-seed11 | TRAIN | 0.75 | 1090 | +0.571 | +0.01051 | +1.056 % | +0.01048 | +0.00986 |

### Monte Carlo

How to read the tables:
- **Overall** is the mean over replications of the mean b over the 9 runs (3 seeds × 3 loads), with its sd across replications.
- **Per load:** mean b over 6 000 runs, then (per-run sd; mean half-width of the per-replication 3-seed t interval with df = 2), then the mean R at that load.

**Base worlds**

| World | Overall b (sd) | % per admission | b at 0.40 | b at 0.75 | b at 0.92 |
|---|---|---|---|---|---|
| Null A | −0.00104 (0.00023) | −0.104 % | +0.00000 (0.00072; hw 0.00157), R +0.000 | −0.00057 (0.00057; hw 0.00124), R −0.023 | −0.00254 (0.00078; hw 0.00170), R −0.108 |
| Null B | −0.00100 (0.00022) | −0.100 % | −0.00000 (0.00069; hw 0.00153), R −0.000 | −0.00055 (0.00055; hw 0.00122), R −0.022 | −0.00245 (0.00075; hw 0.00166), R −0.106 |
| Alt C1 | +0.00716 (0.00026) | +0.719 % | +0.00933 (0.00077; hw 0.00169), R +0.443 | +0.00813 (0.00051; hw 0.00109), R +0.566 | +0.00402 (0.00094; hw 0.00206), R +0.269 |
| Alt C2 | +0.01504 (0.00042) | +1.516 % | +0.01809 (0.00120; hw 0.00263), R +0.542 | +0.01643 (0.00092; hw 0.00203), R +0.667 | +0.01061 (0.00151; hw 0.00329), R +0.451 |

**Alt C1 by fitted σ**

| Fitted σ | Overall b (sd) | % per admission | b at 0.40 | b at 0.75 | b at 0.92 |
|---|---|---|---|---|---|
| 0.050 (base) | +0.00716 (0.00026) | +0.719 % | +0.00933 (0.00077), R +0.443 | +0.00813 (0.00051), R +0.566 | +0.00402 (0.00094), R +0.269 |
| 0.077 | +0.00643 (0.00035) | +0.645 % | +0.00929 (0.00101; hw 0.00223), R +0.254 | +0.00773 (0.00073; hw 0.00158), R +0.294 | +0.00228 (0.00136; hw 0.00297), R +0.054 |
| 0.10 | +0.00602 (0.00041) | +0.604 % | +0.00924 (0.00120; hw 0.00267), R +0.196 | +0.00748 (0.00090; hw 0.00194), R +0.217 | +0.00134 (0.00161; hw 0.00353), R +0.011 |
| 0.11 | +0.00585 (0.00044) | +0.587 % | +0.00922 (0.00130; hw 0.00287), R +0.178 | +0.00738 (0.00098; hw 0.00211), R +0.194 | +0.00095 (0.00171; hw 0.00375), R −0.001 |
| 0.12 | +0.00568 (0.00047) | +0.570 % | +0.00920 (0.00139; hw 0.00307), R +0.163 | +0.00727 (0.00105; hw 0.00228), R +0.175 | +0.00058 (0.00181; hw 0.00398), R −0.011 |
| 0.15 | +0.00518 (0.00056) | +0.519 % | +0.00912 (0.00167; hw 0.00368), R +0.130 | +0.00696 (0.00128; hw 0.00277), R +0.134 | −0.00054 (0.00210; hw 0.00463), R −0.032 |
| 0.25 | +0.00348 (0.00085) | +0.348 % | +0.00876 (0.00264; hw 0.00580), R +0.076 | +0.00583 (0.00203; hw 0.00444), R +0.068 | −0.00415 (0.00303; hw 0.00664), R −0.064 |
| 0.35 | +0.00174 (0.00112) | +0.174 % | +0.00828 (0.00361; hw 0.00793), R +0.052 | +0.00458 (0.00277; hw 0.00606), R +0.038 | −0.00765 (0.00382; hw 0.00843), R −0.078 |
| 0.50 | −0.00095 (0.00152) | −0.095 % | +0.00745 (0.00507; hw 0.01111), R +0.033 | +0.00248 (0.00387; hw 0.00848), R +0.015 | −0.01278 (0.00486; hw 0.01072), R −0.090 |

**Null A by σ (the no-interference reference)**

| σ | Overall b (sd) | % per admission | b at 0.40 | b at 0.75 | b at 0.92 |
|---|---|---|---|---|---|
| 0.077 | −0.00104 (0.00023) | −0.104 % | +0.00000 (0.00072; hw 0.00157), R +0.000 | −0.00057 (0.00057; hw 0.00124), R −0.023 | −0.00255 (0.00078; hw 0.00171), R −0.108 |
| 0.15 | −0.00204 (0.00045) | −0.204 % | +0.00000 (0.00140; hw 0.00307), R +0.000 | −0.00114 (0.00110; hw 0.00240), R −0.024 | −0.00499 (0.00148; hw 0.00322), R −0.109 |
| 0.25 | −0.00340 (0.00073) | −0.340 % | +0.00000 (0.00233; hw 0.00509), R +0.000 | −0.00195 (0.00180; hw 0.00396), R −0.025 | −0.00827 (0.00237; hw 0.00520), R −0.109 |
| 0.35 | −0.00476 (0.00100) | −0.475 % | +0.00000 (0.00326; hw 0.00712), R +0.000 | −0.00282 (0.00250; hw 0.00551), R −0.026 | −0.01146 (0.00319; hw 0.00702), R −0.110 |
| 0.50 | −0.00678 (0.00137) | −0.675 % | +0.00001 (0.00464; hw 0.01012), R +0.000 | −0.00425 (0.00356; hw 0.00783), R −0.028 | −0.01608 (0.00420; hw 0.00924), R −0.112 |

### Stability verdict

**Raw b in Alt C1 is NOT stable across σ; it drifts strongly.**
- Overall, b falls from +0.0072 (σ 0.05) to −0.0010 (σ 0.50).
- Nearly all of the drift is at load 0.92, where b goes from +0.0040 to −0.0128.
- At 0.75, b falls from +0.0081 to +0.0025.
- At 0.40, b is nearly stable: +0.0093 to +0.0075.

**Why it drifts: the null reference itself scales with σ.**
- Under Null A, b at 0.92 is about −0.033·σ: −0.0025 at σ 0.077 and −0.0161 at σ 0.50.
- At 0.75 it is about −0.008·σ. At 0.40 it is 0.

The mechanical slot-release effect moves the residual in proportion to its scale. So b is not a σ-free effect size.

**Descriptive only, not a rule proposal:** the excess over Null A at the same σ (overall b) is much steadier.

| σ | Excess (overall b) |
|---|---|
| 0.077 | +0.0075 |
| 0.15 | +0.0072 |
| 0.25 | +0.0069 |
| 0.35 | +0.0065 |
| 0.50 | +0.0058 |

At 0.40, where the null b is 0, raw b stays within +0.0075 to +0.0093, about 0.75–0.94 % per admission. Nothing was changed in the rule.

**Pilot 2.** In the eleven pilot-2 runs, b is between +0.003 and +0.018 (about 0.3–1.8 % per admission). This is above the Null A reference at σ 0.077, which is between −0.0025 and 0. It is in the Alt C1/C2 range. The values are PILOT_ONLY, per run, and partly in-sample.

**Commands** (from this folder, same `PY`, `CODE` and `EX` as above):

```bash
$PY scripts/slope_diag.py pilot "$EX" "$CODE" outputs/slope-pilot2.json
$PY scripts/slope_diag.py mc "$CODE" outputs/world-cal.json outputs/slope-mc-<w>.json <w> base 2000 8 outputs/mc-<w>.json > outputs/slope-mc-<w>.summary.txt
$PY scripts/slope_diag.py mc "$CODE" outputs/world-cal.json outputs/slope-sweep-<w>-<tag>.json <w> <level> 2000 8 outputs/sweep-<w>-<tag>.json > outputs/slope-sweep-<w>-<tag>.summary.txt
```

The sweep levels are the same as in the sensitivity sweep section.

**SHA-256.** README.md before this section was appended: `515ae4384f788953e8af489dc485e25a774d245f5d98326a588ae71a4a0133a9`.

```
2a77e67ebe212d0e53b2cfba8cff6a9124c67f079ccfd5bba88d367bb445be1c  scripts/slope_diag.py
1263cce241c13df7c5570d599ccecbf2d00d87ad96da44fd5b831d45144057b4  outputs/slope-pilot2.json
949a679bb387c24974599b112854a3f2b50bddafcd83a439f84b2c1d7a467196  outputs/slope-mc-nullA.json
5f4e26d4a359df7073ca0e584a21a28d6b7fd51cc36508ddb756563575261b85  outputs/slope-mc-nullA.summary.txt
c28f2ed91f1be5dbf793cfad4e176a95e7a00c8419ea805b987e25908549e578  outputs/slope-mc-nullB.json
1d19d7ac526e1d251d058cd7053d3513c7d9001124a8459efc66c9dc49d41883  outputs/slope-mc-nullB.summary.txt
b2c224d4619e16d626fda806dc8c517f73f1baa5530969fbf19b0f4feca7977e  outputs/slope-mc-altC1.json
7fc4061ae43e2ee2b5923694378665c7e1e0c11a8c2d2ba5e8c19ac22b365322  outputs/slope-mc-altC1.summary.txt
d7149e3d80dc284888ecddf7976053c26b54efec7acae4668ecbe14e38fc17b8  outputs/slope-mc-altC2.json
646c49bd6ea129bbd6dc51fd17ad897d325c701761d7af866763ae9f837125e2  outputs/slope-mc-altC2.summary.txt
c7a5cb4321cfe2463e6176e81704838c225cbfb48022b245ac8496e7df400e86  outputs/slope-sweep-altC1-s077.json
59eea015334b0c2155e04ae2268d2649ded6bcdcc2310c337f4e15b9407761e7  outputs/slope-sweep-altC1-s077.summary.txt
01f9ac2ea006882aaa0fde776724ba024550736e1afc417a23e01b528393f192  outputs/slope-sweep-altC1-s100.json
380494da9dd025f311c02db68ba62ddf34505f8b92bb5926fa24233182d8a002  outputs/slope-sweep-altC1-s100.summary.txt
aebe10a8184a08546c40d4381b76e02e0d1e170bd8bba994eb22b4c1baa58a5a  outputs/slope-sweep-altC1-s110.json
a540e16362ff8171b3615fb7105bf5a98348b81d8a784822a163e759be05846b  outputs/slope-sweep-altC1-s110.summary.txt
1fababc2dee5519ff99e45f7ffbacb99058289a1601eccc7608dbf66fd0927af  outputs/slope-sweep-altC1-s120.json
f9024491f30ec054a349107724b0a27df995fe4f7984fd036d29f07a0468dcf0  outputs/slope-sweep-altC1-s120.summary.txt
3b49622b07b7b562144431a35057e0ef0c4015884538d3d32b630a681b07ca93  outputs/slope-sweep-altC1-s150.json
89847796108a4c352a4a069a462f0bdb65300b12d5a6952c164c051f0c49e78d  outputs/slope-sweep-altC1-s150.summary.txt
c47af537c77afccc4bf058a29cd6f2e32aab6c056529ca2c63b7d0e58d215013  outputs/slope-sweep-altC1-s250.json
4e444da94e101c026db62b670409e5212e655c98366f4b4955f4ebcc50a52c89  outputs/slope-sweep-altC1-s250.summary.txt
12b09f272c3881f8b734c777c74dc72b2a6fcc61021c978df295fffd2f17dac2  outputs/slope-sweep-altC1-s350.json
db04ad949f601be5ab83d217f3306571d724131253c8b4efbe193d097f012e8c  outputs/slope-sweep-altC1-s350.summary.txt
4d1ee1a368c93ff52f8954f52f3869234c04bce6f5b4f7978aac42b42134792f  outputs/slope-sweep-altC1-s500.json
e12159049659ecd8cc2e036f71da9bb626b90f5adf8a494b7ada3b8db9ff0300  outputs/slope-sweep-altC1-s500.summary.txt
492f659f888177c1049874aed1322c1a637ed6ae621110139645f1d2819f2764  outputs/slope-sweep-nullA-s077.json
eec20401099d2cf62a54ac7dba1570361c653f4ef407b79fbd75de1f4de6718f  outputs/slope-sweep-nullA-s077.summary.txt
253db7e72ead4c7b2320816def6d4b13ee199696f90f11532a8f7f9c60edf15c  outputs/slope-sweep-nullA-s150.json
334d589ce0bfc9c482bb6765f6422e72920c975a961a4b3f47fefda25ca2d519  outputs/slope-sweep-nullA-s150.summary.txt
fbc928ab1eeb4fb27d14572521995ca0071342986e6ae87812e3296e1a80f3ce  outputs/slope-sweep-nullA-s250.json
2a1f7bdc5f29ff77dbcfdfc91834c0a4600801560e29710620e8c42c342b1909  outputs/slope-sweep-nullA-s250.summary.txt
cb3df337a554c0adfbef61356722bd8811936fcb5803dd134eda4e2c1bafcd8d  outputs/slope-sweep-nullA-s350.json
3ea3a33b139e6cd3a8c8aa8c4160b68bd55cff4a463fc85b3396eeb6dcc53bc7  outputs/slope-sweep-nullA-s350.summary.txt
33f1563519fb162c89d1b349f4646b1e3542493c33b74a383ea35ff4bcae8058  outputs/slope-sweep-nullA-s500.json
adce3dcfcc71e89dc8d09dcc58260183424bd2c9c116b9171627adce938af942  outputs/slope-sweep-nullA-s500.summary.txt
```
