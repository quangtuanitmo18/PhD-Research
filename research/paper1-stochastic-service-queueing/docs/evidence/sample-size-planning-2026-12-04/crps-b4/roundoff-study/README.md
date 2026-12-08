# b4 round-off study (60-digit reference), 2026-12-05

Evidence for the reviewer ruling of 2026-12-05 ("fix the estimate, not the requirement"). Code
under test: `crps_b4` in `analysis/main/probability_scores.py`, branch
`feature/paper1-main-campaign-code`, head `24254ec` (worktree `.worktrees/paper1-main-campaign-code`,
file clean against HEAD, SHA-256 `d37d4d450c8cd2985ff131da4af2bfc12b392c94c6aa3bd6e7eedf339bef3296`).
It was imported read-only. Nothing in that worktree was edited. Nothing was committed.

## Verdict

- **Chosen multiplier: m = 256.** It is the smallest power of two for which
  `rest + m·ulp(max(|value|, y, 1)) ≥ 4·|error|` holds in all 182 cases. The largest m needed for
  factor 4 was 193.2, so 128 is not enough. This confirms the reviewer's proposal of 256.
- **Worst case: weibull k = 0.6413, y = 100.** |error| = 6.94e-13 s. The new estimate is
  3.18e-14 + 256 × 1.42e-14 = 3.67e-12 s, so the **margin is 5.3**. That is the smallest margin in
  the study; every other case is ≥ 5.9 (table below).
- **Current estimate (16·ulp) fails in 4 of 182 cases**, all weibull:
  - k = 0.6413 at y = 10, 100 and 1000 (error / estimate = 1.26, 2.68, 2.16);
  - k = 1.2 at y = 30 (2.59).

  The reviewer's y = 1000 case was reproduced: |error| = 4.053e-12 against an estimate of 1.872e-12.
- **Lognormal σ = 0.5 at y = 30 (not checked before):** reference 28.73540027105129151576…,
  b4 value 28.735400271051304, |error| 1.28e-14. The current estimate of 7.06e-14 already covers it.
  With m = 256 the margin is 72.
- **Fallback y with m = 256: y = 2^18 = 262 144 s**, the same for all 13 family/shape rows. At and
  above this y, crps_b4 raises B4BudgetExceeded and the row falls back. The reason: 256·ulp(y) =
  256 × 2^-34 = 1.49e-8 > 1e-8, so the non-quadrature part alone exceeds the target. With the
  current m = 16 the fallback y is 2^22 = 4 194 304 s.
- **Campaign service times are far below 262 144 s:**
  - pilot-2 median mean_itl is 14.40 ms (`docs/evidence/sample-size-planning-2026-12-04/outputs/pb2-storage-estimate.txt:2`);
  - the cap M = 1024 tokens × about 15 ms gives about 15 s, or up to about 40 s with prefill and queueing slack;
  - pilot-2 and main-campaign service times are under about 100 s.

  The fallback y is more than 2 600 times the 100 s bound. So no campaign row falls back because of
  the new term.
- **Values are unchanged.** The round-off term enters only the error estimate and the
  refine/raise decision. It never enters the value. With m = 256, all 182 cases give a bit-identical
  `value_s` and the same refinement count (0) as the production function.

**Finding beyond the brief (affects how the term is justified).** The error that m has to cover is
float round-off, not quadrature error. Shrinking the panels (panel_c 0.5 → 0.0625) does not reduce
it; it only jitters at the same size (`outputs/diagnose_panelc.log`). For example, weibull 0.6413 at
y = 1000 gives −4.05e-12, −2.35e-12, −4.05e-12 and −4.17e-12.

The error does not scale with ulp(max(|value|, y, 1)) alone:
- With ulp(max(|value|, y, e^B, 1)) as the scale, the largest error is 35.6 ulp, against 141.9 ulp
  with the current scale. Here e^B is the upper end of the windowed support.
- The 141.9 ulp case is gamma 0.25 at y = 2. There the table bound covers the error, with a margin of
  1 023.

So m = 256 is an empirical constant on this grid. It is not a derived bound. A scale that includes
e^B would be more principled. This is not proposed here; it is a question for the reviewer.

## Method

- **Cases.** The 13 family/shape rows are:
  - token_linear (lognormal σ 0.15);
  - lognormal σ 0.05, 0.15, 0.5, 2.0;
  - gamma k 0.25, 1.0, 72.2, 400;
  - weibull k 0.6413, 1.2, 8.3, 25.65.

  The y grid is {1e-9, 1e-6, 1e-3, 0.1, 0.7, 2, 10, 30, 100, 300, 1000, 3000, 1e4}, plus 1e5 (extra:
  it lies between the requested grid and the new fallback y). **All cells were run: 13 × 14 = 182
  rows.**

  Mixtures are a verbatim copy of `_scale_mix(kind, shape, n=16)` from
  `tests/analysis/test_crps_b4.py:39-52`. The token_linear row uses the same construction as
  lognormal 0.15, so its mixture is identical and its b4 values are bit-identical. Its reference
  was computed once (the lognormal 0.15 run) and reported under both names.
