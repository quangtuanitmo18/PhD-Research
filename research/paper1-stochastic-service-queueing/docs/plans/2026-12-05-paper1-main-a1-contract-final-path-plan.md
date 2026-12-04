# Paper 1 main campaign A1: pod contract, configs and the sealed-FINAL path Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Put the signed main-campaign run tables, the S6 closing capacity check, decision (e) (FINAL collected without the model freeze), the §6A.9 seal and the DR-4 §5 top-up campaign into the pod code and configs, so that the image can be cut.

**Architecture:** The contract (`nvidia_contract.py`) and the v4 configs carry the §2–§4 tables; FINAL configs become `SIGNED` and bind a committed machine-readable E3 record. S6 is a new post-FINAL command `closing-check` that reuses the closed-loop qualification code of `estimate` and writes only under `closing/`. Decision (e) deletes the model-freeze inputs from the v4 FINAL freeze, manifest and collect (v2/v3 unchanged); FINAL run mirrors, KV files and the FINAL collect's server logs are written under `sealed-final/`; top-ups are one extra DEV campaign with seed 113 and a per-cell selection file.

**Tech Stack:** Python 3.12, pytest, TOML configs, existing `paper1ctl` (`src/paper1/nvidia_commands.py`) command framework.

**Spec:** `docs/decisions/2026-12-04-paper1-main-sample-size-draft.md` (SIGNED rev 4): §2, §4, §5 (S6), §6A.1 (C1–C13), §6A.3, §6A.4, §6A.9, §6D.1, §6D.3, §6D.11 items 1 (pod part), 2, 3, 4, §6D.12, §9. DR-4 §5 (`docs/decisions/2026-11-14-paper1-dr4-campaign-v4.md:116-131`).

## Global Constraints

- Code is authorized by the signed records above for exactly the items of §6D.11 named in this plan (1 pod/contract/config part, 2, 3, 4); nothing else. Category B items implement only what the signed records say.
- Execution branch: `feature/paper1-main-campaign-code`, cut from commit `63302b6` in a new worktree `.worktrees/paper1-main-campaign-code` (the executor creates it, Task 1 step 1). Never push to main, never merge. Other plans (A2, C, …) commit on the same branch; this plan touches only the files it names.
- No GPU runs, pod rentals, image builds or any billable action (item 12, image + T9, is excluded and needs separate approval).
- Never modify frozen releases (`outputs/releases/...`), historical bundles, raw data or existing evidence bundles. New config files only where the signed record says so; existing campaign configs `configs/nvidia-campaign-v4-*.toml` change only as §9 of the sample-size record pins.
- Never change expected test values to make a test pass; a test whose expected value changes because a SIGNED record changed it cites that record in the test (comment `# sample-size record 2026-12-04 §<n>`). Known baseline failures use `@pytest.mark.xfail(strict=True, reason=...)`.
- TRAIN / SELECTION / FINAL isolation; tests use synthetic data only. Never read anything under a real `sealed-final/`; greps exclude `release-assets-v2` and `*.jsonl` contents.
- Test command (from the Paper 1 dir of the worktree): `PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src:. /Users/quangtuan/Workspace/University/PhD/research/paper1-stochastic-service-queueing/.venv/bin/pytest -q --tb=short -p no:cacheprovider --basetemp=/private/tmp/p1-pytest-$(date +%s) <tests>`. Lint: `/Users/quangtuan/Workspace/University/PhD/research/paper1-stochastic-service-queueing/.venv/bin/ruff check <files>`; `git diff --check`.
- Test cadence: per commit run the affected test files plus the guard tests named in the task; the full suite (~2 350 tests) only at the gate before the image (not in this plan).
- Release-descriptor tests (`tests/test_nvidia_release_v2.py`, `tests/test_nvidia_release_v4_campaigns.py::test_descriptor_binds_every_v4_config` and the other descriptor-digest tests) go stale with the first `src/`/`configs/` change and are re-greened only by Task 11. Per-task runs leave them out and say so.
- Commit messages in English, ending with the trailer line `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.
- After code changes run `graphify update .` from the worktree root (Task 11); if it does not finish, say so.
- Signed values (copied exactly):
  - E3 per run × seeds: RHO020, RHO040, RHO060 1 000 × 6; RHO075 5 000 × 6; RHO085, RHO092 10 333 × 8 (seeds 11, 29, 47, 83, 89, 97, 103, 107); E3 total 213 328 ≤ 220 000 (§2, §4 B2).
  - E3 floors: RHO020/040/060 1 000; RHO075 5 000; RHO085 2 000; RHO092 10 000 (§4 B1).
  - CL-MIX1 7B: K01 TRAIN 11, 29 × 1 000 and SELECTION 47 × 800 (seed 61 removed); K16 TRAIN 11, 29 × 10 000 and SELECTION 47, 61 × 1 000; K02–K12 unchanged (§2 S1, S5).
  - Main contract count 112 runs / 335 878 completions (§2, §9).
  - S6: two closed-loop k = 16 replicates per model after its last FINAL run, seeds 1101, 1102, TRAIN pool, mark-balanced, ≥ 1 600 at c = 16; reference = the opening value; results never in the qualification files; a closing-versus-opening difference above 5 % is reported and never acted on; no FINAL prompt (§5).
  - (e) invariants kept: C6 FINAL only from a SIGNED sample-size config; C7 no scenario freeze once FINAL artefacts exist; C8 FINAL SF equals the DEV calibrations; C10 FINAL runs under `sealed-final/`, excluded from the release (§6A.1).
  - Top-ups: only before FINAL collection; at most one per gate and cell, `MAX_TOP_UPS_PER_GATE_AND_CELL = 1`; OPEN-DEV TRAIN seed 2 000; CL-MIX1 TRAIN seed at the cell's size (§6A.4, DR-4 §5).

## Review Focus

1. **Renamed SELECTION cells.** K01 seed 47 and K16 seeds 47, 61 become cells `K01-S` / `K16-S` (run ids `…-CL-MIX1-K01-S-NATURAL_EOS-seed47`). A consumer keyed on cell id `K01` (e.g. `analysis/preregistered/diagnostics_v4.py:53` G cell) must see TRAIN runs only, and every SELECTION CL-MIX1 run of K01/K16 must carry `-S`. Test in Task 1 (`test_k01_k16_selection_runs_are_the_s_cells`).
2. **A retried FINAL run with its KV file under `sealed-final/<run>/`.** The L5 rerun moves only `failure-artifact.json` to `attempt-1/`; the KV file must neither block the rerun (`_rerun_candidates`, `nvidia_campaign.py:1193`) nor be overwritten (attempt 2 writes `kv-sampler.attempt2.jsonl`). Test in Task 7.
3. **C7 after the log redirect.** Once a FINAL collect has started a server, `sealed-final/logs/…` holds files before any bundle exists; `v4_freeze_refusal` (`nvidia_commands.py:5477-5492`) must refuse a freeze on that alone, and a resumed collect must again write its server logs under the seal. Test in Task 8.
4. **S6 run at the wrong time or on the wrong pool.** A `closing-check` while any FINAL run of the model is not terminal, or with a pool whose fingerprint differs from the opening `capacity-workload-<model>.json`, is refused and writes nothing; a successful one leaves `qualification/` byte-identical. Test in Task 4.
5. **Stale model-freeze fields.** A v4 FINAL main manifest that still carries `model_freeze_receipt_sha256`, `model_freeze_evidence` or `model_freeze_receipt_sha256_external3b` is refused, while a v2/v3 FINAL manifest without them is still refused as today. Test in Task 5.

---

### Task 1: Run tables of §2–§4 in the contract and configs

**Files:**
- Modify: `src/paper1/nvidia_contract.py:1047-1049` (`V4_E3_FLOORS`), `:1053-1054` (`V4_MAIN_RUNS`, `V4_MAIN_COMPLETIONS`), `:1099-1153` (`v4_cell_table`: `:1102` `cl_splits`, `:1129-1137` CL-MIX1 loop), `:1296-1304` (main count check), `:1307-1324` (`load_signed_e3_sizes`)
- Create: `configs/nvidia-campaign-v4-e3-final-sizes.json`
- Modify: `configs/nvidia-campaign-v4-dev.toml:4`, `:137-150` (K01), `:203-213` (K16), plus two new cells `K01-S`, `K16-S`
- Modify: `configs/nvidia-campaign-v4-main.toml:4`, `:17-20` (`[final_sample_size]`), `:144-155` (K01), `:209-220` (K16), new `K01-S`, `K16-S`, E3 cells `:339-415`. Leave the CL-MIX1-3B cells at `:222-285` unchanged (see Open question 6).
- Modify: `configs/nvidia-campaign-v4-final.toml:4`, `:17-20`, E3 cells (`RHO020`…`RHO092`)
- Test: `tests/test_nvidia_contract_v4_rules.py:35-48`, `:51-89`, `:113-117`, `:120-152`, `:155-176`, `:179-230`; `tests/test_uniform_output_cap.py:43-60`; `tests/test_nvidia_v4_execution_gates.py:78-102`; `tests/test_nvidia_release_v4_campaigns.py:40` (value only; the test stays in the stale-descriptor set until Task 11)

**Interfaces:**
- Produces: `V4_E3_FLOORS = {"RHO020": 1_000, "RHO040": 1_000, "RHO060": 1_000, "RHO075": 5_000, "RHO085": 2_000, "RHO092": 10_000}`; `V4_MAIN_RUNS = 112`; `V4_MAIN_COMPLETIONS = 335_878`; `V4_SELECTION_CELL_SUFFIX = "-S"`; cells `("CL-MIX1","K01")` TRAIN 11, 29 × 1 000, `("CL-MIX1","K01-S")` SELECTION 47 × 800, `("CL-MIX1","K16")` TRAIN 11, 29 × 10 000, `("CL-MIX1","K16-S")` SELECTION 47, 61 × 1 000.
- Produces: `load_signed_e3_sizes(record_path, expected_sha256) -> tuple[dict[str, int], dict[str, int]]` with the added checks below.
- Produces: the committed record `configs/nvidia-campaign-v4-e3-final-sizes.json` (canonical bytes of `analysis/preregistered/sample_size_open_loop.py:396-402`: `json.dumps(body, sort_keys=True, indent=2) + "\n"`); the FINAL and main TOMLs name it as `record = "manifest/e3-final-sizes.json"` (the operator copies it into the campaign `manifest/`, `nvidia_contract.py:1327-1335`).

- [ ] **Step 1: Create the worktree and branch.**
```bash
cd /Users/quangtuan/Workspace/University/PhD
git worktree add -b feature/paper1-main-campaign-code .worktrees/paper1-main-campaign-code 63302b6
```
(If another plan already created it, check `git -C .worktrees/paper1-main-campaign-code log --oneline -1` descends from `63302b6` and continue there.)

- [ ] **Step 2: Write the failing tests.** In `tests/test_nvidia_contract_v4_rules.py`:
```python
# sample-size record 2026-12-04 §2, §4, §9
@pytest.mark.parametrize(("name", "runs", "completions", "attempts"), [
    ("dev", 42, 72_550, 79_805), ("dev-3b", 12, 14_000, 15_400),
    ("final", 58, 249_328, 274_256), ("main", 112, 335_878, 369_461)])
