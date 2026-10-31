# T11 Documentation, Output Package and Manuscript Synchronization — Implementation Plan

> **For agentic workers:** Use `superpowers:subagent-driven-development` or
> `superpowers:executing-plans` when available. Execute T11.0–T11.5 sequentially,
> using RED → minimal change → GREEN. A separate reviewer checks provenance,
> stage/model isolation, unsupported-metric rendering, documentation/checklists,
> and manuscript consistency. No stage/commit/push.

**Goal:** Synchronize `analysis/main/evaluate.py` (table/figure/package rendering),
`README.md`, `docs/plans/2026-10-13-paper1-nvidia-rental-implementation-plan.md`,
`environment/nvidia/OPERATOR_HANDOFF.md`, and `manuscript/paper1_ru.tex` (`+ .pdf`)
with the remediated offline capabilities of Tasks `T0`–`T10` (`R13`, `R21`), so that:
1. No unverified, legacy, incomplete, or hash-mismatched evaluation report can be
   rendered as a verified main scientific result package; strict reproduction requires
   an independent external trust anchor (`expected_report_sha256` or verified external
   anchor receipt), and synthetic v3 reports always retain an explicit synthetic banner.
2. Unsupported, missing, or uncaptured metrics render as properly escaped status/null
   tokens (`UNSUPPORTED_*`, `NOT_APPLICABLE_*`, `MISSING_STAGE_*`, `PENDING_GPU_CAPTURE`)
   and never silently fall back to `0`, `0.000000`, or pooled numbers from other stages.
3. Every `v3` `rq_rows` entry and rendered table/figure strictly isolates a single
   stratum `(model_id, stage, arrival_mode, generation_mode, rho_target, transfer_mode)`
   and pairs each primary metric with its own matching T10 error estimand and interval
   (`metric_name`, `metric_unit`, `error_estimand`, `error_unit`, `error_interval`,
   `stratum_id`, `n_clusters`, `flags`) — never pooling `E1`/`E2`/`E3` rows into `E4`
   or `E5` slots, never averaging CI bounds across strata, and purely separating `E5`
   `ZERO_SHOT` from `CALIBRATED` at the verified report/rendering layer.
4. Historical/exploratory Mac `V10` (`results/derived/mei-v10-mlx-instrumented-v1/` and
   `results/reports/2026-10-12-v10-engine-residence-diagnostic/`, 72 measured requests)
   remains strictly separated from the unexecuted NVIDIA A100 campaign
   (`PENDING_GPU_CAPTURE`, `G0 SAFE_BLOCKED`, `G2`–`G5` pending).
5. `manuscript/paper1_ru.tex` matches the exact T8/T9/T10 mathematical and statistical
   contracts (including mode-averaged clipped residual RMS $\sigma$ and the log-scale
   reference link $m = \exp(\tilde{\eta})$), locked SHA-256 digests (`8c19724fdb20...`),
   and НТВ ИТМО editorial conventions on all modified sections/tables, compiles cleanly
   in an isolated build directory, and is visually verified via rendered per-page PNG images.

**Architecture:** Preserve all accepted T0–T10 runtime, evidence, release, and
statistical evaluation code. Restrict code changes in `analysis/main/evaluate.py`
strictly to `v3` per-stratum `rq_rows` scoping, `generate_reproducible_tables_and_figures`,
`reproduce_package_from_files`, and T11 descriptive residual diagnostics rendering
while keeping `v1`/`v2` evaluation and `tests/analysis/fixtures/t9_v2_report_golden.json`
100% byte-identical.

**Tech stack:** Python 3.12 stdlib + existing `.venv` (`pytest`, `ruff`),
`/Library/TeX/texbin/xelatex` for `manuscript/paper1_ru.tex` → `manuscript/paper1_ru.pdf`.
No new dependencies.

**Spec:**
- [Master remediation plan, T11](2026-10-16-paper1-nvidia-review-remediation-plan.md) (`R13`, `R21`, lines 296–308)
- [Research design §§11–17](../specs/2026-09-16-paper1-research-design.md)
- [P1-A01 information & queueing amendment](../decisions/2026-09-20-p1-a01-information-queueing-amendment.md)
- [NVIDIA rental runbook](../specs/2026-10-13-paper1-nvidia-rental-runbook.md)
- [T7 operator workflow plan](2026-10-25-t7-operator-workflow-implementation-plan.md)
- [T8 model freeze & CRPS plan](2026-10-26-t8-model-freeze-crps-implementation-plan.md)
- [T9 queue moments & baselines plan](2026-10-26-t9-queue-moments-baselines-implementation-plan.md)
- [T10 hierarchical uncertainty & adequacy plan](2026-10-26-t10-hierarchical-uncertainty-adequacy-implementation-plan.md)
- [НТВ ИТМО manuscript formatting rules](../../../../.agents/rules/ntv-itmo-paper-writing.md)

**Status:** `APPROVED_FOR_EXECUTION` (Rev 2), 2026-10-27. Decisions `D1`–`D8` in §8
are **APPROVED** (2026-10-27) and `T10` Round 5 is externally accepted
(`results/reports/nvidia-remediation-v1/t10-final-closeout-2026-10-27.md`).

**Prerequisites (hard):**

1. **T10 external acceptance:** Task `T10` Round 5 (delta diff `task-t10-r4-to-r5.diff`
   and cumulative diff `task-t10-hierarchical-uncertainty.diff`) is externally
   accepted (`results/reports/nvidia-remediation-v1/t10-final-closeout-2026-10-27.md`).
2. **Decisions D1–D8 (§8):** **APPROVED** (`2026-10-27`).

---

## 1. Location, authority and boundaries

```text
/Users/quangtuan/Workspace/University/PhD/.worktrees/paper1-wp0-wp1/research/paper1-stochastic-service-queueing
```

- **Read-only modules (must remain 100% byte-identical at handoff):**
  - `analysis/main/uncertainty.py`
  - `analysis/main/probability_scores.py`
  - `analysis/main/length_model.py`
  - `analysis/main/queue_models.py`
  - `analysis/main/service_model.py`
  - `src/paper1/vllm_admission.py`
  - `src/paper1/nvidia_runtime.py`
  - `src/paper1/nvidia_campaign.py`
  - `src/paper1/nvidia_commands.py`
  - `src/paper1/nvidia_qualification.py`
  - `src/paper1/nvidia_calibration.py`
  - `src/paper1/nvidia_workload.py`
  - `src/paper1/nvidia_contract.py`
  - `src/paper1/nvidia_evidence.py`
  - `src/paper1/nvidia_release.py`
  - `environment/nvidia/prepare-operator-inputs.py`
  - `environment/nvidia/session.env`
  - `tests/analysis/t8_fixtures.py`
  - `tests/analysis/t9_fixtures.py`
  - `tests/analysis/t10_fixtures.py`
  - `tests/analysis/fixtures/t9_v2_report_golden.json`
  - `tests/analysis/test_uncertainty.py`
  - `tests/analysis/test_service_models.py`
  - `tests/analysis/test_queue_models.py`
  - `tests/analysis/test_probability_scores.py`
  - `tests/analysis/test_length_model.py`
  - `tests/operator_workflow_fixtures.py`
  - `tests/test_nvidia_operator_workflow.py`
  - `environment/nvidia/release-assets-v1/**` (including the archived snapshot `environment/nvidia/release-assets-v1/source/analysis/main/evaluate.py` bound to checkpoint `ae468d4dee39dae357166091bbae0f31d7f909d031c5148b896866ab7c640d1b` — **never** edit files inside `release-assets-v1/`).
  - All 8 protected historical checkpoints in `docs/decisions/2026-10-16-nvidia-remediation-baseline.md`.
- **Files in scope for T11:**
  1. `analysis/main/evaluate.py` (**render/package and `v3` `rq_rows` / T11 descriptive residual diagnostics section only**; `v1`/`v2` evaluation, model/queue scoring, and T10 uncertainty/adequacy computation must remain untouched).
  2. `tests/analysis/test_evaluation.py` (new T11 tests; all existing T8/T9/T10 tests preserved).
  3. `README.md`
  4. `docs/plans/2026-10-13-paper1-nvidia-rental-implementation-plan.md`
  5. `environment/nvidia/OPERATOR_HANDOFF.md` (preserve all 13 `<!-- t7-step: O01..O13 -->` blocks intact).
  6. `manuscript/paper1_ru.tex` and compiled `manuscript/paper1_ru.pdf`
  7. `environment/nvidia/release.json` (regenerated via `build_release_descriptor_payload` to bind updated `evaluate.py` and `OPERATOR_HANDOFF.md`).
  8. `docs/plans/2026-10-16-paper1-nvidia-review-remediation-plan.md` (status line and T10/T11 references; do not tick T11 checkboxes before demonstrated verification and review).
  9. `results/reports/nvidia-remediation-v1/t11-*` (`t11-baseline.md`, `t11-implementation-report.md`, `t11-manuscript-and-package-validation.md`, `t11-independent-review.md`, `t11-test-results.json`, `t11-limitations.md`).
- **Operational guardrails:**
  - Keep `G0 SAFE_BLOCKED`, `G2` pending (`PENDING_DOCKER_DAEMON_BUILD`, `PENDING_MODEL_WEIGHTS_VERIFICATION`), `G3`–`G5` pending (`PENDING_GPU_CAPTURE`), and `validation_scope["scientific_acceptance"] = False`.
  - Never claim that offline tests, synthetic fixtures, or a successful LaTeX PDF compile establish hardware qualification or scientific readiness.
  - Maximum 3 review/fix rounds; Rounds 2–3 inspect only the fix delta.

---

## 2. Current defects, ownership and interfaces

Inspected behavior on the post-T10 (Round 5) tree:

