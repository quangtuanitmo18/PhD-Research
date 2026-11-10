# Workload pool, partitions and Paper A slice — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking. Every code task is TDD (`superpowers:test-driven-development`): RED test first.

**Goal:** Offline, deterministic code that turns raw WildChat-1M (and any approved long-context source) into a token-counted pool, near-duplicate-aware partition units, sealed partitions, a stratified Paper A slice, exact-fit FIXED_LENGTH prompts and a write-once audit bundle.

**Architecture:** Pure functions over plain records (`dict`/dataclasses) in small modules under `analysis/workload/`; I/O (Parquet via `pyarrow`, JSON manifests) only in thin `build_*` / `write_*` functions. The tokenizer is injected as `count_tokens: Callable[[str], int]` so every test runs on synthetic fixtures with a fake tokenizer; the real Qwen2.5 tokenizer is wired only in the CLI entry points. Everything seeded and hash-based; no wall-clock or RNG state leaks into outputs.

**Tech Stack:** Python 3.12 (`.venv`), stdlib + `pyarrow` (already a dependency), `paper1.tokenization.count_chat_input_tokens`, `paper1.nvidia_raw_evidence.write_once`. Real token counting additionally needs `transformers` (see Q3).

**Spec:** research plan `docs/plans/2026-11-10-paper1-workload-dataset-plan.md` (pre-registered) + design `docs/specs/2026-11-09-paper1-workload-dataset-design.md` + decision record `docs/decisions/2026-11-10-paper1-real-prompt-workload-amendment.md` + license evidence `docs/evidence/workload-licenses-2026-11/licenses.md`.

## Open questions — ANSWERED 2026-11-10: all five proposed answers accepted ("Đồng ý cả 5"); recorded in `docs/decisions/2026-11-10-paper1-workload-pool-open-questions.md`. Plan approved in chat 2026-11-10.

| # | Question | Proposed answer | Blocks |
|---|---|---|---|
| Q1 | WildChat has no user id; use `hashed_ip` as the "hashed user id"? | Yes, `hashed_ip` alone (merges NAT-shared users; never splits one user) | Task 3 |
| Q2 | L≈4096 route: WildChat-only fallback, or add Qasper/GovReport originals (needs a prompt template)? | WildChat-only fallback; long-context ingestion code is still written (Task 2) but not run | Task 5 run |
| Q3 | Install `transformers` (+ `jinja2`) for real token counting — where? | Separate `.venv-workload` with `analysis/workload/requirements.lock`; `pyproject.toml` untouched | Task 2 run (not tests) |
| Q4 | Within-P1A unit shares for TRAIN / SELECTION / FINAL / WARMUP (not in the design) | 30 / 30 / 30 / 10 by seeded unit hash; decided **before** any slice is drawn; logged in the decision record (split definition = Category B) | Task 7 run |
| Q5 | Pre-load GSM8K/MBPP into the pool before sealing (used only on H1 shortfall)? | No; accept EMPTY cells instead | Task 5 run |

## Global Constraints

- Code under `analysis/workload/`, tests under `tests/analysis/workload/`. No edits to `src/paper1/`, `analysis/main/`, `configs/`, `environment/`, release bundles (Task 12 BLOCKED). Importing from `paper1.*` is allowed.
- `data/raw/external/` is read-only after acquisition; outputs go to `data/interim/pool-v1/` and `data/processed/pool-v1/`; evidence to `docs/evidence/<new-name>/`, written once (`write_once`, never overwrite).
- First user turn only; assistant text is never read into any output record.
- Filters: first-turn `language == "English"`; non-empty after normalization; WildChat non-toxic revision `7d6490e462285cf85d91eabea0f9a954fbddcd1f` only.
- Chat contract: `[{"role": "user", "content": text}]` counted by `count_chat_input_tokens()` with the pinned Qwen2.5 snapshot (`environment/nvidia/release-assets-v1/snapshots/main7b`, read-only).
- Near-duplicates: character 5-gram shingles on normalized text, Jaccard ≥ 0.80.
- Partition shares: P1A 0.40, VAULT-B 0.15, VAULT-P2 0.15, VAULT-P3 0.15, OPEN 0.15; seeded hash of unit id.
- Vault manifests hold unit ids + SHA-256 only; after Task 5 no code reads vault prompt text (only per-family counts in Task 8).
- L-bins (inclusive, verbatim from the design table): 32:[24,42], 64:[48,85], 128:[96,170], 256:[192,341], 1024:[768,1365], 2048:[1536,2730], 4096:[3072,5461]. Note: the table is [0.75·T, ⌊T/0.75⌋], not symmetric ±25 % as the prose says; the table is used because it is the pre-registered artefact.
- ≥ 64 distinct prompts per non-EMPTY (family × L-bin) cell in each of TRAIN, SELECTION, FINAL; WARMUP disjoint.
- **Shared-prompt constraint:** the slice is keyed by (family, L-bin, split), never by cap; P02 (64,32) and P06 (64,1024) resolve to the identical prompt id list.
- Families: F1, F2, F3, F4, F5, OTHER; OTHER excluded from the slice.
- Test command: `PYTHONDONTWRITEBYTECODE=1 .venv/bin/pytest -q --tb=short -p no:cacheprovider --basetemp=/private/tmp/p1-pytest-$(date +%s) tests/analysis/workload`; `.venv/bin/ruff check analysis/workload tests/analysis/workload`; `git diff --check`.
- Commits: only with the researcher's OK in chat; stage own files by path.