def test_v4_configs_load_and_match_dr4_counts(...): ...  # body unchanged

def test_v4_main_matches_the_dr4_table_stage_by_stage():
    ...
    assert dict(runs) == {"E1": 4, "CL-MIX1": 23, "OPEN-DEV": 15, "E3": 40, "CL-MIX1-3B": 10,
                          "OPEN-DEV-3B": 2, "E5": 12, "E6": 6}
    assert dict(completions) == {"E1": 1_750, "CL-MIX1": 40_800, "OPEN-DEV": 30_000, "E3": 213_328,
                                 "CL-MIX1-3B": 10_000, "OPEN-DEV-3B": 4_000, "E5": 24_000, "E6": 12_000}
    assert sum(r.completion_target for r in final) == 249_328
    assert {r.replicate_seed for r in final} == {11, 29, 47, 83, 89, 97, 103, 107}
    assert by_id[("CL-MIX1", "K01", 11)].completion_target == 1_000
    k1s = by_id[("CL-MIX1", "K01-S", 47)]
    assert (k1s.arrival_mode, k1s.client_concurrency, k1s.split, k1s.completion_target) == (
        ArrivalMode.SEQUENTIAL, 1, Split.SELECTION, 800)
    assert ("CL-MIX1", "K01", 61) not in by_id and ("CL-MIX1", "K01-S", 61) not in by_id
    assert by_id[("CL-MIX1", "K16", 29)].completion_target == 10_000
    k16s = by_id[("CL-MIX1", "K16-S", 61)]
    assert (k16s.client_concurrency, k16s.split, k16s.completion_target) == (16, Split.SELECTION, 1_000)
    assert by_id[("E3", "RHO075", 11)].completion_target == 5_000
    assert by_id[("E3", "RHO085", 103)].completion_target == 10_333
    assert by_id[("E3", "RHO020", 97)].completion_target == 1_000

def test_k01_k16_selection_runs_are_the_s_cells():
    for name in ("dev", "main"):
        plan = expand_runs(load_campaign(CONFIGS / f"nvidia-campaign-v4-{name}.toml"))
        cl = [r for r in plan if r.stage == "CL-MIX1" and r.client_concurrency in (1, 16)]
        assert all(r.cell_id.endswith("-S") == (r.split is Split.SELECTION) for r in cl)

def test_committed_e3_record_is_the_signed_table_and_bound_by_both_configs():
    data = (CONFIGS / "nvidia-campaign-v4-e3-final-sizes.json").read_bytes()
    body = json.loads(data)
    assert body == {"schema": "p1-e3-final-sizes-v1", "cap": 220_000, "total_completions": 213_328,
                    "n_by_cell": {"RHO020": 1_000, "RHO040": 1_000, "RHO060": 1_000, "RHO075": 5_000,
                                  "RHO085": 10_333, "RHO092": 10_333},
                    "seeds_by_cell": {"RHO020": 6, "RHO040": 6, "RHO060": 6, "RHO075": 6, "RHO085": 8, "RHO092": 8}}
    assert data == (json.dumps(body, sort_keys=True, indent=2) + "\n").encode()
    for name in ("final", "main"):
        sizes = _raw(name)["final_sample_size"]
        assert sizes == {"status": "SIGNED", "record": "manifest/e3-final-sizes.json",
                         "record_sha256": hashlib.sha256(data).hexdigest()}

def test_signed_final_config_is_executable_with_the_committed_record(tmp_path):
    (tmp_path / "manifest").mkdir()
    shutil.copy(CONFIGS / "nvidia-campaign-v4-e3-final-sizes.json", tmp_path / "manifest" / "e3-final-sizes.json")
    nc.require_final_executable(load_campaign(CONFIGS / "nvidia-campaign-v4-final.toml"), tmp_path)
    nc.require_final_executable(load_campaign(CONFIGS / "nvidia-campaign-v4-main.toml"), tmp_path)

@pytest.mark.parametrize(("seeds", "n", "message"), [
    ({"RHO020": 8}, {}, "8 seeds only at"),           # reserve seeds outside RHO085/RHO092
    ({"RHO085": 7}, {}, "6 or 8 seeds"),
    ({}, {"RHO075": 4_999}, "outside the signed bounds"),
    ({}, {"RHO085": 20_000, "RHO092": 20_000}, "exceed the 220000 cap")])
def test_load_signed_e3_sizes_checks_seeds_bounds_and_cap(tmp_path, seeds, n, message): ...
def test_main_count_is_checked_for_the_signed_main_config():
    raw = _raw("main"); _cell(raw, "CL-MIX1", "K02")["seed_splits"].pop("61")
    with pytest.raises(ValueError, match="112 runs / 335 878 completions"):
        _parse(raw)