| ID | Defect | Location | Consequence |
| --- | --- | --- | --- |
| `T11-D1` | **Stage/model pooling in `rq_rows` (`R21`):** `evaluate_final` builds `RQ1`–`RQ4` from pooled `mean_s`, `p99_t`, `p95_t`, `deadline_prob_lower` across all `final_bundles`. Even when a dataset has only `main7b` `E3` runs and zero `E4` or `E5` runs, `RQ3` ("Bursty arrivals (E4)") and `RQ4` ("External 3B model transfer (E5)") are populated with pooled `E3` numbers! Moreover, `RQ4` conflates `E5` zero-shot transfer with calibrated `3B` transfer in a single row. | `analysis/main/evaluate.py:2629-2662` | Violates Master Plan T11: *"Mỗi bảng/figure chỉ dùng đúng model/regime/stage và disclosure; không pool tất cả final rows rồi gắn nhãn E4 hoặc E5. External3B zero-shot tách khỏi calibrated transfer."* |
| `T11-D2` | **Silent `0.0` fallback / crash on `None` & unescaped labels in table & SVG renderers (`R21`):** `generate_reproducible_tables_and_figures` formats `float(svc_ev.get('online_predicted_mean_s', 0.0)):.6f`, `float(q2_d.get('mean_wait_s', 0.0)):.6f`, and `f"{r['metric']:.6f}"`, and writes status/label strings without full LaTeX/Markdown/SVG escaping. If a metric is `None`, it either raises `TypeError` or prints `0.000000`. | `analysis/main/evaluate.py:2935-2993` | Violates Master Plan T11: *"Metric unsupported phải xuất text/null/status, không số 0 hay số thay thế."* |
| `T11-D3` | **Weak provenance, missing external trust anchor, and in-place overwrite in `generate_reproducible_tables_and_figures` / `reproduce_package_from_files` (`R21`):** `reproduce_package_from_files` has no required external report hash or anchor receipt in strict mode, does not verify full-payload digests, conflates source report hashes with rendered provenance-stamped hashes, and writes directly into `output_dir` without atomic staging or no-overwrite checks. | `analysis/main/evaluate.py:2836-3134` | Violates Master Plan T11: *"RED: package dùng report cũ/incomplete hoặc không đúng hash không được tạo bảng được gắn main scientific result."* |
| `T11-D4` | **Deferred T10-D9 diagnostic axes not rendered:** T10 `D9` implemented the blocking residual-pattern rule on $\rho$ (queue models) and $C_{\text{adm}}$ (service) and deferred descriptive residual diagnostics along $L_{\text{in}}$, $N$, `task_class`, and `arrival_order_window` (time) to T11. | `analysis/main/evaluate.py:2836-3074` | Missing `v3` diagnostic table `tables/residual_diagnostics.json` and `tables/residual_diagnostics.md`. |
| `T11-D5` | **Stale `README.md` status (`R21`):** `README.md:25-27` stops at `Update 2026-10-23: T5 ACCEPTED_OFFLINE; next is T6` and `Manuscript: not yet started`, omitting `T6`–`T11` offline remediation and the explicit provenance boundary between Mac `V10` (`results/derived/mei-v10-mlx-instrumented-v1/` and `results/reports/2026-10-12-v10-engine-residence-diagnostic/`) and NVIDIA (`PENDING_GPU_CAPTURE`). | `README.md:24-28` | Outdated project entry point. |
| `T11-D6` | **Unscoped `[x]` checkboxes in legacy 2026-10-13 plan (`R21`):** `docs/plans/2026-10-13-paper1-nvidia-rental-implementation-plan.md` retains pre-remediation `[x]` checkboxes on Tasks 3–6 and Tasks 8–10 without marking items whose pre-remediation evidence was invalidated on 2026-10-16 (`R01`–`R21`) or linking the `T0`–`T11` remediation reviews and pending live gates (`G2`–`G5`). | `docs/plans/2026-10-13-paper1-nvidia-rental-implementation-plan.md:82-303` | Violates Master Plan T11: *"Đánh dấu các completed checkbox cũ không còn đủ evidence, thêm link review/fix tests."* |
| `T11-D7` | **Stale config SHA-256 in `manuscript/paper1_ru.tex` (`R13`, `R21`):** Lines 28 and 123 of `manuscript/paper1_ru.tex` cite `c14cff61c8193d80e76bf797cdb962edf6e8ebe4b07c81ed970f862b10645097` (`c14cff61c819`) for `configs/nvidia-campaign-v1.toml` instead of the locked digest `8c19724fdb20e79bb1918b65eb383486ce46af3ff303bba6bea2075577c62a21`. | `manuscript/paper1_ru.tex:28, 123` | Manuscript contradicts `configs/nvidia-campaign-v1.toml`, `session.env`, and `OPERATOR_HANDOFF.md`. |
| `T11-D8` | **Pre-T8/T9/T10 math, status & overclaiming conclusion in `manuscript/paper1_ru.tex` (`R14`–`R21`):** (a) §4 calls $\mu_\theta$ the conditional mean link instead of the log-scale linear predictor $\eta$ with mode-averaged clipped residual RMS $\sigma$ and reference link $m = \exp(\tilde{\eta})$ / moments $\mathbb{E}[S], \mathbb{E}[S^2]$; (b) §5 uses `\texttt{NoStationaryMean}` instead of `\texttt{NO\_STATIONARY\_MEAN}` and omits isolated $S_0$ eligibility ($\ge 200$ `SEQUENTIAL` rows/mode, $C_{\text{adm}}=1, Q_{\text{adm}}=0$, `_q` stripped); (c) Table 2 merges `E5` zero-shot and calibrated 3B into one `RQ4` row; (d) §9 omits two-stage hierarchical bootstrap ($B=2\,000$, 100-request blocks, $b \in \{50,200\}$ sensitivity, `FEW_CLUSTERS_COVERAGE_NOT_GUARANTEED`, `D6-A2` degenerate zero-width rule, `D9` per-model residual rule, `D10` paired cluster Model B gate); (e) Conclusion claims readiness for Task 7 without recording `G0 SAFE_BLOCKED` and pending `G2`–`G5`. | `manuscript/paper1_ru.tex:78-190` | Manuscript does not match the verified `analysis/main/*` implementation or current gate status. |
| `T11-D9` | **НТВ ИТМО formatting discrepancies in `manuscript/paper1_ru.tex`:** Sections are numbered (`\section{...}`) instead of unnumbered (`\section*{...}`); front matter lacks `УДК 004.942` and the 4 bold inline headings in `Аннотация` (`\textbf{Введение.}`, `\textbf{Метод.}`, `\textbf{Основные результаты.}`, `\textbf{Обсуждение.}`); Russian prose/tables use `.` instead of `,` for decimals (`0.40`, `0.75`, `0.92`, `0.05`) and bare symbols (`<`, `\le`, `\ge`, `=`) in sentences; table captions are monolingual (`Таблица 1`) without English `Table 1`. | `manuscript/paper1_ru.tex:1-190` | Violates `.agents/rules/ntv-itmo-paper-writing.md` and Master Plan T11 line 304. |

---

## 3. Per-Stratum Scoped `rq_rows`, Null-Safe Escaped Rendering & Atomic Package Provenance (`T11.1`)

### 3.1 Exact `v1`/`v2` Byte-Preservation Boundary vs `v3` Presentation Layer
- **Strict `v1`/`v2` byte-identical preservation:**
  - When `report.schema_version in ("paper1-final-evaluation-report-v1", "paper1-final-evaluation-report-v2")` (i.e. T8/T9 manifests without a frozen `uncertainty_policy`), `evaluate_final`, `generate_reproducible_tables_and_figures`, and `reproduce_package_from_files` MUST keep the **exact** pre-T11 `rq_rows` tuple and write the **exact** pre-T11 bytes for `reports/nvidia-v1/evaluation_report.json`, `reports/nvidia-v1/SHA256SUMS`, `tables/rq1_to_rq4_summary.json`, `tables/rq1_to_rq4_summary.md`, `tables/rq1_to_rq4_summary.tex`, `tables/queue_strata.json`, `tables/queue_strata.md`, and `figures/response_time_summary.svg`.
  - No new banners, columns, or fields may be injected into `v1`/`v2` output files so `test_t10_t9_manifest_produces_byte_identical_v2_report` (`tests/analysis/fixtures/t9_v2_report_golden.json`) and `test_escalation_gate_and_reproducible_tables_generation` (`reproduced["rq_table_tex"].read_bytes() == outputs["rq_table_tex"].read_bytes()`) remain **100% byte-identical**.
  - All new `rq_rows` fields, banners, `reports/nvidia-remediation-v2/`, and `tables/residual_diagnostics.{json,md}` apply **exclusively** when `report.schema_version == "paper1-final-evaluation-report-v3"`.

### 3.2 Pure Presentation Separation of `E5` `ZERO_SHOT` vs `CALIBRATED` & Stratum Metadata Hygiene
- **Keep T11 strictly at the presentation/provenance layer (no multi-manifest scoring engine in `evaluate_final`):**
  - Do **not** add `calibrated_transfer_manifest` to `evaluate_final` or swap `service_model`, `length_model`, `s0_model`, or `queue_policy` inside `evaluate_final`. `evaluate_final` remains a single-manifest evaluator.
  - In `evaluate_final` (`v3`):
    - Record explicit bundle metadata `"model_id_explicit": ("model_id" in bundle and bundle["model_id"] is not None)` and `"transfer_mode_explicit": ("transfer_mode" in bundle and bundle["transfer_mode"] is not None)` on each stratum.
    - Validate `transfer_mode` when provided on a bundle:
      - For stages `E1`, `E2`, `E3`, `E4`: `transfer_mode` must be omitted, `None`, or `"NOT_APPLICABLE"` (raising `ValueError` if a non-`E5` bundle specifies `"ZERO_SHOT"` or `"CALIBRATED"`).
      - For stage `E5`: `transfer_mode` (when present) must be in `{"ZERO_SHOT", "CALIBRATED"}` (defaulting to `"ZERO_SHOT"` only when `transfer_mode` is omitted in non-strict synthetic callers, while marking `transfer_mode_explicit = False`).
      - All runs within the same stratum must agree on `(model_id, transfer_mode)`.
      - **Construct-validity guard against mislabeling zero-shot as calibrated:** If an `E5` bundle specifies `transfer_mode == "CALIBRATED"`, `evaluate_final` checks whether `frozen_manifest.freeze_context.selection_provenance` explicitly certifies calibrated 3B development-split provenance (`model_id == "external3b"` and `split_isolation == "EXTERNAL3B_DEV_ONLY_NO_E5_FINAL"`). If not (e.g., `frozen_manifest` is a `main7b` manifest or lacks `EXTERNAL3B_DEV_ONLY_NO_E5_FINAL`), `evaluate_final` raises `ManifestIntegrityError` rather than scoring a `"CALIBRATED"` 3B bundle under the `main7b` manifest.
    - Include `transfer_mode` in `s_key` for `E5` strata when `transfer_mode == "CALIBRATED"` (`stratum_id = f"{model_id}:{stage}:{arrival_mode}:{generation_mode}:{rho_str}:CALIBRATED"`) so `ZERO_SHOT` and `CALIBRATED` strata never collide.
  - **Strict metadata enforcement in `STRICT_VERIFIED_V3` reproduction:**
    - When `reproduce_package_from_files` runs in `reproduction_mode="STRICT_VERIFIED_V3"`, every stratum in `report.strata` must have `model_id_explicit is True` and (for `stage == "E5"`) `transfer_mode_explicit is True` with `model_id == "external3b"` and `transfer_mode in ("ZERO_SHOT", "CALIBRATED")`, and (for `stage in ("E1", "E2", "E3", "E4")`) `model_id == "main7b"` and `transfer_mode == "NOT_APPLICABLE"`. Any missing/defaulted `model_id` or `transfer_mode` in `STRICT_VERIFIED_V3` raises `ManifestIntegrityError`.

