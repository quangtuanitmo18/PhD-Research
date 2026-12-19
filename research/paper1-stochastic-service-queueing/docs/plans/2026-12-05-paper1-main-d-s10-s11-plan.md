# Paper 1 main campaign, Plan D: S10 wiring (v4 freeze glue and FINAL chain) and S11 on the frozen chain — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build the v4 chain that takes DEV rows to a frozen 7B and 3B model manifest and, after the sealed-FINAL gate, takes FINAL bundles to the `paper1-final-evaluation-report-v4` with Tables 3–4 and Figs. 2–6. Then run S11, the synthetic worlds, on that chain once its code hash is frozen, with gate A3.

**Architecture:** One new module, `analysis/main/pipeline_v4.py`, holds the chain:
- `fit_dev_v4`: DEV TRAIN/SELECTION rows → length model, the 6 kernels of `FAMILIES_V4` (Category A, reviewer ruling 2026-12-08; record 2 §2.2–§2.3: six kernels) selected on OPEN-DEV SELECTION, B0, S₀, μ̂(c), λ̂_cap, d₀, H3. It needs no FINAL input, so G5 (a diagnostic, record 2 §1) can be evaluated as soon as DEV is copied.
- `freeze_v4` / `freeze_3b_v4`: a v2 `ModelManifest` plus a v2 freeze receipt that commits to the sealed-final inventory digest. The 3B manifest carries the 7B selection report.
- `evaluate_final_v4` / `evaluate_e5_v4`: per-run `run_metrics` against the finite-window predictions of L1, L1-const, M3-online and M3-oracle, then `evaluation_v4`.

Small, separately tested changes to `service_model.py`, `evaluate.py` and the adapter feed it.

S11 runs in `analysis/rehearsal/`. It has its own pieces: world generators, a v4 tree writer, and a runner that drives the production CLI. None of these are in the analysis code hash.

**Tech Stack:** Python 3.12, standard library only (`analysis/main` and `analysis/rehearsal` stay pure Python; no new dependency, old plan §6 Q3), pytest, ruff. SVG figures written by hand, as in `analysis/rehearsal/headline.py`.

**Spec:**
- `docs/plans/2026-11-14-paper1-v4-model-layer-spec.md` §S10, §S11.
- `docs/plans/2026-11-16-paper1-v4-s11-worlds-and-s10-wiring-plan.md`: §2 shape, and the answered §6 Q2–Q10, §7 and §8. **This plan supersedes its step list. Its answers stay in force.**
- `docs/decisions/2026-12-04-paper1-main-sample-size-draft.md` (SIGNED rev 4): §2, §3 A3, §4 B2, §5 declarations, §6A.1 new pod order, §6A.2, §6A.3 step 2, §6A.5, §6D.2 a and c, §6D.11 item 17, §6D.12 item 4.
- `docs/decisions/2026-12-04-paper1-crps-b4-record.md` (SIGNED rev 2): §4.8 "3B", §7, §8 points 1–4.
- DR-2 (`docs/decisions/2026-11-14-paper1-dr2-model-set.md`): R2.5–R2.9, R4.3–R4.6, R5.1–R5.2, R6.1–R6.5, §7, §8.
- DR-1: H1–H4, §2 labels.
- A-1 addendum (`2026-11-14-paper1-a1-headline-display-items-addendum.md`): §1–§2.

## Global Constraints

- Code is authorized by the signed records above for exactly the items of §6D.11 named in this plan, namely item 17 (v4 freeze glue = S10 wiring, then S11 on the frozen chain, gate A3). Nothing else. Category B items implement only what the signed records say.
- Execution branch: `feature/paper1-main-campaign-code`, cut from commit `63302b6` in a new worktree `.worktrees/paper1-main-campaign-code`. The executor creates it. Never push to main, never merge.
- No GPU runs, pod rentals, image builds or any billable action. Item 12 (image + T9) is excluded and needs separate approval.
- Never modify frozen releases (`outputs/releases/...`), historical bundles, raw data or existing evidence bundles.
  - New config files only where the signed record says so.
  - Existing campaign configs `configs/nvidia-campaign-v4-*.toml` change only as §9 of the sample-size record pins (not in this plan).
- Never change expected test values to make a test pass. A test whose expected value changes because a SIGNED record changed it cites that record in the test. Known baseline failures use `@pytest.mark.xfail(strict=True, reason=...)`.
- TRAIN / SELECTION / FINAL isolation; tests use synthetic data only. `fit_dev_v4` and the freeze never open `sealed-final/`.
- Test command (from the Paper 1 dir): `PYTHONDONTWRITEBYTECODE=1 /Users/quangtuan/Workspace/University/PhD/research/paper1-stochastic-service-queueing/.venv/bin/pytest -q --tb=short -p no:cacheprovider --basetemp=/private/tmp/p1-pytest-$(date +%s) <tests>`. In the worktree, add `PYTHONPATH=src:.` if imports fail.
- Lint: `/Users/quangtuan/Workspace/University/PhD/research/paper1-stochastic-service-queueing/.venv/bin/ruff check <files>`, then `git diff --check`.
- Test cadence:
  - per commit: the affected test files plus guard/pin tests (`tests/analysis/test_service_models.py`, `tests/analysis/test_evaluation.py`, `tests/analysis/adapter/test_adapter.py`, `tests/analysis/test_v4_evaluation.py`);
  - the full suite (~2 350 tests) only at the gate before the image, and before Task 16.
