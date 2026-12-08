# Paper 1 main campaign, Plan C: analysis side of the sample-size record, sealed-FINAL gate, pre-FINAL tools, S7 — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Implement the analysis-side code items of the signed sample-size record: §6D.11 item 1 (analysis part), item 13 (sealed-FINAL analysis gate), item 14 (pre-FINAL gate tooling) and item 15 (S7 wrapper with the batch-means SE of μ̂(16)).

**Architecture:**
- Item 1 changes three frozen pins: the per-cell ordinary floors and the tail-cell list in `UncertaintyPolicy`, the p99 floor in `evaluation_v4`, and the floors and rule 2 of `sample_size_open_loop`.
- Item 13 adds one new module, `analysis/preregistered/sealed_final.py`, for the inventory digest and the opening log. It adds a v2 model-freeze receipt that carries the sealed-final digest. It adds a sealed gate in `campaign_rows.py`, which is the only reader of `sealed-final/`, and the adapter's `final-bundles` command uses that gate.
- Items 14 and 15 add new modules under `analysis/preregistered/` (`h1b_scv1.py`, `wp5_gates.py`, `s7_capacity_sensitivity.py`) and a CLI for `coverage_gates_v4`. None of them changes `analysis/main/`.

**Tech Stack:** Python 3.12, stdlib only (as the touched modules are today), pytest, ruff.

**Spec:**
- `docs/decisions/2026-12-04-paper1-main-sample-size-draft.md` (SIGNED rev 4): §2, §4 (B1, B2), §5 (S5, S7, declarations 1–4), §6A.2, §6A.3, §6A.4, §6A.5, §6D.1, §6D.2 a and c, §6D.9 (host change), §6D.11 items 1, 13, 14 and 15, §6D.12 items 1 c, 1 d and 4, §9 rows 1, 2, 4, 7, 9 and the item-13/14 rows.
- `docs/decisions/2026-11-11-paper1-wp5-q1-state-contract.md` §3 (G1–G7, n_min, δ_blk, δ_pre) and §4 (decision rule).
- `docs/decisions/2026-11-14-paper1-dr1-scope-questions-hypotheses.md:81` (H1b).
- Evidence: `docs/evidence/sample-size-planning-2026-12-04/outputs/sealed-final-conflicts.md` (§1b C3, C5; §2), `outputs/pre-final-gate-timing.txt`, `scripts/mu16_se.py`.

## Global Constraints

- Code is authorized by the signed records above only for the §6D.11 items named in the Goal, and for nothing else. The Category B items (1, 13 and 15) implement only what the signed records say. Item 14 is Category A.
- Execution branch: `feature/paper1-main-campaign-code`, cut from commit `63302b6` in a new worktree `.worktrees/paper1-main-campaign-code`. The executor creates the worktree. Never push to main and never merge.
- No GPU runs, pod rentals, image builds or any billable action. Item 12 (the image and T9) is excluded and needs its own approval.
- Never modify frozen releases (`outputs/releases/...`), historical bundles, raw data or existing evidence bundles. This plan creates no config file and edits no `configs/nvidia-campaign-v4-*.toml`.
- Never change an expected test value to make a test pass. When a SIGNED record changes an expected value, the test cites that record in a comment: `# sample-size record 2026-12-04 §4 B1` (or B2). Known baseline failures use `@pytest.mark.xfail(strict=True, reason=...)`.
- Keep TRAIN / SELECTION / FINAL isolation. Tests use synthetic data only. Never read a real `sealed-final/` directory or FINAL data. FINAL inventories are never printed or tabulated (6D.12 item 1 d).
- Test command, from the Paper 1 dir of the new worktree: `PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src:. /Users/quangtuan/Workspace/University/PhD/research/paper1-stochastic-service-queueing/.venv/bin/pytest -q --tb=short -p no:cacheprovider --basetemp=/private/tmp/p1-pytest-$(date +%s) <tests>`.
- Lint with `/Users/quangtuan/Workspace/University/PhD/research/paper1-stochastic-service-queueing/.venv/bin/ruff check <files>`, then run `git diff --check`.
- Test cadence: each commit runs the affected test files plus the pin tests named in its task. The full suite (~2 350 tests) runs only at the gate before the image, which is not part of this plan.
- Commit messages are in English and end with the trailer line `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.
- After code changes, run `graphify update .` from the worktree root (Task 14).
- Exact values from the spec:
  - Ordinary per-run floor: 1 000 at E3 0.20, 0.40 and 0.60; 5 000 at E3:0.75, which leaves `tail_cells`; 2 000 elsewhere.
  - Tail cells: E3:0.92 and E4, with a floor of 10 000.
  - At 0.85 and 0.92: 8 seeds × 10 333, seeds 11, 29, 47, 83, 89, 97, 103, 107.
  - E3 total 213 328 under a cap of 220 000; the remainder of 6 672 is unused.
  - t₀.₉₇₅,₇ = 2.3646; the minimum sign-flip p is 2/2⁸.
  - WP5: n_min = 100, δ_blk = 0.05, δ_pre = 0.01, K = 16.
  - S7 Wald interval: μ̂(16)(1 ± 1.96/√D₁₆). Batch means use 20 equal-time batches.
  - The tolerances (0.10 / 0.15 / 0.20 / 0.05) are unchanged.
- **Cross-plan dependencies:**
  - **(a)** Plan A1 removes C3 and C5 from the pod (`nvidia_commands.py:7441-7466`, `:5633-5662`; `nvidia_contract.py:1360-1368`). Tasks 4–7 (item 13) must land **before or in the same merge as** that removal, otherwise the O2 and 3B bindings exist nowhere.
  - **(b)** Task 3 needs `nvidia_contract.V4_E3_FLOORS` changed by the pod-contract plan (item 1, §9 `nvidia_contract.py:1047-1049`) to `{RHO020: 1000, RHO040: 1000, RHO060: 1000, RHO075: 5000, RHO085: 2000, RHO092: 10000}`. If that change has not landed, Task 3 waits.
  - **(c)** Tasks 1 and 5 edit files in `REQUIRED_RELEASE_SOURCE_FILES` (`src/paper1/nvidia_release.py:319-330`): `uncertainty.py` and `service_model.py`. See Open question 4.
  - **(d)** Plan B (b4) edits `analysis/main/service_model.py` (other ranges, plus `__all__`). Rebase Task 5 on it if it lands first.

## Review Focus

1. **E3:0.75 leaving `tail_cells` changes SELECTION adequacy too.**
   - `OPEN-DEV` counts as E3 for tail matching (`analysis/main/evaluate.py:4015-4022`, `:4078-4106`), and adequacy needs a tail cell in the open region (`:5258-5262`).
   - So the default region `rho=0.40..0.75` has no tail cell after B1.
   - Test, Task 1: `test_b1_tail_cell_change_reaches_selection_adequacy`, which pins `_is_tail_selection_cell` False for OPEN-DEV 0.75 and True for 0.92. Open question 2 explains why G5 is unreachable before and after B1.
2. **Floor lookup by cell string.** `"E3:0.2"` and `"E3:0.20"` must give the same floor, and v3 stratum ids must never match.
   - Test, Task 1: `test_sample_size_record_b1_per_cell_floors` (the `ordinary_floor` table).
3. **A v4 FINAL read through the v3 gate.** `open_final_gate` (still used by the v3 rehearsal, `analysis/rehearsal/via_adapter.py:140`) must not open a v4 campaign's `sealed-final/`.
   - Test, Task 6: `test_v4_final_refused_through_the_v3_gate`.
4. **Opening-log integrity.**
   - A refused opening (digest, O2, tree or receipt mismatch) writes no log line.
   - A second opening needs a reason and the identical binding; a changed binding (for example a 3B MF added later) is refused.
   - Tests, Task 6: `test_refused_openings_write_no_log_line` and `test_sealed_gate_opens_once_and_binds_both_receipts`.
5. **S7 must not move a primary verdict.**
   - The wrapper recomputes the f = 1 verdicts and refuses if they differ from the primary ones. This guards the glue that supplies `predict`.
   - Test, Task 13: `test_s7_refuses_when_f1_does_not_reproduce_the_primary_verdicts`.

### Task 1: Per-cell ordinary floors and the tail-cell list in `UncertaintyPolicy` (item 1, §4 B1)

**Files**
- Modify: `analysis/main/uncertainty.py`:
  - `:26` (keep `DEFAULT_ORDINARY_MIN_COMPLETIONS = 2000`) and add `DEFAULT_ORDINARY_FLOORS_BY_CELL` after it;
  - `:50-54` (`DEFAULT_TAIL_POLICY["tail_cells"]` becomes `("E3:0.92", "E4")`);
  - `:147-169` (new dataclass field);
  - `:322-326` (validation pin for the new map);
  - `:468-503` (`to_payload`) and `:505-561` (`from_payload`);
  - `:1231-1235` (bootstrap floor through `pol.ordinary_floor(cell_id)`).
  - `:1385-1390` stays unchanged: the tail floor stays 10 000, and a test pins it.
- Modify tests, each changed expectation citing `# sample-size record 2026-12-04 §4 B1`:
  - `tests/analysis/test_uncertainty.py` (new test after `:541-680`);
  - `tests/analysis/test_evaluation.py:1392-1398`: E3 ρ 0.75 is no longer a tail cell, so assert `is_tail_cell is False` for every stratum;
  - `tests/analysis/test_evaluation.py:1872-` (`test_t10_within_run_unresolved_records_arrival_order_and_censoring`): move its tail runs from ρ 0.75 to ρ 0.92, so that the tail-censoring path stays tested;
  - `tests/test_nvidia_remediation_audit.py:2890`, `:2904`, `:3055`, `:3287`, `:3326`, `:3549-3551`: in each failing test, move the tail-cell fixture from ρ 0.75 to ρ 0.92 and the cell/region strings that name it. No other edit. A failure that this does not explain stops the task and is reported.

**Interfaces**
- Produces: `DEFAULT_ORDINARY_FLOORS_BY_CELL: dict[str, int] = {"E3:0.20": 1000, "E3:0.40": 1000, "E3:0.60": 1000, "E3:0.75": 5000}`.
- Produces: `UncertaintyPolicy.ordinary_min_completions_by_cell: Mapping[str, int]` and `UncertaintyPolicy.ordinary_floor(self, cell_id: str | None) -> int`.
- Produces: payload key `"ordinary_min_completions_by_cell"`.

- [ ] **Write the failing tests** (`tests/analysis/test_uncertainty.py`):

