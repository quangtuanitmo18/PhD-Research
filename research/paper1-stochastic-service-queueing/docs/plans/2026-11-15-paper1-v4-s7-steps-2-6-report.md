# Paper 1 — spec v4 S7, steps 2–6: report for review

- **Date:** 2026-11-15
- **Branch:** `feature/paper1-v4-model-layer` (not pushed). Commits of these steps:
  `9795556` (steps 3–5), `8956b04` (step 2), `dde2b62` (step 6).
- **Status:** steps 2–6 implemented and tested on synthetic data. Step 8 (collect end to end),
  the real slice and everything listed in §7 are not done. No GPU, no download, no Docker
  build, no dataset access was used.
- **Evidence class:** engineering only (schemas, digests, tests on synthetic slices and a
  synthetic tokenizer). Nothing here says the workload is scientifically adequate.

## 1. Prompt selector for campaign v4 (step 4) — for review

Code: `src/paper1/nvidia_workload.py`, `_select_mix_label_free`, `_selector_v4`.

**Rule.** For a MIX1 run (CL-MIX1, OPEN-DEV, E3, E5 and the 3B cells), request `i` is built as:

1. Mark: `(L, output cap) = _MIX_MARKS[rng.randrange(4)]`, with `rng` seeded by
   `(run_id, phase, "mix-marks")`. This is the stream the v3 selector already used for the
   mark; it is unchanged.
2. Prompt: `cell[(L, split)][pointer[L] mod len(cell)]`, then `pointer[L] += 1`. One pointer per
   mark, starting at 0 in every run and phase. The cell order is the stored (seeded) order of
   the slice manifest.
3. No family is drawn or read. The v3 stream `mix-family` is not opened. Rows and the prompt
   bank have no `family` key.

`split` is the run's split for MEASUREMENT and `WARMUP` for the warm-up phase. E1-min cells
(FIXED_LENGTH) keep the existing exact-fit cycle. Any other cell kind is refused by
`_selector_v4` (campaign v4 has no isolated NATURAL_EOS cell).

**Consequences to check against DR-3.**

- Every MIX1 run of a split starts each mark at position 0 of the same cell. Runs of the same
  split therefore share their first prompts at each mark; they differ in the order in which the
  marks arrive (different `run_id` → different mark stream). This is what makes the R3.11
  repeat set work without a serving rule (signed Q6), and it also means that two runs of the
  same split are **not** independent samples of prompts: the prompt at position `k` of a mark
  is the same in both. The between-run variation is the mark order and the engine, not the
  prompt draw.
- Within a run a prompt repeats only after the whole cell has been served at that mark.
  With the provisional real counts (evidence bundle `label-free-slice-provisional-counts-2026-11`)
  the smallest MIX1 cell of a measured split is `4096|TRAIN` with 258 prompts; a 2 200-attempt
  run draws about 550 prompts at that mark, so it cycles that cell about twice. `64` cells
  (≈ 7 000 prompts) are never exhausted. This is a property of the pool, not of the selector;
  it is stated in `known_limitations` of the asset manifest.
- The first rows of a run do not depend on its attempt budget (the selector is a stream).
  Tested by shortening an E3 run to 700 attempts: the rows equal the first 700 of the long run,
  and the warm-up rows are identical.

**Tests** (`tests/test_nvidia_workload_v4.py`, 23 tests): per mark the served prompt ids equal
the cell cycled in stored order, for all 39 MIX runs of v4-dev and both phases; output cap is
the mark's cap; split isolation; no `family` key anywhere; mark shares within 4 points of 0.25
on a 2 200-row run and different between seeds; E1 rows cycle the exact-fit block; R3.11: every
MIX run of v4-dev and v4-final draws each mark at least 100 times (minimum observed 235 in a
1 100-attempt run), so the first `K ≤ 100` positions of every cell are served by every run.

## 2. E6 reuses the request sequence of E3 at ρ = 0.75 (step 5) — for review

Code: `request_sequence_sources`, `_iter_attempt_rows_v2` (the two lines that pick the source),
`_context_v4`, `_rebuild_context_v4`.