- Commit messages in English, ending with the trailer line `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.
- After code changes run `graphify update .` from the worktree root. If it does not finish, say so.
- **Family set (b4 §8 point 1):**
  - The freeze scores exactly the 6 kernels {lognormal, gamma, weibull} × [`_rho`] through `select_service_family_v4` (`families` has no default) (Category A, reviewer ruling 2026-12-08; record 2 §2.2–§2.3: six kernels). The `_q` forms leave the simulated kernels (record 2 §2: Q_adm is a reported residual diagnostic only); `_COMPLEXITY_RANK` keeps its `_q` entries for the v3 golden outputs. Previously: 12 kernels × [`_q`].
  - `token_linear` is B0. It is never a candidate. It is fitted on the same TRAIN rows and scored in FINAL beside the winner.
- **Selection rows (b4 §8 point 2; DR-2 R4.4 point 1):** OPEN-DEV SELECTION only. These are 9 runs (ρ 0.40/0.75/0.92 × seeds 47, 61, 79), ≤ 500 rows each (b3), so ≤ 4 500 rows. CL-MIX1 SELECTION rows never enter the family CRPS.
- `*_rho` candidates are fitted on OPEN-DEV TRAIN rows only (R4.4 point 1). ln ρ_nom is clamped **per model** (Category A, reviewer ruling 2026-12-08; record 1 §5b: per-model clamp): 7B [ln 0.20, ln 0.92], 3B [ln 0.20, ln 0.85] (`RHO_NOM_CLAMP_BY_MODEL`, `service_model.py`, code `f6aa345`, Q13 option A). TRAIN now contains 0.20, so 7B's FINAL 0.20 is inside the clamp and is no longer "clamped". Previously: one global [ln 0.40, ln 0.92].
- **Unchanged numbers:**
  - selection cap `selection_abs_cap_s = 1e-8`;
  - M = 1 024;
  - mean-preservation band [0.97, 1.03];
  - `mc_replications = 200`, `base_seed = 20261013`;
  - request timeout 300 s (R6.4);
  - tolerances: mean 0.10, p95 0.15, p99 0.20, deadline 0.05;
  - d₀ = the DEADLINE-CAL q0.90 grid entry (`primary_deadline_s`, `service_model.py:3336`).
- **E3 design (sample-size §2, §4 B2):**
  - 0.20, 0.40, 0.60: 6 seeds × 1 000;
  - 0.75: 6 × 5 000;
  - 0.85 and 0.92: 8 seeds (11, 29, 47, 83, 89, 97, 103, 107) × 10 333. Hence q = 8, t₀.₉₇₅,₇ = 2.3646, and Fig. 6 is pooled over the eight FINAL runs at 0.92.
- **Sealed FINAL (§6A.3 step 2, §6D.2 a):**
  - Every 7B and 3B MF receipt carries `sealed_final_inventory_sha256`.
  - This plan writes the field. Plan C (item 13) implements the gate that compares it.
  - FINAL is opened once, after both manifests.
- **G5 role and timing (Category A, reviewer ruling 2026-12-08; record 2 §1, §1.6; reviewer ruling 2026-12-08 Q7):**
  - Technical & support validity (G1–G4, G6, G7 + an eligible kernel) freezes M3 (FROZEN_WP5 through the WP5 re-sign); G5 does not. `fit_dev_v4` must run from DEV data alone.
  - G5 is computed on the frozen contract after the freeze, reported as a diagnostic, and its status is written into the model-freeze receipt; Table 3 and the Fig. 5b / Fig. 6 captions print it.
  - Lapsed (record 2 §1.6): "a G5 PASS freezes M3 whenever it arrives" and the 2 h pod wait after S6 (§6D.12 item 4).
- **Gate A3 (§3):** stop and report before DEV if any S11 half-width exceeds 1.5 × the planning half-width of the same cell (evidence `docs/evidence/sample-size-planning-2026-12-04/` README §4a–§4c, `outputs/s11-planning-full.json`).
- **Code-hash freeze:** the analysis code hash is frozen before S11. Items 1 (analysis part), 13, 14, 15 and 16 (b4) are merged first (§6D.4, §6D.11).
- **Old plan answers in force:**
  - Q2: re-implemented worlds, statistical match;
  - Q3: pure Python, slow tests marked `@pytest.mark.slow`;
  - Q4: every v4 stage in the rehearsal tree;
  - Q5: W1 at reference sizes;
  - Q6: exact reference verdicts plus W1 L1 p99 at 0.92 = PASS;
  - Q7: the adapter v4 branch is in scope;
  - Q8: figure labels are parameters;
  - Q9: M3-oracle via `simulate_scenario_state`;
  - Q10: the v3 rehearsal is untouched;
  - §8: the near-threshold rule.

## Review Focus

1. **`*_rho` candidates dropped silently.**
   - `select_service_family_v4` catches `ValueError` from the fit as a candidate failure (`service_model.py:2021-2031`). `log_rho_nom` raises `ValueError` on a row without `rho_target` (`service_model.py:147-157`).
   - So passing CL-MIX1 TRAIN rows to the `_rho` candidates removes 3 of the 6 kernels without an error (Category A, reviewer ruling 2026-12-08; record 2 §2.2–§2.3: six kernels).
   - Test (Task 2): with CL-MIX1 rows in `train`, all 6 kernels are scored, and a missing `train_rho` raises.
2. **ρ_nom missing in FINAL scoring, simulation and G5, and caches keyed without ρ** (coordinator's defect, extended to every identical site).
   - `evaluate.py` sites: `:1254-1258`, `:1509-1517`, `:1692-1703`, `:1748-1807`, `:2264-2275`, `:4384-4427`, `:4482-4488`, `:5964-5968`.
   - Test (Task 3): a `lognormal_rho` manifest on a two-load FINAL fixture raises at HEAD and passes after the fix, with different values at the two loads.
3. **No FINAL read before the opening.**
   - `fit_dev_v4` and both freezes take `sealed_final_inventory_sha256` as a string and never open `sealed-final/`.
   - Test (Tasks 4, 11): spy on `campaign_rows._read_json` and `Path.read_bytes`; no path under `sealed-final` is opened by `fit-dev`, `freeze` or `freeze-3b`.
4. **The 3B manifest carries the 7B selection report.**
   - It must verify (`service_model.py:3480-3486` uses `next(iter(per_run_crps_by_family.values()))`).
   - It must bind to the 7B manifest digest.
   - The 7B CRPS values must never be printed as 3B CRPS.
   - Test (Task 6).
5. **A3 cell mapping.**
   - `hw8` at 0.85 and 0.92 (8 seeds), `hw6` elsewhere.
   - Keys are `"<load>:<n>"` with n of the signed design.
   - H2 is Δ = |e_p99(M3-online)| − |e_p99(M3-oracle)| (`"H2:p99"`).
   - Cells absent from the planning file are listed, not gated.
   - Test (Task 15).

### Task 1: v4 DEV rows from a campaign tree
> **Line refs (Category A, reviewer ruling 2026-12-07 C.2):** the `service_model.py` line numbers in this plan were re-anchored at commit `43e2900` (after the C.1–C.6 commits). The `evaluate.py` line numbers (Review Focus 2, Task 3) were NOT re-anchored: they were already partly stale and C.1 (`64a99d5`) and C.3 (`472d291`) moved them further (0 to about +130 lines); find each site by its symbol before editing.


**Files:**
- Modify: `analysis/adapter/model_rows.py:29-96`. Add `model_rows_v4` beside `model_rows`; `model_rows` and its v3 output are unchanged.
- Create: `analysis/main/pipeline_v4.py` (module header, constants, `DevRows`, `dev_row_sets`).
- Test: `tests/analysis/test_pipeline_v4_rows.py`.

**Interfaces:**
- Consumes:
  - `campaign_rows.load_rows` (`analysis/preregistered/campaign_rows.py:259-399`);
  - `plan_field` (`analysis/adapter/common.py:29-31`);
  - `RunPlan.rho_nominal`.
- Produces:
  - `model_rows_v4(campaign_dir: Path, asset_root: Path, *, splits: Collection[str], plans: Mapping[str, Any]) -> tuple[list[dict], dict]`. These are the rows of `model_rows` plus:
    - `rho_target` (the plan's `rho_nominal` for open-loop stages, else `None`);
    - `attempt_index`;
    - `admit_s` / `finish_s` (run clock: `arrival_s + W`, `arrival_s + T`, in s; `None` when absent).
  - `pipeline_v4.FAMILIES_V4: tuple[str, ...]`: the 6 names, in the order lognormal, lognormal_rho, gamma, gamma_rho, weibull, weibull_rho (Category A, reviewer ruling 2026-12-08; record 2 §2.2–§2.3: six kernels). Previously: 12 names with the `_q` forms.
  - `pipeline_v4.OPEN_DEV_SELECTION_SEEDS = (47, 61, 79)`.
  - `pipeline_v4.DevRows` (frozen dataclass), with fields:
    - `model_id`;
    - `train_kernel` (NATURAL_EOS TRAIN rows of CL-MIX1 and OPEN-DEV);
    - `train_rho` (OPEN-DEV TRAIN only);
    - `train_length` (= `train_kernel`);
    - `s0_rows` (E1 FIXED + CL-MIX1 K01 TRAIN);
    - `selection_family` (OPEN-DEV SELECTION, seeds 47/61/79);
    - `selection_other` (all other SELECTION rows).
  - `pipeline_v4.dev_row_sets(rows: Sequence[Mapping], *, model_id: str, require_selection: bool = True) -> DevRows`.

- [ ] Write the failing tests.
  ```python
  def test_model_rows_v4_adds_rho_and_times(v4_pilot_tree):
      rows, rep = mr.model_rows_v4(tree.campaign_dir, tree.asset_root, splits=["TRAIN"], plans=plans)
      od = [r for r in rows if r["stage"] == "OPEN-DEV"]
      assert {r["rho_target"] for r in od} <= {0.40, 0.75, 0.92}
      assert all(r["rho_target"] is None for r in rows if r["stage"] == "CL-MIX1")
      assert all(r["finish_s"] >= r["admit_s"] for r in rows if r["admit_s"] is not None)
  def test_model_rows_v3_output_unchanged(pilot):   # same call and assertions as test_adapter.py:63
      ...
  def test_dev_row_sets_partition():
      dr = pv4.dev_row_sets(synthetic_rows(), model_id="main7b")
      assert {r["stage"] for r in dr.train_rho} == {"OPEN-DEV"}
      assert {r["seed"] for r in dr.selection_family} == {47, 61, 79}
      assert len({r["run_id"] for r in dr.selection_family}) == 9
      assert not any(r["stage"] == "E1" for r in dr.train_kernel)
  def test_dev_row_sets_refuses_final_and_wrong_selection_count():
      with pytest.raises(FinalSplitLeakageError): pv4.dev_row_sets([{"split": "FINAL", ...}], model_id="main7b")
      with pytest.raises(ValueError, match="9 OPEN-DEV SELECTION runs"):
          pv4.dev_row_sets(rows_missing_one_selection_run, model_id="main7b")
  ```
  The tree comes from `tests/v4_pilot_collect_fixtures.collect_selected` (as `tests/analysis/test_v4_diagnostics.py:28-32`).
  - The SELECTION count check applies when `require_selection=True`.
  - The 3B call passes `False`, because 3B has no SELECTION (DR-4 `:41-42`).
- [ ] Run; expected FAIL (no `model_rows_v4`, no module).
- [ ] Implement `model_rows_v4` (same loader and drop rules as `model_rows`, extra keys only) and `dev_row_sets` (filter by stage/split/seed/generation mode; `require_split` on each subset).
- [ ] Run; expected PASS, and the existing `tests/analysis/adapter/test_adapter.py` passes unchanged.
- [ ] Commit `git add analysis/adapter/model_rows.py analysis/main/pipeline_v4.py tests/analysis/test_pipeline_v4_rows.py`, message `feat(paper1): v4 DEV rows - rho_target, admission times, DR-2 R4.4 row sets`.

**Additions (Category A, reviewer ruling 2026-12-07 C.2)** (phase-1 audit `docs/evidence/pre-s11-red-team-audit-2026-12-07/README.md` §4, A1 and A4; DR-2 R4.4 point 1, R4.6):
- A4 is done: `analysis/adapter/model_rows.py` already emits `rho_target` (the plan's `rho_nominal` for open-loop rows, else `None`), commit `56de14c`, tests `test_model_rows_v4_rho_target_3b` / `test_model_rows_v4_rho_target_7b` in `tests/analysis/adapter/test_adapter.py`. `model_rows_v4` therefore adds only `attempt_index`, `admit_s` and `finish_s`; it must not emit a second, different `rho_target`.
- A1: `dev_row_sets` matches stages **by model**: 7B `CL-MIX1` / `OPEN-DEV`; 3B `CL-MIX1-3B` / `OPEN-DEV-3B` (or one shared `base_stage` helper, as `analysis/preregistered/diagnostics_v4.py:63-64` does). With the literal 7B names a 3B tree gives 0 rows (audit C1.2a). It refuses an empty or short subset (`train_kernel`, `train_rho`, `s0_rows`; `selection_family` when `require_selection=True`) with a `ValueError` naming the subset, never an empty `DevRows`.
- Tests (append to `tests/analysis/test_pipeline_v4_rows.py`):
  - `test_dev_row_sets_3b_stage_names`: a DEV-3B fixture gives non-empty `train_kernel` (CL-MIX1-3B + OPEN-DEV-3B) and `train_rho` = OPEN-DEV-3B rows only;
  - `test_dev_row_sets_refuses_empty_subset`: rows without any OPEN-DEV(-3B) TRAIN row raise `ValueError` naming `train_rho`.

### Task 2: per-candidate TRAIN rows for `*_rho` kernels (DR-2 R4.4 point 1; Category A)

**Files:**
- Modify:
  - `analysis/main/service_model.py:1985-2097` (`select_service_family_v4`);
  - `:2108-2222` (`select_service_family`);
  - the Duan call `:2055` (`duan_mean_scale` is `:1951`).
- Test: `tests/analysis/test_v4_feature_sets.py` (append).

**Interfaces:**
- Produces: a keyword `train_rho: Sequence[Mapping[str, Any]] | None = None` on both selection functions.
  - A family with `family_parts(f)[1]` is fitted, and its Duan scale estimated, on `train_rho`. Every other family uses `train`.
  - In `select_service_family_v4`, a `_rho` family in `families` with `train_rho is None` raises `ValueError("... train_rho (DR-2 R4.4 point 1)")`.
  - The default `None` leaves v3 callers byte-identical.

- [ ] Write the failing tests.
  ```python
  def test_rho_candidates_fitted_on_open_dev_train_only():
      rep, rec = sm.select_service_family_v4(train_kernel, selection, families=pv4.FAMILIES_V4,
                                              train_rho=train_open_dev, contract=v4_contract())
      assert rec["candidate_failures"] == {}
      assert set(rec["checks"]) == set(pv4.FAMILIES_V4)          # all 6 fitted and checked (record 2 §2.2-2.3)
  def test_rho_candidates_without_train_rho_refused():
      with pytest.raises(ValueError, match="train_rho"):
          sm.select_service_family_v4(train_kernel, selection, families=pv4.FAMILIES_V4)
  def test_v3_selection_unchanged_without_train_rho():   # four families, same report as before
      assert sm.select_service_family(train, sel, families=F4) == baseline_report
  ```
  Here `train_kernel` holds CL-MIX1 rows without `rho_target`.
- [ ] Run; expected FAIL: the first test shows 6 `_rho` entries in `candidate_failures` (the silent drop).
- [ ] Implement: pick the TRAIN sequence per family in the fit loops (`:2021-2031`, `:2143-2150`) and in the Duan loop.
- [ ] Run; expected PASS. Also run `tests/analysis/test_service_models.py tests/analysis/test_selection_input_contract.py`.
- [ ] Commit `git add analysis/main/service_model.py tests/analysis/test_v4_feature_sets.py`, message `fix(paper1): rho candidates fitted on OPEN-DEV TRAIN only (DR-2 R4.4 point 1), no silent drop`.

**Additions (Category A, reviewer ruling 2026-12-07 C.2)** (audit §4 A2):
- `select_service_family_v4` already refuses an empty `train` before the candidate loop (commit `56de14c`, `test_select_v4_empty_train_raises`). When this task adds `train_rho`, the same check covers it: an empty `train_rho` with a `_rho` family in `families` raises `ValueError` before the loop (no silent `NOT_QUALIFIED`). Test `test_select_v4_empty_train_rho_raises` (append to `tests/analysis/test_v4_feature_sets.py`).

### Task 3: ρ_nom through every winner-model evaluation in `evaluate.py` (coordinator's defect; Category A)

**Why:** a `*_rho` winner (3 of the 6 kernels of `FAMILIES_V4` (Category A, reviewer ruling 2026-12-08; record 2 §2.2–§2.3: six kernels)) raises in `log_rho_nom` (`service_model.py:147-157`), or shares cached values across loads, wherever `evaluate.py` builds `x` or a scoring row without `rho_target`. The scenario carries it (`evaluate.py:347-348`, `:1464`, `:1474`), and SELECTION cells carry it (`:4436`). This is a defect against signed DR-2 R4.4: the candidate is admitted, but its FINAL and G5 paths cannot evaluate it. No estimator, split or threshold changes, so it is **Category A**.

**Files:**
- Modify: `analysis/main/evaluate.py`, these sites, in one pass (AGENTS rule 4):
  - `_prefill_online_crps` `:1212-1264`: the x for the mixture, `mix_cache` key `mk`, cache key `key`;
  - FINAL loop `:1500-1540`: `row_for_scoring`, `ora_c_key`, `onl_c_key`;
  - `:1690-1745`: the same for the second loop and the B0 caches;
  - `:1746-1810`: `ora_key` / `onl_key` moment, median and quantile caches and their `x`;
  - Q1-state kernel `:2256-2275`;
  - `_draw_cached_service` `:4384-4427` (its `p_key`, `sp_key` and `x`);
  - SELECTION coverage `:4476-4490` and `:5958-5970`.
- Left unchanged, with a comment, because the S₀ model is fitted on the base family (`fit_s0`, `service_model.py:2908`) and never reads ρ: the S₀ samplers at `:1156` and `:2205`.
- Test: `tests/analysis/test_evaluation_rho_winner.py` (new).

**Interfaces:**
- Produces:
  - `evaluate._x_with_rho(model: ServiceModel, x: Mapping, rho_target: float | None) -> dict`: adds `rho_target` iff `family_parts(model.family)[1]`.
  - `evaluate._rho_key(model, rho_target) -> tuple`: `(log_rho_nom(rho_target),)` for `_rho` models, else `()`. It is appended to every cache key above.
  - `evaluate.CachedServiceSampler(service: ServiceModel, length: LengthModel, *, rho_target: float | None)`, with two methods:
    - `.online(att: PlannedAttempt, c_adm: int, q_adm: int, rng) -> float`: the body of `_draw_cached_service`, now shared;
    - `.oracle(att, c_adm, q_adm, rng, n_real: int) -> float`.
  - `evaluate_selection_adequacy` uses the sampler. Task 9 reuses it.

- [ ] Write the failing tests.
  ```python
  def test_rho_winner_final_scoring_two_loads():            # raises at HEAD
      man = freeze_fixture(winning_family="lognormal_rho")   # t10_fixtures-style frozen manifest
      rep = evaluate_final(man, [bundle(rho=0.40), bundle(rho=0.92)], expected_manifest_sha256=man.manifest_sha256)
      crps = per_run_online_crps(rep)
      assert crps["run-040"] != crps["run-092"]   # identical records, different rho -> different mixtures
  def test_rho_winner_prefill_matches_serial(monkeypatch):  # PAPER1_CRPS parallel on vs off
      assert prefilled_cache_values == serial_scored_values
  def test_rho_winner_selection_adequacy_runs():            # G5 path, Q1-state with FROZEN_WP5 fixture
      out = evaluate_selection_adequacy(sel_records_two_loads, selection_report=rep_rho, ...)
      assert out["cells"]
  def test_sampler_draws_equal_sample_online_service():
      s = CachedServiceSampler(svc, lm, rho_target=0.75)
      for seed in range(200):
          assert s.online(att, 3, 0, random.Random(seed)) == sample_online_service(
              svc, lm, {**x, "rho_target": 0.75}, {"c_adm": 3, "q_adm": 0}, att.output_max_tokens, random.Random(seed))[1]
  def test_non_rho_reports_byte_identical():   # golden: tests/analysis/fixtures/t9_v2_report_golden.json path unchanged
      ...
  ```
- [ ] Run; expected FAIL: `ValueError` from `log_rho_nom` in the first and third tests.
- [ ] Implement the helpers and apply them at every listed site.
- [ ] Run; expected PASS. Also run `tests/analysis/test_evaluation.py tests/analysis/test_crps_parallel.py tests/analysis/test_measurement_integrity_reproducers.py`.
- [ ] Commit `git add analysis/main/evaluate.py tests/analysis/test_evaluation_rho_winner.py`, message `fix(paper1): rho_nom passed to every winner-model evaluation and cache key (defect against DR-2 R4.4, Category A)`.

**Additions (Category A, reviewer ruling 2026-12-07 C.1)** (pre-DEV note 2026-12-05 §1, signed; audit §3 D1):
- `evaluate_selection_adequacy` / `verify_selection_adequacy_report` take `selection_contract` (commit `64a99d5`). **The v4 G5 call passes `selection_contract=SELECTION_CONTRACT_V4` and `declared_operating_region=V4_G5_DECLARED_OPERATING_REGION` explicitly** (both in `analysis/main/evaluate.py`); a v4 call with any other region is refused, and the code default is never used. The verifier is called with the same `selection_contract`.
- Its SELECTION records are the OPEN-DEV SELECTION rows of seeds 47, 61, 79 at RHO040/075/092 (WP5 G5 `:104`). Note for the implementer: `verify_selection_adequacy_report` requires ≥ 3 runs in **every** cell it is given, and the CL-MIX1 SELECTION cells have 2 seeds; passing all DEV SELECTION rows would make the verifier refuse. Confirm this reading with the controller before relying on it.
- `test_rho_winner_selection_adequacy_runs` above uses the v4 contract and region.

### Task 4: `fit_dev_v4`, the DEV fit that G5 needs (no FINAL input)

**Files:**
- Modify: `analysis/main/pipeline_v4.py`.
- Test: `tests/analysis/test_pipeline_v4_fit_dev.py`.

**Interfaces:**
- Consumes:
  - Task 1 (`model_rows_v4`, `dev_row_sets`);
  - Task 2 (`train_rho`);
  - `fit_length` (`length_model.py:200`);
  - `fit_length_augmented` / `score_hazard_on_selection` (`:494`, `:586`, the R3.7 side check, reported);
  - `select_service_family_v4`;
  - `fit_service(train_kernel, "token_linear", v4_contract())` for B0;
  - `select_s0_training_rows` / `fit_s0` (`service_model.py:2770`, `:2908`);
  - `diagnostics_v4.mu_hat_section` (`analysis/preregistered/diagnostics_v4.py:94-135`, giving μ̂(c) and λ̂_cap);
  - `frozen_deadlines_s` / `deadline_source` (`analysis/adapter/common.py:47-63`);
  - `primary_deadline_s`;
  - `h3_admission_independence` (`analysis/main/evaluation_v4.py:278`);
  - `compute_fitted_model_sha256` (`evaluate.py:3977`);
  - **Plan B (b4, assumed, reconcile at review):** `SelectionReport.numerical_diagnostics_by_family[f]["routine_counts"]: dict[str, int]`, with routine id `"B4"` for b4 rows. The helper `b4_fallback_rows(diag) -> int` sums the non-`"B4"` counts and is the only place that reads it.
- Produces:
  - `DevFit` (frozen dataclass), with fields:
    - `model_id`;
    - `length_model`;
    - `selection_report: SelectionReport | None`;
    - `mean_preservation: dict` (the record of `select_service_family_v4`);
    - `baseline: ServiceModel`;
    - `s0_fit`;
    - `mu_hat: dict` (the `estimate` payload, `status`, `used`);
    - `lambda_cap_rps: float | None`;
    - `deadlines_s: tuple[float, ...]`, `deadline_source: dict`, `d0_s: float`;
    - `h3: dict`, `hazard_side_check: dict`;
    - `provenance: dict` (train/selection split SHA-256 via `split_sha256`, run ids, `evidence_kind`);
    - `b4_fallback_rows_by_family: dict[str, int]`;
    - `timing_s: dict`.
  - `fit_dev_v4(campaign_dir: Path, asset_root: Path, campaign_config: Path, *, model_id: str = "main7b") -> DevFit`.
  - `write_dev_fit(fit: DevFit, out_dir: Path) -> dict` (no overwrite). It writes `dev-fit.json` with canonical bytes using the existing payload serialisers (`_length_model_to_payload`, `_selection_report_to_payload`, `_service_model_to_payload`, `s0_identity_payload`) and returns `{"path", "sha256"}`.
  - `load_dev_fit(path: Path, *, expected_sha256: str) -> DevFit`. Item 14's G5 entry point consumes this.

H3 uses OPEN-DEV SELECTION rows per seed: the residual of ln S under the winner's oracle kernel, against A_i (the number of same-run rows with `admit_s` in (admit_i, finish_i]).

- [ ] Write the failing tests (synthetic rows; the CRPS selection on a small row count, `crps_subsample` default).
  ```python
  def test_fit_dev_scores_the_12_kernels_on_open_dev_selection(dev_tree):
      fit = pv4.fit_dev_v4(dev_tree.campaign, dev_tree.assets, dev_tree.config)
      assert set(fit.selection_report.candidate_order) | set(fit.mean_preservation["candidate_failures"]) <= set(pv4.FAMILIES_V4)
      assert set(fit.mean_preservation["candidate_order"]) == set(pv4.FAMILIES_V4)
      assert fit.selection_report is None or "token_linear" not in fit.selection_report.mean_crps_by_family
      assert set(next(iter(fit.selection_report.per_run_crps_by_family.values()))) == open_dev_selection_run_ids
      assert fit.baseline.family == "token_linear"
      assert fit.d0_s == primary_deadline_from_grid_q090
  def test_fit_dev_never_opens_sealed_final(dev_tree_with_sealed_final, monkeypatch):
      opened = spy_paths(monkeypatch)        # campaign_rows._read_json and Path.read_bytes
      pv4.fit_dev_v4(...)
      assert not any("sealed-final" in p for p in opened)
  def test_dev_fit_round_trip_and_tamper():
      info = pv4.write_dev_fit(fit, tmp / "d"); assert pv4.load_dev_fit(info["path"], expected_sha256=info["sha256"]) == fit
      tamper(info["path"]); pytest.raises(ManifestIntegrityError, pv4.load_dev_fit, info["path"], expected_sha256=info["sha256"])
  def test_b4_fallback_rows_read_one_place():
      assert pv4.b4_fallback_rows({"routine_counts": {"B4": 9, "CURRENT_CLOSED_FORM": 2}}) == 2
  ```
- [ ] Run; expected FAIL.
- [ ] Implement `fit_dev_v4` as a straight sequence of the calls above, timing each step into `timing_s`.
- [ ] Run; expected PASS.
- [ ] Commit `git add analysis/main/pipeline_v4.py tests/analysis/test_pipeline_v4_fit_dev.py`, message `feat(paper1): v4 DEV fit - 12 DR-2 kernels on OPEN-DEV SELECTION, B0, S0, mu_hat, d0, H3 (no FINAL input)` (done as `5db14f5`, `8c69db2` with the 6 kernels (Category A, reviewer ruling 2026-12-08; record 2 §2.2–§2.3: six kernels)).

### Task 5: freeze receipt v2 (sealed-final digest) and the 7B v4 freeze

**Files:**
- Modify `analysis/main/service_model.py`:
  - `:75-77` (`MODEL_FREEZE_RECEIPT_SCHEMA_V2 = "paper1-model-freeze-receipt-v2"` already exists at HEAD `43e2900`, and the loader already accepts the v1 keys + `sealed_final_inventory_sha256` at `:4069`; reconcile this task with what is there before adding anything);
  - `:3929-4033` (`write_frozen_model_bundle`);
  - `:4034-…` (`load_frozen_model_bundle`; key sets `:4053-4075`).
- Modify: `analysis/main/pipeline_v4.py`.
- Test: `tests/analysis/test_pipeline_v4_freeze.py`.

**Interfaces:**
- Produces:
  - `write_frozen_model_bundle(manifest, output_dir, *, sealed_final_inventory_sha256: str | None = None, parent_manifest_sha256: str | None = None) -> dict`.
    - With both keywords `None`, the bytes are exactly as today (v1 receipt).
    - Otherwise the receipt is v2: the v1 keys plus `sealed_final_inventory_sha256` (hex64, required) and `parent_manifest_sha256` (hex64 or `null`).
  - `load_frozen_model_bundle` accepts the v1 and v2 key sets by `schema_version`.
  - `read_verified_freeze_receipt(receipt_path: Path, *, expected_receipt_sha256: str) -> dict` (verified mapping). Plan C's gate reads `sealed_final_inventory_sha256` and `parent_manifest_sha256` through it.
  - `pipeline_v4.V4_BLOCK_KEY = "v4"`: a block inside `evaluation_policy`. `_validate_freeze_context` passes unknown keys through (`required_eval_keys.issubset(...)`, `:3516`), so no validator change is needed. `pipeline_v4.v4_block(manifest) -> dict` validates it on read. It holds:
    - `mu_hat_used` (16 floats) and `mu_hat_status`;
    - `lambda_cap_rps`;
    - `d0_s`, `d0_definition`;
    - `mean_preservation`;
    - `family_set` (= `FAMILIES_V4`);
    - `rho_fit_rows = "OPEN-DEV TRAIN"`;
    - `wp5_status`;
    - `h1b` (copied from the pre-FINAL gate report, or `{"status": "NOT_RECORDED"}`);
    - `b4_fallback_rows_by_family`;
    - `dev_fit_sha256`.
  - `pipeline_v4.freeze_v4(fit: DevFit, *, q1_state_contract: Mapping, final_schedule_hashes: Mapping[str, str], h1b: Mapping | None) -> ModelManifest`. It refuses:
    - a `q1_state_contract` that is neither a valid `FROZEN_WP5` (`validate_frozen_wp5_contract`, `analysis/preregistered/wp5_contract.py:47`) nor `{"status": "UNSUPPORTED", "reason": <non-empty>}`;
    - a `None` `selection_report` unless `q1_state_contract.status == "UNSUPPORTED"`. In that case there is no eligible kernel and no M3 (record 2 of 2026-12-07 §1.1, step 3): `freeze_v4` freezes no M3 model and does not refuse the freeze; the manifest holds the length model, B0 and the L1 / L1-const inputs, M3 status `UNSUPPORTED_NO_ELIGIBLE_KERNEL`; H2, RQ3, e_spec/e_cond, G5 and H3 are NOT_EVALUATED with a reason; L1 and L1-const are scored on FINAL. There is no "best-CRPS" candidate **(Category A, reviewer ruling 2026-12-08 Q30)**. (Superseded: "M3 is descriptive (§6A.5) and the manifest's service model is the best-CRPS candidate, recorded as `NOT_QUALIFIED`".)
  - `final_schedule_hashes` holds only runs whose plan `model_id == fit.model_id` (E3, E6 for 7B). They come from `final_schedule_hashes(plans, by_run, freeze)` (`analysis/adapter/schedule.py:85`), which reads asset inventories and the scenario freeze, never `sealed-final/`.
  - `pipeline_v4.write_v4_freeze_bundle(manifest, out_dir, *, sealed_final_inventory_sha256: str, parent_manifest_sha256: str | None = None) -> dict` (refuses `None` or non-hex64 digests).

- [ ] Write the failing tests.
  ```python
  def test_v1_receipt_bytes_unchanged(manifest_fixture):    # existing callers
      assert receipt_bytes(write_frozen_model_bundle(m, d1)) == golden_v1_bytes_from_HEAD_writer
  def test_v2_receipt_round_trip_and_fields():
      info = pv4.write_v4_freeze_bundle(m, d, sealed_final_inventory_sha256="ab"*32)
      r = sm.read_verified_freeze_receipt(info["receipt_path"], expected_receipt_sha256=info["receipt_sha256"])
      assert r["schema_version"] == "paper1-model-freeze-receipt-v2"
      assert r["sealed_final_inventory_sha256"] == "ab"*32 and r["parent_manifest_sha256"] is None
      sm.load_frozen_model_bundle(info["manifest_path"], info["receipt_path"], expected_receipt_sha256=info["receipt_sha256"])
  def test_v4_freeze_refuses_missing_digest_and_unknown_wp5():
      pytest.raises(ValueError, pv4.write_v4_freeze_bundle, m, d, sealed_final_inventory_sha256=None)
      pytest.raises(ValueError, pv4.freeze_v4, fit, q1_state_contract={"status": "PENDING"}, final_schedule_hashes=h, h1b=None)
  def test_v4_block_fields(fit):
      man = pv4.freeze_v4(fit, q1_state_contract=FROZEN, final_schedule_hashes=h7b, h1b=None)
      b = pv4.v4_block(man)
      assert b["family_set"] == list(pv4.FAMILIES_V4) and b["rho_fit_rows"] == "OPEN-DEV TRAIN"
      assert len(b["mu_hat_used"]) == 16 and b["d0_s"] == fit.d0_s
      assert set(man.freeze_context.evaluation_policy["queue_policy"]["final_schedule_sha256_by_run"]) == e3_e6_7b_run_ids
  def test_g5_pass_after_freeze_input_any_time():   # §6D.12 item 4: no clock in the freeze
      assert "deadline" not in inspect.signature(pv4.freeze_v4).parameters
  ```
- [ ] Run; expected FAIL.
- [ ] Implement:
  - The receipt v2 branch.
  - `read_verified_freeze_receipt`, factored out of the existing loader's receipt half.
  - `freeze_v4`, which builds the `QueuePolicy(final_schedule_sha256_by_run=..., q1_state_contract=...)` and `build_t10_evaluation_policy(deadlines_s=..., queue_policy=..., deadline_source=...)` plus the v4 block, then `freeze_models({"length", "service", "baseline"}, report, freeze_context=...)`.
- [ ] Run; expected PASS. Also run `tests/analysis/test_service_models.py tests/analysis/test_evaluation.py tests/analysis/adapter/test_adapter.py`.
- [ ] Commit `git add analysis/main/service_model.py analysis/main/pipeline_v4.py tests/analysis/test_pipeline_v4_freeze.py`, message `feat(paper1): freeze receipt v2 commits to the sealed-final inventory digest; v4 7B freeze (sample-size record 6D.2 a)`.

**Additions (Category A, reviewer ruling 2026-12-07 C.3 and C.5)** (WP5 F4, F12; audit §4, §5):
- C.3: `freeze_v4` and `freeze_3b_v4` validate a `FROZEN_WP5` contract with `validate_frozen_wp5_contract(contract, kernel_uses_q_adm=winner.uses_q_adm)` (commit `472d291`); a `*_q` winner with `max_supported_q_adm = None` is refused. `simulate_scenario_state(..., kernel_uses_q_adm=...)` refuses the same at simulation; every new caller in this plan (Task 9 predictions, S11) passes the winner's `uses_q_adm`.
- C.5: `mean_preservation_check` returns `ratio_by_load` (the per-run ratios grouped by the rows' `rho_target`, with run ids); the `mean_preservation` record in the model-freeze record (`v4_block`, and the DevFit of Task 4) keeps it for every candidate, before and after smearing. Test `test_v4_block_mean_preservation_has_ratio_by_load` (append to `tests/analysis/test_pipeline_v4_freeze.py`).

### Task 6: the 3B manifest refers to the 7B selection report (proposal below; Category A)

**Proposal (asked for by the reviewer in b4 §8, "Separate from b4"):**
- The 3B manifest stays a v2 `ModelManifest`, so the existing verifier, loader and gate apply unchanged.
- Its `SelectionReport` is **carried**:
  - `winning_family`, `mean_crps_by_family`, `per_run_crps_by_family`, `candidate_order`, `candidate_failures`, `numerical_diagnostics_by_family` and `crps_policy` are the **7B report's values, verbatim**;
  - `winning_model` is the 3B refit (θ re-estimated on 3B TRAIN: kernel coefficients and σ, with the 7B family and features);
  - `scoring_mode = "CARRIED_FROM_7B"`.
- `selection_provenance` keeps:
  - the 7B `selection_split_sha256` and `selection_run_ids` (so the check at `service_model.py:3480-3486` holds);
  - the 3B `train_split_sha256`;
  - and adds `parent_manifest_sha256` (7B) and `parent_selection_report_sha256` (canonical SHA-256 of the 7B report payload).
- `evidence_kind` is `"CARRIED_FROM_7B_SELECTION"`.
- The 3B receipt is v2 with `parent_manifest_sha256` set.
- The loader refuses a carried report whose payload SHA-256 differs from `parent_selection_report_sha256`. The gate (Plan C) refuses a 3B receipt whose parent is not the verified 7B manifest.
- The report never prints the carried CRPS as 3B values. Table 4 has no CRPS column, and the E5 CRPS block is computed on E5 rows.

**Why Category A:**
- It implements signed DR-2 R4.6 as written: "The structure frozen on 7B is kept: family, feature set …; θ_H is re-estimated on 3B TRAIN data only."
- It chooses nothing on 3B data, scores no 3B row for selection (there are none: DR-4 `:41-42`), and changes no estimator, split, threshold or 7B payload. The 7B manifest bytes are identical.
- It adds verification only.
- It would be Category B if it selected or re-ranked a family on 3B rows, or changed the 7B freeze.

One sub-choice is an open question (Q2 below): whether a Duan factor, if the 7B winner needed one, is re-estimated on 3B TRAIN.

**Files:**
- Modify:
  - `analysis/main/service_model.py:2667-2669` (accept `"CARRIED_FROM_7B"`);
  - `:3412-3668` (`_validate_freeze_context`: the carried branch requires the two parent hex64 keys and checks the parent report digest against the embedded report);
  - `analysis/main/pipeline_v4.py`.
- Test: `tests/analysis/test_pipeline_v4_3b.py`.

**Interfaces:**
- Produces:
  - `pipeline_v4.carried_selection_report(parent: SelectionReport, refit: ServiceModel) -> SelectionReport`.
  - `pipeline_v4.fit_3b_v4(campaign_dir, asset_root, campaign_config, *, parent: ModelManifest) -> DevFit`, with `model_id="external3b"`. It refits the winner family, B0, the length hazard, μ̂_3B and the 3B deadline grid, all on 3B TRAIN (`dev_row_sets(..., require_selection=False)`).
  - `pipeline_v4.freeze_3b_v4(fit3b: DevFit, *, parent: ModelManifest, q1_state_contract, final_schedule_hashes) -> ModelManifest`, where the hashes are for the E5 runs.

- [ ] Write the failing tests.
  ```python
  def test_carried_report_verifies_and_binds_parent(man7b, fit3b):
      m3 = pv4.freeze_3b_v4(fit3b, parent=man7b, q1_state_contract=FROZEN_3B, final_schedule_hashes=h_e5)
      sm.verify_model_manifest(m3, m3.manifest_sha256)
      sp = m3.freeze_context.selection_provenance
      assert sp["parent_manifest_sha256"] == man7b.manifest_sha256
      assert m3.winning_family == man7b.winning_family and m3.service_model != man7b.service_model
      assert m3.selection_report.mean_crps_by_family == man7b.selection_report.mean_crps_by_family
  def test_carried_report_tampered_parent_digest_refused(): ...
  def test_7b_manifest_bytes_unchanged_by_carried_branch(): ...
  def test_3b_never_scores_selection(monkeypatch):
      monkeypatch.setattr(sm, "_score_fitted_family_on_selection", boom); pv4.fit_3b_v4(...)
  ```
- [ ] Run; expected FAIL.
- [ ] Implement.
- [ ] Run; expected PASS. Also run `tests/analysis/test_service_models.py`.
- [ ] Commit `git add analysis/main/service_model.py analysis/main/pipeline_v4.py tests/analysis/test_pipeline_v4_3b.py`, message `feat(paper1): 3B manifest carries the 7B selection report, bound by digest (DR-2 R4.6; Category A)`.

**Additions (Category A, reviewer ruling 2026-12-07 C.2)** (audit §4 A3, A5, A6; DR-2 R4.4 point 1, R4.6; audit C1.2b-c):
- A3: `fit_3b_v4` is tested on a v4 DEV-3B fixture (stage names `CL-MIX1-3B`, `OPEN-DEV-3B`, `model_id` `external3b`), not only on 7B-shaped rows. Test `test_fit_3b_v4_on_v4_dev3b_fixture`.
- A5: when the 7B winner is a `_rho` family, the 3B refit fits the kernel on **OPEN-DEV-3B TRAIN only** (`train_rho` of the 3B `DevRows`) and records `rho_fit_rows` (`"OPEN-DEV-3B TRAIN"`, the run ids and the row count) in the 3B `v4_block` and receipt. A row without `rho_target` is refused. Tests `test_3b_rho_winner_refit_uses_open_dev_3b_only`, `test_3b_rho_refit_rejects_missing_rho_target`.
- A6: when the `_rho` refit has fewer than 2 distinct loads, the 3B receipt records `gamma_rho_identified: false`, the fitted γ̂_ρ and the loads, and Table 4 carries a footnote saying so. Test `test_3b_rho_single_load_flagged`. (Whether OPEN-DEV-3B gets more loads is record 1 of the same ruling, Category B; this flag is needed either way.)

### Task 7: the analysis source inventory covers the v4 chain

**Files:**
- Modify: `analysis/main/service_model.py:82-96` (`REQUIRED_ANALYSIS_SOURCE_FILES`).
- Test: `tests/analysis/test_service_models.py` (append; the pin at `:1192-1193` stays).

**Interfaces:**
- Produces: the tuple becomes:
  - every `analysis/main/*.py` except `__init__.py`: the six of today, plus `evaluation_v4.py`, `service_rate.py` and `pipeline_v4.py`;
  - `analysis/adapter/common.py`, `final_bundles.py`, `model_rows.py`, `schedule.py`;
  - `analysis/preregistered/campaign_rows.py`.
- The receipt's `source_inventory_sha256` (canonical SHA of `source_file_digests` + `dependency_lock_sha256`, `service_model.py:3972-3977`) is **the analysis code hash**. The plan for item 15 adds its wrapper file to this tuple in its own commit if it lives under `analysis/`.
- Produces: `pipeline_v4.analysis_code_hash() -> str` (the same canonical SHA, computed live).

- [ ] Write the failing tests.
  ```python
  def test_required_sources_cover_the_v4_chain():
      main = {f"analysis/main/{p.name}" for p in (REPO/"analysis/main").glob("*.py") if p.name != "__init__.py"}
      assert main <= set(sm.REQUIRED_ANALYSIS_SOURCE_FILES)
      assert {"analysis/adapter/final_bundles.py", "analysis/preregistered/campaign_rows.py"} <= set(sm.REQUIRED_ANALYSIS_SOURCE_FILES)
  def test_code_hash_equals_receipt_source_inventory(tmp_path):
      info = pv4.write_v4_freeze_bundle(man, tmp_path/"b", sealed_final_inventory_sha256="ab"*32)
      assert info["receipt"]["source_inventory_sha256"] == pv4.analysis_code_hash()
  ```
- [ ] Run; expected FAIL.
- [ ] Implement.
- [ ] Run; expected PASS. Also run every test that freezes (`tests/analysis/test_evaluation.py tests/analysis/test_dr3_baseline.py tests/analysis/adapter/test_adapter.py tests/test_nvidia_remediation_audit.py`). They compute digests live. A failing pin here means a hard-coded key set: report it, do not edit its expected value.
- [ ] Commit `git add analysis/main/service_model.py analysis/main/pipeline_v4.py tests/analysis/test_service_models.py`, message `feat(paper1): source inventory covers the v4 chain; analysis code hash = receipt source_inventory_sha256`.

**Additions (Category A, reviewer ruling 2026-12-07 C.4):** the five modules `analysis/preregistered/s7_capacity_sensitivity.py`, `diagnostics_v4.py`, `measurement_checks_v4.py`, `measurement_report_v4.py` and `analysis/main/service_rate.py` are already in `REQUIRED_ANALYSIS_SOURCE_FILES` (C.4 commit), and `analysis/main/pipeline_v4.py` already exists (it holds `s7_block_v4` and `m8_final_v4`). This task adds the rest of its list (including `pipeline_v4.py`) and `analysis_code_hash()`. `tests/analysis/test_pipeline_v4_s7_m8.py::test_source_inventory_changes_when_s7_or_m8_bytes_change` checks the inventory today; add the same check through `analysis_code_hash()` here.

### Task 8: v4 FINAL bundles (adapter): deadlines and transfer mode by model

**Files:**
- Modify:
  - `analysis/adapter/final_bundles.py:81-170`: `deadlines` per bundle from the run's `model_id` (today `frozen_deadlines_s(freeze, "main7b")` for all runs, `:95`); record `oracle_output_tokens` unchanged; `rho_target` already set (`:142`);
  - `analysis/adapter/common.py:34-36`: `transfer_mode`.
- Test: `tests/analysis/adapter/test_adapter_v4.py`.

**Interfaces:**
- Produces:
  - `transfer_mode(stage: str, *, campaign_version: int = 3) -> str`:
    - v3: unchanged;
    - v4: `"CALIBRATED"` for E5 (DR-2 R4.6 replaces the D9 deferral; A-1 Табл. 4 "Recalibrated is the primary 3B result"). The zero-shot block is produced by `evaluate_e5_v4` from the same bundles, not by a second bundle set.
  - `final_bundles(..., models: Collection[str] | None = None)`. It filters the FINAL runs to those models before reading. Gate binding by model is Plan C's change to `_bind_gate` (`:61-79`). Interface assumed: the gate compares only the runs of the manifest's model.

- [ ] Write the failing tests.
  ```python
  def test_e5_bundles_use_the_3b_grid(v4_final_tree):
      b = fb.final_bundles(..., models=["external3b"])[0]
      assert all(x["Deadlines"] == list(frozen_deadlines_s(freeze, "external3b")) for x in b)
      assert {x["transfer_mode"] for x in b} == {"CALIBRATED"}
  def test_v3_transfer_mode_unchanged():
      assert transfer_mode("E5") == "ZERO_SHOT"
  ```
- [ ] Run; expected FAIL.
- [ ] Implement.
- [ ] Run; expected PASS, and `tests/analysis/adapter/test_adapter.py` unchanged.
- [ ] Commit `git add analysis/adapter/final_bundles.py analysis/adapter/common.py tests/analysis/adapter/test_adapter_v4.py`, message `feat(paper1): v4 FINAL bundles - deadline grid by model, E5 calibrated (DR-2 R4.6)`.

### Task 9: per-run measured metrics and model predictions

**Files:**
- Modify: `analysis/main/pipeline_v4.py`.
- Test: `tests/analysis/test_pipeline_v4_predict.py`.

**Interfaces:**
- Consumes:
  - `build_queue_scenario` (`evaluate.py:330`);
  - `simulate_scenario_lps` (`queue_models.py:1368`; `queue_model` `"L1"` / `"L1-const"`);
  - `simulate_scenario_state` (`:634`);
  - `CachedServiceSampler` (Task 3);
  - `run_metrics` (`:1141`);
  - `measured_summary` / `prediction_summary` (`evaluation_v4.py:52-88`).
- Produces:
  - `MODELS_V4 = ("L1-const", "L1", "M3-online", "M3-oracle")`.
  - `measured_run(bundle, *, deadlines_s, timeout_s=300.0) -> dict`: `run_metrics` over the completed records, with `n_attempts` = scheduled measurement attempts.
  - `predict_run(scenario, manifest, *, model: str, mu: Sequence[float], deadlines_s, timeout_s=300.0) -> QueuePrediction`:
    - M3-online uses `CachedServiceSampler(...).online`, and M3-oracle uses `.oracle` with `att.oracle_output_tokens`.
    - Both go through `simulate_scenario_state`, so both use the seed label `"Q1-state"`. That is the existing CRN rule (old plan Q9).
    - M3 returns `UNSUPPORTED_STATE_CONTRACT` unless the manifest's contract is `FROZEN_WP5`. That status is not caught.
  - `cdf_grid_run(scenario, manifest, *, model, grid_s, replications=20) -> list[float]` (Fig. 6, descriptive).

- [ ] Write the failing tests.
  ```python
  def test_measured_run_matches_run_metrics_by_hand(): ...      # two runs, values by hand
  def test_l1_prediction_equals_simulate_scenario_lps(): ...
  def test_m3_rho_kernel_runs_at_rho_020():                    # lognormal_rho 7B winner, rho 0.20 inside [0.20, 0.92], not clamped (Category A, reviewer ruling 2026-12-08; record 1 §5b: per-model clamp)
      p = pv4.predict_run(sc_020, man_rho, model="M3-online", mu=MU, deadlines_s=DL)
      assert p.status == "SIMULATED"
  def test_m3_not_frozen_gives_no_number():
      assert pv4.predict_run(sc, man_unsupported, model="M3-online", ...).status == "UNSUPPORTED_STATE_CONTRACT"
  def test_timeout_counts_as_unresolved(): ...                  # R6.4, 300 s
  ```
- [ ] Run; expected FAIL.
- [ ] Implement.
- [ ] Run; expected PASS.
- [ ] Commit `git add analysis/main/pipeline_v4.py tests/analysis/test_pipeline_v4_predict.py`, message `feat(paper1): v4 per-run measured metrics and L1, L1-const, M3 online/oracle predictions`.

### Task 10: `evaluate_final_v4` and `evaluate_e5_v4`

**Files:**
- Modify: `analysis/main/pipeline_v4.py`.
- Test: `tests/analysis/test_pipeline_v4_evaluate.py`.

**Interfaces:**
- Consumes:
  - `evaluate_cell`, `paired_difference`, `e6_contrast`, `first_n_by_arrival_index`, `lambda_max`, `build_report`, `p99_completion_floor` (`evaluation_v4.py:128-137`; its values come from item 1);
  - `build_run_blocks` (`uncertainty.py:598`), `evaluate_near_zero_or_relative_metric` (`:1160`), `evaluate_tail_p99_metric` (`:1323`), `_make_equal_run_mean_callable` (`:1710`), `evaluate._evaluate_deadline_metric` (`evaluate.py:1011`);
  - `score_service_observation`, `crps_subsample_request_ids`, `crps_subsample_block` (b3);
  - `lps_sojourn_cdf`, `l1_const_rates`.
- Produces:
  - `sensitivity_block(bundles_by_run, predicted_by_run, metric, *, cell_key, d0_s, policy) -> dict` with keys `bootstrap_verdict`, `interval`, `flags`, `method="HIERARCHICAL_BOOTSTRAP_T10"`. The observed side is request blocks per run, and the predicted side is the equal-run mean of the per-run predictions of the drawn runs. This is Q3 below.
  - `evaluate_final_v4(manifest, bundles, *, expected_manifest_sha256: str) -> dict`, which:
    - verifies the manifest;
    - builds cells `"E3:<rho>"` and `"E6:0.75"` (descriptive);
    - computes per model the cell verdicts for the four metrics, with the sensitivity block;
    - computes the comparisons:
      - H1 (L1 E[T] PASS at every load ≤ 0.75 and p99 at 0.92 not PASS; INCONCLUSIVE → `UNDECIDED`);
      - H2 (`paired_difference` of |e_p99| M3-online vs M3-oracle at 0.85 and 0.92; `NOT_TESTED` unless `wp5_status == "FROZEN_WP5"`);
      - H4 (`paired_difference` of e_ET, L1 vs L1-const at 0.20–0.75; supported if `A_SMALLER` at ≥ 3 of 4);
      - RQ3 (e_len, e_abs);
    - the H1b check against `v4_block["h1b"]`;
    - the CRPS block (Fig. 5a: winner online, winner oracle, B0 online on the b3 subsample);
    - `b4_fallback_rows_by_family` (selection plus FINAL, `flagged` if non-zero; b4 §8 point 4);
    - the stationary curves (Fig. 3 grid d at q0.50/0.90/0.95);
    - λ_max per R5.8;
    - E6 contrast against E3 ≤ 2 000;
    - the declarations of sample-size §5 copied as labels;
    - the load notes (Category A, reviewer ruling 2026-12-08; record 1 §5b: per-model clamp): no "clamped" note at 7B's 0.20 (inside 7B's TRAIN range [0.20, 0.92]); the note on FINAL loads that coincide with TRAIN loads (7B: 0.20, 0.40, 0.75, 0.92; 3B E5: 0.40, 0.85; record 1 §5e manuscript note). Previously: "outside the DEV load range (clamped)" at 0.20 iff `_rho`.
  - It returns `build_report(...)` with the blocks above.
  - `evaluate_e5_v4(manifest_7b, manifest_3b, bundles_e5, *, expected_sha256_7b, expected_sha256_3b) -> dict`:
    - `CALIBRATED` uses the 3B models and μ̂_3B;
    - `ZERO_SHOT` uses the 7B models and μ̂_7B;
    - both use the 3B deadline grid and d₀ from `manifest_3b`;
    - it covers loads 0.40 and 0.85 and models L1, M3-online;
    - `manifest_3b is None` gives `{"status": "NOT_EVALUATED", "reason": "3B MF not frozen"}` (§6A.5).

- [ ] Write the failing tests (tiny synthetic bundles, R = 5 via `QueuePolicy(mc_replications=5)` in a test manifest).
  ```python
  def test_per_run_errors_recompute_from_per_run_metrics(rep): ...     # spec S10 acceptance
  def test_every_table3_cell_has_verdict_interval_and_sensitivity(rep):
      for load in E3_LOADS:
          for m in ("L1-const", "L1", "M3-online"):
              for met in ("mean", "p95", "p99", "deadline"):
                  row = rep["rq2_cells"][f"E3:{load:.2f}"][m]["metrics"][met]
                  assert row["verdict"] in {"PASS", "FAIL", "INCONCLUSIVE"} and "bootstrap_verdict" in row["sensitivity"]
  def test_h2_not_tested_without_frozen_wp5(rep_unsupported):
      assert rep_unsupported["comparisons"]["H2"]["status"] == "NOT_TESTED"
  def test_h4_needs_three_of_four(): ...
  def test_fallback_rows_flagged(): ...
  def test_e5_two_modes_and_not_evaluated(): ...
  def test_labels_grep_no_v3_mapping_in_v4_output(rep):     # spec S10 test
      assert "RQ4a" not in json.dumps(rep["rq_labels"])
  ```
- [ ] Run; expected FAIL.
- [ ] Implement.
- [ ] Run; expected PASS. Also run `tests/analysis/test_v4_evaluation.py`.
- [ ] Commit `git add analysis/main/pipeline_v4.py tests/analysis/test_pipeline_v4_evaluate.py`, message `feat(paper1): v4 FINAL evaluation - cells, sensitivity, H1/H2/H4, RQ3, CRPS, E5 calibrated and zero-shot`.

**Additions (Category A, reviewer ruling 2026-12-07 C.4)** (sample-size record §5 S7, §6D.9; DR-4 §4 M8, DR-3 R3.11; audit §6 C6):
- `evaluate_final_v4` adds `rep["s7"] = pipeline_v4.s7_block_v4(...)` (measured E3 0.85/0.92 per-run metrics, `predict(f)` built from Task 9 with the uniform speed factor, the primary verdicts of Table 3, the Wald interval of μ̂(16), the S6 ratio of the seed-1101 pair, host-changed run ids) and `rep["m8_final"] = pipeline_v4.m8_final_v4(...)` (FINAL records joined to the inventory by `request_id`, the FINAL repeat subset, `load_by_run` of the E3 runs). Both are reported only; neither changes a verdict.
- **Completion floors (Category A, reviewer ruling 2026-12-07, record 1 §12 item 6a; two floors per record 1 §6.2)** (signed sample-size record §4 B1, §9 pins; code `f05ea3f`, split into two floors in the round-3 commit): every p99 verdict calls `p99_completion_floor(cell_key, policy, campaign_contract=V4_CAMPAIGN_CONTRACT)`, i.e. the **p99 floor** `v4_p99_completion_floor` (1 000 at E3 0.20/0.40/0.60, 5 000 at 0.75, 2 000 at 0.85, 10 000 at 0.92 and E4, 2 000 elsewhere). `sensitivity_block` passes the **ordinary floor** `completion_floor=v4_ordinary_completion_floor(cell_key)` (1 000 at E3 0.20/0.40/0.60, 2 000 elsewhere) to `evaluate_near_zero_or_relative_metric` for mean and p95 (and the on-time probability), and the **p99 floor** `completion_floor=v4_p99_completion_floor(cell_key)` to `evaluate_tail_p99_metric`; only `v4_is_tail_cell` cells are tail cells. Both functions refuse an E3/E4 key outside the signed set. Without these arguments the frozen v2/v3 floors apply. Test `test_evaluate_final_v4_uses_the_b1_floors`: a 1 000-run E3:0.20 cell has no `INSUFFICIENT_COMPLETIONS`; a 3 000-run E3:0.75 cell and a 9 600-run E3:0.92 cell are sufficient for mean/p95 and INSUFFICIENT for p99.
- End-to-end test, in this task and before Task 16: `tests/analysis/test_pipeline_v4_s7_m8.py::test_evaluate_final_v4_wires_s7_and_m8_end_to_end`: S7 status `COMPUTED` for E3:0.85/0.92; S7 primary verdicts equal Table 3; labels ROBUST / CAPACITY_SENSITIVE with ≥ 1 sensitive fixture cell; **Table 3 byte-identical with and without the S7 block**; M8 `REPORTED` per load; `analysis_code_hash()` changes when the S7 or M8 module bytes change.

**Additions (Category A, reviewer ruling 2026-12-08)** (record 2 of 2026-12-07 §1.1–§1.4, §4; DR-5 R5.7; batch plan A5):
- **H2 rule.** H2's statistic and rule are unchanged (DR-5 R5.7; record 2 §1.5, §4.4): Δ_r = |e_p99,r(M3-online)| − |e_p99,r(M3-oracle)| per FINAL run at 0.85 and 0.92, with the DR-5 §3 interval. "M3 qualified" now means technical & support validity (record 2 §1.1: G1–G4, G6, G7 + an eligible kernel, i.e. `wp5_status == "FROZEN_WP5"` after the TSV re-sign); H2 is `NOT_TESTED` only when WP5 is not frozen on TSV. A G5 FAIL or INCONCLUSIVE no longer makes H2 `NOT_TESTED`; the H2 block carries the G5 label, and its verdict text says "within M3 as specified" (record 2 §1 counter-argument 2).
- **Decomposition (record 2 §4).** M3-empPMF (same frozen kernel and random numbers as M3-online; N from the TRAIN empirical capped PMF of N per L_bin, fitted on the length-fit TRAIN rows only) is a diagnostic variant with no verdict and no Table 3 column. Per FINAL run at 0.85 and 0.92: e_spec,r = |e_p99,r(M3-online)| − |e_p99,r(M3-empPMF)|, e_cond,r = |e_p99,r(M3-empPMF)| − |e_p99,r(M3-oracle)|, with e_spec,r + e_cond,r = Δ_r exactly. Registered secondary comparison: e_cond > 0 at 0.85 and at 0.92 with the DR-5 §3 interval; it does not change H2 or any scenario. Built under batch-plan A5 (Tasks 9, 10, 12). Tests: identity to 1e-12 on a synthetic world; empPMF fitted on TRAIN rows only (FINAL spy).
- **Claims (record 2 §1.3).** "M3 is adequate in region R" only if G5 = PASS and the FINAL verdicts pass in R; otherwise the M3 FINAL numbers carry the G5 label.

### Task 11: CLI and the FINAL spy tests

**Files:**
- Modify: `analysis/main/pipeline_v4.py` (`main(argv)`).
- Test: `tests/analysis/test_pipeline_v4_cli.py`.

**Interfaces:**
- Produces: `python -m analysis.main.pipeline_v4` with the subcommands below. Every subcommand refuses to overwrite `--out`, and `--rehearsal` uses `analysis_guard` / `allow_rehearsal_data` as `diagnostics_v4.main` does (`diagnostics_v4.py:289-321`).
  - `fit-dev --campaign-dir --asset-root --config --model-id --out`
  - `freeze --dev-fit --dev-fit-sha256 --wp5-contract <json> --pre-final-gate <json, optional> --final-config --asset-root --campaign-dir --sealed-final-inventory-sha256 --out`
  - `freeze-3b --dev-fit ... --parent-manifest --parent-receipt --parent-receipt-sha256 ... --sealed-final-inventory-sha256 --out`
  - `evaluate --manifest --receipt --receipt-sha256 [--manifest-3b --receipt-3b --receipt-3b-sha256] --campaign-dir --asset-root --final-config --out`
- **Assumed from Plan C:** `evaluate` opens FINAL only through Plan C's gate entry point: `open_final_gate(manifest_path, receipt_path, *, expected_receipt_sha256, ...) -> FinalGate`, extended by Plan C with the inventory-digest check, the 3B binding and the opening log. Task 11 starts after Plan C's gate is merged and uses its exact signature.

- [ ] Write the failing tests.
  ```python
  def test_fit_dev_and_freeze_open_no_sealed_final(tree, monkeypatch):
      opened = spy_paths(monkeypatch)
      assert pv4.main(["fit-dev", ...]) == 0 and pv4.main(["freeze", ...]) == 0
      assert not any("sealed-final" in p for p in opened)
  def test_evaluate_refuses_without_verified_gate(tree):
      assert pv4.main(["evaluate", "--receipt-sha256", "0"*64, ...]) == 2
  def test_refuses_overwrite(tmp_path): ...
  ```
- [ ] Run; expected FAIL.
- [ ] Implement.
- [ ] Run; expected PASS.
- [ ] Commit `git add analysis/main/pipeline_v4.py tests/analysis/test_pipeline_v4_cli.py`, message `feat(paper1): pipeline_v4 CLI - fit-dev, freeze, freeze-3b, evaluate; FINAL spy tests`.

### Task 12: display items (Tables 3–4, Figs. 2–6)

**Files:**
- Create: `analysis/rehearsal/display_v4.py` (style of `analysis/rehearsal/headline.py`; not in the code hash).
- Test: `tests/analysis/test_display_v4.py`.

**Interfaces:**
- Produces:
  - `table3(report, *, labels: Mapping[str, str]) -> list[dict]`;
  - `table3_markdown(rows) -> str`;
  - `table4(report_e5, *, labels) -> list[dict]`;
  - `fig2_svg(dev_fit_7b, dev_fit_3b, *, labels) -> str`;
  - `fig3_svg(report, *, labels) -> str`;
  - `fig4_svg(report, *, labels) -> str`;
  - `fig5_svg(report, *, labels) -> str` (panel b prints "not evaluated" with the gate when WP5 is not frozen);
  - `fig6_svg(report, *, labels) -> str` (eight runs at 0.92);
  - `ENGLISH_LABELS: dict`. Every text drawn comes from `labels` (old plan Q8). The rehearsal label "synthetic rehearsal" is passed by the S11 runner.

- [ ] Write the failing tests:
  - Table 3 has 6 rows × {L1-const, L1, M3-online} with e_p99, e_deadline, interval and verdict, plus the G5 status beside the M3 rows (record 2 §1.4) and the TRAIN-load note of Task 10 (no clamped note at 0.20 for 7B) (Category A, reviewer ruling 2026-12-08; record 1 §5b: per-model clamp);
  - Table 4 has 2 loads × {L1, M3-online} × {CALIBRATED, ZERO_SHOT};
  - each SVG parses (`xml.etree.ElementTree.fromstring`) and contains every label value passed and units "s" / "rps";
  - Fig. 6 states "8 FINAL runs".
- [ ] Run; expected FAIL.
- [ ] Implement.
- [ ] Run; expected PASS.
- [ ] Commit `git add analysis/rehearsal/display_v4.py tests/analysis/test_display_v4.py`, message `feat(paper1): v4 display items - Tables 3-4, Figs. 2-6 with label parameters`.

### Task 13: synthetic worlds W1–W3 and WP, and the missing D-G2 checks

**Files:**
- Create: `analysis/rehearsal/worlds_v4.py`.
- Test: `tests/analysis/test_worlds_v4.py`.

**Interfaces:**
- Produces: `World` (frozen dataclass: `name`, `k=16`, `marks`, `simulate(arrivals | closed_k, requests, seed) -> WorldRun`). `WorldRun` holds, per request: admit, finish, W, S, T, C_adm, Q_adm, N, L, M, and the admission event list (QUEUED/FIRST_SCHEDULED/COMPLETED with ns times).
- The W1–W3 definitions are re-implemented from the reference archive's docstring (`paper1_reference_numerics.zip` `queueref/worlds.py`, SHA-256 `bb716a1f…`; read for the definitions only, no code copied):
  - τ(c) = 0.012 (1 + 0.5 (c−1)/15) s;
  - κ = (1/10 000)/0.012;
  - MIX1 marks (64, 32), (256, 128), (1024, 256), (4096, 512), with L log-uniform on [0.75 L, 1.33 L];
  - N = min(M, max(1, round(M e^{m0 + Z}))), with m0 solved by bisection so that E[N] = 0.75 M (pure Python, `math.erf`);
  - closed-loop think time Exp(5 ms);
  - **W1:** birth–death with μ(c) = c / (τ(c) E[w]), E[w] = E[N] + κ E[L];
  - **W2:** K slots, ln S = b0 + 0.08 ln(1+L) + 0.95 ln(1+N) + (ln 1.5 / ln 16) ln C_adm + 0.25 ε, with b0 such that E[S | C = 1] = τ(1) E[w];
  - **W3:** dynamic LPS with w = N + κ L.
- **WP:** the planning world of `docs/evidence/sample-size-planning-2026-12-04/scripts/s11_planning.py:1-21`, `:84-123`:
  - K = 16 dynamic sharing;
  - tpot 11.34 / 11.80 / 15.34 ms at c = 1 / 4 / 16, linear between;
  - prefill token equivalents by mark;
  - (L, N) resampled from `outputs/world-cal-pilot2.json`, read by path with its SHA-256 pinned from the evidence README §6 (numbers only, PILOT_ONLY; nothing is fitted on it; it is the world's truth).
- `true_mu(world) -> tuple[float, ...] | None` (W1, W3; `None` for W2 and WP).

- [ ] Write the failing tests (slow-marked where > 30 s).
  ```python
  def test_m0_gives_mean_075M(): assert abs(mean_N(sample=200_000) / M - 0.75) < 0.005
  def test_w1_is_birth_death_with_true_mu(): ...        # mean T vs lps_mean_T within 2 MC SE, long horizon
  def test_w3_exponential_work_equals_w1(): ...         # D-G2 "dynamic LPS with Exp work == birth-death"
  def test_little_law_simulate_lps_once_and_state():   # D-G2 row "Little's law on every simulator", 2 MC SE
      ...
  def test_wp_matches_planning_world_means():          # vs s11-planning-full.json world.mu within 1 %
      ...
  ```
  The other D-G2 rows already exist and are cited, not duplicated:
  - CTMC (`tests/analysis/test_queue_models_finite_window.py:234`);
  - Erlang C (`:246`);
  - M/M/1 (`:256`);
  - P–K (`:263`);
  - M3 K = 1 vs serial (`tests/analysis/test_queue_models.py:40`, `:234`; `tests/analysis/test_measurement_integrity_reproducers.py:514`).
- [ ] Run; expected FAIL.
- [ ] Implement.
- [ ] Run; expected PASS.
- [ ] Commit `git add analysis/rehearsal/worlds_v4.py tests/analysis/test_worlds_v4.py`, message `test(paper1): synthetic worlds W1-W3 and the planning world WP; Little's law on the simulators`.

### Task 14: v4 tree writer for world runs

**Files:**
- Create: `analysis/rehearsal/v4_tree.py`.
- Test: `tests/analysis/test_v4_tree.py`.

**Interfaces:**
- Consumes:
  - `paper1.nvidia_contract.expand_runs` / `load_campaign` (run ids, splits, cells of `configs/nvidia-campaign-v4-dev.toml` and `-main.toml`);
  - `paper1.nvidia_campaign.write_run_bundle` (`src/paper1/nvidia_campaign.py:468`);
  - `paper1.nvidia_runtime.request_row_to_dict` (`src/paper1/nvidia_runtime.py:5392`);
  - the scenario-freeze writer conventions of `tests/analysis/campaign_fixture.py:37-185` (ledger, asset manifest, inventories, `qualification/scenario-freeze.json`).

  Production serialisers are called wherever they exist, so the formats cannot drift.
- Produces: `write_world_tree(root: Path, world: World, *, config: Path, sizes: Mapping[str, int], seeds_override: Mapping[str, tuple[int, ...]] | None = None) -> WorldTree`. `WorldTree` has `campaign_dir`, `asset_root`, `config`, `sealed_final_inventory_sha256`. The writer produces:
  - every stage of the v4 DEV and main configs with at least one run (old plan Q4), with FINAL runs under `sealed-final/`;
  - the admission-trace sidecar per run, the measurement origin and the schedule evidence;
  - `qualification/capacity-<model>.json`;
  - the DEADLINE-CAL grid from a world run at 0.40, seed 101, through `paper1.nvidia_calibration._compute_deadline_grid`, as `analysis/rehearsal/pipeline.py:193-216` does.
  - The digest comes from Plan C's inventory function (assumed name `sealed_final_inventory_sha256(campaign_dir) -> str`; reconcile at review).

- [ ] Write the failing tests (small sizes: 40 requests per run):
  - `load_rows` (TRAIN, SELECTION) reads every DEV run with `excluded == []`;
  - `diagnostics_v4.build_diagnostics` returns `mu_hat` `COMPUTED`;
  - `measurement_report_v4.build_report` has no blocking failure;
  - `load_rows(..., splits=["FINAL"])` without a gate raises `ForbiddenSplitError`;
  - `fit_dev_v4` runs on the tree.
- [ ] Run; expected FAIL.
- [ ] Implement.
- [ ] Run; expected PASS.
- [ ] Commit `git add analysis/rehearsal/v4_tree.py tests/analysis/test_v4_tree.py`, message `test(paper1): v4 campaign tree writer for synthetic world runs (production serialisers)`.

### Task 15: S11 runner, world acceptance and the A3 comparator

**Files:**
- Create:
  - `analysis/rehearsal/s11_v4.py` (runner + comparators; drives `pipeline_v4.main` exactly as on real data, with `--rehearsal`);
  - `tests/analysis/test_s11_v4.py`.

**Interfaces:**
- Produces:
  - `run_world(world, root, *, design: str) -> dict`, with `design ∈ {"reference", "signed"}`:
    - `reference`: the archive sizes, i.e. CL k ∈ {1, 2, 4, 8, 12, 16} × seeds 11, 29 (2 000 at k = 1, 1 000 else); OPEN-DEV 0.40/0.75/0.92 × 2 000; FINAL 6 loads × seeds 11, 29, 47, 1001, 1002, 1003 × 2 000; plus the SELECTION and E1 runs the production chain needs;
    - `signed`: the sample-size §2 design.
    - It runs `fit-dev → freeze (FROZEN_WP5 contract built from the world's known K = 16) → freeze-3b → evaluate`, writes the report and display items, and returns them.
  - `compare_reference(report, world) -> dict`. It checks against `tests/analysis/fixtures/v4_reference/verdicts.json` (columns `world, model, rho_nom, metric, e_bar, ci_lo, ci_hi, tol, verdict`; models L1, L1-const, M3-online, M3-oracle; `"L1(mu true)"` is listed as not compared):
    - A cell is **near-threshold** iff min over the endpoints {ci_lo, ci_hi} and the bounds {−tol, +tol} of |endpoint − bound| < 2 MC SE.
    - MC SE = √Σ_r (pred_mcse_r / measured_r)² / q from `runs_errors.json` (absolute for P_d0).
    - Near-threshold cells accept {reference, `INCONCLUSIVE`}. Every other cell must be equal.
    - **Key cells must be equal with no exception:** H1 (L1, p99, 0.92) in W1, W2, W3; H4 (mean, loads 0.20–0.75, L1 and L1-const).
    - A key cell that is near-threshold is returned as `REPORT_TO_RESEARCHER`, not accepted.
  - `mu_check(report_fit, world) -> dict`: |μ̂(c) − μ(c)| ≤ 3 SE at every c and < 3 % at CL levels (W1, W3).
  - `a3_compare(report, planning: Mapping) -> dict`. For every cell `"<load>:<n>"` of the signed design (`0.20:1000`, `0.40:1000`, `0.60:1000`, `0.75:5000`, `0.85:10333`, `0.92:10333`) and every key `"<model>:<metric>"` present in both:
    - S11 half-width = (ci_hi − ci_lo)/2 from the report;
    - planning half-width = `hw8` at 0.85 and 0.92, else `hw6`;
    - `"H2:p99"` against the report's H2 `paired_difference` ci;
    - `STOP` iff any ratio > 1.5;
    - cells without a counterpart (L1-const, absolute-error cells) are listed under `not_gated`.

- [ ] Write the failing tests:
  ```python
  def test_near_threshold_rule_by_hand(): ...      # synthetic verdict rows, MC SE by hand
  def test_key_cell_near_threshold_is_reported_not_accepted(): ...
  def test_a3_uses_hw8_at_085_092_and_flags_ratio_above_15():
      planning = {"cells": {"0.92:10333": {"L1:p99": {"hw6": 0.245, "hw8": 0.195}}}}
      rep = fake_report({"E3:0.92": {"L1": {"p99": (0.10, 0.10 + 2*0.30)}}})   # hw 0.30 > 1.5*0.195
      assert pv4s11.a3_compare(rep, planning)["status"] == "STOP"
  @pytest.mark.slow
  def test_w1_reference(tmp_path): out = run_world(W1, tmp_path, design="reference"); assert accepted(out) and w1_l1_p99_092 == "PASS"
  @pytest.mark.slow
  def test_w2_reference(tmp_path): ...    # M3 PASS cells as verdicts.json
  @pytest.mark.slow
  def test_w3_reference(tmp_path): ...    # L1 mean PASS, p99 at 0.92 FAIL
  ```
- [ ] Run; expected FAIL.
- [ ] Implement.
- [ ] Before running any slow world test, write `docs/evidence/s11-frozen-chain-2026-12/README.md` §1. List, from `verdicts.json`, the near-threshold cells and any key cell among them (old plan §6 last paragraph). If a key cell is near-threshold, stop and report.
- [ ] Run the fast tests; expected PASS. Run one slow world test at reduced FINAL n (300) to measure the time, and write the projected time of the full runs in the README §1 (old plan Q5).
- [ ] Commit `git add analysis/rehearsal/s11_v4.py tests/analysis/test_s11_v4.py docs/evidence/s11-frozen-chain-2026-12/README.md`, message `test(paper1): S11 runner, reference-verdict comparison with the near-threshold rule, A3 comparator`.

### Task 16: freeze the analysis code hash, then run S11 (checkpoint; stop and report)

**Prerequisites (all merged on the execution branch):**
- this plan's Tasks 1–15;
- item 1 (analysis part: floors 1 000 / 5 000, q = 8);
- item 13 (Plan C gate);
- item 14 (pre-FINAL gate tooling, WP5 G1–G7 entry point);
- item 15 (S7 wrapper);
- item 16 (b4, Plan B).

The full suite is green on Python 3.12. Known baseline failures stay `xfail(strict=True)`.

**Files:**
- Create: `docs/evidence/s11-frozen-chain-2026-12/` (`README.md` §2–§5, `outputs/*.json`, `outputs/*.svg`).

- [ ] Run the full suite. Record the exact command and the passed / failed / xfailed counts.
- [ ] Compute `python -I -B -c "from analysis.main.pipeline_v4 import analysis_code_hash; print(analysis_code_hash())"`. Record it with the commit hash and the `REQUIRED_ANALYSIS_SOURCE_FILES` list in README §2. **This is the frozen analysis code hash.** From here on, any change to a listed file voids it.
- [ ] Run `python -I -B -m analysis.rehearsal.s11_v4 --world W1 --world W2 --world W3 --design reference --out docs/evidence/s11-frozen-chain-2026-12/outputs/reference` (background; projected time from Task 15).
- [ ] Run `python -I -B -m analysis.rehearsal.s11_v4 --world WP --design signed --planning docs/evidence/sample-size-planning-2026-12-04/outputs/s11-planning-full.json --out docs/evidence/s11-frozen-chain-2026-12/outputs/signed`.
  - **Correction (reviewer round 37 item 3, 2026-12-18):** the command `s11_v4 --world …` above does not exist (`analysis.rehearsal.s11_v4` has only `planning` and `merge`). The two runs are replaced by the evidence driver `docs/evidence/s11-frozen-chain-2026-12/tools/s11_world_run.py` (calls `worlds_v4` and `s11_v4.run_world` only; W1 with `wp5="gates"`, round 37 item 2 a) and the comparison script `docs/evidence/s11-frozen-chain-2026-12/tools/s11_compare.py` (`compare_reference`, `mu_check`, `a3_compare`); commands, seeds and SHA-256 in that bundle's README.
  - **Correction (reviewer rounds 38–39, 2026-12-19):** the condition "key cells equal the fixture, no exception" cannot be met at the reference design: the frozen chain's completion floor (at least 10 000 completed requests per E3 run at 0.92 for a p99 verdict; 2 000 at the reference design) leaves the H1 key cell INCONCLUSIVE regardless of the model. It is replaced by the W1 check at the signed design (10 world seeds; pre-set rule round 38 item 2 (c)), evidence `docs/evidence/w1-signed-design-2026-12-19/` (`947836b`, addendum `38f52d7`).
- [ ] Check that every manifest in the outputs has `source_inventory_sha256` equal to the recorded hash.
- [ ] Write README §3 (world acceptance per cell: equal / near-threshold accepted / mismatch), §4 (A3 table: cell, S11 hw, planning hw, ratio, `not_gated` list), §5 (b4 fallback counts, runtime, what was not verified).
- [ ] Commit `git add docs/evidence/s11-frozen-chain-2026-12`, message `docs(paper1): S11 on the frozen chain - analysis code hash, world acceptance, gate A3`.
- [ ] **Stop.** Report the verdict:
  - A3 `PASS`/`STOP`;
  - any mismatching non-near-threshold cell;
  - any key cell reported.

  Do not tune a world, a tolerance or a threshold. DEV waits for the reading.

**Additions (Category A, reviewer ruling 2026-12-08)** (record 2 of 2026-12-07 §1.6, ruling part D; batch plan A8):
- The S11 stop rule on P(G5 = PASS) < 0.8 (pre-DEV note `:48`) lapses. S11 reports instead, from the WP world (with the record 1 TRAIN cells: 7B and 3B OPEN-DEV 0.20, the 3B loads, K12-3B), two probabilities: **P(at least one eligible kernel)** (`select_service_family_v4` step 1 or the Duan step 2) and **P(all TSV gates pass, including c support to 16)** (G1–G4, G6, G7 with `max_supported_c_adm = 16`). **Stop line 0.8** on each: below it, stop and report before DEV. G5 is still computed in the worlds and reported as a diagnostic; it is not a stop line.
- The new planning output goes into a new evidence bundle; the signed planning bundle `docs/evidence/sample-size-planning-2026-12-04/` is never overwritten (batch plan Q8).

## Self-review

| Spec requirement | Task |
|---|---|
| S10: per-run estimand, primary per-seed t, `classify_interval`, bootstrap as `sensitivity`, paired H2/H4/RQ3, DR-1 labels | 9, 10 |
| S10: errors recompute from per-run metrics; every Table 3 cell has verdict, interval, sensitivity; labels grep | 10 |
| S10: no FINAL row before the freeze receipt verifies (spy tests) | 4, 11 |
| b4 §8 pt 1: exactly 6 kernels (record 2 §2.2–§2.3; Category A, reviewer ruling 2026-12-08), token_linear = B0 only | 2, 4 |
| b4 §8 pt 2: OPEN-DEV SELECTION rows only, 9 runs | 1, 4 |
| b4 §8 pt 4: fallback counts per family in every selection and FINAL report, flagged | 4, 10 |
| b4 §4.8 / §8: 3B manifest refers to the 7B report, with category | 6 |
| DR-2 R4.4 pt 1: `_rho` fitted on OPEN-DEV TRAIN | 2 |
| DR-2 R4.4: ρ through FINAL scoring, simulation, G5 (coordinator's defect) | 3, 9 |
| DR-2 R4.6: 3B θ refit; zero-shot alongside; E5 calibrated primary | 6, 8, 10 |
| §6A.3 step 2 / §6D.2 a: MF receipt commits to the sealed-final inventory digest | 5, 6 |
| §6A.1 order: 7B MF → 3B θ fit → 3B MF; FINAL SF before MF (schedule hashes from the SF) | 5, 6 |
| §6A.5: M3 not qualified / WP5 not frozen → descriptive, H2 not tested; 3B MF missing → E5 not evaluated | 5, 10 |
| §6D.12 item 4: G5 needs the DEV fit only (G5 is a diagnostic, TSV freezes M3: record 2 §1; Category A, reviewer ruling 2026-12-08) | 4, 5 |
| §4 B2 / §5: q = 8 at 0.85/0.92, Fig. 6 eight runs, declarations | 10, 12 |
| A3 gate | 15, 16 |
| Code hash frozen before S11, b4 merged first | 7, 16 |
| S11: W1–W3 acceptance, D-G2 within 2 MC SE, reference fixtures, Tables 3–4 and Figs. 2–6 | 12, 13, 15, 16 |
| Old plan Q4 (every stage), Q5 (timing first), Q6 (W1 L1 p99 PASS), §8 near-threshold | 14, 15 |

**Gaps, stated:**
- H1b SCV₁ and the WP5 G1–G7 evaluation belong to item 14. This plan only reads their outputs: the `--wp5-contract` and `--pre-final-gate` JSON.
- S7 perturbation labels are item 15.
- The FINAL gate, opening log and O2 check are item 13 (Plan C).
- M8 across loads on FINAL is not in any item.

**Found in the records/code (for the reviewer):**
1. Sample-size §6 counts 10 000 SELECTION rows; b4 §8 point 2 fixes 4 500. This plan follows b4.
2. `analysis/adapter/common.py:34-36` still encodes D9 "RQ4a only, zero-shot". DR-2 R4.6 and A-1 make recalibrated E5 primary (Task 8).
3. `final_bundles.py:95` applies the 7B deadline grid to every FINAL run, E5 included (Task 8).
4. `select_service_family_v4` cannot express R4.4 point 1 with one `train` argument (Task 2).
5. The reference worlds use the old MIX1 caps (32–512), while campaign v4 uses the uniform 1 024 cap. S11 keeps the reference definitions for W1–W3, because the fixtures are defined there, and uses WP for the signed design.

## Open questions for the researcher

1. **TRAIN rows of the non-ρ kernels and of the hazard.**
   - DR-2 R4.4 point 1 fixes the `_rho` rows only.
   - Proposal: NATURAL_EOS 7B TRAIN rows of CL-MIX1 and OPEN-DEV. The basis: DR-4 `:38-39` gives CL-MIX1 "C_adm coverage for M3", and R4.0 says E1 "no longer feeds any model scored on FINAL". So E1 FIXED rows are excluded; they would enter `weights_fixed` and the shared σ.
   - Recommended: yes, as proposed.
2. **3B and a Duan factor.** If the 7B winner is `ELIGIBLE_AFTER_SMEARING`, the proposal is to re-estimate its Duan factor on 3B TRAIN, as part of θ (R4.6). The mean-preservation check is then reported as "not checked: no 3B SELECTION". Recommended: yes.
3. **v4 sensitivity block.**
   - The bootstrap resamples measured request blocks per run.
   - The predicted side is the equal-run mean of each drawn run's mean-over-replications prediction. The predictions are not re-simulated per draw.
   - Recommended: yes. It matches DR-2 R6.3 and costs no extra simulation.
4. **Which world gates A3.**
   - "The same cell" exists only in the planning world.
   - Proposal: A3 is evaluated on WP at the signed design. W1–W3 run at the reference sizes and carry the D-G1 acceptance, with no A3.
   - Recommended: yes. Comparing W1–W3 half-widths with planning cells of another world would stop or pass for reasons unrelated to the chain.
5. **Accept the 3B proposal of Task 6 as Category A** (for the reviewer). Recommended: yes, for the reasons given there.
