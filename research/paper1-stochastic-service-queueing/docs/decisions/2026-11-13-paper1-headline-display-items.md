# Decision: headline table and figures of Paper A (2026-11-13)

**Status: SIGNED by the researcher in chat on 2026-11-13 ("Ký như nháp"). Contains no data.**
Prepared before any GPU run so that the choice of what the paper shows cannot depend on the
results. The signature covers §2, §3 and §5 as written. The signature did not answer the
questions in §4: items 1 (RQ labels against the final-report schema) and 3 (which deadline of
the frozen grid is primary) stay open and must be closed in writing before FINAL is opened.

Scope: presentation only. This record does not change any estimator, split, threshold,
campaign cell or source digest. It is therefore not a Category B change. It binds which
pre-declared quantities occupy the main text of the НТВ ИТМО manuscript (8–12 pages) and
which go to the reproducibility package.

Sources read: design `docs/specs/2026-09-16-paper1-research-design.md` (§3, §4, §15, §16,
§18), P1-A01 (`2026-09-20-p1-a01-information-queueing-amendment.md`, "Locked research
interpretation"), methodology revisions `2026-11-01` (D8, D9), WP5 contract
`2026-11-11-paper1-wp5-q1-state-contract.md` (§3, §4), `configs/nvidia-campaign-v3-main.toml`
(read only), `manuscript/paper1_ru.tex` (tables 1 and 2). Nothing was run.

## 1. Why now

The design lists about twenty metrics (§15), four research questions, three parametric
families, four queue abstractions and 30 cells. Without a pre-declared headline, the main
table and figures would be chosen after the numbers are seen. That is a forking-paths risk
that the split isolation does not cover, because it concerns what is shown, not what is
fitted.

## 2. Decision proposed

The main text carries exactly one results table and two results figures. Each is defined
below by cells, quantity, interval and verdict rule. All of them use FINAL runs only
(seeds 11, 29, 47) of the `main7b` stratum, and the model frozen on DEVELOPMENT.

### 2.1 Table R (answers RQ2 and RQ4): adequacy of each queue abstraction on FINAL

- **Rows (8):** the FINAL open-loop Poisson cells: MIX1 at nominal load 0.20, 0.40, 0.60,
  0.75, 0.85, 0.92 and MIX2 at 0.75, 0.92.
- **Column groups (3):** Q0 (M/G/1 formula), Q1-serial, Q1-state. The Q1-state group is
  filled only if the WP5 contract reaches `FROZEN_WP5`; otherwise every Q1-state cell
  prints "not evaluated" with the failing gate named (WP5 §4). The column is never dropped.
- **Entries per (row, group):** (a) relative error of p99 of total engine time `T`;
  (b) absolute error of the deadline-completion probability at the primary deadline;
  (c) the verdict `PASS` / `FAIL` / `INCONCLUSIVE`.
- **Verdict rule:** the design §16 rule unchanged: all four targets (mean 10 %, p95 15 %,
  p99 20 %, deadline 0.05 absolute) with the hierarchical bootstrap interval; an interval
  that straddles a threshold is `INCONCLUSIVE`. The verdict uses all four targets even
  though the table prints two of them; mean and p95 are in Figure R1.
- **Intervals:** 95 %, printed for (a) and (b).

### 2.2 Figure R1 (answers RQ4): applicability boundary along load

- Three panels: relative error of mean, p95 and p99 of `T` against nominal load.
- One line per queue abstraction over the six MIX1 loads, with 95 % interval bands.
  The two MIX2 cells are separate markers at 0.75 and 0.92 (two points; described as a
  comparison at two loads, not as a trend in CV(N)).
- A horizontal line at the §16 threshold in each panel (10 %, 15 %, 20 %).
- Loads present in DEVELOPMENT (0.40, 0.75, 0.92) and loads seen only in FINAL
  (0.20, 0.60, 0.85) are drawn with different markers, so the reader can see which points
  are interpolation in load.

### 2.3 Figure R2 (answers RQ3): what output-length uncertainty costs

- Panel (a): paired CRPS of the service time `S` on the same held-out admission records
  for the baseline B0, the admission-time online model and the matched oracle (the oracle's
  only extra feature is the realised output length, P1-A01).
- Panel (b): relative error of p99 of `T` against nominal load for the online and the
  oracle kernel under the same queue abstraction. The abstraction is the most detailed one
  that is evaluated (Q1-state if frozen, else Q1-serial); this choice is fixed here and not
  made after seeing which one looks better.
- Reading rule fixed in advance: the oracle–online difference is attributed to output-length
  uncertainty; the oracle's own error is attributed to the service kernel and the queue
  abstraction together, and is not split further in this figure (design §15.1).

### 2.4 Main text without a table or figure of its own

- **RQ1** (conditional service distribution): one paragraph with the family selected by
  CRPS on SELECTION (D8) and its FINAL CRPS and p95/p99 quantile error. Per-family scores,
  PIT plots and residual plots go to the package.
- **RQ4a** (zero-shot transfer to the 3B model, cells S01–S04, MIX040, MIX085): one
  paragraph with the deadline-probability error and interval. RQ4b stays deferred (D9).
- **MIX1-PERIODIC** (periodic arrivals): one sentence with its verdict.
- The campaign-structure table (current table 1) stays, shortened. The current table 2
  (traceability matrix with pending cells) is replaced by Table R.

### 2.5 Reproducibility package only

Hashes, gate states (`G0 SAFE_BLOCKED`, `scientific_acceptance`), bundle and manifest
identifiers, task labels T0–T11, schema versions, the Mac/MLX exploratory trace, all
secondary metrics of §15 (Wasserstein, KS, queue-length distribution, fairness), closed-loop
and sequential cells as such. The manuscript cites the package DOI once.

## 3. Conclusion sentences fixed in advance

One of the three is used, chosen by the WP5 outcome and Table R, not by preference:

1. **Q1-state frozen and `PASS` in a region:** "Within nominal load [a, b] on this
   configuration, a K-slot request-level model predicts p99 and deadline probability within
   the pre-declared tolerances on held-out runs; outside it the errors are [values]."
2. **Q1-state frozen and `FAIL`:** "With telemetry and state support verified, the best
   request-level candidate misses the pre-declared tolerances at loads [list]; the oracle
   kernel does not remove the miss, so the error is not explained by output-length
   uncertainty." (This is the WP5 §4 path that motivates Model B.)
3. **Q1-state not evaluated:** "The K-slot candidate could not be qualified because
   [gate]; this study therefore bounds only Q0 and Q1-serial and makes no statement about
   concurrent request-level models."

Sentence 3 is a limitation of this study, not evidence against request-level modelling
(WP5 §4).

## 4. Points raised before signing (items 1 and 3 still open)

1. **RQ labels differ between documents.** P1-A01 locks RQ3 as the oracle/online difference
   and RQ4 as adequacy regions. The manuscript's table 2 maps RQ3 to the periodic-arrival
   cell (E4) and RQ4a to the 3B transfer (E5). This record follows P1-A01 for RQ3 and RQ4
   and keeps the 3B transfer under the name RQ4a as in D9. If the final-report schema
   (`paper1-final-evaluation-report-v3`) uses the manuscript mapping as primary, one of the
   two has to be renamed. I did not read the schema code.
2. **Tail precision.** The table's first entry is p99. Whether a FINAL cell has enough
   completions for a usable p99 interval is not known until the pilot (the 12b sample-size
   rule). If many cells come out `INCONCLUSIVE`, the table says so; p95 is not promoted to
   replace p99 afterwards.
3. **Primary deadline.** Entry (b) needs one deadline from the frozen grid named as primary
   before FINAL (the manuscript uses `deadline_d0`). Confirm that this is the one.
4. **Two MIX2 points.** They support a comparison, not a boundary in CV(N). The novelty
   wording "boundary along ρ and CV(N)" should be reduced accordingly.
5. **Page budget.** One table of 8 rows by 9 columns with intervals is dense for the
   one-column template; intervals may have to go under the point values in a smaller font.
   This is a layout question and does not change the content fixed above.

## 5. What this record does not do

It does not authorise any change in `src/paper1/`, `analysis/main/`, configs or releases,
does not edit the manuscript, and does not add or remove any reported quantity from the
final evaluation report. Rewriting the manuscript front matter and table 2 is a separate
task after signature.

## 6. Sign-off

- Researcher: signed in chat on 2026-11-13, words used: "Ký như nháp".
- Committed after signing on branch `docs/paper1-headline-display-prereg` (base `main`
  0a9d954); the commit is the one that introduces this file (`git log --diff-filter=A`).