### 3.3 Per-Stratum, Single-Estimand `v3` `rq_rows` (No Cross-Quantity Pairing, No Cross-Stratum CI Aggregation)
- When `is_t10_uncertainty_frozen` is `True` (`schema_version == "paper1-final-evaluation-report-v3"`), `rq_rows` must **never** pool numbers across stages/models, **never** pair a point metric with an interval from a different quantity, and **never** average or combine CI bounds or `n_clusters` across multiple strata.
- Instead, each row in `v3` `rq_rows` represents **one specific `(rq_id, stratum_id, metric_name)`** (or one missing/pending row for that `rq_id` when zero matching strata exist in the report), with the exact schema:
  ```python
  {
      "rq_id": str,                   # "RQ1" | "RQ2" | "RQ3" | "RQ4a" | "RQ4b"
      "topic": str,
      "target_model_id": str,         # "main7b" | "external3b"
      "target_stage": str,            # "E1" | "E2" | "E3" | "E4" | "E5" | "E1|E2|E3"
      "transfer_mode": str,           # "NOT_APPLICABLE" | "ZERO_SHOT" | "CALIBRATED"
      "stratum_id": str | None,       # exact key in report.strata, or None when absent
      "winning_family": str,
      "metric_name": str,             # exact T10 metric key in uncertainty[model]["metrics"]
      "metric_unit": str,             # "s" | "probability"
      "metric": float | None,         # observed cell estimand for this stratum & metric, or None
      "aux_metrics": dict[str, float | None],
      "error_estimand": str,          # exact T10 error estimand name for error_interval
      "error_unit": str,              # "relative_error" | "probability_diff"
      "error_interval": list[float] | None,  # [lower, upper] for this single stratum, or None
      "n_clusters": int,              # k for this single stratum (0 if absent)
      "n_usable": int,                # usable bootstrap replicates B_u for this stratum (0 if absent)
      "flags": list[str],             # union of metric reasons, interval flags & model residual flags for this stratum
      "metric_status": str,           # "COMPUTED" | "MISSING_STAGE_*" | "PENDING_*" | "UNSUPPORTED_*"
      "adequacy": str,                # exact stratum T10 adequacy label or missing/pending status
      **common_scope,
  }
  ```
- **Exact per-RQ mapping (one row per matching stratum in canonical `stratum_id` order):**
  1. **`RQ1` (`target_model_id = "main7b"`, stages in `{"E1", "E2", "E3"}`, `transfer_mode = "NOT_APPLICABLE"` — Conditional service-time law & online vs oracle scoring):**
     - Emits one row per present `main7b` stratum with `stage in {"E1", "E2", "E3"}`.
     - `metric_name = "service_mean"`, `metric_unit = "s"`, `metric = service_evaluation["observed_mean_s"]`.
     - `aux_metrics = {"online_predicted_mean_s": service_evaluation["online_predicted_mean_s"], "mean_online_crps_s": service_evaluation["mean_online_crps_s"], "mean_oracle_crps_s": service_evaluation["mean_oracle_crps_s"], "equal_run_mean_coverage_80": service_evaluation.get("equal_run_mean_coverage_80"), "equal_run_mean_coverage_90": service_evaluation.get("equal_run_mean_coverage_90")}`.
     - `error_estimand = "relative_error_service_mean"`, `error_unit = "relative_error"`, `error_interval`, `n_clusters`, `n_usable`, and `flags` taken directly from `st["uncertainty"]["service"]["metrics"]["service_mean"]` (plus `st["uncertainty"]["residual_pattern"]["by_model"]["service"]`), and `adequacy = st["adequacy"]["service"]`.
     - If no `main7b` `E1`/`E2`/`E3` stratum is present: emits one row with `stratum_id = None`, `metric = None`, `error_interval = None`, `n_clusters = 0`, `n_usable = 0`, `flags = ["MISSING_STAGE_E1_E2_E3"]`, `metric_status = "MISSING_STAGE_E1_E2_E3"`, `adequacy = "MISSING_STAGE_DATA"`.
  2. **`RQ2` (`target_model_id = "main7b"`, `target_stage = "E3"`, `arrival_mode == "POISSON_RHO"`, `is_tail_cell is True`, `transfer_mode = "NOT_APPLICABLE"` — Stationary-arrival tail response time $p_{99}(T)$ in declared tail cells $\rho \in \{0.75, 0.92\}$):**
     - Emits one row per present `main7b` `E3` tail stratum (`st["uncertainty"]["is_tail_cell"] is True`).
     - `metric_name = "p99_total_s"`, `metric_unit = "s"`, `metric = st["queue_ladder"]["Q2"]["equal_run_mean_p99_total_s"]`, `aux_metrics = {"q1_serial_p99_total_s": st["queue_ladder"]["Q1-serial"].get("equal_run_mean_p99_total_s"), "equal_run_mean_wait_s": st["queue_ladder"]["Q2"].get("mean_wait_s")}`.
     - `error_estimand = "relative_error_p99_total_s"`, `error_unit = "relative_error"`, `error_interval`, `n_clusters`, `n_usable`, and `flags` taken directly from `st["uncertainty"]["Q1-serial"]["metrics"]["p99_total_s"]` (plus `Q1-serial` residual flags), and `adequacy = st["adequacy"]["Q1-serial"]`.
     - If no `E3` tail stratum is present: emits one row with `stratum_id = None`, `metric = None`, `error_interval = None`, `n_clusters = 0`, `n_usable = 0`, `flags = ["MISSING_TAIL_CELL_E3"]`, `metric_status = "MISSING_TAIL_CELL_E3"`, `adequacy = "MISSING_STAGE_DATA"`.
  3. **`RQ3` (`target_model_id = "main7b"`, `target_stage = "E4"`, `arrival_mode == "PERIODIC_POISSON"`, `transfer_mode = "NOT_APPLICABLE"` — Bursty arrivals finite-window empty-start response time $p_{95}(T)$):**
     - Emits one row per present `main7b` `E4` stratum.
     - `metric_name = "p95_total_s"`, `metric_unit = "s"`, `metric = st["queue_ladder"]["Q2"]["equal_run_mean_p95_total_s"]`, `aux_metrics = {"q1_serial_p95_total_s": st["queue_ladder"]["Q1-serial"].get("equal_run_mean_p95_total_s"), "equal_run_mean_p99_total_s": st["queue_ladder"]["Q2"].get("equal_run_mean_p99_total_s")}`.
     - `error_estimand = "relative_error_p95_total_s"`, `error_unit = "relative_error"`, `error_interval`, `n_clusters`, `n_usable`, and `flags` taken directly from `st["uncertainty"]["Q1-serial"]["metrics"]["p95_total_s"]`, and `adequacy = st["adequacy"]["Q1-serial"]`.
     - If no `E4` stratum is present: emits one row with `stratum_id = None`, `metric = None`, `error_interval = None`, `n_clusters = 0`, `n_usable = 0`, `flags = ["MISSING_STAGE_E4"]`, `metric_status = "MISSING_STAGE_E4"`, `adequacy = "MISSING_STAGE_DATA"`.
  4. **`RQ4a` (`target_model_id = "external3b"`, `target_stage = "E5"`, `transfer_mode = "ZERO_SHOT"` — External 3B zero-shot transfer before calibration):**
     - Emits one row per present `external3b` `E5` stratum with `transfer_mode == "ZERO_SHOT"`.
     - Let `dk0 = f"{effective_deadlines[0]:.6f}"`. Then `metric_name = f"deadline_{dk0}"`, `metric_unit = "probability"`, `metric = st["queue_ladder"]["Q2"]["equal_run_mean_deadline_satisfaction"][dk0]`, `aux_metrics = {"q1_serial_deadline_satisfaction": st["queue_ladder"]["Q1-serial"].get("equal_run_mean_deadline_satisfaction", {}).get(dk0)}`.
     - `error_estimand = f"absolute_error_deadline_{dk0}"`, `error_unit = "probability_diff"`, `error_interval`, `n_clusters`, `n_usable`, and `flags` taken directly from `st["uncertainty"]["Q1-serial"]["metrics"][f"deadline_{dk0}"]`, and `adequacy = st["adequacy"]["Q1-serial"]`.
     - If no `E5` `ZERO_SHOT` stratum is present: emits one row with `stratum_id = None`, `metric = None`, `error_interval = None`, `n_clusters = 0`, `n_usable = 0`, `flags = ["MISSING_STAGE_E5_ZERO_SHOT"]`, `metric_status = "MISSING_STAGE_E5_ZERO_SHOT"`, `adequacy = "MISSING_STAGE_DATA"`.
  5. **`RQ4b` (`target_model_id = "external3b"`, `target_stage = "E5"`, `transfer_mode = "CALIBRATED"` — External 3B calibrated transfer from separate 3B development split):**
     - Emits one row per present verified `external3b` `E5` stratum with `transfer_mode == "CALIBRATED"` (or from a separately verified calibrated 3B `EvaluationReport` passed to `generate_reproducible_tables_and_figures` / `reproduce_package_from_files`).
     - Uses the same `metric_name = f"deadline_{dk0}"`, `metric_unit = "probability"`, `error_estimand = f"absolute_error_deadline_{dk0}"`, `error_unit = "probability_diff"`, and single-stratum `error_interval` as `RQ4a`.
     - If no verified `E5` `CALIBRATED` stratum/report is present: emits one row with `stratum_id = None`, `metric = None`, `error_interval = None`, `n_clusters = 0`, `n_usable = 0`, `flags = ["PENDING_CALIBRATED_3B_EVIDENCE"]`, `metric_status = "PENDING_CALIBRATED_3B_EVIDENCE"`, `adequacy = "PENDING_CALIBRATED_3B_EVIDENCE"`.

### 3.4 Null/Unsupported-Safe Formatting & Deterministic Escaping in LaTeX, Markdown & SVG (`T11-D2`)
- Introduce pure formatting and escaping helpers in `analysis/main/evaluate.py`:
  - `_fmt_num_or_status(value: float | int | None, status: str = "UNSUPPORTED", fmt: str = ".6f") -> str`:
    - Rejects `bool` and non-finite floats (`NaN`, `Inf`).
    - When `value is None`, returns `status` (never `"0.000000"`).
  - `_fmt_interval_or_status(interval: Sequence[float] | None, status: str = "NO_INTERVAL", fmt: str = ".4f") -> str`:
    - Returns `f"[{float(interval[0]):{fmt}}, {float(interval[1]):{fmt}}]"` when `interval` is a 2-element finite sequence and `status` when `interval is None`.
  - `_escape_latex_text(text: str) -> str`: escapes `\`, `_`, `%`, `&`, `#`, `$`, `{`, `}`, `~`, `^`.
  - `_escape_markdown_cell(text: str) -> str`: escapes `|`, newlines, and backticks inside Markdown table cells.
  - `_escape_svg_xml(text: str) -> str`: escapes `&`, `<`, `>`, `"`, `'` via `html.escape(text, quote=True)`.
- For `v3` reports (`report.schema_version == EVALUATION_REPORT_SCHEMA_V3`):
  - `queue_strata.md`, `rq1_to_rq4_summary.md`, `rq1_to_rq4_summary.tex`, `adequacy_cells.md`, and `response_time_summary.svg` use `_fmt_num_or_status`, `_fmt_interval_or_status`, and the format-specific escaping helpers on all status strings, stratum IDs, model names, and flags.
  - `rq1_to_rq4_summary.md` and `rq1_to_rq4_summary.tex` in `v3` include explicit columns for `RQ`, `Stratum ID`, `Model / Stage / Transfer`, `Metric (Unit)`, `Value`, `Error Estimand (Unit)`, `95% Error Interval`, `Clusters / Usable B / Flags`, `Adequacy`, and `Manifest Digest`.
  - `response_time_summary.svg` in `v3` renders per-stratum summary lines (or explicit `MISSING_STAGE_*` / `PENDING_GPU_CAPTURE` status tokens) and a provenance banner (`provenance_mode` + `scientific_acceptance=False`).

