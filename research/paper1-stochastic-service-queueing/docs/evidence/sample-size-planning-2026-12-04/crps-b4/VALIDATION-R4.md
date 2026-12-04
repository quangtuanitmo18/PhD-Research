# CRPS option b4 — validation for revision 4 (reviewer ruling, item 4), 2026-12-04

**Status: evidence only.** b4 is Category B; nothing is adopted, nothing is committed, and nothing
under `src/`, `analysis/`, `tests/` or `configs/` was touched. All rows are synthetic: TRAIN rows
from `analysis.rehearsal` and SELECTION-style rows from the rehearsal truth, built as in
`bench_b4.py`. No pilot, SELECTION-split or FINAL data was read. The existing files in this folder
were not changed; their SHA-256 values still match `README.md`, checked by set comparison. Every new
file has an `_r4` / `-r4` suffix.

## Verdict

1. **Brute force sides with b4 on all 60 arbitrated rows (4 families × 15).** The largest
   |b4 − brute| is 2.7e-15 s. The largest |current − brute| is 3.5e-13 s (token_linear, lognormal),
   5.6e-13 s (gamma) and 3.7e-10 s (weibull). The current routine stays within its own
   `error_estimate_s` on all 45 non-weibull rows. On all 15 weibull rows it falls outside it.
2. **An arbiter that shares no code with b4 or the brute force confirms the weibull defect in the
   current routine.** For a two-identical-component "mixture" the exact CRPS is the production
   closed form. Against it, the current `crps_mixture` is off by up to **+2.1e-8 s (weibull,
   k = 1.2) while reporting 2.5e-9 s**. That is more than twice the 1e-8 selection cap, and the
   routine raised no error. b4 is within 1e-16 s of the closed form in all 32 cases.
3. **Determinism:** b4 values and error estimates are bit-identical across two separate processes, a
   reversed-order fork pool of 4, and the original benchmark run (100 tasks, 25 rows × 4 families).
4. **Round-off term:** `crps_b4_r4.py` adds 16·ulp(max(|value|, y, 1)), as the current routine does.
   Its estimate now bounds |b4 − brute| in 28 of 28 edge cases; the old estimate did so in 22 of 28,
   failing at y = 2 and y = 30. The values are bitwise unchanged.
5. **Small shapes (k = 1.2, 2, 4; 20 rows each, v4 contract):** b4 needs 0.06–0.29 s per row
   single-process, against 21–156 s per row for the current routine inside the pool. b4 stays within
   5.6e-15 s of brute force and within its own estimate on 120 of 120 rows. The current routine falls
   outside its own estimate on all 60 weibull rows, with errors up to 6.2e-9 s at k = 1.2, and on all
   20 gamma k = 1.2 rows, with errors up to 6.4e-11 s.
6. **Coverage:** every multi-component online mixture the code can build is a common-shape scale
   mixture that b4 covers. Under the v4 contract this was checked on all 12 non-empirical families,
   including `_rho` and `_q`. Only single-component cases (FIXED_LENGTH, empirical) fall outside b4,
   and the current routine already scores those in closed form. A dispatch rule "b4 if covered, else
   current" is therefore complete for v4. Item 4 below gives the details.

Open defects in b4 itself are listed under "Not verified / known b4 limits" below.

## Item 1 — brute force on all four families (M = 1024, v1 contract rows as in the original benchmark)

For each family: the 10 rows with the largest |b4 − current| in `outputs/proto_rows.json` vs
`outputs/current_pool_rows.jsonl`, plus 5 rows drawn from the other 90 with
`random.Random(20261205)`. The brute force (`common_r4.brute2`) works as follows:
- every component goes through the production `distribution_cdf` / `distribution_sf`, with no
  windowing, no gamma table and no closed-form pieces inside the grid;
- it uses composite GK15 in log s on [LO, HI], with F(LO) ≤ 1e-13 and the tail first moment at
  HI ≤ 1e-16;
- it runs at 240 and 480 panels per segment; the column "res_diff" is the difference between the two.

The b4 estimate "(r4)" is the stored estimate plus 16·ulp.