- **Reference (60 significant digits, `decimal`).** CRPS = ∫₀^y F² ds + ∫_y^∞ S² ds, with S computed
  directly rather than as 1 − F.
  - **Integration.** In t = log s, with composite Gauss–Legendre-20 panels. The nodes and weights are
    computed to 80 digits by Newton's method; the largest monomial error is 3e-60. There is a
    breakpoint at log y, computed in Decimal. Panels are w/8 wide on the mixture core (w = σ, 1/k or
    1/√k) and 0.5 wide outside it.
  - **No dropped term.** The existing `tests/analysis/crps_b4_highprec_check.py` uses
    y − ∫(1 − F²), which drops 2∫_y^∞ S. That is harmless at weibull y = 1000, but 2∫_y^∞ S reaches
    670 s in other cells (column `2intS`), so the identity form would be wrong there. Here the term is
    part of the integral.
  - **Truncation is bounded:**
    - ∫₀^{e^L} F² ≤ e^L F(e^L)²;
    - ∫_{e^U}^∞ S² ≤ Σ pₙ E[Xₙ 1{Xₙ > e^U}].

    Both are evaluated in float. [L, U] was widened until each bound was ≤ 1e-35; the largest over
    all cases is 6.4e-37.
  - **Convergence.** A second run halves every panel. The largest |fine − coarse| is 1.96e-30, about
    17 orders below the smallest error resolved.
  - **Special functions.**
    - erfc: series for z ≤ 3, continued fraction up to 12, and 0 or 2 beyond that (erfc(12) < 1.4e-64).
    - P and Q: series or Legendre continued fraction.
    - lnΓ: Stirling with exact Bernoulli numbers.

    Self-checks (`selfcheck` in the JSON):
    - P(½, x) = 1 − erfc(√x) and Q(1, x) = e^-x hold to 2.4e-60;
    - lnΓ(1), lnΓ(½) and lnΓ(5) are within 3e-60 of their exact values;
    - erfc agrees with math.erfc to 2.8e-16 relative.
  - **Cross-check.** The weibull 0.6413, y = 1000 error, 4.0525e-12, matches the earlier script's
    4.05e-12.

  Production float functions were used only to place panels and to evaluate the truncation bounds,
  never for the reference value.
- **Columns.**
  - `rest` = error_estimate_s − roundoff_s.
  - m_req = max(0, (|err| − rest)/ulp). m_req4 is the same with 4|err|.
  - margin = (rest + m·ulp)/|err|.
- **The new multiplier is tested in memory.** `make_b4_m()` takes the source of `ps.crps_b4` and
  replaces only the literal `16.0` on the round-off line with a keyword, then execs it in a copy of
  the module namespace. With 16 it is bit-identical to production in all 182 rows (value, estimate,
  roundoff, quad).
- **Fallback scan.** It runs over 401 log-spaced y from 1e4 to 1e9, plus every 2^j. The first
  raising point is then refined by bisection.

## Code lines (item 5)

All lines are in `analysis/main/probability_scores.py` at `24254ec`:
- `:1499` `roundoff = 16.0 * math.ulp(max(abs(closed + vk), y, 1.0))`
- `:1500` `fixed_err = tail + trunc + table_b + roundoff`
- `:1501` `total_err = ve + fixed_err`
- `:1502` `if total_err <= target_abs_s: break`
- `:1504` raise when `fixed_err > target_abs_s`
- `:1506` `h *= 0.5` (refine)
- `:1509` `value = closed + vk`. `closed` and `vk` do not depend on `roundoff`.
- `:1512` `error_estimate_s=total_err`

So a new multiplier changes `error_estimate_s` and `roundoff_s`, and it can change the value only
through the loop: an extra halving when the total crosses 1e-8, or a raise and fallback. On this
grid, neither happens below y = 2^18. The dispatcher catches the raise at `:973-974`.

## Smallest margins with m = 256

| family | k/σ | y | abs err | est now (16 ulp) | rest | ulp | m_req | m_req4 | margin (256) |
|---|---|---|---|---|---|---|---|---|---|
| weibull | 0.6413 | 100 | 6.943e-13 | 2.591e-13 | 3.176e-14 | 1.421e-14 | 46.6 | 193.2 | 5.3 |
| weibull | 1.2 | 30 | 1.551e-13 | 5.993e-14 | 3.087e-15 | 3.553e-15 | 42.8 | 173.8 | 5.9 |
| weibull | 0.6413 | 10 | 6.761e-14 | 5.370e-14 | 2.528e-14 | 1.776e-15 | 23.8 | 138.0 | 7.1 |
| weibull | 0.6413 | 1000 | 4.053e-12 | 1.872e-12 | 5.307e-14 | 1.137e-13 | 35.2 | 142.1 | 7.2 |
| weibull | 0.6413 | 30 | 5.510e-14 | 9.102e-14 | 3.418e-14 | 3.553e-15 | 5.9 | 52.4 | 17.1 |
| weibull | 1.2 | 10 | 2.480e-14 | 3.218e-14 | 3.759e-15 | 1.776e-15 | 11.8 | 53.7 | 18.5 |
| lognormal | 2 | 1e5 | 2.871e-10 | 2.062e-09 | 1.829e-09 | 1.455e-11 | 0.0 | 0.0 | 19.3 |

