# Task 12: Paper A slice into release assets v2, campaign v3, bundle v14 — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Serve the frozen real-prompt Paper A slice (p1a-v1) in the NVIDIA campaign through a new asset set (release-assets-v2), new campaign configs (schema 1.2.0, v3) and bundle v14, without touching the v1/v2 artefacts or any pre-registered threshold.

**Architecture:** Every v3 path is schema-selected (`campaign.schema_version == "1.2.0"`): new `_*_v2` functions in `nvidia_workload.py` read the slice JSON files shipped in `release-assets-v2/slice/`, build the prompt bank v2 and the attempt inventories; the v1/v2 code paths stay byte-identical (their SHA locks are the regression test). Contract, CAP-CAL and release gain v3 branches with defaults that leave v2 output unchanged. R0–R2 of the tokenizer gate become a `paper1ctl recount-slice` subcommand run by `build-release.sh` inside the built image.

**Tech Stack:** Python 3.12, dataclasses, tomllib, transformers (retained tokenizer only), pytest; no new dependencies.

**Spec:** `docs/plans/2026-11-11-paper1-task12-release-assets-v2-spec.md` (v1.1, §7 binding). Also: `docs/decisions/2026-11-11-paper1-tokenizer-gate-before-slice.md` (R0–R7), `docs/decisions/2026-11-10-paper1-real-prompt-workload-amendment.md` (items 3, 5, 6), `docs/decisions/2026-11-11-paper1-workload-delegated-decisions.md`.

## Global Constraints

- Branch `feature/paper1-workload-pool`; worktree `.worktrees/paper1-workload-pool`; tests with `/Users/quangtuan/Workspace/University/PhD/research/paper1-stochastic-service-queueing/.venv/bin/pytest` (Python 3.12), `PYTHONPATH=src`, `PYTHONDONTWRITEBYTECODE=1`, `-p no:cacheprovider --basetemp=/private/tmp/p1-pytest-$(date +%s)`; check pytest's exit code, never pipe it through `tail` alone.
- Never modify `configs/nvidia-campaign-v2-*.toml`, `configs/nvidia-campaign-v1.toml`, `outputs/releases/*`, `environment/nvidia/release-assets-v1/`, raw data. v1/v2 SHA locks (`_SPECIFIED_CONFIG_SHA256`, `_SPECIFIED_CELL_MATRIX_SHA256`, asset `campaign_sha256`, release `build_code_sha256` tests) must keep passing without any expected-value change (guardrail 6).
- New schema version is exactly `"1.2.0"`; campaign ids `nvidia-campaign-v3-pilot|dev|main|final`; asset dir `environment/nvidia/release-assets-v2/`; bundle out dir `outputs/releases/<date>-transfer-bundle-v14/`.
- Prompt bank v2 fields (spec §1, §7.3): `prompt_id` = pool `unit_id`; `input_tokens` = sealed `l_tokens`; `l_bin`, `family`, `split`, `prompt_source ∈ {"p1a-v1", "exact-fit"}`; exact-fit rows carry `target_l`, `source_unit_ids`. No vault id, no vault text anywhere.
- MIX marks `((64,32),(256,128),(1024,256),(4096,512))`; L_BINS as in `analysis/workload/slice_p1a.py`; MIN_PROMPTS 64; family mix in isolated cells = equal weights over non-EMPTY families (spec §5.1); MIX2 cells blocked until `mix2-weights.json` exists.
- Commit messages in English with the trailer `Co-Authored-By: Claude Fable 5.1 <noreply@anthropic.com>`; one commit per task; no push to main.
- `src/paper1` never imports `analysis.workload`; slice files are read by schema name.

## Review Focus

