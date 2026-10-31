# Báo cáo Triển khai & Nghiệm thu Offline Task T8 (`t8-implementation-report.md`)

> Bản bàn giao R2 được giữ để truy vết. Trạng thái nghiệm thu, hash và kết quả
> kiểm chứng hiện hành: [closeout T8](t8-closeout-2026-10-26.md).

- **Ngày:** 2026-10-26
- **Phạm vi:** Task T8 (`T8.0`–`T8.6`, offline: Model Freeze Integrity and Distribution-Correct CRPS — `R02` + `R03`)
- **Tài liệu quy chiếu:** [`docs/plans/2026-10-26-t8-model-freeze-crps-implementation-plan.md`](../../../docs/plans/2026-10-26-t8-model-freeze-crps-implementation-plan.md)
- **Trạng thái Gate:** `T8_OFFLINE_READY_FOR_EXTERNAL_REVIEW`, `G0 SAFE_BLOCKED`, `G2` pending, `T9`/`T10` pending

---

## 1. Tóm tắt Thay đổi theo Từng Bước (`T8.0`–`T8.6`)

### `T8.0` — Baseline Snapshot & Counterexample Lock
- Lưu bản sao nguyên trạng trước `T8` của toàn bộ tệp nằm trong phạm vi tại `/Users/quangtuan/Workspace/University/PhD/.worktrees/paper1-wp0-wp1/.superpowers/sdd/2026-10-26-t8-model-freeze-crps/baseline-files/` và ghi nhận SHA-256 tại `baseline-sha256.json`.
- Lập biên bản [`t8-baseline.md`](t8-baseline.md) khóa các phản ví dụ `R02` (sửa `weights_fixed` / `dispersion` / `winning_family` / `feature_means` mà không bị phát hiện trước khi đọc `FINAL`) và `R03` (`crps_from_cdf` cắt cụt ở $\max(2y, 4)$ trả về $\approx 3{,}005$ thay vì $99$).

### `T8.1` — Canonical `paper1-frozen-model-manifest-v2` & Independent Freeze Anchor (`R02`)
- Trong [`analysis/main/service_model.py`](../../../analysis/main/service_model.py):
  - Triển khai `model_manifest_payload(manifest: ModelManifest) -> dict[str, object]`, `_canonical_json_bytes`, `freeze_models`, `write_frozen_model_bundle`, `load_frozen_model_bundle`, và `verify_model_manifest`.
  - Chuẩn hóa JSON nghiêm ngặt (`sort_keys=True`, `separators=(",", ":")`, `allow_nan=False`, từ chối `bool` ở trường số, từ chối `NaN`/`Inf`, chuẩn hóa `-0.0` thành `0.0`, từ chối khóa JSON trùng lặp).
  - Ràng buộc đầy đủ vào `manifest_sha256`: `winning_family`, `service_model` (`weights_fixed`, `weights_natural`, `dispersion`, `empirical_samples`, `uses_q_adm`, `task_classes`, `contract`), `length_model` (`weights`, `feature_means`, `feature_stds`, `task_classes`, `converged`, `iterations >= 0`, `contract`), `selection_report` (`winning_model`, `mean_crps_by_family`, `per_run_crps_by_family`, `candidate_failures`, `candidate_order`, `scoring_mode`, `crps_policy`, `crps_implementation_version`, `numerical_diagnostics_by_family`, `tie_break_policy`, `aggregation_policy`), và `freeze_context` (`feature_policy`, `selection_provenance`, `source_file_digests`, `dependency_lock_sha256`, `evaluation_policy`, `s0_identity`, `crps_policy`).
  - Xuất bản nguyên tử (`write_frozen_model_bundle`) gồm `manifest.json` và `freeze-receipt.json` (`paper1-model-freeze-receipt-v1`) bằng `O_CREAT | O_EXCL` và `_rename_no_replace`, không theo symlink.

### `T8.2` — Fail-Closed Verification Before Touching `FINAL` (`R02`)
- Trong [`analysis/main/evaluate.py`](../../../analysis/main/evaluate.py):
  - `evaluate_final` bắt buộc nhận `expected_manifest_sha256` từ neo độc lập.
  - Xác minh `verify_model_manifest(frozen_manifest, expected_manifest_sha256, repo_root=repo_root)` và kiểm tra khớp `deadlines` với `evaluation_policy["deadlines_s"]` **trước khi duyệt bất kỳ bản ghi nào trong `final_bundles`** (`UnreadableFinal` không bao giờ bị chạm khi manifest/model/anchor/source bị giả mạo).
  - `evaluate_final_from_files` xác minh toàn bộ receipt + manifest + live source digests trước khi mở bất kỳ tệp `final_paths` nào.

