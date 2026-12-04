# CRPS b4 routine (item 16) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Port the validated b4 online-CRPS prototype into `analysis/main/probability_scores.py` with the signed dispatch rule ("b4 if covered and its estimate ≤ 1e-8, else current"), a per-row routine id, resume-cache separation, per-family fallback counts in every selection and FINAL report, and the tests of record §7/§8.
**Architecture:** b4 lives in `probability_scores.py` beside `crps_mixture` (which stays bit-identical as the current routine and the fallback). A new `crps_mixture_dispatch` selects the routine from an *implementation id*: the legacy `CRPS_IMPLEMENTATION_VERSION = "paper1-crps-scorer-v2"` always calls `crps_mixture`; the new `CRPS_IMPLEMENTATION_VERSION_B4 = "paper1-crps-scorer-v3-b4"` applies the dispatch rule. The id is chosen by `select_service_family_v4` (default b4), written into `SelectionReport.crps_implementation_version` (already in the manifest and the freeze receipt), and read back by `evaluate_final`, so FINAL always scores with the routine the freeze used and every pre-v4 manifest, golden and rehearsal stays byte-identical.
**Tech Stack:** Python 3.12, standard library only (`math`, `bisect`), pytest; existing `analysis/main` CRPS stack.
**Spec:** `docs/decisions/2026-12-04-paper1-crps-b4-record.md` (SIGNED rev 2: §2 routine and error budget, §3 coverage and dispatch, §6, §7 code and tests, §8 points 1–4); `docs/decisions/2026-12-04-paper1-main-sample-size-draft.md` (SIGNED rev 4: §6D.11 item 16, §6D.12 item 6). Prototype of record: `docs/evidence/sample-size-planning-2026-12-04/crps-b4/crps_b4_r5.py` (SHA-256 `cde8c66c4a5b46da2e4b12de19fb0ff2227f1bbec399970e51c5b791bc4b8274`, VALIDATION-R5.md:314); references `common_r4.py` (brute force), `closed_form_arbiter_r4.py`, `edge_r5.py`, `tiny_shape_r5.py`, `fallback_r5.py`.

## Global Constraints

