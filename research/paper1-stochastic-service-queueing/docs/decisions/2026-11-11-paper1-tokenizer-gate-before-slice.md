# Tokenizer gate before the Paper A slice draw, drafted 2026-11-11

**Status: Option B with R0–R7 SIGNED by the researcher in chat on 2026-11-11 ("Ký B"). The
signature covers the R3 drop rule, the 99.0 % threshold and the FIXED_LENGTH reserve of at least
10 % (minimum 5). The rules in §6 are binding as written. Category B: this record decides which
tokenizer stack defines L-bin membership. Nothing was downloaded, pulled or installed for this
record.**

Scope:
- Plan Tasks 9–12 of `docs/plans/2026-11-10-paper1-workload-dataset-plan.md`.
- Design "L bins" in `docs/specs/2026-11-09-paper1-workload-dataset-design.md`.

This record does not edit these signed records; it builds on them:
- `2026-11-10-paper1-real-prompt-workload-amendment.md`
- `2026-11-10-paper1-partition-acceptance-rule.md`
- `2026-11-10-paper1-partition-balance-amendment.md`

The sealed pool and partitions (pool-v1, B2) are not affected. Partition membership does not
depend on token counts. Only L-bin membership inside the slice does.

## 1. Problem

Every pool prompt's `l_tokens` (`data/interim/pool-v1/pool.parquet`, `pool_sha256` `ff42b791…`) was
computed on the researcher's Mac as follows:
- by `paper1.tokenization.count_chat_input_tokens`;
- that is, `apply_chat_template` on the single-user message with `add_generation_prompt=True`, `tools=None` and `tokenize=True`;
- in `.venv-workload` (Python 3.12.14), with transformers 5.17.0, tokenizers 0.23.2 and Jinja2 3.1.6.

These are the Mac/MLX pilot pins. `analysis/workload/requirements.lock` already warns that they are
not verified against `vllm/vllm-openai:v0.25.0`, the image that serves the NVIDIA campaign.

Bin membership follows these counts. The slice keeps a prompt in the cell for target L only if
`l_tokens` lies in the bin (design table, target ± 25 %). The FIXED_LENGTH exact-fit prompts
(Task 10) are cut to an exact count. If the serving stack counts differently, three things fail:
- a prompt the manifest places in a bin is served at a length outside that bin;
- an "exact" FIXED_LENGTH prompt is not exact;
- the claim "every prompt lies in its bin" in the H1 coverage report and the Task 11 audit is false for NVIDIA evidence.

## 2. What was checked

**Verified by running (2026-11-11):**

| Item | Result |
|---|---|
| Tokenizer source used for the pool build | `environment/nvidia/release-assets-v1/snapshots/main7b`. The build script `run_pool_build.py` called `qwen_count_tokens(ROOT / "environment/nvidia/release-assets-v1/snapshots/main7b")`. |
| Snapshot revision | The `REVISION` file reads `a09a35458c702b33eeacc393d103063234e8bc28`. This equals `[[models]] main7b` `revision` in `configs/nvidia-campaign-v2-main.toml` (Qwen/Qwen2.5-7B-Instruct). |
| Tokenizer files, SHA-256 | `tokenizer.json` `c0382117ea329cdf097041132f6d735924b697924d6f6fc3945713e96ce87539`<br>`tokenizer_config.json` `5b5d4f65d0acd3b2d56a35b56d374a36cbc1c8fa5cf3b3febbbfabf22f359583`<br>`vocab.json` `ca10d7e9fb3ed18575dd1e277a2579c16d108e32f27439684afa0e10b1440910`<br>`merges.txt` `599bab54075088774b1733fde865d5bd747cbcc7a547c5bc12610e874e26f5e3` |
| Same bytes elsewhere | All four files are byte-identical in four places: the snapshot; `inputs/upstream/qwen2.5-7b-instruct-a09a3545-tokenizer/` (the copy the Dockerfile puts into the image); the bundle v13 copy (`outputs/releases/2026-11-11-transfer-bundle-v13/bundle/inputs/upstream/…`); and the digests in `environment/nvidia/release-assets-v1/manifest.json`. `config.json` and `generation_config.json` also match. |
| Chat template | Lives inside `tokenizer_config.json` (there is no separate `.jinja` file). SHA-256 of the template string: `cd8e9439f0570856fd70470bf8889ebd8b5d1107207f67a5efb46e342330527f`. |
| Default system prompt | When no system message is given, the template injects one. A user message `X` renders as `<\|im_start\|>system\nYou are Qwen, created by Alibaba Cloud. You are a helpful assistant.<\|im_end\|>\n<\|im_start\|>user\nX<\|im_end\|>\n<\|im_start\|>assistant\n`. |
| Template overhead | Empty content counts 29 tokens; "The quick brown fox jumps over the lazy dog." counts 39. The second value is pinned in `test_qwen_counter_matches_retained_snapshot`. The pool minimum is `l_tokens` = 30. |
| Harness venv in the image | `uv.lock` contains no transformers and no tokenizers entry. The image's `/opt/paper1-harness-venv` therefore cannot count tokens; `_load_local_tokenizer` raises without transformers. On the image, only vLLM's own Python (`PAPER1_UPSTREAM_PYTHON`, which has `/opt/paper1/src` on its path through `paper1_release.pth`) can run `count_chat_input_tokens`. |
| `pool-summary.json` | It records `pyarrow_version` and `source_revision`. It does **not** record the tokenizer path, revision, file digests, template digest or library versions. The facts above were reconstructed from the build script and the snapshot on disk. |

