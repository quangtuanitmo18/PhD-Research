# Paper 1 decision record DR-5: inference — per-seed t interval, equivalence-style verdicts, d₀ by definition (2026-11-14)

**Status: SIGNED by the researcher (quangtuanitmo18) in chat on 2026-11-14 ("kí đi"), with the choices of the signature sheet `paper1_chot_truoc_khi_thue_may.md` §A, before any pilot v4 run. Contains no data.** Prepared before pilot v4. Choices that were
open or proposed in the draft are marked **[SIGNED 2026-11-14]**.

- Category B: changes the primary interval method and the estimand of the error (from a ratio of
  pooled metrics to the mean of per-run errors), and binds the primary deadline to its definition
  in code. Sign-off required before any change in `analysis/main/uncertainty.py` or
  `analysis/main/evaluate.py` (guardrails 4 and 5) and before pilot v4 (D-I1).
- Authority: decision document D-E1, D-E4, D-E5, D-E8, D-F1–D-F5, §4.2, §4.4; plan v2.1 §8.2, §8.3,
  §8.5, §10.3; headline record §7 A2 (d₀ = 0.90 quantile) and A4.
- Amends: T10 uncertainty plan (`docs/plans/2026-10-26-t10-hierarchical-uncertainty-adequacy-implementation-plan.md`)
  — the hierarchical bootstrap becomes a sensitivity analysis for FINAL verdicts; design §16
  interval wording.
- Unchanged: the tolerances (mean 10 %, p95 15 %, p99 20 % relative; deadline 0.05 absolute;
  `FROZEN_THRESHOLDS`, `analysis/main/uncertainty.py:31-36`); the near-zero absolute convention
  (`DEFAULT_NEAR_ZERO`, `:38-43`: cutoff 1 ms; 1 ms mean/p95, 2 ms p99); the D6-A2 rule (an interval
  straddling a tolerance is `INCONCLUSIVE`); the tail policy and censoring policy (`:45-54`); the
  Monte Carlo error rule (`mc_error_fraction` = 0.10); `min_clusters_for_decision` = 3 (`:24`);
  the WP5 G5 procedure on SELECTION (WP5 F14).

## 0. Why this record exists

1. With three FINAL seeds no valid 95 % interval exists at the run level: a percentile bootstrap
   over three clusters has few distinct resamples and poor coverage (the 12b record §1 made the
   same point for two seeds), and the code already flags `FEW_CLUSTERS_COVERAGE_NOT_GUARANTEED`
   at k = 3 (`uncertainty.py:869-870`). Six seeds (DR-4) allow a t interval with 5 degrees of
   freedom.
2. The run is the unit of replication: requests inside a run are serially dependent (the queue),
   so the run-level mean of per-run errors is the quantity whose sampling variation the seeds
   measure (Ibragimov & Müller 2010, 2016: t-statistic based inference with a small number of
   independent groups).
3. The current error is a ratio of metrics pooled over the resampled runs
   (`uncertainty.py:994-1064`, `evaluate_near_zero_or_relative_metric`), not a mean of per-run
   errors. D-E4 and §4.4 of the decision document define per-run errors.
4. The single-number report rows use the first grid deadline, not the signed d₀
   (`analysis/main/evaluate.py:3013`, `:3340`; headline record A2 named `:2782` and `:3109`, which
   moved with later commits).

## 1. Per-run metrics (identical for measured and simulated runs; D-E1)

For run r: A_r = measurement attempts in the window; C_r ⊆ A_r = completed requests.

- m̂_r = mean of T_i over C_r.
- q̂_{p,r} = Hyndman–Fan type 7 quantile of {T_i : i ∈ C_r}, p ∈ {0.95, 0.99}.
- P̂_r(d) = |{i ∈ C_r : T_i ≤ d}| / |A_r|; failed and timed-out requests count as misses; if
  unresolved requests remain, lower and upper bounds are reported (existing
  `evaluate_lower_and_upper_bounds` rule).
- If more than 1 % of A_r is unresolved, q̂_{0.99,r} is reported as a lower bound (`CENSORED_TAIL`).
- The simulated prediction of each metric is the mean over replications of the same per-run
  function (DR-2 §6).

## 2. Per-run errors

**R5.1** e_{q,r} = (q̃_r − q̂_r) / q̂_r for q ∈ {mean, p95, p99}; e_{P,r} = P̃_r(d₀) − P̂_r(d₀),
where ~ marks the prediction for run r.

**R5.2 Near-zero references.** If the across-run mean of q̂_r for a (cell, metric) is below the
1 ms cutoff, the errors of that (cell, metric) are absolute (seconds) and are compared with the
absolute tolerances (1 ms mean/p95, 2 ms p99). The decision is made once per (cell, metric), not per
run. **[SIGNED 2026-11-14]** (the current code decides on the pooled observed value,
`uncertainty.py:1022-1023`).

