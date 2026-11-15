# Paper 1 — spec v4: reading of the release, pod-init and pass-1 recount path for campaign v4

- **Date:** 2026-11-15
- **Status:** READING REPORT for review, before any change. No code is changed by this document.
- **Method:** read by the author on `7534f99`: `environment/nvidia/prepare-operator-inputs.py`
  (`init_campaign`, `:826-1080`), `environment/nvidia/build-release.sh` (`:85-135`),
  `src/paper1/nvidia_release.py` (`:286-345`, `:2177-2300`, `:2668-2700`, `:3085-3110`,
  `:3338-3360`), `analysis/workload/pool_build.py:87-93`, the S7 plan §2.2. Nothing was run for
  this document; no Docker command completed (see §4).

## 1. What a v4 campaign meets on the pod today

1. **`init-campaign` does not know v4.** The campaign id is matched against two literal lists
   (v3 ids, v2 ids; `prepare-operator-inputs.py:890-902`). A v4 id is in neither, so the
   function takes the last branch (`:1078-1086`): it copies the given `workload_root` into the
   campaign as it is. With the default operator inputs that is the v1/v2 synthetic asset tree.
   Nothing refuses. A v4 campaign initialised today would start on a workload that is not its
   own; the first refusal would come later (unknown run ids at schedule freeze or collect), not
   at init.
2. **The v3 branch cannot be reused as it is.** It requires `mix1-weights.json` in the shipped
   slice (`:985-988`) and compares the pod build with the shipped manifest on
   `mix1_weights_sha256`, `mix2_weights_sha256`, `empty_cells`, `mix2_status`,
   `mix2_blocked_run_ids` (`:776-788`). A label-free tree has none of these keys; its
   campaign-independent keys are `prompt_bank_v2_sha256`, `slice_bindings`, `slice_mode`,
   `empty_bins`, the drop lists, `dropped_prompts`, `tokenizer_equivalent`.
3. **The release descriptor has no v4 entry.** `REQUIRED_RELEASE_SOURCE_FILES` lists the v1,
   v2 and v3 configs; the four v4 configs are not tracked, so they are not staged into the
   image context and `release.json` does not bind their digests. `phase_campaigns_v3` accepts
   only the four v3 ids (an extra key is an error). `expected_workload_assets_v2_block` takes
   `attempt_counts` from the v3 configs whatever tree is shipped.
4. **One shipped tree, one slice.** `environment/nvidia/release-assets-v2/` holds exactly one
   built tree. If it becomes a v4 (label-free) tree, every v3 campaign refuses at init (no
   weights file); if it stays v3, no v4 campaign can be reproduced. v3 was never run on a GPU.
5. **No v4 pilot config** (S8, as agreed in Q8).

## 2. What pass 1 can and cannot do today

The signed plan (S7 plan §2.2): pass-1 image with the `AWAITING_SLICE` placeholder → engine
recount of the P1A pool inside that image → label-free slice from the recounted lengths →
pass-2 image with the real slice.

1. **The pass-1 build itself works as before**: with the placeholder, `build-release.sh` skips
   the tokenizer gate and exports an OCI archive. It does **not** load the image into the
   Docker daemon (the `--load` build is inside the non-placeholder branch, `:100-112`), so
   nothing can be run in it without one more `docker buildx build --load` of the same context.
2. **There is no tool that recounts the P1A pool in the image.** `recount-slice` recounts the
   prompt bank of a *built asset tree*; with the placeholder there is no bank. The pool is a
   parquet file outside the release; reading it needs `pyarrow`, which the image is not known
   to contain (not checked). The Mac-side counter (`pool_build.qwen_count_tokens`) is the same
   function over a local snapshot, not the in-image tokenizer.
3. **There is no input for recounted lengths.** `draw_slice_label_free` and
   `slice_pack_label_free` take `l_tokens` from the pool records. DR-3 R3.2 defines eligibility
   by the engine-recounted length, so the draw needs either a recounted-lengths file bound by
   its SHA-256 in the slice manifest, or a re-sealed pool. Neither exists.
4. **Vault rule.** Mounting the whole pool into a container would put vault rows inside it.
   Only P1A rows may be exported (ids taken from `P1A.json`), FINAL rows included but never
   printed.

So approving the pass-1 build today yields an image and nothing else: steps 2 and 3 of the
plan have no tool.