- Code is authorized by the signed records above for exactly item 16 of §6D.11; nothing else. Category B: implement only what the b4 record says (§2 routine, §3 dispatch, §7 code and tests, §8 points).
- Execution branch: `feature/paper1-main-campaign-code`, cut from commit `63302b6` in a new worktree `.worktrees/paper1-main-campaign-code` (the executor creates it). Never push to main, never merge.
- No GPU runs, pod rentals, image builds or any billable action (item 12, image + T9, is excluded and needs separate approval).
- Never modify frozen releases (`outputs/releases/...`), historical bundles, raw data or existing evidence bundles (the prototype under `docs/evidence/.../crps-b4/` is read and imported by a test, never edited). No new config files; `configs/nvidia-campaign-v4-*.toml` are not touched by this plan.
- Never change expected test values to make a test pass; a test whose expected value changes because a SIGNED record changed it cites that record in the test. Known baseline failures use `@pytest.mark.xfail(strict=True, reason=...)`.
- TRAIN / SELECTION / FINAL isolation; tests use synthetic data only. The DEV cross-check tool (Task 7) refuses any row whose split is not SELECTION and is not run by this plan.
- Test command (from the Paper 1 dir): `PYTHONDONTWRITEBYTECODE=1 /Users/quangtuan/Workspace/University/PhD/research/paper1-stochastic-service-queueing/.venv/bin/pytest -q --tb=short -p no:cacheprovider --basetemp=/private/tmp/p1-pytest-$(date +%s) <tests>`; in a worktree add `PYTHONPATH=src:.` if imports fail. Lint: `/Users/quangtuan/Workspace/University/PhD/research/paper1-stochastic-service-queueing/.venv/bin/ruff check <files>`; `git diff --check`.
- Test cadence: per commit run the affected test files plus guard/pin tests; the full suite (~2 350 tests, minutes) only at the gate before the image.
- Commit messages in English, ending with the trailer line `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.
- After code changes run `graphify update .` from the worktree root.
- Values copied from the record: selection cap `selection_abs_cap_s = 1e-8` (`probability_scores.py:145`, unchanged); truncation `1e-17`; GK 7/15 in t = log s, panel width `0.5 ×` base half-width, breakpoint at log y; gamma cubic-Hermite table target `1e-13` (measured midpoint error × 4 in the budget); round-off `16 · ulp(max(value, y, 1))`; trunc term `4e-17 · e^B`, table term `2 · eps_tab · e^B`, tail term doubled when `y ≥ e^B`; fit clamps gamma k = 0.25, weibull k = 0.6413; test tolerance 1e-8 s.
- b4 target per call = `min(policy.abs_tol_s, policy.selection_abs_cap_s)` (= 1e-8 under the default policy; the record's "fixed 1e-8"; never looser than the FINAL target `1e-8 + 1e-7·value`, `probability_scores.py:907-909`).
- `crps_mixture` (`probability_scores.py:758-924`) keeps its numerics bit-identical; only its input validation is extracted into a helper (Task 3), pinned by a regression test.
- `CRPS_IMPLEMENTATION_VERSION` (`probability_scores.py:12`) keeps the value `"paper1-crps-scorer-v2"`; `analysis/rehearsal/` and `select_service_family`'s default stay on it.

## Review Focus

1. **Byte-identity of every pre-v4 output.** Golden `tests/analysis/fixtures/t9_v2_report_golden.json` pins `"paper1-crps-scorer-v2"` (via `evaluate.py:3234`) and the report bytes; rehearsal (`analysis/rehearsal/pipeline.py:255`) uses `select_service_family`. New diag/report keys must appear only under the b4 implementation id. Test: Task 5 `test_legacy_selection_diag_keys_unchanged` and Task 6 `test_legacy_final_report_has_no_routine_keys`, plus re-running `test_t10_t9_manifest_produces_byte_identical_v2_report` and `test_selection_and_final_report_identical_with_b1` in Tasks 5–6.
2. **Resume store mixing.** `_CrpsStore` (`probability_scores.py:1146-1178`) loads any line whose key matches; a v2 line must never be served to a b4 task or the reverse, and an old line without `routine_id` must load as `"current"`. Test: Task 4 `test_store_never_mixes_implementations` and `test_old_store_line_loads_as_current`.
3. **The round-6 retry silently disabled.** `select_service_family` retries with a 10× tighter policy only if `"adaptive_simpson_mixture"` is in the family's methods (`service_model.py:2091-2094`); b4 rows carry a new method name. Test: Task 5 `test_round6_retry_fires_for_b4_rows`.
4. **FINAL scored with a different routine than the freeze.** The routine must come from the frozen manifest, not from a code default; an unknown id must be refused at manifest load. Test: Task 5 `test_payload_rejects_unknown_crps_implementation`, Task 6 `test_final_uses_manifest_routine`.
5. **Shapes the evidence never tested.** Evidence covers the lower fit clamps and fitted shapes, not the upper clamps (gamma k = 400, weibull k = 25.65, lognormal σ = 0.05 and 2.0; bounds `service_model.py:862-871`). Test: Task 2 includes them; a failure there is a finding to report (record §3 coverage claim), not a tolerance to tune.

---

### Task 1: b4 routine core (port of `crps_b4_r5.py`)

**Files**
- Modify: `analysis/main/probability_scores.py` — new section after `crps_from_cdf` (ends `:1080`) and before the b1 block header (`:1083`).
- Test (create): `tests/analysis/test_crps_b4.py`

**Interfaces**
- Consumes: `DistributionSpec` (`:55`), `regularized_gamma_pq` (`:237`), `distribution_tail_first_moment` (`:413`), `CrpsNumericalError` (`:27`).
- Produces:
  - `class B4BudgetExceeded(CrpsNumericalError)`
  - `@dataclass(frozen=True, slots=True) class B4Result: value_s: float; error_estimate_s: float; quad_err_s: float; tail_bound_s: float; trunc_bound_s: float; table_bound_s: float; roundoff_s: float; upper_s: float; panels: int; nodes: int; component_evals: int; refinements: int; h: float`
  - `def b4_covers(components: Sequence[DistributionSpec], probabilities: Sequence[float]) -> bool`
  - `def crps_b4(components, probabilities, y_obs: float, *, target_abs_s: float = 1e-8, panel_c: float = 0.5) -> B4Result`
  - constants `B4_TRUNC_EPS = 1e-17`, `B4_PANEL_C = 0.5`, `B4_MAX_REFINE = 4`, `B4_TABLE_TOL = 1e-13`, `B4_METHOD = "b4_gk7_15_log_scale_mixture"`; private `_B4_NODES`, `_B4GammaTable`, `_B4_GAMMA_CACHE: dict[float, _B4GammaTable]`, `_b4_gamma_table(k)`, `_b4_quantile_halfwidth(cdf, lo, hi)`, `_b4_prepare(...)`, `b4_gk15_selfcheck() -> float`.

- [ ] **Step 1: write failing tests** in `tests/analysis/test_crps_b4.py`:
  ```python
  PROTO = PAPER1 / "docs/evidence/sample-size-planning-2026-12-04/crps-b4/crps_b4_r5.py"
  PROTO_SHA = "cde8c66c4a5b46da2e4b12de19fb0ff2227f1bbec399970e51c5b791bc4b8274"  # VALIDATION-R5.md:314

  def _scale_mix(kind, shape, n=16, centre=0.0, spread=1.2, seed=7):
      # n components, common shape, log-locations centre + spread*(j/(n-1) - 0.5), weights ∝ exp(-0.15 j)
      # lognormal: (mu_j, shape); gamma/weibull: (shape, exp(mu_j))
  SHAPES = [("lognormal", s) for s in (0.05, 0.15, 0.5, 2.0)] + \
           [("gamma", k) for k in (0.25, 1.0, 72.2, 400.0)] + \
           [("weibull", k) for k in (0.6413, 1.2, 8.3, 25.65)]
  YS = (0.0, 1e-3, 0.7, 30.0, 1e6)

  def test_prototype_file_is_the_signed_one():
      assert hashlib.sha256(PROTO.read_bytes()).hexdigest() == PROTO_SHA

  @pytest.mark.parametrize("kind,shape", SHAPES)
  def test_port_is_bit_identical_to_prototype(kind, shape):
      proto = _load_proto()  # importlib.util.spec_from_file_location, module name "crps_b4_r5_proto"
      comps, probs = _scale_mix(kind, shape)
      for y in YS:
          try:
              p = proto.crps_b4(comps, probs, y)
          except RuntimeError:
              with pytest.raises(ps.B4BudgetExceeded):
                  ps.crps_b4(comps, probs, y)
              continue
          r = ps.crps_b4(comps, probs, y)
          for f in ("value_s", "error_estimate_s", "quad_err_s", "tail_bound_s",
                    "trunc_bound_s", "table_bound_s", "roundoff_s", "h"):
              assert getattr(r, f).hex() == getattr(p, f).hex()
          assert (r.panels, r.component_evals, r.refinements) == (p.panels, p.component_evals, p.refinements)

  def test_gk15_selfcheck():
      assert ps.b4_gk15_selfcheck() <= 1e-15

  def test_budget_terms_follow_record_section_2():
      comps, probs = _scale_mix("gamma", 2.0)
      r_in = ps.crps_b4(comps, probs, 0.7)
      e_b = r_in.upper_s
      assert r_in.trunc_bound_s == 4.0 * 1e-17 * e_b
      assert r_in.table_bound_s > 0.0 and r_in.table_bound_s <= 2.0 * 4.0 * 1e-13 * e_b
      assert r_in.roundoff_s == 16.0 * math.ulp(max(abs(r_in.value_s), 0.7, 1.0))
      r_big = ps.crps_b4(comps, probs, 2.0 * e_b)          # y >= e^B: tail term doubled
      assert r_big.tail_bound_s == 2.0 * r_in.tail_bound_s
      ln_c, ln_p = _scale_mix("lognormal", 0.5)
      assert ps.crps_b4(ln_c, ln_p, 0.7).table_bound_s == 0.0

  def test_unreachable_target_raises_budget_exceeded():
      comps, probs = _scale_mix("weibull", 2.0)
      with pytest.raises(ps.B4BudgetExceeded):
          ps.crps_b4(comps, probs, 0.7, target_abs_s=1e-20)

  @pytest.mark.parametrize("comps_probs,expected", [...])
  def test_b4_covers(comps_probs, expected):
      # True: 2+ positive components, one kind in {lognormal,gamma,weibull}, equal shape, lognormal sigma > 0
      # False: single positive component; mixed kind; mixed shape; lognormal sigma 0; point; empirical;
      #        a zero-weight component of another kind is ignored (True)
  ```
- [ ] **Step 2: run, expected FAIL** (`AttributeError: module ... has no attribute 'crps_b4'`): test command on `tests/analysis/test_crps_b4.py`.
- [ ] **Step 3: implement** in `analysis/main/probability_scores.py`: copy `crps_b4_r5.py:67-385` verbatim in operation order (bit parity is tested), with only these edits: names prefixed `B4_`/`_b4_`/`_B4` (reuse the module's `_SQRT2`, same value); `RuntimeError` → `B4BudgetExceeded`; drop `time` and `build_s`; add `upper_s=e_b` to the result; a non-finite `value_s` or `error_estimate_s` raises `B4BudgetExceeded`; `_GAMMA_CACHE` keyed by the float k (the table is a pure function of k, so cache order cannot change a value). `b4_covers` implements exactly the checks of `crps_b4_r5.py:202-219` plus "at least two positive weights", returning a bool instead of raising. Module docstring section quotes record §2 (method, budget, e^B scaling).
- [ ] **Step 4: run, expected PASS** on `tests/analysis/test_crps_b4.py`; ruff on both files.
- [ ] **Step 5: commit**
  `git add analysis/main/probability_scores.py tests/analysis/test_crps_b4.py`
  `git commit -m "feat(paper1): b4 online CRPS routine ported from the signed prototype (b4 record section 2)" -m "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"`

### Task 2: b4 accuracy against brute force and the exact closed form (record §7, §8 point 3)

**Files**
- Create: `tests/analysis/crps_b4_reference.py` (reference only; shares no code with b4)
- Modify: `tests/analysis/test_crps_b4.py`

**Interfaces**
- Produces: `brute_crps(components, probabilities, y, npan: int) -> dict` with keys `value, outer_bound, lo, hi` (port of `common_r4.py:63-117`: production `distribution_cdf`/`distribution_sf` on every component, no windowing, composite GK15 in log s with its own node table typed in from QUADPACK, breakpoint at log y), and `brute2(components, probabilities, y, npan=120) -> dict` (`value` at 2·npan, `res_diff` = |fine − coarse|).

- [ ] **Step 1: write the tests** (they validate Task 1; expected PASS on first run — a failure is a finding: stop and report to the researcher, never tune the routine or the tolerance):
  ```python
  ALL_SHAPES = [("lognormal", s) for s in (0.05, 0.15, 0.5, 2.0)] + \
      [("gamma", k) for k in (0.25, 0.4, 0.6, 0.8, 1.0, 1.2, 2.0, 4.0, 72.2, 400.0)] + \
      [("weibull", k) for k in (0.6413, 0.8, 1.0, 1.2, 2.0, 4.0, 8.3, 25.65)]
  EDGE_YS = (0.0, 1e-9, 1e-3, 2.0, 30.0, 1000.0, 1e4, 3.6e4, 1e5, 1e6)

  @pytest.mark.parametrize("kind,shape", ALL_SHAPES)
  def test_b4_matches_brute_force(kind, shape):
      comps, probs = _scale_mix(kind, shape)
      for y in (0.3, 0.7, 2.5):
          ref = brute2(comps, probs, y)
          assert ref["res_diff"] <= 1e-12                       # reference converged
          r = ps.crps_b4(comps, probs, y)
          assert abs(r.value_s - ref["value"]) <= 1e-8           # record section 7 tolerance
          assert abs(r.value_s - ref["value"]) <= r.error_estimate_s + ref["res_diff"] + ref["outer_bound"]

  @pytest.mark.parametrize("kind,shape", ALL_SHAPES)
  def test_b4_matches_exact_closed_form(kind, shape):
      comp = _scale_mix(kind, shape, n=2)[0][0]
      for y in (0.5 * _scale(comp), _scale(comp), 2.0 * _scale(comp)):
          exact = ps.crps_distribution(comp, y).value_s          # closed form, no quadrature
          r = ps.crps_b4((comp, comp), (0.5, 0.5), y)
          assert abs(r.value_s - exact) <= 1e-8
          assert r.error_estimate_s <= 1e-8

  @pytest.mark.parametrize("kind,shape", [("lognormal", 0.15), ("lognormal", 0.5), ("gamma", 72.2),
                                          ("gamma", 0.25), ("weibull", 8.3), ("weibull", 0.6413)])
  @pytest.mark.parametrize("y", EDGE_YS)
  def test_estimate_bounds_actual_error_on_edge_cases(kind, shape, y):
      comps, probs = _scale_mix(kind, shape)
      ref = brute2(comps, probs, y)
      r = ps.crps_b4(comps, probs, y)
      assert r.error_estimate_s <= 1e-8
      assert abs(r.value_s - ref["value"]) <= r.error_estimate_s + ref["res_diff"]
  ```
  `_scale(comp)` = gamma `k·θ`, weibull `λ`, lognormal `exp(μ)`.
- [ ] **Step 2: run** `tests/analysis/test_crps_b4.py`, expected PASS. Record the wall time in the commit body (target: under 3 min; if over, reduce components to 12 in `_scale_mix`, not the shape or y lists).
- [ ] **Step 3: commit**
  `git add tests/analysis/crps_b4_reference.py tests/analysis/test_crps_b4.py`
  `git commit -m "test(paper1): b4 against brute force and the exact closed form down to the fit clamps (b4 record section 7, section 8 point 3)" -m "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"`

### Task 3: routine id and the dispatch rule (record §2 "Dispatch rule", §3)

**Files**
- Modify: `analysis/main/probability_scores.py:12` (add `CRPS_IMPLEMENTATION_VERSION_B4`, `CRPS_IMPLEMENTATIONS`), `:211-222` (`CrpsResult`), `:767-798` (extract validation from `crps_mixture`), new `crps_mixture_dispatch` after `crps_mixture` (`:924`).
- Test: `tests/analysis/test_crps_b4.py`

**Interfaces**
- Produces:
  - `CRPS_IMPLEMENTATION_VERSION_B4 = "paper1-crps-scorer-v3-b4"`; `CRPS_IMPLEMENTATIONS = (CRPS_IMPLEMENTATION_VERSION, CRPS_IMPLEMENTATION_VERSION_B4)`
  - `CRPS_ROUTINE_CURRENT = "current"`, `CRPS_ROUTINE_B4 = "b4"`, `CRPS_ROUTINE_FALLBACK = "current_after_b4_fallback"`
  - `CrpsResult.routine_id: str = CRPS_ROUTINE_CURRENT` (new last field)
  - `def _mixture_active_pairs(components, probabilities, y_obs, policy) -> tuple[float, list[tuple[DistributionSpec, float]]]` (lines `:767-798` moved verbatim; `crps_mixture` calls it)
  - `def crps_mixture_dispatch(components, probabilities, y_obs, *, policy: CrpsPolicy = _DEFAULT_CRPS_POLICY, for_selection: bool = False, implementation: str = CRPS_IMPLEMENTATION_VERSION) -> CrpsResult`

- [ ] **Step 1: write failing tests**
  ```python
  # Pin captured by running the UNMODIFIED crps_mixture at commit 63302b6 before Step 3
  # (value_s.hex(), error_estimate_s.hex()) for 6 fixed mixtures: lognormal 0.15 / 0.5, gamma 2.0 / 72.2,
  # weibull 1.2 / 8.3 (_scale_mix, n=16), y = 0.7, for_selection True and False.
  CURRENT_PIN_63302B6 = {...}
  def test_current_routine_unchanged_by_refactor(): ...   # hex equality with the pin

  def test_v2_implementation_is_exactly_crps_mixture():
      for kind, shape in SHAPES[:6]:
          c, p = _scale_mix(kind, shape)
          assert ps.crps_mixture_dispatch(c, p, 0.7) == ps.crps_mixture(c, p, 0.7)

  @pytest.mark.parametrize("for_selection", [True, False])
  def test_covered_mixture_uses_b4(for_selection):
      c, p = _scale_mix("gamma", 2.0)
      res = ps.crps_mixture_dispatch(c, p, 0.7, for_selection=for_selection,
                                     implementation=ps.CRPS_IMPLEMENTATION_VERSION_B4)
      b4 = ps.crps_b4(c, p, 0.7)
      assert (res.routine_id, res.method) == ("b4", ps.B4_METHOD)
      assert res.value_s.hex() == b4.value_s.hex() and res.error_estimate_s == b4.error_estimate_s
      assert res.error_estimate_s <= 1e-8 and res.upper_s == b4.upper_s

  @pytest.mark.parametrize("case", ["single_component", "mixed_kind", "mixed_shape", "lognormal_sigma0",
                                    "point_empirical"])
  def test_uncovered_paths_use_current_routine(case):       # record section 3 table
      c, p = UNCOVERED[case]
      res = ps.crps_mixture_dispatch(c, p, 0.7, implementation=ps.CRPS_IMPLEMENTATION_VERSION_B4)
      assert res == ps.crps_mixture(c, p, 0.7) and res.routine_id == "current"

  def test_b4_failure_falls_back_and_is_marked(monkeypatch):
      def _fail(*a, **k): raise ps.B4BudgetExceeded("forced")
      monkeypatch.setattr(ps, "crps_b4", _fail)
      c, p = _scale_mix("weibull", 8.3)
      res = ps.crps_mixture_dispatch(c, p, 0.7, for_selection=True,
                                     implementation=ps.CRPS_IMPLEMENTATION_VERSION_B4)
      assert res.routine_id == "current_after_b4_fallback"
      assert dataclasses.replace(res, routine_id="current") == ps.crps_mixture(c, p, 0.7, for_selection=True)

  @pytest.mark.parametrize("exc", [OverflowError, ZeroDivisionError, ValueError])
  def test_numerical_exceptions_inside_b4_fall_back(monkeypatch, exc): ...  # same assertion, routine id fallback

  def test_tighter_policy_tightens_b4_target():
      tight = ps.CrpsPolicy(abs_tol_s=1e-9, rel_tol=1e-8, selection_abs_cap_s=1e-9)
      c, p = _scale_mix("gamma", 2.0)
      res = ps.crps_mixture_dispatch(c, p, 0.7, policy=tight, for_selection=True,
                                     implementation=ps.CRPS_IMPLEMENTATION_VERSION_B4)
      assert res.error_estimate_s <= 1e-9

  @pytest.mark.parametrize("bad", INVALID_INPUTS)  # y NaN, y < 0, probs not summing to 1, negative prob,
  def test_invalid_inputs_raise_like_crps_mixture(bad):  # length mismatch, empty, non-DistributionSpec
      with pytest.raises(Exception) as cur: ps.crps_mixture(*bad)
      with pytest.raises(type(cur.value), match=re.escape(str(cur.value))):
          ps.crps_mixture_dispatch(*bad, implementation=ps.CRPS_IMPLEMENTATION_VERSION_B4)

  def test_unknown_implementation_is_refused():
      with pytest.raises(ValueError, match="unknown CRPS implementation"):
          ps.crps_mixture_dispatch(*_scale_mix("gamma", 2.0), 0.7, implementation="x")

  # Record section 7: comparison with the current routine ONLY where it meets its cap
  # (token_linear = lognormal sigma 0.15, lognormal, gamma at fitted shapes; section 5 excludes weibull
  #  and small gamma shapes).
  @pytest.mark.parametrize("kind,shape", [("lognormal", 0.15), ("lognormal", 0.5), ("gamma", 72.2)])
  def test_b4_agrees_with_current_where_current_meets_its_cap(kind, shape):
      c, p = _scale_mix(kind, shape)
      for y in (0.3, 0.7, 2.5):
          cur = ps.crps_mixture(c, p, y, for_selection=True)
          assert abs(ps.crps_b4(c, p, y).value_s - cur.value_s) <= 1e-8
  ```
- [ ] **Step 2: capture the pin, then run, expected FAIL.** Before editing `probability_scores.py`, run a one-off `python -I -B -c` (from the worktree at `63302b6`) that prints the 12 hex pairs; paste them as literals with the comment `# captured at 63302b6 before the b4 dispatch refactor`. Then run the test file: the pin test passes, the dispatch tests fail with `AttributeError`.
- [ ] **Step 3: implement.** Move `:767-798` into `_mixture_active_pairs` unchanged; `crps_mixture` calls it. Add `routine_id` to `CrpsResult`. `crps_mixture_dispatch`:
  ```python
  if implementation == CRPS_IMPLEMENTATION_VERSION:
      return crps_mixture(components, probabilities, y_obs, policy=policy, for_selection=for_selection)
  if implementation != CRPS_IMPLEMENTATION_VERSION_B4:
      raise ValueError(f"unknown CRPS implementation {implementation!r}")
  y_val, active = _mixture_active_pairs(components, probabilities, y_obs, policy)
  if not b4_covers([c for c, _ in active], [w for _, w in active]):
      return crps_mixture(components, probabilities, y_obs, policy=policy, for_selection=for_selection)
  target = min(policy.abs_tol_s, policy.selection_abs_cap_s)
  try:
      r = crps_b4(components, probabilities, y_val, target_abs_s=target)   # module-global lookup
  except (CrpsNumericalError, ArithmeticError, ValueError):
      r = None
  if r is None or not (r.error_estimate_s <= target):
      res = crps_mixture(components, probabilities, y_obs, policy=policy, for_selection=for_selection)
      return dataclasses.replace(res, routine_id=CRPS_ROUTINE_FALLBACK)
  return CrpsResult(value_s=r.value_s, method=B4_METHOD, error_estimate_s=r.error_estimate_s,
                    tail_bound_s=r.tail_bound_s, upper_s=r.upper_s, evaluations=r.component_evals,
                    converged=True, policy_version=policy.schema_version, routine_id=CRPS_ROUTINE_B4)
  ```
