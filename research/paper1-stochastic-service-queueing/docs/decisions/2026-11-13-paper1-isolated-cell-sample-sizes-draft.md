# Paper 1 decision record (DRAFT TEMPLATE): isolated-cell sample sizes (Task 12b) — prepared 2026-11-13

**Status: DRAFT TEMPLATE. NOT SIGNED. Contains no data.** Prepared before any pilot run so that the
gap between the pilot and the DEVELOPMENT campaign is a fill-in-and-sign step. Every value marked
**[PILOT]** is blank until the pilot v3 archive is on the Mac and verified (`verify-copy`). When
filled, copy this file to `docs/decisions/<sign-date>-paper1-isolated-cell-sample-sizes.md` (the
name the plan pre-registers) and sign that copy; keep this template unchanged.

- Authority: `docs/plans/2026-11-10-paper1-workload-dataset-plan.md`, Task 12b (rule pre-registered
  2026-11-11, before any pilot data) and Task 12c item 3 (variance input).
- Category B: changes `configs/nvidia-campaign-v3-*.toml` (completions per run). Sign-off is
  required BEFORE the configs are edited (guardrail 5).
- This record does not change: thresholds, splits, seeds, RQ1–RQ4, adequacy criteria, queueing
  cells (OPEN-DEV, E3, E4, MIX2), E2 closed-loop cells.

## 1. Rule (plan Task 12b as amended by `2026-11-13-paper1-task12b-rule-amendment.md`, option D; do not edit here)

The amendment R1–R9 was SIGNED by the researcher in chat on 2026-11-13; this section follows it.

1. Scope: isolated sequential cells only: E1 (P01–P06, H01, H02) and E5 S01/S02.
2. FIXED_LENGTH runs (amendment R1–R4): completions per run = smallest n in {300, 500, 1000, 2000}
   such that the projected 95 % relative half-width of the **within-run p99 of S** is <= 10 %,
   projected from the source pilot cell's median-normalised S (larger of nonparametric and
   lognormal projections, AR(1) inflation if |lag-1 autocorrelation| > 0.2). The 2 % mean
   criterion no longer chooses n. Between-run variance is reported only (amendment R6).
3. NATURAL_EOS runs: one pass over every prompt of the cell's slice and split, plus a fixed seeded
   10 % subset executed a second time (amendment R8: stratified by family, seed 20261113).
4. Tail anchor: the first TRAIN seed (11) keeps the full 2,000 completions in every cell.
5. Fallback: if the targets are unreachable at 2,000 the cell keeps 2,000 and the shortfall is
   reported. The rule never raises cost above the current design.

## 2. Inputs (fill from the verified pilot archive only)

| Item | Value |
|---|---|
| Pilot campaign id | `nvidia-campaign-v3-pilot` |
| Pilot archive SHA-256 (`.SHA256SUMS`) | **[PILOT]** |
| `verify-copy` receipt SHA-256 | **[PILOT]** |
| Runs used (ids, cell, mode, seed, split) | **[PILOT]** |
| Runs excluded and why (PARTIAL / FAILED / raw evidence not CAPTURED) | **[PILOT]** |
| Analysis code commit | **[PILOT]** |
| Tool and exact command that produced §3–§4 | **[PILOT]** (see §6: tool not yet written) |

Data rule: TRAIN and SELECTION pilot rows may be read for variance components (no model is fitted
or selected here). No FINAL data exist at this point; none may be read.

## 3. Variance components

Within-run columns (CV, lag-1 autocorrelation) drive n through amendment R2–R4 (FIXED_LENGTH rows
only). The between-run column is reported only (R6) and does not enter §4.