1. A slice cell with fewer prompts than a run's attempt budget (NATURAL_EOS, 2,000 attempts, 64-prompt cell): prompts must cycle in seeded-prefix order, never pad, never pull from another split (Task 5 test `test_natural_eos_cycles_prefix_order_without_crossing_splits`).
2. An exact-fit candidate dropped by R3 on the image (serving count ≠ target): the next reserve entry of the same split replaces it and the replacement is logged; exhausting the reserve fails the build (Task 5 `test_fixed_length_reserve_replacement_and_exhaustion`).
3. A v2 (1.1.0) config parsed after this change must serialise to the same bytes as before (Task 1 `test_v2_config_bytes_unchanged_by_new_fields`).
4. A MIX2 cell in a config whose asset dir has no `mix2-weights.json`: `build_assets` refuses before writing anything (Task 5 `test_mix2_cell_refused_without_weights`).
5. A prompt bank row whose `l_tokens` falls outside the bin of a cell that selected it (corrupted or recounted input): `verify_assets` fails with the row id (Task 6 `test_verify_assets_rejects_prompt_outside_its_bin`).

---

### Task 1: Contract schema 1.2.0 (parsing only, v2 bytes unchanged)

**Files:**
- Modify: `src/paper1/nvidia_contract.py` (`_ROOT_OPTIONAL_FIELDS`, `_CELL_OPTIONAL_FIELDS`, `CellConfig`, `CampaignConfig`, `RunPlan`, `_parse_cell`, `_parse_config`, `_CONTRACT_MODE_BY_CAMPAIGN`, `to_json_bytes`, `_canonical_cells_bytes`, `_validate_typed_immutable_config`)
- Test: `tests/test_nvidia_contract_v3.py` (new)

**Interfaces:**
- Produces: `CampaignConfig.workload: WorkloadRef | None` with `WorkloadRef(assets: str, prompt_bank: str, slice_dir: str)` (frozen dataclass); `CellConfig.family_mix: str | None` (allowed `"ALL_NON_EMPTY"`), `CellConfig.diagnostic: bool = False`, `CellConfig.weights_required: str | None` (parser sets `"mix2-weights.json"` when `workload_id == "MIX2"`); `RunPlan` copies the three cell fields; `_CONTRACT_MODE_BY_CAMPAIGN` gains `("1.2.0", "nvidia-campaign-v3-pilot") → PILOT_ONLY`, `-dev → DEVELOPMENT`, `-final → FINAL`, `-main → FULL_STUDY`.
- Invariant: for `schema_version < "1.2.0"` the new fields are absent from `to_json_bytes()` and `_canonical_cells_bytes()`.

- [ ] **Step 1: Write the failing tests** in `tests/test_nvidia_contract_v3.py`:

```python
def test_v2_config_bytes_unchanged_by_new_fields():
    cfg = load_campaign_config(ROOT / "configs/nvidia-campaign-v2-main.toml")
    assert hashlib.sha256(cfg.to_json_bytes()).hexdigest() == _SPECIFIED_CONFIG_SHA256_V2_MAIN  # copy the value the existing v2 test pins
    assert cfg.workload is None and all(c.family_mix is None and c.diagnostic is False and c.weights_required is None for c in cfg.cells)

def test_v3_fields_parse_and_default():
    cfg = load_campaign_config(_minimal_v3_toml(tmp_path, cells=[_cell("E1","P02",input_tokens=64,output_max_tokens=32,family_mix="ALL_NON_EMPTY"), _open_cell("OPEN-DEV","MIX2-RHO075",workload_id="MIX2",rho=0.75), _cell("PILOT","DIAG16",...,diagnostic=True)]))
    assert cfg.schema_version == "1.2.0" and cfg.resolved_contract_mode is ContractMode.PILOT_ONLY
    assert cfg.workload == WorkloadRef(assets="release-assets-v2", prompt_bank="workloads/prompt-bank-v2.jsonl", slice_dir="slice")
    mix2 = next(c for c in cfg.cells if c.workload_id == "MIX2"); assert mix2.weights_required == "mix2-weights.json"
    assert json.loads(cfg.to_json_bytes())["cells"][0]["family_mix"] == "ALL_NON_EMPTY"

def test_v3_rejects_unknown_family_mix_and_v2_rejects_new_fields():
    with pytest.raises(ValueError, match="family_mix"): load_campaign_config(_minimal_v3_toml(..., family_mix="RANDOM"))
    with pytest.raises(ValueError, match="unknown"): load_campaign_config(_mutated_campaign(tmp_path, "nvidia-campaign-v2-main.toml", "[[cells]]", "[[cells]]\nfamily_mix = \"ALL_NON_EMPTY\""))
```

