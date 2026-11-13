# Decision: headline table and figures of Paper A (2026-11-13)

**Status: SIGNED by the researcher in chat on 2026-11-13 ("Ký như nháp") for §2, §3 and §5.
Contains no data.** Prepared before any GPU run so that the choice of what the paper shows
cannot depend on the results. Addendum §7 (same day): A1 (RQ label mapping) approved; A2 (primary deadline) and A3
(correction of the Q0 entries of Table R and Figure R1) SIGNED ("Ký cả hai"). Where §2.1,
§2.2 or §4 differ from §7, §7 applies.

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

Corrected for Q0 by §7 A3; primary deadline fixed by §7 A2.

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

Corrected for Q0 by §7 A3 (Q0 in the mean panel only).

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

## 4. Points raised before signing (items 1 and 3 are taken up in §7)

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

## 7. Addendum (2026-11-13, after reading `analysis/main/evaluate.py`; nothing was run or edited)

### A1. RQ label mapping. APPROVED by the researcher in chat on 2026-11-13 ("oke làm cho tôi", in reply to the proposal to keep the P1-A01 labels and add a mapping)

Observed: the final-report code labels its rows differently from P1-A01
(`analysis/main/evaluate.py:2900-2927` and the v3 row builder at `:3105-3112`): report RQ1 =
"service-time distribution and oracle vs online output-length gap"; report RQ2 = queue
waiting and response-time tail; report RQ3 = bursty arrivals (E4); report RQ4a/RQ4b =
transfer to the 3B model (E5). The manuscript's table 2 follows the report.

Decision: the paper keeps the P1-A01 labels. No code is changed. The manuscript states the
mapping once:

| Paper (P1-A01) | Taken from the report |
|---|---|
| RQ1 conditional service distribution | report RQ1, service-distribution part |
| RQ2 scenario-level queue prediction | report RQ2 |
| RQ3 oracle/online difference | report RQ1, oracle-vs-online part (Figure R2) |
| RQ4 adequacy and failure regions | report RQ2 rows and per-model adequacy labels over all FINAL open-loop cells (Table R, Figure R1) |
| periodic arrivals (one sentence, §2.4) | report RQ3 |
| transfer to 3B, called RQ4a as in D9 (one paragraph, §2.4) | report RQ4a |

### A2. Primary deadline. SIGNED by the researcher in chat on 2026-11-13 ("Ký cả hai")

Observed:
- The deadline grid has four values per model: the 0.50, 0.90 and 0.95 quantiles of engine
  total time in the DEADLINE-CAL run and twice the 0.95 quantile
  (`src/paper1/nvidia_calibration.py:311-331`).
- The report computes the deadline metric for every grid value and every queue model
  (keys `deadline_<value>`, e.g. `evaluate.py:1702-1707`, `:2534`, `:2692`).
- The single-number RQ rows use the first grid value (`evaluate.py:2782`, `:3109`). The
  code calls it `d1`, the manuscript `d_0`; both are index 0, so there is no conflict
  between them. If the frozen `deadlines_s` keeps the sorted grid order, index 0 is the
  0.50 quantile. That order was not verified.

Decision: entry (b) of Table R uses the grid value defined as the 0.90 quantile of the
DEADLINE-CAL run of `main7b` (named by its definition, not by its index). Reason: at the
median the deadline is not a service objective anyone sets; at twice the 0.95 quantile
the probability is close to 1 for every model at low load and the entry passes trivially.
No code change is needed for Table R because all grid values are already computed.

Cost accepted: the RQ4a row of the report stays wired to index 0, so the transfer
paragraph (§2.4) must quote the 0.90-quantile entry from the per-deadline metrics, not the
row's headline number. The alternative with no such mismatch is to use index 0 everywhere.

### A3. Correction to §2.1 and §2.2 for Q0. SIGNED by the researcher in chat on 2026-11-13 ("Ký cả hai")

The signed §2.1 prints, for each of Q0, Q1-serial and Q1-state, the p99 error and the
deadline error. That is wrong for Q0: it is the M/G/1 formula and yields means only. The
report marks p95, p99 and every deadline metric of Q0 as not applicable and forms the Q0
verdict from the two mean metrics (`evaluate.py:2530-2548`). The signed §2.2 likewise
draws a Q0 line in the p95 and p99 panels, which cannot exist.

Correction:
- Table R, Q0 group: one entry, the relative error of mean `T` with its interval, and the
  verdict marked "mean only". If Q0 is unstable in a cell (load at or above 1 under the
  isolated service law, design §11.1), the cell prints "no stationary mean".
- Table R, Q1-serial and Q1-state groups: unchanged.
- Figure R1: Q0 appears in the mean panel only.
- Consequence for the claims: no tail or deadline statement about Q0 is possible in this
  paper. The tail result rests on Q1-serial and, if frozen, Q1-state.

### Sign-off for §7

- A1: approved in chat on 2026-11-13 (words above).
- A2 and A3: signed in chat on 2026-11-13, words used: "Ký cả hai".
- Still to verify before FINAL (reading only): that the frozen `deadlines_s` contains the
  0.90-quantile value as a distinct entry for `main7b`.

### A4. Check of the deadline path (2026-11-13, by reading code and records; nothing was run)

Question: does the frozen deadline list contain the 0.90-quantile value as its own entry
for `main7b`?

- **By construction, yes.** `_compute_deadline_grid` (`src/paper1/nvidia_calibration.py:311-331`)
  returns the sorted set of the 0.50, 0.90 and 0.95 quantiles and twice the 0.95 quantile of
  engine total time, per model, from a DEADLINE-CAL run of 1 100 attempts with at least
  1 000 completions. The evaluation requires a strictly increasing list
  (`analysis/main/service_model.py:2921-2933`). With four distinct values the 0.90 quantile
  is the second entry. It would merge with the 0.95 quantile only if the two were equal
  after rounding to six decimals, which needs tied durations.
- **Units.** The calibration grid is in milliseconds (`deadline_grids_ms`); the evaluation
  policy is in seconds (`deadlines_s`).
- **Gap found.** The step that carries the grid into the evaluation policy is described in
  `docs/decisions/2026-10-16-nvidia-remediation-acceptance.md:162` ("load `frozen_deadlines_s`
  from `main-manifest.json` ... converted from `ms` to `s`"). A search of `src/`, `analysis/`
  and `scripts/` (tests excluded) found no code that reads `deadline_grids_ms` for this
  purpose. `build_t9_evaluation_policy` and `build_t10_evaluation_policy`
  (`analysis/main/service_model.py:2766-2800`) fall back to `(0.5, 1.0, 2.0)` seconds when
  the caller passes no deadlines. If the freeze is run without passing the calibrated grid,
  the report is computed at 0.5, 1 and 2 seconds and no 0.90-quantile entry exists. The
  later checks compare supplied deadlines with the frozen ones (`evaluate.py:1120-1137`,
  `:1195-1208`); they do not compare the frozen ones with the calibration grid. Whether a
  test or an operator script outside the searched paths covers this was not checked.
- **Cannot be checked yet:** the actual values, which exist only after DEADLINE-CAL on the GPU.

Consequence for this record: A2 holds only if, at freeze time, `deadlines_s` for `main7b`
equals its calibration grid converted to seconds. That equality is to be shown in the freeze
evidence (the two lists side by side) before FINAL is opened. Closing the gap in code would
touch `analysis/main/` and needs its own authorisation (guardrail 4); it is not done here.
