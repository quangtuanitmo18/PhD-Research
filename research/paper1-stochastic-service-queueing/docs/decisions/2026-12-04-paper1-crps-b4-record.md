# Paper 1 decision record (SIGNED): a faster online CRPS routine, option b4 (2026-12-04)

- **Status:** **SIGNED** revision 2 with the four points of §8. Reviewer acceptance 2026-12-04; researcher's signature 2026-12-05 (§9). It was signed before the analysis code hash was frozen (no v4 analysis hash exists yet), so the adoption condition of the sample-size record §6D.4 holds. The signed text is this file at the commit that records the signature. Revision 2 adds the four pre-signature checks of the reviewer's closing ruling on the sample-size draft (§6D.12 item 6: v4 timing, shapes down to the fit bounds, the gamma large-y fix, fallback counts) and the 3B question (§4.8). **Category B:** it changes the numerical routine behind the online CRPS used for family selection (DEV → model freeze) and for FINAL scoring. The CRPS itself, its definition and its tolerance are unchanged.
- **Trigger:** reviewer ruling on the sample-size draft revision 3, item 4 (2026-12-04): "write a separate Category B record now, in parallel … b4 is adopted only if that record is signed before the analysis code hash is frozen (before S11). Otherwise the current routine stays and item 2c's fallback applies."
- **Amends:** `docs/decisions/2026-11-13-paper1-crps-runtime.md`, where b4 was marked "not now" (sign-off row "b2 / b4"). That record defined b4 narrowly ("a faster quadrature for lognormal mixtures, fixed Gauss–Legendre on the log scale"); this record covers all four families with a different rule (§2).
- **Order:** this draft → reviewer → the researcher's signature → code (in `analysis/main/`, guardrail 4) → tests → the analysis code hash frozen before S11.
- **Evidence:** `docs/evidence/sample-size-planning-2026-12-04/crps-b4/` (README.md: method, first benchmark; VALIDATION-R4.md and VALIDATION-R5.md: validation of §4). Synthetic rehearsal data only; no pilot row is scored and no FINAL row is read.

## 1. Why

- Under decision (e), the model freeze runs on the Mac after FINAL collection. Measured under the **v4 analysis contract** (§4.8; this replaces the v1-contract figures of 91 h and 31–209 h in sample-size draft §6 and §6A.7), the online CRPS family selection at M = 1 024 over the 10 000 SELECTION rows with the current routine `analysis/main/probability_scores.crps_mixture` (8 workers) takes:
  - **about 156 h for the 12 kernels that signed DR-2 R4.3 / R4.4 fix, on the 4 500 OPEN-DEV SELECTION rows that R4.4 point 1 fixes** (§8 points 1–2). This is the figure of record.
  - For reference only: 98 h (4 families, 10 000 rows), 346 h (12 kernels, 10 000 rows), 358 h (13 variants, 10 000 rows); §4.8.

  FINAL scoring of the winner and B0 over about 29 000 rows takes 35–237 h, depending on the winner.
- The WP5 G5 outcome needs that selection step. Under the ruling (draft §6D.2 c), the extra OPEN-DEV collection after an INCONCLUSIVE G5 is allowed only on the same pod, after FINAL and S6. So G5 must be known while FINAL is collected (about 70 h). With the current routine it is not, and H2 would be reported as not tested.
- b4 brings the selection step to **about 0.92 h** (12 kernels, 4 500 rows, single process), and FINAL scoring to 0.15–1.06 h. No row fell back to the current routine (§4.8). **With the current routine the freeze alone (about 156 h) is longer than DEV export plus FINAL collection plus S6 (about 70 h), so b4 is what makes H2 testable in practice.**

## 2. The routine

**What is computed:** CRPS(F, y) = ∫₀^y F(s)² ds + ∫_y^∞ (1 − F(s))² ds, for the online mixture F = Σ_N p_N F_N built by `online_mixture_components` (`analysis/main/service_model.py`), exactly as now.