```python
def test_sample_size_record_b1_per_cell_floors() -> None:
    # sample-size record 2026-12-04 §4 B1 (signed 2026-12-05)
    pol = UncertaintyPolicy.default()
    assert tuple(pol.tail["tail_cells"]) == ("E3:0.92", "E4")
    assert pol.tail["min_completions_per_run"] == 10000
    assert pol.ordinary_min_completions == 2000
    assert dict(pol.ordinary_min_completions_by_cell) == {
        "E3:0.20": 1000, "E3:0.40": 1000, "E3:0.60": 1000, "E3:0.75": 5000}
    for cid, floor in (("E3:0.20", 1000), ("E3:0.2", 1000), ("E3:0.40", 1000), ("E3:0.60", 1000),
                       ("E3:0.75", 5000), ("E3:0.85", 2000), ("E3:0.92", 2000), ("E5:0.40", 2000),
                       ("E6:0.75", 2000), (None, 2000), ("main7b|E3|POISSON_RHO|rho0.20", 2000)):
        assert pol.ordinary_floor(cid) == floor, cid
    payload = pol.to_payload()
    assert payload["ordinary_min_completions_by_cell"] == {
        "E3:0.20": 1000, "E3:0.40": 1000, "E3:0.60": 1000, "E3:0.75": 5000}
    assert UncertaintyPolicy.from_payload(payload) == pol
    old = {k: v for k, v in payload.items() if k != "ordinary_min_completions_by_cell"}
    with pytest.raises(ValueError, match="ordinary_min_completions_by_cell"):
        UncertaintyPolicy.from_payload(old)
    with pytest.raises(ValueError, match="ordinary_min_completions_by_cell"):
        UncertaintyPolicy(ordinary_min_completions_by_cell={"E3:0.20": 2000})
    with pytest.raises(ValueError, match="tail.tail_cells"):
        UncertaintyPolicy.from_payload(
            {**payload, "tail": {**payload["tail"], "tail_cells": ["E3:0.75", "E3:0.92", "E4"]}})


def test_b1_bootstrap_floor_is_per_cell() -> None:
    runs, vals = t10_fixtures.constant_runs((1.0, 1.1, 1.2), n=200)
    fn = t10_fixtures.equal_run_mean(vals)
    def flags(cell_id, n):
        res = evaluate_near_zero_or_relative_metric(
            runs, observed_fn=fn, predicted_fn=fn, metric_kind="mean",
            completions_by_run=dict.fromkeys(("run_01", "run_02", "run_03"), n),
            unresolved_by_run=dict.fromkeys(("run_01", "run_02", "run_03"), 0),
            seed=20261013, cell_id=cell_id)
        return res["reasons"]
    assert "INSUFFICIENT_COMPLETIONS" not in flags("E3:0.20", 1000)
    assert "INSUFFICIENT_COMPLETIONS" in flags("E3:0.20", 999)
    assert "INSUFFICIENT_COMPLETIONS" not in flags("E3:0.75", 5000)
    assert "INSUFFICIENT_COMPLETIONS" in flags("E3:0.75", 4999)
    assert "INSUFFICIENT_COMPLETIONS" in flags("E3:0.85", 1999)
    # the tail floor stays 10 000 at E3:0.92 (uncertainty.py:1385-1390 unchanged)
    tail = evaluate_tail_p99_metric(runs, observed_p99_fn=fn, predicted_p99_fn=fn, is_tail_cell=True,
                                    completions_by_run={"run_01": 10000, "run_02": 9999, "run_03": 10000},
                                    unresolved_by_run={"run_01": 0, "run_02": 0, "run_03": 0},
                                    seed=20261013, cell_id="E3:0.92")
    assert "INSUFFICIENT_COMPLETIONS" in tail["reasons"]


def test_b1_tail_cell_change_reaches_selection_adequacy() -> None:
    from analysis.main.evaluate import _is_tail_selection_cell
    pol = UncertaintyPolicy.default()
    kw = dict(stage="OPEN-DEV", arrival_mode="POISSON_RHO", uncertainty_policy=pol)
    assert _is_tail_selection_cell(cell_id="OPEN-DEV:RHO075", rho_val=0.75, **kw) is False
    assert _is_tail_selection_cell(cell_id="OPEN-DEV:RHO092", rho_val=0.92, **kw) is True
```

- [ ] **Run** `tests/analysis/test_uncertainty.py -k "b1"`. Expected: FAIL (`ordinary_floor` does not exist; `tail_cells` still holds E3:0.75).
- [ ] **Implement** the field, the method and the validation in `analysis/main/uncertainty.py`:
  - `ordinary_floor(self, cell_id: str | None) -> int` matches only ids of the form `"<stage>:<float>"`. It compares the stage exactly and the float within 1e-9 against the map's keys, parsed the same way, and returns `ordinary_min_completions` otherwise.
  - Validation requires `ordinary_min_completions_by_cell` to equal `DEFAULT_ORDINARY_FLOORS_BY_CELL` exactly, with strict ints.
  - `from_payload` refuses a payload without the key. Its message names `ordinary_min_completions_by_cell` and the sample-size record, as the `primary_interval` precedent does at `:530-535`.
  - `:1234` uses `pol.ordinary_floor(cell_id)`.
- [ ] **Run** `tests/analysis/test_uncertainty.py tests/analysis/test_evaluation.py tests/analysis/test_service_models.py tests/analysis/test_per_seed_t_interval.py tests/test_nvidia_remediation_audit.py`, then apply the fixture moves listed under Files.
  - Expected: PASS. In the commit message, report how many tests were edited and which ones.
- [ ] **Commit:** `git add analysis/main/uncertainty.py tests/analysis/test_uncertainty.py tests/analysis/test_evaluation.py tests/test_nvidia_remediation_audit.py` with the message `feat(paper1): per-cell ordinary floors and E3:0.75 out of tail_cells (sample-size record §4 B1)`.

### Task 2: p99 completion floor of the v4 evaluation, and the eight-seed wording pins (item 1, §4 B1–B2)

**Files**
- Modify: `analysis/main/evaluation_v4.py:128-137` (`p99_completion_floor`; docstring values).
- Modify: `tests/analysis/test_v4_evaluation.py:209-210`; add a test after it.

**Interfaces**
- Consumes: `UncertaintyPolicy.ordinary_floor` (Task 1).
- Produces: `p99_completion_floor(cell_key: str, policy: UncertaintyPolicy | None = None) -> int`, with the signature unchanged.

- [ ] **Write the failing tests:**

```python
    # sample-size record 2026-12-04 §4 B1
    assert ev.p99_completion_floor("E3:0.92") == 10000
    assert ev.p99_completion_floor("E3:0.75") == 5000
    assert ev.p99_completion_floor("E3:0.20") == ev.p99_completion_floor("E3:0.40") == ev.p99_completion_floor("E3:0.60") == 1000
    assert ev.p99_completion_floor("E3:0.85") == ev.p99_completion_floor("E5:0.40") == 2000


def test_eight_seed_cells_use_t7_and_sign_flip_floor() -> None:
    # sample-size record 2026-12-04 §4 B2: q = 8, t_{0.975,7} = 2.3646, minimum p = 2 / 2**8
    errors = {f"r{i}": 0.01 * (i + 1) for i in range(8)}
    s = per_seed_t_interval(errors, final_cell=True)
    sd = statistics.stdev(errors.values())
    assert s.upper - s.point == pytest.approx(2.3646242510102993 * sd / math.sqrt(8), rel=1e-9)
    assert "FEWER_THAN_SIX_RUNS" not in s.flags
    assert ev.sign_flip_p_value([0.1] * 8) == 2 / 2**8
```

- [ ] **Run** `tests/analysis/test_v4_evaluation.py`. Expected: FAIL on the E3:0.75 and E3:0.20 floors. The q = 8 test already passes; it is a pin and needs no code change.
- [ ] **Implement:** in `p99_completion_floor`, tail cells return `tail.min_completions_per_run`, and every other cell returns `pol.ordinary_floor(cell_key)`.
- [ ] **Run** `tests/analysis/test_v4_evaluation.py tests/analysis/test_v4_primary_deadline.py`. Expected: PASS.
- [ ] **Commit:** `git add analysis/main/evaluation_v4.py tests/analysis/test_v4_evaluation.py` with the message `feat(paper1): v4 p99 completion floor per cell; pin q = 8 interval and sign-flip floor (sample-size record §4)`.

### Task 3: Open-loop sample-size rule — B1 floors, B2 rule-2 replacement, seeds, declarations (item 1, §4, §5)

**Files**
- Modify: `analysis/preregistered/sample_size_open_loop.py`:
  - `:1-38` (docstring: the floor and rule-2 sentences name the record);
  - `:51-73` (constants);
  - `:186-187` (`floor_for`);
  - `:223-319` (`allocate`: groups `:255-256`, rule-2 branch `:299-304`, output `:311-319`);
  - `:353-370` (`compute`: the r4_8b reason at `:361`; output keys).
- Modify: `tests/analysis/test_v4_sample_size_and_gates.py`. `FLOORS` at `:78` becomes the B1 map. The expected values of `:89-147`, `:149-162`, `:181-191`, `:207-240`, `:243-256`, `:291-363` and `:366-382` are recomputed by hand from the B1 floors and the B2 rule, each with `# sample-size record 2026-12-04 §4 B1` or `B2`.

**Interfaces**
- Produces the constants:
  - `SAMPLE_SIZE_RECORD = "docs/decisions/2026-12-04-paper1-main-sample-size-draft.md"`
  - `SAMPLE_SIZE_RECORD_SHA256 = "3933d6e756e7b9c611a9be027e42a4061bc74969baffec102503bb178e2c1c97"` (the file at `63302b6`)
  - `FLOORS_BY_LOAD = {0.20: 1000, 0.40: 1000, 0.60: 1000, 0.75: 5000, 0.85: 2000, 0.92: 10000}`
  - `TAIL_LOADS = (0.92,)`
  - `FINAL_SEED_IDS = (11, 29, 47, 83, 89, 97)` and `RESERVE_SEED_IDS = (103, 107)`
  - `B2_SEEDS = 8` and `B2_N_PER_RUN = 10_333`
  - `DECLARATIONS_BEFORE_FINAL`, a tuple of four dicts with the ids `TAU_UNSTABLE_AT_TOP_LOAD`, `P99_AT_TOP_LOAD_MAY_BE_INCONCLUSIVE` (`planning_half_width_l1_e_p99_at_0_92: 0.195`), `H2_AT_0_85_MAY_BE_REJECTED_FOR_PRECISION` (`planning_half_width_h2_at_0_85: 0.044`) and `WINDOWED_MEAN_WAIT_FIGURE_AT_0_92` (`placement: "reproducibility package unless A-1 is amended"`).
- Produces: `check_sample_size_record(path: Path) -> str`.
- `floor_for(load)` raises `ValueError` for a load that is not in `E3_LOADS`.
- `allocate(...)` output gains `"seed_ids_by_load"` and `"remainder_unused"`.
- `compute(...)` output gains `"declarations_before_final"`, `"sample_size_record"` and `"sample_size_record_sha256"`.
- `final_e3_sizes_record` is unchanged. The pod-contract plan builds the signed `e3-final-sizes.json` from `final_e3_sizes_record(allocate(dict(FLOORS_BY_LOAD), unstable_pilot_loads=[0.92]))`.

- [ ] **Write the failing tests:**

