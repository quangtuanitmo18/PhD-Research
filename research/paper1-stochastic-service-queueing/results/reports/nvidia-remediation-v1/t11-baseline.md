# Task T11 Pre-Implementation Baseline & Defect Inventory (`T11.0`)

**Date:** 2026-10-27
**Task:** `T11` — Documentation, Output Package and Manuscript Synchronization (`R13`, `R21`)
**Implementation Plan:** `docs/plans/2026-10-27-t11-documentation-output-manuscript-sync-implementation-plan.md` (`Rev 2`)
**SDD Directory:** `/Users/quangtuan/Workspace/University/PhD/.worktrees/paper1-wp0-wp1/.superpowers/sdd/2026-10-27-t11-documentation-output-manuscript-sync`
**Git HEAD:** `1fdec1afa06f303742ef4fa4b3ec9b8defa7aa10`

---

## 1. Prerequisite Verification: T10 Round 5 Acceptance & `D1`–`D8` Approval

- **T10 Round 5 External Acceptance:** Recorded in `results/reports/nvidia-remediation-v1/t10-final-closeout-2026-10-27.md`. All `112/112` tests in `tests/analysis` (`test_uncertainty.py`, `test_evaluation.py`, `test_service_models.py`, `test_queue_models.py`, `test_probability_scores.py`, `test_length_model.py`) and `8/8` tests in `tests/test_nvidia_release_integration.py` pass under the approved `D6-A2` boundary-probability rule (`boundary_probability_mode="INCONCLUSIVE_UNDER_CLUSTER_DEPENDENCE"`).
- **Approved Design Decisions (`D1`–`D8`):** All 8 design decisions in §8 of `docs/plans/2026-10-27-t11-documentation-output-manuscript-sync-implementation-plan.md` (`Rev 2`) are approved for execution.

---

## 2. Pre-Edit Baseline Snapshot & File SHA-256 Hashes

All 9 files scheduled for modification in `T11` were snapshotted verbatim to `.superpowers/sdd/2026-10-27-t11-documentation-output-manuscript-sync/baseline-files/` and recorded in `baseline-sha256.json` before any edits.

### 2.1 Files in Scope for Editing (`in_scope_files`)

| File | Pre-T11 SHA-256 |
|---|---|
| `analysis/main/evaluate.py` | `37077387f41575c85a920b435b84acd3fe880dc192df15c06a895286ab2fdb8d` |
| `tests/analysis/test_evaluation.py` | `0eb7903f4702473ada607bc367b3a0a798d31b57b377bca4448ece332fbfd5fd` |
| `README.md` | `079401c962494ad310576cc518925805182a73e6eb2173c590d051567dd52a8e` |
| `docs/plans/2026-10-13-paper1-nvidia-rental-implementation-plan.md` | `e5f78a587b6b22742deb57d047640d52e9964cdfdefe576c92d6aa6f427f706d` |
| `docs/plans/2026-10-16-paper1-nvidia-review-remediation-plan.md` | `bb0379f6406b736db1992747e562fde845f457e7ae2721bfff713a9a3dcebd58` |
| `environment/nvidia/OPERATOR_HANDOFF.md` | `db89f5e9c059d3d84c9b6ed1807d0572d4b647a80b5280838477494cecb5c86a` |
| `environment/nvidia/release.json` | `f51d1bbb8a329f4eeb0603c27c640af571fab7c2f1d26bad0d9fb47f7e5c09fa` |
| `manuscript/paper1_ru.tex` | `55b41778a1c5fb94b4d63dd60f3afbf82c9350397d49184d740dd2ed78469d9b` |
| `manuscript/paper1_ru.pdf` | `1753022aba9db24ef4da29b70d5aaceb6f96e3bbf4ab3953642409959d2712ea` |

### 2.2 Read-Only Modules & Tests (`read_only_files`)