### 3.5 Deferred T10-D9 Descriptive Residual Diagnostics Table (`T11-D4`)
- For `v3` reports (`schema_version == "paper1-final-evaluation-report-v3"`), compute descriptive, non-blocking (`"diagnostic_only": True`) residual summaries per stratum along the four diagnostic axes deferred from T10 `D9`:
  1. `input_tokens` ($L_{\text{in}}$): grouped by exact integer `int(rec["input_tokens"])` in ascending numeric order.
  2. `output_tokens` ($N$): grouped into four fixed predeclared bins `("[1, 32]", "[33, 128]", "[129, 512]", ">512")` based on completed `int(rec["output_tokens"])` (with `0` placed in `"[0, 32]"` if ever present).
  3. `task_class` ($c_{\text{task}}$): grouped by normalized `normalize_task_class(str(rec.get("task_class", "SYNTHETIC_RETRIEVAL")))` in lexicographical order.
  4. `arrival_order_window`: grouped by contiguous 100-request arrival-order block index `window_idx = pos // 100` within each run (`f"window_{window_idx:03d}"` in ascending order of `window_idx`).
- For each group on each axis within a stratum, report `group_label`, `n_completed_requests`, `n_runs_present`, `observed_mean_service_s`, `online_predicted_mean_service_s`, and `mean_relative_service_residual` (`(pred_mean - obs_mean) / obs_mean` when `obs_mean > 1e-15`, else `None`).
- Emit `tables/residual_diagnostics.json` and `tables/residual_diagnostics.md` from `generate_reproducible_tables_and_figures` for `v3` reports, and include `"residual_diagnostics_json"` and `"residual_diagnostics_md"` in the returned `dict[str, Path]`.

### 3.6 Atomic Package Publishing, Unified Serializer & Three-Mode Trust-Anchored Reproduction (`T11-D3`)
- **Unified Canonical Report Serializer (`_canonical_report_json_bytes`):**
  - Define a single serializer `_canonical_report_json_bytes(payload: Mapping[str, Any]) -> bytes` that validates strict JSON types (rejecting `bool` in numeric fields and `NaN`/`Inf` via `allow_nan=False`) and serializes with `json.dumps(payload, indent=2, sort_keys=True, allow_nan=False) + "\n"`.
  - In `evaluate_final` (for `v3` reports) and `generate_reproducible_tables_and_figures` (for `v3` reports): compute `"report_content_sha256"` using `hashlib.sha256(_canonical_report_json_bytes(core_payload)).hexdigest()` where `core_payload` contains all canonical fields of `rq_payload` (`schema_version`, `manifest_sha256`, `winning_family`, `metrics`, `adequacy`, `bootstrap_ci`, `rq_rows`, `strata`, `cell_summaries`, `service_evaluation`, `queue_evaluation`, `point_errors`, `scope_boundaries`, and `validation_scope`) excluding `"report_content_sha256"` itself.
- **No-Overwrite Atomic Staging in `generate_reproducible_tables_and_figures` and `reproduce_package_from_files`:**
  - Validate `_assert_no_symlink_chain(output_dir)`.
  - Refuse to overwrite any existing `output_dir`: if `output_dir.exists()`, raise `FileExistsError(f"Refusing to overwrite existing output directory: {output_dir}")`.
  - Materialize all output subdirectories and files inside a temporary sibling staging directory `staging_dir = output_dir.parent / f".{output_dir.name}.staging-{uuid.uuid4().hex}"`, write all files and `SHA256SUMS`, and atomically publish via `os.replace(staging_dir, output_dir)` (removing `staging_dir` on any exception so failed runs leave zero partial output).
  - For `v3` reports, in addition to `reports/nvidia-v1/evaluation_report.json` and `reports/nvidia-v1/SHA256SUMS`, write `reports/nvidia-remediation-v2/evaluation_report.json`, `reports/nvidia-remediation-v2/package_manifest.json` (recording both `source_evaluation_report_sha256` / `source_report_content_sha256` and `rendered_evaluation_report_sha256` / `rendered_report_content_sha256`), and `reports/nvidia-remediation-v2/SHA256SUMS` covering every generated JSON/MD/TeX/SVG file.
- **Three Explicit Reproduction Modes in `reproduce_package_from_files`:**
  ```python
  def reproduce_package_from_files(
      evaluation_report_path: Path,
      output_dir: Path,
      *,
      expected_manifest_sha256: str | None = None,
      expected_report_sha256: str | None = None,
      anchor_receipt_path: Path | None = None,
      expected_anchor_receipt_sha256: str | None = None,
      reproduction_mode: Literal["LEGACY_AUDIT", "SYNTHETIC_V3_DEMO", "STRICT_VERIFIED_V3"] = "LEGACY_AUDIT",
      require_verified_v3: bool = False,
      calibrated_evaluation_report_path: Path | None = None,
      expected_calibrated_report_sha256: str | None = None,
      expected_calibrated_manifest_sha256: str | None = None,
  ) -> dict[str, Path]:
  ```
  - When `require_verified_v3=True` and `reproduction_mode == "LEGACY_AUDIT"`, promote `reproduction_mode = "STRICT_VERIFIED_V3"`.
  - **Step 1 — Verify `evaluation_report_path` on-disk bytes BEFORE parsing or modifying provenance:**
    - Check `_assert_no_symlink_chain(evaluation_report_path)` and compute `source_file_sha256 = hashlib.sha256(raw_bytes).hexdigest()`.
    - If `anchor_receipt_path is not None`: require `expected_anchor_receipt_sha256` (64-hex), verify `_assert_no_symlink_chain(anchor_receipt_path)`, verify the receipt file's SHA-256 equals `expected_anchor_receipt_sha256`, and extract `expected_report_sha256` and `expected_manifest_sha256` from the verified receipt (raising `ManifestIntegrityError` on any mismatch).
    - If a sibling `SHA256SUMS` file exists next to `evaluation_report_path`, verify `source_file_sha256` matches the entry in `SHA256SUMS` (`ManifestIntegrityError` on mismatch).
    - If `expected_report_sha256 is not None`, verify `_require_hex64(expected_report_sha256)` and `source_file_sha256 == expected_report_sha256` (`ManifestIntegrityError` on mismatch).
    - **Trust-anchor requirement:** In `STRICT_VERIFIED_V3` and `SYNTHETIC_V3_DEMO` modes, both `expected_report_sha256` (directly or via verified `anchor_receipt_path` + `expected_anchor_receipt_sha256`) AND `expected_manifest_sha256` are **mandatory**; omitting either raises `ManifestIntegrityError` immediately!
  - **Step 2 — Verify internal payload integrity on the untouched source report:**
    - Parse `raw_bytes` with `_strict_json_loads_any` and verify required keys (`schema_version`, `manifest_sha256`, `winning_family`, `metrics`, `adequacy`, `rq_rows`, `validation_scope`).
    - Recompute `eval_digest` over `{"metrics": raw["metrics"], "adequacy": raw["adequacy"], "strata": raw.get("strata", {})}` and verify every `row["evaluation_digest"] == eval_digest`.
    - For `v3` reports (or whenever `"report_content_sha256"` is present in `raw`): recompute `source_content_sha256` over the untouched source payload (excluding `"report_content_sha256"`) via `_canonical_report_json_bytes` and verify `source_content_sha256 == raw["report_content_sha256"]` (`ManifestIntegrityError` on mismatch).
  - **Step 3 — Enforce mode-specific provenance & banners (distinguishing source hash from rendered hash):**
    1. **`STRICT_VERIFIED_V3`:**
       - Requires `schema_version == "paper1-final-evaluation-report-v3"` and `raw_scope.get("uncertainty_validation_status") == "HIERARCHICAL_BOOTSTRAP_T10"`.
       - Rejects synthetic evidence (`if raw_scope.get("evidence_kind") == "OFFLINE_SYNTHETIC": raise ManifestIntegrityError("STRICT_VERIFIED_V3 rejects synthetic demonstration reports; use reproduction_mode='SYNTHETIC_V3_DEMO'")`).
       - Enforces explicit `model_id` and `transfer_mode` metadata on every stratum (§3.2).
       - Stamps rendered `validation_scope` with `manifest_verified = False`, `provenance_mode = "REPRODUCED_FROM_TRUST_ANCHORED_V3_REPORT_JSON"`, `source_evaluation_report_sha256 = source_file_sha256`, `source_report_content_sha256 = source_content_sha256`, `scientific_acceptance = False`.
    2. **`SYNTHETIC_V3_DEMO`:**
       - Requires `schema_version == "paper1-final-evaluation-report-v3"`, `raw_scope.get("uncertainty_validation_status") == "HIERARCHICAL_BOOTSTRAP_T10"`, and mandatory `expected_report_sha256` + `expected_manifest_sha256`.
       - Unconditionally stamps rendered `validation_scope` with `evidence_kind = "OFFLINE_SYNTHETIC"`, `manifest_verified = False`, `provenance_mode = "SYNTHETIC_DEMONSTRATION_NOT_EMPIRICAL"`, `promotable_to_main_result = False`, `source_evaluation_report_sha256 = source_file_sha256`, `source_report_content_sha256 = source_content_sha256`, `scientific_acceptance = False`, and renders a `[SYNTHETIC_DEMONSTRATION_ONLY — NOT_EMPIRICAL_GPU_RESULT]` banner in `v3` Markdown/LaTeX/SVG outputs.
    3. **`LEGACY_AUDIT`:**
       - Preserves exact pre-T11 `validation_scope` stamping for `v1`/`v2` reports (`manifest_verified = False`, `provenance_mode = "LEGACY_AUDIT_RENDER_ONLY"`) so `reproduced["rq_table_tex"].read_bytes() == outputs["rq_table_tex"].read_bytes()` in `test_evaluation.py:221` passes byte-for-byte; for `v3` reports rendered in `LEGACY_AUDIT` mode without an external trust anchor, stamps `provenance_mode = "UNANCHORED_LEGACY_AUDIT_RENDER_ONLY"`, `promotable_to_main_result = False`, `scientific_acceptance = False` and renders a `[NON_PROMOTABLE_LEGACY_AUDIT_RENDER]` banner.

---

## 4. Documentation, Legacy Plan & Operator Handoff Synchronization (`T11.2`)