```python
RECORD_N = {0.20: 1000, 0.40: 1000, 0.60: 1000, 0.75: 5000, 0.85: 10333, 0.92: 10333}
RECORD_SEEDS = {0.20: 6, 0.40: 6, 0.60: 6, 0.75: 6, 0.85: 8, 0.92: 8}

def test_b1_floors_by_load() -> None:
    # sample-size record 2026-12-04 §4 B1
    assert {x: ss.floor_for(x) for x in ss.E3_LOADS} == {0.20: 1000, 0.40: 1000, 0.60: 1000,
                                                         0.75: 5000, 0.85: 2000, 0.92: 10000}
    assert ss.TAIL_LOADS == (0.92,)
    with pytest.raises(ValueError):
        ss.floor_for(0.5)

def test_b2_any_r4_8_choice_gives_the_signed_table() -> None:
    # sample-size record 2026-12-04 §4 B2: TAU_UNSTABLE at 0.92 -> 8 x 10 333; remainder unused
    import itertools
    low = (2000, 5000, 10000, 20000)
    for a, b, c, d in itertools.product(low, low, low, (5000, 10000, 20000)):
        res = ss.allocate({0.20: a, 0.40: b, 0.60: c, 0.75: d, 0.85: 20000, 0.92: 20000},
                          unstable_pilot_loads=[0.92])
        assert res["n_by_load"] == RECORD_N and res["seeds_by_load"] == RECORD_SEEDS
        assert res["total_completions"] == 213328 and res["remainder_unused"] == 6672
        assert res["flags"][0] == "TAU_UNSTABLE_AT_TOP_LOAD"
        assert res["flags"][-1] == "P99_AT_TOP_LOAD_MAY_BE_INCONCLUSIVE"
        assert "REMAINDER_SPLIT_BETWEEN_0_85_AND_0_92" not in res["flags"]
        assert res["r4_8b_applicable_at"] == []
    assert res["seed_ids_by_load"][0.92] == (11, 29, 47, 83, 89, 97, 103, 107)
    assert res["seed_ids_by_load"][0.20] == (11, 29, 47, 83, 89, 97)
    paired = ss.allocate(dict(ss.FLOORS_BY_LOAD), unstable_pilot_loads=[0.92],
                         seed_choices={0.85: (6, 5000), 0.92: (6, 10000)})
    assert paired["n_by_load"] == RECORD_N and paired["seeds_by_load"] == RECORD_SEEDS

def test_signed_e3_record_round_trips_through_the_contract(tmp_path: Path) -> None:
    from paper1 import nvidia_contract as nc
    rec = ss.final_e3_sizes_record(ss.allocate(dict(ss.FLOORS_BY_LOAD), unstable_pilot_loads=[0.92]))
    assert rec == {"schema": "p1-e3-final-sizes-v1",
                   "n_by_cell": {"RHO020": 1000, "RHO040": 1000, "RHO060": 1000, "RHO075": 5000,
                                 "RHO085": 10333, "RHO092": 10333},
                   "seeds_by_cell": {"RHO020": 6, "RHO040": 6, "RHO060": 6, "RHO075": 6,
                                     "RHO085": 8, "RHO092": 8},
                   "total_completions": 213328, "cap": 220000}
    path = tmp_path / "e3-final-sizes.json"
    digest = ss.write_final_e3_sizes_record({"final_e3_sizes": rec}, path)
    assert nc.load_signed_e3_sizes(path, digest) == (rec["n_by_cell"], rec["seeds_by_cell"])
    assert all(rec["n_by_cell"][c] >= nc.V4_E3_FLOORS[c] for c in nc.V4_E3_FLOORS)  # needs dependency (b)

def test_sample_size_record_pin_and_declarations(tmp_path: Path) -> None:
    assert ss.check_sample_size_record(ROOT / ss.SAMPLE_SIZE_RECORD) == ss.SAMPLE_SIZE_RECORD_SHA256
    (tmp_path / "r.md").write_text("edited", encoding="utf-8")
    with pytest.raises(ValueError, match="is not the signed sample-size record"):
        ss.check_sample_size_record(tmp_path / "r.md")
    assert [d["id"] for d in ss.DECLARATIONS_BEFORE_FINAL] == [
        "TAU_UNSTABLE_AT_TOP_LOAD", "P99_AT_TOP_LOAD_MAY_BE_INCONCLUSIVE",
        "H2_AT_0_85_MAY_BE_REJECTED_FOR_PRECISION", "WINDOWED_MEAN_WAIT_FIGURE_AT_0_92"]
```

- [ ] **Run** `tests/analysis/test_v4_sample_size_and_gates.py`. Expected: FAIL.
- [ ] **Implement** in `analysis/preregistered/sample_size_open_loop.py`:
  - `floor_for` reads `FLOORS_BY_LOAD`.
  - The groups at `:255-256` are chosen by load, not by floor: `low_group` = loads below 0.75, `tail_group` = 0.75. The flag names are unchanged.
  - The rule-2 branch (`:300-304`): append `TAU_UNSTABLE_AT_TOP_LOAD`; set both pair loads to `B2_N_PER_RUN` with `B2_SEEDS` seeds; append `B2_EIGHT_SEEDS_AT_0_85_AND_0_92`; call `lower_until(lambda: total() <= E3_TOTAL_CAP)`; append `P99_AT_TOP_LOAD_MAY_BE_INCONCLUSIVE`; never split. `seed_choices` are ignored in this branch.
  - `seed_ids_by_load` gives `FINAL_SEED_IDS`, extended with `RESERVE_SEED_IDS` where the load has 8 seeds.
  - `remainder_unused = E3_TOTAL_CAP - total()`.
  - The reason at `compute :361` names "sample-size record B2" when B2 applied.
- [ ] **Recompute the old expectations** by hand with the B1 floors. Example: `test_rule_6_lowers_low_loads_first_and_keeps_0_85_and_0_92` becomes `{0.20: 1000, 0.40: 1000, 0.60: 1000, 0.75: 10000, 0.85: 10000, 0.92: 10000}`, total 6 × 33 000 = 198 000. Each changed line carries its citation. Then run `tests/analysis/test_v4_sample_size_and_gates.py tests/analysis/test_v4_diagnostics.py`. Expected: PASS.
- [ ] **Commit:** `git add analysis/preregistered/sample_size_open_loop.py tests/analysis/test_v4_sample_size_and_gates.py` with the message `feat(paper1): open-loop sizes - B1 floors, B2 eight seeds x 10 333 at 0.85/0.92, declarations (sample-size record §4-§5)`.

### Task 4: Sealed-final inventory digest and archive reader (item 13, §6A.3 step 1, 6D.2 a)

**Files**
- Create: `analysis/preregistered/sealed_final.py`.
- Create: `tests/analysis/test_sealed_final.py`.
- Modify `tests/analysis/campaign_fixture.py`:
  - `:37-47`: `build_campaign(..., campaign_id: str | None = None)` writes `ledger["campaign_id"]` when it is given;
  - `:135-145`: `write_receipt(..., export_inventory_sha256=None, archive_sha256=None)` adds those keys when given;
  - new helper `write_export_inventory(campaign: Path, campaign_id: str) -> Path`. It writes `manifest/export-inventory.json` (schema `paper1-nvidia-export-inventory-v1`, the shape of `src/paper1/nvidia_campaign.py:3049-3061`) over every file under the campaign except itself.

**Interfaces**
- Produces:
  - `SEALED_PREFIX = "sealed-final/"`
  - `SEALED_DIGEST_SCHEMA = "p1-sealed-final-inventory-v1"`
  - `INVENTORY_MEMBER = "manifest/export-inventory.json"`
- Produces: `sealed_final_inventory_sha256(inventory: Mapping[str, Any]) -> str`. It is the SHA-256 of the canonical JSON (sorted keys, separators `(",", ":")`) of `{"schema", "campaign_id", "source_ledger_sha256", "files": {rel: {"sha256", "size_bytes"}} for rel starting with "sealed-final/"}`. It raises if there is no such member.
- Produces: `inventory_from_archive(archive: Path) -> tuple[dict[str, Any], str]`, returning the inventory and the member's SHA-256. It reads only `INVENTORY_MEMBER` through `tarfile.extractfile`.
- Produces: `verify_extracted_sealed_tree(campaign_dir: Path, inventory: Mapping[str, Any]) -> None`. Every inventory entry under `sealed-final/` must exist with the same size and SHA-256, and no other file may exist under `campaign_dir/sealed-final`.
- Produces: `main(argv) -> int` with `digest --archive A --copy-receipt R`.
  - It checks that the archive's SHA-256 equals `archive_sha256` and the inventory member's SHA-256 equals `export_inventory_sha256` of the receipt.
  - It prints only the 64-hex digest and exits 0; on refusal it exits 2.

- [ ] **Write the failing tests:** `test_digest_covers_only_sealed_members_and_is_canonical`, `test_digest_refuses_inventory_without_sealed_members`, `test_archive_reader_extracts_nothing_else`, `test_extracted_tree_must_equal_inventory` and `test_digest_cli_prints_one_line`:

```python
def test_digest_covers_only_sealed_members_and_is_canonical():
    inv = {"schema_version": "paper1-nvidia-export-inventory-v1", "campaign_id": "nvidia-campaign-v4-final",
           "source_ledger_sha256": "a" * 64,
           "files": {"sealed-final/r1/bundle.json": {"sha256": "b" * 64, "size_bytes": 10},
                     "raw/r0/bundle.json": {"sha256": "c" * 64, "size_bytes": 5}}}
    d = sf.sealed_final_inventory_sha256(inv)
    body = {"schema": "p1-sealed-final-inventory-v1", "campaign_id": "nvidia-campaign-v4-final",
            "source_ledger_sha256": "a" * 64,
            "files": {"sealed-final/r1/bundle.json": {"sha256": "b" * 64, "size_bytes": 10}}}
    assert d == hashlib.sha256(json.dumps(body, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    inv["files"]["raw/r0/bundle.json"]["size_bytes"] = 6
    assert sf.sealed_final_inventory_sha256(inv) == d           # raw/ members do not bind
    inv["files"]["sealed-final/r1/bundle.json"]["size_bytes"] = 11
    assert sf.sealed_final_inventory_sha256(inv) != d
```

  - `test_archive_reader_extracts_nothing_else`: a tar holds the inventory and one `sealed-final/` member. Monkeypatch `TarFile.extractfile` to record the names it is called with; assert the recorded names equal `["manifest/export-inventory.json"]` and no file appears on disk.
  - `test_extracted_tree_must_equal_inventory`: one byte appended to a sealed file raises `ValueError(match="sealed-final")`, and so does an extra file.
  - `test_digest_cli_prints_one_line`: `capsys` stdout matches `^[0-9a-f]{64}\n$`, and a wrong `archive_sha256` gives exit 2.