**Rule.** A run with `request_sequence_from = "E3/RHO075"` is mapped to the run of the same
campaign with that stage and cell and the same model, generation mode and seed. For such a run:

| Part of the row | Taken from |
|---|---|
| prompt id, input tokens, L bin, output cap, split, prompt source, attempt index (both phases) | the source run's selector, i.e. `(source run_id, phase, "mix-marks")` |
| warm-up arrivals (`unit_rate_exponential_increment`, `integrated_intensity_draw`) | the source run's stream `(source run_id, "WARMUP", "unit-exponential")` |
| measurement arrivals (`unit_rate_gamma_increment`, `interarrival_shape` = 0.5) | the run's own stream `(E6 run_id, "MEASUREMENT", "unit-gamma")` |
| `run_id`, `request_id`, `arrival_mode` | the E6 run itself |

The E6 run sends the first 2 200 measurement rows of the E3 run (E6 budget 2 200; E3 at 0.75 has
11 000 in the provisional config).

**Refusals** (`request_sequence_sources`, before anything is written): malformed name; no run
with that stage/cell and the same model, mode and seed; a source that itself reuses another
run; a source of another split; a source with fewer measurement attempts or a smaller warm-up
ceiling than the run; a source that is not a MIX run of the same workload.

**Verifier.** `verify_assets` rebuilds the map from the campaign, compares it with
`request_sequence_sources` in the asset manifest, and replays every inventory with the same
map. A changed E6 row is reported as `semantic replay row mismatch … E6-BURST075 …`.

**Tests.** For the six FINAL seeds and both phases: the seven fields above are equal over the
whole E6 budget; E6 rows carry their own `run_id`/`request_id`; measurement increments equal
`unit_increments(E6 run_id, "MEASUREMENT", GAMMA_RENEWAL, 0.5)` and differ from E3's; warm-up
increments and offsets equal E3's; sequences differ between seeds and from E3 at ρ = 0.85 of the
same seed; six refusal cases; a tampered E6 row, a removed map entry and a `family` key in the
bank are each detected by the verifier.

**Points to check.**

1. *Warm-up.* As signed in the E6 note (§3): the E6 warm-up rows are the E3 warm-up rows of the
   same seed and the warm-up arrivals are Poisson with the E3 offsets; only MEASUREMENT uses
   the Gamma stream. Implemented exactly so; the E6 warm-up is therefore byte for byte the E3
   warm-up apart from `run_id`, `request_id` and `arrival_mode`.
2. *Seeds.* E6 exists for the six FINAL seeds. If the signed E3 sizes (rule 7 of the R4.6
   addendum) leave E3 at ρ = 0.75 with fewer than six seeds, the E6 runs of the missing seeds
   have no source and the build refuses; nothing falls back. Which of the two is then changed
   is a decision, not an implementation detail.
3. *Length.* The source must have at least as many measurement attempts and warm-up attempts
   as the E6 run. The floor of E3 at 0.75 is 10 000 completions, so with the signed rules this
   guard cannot fire; it is there for a mis-edited config.

## 3. Loader, builder and verifier for schema 1.3.0 (step 3)

- `load_slice_assets_v4`: reads the five files of a `p1a-slice-v2` slice. Refuses a
  `mix1-weights.json` in the directory, a `family` column in `pool-texts.jsonl`, a
  `labels_sha256` binding, a v1 schema, a cell key that is not `L|split`, a prompt in two cells,
  a repeat subset that is not a prefix of its cell, EMPTY bins that hold prompts.
- `build_assets` dispatches schema 1.3.0 to `_build_assets_v4`; asset manifest schema `2.2.0`
  (v2 fields minus the weight/MIX2/empty-cell fields, plus `slice_mode`, `empty_bins`,
  `request_sequence_sources`). `verify_assets` dispatches on `2.2.0`.
- The v3 functions are not edited, except two places in the shared row generator
  `_iter_attempt_rows_v2`, which take the source run and omit `family` only when the context is
  label-free. `tests/test_nvidia_workload_v2.py` (pinned v3 sequences and digests) passes
  unchanged.

