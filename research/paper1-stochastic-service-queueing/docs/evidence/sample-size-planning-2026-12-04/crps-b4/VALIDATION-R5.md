# CRPS option b4 — pre-signature checks (reviewer ruling on revision 4, item 6), 2026-12-04

**Status: evidence only.** b4 is Category B. Nothing has been adopted or committed, and nothing
under `src/`, `analysis/`, `tests/` or `configs/` was touched. Only synthetic rehearsal data was
used: E1 TRAIN rows and SELECTION-style rows built from the rehearsal truth. No pilot,
SELECTION-split or FINAL data was read.

The existing files are unchanged. Their SHA-256 values still match `README.md` and
`VALIDATION-R4.md` (checked as sets). New files carry an `_r5` suffix or sit in `outputs-r5/`.
No `__pycache__` was left behind (`python -I -B` throughout).

## Verdict

1. **v4 contract, fitted shapes (13 variants).** The current routine and b4 differ by at most:
   - 3.4e-13 s for token_linear,
   - 2.8e-13 s for the lognormal variants,
   - 5.8e-13 s for the gamma variants,
   - 3.7e-10 s for the weibull variants (the known weibull bias of the current routine).

   b4 takes 0.019 / 0.11 / 0.055 s per row single-process. The current routine takes 32–35 /
   183–201 / 24–26 s per row inside a pool of 8, about 440–1,840 times longer. b4 never raised and
   never fell back.
2. **Family list in code.** No v4 freeze entry point exists. `select_service_family_v4` has no
   default for `families`. The only list fixed in code is the 4 families
   {token_linear, lognormal, gamma, weibull}. FINAL scores the winner and B0 (token_linear).
3. **Freeze for 10,000 SELECTION rows.** These figures cover the **7B freeze only**; by design the
   3B freeze has no CRPS selection (see "3B" below).

   | family set | current routine, 8 workers | b4, one process |
   |---|---|---|
   | 4 families from code | 98 h | 0.57 h |
   | 12 DR-2 kernel candidates | 346 h | 2.04 h |
   | 13 variants | 358 h | 2.09 h |

4. **FINAL scoring for 29,000 rows, winner + B0.**

   | winner | current routine, 8 workers | b4, one process |
   |---|---|---|
   | token_linear | 35 h | 0.15 h |
   | weibull family | 59–60 h | 0.59–0.60 h |
   | lognormal family | 69–71 h | 0.31 h |
   | gamma family | 225–237 h | 1.02–1.06 h |

   A separate calibrated 3B scoring of the 6,000 E5 rows would add up to about 49 h with the
   current routine, against 0.22 h with b4.
5. **Small shapes down to the fit clamp** (gamma k ≥ 0.25, weibull k ≥ 0.6413). For b4, over
   160 rows:
   - its estimate bounds its error against brute force on every row (max |b4 − brute| = 8.2e-14 s);
   - it is within 1e-15 s of the exact closed form in 32 of 32 checks;
   - it never raised or refined, and every gamma table met its 1e-13 target.

   The current routine never raised, but its error **exceeds the 1e-8 s selection cap** in several
   cases while it reports an estimate of about 1e-9 s or less:
   - against brute force: gamma k = 0.25 at 4.3e-8 s, weibull k = 0.64 at 4.7e-8 s, weibull k = 0.8
     at 4.9e-8 s;
   - against the closed form: gamma k = 0.4 at 1.9e-8 s, weibull k = 1 at 2.7e-8 s.
6. **Large-y fix (item c).** With the fix in `crps_b4_r5`, the edge cases
   y ∈ {0, …, 1e6} are 40 of 40 bounded, and every estimate is ≤ 1e-8 (the largest is 1.9e-9 at
   y = 1e6). Without the fix, `crps_b4_r4` raised on gamma at y = 3.6e4, 1e5 and 1e6. Values are
   bitwise unchanged on the 100-row v1 set (400 of 400) and on the r4 small-shape set (120 of 120).
7. **Fallback counts.** Under "b4 if covered and estimate ≤ 1e-8, else current", **0 rows fall
   back** in every run: 400 v1 rows, 1,300 v4 rows, 120 small-shape rows, 160 tiny-shape rows and
   40 edge cases. The worst-case gain therefore equals the gain stated above.

