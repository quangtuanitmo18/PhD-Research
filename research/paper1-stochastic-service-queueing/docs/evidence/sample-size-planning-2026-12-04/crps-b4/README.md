# CRPS option b4 — prototype and benchmark (2026-12-04)

**Status: PROTOTYPE, evidence only. Not adopted, not wired into `analysis/main`, nothing committed.**
b4 is Category B in `docs/decisions/2026-11-13-paper1-crps-runtime.md` §3 ("b2 / b4: not now");
adopting it needs a decision record and the researcher's sign-off first. Synthetic rehearsal data
only (`analysis.rehearsal` truth); no pilot, SELECTION-split or FINAL data was read.

## Verdict

On 100 synthetic SELECTION-style rows per family at cap M = 1024, the prototype gives the same online
CRPS as the current `crps_mixture(..., for_selection=True)` to within 5.6e-13 s (token_linear,
lognormal, gamma) and 3.7e-10 s (weibull), about 250–1050 times faster single-process.
The weibull gap is an error in the **current** routine, not in the prototype: an independent brute-force
reference agrees with b4 to ≤ 1e-15 s and puts the current routine at a constant +3.657e-10 s, about
12 times its own `error_estimate_s` (see "Finding" below). All differences are below the selection cap
of 1e-8 s.

## Method (`crps_b4.py`)

CRPS(F, y) = ∫₀^y F(s)² ds + ∫_y^∞ S(s)² ds, where F = Σ p_N F_N is the online mixture and S = 1 − F.
In every online mixture that `online_mixture_components` builds, all components share the family and
the shape. `service_distribution_spec` holds sigma, or k = 1/CV² (gamma), or k = 1/b (weibull)
constant, and only the scale depends on N. So the mixture is a **scale mixture**. In t = log s every
component is the same base CDF G, shifted by m_N:

| family | m_N | G(v) |
|---|---|---|
| lognormal / token_linear | mu_N | Φ(v/σ) = ½ erfc(−v/(σ√2)) |
| gamma (k, θ_N) | log θ_N | P(k, e^v) (regularised lower incomplete gamma) |
| weibull (k, λ_N) | log λ_N | 1 − exp(−e^{kv}) |

The integral is taken in t (ds = e^t dt) on a **fixed composite Gauss–Kronrod 7/15 grid**. Panels are
uniform with width h = 0.5·w_G, where w_G is half the 16 %–84 % width of G. One extra breakpoint sits
at log y, where the integrand has its kink. Three devices make it fast:

1. **Windowing (exact to 1e-17).** Outside [v_lo, v_hi], G equals 0 or 1 to within 1e-17. For example,
   ½ erfc(8.5/√2) < 1e-17. Components are sorted by m_N. At each node, only the components inside the
   window are evaluated. The others enter through prefix and suffix sums of their weights.
2. **Closed-form outer pieces.** Outside the support [A, B] = [min m + v_lo, max m + v_hi], the
   integrand is exactly e^t or 0 up to the 1e-17 truncation. These pieces are integrated analytically,
   which covers y = 0 and y far outside the support.
3. **Gamma only: a cubic-Hermite table of G(v)**, built once per shape k and cached. Its values come
   from the production `regularized_gamma_pq`, and its slopes from the exact log-scale density
   x^k e^{−x}/Γ(k). The step is halved until the maximum error at **every cell midpoint**, checked
   against `regularized_gamma_pq`, is ≤ 1e-13. At k = 72.18 this gave h = 2.3e-4, 9,331 cells,
   a maximum midpoint error of 3.5e-14 and a build time of 0.075 s.

The tail bound and `regularized_gamma_pq` are imported read-only from `analysis.main.probability_scores`.
The GK15 constants are the QUADPACK qk15 values. A self-check confirms that K15 integrates x^d exactly
for d ≤ 22 and G7 for d ≤ 13, with a maximum error of 1.1e-16 (`meta.json`).

### Error budget (absolute, seconds; returned as `error_estimate_s`)

| term | definition |
|---|---|
| quad | Σ over panels \|K15 − G7\|. Conservative: it bounds the G7 error, and the more accurate K15 value is the one used |
| tail | Σ p_N E[X_N 1{X_N > e^B}] (production `distribution_tail_first_moment`, the same bound as the current routine) |
| trunc | 2·1e-17·max(e^B, y) (window truncation) |
| table | 2·(4·max midpoint error)·max(e^B, y) (gamma only; the factor 4 is a safety margin for points that are not midpoints) |