## Review Focus

1. Very common short prompts ("hi", "continue") — exact-dup removal must run before MinHash, else one LSH bucket explodes; test that a 10,000-member bucket of identical texts does not reach pairwise verification (Task 3).
2. Prompts shorter than 5 characters — shingling must still return one shingle, not an empty set (Jaccard of two empty sets is undefined); test in Task 3.
3. Re-running any build with the same inputs and seed must produce byte-identical manifests (dict ordering, float formatting); test in Task 4 and Task 7.
4. A unit whose prompts fall in several L-bins must still be assigned whole to one split; test in Task 7.
5. An existing output path must make the build fail, not overwrite (vault re-sealing hazard); test in Task 4.

---

### Task 1: First-turn extraction and normalization (plan Task 3, part 1)

**Files:**
- Create: `analysis/workload/__init__.py`, `analysis/workload/records.py`, `analysis/workload/text_norm.py`, `analysis/workload/wildchat_extract.py`
- Test: `tests/analysis/workload/__init__.py`, `tests/analysis/workload/test_wildchat_extract.py`

**Interfaces:**
- Produces: `PromptRecord` (frozen dataclass): `unit_id: str` (`"wc:" + str(turn_identifier)`), `source: Literal["wildchat"]`, `user_key: str`, `text: str`, `language: str`, `redacted: bool`, `model: str`, `timestamp: str` (ISO-8601 UTC), `l_tokens: int | None`.
- Produces: `normalize_text(text: str) -> str` (NFKC, casefold, collapse all whitespace runs to one space, strip).
- Produces: `extract_first_turn(row: Mapping[str, Any]) -> PromptRecord | None` — `None` when no user turn, empty normalized text, first-turn `language != "English"`, or `row["toxic"]` is true.
- Produces: `dedupe_exact(records: Iterable[PromptRecord]) -> tuple[list[PromptRecord], int]` — keeps the earliest by `(timestamp, unit_id)` per `normalize_text(text)`; returns kept list and removed count.

- [ ] **Step 1: Write failing tests** in `test_wildchat_extract.py` with hand-built row dicts shaped like the WildChat schema (see `licenses.md` §1):
  - `test_first_user_turn_only`: row with user/assistant/user turns → `text` equals turn 0 content; `"assistant reply"` appears in no field of `dataclasses.asdict(record)`.
  - `test_unit_id_uses_turn_identifier_not_conversation_hash`: two rows with same `conversation_hash`, different `turn_identifier` → distinct `unit_id`s.
  - `test_user_key_is_hashed_ip`: `record.user_key == row["hashed_ip"]` (Q1).
  - `test_filters`: empty / whitespace-only content, first-turn `language="Russian"` with top-level `"English"`, `toxic=True` → each returns `None`.
  - `test_normalize_text`: `normalize_text("  Ｈｅｌｌｏ\n\tWORLD ") == "hello world"`.
  - `test_dedupe_exact_keeps_earliest`: three records, two equal after normalization → kept 2, removed 1, kept one has earlier timestamp.
