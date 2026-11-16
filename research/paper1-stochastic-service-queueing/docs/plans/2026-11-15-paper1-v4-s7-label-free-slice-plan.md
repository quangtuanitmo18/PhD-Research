# Paper 1 — spec v4 item S7: label-free MIX1 slice, v4 selector and asset build (implementation plan)

- **Date:** 2026-11-15
- **Status:** PLAN for review. No code of S7 is written. Branch `feature/paper1-v4-model-layer`,
  head `7e1c5d7`.
- **Scope source:** `docs/plans/2026-11-14-paper1-v4-model-layer-spec.md` §3 S7; signed
  `docs/decisions/2026-11-14-paper1-dr3-workload-label-free-mix1.md` (R3.1–R3.4, R3.11, R3.12);
  signed `docs/decisions/2026-11-15-paper1-dr4-e6-request-reuse-note.md`; signature record §4
  (S7 may change `analysis/workload/`; the selector lives in `src/paper1/nvidia_workload.py`,
  which the spec names for S7).
- **Method:** a delegated read-only pass over `analysis/workload/`, `src/paper1/nvidia_workload.py`,
  the asset tests and the files on disk, done on `7e1c5d7`. The author re-read these points:
  `slice_p1a.py:109-110`, `:166-175`; `nvidia_workload.py:939-948`, `:1342-1346`;
  `backends/openai_stream.py:453-457`; the `request_seed` references in `src/paper1`;
  `nvidia_calibration.py:1504-1548` (names only); DR-3 R3.2–R3.4, R3.9–R3.12. Other references
  come from the delegated pass and are re-read in the step that touches them. No test was run
  for this plan. No prompt text and no FINAL row was read; only counts and field names.

## 1. What the map shows

1. **The slice is family-keyed end to end.** `draw_slice` requires a label for every P1A prompt
   and drops `OTHER` (`analysis/workload/slice_p1a.py:135-138`, `:166-175`); cells are
   `(family, L, split)`; the manifest binds `labels_sha256`; `slice_pack` writes six files, of
   which `mix1-weights.json` and the `family` column of `pool-texts.jsonl` are label-derived.
   The asset builder repeats the assumption in about fifteen places (cell-key parser, bindings,
   coverage, pool texts, MIX1 weights, bank rows, context, drop floor, verifier, policy texts).
2. **Split assignment and prompt order do not use labels.** Splits come from
   `balanced_assign` over partition units; the order inside a cell is
   `sha256(seed ‖ unit_id)`, independent of the cell. A label-free `(L, split)` cell is therefore
   the same prompts in the same relative order, plus the `OTHER` prompts (inferred from the key
   definition; to be asserted by a test).
3. **Exact-fit (FIXED_LENGTH) sources are already family-independent**
   (`analysis/workload/fixed_length_run.py`), so E1-min needs no new selection rule.
4. **Schema 1.3.0 cannot build assets today**: `build_assets` dispatches on `"1.2.0"` only and
   refuses a `slice_dir` otherwise (`src/paper1/nvidia_workload.py:939-948`); `_load_campaign_v2`
   and the `build-assets-v3` command refuse it too.
5. **The request sequence of a run does not depend on its attempt budget** (checked in memory on
   v4-final run plans with a synthetic context: budget 11 000 against 33 000 gives the same
   first 11 000 rows). Selectors are infinite generators; no stream is keyed by the number of
   attempts; `run_id` does not contain the budget. The sequence does change when the cell
   contents change (a slice redraw, a recount drop) or when the campaign id changes (v4-main and
   v4-final give different run ids for the "same" cell).
6. **No per-request seed exists on the NVIDIA path.** `request_seed_enabled` is parsed and
   serialised only; the collect backend is built without a seed; the only `seed` in a request
   payload is a backend-wide constant used by qualification and probes
   (`src/paper1/backends/openai_stream.py:455-456`). §3 of the E6 note says "request seeds follow
   the reused rows": there is nothing to follow.