**Inferred from reading code (not run):**
- vLLM 0.25.0 renders chat requests with the model's own chat template, using `add_generation_prompt=True` and `add_special_tokens=False` as defaults (`inputs/upstream/vllm-0.25.0-702f4814-source/vllm/entrypoints/openai/chat_completion/protocol.py`, lines 282–307 and 509–557).
- It also passes `documents=None`, `continue_final_message=False` and `reasoning_effort=None`, which the Qwen2.5 template does not use.
- The path is the same as ours in principle. The library versions, and so the rendering and BPE code, are not known.
- The vLLM source pyproject declares its dependencies `dynamic`, and the requirements files are not in the local source snapshot. The transformers, tokenizers and Jinja2 versions inside the image are therefore **not recorded anywhere in the repo**.
- On the pod, vLLM loads the tokenizer from the materialized model directory (`prepare-assets` from the HF cache at revision a09a3545). `prepare-assets` refuses mismatched metadata digests, so these should be the same four files. This has not been checked on a pod.

**Answer to the revision question:** the tokenizer files and the chat template come from the same
revision the campaign uses for `main7b` (a09a3545…), byte for byte. The open gap is the library
versions only: transformers, tokenizers and Jinja2 in the vLLM image.

## 3. Evidence: how many pool prompts sit near an L-bin edge

The counts below use the existing `l_tokens` column of the whole pool:
- 391,682 prompts, `pool_sha256` `ff42b791…`, which was checked when the counts were computed;
- no re-tokenization;
- no partition, split or label view;
- input lengths only, no outcomes.

The script and its JSON output are in the evidence bundle
`docs/evidence/tokenizer-edge-proximity-2026-11/`:

| File | SHA-256 |
|---|---|
| `edge_proximity.py` | `7e595958d7e954815debedd1ebacb9a428e9385c3cec65e1541c8e3b7644bb4b` |
| `edge_proximity.json` | `fb74164a7fcf1392a2b298b99d717ee1a4624c6a0bb31bf65f5d0425d820b67c` |

The script was re-run from the bundle on 2026-11-11 with `.venv-workload` (`python -I`), and its
output was byte-identical to the JSON. The script reads the pool from an absolute path in the shared
checkout (`data/interim/pool-v1/pool.parquet`, which is gitignored). It checks `pool_sha256` against
the file it reads.

Definitions, for a count error of at most k tokens:
- **leave(k):** in-bin prompts that such an error could move out of their bin, that is l − lo < k or hi − l < k.
- **enter(k):** out-of-bin prompts that such an error could move into the bin, that is lo − k ≤ l < lo or hi < l ≤ hi + k.
- **change(k):** prompts whose bin label (including "no bin") differs for some error d with |d| ≤ k.

