# T12 Independent Release Audit and GPU Rental Gate (`G1 OFFLINE_VERIFIED`) — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use `superpowers:subagent-driven-development` (recommended) or `superpowers:executing-plans` to implement this plan task-by-task (`T12.0`–`T12.5`). Steps use checkbox (`- [ ]`) syntax for tracking. Three independent read-only reviewers (`Reviewer 1: Runtime & Authorization`, `Reviewer 2: Measurement & vLLM Source Patch`, `Reviewer 3: Mathematics, Statistics & Package`) must audit their respective tracks without any reviewer approving code they authored. User policy overrides skill defaults: no `git add`, `git commit`, `git push`, destructive cleanup, live Docker daemon build, multi-GB Hugging Face weight download, or paid GPU action without separate authorization.

**Goal:** Execute the final offline remediation task `T12` ("Independent release audit và gate thuê GPU", covering `R01`–`R21` end-to-end verification) to establish Gate `G1 OFFLINE_VERIFIED` while strictly preserving `G2`–`G5` as pending live gates (`scientific_acceptance = False`).

**Architecture:** Treat all production runtime, instrumentation, release, analysis, and manuscript files from `T0`–`T11` (all 56 files tracked in `environment/nvidia/release.json["file_digests"]`, `environment/nvidia/release.json` itself, and `manuscript/paper1_ru.{tex,pdf}`) as **immutable read-only inputs** unless a genuine `P0`/`P1`/`P2` defect is uncovered during audit. Add a dedicated offline audit test suite (`tests/test_nvidia_remediation_audit.py`), run all `R01`–`R21` counterexample regressions and the complete 68-file offline `pytest` suite (`1060+` tests) with `0` failures and `0` silent skips, run Ruff and `git diff --check`, run `graphify update .`, dispatch three independent domain reviewers, and publish `docs/decisions/2026-10-16-nvidia-remediation-acceptance.md` + `results/reports/nvidia-remediation-v1/t12-*`.

**Tech Stack:** Python 3.12 (`.venv/bin/pytest`, `.venv/bin/ruff`), `git diff --check`, `graphify`, POSIX SHA-256 content addressing. No new dependencies.

**Spec:**
- [Master remediation plan, T12 (`R01`–`R21`, lines 30–68, 311–345)](2026-10-16-paper1-nvidia-review-remediation-plan.md)
- [Pre-remediation baseline & 8 historical checkpoints](../decisions/2026-10-16-nvidia-remediation-baseline.md)
- [NVIDIA rental runbook](../specs/2026-10-13-paper1-nvidia-rental-runbook.md)
- [Research design §§11–17](../specs/2026-09-16-paper1-research-design.md)
- [P1-A01 information & queueing amendment](../decisions/2026-09-20-p1-a01-information-queueing-amendment.md)
- [vLLM 0.25.0 source audit](../decisions/2026-10-15-vllm025-source-audit.md)
- [T5 warm-up clock contract](../decisions/2026-10-20-t5-warmup-clock-contract.md) & [T5 final acceptance](../../results/reports/nvidia-remediation-v1/t5-final-acceptance-2026-10-23.md)
- [T6 Round 3 verification](../../results/reports/nvidia-remediation-v1/t6-round3-verification-2026-10-25.md)
- [T7 operator workflow plan](2026-10-25-t7-operator-workflow-implementation-plan.md) & [T7 independent review](../../results/reports/nvidia-remediation-v1/t7-independent-review.md)
- [T8 model freeze & CRPS closeout](../../results/reports/nvidia-remediation-v1/t8-closeout-2026-10-26.md)
- [T9 queue moments & baselines closeout](../../results/reports/nvidia-remediation-v1/t9-independent-review.md)
- [T10 hierarchical uncertainty & adequacy closeout](../../results/reports/nvidia-remediation-v1/t10-final-closeout-2026-10-27.md)
- [T11 documentation, output package & manuscript review](../../results/reports/nvidia-remediation-v1/t11-independent-review.md)

**Status:** `READY_FOR_USER_REVIEW` (`2026-10-27`). Tasks `T0`–`T11` are completed offline; `T12` closes Gate `G1 OFFLINE_VERIFIED`.

---

## Global Constraints