| family | rows | max \|b4−brute\| | max \|current−brute\| | rows where b4 is closer | rows \|current−brute\| > current est | rows \|b4−brute\| > b4 est (r4) | max brute res_diff | brute sides with |
|---|---|---|---|---|---|---|---|---|
| token_linear | 15 | 1.3e-15 | 3.5e-13 | 15/15 | 0 | 0 (old est: 1) | 3e-15 | b4 |
| lognormal | 15 | 2.2e-15 | 3.5e-13 | 15/15 | 0 | 0 (old est: 4) | 2e-16 | b4 |
| weibull | 15 | 5.6e-16 | 3.7e-10 | 15/15 | **15** | 0 (old est: 2) | 1e-16 | b4 |
| gamma | 15 | 2.7e-15 | 5.6e-13 | 15/15 | 0 | 0 (old est: 0) | 3e-15 | b4 |

The largest brute outer-bound term was 1.3e-17. For token_linear, lognormal and gamma both routines
agree with brute force within the current routine's own estimate; b4 is simply about 100 times
closer. For weibull only b4 agrees.

Caveat: the brute force and b4 both integrate with GK15 in log s, so they share the quadrature rule,
although not the code path: brute force has no windowing, no table, other limits and two resolutions.
The closed-form arbiter below shares nothing with either.

### Supporting check: closed-form arbiter (`closed_form_arbiter_r4.py`, v4 contract)

The input is (comp, comp) with p = (0.5, 0.5), where comp is the heaviest component of the row-0
online mixture. Its exact CRPS is `crps_distribution(comp, y)` in closed form. The current routine
takes its adaptive-Simpson mixture path because there are two active pairs. Each family was run at
the fitted shape and at forced k ∈ {1.2, 2, 4}, with 4 values of y each.

| family, k | max \|current − closed\| | current `error_estimate_s` there | max \|b4 − closed\| |
|---|---|---|---|
| weibull 8.30 (fitted) | 3.7e-9 | 1.1e-9 | 1.6e-17 |
| weibull 1.2 | **2.1e-8** (exceeds the 1e-8 cap) | 2.5e-9 | 9.4e-17 |
| weibull 2 | 2.7e-9 | 1.1e-9 | 4.2e-17 |
| weibull 4 | 2.3e-9 | 9.0e-10 | 4.5e-17 |
| gamma 72.2 (fitted) | 8.3e-11 | 8.8e-10 | 5.0e-16 |
| gamma 1.2 | 5.7e-11 | 2.5e-9 | 4.1e-16 |
| gamma 2 | 2.2e-11 | 6.2e-10 | 5.6e-16 |
| gamma 4 | 2.2e-10 | 8.0e-10 | 4.1e-16 |

The current routine's weibull error is about 2.5–8 times its reported estimate, and at k = 1.2 it
breaks the selection cap without raising. Its gamma errors stay within its estimate. The root cause in
`crps_mixture` was not investigated, and fixing it would itself be a change to production code.

## Item 2 — determinism (`determinism_r4.py`)

Rows 0–24 of each family (100 tasks) were run three ways: in-order in two separate interpreter
processes (`seq run1`, `seq run2`), and in reversed order in a fork pool of 4 with chunksize 1
(`pool pool4rev`). In the pool, each worker builds its own gamma table. Both `crps_b4.py` and
`crps_b4_r4.py` were run.

| check | result |
|---|---|
| b4 value bit-identical across the 3 runs | true |
| b4 error estimate bit-identical across the 3 runs | true |
| b4_r4 value and estimate bit-identical across the 3 runs | true / true |
| b4 value bit-identical to the original benchmark (`outputs/proto_rows.json`) | true |
| b4_r4 value bit-identical to the b4 value | true |

Only one machine and one Python (3.12, Apple M4) were tested. Determinism across platforms and
library builds of `math.erfc` / `math.exp` was not tested.

## Item 3 — round-off term (`crps_b4_r4.py`, `edge_r4.py`)

`crps_b4_r4.py` is a copy of `crps_b4.py` with
`roundoff = 16 * math.ulp(max(abs(value), y, 1.0))` added to `error_estimate_s` and included in the
refinement test; `diff` against `crps_b4.py` shows only that change. Edge cases use the row-0 mixture
(L = 64) of each family against brute force.