### 4.1 `README.md` Synchronization (`T11-D5`)
- Update `README.md` lines 24–28 to reflect:
  - Offline remediation status through `T0`–`T11` (`T0`–`T10` accepted offline, `T11` synchronized; links to `results/reports/nvidia-remediation-v1/t*-independent-review.md` and closeout reports).
  - Explicit separation of:
    1. **Historical Mac/MLX `V10` (`results/derived/mei-v10-mlx-instrumented-v1/` and `results/reports/2026-10-12-v10-engine-residence-diagnostic/`):** 72 measured capped requests (`N = M = 32`), `EXPLORATORY_V10_ENGINE_RESIDENCE_ONLY`, `MODEL_CALIBRATION_UNESTABLISHED`, never promoted to `QUALIFIED_MAIN` or NVIDIA evidence.
    2. **NVIDIA A100 Campaign (`nvidia-campaign-v1`):** `G0 SAFE_BLOCKED`, `G2` pending (live `linux/amd64` Docker image build and full `.safetensors` weight shard digest verification not yet executed), `G3`–`G5` pending (`PENDING_GPU_CAPTURE`, `scientific_acceptance = False`).
    3. **Manuscript (`manuscript/paper1_ru.tex` / `paper1_ru.pdf`):** pre-registration methodological and software-verification draft with all empirical NVIDIA cells explicitly marked `[PENDING_GPU_CAPTURE: ...]`; PDF compilation does not imply hardware qualification or scientific sufficiency.

### 4.2 Legacy Plan `docs/plans/2026-10-13-paper1-nvidia-rental-implementation-plan.md` Audit (`T11-D6`)
- Update the status block and task checklists in `docs/plans/2026-10-13-paper1-nvidia-rental-implementation-plan.md`:
  - Any checkbox in Tasks 4, 6, 7, 10 that depended on live Linux/amd64 Docker build, full weight shard verification, live SSH/GPU execution, or post-capture empirical manuscript tables must be unchecked (`- [ ]`) and annotated with `[REQUIRES_G2_OR_LIVE_GPU]` or `[SCOPED_OFFLINE_ONLY_SEE_T6_T7_T11]`.
  - Add an explicit **Remediation Traceability Table (`T0`–`T11`)** linking every task in the `2026-10-13` plan to its corresponding remediation task (`T0`–`T11`), independent review report (`results/reports/nvidia-remediation-v1/t*-independent-review.md`), and regression test module.

### 4.3 `environment/nvidia/OPERATOR_HANDOFF.md` Synchronization (`T11-D6`)
- **Strict invariant:** Do **NOT** alter the 13 fenced bash blocks `<!-- t7-step: O01 -->` .. `<!-- t7-step: O13 -->` or any env var in `environment/nvidia/session.env` validated by `tests/test_nvidia_operator_workflow.py`.
- Add a concise section **`Post-Copy Offline CPU Evaluation & Table Reproduction Boundary (After O13)`** at the end of `environment/nvidia/OPERATOR_HANDOFF.md` (with no `<!-- t7-step: ... -->` tag) documenting:
  - How offline model freeze (`freeze_models` / `write_frozen_model_bundle`), final evaluation (`evaluate_final_from_files`), and trust-anchored table/figure reproduction (`reproduce_package_from_files(..., reproduction_mode="STRICT_VERIFIED_V3", expected_report_sha256=..., expected_manifest_sha256=...)`) run on the local CPU machine **only after** `O12` (`COPY_VERIFIED`) and `O13` (manual billing stop) are complete.
  - Explicit failure/partial/export/billing checklist summary table cross-referencing `O01`–`O13`.

---

## 5. Manuscript `manuscript/paper1_ru.tex` & `paper1_ru.pdf` Synchronization (`T11.3`)

### 5.1 Mathematical, Digest & Status Fixes (`T11-D7`, `T11-D8`)
1. **Locked Campaign SHA-256:** Replace `c14cff61c8193d80e76bf797cdb962edf6e8ebe4b07c81ed970f862b10645097` (`c14cff61c819`) with `8c19724fdb20e79bb1918b65eb383486ce46af3ff303bba6bea2075577c62a21` (`8c19724fdb20`).
2. **Service-Time Parametric Formulation (`T8` / `T9` alignment — exact match to `analysis/main/service_model.py:713-1002`):**
   - Document the exact two-mode ridge regression and dispersion estimator implemented in `_fit_ridge_log_mean` and `fit_service` (`service_model.py:713-831`):
     - Separate L2-regularized linear predictors on $y_{\log,i} = \ln(\max(10^{-6},\, S_i))$ are fitted on `TRAIN` records for `FIXED_LENGTH` ($\hat{\boldsymbol{\beta}}_{\text{fixed}}$) and `NATURAL_EOS` ($\hat{\boldsymbol{\beta}}_{\text{natural}}$):
       $$\eta_m(x_{\text{adm}}, z_{\text{adm}}, N) = \beta_{0,m} + \beta_{1,m} \ln(1 + L_{\text{in}}) + \beta_{2,m} \ln(1 + N) + \beta_{3,m} \ln C_{\text{adm}} + \gamma_{c_{\text{task}},m} + \delta_m \ln(1 + Q_{\text{adm}}),$$
       with diagonal regularization $10^{-8}$ on the intercept and $\max(\lambda_{\text{L2}} n_m,\, 10^{-6})$ ($\lambda_{\text{L2}} = 10^{-3}$) on all non-intercept coefficients.
     - For each mode $m \in \{\text{fixed}, \text{natural}\}$, the clipped log-residual root-mean-square (RMS) is
       $$\hat{\sigma}_m = \operatorname{clip}_{[0,05,\, 2,0]}\!\left(\sqrt{\frac{1}{n_m}\sum_{i=1}^{n_m}\bigl(y_{\log,i} - \eta_m(x_i, z_i, N_i)\bigr)^2}\right),$$
       and the model dispersion parameter is the clipped arithmetic mean across the two generation modes:
       $$\sigma = \operatorname{clip}_{[0,05,\, 2,0]}\!\left(\frac{\hat{\sigma}_{\text{fixed}} + \hat{\sigma}_{\text{natural}}}{2}\right).$$
   - Document the exact family parameterization and analytical moments $\mathbb{E}[S]$ and $\mathbb{E}[S^2]$ (`_predict_log_location_median`, `service_distribution_spec`, and `distribution_moments` at `service_model.py:834-1002`):
     - Given the clamped linear predictor $\tilde{\eta} = \operatorname{clip}_{[-20,\, 20]}(\eta_m(x_{\text{adm}}, z_{\text{adm}}, N))$, define the positive **reference link scale** $m = \exp(\tilde{\eta})$ and the matched **reference mean** $\mu_{\text{ref}} = m \exp(\sigma^2 / 2)$:
     - For the Lognormal family (`lognormal` / `lognormal_q` with dispersion $\sigma$, and `token_linear` with fixed dispersion $\sigma_0 = 0,15$), $m = \exp(\tilde{\eta})$ is the conditional median of $\mathrm{LogNormal}(\tilde{\eta}, \sigma)$, with $\mathbb{E}[S] = \mu_{\text{ref}} = m \exp(\sigma^2 / 2)$, $\mathbb{E}[S^2] = m^2 \exp(2\sigma^2) = \mu_{\text{ref}}^2 \exp(\sigma^2)$, and $\mathrm{SCV}(S) = \exp(\sigma^2) - 1$;
     - For the Gamma (`gamma` / `gamma_q`) and Weibull (`weibull` / `weibull_q`) families, $m = \exp(\tilde{\eta})$ acts as a **reference/link parameter** (not the median of Gamma or Weibull) that sets the matched reference mean $\mu_{\text{ref}} = m \exp(\sigma^2 / 2)$:
       - `gamma` / `gamma_q` ($k = \max(0,5,\, 1/\sigma^2)$, $\theta = \mu_{\text{ref}} / k$): $\mathbb{E}[S] = k\theta = \mu_{\text{ref}}$, $\mathbb{E}[S^2] = k(k + 1)\theta^2 = \mu_{\text{ref}}^2(1 + 1/k)$, $\mathrm{SCV}(S) = 1/k$;
       - `weibull` / `weibull_q` ($k = \max(0,5,\, 1/\sigma)$, $\lambda = \max(10^{-9},\, \mu_{\text{ref}} / \Gamma(1 + 1/k))$): $\mathbb{E}[S] = \lambda\,\Gamma(1 + 1/k)$, $\mathbb{E}[S^2] = \lambda^2\,\Gamma(1 + 2/k)$, $\mathrm{SCV}(S) = \frac{\Gamma(1 + 2/k)}{\Gamma(1 + 1/k)^2} - 1$.
   - State the law of total expectation and second moment across the capped length PMF $p_\psi(N = n \mid x_{\text{adm}}, z_{\text{adm}}, M)$ for `NATURAL_EOS` and the forecast-aware CRPS integration with analytical tail remainder bound (`T8`).
3. **Queue Propagation & Isolated $S_0$ (`T9` alignment):**
   - Document isolated $S_0$ training eligibility (`TRAIN` split only, `SEQUENTIAL` stage, $C_{\text{adm}} = 1$, $Q_{\text{adm}} = 0$, $\ge 200$ complete state-qualified requests per generation mode, `_q` feature stripped, returning `UNSUPPORTED` when insufficient).
   - Use exact T9 status identifiers: `\texttt{STATIONARY\_MEAN}`, `\texttt{NO\_STATIONARY\_MEAN}`, `\texttt{UNSUPPORTED\_S0}`, `\texttt{NOT\_APPLICABLE\_ARRIVALS}`, `\texttt{NOT\_APPLICABLE\_CLOSED\_OR\_SEQUENTIAL}`, and `\texttt{UNSUPPORTED\_STATE\_CONTRACT}` (noting that $Q_1\text{-state}$ is gated on a frozen WP5 state-support contract).
4. **Requirements-to-Results Table (`RQ1`–`RQ4a`/`RQ4b`) (`T11-D1`, `T11-D8`):**
   - Split `RQ4` into two distinct rows in Table 2:
     - `RQ4a`: External `Qwen2.5-3B-Instruct` zero-shot transfer (`E5`, `transfer_mode = ZERO_SHOT`, evaluated under the frozen `main7b` manifest);
     - `RQ4b`: External `Qwen2.5-3B-Instruct` calibrated transfer (`E5`, `transfer_mode = CALIBRATED`, evaluated under a separate calibrated 3B report/manifest fitted exclusively on 3B `DEVELOPMENT` data without touching `E5 FINAL`).
   - Align the primary metric and error estimand descriptions in Table 2 with §3.3 (`RQ1`: conditional service mean $E[S]$ and online/oracle CRPS; `RQ2`: `E3` tail $p_{99}(T)$; `RQ3`: `E4` $p_{95}(T)$; `RQ4a`/`RQ4b`: `E5` deadline satisfaction).
   - Keep all empirical NVIDIA cells explicitly marked with `\PendingGpuCapture{...}`.