- [ ] **Step 4: run, expected PASS** on `tests/analysis/test_crps_b4.py tests/analysis/test_probability_scores.py tests/analysis/test_crps_parallel.py`; ruff.
- [ ] **Step 5: commit**
  `git add analysis/main/probability_scores.py tests/analysis/test_crps_b4.py`
  `git commit -m "feat(paper1): b4 dispatch rule with per-row routine id; current routine unchanged (b4 record sections 2-3)" -m "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"`

### Task 4: parallel / persisted path — cache-key separation and determinism

**Files**
- Modify: `analysis/main/probability_scores.py:1083-1095` (comment + `_CRPS_TASK_SCHEMA_B4`), `:1114-1131` (`_crps_task_key`), `:1134-1143` (`_crps_chunk`), `:1181-1242` (`crps_mixture_many`).
- Test: `tests/analysis/test_crps_b4.py`

**Interfaces**
- Produces:
  - `_crps_task_key(components, probabilities, y_obs, policy, for_selection, implementation: str = CRPS_IMPLEMENTATION_VERSION) -> str`: for the v2 id the payload is byte-identical to today (schema `paper1-crps-task-v1`, same fields) so existing stores keep resuming; for the b4 id the payload uses schema `_CRPS_TASK_SCHEMA_B4 = "paper1-crps-task-v2"` and adds `"implementation": implementation`.
  - `_crps_chunk(args: tuple[list[...], CrpsPolicy, bool, str])` calls `crps_mixture_dispatch(..., implementation=...)`.
  - `crps_mixture_many(tasks, *, policy=..., for_selection=False, workers=None, cache_dir=None, implementation: str = CRPS_IMPLEMENTATION_VERSION) -> list[CrpsResult]` (serial path calls `crps_mixture_dispatch`).
  - Store line format unchanged: `{"key": ..., "result": asdict(CrpsResult)}`; `result` now carries `routine_id`; a line without it loads with the default `"current"` (valid: only v1-schema keys can lack it).

