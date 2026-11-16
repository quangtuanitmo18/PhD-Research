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

## 11. V1, V2, V4 implemented; the two remaining image checks; V3 and pass 1 held (2026-11-16)

Decisions (researcher, chat, 2026-11-16): V1–V4 approved; before V3 run `import vllm` and the
`serve --help` flag check in the image; if `import vllm` fails because of emulation, report it
(trigger for a Linux amd64 VM); then resume pass 1.

### 11.1 The two remaining checks, in the image (`--network none`, CPU)

| Check | Result | Evidence |
|---|---|---|
| `import vllm` | **passes** in 8 s: `vllm.__version__ == "0.25.0"`, `platform.machine() == "x86_64"` | emulation is not a problem for the import; no reason to move the build to a VM on this account |
| `python -m vllm.entrypoints.cli.main serve --help=all` and the five required flags (Dockerfile step 1) | **fails**: exit 1, `RuntimeError: Failed to infer device type` (`vllm/config/device.py:56`); none of the five flags can be read | see below |

Why the flag check fails: building the `serve` argument parser instantiates the default
`DeviceConfig`, which asks `vllm.platforms.current_platform` for a device type. In a container
without the NVIDIA runtime the platform is `UnspecifiedPlatform` (`torch.cuda.is_available()`
is false) and importing the CUDA platform directly fails with `ImportError: libcuda.so.1:
cannot open shared object file`. Tried and failing the same way: `--help`, `--help=all`,
`--help=listgroup`, `VLLM_TARGET_DEVICE=cpu`, `--device cpu`, and building the parser from
Python. `libcuda.so.1` is provided by the GPU driver at run time, never by an image, so this
is **not an emulation effect**: step 1 of the Dockerfile cannot pass in any `docker build`
without a GPU runtime, on a Mac or on a Linux amd64 VM. It is the third latent defect of the
build found on this day (after the digest and the patch).

Not decided here, for the researcher (V5): how the five serving flags are verified.

| Option | What it checks | Cost |
|---|---|---|
| V5-a | Static: the build greps the flag definitions in the installed package (the config dataclass fields / argument names) instead of running the CLI. | Verifies that the flags are defined, not that the CLI accepts them. Needs the exact definition sites to be read first. |
| V5-b | Move the CLI check to the pod: `preflight` already runs with a GPU; it runs `serve --help=all` there and refuses the campaign if a flag is missing. The Dockerfile keeps only version, commit, file identity and patch. | The first failure would be seen on a rented GPU (minutes, not hours). |
| V5-c | Both: V5-a at build time, V5-b at preflight. | Most code; no gap. |

Proposal: V5-c. Nothing of it is implemented.

### 11.2 Implemented

| Item | Change | Test / in-image evidence |
|---|---|---|
| V2 patch | Two hunks of `experiments/patches/vllm-0.25.0-admission.patch` got one more context line each and a corrected header: `vllm/v1/request.py` `-77,7 +77,10` → `-77,8 +77,11` (trailing context `self.sampling_params = sampling_params`); `vllm/v1/core/sched/scheduler.py` `-2340,5 +2429,18` → `-2339,6 +2428,19` (one leading blank context line). The second one was accepted by GNU patch already; it was changed so that the approved rule "equal leading and trailing context in every hunk" holds for all nine hunks. No `+` or `-` line changed. New SHA-256 `88152fe8a48b5c27300f7856d7dc7a74324adfbeb508dff67cb74aabd2f0434e`. | GNU patch 2.7.6 in the image: `--dry-run -f -F 0` on the image's package directory exits 0; applied on a copy of the shipped source, `request.py` and `scheduler.py` are byte-identical to the result of the previous patch under BSD patch. `tests/test_vllm_patch_and_image_identity.py` |
| V1 identity | `PINNED_VLLM_IMAGE_BUILD_COMMIT = dd10e03f95f9…8a40`, `PINNED_VLLM_IMAGE_COMMIT_ID = "gdd10e03f9"`; `release.json` `upstream_vllm` carries `image_build_commit`, `image_build_commit_id` and the two-file difference; Dockerfile step 1 asserts `__commit_id__ == "gdd10e03f9"` and the 24 shipped `vllm/` files byte-identical to `inputs/upstream/…/manifest.json`, before the patch; `verify_dockerfile_contract` requires both assertions and their position. | the exact Dockerfile snippet was run in the image: exit 0 |
| V4 pulls | `build-release.sh` pulls `vllm/vllm-openai@<amd64 digest>` and `ghcr.io/astral-sh/uv@<index digest>` before the build (exit 6 on failure) and passes the record to the receipt (`digest_pulls`). `verify_release_and_receipt`: a record that is present but incomplete, or for other digests, is an error (`RECEIPT_INVALID_DIGEST_PULLS`, pending gate `G2_BASE_IMAGES_PULLED_BY_DIGEST`); the report has `digest_pulls_recorded`; **`v3_release_ready` (what `release-check --require-v3` demands for every v3 / v4 campaign) is false without a complete record.** | `tests/test_nvidia_digest_pull_gate.py` (the script itself was not executed) |
| Sync script | `scripts/sync_release_hashes.py` now re-derives `upstream_vllm` and the pinned keys of `container_image`; before, a change of a pinned commit, digest or of the patch file left the descriptor stale and unverifiable. | the descriptor verifies after the sync |
| Runbook | `OPERATOR_HANDOFF.md`: Dockerfile steps are validated in the image or on Linux, never on macOS; external digests are pinned only after a real pull; the identity checks. | — |

