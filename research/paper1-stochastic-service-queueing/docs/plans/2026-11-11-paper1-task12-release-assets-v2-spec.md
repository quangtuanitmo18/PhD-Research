# Task 12 spec: Paper A slice into release assets v2, campaign v3 configs, bundle v14 — 2026-11-11

Status: DRAFT implementation spec, for the researcher's review before any `src/paper1` change
(guardrail 4). Scope = plan Task 12 + 12c (pilot v3 config); Task 12b (sample sizes) comes after
the pilot. Authority: real-prompt amendment (signed; Task 12 unblocked by the supervisor's
delegation, CLAUDE.md guardrail 9), tokenizer-gate record (Option B, R0–R7), delegated decisions
(main b8e91bb). Nothing here changes a pre-registered threshold; it moves the frozen slice into
the campaign machinery.

## 0. Inputs this task consumes (all frozen before it starts)

| Input | Path | Produced by |
|---|---|---|
| Slice manifest + coverage report | `data/processed/pool-v1/slices/p1a-v1/{slice-manifest.json,coverage-report.json}` | Task 9 (`write_slice`), effective-n trigger clear or amended |
| Labels | `data/processed/pool-v1/labels-gpu/labels-slice.json` (+ manifest) | Task 8 on the GPU pod, kappa gate (Task 7) passed |
| FIXED_LENGTH exact-fit prompts with ≥ 10 % reserve (min 5) per target | `.../slices/p1a-v1/fixed-length.json` | Task 10 |
| MIX1 weights | decision record `<date>-paper1-mix1-freeze.md` + `mix1-weights.json` next to the slice | Task 9 |
| Audit bundle | `docs/evidence/p1a-slice-audit-v1/` | Task 11 |
| Pool text | `data/interim/pool-v1/pool.parquet` (sha `ff42b791…`) | sealed |

If any input is missing the build refuses (no fallback to the v2 bank).

## 1. Release assets v2 (`environment/nvidia/release-assets-v2/`)

- `workloads/prompt-bank-v2.jsonl`: one row per (cell-usable) prompt: `prompt_id` (= pool
  `unit_id`), `prompt_text`, `l_tokens` (sealed count), `l_bin`, `family`, `split`,
  `generation_mode` eligibility (`NATURAL_EOS`/`MIX` for bin prompts; `FIXED_LENGTH` for exact-fit
  prompts with `target_l` and `source_unit_ids`). Only prompts that `slice-manifest.json` lists;
  FINAL prompts included as text (they are served, never fitted). Vault prompts never appear.
- `workloads/slice-manifest.json`, `coverage-report.json`, `mix1-weights.json`, `fixed-length.json`:
  verbatim copies, SHA-256 recorded.
- `manifest.json` (schema `release-assets-v2`): SHA-256 of every file, the slice bindings
  (p1a / pool-manifest / labels / clusters SHAs), the tokenizer snapshot digests (same four files as
  v1, `cd8e9439…` template), the MIX1 weights SHA, `prompt_bank_policy = "p1a-v1-real-prompts"`,
  `known_limitations` (B2 exclusion 41.2 %, English only, EMPTY cells list, 4096 mark families).
- v1 directory untouched; v2 is additive. `prepare-assets` on the pod materializes v2 beside v1.

## 2. Campaign configs v3 (`configs/nvidia-campaign-v3-{pilot,dev,main,final}.toml`)

Schema version `1.2.0`. Deltas from v2 (v2 files untouched):

1. `[workload] assets = "release-assets-v2"`, `prompt_bank = "workloads/prompt-bank-v2.jsonl"`.
2. E1/E5 sequential cells (`P01`–`P06`, `H01`, `H02`, `S01`, `S02`): `input_tokens` becomes the
   L-bin target; NATURAL_EOS draws prompts from the cell's `(family × L-bin × split)` cells of the
   slice in seeded order (prefix-nested, R3-compatible); FIXED_LENGTH uses exact-fit prompts of
   that target. New field `family_mix = "ALL_NON_EMPTY"` (equal family weights within the bin for
   isolated cells) — DECIDE: equal weights vs MIX1 weights for E1 NATURAL_EOS; recommendation
   equal weights (E1 measures per-length behaviour, not the workload mix).
3. Open-loop cells (`RHO*`, E3, E4): `workload_id = "MIX1"` now resolves to the frozen
   `mix1-weights.json` (four marks equal, family weights per mark over non-EMPTY cells).