282,100 pool prompts (72.0 %) lie in some bin.

| Bin (target L) | In bin | leave(1) | leave(3) | leave(5) | enter(1) | enter(3) | enter(5) |
|---|---|---|---|---|---|---|---|
| 32 (24–42) | 61,178 | 6,523 (10.7 %) | 20,194 | 34,634 | 5,968 | 16,762 | 26,513 |
| 64 (48–85) | 78,600 | 5,605 (7.1 %) | 16,300 | 26,146 | 5,826 | 18,203 | 31,786 |
| 128 (96–170) | 47,879 | 1,269 (2.7 %) | 3,898 | 6,432 | 1,338 | 3,990 | 6,814 |
| 256 (192–341) | 28,056 | 414 (1.5 %) | 1,217 | 1,967 | 413 | 1,249 | 2,087 |
| 1024 (768–1365) | 52,777 | 2,280 (4.3 %) | 6,112 | 9,472 | 2,441 | 8,141 | 14,895 |
| 2048 (1536–2730) | 9,720 | 13 (0.1 %) | 49 | 86 | 16 | 48 | 71 |
| 4096 (3072–5461) | 3,890 | 4 (0.1 %) | 9 | 19 | 4 | 14 | 21 |
| **All bins** | 282,100 | 16,108 (5.7 %) | 47,779 (16.9 %) | 78,756 (27.9 %) | 16,006 | 48,407 | 82,187 |
| **change(k), whole pool** | | 32,114 (8.2 %) | 90,954 (23.2 %) | 134,430 (34.3 %) | | | |

How to read the table:
- The upper edge of the 32 bin (42) and the lower edge of the 64 bin (48) sit near the mode of the length distribution.
- A *systematic* one-token difference, such as a different rendering of the template or of the default system prompt, would relabel up to about 8 % of the pool. It would hit the short bins hardest.
- Rare per-text differences, such as Unicode or pre-tokenizer edge cases, would touch only the few prompts that contain them.
- So the decisive check is a constant-offset probe, which is cheap, followed by a full recount of the slice.

These are pool-level counts. The slice is drawn from P1A (92,060 prompts). Its exposure is expected
to be similar per bin, but that is not computed here, because computing it needs a P1A view.

## 4. Options

### A. Verify against the image before Task 9

| Variant | What must be downloaded | Size | Notes |
|---|---|---|---|
| A1: pull the image | `vllm/vllm-openai:v0.25.0`, linux/amd64 digest `sha256:9c210e2d6574c04514e0a3c19b1e39d222481f1a3c9e95a3d7b048d94d72c2a1`. Run it CPU-only on the Mac under amd64 emulation and recount with its Python. | **Not recorded in the repo.** A manifest-only registry query (a few KB, also a download) would give the exact compressed size. vLLM CUDA images are of the order of 10 GB compressed and 20 GB or more unpacked (inferred, not checked). | Needs Docker Desktop on the Mac (guardrail 1: Docker needs approval). This is the only offline way to learn the exact library versions. Recounting a slice of a few thousand prompts takes minutes. Recounting all of P1A under emulation would take hours (inferred). |
| A2: pinned wheels only | transformers, tokenizers and Jinja2 wheels at the image's versions, in a new venv. | About 15 MB (inferred). | **Not possible on its own.** The versions are unknown until A1 is done. vLLM's requirements file at commit 702f4814 (a few KB from GitHub) gives version ranges, not the versions the image actually installed. A residual risk would remain: the macOS arm64 tokenizers build differs from the linux x86_64 one. |
| A3: tokenizer files only | Nothing. The files are already on disk and identical to the campaign revision (§2). | 0 | This does not close the gap, because the gap is the library versions. |

Even after A1, the server-side check is still needed. The pod materializes its own model directory,
and vLLM's server path is only exercised on a running server. A therefore moves a proxy check
earlier; it does not replace the on-pod confirmation.

### B. Accept the Mac pins in writing, with a pre-declared recount on the serving stack