**Scope of V4, narrower than the decision's wording, for the researcher to confirm.** The
decision says "release-check treats a release without it as not ready". Applied to
`release_ready` itself, that breaks tests that assert a receipt without the record is ready,
among them `tests/test_nvidia_release.py`, whose SHA-256 is pinned by the T12 audit
(`test_t12_protected_historical_checkpoints_and_readonly_release_digests`), and the operator
rehearsal (step O05). A digest-pinned test file is not edited without an explicit decision, so
the requirement is attached to `v3_release_ready` only: a receipt without the record stays
valid for the v1/v2 campaigns and can never make the release ready for a v3 or v4 campaign.
Only the receipt helper of `tests/test_nvidia_release_v2.py` (not digest-pinned) now passes
the record; no asserted value changed. Making plain `release_ready` strict needs: the pinned
digest of `tests/test_nvidia_release.py` updated in the audit, and the rehearsal fixture
changed.

### 11.3 Held

- **V3 (replace the old digests) is not done.** The decision makes it conditional on the two
  remaining checks, and one of them fails. The old, non-existent digests are still pinned in
  `FROM`, `nvidia_release.py`, `nvidia_qualification.py`, `session.env` and the handoff; with
  them the build stops at the by-digest pull (exit 6), which is the intended behaviour.
- **Pass 1 is not run**: with the digests replaced it would stop at the flag check of step 1.

## 12. V5-c and V3 implemented (2026-11-16)

Decisions (researcher, chat, 2026-11-16): Rosetta is on (Apple Virtualization framework with
Rosetta checked, confirmed from a screenshot of the settings). V5-c: static check at build
time, CLI check at preflight on the GPU host, blocking. V4 narrowed to `v3_release_ready`:
accepted; the v1/v2 campaigns will never run; the audit-pinned test file is not touched. The
three runbook principles: accepted. Then V3 and the pass-1 procedure.

### 12.1 Two statements of the decision that the code could not follow literally

1. *"Static check … on the 24 identity-checked files."* The five flags are not defined in any
   of those 24 files. They are defined in `vllm/engine/arg_utils.py` (`--scheduling-policy`,
   `--async-scheduling` with `BooleanOptionalAction`, `--enable-chunked-prefill`,
   `--enable-prefix-caching`) and in `vllm/entrypoints/openai/cli_args.py`
   (`enable_per_request_metrics: bool = False`, a field of the frontend arguments). The 24
   shipped files only *use* four of the five settings. Implemented instead: the build pins
   these two definition files by SHA-256 (read in the image) and requires the five definitions
   to be present in them. This extends the identity check to 26 files; it does not weaken it.
2. *"`--enable-per-request-metrics` comes from the admission patch, so the pod check proves the
   patch is live."* It does not: it is an upstream vLLM 0.25.0 flag. The admission patch
   touches only `vllm/v1/core/sched/scheduler.py` and `vllm/v1/request.py` and adds no CLI
   argument (asserted by `tests/test_vllm_serving_flags_checks.py`). What shows the patch is in
   the image is build step 1 (it applies the patch with GNU patch and fuzz 0 and imports
   `paper1.vllm_admission`); what shows it is live at run time is the admission evidence
   written by the collector during qualification, not the help text. No new claim about the
   latter is made here.

### 12.2 Implemented

| Item | Change | Evidence |
|---|---|---|
| V5 build time | Dockerfile step 1 no longer runs `vllm serve --help`. It checks the SHA-256 of the two definition files and the presence of the five definitions. `verify_dockerfile_contract` refuses a Dockerfile that runs the CLI help at build time or lacks a pinned definition file. | **The whole of step 1 was extracted from the Dockerfile and run in the base image** (`--network none`): version, build commit, 24 files, static flag check, patch dry-run and application with GNU patch `-F 0`, `import paper1.vllm_admission` — all passed |
| V5 pod time | `capture_runtime`, when it inspects the real host (no injected probe runner), requires the five flags in the CLI help; a missing flag (or no help at all) is the probe error `VLLM_CLI_REQUIRED_FLAGS_MISSING:<flags>`, which `check_runtime` turns into a failed preflight. Unit tests that inject a runner are unaffected. | `tests/test_vllm_serving_flags_checks.py`; not exercised on a GPU host |
| V3 digests | linux/amd64 `sha256:9c210e2d…72c2a1` → `sha256:e1c1ff1af9a15921bfa11d1d95047258c1797392cdbfa296e7639da446b23f97`; index `sha256:8c645a33…4dc9` → `sha256:fc56161ee42a011aeee78b65d0a81b6683c7d04402fd40503d14d4d6c98f07cb`, in the Dockerfile `FROM`, `nvidia_release.py`, `nvidia_qualification.py`, `session.env`, `OPERATOR_HANDOFF.md`, and through the sync script in `release.json`. Errata appended (no edit) to the signed tokenizer-gate record and to the labelling-pod runbook. `environment/nvidia/release-assets-v1/source/` not touched. | the descriptor and the Dockerfile contract verify |