5. **Hierarchical Uncertainty, Adequacy & Model B Escalation (`T10` Round 5 alignment):**
   - Document the two-stage hierarchical bootstrap ($B = 2\,000$ repetitions, base seed `20261013`, resampling $k$ whole runs with replacement then consecutive blocks of size $b = 100$ with sensitivity $b \in \{50, 200\}$, Hyndman–Fan Type 7 quantiles, equal-run mean cell estimands).
   - Document the few-cluster flag `\texttt{FEW\_CLUSTERS\_COVERAGE\_NOT\_GUARANTEED}` at $k = 3$ (sign-convex-hull ceiling $0,75$), the `D6-A2` degenerate zero-width rule (zero-width outside `[-\tau, +\tau]` $\to$ `FAIL`; all zero-width intervals inside `[-\tau, +\tau]`, including boundary probabilities across clustered runs, remain `INCONCLUSIVE` with `\texttt{DEGENERATE\_UNCERTAINTY}`), the `D9` per-model residual-pattern rule ($\rho$ axis for queue models across `mean_wait_s` and `mean_total_s` omitting individual per-run biases with observed mean below $0,001\text{ с}$; $C_{\text{adm}}$ axis for service), and the `D10` paired cluster-resampled `SELECTION` Model B escalation gate.
6. **Honest Gate Status in Abstract, Discussion & Conclusion (`R21`):**
   - State explicitly that offline CPU contracts and synthetic verification (`T0`–`T11`) are complete under Gate `G0 SAFE_BLOCKED`, while Linux/amd64 Docker image build and full model weight shard verification (`G2`), live hardware overhead/capacity qualification (`G3`), 132-run GPU capture (`G4`), and scientific sufficiency on real `FINAL` data (`G5`) remain pending (`PENDING_GPU_CAPTURE`).

### 5.2 НТВ ИТМО Editorial Formatting Compliance & Safe Isolated PDF Compilation (`T11-D9`)
1. **Front Matter:** Add `УДК 004.942` at the top; structure the Russian `Аннотация` as a single paragraph with the four bold inline headings **`Введение.`**, **`Метод.`**, **`Основные результаты.`**, **`Обсуждение.`** (avoiding abbreviations inside `Аннотация` and `Заключение`); mirror the structured `Abstract` in the English metadata block.
2. **Unnumbered IMRAD Sections:** Use unnumbered section and subsection headings (`\section*{Введение}`, `\section*{...}`, `\section*{Обсуждение}`, `\section*{Заключение}`, `\renewcommand{\refname}{Литература}` with unnumbered bibliography header) per НТВ ИТМО rule *«Разделы не нумеруются»*.
3. **Bilingual Captions & In-Text Callouts:** Provide both Russian and English captions on every table (`Таблица 1. ... / Table 1. ...` and `Таблица 2. ... / Table 2. ...`) and use `(табл. 1)`, `(табл. 2)` in Russian prose (never `(см. табл. 1)`).
4. **Russian Prose & Decimal Conventions:**
   - Use a comma `,` as the decimal separator in all Russian prose and Russian table cells (`0,20`, `0,40`, `0,75`, `0,92`, `0,05`, `0,25`, `0,001`).
   - Replace bare math comparison symbols (`=`, `<`, `>`, `\le`, `\ge`) used as words inside Russian prose sentences with Russian words (`равно`, `менее`, `более`, `не более`, `не менее`).
   - Ensure zero occurrences of forbidden abbreviations `т.к.` or `т.н.`.
   - Number only equations that are explicitly referenced in the text `(1)`–`(4)`.
5. **Isolated PDF Build & Per-Page Image Verification:**
   - Compile `manuscript/paper1_ru.tex` into the isolated directory `$SDD/latex-build` via `/Library/TeX/texbin/xelatex -interaction=nonstopmode -halt-on-error -output-directory="$SDD/latex-build" manuscript/paper1_ru.tex` (two passes).
   - Keep `$SDD/latex-build/paper1_ru.log` and `$SDD/latex-build/paper1_ru.aux` in `$SDD/latex-build/` as verification artifacts (never running wildcard cleanup of `.log`/`.aux` in the worktree), verify zero LaTeX errors/undefined citations/missing glyphs in `paper1_ru.log`, and copy `$SDD/latex-build/paper1_ru.pdf` to `manuscript/paper1_ru.pdf`.
   - Render every page of `manuscript/paper1_ru.pdf` to PNG images (`$SDD/pdf-pages/page-1.png` .. `page-N.png`) and visually inspect each page image via `read_file` (not just reading extracted PDF text).

---

## 6. Concrete Counterexamples & Claim–Evidence Traceability (`T11.4`)

### 6.1 Concrete Counterexample Oracles

| ID | Counterexample / Test Probe | Expected Behavior After T11 |
| --- | --- | --- |
| `CE-T11-1` | (a) Call `reproduce_package_from_files(..., reproduction_mode="STRICT_VERIFIED_V3")` without an external trust anchor (`expected_report_sha256` or verified `anchor_receipt_path` + `expected_anchor_receipt_sha256`), OR on a `v2` report, OR on a `v3` report with `evidence_kind == "OFFLINE_SYNTHETIC"` or missing explicit `model_id`/`transfer_mode`; (b) call `generate_reproducible_tables_and_figures` or `reproduce_package_from_files` on an existing `output_dir` | (a) Raises `ManifestIntegrityError` before creating `output_dir`; (b) raises `FileExistsError` and leaves existing `output_dir` bytes untouched. |
| `CE-T11-2` | Mutate 1 byte of `evaluation_report.json` (including `bootstrap_ci`, `winning_family`, `service_evaluation`, `queue_evaluation`, `rq_rows`, or `validation_scope`) AND even recompute sibling `SHA256SUMS`, then call `reproduce_package_from_files(..., expected_report_sha256=<trusted_sha>)` (or tamper a field while keeping `report_content_sha256` / `evaluation_digest` unchanged) | Raises `ManifestIntegrityError` (`report SHA-256 mismatch`, `report_content_sha256 mismatch`, or `evaluation_digest mismatch`). |
| `CE-T11-3` | Evaluate a `v3` dataset containing **only** `main7b` `E3` runs (e.g. $\rho = 0.40$ and $\rho = 0.75$, no `E4` runs, no `external3b` `E5` runs) and inspect `report.rq_rows` and rendered `rq1_to_rq4_summary.md` / `.tex` | `RQ1` has one row per `E3` stratum with `metric_name == "service_mean"`, `error_estimand == "relative_error_service_mean"` (never pairing CRPS with service-mean CI, and never averaging CI bounds across strata); `RQ2` has one row for the $\rho = 0.75$ tail stratum; `RQ3` (`E4`), `RQ4a` (`E5` zero-shot), and `RQ4b` (`E5` calibrated) each have `stratum_id is None`, `metric is None`, `error_interval is None`, `metric_status == "MISSING_STAGE_*"` / `"PENDING_CALIBRATED_3B_EVIDENCE"`, and never render pooled `E3` numbers or `0.000000`. |
| `CE-T11-4` | (a) Pass an `E5` bundle claiming `transfer_mode="CALIBRATED"` to `evaluate_final` under the `main7b` manifest (without `EXTERNAL3B_DEV_ONLY_NO_E5_FINAL` provenance); (b) render a `v3` report in `SYNTHETIC_V3_DEMO` mode | (a) Raises `ManifestIntegrityError` (refusing to mislabel a zero-shot `main7b`-scored bundle as `CALIBRATED`); (b) `SYNTHETIC_V3_DEMO` preserves `evidence_kind == "OFFLINE_SYNTHETIC"`, `provenance_mode == "SYNTHETIC_DEMONSTRATION_NOT_EMPIRICAL"`, `scientific_acceptance is False`, and stamps `[SYNTHETIC_DEMONSTRATION_ONLY — NOT_EMPIRICAL_GPU_RESULT]` in rendered tables/SVG even when v3 schema and hashes are valid. |
| `CE-T11-5` | Render a `v3` report where `Q0` is `NO_STATIONARY_MEAN` or `NOT_APPLICABLE_ARRIVALS` (`mean_wait_s = None`), a stratum has `online_predicted_mean_s = None`, and status/flag strings contain `_`, `%`, `&`, `|`, `<` | `queue_strata.md`, `rq1_to_rq4_summary.md`, `rq1_to_rq4_summary.tex`, `adequacy_cells.md`, and `response_time_summary.svg` render properly escaped status tokens (`NO\_STATIONARY\_MEAN` in TeX, escaped XML in SVG, escaped cells in MD) and never emit `0.000000` or raise `TypeError`. |
| `CE-T11-6` | Automated audit of `manuscript/paper1_ru.tex`, `README.md`, `docs/plans/2026-10-13-paper1-nvidia-rental-implementation-plan.md`, and `environment/nvidia/OPERATOR_HANDOFF.md` | Verifies: (a) `8c19724fdb20e79bb1918b65eb383486ce46af3ff303bba6bea2075577c62a21` is present and stale `c14cff61c819` is absent in `paper1_ru.tex`; (b) `\PendingGpuCapture` guards all empirical NVIDIA cells in `paper1_ru.tex`; (c) `RQ4a` and `RQ4b` are separated; (d) `paper1_ru.tex` describes mode-averaged clipped residual RMS $\sigma$ and reference link $m = \exp(\tilde{\eta})$ (not $\hat{\sigma}_{\text{MLE}}$ or Gamma/Weibull median); (e) `paper1_ru.tex` has `УДК`, 4-part structured `Аннотация`, unnumbered `\section*{...}`, bilingual `Таблица` / `Table` captions, and zero `т.к.`/`т.н.`; (f) all 13 `O01`–`O13` blocks in `OPERATOR_HANDOFF.md` still pass `tests/test_nvidia_operator_workflow.py`. |

### 6.2 Claim–Evidence & Method–Display Traceability Matrix (`scientific-writing` & `peer-review` Audit)

| Claim / Display Element | Source of Truth in Code / Artifacts | Guard Against Overclaiming / Drift |
| --- | --- | --- |
| Mac `V10` exploratory run (`N = M = 32`, 72 requests) | `results/derived/mei-v10-mlx-instrumented-v1/manifest.json`, `results/reports/2026-10-12-v10-engine-residence-diagnostic/results.json`, `paper1_ru.tex` Table 1 | Explicitly tagged `EXPLORATORY_V10_ENGINE_RESIDENCE_ONLY` and `MODEL_CALIBRATION_UNESTABLISHED`; never cited as `QUALIFIED_MAIN` or NVIDIA evidence. |
| NVIDIA campaign configuration digest | `configs/nvidia-campaign-v1.toml` (`8c19724fdb20...`), `environment/nvidia/session.env` | Automated test in `test_evaluation.py` asserts `8c19724fdb20...` and absence of `c14cff61c819` in `manuscript/paper1_ru.tex`. |
| Service-time ridge fit, mode-averaged clipped residual RMS $\sigma$, reference link $m=\exp(\tilde{\eta})$, and moments ($\mathbb{E}[S], \mathbb{E}[S^2]$) | `analysis/main/service_model.py:713-1002` (`_fit_ridge_log_mean`, `fit_service`, `service_distribution_spec`, `distribution_moments`) | Formulas in `paper1_ru.tex` §4 match `service_model.py` (`sigma = clip(0.5*(disp_f + disp_n), 0.05, 2.0)`, `m = exp(clip(eta, -20, 20))` as Lognormal median and reference link for `mean_s = m * exp(0.5 * sigma^2)` in Gamma/Weibull). |
| Queue ladder (`Q0`, `Q1-serial`, `Q1-state`, `Q2`) & $S_0$ eligibility | `analysis/main/queue_models.py`, `analysis/main/service_model.py:1318-1384` | Exact status tokens (`STATIONARY_MEAN`, `NO_STATIONARY_MEAN`, `UNSUPPORTED_S0`, `NOT_APPLICABLE_ARRIVALS`, `UNSUPPORTED_STATE_CONTRACT`) in both `evaluate.py` tables and `paper1_ru.tex` §5. |
| Two-stage hierarchical bootstrap (`D6-A2`, `D9`, `D10`) & per-stratum `rq_rows` | `analysis/main/uncertainty.py`, `analysis/main/evaluate.py:1930-2690` | Every `v3` `rq_row` is single-stratum and pairs `metric_name` (`metric_unit`) with its matching T10 `error_estimand` (`error_unit`), `error_interval`, `n_clusters`, and `flags` — never averaging CI bounds across strata. |
| `RQ1`–`RQ4a`/`RQ4b` empirical NVIDIA results | Unexecuted (`G0 SAFE_BLOCKED`, `G2`–`G5` pending) | Every empirical NVIDIA cell in `paper1_ru.tex` Table 2 is wrapped in `\PendingGpuCapture{...}`, and `validation_scope["scientific_acceptance"]` remains `False`. |

