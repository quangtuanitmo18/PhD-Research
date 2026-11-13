# Paper 1 decision record: Task 12b sample-size rule — amendment to a within-run criterion (2026-11-13)

**Status: R1–R9 SIGNED by the researcher in chat on 2026-11-13 ("Ký, giữ nguyên"), before any
pilot v3 run. Contains no data.** The researcher chose option D in chat on
2026-11-13 (discussion of OD-B1 in
`docs/plans/2026-11-13-paper1-pre-pilot-tools-and-rehearsal-spec.md` §5). This record states the
amended rule as signed. No pilot v3 run exists; nothing in this record was informed by data.

- Category B: amends a pre-registered rule (plan `docs/plans/2026-11-10-paper1-workload-dataset-plan.md`
  Task 12b, registered 2026-11-11). Sign-off required before the tool is implemented and before
  the plan text is changed (guardrail 5).
- Unchanged: thresholds of RQ1–RQ4 and adequacy criteria, splits, seeds and seed counts, cells,
  the tail anchor (rule 4), the fallback cap (rule 5), the NATURAL_EOS rule (rule 3) except its
  repeat-subset seed, which this record fixes.

## 1. Why the registered rule cannot be applied as written

1. **No interval exists for R = 2.** Each DEVELOPMENT E1 cell has two TRAIN seeds (11, 29;
   `configs/nvidia-campaign-v3-dev.toml`). The evaluation's cluster bootstrap refuses intervals
   below three clusters (`analysis/main/uncertainty.py`: `DEFAULT_MIN_CLUSTERS_FOR_DECISION = 3`,
   enforced at line 833, `INSUFFICIENT_CLUSTERS`; the policy forbids changing the value). The
   "95 % cluster-bootstrap CI of the cell mean" named by the rule is therefore undefined.
2. **Any substitute decides n by method, not by data.** A percentile bootstrap over two clusters
   has three distinct resamples and about 50 % true coverage (n ≈ 300 almost always); a t interval
   with 1 df has t = 12.71 (target unreachable, n = 2,000 always).
3. **The mean criterion is insensitive to n.** Relative variance of a cell mean is
   CV_b²/R + CV_w²/(R·n). In FIXED_LENGTH runs CV_w is small (the plan's own rationale, Task 12b
   item 1), so the second term is negligible at n = 300 and n cannot move the mean criterion; the
   2,000 fallback would spend GPU time without buying precision.

Only the within-run part of the p99 depends on n. The amended rule measures that part only.

## 2. Amended rule (replaces Task 12b items 2 and the "variance" sentence; items 1, 3–6 kept)

**R1. Criterion.** For each FIXED_LENGTH isolated cell (E1 P01–P06, H01, H02; E5 S01, S02):
n per run = the smallest n in {300, 500, 1000, 2000} whose projected 95 % relative half-width of
the **within-run p99 of S** is ≤ 10 %. The 2 % mean criterion is removed from the choice of n.

**R2. Source distribution.** For the source pilot cell (mapping R7), take S from both pilot
FIXED_LENGTH runs (seeds 11, 47), divide each run's S by that run's median (removes the between-run
level shift), and pool. Expected size: 2 × 200 = 400 values (pilot `ordinary_completion_target`).

**R3. Projection.** For each n, K = 2,000 seeded draws (seed 20261113, stream per (cell, n)) of
size n, p99 by Hyndman–Fan type 7 (the estimator the evaluation uses,
`hyndman_fan_type7_quantile`). Relative half-width = (q₀.₉₇₅ − q₀.₀₂₅)/2 of the K estimates,
divided by the p99 of the source distribution. Two projections are computed:
- (a) nonparametric: draws with replacement from the pooled normalised values;
- (b) parametric: draws from a lognormal fitted by maximum likelihood to the same values.
The projection used for the decision is the **larger** of (a) and (b). Reason: 400 values hold
only about four observations above p99, so (a) cannot show a tail heavier than the pilot saw,
and (b) cannot show a tail heavier than lognormal; taking the larger is conservative and
cost-capped by R5.

**R4. Serial dependence.** For each source run, report lag-1 autocorrelation ρ̂₁ of S in
completion order. If |ρ̂₁| > 0.2 in either run of the source cell, the projected half-width is
multiplied by √((1 + ρ̂₁)/(1 − ρ̂₁)) using the larger |ρ̂₁| (AR(1) effective-sample-size
approximation). No block bootstrap (200 values per run are too few for blocks).

**R5. Fallback and tail anchor (unchanged).** If 2,000 does not meet R1, the cell keeps 2,000 and
the shortfall is reported. Seed 11 (first TRAIN seed) keeps 2,000 completions in every cell
regardless of R1.

**R6. Between-run variance: reported, not used.** Per (pilot cell, mode), the CV of the two run
means corrected for within-run noise (σ²_b = max(0, Var(run means) − mean(σ²_w/n_run))), and the
pooled value across the eight (cell, mode) rows with its degrees of freedom, are reported in the
filled record. They do not enter the choice of n. The record states that cell-level precision
across seeds is governed by the seed count, which this rule does not change.

**R7. Mapping (fixed now).** P01 → P02, P06 → P05; H01, H02, S01, S02 → the pilot cell (P02–P05)
nearest in (log L, log M) by Euclidean distance, ties to the larger L.

**R8. NATURAL_EOS repeat subset.** 10 % of the prompts of each (cell, split), at least one,
drawn by seeded simple random sampling without replacement, stratified by family
(proportional, largest-remainder rounding), seed 20261113.

**R9. Data used.** Pilot TRAIN and SELECTION FIXED_LENGTH rows of E1 P02–P05 only, for R2–R6.
No model is fitted or selected. No FINAL row exists or may be read.

## 3. Expected behaviour, stated before data

- If FIXED_LENGTH S is as tight as the plan expects, R1 will give n = 300 for most cells: a
  10 % relative half-width on the p99 of a distribution with small CV is easy to reach. This is
  an accepted, foreseeable result, not a reason to tighten the threshold later. The 10 % value
  is kept from the registered rule; changing it now would have no basis.
- Rare engine stalls (the reason a heavier tail might exist) are covered by the tail anchor
  (seed 11 at 2,000), not by R1.
- The expected saving (plan: about 80–90 GPU-h) is re-estimated after the pilot; it is not a
  criterion.

## 4. Consequences for other documents (applied 2026-11-13, after signature)

1. Plan Task 12b: replace items 2 and the variance sentence by a pointer to this record; add a
   changelog line dated at signature ("before any pilot v3 data").
2. `docs/decisions/2026-11-13-paper1-isolated-cell-sample-sizes-draft.md`: tables already
   aligned to R1–R8 on 2026-11-13 (marked as depending on this record).
3. Spec `docs/plans/2026-11-13-paper1-pre-pilot-tools-and-rehearsal-spec.md` §1: implements
   R1–R9; `SIGNED_RECORD_SHA256` pins the signed copy of this record together with the template.

## Sign-off

- Amended rule R1–R9: SIGNED by the researcher (Thanh) in chat on 2026-11-13 ("Ký, giữ nguyên"),
  as written, before any pilot v3 run.