- [ ] **Step 2: Run** the test command on this file. Expected: FAIL (`ModuleNotFoundError: analysis.workload`).
- [ ] **Step 3: Implement** the four modules with the signatures above.
- [ ] **Step 4: Run.** Expected: all PASS; ruff clean.
- [ ] **Step 5: Commit** (after OK) `feat(paper1): add WildChat first-turn extraction for workload pool`.

### Task 2: Token counting and pool Parquet (plan Task 3, part 2)

**Files:**
- Create: `analysis/workload/pool_build.py`, `analysis/workload/requirements.lock` (Q3)
- Test: `tests/analysis/workload/test_pool_build.py`, `tests/analysis/workload/conftest.py` (fake tokenizer fixture)

**Interfaces:**
- Consumes: Task 1 `PromptRecord`, `extract_first_turn`, `dedupe_exact`; `paper1.tokenization.count_chat_input_tokens`.
- Produces: `with_token_counts(records: Iterable[PromptRecord], count_tokens: Callable[[str], int]) -> list[PromptRecord]`.
- Produces: `build_pool(parquet_paths: Sequence[Path], count_tokens: Callable[[str], int], out_dir: Path) -> PoolSummary` writing `out_dir/pool.parquet` (columns = `PromptRecord` fields, sorted by `unit_id`) and `out_dir/pool-summary.json` (`rows_read`, `rows_kept`, `exact_duplicates_removed`, per-filter drop counts, `pool_sha256`). Fails if `out_dir/pool.parquet` exists.
- Produces: `qwen_count_tokens(snapshot_dir: Path) -> Callable[[str], int]` — loads `AutoTokenizer.from_pretrained(snapshot_dir, local_files_only=True, trust_remote_code=False)` and wraps `count_chat_input_tokens`; imports `transformers` lazily.

- [ ] **Step 1: Write failing tests:**
  - `test_template_contract`: fake tokenizer records the messages it receives; `with_token_counts` calls it with exactly `[{"role": "user", "content": text}]` and `add_generation_prompt=True`.
  - `test_l_tokens_set_from_counter`: fake counter `len(text.split()) + 7` → `l_tokens` equals that.
  - `test_build_pool_from_tiny_parquet`: write 5 synthetic rows with `pyarrow` into `tmp_path`, run `build_pool` → `pool.parquet` has 3 rows after filters/dedupe, summary counts match, no column contains assistant text.
  - `test_build_pool_refuses_existing_output`: second call → `FileExistsError`.
  - `test_short_text_single_shingle_ready`: a 3-char prompt survives with `l_tokens` set (feeds Review Focus 2).
  - `test_qwen_counter_matches_retained_snapshot` marked `@pytest.mark.skipif(transformers missing)`: counts a fixed English sentence on `snapshots/main7b`; expected value recorded the first time it runs in `.venv-workload` and justified in the commit message (not tuned to pass).
- [ ] **Step 2: Run.** Expected: FAIL (module missing).
- [ ] **Step 3: Implement** `pool_build.py`; write `requirements.lock` pinning `transformers`, `tokenizers`, `jinja2` versions (Q3 approved).
- [ ] **Step 4: Run.** Expected: PASS (Qwen test SKIPPED in `.venv`).
- [ ] **Step 5: Commit** `feat(paper1): add token-counted workload pool builder`.

### Task 3: Near-duplicate clusters and partition units (plan Task 4)

**Files:**
- Create: `analysis/workload/near_dup.py`
- Test: `tests/analysis/workload/test_near_dup.py`

**Interfaces:**
- Consumes: `normalize_text`, `PromptRecord`.
- Produces: `shingles(text: str, k: int = 5) -> frozenset[str]` (normalized; text shorter than k → `{text}`).
- Produces: `minhash_signature(sh: frozenset[str], num_bins: int = 128) -> tuple[int, ...]` — one-permutation hashing: each shingle hashed once with `blake2b(digest_size=8)`, bin = hash mod `num_bins`, min per bin, empty bins filled by rotation densification (next non-empty bin to the right, cyclic). Stdlib only (no numpy).
- Produces: `near_duplicate_clusters(records: Sequence[PromptRecord], threshold: float = 0.80, bands: int = 32, rows: int = 4) -> dict[str, str]` (unit_id → cluster_id = smallest unit_id in the cluster). LSH candidates are **verified by exact Jaccard on shingle sets** ≥ threshold before union.
- Produces: `partition_units(records, clusters) -> dict[str, str]` (unit_id → partition_unit_id) via union-find over `user_key` and `cluster_id`; partition_unit_id = `"pu:" + sha256(sorted member unit_ids joined by "\n")[:16]`.
- Produces: `cluster_size_report(mapping: Mapping[str, str]) -> dict[str, int]` (size → count).

