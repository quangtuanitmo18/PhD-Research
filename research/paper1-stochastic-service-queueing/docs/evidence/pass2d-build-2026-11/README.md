# Pass-2d image build (2026-11-20) — evidence

Built on the researcher's Mac (Docker Desktop, linux/amd64 under emulation) with
`environment/nvidia/build-release.sh --out-dir ~/paper1-builds/pass2d-2026-11-20/out-build`, from
commit `3de5ceb0e20355b84e58d1ad9ffe9a90c2475d62` with a clean working tree. No GPU, no rental, no
weight download. **Not pushed at the time of this file.** The OCI archive stays in the build folder.

## Why this build exists

Pass 2d carries every fix from the two A100 attempts and the host-code audit, and the rehearsal
mode (records: `docs/decisions/2026-11-20-paper1-v4-preflight-probes-note.md`,
`docs/decisions/2026-11-20-paper1-v4-rehearsal-mode-note.md`, dispositions
`docs/plans/2026-11-20-paper1-pass2d-host-audit-dispositions-plan.md`). The release now tracks
93 files (`src/paper1/nvidia_rehearsal.py` added; erratum in the acceptance record).

## Build

| Item | Value |
|---|---|
| Image, manifest digest (linux/amd64) | `sha256:33814d2155de79635a9fee667e078bd3142a186423bd5ff7f545671bf222595b` |
| Image, config digest (`image.iid`) | `sha256:f215673de23a3919a343661c0e3586f1a1b5a5b43f08f6d12b75f20c6d145a43` |
| Loaded image (local store reference) | `sha256:ce3c0bb43e47b970125239859d6ff7987b3a02652357333c69bd16bde384db4e` (tag `paper1-nvidia-harness:0.1.0`) |
| OCI archive `.tar.zst`, SHA-256 | `3fa81f2dcb20f2d2006c909f88aa0bfe69bf562a3dbedccec0391a24c7a05176` |
| By-digest pulls (`digest-pulls.json`, receipt) | vLLM `e1c1ff1a…3f97` at 12:49:35Z, uv `031ddbc7…8e2d` at 12:49:37Z |
| Release descriptor SHA-256 (receipt, and in the image) | `d69024cdbb9283601969c7acae35570cabc0ecdee93941cd7f0134e020d1e937` (93 tracked files; 8 pinned weight digests: 5 for 7B, 3 for 3B) |
| R24 | the loaded image inspected for linux/amd64 has id `33814d21…` = the exported manifest digest |
| Tokenizer gate R0–R4 (upstream Python, `--network none`) | `PASS`: 71 656 of 71 656 (slice 70 074 + exact-fit 1 582), exact-match rate 1.0, no pending drop; `image_id` = config digest `f215673d…`; manifest SHA-256 `c4a57349…5812` |

Two earlier attempts stopped at the by-digest pull of the uv image from ghcr.io with
`TLS handshake timeout` (`build-attempt1.log`, `build-attempt2.log`); a single manual pull of the same
digest succeeded in 12 s; the third attempt went through. No code or input changed between attempts.

## Inside the image (`in-image/`)

**The build used the worktree, not the main checkout** (`in-image-release-proof.txt`): inside the
image `sha256sum environment/nvidia/release.json` = `d69024cd…`; `release-check --descriptor-only
--offline` exit 0, `descriptor_verified` true, `verified_file_count` 93, no error; the tracked list
contains `src/paper1/nvidia_rehearsal.py`, which imports from the harness venv
(`REHEARSAL_MAX_SECONDS` 2700).

**Exercise on a user-defined Docker network with `/workspace` bind-mounted** (`exercise-2d.sh`,
`exercise-2d.out`, `probes-with-receipt.out`):

