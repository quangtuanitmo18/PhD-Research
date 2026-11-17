# Pass-2c image build (2026-11-17) — evidence

Rebuilt on the researcher's Mac (Docker Desktop, linux/amd64 under emulation), approved in chat
on 2026-11-17 (option A of `docs/plans/2026-11-17-paper1-pilot-v4-stage0-in-image-report.md`).
No GPU, no rental, no weight download. **Not pushed at the time of this file.** Files here are
copies of the build outputs under `~/paper1-builds/pass2c-2026-11-17/`; the OCI archive stays
there.

## Why this build exists (reason for the pinned-source change)

The pass-2b image had no Python with both `pyarrow` and `transformers`: v4 `init-campaign`,
`verify_assets` and therefore `freeze` could not run on a pod. Approved fix: the harness
environment now carries its own tokenizer runtime, pinned to exactly the versions of the vLLM
base image's Python.

- `pyproject.toml`: `transformers==5.13.0`, `tokenizers==0.22.2`, `jinja2==3.1.6` added to the
  dependencies.
- `uv.lock` (a pinned release source; change approved by the researcher): 49 packages instead
  of 25; no version of a package already locked changed; the additions are the three packages
  and what they require.
- `environment/nvidia/Dockerfile`, new last step: the three versions are printed for both
  Pythons and must be equal; `init-campaign` for `nvidia-campaign-v4-pilot` and `verify_assets`
  on the result run with the harness Python in the image; the build fails otherwise.

The build receipt schema (`paper1-nvidia-build-receipt-v2`) has no free-text field, so the
reason is recorded here, next to the receipt, and in the commit; the receipt binds the new
release descriptor.

## Build

| Item | Value |
|---|---|
| Image, manifest digest (linux/amd64) | `sha256:ef3fcd7f05bfb475e1eb6391a70bedb64f95a0be43ae2b0aaaa4fd5acaac2d9f` |
| Image, config digest (`image.iid`) | `sha256:abed534f16b4e9e751fbe615a4774bfa8d453d528b12f9e4736c8c7ee91a0917` |
| OCI archive `.tar.zst`, SHA-256 | `d8eba5face1a3438c927a8a8193cbd6a954d50c7d8cb8ae9d68f9c989bd948a4` |
| Base and uv images | pulled by digest, as in pass 2b (`digest-pulls.json`) |
| Release descriptor SHA-256 | `a05eadc3e6561adcfe0dda39d76ec309488b91500f5f7a9af842b9fb4e47d4d6` (92 tracked files; weight digests pinned as in pass 2b) |
| Shipped tree manifest SHA-256 | `52741e4b539b639a318e2cca1659601fd42479045981678934ef11e6ef6fdb33` (unchanged) |
| Dockerfile step, versions | upstream and harness: transformers 5.13.0, tokenizers 0.22.2, jinja2 3.1.6 (`build.log`) |
| Dockerfile step, pilot | `init-campaign` and `verify_assets` passed in the harness Python (`build.log`) |
| R24 | the loaded image, inspected by the id of `image-loaded.iid`, is the exported manifest digest |
| Tokenizer gate R0–R4 (upstream Python, `--network none`) | `PASS`: 71 656 of 71 656 (slice 70 074 + exact-fit 1 582); gate manifest SHA-256 `cbadaf41…d950` |
| `verify_release_and_receipt` | `release_ready` true, `v3_release_ready` true |

## Commands of the O03–O12 table, exercised inside this image (`in-image/`)

Container from this image, `--network none`, no GPU, no weights.

**The same gate in the harness Python** (`recount-harness-python.json`): `PASS`, 71 656 of
71 656; the manifest equals the upstream-Python one in every field except `image_id` (not
passed in this run). The two Pythons count every prompt of the bank identically.

**Each command as the operator types it** (`exercise.sh`, `exercise.out`):

| Step | Result |
|---|---|
| `session.env` with the pilot campaign id | sourced, exit 0 |
| O03 `release-check --descriptor-only --offline` | exit 0, 92 files, no error |
| `hf download --help` | present; `--revision` and `--cache-dir` exist |
| O04 `prepare-assets --hf-cache` on an empty cache | refuses, exit 2: `MODEL_DIR_MISSING` for both models |
| O05 `release-check --receipt … --require-full-weights` without weights | exit 2 with weight errors only; no receipt error, `IMAGE_BUILT` |
| O06 `init-campaign` (handoff form, `python3`) | exit 0; reproduction check passed |
| O06 `preflight` without a GPU | exit 2 |
| O07 / O08 `stage`, `qualify`, `estimate` | refuse, exit 2 (no preflight report / assets not ready) |
| O09 `candidate-main`, `freeze` | refuse, exit 2 (no cost approval / approvals) |
| O10 `collect`, `verify` | refuse, exit 2; `status` exit 0, `PREPARED` |
| O11 `stop-owned` | exit 0; `export` refuses (nothing collected) |

No command failed on an import or a missing file. The refusals stop at the first missing input,
so they do not reach the code behind it; that code is covered by the next run.

**The pilot rehearsal with the installed package** (`rehearse.py`, `rehearse.out`): the test
helper `tests/v4_pilot_collect_fixtures.py` mounted read-only, a minimal stand-in for `pytest`
(the image has none), production `freeze` and `collect` with the fake engine: 26 runs,
`collect` exit 0, ledger `CAPTURE_COMPLETE`, 26 bundles; then `verify --measurement-only`
exit 0, `stop-owned` exit 0, `export` exit 0, `verify-copy` `COPY_VERIFIED`. This rehearsal
uses the synthetic label-free slice and a counting tokenizer; the real slice and tokenizers are
covered by the Dockerfile step and the gate.

## Not exercised

Anything that needs a GPU, a network or weights: the `hf download` itself, `prepare-assets`
and O05 with real weights, `preflight` probes, `qualify`, `estimate`, `freeze` on real
calibration outputs, `collect` over HTTP against a real engine. A real x86-64 host (this is an
emulated one).

## Supersedes

The pass-2b image `sha256:9ed0453e…184c` (`docs/evidence/pass2b-build-2026-11/`) cannot run v4
`init-campaign` or `freeze`. It is superseded by this image once this one is pushed.