| File | SHA-256 (Must Remain Byte-Identical) |
|---|---|
| `analysis/main/uncertainty.py` | `012423ca7a95b0546126298e3c05c17799e23135ef2e0352f72fc7a0c1eb65cb` |
| `analysis/main/probability_scores.py` | `5b26666900f5ff754295522b54da589609fd60f82f801432a2bdec7b27d7a2b3` |
| `analysis/main/length_model.py` | `51aafdfd7760662f7cd5f0bacc572deb21afe2dbacd082e271a66671ef150ed8` |
| `analysis/main/queue_models.py` | `1778ae33d616ad86374fe8601f44a5eeb8b4ffe04ef518a13df1666950cfc737` |
| `analysis/main/service_model.py` | `c217d26d5bd897ce12babb9425742e8a6c140ec849507cc012d840d7e730f19d` |
| `environment/nvidia/prepare-operator-inputs.py` | `c861adfb62423fe6f677cfd75122eef92c9b472e51cf06ef3fed8c35989b89e6` |
| `environment/nvidia/release-assets-v1/source/analysis/main/evaluate.py` | `f6b255b2d8015fc361bfeb780b4bc51fb86d5f7771c6d0f636308daac6b26fcc` |
| `environment/nvidia/session.env` | `4884592ad6be9702f76e4b3549ea99f9c7fb0418e092e34268b74beb785fe210` |
| `src/paper1/nvidia_calibration.py` | `4400cb79af3dae67007674ad6f7508ccfe2b7c69fa291fed433f64ef23ec9b37` |
| `src/paper1/nvidia_campaign.py` | `74694f746703fb11db2727b0e30742fa91356e6b5c5f6fea2f7e8545fad51006` |
| `src/paper1/nvidia_commands.py` | `7d1f6081ac79b8d8770ae44bb710440c20c1c74bdcdebdf09c77ff33f07b903d` |
| `src/paper1/nvidia_contract.py` | `4a328ef9158b3cec44bcac10a5fb8a3d4bccb1a5da56634cb41517820b0c2456` |
| `src/paper1/nvidia_evidence.py` | `0a0041271eb407ea8e999d2c2d2c2dbb0caa1b74753668fccf968c2bed2edd9a` |
| `src/paper1/nvidia_qualification.py` | `6096ae3d2a2824ec80acd9eb50d137ede1c21e20c5560a55077be335eb7ee0dd` |
| `src/paper1/nvidia_release.py` | `84af18020a6a263fa40b01ef96777e71f58f1ae9d4ddbbe23a55618eaa9f1fc7` |
| `src/paper1/nvidia_runtime.py` | `7fb2a7dd9b2e3418094da8784a1b94f8c363f6a19b47b3e50c3bade38ccde9eb` |
| `src/paper1/nvidia_workload.py` | `34f7db32e663ca1c958530bec9e075f99d46b520e34911ea5c40e2c6c0c3bbde` |
| `src/paper1/vllm_admission.py` | `b68bef377932da609b9b775521232c79202fa575efe47872c1de60a7f287307f` |
| `tests/analysis/fixtures/t9_v2_report_golden.json` | `bbe47f3c0a7e51f313a41e8a52821aef21b735898f65f504aa4a4e72dff03cd4` |
| `tests/analysis/t10_fixtures.py` | `b305a4f4dedecbe12a1a36ccfd0e5e6d3e8f346fcd5664ccfb38b39edd7ed99c` |
| `tests/analysis/t8_fixtures.py` | `96967cda7266a64bf4891585086c97f270544428598eb225ba8504890ea4efd7` |
| `tests/analysis/t9_fixtures.py` | `73686c632ef0d2e8528b9502043564295cc5849cc0e008a6bc83392af5bdc32a` |
| `tests/analysis/test_length_model.py` | `8b733082a4e65571cf6460d2dc6fa80936b293e1bb90f555ba90d3cfd0c7badd` |
| `tests/analysis/test_probability_scores.py` | `af52fad6af29360a472afec29b861f48e881283f81dfb097f55c62de72a5f8ac` |
| `tests/analysis/test_queue_models.py` | `ee0ff92ef95100021e5b9afc0e6a193c8f5df4fdd36e4be867052fd2e9b37b42` |
| `tests/analysis/test_service_models.py` | `b62e0ce58b3fb0339a1cfabf27ec84c82a8981bc9a72386baddde5601ac94e24` |
| `tests/analysis/test_uncertainty.py` | `28ec3096f341af4a9fb0af008fc13a07635dd93e8009538759e970b4a4e06390` |
| `tests/operator_workflow_fixtures.py` | `80025495006c2eb3c8a7c6fcf33990faa8de5156f836c793ba9444155a9063c5` |
| `tests/test_nvidia_operator_workflow.py` | `b2f859d0f0078b54dad4ee4933ac6dc6809e29eb1ec15003518667468d13a5d4` |

### 2.3 Protected Historical Checkpoints (`8/8`)

