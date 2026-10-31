# Task T6 Independent Review & Round-2 Remediation Verification (`R14–R19`)

> Historical Round-2 report. Its completion claims are superseded by the
> [Round-3 verification report](t6-round3-verification-2026-10-25.md), recording
> the three additional fixes, actual tests and pending operational gates.

- **Date:** 2026-10-24
- **Scope:** Task `T6` ("Assets, release inventory và Docker thực sự dùng được", lines 187–203 of [`docs/plans/2026-10-16-paper1-nvidia-review-remediation-plan.md`](file:///Users/quangtuan/Workspace/University/PhD/.worktrees/paper1-wp0-wp1/research/paper1-stochastic-service-queueing/docs/plans/2026-10-16-paper1-nvidia-review-remediation-plan.md))
- **Operational Gate:** `G0 SAFE_BLOCKED` (`G2` pending: `PENDING_DOCKER_DAEMON_BUILD`, `PENDING_GPU_HOST_TRANSFER`, `PENDING_GPU_QUALIFICATION`)
- **Fix-Only Diff (`R1 -> R2`):** [`task-t6-r1-to-r2.diff`](file:///Users/quangtuan/Workspace/University/PhD/.worktrees/paper1-wp0-wp1/.superpowers/sdd/2026-10-23-t6-release-asset-remediation/task-t6-r1-to-r2.diff) (`ea82536c858a3329f21b65aa4ec586369f6c2b987c492d378af3bd21fe53e020`)
- **Cumulative Diff (`Baseline -> R2`):** [`task-t6-release-asset-remediation.diff`](file:///Users/quangtuan/Workspace/University/PhD/.worktrees/paper1-wp0-wp1/.superpowers/sdd/2026-10-23-t6-release-asset-remediation/task-t6-release-asset-remediation.diff) (`21c08202e7d75d8916d789dd84e3735e4a3eb1cdf16084958326a350475e1270`)

---

## 1. Round-1 User Review Findings (`[P1-1]` through `[P1-5]`) & Verified Remediations

| ID | Round-1 P1 Finding | Round-2 Fix & Independent Verification |
|---|---|---|
| `[P1-1]` | Synthetic 714-byte fake shards were accepted as `FULL_WEIGHTS_READY` (`execution_ready=True`) because production descriptors had empty `weight_file_digests`. | [`src/paper1/nvidia_release.py:865-955`](file:///Users/quangtuan/Workspace/University/PhD/.worktrees/paper1-wp0-wp1/research/paper1-stochastic-service-queueing/src/paper1/nvidia_release.py#L865-L955) now requires a valid 64-hex SHA-256 digest in `descriptor.weight_file_digests` for `model.safetensors.index.json` and every required `.safetensors` shard before granting `FULL_WEIGHTS_READY` or `execution_ready=True`. Against production [`environment/nvidia/release.json`](file:///Users/quangtuan/Workspace/University/PhD/.worktrees/paper1-wp0-wp1/research/paper1-stochastic-service-queueing/environment/nvidia/release.json), 714-byte fake shards fail closed (`verified=False`, `full_weights_ready=False`, `execution_ready=False`, `MISSING_PINNED_WEIGHT_DIGEST`). Positive full-weights tests use a dedicated test-only descriptor fixture (`_write_test_release_json_with_weight_digests`). |
| `[P1-2]` | Malformed receipts (`[]` for build receipt, `{}` for asset receipt) bypassed verification gates. | [`src/paper1/nvidia_release.py:1405-1575`](file:///Users/quangtuan/Workspace/University/PhD/.worktrees/paper1-wp0-wp1/research/paper1-stochastic-service-queueing/src/paper1/nvidia_release.py#L1405-L1575) and [`src/paper1/nvidia_release.py:2045-2180`](file:///Users/quangtuan/Workspace/University/PhD/.worktrees/paper1-wp0-wp1/research/paper1-stochastic-service-queueing/src/paper1/nvidia_release.py#L2045-L2180) unconditionally validate `type(rec) is dict`, `schema_version`, all required fields (`_REQUIRED_BUILD_RECEIPT_FIELDS`, `_REQUIRED_ASSETS_RECEIPT_FIELDS`, `_REQUIRED_ASSETS_RECEIPT_MODEL_FIELDS`), exact `release_descriptor_sha256` match, and complete `models` entries. `[]`, `{}`, `null`, missing fields, wrong schema, and wrong release hash all fail closed (`release_ready=False` / `verified=False`, CLI exit code `2`). |
| `[P1-3]` | Asset copy and Docker/transfer staging overwrote or called `shutil.rmtree()` on caller-supplied destinations, deleting existing sentinel files. | [`src/paper1/nvidia_release.py:1110-1395`](file:///Users/quangtuan/Workspace/University/PhD/.worktrees/paper1-wp0-wp1/research/paper1-stochastic-service-queueing/src/paper1/nvidia_release.py#L1110-L1395) and [`src/paper1/nvidia_release.py:2230-2415`](file:///Users/quangtuan/Workspace/University/PhD/.worktrees/paper1-wp0-wp1/research/paper1-stochastic-service-queueing/src/paper1/nvidia_release.py#L2230-L2415) reject symlinks (`_has_symlink_in_path`), refuse existing non-empty destinations (`FileExistsError` / `DESTINATION_ALREADY_EXISTS_NON_EMPTY`) and existing receipts (`EXISTING_RECEIPT_REFUSED_NO_OVERWRITE`), stage into a sibling temporary directory, verify before publishing, and publish via `_rename_no_replace`. Existing sentinel files and valid receipts remain 100% intact. |
| `[P1-4]` | `prepare-assets --download-pinned-snapshot` only checked authorization format, allowing a mismatched `manifest_sha256` and `run_scope="main"` to invoke `snapshot_downloader`. | [`src/paper1/nvidia_release.py:1218-1260`](file:///Users/quangtuan/Workspace/University/PhD/.worktrees/paper1-wp0-wp1/research/paper1-stochastic-service-queueing/src/paper1/nvidia_release.py#L1218-L1260) and [`src/paper1/nvidia_release.py:2495-2565`](file:///Users/quangtuan/Workspace/University/PhD/.worktrees/paper1-wp0-wp1/research/paper1-stochastic-service-queueing/src/paper1/nvidia_release.py#L2495-L2565) enforce `manifest_sha256 == release_sha` (`MANIFEST_SHA256_MISMATCH`) and `expected_scope="prepare-assets"` (`SCOPE_MISMATCH:expected=prepare-assets`) before any download call (`call_count == 0` on wrong hash or wrong scope). |
| `[P1-5]` | Staged/packaged bundle omitted the local tokenizer directories required by `verify_release_descriptor`, failing verification with `MISSING_LOCAL_TOKENIZER_DIR`. | [`src/paper1/nvidia_release.py:2230-2355`](file:///Users/quangtuan/Workspace/University/PhD/.worktrees/paper1-wp0-wp1/research/paper1-stochastic-service-queueing/src/paper1/nvidia_release.py#L2230-L2355) stages the verified local tokenizer/metadata directories (`inputs/upstream/qwen2.5-7b-instruct-a09a3545-tokenizer`, `inputs/upstream/qwen2.5-3b-instruct-aa8e7253-tokenizer`) and upstream vLLM source tree (`inputs/upstream/vllm-0.25.0-702f4814-source`) while still excluding weights, private keys, and raw/sealed data, and self-verifies the staged bundle in an isolated directory (`descriptor_verified=True`, `errors=()`). |

---

## 2. Independent Verification Evidence

- **Diff & Snapshot Integrity:**
  - `reviewed-r1-files/` matches `reviewed-r1-sha256.txt` 100%.
  - Applying `task-t6-r1-to-r2.diff` (`patch -p1`) to a clean copy of `reviewed-r1-files/` reproduces all 11 T6-scoped files bit-for-bit.
  - Applying `task-t6-release-asset-remediation.diff` (`patch -p1`) to a clean copy of `baseline-files/` reproduces all 11 T6-scoped files bit-for-bit.
- **Test Suites:**
  - T6 unit, integration & workload tests: **42 passed** (`29 passed` in `test_nvidia_release.py` + `test_nvidia_release_integration.py`, `13 passed` in `test_nvidia_workload.py`).
  - Full NVIDIA suite (`test_nvidia_release.py`, `test_nvidia_release_integration.py`, `test_nvidia_campaign.py`, `test_nvidia_evidence.py`, `test_nvidia_qualification.py`, `test_nvidia_runtime.py`, `test_nvidia_contract.py`, `test_nvidia_calibration.py`, `test_vllm_admission.py`, `test_nvidia_workload.py`): **204 passed, 0 failed, 0 skipped**.
- **Ruff & Whitespace:**
  - `.venv/bin/ruff check`: `All checks passed!`
  - `git diff --check`: `0` issues.
- **Protected Checkpoints & T5 Accepted Digests:**
  - All 8 protected historical checkpoint SHA-256 digests and all 5 T5 accepted file SHA-256 digests match 100%.