`_minimal_v3_toml` is a test helper that copies `configs/nvidia-campaign-v2-pilot.toml`, sets `schema_version = "1.2.0"`, `campaign_id`, adds `[workload]` and replaces the cell list; `_cell`/`_open_cell` return TOML fragments.

- [ ] **Step 2: Run** `pytest tests/test_nvidia_contract_v3.py -v` → FAIL (`WorkloadRef` not defined / unknown field).
- [ ] **Step 3: Implement** the fields, parser branches and mode entries listed under Interfaces; in `to_json_bytes`/`_canonical_cells_bytes` pop `workload`, `family_mix`, `diagnostic`, `weights_required` when `schema_version != "1.2.0"`; `_validate_typed_immutable_config` type-checks the new fields; `_parse_cell(..., schema_version)` passes `allow_subset=(schema_version in ("1.1.0","1.2.0"))`.
- [ ] **Step 4: Run** `pytest tests/test_nvidia_contract_v3.py tests/test_nvidia_contract.py tests/test_nvidia_remediation_audit.py -q` → all pass, no expected value changed.
- [ ] **Step 5: Commit** `feat(paper1): campaign contract schema 1.2.0 fields (v3) with v2 bytes unchanged`.

### Task 2: v3 validation rules and the four v3 configs

**Files:**
- Modify: `src/paper1/nvidia_contract.py` (`_validate_campaign`, `derive_phase_campaign_config`, `render_phase_campaign_toml`, new `build_amended_v3_*_campaign_toml` or a `schema` parameter)
- Create: `configs/nvidia-campaign-v3-main.toml`, `-dev.toml`, `-final.toml`, `-pilot.toml`
- Test: `tests/test_nvidia_contract_v3.py` (extend)

**Interfaces:**
- Consumes: Task 1 fields.
- Produces: configs whose `[workload]` points at `release-assets-v2`; cells = v2 cells + `MIX2-RHO075`, `MIX2-RHO092` in OPEN-DEV (5 DEV seeds, ORDINARY) and E3 (3 FINAL seeds; RHO092 `sampling_class = "TAIL"`), E1 NATURAL_EOS cells `family_mix = "ALL_NON_EMPTY"`; pilot: v2 pilot cells + `DIAG16` (stage `PILOT`, `client_concurrency = 16`, `input_tokens 256`, `output_max_tokens 128`, NATURAL_EOS, CLOSED_LOOP, seed 11 TRAIN only, `diagnostic = true`). Validator rules: open-loop `workload_id ∈ {"MIX1","MIX2"}`; DEV "ρ ≥ 0.75 → TAIL SELECTION" only for `workload_id == "MIX1"`; pilot seed-split lock skipped for `diagnostic` cells; diagnostic runs excluded from the pilot totals (30 runs / 6,300 / 6,930 stay for the non-diagnostic cells, plus 1 diagnostic run of 200 completions); DEV/FINAL/FULL totals become 135+10 / 51+6 / 186+16 runs.