1. **Workspace & Worktree:** Execute inside `/Users/quangtuan/Workspace/University/PhD/.worktrees/paper1-wp0-wp1/research/paper1-stochastic-service-queueing` with SDD evidence stored in `/Users/quangtuan/Workspace/University/PhD/.worktrees/paper1-wp0-wp1/.superpowers/sdd/2026-10-27-t12-independent-release-audit`.
2. **Read-Only Production & Manuscript Invariant:** All 77 tracked files in `environment/nvidia/release.json["file_digests"]`, `environment/nvidia/release.json` itself (`SHA-256: 41d0e18a6e89e1fe53e51a1bd8a2a2a5cb1599b3d65257d4c7a09aeb63b423ac`, `build_code_sha256: 34416249e1fb78e5e3b3fb397f25897538fbb7f4221fa6ca7802e5bf009decbe`), `manuscript/paper1_ru.tex` (`SHA-256: 430b722e59bdfa0d83a564eecaf25c61a8cd18c970542db6ff70e1d280963349`), `manuscript/paper1_ru.pdf` (`SHA-256: ac7b9576d9781f8d97c88cf5e229ea1617f7abd48b7192cd40682e8544b75839`), all 67 existing test files under `tests/`, and all `T0`–`T11` closeout artifacts under `results/reports/nvidia-remediation-v1/t{0..11}-*` MUST remain 100% byte-identical unless an independent reviewer identifies a blocking `P0`/`P1`/`P2` bug.
3. **Protected Historical Checkpoints (8/8 Byte-Identical):**
   - `configs/protocol-v1.toml`: `34fcbdb333fd5b1bb4eeeb62e702931a1bb250c9bb68d5e5373408a2e6dff1c0`
   - `configs/wp2a-mac-pilot-v1.toml`: `1c7c6d6991c0af5529b6d7c704673084f576712ba3458db66621b9d339b282cc`
   - `configs/nvidia-campaign-v1.toml`: `8c19724fdb20e79bb1918b65eb383486ce46af3ff303bba6bea2075577c62a21`
   - `results/derived/mei-v10-mlx-instrumented-v1/timing-rows.jsonl`: `aa8d2e4e04d77fe51d39d3a5cac152645a673f27595f52f5f580dbaa79d04194`
   - `results/derived/mei-v10-mlx-instrumented-v1/manifest.json`: `7e2f2df7bb40d76fde2fec90d5f499436505ca22fb1e85e3c7e7521bc75cd4a6`
   - `results/reports/2026-10-12-v10-engine-residence-diagnostic/results.json`: `ea31f056da17e148e5d96bc350058ef16f7561620d1082ac5fbe005d3eb3518b`
   - `results/reports/2026-10-12-v10-engine-residence-diagnostic/predictions.jsonl`: `578475951822057ddf98109de8dfb3af6577bfe573a830eb64d48a0c6bf0a151`
   - `environment/nvidia/release-assets-v1/manifest.json`: `ae468d4dee39dae357166091bbae0f31d7f909d031c5148b896866ab7c640d1b`
4. **Honest Gate Separation (`G1` vs `G2`–`G5`):**
   - `G0 (SAFE_BLOCKED)`: Satisfied (`T0`–`T11` block all fake-pass paths).
   - `G1 (OFFLINE_VERIFIED)`: Target of `T12` after full suite, `R01`–`R21` regressions, static checks, and 3 independent domain reviews pass with zero open `P0`/`P1`/`P2` issues.
   - `G2 (READY_TO_RENT_FOR_QUALIFICATION)`: Remains **`PENDING`** (`built_image_digest = "PENDING_DOCKER_DAEMON_BUILD"`, `full_weights_status = "PENDING_GPU_HOST_TRANSFER"`).
   - `G3 (MAIN_READY)`: Remains **`PENDING`** (requires live `A100 SXM 80 GB` hardware qualification `O07`, calibration `O08`, and fresh user approval of candidate `main-manifest.json` + campaign `freeze` `O09`; prior Mac/MLX V10 authorization never carries over).
   - `G4 (CAPTURE_COMPLETE + COPY_VERIFIED)` & `G5 (SCIENTIFIC_DATA_SUFFICIENT / INCONCLUSIVE)`: Remain **`PENDING`** (`scientific_acceptance = False`).