**How:**
- The integral is taken in t = log s, on a fixed composite Gauss–Kronrod 7/15 grid, with a breakpoint at log y. Panel width is 0.5 × the base distribution's log-scale half-width.
- Every online mixture of the four families is a **scale mixture**: one shape, with the scale varying with N. So every component is the same base CDF shifted in log s.
  - At each node, only the components whose CDF is not yet 0 or 1 (truncation 1e-17) are evaluated.
  - The parts outside the support are added in closed form.
- Gamma uses a cubic-Hermite table of P(k, e^v), checked at every cell midpoint (largest error seen 3.5e-14).

**Error budget, per row** (reported as `error_estimate_s`, like the current routine):
- Σ over panels of |K15 − G7|;
- plus the current routine's tail bound;
- plus the truncation term and the gamma table term;
- **plus a round-off term of 16 · ulp(max(value, y, 1))**, as in the current routine. It was missing in the prototype; the reviewer requires it.

The selection cap is unchanged: `selection_abs_cap_s = 1e-8` (`analysis/main/probability_scores.py:145`). A row whose estimate exceeds the cap falls back to the current routine, which then applies its own cap rule. No row fell back in any validation run (2 020 rows, §4.8).

**Gamma large-y term (fixed in revision 2):** the table and truncation terms are scaled by e^B, and the tail term is doubled when y ≥ e^B. Values are bitwise unchanged on all earlier rows; every estimate stays ≤ 1e-8 up to y = 10⁶ s (§4.8).

**Dispatch rule (proposed):** b4 is used where it is covered (§3), and the current routine everywhere else. The routine actually used is recorded per row. The CRPS cache key of `crps_mixture_many` (`analysis/main/probability_scores.py:1181-1200`) must include the routine id, so that no cached current-routine value is mixed with b4 values or the reverse.

## 3. Paths b4 does not cover

Read in `analysis/main/probability_scores.py` and `service_model.py` (evidence `crps-b4/VALIDATION-R4.md`, item 4). Where v4 reaches `crps_mixture`:
- SELECTION online: `service_model.py:1738` (parallel) and `:1772` (serial), with `for_selection=True`;
- FINAL online: `evaluate.py:1263`, and through `score_service_observation` `:1532-1537`, `:1717-1722`, `:1737-1742`, with `for_selection=False`. There the current target is 1e-8 + 1e-7 · value (`probability_scores.py:907-909`), and b4's fixed 1e-8 is never looser.

| Path | b4 | Occurs in v4 online scoring | Under "b4 if covered, else current" |
|---|---|---|---|
| mixed-shape or mixed-kind mixture | raises `NotImplementedError` | **no**: the shape comes from `model.dispersion` only, never from N or ρ (`service_model.py:1236-1256`) | current (unreachable in v4) |
| σ = 0 (point masses) | not covered | no in v4 | current (closed form) |
| FIXED_LENGTH cells | one component only | **yes** (`configs/nvidia-campaign-v4-main.toml:95`, `:109`, `:123`, `:137`); the length pmf is a point mass at M, so the current routine scores it in closed form (`probability_scores.py:800-807`) | current (closed form, no quadrature) |
| oracle path (`length_model=None`) | not a mixture | yes; it never calls `crps_mixture` | unchanged |
| `*_rho`, `*_q`, `*_rho_q` families | **covered** (ρ and Q move only the location) | yes, as v4 candidates | b4 |
| empirical family | not covered | one component, closed form | current |
| small shapes | covered **down to the fit clamps**: gamma k = 0.25, weibull k = 0.6413 (tested, §4.8) | possible: the fit allows gamma k ≥ 0.25 and weibull k ≥ 0.6413 | b4, with the error-estimate fallback (never triggered) |
| very large y (gamma) | **fixed** in revision 2: terms scaled by e^B; bounded up to y = 10⁶ s | no: v4 service times are far below that | b4 |

So the rule "b4 if covered, else current" covers every v4 case. In practice b4 scores every multi-component online mixture, and the current routine keeps the one-component closed-form cases.

## 4. Validation