- [ ] **Step 1: Write the failing tests**: `test_v3_pilot_totals_and_diag16`, `test_v3_dev_mix2_cells_ordinary_and_counts` (asserts run counts and that MIX2 DEV cells have no TAIL), `test_v3_final_mix2_tail_only_rho092`, `test_v3_main_run_count_202`, `test_open_loop_workload_id_mix1_or_mix2_only`.
- [ ] **Step 2: Run** → FAIL (config files absent / validator rejects MIX2).
- [ ] **Step 3: Implement** the validator branches (keyed on `schema_version == "1.2.0"`) and write the four TOML files (copy the v2 files, edit as under Interfaces; keep `[hardware]`, `[serving]`, `[generation]`, `[limits]`, `[sampling]` identical).
- [ ] **Step 4: Run** the contract tests and `tests/test_nvidia_remediation_audit.py` → pass.
- [ ] **Step 5: Commit** `feat(paper1): campaign v3 configs and validation (MIX2 cells, pilot v3 DIAG16)`.

### Task 3: FIXED_LENGTH candidate lists with reserve (exact-fit schema v2)

**Files:**
- Modify: `analysis/workload/exact_fit.py` (add `write_fixed_length_v2`, keep v1 untouched)
- Test: `tests/analysis/workload/test_exact_fit.py` (extend)

**Interfaces:**
- Produces: `write_fixed_length_v2(candidates: Mapping[tuple[int, str], Sequence[FixedLengthEntry]], out_path, *, needed: Mapping[tuple[int, str], int], extra=None) -> str` writing schema `"p1a-fixed-length-v2"`: `{"targets": {"<L>": {"<split>": {"needed": n, "reserve": r, "entries": [FixedLengthEntry...]}}}}` with `r = max(5, ceil(0.10 * n))`, `len(entries) >= n + r` else `ValueError`; every entry `source_unit_ids ⊆` the split's ids (caller passes `split_of_unit`); statuses other than `EXACT_FIT` are listed under `"failures"` and never counted.
- Reader contract (used by Task 4): rows in the stored order are the seeded candidate order.

- [ ] **Step 1: Write the failing tests** `test_fixed_length_v2_reserve_rule` (n=64 → r=7; n=3 → r=5), `test_fixed_length_v2_requires_enough_entries`, `test_fixed_length_v2_sources_within_split`, `test_fixed_length_v2_write_once`.
- [ ] **Step 2: Run** → FAIL.
- [ ] **Step 3: Implement** `write_fixed_length_v2` reusing `fit_entry`/`write_once`/`_canonical`.
- [ ] **Step 4: Run** `tests/analysis/workload` → pass (count).
- [ ] **Step 5: Commit** `feat(paper1): exact-fit schema v2 with per-split reserve (tokenizer gate R3)`.

### Task 4: Slice readers and prompt bank v2 builder in nvidia_workload

**Files:**
- Modify: `src/paper1/nvidia_workload.py` (new section "v3 slice assets"), `PromptSpecRecord` (+ `l_bin: int | None = None`, `family: str | None = None`, `prompt_source: str | None = None`)
- Test: `tests/test_nvidia_workload_v2.py` (new; helper `make_slice_dir(tmp_path, cells=..., tokenizer=FixtureTokenizer())` writes `slice-manifest.json` (`p1a-slice-v1`), `coverage-report.json`, `fixed-length.json` (`p1a-fixed-length-v2`), `mix1-weights.json` (`p1a-mix1-weights-v1`), `pool-texts.jsonl` (`unit_id`, `text`, `l_tokens`, `family`)).

**Interfaces:**
- Produces: `SliceAssets(manifest: dict, coverage: dict, fixed_length: dict, mix1_weights: dict, texts: dict[str, dict])`, `load_slice_assets(slice_dir: Path) -> SliceAssets` (schema checks, bindings present, every cell id has a text row, no id outside `slice_of_unit` keys, refuses `VAULT` anywhere); `build_prompt_bank_v2(assets: SliceAssets) -> list[dict]` with the row fields of Global Constraints, sorted by `prompt_id`; `prompt_bank_v2_sha256(rows) -> str`.
- `mix1-weights.json` schema (frozen by the MIX1 record; written by Task 9 tooling later): `{"schema_version": "p1a-mix1-weights-v1", "marks": {"64|32": {"F1": w, ...}, ...}, "family_shares_pool": {...}, "bindings": {...}}`, weights per mark sum to 1 over non-EMPTY families.