- [ ] **Step 1: write failing tests**
  ```python
  B4 = ps.CRPS_IMPLEMENTATION_VERSION_B4
  def _b4_tasks(): # 6 gamma k=2.0, 3 weibull k=8.3, 3 lognormal 0.5 mixtures, distinct y
  def test_many_b4_serial_equals_dispatch(): ...                     # == [dispatch(...) for ...]
  def test_many_b4_pool_is_bit_identical(monkeypatch):               # workers=3 (spawn) vs serial
      par = ps.crps_mixture_many(_b4_tasks(), workers=3, implementation=B4)
      ser = ps.crps_mixture_many(_b4_tasks(), workers=1, implementation=B4)
      assert [(r.value_s.hex(), r.error_estimate_s.hex(), r.routine_id) for r in par] == \
             [(r.value_s.hex(), r.error_estimate_s.hex(), r.routine_id) for r in ser]
  def test_b4_bit_identical_across_two_processes():                  # record section 7 "determinism"
      # run the same script twice with subprocess ([sys.executable, "-I", "-B", "-c", CODE],
      # cwd=PAPER1, env PYTHONPATH=src:. and PYTHONDONTWRITEBYTECODE=1); the second run scores the tasks
      # in REVERSED order (gamma table built in a different order); both outputs, re-ordered, equal the
      # in-process hex values.
  def test_store_never_mixes_implementations(tmp_path):
      t = _b4_tasks()[:3]
      v2 = ps.crps_mixture_many(t, cache_dir=str(tmp_path))
      b4 = ps.crps_mixture_many(t, cache_dir=str(tmp_path), implementation=B4)
      assert [r.routine_id for r in b4] == ["b4"] * 3 and [r.routine_id for r in v2] == ["current"] * 3
      keys = [json.loads(l)["key"] for l in (tmp_path / "crps-results.jsonl").read_text().splitlines()]
      assert len(set(keys)) == 6
      assert ps.crps_mixture_many(t, cache_dir=str(tmp_path)) == v2          # reverse order also clean
      assert ps.crps_mixture_many(t, cache_dir=str(tmp_path), implementation=B4) == b4
  def test_v2_task_key_unchanged():                                   # resume of pre-b4 stores
      # the key of one fixed task equals the hex digest computed by the 63302b6 formula (pinned literal,
      # captured before Step 3 like Task 3's pin)
  def test_old_store_line_loads_as_current(tmp_path):
      # write one line with "result" lacking "routine_id" under the v1 key; crps_mixture_many reads it
      # without recomputing (monkeypatch crps_mixture to raise) and returns routine_id == "current"
  def test_b4_resume_does_not_recompute(tmp_path, monkeypatch): ...  # as test_crps_parallel.py:55-65,
                                                                      # patching ps.crps_b4 to raise
  ```