---

## 7. Work packages (`T11.0`–`T11.5`)

### `T11.0` — Baseline Snapshot & Counterexample Reproduction
- [ ] Confirm external acceptance of `T10` Round 5 (`task-t10-r4-to-r5.diff` and `task-t10-hierarchical-uncertainty.diff`) and explicit user/reviewer approval of `D1`–`D8` (§8).
- [ ] Create `.superpowers/sdd/2026-10-27-t11-documentation-output-manuscript-sync/` (`SDD`) and snapshot all pre-T11 files in scope (`analysis/main/evaluate.py`, `tests/analysis/test_evaluation.py`, `README.md`, `docs/plans/2026-10-13-paper1-nvidia-rental-implementation-plan.md`, `docs/plans/2026-10-16-paper1-nvidia-review-remediation-plan.md`, `environment/nvidia/OPERATOR_HANDOFF.md`, `environment/nvidia/release.json`, `manuscript/paper1_ru.tex`, `manuscript/paper1_ru.pdf`) into `SDD/baseline-files/` and `SDD/baseline-sha256.json`.
- [ ] Record all read-only file SHA-256 digests and all 8 protected historical checkpoint digests in `SDD/baseline-sha256.json`.
- [ ] Reproduce defects `T11-D1` through `T11-D9` and write `results/reports/nvidia-remediation-v1/t11-baseline.md`.

### `T11.1` — Per-Stratum `v3` `rq_rows`, Null-Safe Escaped Renderers, Residual Diagnostics & Trust-Anchored Package Provenance (`analysis/main/evaluate.py`)
- [ ] **RED:** Add tests in `tests/analysis/test_evaluation.py` for `CE-T11-1` through `CE-T11-5` and save failing pytest transcript to `SDD/red-t11-1-pytest.log`.
- [ ] Implement in `analysis/main/evaluate.py`:
  - Per-stratum, single-estimand `v3` `rq_rows` (`RQ1`, `RQ2`, `RQ3`, `RQ4a`, `RQ4b`) with `metric_name`, `metric_unit`, `error_estimand`, `error_unit`, `error_interval`, `stratum_id`, `n_clusters`, `n_usable`, and `flags` (never pooling across stages/models and never averaging CI bounds across strata), while keeping `v1`/`v2` `rq_rows` and outputs 100% byte-identical.
  - Pure presentation separation of `E5` `ZERO_SHOT` (`RQ4a`) vs `CALIBRATED` (`RQ4b`) and construct-validity guard rejecting mislabeled `CALIBRATED` bundles lacking 3B dev-split provenance.
  - `_fmt_num_or_status`, `_fmt_interval_or_status`, `_escape_latex_text`, `_escape_markdown_cell`, and `_escape_svg_xml` across `queue_strata.md`, `rq1_to_rq4_summary.md`, `rq1_to_rq4_summary.tex`, `adequacy_cells.md`, and `response_time_summary.svg`.
  - Descriptive residual diagnostics table (`tables/residual_diagnostics.json` and `tables/residual_diagnostics.md`) covering $L_{\text{in}}$, $N$ (`[1, 32]`, `[33, 128]`, `[129, 512]`, `>512`), `task_class`, and 100-request `arrival_order_window` in `v3`.
  - No-overwrite atomic staging (`os.replace`) in `generate_reproducible_tables_and_figures` and `reproduce_package_from_files`, unified `_canonical_report_json_bytes` serializer, explicit separation of `source_evaluation_report_sha256` / `source_report_content_sha256` vs `rendered_evaluation_report_sha256` / `rendered_report_content_sha256` in `reports/nvidia-remediation-v2/package_manifest.json`, and the three reproduction modes (`STRICT_VERIFIED_V3`, `SYNTHETIC_V3_DEMO`, `LEGACY_AUDIT`) in `reproduce_package_from_files`.
- [ ] **GREEN:** Run `pytest` on `tests/analysis/test_evaluation.py` (including `test_t10_t9_manifest_produces_byte_identical_v2_report` and `test_escalation_gate_and_reproducible_tables_generation`) and save to `SDD/green-t11-1-pytest.log`.

### `T11.2` — Synchronize `README.md`, Legacy Plan (`2026-10-13`) & `OPERATOR_HANDOFF.md`
- [ ] **RED:** Add automated documentation/contract consistency tests in `tests/analysis/test_evaluation.py` (`CE-T11-6` doc part) and save failing transcript to `SDD/red-t11-2-pytest.log`.
- [ ] Update `README.md`, `docs/plans/2026-10-13-paper1-nvidia-rental-implementation-plan.md`, and `environment/nvidia/OPERATOR_HANDOFF.md` per §4.1–§4.3.
- [ ] **GREEN:** Verify `tests/test_nvidia_operator_workflow.py` and the new doc consistency tests pass (`SDD/green-t11-2-pytest.log`).

### `T11.3` — Synchronize `manuscript/paper1_ru.tex`, Isolated Build of `paper1_ru.pdf` & Per-Page Image Inspection
- [ ] **RED:** Add automated manuscript invariants test in `tests/analysis/test_evaluation.py` (`CE-T11-6` manuscript part: exact `8c19724fdb20...` hash, no `c14cff61c819`, `RQ4a`/`RQ4b` split, `\PendingGpuCapture` preservation, mode-averaged clipped residual RMS $\sigma$ and reference link $m = \exp(\tilde{\eta})$, НТВ ИТМО `УДК` / 4-heading `Аннотация` / unnumbered `\section*` / bilingual table captions / no `т.к.` or `т.н.`) and save failing transcript to `SDD/red-t11-3-pytest.log`.
- [ ] Update `manuscript/paper1_ru.tex` per §5.1–§5.2.
- [ ] Compile `manuscript/paper1_ru.pdf` cleanly into `$SDD/latex-build` via `/Library/TeX/texbin/xelatex -interaction=nonstopmode -halt-on-error -output-directory="$SDD/latex-build" manuscript/paper1_ru.tex` (twice for cross-references), verify `0` LaTeX errors, `0` undefined references/citations, and `0` missing glyphs in `$SDD/latex-build/paper1_ru.log` (preserving `.log` and `.aux` in `$SDD/latex-build/` without deleting any existing `.log`/`.aux` files in the worktree), and copy `$SDD/latex-build/paper1_ru.pdf` to `manuscript/paper1_ru.pdf`.
- [ ] Render every page of `manuscript/paper1_ru.pdf` to PNG images (`$SDD/pdf-pages/page-1.png` .. `page-N.png`) and visually inspect every rendered page image via `read_file` to verify Cyrillic typography, equations, bilingual table captions, and `[PENDING_GPU_CAPTURE: ...]` slots render without overflow or missing glyphs.
- [ ] **GREEN:** Save passing test log to `SDD/green-t11-3-pytest.log` and write `results/reports/nvidia-remediation-v1/t11-manuscript-and-package-validation.md`.

### `T11.4` — Release Descriptor Regeneration & Full Suite Verification
- [ ] Regenerate `environment/nvidia/release.json` via `build_release_descriptor_payload` so the updated `analysis/main/evaluate.py` and `environment/nvidia/OPERATOR_HANDOFF.md` digests are bound into `release.json`.
- [ ] Run full analysis, release, and operator workflow test suites:
  - `tests/analysis` (`test_uncertainty.py`, `test_evaluation.py`, `test_service_models.py`, `test_queue_models.py`, `test_probability_scores.py`, `test_length_model.py`)
  - `tests/test_nvidia_release.py`, `tests/test_nvidia_release_integration.py`, `tests/test_nvidia_operator_workflow.py`
  - `bash environment/nvidia/build-release.sh --verify-context-only`
  - `.venv/bin/ruff check --no-cache analysis/main/evaluate.py tests/analysis/test_evaluation.py`
  - `git diff --check`

### `T11.5` — Independent Review, Diff Replay & Handoff Artifacts
- [ ] Generate `SDD/task-t11-documentation-output-manuscript-sync.diff` against `SDD/baseline-files/` and verify clean `patch -p1 --dry-run` and `git apply --check --whitespace=error` replay (`0` warnings) and `100%` SHA-256 preservation across all read-only files and all 8 historical checkpoints (`SDD/final-sha256.json`).
- [ ] Run an independent read-only subagent review of the T11 diff, reports, and compiled `paper1_ru.pdf` (including the rendered per-page PNG images), and record the reviewer's output **verbatim** in `results/reports/nvidia-remediation-v1/t11-independent-review.md`.
- [ ] Write `t11-implementation-report.md`, `t11-test-results.json`, and `t11-limitations.md` under `results/reports/nvidia-remediation-v1/`.

---

## 8. Approved decisions (`Status: APPROVED — 2026-10-27`)

All eight decisions below were reviewed and approved on 2026-10-27 for `T11.1`–`T11.5` execution:

| ID | Status | Question | Approved specification | Alternative rejected |
| --- | --- | --- | --- | --- |
| `D1` | `APPROVED` | Per-stratum, single-estimand structure of `v3` `rq_rows` (`RQ1`–`RQ4b`) | Each `v3` `rq_row` represents a single stratum and pairs `metric_name` (`metric_unit`) with its own T10 `error_estimand` (`error_unit`), `error_interval`, `stratum_id`, `n_clusters`, `n_usable`, and `flags` (`RQ1`: `service_mean` with CRPS in `aux_metrics`; `RQ2`: `E3` tail `p99_total_s`; `RQ3`: `E4` `p95_total_s`; `RQ4a`/`RQ4b`: `E5` `deadline_{dk0}`); never average or merge CI bounds across strata; keep `v1`/`v2` `rq_rows` 100% untouched | Average percentile CI bounds across strata to produce one row per RQ (mathematically invalid: average of percentile bounds is not the percentile of an aggregate) |
| `D2` | `APPROVED` | Presentation-only separation of `E5` `ZERO_SHOT` (`RQ4a`) vs `CALIBRATED` (`RQ4b`) & metadata strictness | Keep `evaluate_final` single-manifest; reject any `transfer_mode="CALIBRATED"` bundle unless the manifest carries explicit `EXTERNAL3B_DEV_ONLY_NO_E5_FINAL` provenance; separate `RQ4a` (`ZERO_SHOT`) and `RQ4b` (`CALIBRATED`) at the report/rendering layer (`PENDING_CALIBRATED_3B_EVIDENCE` when absent); reject missing/defaulted `model_id` or `transfer_mode` in `STRICT_VERIFIED_V3` mode | Add a multi-manifest computation engine (`calibrated_transfer_manifest`) inside `evaluate_final` (exceeds T11 presentation scope and cannot prove `E5 FINAL` split isolation from a manifest hash alone) |
| `D3` | `APPROVED` | Formatting & escaping of `None` / unsupported metrics and status labels | Never coerce `None` to `0.0`; render explicit status tokens (`UNSUPPORTED`, `NOT_APPLICABLE`, `NO_STATIONARY_MEAN`, `MISSING_STAGE_*`, `PENDING_GPU_CAPTURE`) via `_fmt_num_or_status` and `_fmt_interval_or_status`, with deterministic LaTeX (`_escape_latex_text`), Markdown (`_escape_markdown_cell`), and SVG XML (`_escape_svg_xml`) escaping | Output unescaped status strings or omit unsupported rows (breaks LaTeX/SVG syntax or hides unsupported regimes) |
| `D4` | `APPROVED` | Three trust-anchored reproduction modes (`STRICT_VERIFIED_V3`, `SYNTHETIC_V3_DEMO`, `LEGACY_AUDIT`) & exact `v1`/`v2` byte-preservation boundary | Lock three modes in `reproduce_package_from_files`: (1) `STRICT_VERIFIED_V3` requires an external trust anchor (`expected_report_sha256` or verified `anchor_receipt_path` + `expected_anchor_receipt_sha256`) + `expected_manifest_sha256`, requires `v3` + `HIERARCHICAL_BOOTSTRAP_T10`, and rejects `OFFLINE_SYNTHETIC`; (2) `SYNTHETIC_V3_DEMO` requires the same external trust anchor on `v3` and always stamps `[SYNTHETIC_DEMONSTRATION_ONLY — NOT_EMPIRICAL_GPU_RESULT]`; (3) `LEGACY_AUDIT` (default) preserves `v1`/`v2` outputs 100% byte-identical (`t9_v2_report_golden.json` and `test_evaluation.py:221`) | Allow `STRICT_VERIFIED_V3` without an external trust anchor (vulnerable to replacing both report and sibling `SHA256SUMS`) or inject banners into `v1`/`v2` files (breaks byte-identical `v1`/`v2` golden tests) |
| `D5` | `APPROVED` | No-overwrite atomic package output & source-vs-rendered hash separation | Require `output_dir` not to exist (`FileExistsError`), stage in a sibling temp dir and publish via `os.replace`, use a single `_canonical_report_json_bytes` serializer, and record both `source_evaluation_report_sha256` / `source_report_content_sha256` and `rendered_evaluation_report_sha256` / `rendered_report_content_sha256` in `reports/nvidia-remediation-v2/package_manifest.json` | Write directly into `output_dir` in place (risks partial/corrupted packages and overwrites existing artifacts) |
| `D6` | `APPROVED` | Deferred T10-D9 diagnostic residual axes ($L_{\text{in}}$, $N$, `task_class`, `arrival_order_window`) | Compute and render descriptive per-stratum residual tables (`tables/residual_diagnostics.json` and `tables/residual_diagnostics.md`) in `v3` with exact deterministic binning (`output_tokens` in `[1, 32]`, `[33, 128]`, `[129, 512]`, `>512`; 100-request `arrival_order_window`) and `"diagnostic_only": True`, without changing the blocking `D9` adequacy rules | Make the 4 additional axes blocking adequacy rules (contradicts T10 `D9` approved in §8 of the T10 plan) |
| `D7` | `APPROVED` | Manuscript mathematical corrections (`\sigma` RMS & $m=\exp(\tilde{\eta})$ link), НТВ ИТМО formatting, and isolated PDF build/inspection | Describe mode-averaged clipped residual RMS $\sigma$ and reference link $m=\exp(\tilde{\eta})$ accurately per `service_model.py:713-918`; apply НТВ ИТМО rules (`УДК 004.942`, 4-heading structured `Аннотация`/`Abstract`, unnumbered `\section*{...}`, bilingual `Таблица`/`Table` captions, `(табл. 1)` callouts, comma `,` decimals, Russian prose comparison words, no `т.к.`/`т.н.`); compile in `$SDD/latex-build` preserving `.log`/`.aux`; visually inspect rendered per-page PNG images | Keep $\hat{\sigma}_{\text{MLE}}$ / Gamma-Weibull median prose (mathematically inaccurate vs code) or build/clean `.log`/`.aux` in-place in `manuscript/` |
| `D8` | `APPROVED` | `OPERATOR_HANDOFF.md` synchronization | Keep all 13 `<!-- t7-step: O01 -->` .. `<!-- t7-step: O13 -->` blocks 100% unchanged and append an untagged post-`O13` section documenting offline CPU freeze/evaluation/trust-anchored reproduction boundaries and the consolidated failure/billing checklist | Modify `O01`–`O13` blocks (unnecessary churn on T7-verified operator commands) |

---

## 9. Completion and stop checklist

- [ ] `T10` Round 5 (`task-t10-r4-to-r5.diff`) externally accepted and `D1`–`D8` (§8) explicitly approved before `T11.0` edits begin.
- [ ] `generate_reproducible_tables_and_figures` and `reproduce_package_from_files` enforce no-overwrite (`FileExistsError` on existing `output_dir`) and atomic sibling staging (`os.replace`).
- [ ] `reproduce_package_from_files` enforces the three modes (`STRICT_VERIFIED_V3` with mandatory external trust anchor, `SYNTHETIC_V3_DEMO` with mandatory synthetic banner, `LEGACY_AUDIT` with 100% byte-identical `v1`/`v2` output), verifies full-payload `report_content_sha256` and `evaluation_digest` via `_canonical_report_json_bytes`, and separates `source_*_sha256` from `rendered_*_sha256`.
- [ ] No `None` / unsupported metric is formatted as `0` or `0.000000` in any rendered Markdown, LaTeX, JSON, or SVG artifact, and all status/label strings are properly escaped for LaTeX, Markdown, and SVG XML.
- [ ] `v3` `rq_rows` and rendered tables are single-stratum, pair each primary metric with its own matching T10 `error_estimand` and `error_interval` (never averaging CI bounds across strata), never pool `E3`-only data into `E4` (`RQ3`) or `E5` (`RQ4a`/`RQ4b`), and keep `E5` `ZERO_SHOT` vs `CALIBRATED` separated at the presentation layer.
- [ ] `v1`/`v2` evaluation and `tests/analysis/fixtures/t9_v2_report_golden.json` remain 100% byte-identical.
- [ ] `README.md`, `2026-10-13` legacy plan checkboxes, `OPERATOR_HANDOFF.md`, and `manuscript/paper1_ru.tex` (`+ .pdf`) are synchronized with `T0`–`T11` and keep `G0 SAFE_BLOCKED`, `G2`–`G5` pending, and `PENDING_GPU_CAPTURE`.
- [ ] `manuscript/paper1_ru.pdf` compiles cleanly via `xelatex` in `$SDD/latex-build` (preserving `paper1_ru.log` and `.aux`) and every page is rendered to PNG (`$SDD/pdf-pages/page-*.png`) and visually verified.
- [ ] `environment/nvidia/release.json` is regenerated and verified via `release-check --descriptor-only --offline` and `build-release.sh --verify-context-only`.
- [ ] All read-only modules (including `environment/nvidia/release-assets-v1/**`) and all 8 protected historical checkpoints match their pre-T11 SHA-256 digests 100%.
- [ ] Independent T11 review is recorded **verbatim** in `results/reports/nvidia-remediation-v1/t11-independent-review.md`.

---

## 10. Review Focus

Areas where a reviewer's judgment matters most in this revised plan:

- **Trust-anchored three-mode reproduction & `v1`/`v2` byte-preservation (`§3.1`, `§3.6`, `D4`, `D5`):** Requiring an external trust anchor (`expected_report_sha256` or verified `anchor_receipt_path` + `expected_anchor_receipt_sha256`) in `STRICT_VERIFIED_V3` and `SYNTHETIC_V3_DEMO`, separating `source_evaluation_report_sha256` from `rendered_evaluation_report_sha256`, and keeping `v1`/`v2` outputs 100% byte-identical.
- **Per-stratum, single-estimand `v3` `rq_rows` (`§3.3`, `D1`):** Keeping one row per stratum with matched `(metric_name, metric_unit, error_estimand, error_unit, error_interval, stratum_id, n_clusters, flags)` and zero cross-stratum CI aggregation.
- **Presentation-only `E5` `ZERO_SHOT` vs `CALIBRATED` separation (`§3.2`, `D2`):** Keeping `evaluate_final` single-manifest, rejecting mislabeled `CALIBRATED` bundles lacking 3B dev-split provenance, and separating `RQ4a` and `RQ4b` purely at the verified report/rendering layer.
- **Accurate mathematical prose & safe PDF build (`§5.1`, `§5.2`, `D7`):** Describing the mode-averaged clipped residual RMS $\sigma$ and the reference link scale $m = \exp(\tilde{\eta})$ accurately per `service_model.py`, compiling in `$SDD/latex-build` while preserving `.log`/`.aux`, and visually inspecting rendered PNG pages.

---

## 11. Prompt to give Antigravity (once T10 Round 5 is externally accepted and D1–D8 are approved)

```text
Implement the complete T11 plan at:
/Users/quangtuan/Workspace/University/PhD/.worktrees/paper1-wp0-wp1/research/paper1-stochastic-service-queueing/docs/plans/2026-10-27-t11-documentation-output-manuscript-sync-implementation-plan.md

Use the existing paper1-wp0-wp1 worktree. First confirm T10 Round 5 is externally
accepted and decisions D1–D8 in §8 are approved; otherwise stop. Complete
T11.0–T11.5 sequentially with RED/GREEN evidence saved to disk and an independent
review recorded verbatim. Keep uncertainty.py, probability_scores.py,
length_model.py, queue_models.py, service_model.py, all T1–T7 runtime/operator
code, environment/nvidia/release-assets-v1/**, and all 8 historical checkpoints
100% byte-identical. Preserve v1/v2 evaluation and t9_v2_report_golden.json
byte-for-byte. Keep G0 SAFE_BLOCKED and scientific_acceptance=False. Compile
manuscript/paper1_ru.pdf with xelatex in $SDD/latex-build, preserve the build log,
render every PDF page to PNG, and visually inspect every page. Hand all artifact
paths back for Codex review.
```