```
Rework the helpers the record changes: `_signed()` (`:158-176`) resets every E3 cell's `seed_splits` to the six FINAL seeds before applying `reserve_at`; a new helper `_provisional_final_raw()` returns the final TOML with `status = "PROVISIONAL"`, no `record`/`record_sha256`, and E3 cells at `V4_E3_FLOORS` with the six FINAL seeds. Move the final-config cases of `test_v4_refusals` (`:120-152`) and `test_provisional_final_config_loads_but_cannot_be_executed` (`:179-186`) onto `_provisional_final_raw()`; `:113-117` asserts `status == "SIGNED"`. In `tests/test_uniform_output_cap.py:48-60`: cases `("dev", 5, 250, 275, 42, 72_550, 79_805)`, `("main", 1, 250, 275, 112, 335_878, 369_461)` and `V4_MAIN_COMPLETIONS == 335_878`. In `tests/test_nvidia_v4_execution_gates.py:78-102`: the PROVISIONAL assertion uses `_parse_config` of the PROVISIONAL variant; the SIGNED assertion copies the committed record to `manifest/e3-final-sizes.json` and loads `nvidia-campaign-v4-final.toml` unchanged. `tests/test_nvidia_release_v4_campaigns.py:40`: `== 112`.

- [ ] **Step 3: Run, expected FAIL.** `… pytest tests/test_nvidia_contract_v4_rules.py tests/test_uniform_output_cap.py tests/test_nvidia_v4_execution_gates.py` → count, record and cell assertions fail (`KeyError ('CL-MIX1','K01-S',47)`, missing JSON).

- [ ] **Step 4: Implement.**
  - `V4_E3_FLOORS`, `V4_MAIN_RUNS`, `V4_MAIN_COMPLETIONS` as above, each with a `# sample-size record 2026-12-04 §…` comment.
  - `v4_cell_table`: for `main7b` CL-MIX1, k = 1 → cell `K01` (TRAIN 11, 29; 1 000) and `K01-S` (SELECTION 47; 800); k = 16 → `K16` (TRAIN 11, 29; 10 000) and `K16-S` (SELECTION 47, 61; 1 000); k = 2…12 keep `cl_splits` × 1 000. CL-MIX1-3B unchanged.
  - Main count check: applies when `signed`; message `"campaign v4 main does not match 112 runs / 335 878 completions (sample-size record 2026-12-04 §2)"`; the PROVISIONAL branch is removed (no provisional main config exists after this task).
  - `load_signed_e3_sizes`: after the existing checks, refuse when a cell outside `V4_RESERVE_SEED_CELLS` has seeds ≠ 6 (`"8 seeds only at RHO085/RHO092"`), a reserve cell has seeds ∉ {6, 8} (`"6 or 8 seeds"`), any n outside `[V4_E3_FLOORS[c], V4_E3_MAX_PER_RUN]` (`"outside the signed bounds"`), or Σ n·seeds > `V4_E3_TOTAL_CAP` (`"exceed the 220000 cap"`).
  - Write the JSON with the canonical bytes; set `[final_sample_size]` in final and main TOMLs to SIGNED with its SHA-256; rewrite the E3 cells (targets, `attempt_budget = attempt_budget_for(n)`: 1 100, 5 500, 11 366; seeds 103 and 107 at RHO085/RHO092); rewrite K01/K16 and add `K01-S`/`K16-S` in dev and main; update the header comments (`dev.toml:4` "42 runs, 72 550 completions"; `final.toml:4` "58 runs, 249 328 completions"; `main.toml:4` "112 runs, 335 878 completions") and remove the "pre-pilot values" comments above `[final_sample_size]`.

- [ ] **Step 5: Run, expected PASS.** Same command plus guards `tests/test_nvidia_workload_v4.py tests/test_nvidia_config_key_guard.py tests/test_nvidia_gamma_renewal.py tests/test_nvidia_v4_freeze_estimate_e2e.py` (they rebuild workload plans in tmp from the configs; `tests/test_nvidia_workload_v4.py:329-343` must pass on the new plans unchanged). Ruff on the changed files; `git diff --check`.

- [ ] **Step 6: Commit.**
```bash
git add src/paper1/nvidia_contract.py configs/nvidia-campaign-v4-dev.toml configs/nvidia-campaign-v4-main.toml \
  configs/nvidia-campaign-v4-final.toml configs/nvidia-campaign-v4-e3-final-sizes.json \
  tests/test_nvidia_contract_v4_rules.py tests/test_uniform_output_cap.py tests/test_nvidia_v4_execution_gates.py \
  tests/test_nvidia_release_v4_campaigns.py
git commit -m "feat(paper1): main run tables of the signed sample-size record (E3 sizes, floors, K01/K16 cells, 112 runs)" \
  -m "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 2: S6 report and configuration (pure part)

Form chosen (§5 asks the plan to take the smaller change): **(i), a post-FINAL stage with its own scope.** Form (ii) would put TRAIN closed-loop cells into the FINAL campaign, which the contract refuses (`nvidia_contract.py:1284-1288` final-stage split integrity), would change the 112-run table that §2 keeps S6 out of, and would run the signed MIX1 sampler instead of the mark-balanced qualification order, so "same protocol" would need a new adapter. Form (i) reuses `cq.run_qualification` (`nvidia_capacity_qualification.py:560-620`) and `_make_qualification_runner` (`nvidia_commands.py:4343-4418`) unchanged apart from the output directory and stage scope.

**Files:**
- Modify: `src/paper1/nvidia_capacity_qualification.py` (constants after `:85`; new function after `:666`)
- Modify: `configs/nvidia-campaign-v4-final.toml:74-76` (`[capacity_qualification]`: `replicates = 2`, comment "S6 closing capacity check, sample-size record 2026-12-04 §5"; `qualification_completions = 1600` unchanged)
- Test: create `tests/test_nvidia_v4_closing_check.py`; modify `tests/test_nvidia_capacity_closed_loop.py:634-645` (final → `(2, 1600)`, citing §5)

**Interfaces:**
- Produces: `CLOSING_DIRNAME = "closing"`, `CLOSING_REPLICATES = 2`, `CLOSING_REPORT_SCHEMA = "paper1-nvidia-closing-capacity-v1"`, `CLOSING_REPORT_ABOVE = 0.05`, `S6_OPENING_CAMPAIGN = {"main7b": "nvidia-campaign-v4-dev", "external3b": "nvidia-campaign-v4-dev-3b"}`.
- Produces: `build_closing_check_report(*, model_id: str, opening: Mapping[str, Any], opening_sha256: str, entries: Sequence[Mapping[str, Any]], aggregate: Mapping[str, Any], qualification_completions: int) -> dict[str, Any]` with keys `schema`, `model_id`, `protocol` (`{"k": 16, "seeds": [1101, 1102], "qualification_completions", "method": "CLOSED_LOOP_MU16", "pool_split": "TRAIN"}`), `opening` (`{"capacity_sha256", "lambda_cap_hat_rps", "replicates": [{"seed", "mu16_rps"}]}`), `closing` (`{"replicates": entries, "aggregate": aggregate}`), `paired` (per seed present in both: `{"seed", "opening_mu16_rps", "closing_mu16_rps", "relative_change"}`), `relative_change` (closing `lambda_cap_hat_rps` vs opening, signed, `(c − o)/o`, `None` if unresolved), `reported_above_5pct` (bool), `action` (always `"NONE_DESCRIPTIVE"`), `status` (the aggregate's).

- [ ] **Step 1: Failing tests.**
```python
def test_closing_report_pairs_seed_1101_and_never_acts():
    opening = _opening_dict(mu=[10.0])                      # main campaign opening: one replicate, seed 1101
    entries = [_entry(1, 1101, 10.6), _entry(2, 1102, 10.4)]
    agg = cq.aggregate_replicates(entries, qualification_completions=1600)
    rep = cq.build_closing_check_report(model_id="main7b", opening=opening, opening_sha256="a" * 64,
                                        entries=entries, aggregate=agg, qualification_completions=1600)
    assert rep["schema"] == "paper1-nvidia-closing-capacity-v1"
    assert [p["seed"] for p in rep["paired"]] == [1101]
    assert rep["paired"][0]["relative_change"] == pytest.approx(0.06)
    assert rep["relative_change"] == pytest.approx(0.05) and rep["reported_above_5pct"] is False
    assert rep["action"] == "NONE_DESCRIPTIVE" and rep["protocol"]["seeds"] == [1101, 1102]