- [ ] **Step 2: run, expected FAIL** (`TypeError: unexpected keyword argument 'implementation'`).
- [ ] **Step 3: implement** the signatures above; thread `implementation` through the chunk tuple; keys computed with the implementation id.
- [ ] **Step 4: run, expected PASS** on `tests/analysis/test_crps_b4.py tests/analysis/test_crps_parallel.py tests/analysis/test_crps_subsample.py`; ruff.
- [ ] **Step 5: commit**
  `git add analysis/main/probability_scores.py tests/analysis/test_crps_b4.py`
  `git commit -m "feat(paper1): b4 in the parallel and resumable CRPS path; implementation id in the cache key (b4 record section 2)" -m "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"`

### Task 5: selection wiring and per-family fallback counts in the selection report

**Files**
- Modify: `analysis/main/service_model.py:35-52` (imports), `:1628-1662` (`score_service_observation`), `:1665-1815` (`_score_fitted_family_on_selection`: `:1738`, `:1772`, diag `:1799-1806`), `:1924-2027` (`select_service_family_v4`: `:1972-1975`, `:2002-2005`, `:2020`), `:2038-2147` (`select_service_family`: retry `:2091-2094`, `:2143`), `:2492-2617` (`_selection_report_to_payload`, check beside `:2592`), `__all__` near `:4123`.
- Test (create): `tests/analysis/test_crps_b4_wiring.py`

