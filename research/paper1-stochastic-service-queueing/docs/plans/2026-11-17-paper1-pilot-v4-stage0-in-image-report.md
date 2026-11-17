# Paper 1 — pilot v4, stage 0: pod command sheet, checked in the image (REPORT, BLOCKED)

- **Date:** 2026-11-17. Branch `feature/paper1-pilot-rental1`. Image under test: pass 2b,
  `sha256:9ed0453e…184c`, run locally as a container with `--network none` (linux/amd64 under
  emulation on the Mac). No registry command, no GPU, no rental, no download.
- **Verdict: the pass-2b image cannot run the pilot to the end.** Two pod steps need a Python
  that has both `pyarrow` and `transformers`; the image has no such Python. The command sheet
  is therefore not issued as final. Decision needed from the researcher (§3).

## 1. Findings

### F1 (blocker, verified by running). No Python in the image has both `pyarrow` and `transformers`

| Python in the image | `pyarrow` | `transformers` | `huggingface_hub` |
|---|---|---|---|
| harness venv `/opt/paper1-harness-venv` (first on `PATH`; runs `paper1ctl` and `python3`) | 25.0.1 | missing | missing |
| upstream `/usr/bin/python3` (vLLM's; ran the tokenizer gate) | missing | 5.13.0 (tokenizers 0.22.2) | 1.23.0 |

Consequences, each run in the image:

| Step | As written in the handoff | Result |
|---|---|---|
| O03 `release-check --descriptor-only --offline` | harness venv | **passes**: 92 files verified, `ASSETS_BUILT`, no error |
| O06 `init-campaign nvidia-campaign-v4-pilot` | `python3` = harness venv | **exit 2**: `LOCAL_TOKENIZER_SNAPSHOT requires an already-installed transformers runtime` |
| same, with `/usr/bin/python3` | upstream | **exit 1**: `paper1.arrow_schemas` cannot use `pyarrow` |
| `verify_assets` on the campaign's workload tree | harness venv | **fails** with the same tokenizer error |

`freeze_schedules` calls `verify_assets` (`src/paper1/nvidia_workload.py:2283`), and
`paper1ctl freeze` (O09) runs in the harness venv. Read in the code, not run on a GPU:
**O09 would fail on the A100 after qualification and calibration have been paid for.** Other
steps that verify the tree (not traced one by one) would fail the same way.

Why it was not seen: the host runs (P3 dry run, tests) use `.venv-workload`, which has both
libraries; the tokenizer gate in the image uses the upstream Python and never imports
`pyarrow`; v3/v1 `init-campaign` copies a tree and does not re-tokenize.

Diagnostic only, not a proposal by itself: with the upstream Python and the harness venv's
site-packages appended to `sys.path` (so only `pyarrow` comes from the venv), `init-campaign`
for the pilot exits 0 in 11 s, its reproduction check passes, and `verify_assets` on the result
is true.

### F2 (for a decision, verified by running). Open-loop skeletons differ in the last bit between the Mac and the image

Pilot tree built on the Mac (`.venv-workload`, arm64) and in the image (x86-64, emulated): the
two closed-loop inventories are identical; `measurement-open-skeleton.jsonl` and
`warmup-open-skeleton.jsonl` differ. In the measurement skeleton 19 of 15 950 rows differ, only
in `unit_rate_exponential_increment` (17 rows) and `unit_rate_gamma_increment` (2 rows), by one
unit in the last place (about 3e-17 absolute). Prompts, token counts, order and every other
field are equal; the attempt counts are equal. The image build is the same on two runs.

Effect on timing: none that can be measured (below a femtosecond). Effect on digests: the
skeleton and schedule digests of a pod build are **not** those committed from the Mac in
`docs/evidence/p3-dry-run-2026-11/`; they cannot be used as expected values on the pod. The
pilot's own checks are not affected: `init-campaign` compares the inventories only for the
campaign the shipped tree was built from (`nvidia-campaign-v4-main`), and the bundle check
reads the schedule frozen on the pod from the exported campaign, it does not recompute it.
Not verified: that a real x86-64 host gives the same bits as the emulated one.
Open question for DEV/FINAL: any record that pins a schedule digest computed on the Mac.

### F3 (the three doubts of the request)

1. **Build receipt at O05 on the pod** (read in the code): `release-check --receipt` checks the
   schema, the release-descriptor and build-code digests, the image digests, the two by-digest
   pulls and the tokenizer-recount binding. It does not open `oci_archive_path`; the Mac path
   in the receipt is harmless. Preflight proves the running container from the `release.json`
   baked in `/opt/paper1` against the receipt, not from the archive. File to copy:
   `docs/evidence/pass2b-build-2026-11/release-build-receipt.json` to
   `/workspace/release-build-receipt.json`.
2. **Download tool** (run): `hf` and `huggingface-cli` are in `/usr/local/bin` (upstream
   Python, `huggingface_hub` 1.23.0). `paper1ctl prepare-assets --download-pinned-snapshot`
   cannot be used: it runs in the harness venv, which has no `huggingface_hub`, and it needs a
   signed authorization. Route: `hf download` into `/workspace/hf-cache`, then the documented
   `prepare-assets --hf-cache` (which copies, hashes against the pinned digests, and refuses an
   existing destination). The image profile sets `HF_HUB_OFFLINE=1`; it is unset for the
   download command only.
3. **Preflight thresholds** (read in `src/paper1/nvidia_qualification.py`): GPU name contains
   `A100-SXM4-80GB`; driver major at least 550 (535–549 only with an explicit override);
   at least 16 vCPU (cgroup); at least 64 GB RAM; at least 100 GB free on `/workspace`.
   A GPU memory figure of 81 920 MiB is not a check I found; do not stop on it alone.

### F4 (small, read in the code)

- `PAPER1_MAX_RENTAL_USD` / `PAPER1_MAX_RENTAL_SECONDS` of `session.env` are read by no code.
  The enforced ceilings are `--max-seconds` / `--max-usd` of the `qualify` and `estimate` stage
  manifests and the cost approval of `candidate-main`. The whole-rental cap (36 h / 85 USD) is
  enforced by nobody but the operator.
- `session.env` defaults to campaign v1; for the pilot export
  `PAPER1_CAMPAIGN_ID=nvidia-campaign-v4-pilot` before sourcing it (sourcing then succeeds, run
  in the image). A v4 `init-campaign` ignores `--workload-root` and builds from
  `release-assets-v2`.
- `init-campaign` writes `prepared_assets_receipt` =
  `/workspace/models/qwen2.5-v1/prepared-assets-receipt.json` into `runtime-config.json`; the
  models must be at that path.

## 2. Commands that are settled (stage B on the small pod, same volume)

```bash
# on the pod, every shell
export PAPER1_CAMPAIGN_ID=nvidia-campaign-v4-pilot
cd /opt/paper1 && source environment/nvidia/session.env

# O03
paper1ctl release-check --release "${PAPER1_RELEASE_MANIFEST}" --descriptor-only --offline

# download (about 21.4 GB; network on for these two commands only)
HF_HUB_OFFLINE=0 TRANSFORMERS_OFFLINE=0 hf download Qwen/Qwen2.5-7B-Instruct \
  --revision a09a35458c702b33eeacc393d103063234e8bc28 --cache-dir "${PAPER1_REMOTE_HF_HOME}"
HF_HUB_OFFLINE=0 TRANSFORMERS_OFFLINE=0 hf download Qwen/Qwen2.5-3B-Instruct \
  --revision aa8e72537993ba99e69dfaafa59ed015b17504d1 --cache-dir "${PAPER1_REMOTE_HF_HOME}"

# O04
paper1ctl prepare-assets --release "${PAPER1_RELEASE_MANIFEST}" \
  --asset-root "${PAPER1_MODEL_ASSET_ROOT}" --hf-cache "${PAPER1_REMOTE_HF_HOME}" \
  --require-full-weights

# O05 (after the receipt was copied from the Mac)
paper1ctl release-check --release "${PAPER1_RELEASE_MANIFEST}" \
  --receipt /workspace/release-build-receipt.json --require-full-weights \
  --asset-root "${PAPER1_MODEL_ASSET_ROOT}" --offline
```

```bash
# on the Mac, from the repository
scp -P <port> -i ~/.ssh/id_ed25519 \
  docs/evidence/pass2b-build-2026-11/release-build-receipt.json \
  root@<ip>:/workspace/release-build-receipt.json
```

Not run anywhere yet: the two `hf download` commands, `prepare-assets` with real weights, O05
with a receipt. The `hf download` flags are from the tool's documentation, not from a run.
O06–O12 are as in `environment/nvidia/OPERATOR_HANDOFF.md` with the pilot campaign id and the
stage ceilings 7 200 s / 5 USD (qualify), 14 400 s / 10 USD (estimate), 86 400 s / 50 USD
(cost approval); they are **not issued** until F1 is fixed, because their Python may change.

If the image changes (§3), the receipt, the digest and the weights receipt of this section are
those of the new image; the downloaded cache on the volume stays valid.

## 3. Decision needed (F1)

| Option | What | Cost | Note |
|---|---|---|---|
| **A** | Add `transformers`, `tokenizers`, `jinja2` to the harness environment at exactly the versions of the upstream Python (5.13.0 / 0.22.2 / 3.1.6); a Dockerfile step asserts the two Pythons agree; rebuild (pass 2c), tokenizer gate, push | `uv.lock` changes (a pinned release source), new image digest, about an hour, no GPU money | one Python for all harness steps; the gate keeps running in the upstream Python, so the two must be proven equal |
| **B** | No rebuild. On the pod run `init-campaign` and `freeze` through the upstream Python with the venv's site-packages appended | nothing now | a mixed environment that no test exercises, on the schedule-freeze path; every later step that verifies the tree needs the same treatment and is found only on the paid GPU |
| **C** | Code change: the harness calls the upstream Python in a subprocess for the tokenizer recount | more code on a measurement path, rebuild as in A | keeps one tokenizer runtime |

My recommendation is A, together with a build-time smoke step run in the image: `init-campaign`
for the pilot and `verify_assets` on the result, and the fake-engine `collect` rehearsal if the
tests can run there. Nothing is rented, so an hour of rebuild is cheaper than the first failure
on the A100. It changes a pinned source, so it is the researcher's decision.

F2 needs a line in the record whichever option is taken: schedule digests are those of the
platform that built them.
