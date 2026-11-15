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

## 6. Decisions (researcher, chat, 2026-11-16; text prepared in the review session)

- **P1 accepted, two conditions.** (a) `recount-pool` uses the exact counting function of
  `recount-slice` / the tokenizer gate R0–R4 (same chat-template handling, same R1 probe), so
  that the gate of pass 2 reproduces the pass-1 lengths. (b) The exported `{unit_id, text}`
  JSONL contains FINAL texts and is handled like the pool: untracked location, SHA-256 in the
  recount manifest, mounted read-only with `--network none`, no ids or texts printed, deleted
  (or sealed like a vault) after the recount.
- **P2 accepted.** The two binding keys (engine-lengths file SHA-256, recount manifest SHA-256)
  are required keys of `p1a-slice-v2` (unreleased schema); no `extra` block and no new schema
  value. Split membership is unchanged (R3.2); only L-bin membership follows the engine lengths.
- **P3 accepted.** One extra `buildx --load` of the same staged context; the loaded id must
  equal the exported id (R24). The script is not changed.
- **P4–P6 accepted for pass 2.** P6's refusal of an unknown 1.3.0 campaign falling through to
  the copy branch is mandatory.
- **P7 accepted**, with this consequence for the runbook: the pilot uses the pass-2 image
  (provisional E3 sizes); after the signed sample-size record, config + tree + image are
  rebuilt (**pass 3**) and rental 2 uses pass 3. Pass 3 may differ from pass 2 only in the v4
  config(s) and the asset tree; this is proved with a diff of the release source list.

## 7. P1–P3 as implemented (2026-11-16)

| Item | Where | Notes |
|---|---|---|
| Host export | `analysis/workload/engine_lengths.py export` | P1A ids only (row filter); write-once; refuses a path inside the repository that is not git-ignored; prints the SHA-256 and the row count, nothing else |
| In-image count | `paper1ctl recount-pool --input --snapshot --out-dir [--image-id]` (`src/paper1/nvidia_commands.py`, `recount_pool`) | `count_chat_input_tokens` on the tokenizer loaded by `_load_recount_tokenizer`, R1 probe by `_recount_probe` with `_default_probe_expectations` — the three functions `recount-slice` uses. Writes `recount-pool-manifest.json` (input SHA-256, row count, lengths SHA-256, image id, tokenizer provenance, library versions, probe, verdict) and, only when the probe passes, `engine-lengths.jsonl`. Exit 0 PASS, 2 STOP_R1, 4 refused input. Standard library only; no id or text is printed or written to the manifest |
| Reader and comparison | `load_engine_lengths`, `compare_lengths` (same module) | manifest must be a PASS that binds the lengths file; lengths must cover the P1A ids exactly; comparison with the pool lengths as counts (equal, changed, bin moves) |
| Draw and pack | `slice_pack_label_free run --engine-lengths --recount-manifest` (both required) | each record's `l_tokens` is replaced by the engine length before the draw; `pool-texts.jsonl` carries the engine length; the manifest binds both files and records the comparison counts and the image id under `engine_lengths` |
| Schema | `BINDING_KEYS_V2` (slice), `_SLICE_BINDING_KEYS_V4` (loader, asset manifest `slice_bindings`) | five required keys; a slice without the two new ones is refused by the writer, the loader and the audit |
| Audit | `audit_slice(..., engine_lengths_path, recount_manifest_path)` | required for a label-free slice; bindings and re-derivation use the engine lengths; bin membership by the engine length must hold; a difference between the host-side counter and the engine is reported as an open item, not a failure |

Chain test (`tests/test_nvidia_recount_pool.py`, synthetic pool, word-counting tokenizer):
export → `recount-pool` → pack → asset tree → `recount-slice` gives exact-match rate 1.0 and no
pending drop; prompts that the pool placed on a bin edge and the engine counts one token longer
are absent from the slice; `split_of_unit` is identical with pool and engine lengths.

### 7.1 Pass-1 procedure (P3), nothing of it run yet

