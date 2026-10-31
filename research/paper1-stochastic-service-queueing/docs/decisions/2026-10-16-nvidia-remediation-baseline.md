# P1-NV-REM-00 — NVIDIA Review Remediation Baseline & Pre-Remediation Inventory

- **Date:** 2026-10-16
- **Worktree:** `codex/paper1-wp0-wp1` (`research/paper1-stochastic-service-queueing`)
- **Remediation Plan:** [`docs/plans/2026-10-16-paper1-nvidia-review-remediation-plan.md`](../plans/2026-10-16-paper1-nvidia-review-remediation-plan.md)
- **Prior Implementation Plan:** [`docs/plans/2026-10-13-paper1-nvidia-rental-implementation-plan.md`](../plans/2026-10-13-paper1-nvidia-rental-implementation-plan.md)
- **Current Gate Status:** `REVIEW_REJECTED_PENDING_REMEDIATION` (Gate `G0 SAFE_BLOCKED` target in Task `T0`)

## 1. Preserved Historical Status Claim (Superseded by Adversarial Review on 2026-10-16)

Prior to the 2026-10-16 adversarial review (`R01`–`R21`), `docs/plans/2026-10-13-paper1-nvidia-rental-implementation-plan.md` recorded the following status claim:

> `OFFLINE_RELEASE_AND_CPU_PACKAGE_COMPLETE_PENDING_DOCKER_BUILD_AND_TASK7_GPU_CAPTURE. Tasks 1–6, Task 2's genuine Qwen2.5 LOCAL_TOKENIZER_SNAPSHOT asset gate (environment/nvidia/release-assets-v1, manifest SHA-256 ae468d4dee39dae357166091bbae0f31d7f909d031c5148b896866ab7c640d1b), offline CPU Tasks 8–9, and Task 10's reproducible paper package (manuscript/paper1_ru.tex, manuscript/paper1_ru.pdf, environment/nvidia/release.json, environment/nvidia/session.env, environment/nvidia/OPERATOR_HANDOFF.md) are implemented, reviewed (final-branch-review.md), and verified (219 passed across scoped suites, Ruff clean, git diff --check clean, protected historical checkpoint hashes unchanged).`

Why that status is rejected and superseded (`REVIEW_REJECTED_PENDING_REMEDIATION`):
- Although the prior unit test suite passed, adversarial counterexamples (`R01`–`R21`) demonstrated fake-pass CLI stubs (`qualify`, `preflight`, `estimate`, `collect`, `prepare-assets`, `release-check`), non-signaling `stop-owned`, non-persisting collector buffer on shutdown, per-event rather than full-lifecycle state reconstruction, median-as-mean and deterministic service draws in queue evaluation, truncated CRPS integration, non-hierarchical block bootstrap, and unverified manifest content hashes.
- No prior file or artifact is deleted; existing outputs are retained for audit provenance and explicitly marked insufficient as production or scientific evidence until Tasks `T0`–`T12` pass independent review.

## 2. Pre-Remediation Source, Test, Analysis, and Packaging SHA-256 Inventory

 recorded before any `T0` source modification:

| File | Pre-T0 SHA-256 |
| --- | --- |
| `README.md` | `a0d848e4a6bc562d580a66f28494081778ec9e0fd0fed71ce04501e3850310d9` |
| `pyproject.toml` | `bb3e63ade78dc3f77c269a190a741acee99a783c3134b5d6d75b0dc8db7744da` |
| `uv.lock` | `10ccc9f9f9b5a096326ece5b1a7f3228817049f5b174ff4452b4f5e735f30feb` |
| `configs/nvidia-campaign-v1.toml` | `8c19724fdb20e79bb1918b65eb383486ce46af3ff303bba6bea2075577c62a21` |
| `docs/plans/2026-10-13-paper1-nvidia-rental-implementation-plan.md` | `9935e7465e92c94144be51638cbb0f516e6da44959539608ce3ad108f665475b` |
| `docs/plans/2026-10-16-paper1-nvidia-review-remediation-plan.md` | `55f37d4997d296ecda80a10824412c2188491dd66e7a1a8f0d82314f4a347e94` |
| `docs/specs/2026-10-13-paper1-nvidia-rental-runbook.md` | `ed19ee10300fdbd81565bdfc2a513f6564353e5e40d432719a15a47bb2ecc131` |
| `docs/decisions/2026-10-15-vllm025-source-audit.md` | `7f1a65609951232c698da3e2bbf63b08a1842010dc9c465a590ac8db50b8ac1b` |
| `environment/nvidia/Dockerfile` | `ab71805e9aaffe5fc3f8f1b6f3f6557526089a36a4383cf117c07863d4aa73e7` |
| `environment/nvidia/entrypoint.sh` | `3896ee304d9b01dae1ca39423dd5c347d29bf072b3defe059554204a95e0fdae` |
| `environment/nvidia/build-release.sh` | `498a29d36d299880fea2ff058ae6f933a94fdbc1f948a41c6427c54fb61a77b3` |
| `environment/nvidia/release.json` | `8853d2994a71d31419146b9840c61304f310647666febd7c2e1477cf6b23255d` |
| `environment/nvidia/session.env` | `64ea9d7823c78c6d9387a4a34aa505073ba1b805c9847512d141debff5bb248e` |
| `environment/nvidia/OPERATOR_HANDOFF.md` | `c7a6a3fe965caa8661a727625d8f92c54e733613f93c3aab674eb8ee7c9d13a6` |
| `experiments/patches/vllm-0.25.0-admission.patch` | `a9a4b16717f4501b4445daa2afdf18e133edddec267a1433f887f38db3c11b3d` |
| `manuscript/paper1_ru.tex` | `55b41778a1c5fb94b4d63dd60f3afbf82c9350397d49184d740dd2ed78469d9b` |
| `src/paper1/backends/openai_stream.py` | `1444f13393785bd6c9f3ce4b2bb1df2a3ef3658c0435dd29a003f2be76eae39b` |
| `src/paper1/nvidia_calibration.py` | `58dba9b5881819c2b80af36991f1ea34d4474d75335577ad806ca6a87b421e7b` |
| `src/paper1/nvidia_campaign.py` | `5a6af46e303aaf55425501ea66e7a7206255c87e0d555c2d615d28ae5f9500a6` |
| `src/paper1/nvidia_commands.py` | `6a500b5f5149f8051d29807b3789975bcde02f7e8115d6eda64b0cb27abefb2b` |
| `src/paper1/nvidia_contract.py` | `4a328ef9158b3cec44bcac10a5fb8a3d4bccb1a5da56634cb41517820b0c2456` |
| `src/paper1/nvidia_qualification.py` | `7dda169d82669bb06d1c935ba8ddbe0fb502fa1d747bad7c971f23766ef835c4` |
| `src/paper1/nvidia_release.py` | `f1cca9c81548be1a18dea4a6a545d43a155bec57529b5f743a66f9ad54c70114` |
| `src/paper1/nvidia_workload.py` | `6b5de7ee17295354bce877192557f482474c7b24f3a6ed6dc5c7eb7ea38cba64` |
| `src/paper1/vllm_admission.py` | `dbb1736771b63ee49f31c54a7fc7c4864776fb8843019811d42ba9330342e752` |
| `analysis/main/__init__.py` | `7e1d1e512cfd4e34073abfec717acba390217d26efa5991922e5c3345256ca2a` |
| `analysis/main/evaluate.py` | `f6b255b2d8015fc361bfeb780b4bc51fb86d5f7771c6d0f636308daac6b26fcc` |
| `analysis/main/length_model.py` | `51aafdfd7760662f7cd5f0bacc572deb21afe2dbacd082e271a66671ef150ed8` |
| `analysis/main/queue_models.py` | `60ea2aa21e57274354aeadf040c734b195914266c1a2532a2b2a7656de2a412a` |
| `analysis/main/service_model.py` | `55a18e283438657df9de93afa8791c3d4bc940fa3687f18e6a4cb9f782dff17f` |
| `tests/backends/test_openai_stream.py` | `9c63be27878d1bb905b9dd8f50de06bccce1cd7cbfe221f0366988826e21bba6` |
| `tests/test_nvidia_calibration.py` | `8c4aa16af23fb3157e3fbd81e85889f465703292be6dded27ca7f31a2f2a02af` |
| `tests/test_nvidia_campaign.py` | `00a7561fded5502bac9c2272876b92087588be0d602cbf5d5f4895dac065151f` |
| `tests/test_nvidia_contract.py` | `f1f4f64fdb45df2572a0f4bb4f90b70d94fc68f3899dd81cf27014b19ecb594e` |
| `tests/test_nvidia_qualification.py` | `fb1df9efc7497634c1240fbb01d27bad0fcd90e3e0b7e9db372021c32ec68a47` |
| `tests/test_nvidia_release.py` | `5937e90dbf1e6a042d6e8905969bfb8e27798474373907257c4f947001021166` |
| `tests/test_nvidia_workload.py` | `c88a413ad42f425c7bef50b47f9951808c22076cb593adb8a6d7edcabf5e15c3` |
| `tests/test_vllm_admission.py` | `301c97a6e5cd2a07fd4ef957c12d3c3dca57641f0c65edfb80f4ca1659a42678` |
| `tests/analysis/test_evaluation.py` | `64d4790b4dda6aa6065f5f293bcd0e9d0b12299828abe634c75d2f46f10eca9a` |
| `tests/analysis/test_length_model.py` | `8b733082a4e65571cf6460d2dc6fa80936b293e1bb90f555ba90d3cfd0c7badd` |
| `tests/analysis/test_queue_models.py` | `efc2a2ca421a9ea9f0a8d86959aad8205965780274a1a20b00e551f7c6ddf244` |
| `tests/analysis/test_service_models.py` | `1e1063fe43f68c76b1cabaee40fb90e487884f0f684d64155f2d11c956e46259` |