**Interfaces**
- Consumes: `crps_mixture_dispatch`, `crps_mixture_many(..., implementation=)`, `CRPS_IMPLEMENTATION_VERSION_B4`, `CRPS_IMPLEMENTATIONS`, `B4_METHOD`, the three routine constants.
- Produces:
  - `score_service_observation(model, row, *, length_model=None, policy=..., for_selection=False, crps_implementation: str = CRPS_IMPLEMENTATION_VERSION) -> CrpsResult` (online branch `:1653` → `crps_mixture_dispatch`; oracle branch unchanged).
  - `_score_fitted_family_on_selection(..., implementation: str = CRPS_IMPLEMENTATION_VERSION)`; under the b4 id only, the diag dict gains `"crps_routine_counts": {"b4": int, "current": int, "current_after_b4_fallback": int}` (rows scored, after the b3 subsample), `"crps_fallback_rows": int`, `"crps_fallback_flagged": bool` (`True` iff fallback rows > 0).
  - `select_service_family(..., crps_implementation: str = CRPS_IMPLEMENTATION_VERSION)`; report field `crps_implementation_version=crps_implementation`; retry condition `{"adaptive_simpson_mixture", B4_METHOD} & set(fam_diag["methods"])`.
  - `select_service_family_v4(..., crps_implementation: str = CRPS_IMPLEMENTATION_VERSION_B4)` passed to `select_service_family` and to the smearing-branch scoring; report field at `:2020` uses it.
  - `_selection_report_to_payload`: `ManifestIntegrityError("unsupported crps_implementation_version ...")` if not in `CRPS_IMPLEMENTATIONS` (also reached on load via `_selection_report_from_payload`).

- [ ] **Step 1: write failing tests** (synthetic v4 rows: reuse `_service_rows` of `tests/analysis/test_v4_feature_sets.py` by import, `length_model = fit_length(train, v4_contract())`, rows NATURAL_EOS so the online mixture has many components):
  ```python
  def test_v4_selection_defaults_to_b4_and_counts_rows():
      report, _ = sm.select_service_family_v4(train, sel, families=("lognormal", "gamma", "weibull"),
                                              contract=cfg, length_model=lm)
      assert report.crps_implementation_version == ps.CRPS_IMPLEMENTATION_VERSION_B4
      for fam, d in report.numerical_diagnostics_by_family.items():
          assert ps.B4_METHOD in d["methods"]
          assert sum(d["crps_routine_counts"].values()) == N_SCORED_ROWS
          assert d["crps_fallback_rows"] == 0 and d["crps_fallback_flagged"] is False
  def test_fallback_rows_are_counted_and_flagged(monkeypatch):
      # patch ps.crps_b4 to raise B4BudgetExceeded when components[0].kind == "gamma"
      # -> gamma: crps_fallback_rows == N_SCORED_ROWS, flagged True; lognormal/weibull: 0, False
  def test_b4_selection_parallel_equals_serial(monkeypatch, tmp_path):  # PAPER1_CRPS_WORKERS=3 + cache
      # mean_crps_by_family, per_run_crps_by_family and diag counts identical with and without b1
  def test_round6_retry_fires_for_b4_rows(monkeypatch):
      # patch sm._crosses_round6_boundary to return True on the first call, False after; record the
      # policies seen by ps.crps_mixture_dispatch (wrapper); assert one call batch used
      # selection_abs_cap_s == 1e-9 and the report is produced
  def test_legacy_selection_diag_keys_unchanged():
      report = sm.select_service_family(train_v2, sel_v2, families=("lognormal",), length_model=lm_v2)
      assert report.crps_implementation_version == "paper1-crps-scorer-v2"
      assert set(report.numerical_diagnostics_by_family["lognormal"]) == {
          "methods", "max_error_estimate_s", "max_tail_bound_s", "total_evaluations", "converged",
          "policy_version"}
  def test_payload_rejects_unknown_crps_implementation():
      bad = dataclasses.replace(report, crps_implementation_version="paper1-crps-scorer-x")
      with pytest.raises(sm.ManifestIntegrityError, match="crps_implementation_version"):
          sm._selection_report_to_payload(bad)
  def test_score_service_observation_passes_the_dispatch():
      # online row: crps_implementation=B4 -> routine_id "b4"; default -> == crps_mixture result
  ```
- [ ] **Step 2: run, expected FAIL** (`TypeError: unexpected keyword argument 'crps_implementation'`).
- [ ] **Step 3: implement** the signatures above: `:1738` passes `implementation=implementation`; `:1772` calls `crps_mixture_dispatch(..., implementation=implementation)`; a per-family counter increments by `res.routine_id` beside `methods_seen.add(res.method)` (`:1794`), copied into diag only when `implementation == CRPS_IMPLEMENTATION_VERSION_B4`.
- [ ] **Step 4: run, expected PASS** on `tests/analysis/test_crps_b4_wiring.py tests/analysis/test_v4_feature_sets.py tests/analysis/test_service_models.py tests/analysis/test_crps_parallel.py tests/analysis/test_crps_subsample.py`; ruff.
- [ ] **Step 5: commit**
  `git add analysis/main/service_model.py tests/analysis/test_crps_b4_wiring.py`
  `git commit -m "feat(paper1): v4 selection scores with b4; fallback rows per family in the selection report (b4 record sections 3, 7, 8.4)" -m "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"`