The smallest margin for each family/shape row (all y):

| row | smallest margin | largest m_req4 | largest abs err |
|---|---|---|---|
| token_linear 0.15 | 477 | 2.1 | 2.1e-12 |
| lognormal 0.05 | 141 | 6.7 | 1.9e-12 |
| lognormal 0.15 | 477 | 2.1 | 2.1e-12 |
| lognormal 0.5 | 72 | 10.6 | 9.7e-12 |
| lognormal 2.0 | 19.3 | 0 | 2.9e-10 |
| gamma 0.25 | 586 | 0 | 3.6e-12 |
| gamma 1.0 | 170 | 0 | 3.0e-12 |
| gamma 72.2 | 558 | 0 | 2.6e-12 |
| gamma 400 | 1211 | 0 | 4.9e-12 |
| weibull 0.6413 | 5.3 | 193.2 | 5.4e-12 |
| weibull 1.2 | 5.9 | 173.8 | 3.0e-12 |
| weibull 8.3 | 82 | 11.8 | 1.2e-11 |
| weibull 25.65 | 458 | 2.2 | 8.1e-12 |

The full per-case table (reference value, convergence, b4 value, error, 16·ulp, rest, m_req,
margins and 2∫S) is in `outputs/roundoff_table.md`. The machine-readable results are in
`outputs/roundoff_study.json`.

## Commands (exactly as run, Python 3.12.14)

```bash
cd docs/evidence/sample-size-planning-2026-12-04/crps-b4/roundoff-study
PY=/Users/quangtuan/Workspace/University/PhD/research/paper1-stochastic-service-queueing/.venv/bin/python
PYTHONDONTWRITEBYTECODE=1 $PY -I -B roundoff_study.py --workers 9 > outputs/run.log 2>&1   # 955 s wall
$PY -I -B make_table.py                                                                    # renders the md table
PYTHONDONTWRITEBYTECODE=1 $PY -I -B diagnose_panelc.py | tee outputs/diagnose_panelc.log    # after the run
```

The scripts put the code worktree on `sys.path` themselves. No `__pycache__` was left; this was
checked with find.

## SHA-256

```
a2b5ca4d46548ad8727178143fe8ac20b95a30d1bf02801fd464fa5711619237  roundoff_study.py
7113b63615de8321b091da39810d7e77d9a7831d25aface6cf622d39fc88c5b6  make_table.py
b643fc0fde2276336966b3f682c11e6313ca59d9c9048c77acda5b0bdfadd49d  diagnose_panelc.py
ce69cba35e1e660fb12018c7f522eb71865bbe27107f2305d12619efb613a387  outputs/roundoff_study.json
6567bb632b9e868b54c71b6e72324cf168010b345dfe66f59af7d435e3f1552d  outputs/roundoff_table.md
79d91ff1e94ff32696e5b79ba76fc480304bac07ab522a27db1c7ac8bde476a9  outputs/run.log
0f87df7ad400688393f42df7a29874e16cb021942efe6e71ea9c89eef2e57432  outputs/diagnose_panelc.json
9e0baafbdad059b883f73c73901366e82c1615f05bdbca08e27d0412e0e3f351  outputs/diagnose_panelc.log
```

## Not run / limits

- **Only the synthetic `_scale_mix` mixtures were tested.** These are 16 components, spread 1.2,
  centre 0. No fitted campaign mixtures were tested, and no other centres (scales) or component
  counts. The round-off size depends on e^B and on the panel count, so other mixtures may need more
  than the 5.3 margin seen here. A gate on real fitted rows is advisable.
- **Between y = 1e5 and the fallback y = 262 144 s, the new estimate has no reference check.**
  Neither does anything above the fallback y.
- **The reference was converged by panel halving only.** It was not re-run at a higher digit count.
  The digit count is far beyond what is needed: the special functions agree with their identities to
  1e-60.
- **The diagnostic covered only weibull 0.6413 and 1.2.** The panel_c diagnostic and the alternative
  e^B scale are post-hoc and informative only. They do not change the chosen m.
- **No production code or tests were changed, and no pytest was run.** The "values unchanged" claim
  comes from running the in-memory patched copy and from reading the code lines above.