## 3. Protected Historical Evidence Checkpoints (Must Remain Unchanged)

| Artifact | SHA-256 |
| --- | --- |
| `configs/protocol-v1.toml` | `34fcbdb333fd5b1bb4eeeb62e702931a1bb250c9bb68d5e5373408a2e6dff1c0` |
| `configs/wp2a-mac-pilot-v1.toml` | `1c7c6d6991c0af5529b6d7c704673084f576712ba3458db66621b9d339b282cc` |
| `configs/nvidia-campaign-v1.toml` | `8c19724fdb20e79bb1918b65eb383486ce46af3ff303bba6bea2075577c62a21` |
| `results/derived/mei-v10-mlx-instrumented-v1/timing-rows.jsonl` | `aa8d2e4e04d77fe51d39d3a5cac152645a673f27595f52f5f580dbaa79d04194` |
| `results/derived/mei-v10-mlx-instrumented-v1/manifest.json` | `7e2f2df7bb40d76fde2fec90d5f499436505ca22fb1e85e3c7e7521bc75cd4a6` |
| `results/reports/2026-10-12-v10-engine-residence-diagnostic/results.json` | `ea31f056da17e148e5d96bc350058ef16f7561620d1082ac5fbe005d3eb3518b` |
| `results/reports/2026-10-12-v10-engine-residence-diagnostic/predictions.jsonl` | `578475951822057ddf98109de8dfb3af6577bfe573a830eb64d48a0c6bf0a151` |
| `environment/nvidia/release-assets-v1/manifest.json` | `ae468d4dee39dae357166091bbae0f31d7f909d031c5148b896866ab7c640d1b` |

## 4. Tracked / Untracked Workspace Scope & Dependency Lock

