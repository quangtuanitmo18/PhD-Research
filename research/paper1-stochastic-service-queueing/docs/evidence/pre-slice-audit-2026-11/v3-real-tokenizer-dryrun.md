# Task 12 release path: dry run with the real Qwen2.5 tokenizers (2026-11-12)

Engineering smoke test only. This is not scientific evidence. The slice is synthetic: random English
words with fake pool, label and cluster bindings. No commits, no tracked-file edits, no Docker, no GPU
and no downloads.

## Verdict

| Step | Result |
|---|---|
| 1. Read the help and the slice contract | PASS |
| 2. Build a synthetic seven-bin slice with real counts | PASS (61.5 s) |
| 3. `build-assets-v3` (v3 main config, real snapshots) | PASS (exit 0, 5.5 s, 499 MB) |
| 4. `recount-slice` | PASS (exit 0, verdict PASS, probe 29/39 and template sha match, exact-match 1.0, 0 pending drops, 10.2 s) |
| 5. `verify_assets` on the built tree | PASS through the release-path verifier (`_verify_built_assets_v2_tree`: `[]`). The generic `verify_assets` and `_load_verified_asset_manifest` FAIL on the shipped tree only because of `slice/`; see B1. Without `slice/`, `verify_assets` is ok (24.7 s, full real-tokenizer replay). |
| 6. Pod-style `init_campaign` for `nvidia-campaign-v3-pilot` | PASS (all 9 `_V3_REPRODUCED_KEYS` match; pilot `mix2_status = NOT_REQUIRED`; `verify_assets` on the pod workload is ok, 19.0 s) |

## Important: which code was tested

At 20:23:16 (+0300) a different session switched the worktree
`/Users/quangtuan/Workspace/University/PhD/.worktrees/paper1-workload-pool` from
`feature/paper1-workload-pool` (9f0038f) to `feature/paper1-slice-tooling` (c833023, per the reflog).
On that branch `src/paper1/nvidia_commands.py` has no `build_release_assets_v3`. I did not touch the
checkout. Instead I exported the commit with
`git archive 9f0038f . | tar -x -C <scratch>/tree` (41 MB) and ran every step from that
read-only export.

The untracked tokenizer snapshots came from
`<worktree>/research/paper1-stochastic-service-queueing/environment/nvidia/release-assets-v1/snapshots/{main7b,external3b}`.
They are byte-identical, by sha256, to the tracked
`inputs/upstream/qwen2.5-{7b,3b}-instruct-*-tokenizer` dirs that `init_campaign` uses.

All results below are for commit **9f0038f**.

## Environment

- Python: `/Users/quangtuan/Workspace/University/PhD/research/paper1-stochastic-service-queueing/.venv-workload/bin/python`
- Variables: `PYTHONPATH=src:.`, `HF_HUB_OFFLINE=1`, `PYTHONDONTWRITEBYTECODE=1`
- Libraries (from the recount manifest): transformers 5.17.0, tokenizers 0.23.2, jinja2 3.1.6. PyTorch is absent; only the tokenizers are used.
- Scratch root: `S=/private/tmp/claude-502/-Users-quangtuan-Workspace-University-PhD/1bc23b24-616d-438b-b363-20975f3db52f/scratchpad/v3-dryrun`
- Snapshot root: `SNAP=<worktree>/research/paper1-stochastic-service-queueing/environment/nvidia/release-assets-v1/snapshots`
- Working directory: `$S/tree` (the export of 9f0038f)

## Step 2: synthetic slice (`$S/scripts/make_slice.py`)

**Cells**
- 5 families (F1–F5) × 7 L bins (`analysis.workload.slice_p1a.L_BINS`) × 4 splits.
- Prompts per cell: TRAIN, SELECTION and FINAL 64 each; WARMUP 8.
- 7,000 pool texts in total.
- Each text is random words from a 48-word English vocabulary. Every text is distinct.
- `l_tokens = count_chat_input_tokens(tok, text)`, with `tok = AutoTokenizer.from_pretrained(main7b, local_files_only=True, trust_remote_code=False)`.

**Exact-fit entries**
- For each target L and each split: `needed` 64 + `reserve` 7 = 71 entries.
- Total: 1,988 entries.
- Built with `analysis.workload.exact_fit.fit_entry(target, sources, real_counter, max_candidates=400)`.
- Sources are that split's synthetic P1A prompts (same bin first), rotated by one per entry, so the `source_unit_ids` are distinct.

**Slice files**
- Written with the test helper `tests.test_nvidia_workload_v2.make_slice_dir`.
- `mix1-weights` uses equal weights (0.2) over the five families at the four marks.
- The bindings are fake: `pool_manifest`, `labels` and `clusters` are set to 2…, 3… and 4….

**Tokenizer probe:** `count("") = 29`, pinned sentence = 39.

**Timing:** 61.5 s wall in total.
- Pool texts: 24.6 s.
- Exact fit: 35.7 s, 36,460 tokenizer calls.