5. **No Git Mutation:** Do not run `git add`, `git commit`, `git push`, `git checkout`, or `git reset`.

## Review Focus

1. **Empty Selector or Silent Skip Masking Unrun Counterexamples (`R01`–`R21`):** A `pytest -k` selector that collects `0` items or silently skips a loopback TCP / tokenizer test could falsely report green. `tests/test_nvidia_remediation_audit.py` must programmatically assert that every `R01`–`R21` mapped test function exists in its target module AST, and the `T12` test runner must verify `0 skipped`, `0 xfailed`, and `>= 1` collected test per selector.
2. **Legacy Mac/MLX Test Semantic Drift:** Remediating NVIDIA runtime/analysis modules must not break or alter the meaning of the 49 legacy Mac/MLX and core harness test files (`test_e0.py`, `test_pilot*.py`, `test_engine_event_*.py`, `test_engine_overhead_*.py`, `test_cli.py`, `test_runner.py`, `test_readiness.py`, `test_telemetry.py`, `test_storage.py`, etc.). `tests/test_nvidia_remediation_audit.py` must verify that all legacy test modules remain intact and pass 100%.
3. **Self-Reported Gate Escalation in Acceptance Docs:** `docs/decisions/2026-10-16-nvidia-remediation-acceptance.md` or `environment/nvidia/release.json` must never claim `G2 = READY_TO_RENT`, `release_ready = True` (for full weights), or `scientific_acceptance = True` when only `G1 OFFLINE_VERIFIED` is achieved.
4. **Cross-Track Drift Between `release.json`, Staged Bundle, and `OPERATOR_HANDOFF.md`:** `verify_release_descriptor` on both the live worktree and an isolated clean-directory staged transfer bundle (`stage_docker_build_context` / `package_release_transfer_bundle`) must pass with `descriptor_verified = True` and `0` missing or modified files.
5. **Untracked Python Files Omitted from Ruff / Whitespace Audit:** Because new remediation modules (`src/paper1/nvidia_*.py`, `src/paper1/vllm_admission.py`, `analysis/main/*.py`, `environment/nvidia/prepare-operator-inputs.py`, `tests/test_nvidia_*.py`, `tests/test_vllm_admission.py`, `tests/test_warmup_clock_contract.py`, `tests/operator_workflow_fixtures.py`, `tests/analysis/*.py`) are untracked in git, `git diff --check` alone only inspects tracked files; `T12` must run both `git diff --check` AND an explicit trailing-whitespace/conflict-marker scan + `.venv/bin/ruff check` across all tracked and untracked remediation files.

---

## File Structure & Scope

- **Create:**
  1. `tests/test_nvidia_remediation_audit.py` — Programmatic `T12` release-audit test suite verifying `R01`–`R21` counterexample mapping, AST presence of all `1060+` test functions across 67+ test files, 8 historical checkpoint hashes, `release.json` Layer-1 descriptor + clean-directory staging integrity, `G1` vs `G2`–`G5` gate invariants, and `OPERATOR_HANDOFF.md` / acceptance checklist CLI & API contract parity.
  2. `docs/decisions/2026-10-16-nvidia-remediation-acceptance.md` — Formal `G1 OFFLINE_VERIFIED` acceptance record, `R01`–`R21` closure matrix, 3-reviewer sign-off summary, and `G2`–`G5` operator pre-flight checklist.
  3. `results/reports/nvidia-remediation-v1/t12-baseline.md`
  4. `results/reports/nvidia-remediation-v1/t12-r01-r21-regression-matrix.md`
  5. `results/reports/nvidia-remediation-v1/t12-full-suite-and-static-audit.md`
  6. `results/reports/nvidia-remediation-v1/t12-reviewer1-runtime-authorization.md`
  7. `results/reports/nvidia-remediation-v1/t12-reviewer2-measurement-source-patch.md`
  8. `results/reports/nvidia-remediation-v1/t12-reviewer3-mathematics-statistics.md`
  9. `results/reports/nvidia-remediation-v1/t12-implementation-report.md`
  10. `results/reports/nvidia-remediation-v1/t12-limitations.md`
  11. `results/reports/nvidia-remediation-v1/t12-test-results.json`