### Task 6: FINAL wiring and per-family fallback counts in the FINAL report

**Files**
- Modify: `analysis/main/evaluate.py:1212-1264` (`_prefill_online_crps`), `:1354-1367` (caches, prefill calls), `:1529-1539` (global online scoring), `:1580-1584` (stratum lists), `:1714-1744` (stratum online winner + B0), `:1921-1970` (`service_eval_entry`), `:3228-3251` (`validation_scope`).
- Test: `tests/analysis/test_crps_b4_wiring.py`

**Interfaces**
- Consumes: `frozen_manifest.selection_report.crps_implementation_version`; `score_service_observation(..., crps_implementation=)`; `crps_mixture_many(..., implementation=)`.
- Produces:
  - `_prefill_online_crps(final_bundles, model, length_model, policy, cache, *, implementation: str, routines: dict[tuple, str]) -> None` (stores `res.routine_id` under the same key).
  - Caches `onl_crps_routine`, `b0_onl_crps_routine: dict[key, str]` filled wherever `onl_crps_cache` / `b0_onl_crps_cache` are filled.
  - Under the b4 id only (legacy reports byte-identical): per stratum `service_eval_entry["online_crps_routine_counts"] = {"winner": {"family": str, "b4": int, "current": int, "current_after_b4_fallback": int}, "b0": {...} | None}` counted over rows appended to `onl_crps_list` / `b0_onl_crps_list`; and `validation_scope["crps_routine_counts_by_role"]` (sums over strata, same shape), `validation_scope["crps_fallback_rows_by_family"]: dict[str, int]` (winner and B0 families; summed if the same family), `validation_scope["crps_fallback_flagged"]: bool`.

- [ ] **Step 1: write failing tests**
  ```python
  def _b4_chain(monkeypatch, tmp_path=None, fail_family=None):
      # analysis.rehearsal.pipeline.run_chain on dataclasses.replace(pl.TINY, rows=(("MIX1", 0.75),),
      # final_records=30, final_marks=((64, 32), (256, 128))) with
      # monkeypatch.setattr(sm, "select_service_family",
      #                     functools.partial(ORIG, crps_implementation=ps.CRPS_IMPLEMENTATION_VERSION_B4))
      # (no change to analysis/rehearsal); optional ps.crps_b4 patch raising for one kind
  def test_final_uses_manifest_routine(monkeypatch):
      sel, rep = _b4_chain(monkeypatch)
      assert rep.validation_scope["crps_implementation_version"] == ps.CRPS_IMPLEMENTATION_VERSION_B4
      w = rep.validation_scope["crps_routine_counts_by_role"]["winner"]
      assert w["family"] == sel.winning_family and w["b4"] > 0
      assert rep.validation_scope["crps_fallback_flagged"] is False
      assert all(v == 0 for v in rep.validation_scope["crps_fallback_rows_by_family"].values())
      for stratum in rep.strata.values():
          c = stratum["service_evaluation"]["online_crps_routine_counts"]
          assert sum(c["winner"][k] for k in ("b4", "current", "current_after_b4_fallback")) == N_ONLINE_ROWS
          if stratum["service_evaluation"].get("b0_status") == "FROZEN":
              assert c["b0"]["family"] == "token_linear"
  def test_final_fallback_is_flagged(monkeypatch):            # b4 forced to fail for the winner's kind
      assert rep.validation_scope["crps_fallback_flagged"] is True
      assert rep.validation_scope["crps_fallback_rows_by_family"][sel.winning_family] > 0
  def test_final_counts_identical_with_b1(monkeypatch, tmp_path):   # PAPER1_CRPS_WORKERS=3 + cache dir
  def test_legacy_final_report_has_no_routine_keys(monkeypatch):
      # unpatched chain: "crps_routine_counts_by_role" not in validation_scope and
      # "online_crps_routine_counts" absent from json.dumps(rep.strata)
  ```
- [ ] **Step 2: run, expected FAIL** (`KeyError: 'crps_routine_counts_by_role'`).
- [ ] **Step 3: implement**: `crps_impl = frozen_manifest.selection_report.crps_implementation_version` read once beside `crps_policy` (`:1299`); passed to both `_prefill_online_crps` calls and to the three online `score_service_observation` calls (`:1532`, `:1717`, `:1737`); oracle calls unchanged.
- [ ] **Step 4: run, expected PASS** on `tests/analysis/test_crps_b4_wiring.py tests/analysis/test_evaluation.py tests/analysis/test_crps_parallel.py tests/analysis/test_crps_subsample.py tests/analysis/test_dr3_baseline.py tests/analysis/test_v4_evaluation.py`; `test_t10_t9_manifest_produces_byte_identical_v2_report` must pass unchanged; ruff.
- [ ] **Step 5: commit**
  `git add analysis/main/evaluate.py tests/analysis/test_crps_b4_wiring.py`
  `git commit -m "feat(paper1): FINAL online CRPS follows the frozen routine; fallback rows per family in the FINAL report (b4 record sections 3, 8.4)" -m "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"`

### Task 7: descriptive DEV SELECTION cross-check tool (record §7 "reproducibility package", §8 point 4)

**Files**
- Create: `analysis/preregistered/crps_b4_crosscheck.py`
- Test (create): `tests/analysis/test_crps_b4_crosscheck.py`

**Interfaces**
- Consumes: `require_split` (`analysis/main/length_model.py`), `online_mixture_components`, `family_parts` (`service_model.py`), `crps_subsample_rank` (`probability_scores.py:1255`), `crps_b4`, `crps_mixture`.
- Produces: `def crps_b4_crosscheck(model: ServiceModel, length_model: LengthModel, selection_rows: Sequence[Mapping[str, Any]], *, max_rows: int = 50, policy: CrpsPolicy = CrpsPolicy()) -> dict` returning `{"schema_version": "paper1-crps-b4-crosscheck-v1", "family": str, "rows": [{"run_id", "request_id", "b4_value_s", "b4_error_estimate_s", "current_value_s" | None, "current_error_estimate_s" | None, "current_error": str | None, "abs_diff_s" | None}], "max_abs_diff_s": float | None, "values_of_record": "b4", "changes_selection": False}`; rows chosen as the `max_rows` smallest `crps_subsample_rank(run_id, request_id)` (no RNG); current routine called with `for_selection=True`, its exceptions recorded as text. Never writes files, never called from `analysis/main`.