4. New MIX2 cells: `OPEN-DEV` `MIX2-RHO075`, `MIX2-RHO092` (5 DEVELOPMENT seeds), `E3` FINAL
   `MIX2-RHO075`, `MIX2-RHO092` (3 seeds); tail sampling only FINAL ρ 0.92. `workload_id = "MIX2"`
   resolves to a weights file that does not exist until the MIX2 freeze record; the config
   validator must treat MIX2 cells as `BLOCKED_UNTIL_WEIGHTS` and `collect` must refuse them
   until `mix2-weights.json` is present and its SHA is listed in the manifest.
5. Pilot v3 (`-pilot.toml`): cells P02–P05, Q01, Q03, RHO040/075/092, seeds 11 TRAIN / 47
   SELECTION, 200 completions (500 for RHO092 SELECTION), the optional 16-client diagnostic cell
   `DIAG16` at (256, 128) NATURAL_EOS 200 completions seed 11, marked `diagnostic = true`
   (excluded from every analysis), and the O07 additions as qualification probes (KV capacity,
   prefix-cache hits = 0, EOS counting, power-cap permission).
6. Contract totals (`nvidia_contract.py`): pilot totals recomputed from the v3 pilot config;
   DEVELOPMENT/FINAL totals gain the 16 MIX2 runs (≈ +56 k completions, +11 % of 492 k).

## 3. Code changes (TDD, each behind a failing test first)

| File | Change | Why |
|---|---|---|
| `src/paper1/nvidia_workload.py` | `build_assets(..., slice_dir=…)` path: read the slice artefacts instead of the synthetic generator (`_TASK_PREFIXES/_CONTENT_UNITS` stay for v1); `PromptSpecRecord` gains `family`, `l_bin`, `prompt_source` ("p1a-v1" / "exact-fit"); `verify_assets` checks the v2 manifest, re-counts `l_tokens` with the retained tokenizer (R2 input), checks every bin prompt is in its bin and every exact-fit prompt counts exactly; `freeze_schedules` draws NATURAL_EOS prompts by seeded prefix per cell and split, MIX cells by `mix1-weights.json` | the only place prompts enter runs |
| `src/paper1/nvidia_contract.py` | schema `1.2.0` parser: `[workload]`, `family_mix`, `diagnostic`, MIX2 `BLOCKED_UNTIL_WEIGHTS`; pilot v3 contract mode and totals; v2 parsing unchanged | config validation |
| `src/paper1/nvidia_calibration.py` | CAP-CAL reads MIX1 composition from `mix1-weights.json`; `UNIFORM_4_MARK_MIX1` law kept (marks equal), family check added | CAP-CAL construct validity |
| `src/paper1/nvidia_release.py` / `build-release.sh` | descriptor lists v2 assets; `prepare-assets` materializes v2; bundle v14 | release integrity |
| `environment/nvidia/OPERATOR_HANDOFF.md`, pilot checklist | R0–R2 recount step at image build (tokenizer gate) before any pod; MIX2 gate | operations |
| Tests | `tests/test_nvidia_workload_v2.py` (asset build from a synthetic slice fixture, refusal without inputs, bin/exact checks, seeded prefix draw, MIX1 weights), `tests/test_nvidia_contract_v3.py` (parsing, MIX2 blocked, pilot totals), calibration test for family law, release descriptor test; golden fixtures regenerated only for new v3 artefacts, never for v2 | guardrail 6 |

Out of scope: any change to v2 configs, v12/v13 bundles, estimators, splits or thresholds.

## 4. Tokenizer gate integration (record Option B)

- R0–R2 run in `build-release.sh` after the image exists: probe (29 / 39 tokens, template SHA),
  then `verify_assets` recount of every slice prompt inside the image's Python; the recount
  manifest is written write-once and bound to the slice-manifest SHA.
- R3 drop rule applied by `freeze_schedules` (prompts whose serving count leaves the bin are
  skipped in seeded order; exact-fit prompts replaced from the reserve); R4 thresholds stop the
  build; R5 redraw = new slice `p1a-v2` under a short record; R6 pod probe in O07; R7 provenance
  fields in the v2 manifest and the run bundles.

## 5. Decisions needed before coding (DECIDE)

1. E1 NATURAL_EOS family mix within a bin: equal weights (recommended) or MIX1 weights.
2. FINAL prompt text inside the asset bundle (needed to serve FINAL cells on the pod) — confirm
   that this is allowed by guardrail 7 (serving is not reading for analysis); the analysis code
   never opens FINAL rows.
3. Bundle numbering: v14 (recommended) vs v13.1.

## 6. Verification at the end

Full suite on Python 3.12 with exact counts; new contract tests; `release-check` on bundle v14;
dry-run `qualify → collect` on the Mac (dry-run mode) with the v3 pilot config; R0–R2 recount on
the built image before any pod. Review: 3 rounds max per AGENTS.md, final whole-branch review.

