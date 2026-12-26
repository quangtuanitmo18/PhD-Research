# Paper 1 addendum A-2, revision 3: the raw state-dependent service intensity of the 7B model moves to manuscript 1a (2026-12-25)

- **Status: SIGNED by the researcher for §1, §2, §4 on 2026-12-25 02:06 MSK (see §5); §3 item 2 awaits the supervisor; not committed to the repository.** Originally drafted as «DRAFT, NOT SIGNED». Written by the reviewer at the researcher's request (chat, 2026-12-25, 01:46 and
  02:01 MSK: «tôi vẫn muốn thêm muy vào bài xong giải thích tính muy như nào», «có kí»). Those two messages are a
  request to draft, not a signature. It is signed only by the researcher's own words in chat naming this file
  (P1 §6 signing rule).
- **Form:** a list of changes to revision 2
  (`2026-12-21-paper1-three-paper-split-addendum.md`, §1–§5 signed 2026-12-23 01:59 MSK; file sha256 today
  `a0045dc2326e621f744907c7f2651d03747cd4c23bc1ca4aa180c77f2b5e5ac3`). The signed file is not edited. Everything in
  revision 2 that is not listed in §2 below stays in force.
- **Category: presentation.** It changes no estimator, split, threshold, tolerance, gate, seed, run table or verdict
  rule. It changes only *where* one pre-registered DEV quantity is first published.
- **Timing rule kept from revision 2:** this revision must be signed **before the single FINAL opening**
  (`evaluate`, P1 §10 R30). State seen by the reviewer on 2026-12-25 02:01 MSK: `current-campaign` =
  `nvidia-campaign-v4-final`; the spool pull log has entries up to 2026-12-24T22:11Z; the `receipts/` folder has no
  file for an `evaluate` step. The operator (Claude Code) confirmed the same night that `evaluate` has not run and is held until signature (§5).
- **Sources read for this draft:** revision 2 in full; DR-2 R2.1–R2.9 (`Claude outputs/paper1-2026-11-14/08_signed_records/2026-11-14-paper1-dr2-model-set.md`,
  lines 55–98); A-1 item «Рис. 2»; `HANDOVER.md` of the main rental (line "R13 fit-dev main7b mu_hat COMPLETE");
  the **field names only** of `paper1-results/main-rental-2026-12/results/fit-dev-main7b/dev-fit.json`
  (`mu_hat.estimate.levels[]` has `c, completions, time_s, raw, rel_se, min_completions, passes_precision, isotonic,
  interpolated, used`; `provenance.train_run_ids` has 20 runs). **No value of μ̂ was read.** No FINAL file was opened.
  No code was run.

## 1. What moves, and what does not

**Moves to 1a (first published there):** for the 7B model only, the sixteen raw values μ̂(c) = D_c / τ_c,
c = 1, …, 16, with their counts D_c, their times τ_c and the relative standard error 1/√D_c, exactly as the signed
analysis chain wrote them at step R13.

**Stays in 1A (not printed in 1a):** the isotonic (PAVA) estimate (R2.8); the verdict of the precision gate (R2.6)
and the interpolation of failed levels (R2.9); the capacity-consistency check of μ̂(16) against λ̂_cap (R2.7); the
L1-const line c · μ̂(K)/K; λ̂_cap presented as a model parameter; G and E[S₀]; the L0 line; μ̂(c) of the 3B model;
every prediction and verdict of L0, L1-const, L1, M3. Items 2–5 of list B of revision 2 are unchanged.

## 2. Changes to the text of revision 2

**2.1 — §1 rule 9, last-but-one sentence.** «No figure or table is printed in two manuscripts.» gains: «Exception
(revision 3): the raw 7B values μ̂(c) are printed in 1a (Рис. 7) and appear again in 1A Рис. 2 as reference marks under
rule 2, next to the items that 1A publishes first (isotonic estimate, L1-const line, G, 3B).»

**2.2 — §2, row «A-1 Рис. 2a μ̂(c), L1-const line, G».** Column 1A becomes: «**1A Рис. 2**: isotonic estimate,
L1-const line, G, L0 line, 3B; the raw 7B points as a cited reference value (first published in 1a)». Column 1a
becomes: «**here** (Рис. 7): raw μ̂(c), 7B only».

**2.3 — §2, row «RQ1 part 1: μ(c) stably calibrated».** Unchanged: the answer to RQ1 (gate verdicts R2.6, R2.7,
R2.9) is reported in 1A. 1a states no verdict on the calibration.

**2.4 — §2, revision-2 row «Time per generated token …», column 1A.** «1A prints μ̂(c) in requests per second
(Рис. 2)» becomes «1A prints the calibrated μ̂(c) (Рис. 2); the raw 7B values are first published in 1a (Рис. 7)».

**2.5 — §3.1, list A gains item 10:**

> 10. The raw state-dependent service intensity of the 7B model: μ̂(c) = D_c / τ_c for c = 1, …, 16, with D_c, τ_c
>     and 1/√D_c, and the formula with the definitions of D_c and τ_c (DR-2 R2.4, R2.5). One figure (Рис. 7); the
>     sixteen rows may also be given as a table if the page limit allows. Presented as a quantity computed from the
>     records of the stand, not as a parameter of a model.

**2.6 — §3.1, list B item 1 is replaced by:**

> 1. The isotonic (PAVA) estimate of μ(c); the verdicts of the precision gate and of the capacity-consistency check;
>    interpolated levels; μ̂(c) of the 3B model; the L1-const line; λ̂_cap presented as a model parameter.