- [ ] **Step 1: Write failing tests** on synthetic fixtures:
  - `test_known_near_duplicates_cluster`: text A, A with 2 words changed out of ~60 (Jaccard ≥ 0.8 by construction, asserted in the test), and unrelated B → A and A′ share a cluster, B alone.
  - `test_below_threshold_not_merged`: pair with exact Jaccard 0.70 → separate.
  - `test_short_text_has_one_shingle`: `shingles("hi") == frozenset({"hi"})`.
  - `test_transitive_merge_user_and_cluster`: u1 has p1; u2 has p2 ≈ p1; u2 has p3 → p1, p2, p3 share one partition unit.
  - `test_deterministic`: two runs → identical mappings.
  - `test_large_identical_bucket_not_quadratic`: 10,000 copies of one text are rejected with `ValueError("run dedupe_exact first")` (Review Focus 1).
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement** `near_dup.py`. Write `data/interim/pool-v1/clusters.parquet` via `build_clusters(pool_path, out_dir)` (fails if output exists).
- [ ] **Step 4: Run.** Expected: PASS.
- [ ] **Step 5: Commit** `feat(paper1): add MinHash near-duplicate clustering for workload pool`.

### Task 4: Partition and seal (plan Task 5)

**Files:**
- Create: `analysis/workload/partition.py`
- Test: `tests/analysis/workload/test_partition.py`

**Interfaces:**
- Consumes: partition-unit mapping from Task 3; `paper1.nvidia_raw_evidence.write_once`.
- Produces: `PARTITION_SHARES: Final = (("P1A", 0.40), ("VAULT-B", 0.15), ("VAULT-P2", 0.15), ("VAULT-P3", 0.15), ("OPEN", 0.15))`; `PARTITION_SEED: Final = "paper1-pool-v1"`.
- Produces: `assign_partition(partition_unit_id: str, seed: str = PARTITION_SEED) -> str` — `u = int(sha256(f"{seed}\x00{id}").hexdigest()[:16], 16) / 2**64`, first partition whose cumulative share exceeds `u`.
- Produces: `write_partition_manifests(unit_map: Mapping[str, str], out_dir: Path) -> dict[str, str]` (partition → manifest SHA-256). Each `{name}.json` = `{"schema_version": "pool-partition-v1", "partition": name, "unit_ids": sorted [...]}`, canonical JSON (`sort_keys=True, separators=(",", ":")`, trailing newline). `pool-manifest.json` lists every partition file's SHA-256, `pool.parquet` SHA-256, counts per partition and the seed. All files via `write_once`.

- [ ] **Step 1: Write failing tests:**
  - `test_shares_sum_to_one_and_order`.
  - `test_disjoint_unit_ids`: every unit id appears in exactly one manifest.
  - `test_cluster_never_spans_partitions`: members of one partition unit land together.
  - `test_reproducible_bytes`: two runs into two `tmp_path`s → byte-identical files (Review Focus 3).
  - `test_empirical_shares_close`: 20,000 synthetic ids → each share within ±0.01 of target.
  - `test_vault_manifest_has_ids_only`: vault JSON keys == `{"schema_version","partition","unit_ids"}` and no prompt text.
  - `test_refuses_overwrite`: second write → error from `write_once` (Review Focus 5).
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement** `partition.py`.
- [ ] **Step 4: Run.** Expected: PASS.
- [ ] **Step 5: Commit** code. Running on real data, committing manifests and recording their SHA-256 in the decision record happen only after Task 2 data approval, Q1 and Q2 — **this is the vault-sealing point; stop and report before running it.**

### Task 5: Labelling harness and reliability statistics (plan Tasks 6–8 code only)

**Files:**
- Create: `analysis/workload/labelling/__init__.py`, `analysis/workload/labelling/labeller.py`, `analysis/workload/labelling/reliability.py`
- Test: `tests/analysis/workload/test_labelling.py`

The labeller model, its download and `instruction-v1.md` are plan Task 6 decisions (separate decision file, model download needs chat approval) and are **not** in this task.