Proofs for the new digest (dated 2026-11-16, all in the image, `--network none`): version
0.25.0 (§10); build commit `gdd10e03f9`, the parent of the tag commit, docs-only difference
(§10); the 24 shipped files byte-identical (§10); `import vllm` in 8 s on `x86_64` (§11.1);
Dockerfile step 1 complete (this section).

### 12.3 Limit of V4, as accepted

A build receipt without the by-digest pull record remains a valid receipt for the v1/v2
campaigns (`release_ready`), which will never run. It can never make the release ready for a
v3 or v4 campaign (`v3_release_ready`, required by `release-check --require-v3`).

## 13. Pass 1 run (2026-11-16): image built, P1A pool recounted in the image, real label-free slice drawn

Scope as approved: build with the `AWAITING_SLICE` placeholder, load, `recount-pool`
(`--network none`, read-only input), draw the slice, `audit_slice`, gates, length and bin
changes, the ±3-point mark check. No push, no pass 2. Sources at `975f6b3` (build) and
`8023fd3` (slice tooling; the build context does not differ in the files the image runs for
the recount). Evidence without ids or texts: `docs/evidence/label-free-slice-pass1-2026-11/`.
Artifacts outside the repository: `/Users/quangtuan/paper1-builds/pass1-2026-11-16/` (OCI
archive, receipt, recount output, the slice with FINAL texts).

### 13.1 Two more build defects found by running it

| # | Defect | What happened | State |
|---|---|---|---|
| 4 | `RUN set -euo pipefail` under `/bin/sh` | First build attempt stopped at step 14/15: `set: Illegal option -o pipefail` (dash). My in-image rehearsal of step 1 had been run under bash and did not show it. | Fixed (`SHELL ["/bin/bash", "-c"]` before the first such step, contract check, test), commit `975f6b3`; the second attempt built. Done without a separate decision; say so if it should have waited. |
| 5 | R24 comparison of `--iidfile` values | The exported build writes the **config** digest (`sha256:ba730760…22e9`); the `--load` build under Docker Desktop's containerd image store writes the **index** digest (`sha256:28e35144…4cf0`, an index with an attestation manifest). The two strings differ although the image is the same: both builds report manifest `sha256:20876db2…f6a` and config `sha256:ba730760…22e9`. | **Not fixed.** With a built asset tree (pass 2) `build-release.sh` would exit 5 at its own R24 check on this host. Proposal: compare the config digests (`docker image inspect`/build metadata) instead of the iid files, or load with `--provenance=false`. For pass 1 the equality was established by the manifest and config digests in the two build logs. |

### 13.2 Build

- By-digest pulls recorded by the script: base `vllm/vllm-openai@sha256:e1c1ff1a…3f97` and
  `ghcr.io/astral-sh/uv@sha256:031ddbc7…8e2d`, both `pulled: true` (2026-11-16T08:57Z).
- Dockerfile step 1 (version, build commit, 24 files, static flags, patch) and step 2
  (`uv sync --frozen`, imports, `paper1ctl --help`) passed in the real build.
- Image: manifest `sha256:20876db2194f1f568f2756c03d2c8f5024b29664dfad816a8985c009e420ef6a`,
  config/id `sha256:ba73076048c84363cc809a378d50206c2ac5af8676bbe7199810c4e4a5a222e9`, 9.02 GB.
  Receipt `paper1-nvidia-build-receipt-v2` with `digest_pulls`, `uv_image_digest`,
  `recount_manifest_sha256: null` (placeholder). Not pushed.

### 13.3 Recount of the P1A pool in the image

| Quantity | Value |
|---|---|
| Prompts exported and counted | 92 060 (all P1A ids) |
| Export SHA-256 = manifest `input_sha256` | `169ee880…4363` (checked; the export was deleted after the recount) |
| Verdict / R1 probe | PASS / all four probe items pass |
| In-image libraries | transformers 5.13.0, tokenizers 0.22.2, jinja2 3.1.6 (host: transformers 5.17.0) |
| Engine length equal to the pool (host-side) length | **92 060 of 92 060** |
| Length changed / L bin changed | **0 / 0** |