All on the Mac, from the project directory; `<ctx>`, `<out>`, `<private>` are new directories
outside the repository.

1. Pull the base image by digest (approved): `docker pull --platform linux/amd64
   vllm/vllm-openai@sha256:9c210e2d…72c2a1`. The build runs with `--pull=false`.
2. `environment/nvidia/build-release.sh --stage-only <ctx>` — the staged context that step 4
   re-uses.
3. `environment/nvidia/build-release.sh --out-dir <out>` — the pass-1 build (placeholder, the
   tokenizer gate is skipped); writes `<out>/image.iid` and the OCI archive.
4. `docker buildx build --platform linux/amd64 --pull=false --file
   <ctx>/environment/nvidia/Dockerfile --tag paper1-nvidia-harness:0.1.0 --iidfile
   <out>/image-loaded.iid --load <ctx>`; stop unless `image-loaded.iid` equals `image.iid`.
5. `python -m analysis.workload.engine_lengths export --pool … --partitions-dir … --out
   <private>/p1a-texts.jsonl`.
6. `docker run --rm --network none -e TRANSFORMERS_OFFLINE=1 -e HF_HUB_OFFLINE=1 -v
   <private>:/in:ro -v <out>/recount:/out <image id> sh -c '"${PAPER1_UPSTREAM_PYTHON}" -m
   paper1.nvidia_commands recount-pool --input /in/p1a-texts.jsonl --snapshot
   /opt/paper1/inputs/upstream/qwen2.5-7b-instruct-a09a3545-tokenizer --out-dir /out --image-id
   "$1"' sh <image id>` (the form `build-release.sh` uses for `recount-slice`).
7. Check `input_sha256` of the manifest against the export; delete `<private>/p1a-texts.jsonl`.
8. `slice_pack_label_free run … --engine-lengths <out>/recount/engine-lengths.jsonl
   --recount-manifest <out>/recount/recount-pool-manifest.json --count-tokens-snapshot …`;
   then `audit_slice`; report R3.3, R3.12, the bin moves and the ±3-point mark check.

**Found while writing this, not covered by the approval of 2026-11-15:**

- The Dockerfile also copies from `ghcr.io/astral-sh/uv:0.6.6` (a second image, by tag, not by
  digest), and the build installs the harness environment, which downloads Python packages.
  The approval names only the vLLM base image. Both are downloads and need a yes.
- Steps 2 and 3 stage the context twice (the script deletes its own temporary context); the
  R24 comparison in step 4 is what shows the two contexts built the same image.
- Step 8 needs `transformers` on the Mac for the exact-fit candidates (`.venv-workload`, as in
  the operator handoff); whether that environment is intact was not checked.

## 8. Decisions on the pass-1 downloads and length source (researcher, chat, 2026-11-16)

P1–P3 accepted at `743954f`.

- **uv image:** approved, pinned by digest like the vLLM base. `docker buildx imagetools inspect
  ghcr.io/astral-sh/uv:0.6.6` (2026-11-16) gives the index digest
  `sha256:031ddbc79275e351a43cbb66f64d8cd314cc78c3878898f4ab4f147b092e8e2d` (linux/amd64
  manifest `sha256:155de41f…c668a`). The Dockerfile line is now
  `COPY --from=ghcr.io/astral-sh/uv:0.6.6@sha256:031ddbc7…8e2d`; `verify_dockerfile_contract`
  refuses a tag-only or different digest (`DOCKERFILE_UV_IMAGE_NOT_PINNED_BY_DIGEST`); the build
  receipt records `uv_image_ref` and `uv_image_digest`.
- **Python packages during the build:** approved (`uv sync --frozen` from `uv.lock`, hashes per
  package).
- **`.venv-workload`:** `transformers` must import before the slice step. Checked 2026-11-16 in
  the main checkout: Python 3.12.14, transformers 5.17.0, pyarrow 26.0.1. It is used only to
  make the exact-fit prompts.
