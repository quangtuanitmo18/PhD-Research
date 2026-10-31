# Task T11 Limitations & Pending Gate Boundaries

- **Date:** 2026-10-27
- **Task:** `T11` (`T11.0`–`T11.5`: Documentation, Output Package and Manuscript Synchronization — `R13`, `R21`)
- **Worktree:** `/Users/quangtuan/Workspace/University/PhD/.worktrees/paper1-wp0-wp1/research/paper1-stochastic-service-queueing`

## 1. Offline Remediation Boundary & Pending Live Gates (`G0`, `G2`–`G5`)

1. **`G0 = SAFE_BLOCKED` Remains Active:**
   - Task `T11` is strictly an offline presentation, documentation, output-package, and manuscript synchronization task. No live NVIDIA rental session, no live GPU inference, no live Docker container build, and no live Hugging Face weight downloads were executed during `T11`.
2. **Pending Gates `G2`–`G5`:**
   - **`G2 (READY_TO_RENT)`:** Requires building the production container image against `environment/nvidia/Dockerfile`, materializing and verifying the full `.safetensors` weights for `Qwen/Qwen2.5-7B-Instruct` (`a09a35458c762b33eeacc393d103063234e8bc28`) and `Qwen/Qwen2.5-3B-Instruct` (`aa8e72537993ba99e69dfaafa59ed015b17504d1`) with non-empty `weight_file_digests`, and passing `paper1ctl release-check --require-full-weights` (`release_ready=true`).
   - **`G3 (QUALIFIED_ON_GPU)`:** Requires live `paper1ctl preflight` and `paper1ctl qualify` on the target `NVIDIA A100 SXM 80 GB` (`1x NVIDIA A100 80GB SXM`) host (`1000` admission events, `0` dropped events, single clock domain, `0` lifecycle errors).
   - **`G4 (RAW_CAPTURE_COMPLETE)`:** Requires live `DEVELOPMENT` and sealed `FINAL` execution (`estimate` $\to$ `freeze` $\to$ `collect` $\to$ `verify --measurement-only` $\to$ `export` $\to$ `verify-copy`).
   - **`G5 (ANALYSIS_VALIDATED)` & `scientific_acceptance`:** `scientific_acceptance` remains `False` until sealed `FINAL` empirical artifacts from a qualified `NVIDIA A100 SXM 80 GB` campaign are evaluated through `evaluate_final` and rendered via `generate_reproducible_tables_and_figures` or `reproduce_package_from_files(..., reproduction_mode="STRICT_VERIFIED_V3")`.

## 2. Exploratory Mac/MLX Pilot vs. Sealed `FINAL` Empirical Results in `manuscript/paper1_ru.tex`

1. **Exploratory Mac/MLX Residence-Time Diagnostic Isolation (`EXPLORATORY_V10_ENGINE_RESIDENCE_ONLY`):**
   - Local Mac/MLX pilot artifacts in `results/derived/mei-v10-mlx-instrumented-v1/` (`manifest.json` SHA-256 `7e2f2df7...`, `timing-rows.jsonl` SHA-256 `aa8d2e4e...`) and `results/reports/2026-10-12-v10-engine-residence-diagnostic/` (`results.json` SHA-256 `ea31f056...`, `predictions.jsonl` SHA-256 `57847595...`) are explicitly bounded as `EXPLORATORY_V10_ENGINE_RESIDENCE_ONLY` and `MODEL_CALIBRATION_UNESTABLISHED` (`72` fixed-length requests where $N = M = 32$) and are never combined with main campaign claims.
   - All empirical `NVIDIA A100 SXM 80 GB` cells in `Таблица 2` (`Table 2`) of `manuscript/paper1_ru.tex` are guarded by `\PendingGpuCapture{...}` (`[PENDING_GPU_CAPTURE: ...]`).

## 3. Presentation-Only `E5` `ZERO_SHOT` vs. `CALIBRATED` Separation (`D2`) & Fail-Closed `STRICT_VERIFIED_V3` Provenance

