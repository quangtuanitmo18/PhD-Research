# Paper 1 addendum A-2: split of the Paper 1 material into three manuscripts (1a, 1A, 1B) and the display items of each (2026-12-21; revision 2 of 2026-12-23)

- **Status: revision 2, SIGNED by the researcher for §1–§5 on 2026-12-23 (see §9); §6 and §7 await the supervisor; not yet committed to the repository.** Written by the reviewer at the researcher's request (chat, 2026-12-21);
  revised 2026-12-23 at the researcher's request: §3.1 (data of manuscript 1a) and §4 item 1 are rewritten, §2 gains two
  rows, the rest is unchanged from the draft of 2026-12-21. Revision 1 was never signed and never committed. It is signed only
  by the researcher's own words in chat naming this document (P1 §6 signing rule). **It must be signed before the single
  FINAL opening (`evaluate`, P1 §10 R30)**, so that what each manuscript shows does not depend on FINAL results. Contains
  no FINAL data and **no DEV measurement data**: when revision 2 was written the reviewer had read, of the main campaign,
  only the DEV qualification report (A/B/C blocks), the host-screen JSON, `HANDOVER.md` and the names of the run
  directories under `copies/`. FINAL `qualify` was running; no FINAL file has been opened.
- **Category: presentation** (as A-1). It changes no estimator, split, threshold, seed, run table, gate, tolerance or
  verdict rule. It changes only *where* each pre-registered item is published. §6 (novelty wording) and §7 (journals) are
  marked **[SUPERVISOR]** and take effect only with Prof. V. A. Bogatyrev's agreement.
- **Amends:** A-1 `docs/decisions/2026-11-14-paper1-a1-headline-display-items-addendum.md` (§1 item list, §2 rules, §4
  presentation rules, §5); DR-1 `docs/decisions/2026-11-14-paper1-dr1-scope-questions-hypotheses.md` §5 (conclusion
  scenarios) and §6 (novelty statement); the working note `Claude outputs/paper1a-2026-12-14/paper1a_phuong_an_chot_2026-12-14.md`
  §2 and §6 (order of submission). The signed files are not edited.