**Deviation from the plan, for your decision.** After tokenizer drops the floor of 64 prompts is
applied to the four MIX1 bins of a served split only (`_drop_bin_prompts_v4`), because the
signed coverage gate of the label-free slice is decided on those bins. The v3 rule applied it to
every bin. In practice the draw already declares a bin EMPTY when any measured split is below
64, so the difference only matters after drops in a bin v4 never serves.

## 4. Label-free packager (step 2)

`analysis/workload/slice_pack_label_free.py` (`run`): no labels argument; draws the slice,
builds the exact-fit candidates, writes the five files, checks them with
`load_slice_assets_v4`, removes the directory on failure. FINAL and vault ids are never printed
(tested). A MIX1 bin below the R3.3 floor: nothing is written, exit 2. A failing R3.12 gate:
the slice is written and the failing marks are printed as a stated limitation.
`fixed_length_run._read_manifest` now also accepts `p1a-slice-v2` (it reads only
`split_of_unit` and the split in the cell key).

Not changed: the exact-fit constants (seven targets, 64 needed per measured split). Campaign v4
uses only the four MIX1 targets in E1.

## 5. CAP-CAL on the label-free workload (step 6, decisions C1–C7)

| # | Implemented as | Test |
|---|---|---|
| C1 | `select_cap_cal_prompt_pool_label_free` (fingerprint `paper1-cap-cal-workload-v3`, rule `UNIFORM_4_MARK_MIX1_LABEL_FREE`, no family in the digest). Used only when the campaign is v4. The old function is untouched and still refuses an L-bin pool without weights. | named-source test; "old default still refuses" |
| C2 | Source run id built from the campaign id: `…-<model>-OPEN-DEV-RHO075-NATURAL_EOS-seed11` (7B), `…-OPEN-DEV-3B-RHO075-…-seed11` (3B). No search, no cross-model source. | K01 sorts first and is not chosen; missing source refuses |
| C3 | ±3 points on the first 1 100 requests and on the whole pool; seed 29 only when seed 11 fails this check; both failing refuses and names both. Mark counts of R0, each probe and DEADLINE-CAL are recorded in `capacity-workload-<model>.json` (`replayed_segments`, evidence schema v2). | boundary 308/1 100 passes, 309 fails; fallback; live probe with fake backend |
| C4 | `v4_estimate_models`: v4-dev → 7B, v4-dev-3b → 3B, a campaign with FINAL runs → `estimate refused: … FINAL uses the DEV calibration`. | through the command: only the 3B files change in the 3B directory; FINAL and union refused |
| C5 | Every pool is resolved before the first model switch; a workload refusal prints `estimate refused: <reason>`, exit 2. Applies to every campaign. | refusing runner: no calibration call, message on stderr |
| C6 | Rows without a split label, rows of another split, rows whose prompt is not TRAIN in the prompt bank: refused (explicit bundle and named source). | five refusal cases, bank cross-check |
| C7 | A v4 scenario freeze puts the SHA-256 of `qualification/capacity-workload-<model>.json` of every frozen model into `raw_file_inventory`; a missing file refuses. The FINAL-equals-DEV comparison now also compares that digest. | freeze candidate test; schema 1.2.0 unchanged |

**Result of the offline mark-share check on the named sources.** The mark sequence of a run
depends only on its run id, so the outcome is already fixed by the configs. Computed on built
v4 assets (synthetic slice; prompt ids will differ with the real slice, mark counts will not):

| Model | Source used | First 1 100 requests (64 / 256 / 1024 / 4096) | Whole pool, 2 200 rows |
|---|---|---|---|
| 7B | seed 11 | 270 / 262 / 267 / 301 | 543 / 555 / 541 / 561 |
| 3B | seed 11 | 260 / 282 / 282 / 276 | 526 / 551 / 571 / 552 |