**Interfaces:**
- Produces: `FAMILIES: Final = ("F1", "F2", "F3", "F4", "F5", "OTHER")`.
- Produces: `parse_label(raw: str) -> str` — strips, upper-cases; anything not exactly one of `FAMILIES` → `"OTHER"`.
- Produces: `label_units(records, backend: Callable[[str, str], str], instruction: str, allowed_partitions: Mapping[str, str], mode: Literal["sample","full"]) -> dict[str, str]`. In `mode="sample"` any unit whose partition is a vault raises `PermissionError`.
- Produces: `vault_family_counts(labels, unit_partition) -> dict[str, dict[str, int]]` — the only vault statistic emitted.
- Produces: `cohen_kappa(a: Sequence[str], b: Sequence[str]) -> float`; `per_family_precision_recall(gold, pred) -> dict[str, dict[str, float]]`.
- Produces: `draw_hand_sample(labels, unit_partition, n=300, seed="paper1-kappa-v1") -> list[str]` — from P1A + OPEN only, stratified by predicted family (proportional, at least 1 per family present).

- [ ] **Step 1: Write failing tests:** `test_parse_label_falls_back_to_other`; `test_sample_mode_refuses_vault_units`; `test_backend_sees_prompt_only` (fake backend asserts its input contains no assistant text field and no partition name); `test_cohen_kappa_known_values` (perfect agreement → 1.0; the 2×2 textbook table po=0.7, pe=0.5 → 0.4); `test_hand_sample_excludes_vaults_and_is_seeded`.
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run.** Expected: PASS.
- [ ] **Step 5: Commit** `feat(paper1): add prompt-only labelling harness and kappa statistics`.

### Task 6: Paper A slice, coverage (H1) and MIX1 (plan Task 9)

**Files:**
- Create: `analysis/workload/slice_p1a.py`
- Test: `tests/analysis/workload/test_slice_p1a.py`

**Interfaces:**
- Consumes: P1A manifest (Task 4), labels (Task 5), pool records with `l_tokens`, partition-unit map (Task 3).
- Produces: `L_BINS: Final = {32: (24, 42), 64: (48, 85), 128: (96, 170), 256: (192, 341), 1024: (768, 1365), 2048: (1536, 2730), 4096: (3072, 5461)}`; `MIN_PROMPTS: Final = 64`; `SPLIT_SHARES: Final = (("TRAIN", 0.30), ("SELECTION", 0.30), ("FINAL", 0.30), ("WARMUP", 0.10))` (Q4); `MIX_MARKS: Final = ((64, 32), (256, 128), (1024, 256), (4096, 512))`.
- Produces: `l_bin(l_tokens: int) -> int | None`.
- Produces: `assign_split(partition_unit_id: str, seed: str = "paper1-p1a-v1") -> str` (same hash rule as `assign_partition`).
- Produces: `draw_slice(records, labels, unit_map, seed) -> SliceResult` with `cells: dict[tuple[str, int, str], list[str]]` keyed **(family, target_L, split)**, `empty: list[tuple[str, int]]`, `h1: dict` (`supported: bool`, failing cells, families per mark). Within a cell all eligible prompts are kept, ordered by `sha256(seed + unit_id)`; a run that needs k prompts takes the first k (a prefix), so smaller draws are nested in larger ones.
- Produces: `prompts_for(slice_result, family, l_target, split) -> list[str]` — the only accessor used by later cell wiring; caps are not an argument (shared-prompt constraint).
- Produces: `mix1_weights(family_shares: Mapping[str, float], empty) -> dict[tuple[int,int], dict[str, float]]` (OTHER excluded, renormalized over non-EMPTY families per mark).
- Produces: `write_slice(slice_result, out_dir) -> str` → `slice-manifest.json`, `coverage-report.json` via `write_once`.

