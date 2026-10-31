# Task T7 Baseline & Pre-Implementation Snapshot (`T7.0`)

- **Date:** 2026-10-25
- **Worktree:** `/Users/quangtuan/Workspace/University/PhD/.worktrees/paper1-wp0-wp1/research/paper1-stochastic-service-queueing`
- **Git `HEAD`:** `1fdec1afa06f303742ef4fa4b3ec9b8defa7aa10`
- **SDD Workspace:** `/Users/quangtuan/Workspace/University/PhD/.worktrees/paper1-wp0-wp1/.superpowers/sdd/2026-10-25-t7-operator-workflow/`
- **Plan Authority:** [`docs/plans/2026-10-25-t7-operator-workflow-implementation-plan.md`](../../../docs/plans/2026-10-25-t7-operator-workflow-implementation-plan.md)
- **Gate Status at Baseline:** `G0 SAFE_BLOCKED`, `G2` pending (`T5` `ACCEPTED_OFFLINE`, `T6` Round 3 offline remediation approved).

## 1. Pre-T7 In-Scope Existing File SHA-256 Inventory

Saved under `/Users/quangtuan/Workspace/University/PhD/.worktrees/paper1-wp0-wp1/.superpowers/sdd/2026-10-25-t7-operator-workflow/baseline-files/` and recorded in `baseline-sha256.json`:

| Relative Path | Pre-T7 SHA-256 |
| --- | --- |
| `src/paper1/nvidia_campaign.py` | `4c0d947cab731d696319ed75816a895594ac3817053fce574371f92f40d812c5` |
| `src/paper1/nvidia_commands.py` | `b567b68e60d8a808189ed805417f098f8fb9ec9c44be83d8c25283d08132970c` |
| `src/paper1/nvidia_release.py` | `27ec73c60a4579d7094432c18f822898d7c77a45086b1354bdb51a111ec9a9a7` |
| `environment/nvidia/OPERATOR_HANDOFF.md` | `c7a6a3fe965caa8661a727625d8f92c54e733613f93c3aab674eb8ee7c9d13a6` |
| `environment/nvidia/session.env` | `64ea9d7823c78c6d9387a4a34aa505073ba1b805c9847512d141debff5bb248e` |
| `environment/nvidia/release.json` | `8dd8fb73d296e2ec444d15292a2fede7f187d8db4eb8dc1f7701b68c21842106` |
| `tests/test_nvidia_campaign.py` | `35d64b0ed21a1d08aadfe2bdbd8d3acb2d6b1b3ae22a5c1c5d584ee4356fd494` |
| `tests/test_nvidia_release_integration.py` | `91a13cf684027a352dfc671f4ab1866716c8ba9db1e3297c77d1121186c4e3e8` |
| `docs/plans/2026-10-16-paper1-nvidia-review-remediation-plan.md` | `c6c4c182281297e56b47d41131a5b38691a1ef4dc7aa3e8ae8fb5635c3bc5427` |

New T7 files absent at baseline (`exists: false`):
- `environment/nvidia/prepare-operator-inputs.py`
- `tests/test_nvidia_operator_workflow.py`
- `tests/operator_workflow_fixtures.py`

## 2. Protected Historical Checkpoints (`8/8` Verified)

| Checkpoint Artifact | Expected & Observed SHA-256 | Status |
| --- | --- | --- |
| `configs/protocol-v1.toml` | `34fcbdb333fd5b1bb4eeeb62e702931a1bb250c9bb68d5e5373408a2e6dff1c0` | `MATCH` |
| `configs/wp2a-mac-pilot-v1.toml` | `1c7c6d6991c0af5529b6d7c704673084f576712ba3458db66621b9d339b282cc` | `MATCH` |
| `configs/nvidia-campaign-v1.toml` | `8c19724fdb20e79bb1918b65eb383486ce46af3ff303bba6bea2075577c62a21` | `MATCH` |
| `results/derived/mei-v10-mlx-instrumented-v1/timing-rows.jsonl` | `aa8d2e4e04d77fe51d39d3a5cac152645a673f27595f52f5f580dbaa79d04194` | `MATCH` |
| `results/derived/mei-v10-mlx-instrumented-v1/manifest.json` | `7e2f2df7bb40d76fde2fec90d5f499436505ca22fb1e85e3c7e7521bc75cd4a6` | `MATCH` |
| `results/reports/2026-10-12-v10-engine-residence-diagnostic/results.json` | `ea31f056da17e148e5d96bc350058ef16f7561620d1082ac5fbe005d3eb3518b` | `MATCH` |
| `results/reports/2026-10-12-v10-engine-residence-diagnostic/predictions.jsonl` | `578475951822057ddf98109de8dfb3af6577bfe573a830eb64d48a0c6bf0a151` | `MATCH` |
| `environment/nvidia/release-assets-v1/manifest.json` | `ae468d4dee39dae357166091bbae0f31d7f909d031c5148b896866ab7c640d1b` | `MATCH` |

## 3. Task T5 Accepted Files & Non-Transfer AST Slices at T7 Baseline

- `src/paper1/nvidia_runtime.py`: `7fb2a7dd9b2e3418094da8784a1b94f8c363f6a19b47b3e50c3bade38ccde9eb` (must remain byte-identical)
- `tests/test_warmup_clock_contract.py`: `5fbbc4f7074c4ec54b643d80b7ca1a50f53a66724f12f822b69f7ddc4a4d26d6` (must remain byte-identical)
- `tests/test_nvidia_runtime.py`: `801d961271fbd9ffada377f9590756a4f3367ee65d70ce49d39cb636f9cc2780` (must remain byte-identical)
- `src/paper1/nvidia_campaign.py`: `4c0d947cab731d696319ed75816a895594ac3817053fce574371f92f40d812c5` — all 27 non-transfer top-level AST nodes (including `CampaignRunner`, `RunBundle`, `RunSpec`, `build_132_run_specs`, `_atomic_write_no_replace`, `_rename_no_replace`, etc.) are snapshotted in `campaign-non-transfer-baseline.json` for byte-for-byte verification after T7 export/copy edits.

## 4. Baseline Test & CLI Execution (`T7.0`)

1. `PYTHONDONTWRITEBYTECODE=1 .venv/bin/pytest -q -p no:cacheprovider tests/test_nvidia_campaign.py tests/test_nvidia_release.py tests/test_nvidia_release_integration.py`
   - **Sandbox note:** `.venv/bin/python` is a symlink to `/Users/quangtuan/.local/share/uv/python/cpython-3.12-macos-aarch64-none/bin/python3.12` outside the workspace sandbox (`Operation not permitted` in sandbox), so `.venv/bin/pytest` requires `BypassSandbox: true`.
   - **Result:** Exit `0` (`57 passed in 31.81s`, `0` existing failures).
2. `.venv/bin/python -m paper1.nvidia_commands --help`
   - **Result:** Exit `0` (`usage: paper1ctl [-h] {release-check,prepare-assets,preflight,qualify,estimate,freeze,collect,status,verify,export,verify-copy,stop-owned} ...`).