## (1) The family list, from code

| step | code | what it fixes |
|---|---|---|
| v4 selection entry | `analysis/main/service_model.py:1924–1931` `select_service_family_v4(train, selection, *, families: Sequence[str], …)` | `families` is **required, with no default** |
| v4 contract | `service_model.py:1943` `cfg = contract or v4_contract()`; `length_model.py:74–76` `AnalysisContract(schema_version=ANALYSIS_CONTRACT_V2, task_classes=())` | the contract used here (`timing_meta_r5.json`: `paper1-analysis-contract-v2`, no task classes) |
| scored subset | `service_model.py:1956` mean-preservation check per family; `:1970–1974` only the eligible families are CRPS-scored, via `select_service_family(…, families=eligible, …)`. If none passes, families are smeared and the families eligible after smearing are scored once (`:1990`, `:2002–2005`; empirical is skipped at `:1984–1985`) | at most the caller's list, in a single CRPS pass |
| inner default (not reached from v4) | `service_model.py:2042` `families = ("token_linear", "lognormal", "gamma", "weibull")` | the 4-family default |
| only caller in the repository (rehearsal, v1 contract) | `analysis/rehearsal/pipeline.py:41` `families = ("token_linear", "lognormal", "gamma", "weibull")`; `:255–257` passes `families=cfg.families`; `via_adapter.py:107` the same | 4 families |
| any v4 caller | none: `select_service_family_v4` is never called. The v4 chain (S10 wiring) does not exist, as `scripts/freeze_bench.py` says | **not fixed in code** |
| FINAL | winner = `frozen_manifest.service_model`; B0 = `frozen_manifest.baseline_service_model` (`evaluate.py:1359`), scored at `evaluate.py:1717–1742`. B0 must be token_linear (`service_model.py:598`, `:3693–3695`); the rehearsal fits it at `pipeline.py:224–228` | winner + token_linear |

So the code fixes no v4 list. Its only concrete list is the 4 families. The spec, not the code,
widens it: DR-2 R4.3/R4.4 (`docs/decisions/2026-11-14-paper1-dr2-model-set.md:144–150`) gives
{lognormal, gamma, weibull} × [ln(1+Q_adm)] × [ln ρ_nom], which is 12 kernels. Whether token_linear
is a selection candidate in v4 is not stated in code. The three cases are shown side by side below.
Selection and FINAL differ: selection scores the list, FINAL scores winner + token_linear.

## (a) Timing, v4 contract, fitted shapes, M = 1,024 (`timing_v4_r5.py`)

**Setup.** Models were fitted on the rehearsal E1 TRAIN rows under `v4_contract()`. E1 rows have
no nominal load and no queue state, so a synthetic ρ_nom (0.40 / 0.75 / 0.92) and Q_adm (0 / 1 / 2)
were attached by row index. The truth does not depend on them, so the fitted γ and δ are near 0,
and the mixtures keep the v4 structure.

**What was timed.**
- b4 (`crps_b4_r5`): single process, 100 rows per variant. Its cost does not depend on
  `for_selection`, because it always targets 1e-8 absolute.
- Current routine: a fork pool of 8, 16 rows per variant. Wall time was 2,061 s for
  `for_selection=True` and 2,101 s for `for_selection=False`.
- The three phases did not overlap.