| Checkpoint File | SHA-256 |
|---|---|
| `configs/nvidia-campaign-v1.toml` | `8c19724fdb20e79bb1918b65eb383486ce46af3ff303bba6bea2075577c62a21` |
| `configs/protocol-v1.toml` | `34fcbdb333fd5b1bb4eeeb62e702931a1bb250c9bb68d5e5373408a2e6dff1c0` |
| `configs/wp2a-mac-pilot-v1.toml` | `1c7c6d6991c0af5529b6d7c704673084f576712ba3458db66621b9d339b282cc` |
| `environment/nvidia/release-assets-v1/manifest.json` | `ae468d4dee39dae357166091bbae0f31d7f909d031c5148b896866ab7c640d1b` |
| `results/derived/mei-v10-mlx-instrumented-v1/manifest.json` | `7e2f2df7bb40d76fde2fec90d5f499436505ca22fb1e85e3c7e7521bc75cd4a6` |
| `results/derived/mei-v10-mlx-instrumented-v1/timing-rows.jsonl` | `aa8d2e4e04d77fe51d39d3a5cac152645a673f27595f52f5f580dbaa79d04194` |
| `results/reports/2026-10-12-v10-engine-residence-diagnostic/predictions.jsonl` | `578475951822057ddf98109de8dfb3af6577bfe573a830eb64d48a0c6bf0a151` |
| `results/reports/2026-10-12-v10-engine-residence-diagnostic/results.json` | `ea31f056da17e148e5d96bc350058ef16f7561620d1082ac5fbe005d3eb3518b` |

---

## 3. Baseline Test Suite Execution

Command: `python3 -m pytest -v -rs -p no:cacheprovider tests/analysis/test_evaluation.py`
Saved log: `.superpowers/sdd/2026-10-27-t11-documentation-output-manuscript-sync/baseline-pytest.log`

| Test File | Collected | Passed | Failed | Skipped |
|---|---:|---:|---:|---:|
| `tests/analysis/test_evaluation.py` | 19 | 19 | 0 | 0 |

---

## 4. Reproduced Pre-T11 Defect Inventory (`T11-D1` through `T11-D9`)