- [ ] **Run** `tests/analysis/test_sealed_final.py`. Expected: FAIL (module missing).
- [ ] **Implement** `analysis/preregistered/sealed_final.py` with the interfaces above. File hashing streams in chunks of 1 MiB.
- [ ] **Run** `tests/analysis/test_sealed_final.py tests/analysis/test_campaign_rows.py tests/analysis/adapter/test_adapter.py`. Expected: PASS.
- [ ] **Commit:** `git add analysis/preregistered/sealed_final.py tests/analysis/test_sealed_final.py tests/analysis/campaign_fixture.py` with the message `feat(paper1): sealed-final inventory digest, archive reader and tree check (sample-size record §6A.3, 6D.2 a)`.

### Task 5: Model-freeze receipt v2 commits to the sealed-final digest (item 13, 6D.2 a)

**Files**
- Modify `analysis/main/service_model.py`:
  - `:65`: add `MODEL_FREEZE_RECEIPT_SCHEMA_V2 = "paper1-model-freeze-receipt-v2"`;
  - `:3848` (`write_frozen_model_bundle` signature) and `:3882-3893` (`receipt_core`);
  - `:3955-3973` (the loader's receipt key set and schema check);
  - `__all__` near `:4096`.
- Modify `tests/analysis/test_evaluation.py`: new test after `:644-`.

**Interfaces**
- Produces: `write_frozen_model_bundle(manifest, output_dir, *, sealed_final_inventory_sha256: str | None = None) -> dict[str, object]`.
  - Without the digest it writes the v1 receipt, byte-identical to today's.
  - With the digest it writes a v2 receipt: the v1 keys plus `"sealed_final_inventory_sha256"`, with `schema_version` v2.
- `load_frozen_model_bundle` accepts a v1 key set with the v1 schema, or a v2 key set with the v2 schema and a 64-hex digest. Its return value is unchanged.

- [ ] **Write the failing test:**

```python
def test_receipt_v2_commits_to_the_sealed_final_digest(tmp_path: Path) -> None:
    # sample-size record 2026-12-04 §6D.2 a
    manifest, _ = make_t8_freeze_fixture(families=("lognormal",))
    v1 = write_frozen_model_bundle(manifest, tmp_path / "v1")
    assert v1["receipt"]["schema_version"] == "paper1-model-freeze-receipt-v1"
    assert "sealed_final_inventory_sha256" not in v1["receipt"]
    v2 = write_frozen_model_bundle(manifest, tmp_path / "v2", sealed_final_inventory_sha256="d" * 64)
    assert v2["receipt"]["schema_version"] == "paper1-model-freeze-receipt-v2"
    assert v2["receipt"]["sealed_final_inventory_sha256"] == "d" * 64
    assert v2["receipt_sha256"] != v1["receipt_sha256"]
    load_frozen_model_bundle(v2["manifest_path"], v2["receipt_path"], expected_receipt_sha256=v2["receipt_sha256"])
    body = json.loads(Path(v2["receipt_path"]).read_text())
    body["sealed_final_inventory_sha256"] = "e" * 64
    Path(v2["receipt_path"]).write_text(json.dumps(body))
    with pytest.raises(ManifestIntegrityError, match="receipt_sha256"):
        load_frozen_model_bundle(v2["manifest_path"], v2["receipt_path"], expected_receipt_sha256=v2["receipt_sha256"])
    with pytest.raises(ManifestIntegrityError):
        write_frozen_model_bundle(manifest, tmp_path / "bad", sealed_final_inventory_sha256="xyz")
```

  - Add the boundary pin `test_pod_verifier_is_v1_only`. It calls `paper1.nvidia_evidence.verify_final_model_freeze_bundle` on the v2 bundle and expects `ValueError(match="keys mismatch")`. Under (e) no pod path reads an MF receipt (Plan A1), and this pin makes that boundary visible.
- [ ] **Run** `tests/analysis/test_evaluation.py -k "receipt_v2 or pod_verifier"`. Expected: FAIL.
- [ ] **Implement:** validate the digest with `_require_hex64` and put it in `receipt_core` before hashing, so that `receipt_sha256` covers it.
- [ ] **Run** `tests/analysis/test_evaluation.py tests/analysis/test_o2_deadline_binding.py tests/analysis/test_service_models.py tests/analysis/test_rehearsal.py`. Expected: PASS.
- [ ] **Commit:** `git add analysis/main/service_model.py tests/analysis/test_evaluation.py` with the message `feat(paper1): model-freeze receipt v2 carries the sealed-final inventory digest (sample-size record 6D.2 a)`.

### Task 6: Sealed FINAL gate — O2, both receipts, tree check, single logged opening, E5 binding (item 13, §6A.2–6A.3, 6D.2 a)

**Files**
- Modify `analysis/preregistered/campaign_rows.py`:
  - `:51-71` (`FinalGate`: new slot `sealed`);
  - after `:82`: new `FrozenBinding`, `SealedBinding` and `open_sealed_final_gate`;
  - `:117-128` (`CampaignRows.not_opened`);
  - `:276-299` (`load_rows`: the v4 check after the ledger read at `:286`, and the E5 rule in the run loop at `:288-`).
- Modify `analysis/preregistered/sealed_final.py`: the opening log.
- Create: `tests/analysis/test_sealed_final_gate.py`.

**Interfaces**
- Produces: `@dataclass(frozen=True) FrozenBinding(manifest_path: Path, receipt_path: Path, expected_receipt_sha256: str)`.
- Produces: `@dataclass(frozen=True) SealedBinding(campaign_id, archive_sha256, export_inventory_sha256, sealed_final_inventory_sha256, main7b_receipt_sha256, main7b_manifest_sha256, external3b_receipt_sha256: str | None, external3b_manifest_sha256: str | None)`.
- Produces: `open_sealed_final_gate(campaign_dir: Path, *, copy_receipt: Path, freeze: Any, main7b: FrozenBinding, external3b: FrozenBinding | None, external3b_not_frozen: bool = False, opening_log: Path, reopen_reason: str | None = None, now: Callable[[], str] = sealed_final.utc_now) -> FinalGate`. It checks, in this order:
  1. the ledger `campaign_id` starts with `nvidia-campaign-v4`, and `check_receipt(copy_receipt, campaign_dir, campaign_id)` passes;
  2. the receipt's `export_inventory_sha256` equals the SHA-256 of `campaign_dir/manifest/export-inventory.json`, and that inventory's `campaign_id` and `source_ledger_sha256` match the ledger;
  3. D = `sealed_final_inventory_sha256(inventory)`;
  4. 7B: `load_frozen_model_bundle(...)` passes, and the receipt holds schema v2 with digest D, else `ValueError("... does not commit to this sealed-final inventory (6D.2 a)")`;
  5. O2: `evaluation_policy["deadlines_s"]` equals `frozen_deadlines_s(freeze, "main7b")` exactly. When `deadline_source` is present, its `model_id` is `main7b` and its `deadline_grid_ms` equals `freeze.deadline_grids["main7b"]`. This mirrors `src/paper1/nvidia_evidence.py:1367-1404`, including that `scenario_freeze_sha256` is provenance only.
  6. 3B: the same as step 4 with digest D; if `external3b is None`, then `external3b_not_frozen` must be True, else refuse;
  7. `verify_extracted_sealed_tree(campaign_dir, inventory)`;
  8. `sealed_final.record_opening(opening_log, binding, reason=reopen_reason, now=now)`;
  9. it returns `FinalGate(main7b manifest sha, main7b receipt sha, _GATE_TOKEN, 7B schedule hashes, sealed=SealedBinding(...))`.
- Produces: `sealed_final.record_opening(log: Path, binding: Mapping[str, str | None], *, reason: str | None, now) -> str`.
  - The log is JSON lines, append-only.
  - An empty log gets `"OPENED"`.
  - An existing log needs an identical binding and a non-empty `reason`, and gets `"REOPENED"`; otherwise it raises `FinalAlreadyOpenedError`.
  - Each line holds `event`, `time_utc`, the `SealedBinding` fields, `external3b_status` (`"BOUND"` or `"NOT_FROZEN"`) and `reason`.
- `load_rows(splits=["FINAL"])` changes:
  - A ledger whose `campaign_id` starts with `nvidia-campaign-v4` needs `final_gate.sealed` whose `campaign_id` equals the ledger's, else `ForbiddenSplitError("v4 FINAL needs the sealed-final gate (open_sealed_final_gate)")`.
  - With `sealed.external3b_receipt_sha256 is None`, ledger entries with `stage == "E5"` are not opened. They go to `result.not_opened` as `{"run_id", "reason": "E5 not opened: no verified 3B model freeze (sample-size record §6A.5)"}`.

- [ ] **Write the failing tests** (`tests/analysis/test_sealed_final_gate.py`). A module-scope fixture `v4_final` builds the following.
  - A campaign with `campaign_id="nvidia-campaign-v4-final"`, two FINAL runs (stage E3, model main7b; stage E5, model external3b) and `write_scenario_freeze` with grid `(1000.0, 2000.0, 2500.0, 5000.0)`.
  - `write_export_inventory`, and `write_receipt` carrying `export_inventory_sha256` and `archive_sha256="a" * 64`.
  - Two bundles from `make_t8_freeze_fixture(families=("lognormal",), deadlines_s=(1.0, 2.0, 2.5, 5.0))`, written with the digest D.

```python
def test_sealed_gate_opens_once_and_binds_both_receipts(v4_final, tmp_path):
    log = tmp_path / "opening.jsonl"
    kw = dict(copy_receipt=v4_final.receipt, freeze=v4_final.freeze, main7b=v4_final.m7,
              external3b=v4_final.m3, opening_log=log, now=lambda: "2027-01-01T00:00:00+00:00")
    gate = cr.open_sealed_final_gate(v4_final.campaign, **kw)
    assert gate.sealed.sealed_final_inventory_sha256 == v4_final.digest
    assert gate.sealed.external3b_receipt_sha256 == v4_final.m3.expected_receipt_sha256
    assert [json.loads(x)["event"] for x in log.read_text().splitlines()] == ["OPENED"]
    with pytest.raises(sf.FinalAlreadyOpenedError, match="reason"):
        cr.open_sealed_final_gate(v4_final.campaign, **kw)
    cr.open_sealed_final_gate(v4_final.campaign, **kw, reopen_reason="adapter rerun after a disk-full error")
    assert [json.loads(x)["event"] for x in log.read_text().splitlines()] == ["OPENED", "REOPENED"]
    with pytest.raises(sf.FinalAlreadyOpenedError, match="binding"):
        cr.open_sealed_final_gate(v4_final.campaign, **{**kw, "external3b": None},
                                  external3b_not_frozen=True, reopen_reason="x")
    rows = cr.load_rows(v4_final.campaign, v4_final.assets, splits=["FINAL"], final_gate=gate)
    assert rows.used_runs == sorted(v4_final.run_ids) and rows.not_opened == []
```

  - `test_refused_openings_write_no_log_line` is parametrized. Each case raises and leaves the log absent:
    - a v1 7B receipt (no digest);
    - a v2 receipt holding `"0" * 64`;
    - a 7B bundle frozen with `deadlines_s=(0.5, 1.0, 2.0)` (match `"O2"`);
    - a tampered sealed file;
    - an extra file under `sealed-final/`;
    - a receipt whose `export_inventory_sha256` differs;
    - `external3b=None` without the declaration (match `"3B"`).
  - `test_v4_final_refused_through_the_v3_gate`: the gate comes from `cr.open_final_gate(...)` on the 7B bundle, and `load_rows(..., splits=["FINAL"])` raises `ForbiddenSplitError(match="sealed-final gate")`. A spy on `cr._read_json` sees no path containing `sealed-final`.
  - `test_e5_not_opened_without_3b`: opening with `external3b=None, external3b_not_frozen=True` gives an E5 entry in `not_opened`, and the spy shows that E5's `bundle.json` was never read.
- [ ] **Run** `tests/analysis/test_sealed_final_gate.py`. Expected: FAIL.
- [ ] **Implement** as specified above. The log line is written last, after every check has passed.
- [ ] **Run** `tests/analysis/test_sealed_final_gate.py tests/analysis/test_campaign_rows.py tests/analysis/adapter/test_adapter.py tests/analysis/test_rehearsal.py`. Expected: PASS. The v3 paths are unchanged.
- [ ] **Commit:** `git add analysis/preregistered/campaign_rows.py analysis/preregistered/sealed_final.py tests/analysis/test_sealed_final_gate.py` with the message `feat(paper1): sealed FINAL analysis gate - O2, 7B/3B receipts bound to the sealed inventory, single logged opening (sample-size record §6A.3, 6D.2 a)`.

### Task 7: FINAL bundles and the adapter CLI through the sealed gate (item 13)

**Files**
- Modify `analysis/adapter/final_bundles.py`:
  - `:81-94`: `planned_final` excludes `loaded.not_opened`; a not-opened run is never `excluded`;
  - `:160-169`: the report gains `"runs_not_opened"` and `"sealed"` (the `SealedBinding` as a dict, or `None`).
- Modify `analysis/adapter/__main__.py`:
  - `:105-131` (`cmd_final_bundles`): a v4 config, i.e. `_campaign_id(...)` starting with `nvidia-campaign-v4`, uses `open_sealed_final_gate` with `load_scenario_freeze(args.campaign)`; otherwise `open_final_gate` as today;
  - `:147-152`: new flags `--frozen-manifest-3b`, `--freeze-receipt-3b`, `--expected-freeze-receipt-3b-sha256`, `--external3b-not-frozen`, `--opening-log` (required for v4) and `--reopen-reason`.
- Modify `tests/analysis/adapter/test_adapter.py`: new tests after `:285-300`.

**Interfaces**
- Consumes: `FinalGate.sealed`, `CampaignRows.not_opened` (Task 6).
- Produces: report keys `runs_not_opened: list[dict]` and `sealed: dict | None`.

- [ ] **Write the failing tests:**
  - `test_final_bundles_skip_e5_without_3b`: a gate is built directly as `cr.FinalGate("m" * 64, "r" * 64, cr._GATE_TOKEN, hashes, sealed=cr.SealedBinding(..., external3b_receipt_sha256=None, external3b_manifest_sha256=None))` over a v4 fixture with one E3 and one E5 run. Assert `report["runs_not_opened"][0]["run_id"] == e5_id`, that no bundle has stage `E5`, and that no `ValueError` is raised without `allow_excluded_runs`.
  - `test_final_bundles_with_3b_include_e5`: with the 3B receipt bound, the E5 bundle has `transfer_mode == "ZERO_SHOT"`, and `report["sealed"]["sealed_final_inventory_sha256"]` is the fixture digest.
  - `test_cli_v4_final_requires_opening_log(…, clean)`: `final-bundles` with `configs/nvidia-campaign-v4-final.toml` and no `--opening-log` exits 2. Run ids are taken from `run_plans` of that config.
- [ ] **Run** `tests/analysis/adapter/test_adapter.py`. Expected: FAIL.
- [ ] **Implement** as specified above.
- [ ] **Run** `tests/analysis/adapter/test_adapter.py tests/analysis/test_sealed_final_gate.py tests/analysis/test_rehearsal.py`. Expected: PASS.
- [ ] **Commit:** `git add analysis/adapter/final_bundles.py analysis/adapter/__main__.py tests/analysis/adapter/test_adapter.py` with the message `feat(paper1): adapter final-bundles opens v4 FINAL only through the sealed gate; E5 only with the 3B receipt (sample-size record §6A.3)`.

### Task 8: Coverage-gate CLI with a v4 row adapter (item 14, §6A.4)

**Files**
- Modify: `analysis/preregistered/coverage_gates_v4.py`, adding after `:109`: `coverage_rows`, `build_coverage_report`, `main`, and a `__main__` guard.
- Create: `tests/analysis/test_coverage_gates_cli.py`.

**Interfaces**
- Produces: `coverage_rows(loaded: CampaignRows, *, model_id: str = "main7b") -> list[dict[str, object]]`.
  - One row per TRAIN `MeasurementRow` with `request_status == "COMPLETED"`, `c_adm is not None`, `l_bin in (64, 256, 1024, 4096)` and a bundle `model_id` equal to the argument.
  - Keys: `split`, `mark = f"{l_bin}x{output_tokens_max}"`, `prompt_id`, `c_adm`, `generation_mode`, `output_tokens = output_tokens_actual`, `output_max_tokens = output_tokens_max`.
- Produces: `build_coverage_report(campaign_dir: Path, asset_root: Path, *, model_id: str = "main7b") -> dict`. It calls `load_rows(splits=["TRAIN"])` and then `coverage_report`, adding `ledger_sha256`, `asset_manifest_sha256`, `model_id` and `rows_used`.
- Produces: `main(argv) -> int`, flags `--campaign-dir --asset-root --out [--model-id] [--rehearsal]`.
  - It uses the same guards as `measurement_report_v4.main` (`:557-592`): refuse to overwrite `--out`, `analysis_guard`, `check_asset_root`.
  - It exits 0 when `all_passed`, 1 when a gate fails, and 2 on refusal.

- [ ] **Write the failing tests:**
  - `test_rows_have_the_gate_keys_and_marks`: a fixture TRAIN run of stage `CL-MIX1` with `l_bin` in `{64, 256, 1024, 4096, 512}` and `out_max = 1024`, plus one SELECTION run and one `external3b` TRAIN run. Assert `set(rows[0]) == {"split", "mark", "prompt_id", "c_adm", "generation_mode", "output_tokens", "output_max_tokens"}`, the marks are `{"64x1024", "256x1024", "1024x1024", "4096x1024"}`, and there are no SELECTION or `external3b` rows.
  - `test_cli_writes_once_and_exits_on_gate_failure`: the first call returns 1, because the fixture has `C_adm` = 1 only and levels 2–16 fail. The JSON has `gates[1]["gate"] == "C_ADM_LEVELS"` and `failing == list(range(2, 17))`. A second call to the same `--out` returns 2.
  - `test_sealed_final_never_read`: a spy on `cr._read_json` sees no `sealed-final` path.
- [ ] **Run** the new file. Expected: FAIL.
- [ ] **Implement** as specified above.
- [ ] **Run** `tests/analysis/test_coverage_gates_cli.py tests/analysis/test_v4_sample_size_and_gates.py tests/test_uniform_output_cap.py`. Expected: PASS.
- [ ] **Commit:** `git add analysis/preregistered/coverage_gates_v4.py tests/analysis/test_coverage_gates_cli.py` with the message `feat(paper1): coverage-gate CLI with a v4 campaign row adapter (pre-FINAL gate, sample-size record §6A.4)`.

### Task 9: SCV₁ for H1b, written before FINAL is collected (item 14, DR-1 H1b, §6A.1 row H1b)

**Files**
- Create: `analysis/preregistered/h1b_scv1.py`.
- Create: `tests/analysis/test_h1b_scv1.py`.

**Interfaces**
- Produces the constants:
  - `STAGE = "CL-MIX1"`, `CELL = "K01"`, `SEEDS = (11, 29)`, `MODEL = "main7b"`
  - `REPETITIONS = 2000`
  - `SEED_LABEL = "20261013|H1b-SCV1"`
  - `RULE_RECORD = "docs/decisions/2026-11-14-paper1-dr1-scope-questions-hypotheses.md"`
- Produces: `scv(values: Sequence[float]) -> float`, the unbiased sample variance divided by the squared mean.
- Produces: `scv1_interval(service_s: Sequence[float], *, repetitions: int = REPETITIONS) -> dict`, returning `{"n", "scv1", "ci95": [lo, hi], "repetitions", "method": "REQUEST_BOOTSTRAP_PERCENTILE_HF7"}`.
  - `rng = random.Random(SEED_LABEL)`; each repetition is `rng.choices(values, k=n)`.
  - The bounds are `hyndman_fan_type7_quantile` at 0.025 and 0.975.
- Produces: `predicted_direction(ci95) -> str`. It returns `"L1_OVER_PREDICTS_P99_AT_0_92"` when hi < 1, `"L1_UNDER_PREDICTS_P99_AT_0_92"` when lo > 1, and `"NOT_APPLICABLE"` otherwise.
- Produces: `h1b_from_campaign(campaign_dir, asset_root) -> dict`.
  - It uses `load_rows(splits=["TRAIN"])` and keeps runs with stage, cell, model and seed as above, taking `s_ms / 1000` of completed rows.
  - It refuses unless the seeds found are exactly {11, 29}.
  - It adds `ledger_sha256`, `run_ids` and `written_before_final_collection: True`.
- Produces: `main(argv) -> int` with `--campaign-dir --asset-root --out`. It writes once (`paper1.nvidia_raw_evidence.write_once`) and prints only the direction and the interval.

- [ ] **Write the failing tests:**

```python
def test_scv_by_hand():
    assert h.scv([1.0, 2.0, 3.0, 4.0]) == pytest.approx((5.0 / 3.0) / 6.25)

def test_direction_rules():
    assert h.predicted_direction([0.80, 0.95]) == "L1_OVER_PREDICTS_P99_AT_0_92"
    assert h.predicted_direction([1.02, 1.30]) == "L1_UNDER_PREDICTS_P99_AT_0_92"
    assert h.predicted_direction([0.90, 1.10]) == "NOT_APPLICABLE"
    assert h.predicted_direction([0.90, 1.00]) == "NOT_APPLICABLE"   # contains 1

def test_interval_is_deterministic_and_covers_the_truth():
    rng = random.Random(3)
    lognorm = [math.exp(rng.gauss(0.0, 1.0)) for _ in range(2000)]   # SCV = e - 1 = 1.718
    a = h.scv1_interval(lognorm, repetitions=400); b = h.scv1_interval(lognorm, repetitions=400)
    assert a == b and a["ci95"][0] > 1.0
    capped = [min(v, 1.5) for v in lognorm]
    assert h.scv1_interval(capped, repetitions=400)["ci95"][1] < 1.0
```

  - `test_campaign_selection_and_seed_check`: a fixture with K01 TRAIN seeds 11 and 29, K01 SELECTION seed 47, and K02 TRAIN seed 11. Only the first two runs are used. Without seed 29 it raises `ValueError(match="11 and 29")`.
- [ ] **Run** the new file. Expected: FAIL.
- [ ] **Implement** as specified above.
- [ ] **Run** `tests/analysis/test_h1b_scv1.py`. Expected: PASS.
- [ ] **Commit:** `git add analysis/preregistered/h1b_scv1.py tests/analysis/test_h1b_scv1.py` with the message `feat(paper1): H1b SCV1 with request-bootstrap interval and predicted direction, for the pre-FINAL gate (DR-1 H1b; sample-size record §6A.4)`.

### Task 10: WP5 G2 and G3-support from DEV data (item 14, WP5 §3)

**Files**
- Modify `analysis/preregistered/raw_bundle_fields_v4.py`:
  - `:44-66`: new field `preempted_rows: int | None = None`;
  - `:191-192` and `:213-232`: the count of rows with `preemption_count > 0`, `None` when a row lacks the field.
- Create: `analysis/preregistered/wp5_gates.py` (part 1).
- Create: `tests/analysis/test_wp5_gates.py`.

**Interfaces**
- Produces the constants:
  - `WP5_RECORD = "docs/decisions/2026-11-11-paper1-wp5-q1-state-contract.md"`
  - `N_MIN = 100`, `DELTA_BLK = 0.05`, `DELTA_PRE = 0.01`, `K_CONFIGURED = 16`
  - `PASS, FAIL, INCONCLUSIVE, NOT_EVALUATED`
- Produces: `k_semantics(events: Sequence[Mapping], *, initial_running_ids: Collection[str] = (), k: int = 16) -> dict`, returning `{"decisions", "blocked_decisions", "max_running"}`.
  - A decision is one maximal group of events with equal `monotonic_ns`. `running` is the group's last `running_ids`.
  - The waiting set gains `QUEUED` and `PREEMPTED` ids and loses `FIRST_SCHEDULED`, `READMITTED`, `COMPLETED`, `CANCELLED` and `FAILED` ids.
  - A decision is blocked when, after the group, waiting > 0 and running < k.
  - A `QUEUED` event without `engine_request_id` raises `ValueError`.
- Produces: `g2_k_semantics(cells: Mapping[str, Sequence[Mapping[str, int]]]) -> dict`. Its per-run input keys are `max_running`, `decisions`, `blocked_decisions`, `attempts` and `preempted_attempts`. It applies three conditions:
  - (a) every `max_running ≤ 16`, else `FAIL`;
  - (b) pooled `blocked/decisions ≤ 0.05` gives `k_origin "CONFIGURED"` with K = 16; otherwise `"ESTIMATED"`, K = the largest `max_running`, and `resign_required: True`;
  - (c) per cell `preempted/attempts ≤ 0.01`, else the cell goes to `out_of_scope_cells`.
  - The outcome is `PASS` unless (a) fails.
- Produces: `g3_support(train_rows: Sequence[Mapping]) -> dict`, returning `{"max_supported_c_adm", "counts"}`. It uses NATURAL_EOS rows (the Task 8 `coverage_rows`) and the largest c such that every level 1..c has ≥ 100 rows, which is 0 if level 1 fails.
- Produces: `dev_wp5_inputs(campaign_dir, asset_root) -> dict` with `{"g2": ..., "g3_support": ...}`.
  - G2 reads `OPEN-DEV` runs of `main7b` (TRAIN and SELECTION) through `load_rows` and `read_raw_fields`.
  - G3-support reads TRAIN `coverage_rows`.
  - A run without a trace is listed in `rejected_runs`, and G2 is then `NOT_EVALUATED`.

- [ ] **Write the failing tests:**

```python
def _e(t, kind, rid, running):
    return {"monotonic_ns": t, "event_kind": kind, "engine_request_id": rid, "running_ids": list(running)}

def test_k_semantics_by_hand_k2():
    ev = [_e(1, "QUEUED", "a", []), _e(1, "FIRST_SCHEDULED", "a", ["a"]),
          _e(2, "QUEUED", "b", ["a"]),                       # 1 running < 2, b waits -> blocked
          _e(3, "FIRST_SCHEDULED", "b", ["a", "b"]),
          _e(4, "QUEUED", "c", ["a", "b"]),                  # full -> not blocked
          _e(5, "COMPLETED", "a", ["b"]), _e(5, "FIRST_SCHEDULED", "c", ["b", "c"]),
          _e(6, "PREEMPTED", "b", ["c"]),                    # 1 running, b waits -> blocked
          _e(7, "READMITTED", "b", ["c", "b"])]
    assert w.k_semantics(ev, k=2) == {"decisions": 7, "blocked_decisions": 2, "max_running": 2}

def test_g2_rules():
    ok = {"RHO040": [dict(max_running=16, decisions=100, blocked_decisions=3, attempts=100, preempted_attempts=0)]}
    g = w.g2_k_semantics(ok)
    assert (g["outcome"], g["k_origin"], g["K"], g["resign_required"]) == ("PASS", "CONFIGURED", 16, False)
    est = {"RHO040": [dict(max_running=14, decisions=100, blocked_decisions=6, attempts=100, preempted_attempts=0)]}
    g = w.g2_k_semantics(est)
    assert (g["k_origin"], g["K"], g["resign_required"]) == ("ESTIMATED", 14, True)
    pre = {**ok, "RHO092": [dict(max_running=16, decisions=100, blocked_decisions=0, attempts=100, preempted_attempts=2)]}
    assert w.g2_k_semantics(pre)["out_of_scope_cells"] == ["RHO092"]
    over = {"RHO040": [dict(max_running=17, decisions=10, blocked_decisions=0, attempts=10, preempted_attempts=0)]}
    assert w.g2_k_semantics(over)["outcome"] == "FAIL"

def test_g3_support_contiguous():
    rows = [{"c_adm": c, "generation_mode": "NATURAL_EOS"} for c in (1, 2, 3, 5) for _ in range(100)]
    rows += [{"c_adm": 4, "generation_mode": "NATURAL_EOS"}] * 99
    assert w.g3_support(rows)["max_supported_c_adm"] == 3
```

  - Add one test to `tests/analysis/test_v4_measurement_checks.py`, or the existing raw-field test file: `preempted_rows` counts rows with `preemption_count > 0`.
- [ ] **Run** the new file. Expected: FAIL.
- [ ] **Implement** as specified above.
- [ ] **Run** `tests/analysis/test_wp5_gates.py tests/analysis/test_v4_diagnostics.py tests/analysis/test_v4_measurement_checks.py tests/analysis/test_v4_send_queued_gap.py`. Expected: PASS.
- [ ] **Commit:** `git add analysis/preregistered/raw_bundle_fields_v4.py analysis/preregistered/wp5_gates.py tests/analysis/test_wp5_gates.py` (plus the raw-field test file) with the message `feat(paper1): WP5 G2 K-semantics and G3 support from DEV data (WP5 record §3)`.

### Task 11: WP5 G1–G7 evaluation entry point and the §4 decision (item 14)

**Files**
- Modify: `analysis/preregistered/wp5_gates.py` (part 2).
- Modify: `tests/analysis/test_wp5_gates.py`.

**Interfaces**
- Produces: `g5_from_selection_report(report_path: Path, expected_sha256: str) -> dict`.
  - The file's SHA-256 must equal `expected_sha256`, and `pipeline_abstraction` must be `"Q1-state"`.
  - `adequacy_decision` maps as follows: `ADEQUATE_IN_DECLARED_REGION` → PASS, `NOT_ADEQUATE` → FAIL, `INCONCLUSIVE` → INCONCLUSIVE, `DIAGNOSTIC_ONLY_NOT_PREDICTIVE` → NOT_EVALUATED.
  - Full statistical re-verification is done at the freeze with `verify_selection_adequacy_report`, and the report says so.
- Produces: `attested_gate(gate: str, path: Path) -> dict`. It reads `{"gate", "outcome", "evidence": [...], "note"}`, checks that `gate` matches and that `outcome` is one of the four values, and records the file's SHA-256. It is used for G1, G3 dry-run, G4, G6 and G7.
- Produces: `wp5_decision(outcomes: Mapping[str, str], *, eligible_kernel: bool | None = None) -> dict`, applying WP5 §4 as amended by record 2 of 2026-12-07 §1 **(Category A, reviewer ruling 2026-12-08)**. Technical & support validity (TSV) decides: gates G1, G2, G3, G4, G6, G7 plus an eligible kernel of `select_service_family_v4` (step 1 or the Duan step 2; step 3 = no eligible kernel = no M3). G5 never decides. Order (code `850392d`):
  1. any TSV gate `NOT_EVALUATED`, or the eligible-kernel step not evaluated (`eligible_kernel=None`) → `"INCOMPLETE"`, with the missing gates;
  2. G1, G2 or G3 `FAIL` → `"UNSUPPORTED_SUPPORT_OR_TELEMETRY"`;
  3. no eligible kernel (`eligible_kernel=False`) → `"UNSUPPORTED_NO_ELIGIBLE_KERNEL"` (no M3; H2 not tested; R2 §1.1);
  4. G6 `FAIL` → `"NOT_FROZEN_G6"`;
  5. G4 or G7 `FAIL` → `"NOT_FROZEN_G4_OR_G7"`;
  6. all TSV gates `PASS` with an eligible kernel → `"ELIGIBLE_FOR_FROZEN_WP5_AFTER_RESIGN"`. It never sets `FROZEN_WP5`; the record is re-signed with values (G5 reported there as a diagnostic, R2 §1.2, §7);
  7. otherwise (a TSV gate `INCONCLUSIVE`) → `"NOT_FROZEN_GATE_INCONCLUSIVE"`.
- **G5 as a diagnostic (Category A, reviewer ruling 2026-12-08; R2 §1.2–§1.4, §1.6).** G5 is computed exactly as signed (pre-DEV note §1 reading) and carried in `g5_diagnostic` (`outcome`, `role "DIAGNOSTIC"`, `blocks: false`). G5 = `FAIL` with G1–G3 passing still opens the Model B gate record (WP5 §4 `:125`, kept by R2 §1.2). Per the reviewer ruling 2026-12-08 Q7, G5 is computed only on the frozen contract, after the freeze, and its status goes into the model-freeze receipt; Table 3 and the Fig. 5b / Fig. 6 captions print it beside the M3 rows (R2 §1.4). **Lapsed rows (R2 §1 table, §1.6):** `"UNSUPPORTED_G5_FAIL_OPEN_MODEL_B_GATE_RECORD"` and `"NOT_FROZEN_G5_INCONCLUSIVE"` are no longer decisions; the action texts drop the G5 extra-seed collection (seeds 127, 131, 137 stay reserved and unused) and the 2 h pod-wait rule (sample-size 6D.2 c, 6D.12 item 4).
- G3's outcome is PASS only when `g3_support.max_supported_c_adm ≥ 1` and the attested dry run is PASS.
- Produces: `main(argv) -> int` with `--campaign-dir --asset-root --out [--selection-adequacy-report R --expected-selection-adequacy-sha256 S] [--g1 P] [--g3-dry-run P] [--g4 P] [--g6 P] [--g7 P]`.
  - Gates without input are `NOT_EVALUATED`. The output is written once.
  - Exit codes: 0 for `ELIGIBLE…`, 1 for every other decision, 2 on refusal.

- [ ] **Write the failing tests:**
  - `test_decision_table`, parametrized over the seven rows above **(Category A, reviewer ruling 2026-12-08; R2 §1)**. For example, all TSV gates `PASS` with an eligible kernel and `"G5": "INCONCLUSIVE"` or `"G5": "FAIL"` gives `ELIGIBLE_FOR_FROZEN_WP5_AFTER_RESIGN` with the G5 label in `g5_diagnostic`; `{**tsv_pass, "G2": "FAIL", "G5": "FAIL"}` gives `UNSUPPORTED_SUPPORT_OR_TELEMETRY`; all TSV gates `PASS` with `eligible_kernel=False` gives `UNSUPPORTED_NO_ELIGIBLE_KERNEL`. (Superseded example: `G5 INCONCLUSIVE` → `NOT_FROZEN_G5_INCONCLUSIVE`, lapsed by R2 §1.)
  - `test_g5_mapping_and_sha_check`: a hand-written report JSON with `pipeline_abstraction "Q1-state"` and each decision value maps as specified; a wrong SHA raises `ValueError`, and so does `pipeline_abstraction "Q1-serial"`.
  - `test_cli_without_inputs_is_incomplete`: on a fixture campaign, exit 1 and `decision == "INCOMPLETE"`.
- [ ] **Run** the test file. Expected: FAIL.
- [ ] **Implement** as specified above.
- [ ] **Run** `tests/analysis/test_wp5_gates.py tests/analysis/test_wp5_contract.py`. Expected: PASS.
- [ ] **Commit:** `git add analysis/preregistered/wp5_gates.py tests/analysis/test_wp5_gates.py` with the message `feat(paper1): WP5 G1-G7 evaluation entry point with the section 4 decision rule (WP5 record; sample-size record §6A.4)`.

### Task 12: μ̂(16) Wald interval and batch-means SE (item 15, §5 S5–S7)

**Files**
- Create: `analysis/preregistered/s7_capacity_sensitivity.py` (part 1).
- Create: `tests/analysis/test_s7_capacity_sensitivity.py`.

**Interfaces**
- Produces: `mu16_wald_interval(d16: int, mu16: float) -> dict`, returning `{"mu_hat", "d16", "rel_half_width": 1.96 / sqrt(d16), "lower", "upper", "factors": {"wald_lower": 1 - h, "wald_upper": 1 + h}, "note": "Wald; ignores serial dependence and server noise (sample-size record §5 S7)"}`.
- Produces: `mu16_batch_means(runs: Sequence[tuple[Sequence[Mapping], Window, Collection[str]]], *, k: int = 16, batches: int = 20) -> dict`, returning `{"d16", "tau16_s", "mu_hat_raw", "rel_se_batch_means", "batch_counts", "role": "DESCRIPTIVE"}`.
  - Runs are taken in the given order, and their c = 16 time is concatenated.
  - Deaths are attributed to c = 16 exactly as in `occupancy_counts`, reusing `analysis.main.service_rate._replay` and `running_trajectory` read-only.
  - Batch b covers cumulative c = 16 time `[b·τ/B, (b+1)·τ/B)`, and a death goes to the batch of its cumulative time, clamped to B − 1.
  - `rel_se = stdev(D_b / (τ/B)) / sqrt(B) / (D/τ)`. This is the method of `docs/evidence/sample-size-planning-2026-12-04/scripts/mu16_se.py:24-32`.
- Produces: `mu16_section(campaign_dir, asset_root, *, model_id="main7b") -> dict`. It reads TRAIN runs of `diagnostics_v4.MU_STAGES` through `load_rows`, `read_raw_fields` and `diagnostics_v4.run_window`; takes `estimate_mu` for μ̂(16) (`used[15]`) and D₁₆; and returns both blocks.
- Produces: `main(argv)` with the subcommand `mu16 --campaign-dir --asset-root --out`. The output is written once.

- [ ] **Write the failing tests:**

```python
def test_wald_matches_the_record():
    w = s7.mu16_wald_interval(16000, 1.5)
    assert w["rel_half_width"] == pytest.approx(0.015495, abs=5e-7)          # record §5 S5: ±1.55 %
    assert w["factors"] == {"wald_lower": pytest.approx(1 - 1.96 / math.sqrt(16000)),
                            "wald_upper": pytest.approx(1 + 1.96 / math.sqrt(16000))}
    assert w["lower"] == pytest.approx(1.5 * (1 - 1.96 / math.sqrt(16000)))

def _sixteen_run(departures_s, end_s):
    ids = [f"r{i}" for i in range(16)]; running = list(ids); ev = []; nxt = 16
    for t in departures_s:
        out = running.pop(0); new = f"r{nxt}"; nxt += 1; running.append(new)
        ns = int(t * 1e9)
        ev += [{"monotonic_ns": ns, "event_kind": "COMPLETED", "engine_request_id": out,
                "clock_domain_id": "d", "running_ids": list(running[:-1])},
               {"monotonic_ns": ns, "event_kind": "FIRST_SCHEDULED", "engine_request_id": new,
                "clock_domain_id": "d", "running_ids": list(running)}]
    return ev, Window(start_ns=0, end_ns=int(end_s * 1e9)), ids

def test_batch_means_by_hand():
    deps = [b + x for b in range(10) for x in (0.25, 0.75)] + [b + 0.5 for b in range(10, 20)]
    ev, win, init = _sixteen_run(deps, 20.0)
    bm = s7.mu16_batch_means([(ev, win, init)])
    assert (bm["d16"], bm["tau16_s"]) == (30, pytest.approx(20.0))
    assert bm["batch_counts"] == [2] * 10 + [1] * 10
    assert bm["rel_se_batch_means"] == pytest.approx(math.sqrt(5 / 19) / math.sqrt(20) / 1.5, rel=1e-12)
    counts = occupancy_counts(ev, win, 16, initial_running_ids=init)
    assert counts[16] == (30, pytest.approx(20.0))
```

  - `test_equal_spacing_gives_zero_batch_se`: 40 departures at `b·0.5 + 0.25` give `rel_se == 0.0`.
- [ ] **Run** the new file. Expected: FAIL.
- [ ] **Implement** as specified above.
- [ ] **Run** `tests/analysis/test_s7_capacity_sensitivity.py tests/analysis/test_service_rate.py`. Expected: PASS.
- [ ] **Commit:** `git add analysis/preregistered/s7_capacity_sensitivity.py tests/analysis/test_s7_capacity_sensitivity.py` with the message `feat(paper1): mu_hat(16) Wald interval and descriptive batch-means SE (sample-size record §5 S5, S7)`.

### Task 13: S7 perturbation, verdict recomputation, labels and host-change marking (item 15, §5 S7, 6D.9, 6D.12 item 1 c)

**Files**
- Modify: `analysis/preregistered/s7_capacity_sensitivity.py` (part 2).
- Modify: `tests/analysis/test_s7_capacity_sensitivity.py`.

**Interfaces**
- Produces: `S7_CELLS = ("E3:0.85", "E3:0.92")`, `ROBUST = "ROBUST"`, `CAPACITY_SENSITIVE = "CAPACITY_SENSITIVE"`.
- Produces: `perturbed_rates(rates: Sequence[float], f: float) -> tuple[float, ...]`, i.e. `f · μ̂(c)` for every c. It is used by L1 and L1-const; L1-const takes the scaled `μ̂(K)` through `queue_models.l1_const_rates`.
- Produces: `perturbed_kernel(kernel: Callable[..., float], f: float) -> Callable[..., float]`. Every duration drawn from the M3 kernel (online and oracle) is divided by f, with the same rng stream.
- Produces: `s6_capacity_ratio(opening_rps: float, closing_rps: float) -> float`, i.e. closing / opening.
- Produces: `s7_report(*, measured, predict, primary_verdicts, wald, s6_ratio: float | None, host_changed_run_ids: Collection[str] = (), batch_means: Mapping | None = None, policy: UncertaintyPolicy | None = None) -> dict`. The arguments:
  - `measured`: cell → run → `measured_summary`;
  - `predict`: `Callable[[float], cell → model → run → prediction_summary]`;
  - `primary_verdicts`: cell → model → metric → verdict;
  - `wald`: the output of `mu16_wald_interval`.
- `s7_report` works as follows:
  - Factors: `{"wald_lower", "wald_upper"}` plus `"s6_ratio"` when one is given; otherwise `"s6_ratio_status": "S6_RATIO_NOT_AVAILABLE"`.
  - Before anything else it calls `predict(1.0)` and recomputes the verdicts with `evaluation_v4.evaluate_metric(..., final_cell=True, p99_min_completions=p99_completion_floor(cell), sensitivity={"status": "NOT_COMPUTED_S7_PERTURBATION"})`. If they differ from `primary_verdicts`, it raises `ValueError("S7: f = 1 does not reproduce the primary verdicts")`.
  - For each factor it recomputes the verdicts the same way.
  - The label is `ROBUST` if every factor gives the primary verdict, else `CAPACITY_SENSITIVE`.
  - `host_change[cell] = {"marked": bool, "runs": sorted(...)}`.
  - The output carries `"primary_verdicts_changed": False`, `"a1_unchanged": True`, `"stationary_lambda_max_recomputed": False`, `"wald"` and `"batch_means"`.
- `main(argv)` stays `mu16`-only. `s7_report` is called by the FINAL evaluation glue (item 17), which owns `predict`.

- [ ] **Write the failing tests.** Fixtures: 8 runs per cell. `measured` comes from `tests/analysis/test_v4_evaluation.py`'s `_m` shape with mean 1.0. The fake `predict(f)` returns for `"L1"` mean `1.095 / f` (with p95, p99 and probabilities fixed so that those metrics PASS at every f), and for `"M3-online"` mean `1.0 / f ** 0.01`. The runs get small per-run offsets ±0.002 so that the t interval is not degenerate.

```python
def test_labels_and_factors():
    calls = []
    def predict(f): calls.append(f); return _fake_predictions(f)
    rep = s7.s7_report(measured=MEAS, predict=predict, primary_verdicts=_primary(),
                       wald=s7.mu16_wald_interval(16000, 1.5), s6_ratio=0.97)
    assert calls == [1.0, pytest.approx(1 - 1.96 / math.sqrt(16000)), pytest.approx(1 + 1.96 / math.sqrt(16000)), 0.97]
    assert rep["labels"]["E3:0.92"]["L1"]["mean"] == "CAPACITY_SENSITIVE"
    assert rep["labels"]["E3:0.92"]["M3-online"]["mean"] == "ROBUST"
    assert rep["primary_verdicts_changed"] is False and rep["a1_unchanged"] is True

def test_s7_refuses_when_f1_does_not_reproduce_the_primary_verdicts():
    bad = _primary(); bad["E3:0.92"]["L1"]["mean"] = "FAIL"
    with pytest.raises(ValueError, match="f = 1"):
        s7.s7_report(measured=MEAS, predict=_fake_predictions, primary_verdicts=bad,
                     wald=s7.mu16_wald_interval(16000, 1.5), s6_ratio=None)

def test_no_s6_ratio_and_host_change_marking():
    rep = s7.s7_report(measured=MEAS, predict=_fake_predictions, primary_verdicts=_primary(),
                       wald=s7.mu16_wald_interval(16000, 1.5), s6_ratio=None,
                       host_changed_run_ids={"E3:0.92-seed103"})
    assert rep["s6_ratio_status"] == "S6_RATIO_NOT_AVAILABLE" and "s6_ratio" not in rep["factors"]
    assert rep["host_change"]["E3:0.92"] == {"marked": True, "runs": ["E3:0.92-seed103"]}
    assert rep["host_change"]["E3:0.85"]["marked"] is False

def test_perturbation_helpers():
    assert s7.perturbed_rates((1.0, 2.0), 1.01) == (1.01, 2.02)
    assert s7.perturbed_kernel(lambda *a: 2.0, 1.25)(None, 1, 0, random.Random(0)) == 1.6
    assert s7.s6_capacity_ratio(10.0, 9.7) == pytest.approx(0.97)
```

  - The run ids of the fixture cells contain their cell id, so that host-change membership is checked by run id. At 0.92, `1.095 / 0.9845 − 1 = 0.112 > 0.10` gives a FAIL or INCONCLUSIVE verdict for L1 mean, so its label is CAPACITY_SENSITIVE.
- [ ] **Run** the test file. Expected: FAIL.
- [ ] **Implement** as specified above.
- [ ] **Run** `tests/analysis/test_s7_capacity_sensitivity.py tests/analysis/test_v4_evaluation.py`. Expected: PASS.
- [ ] **Commit:** `git add analysis/preregistered/s7_capacity_sensitivity.py tests/analysis/test_s7_capacity_sensitivity.py` with the message `feat(paper1): S7 capacity sensitivity - uniform speed factor, verdicts at both Wald ends and the S6 ratio, ROBUST/CAPACITY_SENSITIVE, host-change marks (sample-size record §5 S7, 6D.9)`.

### Task 14: Verification gate of this plan

**Files**
- No source change.

**Interfaces**
- None.

- [ ] **Run** every test file touched or created by Tasks 1–13, plus the guards: `tests/analysis/test_uncertainty.py`, `test_v4_evaluation.py`, `test_evaluation.py`, `test_service_models.py`, `test_o2_deadline_binding.py`, `test_per_seed_t_interval.py`, `test_v4_sample_size_and_gates.py`, `test_v4_diagnostics.py`, `test_campaign_rows.py`, `adapter/test_adapter.py`, `test_rehearsal.py`, `test_sealed_final.py`, `test_sealed_final_gate.py`, `test_coverage_gates_cli.py`, `test_h1b_scv1.py`, `test_wp5_gates.py`, `test_wp5_contract.py`, `test_s7_capacity_sensitivity.py`, `test_service_rate.py`, `test_v4_measurement_checks.py`, `test_v4_send_queued_gap.py`, `tests/test_uniform_output_cap.py` and `tests/test_nvidia_remediation_audit.py`.
  - Expected: PASS, with counts reported as passed / failed / xfailed.
  - `tests/test_nvidia_contract_v4_rules.py` belongs to the pod-contract plan; run it only after that plan has landed.
- [ ] **Run** `ruff check` on every created or modified `.py` file, and `git diff --check`. Expected: clean.
- [ ] **Run** `graphify update .` from the worktree root. If it does not finish, say so.
- [ ] **Report** the commit hashes, the files, the exact commands and counts, and what was not verified:
  - no DEV-size timing of the new CLIs (Open question 5);
  - the S7 `predict` glue (item 17) is not wired;
  - G1, G3 dry run, G4, G6 and G7 are attested, not computed.
  - Stop at this checkpoint.

## Self-review

| Spec requirement | Task |
|---|---|
| §4 B1: ordinary floor 1 000 at E3 0.20–0.60; E3:0.75 out of `tail_cells`, floor 5 000; tail E3:0.92 at 10 000 (`uncertainty.py:26`, `:50-54`, `:290-299`, `:322-325`, `:1232-1236`, `:1385-1390`) | 1 |
| §9 `evaluation_v4.py:128-137` per-cell p99 floor | 2 |
| §4 B2 wording: q = 8, t₀.₉₇₅,₇ = 2.3646, sign-flip 2/2⁸ | 2 (pin) |
| §9 `sample_size_open_loop.py:66-69`, `:186-203`, `:261-304`: floors, FINAL seeds with 103/107, rule-2 replacement (8 × 10 333, remainder unused), flags | 3 |
| §5 declarations 1–4 | 3 (`DECLARATIONS_BEFORE_FINAL`); declaration 4 (the figure) is report text, not code |
| §9 `test_v4_sample_size_and_gates.py` pins | 3 |
| §6A.3 step 1: sealed-final inventory digest recorded | 4 (`digest` CLI) |
| 6D.2 a: MF receipts (7B and 3B) carry the digest | 5 |
| 6D.2 a: the gate refuses unless the archive digest equals the one in both receipts | 6 |
| §6A.3: O2 moves from collect (C3) to the analysis gate | 6 |
| §6A.3: 3B-receipt binding for E5 moves from the pod (C4, C5) to the analysis side | 6, 7 |
| §6A.3 step 4: opening logged once; a second opening refused or recorded | 6 (recorded with reason; changed binding refused) |
| §6A.5 row "3B MF fails to freeze → E5 not evaluated" | 6, 7 (`external3b_not_frozen`, `runs_not_opened`) |
| §6A.4: coverage-gate CLI with a v4 row adapter | 8 |
| §6A.4, §6A.1 row H1b: SCV₁ for H1b written before FINAL is collected | 9 |
| §6A.4: WP5 G1–G7 evaluation entry point | 10, 11 |
| §5 S7: Wald interval with its caveat; batch-means SE beside it | 12 |
| §5 S7: uniform speed factor on all μ̂(c) (L1, L1-const) and the M3 kernel; verdicts at both ends and with the S6 ratio; labels; A-1 unchanged; λ_max not recomputed | 13 |
| 6D.9 and 6D.12 item 1 c: host-change marking | 13 |
| Plan A1 ordering dependency | Global Constraints (a) |

**Gaps, stated:**
- The S7 `predict` glue and the call into `simulate_scenario_lps` / `simulate_scenario_state` belong to item 17 (S10 wiring). This plan gives the scaling helpers and the contract only.
- G1, the G3 dry run, G4, G6 and G7 are attested evidence files. They are not computed, because the code that would compute them is MF-side or does not exist.
- A post-FINAL top-up is a record, not code. The G5 extra collection lapsed (record 2 of 2026-12-07 §1.6; Category A, reviewer ruling 2026-12-08): seeds 127, 131, 137 stay reserved for G5 and unused (record 1 §6.1 uses them only to replace lost SELECTION runs).
- The pod-lost case of 6D.12 item 1 c (spool units in place of the export inventory) has no digest path yet (Open question 6).

## Open questions for the researcher

1. **Pod-verifier checks that the analysis gate does not take over.**
   - Removing C3 also removes the checks that `verify_final_model_freeze_bundle` made at collect:
     - source phase DEVELOPMENT;
     - no pilot run ids;
     - `shared_calibration_config_sha256`;
     - `model_a_selection_adequacy == ADEQUATE` (`src/paper1/nvidia_evidence.py:1612-1697`).
   - The record names only O2 and the 3B binding.
   - The ADEQUATE requirement contradicts §6A.5, which scores L1 and L1-const when M3 is not qualified.
   - **Recommended:** do not add any of them now. Add the provenance checks (DEVELOPMENT, no pilot ids) to the gate once item 17 fixes the v4 `selection_provenance` keys, as an A-category follow-up.
2. **G5 cannot reach PASS through `evaluate_selection_adequacy` with v4 OPEN-DEV SELECTION at 2 000 per run.** This is inferred from code, not run.
   - Before B1, OPEN-DEV ρ 0.75 is a tail cell with a 10 000 floor (`evaluate.py:5895-5903`).
   - After B1, the default region `rho=0.40..0.75` has no tail cell (`:5258-5262`).
   - A region that includes 0.92 hits the 10 000 floor against 2 000 per run (`configs/nvidia-campaign-v4-dev.toml:224`, `:237`, `:250`).
   - This plan does not fix it: it is item 17 or a record matter.
   - **Recommended:** raise it with the reviewer before S11, since otherwise H2 is "not tested" by construction.
   - **Resolved (Category A, reviewer ruling 2026-12-08):** record 2 of 2026-12-07 §1 makes G5 a reported diagnostic; TSV (G1–G4, G6, G7 + an eligible kernel) decides the freeze and whether M3 is scored on FINAL, so a G5 that cannot pass no longer leaves H2 "not tested" by construction. G5 is still computed and printed (Table 3, captions).
3. **The v3 `evaluate_final` floors.** `analysis/main/evaluate.py:933` and `:1044` still use the scalar 2 000, keyed by v3 stratum ids.
   - **Recommended:** leave them. v4 FINAL verdicts go through `evaluation_v4`, and §9 does not list these lines. If item 17 routes v4 FINAL through `evaluate_final`, change them then, citing B1.
4. **Release cut.**
   - `uncertainty.py` (Task 1) and `service_model.py` (Task 5) are in `REQUIRED_RELEASE_SOURCE_FILES`.
   - **Recommended:** land Tasks 1 and 5 before the release cut of item 12, so that the image's copies equal the analysis code (no measurement effect either way).
5. **DEV-size timing of the new pre-FINAL tools** (§6A.4 cap of 15 min).
   - **Recommended:** one timed run of the coverage, SCV₁ and WP5 CLIs on the pilot-2 extract (PILOT_ONLY, engineering timing only, outputs not kept), approved in chat, before the rental.
6. **Digest when the pod is lost before the final export** (6D.12 item 1 c).
   - **Recommended:** define the same digest over the verified spool inventories when item 7's spool format exists, in that plan.
7. **Pin of the sample-size record** (Task 3). Any appended note changes the SHA-256 and fails the pin.
   - **Recommended:** keep the pin (module convention). An appended amendment updates it in the same commit, citing the amendment.
8. **SCV₁ interpretations fixed in this plan:**
   - unbiased variance;
   - percentile request bootstrap, B = 2 000, Hyndman–Fan 7 bounds;
   - completed rows of all four marks pooled;
   - a seed derived from 20261013.
   - DR-1 says only "request bootstrap". **Recommended:** accept as written, before any K01 TRAIN row exists.
