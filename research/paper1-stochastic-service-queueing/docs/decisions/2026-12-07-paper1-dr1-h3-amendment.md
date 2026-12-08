# Paper 1 decision record: H3 measured over a predicted window, with the across-load rule fixed before DEV (2026-12-07)

- **Status:** **SIGNED** 2026-12-07 (reviewer and researcher, §10). **Category B.** Code, tests and plans follow this record (§9).
- **Amends:** DR-1 §3 (H3, `2026-11-14-paper1-dr1-scope-questions-hypotheses.md:83`, `:92-94`) and DR-5 R5.7 (H3 line, `2026-11-14-paper1-dr5-inference-and-verdicts.md:127`). Neither file is edited: their SHA-256 values stay as locked in `2026-11-14-paper1-v4-signature-record.md` (DR-1 `68208b9c…9354`, DR-5 `9a77c551…a1ce`; both checked equal to the current files on 2026-12-07). Under DR-5's supersedes rule (`:188`), this record governs H3 once signed.
- **Origin:** a pilot-informed, pre-DEV amendment, prompted by an external methodology review (researcher with ChatGPT and Antigravity), pilot-2 measurements and synthetic negative controls; then the reviewer's additions of 2026-12-07.
- **Evidence:** `docs/evidence/h3-amendment-2026-12-07/` (README, scripts, outputs, SHA-256 values). Statements below are tagged **read** (seen in code or records), **ran** (computed in that bundle) or **inferred**.
- **No DEV data exist.** H3 gates no FINAL evaluation or decision (DR-1 `:83`, `:131`; WP5 G1–G7 do not use it; the code marks it `used_to_change_final: False`, `analysis/main/evaluation_v4.py:315`) — read.

## 1. Why H3 changes

**Signed text (read).** DR-1 `:83`: "On SELECTION, the residual of ln S under the M3 oracle kernel has no systematic correlation with A_i, the number of requests admitted while request i is in service: |ρ_Spearman| < 0.1 with the interval excluding ±0.1." Rejected if "|ρ_Spearman| ≥ 0.1 with the interval excluding 0.1 in absolute value … it does not stop the FINAL evaluation." DR-1 `:92-94`: seeds 47, 61, 79; per-seed t interval, 2 df. DR-5 R5.7: "Spearman correlation per seed, t interval with 2 degrees of freedom."

**The defect: a time-at-risk artifact.** A_i is counted over the *realised* window (t_adm,i, t_adm,i + S_i]. A request with a long realised S has more time in which admissions can occur, so ln S and A_i correlate positively even with no interference at all. In pilot 2 the fixed-trace permutation reference of this statistic (residuals permuted, trace fixed, 200 permutations) has means of +0.09 to +0.16 per run (ran), close to the reviewer's no-interference replay (+0.08 to +0.13). The signed statistic therefore leans towards REJECTED under the null.

**Not signed today, therefore decided here, not changed:** whether the three loads are pooled within a seed. No record says it; only the unsigned Plan D Task 4 (`:288`) implies pooling (read). §3 fixes it.

## 2. The amended statistic

For each completed, state-qualified, NATURAL_EOS request i of an **OPEN-DEV SELECTION** run r of model main7b (seeds **47, 61, 79**; ρ_nom ∈ {0.40, 0.75, 0.92}; DR-4 `:39`, `configs/nvidia-campaign-v4-dev.toml:243-279`, read), under the **frozen winning M3 oracle kernel** (the `SelectionReport.winning_model` of `select_service_family_v4`, `analysis/main/service_model.py:1964`, `:2056`):