**2.7 — §3.1, table of display items.** New row: «Рис. 7 | Raw μ̂(c) against c, 7B, with ±1.96/√D_c bars | 20 DEV
TRAIN runs of 7B (closed loop and open loop), values from `dev-fit.json` | exists (step R13), not yet read by the
reviewer». In the row of Рис. 6 the note «no μ̂(c), no G» becomes «no G; μ̂(c) is Рис. 7».

**2.8 — Data rule for Рис. 7 (new, binding once signed).**

- The values are **copied** from `results/fit-dev-main7b/dev-fit.json` (`dev_fit_sha256`
  `a4b090727f9a20c608117d8fd590aff6e4f0512de7a56f241225253664e318ef`), fields `c`, `completions`, `time_s`, `raw`,
  `rel_se` of `mu_hat.estimate.levels`. 1a does not use another window, another set of runs or another formula, so
  that 1a and 1A cannot show two different curves.
- The set of runs is the one in `provenance.train_run_ids` of that file: 20 runs, seeds 11 and 29 (10 each), 12 of
  CL-MIX1 and 8 of OPEN-DEV, as DR-2 R2.5 says (run ids read by the reviewer on 2026-12-25 02:06 MSK; confirmed by the
  operator the same night). The first draft of this bullet named seeds 47, 61, 79: that was the reviewer's misreading
  of another part of the file (the SELECTION runs); no record changed the seeds.
- The independent checker of 1a recomputes D_c and τ_c from the event logs of those 20 runs by R2.1–R2.5 and must
  reproduce the copied values; a mismatch stops the work and is reported, it is not resolved inside 1a.
- If the file marks a level as failing the precision gate, 1a still prints its raw value with its D_c; it does not
  print the verdict or the interpolated value.
- `dev-fit.json` is read for 1a **only after this revision is signed**, and only the `mu_hat` and `provenance` parts.

**2.8a — Fallback if the page limit forces a cut (binding once signed).** The length limit of the journal is not
settled: the journal's requirements page (stored copy) says "must not exceed 20 pages", `RULES_PRIBOROSTROENIE.md`
line 18 says 10–15 pages, and it is not known whether the sheets of tables and figures count. If 1a is submitted
**without** Рис. 7 and without the sixteen values, changes 2.1–2.10 lapse and revision 2 applies again unchanged:
the raw 7B values are then first published in 1A. The choice is made once, when 1a is submitted, and is written into
`CONTEXT.md`; it does not depend on any FINAL result.

**2.9 — §3.2, row «Рис. 2» of 1A.** Content becomes: «isotonic μ̂(c) against c for 7B and 3B with intervals; raw 7B
points marked "measured values of [1a]"; "no batching" line μ̂(1); L1-const line; G on the panel; L0 line». The
paragraph «Formulas shown» keeps μ̂(c) = D_c / τ_c with the precision gate and the isotonic step; the formula itself is
cited to 1a where 1a can be cited.

**2.10 — §4 item 2.** «1A is self-contained … and does not wait for 1a. It cites 1a only if 1a is accepted when 1A
is submitted.» gains: «Exception (revision 3): for the raw 7B values of μ̂(c), 1A names 1a as their first publication
in every case — with the full citation if 1a is accepted, otherwise as a submitted manuscript of the same study
(rule 6). 1A still does not wait for 1a.»

## 3. Consequences the researcher accepts by signing

1. 1A no longer publishes the raw 7B curve first. Its Рис. 2 stays, with the raw points marked as cited.
2. The novelty sentence of 1A in §6 of revision 2 («calibration of the state-dependent service intensity μ(c) from
   the scheduler trajectory …») no longer fits as written. **[SUPERVISOR]** Proposed for discussion, not signed here:
   1a — «… and gives, from the same records, the raw state-dependent service intensity of the server»; 1A — «the
   calibrated model input (pooling rule, precision gate, isotonic step) and the pre-registered held-out validation of
   L1-const and L1 …». §6 and §7 of revision 2 still await the supervisor.
3. 1a grows by one figure and about half a page of text. The journal layout of v0.10 is 25 pages against a limit
   recorded as 20.
4. μ̂(c) of 7B becomes public before FINAL is evaluated. This does not touch the FINAL-only, frozen-on-DEV rule: the
   values are DEV values already frozen by step R13.

## 4. What this revision does not change

No estimator, split, threshold, tolerance, gate, seed, run table, source digest, hash or signed cap. Rules 1–8 of §1.
Lists A (items 1–9) and B (items 2–5). The data boundary of 1a (DEV and DEV-3B only; FINAL not read). §5 (scenario C).

## 5. Sign-off

| Role | Name | Date | Words used |
|---|---|---|---|
| Reviewer (author of the draft) | | 2026-12-25, 02:01 MSK | draft; sources as listed in the header |
| Operator confirmation that `evaluate` has not run | Claude Code | 2026-12-25, about 02:04 MSK (relayed by the researcher in chat) | FINAL still collecting (7B 26/46 runs at 01:15, 3B 0/12); no `evaluate` output exists; `evaluate` is held until this revision is signed. The operator had not read this file. |
| Researcher — §1, §2, §4 of this revision | Nguyen Quang Tuan (quangtuanitmo18) | 2026-12-25, 02:06 MSK (chat) | «Tôi ký bản sửa 3 của phụ lục A-2, file `2026-12-25-paper1-three-paper-split-addendum-rev3.md`, mục 1, 2 và 4.» Text signed: sha256 `b6b71ebcf9e4b84bd55aaaf95a59aa4e91d146f4991da58845f69eab99f09616` (file before this row and the status line were filled; file time 02:05:27 MSK). Note: §2.8a and the corrected seed bullet of §2.8 were added at 02:05, about one minute before the signature; the researcher was told at once and may withdraw §2.8a by saying so. |
| Supervisor agreement — §3 item 2 (novelty wording) | Prof. V. A. Bogatyrev | | |