1. **No Implicit Calibration Execution Inside `evaluate_final`:**
   - Per approved Decision `D2`, `T11` keeps `evaluate_final(frozen_manifest, final_run_bundles, *, expected_manifest_sha256)` signature and statistical computation untouched. Cross-scale transfer (`RQ4a` `ZERO_SHOT` vs. `RQ4b` `CALIBRATED` on `Qwen2.5-3B-Instruct`, stage `E5`) is separated at the stratum and report level, with `reproduce_package_from_files` optionally merging a separately verified `calibrated_evaluation_report_path` (`split_isolation="EXTERNAL3B_DEV_ONLY_NO_E5_FINAL"`).
   - In `STRICT_VERIFIED_V3` mode, `_require_strict_verified_v3_evidence_kind` (`analysis/main/evaluate.py:77-82, 2861-2866, 3806-3819, 4347-4380, 4485-4490, 4552-4556`) enforces an explicit allowlist `STRICT_VERIFIED_V3_EVIDENCE_KINDS = {"EMPIRICAL_GPU_VERIFIED", "QUALIFIED_EMPIRICAL_CAPTURE"}` on **both** the primary `evaluation_report_path` and `calibrated_evaluation_report_path`: `OFFLINE_SYNTHETIC`, missing, `None`, empty/whitespace, `OFFLINE_FIXTURE`, or any other unrecognized `evidence_kind` fails closed (`ManifestIntegrityError`), and any report previously downgraded to non-promotable or legacy-audit (`promotable_to_main_result is False` or `provenance_mode not in (None, "DIRECT_MANIFEST_VERIFIED", "REPRODUCED_FROM_TRUST_ANCHORED_V3_REPORT_JSON")`) is likewise rejected with `ManifestIntegrityError`.
   - When only `ZERO_SHOT` `3B` (or only `main7b`) evaluation strata are present, `_build_v3_rq_rows` emits an explicit `PENDING_CALIBRATED_3B_EVIDENCE` row (`metric=None`, `error_interval=None`, `adequacy="PENDING_CALIBRATED_3B_EVIDENCE"`) for `RQ4b`.

## 4. Degenerate & Boundary Intervals Under Clustered Runs (`D6-A2`)

1. **Cluster-Safe Degenerate Interval Handling (`DEGENERATE_UNCERTAINTY`):**
   - As locked in `T10` Round 5 (`analysis/main/uncertainty.py`, untouched in `T11`) and documented in `manuscript/paper1_ru.tex`, any zero-width bootstrap interval inside the tolerance band $[-\tau, +\tau]$ (including boundary probabilities `0.0` or `1.0` across clustered runs) remains `INCONCLUSIVE` (`reason="DEGENERATE_UNCERTAINTY"`) without applying a naive independent-Bernoulli binomial bound.
   - `_fmt_num_or_status`, `_fmt_interval_or_status`, `generate_reproducible_tables_and_figures`, and `reproduce_package_from_files` render `None` metrics and intervals as explicit status tokens rather than `0.0000`.

## 5. Review-Round Snapshot Provenance (`R1` Missing Snapshot vs. Persisted `R2 -> R3` Fix-Diff)

1. **`R1` Snapshot Was Not Persisted Before `R2` Edits (No Fake Snapshot Fabricated):**
   - During the `Round 1 -> Round 2` remediation pass, an intermediate `reviewed-r1-files/` backup was not saved to `.superpowers/sdd/2026-10-27-t11-documentation-output-manuscript-sync/` before `Round 2` edits were applied in place, and no real `R1` copy remains on disk (`git stash list` is empty). Per audit rules, **no synthetic or reconstructed `R1` snapshot was fabricated**.
2. **Real `R2` Snapshot and `R2 -> R3` Fix-Diff Persisted:**
   - Before making any `Round 3` edits, the exact reviewed `Round 2` state across all 9 in-scope files and all 6 `results/reports/nvidia-remediation-v1/t11-*` report files was snapshotted verbatim to `.superpowers/sdd/2026-10-27-t11-documentation-output-manuscript-sync/reviewed-r2-files/`, `.superpowers/sdd/2026-10-27-t11-documentation-output-manuscript-sync/reviewed-r2-sha256.json`, and `.superpowers/sdd/2026-10-27-t11-documentation-output-manuscript-sync/final-r2-sha256.json`.
   - Consequently, offline closeout verification covers two real, verifiable patch replay paths:
     - **Cumulative `Baseline -> R3` diff:** `task-t11-documentation-output-manuscript-sync.diff` replayed cleanly against `baseline-files/`.
     - **Delta `R2 -> R3` fix-diff:** `task-t11-r2-to-r3.diff` (and `task-t11-r2-to-r3-in-scope.diff`) replayed cleanly against `reviewed-r2-files/`.