| Defect ID | File & Line Range | Reproduced Pre-T11 Behavior | Target T11 Behavior (`D1`–`D8`) |
|---|---|---|---|
| `T11-D1` | `analysis/main/evaluate.py:2629-2662` | `rq_rows` in `evaluate_final` returns 4 pooled rows (`RQ1`–`RQ4`) across all `final_bundles`, populates `RQ3` (`E4`) and `RQ4` (`E5`) with pooled `E3` numbers even when `E4`/`E5` runs are absent, conflates `E5` `ZERO_SHOT` and `CALIBRATED` transfer into one `RQ4` row, and omits per-stratum single-estimand uncertainty intervals. | In `v3` (`paper1-final-evaluation-report-v3`), emit per-stratum, single-estimand `rq_rows` for `RQ1`, `RQ2`, `RQ3`, `RQ4a` (`E5` `ZERO_SHOT`), and `RQ4b` (`E5` `CALIBRATED`), with explicit `metric_name`, `metric_unit`, `error_estimand`, `error_unit`, `error_interval`, `stratum_id`, `n_clusters`, `n_usable`, `adequacy`, and `flags`, without pooling across strata or averaging CI endpoints (`D1`, `D2`). Preserve `v1`/`v2` `rq_rows` byte-identical. |
| `T11-D2` | `analysis/main/evaluate.py:2935-2993` | `generate_reproducible_tables_and_figures` formats `None` (e.g., censored/insufficient `p99` or unsupported `Q1-state` metrics) as `0.000000` via `float(svc_ev.get(..., 0.0))` or raises `TypeError`, and writes status/label strings without deterministic LaTeX/Markdown/SVG escaping. | In `v3`, format `None`/unsupported cells explicitly as status tokens (`UNSUPPORTED_STATE_CONTRACT`, `NO_STATIONARY_MEAN`, `null`) via `_fmt_num_or_status` and `_fmt_interval_or_status`, and escape all LaTeX, Markdown, and SVG strings (`D3`). Keep `v1`/`v2` output byte-identical. |
| `T11-D3` | `analysis/main/evaluate.py:2836-3134` | `generate_reproducible_tables_and_figures` and `reproduce_package_from_files` overwrite `output_dir` in place without atomic staging, lack an external trust anchor (`expected_report_sha256` or `anchor_receipt_path`), do not verify canonical `report_content_sha256`, and lack explicit reproduction modes (`STRICT_VERIFIED_V3`, `SYNTHETIC_V3_DEMO`, `LEGACY_AUDIT`) or fail-closed `STRICT_VERIFIED_V3_EVIDENCE_KINDS` validation. | Enforce no-overwrite (`FileExistsError`) and atomic sibling staging (`os.replace`), 3 reproduction modes (`STRICT_VERIFIED_V3`, `SYNTHETIC_V3_DEMO`, `LEGACY_AUDIT`), external trust anchors, canonical `report_content_sha256`, fail-closed `STRICT_VERIFIED_V3_EVIDENCE_KINDS = {"EMPIRICAL_GPU_VERIFIED", "QUALIFIED_EMPIRICAL_CAPTURE"}` on primary and calibrated reports, and `reports/nvidia-remediation-v2/{evaluation_report.json,package_manifest.json,SHA256SUMS}` (`D4`, `D5`). |
| `T11-D4` | `analysis/main/evaluate.py:2836-3074` | Deferred T10-`D9` secondary diagnostic residual axes (`input_tokens`, `output_tokens`, `task_class`, and 100-request `arrival_order_window`) are not computed or rendered as descriptive tables. | Compute and render descriptive, non-blocking (`diagnostic_only = True`) residual summaries per stratum along `input_tokens`, `output_tokens` (`[1, 32]`, `[33, 128]`, `[129, 512]`, `>512`), `task_class`, and `arrival_order_window` to `tables/residual_diagnostics.{json,md}` (`D6`). |
| `T11-D5` | `README.md:24-28` | `README.md` stops at `Update 2026-10-23: T5 ACCEPTED_OFFLINE; next is T6` and `Manuscript: not yet started.`, omitting `T6`–`T11` offline remediation and the explicit provenance boundary between exploratory Mac `V10` (`EXPLORATORY_V10_ENGINE_RESIDENCE_ONLY`) and NVIDIA (`PENDING_GPU_CAPTURE`). | Update `README.md` with `T0`–`T11` offline remediation status, exploratory Mac `V10` isolation (`EXPLORATORY_V10_ENGINE_RESIDENCE_ONLY`, `MODEL_CALIBRATION_UNESTABLISHED`), `G0 SAFE_BLOCKED` / `G2`–`G5` `PENDING_GPU_CAPTURE`, and `v3` package reproduction rules. |
| `T11-D6` | `docs/plans/2026-10-13-paper1-nvidia-rental-implementation-plan.md:82-303`, `environment/nvidia/OPERATOR_HANDOFF.md:1-343` | Legacy `2026-10-13` plan retains pre-remediation `[x]` checkboxes without `[REQUIRES_G2_OR_LIVE_GPU]` / `[SCOPED_OFFLINE_ONLY_SEE_T6_T7_T11]` scoping or a `Remediation Traceability Table`, and `OPERATOR_HANDOFF.md` stops at `O13` without documenting post-`O13` local CPU evaluation and `STRICT_VERIFIED_V3` reproduction. | Scope legacy checkboxes and add the `Remediation Traceability Table` (`T0`–`T11`) in the `2026-10-13` plan; append `Post-Copy Offline CPU Evaluation & Table Reproduction Boundary (After O13)` to `OPERATOR_HANDOFF.md` while keeping all 13 `<!-- t7-step: O01..O13 -->` blocks intact (`D8`). |
| `T11-D7` | `manuscript/paper1_ru.tex:28, 123` | Cites stale config SHA-256 `c14cff61c8193d80e76bf797cdb962edf6e8ebe4b07c81ed970f862b10645097` (`c14cff61c819`) instead of `8c19724fdb20e79bb1918b65eb383486ce46af3ff303bba6bea2075577c62a21`. | Replace `c14cff61c819...` with `8c19724fdb20e79bb1918b65eb383486ce46af3ff303bba6bea2075577c62a21` (`8c19724fdb20`) in `manuscript/paper1_ru.tex` (`D7`). |
| `T11-D8` | `manuscript/paper1_ru.tex:78-190` | Calls $\mu_\theta$ the conditional mean link instead of $\eta_m$ with mode-averaged clipped residual RMS $\sigma$ and reference link $m = \exp(\tilde{\eta})$ / $\mu_{\text{ref}} = m\exp(\sigma^2/2)$, uses `\texttt{NoStationaryMean}` instead of `\texttt{NO\_STATIONARY\_MEAN}`, merges `RQ4` into one row, omits `T10` two-stage hierarchical bootstrap (`D6-A2`, `D9`, `D10`), and overclaims readiness in the conclusion. | Synchronize all mathematical definitions, status tokens, `RQ4a`/`RQ4b` split in Table 2, `\PendingGpuCapture{...}` placeholders, and `G0 SAFE_BLOCKED` / `G2`–`G5` pending disclosures in `manuscript/paper1_ru.tex` (`D7`). |
| `T11-D9` | `manuscript/paper1_ru.tex:1-190` | Uses numbered `\section{...}`, lacks `УДК 004.942` and 4-heading structured `Аннотация`/`Abstract`, uses period `.` for Russian decimals and bare math symbols (`<`, `\le`, `\ge`, `=`) in prose, and has monolingual table captions. | Enforce all НТВ ИТМО formatting invariants (`УДК 004.942`, 4-heading `Аннотация`/`Abstract`, unnumbered `\section*{...}`, bilingual `Таблица`/`Table` captions, `(табл.~1)` callouts, braced comma `{,}` decimals, Russian prose comparison words, zero `т.к.`/`т.н.`, 18 verified references), compile cleanly in `$SDD/latex-build`, and visually inspect all rendered PNG pages (`D7`). |