- [ ] **Step 1: Write the failing tests** `test_load_slice_assets_roundtrip`, `test_load_slice_assets_rejects_vault_or_unknown_id`, `test_build_prompt_bank_v2_rows_and_sha` (one row per slice prompt + exact-fit entry; `input_tokens == l_tokens`; FINAL rows present with text).
- [ ] **Step 2: Run** → FAIL.
- [ ] **Step 3: Implement** the dataclass, loader and builder (pure functions, no tokenizer).
- [ ] **Step 4: Run** `tests/test_nvidia_workload_v2.py tests/test_nvidia_workload.py tests/test_cap_cal_construct_validity.py tests/test_nvidia_runtime.py -q` → pass (PromptSpecRecord defaults keep callers working).
- [ ] **Step 5: Commit** `feat(paper1): slice asset readers and prompt bank v2 builder`.

### Task 5: v3 prompt assignment (`_prompt_rows_v2`, `_iter_attempt_rows_v2`) in build_assets

**Files:**
- Modify: `src/paper1/nvidia_workload.py` (`build_assets`, `_write_attempts`, new `_prompt_rows_v2`, `_iter_attempt_rows_v2`, `_select_natural_eos_v2`, `_select_fixed_length_v2`, `_select_mix_v2`, `AssetBuildConfig` + `slice_dir: Path | None = None`)
- Test: `tests/test_nvidia_workload_v2.py` (extend)

**Interfaces:**
- Consumes: Task 4 `SliceAssets`, Task 1 cell fields.
- Produces: for `schema_version == "1.2.0"`, `build_assets` writes `workloads/prompt-bank-v2.jsonl`, copies the slice files to `workloads/slice/`, and the four inventories with rows `{phase, run_id, attempt_index, request_id, split, input_tokens, l_bin, family, output_tokens_max, prompt_id, prompt_source, arrival_mode, schedule_mapping, ...open-loop fields}`. Selection rules: NATURAL_EOS isolated cell → families = non-EMPTY families of the cell's bin, equal weights, attempt i takes family `families[i % k]` (seeded shuffle of the family cycle with `_seed(run_id, phase, "family-cycle")`) and that family's next prompt in seeded-prefix order (cycling when exhausted, never crossing splits); FIXED_LENGTH → next `EXACT_FIT` entry of `(target, split)` in stored order, cycling; MIX1 → mark by uniform draw (`_seed(run_id, phase, "mix-marks")`), family by the mark's weights (`_seed(run_id, phase, "mix-family")`), prompt as above; MIX2 → requires `mix2-weights.json` (same schema as MIX1) else `ValueError` before any write; WARMUP phase → the slice WARMUP split. `_PROMPT_BANK_POLICY_V2 = {"version": "nvidia-prompt-bank-v3-p1a", "selection": "seeded_prefix_per_family_bin_split", "family_mix_isolated": "ALL_NON_EMPTY_EQUAL"}`.

- [ ] **Step 1: Write the failing tests**: `test_build_assets_v3_writes_bank_and_inventories`, `test_natural_eos_cycles_prefix_order_without_crossing_splits`, `test_fixed_length_reserve_replacement_and_exhaustion` (replacement path via an injected `drop` set; exhaustion raises), `test_mix1_uses_frozen_weights_per_mark`, `test_mix2_cell_refused_without_weights`, `test_v1_assets_byte_identical` (rebuild v1 fixture; manifest sha equals the pinned `ae468d4d…`).
- [ ] **Step 2: Run** → FAIL.
- [ ] **Step 3: Implement** the v2 functions; `build_assets` dispatches on schema; v1 code untouched.
- [ ] **Step 4: Run** `tests/test_nvidia_workload_v2.py tests/test_nvidia_workload.py tests/test_nvidia_init_workload_boundary.py -q` → pass.
- [ ] **Step 5: Commit** `feat(paper1): v3 prompt assignment from the Paper A slice in build_assets`.