## 3. Primary interval

**R5.3** ē = (1/q) Σ_r e_r, s = sample standard deviation of e_r, interval
ē ± t_{0.975; q−1} · s / √q, with q = number of runs (FINAL: q = 6, t_{0.975; 5} = 2.570582).
Reference values for tests: t_{0.975; 1} = 12.706205, t_{0.975; 2} = 4.302653,
t_{0.975; 4} = 2.776445, t_{0.975; 5} = 2.570582 (computed with SciPy `stats.t.ppf` while drafting).

**R5.4 Fewer than six runs.** If a FINAL cell has q < 6 usable runs after the DR-4 §8 retention
rules, the same formula is used with q − 1 degrees of freedom and the cell is flagged; q < 3 →
`INSUFFICIENT_CLUSTERS` and `INCONCLUSIVE`, as today.

**R5.5 Monte Carlo error.** The MC standard error of each run's prediction is carried; if it
exceeds `mc_error_fraction` × the interval half-width, `MC_ERROR_NOT_NEGLIGIBLE` applies as today.

## 4. Verdicts

- **PASS:** the interval lies inside [−τ, τ]. **FAIL:** the interval lies entirely outside
  [−τ, τ]. Otherwise **INCONCLUSIVE** (D6-A2 unchanged, including its handling of degenerate
  intervals and blocking flags: `CENSORED_TAIL`, `INSUFFICIENT_COMPLETIONS`,
  `INSUFFICIENT_TAIL_PRECISION`, `MC_ERROR_NOT_NEGLIGIBLE`, `DEADLINE_CENSORING_BOUNDS_DISAGREE`
  force `INCONCLUSIVE` unless the D6-A2 FAIL rule applies).
- A model is **adequate at a load** when all four quantities are `PASS` (full adequacy; reported
  per metric as well).
- **`INCONCLUSIVE` is a result**, stated as such in the paper: the data cannot place the error
  inside or outside ±τ. The paper reports the interval, not only the label, and never re-labels an
  `INCONCLUSIVE` cell after seeing the numbers.
- **Naming in the paper.** This is an equivalence assessment in the spirit of TOST (Schuirmann
  1987). Because the interval is a two-sided 95 % interval, `PASS` corresponds to two one-sided
  tests at α = 0.025 each, i.e. more conservative than the conventional TOST at α = 0.05 (which uses
  a 90 % interval). The paper states this in one sentence. **[SIGNED 2026-11-14]** 95 % kept
  (registered §16 level); the conventional 90 % is not used.
- Tolerances are tied in the paper to the capacity-planning decision they support (a λ_max with a
  safety margin), and continuous errors with intervals are always reported next to verdicts (D-F3).

## 5. Sensitivity analysis

- The existing two-stage hierarchical bootstrap (2 000 repetitions; whole runs, then 100-request
  blocks; block sensitivity 50 and 200) is run unchanged and reported for every FINAL verdict as a
  sensitivity analysis. Its estimand is the ratio of pooled metrics (§0 item 3), which differs from
  the primary estimand; the table says so.
- Verdicts come from §3 only. A bootstrap verdict that differs is reported, not used; the
  `DOWNGRADE_PASS_IF_ANY_SENSITIVITY_DIFFERS` rule applies inside the bootstrap report only.
  **[SIGNED 2026-11-14]**
- Sign-flip randomisation over the six per-run errors is reported for H2 and H4 (smallest
  attainable two-sided p = 2/2⁶ ≈ 0.031 with six runs; 0.25 with three).

## 6. d₀, paired comparisons, λ_max

**R5.6 d₀ by definition (D-E5).** d₀ := the 0.90 quantile of engine total time T in the
DEADLINE-CAL run of the same model (ρ = 0.40, seed 101), named by its definition and never by its
position in the grid. The grid is a sorted set of four values (`src/paper1/nvidia_calibration.py:326-330`),
so the definition is lost once the grid is stored; the implementation must carry the quantile
labels with the grid and select d₀ from them (spec item S3). Test: d₀ in the report equals q₀.₉₀ of
the corresponding DEADLINE-CAL. All grid values are still reported in the package. Seconds are
used throughout; ms → s once at read time (D-E8; existing O2 binding,
`analysis/main/service_model.py:2815-2850`).

**R5.7 Paired comparisons** use the same §3 interval on per-run differences:
- H2: Δ_r = |e_p99,r(M3-online)| − |e_p99,r(M3-oracle)| at 0.85 and 0.92.
- H4: Δ_r = |e_ET,r(L1)| − |e_ET,r(L1-const)| at each load ρ_nom ≤ 0.75 (DR-1 H4, restated 2026-11-14).
  The same difference for P(T ≤ d₀) at all six loads is reported descriptively, never as a test.