- **Length source:** bin eligibility uses the `recount-pool` lengths only. The slice manifest
  now carries the required key `lengths_source = "ENGINE"`; the loader refuses any other value.
- **Scope of the run:** the procedure of §7.1 (pull base by digest, build, load, recount-pool
  with `--network none` and read-only input, draw slice, `audit_slice`, report R3.3 / R3.12,
  counts of length and bin changes, the ±3-point mark check). No push, no pass 2.

Docker at the time of the run (read by the author, 2026-11-16): client and server 29.4.0,
`linux/aarch64`, 10 CPUs, 7.75 GiB memory, buildx `linux/amd64` available, 282 GiB free on
the data volume. The Rosetta setting could not be read (no key in `settings-store.json`); if
it is off the amd64 image runs under QEMU.

Additions to §7.1: step 1 also resolves the uv image by digest during the build (no separate
pull needed); the build installs the harness environment from `uv.lock`.

## 9. Pass-1 build stopped at step 1: the pinned vLLM base digests are not on the registry

Run by the author on 2026-11-16 (metadata queries and one failed pull; nothing was downloaded,
built or run).

| Query | Result |
|---|---|
| `docker pull --platform linux/amd64 vllm/vllm-openai@sha256:9c210e2d…72c2a1` (the digest in the Dockerfile `FROM`, `PINNED_BASE_IMAGE_DIGEST`, and in the approval text) | `not found` |
| `docker buildx imagetools inspect vllm/vllm-openai@sha256:8c645a33…4dc9` (`PINNED_BASE_IMAGE_INDEX_DIGEST`) | `not found` |
| `docker buildx imagetools inspect vllm/vllm-openai:v0.25.0` | index `sha256:fc56161ee42a011aeee78b65d0a81b6683c7d04402fd40503d14d4d6c98f07cb`; linux/amd64 `sha256:e1c1ff1af9a15921bfa11d1d95047258c1797392cdbfa296e7639da446b23f97`; linux/arm64 `sha256:2f726db9…1286` |

What is known and what is not:

- The two pinned digests entered the repository in commit `100433f` (2026-10-31). They appear in
  the tokenizer-gate record (2026-11-11, step A1) and in the labelling-pod runbook, always as
  a value to use. No evidence bundle in `docs/evidence/` records a pull or a run of that
  digest (searched by the digest string). No image of this release was ever built.
- Not known: whether the digests were once valid and the tag was re-pushed, or were never
  valid. The registry query alone cannot tell.
- Consequence: with `--pull=false` and a `FROM …@sha256:9c210e…` the build cannot start. The
  descriptor (`release.json`: `upstream_index_digest`, `docker_index_digest`,
  `docker_linux_amd64_digest`, `dockerfile_from_digest`) binds the same two values.

Not done, because it needs a decision: replacing the pinned digests changes pinned source
digests of the release (guardrail 5) and is outside the approval, which names the old digest.
Before any replacement the image behind the tag has to be shown to be the vLLM the release
assumes: `PINNED_VLLM_VERSION` 0.25.0, commit `702f4814…`, the source manifest SHA-256, and
the admission patch applying cleanly — the patch step of the Dockerfile checks the last one
during the build; the commit can be read from the image's `vllm` package metadata after a
pull.

## 10. Verification of the image behind `vllm/vllm-openai:v0.25.0` (2026-11-16): stopped, two of three checks do not hold as stated

Approved and done: one pull of `vllm/vllm-openai@sha256:e1c1ff1af9a15921bfa11d1d95047258c1797392cdbfa296e7639da446b23f97`
(linux/amd64, 27.8 GB, kept locally). Every check below ran in that image with
`--network none` and read-only mounts, on the CPU, without importing `vllm`. **Nothing in the
repository was changed**: the old digests are still pinned.