Effort: 3–5 days with reviews. Runs on `feature/paper1-workload-pool` (or its successor branch
after PR #8 merges).

## 7. Corrections after the code survey (spec v1.1, 2026-11-11)

A read-only survey of `nvidia_workload.py`, `nvidia_contract.py`, `nvidia_calibration.py`,
`nvidia_release.py`, `prepare-operator-inputs.py` and the tests found six places where §1–§4
described the code wrongly. The corrected design, binding for the plan:

1. **Prompt-to-attempt assignment lives in `build_assets`** (`_write_attempts` → `_iter_attempt_rows`),
   replayed by `verify_assets` (`_replay_inventory`); `freeze_schedules` only maps open-loop
   intensities to offsets. The seeded-prefix NATURAL_EOS draw, the MIX1 draw and the R3 drop rule
   therefore go into new schema-selected functions `_prompt_rows_v2`, `_iter_attempt_rows_v2`,
   `_validate_prompt_rows_v2` (chosen when `campaign.schema_version == "1.2.0"`), leaving the v1/v2
   path byte-identical.
2. **Assets are built on the pod by `init_campaign`** (`prepare-operator-inputs.py`), not by
   `prepare-assets`. The slice artefacts ship inside the bundle under
   `environment/nvidia/release-assets-v2/slice/` and `init_campaign` builds the v3 workload from
   them; `prepare-assets` is unchanged.
3. **`PromptSpecRecord.input_tokens` stays the exact serving count** (the runtime treats it as
   `expected_input_tokens`). Bin prompts carry their real `l_tokens` in `input_tokens` plus new
   fields `l_bin: int | None`, `family: str | None`, `prompt_source: str | None`. CAP-CAL's mark
   check uses `(l_bin, output_tokens_max)` for v3 pools, exact `(input_tokens, output_tokens_max)`
   for v2 pools.
4. **FIXED_LENGTH needs a per-target, per-split candidate list with a reserve.** Task 10's
   `write_fixed_length` (ours, `analysis/workload/exact_fit.py`) gains schema
   `p1a-fixed-length-v2`: for each target L and each split (TRAIN, SELECTION, FINAL, WARMUP) an
   ordered list of `EXACT_FIT` entries, length = needed + max(5, ceil(0.10 × needed)), built from
   that split's P1A prompts only (sources ⊆ split). The v1 writer stays for history.
5. **MIX2 sampling in DEVELOPMENT.** The signed amendment item 6 says tail sampling only for
   FINAL ρ = 0.92, 2,000 completions otherwise. The v3 DEVELOPMENT validator therefore applies
   the v2 rule "ρ ≥ 0.75 → TAIL SELECTION" to MIX1 cells only; MIX2 DEV cells are ORDINARY. Not a
   new decision: it implements the signed item.
6. **Prompt bank v2 is model-independent.** The 7B and 3B tokenizer files are byte-identical
   (tokenizer-gate record §2), so one `l_tokens` serves both models; the manifest records
   `tokenizer_equivalent = true` with both snapshot digests, and `verify_assets` recounts with
   each model's retained tokenizer.
7. Cells not named in §2 item 2 follow the same rule: every cell with `input_tokens` set
   (E1 P01–P06, E2 Q01–Q06, E5 S01–S04, H01, H02) draws from the slice bin of its `input_tokens`
   target; H01 (128) and H02 (2048) and P06 (64, 1024) use the 128 / 2048 / 64 bins, all present
   in `L_BINS`. Warm-up prompts come from the slice's WARMUP split cells.
8. **MIX2 gating:** `CellConfig` gains `weights_required: str | None` (set to `"mix2-weights.json"`
   for MIX2 cells by the parser); `build_assets` refuses a config whose required weights file is
   not in the asset dir; `collect` refuses such runs. The pilot validator exempts
   `diagnostic = true` cells from the seed-split lock.
9. Release: a second descriptor block `workload_assets_v2` (verified like the first), v3 tomls and
   `analysis/workload/{slice_p1a,exact_fit}.py` readers are NOT imported by `src/paper1`; instead
   `nvidia_workload` reads the slice JSON files directly (schemas `p1a-slice-v1`, `p1a-fixed-length-v2`,
   `p1a-mix1-weights-v1`) so `REQUIRED_RELEASE_SOURCE_FILES` stays inside `src/paper1`.
10. R0–R2 run as a new `paper1ctl recount-slice` subcommand executed by `build-release.sh` inside
    the built image; its write-once recount manifest SHA goes into the build receipt.

DECIDE items 1–3 of §5 stand as approved (equal family weights in isolated cells; FINAL text
shipped for serving only; bundle v14).