- **Modify:**
  1. `docs/plans/2026-10-16-paper1-nvidia-review-remediation-plan.md` — Update status header to `G1 OFFLINE_VERIFIED` (keeping `G0 SAFE_BLOCKED` active against unauthorized GPU runs and `G2`–`G5` pending), synchronize `T6` offline checkboxes (`lines 193–198`) with `t6-round3-verification-2026-10-25.md`, and tick `T12` checkboxes (`lines 315–321`) after all 3 independent reviews pass.
  2. `environment/nvidia/OPERATOR_HANDOFF.md` & `environment/nvidia/release.json` — Synchronize post-`O13` offline evaluation API snippet (`evaluate_final_from_files`, `generate_reproducible_tables_and_figures`, `reproduce_package_from_files`) and pre-`FINAL` analysis model freeze boundary (`freeze_models` + `write_frozen_model_bundle`).
- **Read-Only (Must Remain 100% Byte-Identical):**
  - All 76 other files listed in `environment/nvidia/release.json["file_digests"]`
  - `manuscript/paper1_ru.tex` and `manuscript/paper1_ru.pdf`
  - All 8 protected historical checkpoints in `docs/decisions/2026-10-16-nvidia-remediation-baseline.md`
  - All 67 pre-existing test files under `tests/`

---

### Task T12.0: Pre-T12 Snapshot, Read-Only Inventory & `R01`–`R21` Audit Test Suite

**Files:**
- Create: `/Users/quangtuan/Workspace/University/PhD/.worktrees/paper1-wp0-wp1/.superpowers/sdd/2026-10-27-t12-independent-release-audit/baseline-sha256.json`
- Create: `results/reports/nvidia-remediation-v1/t12-baseline.md`
- Create: `tests/test_nvidia_remediation_audit.py`

**Interfaces:**
- Consumes:
  - `paper1.nvidia_release.verify_release_descriptor(release_path: Path) -> dict[str, Any]`
  - `paper1.nvidia_release.verify_release_and_receipt(release_path: Path, receipt_path: Path | None, *, require_full_weights: bool) -> dict[str, Any]`
  - `paper1.nvidia_release.package_release_transfer_bundle(release_path: Path, output_dir: Path) -> dict[str, Any]`
- Produces:
  - `tests/test_nvidia_remediation_audit.py` with 7 audit test functions:
    1. `test_t12_r01_to_r21_counterexample_registry_and_ast_presence()`
    2. `test_t12_complete_test_collection_and_legacy_mac_mlx_suite_integrity()`
    3. `test_t12_protected_historical_checkpoints_and_readonly_release_digests()`
    4. `test_t12_release_descriptor_and_clean_transfer_bundle_stage_verification(tmp_path: Path)`
    5. `test_t12_gate_boundaries_g1_offline_verified_and_g2_to_g5_pending(tmp_path: Path)`
    6. `test_t12_acceptance_decision_and_closeout_reports_consistency()`
    7. `test_t12_operator_handoff_and_acceptance_checklist_api_and_cli_contract(tmp_path: Path)`

- [ ] **Step 1: Snapshot pre-T12 state and record SHA-256 baseline**

Create `$SDD/baseline-files/` (copying `docs/plans/2026-10-16-paper1-nvidia-review-remediation-plan.md`), compute SHA-256 digests for all 56 `release.json` tracked files, `release.json`, `manuscript/paper1_ru.{tex,pdf}`, all 8 protected historical checkpoints, and all 67 existing test files, and write `$SDD/baseline-sha256.json` and `results/reports/nvidia-remediation-v1/t12-baseline.md`.

- [ ] **Step 2: Write `tests/test_nvidia_remediation_audit.py` (with `test_t12_acceptance_decision_and_closeout_reports_consistency` initially failing RED before `docs/decisions/2026-10-16-nvidia-remediation-acceptance.md` exists)**

