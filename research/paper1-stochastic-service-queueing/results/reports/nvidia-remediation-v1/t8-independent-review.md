# Báo cáo Kiểm toán Độc lập Task T8 (`t8-independent-review.md`)

> Hồ sơ R1/R2 lịch sử. Review ngoài phát hiện hai điểm còn lại, sau đó người dùng
> cho phép sửa giới hạn. Kết quả hiện hành nằm trong [closeout T8](t8-closeout-2026-10-26.md).

- **Ngày:** 2026-10-26
- **Reviewer:** `Task T8 Independent Code and Math Reviewer` (`research` subagent, Conversation ID: `2702440d-77cf-4a35-a074-1f94671eeb93`)
- **Phạm vi:** Task T8 (`T8.0`–`T8.6`, offline: Model Freeze Integrity and Distribution-Correct CRPS — `R02` + `R03`)

---

## Vòng 1 — Kiểm toán Toàn bộ Diff (`task-t8-model-freeze-crps.diff`)

### Kết quả Tuân thủ Đặc tả & Toán học
- **Critical (`P1`):** `0` lỗi.
  - Xác nhận đầy đủ `paper1-frozen-model-manifest-v2`, kiểm tra đồng nhất `winning_family` / `winning_model` / `service_model`, ràng buộc đầy đủ mọi tham số của `ServiceModel`, `LengthModel`, `SelectionReport`, `FreezeContext`, và neo bất biến độc lập `freeze-receipt.json` trước khi chạm hoặc mở bất kỳ dữ liệu `FINAL` nào.
  - Xác nhận công thức đóng CRPS cho `point`, `empirical` ($O(m \log m)$), `lognormal`, `gamma` ($P(k, x) - Q(k, x)$), `weibull`, tích phân hỗn hợp online `crps_mixture` với chặn phần dư đuôi giải tích $B(U)$, và `crps_from_cdf` fail-closed.
  - Xác nhận giữ nguyên byte-for-byte `analysis/main/length_model.py`, `analysis/main/queue_models.py`, và 8/8 checkpoint lịch sử.
- **Important (`P2`) & Minor (`P3`) phát hiện ở Vòng 1:**
  1. **`[P2-1]` (`analysis/main/service_model.py:82-89, 917-934, 947`):** Đồng bộ `ordered_length_features`, `length_weight_order`, `cap_semantics`, và `_TASK_CLASS_ALIASES` trong `build_default_feature_policy` khớp chính xác với `analysis/main/length_model.py`.
  2. **`[P2-2]` (`analysis/main/service_model.py:1051, 1115`):** Cho phép `minimum=0` cho `length_model.iterations` để hỗ trợ đóng băng `LengthModel` được huấn luyện trên tập chỉ có `FIXED_LENGTH` (`iterations=0, converged=True`).
  3. **`[P2-3]` (`analysis/main/service_model.py:160-166, 183-185`, `analysis/main/probability_scores.py:35-42`):** Chuẩn hóa `-0.0` thành `0.0` trong các hàm kiểm tra số thực và chuẩn hóa JSON.
  4. **`[P2-4]`:** Hoàn thiện bộ báo cáo `results/reports/nvidia-remediation-v1/t8-*` và cập nhật `.superpowers/sdd/2026-10-26-t8-model-freeze-crps/progress.md`.
  5. **`[P3-1]` (`analysis/main/service_model.py:477-483, 533-539`):** Từ chối số thực không nguyên (`float`) cho `N` và `M` trong `service_distribution_spec` và `online_mixture_components`.

---

## Vòng 2 — Kiểm toán Delta (`task-t8-r1-to-r2.diff`)

- **Diff kiểm toán:** [`task-t8-r1-to-r2.diff`](file:///Users/quangtuan/Workspace/University/PhD/.worktrees/paper1-wp0-wp1/.superpowers/sdd/2026-10-26-t8-model-freeze-crps/task-t8-r1-to-r2.diff) (`SHA-256: 15553c9c6e7cfd397dcda7313d9a97d00565aaac41c637500a12632d432b2147`)
- **Kết quả kiểm tra từng hạng mục Vòng 1:**
  - ✅ **`[P2-1]`:** `_TASK_CLASS_ALIASES` và `build_default_feature_policy` (`ordered_length_features`, `length_weight_order`, `cap_semantics`) tại `analysis/main/service_model.py:82-86, 895-938` khớp 100% với `analysis/main/length_model.py:102-119, 126, 213-248`.
  - ✅ **`[P2-2]`:** `_length_model_to_payload` và `_length_model_from_payload` tại `analysis/main/service_model.py:1040, 1104` cho phép `minimum=0` đối với `iterations`, hỗ trợ đóng băng và xác minh mô hình `LengthModel(iterations=0, converged=True)` từ dữ liệu chỉ có `FIXED_LENGTH`.
  - ✅ **`[P2-3]`:** `_require_finite_float` (`analysis/main/probability_scores.py:42`), `_require_strict_float` và `_deep_normalize_json_value` (`analysis/main/service_model.py:163, 182-183`) chuẩn hóa `-0.0` thành `0.0`, bảo đảm byte JSON chuẩn hóa và `manifest_sha256` đồng nhất tuyệt đối giữa `-0.0` và `+0.0`.
  - ✅ **`[P2-4]`:** Toàn bộ bộ báo cáo `results/reports/nvidia-remediation-v1/t8-*`, `.superpowers/sdd/2026-10-26-t8-model-freeze-crps/progress.md`, và `environment/nvidia/release.json` (`SHA-256: 7958fe99cdbda8b5a0f4efdad56650e40eba3b966ceb08a3e2d8aade95cab97d`, `build_code_sha256: 448b17e2adab37bbe9a2854dc11a32d84cbd20282434d3f11fece17f127ca2c0`) đồng bộ với `final-sha256.json`.
  - ✅ **`[P3-1]`:** `service_distribution_spec` và `online_mixture_components` (`analysis/main/service_model.py:475, 526`) từ chối số thực không nguyên (`float`) đối với `N` và `M`.
  - ✅ **Regression test & non-regression:** `test_t8_round2_feature_policy_zero_iterations_negative_zero_and_strict_int_guards` (`tests/analysis/test_service_models.py:485-556`) pass; toàn bộ `tests/analysis` đạt `31 passed`; `ruff check --no-cache` sạch; `analysis/main/length_model.py`, `analysis/main/queue_models.py` và 8/8 checkpoint lịch sử giữ nguyên 100%.

### Kết luận Cuối cùng (Final Verdict)
- **Critical (`P1`):** `0`
- **Important (`P2`):** `0`
- **Minor (`P3`):** `0`
- **Verdict:** **`Approved`** (`T8_OFFLINE_READY_FOR_EXTERNAL_REVIEW`)