**Size:** 63 MB (`pool-texts.jsonl` 51 MB, `fixed-length.json` 14 MB). The slice was deleted afterwards because a copy is shipped inside the tree.

**Generator problems along the way (my own data bugs, not repo bugs):**
- First try: every text started with a "Request <unit_id>:" prefix of about 15 tokens. Exact fit for target 32, which needs only 3 content tokens over the 29-token overhead, could not succeed from any start, and each entry burned its 20,000-call budget. I killed the run after 10 minutes.
- Second try: two random short bin-32 texts collided.

## Step 3: build-assets-v3

Command:

```
python -m paper1.nvidia_commands build-assets-v3 --config configs/nvidia-campaign-v3-main.toml \
  --slice-dir $S/slicegen/slice --snapshots main7b=$SNAP/main7b external3b=$SNAP/external3b \
  --out $S/release-assets-v2
```

**Result**
- Exit 0, 5.50 s wall.
- `manifest_sha256` = `1e579b65f2d9ee42ba9d60e2bb41953d05912ea1032adede6920dc382b8298f1`.
- My first attempt passed relative `../` paths and exited 2 after 1.4 s; see B2.

**Manifest checks**
- `schema_version`: 2.1.0
- `mix2_status`: BLOCKED_UNTIL_WEIGHTS
- `mix2_weights_sha256`: null
- `mix2_blocked_run_ids`: non-empty (the E3-MIX2 runs)
- `tokenizer_label`: qwen2.5-local-tokenizer-v1
- `tokenizer_validation`: LOCAL_TOKENIZER_INPUTS_CHECKED
- `tokenizer_equivalent`: true
- `empty_cells`: []
- `dropped_*`: empty
- `prompt_bank_v2_sha256`: `42aa3115…0cb6`
- `attempt_counts.MEASUREMENT`: 541,200 (closed 316,800, open 224,400)
- `WARMUP_POTENTIAL`: 81,840

**Tree contents** (499 MB in total):

| File | Size | Rows |
|---|---|---|
| `prompt-bank-v2.jsonl` | 64 MB | 8,988 (7,000 p1a-v1 + 1,988 exact-fit) |
| `measurement-closed-inventory.jsonl` | 138 MB | 316,800 |
| `measurement-open-skeleton.jsonl` | 114 MB | 224,400 |
| `warmup-closed-inventory.jsonl` | 25 MB | 63,360 |
| `warmup-open-skeleton.jsonl` | 9.1 MB | 18,480 |
| `workloads/slice/` | 63 MB | |
| `slice/` | 63 MB | |
| `snapshots/{main7b,external3b}` | | |
| `source/` | | |

Bank rows by split: TRAIN, SELECTION and FINAL 2,737 each; WARMUP 777.

**Observation:** the build took 5.5 s, so it does not recount each bank row with the tokenizer. It
trusts the slice's `l_tokens` and exact-fit targets. Recounting is left to `recount-slice` and to the
`verify_assets` replay. This matches the R0–R4 design, and both checks confirm the counts here.

## Step 4: recount-slice

Command:

```
python -m paper1.nvidia_commands recount-slice --assets $S/release-assets-v2 \
  --snapshot $SNAP/main7b --out $S/recount-manifest.json --image-id dryrun
```

**Result:** exit 0, 10.16 s wall, verdict PASS. Manifest sha256 `6c85884b…544c`, kept at
`$S/recount-manifest.json`.

**Probe**
- `empty_content_tokens`: 29 / 29, passed
- `pinned_sentence_tokens`: 39 / 39, passed
- `chat_template_sha256`: `cd8e9439…527f`, passed
- `tokenizer_file_sha256`: all four pinned files match
- `probe.passed`: true

**Recount**
- total 8,988; exact_match 8,988; `exact_match_rate` 1.0
- `delta_histogram`: {"0": 8988}
- `leaves_bin_per_cell`: {}
- `exact_fit_mismatch_per_block`: {}
- `entered_other_bin`: {}
- pending drops: 0; pending FINAL drops: 0

**Thresholds:** r4a false, r4b false, r4c cells [], r4c blocks [].

## Step 5: verify_assets

Script: `$S/scripts/verify_and_init.py` (step 5) and `$S/scripts/verify5b.py`.

Results:

1. My first call, `verify_assets(manifest, snapshot_paths=<LOCAL_TOKENIZER_SNAPSHOT paths built as init_campaign does>)`, returned ok False with "snapshot_paths may provide only explicit synthetic fixture adapters". This is my misuse, not a bug: `snapshot_paths` is only for synthetic adapters, and real verification reads the retained `snapshots/` in the tree. The task's suggestion to "build snapshot_paths as init_campaign does" does not apply to `verify_assets`.
2. `verify_assets(_load_manifest(tree))` with no adapters returned ok False after 24.1 s. Its only error was `missing or unexpected inventory file`, caused by the six `slice/*` files, which are not in `files`; see B1.
3. `_load_verified_asset_manifest(tree)` raised the same ValueError.
4. On a hardlinked copy without `slice/`, `verify_assets` returned ok True with no errors (24.7 s, a full semantic replay including the 7B and 3B bank recount), and `_load_verified_asset_manifest` returned ok.
5. On the shipped tree:
   - `workload_assets_v2_status` = ASSETS_BUILT
   - `_verify_built_assets_v2_tree` = [] (0.3 s); this is the verifier the release path uses.