### Task 6: verify_assets v2, manifest v2 fields, bundle loader

**Files:**
- Modify: `src/paper1/nvidia_workload.py` (`verify_assets`, `_validate_prompt_rows_v2`, `_verify_prompt_token_counts` (v2 branch), `_MANIFEST_FIELDS_V2`, `load_workload_bundles_from_dir`)
- Test: `tests/test_nvidia_workload_v2.py` (extend)

**Interfaces:**
- Produces: manifest `schema_version "2.1.0"` with the v1 fields plus `slice_bindings`, `prompt_bank_v2_sha256`, `mix1_weights_sha256`, `mix2_weights_sha256 | null`, `tokenizer_equivalent`, `empty_cells`, `prompt_bank_policy = _PROMPT_BANK_POLICY_V2`; `verify_assets` v2 checks: field set, bank sha, every bank row's `l_tokens` inside its `l_bin` (and exact-fit rows count exactly, with both retained tokenizers), inventories replay, no FINAL prompt id in TRAIN/SELECTION runs and vice-versa, no vault id; `load_workload_bundles_from_dir` reads `prompt-bank-v2.jsonl` when present and fills `PromptSpecRecord.l_bin/family/prompt_source`.

- [ ] **Step 1: Write the failing tests** `test_verify_assets_v2_passes_on_fresh_build`, `test_verify_assets_rejects_prompt_outside_its_bin`, `test_verify_assets_rejects_split_leak`, `test_load_bundles_v2_fills_new_fields`.
- [ ] **Step 2: Run** → FAIL.
- [ ] **Step 3: Implement**; keep `_MANIFEST_FIELDS` (v1) untouched.
- [ ] **Step 4: Run** the workload tests + `tests/test_nvidia_runtime.py -q` → pass.
- [ ] **Step 5: Commit** `feat(paper1): verify_assets and bundle loader for prompt bank v2`.

### Task 7: CAP-CAL on bins and MIX1 family weights

**Files:**
- Modify: `src/paper1/nvidia_calibration.py` (`_normalise_cap_cal_prompt`, `_validate_mix1_pool_composition`, `_cap_cal_pool_fingerprint`, `select_cap_cal_prompt_pool` signature `+ mix1_weights: Mapping | None = None`), `src/paper1/nvidia_commands.py` (pass `mix1_weights` loaded from the asset dir when present)
- Test: `tests/test_cap_cal_construct_validity.py` (extend)

**Interfaces:**
- Produces: for prompts carrying `l_bin`, the mark is `(l_bin, output_tokens_max)`; with `mix1_weights`, per-mark family proportions must be within the same 4σ band rule used for marks; fingerprint `distribution_rule = "UNIFORM_4_MARK_MIX1_FAMILY_WEIGHTED"` and `mix1_weights_sha256`; v2 pools (no `l_bin`) behave exactly as today.

- [ ] **Step 1: Write the failing tests** `test_cap_cal_accepts_real_pool_by_bin`, `test_cap_cal_family_weights_checked`, `test_cap_cal_v2_pool_unchanged`.
- [ ] **Step 2: Run** → FAIL.  **Step 3: Implement.**  **Step 4: Run** `tests/test_cap_cal_construct_validity.py tests/test_nvidia_calibration.py tests/test_calibration_boundary_regressions.py -q` → pass.  **Step 5: Commit** `feat(paper1): CAP-CAL mark check by L-bin with MIX1 family weights`.

### Task 8: Release descriptor v2 block, init_campaign v3 path, recount-slice (R0–R2)