| Step | Result |
|---|---|
| O06 `init-campaign` | exit 0; runtime-config has `startup_timeout_s` = `health_timeout_s` = 600 (audit 1) |
| O06 `preflight` (no weights here) | exit 2, stderr `preflight refused: PREFLIGHT_ASSETS_NOT_READY`; `qualification/preflight-failure.json` written (`paper1-nvidia-preflight-failure-v1`, status FAILED) |
| Every probe, through the runner preflight uses (assets step skipped), with the build receipt in `/workspace` as after step B6 | runner marked as the system runner; **`vllm_installed_source: ok`** (audit 5 works without a GPU); `image_digest: ok` (identity `verified_receipt_and_baked_release`, built `33814d21…`, base `e1c1ff1a…`); `listening_sockets: ok` with `127.0.0.11:37677` exempt (`DOCKER_EMBEDDED_DNS_NO_CONTAINER_OWNER`, owner known, no owner; rule B1); `workspace_free_disk_gb: ok` on the bind mount (Part A); `vcpu`, `ram_gb`, `listening_ports`: ok; **failed probes: `foreign_gpu_pids` (no `nvidia-smi`) and `vllm_cli_flags` (`serve --help` needs the GPU driver) only** |
| `check_runtime` errors in this environment | GPU absent: `MISSING_OR_INVALID_GPU`, `MIG_OR_SHARED_GPU_FORBIDDEN`, `UNSUPPORTED_DRIVER_VERSION`, `GPU_PROCESS_PROBE_FAILED`, `FOREIGN_GPU_PROCESS_DETECTED`, `MISSING_EVIDENCE_HASH` (no `nvidia-smi` / CLI help to hash), `VLLM_CLI_REQUIRED_FLAGS_MISSING`; no weights: `MODEL_REVISION_MISMATCH`; the Docker VM is small (10 vCPU, 7.75 GB RAM, 35 GB free): `INSUFFICIENT_HOST_CPU_OR_RAM`, `INSUFFICIENT_FREE_DISK`. The probes themselves read the values correctly. |
| Without the receipt in `/workspace` (first run) | `image_digest: error` → `IMAGE_DIGEST_MISMATCH`: expected, the receipt is copied at step B6 on the pod |
| Audit 3, in the image's vLLM 0.25.0 source | `"vllm:kv_cache_usage_perc"` present, `"vllm:gpu_cache_usage_perc"` absent; `enable_log_requests` and `enable_log_outputs` default False; the sampler reads `vllm:kv_cache_usage_perc`; both logging flags are forbidden |
| `cpu-accounting` | cgroup v2, `cpu.max` = `max 100000` (no quota on the Docker VM), `cpu.stat` read (`nr_throttled`, `nr_periods`, …) |
| `init-campaign --rehearsal --from-frozen` on a campaign that is not frozen | exit 2: `REHEARSAL_SOURCE_NOT_FROZEN: manifest/main-manifest.json missing (freeze first)` |
| `--rehearsal` without `--from-frozen` | exit 2: `--rehearsal and --from-frozen go together` |
| A real v4 campaign with `completion_target_override` | `collect` exit 2: `TARGET_OVERRIDE_IN_REAL_CAMPAIGN` |

A frozen pilot cannot be built inside the image without pytest and the test fixtures; the full
rehearsal path (copy from a frozen pilot, four runs, flags, refusals, export, verify-copy) is
covered on the Mac by `tests/test_nvidia_rehearsal_collect_e2e.py` (6 passed in the full suite at
`3de5ceb`).

`/etc/profile.d/paper1-env.sh` does not exist when the container starts with `--entrypoint bash`:
it is written by the image's entrypoint at pod start (as in stage B); `paper1ctl` is on `PATH`
from the Dockerfile either way.

## Tests at the build commit

Full suite at `3de5ceb` (sequential, main `.venv`, `PYTHONPATH=src:tests:.`): 3784 passed, 15 failed,
6 skipped; the 15 failures are exactly the ids in `tests/baseline-failures.txt`.

## Not exercised

Anything that needs a GPU, weights or a real Runpod pod: the GPU probes and `vllm_cli_flags`, vLLM
startup and its log, qualify, estimate, freeze and collect on real outputs, the cgroup v1 path on a
real host (unit-tested), the rehearsal on the A100.

## Supersedes (once pushed)

The pass-2c image `sha256:ef3fcd7f…2d9f` (`docs/evidence/pass2c-build-2026-11/`): its preflight cannot
pass on a Runpod pod (`docs/evidence/stage-c-attempt2-2026-11/`).