### 13.4 The real slice (`lengths_source = ENGINE`)

Prompts per (L bin, split); all seven bins are non-EMPTY; 21 986 P1A prompts lie outside every
bin and are excluded; 70 074 are in the slice.

| L bin | TRAIN | SELECTION | FINAL | WARMUP |
|---|---|---|---|---|
| 32 | 6 128 | 6 255 | 6 454 | 2 133 |
| 64 | 7 309 | 6 901 | 6 915 | 2 442 |
| 128 | 3 196 | 3 135 | 3 456 | 1 045 |
| 256 | 2 158 | 2 256 | 2 233 | 684 |
| 1024 | 1 086 | 1 239 | 1 179 | 320 |
| 2048 | 683 | 776 | 836 | 289 |
| 4096 | 258 | 283 | 292 | 133 |

- **R3.3** (at least 64 prompts per MIX1 bin and measured split): passes; no bin of any kind
  is below the floor.
- **R3.12** (at least 200 TRAIN prompts per MIX1 mark): passes: 7 309 / 2 158 / 1 086 / 258.
  Mark 4096 passes with 258, i.e. 58 above the threshold.
- Because no length changed, these are exactly the provisional counts of the earlier evidence
  bundle, and the table of distinct FINAL prompts per mark in the S7 report (§8.1) stands
  as computed.
- Mark 4096 is thin in units as well as in prompts: its 292 FINAL prompts come from 123
  partition units (largest unit 7.2 % of the cell); TRAIN 258 prompts from 114 units. No cell
  is over the effective-n trigger (report only).
- Exact-fit blocks: 71 entries per measured split and target (64 needed), 13 for WARMUP (8
  needed); made with the host tokenizer and to be recounted by the tokenizer gate in pass 2.

### 13.5 Audit (`audit/report.json`)

Eleven of twelve checks pass: cardinality with both gates and the repeat subsets, distinct
prompts, no cross-split exact or near duplicate (cluster, partition unit, user), partition
membership (70 074 slice prompts, none outside P1A, none in a vault or OPEN), sealed inputs,
token recount (70 074 recounted with the host tokenizer: 0 differ from the engine, 0 out of
bin), context limit, the five bindings, re-derivation.

`fixed_length` is reported as **failed, and that is a limitation of the audit, not a finding
about the slice**: the check reads the older single-list layout of `fixed-length.json`
(`entries` at top level, one `source_split`) and finds 0 entries in the `p1a-fixed-length-v2`
layout (`targets` → split → block). So the exact-fit prompts are not audited by this tool.
They are validated structurally by `load_slice_assets_v4` and will be recounted by the
tokenizer gate. Open: teach `audit_slice` the v2 layout. Two standing open items of the
audit: no second (transformers) recount counter was given, and the pool-manifest anchor was
not supplied.

### 13.6 The ±3-point mark check on rows built from the real slice

Asset trees for `nvidia-campaign-v4-dev` and `nvidia-campaign-v4-dev-3b` were built from the
real slice with the host Qwen tokenizer (validation `LOCAL_TOKENIZER_INPUTS_CHECKED`), read
back, and the CAP-CAL pool selected with the bank-split cross-check. Both models use the named
source with **seed 11**; nothing was rejected.

| Model | First 1 100 requests (64 / 256 / 1024 / 4096) | Whole pool (2 200) |
|---|---|---|
| 7B | 270 / 262 / 267 / 301 | 543 / 555 / 541 / 561 |
| 3B | 260 / 282 / 282 / 276 | 526 / 551 / 571 / 552 |

Largest deviation: 7B, mark 4096 in the DEADLINE-CAL segment, 27.4 % (limit 28 %). Identical
to the offline prediction, as expected: the mark sequence depends on the run id only. The
trees were deleted after the check.

### 13.7 A defect of my own code found on the real data