## 3. Proposals (each needs a decision; none is implemented)

| # | Question | Proposal | Why |
|---|---|---|---|
| P1 | How are P1A lengths recounted in the image? | A new command `recount-pool` in `paper1.nvidia_commands` (ships in the image; stdlib JSON only): input a JSONL of `{unit_id, text}` for P1A ids exported on the Mac by a small `analysis/workload` tool (row filter on `P1A.json`), output `{unit_id, l_tokens_engine}` plus a manifest (probe R1 as in `recount-slice`, tokenizer file digests, image id, input SHA-256, counts of equal / changed / bin-changing lengths; no text, no ids printed). Run with `--network none`, input mounted read-only. | Finding 2.2 and 2.4. Reuses the R1 probe and the provenance block of the existing gate. |
| P2 | How do recounted lengths enter the draw? | `slice_pack_label_free run --engine-lengths <file>`: the file must cover every P1A id exactly; `l_tokens` of each record is replaced by the engine value before the draw; the slice manifest binds the file's SHA-256 and the recount manifest's SHA-256 (two new binding keys, so a new slice schema value or an `extra` block — to decide); `pool-texts.jsonl` carries the engine length. Without the flag the tool keeps today's behaviour and marks the slice `lengths: "POOL_MAC_SIDE"`, which the asset builder refuses for a real (non-synthetic) tokenizer label. | Finding 2.3. The pool stays sealed; the correction is a bound, auditable input. `audit_slice` re-derives with the same file. |
| P3 | Is the pass-1 image loaded? | Run pass 1 through `build-release.sh` unchanged, then one extra `docker buildx build --load` of the same staged context (the script's own pattern), and require the loaded id to equal the exported id before `recount-pool` runs. No change to the script for pass 1. | Finding 2.1; ruling R24 already defines this check. |
| P4 | Which tree does the release ship once the slice exists? | The label-free tree built from `nvidia-campaign-v4-main` (all 109 runs), replacing the placeholder; v3 campaigns then refuse at init with an explicit message. | Finding 1.4. v3 was never run; two trees would need two gates. |
| P5 | Release blocks for v4. | Track the four v4 configs (plus the v4 pilot config when S8 defines it) as release sources; a sibling block `phase_campaigns_v4` keyed by campaign id (v4 has two DEVELOPMENT campaigns, so the phase-keyed shape of v3 does not fit); `attempt_counts` from the v4 configs when the shipped manifest is 2.2.0. | Finding 1.3. |
| P6 | `init-campaign` for v4. | A v4 branch: requires `ASSETS_BUILT` with manifest 2.2.0; rebuilds the campaign's tree from the shipped `slice/` with the shipped drop lists; reproduction check on the label-free keys of 1.2 (inventory digests only for the campaign the tree was built from); an unknown campaign id with schema 1.3.0 never falls through to the copy branch. | Findings 1.1–1.2. The fall-through is the one item here that can silently put a wrong workload under a v4 campaign. |
| P7 | The FINAL config is `PROVISIONAL` until the signed E3 sizes exist. | The tree shipped for the pilot and DEV is built from the main config with the provisional sizes; after the sizes are signed, the config, the tree and the image are rebuilt (a new release), and the prefix property (S7 report §1) is what guarantees that the DEV rows do not change. State this in the runbook; no code. | Order A; S6 decision on PROVISIONAL. |

Order proposed: P1–P3 before the pass-1 build is used (they are what pass 1 is for); P4–P6
before the pass-2 build; P5's pilot entry with S8.

## 4. State of the machine when the pass-1 build was attempted (2026-11-15, 23:55)

- `docker version` did not answer within 20 s (the Docker backend process was running).
- `settings-store.json` of Docker Desktop has no Rosetta, disk-size or memory key set (read
  only; defaults may apply).
- Free space on the data volume was 8.9 GiB. `/private/tmp` held 168 `p1-pytest-*` directories
  (pytest `--basetemp` of this project since 2026-11-13; a full-suite run leaves about 15 GB).
  The 20 created in this session were removed (22 GiB freed, 31 GiB free afterwards). The other
  148 were not touched.
- Nothing was pulled, built or run.

## 5. Not verified

- Whether the image contains `pyarrow` or any JSON-lines tooling beyond the standard library.
- The size of the base image and of the build cache; the 100 GB figure is the reviewer's.
- Every statement of §1–2 is read from code; none was exercised.
