# Task T12 — Independent Release Audit & GPU Rental Gate Limitations (`t12-limitations.md`)

- **Date:** `2026-10-27`
- **Task:** `T12` — Independent release audit và gate thuê GPU (`G1 OFFLINE_VERIFIED`)
- **Current Gate:** **`G1 = OFFLINE_VERIFIED`** (`G0 = SAFE_BLOCKED` enforced; `G2`–`G5` `PENDING`; `scientific_acceptance = False`)

---

## 1. Pending Live Build, Weight Materialization & Hardware Gates (`G2`–`G5`)

1. **Gate `G2` (`G2 = PENDING_DOCKER_BUILD_AND_WEIGHTS`):**
   - `environment/nvidia/release.json` retains `built_image_digest = "PENDING_DOCKER_DAEMON_BUILD"` and empty `weight_file_digests = {}` for `main7b` (`Qwen/Qwen2.5-7B-Instruct` @ `a09a35458c702b33eeacc393d103063234e8bc28`) and `external3b` (`Qwen/Qwen2.5-3B-Instruct` @ `aa8e72537993ba99e69dfaafa59ed015b17504d1`).
   - While Docker build-context staging (`stage_docker_build_context`), transfer bundle packaging (`package_release_transfer_bundle`), and `vllm-0.25.0-admission.patch` application against pinned upstream vLLM 0.25.0 files are verified offline, an actual `linux/amd64` Docker daemon build and full HuggingFace `.safetensors` shard download/verification have not been executed on the local macOS workstation.
2. **Gate `G3` (`G3 = PENDING_LIVE_GPU_QUALIFICATION_AND_APPROVAL`):**
   - Live GPU hardware/driver/clock verification (`preflight`), `E0` smoke and `A/B/C` (`3,024` rows/model) overhead/duration-parity qualification (`qualify`), live capacity/deadline calibration (`estimate`), and human operator authorization of the candidate `main-manifest.json` (`freeze`) require rented NVIDIA A100 SXM 80 GB hardware.
3. **Gate `G4` (`G4 = PENDING_LIVE_CAPTURE_AND_COPY_VERIFY`):**
   - Live execution of the `132`-run (`336,000` target completions / `369,600` measurement attempts) campaign (`collect`), archive export (`export`), and clean-inbox `verify-copy` (`state="COPY_VERIFIED"`) remain pending live GPU execution.
4. **Gate `G5` (`G5 = PENDING_SEALED_FINAL_EMPIRICAL_EVALUATION`, `scientific_acceptance = False`):**
   - Offline tests validate mathematical/statistical formulas, anti-leakage guards, hierarchical bootstrap intervals, and `STRICT_VERIFIED_V3` provenance enforcement on synthetic/fixture data only.
   - All 15 empirical NVIDIA result slots in `manuscript/paper1_ru.tex` (`Таблица 2`) remain guarded by `\PendingGpuCapture{...}`, and `scientific_acceptance` remains strictly `False` until sealed empirical `FINAL` bundles from Gate `G4` are evaluated.

---

## 2. Environment & Tooling Notes

1. **Knowledge Graph (`graphify`) Update Scope:**
   - Zero production Python source files under `src/paper1/` or `analysis/main/` were modified during `T12` (only `tests/test_nvidia_remediation_audit.py`, `docs/decisions/2026-10-16-nvidia-remediation-acceptance.md`, `docs/plans/2026-10-16-paper1-nvidia-review-remediation-plan.md`, `environment/nvidia/OPERATOR_HANDOFF.md`, `environment/nvidia/release.json`, and `results/reports/nvidia-remediation-v1/t12-*` were added/updated). The worktree knowledge graph at `/Users/quangtuan/Workspace/University/PhD/.worktrees/paper1-wp0-wp1/graphify-out/graph.json` remains current with the `T11` Round 3 production AST.