| Cell | Mode | Pilot runs (seeds) | n completed | Within-run CV of S | Lag-1 autocorr. (max abs) | Between-run CV, corrected (1 df) |
|---|---|---|---|---|---|---|
| P02 | FIXED_LENGTH | 11, 47 | **[PILOT]** | **[PILOT]** | **[PILOT]** | **[PILOT]** |
| P02 | NATURAL_EOS | 11, 47 | **[PILOT]** | **[PILOT]** | **[PILOT]** | **[PILOT]** |
| P03 | FIXED_LENGTH | 11, 47 | **[PILOT]** | **[PILOT]** | **[PILOT]** | **[PILOT]** |
| P03 | NATURAL_EOS | 11, 47 | **[PILOT]** | **[PILOT]** | **[PILOT]** | **[PILOT]** |
| P04 | FIXED_LENGTH | 11, 47 | **[PILOT]** | **[PILOT]** | **[PILOT]** | **[PILOT]** |
| P04 | NATURAL_EOS | 11, 47 | **[PILOT]** | **[PILOT]** | **[PILOT]** | **[PILOT]** |
| P05 | FIXED_LENGTH | 11, 47 | **[PILOT]** | **[PILOT]** | **[PILOT]** | **[PILOT]** |
| P05 | NATURAL_EOS | 11, 47 | **[PILOT]** | **[PILOT]** | **[PILOT]** | **[PILOT]** |

Pooled between-run CV (all rows above, corrected): **[PILOT]**, degrees of freedom **[PILOT]** (expected ~8). Reported only (amendment R6).

## 4. Result: n per run (FIXED_LENGTH), per cell

Nearest-pilot-cell mapping is fixed by amendment R7: P01 -> P02, P06 -> P05, H01, H02, S01, S02 ->
the pilot cell (P02–P05) closest by Euclidean distance on (log L, log M), ties to the larger L.

| Cell | Source pilot cell (R7) | Projected within-run p99 half-width at n = 300 / 500 / 1000 / 2000 (nonparametric / lognormal / used, after R4) | n chosen | Fallback used? |
|---|---|---|---|---|
| P01 | P02 | **[PILOT]** | **[PILOT]** | **[PILOT]** |
| P02 | P02 | **[PILOT]** | **[PILOT]** | **[PILOT]** |
| P03 | P03 | **[PILOT]** | **[PILOT]** | **[PILOT]** |
| P04 | P04 | **[PILOT]** | **[PILOT]** | **[PILOT]** |
| P05 | P05 | **[PILOT]** | **[PILOT]** | **[PILOT]** |
| P06 | P05 | **[PILOT]** | **[PILOT]** | **[PILOT]** |
| H01 | **[mapping]** | **[PILOT]** | **[PILOT]** | **[PILOT]** |
| H02 | **[mapping]** | **[PILOT]** | **[PILOT]** | **[PILOT]** |
| S01 | **[mapping]** | **[PILOT]** | **[PILOT]** | **[PILOT]** |
| S02 | **[mapping]** | **[PILOT]** | **[PILOT]** | **[PILOT]** |

NATURAL_EOS: prompts per cell and split come from the frozen slice (`coverage-report.json`), not
from this record; the 10 % repeat subset is fixed by amendment R8 (stratified by family, seed 20261113).

## 5. Consequences

- Config edits (v3 dev / final / main), contract totals, re-projected GPU hours: **[PILOT]**.
- Release hashes re-synced (`scripts/sync_release_hashes.py`); new bundle version: **[PILOT]**.

## 6. Open before the pilot (found 2026-11-13 by grep over `analysis/` and `src/`)

Update 2026-11-13: the tool is specified in `docs/plans/2026-11-13-paper1-pre-pilot-tools-and-rehearsal-spec.md` §1
(implements amendment R1–R9); not yet written.

No function or CLI was found that computes the variance components or applies the rule. If that
is correct, the tool (spec under `docs/plans/`, tests with a synthetic two-seed fixture, a
parameter-recovery check) must be written and reviewed BEFORE the pilot, otherwise the numbers in
§3–§4 would be produced by code written after seeing the data.

## Sign-off

- Template: no separate signature needed; its rules are the signed Task 12b amendment R1–R9
  (decided 2026-11-13, `2026-11-13-paper1-mix2-rules-before-data.md` M-j).
- Filled record: Researcher ____ (date), after the pilot audit and before any DEVELOPMENT run.