Real prompt texts contain U+2028, U+0085 and similar characters. Three readers split JSONL
with `str.splitlines()`, which also splits on those: `_load_bank_split`, the v4 bank reader
of `verify_assets`, and `recount-pool` (the last one did not fail on this export, by luck of
the export's escaping). Fixed to split on `"\n"` only, with tests (`8023fd3`). The v3 bank
reader `_read_bank_v2` has the same pattern and was **not** changed (v3 code, outside the
task); the test helper `_slice_counts` too.

### 13.8 Not done / not verified

- Pass 2 (asset tree in the release, tokenizer gate in the image), P4–P6, defect 5 above.
- `import vllm` and the CLI flags on a GPU host; nothing ran on a GPU.
- The full test suite after today's changes (the last full run is `780a8d8`); the affected
  suites were run after each change.
- The recount manifest is not bound into the pass-1 build receipt (by design of pass 1).

## 14. After the review of pass 1 (2026-11-16)

Decisions (researcher, chat, 2026-11-16): pass 1 accepted. (1) The Dockerfile `SHELL` fix
without asking is accepted; rule from now on: fix without asking only when the error is
deterministic, has a single standard fix, touches no measurement path and changes no pinned
source; otherwise ask. (2) Fix the R24 comparison before pass 2. (3) Static flag check on the
two definition files accepted. (4) Patch effectiveness is proven by admission evidence at
qualification; confirm it is a behavioural test and say where. (5) `audit_slice` must read the
exact-fit v2 layout and pass 12/12 before pass 2. Record the thinness of mark 4096 in units;
note the v3 bank reader. Disk: keep the base and pass-1 images; the OCI directory may go after
pass 2 builds, the receipt stays. Next: S8, then P4–P6, then pass 2.

### 14.1 R24 comparison (defect 5): fixed, differently from the wording of the decision

The decision says to compare the config digest on both sides using
`docker image inspect --format '{{.Id}}'` of the loaded image. On this host (Docker 29,
containerd image store) that command returns the **index** digest of the loaded image, and
with `--platform linux/amd64` the **manifest** digest — never the config digest; the `--load`
build's metadata file has no config digest either, and its index digest changes on every load
(a fresh attestation manifest). So `build-release.sh` now takes
`docker image inspect --platform linux/amd64 --format '{{.Id}}'` of the tagged image and
requires it to equal the exported build's **config digest or manifest digest**
(`build-metadata.json`): the first holds under the classic image store, the second under the
containerd store; either identifies the same image (a manifest digest fixes the config and
every layer). The recount then runs in the tagged image and the receipt records the exported
config digest. Exercised on the pass-1 artifacts: loaded id = exported manifest digest
`sha256:20876db2…f6a` → same image. Also checked: the image's entrypoint passes a command
through, as the script's `docker run … sh -c` assumes. Not exercised: the script's own
non-placeholder branch end to end (first run will be pass 2).

### 14.2 `audit_slice` and exact-fit v2: implemented; the real slice now shows 11/12 with a real finding

`check_fixed_length_v2` audits every block (target → split): target and split valid,
`source_split` label, at least `needed` entries, every entry `EXACT_FIT` for the block's
target, recount equal to the target, recorded length, word-boundary prefix of its joined P1A
sources, **every source prompt in the block's split** (through `split_of_unit`), and no prompt
text twice in a block. Tests: `tests/analysis/workload/test_audit_fixed_length_v2.py`.

Second audit of the real slice (`audit-2/` in the evidence bundle): 28 blocks, **1 582
entries, all recount to their target, 0 prefix violations, 0 sources outside P1A, 0 sources of
another split, no block below `needed`** — and **4 duplicate prompt texts**, so the check and
the audit report `fixed_length` as failed:

| Block | Duplicate pairs (positions) | Distinct prompts among the first 64 |
|---|---|---|
| 32 \| FINAL | (14, 47), (25, 40) | 62 |
| 32 \| SELECTION | (15, 28) | 63 |
| 64 \| FINAL | (34, 52) | 63 |

Each pair comes from two different source prompts whose first 32 or 64 tokens are identical
(short prompts sharing an opening). **Campaign v4 serves exact-fit prompts only in E1, TRAIN,
at 64 / 256 / 1024 / 4096; none of the three blocks is served by any v4 run.** The
"no duplicate text in a block" rule is mine, not a signed one, and whether it is a failure or
a report is a choice, so nothing was changed:

| Option | Effect |
|---|---|
| D-a | Keep the rule as a failure and make the exact-fit builder skip a candidate whose prompt already occurs in the block. Changes which exact-fit prompts exist (`fixed-length.json` is rebuilt, new slice digests); the cells and the gates do not change. Needs a signed line (it changes what could be sent). |
| D-b | Report duplicates per block and fail only for blocks a given campaign serves (the audit takes the campaign config). With the present slice v4 passes 12/12. |
| D-c | Report only. |

Proposal: D-a before pass 2 (one more local slice build, no image needed since no length
changed), because 64 distinct prompts per block is what `needed = 64` is for, and D-b leaves a
slice that a later campaign could not use as it is.

### 14.3 Is there a behavioural test of the admission patch at qualification?

Read from code by a delegated pass, with the key lines re-read by the author
(`nvidia_qualification.py:3570-3599`, `nvidia_commands.py:1259-1297`, `:2172-2177`,
`nvidia_runtime.py:3219-3222`). Nothing was run.

- **Not in E0 itself.** The E0 probe only requires each request to complete and the server to
  drain (`nvidia_commands.py:2137-2190`); its validator has no admission condition.
- **Yes in the state probe and in the overhead condition C of the same `qualify` command.**
  The state probe sends requests to a server started with `PAPER1_ADMISSION_ENABLED=1` and a
  fresh log path, reads the admission events for exactly its request ids, and qualification
  fails (`STATE_QUALIFICATION_FAILED_<model>`, `main_allowed = False`) unless the trace is
  valid (`validate_admission_trace`), every request row joins to an admission event
  (`join_state`; `MISSING_ADMISSION_JOIN` otherwise) and every row is `state_qualified`. An
  empty or missing trace — what an unpatched or inactive patch gives — is a failure: empty
  events give `STATE_…_INVALID_PROBE_TYPES`; a missing trace file raises and the command exits
  2. The overhead condition C blocks fail with `BLOCK_EVENT_INTEGRITY_FAILED_*` on missing
  events.
- **Gaps.** (i) A missing trace file ends `qualify` with exit 2 and no report or reason code.
  (ii) `PATCHED_SOURCE_EQUALS_UPSTREAM` compares declared hashes, not the installed package;
  the behavioural proof is that events exist and join. (iii) Injected hooks can skip the state
  probe, but only when `campaign_main` is called programmatically, not from the CLI.
  (iv) Whether the join is partly self-confirming where engine ids are copied from events into
  rows was not checked.

So the statement for the record is: patch effectiveness is tested behaviourally by the
**state probe and condition C of `qualify`**, not by E0 and not by the CLI help.

### 14.4 Notes

- Mark 4096 in units: `docs/evidence/label-free-slice-pass1-2026-11/units-per-mark.md` (FINAL
  292 prompts from 123 partition units, TRAIN 258 from 114, SELECTION 283 from 123).
- The v3 bank reader `_read_bank_v2` and the test helper `_slice_counts` still split with
  `str.splitlines()`; a v3 tree with a raw U+2028 or U+0085 in a prompt would fail to verify.
  Out of scope, not fixed.
- S8: plan with eight questions in `docs/plans/2026-11-16-paper1-v4-s8-pilot-checks-plan.md`;
  nothing of S8 is implemented.

## 15. After the second review (2026-11-16): duplicates removed, two patch-evidence gaps closed

Decisions (researcher, chat, 2026-11-16): D-a, signed as a rule of the exact-fit builder
(`docs/decisions/2026-11-16-paper1-exact-fit-no-duplicate-rule.md`), with the slice rebuilt on
the Mac, the audit at 12/12 and proof that everything except `fixed-length.json` is
byte-identical to the pass-1 slice. R24 accepted as implemented. The patch evidence lives in
the `qualify` state probe and condition C; two gaps to close before the pilot, fail-closed:
(a) a missing trace file gives a written failure with the reason `TRACE_MISSING`; (b) preflight
hashes the installed package on the pod against the declared digests. S8: run table and
questions to be sent (S8 plan §2a).

### 15.1 Slice rebuilt under R-XF1

`slice_pack_label_free refit` copies `slice-manifest.json`, `coverage-report.json`,
`pool-texts.jsonl` and `P1A.json` byte for byte and rebuilds only `fixed-length.json`.
Result (`/Users/quangtuan/paper1-builds/pass1-2026-11-16/slice-v4-label-free-r2/`, digests in
`docs/evidence/label-free-slice-pass1-2026-11/slice-files-r2.sha256`):

| File | Pass-1 slice | Rebuilt slice |
|---|---|---|
| `slice-manifest.json` | `1a37ae16…ffe0d` | identical |
| `coverage-report.json` | `100ea296…1571` | identical |
| `pool-texts.jsonl` | `15e8cafe…40ed` | identical |
| `P1A.json` | `a80926f7…2f1a` | identical |
| `fixed-length.json` | `60400afe…286a` | `db71abc4…83c1` |

- Dropped duplicates: 32|FINAL 2, 32|SELECTION 1, 64|FINAL 1 (the four found by `audit-2`).
- 25 of the 28 exact-fit blocks are identical to pass 1, among them every TRAIN block, i.e.
  every block campaign v4 serves. The three changed blocks still hold 71 entries, now all
  distinct; entries after a dropped one moved up by one position.
- **Audit `audit-3/`: 12 of 12 checks pass.** `fixed_length`: 28 blocks, 1 582 entries, 0
  recount mismatches, 0 prefix violations, 0 sources of another split, 0 duplicate texts.
- The engine lengths, the recount manifest and every binding of the slice manifest are
  unchanged (the manifest file itself is unchanged).

The slice to use from now on is `slice-v4-label-free-r2`; the pass-1 directory is kept as
evidence.

### 15.2 Gap (a): missing admission trace

- `AdmissionTraceMissingError` (a `ValueError`, reason `TRACE_MISSING`) is raised where the
  trace file does not exist and where no trace path can be resolved at all.
- The state probe of `run_live_qualification_probes` turns it into
  `STATE_QUALIFICATION_FAILED_<model>` and `STATE_<model>_TRACE_MISSING`; the report is FAILED.
- `qualify` now writes `qualification/qualification-failure.json` (status FAILED,
  `main_allowed` false, reasons, detail) and prints `qualify failed: …` for **every** failed
  qualification — before this, the reasons of any failed report were discarded with exit 2 —
  and for a missing trace met anywhere else in the command (condition C).
  `qualification-report.json` is still written only for a QUALIFIED result, so no later
  command can read a failure as a pass.
- Not changed: other exceptions in `qualify` still end with exit 2 and no record; a stale
  QUALIFIED report from an earlier attempt in the same directory is not removed by a later
  failure.

### 15.3 Gap (b): the installed package is hashed at preflight

- `PINNED_VLLM_INSTALLED_FILE_SHA256`: the 22 unpatched shipped files at their manifest
  digest, `scheduler.py` and `request.py` at the digest of the patch applied to the shipped
  source (`cdd78890…cc3aa`, `60c15723…9c7e`; a test re-derives both by applying the patch in
  pure Python; GNU patch in the image gave the same bytes, §11–12).
- On the real host (no injected probe runner) preflight runs a small script in the upstream
  Python that hashes those 24 files of the installed package **without importing vllm**, and
  compares: `VLLM_PATCH_NOT_APPLIED` if a patched file still has its upstream content,
  `VLLM_INSTALLED_SOURCE_MISMATCH:<n>` for any other difference,
  `VLLM_INSTALLED_SOURCE_UNVERIFIABLE` if the probe gives nothing. Each is a probe error, so
  preflight fails and the campaign is refused — the same place as the CLI flag check.
- This check is new and stands beside `PATCHED_SOURCE_EQUALS_UPSTREAM`, which still compares
  the declared tree digests of the admission config; that comparison was not rewritten.
- Not exercised on a pod. The probe script was run against a fake package directory; whether
  it finds the package in the real image the same way was shown only for the build-time
  variant of the same lookup (§12).

## 16. P5 and P6 implemented; P4 is the first step of pass 2 (2026-11-16)

Order given by the researcher (chat, 2026-11-16): P4–P6 → diagnostic part of the v4 analysis
chain → pass 2 → push → pilot rental.

| Item | Implemented | Tests |
|---|---|---|
| **P6** `init-campaign` for v4 | `environment/nvidia/prepare-operator-inputs.py`: a v4 campaign requires the shipped tree `ASSETS_BUILT` with manifest 2.2.0, is rebuilt from the shipped `slice/` with the shipped drop lists, and must reproduce `prompt_bank_v2_sha256`, `slice_bindings`, `slice_mode`, `empty_bins`, the drop lists, `dropped_prompts`, `tokenizer_equivalent`; the four inventory digests and `request_sequence_sources` are compared for the campaign the tree was built from. A mismatch removes the built workload and refuses. **Mandatory refusal:** a campaign whose id starts with `nvidia-campaign-v4` or whose config has schema 1.3.0 must be one of the five v4 campaigns of the contract with its own 1.3.0 config; otherwise it is refused before any workload is copied. The `workload_root` argument is not used for a v4 campaign | `tests/test_nvidia_init_campaign_v4.py` (8) |
| **P4, the refusal part** | One shipped tree serves one generation: a v3 campaign on a 2.2.0 tree and a v4 campaign on a 2.1.0 tree are refused with that reason | same file |
| **P5** release blocks | `src/paper1/nvidia_release.py`: the five v4 configs (dev, dev-3b, final, main, pilot) are release sources (the descriptor goes from 87 to 92 files; they are staged into the image context); `phase_campaigns_v4`, keyed by campaign id, binds each config's path, SHA-256, contract mode, schema and run count, is required as soon as a v4 config is tracked and is verified key by key; `workload_assets_v2.attempt_counts` come from the v4 configs when the shipped manifest is 2.2.0 (today's placeholder keeps the v3 counts); `scripts/sync_release_hashes.py` re-derives the block | `tests/test_nvidia_release_v4_campaigns.py` (6) |