7. **`request_id` contains the run id** (`:1344`), so an E6 row cannot be byte-equal to an E3
   row; and the E6 warm-up would draw its own Exp(1) increments unless the stream is keyed by
   the source run.
8. **CAP-CAL assumes family weights**: `nvidia_calibration._cap_cal_family_check` raises when
   MIX1 weights are absent and requires a `family` on every prompt (`:1504-1548`).
9. **No repeat subset is served anywhere.** The only implementation is the 12b R8 design
   artefact for isolated cells, stratified by family; v4 has no isolated NATURAL_EOS cell.
10. **Real data.** The pool, the clusters and the partitions are present locally (git-ignored
    copies); no labels file is needed in label-free mode. `transformers` is not installed in
    `.venv`, so the real exact-fit file cannot be built here, and the tokenizer-gate recount
    (R0–R2) runs inside the built image, which needs a Docker build (guardrail 1). DR-3 R3.2
    defines eligibility by the **engine-recounted** length; the pool's `l_tokens` are Mac-side
    counts.

## 2. Decisions needed from the researcher before coding

| # | Question | Proposal | Why |
|---|---|---|---|
| Q1 | How does the label-free slice coexist with the labelled one? | A new slice schema `p1a-slice-v2` (cells keyed `L|split`, bindings without `labels_sha256`, `pool-texts.jsonl` without `family`, no `mix1-weights.json`, coverage with the R3.12 and R3.3 gates), and a new asset manifest schema for 1.3.0. The labelled path keeps `p1a-slice-v1` and its code untouched. | The spec asks that the labelled mode reproduce existing tests byte for byte; the builder side has literal digests of labelled slice files (`tests/test_nvidia_workload_v2.py`). A mode flag inside v1 would thread through every validator. |
| Q2 | `excluded` accounting and the `family` field in rows. | `excluded` counts only `l_tokens_none` and `out_of_bin` (spec). Bank and inventory rows of a 1.3.0 build carry no `family` key at all (not `null`). | "The selector never reads a family" is then true of the data, not only of the code. |
| Q3 | E6 reuse: what is compared, and what about request seeds? | The test compares `prompt_id, input_tokens, l_bin, output_tokens_max, split, prompt_source, attempt_index` of E6 rows with the E3 rows of the same seed (all rows of the E6 budget, not only 0..1999); `run_id`, `request_id`, `arrival_mode` and the increments necessarily differ. No per-request seed is added: generation is greedy (`temperature = 0`) and the runtime sends none today. The sentence about request seeds in §3 of the note is recorded as inapplicable. | Finding 6 and 7. Adding a seed to requests would change the measurement path for every campaign. |
| Q4 | E6 warm-up. | E6 warm-up rows are the E3 warm-up rows of the same seed, with the E3 warm-up increments (stream keyed by the **source** run id), so the two runs have identical warm-ups; only MEASUREMENT uses the E6 `unit-gamma` stream. | §3 of the note, signed. |
| Q5 | Which campaign id executes FINAL? | E6 reuses E3 **within the same campaign** (`nvidia-campaign-v4-final`). `nvidia-campaign-v4-main` is for accounting only and gives other sequences; the plan states that FINAL is collected from `-final`. | Finding 5. |
| Q6 | R3.11 repeat subset in the label-free design. | No extra serving rule. With in-order cycling every MIX1 run of a split starts each mark at position 0 of the same cell, so the prompts at the first positions of each `(L, split)` cell recur in every run of that split. The repeat set of a `(mark, split)` is **defined** as the prompts at positions `0 .. K−1` of the cell, with `K = min(⌈0.10 · n_cell⌉, 100)`, written into the slice manifest; a test asserts that every run with at least 2 000 attempts serves all of them (≈ 500 draws per mark). The analysis reports N reproducibility on that set. | A separate interleaved subset would need a serving rule keyed on something other than position and would interact with E6 reuse and prefix stability. The cap of 100 keeps the set inside what a 2 000-request run reaches at every mark. The record says "10 %, same prompt ids across loads and seeds" and does not fix how the subset is drawn — this is a Category B detail and needs a signed line. |
| Q7 | CAP-CAL on a label-free workload. | For a 1.3.0 campaign the CAP-CAL workload is checked on marks only (uniform over the four marks), not on family weights; the v2/v3 path is unchanged. To be read in full before coding (step 6). | Finding 8. CAP-CAL defines λ̂_cap, so this is on the measurement path and gets its own report. |
| Q8 | What "done" means for S7 without the engine recount. | S7 delivers code and tests on synthetic pools, plus a **provisional** count table on the real pool from `l_tokens` (counts per (L, split) and the two gates; no text read; FINAL as counts only). The real slice (exact-fit with the Qwen chat template, tokenizer-gate recount R0–R7) is built after the image exists (P4) and is listed as pending. | Finding 10. No download and no Docker build are needed for the S7 code. |
| Q9 | When the slice and the R3 recount drops must be final (superseded by §2.1). | Stated as a constraint, no code: a recount drop or a slice redraw after E3 schedules are frozen changes the sequences, so the slice (with its drops) must be final before the FINAL scenario freeze. | Finding 5; consistent with order A. |