The Mac pins define `l_tokens` for Tasks 9–11. Before any GPU measurement, the serving stack
recounts the slice under the rules in §6. Those rules are fixed by this record and are not
revisited after the recount is seen.

| Cost if the recount passes | Cost if the recount fails |
|---|---|
| Recounting a few thousand prompts on the image's CPU: minutes. No download beyond what the Task 12 build already pulls. | Redraw: recount P1A on the serving stack, re-run Tasks 9–11 as slice p1a-v2 (offline, hours), rebuild the bundle. No GPU time is lost if the recount runs at build time (R0). |

## 5. Recommendation

**Option B**, with the recount placed at the image build (R0), so it runs before any GPU rental.

**Criterion that drives it.** The authoritative token count is the one the serving stack actually
prefills: vLLM 0.25.0 in the built image. That stack first exists on the Linux build host during
plan Task 12 / handoff step O03 (`build-release.sh`). Checking it there:
- costs no extra download;
- costs no GPU time;
- checks the real stack rather than a proxy.

Option A1 costs a download whose size is unrecorded (about 10 GB, inferred) plus Docker on the Mac.
It checks a proxy (the image's Python under emulation), and the server-side check is still needed
afterwards.

**What would flip it.** If the researcher values avoiding a possible redo of Tasks 9–11 (offline,
hours, a new slice version) more than the A1 download and Docker approval, choose A1 before Task 9.
The template probe (R1) makes such a redo likely only if a systematic difference exists. The
evidence is that the files and template are identical, which leaves the library versions as the
only gap.

## 6. Pre-declared recount rule (binding only if B is signed)

**R0. Where.**
- On the build host, after `build-release.sh` has produced the harness image, CPU only.
- Inside the image, with `PAPER1_UPSTREAM_PYTHON` (vLLM's interpreter):
  - `AutoTokenizer.from_pretrained` on the bundled `inputs/upstream/qwen2.5-7b-instruct-a09a3545-tokenizer`, with `local_files_only=True`;
  - then `paper1.tokenization.count_chat_input_tokens`.
- Record:
  - the transformers, tokenizers and Jinja2 versions;
  - the built image ID;
  - the four tokenizer-file SHA-256 values and the template SHA-256.
- This runs before any GPU pod is rented for measurement.
- This recount is the gate. A second check on the pod is in R6.

**R1. Template probe first.**
- Empty content must count 29 and the pinned sentence must count 39.
- The template SHA-256 must be `cd8e9439…`, and the file digests must equal those in §2.
- Any difference means STOP: go to R5. No further recount is needed to decide this.

**R2. Full recount.**
- Recount every prompt in the frozen slice manifest: all cells, all four splits including WARMUP, MIX1 included.
- Recount every FIXED_LENGTH prompt and its reserve (R3).
- Report:
  - the exact-match rate;
  - a histogram of serving count minus `l_tokens`;
  - per cell, the number of prompts that leave their bin.
- FINAL is reported as aggregate counts only, as the Task 11 audit already does.

**R3. Action per prompt. The rule is fixed now: drop, never keep.**
- *NATURAL_EOS and MIX cells.* A prompt whose serving count lies outside its L-bin is dropped.
  - The cell keeps its seeded order (`sha256(slice_seed\x00unit_id)`), and a run takes the first k remaining prompts.
  - This preserves nesting of smaller draws, determinism, and the shared-prompt constraint: P02 and P06 still use the same set per L-bin, because both apply the same drop to the same ordered list.
  - Prompts that the serving count would move *into* a bin are not added. This asymmetry is reported.
- *FIXED_LENGTH.* A prompt whose serving count is not exactly its target is dropped and replaced by the next candidate in Task 10's seeded order that the serving recount confirms.
  - Task 10 must therefore write a reserve of at least 10 % of the needed prompts (minimum 5) per target, in the same deterministic order.

**R4. Redraw thresholds.** Any of the following means STOP and go to R5:
- (a) R1 fails;
- (b) the exact-match rate over all recounted prompts is below 99.0 %;
- (c) after R3, any cell that was non-EMPTY has fewer than 64 prompts in TRAIN, SELECTION or FINAL, or a FIXED_LENGTH target cannot fill its quota from the reserve.

Rationale for 99.0 %:
- The same files and the same algorithm should give 100 %.
- Up to 1 % allows for rare per-text differences, which R3 already removes.
- A systematic difference shows up through R1, or as far more than 1 % (§3: a one-token shift reaches about 8 % of the pool).

**R5. Redraw.**
- Recount the whole P1A partition on the serving stack (the R0 setting).
- Re-run Tasks 9–11 with unchanged seeds as slice `p1a-v2`, under a short decision record that cites this one.
- No GPU measurement until that is done.
- The p1a-v1 artefacts are kept, never overwritten.

**R6. On the pod.**
- During qualification, before the first measurement run, send the R1 probe through the server and compare `usage.prompt_tokens` with 29 and 39.
- A mismatch means STOP, as in R1.
- During measurement, each request's `usage.prompt_tokens` is compared with the manifest's `l_tokens`, and mismatches are reported per cell. This record does not change how L enters any model.

**R7. Provenance.**
- The Task 9/11 outputs record the tokenizer path, revision, the four file digests, the template digest and the library versions, because `pool-summary.json` lacks them (the audit provenance already supports counter identities).
- The R2 recount writes a write-once recount manifest bound to the slice-manifest SHA-256.
- The Task 11 audit is re-run on the post-R3 slice with the serving-stack counter.

## 7. Not verified

- **Library versions:** the transformers, tokenizers and Jinja2 versions in `vllm/vllm-openai:v0.25.0`, and therefore whether the Mac counts equal the serving counts for any prompt.
- **Image size:** for A1 (an estimate only).
- **On-pod tokenizer files:** that the pod's materialized tokenizer files equal the four digests in §2. This is inferred from the `prepare-assets` digest checks.
- **vLLM's rendering path:** that vLLM 0.25.0 renders exactly as `apply_chat_template` does here. This is inferred from reading `protocol.py`; the rest of the path, such as `serving.py` and the renderer, was not traced.
- **Slice-level exposure:** the edge counts in §3 are for the whole pool, not for P1A or the slice.
- **Upstream Python in the image:** that `PAPER1_UPSTREAM_PYTHON` in the built image has transformers importable. This is inferred because vLLM depends on it.

## 8. Sign-off

| Item | Decision |
|---|---|
| Option (A1 before Task 9, or B with R0–R7) | **B**, SIGNED by the researcher in chat on 2026-11-11 ("Ký B") |
| If B: R3 drop rule, the 99.0 % threshold, and the reserve of at least 10 % (minimum 5) | SIGNED by the same message ("Ký B") |
| Supervisor | See §4 of `2026-11-10-paper1-real-prompt-workload-amendment.md`. As reported by the researcher on 2026-11-11, the supervisor delegated the decision to the researcher. |

## Erratum, 2026-11-16 (appended; the text above is unchanged)

Step A1 names the linux/amd64 digest `sha256:9c210e2d6574c04514e0a3c19b1e39d222481f1a3c9e95a3d7b048d94d72c2a1` for `vllm/vllm-openai:v0.25.0`. On 2026-11-16 that digest (and the index digest `sha256:8c645a33…4dc9` pinned with it) was not found on Docker Hub; no pull or run of it is recorded anywhere. The image used from that date is `vllm/vllm-openai@sha256:e1c1ff1af9a15921bfa11d1d95047258c1797392cdbfa296e7639da446b23f97` (index `sha256:fc56161ee42a011aeee78b65d0a81b6683c7d04402fd40503d14d4d6c98f07cb`), verified in the image: vLLM 0.25.0, wheel built from `dd10e03f9` (the parent of the tag commit `702f4814…`, docs-only difference), the 24 shipped files byte-identical. The gate rules R0–R7 are not affected. Evidence and decisions: `docs/plans/2026-11-15-paper1-v4-release-pod-reading.md`, sections 9–12. Recorded by the implementer on the researcher's decision of 2026-11-16 (chat).