| family | shape (row 0) | b4 s/row (n = 100) | current s/row in pool, selection (n = 16) | current s/row in pool, FINAL (n = 16) | max \|b4 − current\| | current estimate, max | in-pool / b4 |
|---|---|---|---|---|---|---|---|
| token_linear | σ 0.15 | 0.019 | 32.2 | 34.6 | 3.4e-13 | 2.9e-12 | 1,688× |
| lognormal | σ 0.1177 | 0.019 | 33.3 | 34.2 | 2.8e-13 | 3.4e-12 | 1,740× |
| lognormal_q | 0.1176 | 0.019 | 34.6 | 35.7 | 2.7e-13 | 3.4e-12 | 1,805× |
| lognormal_rho | 0.1176 | 0.019 | 34.8 | 35.8 | 2.8e-13 | 3.4e-12 | 1,819× |
| lognormal_rho_q | 0.1175 | 0.019 | 34.5 | 35.1 | 2.7e-13 | 3.4e-12 | 1,792× |
| gamma | k 72.18 | 0.113 | 194.0 | 200.8 | 5.5e-13 | 3.4e-11 | 1,723× |
| gamma_q | 72.38 | 0.108 | 198.8 | 196.9 | 5.7e-13 | 3.4e-11 | 1,844× |
| gamma_rho | 72.37 | 0.110 | 183.9 | 188.8 | 5.7e-13 | 3.4e-11 | 1,666× |
| gamma_rho_q | 72.43 | 0.107 | 183.4 | 190.3 | 5.8e-13 | 3.4e-11 | 1,708× |
| weibull | k 8.297 | 0.054 | 24.1 | 24.7 | 3.7e-10 | 3.0e-11 | 443× |
| weibull_q | 8.312 | 0.055 | 24.5 | 24.0 | 3.7e-10 | 3.0e-11 | 446× |
| weibull_rho | 8.31 | 0.055 | 26.2 | 24.5 | 3.7e-10 | 3.0e-11 | 479× |
| weibull_rho_q | 8.313 | 0.055 | 25.4 | 24.7 | 3.7e-10 | 3.0e-11 | 463× |

No failures occurred in either routine (0 / 1,300 b4, 0 / 416 current).

**Projection method.** This is the same method as the 91 h figure in sample-size draft §6: the mean
in-pool seconds per row, summed over the families scored, times the rows, divided by 8 workers. The
b4 figure is single-process seconds times rows, on one process, with no division by workers.

### (i) Freeze family selection, 10,000 SELECTION rows (7B)

| family set | sum of current s/row in pool | current, 8 workers | sum of b4 s/row | b4, 1 process |
|---|---|---|---|---|
| **4 families in code** (`service_model.py:2042`, `pipeline.py:41`) | 32.2 + 33.3 + 194.0 + 24.1 = 283.7 s | 283.7 × 10,000 / 8 / 3,600 = **98 h** | 0.205 s | 0.205 × 10,000 / 3,600 = **0.57 h** |
| 12 DR-2 kernel candidates | 997.6 s | 997.6 × 10,000 / 8 / 3,600 = **346 h** | 0.734 s | **2.04 h** |
| 13 variants (12 + token_linear) | 1,029.8 s | 1,029.8 × 10,000 / 8 / 3,600 = **358 h** | 0.753 s | **2.09 h** |

The old v1 figure was 91 h for the 4 families (262 s per row in a pool). Under v4 the same 4
families give 98 h. The difference comes from re-measurement on another run and the v4 hazard;
both are in-pool means on 16 rows.

Not counted: the mean-preservation and Duan passes (`service_model.py:1956`, `:1981–1990`). These are fits
and moment checks, not CRPS. A family that fails mean preservation is not CRPS-scored, so these
figures are upper bounds for the given list.

### (ii) FINAL scoring, about 29,000 rows, winner + B0 (`for_selection=False`)

| winner | current s/row in pool (W + B0) | current, 8 workers | b4 s/row (W + B0) | b4, 1 process |
|---|---|---|---|---|
| token_linear (= B0) | 34.6 | 34.6 × 29,000 / 8 / 3,600 = **35 h** | 0.019 | **0.15 h** |
| lognormal | 68.8 | **69 h** | 0.038 | **0.31 h** |
| lognormal_q / _rho / _rho_q | 70.3 / 70.4 / 69.7 | **71 / 71 / 70 h** | 0.038 | **0.31 h** |
| gamma | 235.4 | 235.4 × 29,000 / 8 / 3,600 = **237 h** | 0.132 | **1.06 h** |
| gamma_q / _rho / _rho_q | 231.5 / 223.4 / 224.9 | **233 / 225 / 227 h** | 0.127 / 0.129 / 0.126 | **1.02 / 1.04 / 1.02 h** |
| weibull | 59.3 | **60 h** | 0.074 | **0.59 h** |
| weibull_q / _rho / _rho_q | 58.7 / 59.1 / 59.3 | **59 / 60 / 60 h** | 0.074 | **0.59–0.60 h** |