def test_closing_report_flags_a_drift_above_5pct_and_keeps_unresolved(): ...  # 10.0 -> 9.4: -0.06, True; an UNRESOLVED entry -> status UNRESOLVED, relative_change None
```
`_opening_dict` builds the opening via `cq.build_capacity_report_v3` + `nvidia_calibration.capacity_report_to_dict`. Update `test_capacity_qualification_config_values` final → `(2, 1600)`.

- [ ] **Step 2: Run, expected FAIL** (`AttributeError: build_closing_check_report`; config value 1).
- [ ] **Step 3: Implement** the constants and `build_closing_check_report` in `nvidia_capacity_qualification.py` (pure; reads the opening `lambda_cap_hat` and its `replicates[*].seed/mu16_rps`); change `final.toml:74-76`.
- [ ] **Step 4: Run, expected PASS**, plus `tests/test_nvidia_contract_v4_rules.py tests/test_nvidia_capacity_closed_loop.py`.
- [ ] **Step 5: Commit** `src/paper1/nvidia_capacity_qualification.py configs/nvidia-campaign-v4-final.toml tests/test_nvidia_v4_closing_check.py tests/test_nvidia_capacity_closed_loop.py` — "feat(paper1): S6 closing capacity report and FINAL config table (sample-size record §5, form (i))".

---

### Task 3: `closing-check` stage scope in evidence, runtime and export

**Files:**
- Modify: `src/paper1/nvidia_evidence.py:147-151` (authorization stage scopes), `:1733-1736` (`build_stage_manifest`), `:1789-1792` (`verify_manifest_integrity` stage manifests)
- Modify: `src/paper1/nvidia_runtime.py:5820` (stage-scope set of `NvidiaRuntime`)
- Modify: `src/paper1/nvidia_campaign.py:2063-2070` (`_ALLOWED_EXPORT_SUBDIRS`: add `"closing"`)
- Test: `tests/test_nvidia_v4_closing_check.py`

**Interfaces:**
- Produces: stage scope `"closing"` accepted wherever `"qualify"`/`"estimate"` are (authorization, stage manifest build/verify, runtime); `"closing"` never substitutes for `"main"` (existing rule at `nvidia_evidence.py:152-156` unchanged). Export packs `closing/`.

- [ ] **Step 1: Failing tests.** `test_closing_stage_manifest_and_authorization_round_trip` (build with `stage_scope="closing"`, `verify_manifest_integrity(..., expected_stage_scope="closing")` returns its SHA; a closing authorization against `expected_stage_scope="main"` raises `cannot substitute for main authorization`); `test_export_packs_closing_dir` (a quiescent fixture campaign with `closing/capacity-closing-main7b.json` exports it; reuse the export fixture of `tests/test_nvidia_campaign.py`).
- [ ] **Step 2: Run, expected FAIL** (`stage_scope must be 'qualify' or 'estimate'`; member missing from the archive).
- [ ] **Step 3: Implement** the four set changes.
- [ ] **Step 4: Run, expected PASS**, plus `tests/test_nvidia_campaign.py tests/test_nvidia_evidence*.py tests/test_cli.py`.
- [ ] **Step 5: Commit** the three source files and the test — "feat(paper1): closing stage scope and closing/ in the export (S6)".

---

### Task 4: `paper1ctl closing-check` command

**Files:**
- Modify: `src/paper1/nvidia_commands.py:160-172` (parser), `:4343-4418` (`_make_qualification_runner`: new keyword `stage_scope: str = "estimate"` passed at `:4397`), `:8587-8591` (`_REHEARSAL_GUARDED_COMMANDS`, `_REHEARSAL_REFUSED_COMMANDS`: add `"closing-check"`), `:8640` (`OPEN_FILE_GATED_COMMANDS`: add), dispatch after `:8891`; new function after `_run_estimate_cmd` (ends near `:5050`)
- Test: `tests/test_nvidia_v4_closing_check.py` (harness: `_Seeded` of `tests/test_nvidia_v4_freeze_estimate_e2e.py:36-84`, `_SyntheticRunner`/`_PoolRunner` of `tests/test_nvidia_capacity_closed_loop.py:163-220`, `write_stage_authorization` of `tests/v4_installed_vllm_fixture.py`)

**Interfaces:**
- Consumes: Task 2 constants and `build_closing_check_report`; Task 3 stage scope.
- Produces: `_run_closing_check_cmd(args: argparse.Namespace, runtime_hooks: Mapping[str, Any]) -> int`; CLI `closing-check --campaign <v4 FINAL id> --root --authorization --release`; files `closing/capacity-cl/<model>/rep<r>/…` (written by `cq.run_qualification(qual_dir=campaign_dir / "closing", …)`) and `closing/capacity-closing-<model>.json`. Hooks honoured as in estimate: `capacity_runners` (pool), `capacity_qualification_runner`, `release_manifest`, `campaign_config_path`.

Order inside the command (each refusal through `_refuse('closing-check', CODE, detail)`, exit 2):
1. campaign is v4 and its contract mode is FINAL, else `CLOSING_NOT_V4_FINAL`;
2. authorization with `stage_scope="closing"`, else `AUTH_IS_NONE`;
3. `(replicates, completions) = capacity_qualification_from_runtime_config(rt_cfg)`; `replicates != CLOSING_REPLICATES` → `CLOSING_REPLICATES_NOT_2`;
4. per model with runs in the config: every ledger entry of that model is terminal (not `PLANNED_NOT_STARTED`/`STARTED`) and no launcher lock → else `CLOSING_BEFORE_LAST_FINAL_RUN`;
5. opening = `qualification/capacity-<model>.json` (the verbatim DEV copy bound by C8), status `RESOLVED`, `qualification_completions == completions` → else `CLOSING_OPENING_INVALID`;
6. pool: hook `capacity_runners[model].prompt_pool()` or `_LiveCapProbe(model, base_url, runtime_cfg=<opening campaign runtime config>, campaign_dir=root / S6_OPENING_CAMPAIGN[model], label_free_campaign_id=S6_OPENING_CAMPAIGN[model]).prompt_pool()`; `canonical_sha256(probe.workload_fingerprint) != canonical_sha256(json(qualification/capacity-workload-<model>.json)["workload"])` → `CLOSING_POOL_MISMATCH`; every pool row `split == "TRAIN"` (already enforced by `select_cap_cal_prompt_pool_label_free`);
7. servers through `_ensure_cli_lifecycle_manager` as estimate (`:4672-4677`), `cq.run_qualification(..., replicates=2, qual_dir=campaign_dir / CLOSING_DIRNAME, runner=_make_qualification_runner(..., stage_scope="closing"))`; an existing `closing/capacity-cl/<model>` is renamed with `_superseded_name` as estimate does (`:4440-4442`);
8. write `closing/capacity-closing-<model>.json` (strict JSON, sorted keys) whatever the status; print only `CLOSING_CHECK_WRITTEN closing/capacity-closing-<model>.json`; exit 0 also when `reported_above_5pct` (descriptive, §5).

- [ ] **Step 1: Failing tests.**
```python
def test_closing_check_writes_only_under_closing_and_pairs_with_the_opening(tmp_path): ...
    # seat v4 FINAL dir with DEV calibration copies, a ledger with all runs COMPLETE,
    # runtime-config {"capacity_qualification_replicates": 2, "capacity_qualification_completions": 1600}
    before = _tree(camp / "qualification")
    assert _run_closing(seeded, camp, auth, capacity_qualification_runner=_SyntheticRunner()) == 0
    rep = json.loads((camp / "closing" / "capacity-closing-main7b.json").read_text())
    assert rep["schema"] == "paper1-nvidia-closing-capacity-v1" and rep["protocol"]["seeds"] == [1101, 1102]
    assert [r.seed for r in runner.requests] == [1101, 1102]
    assert all(r.out_dir.is_relative_to(camp / "closing") for r in runner.requests)
    assert _tree(camp / "qualification") == before

