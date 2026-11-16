# Paper 1 addendum A-1 to the headline display items: tables and figures of the 12-page paper (2026-11-14)

**Status: SIGNED by the researcher (quangtuanitmo18) in chat on 2026-11-14 ("kí đi"), with the choices of the signature sheet `paper1_chot_truoc_khi_thue_may.md` §A, before any pilot v4 run. Contains no data.** Amends the signed record
`docs/decisions/2026-11-13-paper1-headline-display-items.md` (§2, §3, §7 A2 "cost accepted",
§7 A3) so that what the paper shows is fixed before any v4 data exist.

- Category: presentation. It changes no estimator, split, threshold or campaign cell by itself;
  the model set, cells and inference it displays are fixed by DR-1 to DR-5. It is nevertheless
  signed before pilot v4 (D-I1), because the choice of displayed quantities must not depend on
  results.
- Authority: plan v2.1 §9 and §10.1; decision document D-H1–D-H6, D-F5.
- Depends on: DR-1 (RQ labels, H1–H4, scenarios A/B/C), DR-2 (model names), DR-4 (cells), DR-5
  (interval, verdicts, d₀).
- Unchanged from the signed record: FINAL runs only, model frozen on DEV; a column is never dropped
  (a model that cannot be evaluated prints "not evaluated" with the failing gate); no tail or deadline
  statement about the M/G/1 reference (A3); the primary deadline is the 0.90 quantile of
  DEADLINE-CAL (A2); p95 is never promoted to replace p99 after the fact (§4 item 2).

## 1. Main-text items (in order of appearance)

| # | Content | Section | Answers |
|---|---|---|---|
| **Рис. 1** | System diagram: arrival flow λ → FCFS queue → K service positions sharing one GPU → departure; on a time axis t_arr, t_adm, t_fin and W, S, T. | Модель системы | measurement definitions |
| **Табл. 1** | Mapping LLM ↔ СМО (заявка, K, μ(c), N/M, prefill, d ↔ t₀). | Модель системы | reader without an LLM background |
| **Табл. 2** | Reduced experiment design: stage, role, model, runs/seeds, split (no hashes). | Методика | reproducibility |
| **Рис. 2** | (a) μ̂(c) against c for 7B and 3B, with the "no batching" line μ̂(1) and the L1-const line c · μ̂(K)/K; G printed on the panel. (b) E[S] against C_adm (RQ1). One line for the M/G/1 reference (L0) where it has a stationary solution. | Результаты 1 | RQ1; basis of L1 |
| **Рис. 3** (main figure) | P(T ≤ d) against λ (secondary axis ρ_nom) for 2–3 values of d: Q2 points with 95 % per-run intervals; L1 and L1-const stationary curves; finite-window predictions of L1, L1-const and M3-online as markers at the six loads. FINAL-only loads (0.20, 0.60, 0.85) use a different marker. | Результаты 2 | RQ2, H1, H4 |
| **Табл. 3** (Table R) | 6 loads × {L1-const, L1, M3-online}: error of p99(T) and of P(T ≤ d₀) with 95 % per-run intervals, and the verdict formed from all four quantities. | Результаты 2 | RQ2 (the test table) |
| **Рис. 4** | Relative error of mean, p95, p99 of T against load; three models; interval bands; tolerance lines 10 %, 15 %, 20 %. | Результаты 2 | RQ2, H1 |
| **Рис. 5** | (a) CRPS of S: B0 / online / oracle on FINAL admission records. (b) Error of p99(T), M3-online versus M3-oracle, against load. | Результаты 3 | RQ3, H2 |
| **Рис. 6** | CDF of T at ρ_nom = 0.92: Q2 versus L1, M3-online, M3-oracle (descriptive). | Результаты 3 | illustration of the tail (H1, H2) |
| **Табл. 4** | External validation on 3B: 2 loads (0.40, 0.85) × {L1, M3-online}, recalibrated and zero-shot; verdicts. | Результаты 4 | RQ4 |

## 2. Rules for each item

- **Табл. 3 (replaces Table R of §2.1).** Rows: MIX1 at ρ_nom 0.20, 0.40, 0.60, 0.75, 0.85, 0.92 (the
  two MIX2 rows are removed, DR-1). Column groups: L1-const, L1, M3-online (the Q0 group is removed;
  Q1-serial is not shown). Entries per (row, group): (a) relative error of p99(T); (b) absolute
  error of P(T ≤ d₀); (c) verdict `PASS` / `FAIL` / `INCONCLUSIVE` using all four quantities (DR-5).
  Intervals under the point values in a smaller font if the page requires it. If ln ρ_nom is
  selected for M3 (DR-2 R4.4), the 0.20 row carries the note "outside the DEV load range (clamped)" (DR-2 R4.4).