| y (s) | max \|b4 − brute\| over the 4 families | b4_r4 estimate (min over families) | old estimate (min) | bounded with r4 / old |
|---|---|---|---|---|
| 0 | 1.7e-16 | 3.9e-15 | 3.1e-16 | 4/4 / 4/4 |
| 1e-9 | 1.1e-16 | 3.9e-15 | 3.1e-16 | 4/4 / 4/4 |
| 1e-3 | 1.7e-16 | 3.9e-15 | 3.1e-16 | 4/4 / 4/4 |
| y_row = 0.039 | 1.7e-16 | 3.8e-15 | 2.9e-16 | 4/4 / 4/4 |
| 2 | 1.8e-15 | 7.4e-15 | 2.7e-16 | 4/4 / **1/4** |
| 30 | 7.1e-15 | 5.8e-14 | 1.4e-15 | 4/4 / **1/4** |
| 1000 | 0 | 1.8e-12 | 2.1e-14 | 4/4 / 4/4 |

In total: 28 of 28 bounded with r4, against 22 of 28 with the old estimate (per-row data in
`outputs-r4/edge_r4.json`). The old misses were token_linear, lognormal and weibull at y = 2 and
y = 30; gamma passed because its table term dominates.

Correction to `README.md`: the 6.8e-13 gap it reported at y = 1000 came from the old brute force,
which summed its terms in plain float. The new brute force sums with `math.fsum`, and the gap at
y = 1000 is now 0.

## Item 4 — paths b4 does not cover, dispatch, and occurrence in v4 scoring

Where `crps_mixture` is reached in v4 scoring:
- SELECTION, online: `analysis/main/service_model.py:1738` (`crps_mixture_many`, b1 parallel path)
  and `:1772` (serial path), both `for_selection=True`. Each task comes from
  `online_mixture_components` (`:1727` / `:1769`).
- FINAL, online: `analysis/main/evaluate.py:1263` (`crps_mixture_many`, `for_selection=False`,
  mixtures from `:1254`). Also `evaluate.py:1532–1537`, `:1717–1722` and `:1737–1742` via
  `score_service_observation(..., length_model=...)`, which reaches `service_model.py:1650–1653`.
- With `for_selection=False` the current target is 1e-8 + 1e-7·value
  (`probability_scores.py:907–909`). b4's fixed absolute target of 1e-8 is never looser.

| path | what b4 does | does the current routine handle it? | occurs in v4 SELECTION / FINAL online scoring? | under "b4 if covered, else current" |
|---|---|---|---|---|
| Mixed-shape or mixed-kind mixture | `NotImplementedError("prototype requires a common family and shape")`, `crps_b4.py:200` (`:195` for a non-lognormal/gamma/weibull kind) | yes, general adaptive Simpson | **no.** `service_distribution_spec` takes the shape from `model.dispersion` only, never from N or rho (`service_model.py:1236–1256`); token_linear uses a fixed σ = 0.15 (`:1242`). The probe found 1 distinct shape in every mixture of all 12 non-empirical families (`outputs-r4/coverage_probe_v4_r4.json`) | current (unreachable today) |
| FIXED_LENGTH | would accept a 1-component input, but it is never needed | the length pmf is a point mass at M (`length_model.py:399–400`), so there is 1 component, and `crps_mixture` → `crps_distribution` closed form (`probability_scores.py:800–807`) | **yes:** `configs/nvidia-campaign-v4-main.toml` has FIXED_LENGTH cells (lines 95, 109, 123, 137) | current (already closed form, no quadrature) |
| Oracle path (`length_model=None`) | not used | `crps_distribution` closed form (`service_model.py:1655–1663`; SELECTION `:1784`; FINAL `evaluate.py:1521–1526`, `:1706–1712`, `:1728–1733`) | yes, but it never calls `crps_mixture` | unchanged (not a mixture) |
| `*_rho`, `*_q`, `*_rho_q` families | **covered.** rho and Q move only the location; the shape is unchanged. Under the v4 contract all 9 variants gave 1,024 components, one shape, \|b4 − brute\| ≤ 1.7e-16 (rows 0 and 3) | yes | `*_rho` are v4 candidates (`service_model.py:103–109`, `_COMPLEXITY_RANK`; spec `docs/plans/2026-11-14-paper1-v4-model-layer-spec.md:226–229`); which families enter is decided by the `families` argument at `service_model.py:1924`, not checked here | b4 |
| Empirical family | `NotImplementedError("prototype covers lognormal/gamma/weibull")`, `crps_b4.py:195` | `online_mixture_components` returns one empirical spec (`service_model.py:1579–1580`), then the exact finite-support path (`probability_scores.py:800–807` → `_crps_empirical_sorted`) | possible as a SELECTION candidate (`_COMPLEXITY_RANK["empirical"]`, `service_model.py:95`) | current (exact, no quadrature) |
| σ = 0 lognormal | `NotImplementedError("sigma = 0 not covered")`, `crps_b4.py:203` | yes, via the point-limit branches | **no.** σ = max(floor, dispersion) with floor 0.05 (`service_model.py:1236–1237`, `:862–872`); token_linear uses σ = 0.15 | current (unreachable today) |
| Small shapes (k near 1) | covered numerically and tested at k = 1.2, 2, 4 (item 5). Not tested below 1.2 | yes, but with a weibull bias outside its estimate (item 5, arbiter) | **possible.** The fit clamp (`service_model.py:929–933`) allows gamma CV ≤ 2.0, so k ≥ 0.25, and weibull b ≤ 2.0/(π/√6) = 1.56, so k ≥ 0.64. The rehearsal fits give k = 72.2 (gamma) and 8.3 (weibull) | b4. **Check k ∈ [0.25, 1.2) before adoption** |
| Point or empirical multi-component input (`probability_scores.py:808–829`) | `NotImplementedError` | yes, exact | no: online mixtures are never point/empirical with more than one component (`service_model.py:1579–1590`) | current (unreachable today) |