This supersedes the S6 answer Q6 ("the v4 configs do not enter `release.json` in S6").

**P4, the tree itself, is not done here.** Replacing the placeholder means building
`environment/nvidia/release-assets-v2/` from `nvidia-campaign-v4-main` and the real slice
(`slice-v4-label-free-r2`, outside the repository) with the real tokenizers. It is local and
not billable, but it changes the tracked manifest and with it the state of the release
(`ASSETS_BUILT`, which then requires the recount of the tokenizer gate in the image before the
release is ready). It is step 1 of pass 2 and is done with pass 2, on approval in chat. Inputs
are in place: the slice (86 MB, five files) and both tokenizer snapshot directories.

Not verified: `init-campaign` for v4 with the real slice and the real tokenizers (the tests use
the synthetic label-free slice and a counting tokenizer); `init-campaign` on a pod.

## 17. Before the pass-2 build: what was checked, and the request (2026-11-16)

Sources at `39994d9` (not pushed). Nothing below is a pass-2 result; pass 2 needs approval in
chat and has not been run.

| # | Item | Result | How |
|---|---|---|---|
| 1 | Full suite after 87 → 92 | **3 707 passed, 15 failed: the baseline set, no new failure** (54 min, nothing else running on the machine). The run before it, at `c497a1d`, had one more failure, `test_warmup_clock_contract.py::test_e2_refills_first_available_slot`, a real-time test with 2–90 ms sleeps on a non-v4 campaign; it passed 7 of 7 times alone and in the three earlier full runs. During that run Docker (an emulated amd64 container) and the asset build were running on the same machine; that this was the cause is an inference | verified by running |
| 2 | P4 tree | Built outside the repository (`~/paper1-builds/pass2-2026-11-16/stage/environment/nvidia/release-assets-v2`, 454 MB) from `nvidia-campaign-v4-main` and slice r2 with the real tokenizers: manifest 2.2.0, `LABEL_FREE`, `tokenizer_validation = LOCAL_TOKENIZER_INPUTS_CHECKED`, no dropped prompt, no empty bin; manifest SHA-256 `52741e4b…6fdb33`. `init-campaign` dry run on that tree for the five v4 campaigns: each is rebuilt from the shipped slice and reproduces the label-free keys; the inventories equal the shipped ones for `v4-main` only, as intended; `nvidia-campaign-v4-extra` is refused | verified by running (host, transformers 5.17.0) |
| 3 | Tokenizer gate R0–R4, pre-check | In the pass-1 image, `--network none`, on the staged tree with the staged sources: verdict `PASS`, 71 656 of 71 656 prompts with the same count, no pending drop, R1 probe passed (29 and 39 tokens, chat-template and tokenizer-file digests as pinned), transformers 5.13.0. **Not a receipt:** its `image_id` field holds the error text of a failed `docker image inspect` (my command; since `39994d9` the recount refuses such a value). The binding gate is the one `build-release.sh` runs in the pass-2 image | verified by running |
| 4 | Release source list | 87 → 92: exactly the five v4 configs added, none removed (`release.json` at `f3725f9` against `39994d9`) | verified by running |