Evidence: `crps-b4/README.md` (first benchmark) and `crps-b4/VALIDATION-R4.md` (this record). Synthetic rows; M = 1 024. The main session re-ran parts of it, as marked.

**4.1 Against the current routine** (100 rows per family, v1 analysis contract): largest |b4 − current| = 3.5e-13 s (token_linear), 3.5e-13 s (lognormal), **3.7e-10 s (weibull)**, 5.6e-13 s (gamma). Speed-up single process: about 1 000×, 1 050×, 250× and 970×. *Main session:* b4 re-run on 12 rows per family was bit-identical; the current routine re-run on two rows gave the same differences.

**4.2 Against brute force, all four families** (15 rows each: the 10 largest |b4 − current| plus 5 random rows). Brute force = production CDFs, no windowing, fine grid.
- b4 is closer on 60 of 60 rows; the largest |b4 − brute| is 2.7e-15 s.
- The current routine is within its own error estimate for token_linear, lognormal and gamma (largest 3.5e-13, 3.5e-13, 5.6e-13 s).
- **It is outside its estimate for weibull on 15 of 15 rows** (3.7e-10 s).

**4.3 Against an exact value** (a two-component mixture of identical components, so the exact CRPS is the one-component closed form `crps_distribution`; it shares no code with b4 or with the brute force). Fitted shapes, and forced k ∈ {1.2, 2, 4}, 4 values of y each:

| Family, k | max \|current − exact\| | current estimate | max \|b4 − exact\| |
|---|---|---|---|
| weibull 8.3 (fitted) | 3.7e-9 | 1.1e-9 | 1.6e-17 |
| **weibull 1.2** | **2.1e-8, above the 1e-8 selection cap, no error raised** | 2.5e-9 | 9.4e-17 |
| weibull 2 / 4 | 2.7e-9 / 2.3e-9 | 1.1e-9 / 9.0e-10 | ≤ 4.5e-17 |
| gamma 72.2 (fitted) | 8.3e-11 | 8.8e-10 | 5.0e-16 |
| gamma 1.2 / 2 / 4 | 5.7e-11 / 2.2e-11 / 2.2e-10 | 2.5e-9 / 6.2e-10 / 8.0e-10 | ≤ 5.6e-16 |

*Main session:* re-ran this check (1.3 s). Its JSON output is identical to the stored one, and it shows +2.10 × 10⁻⁸ s at weibull k = 1.2 on all four y values, with estimates of about 2.5 × 10⁻⁹ s.

**4.4 Determinism.** b4, and b4 with the round-off term, give bit-identical values and estimates across two separate processes, a reversed-order pool of 4 workers, and the original benchmark (100 tasks).

**4.5 Round-off term.** With 16 · ulp(max(value, y, 1)) added, the error estimate bounds |b4 − brute| in 28 of 28 edge cases (y = 0, 1e-9, 1e-3, 2, 30, 1 000), against 22 of 28 before. Values are bitwise unchanged.

**4.6 Small shapes** (k = 1.2, 2, 4; 20 rows each; v4 contract; weibull and gamma):
- b4 takes 0.06–0.29 s per row (single process), against 21–156 s per row for the current routine (pool of 8).
- b4 is within 5.6e-15 s of brute force, and within its own estimate, on 120 of 120 rows.
- The current routine is outside its estimate on all 60 weibull rows (up to 6.2e-9 s at k = 1.2) and on the 20 gamma k = 1.2 rows (up to 6.4e-11 s).

**4.7 Still to do before adoption:** the tests of §7 (after signature). The v4 timing, the shapes below k = 1.2 and the gamma large-y fix are done in §4.8.

