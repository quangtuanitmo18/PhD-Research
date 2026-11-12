# Slice tooling (plan Tasks 9–10 runners and the slice package) — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Produce, from the sealed pool plus a labels file, the six-file slice directory that `paper1ctl build-assets-v3` consumes (`slice-manifest.json`, `coverage-report.json`, `fixed-length.json` v2, `mix1-weights.json`, `pool-texts.jsonl`, `P1A.json`), with every artefact write-once, bound by SHA-256, and verified by `paper1.nvidia_workload.load_slice_assets` before it is handed over.

**Architecture:** Three small modules in `analysis/workload/` (never imported by `src/paper1`; they may import `paper1` and `analysis.workload`): `mix1_weights.py` (family shares from labels, weights per mark via `slice_p1a.mix1_weights`), `fixed_length_run.py` (seeded exact-fit candidates per (L, split) with reserve, via `exact_fit.fit_entry` + `write_fixed_length_v2`), `slice_pack.py` (the Task 9 driver: labels → `draw_slice`/`write_slice` → weights → fixed length → `pool-texts.jsonl` + `P1A.json` copy → `load_slice_assets` check; CLI with dirty-tree refusal and code_state). Real data is only touched by the CLI, never by tests.

**Tech Stack:** Python 3.12, pyarrow (26.0.1 in `.venv-workload` for real runs; tests run in `.venv`), existing helpers `write_once`, `_canonical`, `code_state`, `sha256_file`.

**Spec:** `docs/plans/2026-11-11-paper1-task12-release-assets-v2-spec.md` §1 and §7 (slice-dir contract), `docs/plans/2026-11-10-paper1-workload-dataset-plan.md` Tasks 9–10, decision records `2026-11-11-paper1-4096-mark-and-mix1-base.md` (D3: shares over the five kept partitions, OTHER excluded), `2026-11-11-paper1-tokenizer-gate-before-slice.md` (R3 reserve ≥ 10 %, min 5), `2026-11-11-paper1-workload-delegated-decisions.md` §4 (effective-n trigger 0.25 before the first real `write_slice`).

## Global Constraints

- Tests: `PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src /Users/quangtuan/Workspace/University/PhD/research/paper1-stochastic-service-queueing/.venv/bin/pytest -q -p no:cacheprovider --basetemp=/private/tmp/p1-<task>-$(date +%s) tests/analysis/workload` (exit code checked; basetemp deleted after each run; one pytest at a time). `ruff check analysis/workload tests/analysis/workload`, `git diff --check`.
- No real-data run in any test; the CLI refuses a dirty `analysis/workload` tree unless `--allow-dirty` (smoke only) and records `code_state`.
- Vault partitions: `mix1_weights` reads vault LABELS only as counts (vault rule 5); nothing else touches vault ids; `pool-texts.jsonl` holds only slice (P1A) prompts; error messages never carry vault ids (reuse `labeller.check_partition` patterns).
- Schemas (exact strings): `p1a-mix1-weights-v1` with keys `schema_version`, `marks` (`"L|M"` → family → weight, over non-EMPTY families, sum 1 ± 1e-9), `family_shares_pool`, `family_counts_pool`, `partitions`, `bindings` (`labels_sha256`, `slice_manifest_sha256`), `code_state`; `p1a-fixed-length-v2` as written by `write_fixed_length_v2`; `pool-texts.jsonl` rows `{"unit_id","text","l_tokens","family"}` for every cell prompt of the slice manifest (all four splits incl. FINAL — serving only), sorted by unit_id, canonical JSON per line.
- FIXED_LENGTH targets = all seven bins {32, 64, 128, 256, 1024, 2048, 4096}; `needed` = 64 per (L, split) for TRAIN/SELECTION/FINAL, 8 for WARMUP; reserve = max(5, ceil(0.10 × needed)); seed `paper1-p1a-fixed-v1`; sources of an entry are consecutive prompts of that split in the seeded order `sha256(seed NUL unit_id)`, windows disjoint between entries; every source id ∈ that split (prompt-keyed split map derived from `split_of_unit` through the partition-unit map).
- Commit messages end with `Co-Authored-By: Claude Fable 5.1 <noreply@anthropic.com>`; branch `feature/paper1-slice-tooling` (from main 21dac60).

## Review Focus

1. A labels file that covers P1A only (vaults not yet labelled): `family_shares_from_labels` must refuse unless `partitions=("P1A","OPEN")` is passed explicitly, and the manifest must record which partitions were used (Task 1 test `test_shares_refuse_missing_partitions`).
2. A (L, split) where exact fits are impossible (e.g. L = 32 with 29 template tokens and 3-token sources): the runner records failures and raises a clear error listing the short blocks before writing anything (Task 2 `test_runner_reports_infeasible_blocks`).
3. A pool-texts row for a FINAL prompt must be present (serving) but the driver must never print FINAL text or ids beyond counts (Task 3 `test_pack_final_rows_present_but_not_printed`).
4. Re-running the driver on the same output directory must fail on the first write-once file and leave earlier files untouched (Task 3 `test_pack_is_write_once`).
5. The packed directory must load through `load_slice_assets` — any schema drift between our writers and the `src/paper1` reader is caught here (Task 3 `test_pack_roundtrip_through_load_slice_assets`).

---

### Task 1: MIX1 weights from labels (`analysis/workload/mix1_weights.py`)

**Files:** Create `analysis/workload/mix1_weights.py`; Test `tests/analysis/workload/test_mix1_weights.py`.