@pytest.mark.parametrize(("edit", "code"), [
    (lambda c: _ledger_status(c, "PLANNED_NOT_STARTED"), "CLOSING_BEFORE_LAST_FINAL_RUN"),
    (lambda c: _workload(c, {"schema_version": "other"}), "CLOSING_POOL_MISMATCH"),
    (lambda c: _rt(c, replicates=1), "CLOSING_REPLICATES_NOT_2"),
    (lambda c: _opening(c, completions=3200), "CLOSING_OPENING_INVALID")])
def test_closing_check_refusals_write_nothing(tmp_path, edit, code, capsys):
    ...; assert not (camp / "closing").exists() and code in capsys.readouterr().err

def test_closing_check_refuses_a_dev_campaign_and_a_main_authorization(tmp_path): ...
def test_closing_check_is_in_the_open_file_and_rehearsal_guards():
    assert "closing-check" in cmds.OPEN_FILE_GATED_COMMANDS and "closing-check" in cmds._REHEARSAL_REFUSED_COMMANDS
```
- [ ] **Step 2: Run, expected FAIL** (`invalid choice: 'closing-check'`).
- [ ] **Step 3: Implement** `_run_closing_check_cmd` in the order above, wrapped by `_with_terminating_signals("closing-check", …)`, with the estimate watchdog pattern (`BudgetWatchdog`, `check_and_advance("stage_boundary")`, `_stage_end_budget_check(watchdog, "closing-check")`, `_stop_owned_cli_servers` in `finally`).
- [ ] **Step 4: Run, expected PASS**, plus guards `tests/test_nvidia_capacity_closed_loop.py tests/test_nvidia_v4_cap_cal_label_free.py tests/test_cli.py` and the silent-refusal guard (`pytest -k no_cli_refusal_is_silent`).
- [ ] **Step 5: Commit** `src/paper1/nvidia_commands.py tests/test_nvidia_v4_closing_check.py` — "feat(paper1): paper1ctl closing-check, the S6 closing capacity check (sample-size record §5)".

---

### Task 5: Decision (e), freeze side: C1, C2, C4

**Files:**
- Modify: `src/paper1/nvidia_commands.py:6907-6931` (C1: the `contract_mode == "FINAL"` model-freeze branch), `:7035-7056` (C4: 3B receipt sealed into the FINAL manifest; keep the `v4_dev_7b_copy_refusal` call at `:7042-7046`), `:5373-5377` (comment block: order A → order (e))
- Modify: `src/paper1/nvidia_evidence.py:1816-1822`, `:1853-1869` (C2 in `verify_manifest_integrity`), `:2035-2042`, `:2118-2131`, `:2208-2214` (C2 in `build_main_manifest`)
- Test: `tests/test_nvidia_v4_freeze_estimate_e2e.py` (new test), `tests/test_nvidia_v4_execution_gates.py:135-149` (C12)

**Interfaces:**
- Produces: `is_v4_campaign_id(campaign_id: str) -> bool` in `nvidia_evidence.py` (prefix `"nvidia-campaign-v4"`); for a v4 FINAL campaign `build_main_manifest` refuses `model_freeze_receipt_sha256`/`model_freeze_evidence` (`"a campaign v4 FINAL manifest carries no model freeze (sample-size record §6A.1 C2)"`) and `verify_manifest_integrity` refuses a v4 FINAL manifest carrying any of the three model-freeze keys; the parameter `model_freeze_receipt_sha256_external3b` and its key are deleted. v1–v3 FINAL behaviour is unchanged.

- [ ] **Step 1: Failing tests.**
```python
def test_v4_final_freeze_needs_no_model_freeze_and_seals_none(seeded, monkeypatch):
    # DEV and DEV-3B frozen with the fixture, their scenario-freeze.json copied into the FINAL dir as
    # manifest/dev-scenario-freeze.json and manifest/dev3b-scenario-freeze.json, runtime-config naming both
    def boom(*a, **k): raise AssertionError("model freeze resolved for a v4 FINAL freeze")
    monkeypatch.setattr("paper1.nvidia_evidence.resolve_final_model_freeze_paths", boom)
    manifest = seeded.candidate(final_dir, final_toml, SKEL_FINAL)   # one E3 and one E5 skeleton
    assert manifest["contract_mode"] == "FINAL"
    for key in ("model_freeze_receipt_sha256", "model_freeze_evidence", "model_freeze_receipt_sha256_external3b"):
        assert key not in manifest

def test_v4_final_manifest_with_stale_model_freeze_fields_is_refused(): ...
    # the manifest above + {"model_freeze_receipt_sha256": "a"*64} re-hashed -> ValueError "carries no model freeze"
def test_v2_final_manifest_still_requires_the_model_freeze(): ...
    # build_main_manifest(contract_mode="FINAL", campaign_id="nvidia-campaign-v2-final", no MF) -> "required for FINAL phase"
```
C12: rename `:135` to `test_v4_final_never_resolves_a_model_freeze_bundle`; keep its unit assertions of `resolve_final_model_freeze_paths` (still used by v2/v3) and add the `boom` monkeypatch assertion via `prepare_candidate_main_manifest`. `tests/test_nvidia_v4_dev_7b_copy_check.py:115`, `:164`, `:170` stay unchanged (they test C8 and the DEV-freeze inputs, which (e) keeps); they are run as guards.
- [ ] **Step 2: Run, expected FAIL** (the freeze raises in `resolve_final_model_freeze_paths`).
- [ ] **Step 3: Implement.** In `prepare_candidate_main_manifest`, the FINAL model-freeze branch runs only when `not is_v4_campaign(campaign_id, phase_cfg)`; for v4 FINAL `model_freeze_receipt_sha256 = None` and a runtime-config `model_freeze_receipt_sha256` is refused. Delete the 3B receipt block (`:7047-7055`) and the `model_freeze_receipt_sha256_external3b=` argument. Apply the C2 rules in `nvidia_evidence.py`.
- [ ] **Step 4: Run, expected PASS**, plus guards `tests/test_nvidia_v4_dev_7b_copy_check.py tests/test_nvidia_remediation_audit.py::test_t11_three_phase_campaign_end_to_end_pipeline_audit tests/test_nvidia_v4_execution_gates.py` (the v2 three-phase test is C12's third pin; it stays green unchanged because the change is scoped to v4, see Open question 7).
- [ ] **Step 5: Commit** `src/paper1/nvidia_commands.py src/paper1/nvidia_evidence.py tests/test_nvidia_v4_freeze_estimate_e2e.py tests/test_nvidia_v4_execution_gates.py` — "feat(paper1): decision (e) - the v4 FINAL scenario freeze needs no model freeze (C1, C2, C4)".

---

### Task 6: Decision (e), collect side: C3, C5

**Precondition (blocking).** §6A.3 step 3: "Both are on the pod today (C3, C5) and must move to the analysis gate before the pod checks are removed." Start only when Plan C's item-13 commit (O2 deadline check and the 3B-receipt binding for E5 in `analysis/preregistered/campaign_rows.py` / `analysis/adapter/final_bundles.py`) is on the branch and its tests pass: `git log --oneline -- analysis/preregistered/campaign_rows.py analysis/adapter/final_bundles.py` shows it, and its test files pass with the command above. If not, stop and report.

**Files:**
- Modify: `src/paper1/nvidia_commands.py:7441-7466` (C3: model-freeze re-verification and O2 at collect, for v4 only), `:7553-7559` (C5 call), `:5633-5662` (delete `v4_e5_receipt_refusal`), `:5381-5382` and `:5392-5406` (delete `EXTERNAL3B_RECEIPT_*` and `external3b_receipt_path`, now unused; keep `V4_CAMPAIGN_ID_PREFIX` at `:5380` and `is_v4_campaign` at `:5385`)
- Modify: `src/paper1/nvidia_contract.py:1360-1368` (delete `require_3b_freeze_receipt`)
- Test: `tests/test_nvidia_v4_execution_gates.py:105-132` (C12), `tests/test_nvidia_contract_v4_rules.py:235-249`, `tests/v4_pilot_collect_fixtures.py:309`, `tests/test_nvidia_v4_pilot_collect_e2e.py:99-103`

**Interfaces:**
- Consumes: Plan C's analysis-gate O2 and E5 3B binding (names as Plan C commits them).
- Produces: collect of a v4 FINAL campaign never reads a model-freeze bundle or a 3B receipt; v1–v3 collect unchanged.

- [ ] **Step 1: Failing tests.** Replace `test_gate_ii_e5_runs_need_the_sealed_3b_receipt` by:
```python
def test_v4_final_collect_has_no_model_freeze_or_3b_receipt_gate(monkeypatch):
    assert not hasattr(cmds, "v4_e5_receipt_refusal") and not hasattr(nc, "require_3b_freeze_receipt")
    # collect path: monkeypatch paper1.nvidia_evidence.resolve_final_model_freeze_paths and
    # verify_final_model_freeze_bundle to raise; a v4 FINAL collect on the T3/hook backend fixture
    # (tests/v4_pilot_collect_fixtures.py pattern) with one E3 and one E5 run reaches backend.execute_run.