```python
R01_TO_R21_REGRESSION_MAP: dict[str, tuple[tuple[str, str], ...]] = {
    "R01": (
        ("tests/test_nvidia_campaign.py", "test_qualify_rejects_bad_authorization"),
        ("tests/test_nvidia_qualification.py", "test_qualification_requires_exact_two_model_set_and_3024_rows_per_model"),
    ),
    "R02": (
        ("tests/test_nvidia_campaign.py", "test_collect_dispatches_ concrete_schedule_and_writes_raw_artifacts"),
        ("tests/test_nvidia_operator_workflow.py", "test_t7_layer2_full_o01_to_o13_clean_host_rehearsal"),
    ),
    # ... exact verified (file, test_function) pairs for R01 through R21 ...
}
```

Ensure `test_t12_acceptance_decision_and_closeout_reports_consistency` asserts that `docs/decisions/2026-10-16-nvidia-remediation-acceptance.md` exists, covers every `R01`–`R21` ID, records `G1 = OFFLINE_VERIFIED`, and explicitly keeps `G2`, `G3`, `G4`, `G5` as `PENDING` and `scientific_acceptance = False`.

- [ ] **Step 3: Run `tests/test_nvidia_remediation_audit.py` to capture RED log**

Run: `PYTHONDONTWRITEBYTECODE=1 .venv/bin/pytest -q -p no:cacheprovider tests/test_nvidia_remediation_audit.py`
Expected: `5 passed, 1 failed` (`test_t12_acceptance_decision_and_closeout_reports_consistency` fails because `docs/decisions/2026-10-16-nvidia-remediation-acceptance.md` is not yet created); save to `$SDD/red-pytest.log`.

---

### Task T12.1: Explicit `R01`–`R21` Counterexample Regression Execution & Complete Offline Suite Audit

**Files:**
- Create: `results/reports/nvidia-remediation-v1/t12-r01-r21-regression-matrix.md`
- Create: `results/reports/nvidia-remediation-v1/t12-full-suite-and-static-audit.md`

**Interfaces:**
- Consumes: All 67 existing test modules under `tests/` and all modified Python/Markdown/LaTeX files from `T0`–`T11`.
- Produces: Raw pytest execution logs in `$SDD/` and structured audit reports in `results/reports/nvidia-remediation-v1/`.

- [ ] **Step 1: Execute every `R01`–`R21` counterexample regression test explicitly and verify `0` failures and `0` skips**

Run the exact node IDs mapped to `R01`–`R21` across:
- `tests/test_nvidia_campaign.py`
- `tests/test_nvidia_evidence.py`
- `tests/test_nvidia_runtime.py`
- `tests/test_warmup_clock_contract.py`
- `tests/test_vllm_admission.py`
- `tests/test_nvidia_qualification.py`
- `tests/test_nvidia_calibration.py`
- `tests/test_nvidia_release.py`
- `tests/test_nvidia_release_integration.py`
- `tests/test_nvidia_workload.py`
- `tests/test_nvidia_operator_workflow.py`
- `tests/analysis/test_service_models.py`
- `tests/analysis/test_probability_scores.py`
- `tests/analysis/test_queue_models.py`
- `tests/analysis/test_uncertainty.py`
- `tests/analysis/test_evaluation.py`

Save output to `$SDD/r01-r21-counterexamples-pytest.log` and write `results/reports/nvidia-remediation-v1/t12-r01-r21-regression-matrix.md`.

- [ ] **Step 2: Execute the remediation scoped suite from `2026-10-16-paper1-nvidia-review-remediation-plan.md` line 326**

Run:
```bash
PYTHONDONTWRITEBYTECODE=1 .venv/bin/pytest -q -p no:cacheprovider \
  tests/test_nvidia_*.py \
  tests/test_warmup_clock_contract.py \
  tests/test_vllm_admission.py \
  tests/analysis \
  tests/backends/test_openai_stream.py \
  tests/test_telemetry.py \
  tests/test_runner.py \
  tests/test_readiness.py
```
Expected: `0 failed, 0 skipped, 0 errors`; save output to `$SDD/remediation-scoped-suite-pytest.log`.

- [ ] **Step 3: Execute the full repository test suite (`tests/`) from line 327**

Run:
```bash
PYTHONDONTWRITEBYTECODE=1 .venv/bin/pytest -q -p no:cacheprovider tests
```
Expected: All `1060+` tests across all 68 test modules pass with `0 failed, 0 skipped, 0 errors`; save output to `$SDD/full-repo-suite-pytest.log`.