Both pass on seed 11; the seed-29 fallback is not needed. Largest deviation: 7B, mark 4096 in
the DEADLINE-CAL segment, 27.4 % (limit 28 %). This is the offline check, not the P3 dry run
itself.

**Consequences of C4 and C7 that were not in the decision text.**

1. *No command computes the ETA of the FINAL campaign any more.* `estimate` was also the
   command that produced `eta_estimate` (and the budget check) from the calibration. With C4 it
   refuses v4-final and v4-main, so the FINAL campaign — the expensive one — has no ETA from the
   tool. The earlier test that drove `estimate` on the union config was replaced by a refusal
   test (the old behaviour is no longer reachable). An ETA-only path that reads the copied DEV
   calibration is needed before P6; not designed here.
2. *Three files per model must now be copied verbatim into the FINAL directory* (capacity,
   deadline-cal, capacity-workload); otherwise the FINAL freeze refuses.
3. *Explicit `cap_cal` bundles are still accepted for v4* when every row is labelled TRAIN and
   all checks pass (C6 as worded). If the named source should be the only source, say so and I
   will refuse explicit bundles for 1.3.0.

## 6. Verification

Verified by running (worktree, Python 3.12, `PYTHONPATH=src`):

| Command (pytest -q, files) | State | Result |
|---|---|---|
| `tests/test_nvidia_workload_v4.py tests/test_nvidia_v4_cap_cal_label_free.py` | `dde2b62` | 44 passed |
| `tests/test_nvidia_v4_cap_cal_label_free.py tests/test_cap_cal_construct_validity.py tests/test_nvidia_v4_freeze_estimate_e2e.py tests/test_nvidia_v4_dev_7b_copy_check.py tests/test_nvidia_v4_execution_gates.py tests/test_nvidia_calibration.py tests/test_nvidia_release.py tests/test_nvidia_remediation_audit.py tests/test_m4_2_adversarial_challenger.py tests/test_cli.py tests/test_nvidia_operator_workflow.py` | sources of `dde2b62` (before the last two test edits) | 254 passed, 0 failed (739 s) |
| `tests/test_nvidia_workload_v2.py tests/test_nvidia_workload.py tests/test_nvidia_workload_v4.py tests/test_nvidia_gamma_renewal.py tests/test_nvidia_release.py tests/test_nvidia_contract_v4.py tests/test_nvidia_contract_v4_rules.py` | `9795556` | 186 passed (v3 pinned sequences and digests unchanged) |
| `tests/analysis/workload/test_slice_pack_label_free.py test_slice_pack.py test_fixed_length_run.py test_slice_label_free.py` | `8956b04` | 44 passed |

`ruff check` passes on every file changed in these steps; `git diff --check` is clean; the
release hashes were re-synced after each change of a tracked source. `ruff check src` reports
four findings in `src/paper1/nvidia_qualification.py`, a file these steps did not touch.

**Not run:** the full suite (planned after step 8; the last full run is `59d843b`, 3 468
passed / 15 failed = baseline set, before these steps), the 15 Mac/MLX files, `graphify update`
status is given in the chat message.

Inferred from reading code, not run: the production path of `estimate` with real probes
(`_build_production_estimate_probes` with `models` and the label-free campaign id) — the tests
use hook runners and the probe class directly; the freeze of a FINAL directory with copied
`capacity-workload` files end to end.

## 7. Not done

- Step 8: collect end to end with a real v4 config (gates i and ii, sealed 3B digest, an E6 run
  through collect, the accepting FINAL freeze).
- The `build-assets-v3` command, `recount-slice` and `workload_assets_v2_status` in
  `nvidia_release.py` accept only schema 1.2.0 / manifest 2.1.0. A v4 asset tree can be built
  through `build_assets` (tests) but not through the command, and the engine recount cannot
  read it yet. Needed before the P3 dry run and the two-pass image build.
- `audit_slice.py` has no label-free branch.
- The host-change CAP-CAL command (R4.12, before P6); the FINAL ETA path (§5).
- The real slice: needs the two-pass image build and the engine recount (approval in chat).
- Full suite against the baseline and `graphify update .` (after step 8).