```
Delete `test_e5_run_needs_the_3b_freeze_receipt` (`tests/test_nvidia_contract_v4_rules.py:235-249`), with a comment citing §6A.1 C5. In `tests/v4_pilot_collect_fixtures.py:309` and `tests/test_nvidia_v4_pilot_collect_e2e.py:103` keep only `v4_final_config_refusal` (C6 stays on the collect path).
- [ ] **Step 2: Run, expected FAIL.**
- [ ] **Step 3: Implement**: the `manifest_contract_mode == "FINAL"` block at `:7441` runs only for non-v4 campaigns; remove the gate call and the dead helpers.
- [ ] **Step 4: Run, expected PASS**, plus guards `tests/test_nvidia_v4_pilot_collect_e2e.py tests/test_nvidia_v4_execution_gates.py tests/test_nvidia_remediation_audit.py::test_t11_three_phase_campaign_end_to_end_pipeline_audit` and Plan C's analysis-gate tests.
- [ ] **Step 5: Commit** the source and test files above — "feat(paper1): decision (e) - v4 FINAL collect without model-freeze and 3B-receipt checks; they live at the analysis gate (C3, C5)".

---

### Task 7: §6A.9 seal, run level: no FINAL mirror, KV files under `sealed-final/<run>/`

**Files:**
- Modify: `src/paper1/nvidia_campaign.py:1975-1995` (`_commit_run_bundle`: `mirror_dir=None` for a FINAL run of a v4 campaign)
- Modify: `src/paper1/nvidia_commands.py:7697-7703` (pass `sealed_root=campaign_dir / "sealed-final"`), `:8404-8447` (`KvSampledBackend.__init__`, `_sample_path`, `execute_run`)
- Test: create `tests/test_nvidia_v4_sealed_final_path.py`; guard `tests/test_nvidia_kv_sampler.py`, `tests/test_nvidia_campaign.py`

**Interfaces:**
- Produces: `KvSampledBackend(inner, *, url, out_dir, sealed_root: Path | None = None, launcher=None)`; `_sample_path(run) -> Path`: a run with split FINAL and `sealed_root` set writes `sealed_root/<run_id>/kv-sampler.jsonl`, then `kv-sampler.attempt<k>.jsonl`; others keep `out_dir/<run_id>.jsonl`.

- [ ] **Step 1: Failing tests.**
```python
def test_v4_final_run_has_no_runs_mirror_and_dev_keeps_it(tmp_path): ...
    # CampaignRunner fixture (tests/test_nvidia_campaign.py pattern) with one v4 FINAL and one v4 TRAIN run
    assert not (root / "runs" / final_id).exists() and (root / "sealed-final" / final_id / "observations.json").is_file()
    assert (root / "runs" / train_id / "observations.json").is_file()
def test_v2_final_run_keeps_its_mirror(tmp_path): ...
def test_kv_file_of_a_final_run_is_under_its_sealed_dir(tmp_path):
    kv = cmds.KvSampledBackend(_Inner(), url="u", out_dir=tmp / "logs" / "kv-sampler",
                               sealed_root=tmp / "sealed-final", launcher=_launcher)
    kv.execute_run(_run("r-final", Split.FINAL)); kv.execute_run(_run("r-final", Split.FINAL))
    kv.execute_run(_run("r-dev", Split.TRAIN))
    assert launched_out_paths == [tmp / "sealed-final/r-final/kv-sampler.jsonl",
                                  tmp / "sealed-final/r-final/kv-sampler.attempt2.jsonl",
                                  tmp / "logs/kv-sampler/r-dev.jsonl"]
def test_kv_file_does_not_block_a_rerun_or_move_with_attempt_1(tmp_path): ...   # Review Focus 2
    # FAILED WARMUP_TIMEOUT FINAL run with sealed-final/<run>/kv-sampler.jsonl -> in _rerun_candidates();
    # after the attempt-1 move the KV file is still at sealed-final/<run>/kv-sampler.jsonl
```
- [ ] **Step 2: Run, expected FAIL.**
- [ ] **Step 3: Implement** (`_commit_run_bundle` uses `self.campaign_id.startswith("nvidia-campaign-v4") and run.split == "FINAL"`; `_sample_path` takes the run).
- [ ] **Step 4: Run, expected PASS**, plus guards `tests/test_nvidia_kv_sampler.py tests/test_nvidia_campaign.py tests/test_nvidia_raw_evidence.py tests/test_warmup_clock_contract.py` and `verify` on a fixture campaign whose FINAL run dir holds `kv-sampler.jsonl` (`nvidia_campaign.py:2791-2805` requires named files only).
- [ ] **Step 5: Commit** — "feat(paper1): §6A.9 seal - no runs/ mirror and KV files under sealed-final/<run>/ for v4 FINAL runs".

---

### Task 8: §6A.9 seal, session level: FINAL server logs under the seal, own server, no mixed collect

**Files:**
- Modify: `src/paper1/nvidia_runtime.py:3994` and `:4073` (vLLM log dir: `Path(self.runtime_cfg["vllm_log_dir"])` when set, else `campaign_dir / "logs" / "vllm"`); `:4153-4160` already honours `admission_log_dir`
- Modify: `src/paper1/nvidia_commands.py:7464-7471` (before `_ensure_cli_lifecycle_manager` in collect) and after `:7553` (refusals)
- Modify: `src/paper1/nvidia_campaign.py` (new constants near `:2063`)
- Test: `tests/test_nvidia_v4_sealed_final_path.py`

**Interfaces:**
- Produces: `SEALED_FINAL_LOG_SUBDIRS = ("sealed-final/logs/admission", "sealed-final/logs/vllm")` in `nvidia_campaign.py` (for Plan A2's F1/F3 checks, which must look there for FINAL sessions).
- Produces: `v4_final_session_paths(campaign_dir: Path) -> dict[str, str]` returning `{"admission_log_dir": …/sealed-final/logs/admission, "vllm_log_dir": …/sealed-final/logs/vllm}`; collect of a v4 campaign whose contract mode is FINAL sets both in its in-memory `rt_cfg` before the lifecycle manager is created.
- Produces: `v4_collect_session_refusal(campaign_id: str, contract_mode: str | None, owned_lifecycle: bool, hooks_injected: bool) -> str | None`: `"collect refused: campaign v4 FULL_STUDY is never collected; DEV and FINAL run in separate campaigns so that no server session mixes them (sample-size record 6A.9)"` for `nvidia-campaign-v4-main`; `"collect refused: a v4 FINAL collect starts its own server (sample-size record 6A.9, 6D.3)"` when the FINAL collect does not own its lifecycle manager and no test backend is injected.

The server restart at the DEV/FINAL boundary follows: DEV and FINAL are separate campaigns, each collect owns the servers it starts and stops them on exit (`_stop_owned_cli_servers`, `nvidia_commands.py:1197`), and the FINAL collect may not reuse an external server. The FINAL session files are written under the seal from the start rather than moved afterwards (same end state as §6A.9, nothing to move after a crash).

- [ ] **Step 1: Failing tests.**
```python
def test_v4_final_collect_writes_server_logs_under_the_seal(tmp_path): ...
    # production path with a fake SingleGpuServerLifecycleManager spawn hook: the admission trace
    # path and the vLLM log path of the started server are under sealed-final/logs/