- **Рис. 3.** The values of d are the grid values defined as the 0.50, 0.90 and 0.95 quantiles of
  DEADLINE-CAL (2 × q₀.₉₅ omitted because the curves are near 1). **[SIGNED 2026-11-14]**. The
  stationary curves are drawn for presentation; verdicts come from the finite-window predictions,
  which are drawn as markers so that the reader sees the difference (DR-2 §2.3).
- **Рис. 4 (replaces Figure R1 of §2.2).** Three models (L1-const, L1, M3-online); the M/G/1
  reference does not appear (it is in Рис. 2 and one paragraph). DEV loads (0.40, 0.75, 0.92) and
  FINAL-only loads use different markers.
- **Рис. 5 (replaces Figure R2 of §2.3).** Panel (b) uses M3 if it is qualified by WP5; otherwise the
  panel prints "not evaluated" with the gate. The reading rule of §2.3 is kept: the online–oracle
  difference is attributed to output-length uncertainty; the oracle's own error to the kernel and
  the abstraction together.
- **Рис. 6.** CDFs pooled over the six FINAL runs at 0.92, labelled descriptive.
- **Табл. 4 (replaces the RQ4a paragraph of §2.4).** Recalibrated is the primary 3B result;
  zero-shot is reported next to it.
- **Removed from the main text:** the periodic-arrival sentence (E4 removed, DR-1); the MIX2 markers;
  the Q0 group of Table R.

## 3. Reproducibility package only

PIT plots, residual plots, H3 details, Wasserstein and KS distances, all measurement checks (DR-4 §4),
hashes, gate states, the full deadline grid, E[W] and E[S] separately for every model and cell, the
bootstrap sensitivity results (DR-5 §5), per-run errors of every cell.

## 4. Presentation rules (НТВ ИТМО)

- Every figure has full axes with units; intervals are labelled "95 %, по прогонам".
- Captions and table titles are bilingual (Russian + English), self-contained, following the
  journal template; in-text references "(рис. 1)", "(табл. 1)".
- Decimal comma; 2–3 significant digits.
- Raster 300 dpi with source files; colour only where greyscale loses information (to be checked
  against the journal's colour rule at submission).
- No code-style identifiers, status codes, hashes or file paths in the body.
- **8-page fallback** (if the editor does not allow 12 pages): Рис. 1, Рис. 6 and Табл. 4 move to the
  package; Табл. 4 becomes one paragraph with the 3B verdicts.

## 5. Conclusion sentences

§3 of the signed record is replaced by scenarios A, B, C of DR-1 §5.

## 6. What this addendum does not change

- No estimator, split, threshold, cell or source digest.
- The FINAL-only, frozen-on-DEV rule; "a column is never dropped"; the M/G/1 "mean only" rule.
- No code, manuscript or release is edited by this addendum; the manuscript is rewritten in P5.

## 7. Verification performed for this draft

Read only: the signed headline record (all sections, including §7 A1–A4). No code was run.

## 8. Sign-off

| Role | Name | Date | Signature / words used |
|---|---|---|---|
| Researcher — §1–§5 | Thanh (quangtuanitmo18) | | |
| Researcher — d values of Рис. 3 | Thanh (quangtuanitmo18) | | |
| Supervisor agreement — 12-page structure | Prof. V.A. Bogatyrev | | |
| Committed after signing (branch, commit) | | | |

## Sign-off (2026-11-14)

- Signed by the researcher (quangtuanitmo18) in chat on 2026-11-14 ("1 kí đi"), before any pilot v4 or campaign v4 run; no v4 data exist.
- Choices made at signature: Рис. 3 deadline grid = 0.50, 0.90, 0.95 quantiles of DEADLINE-CAL; 0.20 row note follows the DR-2 R4.4 clamp.
- **Supervisor.** Prof. V.A. Bogatyrev replied to the memo of 2026-11-14 (question, hypotheses H1–H4, model set, novelty statement, optional non-Poisson descriptive series): «да, я поддерживаю направление для статьи, жду статью». Items marked [SUPERVISOR] are covered by that reply at the level of direction; changes made after the memo (E6 adopted, R4.12, campaign 109 runs / ≤ 278 000) are reported to him in the next update and do not need re-signature unless he objects.
- **Supersedes.** Where this record conflicts with a record listed in its *Amends* line, this record prevails from 2026-11-14; the amended records are not edited (their signed text and digests stay as committed).
- To be committed verbatim to `docs/decisions/` (same file name); the SHA-256 of this file is listed in `2026-11-14-paper1-v4-signature-record.md`.
