# Paper 1 decision record (DRAFT): a faster online CRPS routine, option b4 (2026-12-04)

- **Status:** DRAFT, not signed. **Category B:** it changes the numerical routine behind the online CRPS used for family selection (DEV → model freeze) and for FINAL scoring. The CRPS itself, its definition and its tolerance are unchanged.
- **Trigger:** reviewer ruling on the sample-size draft revision 3, item 4 (2026-12-04): "write a separate Category B record now, in parallel … b4 is adopted only if that record is signed before the analysis code hash is frozen (before S11). Otherwise the current routine stays and item 2c's fallback applies."
- **Amends:** `docs/decisions/2026-11-13-paper1-crps-runtime.md`, where b4 was marked "not now" (sign-off row "b2 / b4"). That record defined b4 narrowly ("a faster quadrature for lognormal mixtures, fixed Gauss–Legendre on the log scale"); this record covers all four families with a different rule (§2).
- **Order:** this draft → reviewer → the researcher's signature → code (in `analysis/main/`, guardrail 4) → tests → the analysis code hash frozen before S11.
- **Evidence:** `docs/evidence/sample-size-planning-2026-12-04/crps-b4/` (README.md: method, first benchmark; VALIDATION-R4.md: validation of §4). Synthetic rehearsal data only; no pilot row is scored and no FINAL row is read.

## 1. Why

- Under decision (e), the model freeze runs on the Mac after FINAL collection. With the current routine, `analysis/main/probability_scores.crps_mixture` (adaptive integration), the online CRPS family selection at M = 1 024 over about 10 000 SELECTION rows takes about 91 h with 8 workers. FINAL scoring of the winner and B0 takes 31–209 h, depending on the winner (sample-size draft §6, §6A.7).
- The WP5 G5 outcome needs that selection step. Under the ruling (draft §6D.2 c), the extra OPEN-DEV collection after an INCONCLUSIVE G5 is allowed only on the same pod, after FINAL and S6. So G5 must be known while FINAL is collected (about 70 h). With the current routine it is not, and H2 would be reported as not tested.
- b4 brings the selection step to about 0.6 h (single process) on the same synthetic rows.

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

The selection cap is unchanged: `selection_abs_cap_s = 1e-8` (`analysis/main/probability_scores.py:145`). A row whose estimate exceeds the cap falls back to the current routine, which then applies its own cap rule.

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
| small shapes | covered at k = 1.2, 2, 4 (tested) | the fit allows gamma k ≥ 0.25 and weibull k ≥ 0.64; **k < 1.2 not tested** | b4, with the error-estimate fallback |
| very large y (gamma) | the table and truncation terms scale with max(e^B, y); the estimate would pass 1e-8 for y above about 3.6 × 10⁴ s, and the routine would refine and then raise | no: v4 service times are far below that | **fix before adoption:** scale these terms by e^B |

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

**4.7 Before adoption, still to do:**
- a timing under the v4 analysis contract at the fitted shapes. The 100-row benchmark used the v1 `AnalysisContract()`, **as did the 91 h freeze projection of the sample-size draft §6**, so both carry that caveat;
- shapes below k = 1.2;
- the gamma large-y fix of §3;
- the tests of §7.

## 5. Disclosure: the current routine is slightly biased on weibull

- On all 100 synthetic weibull rows, the current routine's value is higher than b4 by 0.85 to 3.66 × 10⁻¹⁰ s (median 1.85 × 10⁻¹⁰ s). That is up to 12× its own error estimate. Brute force sides with b4 (§4.2).
- **Against an exact value (§4.3), the current routine's weibull error reaches +2.1 × 10⁻⁸ s at k = 1.2, above the 1e-8 s selection cap, while it reports 2.5 × 10⁻⁹ s and raises nothing.** At the fitted shape (k = 8.3) it is 3.7 × 10⁻⁹ s, within the cap but 3× its estimate.
- These offsets are about 10⁻⁸–10⁻⁹ of a typical CRPS (≈ 0.3 s). They cannot change a family ranking. But for weibull the current routine does not meet the cap it states.
- If this record is not signed, the defect stays in the frozen chain. It then needs its own defect record (a fix changes `analysis/main/` values) or a stated limitation.
- But the current routine's error estimate is not a bound for weibull. Its root cause was not looked for. It is stated here, and it goes into the reproducibility package whichever routine is used.

## 6. What does not change

- The CRPS definition, the 1e-8 s selection cap, b1 (parallel, persisted, resumable), b3 (at most 500 rows per run, SHA-256 rank rule), the families, the online mixture, M = 1 024, and the selection rule.
- Pilot and FINAL isolation: validation uses synthetic rows only.

## 7. Code and tests after signature (guardrails 4 and 6)

| Where | What |
|---|---|
| `analysis/main/probability_scores.py` | b4 routine beside `crps_mixture`; dispatch rule; per-row routine id; cache key with routine id |
| `analysis/main/service_model.py` (`score_service_observation`) | pass the dispatch through; no change to the mixture |
| tests (new) | b4 against the current routine on fixed synthetic rows of all four families (tolerance 1e-8 s, the selection cap); b4 against a brute-force reference on a smaller set; determinism (two processes, bit-identical); fallback on every uncovered path of §3; error estimate ≥ actual error on the edge cases (y = 0, far tails); cache-key separation |
| reproducibility package | the routine, its error budget, the weibull note of §5 |

The analysis code hash is frozen only after these tests pass, before S11.

## 8. Sign-off

| Role | Name | Date | Words used |
|---|---|---|---|
| Reviewer | | | |
| Researcher | Nguyen Quang Tuan (quangtuanitmo18) | | |