Target: total ≤ 1e-8 s, the current `selection_abs_cap_s`. If the total is above the target, h is
halved, at most 4 times, and then the routine raises. In the benchmark no row needed a refinement.
The largest prototype estimates were 1.1e-15 (lognormal family), 9.9e-16 (weibull) and 4.1e-12 (gamma).
The gamma figure is dominated by the conservative table term; the brute-force check below shows a true
error of about 1e-15.

## Results (Apple M4, 10 cores, macOS, Python 3.12.x from the main `.venv`, 2026-12-04 17:46–18:54)

Rows: 100 per family, built exactly as `scripts/freeze_bench.py` builds them. The generator is
`random.Random(20261204)`; L cycles through 64/256/1024/4096; the length family cycles through F1–F5;
N and S are drawn from the rehearsal truth; M = 1024. The rows are the same for all four families.
Every mixture has 1,024 components.

What ran in parallel: the prototype ran **single-process** on all 400 (family, row) pairs, alone on the
machine (phase 1). The current routine ran single-process on rows 0–3 of each family (phase 2, 16 calls,
alone). It then ran on all 400 pairs in a **fork pool of 8 processes** (phase 3), and its values and
`error_estimate_s` are taken from there. The phase-2 values equal the phase-3 values bitwise for the
16 overlapping pairs. All timings cover the CRPS call only; building the components is excluded.

| family | rows compared | current s/row, single process (n = 4) | current s/row inside pool of 8 | prototype s/row, single process (mean; first call) | speed-up vs current single / vs in-pool | max abs diff (s) | max rel diff | current `error_estimate_s` max (median) | prototype `error_estimate_s` max | rows with \|diff\| > current estimate |
|---|---|---|---|---|---|---|---|---|---|---|
| token_linear | 100 | 19.2 | 32.5 | 0.019; 0.019 | 1000× / 1690× | 3.5e-13 | 1.4e-12 | 3.7e-12 (2.5e-12) | 1.1e-15 | 0 |
| lognormal | 100 | 20.3 | 33.3 | 0.019; 0.019 | 1054× / 1731× | 3.5e-13 | 1.1e-12 | 3.5e-12 (3.3e-12) | 9.4e-16 | 0 |
| weibull | 100 | 13.7 | 23.9 | 0.054; 0.054 | 254× / 441× | 3.7e-10 | 1.5e-09 | 3.0e-11 (1.6e-11) | 9.9e-16 | 100 |
| gamma | 100 | 105.2 | 182.9 | 0.109; 0.185 (includes the table build) | 966× / 1680× | 5.6e-13 | 3.5e-12 | 3.4e-11 (2.4e-11) | 4.1e-12 | 0 |

- The current routine never failed on these rows (0 `CrpsNumericalError`). The pool wall time was
  3,416 s for 400 rows.
- The speed-up "vs current single" is the fair like-for-like figure. The single-process mean of the
  current routine rests on only 4 rows per family (one per L). The in-pool figure is inflated by
  contention among the 8 workers.
- The 400 prototype calls took about 20 s in total, against about 57 min for the current routine
  in the pool. For 500 rows per run (b3), b4 would cost roughly 10–55 s per run and family
  single-threaded. This is an inference from the means above, not measured on a run.

### Finding: the current routine's weibull value is biased by +3.66e-10 s, above its own error estimate

On all 100 weibull rows, the current value exceeds the b4 value. `weibull_check_b4.py` ran an
independent brute-force reference on the 10 rows with the largest gap; all of them are L = 4096 rows.
The reference uses the production `distribution_cdf` / `distribution_sf` on every component, with no
windowing and no table, on a fine fixed GK15 grid of 240 panels per segment in log s.

- b4 − brute: ≤ 1.0e-15 s
- current − brute: +3.6573e-10 s on all 10 rows, nearly constant across y
- the current routine's `error_estimate_s`: 2.97e-11 s on those rows

So the current routine's error estimate understates its weibull error by about 12 times. The bias is
still 27 times below the 1e-8 selection cap. Root cause not investigated. Because the bias barely
moves with y, it seems tied to the mixture rather than to y; one candidate is a panel near the
weibull landmarks where adaptive Simpson stops early. This needs its own look before anyone relies on
the current routine's `error_estimate_s` as a certified bound.

### Edge cases (`edge_b4.py`, row 0 mixture, L = 64, all four families, brute-force reference as above)

y ∈ {0, 1e-9, 1e-3, y_row = 0.039, 2, 30, 1000} s. The largest |b4 − brute| was 1.6e-15 for y ≤ 2,
8.5e-14 at y = 30 and 6.8e-13 at y = 1000. At y = 30 and y = 1000 the gap is floating-point roundoff
from adding (y − e^B). **The prototype's `error_estimate_s` has no roundoff term**, so at y = 1000 it
reports 2e-14 against an actual 6.8e-13. The current routine adds 16·ulp(max(value, y, 1)); b4 must
add the same term before any adoption. The values are unaffected.