### `T8.3` & `T8.4` — Distribution-Correct CRPS & Online Mixture Scoring (`R03`)
- Thêm [`analysis/main/probability_scores.py`](../../../analysis/main/probability_scores.py):
  - Công thức đóng chính xác cho `point`, `empirical` ($O(m \log m)$ qua thống kê thứ tự), `lognormal`, `gamma` (qua hàm gamma không đầy đủ chuẩn hóa $P(a, x), Q(a, x)$ chuỗi hội tụ + phân số liên tục Lentz), và `weibull`.
  - `crps_mixture` và `online_mixture_components` marginalize qua toàn bộ PMF độ dài sinh đã cắt ngọn $p_N = \Pr(N \mid x, z, M)$ (`pmf(length_model, x, z, M)`) cho `NATURAL_EOS`, sử dụng Adaptive Simpson kết hợp chặn phần dư đuôi giải tích $B(U) = \sum_N p_N \mathbb{E}[X_N \mathbf{1}\{X_N > U\}]$ và kiểm định `total_err <= eps_target`.
  - `crps_from_cdf` bắt buộc hợp đồng đuôi tường minh (`support_upper_s` hoặc `tail_first_moment_bound`), raise `UnsupportedTailContractError` nếu thiếu hợp đồng đuôi hoặc `CrpsNumericalError` nếu không hội tụ.
  - `select_service_family` trong [`analysis/main/service_model.py`](../../../analysis/main/service_model.py) dùng bộ tính điểm CRPS mới và fail-closed nếu bất kỳ họ ứng viên nào gặp lỗi số học (`CrpsNumericalError`), không bỏ qua âm thầm.

### `T8.5` & `T8.6` — Test Suite, Release Inventory, Independent Review (Round 1 & Round 2) & Replayable Diff
- Đăng ký `"analysis/main/probability_scores.py"` vào `REQUIRED_RELEASE_SOURCE_FILES` trong [`src/paper1/nvidia_release.py`](../../../src/paper1/nvidia_release.py) và tái tạo [`environment/nvidia/release.json`](../../../environment/nvidia/release.json).
- Khắc phục triệt để 4 điểm `P2` và 1 điểm `P3` từ vòng review độc lập thứ nhất (`P2-1` đồng bộ `ordered_length_features` / `cap_semantics` / `task_class_aliases` với `length_model.py`; `P2-2` cho phép `iterations=0` khi `fit_length` chạy trên dữ liệu chỉ có `FIXED_LENGTH`; `P2-3` chuẩn hóa `-0.0` thành `0.0`; `P2-4` cập nhật đầy đủ `t8-*` reports và `progress.md`; `P3-1` từ chối số thực không nguyên cho `N` và `M`).

---

## 2. Bảng Kiểm kê Tệp và SHA-256 (`final-sha256.json`)