- [ ] **Step 4: Run Ruff, `git diff --check`, untracked whitespace check, and `graphify update .`**

Run:
```bash
.venv/bin/ruff check src/paper1 analysis/main environment/nvidia/prepare-operator-inputs.py tests/test_nvidia_*.py tests/test_warmup_clock_contract.py tests/test_vllm_admission.py tests/operator_workflow_fixtures.py tests/analysis
git diff --check
```
Plus run a Python check verifying zero trailing whitespace or merge-conflict markers across all untracked remediation files, and run `graphify update .` from the worktree root. Save logs to `$SDD/ruff-and-whitespace.log` and write `results/reports/nvidia-remediation-v1/t12-full-suite-and-static-audit.md`.

---

### Task T12.2: Three Independent Domain Reviews (`Reviewer 1`, `Reviewer 2`, `Reviewer 3`)

**Files:**
- Create: `results/reports/nvidia-remediation-v1/t12-reviewer1-runtime-authorization.md`
- Create: `results/reports/nvidia-remediation-v1/t12-reviewer2-measurement-source-patch.md`
- Create: `results/reports/nvidia-remediation-v1/t12-reviewer3-mathematics-statistics.md`

**Interfaces:**
- Dispatch 3 separate read-only `research` subagents in parallel (per `2026-10-16-paper1-nvidia-review-remediation-plan.md` line 318: *"Independent reviewer1 kiểm runtime end-to-end và authorization; reviewer2 kiểm measurement/source patch; reviewer3 kiểm mathematics/statistics. Không reviewer nào tự duyệt code mình vừa viết"*).

- [ ] **Step 1: Dispatch `Reviewer 1 — Runtime End-to-End, Release & Authorization Auditor` (`R01`–`R06`, `R10`–`R13`)**

Scope: `src/paper1/nvidia_evidence.py`, `src/paper1/nvidia_runtime.py`, `src/paper1/nvidia_campaign.py`, `src/paper1/nvidia_commands.py`, `src/paper1/nvidia_qualification.py`, `src/paper1/nvidia_calibration.py`, `src/paper1/nvidia_release.py`, `environment/nvidia/{Dockerfile,build-release.sh,entrypoint.sh,prepare-operator-inputs.py,OPERATOR_HANDOFF.md,session.env,release.json}`, and corresponding tests. Record verbatim report in `results/reports/nvidia-remediation-v1/t12-reviewer1-runtime-authorization.md`.

- [ ] **Step 2: Dispatch `Reviewer 2 — Measurement, Writer Lifecycle & vLLM 0.25.0 Source Patch Auditor` (`R07`–`R09`)**

Scope: `src/paper1/vllm_admission.py`, `experiments/patches/vllm-0.25.0-admission.patch`, `inputs/upstream/vllm-0.25.0-702f4814-source/`, `docs/decisions/2026-10-15-vllm025-source-audit.md`, `src/paper1/backends/openai_stream.py`, and `tests/test_vllm_admission.py`. Record verbatim report in `results/reports/nvidia-remediation-v1/t12-reviewer2-measurement-source-patch.md`.

- [ ] **Step 3: Dispatch `Reviewer 3 — Mathematical, Statistical & Manuscript Package Auditor` (`R14`–`R21`)**

Scope: `analysis/main/{service_model.py,probability_scores.py,queue_models.py,uncertainty.py,evaluate.py,length_model.py}`, `manuscript/paper1_ru.{tex,pdf}`, `README.md`, `docs/plans/2026-10-13-paper1-nvidia-rental-implementation-plan.md`, and `tests/analysis/test_*.py`. Record verbatim report in `results/reports/nvidia-remediation-v1/t12-reviewer3-mathematics-statistics.md`.

- [ ] **Step 4: Gate on Reviewer Findings**

If any reviewer reports a `Critical (P0/P1)` or `Important (P2)` issue affecting measurement, integrity, statistical validity, or operability, stop and remediate before proceeding to `T12.3`.

---

### Task T12.3: Author Formal `G1` Acceptance Decision & Synchronize Master Remediation Plan