**Interfaces:** `family_shares_from_labels(labels: Mapping[str, str], unit_partition: Mapping[str, str], *, partitions: Sequence[str]) -> tuple[dict[str, float], dict[str, int]]` (shares over F1–F5 and counts; OTHER excluded from shares, counted separately under `"OTHER"` in counts; every requested partition must have ≥ 1 label else ValueError; vault partitions contribute counts only — no ids returned); `write_mix1_weights(shares, counts, *, empty: Iterable[tuple[str, int]], partitions, bindings: Mapping[str, str], code_state: Mapping, out_path: Path) -> str` (uses `slice_p1a.mix1_weights(shares, empty)`; keys `"{L}|{M}"` for `MIX_MARKS`; write-once canonical; returns sha256); `read_mix1_weights(path) -> dict` validating the schema and the sums.

- [ ] Step 1: failing tests: `test_shares_exclude_other_and_count_it`, `test_shares_refuse_missing_partitions`, `test_write_mix1_weights_marks_sum_to_one_over_non_empty`, `test_write_mix1_weights_write_once_and_bindings`, `test_vault_counts_only_no_ids_in_errors`.
- [ ] Step 2: run → FAIL (module missing). Step 3: implement. Step 4: run `tests/analysis/workload` → pass. Step 5: commit `feat(paper1): MIX1 weights file from labels (p1a-mix1-weights-v1)`.

### Task 2: Exact-fit candidate runner (`analysis/workload/fixed_length_run.py`)

**Files:** Create `analysis/workload/fixed_length_run.py`; Test `tests/analysis/workload/test_fixed_length_run.py`.

**Interfaces:** `FIXED_SEED = "paper1-p1a-fixed-v1"`, `NEEDED = {"TRAIN": 64, "SELECTION": 64, "FINAL": 64, "WARMUP": 8}`, `TARGETS = (32, 64, 128, 256, 1024, 2048, 4096)`; `seeded_sources(split_prompts: Mapping[str, Sequence[str]], seed) -> dict[str, list[str]]`; `build_candidates(targets, split_texts: Mapping[str, Sequence[tuple[str, str]]] (split → ordered (unit_id, text)), count_tokens, *, needed=NEEDED, window: int = 4, max_candidates: int = 20_000) -> tuple[dict[tuple[int, str], list[FixedLengthEntry]], dict[tuple[int, str], list[FixedLengthEntry]]]` (per (L, split): walk the seeded source list in disjoint windows of `window` prompts, call `fit_entry(L, window_sources, count_tokens, max_candidates)`, collect EXACT_FIT entries until `needed + reserve` or sources exhausted; the second mapping holds non-EXACT_FIT entries); `run_fixed_length(slice_manifest_path, pool_path, clusters_path, out_path, *, count_tokens, extra) -> str` (derives the prompt-keyed split map from `split_of_unit` × partition units, loads texts of P1A prompts only via `hand_sample.load_texts`, builds candidates, raises before writing if any (L, split) is short, writes with `write_fixed_length_v2` and returns sha).

- [ ] Step 1: failing tests (fake counters as in `test_exact_fit.py`): `test_seeded_order_is_sha256_of_seed_and_id`, `test_windows_are_disjoint_and_sources_within_split`, `test_collects_needed_plus_reserve_and_stops`, `test_runner_reports_infeasible_blocks`, `test_runner_write_once_and_schema_v2`.
- [ ] Steps 2–5 as Task 1; commit `feat(paper1): seeded exact-fit candidate runner (fixed-length v2 with reserve)`.

### Task 3: Slice packager and Task 9 driver (`analysis/workload/slice_pack.py`)

**Files:** Create `analysis/workload/slice_pack.py`; Test `tests/analysis/workload/test_slice_pack.py`.

**Interfaces:** `write_pool_texts(cell_ids: Iterable[str], pool_path, labels, out_path) -> str` (rows for exactly the cell ids, sorted, canonical JSONL, write-once); `pack_slice(out_dir, *, slice_manifest, coverage_report, fixed_length, mix1_weights, p1a_manifest_path, pool_path, labels) -> dict[str, str]` (copies/writes the six files, then `paper1.nvidia_workload.load_slice_assets(out_dir)` must succeed, else the directory is removed and the error re-raised); CLI `python -m analysis.workload.slice_pack run --labels <labels-slice.json> --pool <parquet> --partitions-dir <dir> --clusters <parquet> --out-dir <slices/p1a-v1> --repo-root . [--allow-dirty] [--count-tokens-snapshot <dir>]` performing: `read_labels` → `draw_slice` (p1a ids from `load_partition_ids`) → effective-n trigger check (abort with the list of cells over 0.25 unless `--trigger-record <path>` names a signed Category B record) → `write_slice` (bindings: p1a_sha256, pool_manifest_sha256, labels_sha256, clusters_sha256) → `family_shares_from_labels` + `write_mix1_weights` → `run_fixed_length` (Qwen counter from the snapshot via `pool_build.qwen_count_tokens`) → `write_pool_texts` → `P1A.json` copy → `load_slice_assets` → prints the six SHA-256s and the H1 verdict; FINAL appears in output only as counts.

- [ ] Step 1: failing tests: `test_pack_roundtrip_through_load_slice_assets` (synthetic pool/labels/partitions as in `test_run_labelling.py`'s fixture), `test_pack_is_write_once`, `test_pack_final_rows_present_but_not_printed` (capsys), `test_cli_refuses_dirty_tree_and_trigger` (monkeypatch `code_state`; a cell with largest-unit share > 0.25 aborts unless `--trigger-record` given).
- [ ] Steps 2–5 as Task 1; commit `feat(paper1): slice packager and Task 9 driver (six-file slice directory, load_slice_assets check)`.