Dispatch rule proposed for a record: use b4 when there are at least 2 active components, all of one
kind in {lognormal, gamma, weibull}, with one common shape > 0. Otherwise call the current
`crps_mixture`. In v4 every multi-component online mixture meets the b4 condition. The fallback is
reached only by single-component inputs, which the current routine already handles in closed form,
or by inputs the online path cannot produce.

The supporting run `coverage_probe_r4.py` was done under both contracts:
- v1 contract: the `_rho` fits are refused ("requires an analysis contract … v2").
- v4 contract: the E1 TRAIN rows carry no `rho_target`, so the probe attaches a synthetic one
  (0.40/0.60/0.80/0.92 by row index) for the `_rho` fits. Those fits test the structure only, not
  the model.

## Item 5 — small shapes (`small_shape_r4.py`, v4 contract, forced shapes)

Weibull and gamma were fitted on rehearsal TRAIN rows under `v4_contract()`, and then the shape was
forced via `dataclasses.replace(model, dispersion=…)`: gamma dispersion = k^-1/2, weibull dispersion
= 1/k. The location weights stay as fitted. Rows 0–19 were used, at M = 1024.

The three phases ran one after another, never at the same time:
- A: b4_r4, single process;
- B: the current `crps_mixture(for_selection=True)` in a fork pool of 8, wall time 1,104 s;
- C: brute force in a fork pool of 8.

| family | k | rows | b4 s/row, single process (mean; max) | current s/row in pool of 8 (mean) | current failures | max \|b4−brute\| | max \|current−brute\| | rows \|b4−brute\| > b4 est | rows \|cur−brute\| > cur est | b4 est max | current est max |
|---|---|---|---|---|---|---|---|---|---|---|---|
| weibull | 1.2 | 20 | 0.056; 0.062 | 20.7 | 0 | 4.7e-15 | **6.2e-9** | 0 | **20** | 1.0e-14 | 5.8e-10 |
| weibull | 2 | 20 | 0.059; 0.078 | 22.1 | 0 | 4.4e-15 | 6.3e-10 | 0 | **20** | 8.4e-15 | 8.1e-11 |
| weibull | 4 | 20 | 0.060; 0.082 | 22.9 | 0 | 2.0e-15 | 4.5e-10 | 0 | **20** | 7.8e-15 | 4.1e-11 |
| gamma | 1.2 | 20 | 0.212; 0.288 | 155.5 | 0 | 5.6e-15 | 6.4e-11 | 0 | **20** | 1.1e-10 | 5.9e-12 |
| gamma | 2 | 20 | 0.181; 0.238 | 102.5 | 0 | 2.7e-15 | 7.9e-13 | 0 | 0 | 4.9e-11 | 1.7e-10 |
| gamma | 4 | 20 | 0.157; 0.193 | 106.5 | 0 | 3.1e-15 | 1.6e-14 | 0 | 0 | 2.0e-11 | 4.0e-13 |