Pass-2 procedure, on approval:

1. Copy the staged tree into `environment/nvidia/release-assets-v2/` (replacing the placeholder;
   only `manifest.json` is tracked), sync the release hashes, commit.
2. `build-release.sh`: by-digest pulls of the two base images, build, export, load, R24, and
   the tokenizer gate in the built image. The gate must give 71 656 of 71 656 with the three
   prompt counts (slice, exact-fit, total) in its manifest; anything else stops the build.
3. Suites that depend on the state of the shipped tree are run again with the tree built.
4. Report: image digests, receipt, gate manifest. No push without a separate approval.

## 18. Pass 2 done (2026-11-16): image built, gate passed in the image, not pushed

Evidence: `docs/evidence/pass2-build-2026-11/` (README with the digests, receipt, gate manifest,
pull record, image ids). Sources at `4f6bfad`.

| Item | Result |
|---|---|
| Image | manifest `sha256:9189ced0…98fa`, config `sha256:c762def4…a256`; OCI archive 8.9 GB (`77c0c893…b6b8`) |
| By-digest pulls | both recorded in the receipt |
| R24 | loaded image (by the id of `image-loaded.iid`) = exported manifest digest |
| Tokenizer gate in the pass-2 image | `PASS`, 71 656 of 71 656, identical to the pre-check in the pass-1 image; 70 074 slice prompts + 1 582 exact-fit prompts = 71 656, counted from the bank; valid `image_id` |
| Installed vLLM source check in the image | passed at build (new Dockerfile step) |
| `verify_release_and_receipt` | `release_ready` and `v3_release_ready` true, no pending gate |
| Full suite with the tree built | **3 715 passed, 15 failed: the baseline set, no new failure** (56 min, Docker idle) |

What pass 2 found, in order:

1. **The harness package could not be imported when installed** (first attempt, stopped after
   36 s): a manifest read at import time from a repository-relative path, added after pass 1.
   Option A (signed): read at call time from `PAPER1_RELEASE_ROOT`; the image runs the check.
2. **Seven tests assumed the placeholder tree** (one of them a v3 2.1.0 tree). Option 1
   (signed): they follow the tree state; no check dropped. Two of the edited files are
   digest-pinned by the audit (`test_nvidia_release.py`, `test_nvidia_release_integration.py`;
   the second accepted by the researcher on 2026-11-16 under the same condition); both digests
   were updated.
3. **`docker image inspect <short tag>` is unreliable under Docker Desktop**: R24 and the gate
   now address the loaded image by id.

Open before the pilot: push (separate approval; the repository must exist and be private
before the push, because the image holds the workload tree with the prompt texts, FINAL
included); rental (RunPod account not created yet); `init-campaign`, preflight and
qualification have never run on a pod; the HTTP path of `collect` without hooks has never run.