- H1b (direction): sign of ē_p99(L1) at 0.92 versus the predicted sign (DR-1 H1b).
- RQ3: e_len,r = |e_r(M3-online)| − |e_r(M3-oracle)|; e_abs,r = e_r(M3-oracle).
- H3 (SELECTION, three seeds): Spearman correlation per seed, t interval with 2 degrees of freedom.

**R5.8 λ_max (D-H5, plan §10.3).** λ_max(d, P\*) = max{λ : P(T ≤ d; λ) ≥ P\*}, by bisection on the
stationary model of a model whose P(T ≤ d₀) verdict is `PASS` at the loads concerned (the
quantity that formula (6) uses), and only inside that range of loads; outside it no λ_max is
reported. **[CHANGED 2026-11-14]** The "all four `PASS`" region (R5.4) is reported alongside as the
region of full adequacy, but it does not gate λ_max.
**[SIGNED 2026-11-14]** d = d₀; P\* = 0.80 and 0.90, both reported (note that d₀ is the 0.90
quantile at ρ = 0.40, so P\* = 0.90 places λ_max near the load of DEADLINE-CAL by construction).

## 7. What is a test (D-F5)

Only Table 3 (A-1) and H1–H4 (DR-1) are tests. Every other table and figure is descriptive and
labelled so. The bursty cell E6 (DR-4 R4.9b) is descriptive: its intervals are shown against the
tolerances for reading only, no PASS/FAIL label is attached, and the 0.99 quantile is not reported. No multiplicity correction (DR-1 §3).

## 8. SELECTION (WP5 G5) — unchanged

The WP5 qualification on SELECTION (seeds 47, 61, 79) keeps the signed procedure (WP5 F14: T10
paired hierarchical bootstrap). The §3 interval with 2 degrees of freedom is reported alongside, not
used for G5.

## 9. Consequences (applied only after signature)

1. `analysis/main/uncertainty.py`: add the per-seed t interval as the primary FINAL interval (spec S2).
2. `analysis/main/evaluate.py`: per-run error estimand; d₀ by definition for the single-number rows
   and the RQ4 rows (spec S3).
3. Headline record A2 "cost accepted" paragraph (RQ4a wired to index 0) is superseded: the report
   rows use d₀ by definition.
4. Manuscript: intervals labelled "95 %, по прогонам" (D-H4).

## 10. What this record does not change

- Tolerances; near-zero absolute tolerances; tail and censoring policies; the bootstrap code and
  its constants (it remains, as sensitivity).
- `min_clusters_for_decision` = 3, which the policy forbids changing.
- The WP5 G5 procedure; the deadline grid itself; DEADLINE-CAL.
- Frozen releases, configs and raw data. No code is changed by this record.

## 11. Verification performed for this draft

Read only, baseline `feature/paper1-v14-analysis-fixes` at `f0dab73`: `analysis/main/uncertainty.py`
(`:18-95`, `:142-230`, `:729-760`, `:800-956`, `:994-1075`, `:1157-1245`); `analysis/main/evaluate.py`
(`:111-120`, `:1247-1280`, `:2985-3100`, `:3327-3345`, `:3574-3727`); `analysis/main/service_model.py`
(`:2815-2925`); `src/paper1/nvidia_calibration.py` (`:311-331`, `:1197`). t quantiles computed with SciPy
in a separate environment. No repository test was run.

## 12. Sign-off

| Role | Name | Date | Signature / words used |
|---|---|---|---|
| Researcher — §1–§8 | Thanh (quangtuanitmo18) | | |
| Researcher — interval level (95 % vs 90 %), §4 | Thanh (quangtuanitmo18) | | |
| Researcher — λ_max targets d, P\*, §6 | Thanh (quangtuanitmo18) | | |
| Committed after signing (branch, commit) | | | |

## Sign-off (2026-11-14)

- Signed by the researcher (quangtuanitmo18) in chat on 2026-11-14 ("1 kí đi"), before any pilot v4 or campaign v4 run; no v4 data exist.
- Choices made at signature: R5.2 per (cell, metric); 95 % two-sided interval (= TOST at α = 0.025 per side); bootstrap as sensitivity only; R5.8 d = d₀, P* ∈ {0.80, 0.90} both reported, descriptive.
- **Supervisor.** Prof. V.A. Bogatyrev replied to the memo of 2026-11-14 (question, hypotheses H1–H4, model set, novelty statement, optional non-Poisson descriptive series): «да, я поддерживаю направление для статьи, жду статью». Items marked [SUPERVISOR] are covered by that reply at the level of direction; changes made after the memo (E6 adopted, R4.12, campaign 109 runs / ≤ 278 000) are reported to him in the next update and do not need re-signature unless he objects.
- **Supersedes.** Where this record conflicts with a record listed in its *Amends* line, this record prevails from 2026-11-14; the amended records are not edited (their signed text and digests stay as committed).
- To be committed verbatim to `docs/decisions/` (same file name); the SHA-256 of this file is listed in `2026-11-14-paper1-v4-signature-record.md`.