- The brute-force resolution difference was ≤ 7e-16 throughout.
- Gamma tables were built once per k. At k = 1.2: 17,666 cells, max midpoint error 7.0e-14, built in
  0.063 s. At k = 2: 15,306 cells, 4.7e-14, 0.048 s. At k = 4: 12,666 cells, 3.4e-14, 0.042 s.
- No b4 row needed a refinement and no row failed.
- The b4 error estimate for gamma at small k (up to 1.1e-10) is dominated by the conservative table
  term; the true error is about 1e-15.
- Speed-up: the times are not like-for-like. The current routine's times are in-pool; the original
  benchmark measured single-process times at about 0.58× the in-pool times. On that basis the
  single-process speed-up is roughly 210–220× for weibull and 330–430× for gamma. This is an
  inference; the current routine was not timed single-process at small shapes.

## Not verified / known b4 limits

- Shapes below k = 1.2. The fit clamp allows gamma k ≥ 0.25 and weibull k ≥ 0.64. The gamma table's
  halving loop stops at h = w/8192 even if the 1e-13 midpoint target is not met; the measured error
  still enters the budget, so the estimate stays honest, but the routine may then refine and raise.
- The gamma table and truncation terms scale with max(e^B, y), although the integrand on (e^B, y) is
  exact. With the measured table error, the gamma estimate would pass 1e-8 for y above roughly
  3.6e4 s and trigger futile refinements ending in `RuntimeError`. The fix is to scale these terms by
  e^B. It was not made here, because the task allowed only the round-off change. Service times in v4
  are far below that.
- The 100-row timing benchmark (`README.md`) used the v1 `AnalysisContract()`, as `freeze_bench.py`
  does. Under v4 only the coverage probe (structure, accuracy vs brute force, 26 mixtures) and the
  item-5 small-shape run were done. A v4-contract timing at the fitted shapes was not run.
- Real (pilot or campaign) data; caps other than 1024; platforms other than this M4 with Python 3.12.
- Root cause of the current routine's weibull bias.
- No test added and the test suite not run. `ruff check` on the new scripts reports style findings
  only (SIM115, RUF100, I001, ISC004, RUF046, one unused local in the copied routine).

## Commands (from `research/paper1-stochastic-service-queueing/`)

```bash
PY=/Users/quangtuan/Workspace/University/PhD/research/paper1-stochastic-service-queueing/.venv/bin/python
D=docs/evidence/sample-size-planning-2026-12-04/crps-b4
$PY -I -B $D/brute_compare_r4.py "$PWD" $D/outputs-r4/brute_compare_r4.json 8 | tee $D/outputs-r4/brute_compare_r4.log  # ~3 min
$PY -I -B $D/determinism_r4.py "$PWD" seq run1
$PY -I -B $D/determinism_r4.py "$PWD" seq run2
$PY -I -B $D/determinism_r4.py "$PWD" pool pool4rev
$PY -I -B $D/determinism_r4.py "$PWD" compare | tee $D/outputs-r4/determinism_r4.log
$PY -I -B $D/edge_r4.py "$PWD" $D/outputs-r4/edge_r4.json 8 | tee $D/outputs-r4/edge_r4.log
$PY -I -B $D/coverage_probe_r4.py "$PWD" $D/outputs-r4/coverage_probe_v4_r4.json 8 v4 > $D/outputs-r4/coverage_probe_v4_r4.log
$PY -I -B $D/coverage_probe_r4.py "$PWD" $D/outputs-r4/coverage_probe_v1_r4.json 8 v1 > $D/outputs-r4/coverage_probe_v1_r4.log
$PY -I -B $D/small_shape_r4.py "$PWD" $D/outputs-r4 8 20 > $D/outputs-r4/small_shape_r4.log 2>&1  # ~25 min
$PY -I -B $D/closed_form_arbiter_r4.py "$PWD" $D/outputs-r4/closed_form_arbiter_r4.json | tee $D/outputs-r4/closed_form_arbiter_r4.log
$PY -I -B $D/summarize_r4.py $D/outputs-r4 | tee $D/outputs-r4/summary_r4.md
```

## SHA-256 of the new files (this file excluded)