| # | Check asked | Result | Evidence |
|---|---|---|---|
| 1 | version is 0.25.0 | **holds** | package metadata `vllm 0.25.0`; `vllm/_version.py`: `__version__ = '0.25.0'` (read from the files; `import vllm` was not run) |
| 2 | vLLM commit `702f4814…` | **does not hold as stated; the shipped files are identical** | `vllm/_version.py`: `__commit_id__ = 'gdd10e03f9'`, i.e. the wheel in the image was built from commit `dd10e03f95f9…`, not from `702f4814…`. Source-tree comparison: all 24 `vllm/` files of `inputs/upstream/vllm-0.25.0-702f4814-source/manifest.json` are byte-identical (SHA-256) to the files in the image |
| 3 | admission patch applies with `patch --dry-run -F 0` | **fails** | GNU patch 2.7.6 in the image: `Hunk #1 FAILED at 77` in `vllm/v1/request.py` (1 of 2 hunks). This is the command of Dockerfile step 1, so the build would stop there |

What the two failures are (found by further read-only checks):

- **Check 2.** GitHub (public API, 2026-11-16): the tag `v0.25.0` points at `702f4814…`;
  `dd10e03f9` is its **parent** (compare: behind by 1, ahead by 0). The one commit between them,
  "[docs] Fix the docs build (#48008)", changes two package files, neither among the 24 the
  release ships: a docstring in `vllm/model_executor/layers/fused_moe/layer.py` (+4 −3) and a
  type annotation (`**kwargs: Any`, one import) in `vllm/v1/kv_offload/tiering/p2p/manager.py`
  (+2 −2). No executable statement differs. So the published image is "v0.25.0 built one
  docs commit before the tag"; the release's statement "commit 702f4814" is not literally
  true of the image.
- **Check 3 is a defect of the patch file, not of the image.** `vllm/v1/request.py` in the
  image is byte-identical to the shipped source, and the same strict dry-run fails on a copy
  of the shipped source too. The hunk at line 77 has three lines of leading context and two
  of trailing context; GNU patch with fuzz 0 then requires the hunk to end the file. BSD
  `patch` on macOS accepts it, which is why it was never seen. With one more trailing context
  line (`self.sampling_params = sampling_params`, header `-77,8 +77,11`) the strict dry-run
  passes on the image's package directory, and the patched `request.py` and `scheduler.py`
  are byte-identical to what the present patch produces under BSD patch (tested on scratch
  copies; the candidate file is not in the repository).

Per the decision ("if any fails: stop and report; do not substitute another image") nothing
further was done. For decision:

| # | Question | Proposal |
|---|---|---|
| V1 | The image is built from `dd10e03f9`, the release says `702f4814`. | Keep the image (it is the published v0.25.0); record both commits in the release (`upstream_vllm.commit` = tag commit, a new `image_build_commit` = `dd10e03f9…`) with the two-file docs-only difference; the Dockerfile asserts `__commit_id__` so a re-pushed tag is caught at build time. The shipped 24-file source stays as it is (identical in both commits). |
| V2 | The admission patch does not apply under GNU patch with fuzz 0. | Replace the one hunk header and add the missing trailing context line; no added or removed code line changes. The patch's SHA-256 is a pinned release source, so this needs a yes. Add a test that parses the patch and requires equal leading and trailing context in every hunk (so the Mac cannot hide it again). |
| V3 | Old digests. | After V1 and V2: replace them in `FROM`, `release.json` (via the sync script), `nvidia_release.py`, `nvidia_qualification.py`, `session.env`, `OPERATOR_HANDOFF.md`. The signed tokenizer-gate record (2026-11-11, step A1) and the labelling-pod runbook get an erratum line, not an edit; `environment/nvidia/release-assets-v1/source/` is a hashed historical copy and is not touched. |
| V4 | G2 gate. | The build receipt records that the base image and the uv image were pulled by digest (digest, date, `docker pull` exit status); `release-check` treats a release whose receipt lacks this as not ready. To be implemented with V3. |

Not verified: `import vllm` in the image (not run; under emulation it may be slow or fail),
the `serve --help` flag check of Dockerfile step 1, and everything after that step.