| Tệp | SHA-256 Trước `T8` (Baseline) | SHA-256 Sau `T8` (Round 2) | Ghi chú |
| --- | --- | --- | --- |
| [`analysis/main/service_model.py`](../../../analysis/main/service_model.py) | `55a18e283438657df9de93afa8791c3d4bc940fa3687f18e6a4cb9f782dff17f` | `0bf109bbc32a681220531dd3075bfc400f38b5f21f4ac1aa411829f11174af5b` | Manifest v2, freeze bundle, selection CRPS |
| [`analysis/main/probability_scores.py`](../../../analysis/main/probability_scores.py) | *(mới)* | `5b26666900f5ff754295522b54da589609fd60f82f801432a2bdec7b27d7a2b3` | Closed-form & mixture CRPS |
| [`analysis/main/evaluate.py`](../../../analysis/main/evaluate.py) | `f6b255b2d8015fc361bfeb780b4bc51fb86d5f7771c6d0f636308daac6b26fcc` | `955c089f55f285ddcd38703cc8fdfe1827ad5280e446d9e1e401b598a1501444` | Pre-FINAL verification & distribution CRPS |
| [`tests/analysis/test_service_models.py`](../../../tests/analysis/test_service_models.py) | `1e1063fe43f68c76b1cabaee40fb90e487884f0f684d64155f2d11c956e46259` | `896e43bd9c6f8c5fa18b9da9d510258df4a0a2aeec35efba837cc196cab2345f` | Tamper matrix, selection & Round 2 tests |
| [`tests/analysis/test_probability_scores.py`](../../../tests/analysis/test_probability_scores.py) | *(mới)* | `0259df8a5524469fbc10eb6b43c7de7d78c56ec360b4584c417ad149b6d8b662` | Oracles, mixtures, tail bounds |
| [`tests/analysis/test_evaluation.py`](../../../tests/analysis/test_evaluation.py) | `64d4790b4dda6aa6065f5f293bcd0e9d0b12299828abe634c75d2f46f10eca9a` | `7a8f5783acb3991019a8ff2764411ae7712a7790857bf4ce43742d1c23a35ee9` | Pre-FINAL gate & CRPS integration tests |
| [`tests/analysis/t8_fixtures.py`](../../../tests/analysis/t8_fixtures.py) | *(mới)* | `96967cda7266a64bf4891585086c97f270544428598eb225ba8504890ea4efd7` | Oracles & synthetic fixtures |
| [`src/paper1/nvidia_release.py`](../../../src/paper1/nvidia_release.py) | `ebc0eadc59505cd2893bc4fbc90ce72810401a3a771c036987758cc8d26a39a1` | `8791c801b4a3cef98d2d188f998917509bdc85ed4a6d62e5beebfa2a4aaa8ccc` | Thêm `analysis/main/probability_scores.py` |
| [`environment/nvidia/release.json`](../../../environment/nvidia/release.json) | `f363753dfd65dc91d3ec1d625f8339dcfbec0f734df95da8bcc8d83dae902549` | `7958fe99cdbda8b5a0f4efdad56650e40eba3b966ceb08a3e2d8aade95cab97d` | `verified_file_count = 76` |
| [`docs/plans/2026-10-16-paper1-nvidia-review-remediation-plan.md`](../../../docs/plans/2026-10-16-paper1-nvidia-review-remediation-plan.md) | `7f0e2a8e0f80b9b1a8b0a97f4e72b54154ec37519551e4b6e18d6a8e461f1aaa` | `7d5dc9d89adfff0488bb2fb37754009d737c5aedcbe80a07070ba39ac693f97c` | Cập nhật trạng thái `T8` |
| [`analysis/main/length_model.py`](../../../analysis/main/length_model.py) | `51aafdfd7760662f7cd5f0bacc572deb21afe2dbacd082e271a66671ef150ed8` | `51aafdfd7760662f7cd5f0bacc572deb21afe2dbacd082e271a66671ef150ed8` | Read-only (không đổi) |
| [`analysis/main/queue_models.py`](../../../analysis/main/queue_models.py) | `60ea2aa21e57274354aeadf040c734b195914266c1a2532a2b2a7656de2a412a` | `60ea2aa21e57274354aeadf040c734b195914266c1a2532a2b2a7656de2a412a` | Read-only (không đổi) |

- **Diff toàn bộ nhiệm vụ (`task-t8-model-freeze-crps.diff`):**
  - Đường dẫn: `/Users/quangtuan/Workspace/University/PhD/.worktrees/paper1-wp0-wp1/.superpowers/sdd/2026-10-26-t8-model-freeze-crps/task-t8-model-freeze-crps.diff`
  - SHA-256: `de9aed8b67c65049439bca261f7e34723f83e014a04180a5798f0341e3a1caab` (`221201` bytes, đã kiểm chứng replay khớp 100% trên thư mục sạch từ `baseline-files/`).
- **Diff delta Round 1 $\to$ Round 2 (`task-t8-r1-to-r2.diff`):**
  - Đường dẫn: `/Users/quangtuan/Workspace/University/PhD/.worktrees/paper1-wp0-wp1/.superpowers/sdd/2026-10-26-t8-model-freeze-crps/task-t8-r1-to-r2.diff`
  - SHA-256: `15553c9c6e7cfd397dcda7313d9a97d00565aaac41c637500a12632d432b2147` (`11860` bytes, đã kiểm chứng replay khớp 100% từ `reviewed-r1-files/`).

---

## 3. Kết quả Chạy Kiểm thử & Kiểm chứng

1. `PYTHONDONTWRITEBYTECODE=1 .venv/bin/pytest -q -rs -p no:cacheprovider tests/analysis/test_probability_scores.py` $\to$ **`8 passed`** (`0 failed`, `0 skipped`).
2. `PYTHONDONTWRITEBYTECODE=1 .venv/bin/pytest -q -rs -p no:cacheprovider tests/analysis` $\to$ **`31 passed`** (`0 failed`, `0 skipped`).
3. `PYTHONDONTWRITEBYTECODE=1 .venv/bin/pytest -q -rs -p no:cacheprovider tests/test_nvidia_release.py tests/test_nvidia_release_integration.py tests/test_nvidia_operator_workflow.py` $\to$ **`76 passed`** (`0 failed`, `0 skipped`).
4. `PYTHONDONTWRITEBYTECODE=1 bash environment/nvidia/build-release.sh --verify-context-only` $\to$ **`descriptor_verified: true`**, `verified_file_count: 76`, exit `0`.
5. `.venv/bin/ruff check --no-cache ...` & `git diff --check` $\to$ **`All checks passed!`** (exit `0`).
6. **8/8 checkpoint lịch sử** trong `docs/decisions/2026-10-16-nvidia-remediation-baseline.md` khớp 100% SHA-256.