The 29,000 rows come from sample-size draft §6A.7 (E3, E5, E6 under b3). The E5 rows in it are
scored zero-shot with the 7B manifest. In FINAL mode the current routine is about as fast as in
selection mode (its looser target barely changes the cost).

### 3B: is there a 3B freeze CRPS?

- **No 3B family selection.** DR-2 R4.6 (`dr2-model-set.md:165–168`) keeps the 7B family and
  feature set for 3B. Only θ is re-estimated, on 3B TRAIN.
- **No 3B SELECTION rows.** DR-4 (`docs/decisions/2026-11-14-paper1-dr4-campaign-v4.md:41–42`)
  assigns CL-MIX1-3B and OPEN-DEV-3B seeds 11 and 29 to TRAIN only, so the **3B freeze scores
  0 SELECTION rows**.
- **The freeze figures above are therefore for the 7B freeze only.**
- **Open code point (not a timing item).** A v2 `ModelManifest` requires a `SelectionReport`
  (manifest check `service_model.py:3630–3651`; `freeze_models` `:3742–3766`).
  The only producer is `select_service_family`, which needs non-empty SELECTION rows (`:2049`,
  `:2057`). How the 3B manifest gets its report is not written in code; no 3B freeze path exists.
- **3B FINAL (E5).** The calibrated RQ4b report comes from a **separate evaluation with a distinct
  3B manifest** (`analysis/main/evaluate.py:7296–7306`, filtered to `external3b` strata at
  `:3736–3829`). That scores the E5 rows a second time, beyond the zero-shot scoring inside the
  29,000. E5 has 12 runs × ≤ 500 rows (b3), so 6,000 rows.
- **Estimate for the 3B rescoring**, using the 7B per-row costs (the 3B shapes are unknown) and
  winner + B0 as an upper bound, with the same arithmetic:

  | winner | current, 8 workers | b4, 1 process |
  |---|---|---|
  | gamma | 235.4 × 6,000 / 8 / 3,600 = **49 h** | 0.132 × 6,000 / 3,600 = **0.22 h** |
  | lognormal | **14 h** | **0.06 h** |
  | weibull | **12 h** | **0.12 h** |
  | token_linear | **7 h** | **0.03 h** |

  Whether B0 is also scored in the 3B evaluation was not checked.

## (b) Shapes below 1.2, down to the fit clamp (`tiny_shape_r5.py`)

**Setup.**
- v4 contract, base gamma and weibull refitted, then the shape forced via
  `dataclasses.replace(model, dispersion=…)`, with 20 rows each.
- Weibull k_min = 1 / (2.0 / (π/√6)) = 0.64128, which is the clamp on b at
  `service_model.py:862–872` and `:929–933`. k = 0.64 itself would be just outside the clamp.
  Gamma k = 0.25 is exactly the clamp (CV = 2.0).
- Phases, one after another: b4 single-process; current routine in a pool of 8 (wall 2,063 s);
  brute force in a pool; closed-form arbiter.

| family | k | b4 s/row (mean; max) | b4 raises / refines / est > 1e-8 | max \|b4 − brute\| | rows \|b4 − brute\| > b4 est | b4 est max | current s/row in pool | current raises | max \|current − brute\| | rows \|current − brute\| > current est | brute res_diff max |
|---|---|---|---|---|---|---|---|---|---|---|---|
| gamma | 0.25 | 0.293; 0.613 | 0 / 0 / 0 | 8.2e-14 | 0 | 3.9e-10 | 175.0 | 0 | **4.3e-8** | 15 | 1e-14 |
| gamma | 0.4 | 0.256; 0.378 | 0 / 0 / 0 | 1.8e-14 | 0 | 9.1e-11 | 173.8 | 0 | 7.0e-9 | 20 | 6e-15 |
| gamma | 0.6 | 0.242; 0.364 | 0 / 0 / 0 | 2.9e-14 | 0 | 3.3e-11 | 175.5 | 0 | 1.5e-9 | 20 | 9e-16 |
| gamma | 0.8 | 0.225; 0.348 | 0 / 0 / 0 | 9.8e-15 | 0 | 1.8e-11 | 151.4 | 0 | 4.4e-10 | 20 | 1e-15 |
| gamma | 1.0 | 0.214; 0.254 | 0 / 0 / 0 | 4.9e-15 | 0 | 1.6e-10 | 81.9 | 0 | 1.6e-10 | 20 | 4e-16 |
| weibull | 0.6413 | 0.055; 0.056 | 0 / 0 / 0 | 1.7e-14 | 0 | 8.3e-14 | 20.8 | 0 | **4.7e-8** | 15 | 4e-15 |
| weibull | 0.8 | 0.057; 0.061 | 0 / 0 / 0 | 1.6e-14 | 0 | 3.3e-14 | 20.9 | 0 | **4.9e-8** | 20 | 1e-15 |
| weibull | 1.0 | 0.055; 0.056 | 0 / 0 / 0 | 3.0e-15 | 0 | 1.7e-14 | 22.9 | 0 | 9.0e-9 | 20 | 4e-16 |