**Files:**
- Modify: `src/paper1/nvidia_release.py` (`stage_docker_build_context`, `build_release_descriptor_payload` + `workload_assets_v2`, `verify_release_descriptor`, `REQUIRED_RELEASE_SOURCE_FILES` + v3 tomls), `src/paper1/nvidia_commands.py` (`_verify_release_digests`, `_load_verified_asset_manifest` accepting 2.1.0, new subcommand `recount-slice`), `environment/nvidia/prepare-operator-inputs.py` (`init_campaign` builds v3 from `release-assets-v2/slice`), `environment/nvidia/build-release.sh` (R0–R2 step), `environment/nvidia/release.json` (via `scripts/sync_release_hashes.py`), `environment/nvidia/session.env`
- Create: `environment/nvidia/release-assets-v2/manifest.json` (placeholder schema with `status: "AWAITING_SLICE"` until Task 9 outputs exist) 
- Test: `tests/test_nvidia_release_v2.py` (new), `tests/test_nvidia_init_workload_boundary.py` (extend)

**Interfaces:**
- Produces: `paper1ctl recount-slice --assets <dir> --out <recount-manifest.json>`: R1 probe (empty content 29, pinned sentence 39, template SHA `cd8e9439…`), R2 recount of every bank row with the image's tokenizer, histogram of `serving − l_tokens`, per-cell leave counts, exact-match rate; exit 2 when R4 (a) or (b) fails; write-once manifest bound to the slice-manifest SHA. `build-release.sh` runs it via `docker run` after the build and records its SHA in the receipt (`write_build_delivery_receipt` + `recount_manifest_sha256`).

- [ ] **Step 1: Write the failing tests** `test_descriptor_has_workload_assets_v2_block`, `test_verify_release_descriptor_checks_v2_block`, `test_init_campaign_v3_builds_from_slice` (tmp bundle with a synthetic slice), `test_recount_slice_probe_and_thresholds` (FixtureTokenizer: pass; a tokenizer off by one: exit 2).
- [ ] **Step 2: Run** → FAIL.  **Step 3: Implement.**  **Step 4: Run** `tests/test_nvidia_release.py tests/test_nvidia_release_integration.py tests/test_nvidia_release_v2.py tests/test_nvidia_init_workload_boundary.py tests/test_cli.py -q` → pass; `scripts/sync_release_hashes.py` run and its diff committed.  **Step 5: Commit** `feat(paper1): release assets v2 block, init_campaign v3, recount-slice (tokenizer gate R0-R2)`.

### Task 9: Operator docs, checklist v3, bundle v14 dry-run

**Files:**
- Modify: `environment/nvidia/OPERATOR_HANDOFF.md`, `docs/plans/2026-11-02-pilot-launch-checklist.md` (new §0 for v14/pilot v3: recount gate before pod, MIX2 gate, O07 additions), `docs/plans/2026-11-10-paper1-workload-dataset-plan.md` (tick Task 12/12c boxes, deviations log line)
- Test: none new; verification by commands.

- [ ] **Step 1:** Update the docs (one paragraph each: where v2 assets live, the recount gate, MIX2 block, DIAG16 is diagnostic).
- [ ] **Step 2: Run** the full suite: `PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src .venv/bin/pytest -q tests` (exit code 0; report counts).
- [ ] **Step 3: Run** `paper1ctl release-check` on a dry-run bundle built into `outputs/releases/<date>-transfer-bundle-v14-dryrun/` (no slice yet → manifest `AWAITING_SLICE`; the check must say so and exit non-zero on purpose) — document the output.
- [ ] **Step 4: Commit** `docs(paper1): operator handoff and pilot checklist for assets v2 / campaign v3`.

---

Order: 1 → 2 → 3 → 4 → 5 → 6 → 7 → 8 → 9. Tasks 3 and 7 can run in parallel with 4–6 (different files). Bundle v14 proper is built only after plan Tasks 9–11 produce the real slice (this plan ships the machinery and a placeholder manifest).