### 2.1 Decisions (researcher, chat, 2026-11-15; text prepared in the review session)

- **Q1, Q2, Q4, Q8** accepted as proposed.
- **Q3** accepted: compare the seven fields over the whole E6 budget; no per-request seed. An
  erratum line was added to the E6 request-reuse note.
- **Q5** accepted, with a test that E6 takes its sequence from the E3 run at 0.75 of the same
  seed in the same campaign id (`nvidia-campaign-v4-final`).
- **Q6** signed: `docs/decisions/2026-11-15-paper1-dr3-r311-repeat-subset-note.md`.
- **Q7** read first and report before any change. Principle: λ̂_cap must be estimated on the
  same MIX1 mark mixture that E3 uses, so that ρ_nom is the load of the workload under test.
- **Q9 corrected.** The proposal ("final before the FINAL scenario freeze") was too late. The
  slice defines the TRAIN / SELECTION / FINAL prompt sets; if it changed after DEV, the models
  would have been fitted on a TRAIN set that no longer exists. **The slice and every exclusion
  after the recount must be final before pilot v4** (execution-plan step P3).
- **Mark 4096** (258 TRAIN prompts on Mac-side counts): no further decision. If the recount
  brings it below 200, R3.12 applies as signed: stated as a limitation, no prompts added.

### 2.2 Sequencing consequence: two-pass image build

DR-3 R3.2 needs the engine recount of the P1A pool inside the image, and the image build runs
the tokenizer gate on the slice. The dependency is circular, so:

1. **Pass 1:** build with `release-assets-v2` in state `AWAITING_SLICE` (the build skips the
   tokenizer gate; the script already has this branch).
2. Engine recount of the P1A pool inside that image (CPU only).
3. Draw the label-free slice (R3.2–R3.3) from the recounted lengths; report the R3.12 gate.
4. **Pass 2:** build with the real slice; the tokenizer gate R0–R4 runs and writes its receipt.
   Only the pass-2 image is used for rental.

Both passes are Docker builds and need approval in chat (guardrail 1). Nothing in this plan
runs them. What S7 delivers before that: the code and its tests on synthetic pools, and the
provisional count table of step 7.

## 3. Steps (one commit each; new tests in new files)

**Step 1 — label-free slice (`analysis/workload/`).**
`draw_slice_label_free(records, unit_map, p1a_ids, seed)` → cells `(L, split)` in `_order_key`
order, `excluded` with two keys, split assignment unchanged, effective-n per cell. Manifest
`p1a-slice-v2` (Q1) with the repeat set of Q6 if signed. Coverage report: prompts per
`(L, split)`, distinct prompts per `(mark, split)`, gate R3.12 (≥ 200 in TRAIN per MIX1 mark),
floor R3.3 (≥ 64 per `(L, split)`), each with `passed` and the stated action. `draw_slice`
(labelled) is not modified.
Tests: `OTHER` and unlabelled prompts included; no labels argument; the label-free cell equals
the order-preserving merge of the labelled cells plus `OTHER` (same seed); gate failures
reported; determinism under record shuffle; labelled tests untouched.