- [ ] **Step 1: write failing tests**
  ```python
  def test_refuses_non_selection_rows():                  # FINAL rows -> FinalSplitLeakageError,
      ...                                                  # TRAIN rows -> SplitIsolationError
  def test_row_choice_is_hash_ranked_and_order_free():    # shuffled input -> same request ids, same order
  def test_reports_largest_difference_and_never_selects(): # synthetic SELECTION rows, lognormal model:
      out = crps_b4_crosscheck(model, lm, rows, max_rows=5)
      assert len(out["rows"]) == 5 and out["changes_selection"] is False
      assert out["max_abs_diff_s"] == max(r["abs_diff_s"] for r in out["rows"])
  def test_current_routine_error_is_recorded_not_raised(monkeypatch): ...
  ```
- [ ] **Step 2: run, expected FAIL** (`ModuleNotFoundError`).
- [ ] **Step 3: implement** `crps_b4_crosscheck` in `analysis/preregistered/crps_b4_crosscheck.py` (module docstring: descriptive only, DEV SELECTION rows after DEV, never FINAL; b4 values are the values of record; record §8 point 4).
- [ ] **Step 4: run, expected PASS**; ruff.
- [ ] **Step 5: commit**
  `git add analysis/preregistered/crps_b4_crosscheck.py tests/analysis/test_crps_b4_crosscheck.py`
  `git commit -m "feat(paper1): descriptive b4 vs current cross-check on DEV SELECTION rows (b4 record section 8 point 4)" -m "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"`

### Task 8: item-16 gate

- [ ] Run, from the Paper 1 dir of the new worktree, `tests/analysis/test_crps_b4.py tests/analysis/test_crps_b4_wiring.py tests/analysis/test_crps_b4_crosscheck.py tests/analysis/test_probability_scores.py tests/analysis/test_crps_parallel.py tests/analysis/test_crps_subsample.py tests/analysis/test_service_models.py tests/analysis/test_evaluation.py tests/analysis/test_v4_feature_sets.py tests/analysis/test_v4_evaluation.py tests/analysis/test_dr3_baseline.py` and report passed / failed / xfailed exactly; ruff on all changed files; `git diff --check 63302b6..HEAD`.
- [ ] `graphify update .` from the worktree root; if it does not finish, say so.
- [ ] Stop. Report commit hashes and the open questions below; the full suite runs only at the image gate; the analysis code hash is frozen only after this item is merged (record §7 last line), which is not part of this plan.

## Self-review

| Spec requirement (b4 record) | Task |
|---|---|
| §2 GK 7/15 in log s, breakpoint log y, panel 0.5 × half-width | 1 (parity with prototype) |
| §2 windowed scale mixture, truncation 1e-17, closed form outside support | 1 |
| §2 gamma cubic-Hermite table, midpoint check, 1e-13 target | 1 |
| §2 budget: Σ\|K15−G7\| + tail + trunc + table + 16·ulp round-off; e^B scaling; tail doubled for y ≥ e^B | 1 (`test_budget_terms_follow_record_section_2`) |
| §2 cap unchanged 1e-8; estimate > cap → current routine | 3 |
| §2/§3 dispatch "b4 if covered and estimate ≤ 1e-8, else current"; every §3 path | 3 |
| §2 routine recorded per row | 3 (`CrpsResult.routine_id`), 4 (persisted store) |
| §2 cache key of `crps_mixture_many` includes the routine | 4 |
| §3 SELECTION `service_model.py:1738`, `:1772` | 5 |
| §3 FINAL `evaluate.py:1263`, `:1532-1537`, `:1717-1722`, `:1737-1742` | 6 |
| §4.4 / §7 determinism (two processes, pool) | 4 |
| §7 / §8.3 brute force + exact closed form, all families, to the fit clamps, 1e-8 | 2 |
| §7 estimate ≥ actual error on edge cases y = 0 … 1e6 | 2 |
| §7 fallback on every uncovered path; cache-key separation | 3, 4 |
| §7 / §8.3 comparison with current routine only where it meets its cap | 3 |
| §8.4 fallback rows per family in every selection and FINAL report, flagged if non-zero | 5, 6 |
| §8.4 descriptive ~50-row DEV SELECTION cross-check (tool; run later, never FINAL) | 7 |
| §8.1 family list (12 DR-2 kernels), §8.2 row set (4 500 OPEN-DEV SELECTION rows) | not here: item 17 (S10) passes `families` and rows; this plan only makes b4 the v4 default |
| §7 reproducibility-package text (routine, budget, §5 note) | not here: written when the package is assembled |

Gaps stated: no timing test (timing is evidence, not a test); the upper fit clamps are tested for the first time (Review Focus 5).

## Open questions for the researcher

1. **Module placement.** Record §7 names `probability_scores.py`, and `REQUIRED_ANALYSIS_SOURCE_FILES` (`service_model.py:70-77`) binds that file into the frozen code hash but would not bind a new `crps_b4.py`; adding a file there changes the manifest's source-digest key set (`service_model.py:3414`), which no signed record covers. **Recommended: inside `probability_scores.py`** (this plan).
2. **b4 target under the round-6 retry policy.** The retry tightens the policy 10× (`service_model.py:2095-2103`); this plan sets b4's target to `min(abs_tol_s, selection_abs_cap_s)`, i.e. 1e-8 normally and 1e-9 on retry, so the retry keeps its meaning. **Recommended: accept** (the record's "fixed 1e-8" is the default-policy value).
3. **Per-row routine ids beyond counts.** Reports carry counts; per-row ids persist only in the b1 store when `PAPER1_CRPS_CACHE_DIR` is set. **Recommended:** the S10 freeze run (item 17) sets the cache dir so the per-row record exists; no per-row list in the manifest.
4. **Finding outside item 16 (for item 17):** `evaluate_final` builds `row_for_scoring` without `rho_target` (`evaluate.py:1509-1517`, `:1694-1703`) and `_prefill_online_crps` omits it too (`:1254-1258`), so a `*_rho` winner (6 of the 12 DR-2 kernels) would raise in `log_rho_nom` (`service_model.py:128-137`) during FINAL online scoring; the FINAL cache keys also omit ρ. **Recommended:** fix in the S10/FINAL wiring plan, not in this Category B item.