## Reproduce

From `research/paper1-stochastic-service-queueing/` (in this worktree). `PY` is the main checkout's venv:

```bash
PY=/Users/quangtuan/Workspace/University/PhD/research/paper1-stochastic-service-queueing/.venv/bin/python
D=docs/evidence/sample-size-planning-2026-12-04/crps-b4
PYTHONDONTWRITEBYTECODE=1 $PY -I $D/bench_b4.py "$PWD" $D/outputs 100 8 4 > $D/outputs-bench.log 2>&1  # ~57 min
$PY -I $D/summarize_b4.py $D/outputs            # table + outputs/summary.json
$PY -I $D/edge_b4.py "$PWD" $D/outputs/edge_cases.json       # ~1.5 min
$PY -I $D/weibull_check_b4.py "$PWD" $D/outputs              # ~1 min
```

## Files and SHA-256

| file | sha256 |
|---|---|
| crps_b4.py | fd9b012efbdfd306199b34ef3d04f367d8d7efec1208a64e9add5bc76e8c33ea |
| bench_b4.py | ed67ac1dff4de2f3cfaf451eb326ca1c396011899291fac3e2a6a02ccdf7ee8a |
| summarize_b4.py | 2f9476596758e9a73dcd8ce8852b07bd18652195441f35648e5299f0fe70ba48 |
| edge_b4.py | 12cb3f74d017dec6e3cb19d562fa00a9c3e610e6505f7f11678265d751ebccf6 |
| weibull_check_b4.py | 9a88b929d01a7cd63e0aa761a4ffea6138c9fc6f3ec2744f1e31eeb67ce04391 |
| outputs-bench.log | 9be4b3bee9785ac6371fac3378c8c5016d5cc20c0f70ec612a8292eb3f10897e |
| outputs/proto_rows.json | 1143b3992e8c8bd1a454f2dab1906879d04ca3ad8b1a65b1ed1cc646d7be3099 |
| outputs/current_single_rows.json | 3c0bea8625c087ff7347510b5fff5806fc0eb8d2e87a2064bda155cf7f25b3f4 |
| outputs/current_pool_rows.jsonl | a4bbd432ffd712a8883a8a3fca2723859875f81450c0dd1f9a7cbd293cadf900 |
| outputs/meta.json | b31a1831fcda2a8a105ce96e60b35115b70f7e13db5863d818b7b937811ec59a |
| outputs/summary.json | 968e84aa9eca2a3b1133480fb059d42c75c4ac14e1dbce14b4bc190ed3a4eda6 |
| outputs/edge_cases.json | 219622a22187e1d42db19c9f6f7ba043ff9fc2fb16f40ca723341a9f81b6532b |
| outputs/weibull_arbiter.json | 517113d8b1a5e16357e3320447ae61bae478d79fc3beaffefcffa2ba02078b44 |

`ruff check` on these scripts reports style findings only: SIM115 open() without a context manager,
RUF100, one unused local `nc` and two redundant int() casts. They were left as is so that the hashes
match the code that produced the outputs.

## Not verified

- Real data, either pilot or main campaign. Everything here uses the synthetic rehearsal truth and a
  single fitted model per family: σ = 0.118 (lognormal), σ = 0.15 (token_linear), k = 72.2 (gamma) and
  k = 8.3 (weibull). Small shapes, which give heavy left tails, were not exercised: weibull k near 1
  and gamma k near 1 give wide windows and large gamma tables, and therefore more cost.
- Other caps (M ≠ 1024), the oracle path, `FIXED_LENGTH` mode, the rho-conditioned families and mixtures
  whose components differ in shape. For the last case the prototype raises `NotImplementedError`; it
  has no general fallback.
- σ = 0 lognormal (point masses) and the empirical family (not covered; the current closed-form paths
  already handle them).
- y = 0 and y far in either tail: checked only on one mixture per family, against brute force rather
  than against the current routine. The missing roundoff term in the error estimate is noted above.
- The current routine's single-process time rests on only 4 rows per family. The gamma table's error
  bound is measured at cell midpoints with a 4× margin, not proven analytically.
- Root cause of the current routine's weibull bias.
- Determinism across machines and Python versions: only Python 3.12 on this M4 was run.
- No test was added and the test suite was not run. Nothing under `src/`, `analysis/`, `tests/` or
  `configs/` was touched.