1. **Predicted service time.** Ŝ_i = E[S_i | x_i, z_i, N_i], from `_oracle_mean_s` / `distribution_moments` (`service_model.py:1871-1881`, `:1273`). The Duan smearing correction is already inside it: `apply_mean_scale` adds ln(scale) to the intercepts of the winning model (`:1946-1961`, `:2056`); there is no separate smearing field (read).
2. **Residual.** r_i = ln S_i − E[ln S_i | x_i, z_i, N_i], with η = x′β (features 1, ln(1+L), ln(1+N), ln C_adm, and ln ρ_nom / ln(1+Q_adm) where the kernel has them; `:763-789`) and the code's parametrisation (`:1222-1270`):

   | Family | Parameters in code | E[S] | E[ln S] |
   |---|---|---|---|
   | lognormal | μ = η, σ | exp(μ + σ²/2) | μ |
   | gamma | k = 1/σ², θ = e^η / k (scale) | kθ = e^η | ψ(k) + ln θ |
   | weibull | k = 1/σ, λ = e^η | λ Γ(1 + 1/k) | ln λ − γ_E / k |

   All six forms were checked against the code (E[S] to 3e-16, E[ln S] to 1e-5 or better; ran). **For every one of the 12 DR-2 kernels E[ln S] = η + c_family with one c per model, so Spearman ρ is the same whichever of ln S − E[ln S], ln S − η or ln S − ln Ŝ is used** (inferred from the forms; confirmed in the bundle). The closed forms are stated for completeness. No E[ln S] function exists in the code today (read).