**Exact closed-form arbiter.** Two identical components, (comp, comp) with p = (0.5, 0.5), where
comp is the heaviest component of row 0. y ∈ {0.5, 1, 2} × its scale, plus y_row. The exact value
is `crps_distribution` (closed form).

| family | k | max \|current − closed\| | current estimate there | max \|b4 − closed\| | b4 est max | raises (current / b4) |
|---|---|---|---|---|---|---|
| gamma | 0.25 | 7.1e-11 | 2.7e-9 | 1.0e-15 | 5.1e-12 | 0 / 0 |
| gamma | 0.4 | **1.9e-8** | 2.7e-9 | 8.8e-16 | 4.1e-13 | 0 / 0 |
| gamma | 0.6 | 4.8e-9 | 8.9e-10 | 1.1e-16 | 1.3e-13 | 0 / 0 |
| gamma | 0.8 | 1.5e-9 | 5.0e-10 | 2.0e-16 | 7.2e-14 | 0 / 0 |
| gamma | 1.0 | 5.9e-10 | 4.5e-10 | 6.3e-16 | 6.3e-13 | 0 / 0 |
| weibull | 0.6413 | 1.1e-10 | 5.5e-10 | 8.7e-17 | 4.1e-15 | 0 / 0 |
| weibull | 0.8 | 1.0e-9 | 2.1e-9 | 2.2e-16 | 3.7e-15 | 0 / 0 |
| weibull | 1.0 | **2.7e-8** | 3.2e-9 | 1.8e-16 | 3.6e-15 | 0 / 0 |

For k = 1.2, 2 and 4 the same two comparisons are in `VALIDATION-R4.md`:
- current routine: up to 6.2e-9 s against brute force and up to 2.1e-8 s against the closed form,
  both for weibull at k = 1.2;
- b4: ≤ 5.6e-15 s against brute force and ≤ 1e-16 s against the closed form.

**Gamma table** (target: max midpoint error ≤ 1e-13; met for every k). Every table took 0.05–0.13 s
to build, once per k.

| k | v range | cells | max midpoint error |
|---|---|---|---|
| 0.25 | [−157.0, 3.59] | 46,805 | 5.5e-14 |
| 0.4 | [−98.2, 3.59] | 44,609 | 2.1e-14 |
| 0.6 | [−65.5, 3.63] | 41,702 | 1.1e-14 |
| 0.8 | [−49.1, 3.69] | 39,216 | 7.3e-15 |
| 1.0 | [−39.2, 3.70] | 18,544 | 8.4e-14 |

Over these 160 rows, b4 is about 300–3,200 times faster than the current routine's in-pool time
(for example gamma k = 0.25: 175.0 / 0.293 = 597×; weibull k = 0.8: 20.9 / 0.057 = 367×).

## (c) The gamma large-y fix (`crps_b4_r5.py`, `edge_r5.py`)

`crps_b4_r5.py` is a copy of `crps_b4_r4.py` that changes only error terms:

| term | r4 | r5 |
|---|---|---|
| table | 2 · ε_tab · max(e^B, y) | 2 · ε_tab · e^B (the table is used only on [e^A, e^B]) |
| truncation | 2e-17 · max(e^B, y) | 4e-17 · e^B (on [e^A, e^B] and on the closed piece (y, e^A), whose length is ≤ e^A ≤ e^B) |
| tail | tail | tail when y < e^B; 2 · tail when y ≥ e^B, because ∫_{e^B}^y (1 − F²) + ∫_y^∞ S² ≤ 2 ∫_{e^B}^∞ S ≤ 2 · tail |