- **Tracked modified files in project scope:** `README.md`, `docs/plans/2026-09-16-wp0-wp1-research-foundation-implementation-plan.md`, `docs/protocols/protocol-v1.md`, `docs/specs/2026-09-16-paper1-research-design.md`, `pyproject.toml`, `src/paper1/backends/openai_stream.py`, `src/paper1/cli.py`, `src/paper1/storage.py`, `tests/backends/test_openai_stream.py`, `tests/fakes.py`, `tests/test_cli.py`, `tests/test_storage.py`.
- **Untracked NVIDIA & analysis paths in project scope:** `configs/nvidia-campaign-v1.toml`, `docs/plans/2026-10-13-paper1-nvidia-rental-implementation-plan.md`, `docs/plans/2026-10-16-paper1-nvidia-review-remediation-plan.md`, `docs/specs/2026-10-13-paper1-nvidia-rental-runbook.md`, `docs/decisions/2026-10-15-vllm025-source-audit.md`, `environment/nvidia/`, `experiments/patches/vllm-0.25.0-admission.patch`, `manuscript/`, `src/paper1/nvidia_*.py`, `src/paper1/vllm_admission.py`, `analysis/main/`, `tests/test_nvidia_*.py`, `tests/test_vllm_admission.py`, `tests/analysis/`.
- **Locked dependency versions (`uv.lock`):**
  - Python `>=3.11,<3.13` (harness `.venv` on Python `3.12`)
  - `pydantic==2.13.5`
  - `pyarrow==25.0.1`
  - `openai==3.14.1`
  - `pytest==9.1.1`
  - `pytest-asyncio==1.4.0`
  - `ruff==0.16.7`
  - Pinned upstream engine source: `inputs/upstream/vllm-0.25.0-702f4814-source` at commit `702f4814fe54fabff350d43cb753ae3e47c0c276`.

## 5. Task T0 Gate Scope, Test Accounting, and Review Traceability

- **Independent Reviewer Traceability:**
  - **Reviewer Role:** `Task T0 Independent Reviewer` (`research` subagent)
  - **Conversation ID:** `a07ec35d-9791-4daf-9286-98d58d60f3c2`
  - **Saved Review Report:** [`results/reports/nvidia-remediation-v1/t0-independent-review.md`](../../results/reports/nvidia-remediation-v1/t0-independent-review.md)
  - **Transcript URI:** `/Users/quangtuan/.gemini/antigravity/brain/a07ec35d-9791-4daf-9286-98d58d60f3c2/.system_generated/logs/transcript.jsonl`
- **Test Count Accounting in `tests/test_nvidia_campaign.py`:**
  - Pre-`T0` baseline: `11` tests (`1`–`10` campaign/export/CLI tests + `11` `test_checked_in_nvidia_release_manifest_passes_offline_check`).
  - `T0` RED step: added `2` new tests (`test_qualify_rejects_bad_authorization` and `test_t0_blocks_fake_pass_receipts_and_empty_release_manifest`) $\to$ `13` total (`2 failed, 11 passed`).
  - `T0` GREEN step: after editing `src/paper1/nvidia_commands.py`, the pre-existing 11th test `test_checked_in_nvidia_release_manifest_passes_offline_check` was replaced in-place by `test_pre_remediation_release_manifest_fails_closed_on_remediated_source` (verifying that the pre-remediation `environment/nvidia/release.json` fails closed with exit code `2` once source digests change), keeping total at `13` tests (`13 passed`).
- **Explicit Gate `G0` Scope Warning:**
  - `T0` only blocks fake-pass CLI receipts in `src/paper1/nvidia_commands.py` (`prepare-assets`, `preflight`, `qualify`, `estimate`, `freeze`, `collect`, and `stop-owned` with an active lock).
  - Findings `R01`–`R06` are **NOT** closed by `T0` alone: direct programmatic invocations of `CampaignRunner` (`src/paper1/nvidia_campaign.py`), `run_qualification` (`src/paper1/nvidia_qualification.py`), and `capacity_search` / `freeze_rates_and_deadlines` (`src/paper1/nvidia_calibration.py`) still require `T1` (canonical evidence chain, authorization/scope/ceiling validation, removal of default capacities `10.0/16.0` and default `operator_cost_approved=True`, and `<root>/<campaign-id>` isolation) and `T2` (runtime budget watchdog and owned process termination).