3. **Admission time.** t_adm,i and decision_id from i's **FIRST_SCHEDULED** event in the run's `evidence/admission-trace.jsonl`, on the engine's single monotonic clock (`clock_domain_id = paper1-host-monotonic`). **The time field is `native_scheduled_ns`**, the field R4.4 uses for W and S (`src/paper1/vllm_admission.py:4052-4085`, read); see §8 point 1. S_i is R4.4's native S (`native_output_envelope_ns` of COMPLETED − `native_scheduled_ns`), equal to `request_rows.S_ms` (ran, pilot 2, largest difference 0.0000 ms).
4. **Predicted-window count.** A_i^pred = number of other requests j ≠ i **of the same run** whose FIRST_SCHEDULED time lies in (t_adm,i, t_adm,i + Ŝ_i], **excluding every j with i's decision_id** (joint admissions). READMITTED events never count. Warm-up and other runs' requests never count (in pilot 2 each run's trace segment holds only its own measurement requests; ran).
5. **Interior filter (right-censoring).** i enters only if t_adm,i + Ŝ_i ≤ max_j t_adm,j over the run. The number excluded is reported per run.
6. **Centring.** ΔA_i = A_i^pred − λ_r Ŝ_i, with λ_r = ρ_nom,r × λ̂_cap,main7b, the run's planned rate (DR-2 `:114`, DR-4 `:171`; `src/paper1/nvidia_calibration.py:603`; λ̂_cap from the capacity report, read). **Name:** "nominal-arrival-exposure-centred predicted-window admission count". λ_r Ŝ_i is **not** the conditional expected number of admissions.
7. **No qualified kernel.** If `select_service_family_v4` returns no winner (`(None, record)` with status `NOT_QUALIFIED`, `service_model.py:2034-2037`, read), H3 is recorded **NOT_EVALUATED, reason NO_QUALIFIED_KERNEL**. (The signed records had no rule for this case.)
8. **Rows that never enter:** the G5 extra seeds 127, 131, 137 (pre-DEV note `:107`); 3B runs; TRAIN rows; and the 500-row CRPS subsample (A_i is always computed on the full run).

## 3. Primary estimand and decision (fixed before DEV)

1. R_{s,l} = Spearman(r_i, ΔA_i) within run (seed s, load l) over the interior requests, average ranks for ties (`evaluation_v4.spearman_rho`, `:250-275`, read).
2. R̄_s = (R_{s,0.40} + R_{s,0.75} + R_{s,0.92}) / 3 for s ∈ {47, 61, 79}. **This is a decision, not a correction of a signed rule:** equal weight to the three operating regimes, instead of pooling rows across loads, where between-load differences in A_i (which grows with ρ) and in the residual mean could drive the rank correlation (a Simpson-type confound).
3. The DR-5 per-seed 95 % t interval across {R̄_47, R̄_61, R̄_79}: mean ± t_{0.975;2} · s/√3, t_{0.975;2} = 4.302653 (DR-5 R5.3, unchanged).
4. Threshold and verdicts unchanged: **HOLDS** if the interval lies strictly inside (−0.10, +0.10); **REJECTED** if strictly outside [−0.10, +0.10]; **UNDECIDED** otherwise (as coded, `evaluation_v4.py:296-303`). No multiplicity correction (DR-1 `:89-90`); no sign-flip randomisation for H3 (DR-5 §5 lists H2 and H4 only).
5. A REJECTED H3 is reported as a failed assumption that motivates Paper B. It never stops FINAL and never changes a Paper 1 model (DR-1 `:83`, `:131`, unchanged).
6. **Sign of the result** (reviewer, 2026-12-07). The H3 verdict is always reported with the sign of the mean of {R̄_47, R̄_61, R̄_79}. A **REJECTED with a negative mean** is stated as consistent with the mechanical effect of a request freeing its own slot inside its own window (§4: about −0.11 at ρ 0.92 with no interference), and is **not** read as evidence of batch interference. The decision rule of items 3–4 is unchanged.

## 4. Operating characteristics (Monte Carlo; the rule above was fixed first and not tuned)

Design (ran; README §b): 2 000 replications per world; each replication = 3 seeds × 3 loads of open-loop Poisson runs of 2 000 requests (the signed OPEN-DEV completion target), K = 16, empty start; marks and parameters calibrated on pilot-2 TRAIN only; the kernel is refitted per replication on synthetic TRAIN runs where the world requires it. Master seed 20261207.

| World | HOLDS | UNDECIDED | REJECTED [Clopper–Pearson 95 %] | mean R̄ (sd) | mean R at 0.40 / 0.75 / 0.92 |
|---|---|---|---|---|---|
| Null A: correct log-linear M3 kernel, service drawn at admission, no interference | 0.916 | 0.084 | 0.000 [0, 0.0018] | −0.044 (0.008) | +0.000 / −0.023 / −0.108 |
| Null B: additive TTFT + N·TPOT drawn at admission, log-linear kernel fitted | 0.920 | 0.081 | 0.000 [0, 0.0018] | −0.043 (0.008) | −0.000 / −0.022 / −0.106 |
| Alt C1: smooth decode-rate sharing (planning-harness world) | 0 | 0 | 1.000 [0.998, 1] | +0.426 (0.016) | +0.443 / +0.566 / +0.269 |
| Alt C2: prefill pause + decode sharing (pilot-2-calibrated) | 0 | 0 | 1.000 [0.998, 1] | +0.553 (0.013) | +0.542 / +0.667 / +0.451 |

- **No stop condition fired:** REJECTED is 0 % under both nulls (≤ 5 % required) and 100 % under Alt C2 (≥ 50 % required).
- **Not reproduced: the expected low power under Alt C1.** The external check reported about 8–16 % REJECTED; this calibration gives 100 %. The likely reason is the tight residual of the pilot-2 calibration (σ ≈ 0.077 for main7b, and the 0.05 floor in C1), which makes the sharing effect large relative to the noise (inferred). **This is not a power claim for DEV.** The limitation the reviewer asked for is kept in §6: at three seeds, smooth sharing with a wider residual can give low power, and UNDECIDED is then the likely outcome.
- **Sensitivity sweep** (reviewer, 2026-12-07; README section "Sensitivity sweep"; rule unchanged, master seed 20261207, 2 000 replications per level). Multiplicative lognormal noise on each request's work in Alt C1, calibrated so the fitted kernel σ lands at the target:

  | fitted σ | 0.077 | 0.10 | 0.11 | 0.12 | 0.15 | 0.25 | 0.35 | 0.50 |
  |---|---|---|---|---|---|---|---|---|
  | Alt C1 REJECTED | 96.3 % | 51.6 % | 24.7 % | 7.9 % | 0 % | 0 % | 0 % | 0 % |
  | Alt C1 HOLDS | 0 % | 0 % | 0 % | 0.4 % | 24.7 % | 96.6 % | 99.7 % | 99.5 % |
  | Alt C1 mean R̄ | +0.201 | +0.141 | +0.124 | +0.109 | +0.077 | +0.027 | +0.004 | −0.014 |
  | Null A REJECTED | 0 % | — | — | — | 0 % | 0 % | 0 % | 0 % |

  Null A stays at 0 % REJECTED (upper Clopper–Pearson bound 0.18 %) and about 9–11 % UNDECIDED at every σ; its −0.11 bias at ρ 0.92 does not move with σ. **Alt C1 power collapses as σ grows, and from σ ≈ 0.15 the rule returns HOLDS although Alt C1 has real interference** (24.7 % at 0.15, ≥ 96.6 % from 0.25). The external check's 8–16 % matches a fitted σ of about 0.115–0.12 in this world (inferred; its calibration is not available here). Pilot 2's main7b σ is 0.077, in the high-power zone.
- **Slope diagnostic** (reviewer, 2026-12-07; README section "Slope diagnostic"; descriptive only; R reproduces exactly, max |ΔR| = 0). b = OLS slope of r_i on ΔA_i per run; ×100 ≈ % change in S per admission above nominal. Mean b over the 9 runs: Null A −0.0010, Null B −0.0010, Alt C1 +0.0072, Alt C2 +0.0150. **Raw b is not a σ-free effect size:** the no-interference reference itself scales with σ (Null A b ≈ 0 at ρ 0.40, ≈ −0.008·σ at 0.75, ≈ −0.033·σ at 0.92), so Alt C1's raw b falls from +0.0072 (σ 0.05) to −0.0010 (σ 0.50). The excess over Null A at the same σ is much steadier (+0.0075 to +0.0058 over σ 0.077–0.50). So b is read against the no-interference reference at the winning kernel's σ, and mainly at ρ 0.40, where the reference is 0. Pilot 2: b = +0.003 to +0.018 per run (about 0.3–1.8 % per admission), above the Null A reference at σ 0.077 (−0.0025 to 0).
- **Null bias at ρ 0.92.** Under both nulls the per-run R at 0.92 centres near −0.11 (mechanical: a request that finishes early frees its slot inside its own predicted window when the queue is non-empty; inferred). The mean over three loads absorbs most of it (R̄ ≈ −0.044), at the cost of about 8 % UNDECIDED under the null. **A per-load reading at 0.92 is biased and is descriptive only.**
- **Null B is a weak misspecification test** here: TTFT is a small share of S and TPOT varies little, so the log-linear kernel is barely misspecified (inferred).
- Not simulated: noise in λ̂_cap, host drift, preemption, KV pressure, chunked-prefill overlap (C2 is stylised).

## 5. Pilot 2 (descriptive, PILOT_ONLY; no verdict)

Kernel: M3 lognormal fitted with `fit_service` on 7 920 main7b TRAIN rows (features 1, ln(1+L), ln(1+N), ln C_adm; σ = 0.077); 3B on its own TRAIN rows (ran). Per run (TRAIN runs are in-sample for the kernel):

| Run | Split | R (rule) | n kept / excluded | realised window | its permutation reference (mean) |
|---|---|---|---|---|---|
| RHO040 s11 | TRAIN | +0.540 | 213 / 7 | +0.435 | +0.086 |
| RHO040 s47 | SELECTION | +0.612 | 214 / 6 | +0.461 | +0.111 |
| RHO075 s11 | TRAIN | +0.628 | 210 / 10 | +0.410 | +0.103 |
| RHO075 s47 | SELECTION | +0.236 | 207 / 13 | +0.306 | +0.120 |
| RHO092 s11 | TRAIN | +0.491 | 207 / 13 | +0.456 | +0.128 |
| RHO092-S s47 | SELECTION | +0.280 | 538 / 12 | +0.212 | +0.128 |
| LONG-RHO075 s11 | TRAIN | +0.487 | 5 488 / 12 | +0.388 | +0.116 |
| LONG-RHO092 s47 | SELECTION | +0.120 | 5 484 / 16 | +0.189 | +0.149 |
| NOSAMPLER-RHO092 s47 | SELECTION | +0.060 | 1 085 / 15 | +0.191 | +0.162 |
| 3B-RHO075 s11 | TRAIN | +0.504 | 1 093 / 7 | +0.357 | +0.105 |
| BURST075 s11 | TRAIN | +0.571 | 1 090 / 10 | +0.427 | +0.123 |

- The clock choice does not matter here: R from `monotonic_ns` and from `native_scheduled_ns` differ by at most 2.0e-4, with identical exclusions (ran).
- **Reading (inferred):** the pilot-2 values sit in the range of the alternative worlds, not the nulls. If DEV behaves like pilot 2, REJECTED is the likely H3 outcome. This is per-run, partly in-sample and pilot-only.
- **Between-run spread** (reviewer, 2026-12-07). In pilot 2 the three SELECTION runs of seed 47 at ρ 0.92 give +0.280, +0.120 and +0.060: a between-run spread much larger than in the synthetic worlds (sd of R̄ about 0.016, §4). The simulation may therefore overstate power, and **UNDECIDED remains a possible outcome on DEV**.
- **On the reviewer's replay numbers.** The reviewer's figures (realised window 0.08–0.13; predicted window −0.038 at LONG-RHO092 s47, −0.011 at LONG-RHO075 s11, about 0 in the 220-request runs) came from a **no-interference 16-slot replay** of pilot 2, i.e. a null reference, not the observed correlation. They are consistent with this bundle's null references: the realised-window permutation means (+0.09 to +0.16) and the Null A per-load means (about 0 at 0.40–0.75, negative at 0.92). They are not comparable with the observed values in the table (inferred; Claude Code first read them as observed values and could not reproduce them with simpler kernels, `scripts/reviewer_style.py`).

**Mandatory descriptive diagnostics, reported beside H3 (non-gating):**
- R_{s,l} per load, with their three-seed means and t intervals, at 0.40, 0.75 and 0.92 (0.92 marked as null-biased, §4).
- The pooled-across-load Spearman of ΔA_i per seed, as a secondary comparison.
- **Absolute effect size** (reviewer, 2026-12-07): per run the OLS slope b_{s,l} of r_i on ΔA_i over the interior requests (change of the ln S residual per admission above nominal; also as 100·(e^b − 1) %), with the three-seed mean and t interval (df = 2) per load, beside R_{s,l}. It is read against the simulated no-interference reference at the winning kernel's σ (§4), because raw b drifts with σ.
- The uncentred Spearman(r_i, A_i^pred).
- The static scale check Spearman(r_i, Ŝ_i).
- The originally signed realised-window Spearman(r_i, A_i^realised), with its fixed-trace **permutation diagnostic reference** (≥ 200 permutations, fixed deterministic seed). It is a diagnostic reference, not an exact causal null.
- Optional (reviewer, 2026-12-07): stratification by admission state (C_adm < K; C_adm = K, Q_adm = 0; C_adm = K, Q_adm > 0).
- Long-prompt admission, prefill-token and decode-TPOT analyses stay **exploratory** (Paper B). The primary construct of H3 is not changed on the strength of pilot-2 correlations.

## 6. Interpretation limits (carried into the manuscript)

- H3 is a **residual association diagnostic**, not a causal test of batch interference.
- The fixed window (t_adm,i, t_adm,i + Ŝ_i] removes the realised-duration exposure artifact, but it is a fixed-horizon proxy: it can include admissions after i has finished (S_i < Ŝ_i) and miss late ones (S_i > Ŝ_i).
- Centring by λ_r Ŝ_i adjusts for nominal Poisson exposure; it is not the conditional compensator of the admission process.
- Mechanical feedback through i's own slot release biases R negative near ρ 0.92 (§4), and opposing turnover effects of short and long requests under saturation can attenuate or cancel headcount correlations. Spearman correlations are not additive across loads.
- So: HOLDS or UNDECIDED does not prove post-admission independence; a combined-load verdict does not imply the same conclusion at each load; REJECTED does not by itself isolate one mechanism; the Monte Carlo characteristics hold only in the tested synthetic worlds (reported with Clopper–Pearson bounds, not as a universal false-positive rate).
- **Power (measured, §4 sweep):** at the signed three seeds (df = 2), power against smooth decode sharing depends on the winning kernel's fitted σ. H3 measures interference relative to the residual noise: the same interference gives a smaller rank correlation when the residual is wider. **In the tested world** (Alt C1, §4 sweep table) power is high at σ ≈ 0.077 (96 % REJECTED), falls through UNDECIDED near σ 0.10–0.12, and from σ about 0.15 the rule returns HOLDS under real interference. These σ values hold only in that world; 0.15 is not a general threshold. So **a HOLDS is read as "no detectable association at this residual width"**, and **the winning kernel's fitted σ is always reported beside the verdict**, with a pointer to the §4 sweep table. This is a reading rule; the decision rule of §3 is unchanged.
- Pilot-2 long-prompt and decode-TPOT associations are observational evidence consistent with post-admission long-prompt interference localised to decode latency. Iteration-level profiling is needed to separate chunked-prefill compute stalls from long-context KV-bandwidth load. Under bursty arrivals with long prompts the per-step token budget (8 192) can delay admission (one 495 ms episode in pilot 2; G2 (b) note §4).

## 7. Disclosure and alignment

- **Pilot and DEV streams.** Pilot 2 is campaign `nvidia-campaign-v4-pilot`, DEV is `nvidia-campaign-v4-dev` (`configs/…-pilot.toml:7`, `…-dev.toml:7`). Arrival and MIX1 mark streams are seeded from the run_id, which contains the campaign id, so they differ (`src/paper1/nvidia_contract.py:1690-1691`; `src/paper1/nvidia_workload.py:86`, `:90`, `:3665`; read). Both use the slice `slice-v4-label-free`, and every run of a split serves its cell's prompts from position 0 (`nvidia_workload.py:3666-3672`). **So pilot-2 seed-47 SELECTION runs and every DEV SELECTION run serve the same prompt prefixes per mark;** only the mark order and the arrival times differ (read from config and code; not checked in the pilot-2 bundles).
- **Selection and H3 share data.** Family selection by CRPS (D8; DR-2 `:144-146`, b4 record §8 point 2) and H3 both use OPEN-DEV SELECTION seeds 47, 61, 79. H3 is out-of-sample for TRAIN parameter fitting but not independent of family selection. (The mean-preservation gate, band [0.97, 1.03] with Duan smearing, comes from the v4 model-layer spec S5, `docs/plans/2026-11-14-paper1-v4-model-layer-spec.md:230-236`, not from a signed decision record; read.)
- **Prompt set.** Inference is conditional on the prompt set (pre-DEV note `:109`); this applies to H3.
- **Manuscript alignment** (signed records unchanged):
  - Table 3 keeps DR-5's estimand: the mean over runs of the signed per-run error (DR-5 R5.1, R5.3). It is **relative** for mean, p95 and p99, **absolute** for P(T ≤ d₀), and absolute in seconds for near-zero cells (R5.2). The manuscript states this and does not claim that signed-error t intervals always prevent cancellation between positive and negative run errors. **Table 3 also reports the spread of per-run errors (SD or range) beside the mean signed error** (reviewer, 2026-12-07).
  - H2 is described as the effect of knowing N within this model architecture, not a causal decomposition of total error.

## 8. Points where the specification was corrected against the code and records (reported, not silently adapted)

1. **Admission time.** The specification takes `monotonic_ns` of FIRST_SCHEDULED "per DR-4 R4.4". R4.4 computes W and S from `native_scheduled_ns` and `native_output_envelope_ns`; `monotonic_ns` is the hook's post-decision time (read). This record uses `native_scheduled_ns`. In pilot 2 the two give R within 2.0e-4 (ran), so the choice does not change any result seen so far.
2. **Plan D Task 1** builds admit and finish times from the client clock (`arrival_s + W`, `arrival_s + T`; plan `:122`, `analysis/preregistered/campaign_rows.py:303`), which R4.4 makes descriptive only. It must use the engine fields (§9).
3. **"Pooled across loads"** is not a signed rule (§1); §3 is a new pre-DEV decision.
4. **"Table 3 = mean signed relative error"** is only partly right (§7).
5. **The mean-preservation gate** is spec S5, not signed D8 (§7).
6. **E[ln S] closed forms** do not change H3's rank statistic (§2 item 2).

## 9. Downstream changes, only after both signatures

- `analysis/main/evaluation_v4.py`: H3 takes per-run (r_i, ΔA_i) series grouped by seed and load, computes R_{s,l} and R̄_s, checks the seed set {47, 61, 79} and the three loads, and returns the §5 diagnostics, the sign of the mean (§3 item 6), the winning kernel's fitted σ (§6) and the slopes b_{s,l} (§5); NOT_EVALUATED/NO_QUALIFIED_KERNEL. Tests change: `tests/analysis/test_v4_evaluation.py::test_h3_by_hand_three_seeds_two_degrees_of_freedom` (`:232`); `test_spearman_by_hand_with_ties` (`:213`) is unchanged. Each changed expected value cites this record.
- A new E[ln S] helper next to `distribution_moments` in `analysis/main/service_model.py` (documentation of the closed forms; it does not change R).
- `analysis/main/pipeline_v4.py` does not exist yet (read). Plan D builds it:
  - **Task 1** (`model_rows_v4`): engine `native_scheduled_ns` / `native_output_envelope_ns` and decision_id per request, not the client clock.
  - **Task 4** (`fit_dev_v4`, `DevFit.h3`, plan `:288`): H3 per this record, with tests in `test_pipeline_v4_fit_dev.py`, including a hand case for joint admissions, the interior filter and centring.
  - **Task 12** (descriptive items): the §5 diagnostics. **Task 13** (World/WorldRun admission events, `:658`): carries decision_id.
- No change to `src/paper1/` (the trace already carries every field needed; read).
- This amendment is not on the image's critical path. It must be signed before DEV; Plan D tasks 1 and 4 wait for it.

## 10. Sign-off

| Role | Name | Date | Words used |
|---|---|---|---|
Reviewer's three additions of 2026-12-07 are written in: §3 item 6 (sign of the result), §4 sensitivity sweep and §6 power, §5 between-run spread. The reviewer accepted the §8 corrections. The reviewer asked to see the draft again only if the sweep showed REJECTED above 5 % in a no-interference world; it did not (0 % at every σ). The draft went back to the reviewer for the new HOLDS reading rule (§6); the reviewer accepted it on 2026-12-07 and added two points, now written in: the slope diagnostic (§4, §5) and the §6 wording "in the tested world". The slope diagnostic showed that raw b drifts with σ; this is recorded (§4) and nothing was changed. The decision rule of §3 is unchanged.

| Role | Name | Date | Words used |
|---|---|---|---|
| Reviewer | (reviewer) | 2026-12-07 | "Phụ lục H3 được chấp nhận với ba điểm bổ sung và quy tắc đọc HOLDS, ngày 2026-12-07." (relayed by the researcher in chat, 2026-12-07) |
| Researcher | Nguyen Quang Tuan (quangtuanitmo18) | 2026-12-07 | "Sign H3" (in chat, 2026-12-07, after the reviewer's additions were written in) |