**Step 2 — pack.** `slice_pack` label-free mode: no `--labels`, files `slice-manifest.json`,
`coverage-report.json`, `fixed-length.json`, `pool-texts.jsonl` (keys `unit_id, text, l_tokens`),
`P1A.json`; FINAL rows present and never printed (existing review focus).

**Step 3 — loader and builder for 1.3.0 (`src/paper1/nvidia_workload.py`).**
`load_slice_assets` accepts `p1a-slice-v2`; a `_V4Context` (cells `(L, split)`, exact-fit
blocks, source-run map for Q3/Q4); `build_assets` dispatches 1.3.0 to `_build_assets_v4`;
`_load_campaign_v2`, the verifier and the build command accept 1.3.0 with the v4 manifest
schema. The v3 functions are not edited; shared helpers are reused.
Tests: a v4-dev-3b build (smallest config) and a reduced v4-final build on a synthetic
label-free slice; verify passes; v1/v2/v3 pinned digests unchanged.

**Step 4 — selector.** `_select_mix_label_free`: mark by the existing `_mark_for` stream
(`mix-marks`), prompt `ids[position % len(ids)]` with one pointer per target, no `mix-family`
stream. Routing: E1-min → exact-fit cycle (existing); CL-MIX1, OPEN-DEV, E3, E5 and their 3B
cells → label-free MIX selector.
Tests: the selector works with a context that has no family data; mark frequencies uniform;
cycling; the first rows do not depend on the attempt budget (required by the E6 note);
closed-loop and sequential MIX1 cells land in the closed inventory.

**Step 5 — E6 reuse.** For a run with `request_sequence_from`, the selector (both phases) and
the WARMUP increments are built from the source run of the same campaign, model and seed;
MEASUREMENT increments stay on the run's own `unit-gamma` stream. The replay in the verifier
uses the same map. Refusals: unknown source cell, source of another model or generation mode,
source shorter than the run.
Tests: the comparison of Q3 for the six seeds; identical warm-up rows and offsets; the E3 run
lengthened to its largest allowed value leaves E6 unchanged; a wrong source is refused.

**Step 6 — CAP-CAL on a label-free workload** (after reading that path; separate report).

**Step 7 — provisional real counts** (Q8): the `(L, split)` table and the two gates from the
local pool, written to `docs/evidence/` as a new bundle with the script and input digests.

**Step 8 — end-to-end collect tests listed as pending in the S6 plan §6** (both gates, the 3B
receipt sealing, an E6 run through collect, the accepting FINAL freeze), now that v4 assets can
be built.

After each step: the step's tests, the workload and asset suites, the audit and pin tests;
`ruff`; `git diff --check`; hash sync when a tracked source changed. After step 8: the full
suite compared with the baseline failure set, and `graphify update .`.

## 4. Risks

- **Byte identity of the labelled path.** Guard: the labelled functions are not edited, and the
  pinned digests of `tests/test_nvidia_workload_v2.py` and the v3 contract pins run after every
  step.
- **Two code paths for assets (v3 and v4).** Accepted to keep v3 frozen; shared helpers limit
  duplication.
- **Provisional counts.** The 4096 mark has 258 TRAIN prompts on Mac-side counts, 58 above the
  R3.12 gate; the engine recount can move prompts across the bin edge.
- **Order of work.** The slice and its recount drops must be final before pilot v4 (Q9 as
  corrected in §2.1); a later change would alter the TRAIN / SELECTION / FINAL prompt sets and
  the E3 and E6 sequences.

## 5. Not in this plan

The engine recount and the real slice build (need the image), `audit_slice.py` for the
label-free slice (proposed as a follow-up before the real build), MIX2, S8, S11.