| file | sha256 |
|---|---|
| crps_b4_r4.py | 25c50121f60a18b993738144a9b35ce63367c251398b89f5f70b491954532acb |
| common_r4.py | a0648617af5ad0d0cdd506d73cda0abf6d72e611070f487e1e478db8799f5add |
| brute_compare_r4.py | ab33a7cd957c7aa4e4e4dc551e8ec62148c5f7473a0192baa187fd6e8f672497 |
| determinism_r4.py | d055f934bbc575e060e089ccc5765943650e7160a99a2f61fb4f099f2cd07381 |
| edge_r4.py | 79a938db3cf44fb5923ccf87015bacbde9e6824767181f6fc69dd8ac6271373e |
| coverage_probe_r4.py | d8915a3456b80b1cd8c3c1249d40f9512c7b13abd71ff50665f69931d90cfdc1 |
| small_shape_r4.py | 7157c8ce3b6a6cc6ba0ba3300d8032a43b81e946e64e24fb3d6eb0f805d7c3df |
| closed_form_arbiter_r4.py | 57a76c78cfc9e37749be1490cfe7b689cf590a4b31f95756cf8ad62be1d89276 |
| summarize_r4.py | 7e3fb9c5a744aab3b1aeb020bca2f4c1932f685af859c0463437d17242456c76 |
| outputs-r4/brute_compare_r4.json | 1814407d998d39a3b050ca0b2e3a4196cb7d284185fd704c9b240bc2fe2e8347 |
| outputs-r4/brute_compare_r4.log | 7a65daca55eee8068f93289ca9f6c63e34f7143bf9800ec8ac817628c4394916 |
| outputs-r4/closed_form_arbiter_r4.json | 4e38ca39f6d643bb135fb20aeff7119676025312bc1f0247d700cd4afc5d01d8 |
| outputs-r4/closed_form_arbiter_r4.log | 844c0246687cf35db585d055c37d0cc7c3650f3196522a2f44f93012718687ee |
| outputs-r4/coverage_probe_v1_r4.json | 660696ec4722602726d18ab32932bd32134e2630f1316d3ed70d202a7efd1dcb |
| outputs-r4/coverage_probe_v1_r4.log | fe43b7f3194e515a33945f62269327bb8223ab55b9af2d96b725ddd087b0e313 |
| outputs-r4/coverage_probe_v4_r4.json | d80cdc8dbc712036f49783916521e0b3ed725af28523fa176e6c42284364f8b1 |
| outputs-r4/coverage_probe_v4_r4.log | be24fa9820d1d213319c8fa35e96e51616d46c65e3d9c4f3fc901780a683c633 |
| outputs-r4/det_pool4rev.json | a894992fb5e24cc804db3bed6f474b56266a26d3d401e2a0f5ab72dccd9589d0 |
| outputs-r4/det_run1.json | f505edbed6b56e44181d1392cde36b28dd3d117a92663147884af35c95d3ac14 |
| outputs-r4/det_run2.json | 00a8cdaa39ce046bb8dc85b3d4eb91b41069592eb08da3dad8ebef5586954611 |
| outputs-r4/determinism_r4.json | 136d9e5619fe70ff9ddf38dfbcb752e28f4a250061d653f3948065a8e71dc5d7 |
| outputs-r4/determinism_r4.log | 48d310c1c4cb84d8b3fc87d00dc039d761313c7d4cd139d802f7df5e7245d273 |
| outputs-r4/edge_r4.json | 1a50db11c92f973c0697f1fa8d6cfdb8041b2597c36eed36584ed48ca5e71c2e |
| outputs-r4/edge_r4.log | 74db034605656e9906889b8b27e48e2e644b077ac9b4ffcb49d20bdda783c3a8 |
| outputs-r4/small_shape_proto_r4.json | 7b3e257d870996fb2d971515410c17435eaf2ff5220f2da65e2b282f1aa9c540 |
| outputs-r4/small_shape_current_r4.jsonl | e6455a319914a5d2cb8b2fa8cebe0703e28883be0d79858b9e035ebc778b6ea5 |
| outputs-r4/small_shape_brute_r4.json | 6dab44a1bb752446c2daa384e72d56893e6c431f2b81d0666cc7c7a53ac46bef |
| outputs-r4/small_shape_r4.log | 5e0027883883dfc9eca9d9b22e15301df73ef167df86dd67ae0e28fc7424b535 |
| outputs-r4/summary_r4.json | 4af21c51b5ffb1fa402f662160d5093c4621ff9ac00b8b1b1ec363890b8bdb7e |
| outputs-r4/summary_r4.md | f9ee81f636914329125891559662768624aa9f1b3024405592f2ebfec77b3148 |