- **Sources read for this draft (2026-12-21):** A-1 in full; DR-1 §2, §3, §5, §6; DR-5 R5.8; DR-2 R2.5–R2.7, R5.1–R5.2;
  DR-4 §1; the 2026-12-14 Paper 1a note in full; `templates/README.md` and the three `RULES_*.md` files (journal rules as
  checked by the researcher's assistant on 2026-12-20; **not re-checked against the journal sites by the reviewer**);
  the 12-block addendum; the A3 record; P1 at `d07a169`. No code was run.
- **Additional sources for revision 2 (2026-12-23):** `~/paper1-results/main-rental-2026-12/HANDOVER.md` (DEV 44/44 and
  DEV-3B 20/20 COMPLETE, exported, COPY_VERIFIED; FINAL qualify running since 2026-12-22T21:15:52Z); the run-directory
  names of `copies/nvidia-campaign-v4-dev` and `copies/nvidia-campaign-v4-dev-3b`; the journal page
  `pribor.ifmo.ru/en/stat/18/Requirements_for_Papers.htm` (stored copy, read 2026-12-21); the working file
  `Claude outputs/paper1a-2026-12-21/CONTEXT.md`.

## 0. Names (to avoid a clash with DR-1)

| Name here | Content | Old name |
|---|---|---|
| **1a** | measurement stand and method (стенд и методика) | "Paper 1a" of 2026-12-14 |
| **1A** | Markov models L0, L1-const, L1 and their held-out validation | part of "Paper 1" / DR-1 "Paper A" |
| **1B** | request-level stochastic model M3 (online / oracle) and its held-out validation | part of "Paper 1" / DR-1 "Paper A" |
| **follow-up dynamic model** | dynamic processor sharing after admission, KV-cache regime | DR-1 §4.3 **"Paper B"** (unchanged; it is **not** 1B) |

## 1. Rules of the split (binding once signed)

1. **One analysis, one opening.** FINAL is evaluated once by the frozen chain (analysis code hash `178c6d01…`). No
   manuscript triggers a second evaluation or a different estimator.
2. **Each confirmatory result is first published in exactly one manuscript** (table of §2). Another manuscript may repeat
   it only as a cited reference value, marked as such in the caption, never as its own result.
3. **No selective reporting.** Each manuscript reports every hypothesis and research question assigned to it, rejected,
   undecided or not. Every `INCONCLUSIVE` verdict is printed as it came (DR-1 §5 "in every scenario").
4. **The complete evaluation output is public with the first model paper.** The reproducibility package cited by 1A
   (one DOI, A-1 §3) contains the verdicts of **all** models, including every M3 cell, H2, H3 and RQ3, whether or not 1B
   is ever submitted.
5. **"A column is never dropped" (headline record) is kept across the set:** 1A states in one sentence that the
   request-level model M3 was evaluated in the same pre-registered study and is reported separately (with the citation
   if 1B is accepted, otherwise naming the package); if M3 is not qualified it prints "not evaluated" with the failing
   WP5 gate (§5).
6. **Every manuscript states** that it belongs to one pre-registered study with one FINAL data set, and names the other
   manuscripts of the set that exist at submission.
7. **Measured FINAL quantities** (Q2 points of T, measured CDFs) are first published in 1A. 1B shows them only as
   reference marks with the citation.
8. Items not listed in §2–§3 follow the model they concern; measurement-only items go to 1a or to the package.
9. **(revision 2) One data set, two levels.** Manuscript 1a may use the DEV and DEV-3B measurement runs, but only for
   quantities at the level of the measuring instrument (§3.1 list A). The quantities of §3.1 list B are computed from the
   same runs and are first published in 1A or 1B. No figure or table is printed in two manuscripts. 1a opens no FINAL
   file of any kind except the FINAL qualification report (A/B/C blocks, CAP-QUAL, host screen), which is not
   measurement data.

## 2. Allocation of hypotheses, research questions and A-1 items

| Item (signed source) | 1A | 1B | 1a |
|---|---|---|---|
| **H1, H1b** (DR-1 §3) | **reported here** | cited | — |
| **H4** | **reported here** | — | — |
| **H2** | — | **reported here** (needs WP5 frozen) | — |
| **H3** (DR-1 §3; H3 amendment 2026-12-07) | — | **reported here** | — |
| **RQ1** part 1: μ(c) stably calibrated | **here** | cited | — |
| **RQ1** part 2: conditional law of S given (L, N, C_adm, Q_adm); held-out CRPS | — | **here** | — |
| **RQ2** adequacy range, per model | L1-const, L1 | M3-online (M3-oracle as diagnostic) | — |
| **RQ3** online − oracle decomposition | — | **here** | — |
| **RQ4** 3B external validation, per model | L1 rows | M3 rows | — |
| **G** = λ̂_cap · E[S₀] with interval (DR-2 R5.2) | **here** (Рис. 2a) | cited (it is the WP5 κ) | **not printed** |
| **L0** (M/G/1 reference, mean only) | **here**, one line in Рис. 2a and one paragraph | — | — |
| **λ_max(d₀, P\*)**, P\* = 0.80 and 0.90 (DR-5 R5.8) | for L1 / L1-const, only where P(T ≤ d₀) is `PASS` | for M3-online, same condition | — |
| **E6** burst series (descriptive, DR-4 R4.9b) | one descriptive paragraph, L-models | one descriptive sentence, M3 | — |
| **S7** capacity-sensitivity labels of the 0.85 / 0.92 cells | with its Table 3 columns | with its Table 3 columns | — |
| A-1 **Рис. 1** system diagram | **1A Рис. 1** | cited; 1B has its own two-stage model diagram | — |
| A-1 **Табл. 1** LLM ↔ СМО mapping | **1A Табл. 1** | cited | — |
| A-1 **Табл. 2** reduced design | 1A Табл. 2 (stages feeding μ̂(c), FINAL) | 1B Табл. 1 (TRAIN / SELECTION / FINAL roles for M3); design facts, not results | — |
| A-1 **Рис. 2a** μ̂(c), L1-const line, G | **1A Рис. 2** | cited | — |
| A-1 **Рис. 2b** E[S] against C_adm | — | **1B** | — |
| A-1 **Рис. 3** P(T ≤ d) against λ | **1A Рис. 3**: Q2 points, L1 and L1-const curves and finite-window markers | 1B version: M3-online and M3-oracle markers; Q2 points and the L1 marker as cited reference | — |
| A-1 **Табл. 3** (the test table) | **1A Табл. 3**: columns L1-const, L1 | **1B Табл. 2**: columns M3-online, M3-oracle; L1 column repeated as cited reference | — |
| A-1 **Рис. 4** relative error of mean, p95, p99 | **1A Рис. 4**: L1-const, L1 | 1B: M3-online, M3-oracle | — |
| A-1 **Рис. 5** (a) CRPS, (b) online vs oracle | — | **1B** | — |
| A-1 **Рис. 6** CDF of T at 0.92 | — (8–12 pages; not shown) | **1B** (Q2 as cited reference; L1 curve cited) | — |
| A-1 **Табл. 4** 3B validation | 1A Табл. 4: L1 rows (may become one paragraph) | 1B Табл. 3: M3 rows, recalibrated and zero-shot | — |
| A-1 §3 package-only items | package | **moved into 1B main text (decided here, before FINAL):** per-family CRPS table of the six kernels (SELECTION and FINAL) and one PIT panel. The rest stays in the package | — |
| Overhead gate A/B/C, CAP-QUAL, drain, clock budget, host screen | one paragraph, cites 1a if accepted | one sentence | **here** |
| **(revision 2)** Time per generated token and time from admission to first token against the number of running requests (ms per token, ms) | not printed; 1A prints μ̂(c) in requests per second (Рис. 2) | not printed; 1B prints E[S] against C_adm (A-1 Рис. 2b) | **here** (Рис. 6), DEV and DEV-3B |
| **(revision 2)** Client-side versus server-side intervals (Δ₁, Δ₂), FCFS check, schedule adherence, one fragment of m(t), r(t), decomposition of client time to first token | cited | cited | **here**, DEV and DEV-3B |

## 3. Display items of each manuscript, with the journal's format rule

Journal rules below are those recorded in `templates/RULES_*.md` (checked 2026-12-20 by the researcher's assistant); they
are re-read on the journal site before submission.

### 3.1 Manuscript 1a — journal to be fixed with the supervisor (drafted to the rules of «Известия вузов. Приборостроение»)

Format as drafted: `.docx`; Times New Roman 14 pt, 1.5 spacing, margins 25 / 25 / 20 / 10 mm; abstract 150–250 words, one
unstructured paragraph, Russian and English; headings not numbered, run-in bold; captions in Russian only; references
ГОСТ Р 7.0.5 with DOI, plus `REFERENCES` and author data blocks. **Length:** the journal page read on 2026-12-21 says
"must not exceed 20 pages" and "figures and tables are to be inserted after the list of references"; `RULES_PRIBOROSTROENIE.md`
says 10–15 pages. The stricter reading is checked with the supervisor before submission.

**Data boundary (binding once signed; replaces the boundary of the 2026-12-21 draft).**

- 1a is written on **one measurement session**: the main campaign, DEV (44 runs, model 7B) and DEV-3B (20 runs, model 3B),
  with the 12-block qualification of that campaign. Every DEV and DEV-3B run may be used, whatever its role in the
  analysis plan (TRAIN, SELECTION, DEADLINE-CAL, E1, closed loop, open loop).
- **FINAL is not read for 1a.** The only FINAL file 1a may use is the FINAL qualification report (A/B/C blocks, CAP-QUAL,
  host screen), and only if it is needed for a repeatability statement.
- Pilot 2 and rental 1 are no longer a data source of 1a. They may be mentioned in one sentence as earlier trial runs.
  The draft `paper1a_draft_v04_ru.md` (numbers from pilot 2) is superseded by a version computed from DEV.
- The DEV runs are read for 1a **only after this revision is signed**.

**List A — may be printed in 1a (instrument level):**

1. Overhead test A/B/C, 12 blocks: ratios C/B and B/A with their bounds, the between-block spread, the host-screen flag.
2. The two repeated saturation-throughput measurements of stage I at 16 clients (CAP-QUAL) and their relative difference,
   as a stability check of the stand; the value is used to state how the load fraction ρ was set.
3. Journal checks: counts of events and requests, continuity of event numbers, maximum number of running requests,
   absence of preemption, drained start, reconstructed trajectory, unresolved requests, schedule adherence (send delay).
4. Order of service (FCFS check) and waiting with a free place / with a full batch.
5. Intervals Δ₁ (client send to QUEUED) and Δ₂ (COMPLETED to client end), and the excess of client sojourn time over
   server sojourn time, by load and by number of running requests.
6. Decomposition of the client time to first token into Δ₁, waiting W and the time after admission, by prompt-length
   class and load.
7. One fragment of the reconstructed trajectories m(t) and r(t).
8. Time per generated token (ms per token) and time from admission to first token (ms) against the number of running
   requests at admission, open-loop and closed-loop, both models.
9. Share of requests that reached the 1024-token output cap; the auxiliary sampler check; hardware and software identity
   of the host.

**List B — not printed in 1a (first published in 1A or 1B):**

1. The calibrated state-dependent service intensity μ̂(1), …, μ̂(16) in any form (D_c / τ_c, raw or PAVA-smoothed), the
   L1-const line, λ̂_cap presented as a model parameter.
2. The moments of the isolated service time (E[S₀] and its second moment) and the batching gain G in any form.
3. E[S] or the distribution of S against C_adm, N or L as a model input (A-1 Рис. 2b); CRPS; any kernel.
4. Any prediction or verdict of L0, L1-const, L1, M3: mean, p95, p99 of T, P(T ≤ d), λ_max, adequacy range.
5. Measured quantiles or distribution functions of the sojourn time T by load presented as validation targets (the Q2
   points of A-1 belong to FINAL and to 1A). 1a may state a median of T only as context for the size of Δ₁ and Δ₂.

| # | Content | Data | Status of the numbers |
|---|---|---|---|
| Рис. 1 | Stand: load generator, event probe in the vLLM scheduler, data collection and control; stock vLLM server marked | — (diagram) | drawn |
| Рис. 2 | Time marks of one request at the client and in the server (Δ₁, W, S, Δ₂) | — (diagram) | drawn |
| Рис. 3 | Two-stage procedure (stage I: preflight, A/B/C, repeated capacity; stage II: warm-up and drain, event capture, trajectories, quality checks, checksums) | — (diagram) | drawn |
| Рис. 4 | Δ₁ by load and by number of running requests | DEV open-loop runs | **to recompute from DEV** |
| Рис. 5 | Fragment of m(t), r(t) at high load | one DEV open-loop run | to recompute |
| Рис. 6 | Time per token and time from admission to first token against the number of running requests, 7B and 3B, open loop with closed-loop marks | DEV and DEV-3B | to recompute; **no μ̂(c), no G** |
| Табл. 1 | Overhead test, 12 blocks | DEV `qualification-report.json` (and DEV-3B's for the 3B model if its own qualify is the relevant one) | **exists** for the DEV qualify: C/B upper bound at most 1.036; B/A intervals within 0.962–1.014 |
| Табл. 2 | Stand checks and components of the measurement error | DEV and DEV-3B | to recompute |
| Табл. 3 | Client time to first token and its components | DEV | to recompute |

The item «Рис. 7, probability of a false refusal against the number of blocks» and the optional table on repeatability
between rentals of the 2026-12-21 draft are **dropped** (researcher's decision of 2026-12-21: 1a reports the 12-block
test and does not discuss the 6-block design). The simulation evidence stays in the repository.

### 3.2 Manuscript 1A — «НТВ ИТМО» (8–12 pages, 12 pt, single spacing)

Format: `.docx` on the journal template `shablon_in_rus.docx` plus PDF and the author form; **structured abstract 250–400
words with the four bold headings (Введение. Метод. Основные результаты. Обсуждение.), no abbreviations in the abstract and
the conclusion**; headings not numbered; **every caption bilingual (Рис. / Fig., Таблица / Table)**; in-text "(рис. 1)",
never "см."; ≥ 15 references, ≥ 50 % Scopus / WoS, ГОСТ 7.0.5–2008 with DOI; web sites as footnotes; decimal comma; no
«т.к.», «т.н.»; full first name, patronymic and surname of the authors. A-1 §4 rules stay.

| # | Content (A-1 source) | Data | Numbers |
|---|---|---|---|
| Рис. 1 | System diagram λ → FCFS queue → K positions on one GPU; t_arr, t_adm, t_fin; W, S, T (A-1 Рис. 1) | — | — |
| Табл. 1 | LLM ↔ СМО mapping (A-1 Табл. 1) | — | — |
| Табл. 2 | Reduced design: stage, role, model, runs / seeds, split (A-1 Табл. 2), from the v4 configs in force | signed configs | exist (design facts) |
| Рис. 2 | μ̂(c) against c for 7B and 3B with intervals; "no batching" line μ̂(1); L1-const line c · μ̂(K)/K; G on the panel; L0 line (A-1 Рис. 2a) | DEV TRAIN: CL-MIX1 + OPEN-DEV pooled (DR-2 R2.5); raw and PAVA-smoothed marked | **main campaign; none yet** |
| Рис. 3 (main) | P(T ≤ d) against λ for d = q0.50, q0.90, q0.95 of DEADLINE-CAL: Q2 points with 95 % per-run intervals; L1 and L1-const stationary curves; finite-window markers at the six loads; FINAL-only loads with another marker (A-1 Рис. 3 without M3) | E3 FINAL | none yet |
| Табл. 3 | 6 loads × {L1-const, L1}: error of p99(T), error of P(T ≤ d₀), 95 % per-run intervals, verdict from all four quantities; S7 label at 0.85 / 0.92; H1, H1b, H4 status under the table | E3 FINAL | none yet |
| Рис. 4 | Relative error of mean, p95, p99 against load, L1-const and L1, bands, tolerance lines 10 / 15 / 20 % (A-1 Рис. 4) | E3 FINAL | none yet |
| Табл. 4 or paragraph | 3B: loads 0.40 and 0.85, L1 verdicts (A-1 Табл. 4, L1 rows) | E5 FINAL-3B | none yet |
| text | λ_max(d₀, P\*) for P\* = 0.80, 0.90 inside the `PASS` range only; E6 descriptive paragraph; the sentence of rule 1.5 | — | none yet |

**8-page fallback** (A-1 §4, adapted): Рис. 1 and Табл. 4 leave the main text; Табл. 4 becomes one sentence.

**Formulas shown:** stationary law and E[T] of M/M/1-LPS_K; μ̂(c) = D_c / τ_c with its precision gate and the isotonic
(PAVA) step; the Kolmogorov system for the tagged-request absorbing chain with the state-space truncation and its error
bound stated in one sentence (tail 10⁻⁸, arrivals behind 10⁻⁸, Poisson series 10⁻¹⁰; `analysis/main/queue_models.py`),
uniformization named as the numerical method; the statement that verdicts come from the finite-window simulation, the
stationary curves being for presentation and λ_max (DR-2 §2.3).

### 3.3 Manuscript 1B — «Информатика и автоматизация» (A5, 10 pt; about 4 000 words of main text; group precedents 36–37 A5 pages)

Format: `.docx` or PDF from LaTeX (template `khuon_paper1B_ia_spcras_ru.tex`); abstract 200–300 words between rules,
English block at the **end**; headings **numbered**, run-in; **captions in Russian only**; references > 20, > 50 % from the
last five years, > 40 % foreign, self-citation < 20 %, 8 pt; **a generative-AI declaration is filled at submission** (§7.3).

| # | Content (A-1 source) | Data | Numbers |
|---|---|---|---|
| Рис. 1 (new) | Two-stage model: length model (discrete hazard h_k(L), censoring at the cap M) → service kernel F_S(t \| L, N, C_adm, ρ) → K-slot simulation; online versus oracle branch | — (diagram) | — |
| Табл. 1 | Roles of the data for M3: TRAIN fit, SELECTION choice by CRPS, WP5 gates, FINAL scoring | signed configs | exist (design facts) |
| Рис. 2 | E[S] against C_adm (A-1 Рис. 2b) | DEV | none yet |
| Табл. (new in main text) | Six kernel families: CRPS on SELECTION and on FINAL admission records, mean-preservation ratio with interval, eligibility | SELECTION, FINAL | none yet |
| Рис. 3 | (a) CRPS of S: B0 / online / oracle on FINAL; (b) error of p99(T), online versus oracle, against load (A-1 Рис. 5); one PIT panel (from the package) | FINAL | none yet |
| Табл. 2 | 6 loads × {M3-online, M3-oracle}: errors, intervals, verdicts, S7 labels; L1 column as cited reference; H2, H3, RQ3 status under the table | E3 FINAL | none yet |
| Рис. 4 | P(T ≤ d) against λ: M3 markers; Q2 points and L1 marker as cited reference (A-1 Рис. 3, M3 part) | E3 FINAL | none yet |
| Рис. 5 | Relative error of mean, p95, p99 against load, M3-online and M3-oracle (A-1 Рис. 4, M3 part) | E3 FINAL | none yet |
| Рис. 6 | CDF of T at 0.92: measured (cited), L1 (cited), M3-online, M3-oracle; descriptive (A-1 Рис. 6) | E3 FINAL at 0.92 | none yet |
| Табл. 3 | 3B: M3 rows, recalibrated (primary) and zero-shot (A-1 Табл. 4, M3 rows) | E5 FINAL-3B | none yet |
| text | Gate properties from S11, stated as synthetic evidence: the mean-preservation gate passed M3 in 1 of 10 runs of a world where L1 is true; G5 failed in every world including the one where M3 is true; M3-online half-widths median 1.40 × the planned ones (A3 record, option (i)) | S11 evidence `687c502`, `947836b`, `efb6efa` | **exist** |

## 4. Order of writing and submission (researcher's choice at signature; [SUPERVISOR] for the journals)

1. **1a is written first.** Its text exists (draft v0.4 of 2026-12-21, on pilot-2 numbers); after this revision is signed
   its numbers, figures and tables are recomputed from DEV and DEV-3B. It does not depend on FINAL.
2. **1A is self-contained:** it carries a measurement paragraph of 1–1.5 pages and does not wait for 1a. It cites 1a only
   if 1a is accepted when 1A is submitted. 1a does not cite 1A or 1B (this replaces the "развитие [N]" sentence and the
   order "Paper 1 first" of the 2026-12-14 note).
3. **1B is written after 1A is submitted** and cites 1A for μ̂(c), G, the L1 baseline and the measured FINAL quantities.

## 5. If M3 is not qualified by WP5 (DR-1 scenario C)

1B is **not written** in the form of §3.3. 1A then carries the limitation paragraph of DR-1 scenario C (the failing WP5
gate is named; "a limitation of this study, not evidence against request-level modelling"), and the M3 material (length
model, kernels, gates, why qualification failed) stays in the package. Whether a separate methods note on the failed
qualification is written is decided with the supervisor after DEV. H2 and RQ3 are then "not tested"; H3 is reported in the
package.

If M3 **is** qualified, 1B is written whatever H2, H3 and RQ3 turn out to be (rule 1.3).

Conclusion scenarios of DR-1 §5, mapped: 1A states the load range where an L-model is `PASS` on all four quantities and
the errors outside it (scenario A), or the load at which failure starts (scenario B, its L-part); 1B states the same for M3
and the share of the tail error due to N (scenario B, RQ3 part).

## 6. Novelty statements, one per manuscript **[SUPERVISOR; replaces DR-1 §6 once agreed]**

None uses «впервые». None claims novelty for state-dependent service-rate queueing models in general, nor for the
response-time distribution of limited processor sharing queues (known results, e.g. the references already cited in the
report of 2026-12-18).

- **1a:** an in-scheduler measurement method for a continuous-batching inference server that records the synchronized
  running and waiting sets at every scheduling decision (reconstruction of c(t)), with a quantified error budget and a
  crossover test of instrument overhead. (Revision 2: the statement on the number of crossover blocks is removed,
  because 1a no longer discusses the 6-block design.)
- **1A:** calibration of the state-dependent service intensity μ(c) from the scheduler trajectory (birth–death maximum
  likelihood, closed-loop and open-loop runs pooled, precision gate, isotonic smoothing) and the **pre-registered,
  held-out validation** of the Markov models L1-const and L1 for quantile and P(T ≤ d) targets up to ρ_nom = 0.92, with
  the stated range of adequacy. The calibration-accuracy requirement at high load (sensitivity of the 0.92 errors to
  μ̂(16)) is reported only as the pre-registered S7 analysis gives it; the synthetic figures (correlation −0.76 to −0.79
  in the L1-true world) are quoted as synthetic.
- **1B:** a request-level conditional service-time model with a censored output-length model, selected by a proper score
  under pre-registered qualification gates, validated on the same held-out data, and the **oracle / online decomposition**
  of the tail error into the part due to output-length uncertainty and the part due to the abstraction.

Russian wording of each statement is fixed with the supervisor before the manuscript is submitted.

## 7. Open points for the supervisor (none blocks the signature of §1–§5)

1. **The split itself.** The report of 2026-12-18 described one manuscript with L0, L1-const, L1 and M3. The supervisor is
   told of the split into 1a, 1A, 1B and asked for agreement.
2. **Specialty code 2.2.15.** The 2026-12-14 note records, unverified, that «Приборостроение» and «Информатика и
   автоматизация» may not list 2.2.15 and that the precedent author defended under 2.3.2. Ask whether papers in these
   journals count for the 2.2.15 council; if not, which journal replaces which.
3. **Generative-AI declaration of «Информатика и автоматизация»** (as recorded in `RULES_INFORMATIKA_I_AVTOMATIZATSIYA.md`:
   generative AI allowed for language editing only, not for obtaining scientific conclusions). In this project AI tools
   wrote code, drafted records and reviewed the analysis. The declaration must be truthful; how to state it, and whether
   the journal still fits, is decided with the supervisor before 1B is drafted. The same question is checked for the
   other two journals.
4. **Time.** With 1a, 1A, 1B and the thesis roadmap of 2026-12-16 (2A, 2B, 3) there are six manuscripts.

## 8. What this addendum does not change

No estimator, split, threshold, tolerance, gate, seed, run table, source digest, hash or signed cap. The FINAL-only,
frozen-on-DEV rule. The M/G/1 "mean only" rule. The d values of A-1 (0.50, 0.90, 0.95 quantiles of DEADLINE-CAL). The
rule that only Table 3 and H1–H4 are tests (DR-1 §3). P1 and the rental.

## 9. Sign-off

| Role | Name | Date | Words used |
|---|---|---|---|
| Reviewer (author of the draft) | | 2026-12-21, rev. 2 2026-12-23 | draft; sources as listed in the header; «Приборостроение» requirements page read 2026-12-21 (stored copy); other journal rules not re-checked |
| Researcher — §1–§5 of revision 2 (split rules incl. rule 9, allocation, display items and data boundary of 1a, order, scenario C) | Nguyen Quang Tuan (quangtuanitmo18) | 2026-12-23, 01:59 MSK (chat) | «Tôi ký phụ lục `2026-12-21-paper1-three-paper-split-addendum.md` bản sửa lần 2 ngày 23/12/2026, mục 1 đến 5.» Text signed: sha256 `37476b31508a0483ca8a3ba6c27221e541ac547cb597b46a59f280f34b30f6e0` (file before this row was filled). |
| Supervisor agreement — §6 novelty wording, §7 items 1–3 | Prof. V. A. Bogatyrev | | |
| Committed after signing (branch `feature/paper1-v4-run-limits`, commit) | | | |