## Step 6: pod-style reproduction

I replaced the export's `environment/nvidia/release-assets-v2` placeholder with a hardlinked copy of
the built tree. Then I called the following, with the real bundle tokenizers from
`inputs/upstream/...` and no synthetic adapters:

```
prepare-operator-inputs.py:init_campaign(campaign_id="nvidia-campaign-v3-pilot",
    root=$S/campaigns, workload_root=$S/absent-workload,
    release_path=<export>/environment/nvidia/release.json)
```

**Result:** returned in 1.5 s (2.1 s wall).

**`_V3_REPRODUCED_KEYS`:** all 9 match the shipped tree:
- `prompt_bank_v2_sha256`
- `slice_bindings`
- `mix1_weights_sha256`
- `mix2_weights_sha256`
- `empty_cells`
- `dropped_prompt_ids`
- `dropped_prompt_ids_final`
- `dropped_prompts`
- `tokenizer_equivalent`

**Pilot workload:**
- `mix2_status` = NOT_REQUIRED
- `mix2_blocked_run_ids` = []
- `campaign.json` `campaign_id` = nvidia-campaign-v3-pilot
- Size: 156 MB

**`verify_assets` on the pod-built workload:** ok True, no errors, 19.0 s.

Afterwards I deleted the pod-built workload and restored the placeholder in the export.

## Bugs and findings

**B1 (medium, latent).** The shipped `release-assets-v2` tree fails the generic asset verifiers.

- Where: `src/paper1/nvidia_commands.py:5810-5816` (9f0038f), inside `build_release_assets_v3`.
- What happens: the function copies `workloads/slice/*` to `<out>/slice/` after `build_assets` has written `manifest.json`. `files` therefore does not list `slice/*`.
- Effect: `nvidia_workload._verify_file_inventory` (`nvidia_workload.py:3094`), used by `verify_assets` (`:2099`) and `_load_verified_asset_manifest` (`nvidia_commands.py:3876-3880`), reports "missing or unexpected inventory file" for the shipped tree.
- Today's impact: the release path uses `_verify_built_assets_v2_tree` (`nvidia_release.py:2228`), which skips `slice/`, and the pod rebuilds into `campaigns/<cid>/workload`. Nothing in `src/` or `environment/nvidia` currently runs the generic verifier on `release-assets-v2`, so this is a trap for any future caller (for example `--asset-root environment/nvidia/release-assets-v2` or an operator check).
- Suggested fix, either of:
  - Let `_verify_file_inventory` / `verify_assets` ignore `slice/` for schema 2.1.0 only when it is byte-identical to `workloads/slice/` (reuse `_verify_built_assets_v2_tree`'s check).
  - Or document in `OPERATOR_HANDOFF.md` and the `verify_assets` docstring that the shipped tree is checked only by `_verify_built_assets_v2_tree`, and add a regression test that pins this.

**B2 (low, UX).** The `build-assets-v3` CLI rejects relative paths that contain `..` with an unhelpful message.

- Message: "build-assets-v3 refused: parent traversal is not allowed" (exit 2).
- Command that triggered it: `--slice-dir ../slicegen/slice --out ../release-assets-v2`.
- Source: `nvidia_release.py:28-30` / `engine_event_source.py:59` `_open_directory`.
- The message does not say which argument was refused. Absolute paths work.
- Suggested fix: resolve the CLI path arguments, or name the offending argument in the error, at `nvidia_commands.py` around lines 6404-6419.

**N1 (note, not a code bug).** `verify_assets(snapshot_paths=...)` accepts only `SYNTHETIC_FIXTURE` adapters (`nvidia_workload.py:2478`). Real-snapshot verification has to call `verify_assets(manifest)` with no adapters.

**N2 (process).** Another session switched the shared worktree's branch during this run (see "Important: which code was tested" above). Anyone running against "the worktree" now gets `feature/paper1-slice-tooling`, which has no Task 12 code.

**Not verified**
- `--dropped-from` (the exit-3 R3 loop) with real tokenizers.
- `build-release.sh` / an in-image recount; no Docker was run.
- Transformers versions other than 5.17.0.
- Real (non-synthetic) slice text.

## Artifacts kept

All under `$S`:

- `release-assets-v2/` (499 MB)
- `recount-manifest.json`
- `scripts/`
- Logs: `make_slice.log`, `build.log`, `recount.log`, `verify.log`, `verify5b.log`, `init.log`
- `tree/` (the 9f0038f export, 41 MB)

The slice and the pod workload copies were deleted. Total is about 540 MB.