def test_freeze_is_refused_once_a_final_session_log_exists(tmp_path):        # Review Focus 3
    (camp / "sealed-final/logs/admission").mkdir(parents=True)
    (camp / "sealed-final/logs/admission/c-main7b-1.jsonl").write_text("")
    assert "sealed-final/logs/admission/c-main7b-1.jsonl" in cmds.v4_freeze_refusal(camp, V4_FINAL)
def test_v4_main_collect_and_an_external_server_final_collect_are_refused(): ...
def test_dev_collect_keeps_logs_under_logs(): ...
```
- [ ] **Step 2: Run, expected FAIL.**
- [ ] **Step 3: Implement** as in Interfaces.
- [ ] **Step 4: Run, expected PASS**, plus guards `tests/test_nvidia_v4_pilot_collect_e2e.py tests/test_nvidia_v4_execution_gates.py` and the runtime lifecycle tests (`pytest -k "lifecycle and vllm_log"` over `tests/`).
- [ ] **Step 5: Commit** — "feat(paper1): §6A.9 seal - v4 FINAL collect owns its server and writes its session logs under sealed-final/logs".

---

### Task 9: Top-up campaign: contract, config, release lists

Design: one campaign `nvidia-campaign-v4-dev-topup` (DEVELOPMENT, seed 113 TRAIN, see Open questions 3 and 4) whose cell table holds every cell a DR-4 §5 top-up can name, each with one seed; the cells actually run are named in a selection file (Task 10). This avoids nine campaigns, and collect already runs a subset through the same path as the rehearsal selection.

**Files:**
- Modify: `src/paper1/nvidia_contract.py:457-473` (contract mode), `:1072-1080` (`V4_CAMPAIGNS`), `:1220-1226` (`v4_table_for`), new constants after `:1055`
- Create: `configs/nvidia-campaign-v4-dev-topup.toml` (header and tables as `nvidia-campaign-v4-dev.toml:1-79`, `seeds = [113]`, the nine cells)
- Modify: `src/paper1/nvidia_release.py:411-416` (`REQUIRED_RELEASE_SOURCE_FILES`: add the top-up TOML and `configs/nvidia-campaign-v4-e3-final-sizes.json`), `:469-475` (`V4_RELEASE_CAMPAIGNS`: add the id)
- Test: create `tests/test_nvidia_v4_topup.py`; modify `tests/test_nvidia_release_v4_campaigns.py:20-23` (`len(IDS) == 6`, citing §6A.4)

**Interfaces:**
- Produces: `V4_TOPUP_CAMPAIGN_ID = "nvidia-campaign-v4-dev-topup"`, `V4_TOPUP_SEED = 113`, `MAX_TOP_UPS_PER_GATE_AND_CELL = 1`, `V4_TOPUP_GATE_BY_STAGE = {"CL-MIX1": "R2.6", "OPEN-DEV": "C_ADM"}`, `v4_topup_cell_table() -> dict[tuple[str, str], CellConfig]`: CL-MIX1 `K01, K02, K04, K08, K12, K16` (TRAIN 113; 1 000 except K16 10 000) and OPEN-DEV `RHO040, RHO075, RHO092` (TRAIN 113; 2 000), all other fields equal to the DEV cell of the same id; `V4_CAMPAIGNS[V4_TOPUP_CAMPAIGN_ID] = ((113,), ("CL-MIX1", "OPEN-DEV"))`; `v4_table_for(V4_TOPUP_CAMPAIGN_ID)` returns `v4_topup_cell_table()`.

- [ ] **Step 1: Failing tests.**
```python
def test_topup_table_is_one_train_seed_per_cell_at_the_cell_size():
    plan = expand_runs(load_campaign(CONFIGS / "nvidia-campaign-v4-dev-topup.toml"))
    assert {(r.stage, r.cell_id): r.completion_target for r in plan} == {
        ("CL-MIX1", "K01"): 1_000, ("CL-MIX1", "K02"): 1_000, ("CL-MIX1", "K04"): 1_000,
        ("CL-MIX1", "K08"): 1_000, ("CL-MIX1", "K12"): 1_000, ("CL-MIX1", "K16"): 10_000,
        ("OPEN-DEV", "RHO040"): 2_000, ("OPEN-DEV", "RHO075"): 2_000, ("OPEN-DEV", "RHO092"): 2_000}
    assert {(r.replicate_seed, r.split) for r in plan} == {(113, Split.TRAIN)}
    assert nc.MAX_TOP_UPS_PER_GATE_AND_CELL == 1
    assert load_campaign(...).resolved_contract_mode.value == "DEVELOPMENT"
@pytest.mark.parametrize("mutate", [add seed 114 to K16, set split SELECTION, add cell K16-S, change K16 target to 1_000])
def test_topup_config_refusals(mutate): ...  # "does not match the signed cell table" / "seeds do not match"
def test_topup_seed_is_unused_elsewhere():
    used = {s for cid in nc.V4_CAMPAIGNS if cid != nc.V4_TOPUP_CAMPAIGN_ID for s in nc.V4_CAMPAIGNS[cid][0]}
    assert 113 not in used | set(nc.V4_RESERVE_SEEDS) | set(cq.QUALIFICATION_SEEDS)
```
- [ ] **Step 2: Run, expected FAIL.**
- [ ] **Step 3: Implement** the constants, table, contract mode entry, TOML and release lists.
- [ ] **Step 4: Run, expected PASS**, plus `tests/test_nvidia_contract_v4_rules.py tests/test_nvidia_workload_v4.py tests/test_nvidia_config_key_guard.py tests/test_nvidia_release_v4_campaigns.py::test_the_release_campaigns_are_the_contract_s_v4_campaigns`.
- [ ] **Step 5: Commit** — "feat(paper1): DR-4 §5 top-up campaign nvidia-campaign-v4-dev-topup (seed 113, one run per gate and cell)".

---

### Task 10: Top-up campaign: command gates

**Files:**
- Modify: `src/paper1/nvidia_commands.py:5422-5450` (`v4_estimate_models`: refuse the top-up id), `:5523-5568` (`v4_final_freeze_equals_dev_refusal`: new keyword `models: Sequence[tuple[str, str]]`, default both pairs), `:7024-7033` (call it for the top-up campaign with `((DEV_SCENARIO_FREEZE_PATH_KEY, "main7b"),)`), `:7101-7117` (freeze: top-up before-FINAL refusal), collect run selection at `:7476-7546`
- Test: `tests/test_nvidia_v4_topup.py`

**Interfaces:**
- Consumes: Task 9 constants; `v4_freeze_refusal` (`:5477-5492`).
- Produces: `TOPUP_SELECTION_NAME = "manifest/topup-selection.json"` with schema `{"schema": "paper1-v4-topup-selection-v1", "cells": [{"stage", "cell_id", "gate"}]}`; `v4_topup_selection(campaign_dir: Path, ordered_runs: Sequence[RunPlan], ledger_run_ids: set[str] | None) -> tuple[str | None, list[RunPlan]]` (refusal or the selected runs); `v4_topup_before_final_refusal(campaign_dir: Path) -> str | None` (refusal if `campaign_dir.parent / "nvidia-campaign-v4-final"` has any FINAL artefact by `v4_freeze_refusal`).
- Rules: selection required for the top-up campaign (`TOPUP_SELECTION_MISSING`); each entry's `(stage, cell_id)` in `v4_topup_cell_table()` and `gate == V4_TOPUP_GATE_BY_STAGE[stage]`; no `(gate, cell)` more than `MAX_TOP_UPS_PER_GATE_AND_CELL` times; non-empty; when a ledger exists its run-id set must equal the selection (one top-up round; resume only with the same selection); estimate refused ("a top-up campaign uses the DEV calibration"); freeze 7B part must equal the DEV freeze; freeze and collect refused once FINAL artefacts exist (§6A.5: "after FINAL collection there are none").

- [ ] **Step 1: Failing tests.**
```python
def test_topup_collect_runs_only_the_selected_cells(tmp_path): ...  # selection K16 (R2.6) -> runs == [...-CL-MIX1-K16-NATURAL_EOS-seed113]
@pytest.mark.parametrize(("cells", "reason"), [
    ([], "TOPUP_SELECTION_EMPTY"),
    ([("CL-MIX1", "K16", "R2.6")] * 2, "MAX_TOP_UPS_PER_GATE_AND_CELL"),
    ([("CL-MIX1", "K16-S", "R2.6")], "TOPUP_CELL_UNKNOWN"),
    ([("OPEN-DEV", "RHO092", "R2.6")], "TOPUP_GATE_MISMATCH")])