**Files:**
- Create: `docs/decisions/2026-10-16-nvidia-remediation-acceptance.md`
- Modify: `docs/plans/2026-10-16-paper1-nvidia-review-remediation-plan.md:13,193-199,315-321`
- Create: `results/reports/nvidia-remediation-v1/t12-implementation-report.md`
- Create: `results/reports/nvidia-remediation-v1/t12-limitations.md`
- Create: `results/reports/nvidia-remediation-v1/t12-test-results.json`

**Interfaces:**
- Produces: Complete `docs/decisions/2026-10-16-nvidia-remediation-acceptance.md` satisfying `test_t12_acceptance_decision_and_closeout_reports_consistency()`.

- [ ] **Step 1: Write `docs/decisions/2026-10-16-nvidia-remediation-acceptance.md`**

Include:
1. Executive Gate Status table (`G0 = SAFE_BLOCKED (ENFORCED)`, `G1 = OFFLINE_VERIFIED`, `G2 = PENDING_DOCKER_BUILD_AND_WEIGHTS`, `G3 = PENDING_LIVE_GPU_QUALIFICATION_AND_APPROVAL`, `G4 = PENDING_LIVE_CAPTURE_AND_COPY_VERIFY`, `G5 = PENDING_SEALED_FINAL_EMPIRICAL_EVALUATION`, `scientific_acceptance = False`).
2. Complete `R01`–`R21` Remediation & Regression Traceability Table (Finding ID, Failure Mode, Fixing Task & Source File:Line, Regression Test Function, Reviewer ID, Status).
3. Three-Track Independent Review Sign-off Table (`Reviewer 1`, `Reviewer 2`, `Reviewer 3` conversation IDs, scope, and verdicts).
4. Immutable Artifact & Release Descriptor SHA-256 Ledger (`release.json`, `build_code_sha256`, 8 historical checkpoints, `manuscript/paper1_ru.{tex,pdf}`).
5. Pre-Flight Checklist for Opening `G2` $\to$ `G3` $\to$ `G4` $\to$ `G5` (exact commands from `OPERATOR_HANDOFF.md` `O01`–`O13` and failure/abort protocol).

- [ ] **Step 2: Update `docs/plans/2026-10-16-paper1-nvidia-review-remediation-plan.md` and write `t12-*` closeout reports**

Synchronize `T6` offline checkboxes (`lines 193–198`) and `T12` checkboxes (`lines 315–321`) while keeping live Docker build (`line 199`) and live GPU 1s host telemetry (`line 181`) unchecked (`[ ]`) with explicit `[REQUIRES_G2_OR_LIVE_GPU]` notes. Write `t12-implementation-report.md`, `t12-limitations.md`, and `t12-test-results.json`.

- [ ] **Step 3: Re-run `tests/test_nvidia_remediation_audit.py` to verify GREEN**

Run: `PYTHONDONTWRITEBYTECODE=1 .venv/bin/pytest -q -p no:cacheprovider tests/test_nvidia_remediation_audit.py`
Expected: `6 passed`; save output to `$SDD/green-pytest.log`.

---

### Task T12.4: Task-Scoped Diff, Replay Verification & Final Closeout Review

**Files:**
- Create: `/Users/quangtuan/Workspace/University/PhD/.worktrees/paper1-wp0-wp1/.superpowers/sdd/2026-10-27-t12-independent-release-audit/task-t12-independent-release-audit.diff`
- Create: `/Users/quangtuan/Workspace/University/PhD/.worktrees/paper1-wp0-wp1/.superpowers/sdd/2026-10-27-t12-independent-release-audit/final-sha256.json`

- [ ] **Step 1: Generate task-scoped diff and verify clean patch replay**

Generate `$SDD/task-t12-independent-release-audit.diff` against `$SDD/baseline-files/`, replay in a clean temporary directory using `git apply --check --whitespace=error`, and verify 100% byte-for-byte match.

- [ ] **Step 2: Verify all 56 `release.json` tracked files, `release.json`, `manuscript/paper1_ru.{tex,pdf}`, 8 historical checkpoints, and 67 pre-existing test files are 100% byte-identical**

Write `$SDD/final-sha256.json` asserting `all_release_tracked_files_unchanged: true`, `all_historical_checkpoints_unchanged: true`, `all_existing_tests_unchanged: true`, and `diff_replay_verified: true`.