**4.8 Pre-signature checks (reviewer's closing ruling, §6D.12 item 6; evidence `crps-b4/VALIDATION-R5.md`)**

*The family list, from code, not inferred.*
- No v4 freeze entry point exists yet: the S10 wiring is item 17 of the sample-size draft §6D.11.
- `select_service_family_v4` takes `families` with **no default** (`analysis/main/service_model.py:1924-1931`). It scores only the families that pass mean preservation (`:1956`, `:1970-1974`).
- The only list fixed in code is the 4 families `token_linear`, `lognormal`, `gamma`, `weibull`: the default of the inner `select_service_family` (`:2042`), and the rehearsal (`analysis/rehearsal/pipeline.py:41`).
- The signed DR-2 R4.3 / R4.4 (`docs/decisions/2026-11-14-paper1-dr2-model-set.md:144-150`) widens the candidate set to {lognormal, gamma, Weibull} × [ln(1+Q_adm)] × [ln ρ_nom], which is 12 kernels. Whether token_linear is also a candidate is not stated in code.
- FINAL scores the winner and B0 = token_linear (`evaluate.py:1359`, `service_model.py:598`).
- **Ruled (§8 point 1):** the list is not a choice. Signed DR-2 R4.3 / R4.4 fixes it at the 12 kernels, and S10 implements exactly that. The three cases below are kept as measured.
- *Main session:* re-read `service_model.py:1924-1931`, `:2040-2044`, `pipeline.py:39-42` and DR-2 `:144-150`.

*(a) Timing under the v4 analysis contract* (`v4_contract()`, `service_model.py:1943`).
- Fitted shapes, all 13 variants, M = 1 024.
- The current routine was timed in a pool of 8, 16 rows per variant, for selection and for FINAL mode. b4 was timed single-process, 100 rows per variant.
- Largest |b4 − current|: ≤ 5.8e-13 s, except weibull variants at 3.7e-10 s (the §5 bias). Neither routine failed (b4 0 of 1 300, current 0 of 416).

| Freeze, 10 000 SELECTION rows (7B) | Current, 8 workers | b4, 1 process |
|---|---|---|
| 4 families (code) | 283.7 s per row → **98 h** | **0.57 h** |
| 12 DR-2 kernels | 997.6 s per row → **346 h** | **2.04 h** |
| 13 (12 + token_linear) | 1 029.8 s per row → **358 h** | **2.09 h** |

| FINAL, about 29 000 rows, winner + B0 | Current, 8 workers | b4, 1 process |
|---|---|---|
| token_linear | 35 h | 0.15 h |
| lognormal variants | 69–71 h | 0.31 h |
| weibull variants | 59–60 h | 0.59–0.60 h |
| gamma variants | 225–237 h | 1.02–1.06 h |

- The tables count 10 000 SELECTION rows: 20 SELECTION runs × 500 rows (b3) in the revision-2 design, from OPEN-DEV 9, CL-MIX1 K02–K12 8, K16 2 and K01 1. **That count is corrected in §8 point 2**: the family comparison uses the 4 500 OPEN-DEV SELECTION rows only.
- *Main session:* recomputed 98.5 h, 357.6 h and 237.0 h from the raw timing files.
- The figures are upper bounds for a given list, because families that fail mean preservation are not CRPS-scored.

*3B.*
- There is **no 3B family selection**: DR-2 R4.6 keeps the 7B family and features; only θ is re-estimated on 3B TRAIN.
- There are **no 3B SELECTION rows**: DR-4 `:41-42` sends CL-MIX1-3B and OPEN-DEV-3B seeds 11 and 29 to TRAIN (*main session:* re-read). So the freeze figures above are for the **7B freeze only**.
- The calibrated E5 evaluation with the 3B manifest (`evaluate.py:7296-7306`) scores the E5 rows again: 12 runs × ≤ 500, so about 6 000 rows. Estimated from the 7B per-row costs, winner + B0: current routine 7–49 h, b4 0.03–0.22 h (gamma winner worst).
- **Open code point:** a v2 manifest requires a `SelectionReport` (`service_model.py:3630-3651`), which only `select_service_family` produces, and it needs SELECTION rows. No 3B freeze path exists that writes one. It belongs to the S10 wiring.

*(b) Shapes below 1.2, down to the fit clamps* (gamma k = 0.25, 0.4, 0.6, 0.8, 1.0; weibull k = 0.6413, 0.8, 1.0; 20 rows each; v4 contract).
- **b4:** within its own error estimate against brute force on 160 of 160 rows (largest 8.2e-14 s). Within 1e-15 s of the exact closed form in 32 of 32 cases. It never raised or refined, and every gamma table met its 1e-13 target. 0.21–0.29 s per row (gamma), 0.055 s (weibull).
- **Current routine:** never raised, but its error **exceeds the 1e-8 s selection cap**: up to 4.3e-8 s at gamma k = 0.25, 4.7e-8 s at weibull k = 0.6413 and 4.9e-8 s at weibull k = 0.8 against brute force (1.9e-8 s and 2.7e-8 s against the exact value). It reports estimates of at most about 3e-9 s. 82–176 s per row (gamma) and 21–23 s per row (weibull) in a pool of 8.

*(c) Gamma large-y fix.*
- With the e^B scaling, all 40 edge cases up to y = 10⁶ s are bounded, every estimate ≤ 1e-8. Before the fix, the routine raised for gamma at y ≥ 3.6 × 10⁴ s.
- Values are bitwise unchanged: 400 of 400 rows of the first benchmark, 120 of 120 small-shape rows of §4.6.

*(d) Fallback counts.* Under "b4 if covered and its estimate ≤ 1e-8, else current", **0 rows fall back**, per family, in every run: 2 020 rows (the v1 and v4 100-row sets, the small and tiny shapes, the edge cases). So the worst-case time gain equals the figures in (a).

## 5. Disclosure: the current routine misses its stated cap (weibull, and gamma at small shapes)

- On all 100 synthetic weibull rows, the current routine's value is higher than b4 by 0.85 to 3.66 × 10⁻¹⁰ s (median 1.85 × 10⁻¹⁰ s). That is up to 12× its own error estimate. Brute force sides with b4 (§4.2).
- **Against an exact value (§4.3), the current routine's weibull error reaches +2.1 × 10⁻⁸ s at k = 1.2, above the 1e-8 s selection cap, while it reports 2.5 × 10⁻⁹ s and raises nothing.** At the fitted shape (k = 8.3) it is 3.7 × 10⁻⁹ s, within the cap but 3× its estimate.
- **At small shapes (§4.8 b) the current routine's error reaches 4.3 × 10⁻⁸ s (gamma k = 0.25) and 4.9 × 10⁻⁸ s (weibull k = 0.8)**, above the 1e-8 s cap, while it reports at most about 3 × 10⁻⁹ s.
- These offsets are about 10⁻⁷–10⁻⁹ of a typical CRPS (≈ 0.3 s). They cannot change a family ranking. But the current routine does not meet the cap it states, for weibull at every shape tested and for gamma at small shapes.
- **As ruled (§6D.12 item 6):** the defect goes into the reproducibility package whichever routine is used. If b4 is not adopted, it is a stated limitation, not a fix. Its root cause was not looked for.

## 6. What does not change

- The CRPS definition, the 1e-8 s selection cap, b1 (parallel, persisted, resumable), b3 (at most 500 rows per run, SHA-256 rank rule), the families, the online mixture, M = 1 024, and the selection rule.
- Pilot and FINAL isolation: validation uses synthetic rows only.

## 7. Code and tests after signature (guardrails 4 and 6)

| Where | What |
|---|---|
| `analysis/main/probability_scores.py` | b4 routine beside `crps_mixture`, with the round-off term and the gamma large-y scaling of revision 2; dispatch rule; per-row routine id; cache key with routine id |
| `analysis/main/service_model.py` (`score_service_observation`) | pass the dispatch through; no change to the mixture |
| tests (new; reference as ruled in §8 point 3) | **b4 against brute force and the exact closed form** (two identical components) on all families and down to the fit clamps (gamma k = 0.25, weibull k = 0.6413), tolerance 1e-8 s; error estimate ≥ actual error on the edge cases (y = 0 to 10⁶ s); determinism (two processes, bit-identical); fallback on every uncovered path of §3; cache-key separation. **b4 against the current routine only at shapes where the current routine is itself within the cap** (token_linear, lognormal, gamma at the fitted shapes), because elsewhere the current routine misses the cap (§5) and the test would fail with b4 correct. |
| reports (§8 point 4) | the count of fallback rows per family in every selection and FINAL report, flagged if non-zero |
| reproducibility package | the routine, its error budget, the note of §5, and the descriptive cross-check on real DEV SELECTION rows (§8 point 4) |

The analysis code hash is frozen only after these tests pass, before S11.

## 8. Reviewer's ruling on revision 2 (2026-12-04): four points

**Source.** Relayed by the researcher in chat on 2026-12-04, in English: "Accepted for the researcher's signature once the four points below are written in. No further review, unless point 2 contradicts my reading; then report before signature."

**1. Family list (ruled).** It is not a choice.
- Signed DR-2 R4.3 / R4.4 fixes it: the v4 freeze scores the 12 kernels {lognormal, gamma, Weibull} × [ln(1+Q_adm)] × [ln ρ_nom]. S10 implements exactly this.
- token_linear is B0. It is scored where a signed rule requires it: in FINAL, winner + B0.
- **D8 quoted:** methodology revisions `docs/decisions/2026-11-01-paper1-methodology-revisions.md:32`, "D8 — Family-specific estimation. Same criterion for every parametric family …: Lognormal …, Gamma GLM …, Weibull AFT …. Selection by CRPS on SELECTION is unchanged."
- DR-2 R4.3 (`2026-11-14-paper1-dr2-model-set.md:144-146`): "Family ∈ {lognormal, gamma, Weibull}, fitted on TRAIN, chosen by CRPS on SELECTION (D8, unchanged)."
- Neither text lists token_linear among the candidates. In code it is the separate baseline, `_BASELINE_B0_FAMILY = "token_linear"` (`analysis/main/service_model.py:598`), scored beside the winner in FINAL (`evaluate.py:1359`). **B0 is not a selection candidate.**

**2. Row set: the reviewer's reading is confirmed. No contradiction, so no report before signature.**
- **Records.**
  - DR-2 R4.4 point 1, signed 2026-11-14 (`dr2-model-set.md:152-154`): "candidates with ln ρ_nom are fitted on OPEN-DEV TRAIN rows only; all candidates are compared on the same OPEN-DEV SELECTION rows, so the CRPS comparison is paired."
  - DR-4 (`2026-11-14-paper1-dr4-campaign-v4.md:39`) gives OPEN-DEV the purpose "M3 fit/selection; WP5 G2–G6; μ̂(c)", with seeds 47, 61, 79 → SELECTION.
- **Code.** `select_service_family_v4` scores whatever `selection` rows its caller passes (`service_model.py:1924-1931`). No code filters them, and no v4 caller exists yet. So the row set is fixed by the records, and S10 must pass the OPEN-DEV SELECTION rows only. Nothing in code contradicts it.
- **Rows:** 3 loads × 3 SELECTION seeds = 9 OPEN-DEV SELECTION runs × 500 (b3) = **4 500 rows**.
- **Freeze times restated for 4 500 rows** (same per-row means as §4.8):

  | Family set | Current routine, 8 workers | b4, 1 process |
  |---|---|---|
  | **12 DR-2 kernels (of record)** | 997.6 × 4 500 / 8 / 3 600 = **156 h** | 0.734 × 4 500 / 3 600 = **0.92 h** |
  | 4 families (reference) | 44 h | 0.26 h |

  The reviewer's figures (about 156 h, about 0.9 h) are confirmed. The conclusion on H2 stands: 156 h is longer than the about 70 h of DEV export, FINAL collection and S6.
- **What the CL-MIX1 SELECTION rows are used for** (DR-4 `:38`): μ̂(c), with OPEN-DEV; S₀ for L0 from k = 1; C_adm coverage for M3. Also the non-blocking R3.7 side check of the hazard, which is evaluated on SELECTION (`2026-11-14-paper1-dr3-workload-label-free-mix1.md:73-76`; a log score, not the family CRPS). They are not used in the family comparison.
- **Note for S10:** the sample-size draft §2 says K01 SELECTION is "kept so that the M3 selection and the R3.7 side check keep c = 1 rows". Under R4.4 point 1, "M3 selection" there can only mean M3 support and coverage (C_adm), not the family CRPS. The draft's §6 count of 10 000 rows overstates the family-selection rows; this record's 4 500 rows is the figure of record.

**3. Tests (ruled; written in §7).** The reference for b4 is brute force and the exact closed form, on all families and down to the fit clamps. The comparison with the current routine is kept only where the current routine is itself within the cap, because elsewhere it misses the cap (§5) and the test would fail with b4 correct.

**4. Reporting (ruled; written in §7).**
- Rows that fall back to the current routine are counted per family in every report, and a non-zero count is flagged.
- One descriptive cross-check goes into the reproducibility package: about 50 real DEV SELECTION rows, scored by both routines, with the largest difference reported.
- **b4's values are the values of record; the cross-check changes no selection.** It reads DEV SELECTION rows only, after DEV, never FINAL.

**Separate from b4 (not blocking):** the 3B manifest needs a `SelectionReport`, but 3B has no selection (DR-2 R4.6 keeps the 7B family). How the 3B manifest refers to the 7B report, and its category, is proposed in the S10 plan.

## 9. Sign-off

| Role | Name | Date | Words used |
|---|---|---|---|
| Reviewer | (reviewer) | 2026-12-04 | "b4 record revision 2 accepted with the four points of 2026-12-04." (relayed by the researcher in chat, 2026-12-04) |
| Researcher | Nguyen Quang Tuan (quangtuanitmo18) | 2026-12-05 | "đã kí và gửi email" (chat), then "Cả hai bản ghi" in a chat question (the sample-size record and this record) |

## Appended amendment A1 (DRAFT, 2026-12-05): the round-off term of the error budget

- **Status:** **SIGNED** 2026-12-05 (reviewer and researcher, A1.4). **Category B** (a change to §2's error budget). The signed text above is unchanged and is read through this amendment once it is signed.
- **Trigger:** the reviewer's ruling of 2026-12-05: "fix the estimate, not the requirement".
- **Finding** (plan B Task 2, branch `feature/paper1-main-campaign-code` commit `fe5d84a`):
  - At large y, b4's `error_estimate_s` under-bounds its own round-off. At weibull k = 0.6413, y = 1 000 s, the error against a 60-digit value is 4.05e-12 s, while the estimate is 1.87e-12 s.
  - This contradicts §4.5, §4.8 c and §7 ("error estimate ≥ actual error on the edge cases").
  - Two test combinations are `xfail(strict)` until this amendment lands.
- **Evidence:** `docs/evidence/sample-size-planning-2026-12-04/crps-b4/roundoff-study/` (README, table, script, outputs, SHA-256 values).

### A1.1 Study (60-digit Decimal reference)

**What was run:**
- **Cases:** 13 family/shape rows × 14 values of y, so 182 cases.
  - Shapes: token_linear (lognormal σ 0.15); lognormal σ 0.05, 0.15, 0.5, 2.0; gamma k 0.25, 1.0, 72.2, 400; weibull k 0.6413, 1.2, 8.3, 25.65. These are the fitted shapes plus both fit clamps.
  - y ∈ {1e-9, 1e-6, 1e-3, 0.1, 0.7, 2, 10, 30, 100, 300, 1 000, 3 000, 1e4} s, plus the earlier point.
  - Mixtures are built as the tests build them (`_scale_mix`, 16 components).
- **Reference:** the formula ∫₀^y F² + ∫_y^∞ S², with no dropped term, using Gauss–Legendre-20 at 80 digits.
  - Truncation is at most 6.4e-37.
  - Halving every panel changes the value by at most 2e-30.

**Results:**
- **The current 16 · ulp term fails in 4 of 182 cases, all weibull:**
  - k = 0.6413 at y = 10, 100 and 1 000 (error / estimate = 1.26, 2.68, 2.16);
  - k = 1.2 at y = 30 (2.59).
- **Lognormal σ = 0.5 at y = 30**, the case not checked before: error 1.28e-14 s, already covered by the current estimate.
- **Required multiplier:** the largest multiplier needed so that estimate ≥ 4 × |error| is 193.2. **The smallest power of two meeting it is m = 256.** 128 is not enough.
  - Worst case: weibull 0.6413 at y = 100, with |error| 6.94e-13 s against a new estimate of 3.67e-12 s, a margin of 5.3.
  - Every other case has a margin of at least 5.9.
- **Values do not change.** The round-off term enters only the estimate and the refine/raise decision (`probability_scores.py:1499-1512`), never `value_s`. A copy of `crps_b4` with m as a parameter gave bit-identical values and the same refinement counts in all 182 cases at m = 256.

### A1.2 Amendment (to §2, error budget)

- The round-off term becomes **256 · ulp(max(|value|, y, 1))**, replacing 16 · ulp. Nothing else in §2 changes.
- **Fallback point:**
  - With m = 256, the non-quadrature part alone exceeds 1e-8 s from **y = 2^18 = 262 144 s**, the same for every row. Above that point `crps_b4` raises and the dispatch falls back to the current routine.
  - Campaign service times are at most about 100 s: the cap M = 1 024 × about 15 ms gives about 15–40 s.
  - So no campaign row falls back because of the new term. At service times under 100 s the new term is at most about 3.6e-12 s.
- **The scorer id changes** from `paper1-crps-scorer-v3-b4` to **`paper1-crps-scorer-v3-b4-r1`**, so that no resume-cache row or manifest written with the old estimate is reused. The old id is refused at manifest load, since no manifest with it was ever frozen.
- **Tests:**
  - the two `xfail(strict)` combinations become ordinary tests;
  - a test asserts that every value is bitwise unchanged on the existing grids, and that only `error_estimate_s` grows;
  - a test asserts the fallback at y = 2^18 s.
- **Reports** (reviewer, on Claude Code's decision 6): oracle-scored rows get a label of their own in the routine counts, **`"oracle_closed_form"`**, instead of `"current"`. A non-zero `"current"` count can then only mean an uncovered mixture or a one-component case, and is not misread as a fallback. `"current_after_b4_fallback"` is unchanged.

### A1.3 Stated limits

- m = 256 is an **empirical constant** on this grid of synthetic mixtures, not a derived bound.
  - The error it covers is floating-point round-off; it does not shrink with smaller panels.
  - It scales with the upper end of the support e^B rather than with y (at most 35.6 ulp on that scale).
- A scale built on max(|value|, y, e^B, 1) would be more principled. **It is not proposed here.** It is a question for the reviewer.
- Not tested: real fitted campaign mixtures, and y between 1e5 s and the fallback point. The ~50-row descriptive cross-check on real DEV SELECTION rows (§8 point 4) will report the largest b4-versus-current difference, but not the estimate's margin.

### A1.4 Sign-off

Reviewer's notes with the acceptance (2026-12-05): m = 256 stays an empirical constant, as stated; the e^B scale is not required. Optional and descriptive: in the DEV cross-check of §8 point 4, compute the 60-digit reference for up to 10 real rows and report the smallest estimate/|error| margin, if it runs in under an hour; it changes nothing. After the researcher's signature, the two `xfail(strict)` marks in `tests/analysis/test_crps_b4.py` are converted at once, because that file is not on the signed STRICT_XFAIL_ALLOWLIST.

| Role | Name | Date | Words used |
|---|---|---|---|
| Reviewer | (reviewer) | 2026-12-05 | "Amendment A1 accepted, 2026-12-05." (relayed by the researcher in chat, 2026-12-05) |
| Researcher | Nguyen Quang Tuan (quangtuanitmo18) | 2026-12-05 | "kí hết" (in chat, 2026-12-05, after the reviewer acceptance was recorded) |