r5 also raises at once, instead of halving h, when the non-quadrature terms alone exceed the target,
since halving cannot reduce them. The integration is unchanged.

**Edge cases.** The row-0 mixture under the v4 contract, against brute force:

| y (s) | max \|b4 − brute\| (4 families) | r5 estimate range | r5 bounded | r4 (gamma) |
|---|---|---|---|---|
| 0, 1e-9, 1e-3 | ≤ 2.2e-16 | 4.0e-15 – 3.2e-12 | 12 / 12 | est 3.2e-12 |
| 2, 30 | ≤ 7.1e-15 | 7.5e-15 – 5.9e-14 (gamma 3.2–3.3e-12) | 8 / 8 | est 3.2e-12, 8.4e-12 |
| 1,000 | 0 | 1.8e-12 – 5.0e-12 | 4 / 4 | est 2.8e-10 |
| 1e4 | 0 | 2.9e-11 – 3.2e-11 | 4 / 4 | est 2.8e-9 |
| 3.6e4 | 0 | 1.2e-10 | 4 / 4 | **raises** (budget 1.01e-8) |
| 1e5 | ≤ 1.5e-11 (gamma; brute's own round-off) | 2.3e-10 – 2.4e-10 | 4 / 4 | **raises** (2.8e-8) |
| 1e6 | 0 | 1.9e-9 | 4 / 4 | **raises** (2.8e-7) |

In total, 40 of 40 are bounded and every r5 estimate is ≤ 1e-8.

**Bitwise check.** r5 values equal the original benchmark bitwise on 400 of 400 v1 rows
(`bitwise_v1_100rows_r5.json`) and equal r4 on 120 of 120 r4 small-shape rows. No value changed,
because no row needed a refinement.

## (d) Fallback counts

Rule: use `crps_b4_r5` if it accepts the mixture and its estimate is ≤ 1e-8 s; otherwise use the
current routine. Full per-family table: `outputs-r5/summary_r5.md` and `fallback_r5.json`.

| run | families / shapes | rows per family | falls back |
|---|---|---|---|
| v1 100-row set | token_linear, lognormal, weibull, gamma | 100 | **0** each |
| v4 100-row set | the 13 variants | 100 | **0** each |
| r4 small shapes | weibull and gamma, k = 1.2, 2, 4 | 20 | **0** each |
| r5 tiny shapes | gamma k = 0.25–1.0, weibull k = 0.6413–1.0 | 20 | **0** each |
| r5 edge cases | 4 families, 10 values of y | 10 | **0** each |

With no fallbacks, the worst case equals the timings above.

If a fallback did occur, a row would cost b4 + current (b4 is tried first), so the worst case would
be T = rows × (t_b4 + f · t_current), with f the fallback fraction. One fallback row in 10,000
costs as much as about 1,000–1,800 b4 rows. Here f = 0 of 2,020 rows.

## Not verified

- Real (pilot or campaign) rows.
- The v4 chain itself, which does not exist in code, so its glue cost was not measured.
- 3B shapes and the 3B E5 rescoring: estimated from 7B per-row costs.
- Current-routine timings at 16 rows per variant (a mean from 16 rows).
- The current routine was not timed single-process here. In-pool timings are about 1.7 times
  single-process (README).
- b4 run in a worker pool, which was not measured.
- Any platform other than this M4 with Python 3.12.
- Root cause of the current routine's errors above the cap.
- No test was added and the test suite was not run.

## Commands (from `research/paper1-stochastic-service-queueing/`)

```bash
PY=/Users/quangtuan/Workspace/University/PhD/research/paper1-stochastic-service-queueing/.venv/bin/python
D=docs/evidence/sample-size-planning-2026-12-04/crps-b4
$PY -I -B $D/edge_r5.py "$PWD" $D/outputs-r5 8 > $D/outputs-r5/edge_r5.log 2>&1                    # ~5 min
$PY -I -B $D/timing_v4_r5.py "$PWD" $D/outputs-r5 8 100 16 > $D/outputs-r5/timing_v4_r5.log 2>&1   # ~71 min
$PY -I -B $D/tiny_shape_r5.py "$PWD" $D/outputs-r5 8 20 20 > $D/outputs-r5/tiny_shape_r5.log 2>&1  # ~55 min
$PY -I -B $D/fallback_r5.py "$PWD" $D/outputs-r5 > $D/outputs-r5/fallback_r5.log 2>&1
$PY -I -B $D/summarize_r5.py $D/outputs-r5 > $D/outputs-r5/summary_r5.md
```

## SHA-256 of the new files (this file excluded)

| file | sha256 |
|---|---|
| crps_b4_r5.py | cde8c66c4a5b46da2e4b12de19fb0ff2227f1bbec399970e51c5b791bc4b8274 |
| common_r5.py | 14fb7618f4b2fe8b309394e514aa708b6823fb0773f82e5c8cdf08a9bfcb1c1d |
| edge_r5.py | c886268f69086d7ad1f359189035d75fcb436b72a6e12e81124f0b5ca1be0c07 |
| timing_v4_r5.py | f4ff1d1ce5ca8fbca5f785e66895b2e35080d8f597462d63a0544939806cf2ee |
| tiny_shape_r5.py | 5b7cc296ac6122dd5dd7c66d1b902ce60031b895d2df9d6c22ebc102ed73c629 |
| fallback_r5.py | 951d4db4fa4704713dcaf51163069274b1b143c2dbeaee3dcade8dbab8f5f25e |
| summarize_r5.py | ecdaa6995297fbc674af67cee4ef6cbcc7ecd266fd233de87275f7e6e6e933db |
| outputs-r5/bitwise_v1_100rows_r5.json | 9b306a81bf37455984abbbcf995c12a4d08f427c1f6de2688f275b6a27128301 |
| outputs-r5/edge_r5.json | 401729bba42a3cfd276d664a7be6e54b27f7c2921ca735a06b374f6f7cb85310 |
| outputs-r5/edge_r5.log | 7399369afdb718278952c40837b583d060735199dd6a5da129949a50c06e259f |
| outputs-r5/timing_b4_r5.json | 23118ce195e26d255e2b8a1026f5bfa68cff721b1ddcac20a86e11f017736ea4 |
| outputs-r5/timing_current_sel_r5.jsonl | e0fb31e60801f8f0a2f0fe612bb6986fc2c86be0189a4b27cd967ec049582bb4 |
| outputs-r5/timing_current_final_r5.jsonl | 523b2f8d3fdac80ff47b40c5788a600a00f1aec5a2dc35ed648d015662797a1d |
| outputs-r5/timing_meta_r5.json | a04873d745b845660ff10c7ca05812ae830dfbf438eeeb8c89afb5ca7b14c788 |
| outputs-r5/timing_v4_r5.log | 2173991d12a663c7a45db5969427235afd22da2c986fe35c321fb75f8e1468eb |
| outputs-r5/tiny_shape_b4_r5.json | 5b462490698c8aa16b2b07a407d6307247bc12c7b6f4d06ef7b98463d5b7e9c7 |
| outputs-r5/tiny_shape_current_r5.jsonl | acdfb28a7b2b57500acbccf3191e038931488d341b7ff898687f35d8981b06d0 |
| outputs-r5/tiny_shape_brute_arbiter_r5.json | c6136e000c6b20c4d1b9918b84f403401a91b1e2fcaf48c76eb9061d7d7b05b8 |
| outputs-r5/tiny_shape_r5.log | 061a712c9cb01ead9e952c6ffc9e4365e4a81d529084e874d1686a208991c573 |
| outputs-r5/fallback_r5.json | 027d916b2f00b4acc4d275414cac680b8eb562bf2c09f49ee765086ccd454f1c |
| outputs-r5/fallback_r5.log | 74d63034c83e0e7dcac35329f138b18657a259c3b586ef19193c02e4069e73a9 |
| outputs-r5/summary_r5.json | 208fea59aa1c9587014a5e163654437ee8605af39d2eaa2576d1c014df5b671f |
| outputs-r5/summary_r5.md | 233e30c18b1b2b210781c2cd5f5878e2adddc83ccdb05d44f75cc5d72cdbdc53 |