- [ ] **Step 1: Write failing tests:**
  - `test_l_bin_edges_inclusive`: 24→32, 42→32, 43→None, 5461→4096, 5462→None.
  - `test_split_disjoint_by_user_and_cluster`.
  - `test_unit_spanning_bins_stays_in_one_split` (Review Focus 4).
  - `test_every_prompt_resolves_to_p1a`.
  - `test_shared_prompts_across_caps`: `prompts_for(r, "F1", 64, "TRAIN")` is what both P02 and P06 cell builders receive — asserted via the function having no cap parameter and returning identical lists on repeated calls.
  - `test_empty_cell_declared_not_padded`: cell with 63 prompts in FINAL → in `empty`, absent from `cells`.
  - `test_h1_mark_needs_three_families`: mark with 2 non-EMPTY families → `h1["supported"] is False`.
  - `test_mix1_weights_sum_to_one_per_mark_and_exclude_other`.
  - `test_reproducible_manifest_bytes`.
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement.** MIX2 is **not** implemented here (frozen later by its own decision record).
- [ ] **Step 4: Run.** Expected: PASS.
- [ ] **Step 5: Commit** `feat(paper1): add stratified Paper A slice with H1 coverage report`.

### Task 7: FIXED_LENGTH exact-fit prompts (plan Task 10)

**Files:**
- Create: `analysis/workload/exact_fit.py`
- Test: `tests/analysis/workload/test_exact_fit.py`

**Interfaces:**
- Consumes: P1A TRAIN-split source texts (FIXED_LENGTH cells use `SPLIT` of the cell they serve), `count_tokens`.
- Produces: `ExactFitStatus = Literal["EXACT_FIT", "INFEASIBLE_MIN_OVERHEAD", "SEARCH_BUDGET_EXHAUSTED", "TOKENIZER_UNAVAILABLE"]`.
- Produces: `exact_fit(target: int, source_texts: Sequence[str], count_tokens: Callable[[str], int] | None, max_candidates: int = 20_000) -> tuple[ExactFitStatus, str | None, str | None]` (status, prompt, source unit id). Cuts only at word boundaries of real text, concatenating consecutive source texts with `"\n\n"` when one is too short; binary search on the number of words, then a linear scan of ±16 words around the boundary, every candidate fully re-counted. Never appends repeated filler.
- Produces: `INFEASIBLE_MIN_OVERHEAD` when `count_tokens("") > target`; `TOKENIZER_UNAVAILABLE` when `count_tokens is None`.

- [ ] **Step 1: Write failing tests** with a fake counter (`7 + number of whitespace words`): `test_exact_fit_hits_target`, `test_overhead_infeasible`, `test_budget_exhausted` (counter that skips the target), `test_no_repeated_padding` (output is a word-prefix of the joined sources), `test_tokenizer_unavailable`.
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run.** Expected: PASS.
- [ ] **Step 5: Commit** `feat(paper1): add exact-fit FIXED_LENGTH prompts from real text`.

### Task 8: Slice audit bundle (plan Task 11)

**Files:**
- Create: `analysis/workload/audit_slice.py`
- Test: `tests/analysis/workload/test_audit_slice.py`

**Interfaces:**
- Consumes: Tasks 3, 4, 6, 7 outputs; vault manifests read for **ids only**.
- Produces: `audit_slice(slice_dir, partitions_dir, pool_path, count_tokens, out_dir) -> dict` writing `report.json`, `report.md`, `provenance.json` to `docs/evidence/p1a-slice-audit-v1/` via `write_once`. Checks: cardinality per cell/split; EMPTY list; distinct prompts; cross-split exact + near-dup = 0; slice ∩ vault ids = 0; recount of every `l_tokens` (mismatch count must be 0); `transformers` recount status `RECOUNTED` or `NOT_INSTALLED` (never silently passed); `L + M ≤ 8192` for every cell of the v2 grid (L = bin upper edge).

- [ ] **Step 1: Write failing tests** on a tiny synthetic slice: `test_clean_slice_passes`; `test_planted_cross_split_near_dup_fails`; `test_planted_vault_id_fails`; `test_token_recount_mismatch_fails`; `test_context_limit_check` (L=5461, M=512 passes; M=4096 fails); `test_refuses_existing_bundle`.
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run.** Expected: PASS; then the full workload suite and `ruff`.
- [ ] **Step 5: Commit** `feat(paper1): add Part-A-style slice audit for the workload pool`.

## Order and data gates

Tasks 1–8 code and synthetic tests can all run now. Real-data runs, in order: download (chat approval per item) → Task 2 run (Q3) → Task 3 run → **Task 4 run = vault sealing (stop and report)** → labeller decision + model download (plan Task 6) → hand labels (plan Task 7, researcher) → Task 5 full run → Task 6 run (Q4) → Task 7 run → Task 8 run. Plan Task 12 stays blocked throughout.