def test_topup_selection_refusals(tmp_path, cells, reason): ...
def test_topup_resume_needs_the_same_selection(tmp_path): ...
def test_topup_is_refused_once_final_artefacts_exist(tmp_path): ...   # sealed-final/<run>/bundle.json in the sibling FINAL dir
def test_topup_estimate_is_refused_and_freeze_must_equal_the_dev_7b_freeze(tmp_path): ...
```
- [ ] **Step 2: Run, expected FAIL.**
- [ ] **Step 3: Implement** the helpers and wire them after the config is resolved in collect (`:7488-7491`, before `build_macroblock_schedule` output is used) and in freeze (`:7101-7117`).
- [ ] **Step 4: Run, expected PASS**, plus `tests/test_nvidia_v4_dev_7b_copy_check.py tests/test_nvidia_v4_freeze_estimate_e2e.py tests/test_nvidia_v4_execution_gates.py`.
- [ ] **Step 5: Commit** — "feat(paper1): top-up gates - selection file, one per gate and cell, DEV calibration only, never after FINAL".

---

### Task 11: Release descriptor sync and checks (only after the coordinator's go)

Run only when every plan that changes `src/paper1/` or `configs/` on this branch has committed, and the coordinator says so (Open question 8). This is the local descriptor re-sync done after earlier fix waves (`scripts/sync_release_hashes.py`, commit `9643df1`); it is not the release cut, the workload-asset rebuild or the image of item 12.

**Files:**
- Modify (by the script): `environment/nvidia/release.json` and the digest rows the script maintains
- Test: the release-descriptor files left out of the per-task runs

- [ ] **Step 1:** `…/.venv/bin/python -I -B scripts/sync_release_hashes.py` twice; the second run changes nothing.
- [ ] **Step 2:** Run `tests/test_nvidia_release_v2.py tests/test_nvidia_release_v4_campaigns.py` and every test that reads `RELEASE_JSON` (`grep -rl RELEASE_JSON tests`), expected PASS; then the tests of Tasks 1–10 together.
- [ ] **Step 3:** `graphify update .` from the worktree root.
- [ ] **Step 4: Commit** `environment/nvidia/release.json` and the files the script rewrote — "build(paper1): release descriptor re-sync after the main-campaign contract changes (no image)".

---

## Self-review

| Spec requirement (scope of this plan) | Task |
|---|---|
| §2/§4 E3 sizes, seeds 103/107 at 0.85/0.92, floors (B1), E3 ≤ 220 000 | 1 |
| §2 S1/S5 K01, K16 cells (per split) | 1 |
| §9 `nvidia_contract.py:1047-1049`, `:1053-1055`, `:1102`, `:1134`, `:1268-1273`, `:1299-1304`, `:1307-1325` | 1 (`:1268-1273` bound check unchanged in code, exercised with the new floors) |
| §9 configs dev/main/final (E3, K01/K16, S6 table `final.toml:74-76`; `final.toml:9` `reserve_seeds` unchanged, now used) | 1, 2 |
| §9 tests `test_nvidia_contract_v4_rules.py:35-37, :57-76, :159-160, :187-209`; `test_uniform_output_cap.py:49, :60`; `test_nvidia_release_v4_campaigns.py:40`; `test_nvidia_v4_execution_gates.py:94-95`; `test_nvidia_workload_v4.py:329-343` | 1 (release test value; green after 11) |
| §5 S6, form (i) vs (ii) compared, smaller change taken; `nvidia_evidence.py:148-151`; `nvidia_capacity_qualification.py` | 2, 3, 4 |
| §9 S6 pin `nvidia_commands.py:5409-5445` | not changed for S6: under form (i) S6 does not run through `estimate`; `v4_estimate_models` changes only for the top-up refusal (10) |
| C1, C2, C4 | 5 |
| C3, C5 (after the analysis gate exists) | 6 |
| C6, C7, C8, C10 kept | guards in 1, 5, 6, 8 (C6 `v4_final_config_refusal`; C7 `v4_freeze_refusal` + new log case; C8 copy-check tests; C10 bundle path unchanged, release exclusion `nvidia_release.py:443`) |
| C12 test pins | 5 (`:135`), 6 (`:105`); `:57` and `test_nvidia_v4_dev_7b_copy_check.py:115, :164, :170` kept as guards; `test_nvidia_remediation_audit.py:3951` unchanged (v2) |
| C13 image | out of scope (item 12) |
| §6A.9 / 6D.3: no FINAL mirror; KV under `sealed-final/<run>/`; server restart at the boundary | 7, 8 |
| §6A.9 Mac extraction with `--exclude sealed-final` | out of scope (item 18 scripts) |
| §6A.4 / DR-4 §5 top-up ids, configs, `MAX_TOP_UPS_PER_GATE_AND_CELL = 1`, only before FINAL | 9, 10 |

Gaps stated:
- The workload assets (`release-assets-v2`) are not rebuilt here; the new cells (K01-S, K16-S, E3 seeds 103/107, top-up seed 113) need the asset rebuild of the release cut (item 12). §4 B2 already says the FINAL assets "are rebuilt from the signed record".
- Copying `configs/nvidia-campaign-v4-e3-final-sizes.json` to `<FINAL campaign>/manifest/e3-final-sizes.json`, installing the `closing` stage manifest, writing `manifest/topup-selection.json`, and the 3-hourly/FINAL-safe operator lines are operator steps for item 18 scripts.
- Plan C owns the analysis-side pins of §9 and item 13; Task 6 depends on it. Plan A2 (items 5–9) must read FINAL session traces from `SEALED_FINAL_LOG_SUBDIRS` (Task 8).

## Open questions for the researcher

1. **S6 form.** §5 leaves the choice to this plan. Chosen: (i), a separate `closing-check` stage in the FINAL campaign directory, writing only under `closing/`. Recommended: accept (i).
2. **S6 pairing.** §5 says "same seeds … (1101, 1102)", but the main campaign's opening runs one replicate: `[capacity_qualification] replicates = 1` in `configs/nvidia-campaign-v4-dev.toml:68` and `-dev-3b.toml:68` (two replicates were a pilot-only rule, uniform-cap amendment B2). So only seed 1101 has a paired opening value. Recommended: keep the opening at 1 replicate; the closing check runs 1101 and 1102; report the seed-1101 paired change and the closing mean against the opening λ̂_cap. The alternative (2 opening replicates in DEV) costs about 0.9 h of pod time and changes DEV configs that §9 does not pin.
3. **Top-up seed.** No signed record names it. Recommended: 113. It is unused by every v4 campaign, the reserve seeds and the qualification seeds. The G5 extra OPEN-DEV seeds (6D.12 item 4, written before DEV) must then avoid 113.
4. **Top-up mechanism.** Recommended: one campaign with a selection file (Tasks 9–10). Alternative: nine single-cell campaigns, which need no selection logic but add nine configs, nine release entries and nine asset builds.
5. **SELECTION cell ids `K01-S`, `K16-S`.** A cell has one target, and the pilot set the precedent with `RHO092-S` (`nvidia_contract.py:1160`, `:1200`). Recommended: accept. Plan C and the diagnostics then see the SELECTION runs of K01 and K16 under these ids.
6. **§9 pin `-main.toml :224, :276`.** At `63302b6` these lines are the CL-MIX1-3B `K01` and `K16` cells, which §2 does not change ("Everything else stays as signed"). Recommended: leave them unchanged and read the pin as a line-number slip.
7. **C12 `tests/test_nvidia_remediation_audit.py:3951`.** This is the v2 three-phase test. The plan removes the model-freeze dependence for v4 only, so v2/v3 FINAL keep it and the test stays unchanged. Recommended: accept (historical campaigns stay as frozen).
8. **Descriptor re-sync (Task 11).** Recommended: run it once, after all plans on the branch have committed, as earlier fix waves did. Until then the release-descriptor tests are knowingly stale and are left out of the per-task runs.
