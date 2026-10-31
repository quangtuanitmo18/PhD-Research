# Báo cáo Di trú Manifest v1 $\to$ v2 và Giới hạn Phạm vi Task T8 (`t8-migration-and-limitations.md`)

- **Ngày:** 2026-10-26
- **Phạm vi:** Task T8 (`T8.0`–`T8.6`, offline: Model Freeze Integrity & Distribution-Correct CRPS)
- **Trạng thái Gate:** `G0 SAFE_BLOCKED`, `G2` pending, `T9`/`T10` pending

---

## 1. Chính sách Di trú `paper1-model-manifest-v1` $\to$ `paper1-model-manifest-v2` (`R02`)

1. **Không nâng cấp ngầm (No Silent Upgrade) và Không tái sử dụng kết quả đánh giá cũ:**
   - Mọi manifest mang `schema_version = "paper1-model-manifest-v1"` đều thiếu ràng buộc đầy đủ lên tham số mô hình, tiền xử lý `LengthModel`, danh tính `S0`, chính sách tính điểm CRPS, đơn vị thời gian và mã nguồn phân tích.
   - Hàm [`verify_model_manifest`](../../../analysis/main/service_model.py) và [`evaluate_final`](../../../analysis/main/evaluate.py) từ chối ngay lập tức mọi manifest `v1` bằng ngoại lệ `LegacyManifestError` **trước khi chạm vào bất kỳ phần tử nào của `final_records`**.
2. **Kiểm toán chỉ đọc (Audit-Only Inspection):**
   - Hàm [`inspect_legacy_model_manifest_for_audit`](../../../analysis/main/service_model.py) cho phép đọc manifest `v1` phục vụ đối chiếu lịch sử và luôn gắn cờ cố định:
     - `audit_only = True`
     - `promotable_to_final = False`
     - `legacy_reason = "LEGACY_V1_MANIFEST_MISSING_CANONICAL_PARAMETER_AND_POLICY_BINDINGS"`
3. **Neo bất biến độc lập (Independent Freeze Anchor Receipt):**
   - Khi đóng băng mô hình bằng [`write_model_freeze_bundle`](../../../analysis/main/service_model.py), hệ thống tạo đồng thời hai tệp độc lập có kiểm tra `O_CREAT | O_EXCL` (không ghi đè, không theo symlink):
     - `model-manifest-v2.json`
     - `model-freeze-anchor.json` (`schema_version = "paper1-model-freeze-anchor-v2"`, lưu `expected_manifest_sha256`, `winning_family`, `source_code_sha256`, `selection_split_sha256`, `train_split_sha256`).
   - Khi gọi [`evaluate_final`](../../../analysis/main/evaluate.py), caller bắt buộc phải truyền `expected_manifest_sha256` hoặc `freeze_anchor_path`. Nếu kẻ tấn công hoặc lỗi phần mềm sửa bất kỳ tham số nào trong `manifest` và đồng thời tự tính lại `manifest.manifest_sha256`, phép đối chiếu với `expected_manifest_sha256` từ neo độc lập vẫn phát hiện và chặn đứng trước khi đọc `FINAL`.

---

## 2. Ranh giới Phạm vi giữa `T8` và `T9` / `T10` / `G0` / `G2`

1. **`T9` (Moments dịch vụ giải tích và tách các baseline hàng đợi `Q0` / `Q1-serial` / `Q1-state`):**
   - Trong `T8`, [`analysis/main/queue_models.py`](../../../analysis/main/queue_models.py) và [`analysis/main/length_model.py`](../../../analysis/main/length_model.py) được giữ **nguyên vẹn 100% theo byte** (SHA-256 không đổi so với baseline).
   - Báo cáo [`EvaluationReport`](../../../analysis/main/evaluate.py) xuất trường tường minh `validation_scope`:
     - `crps_and_freeze_status = "VALIDATED_T8"`
     - `queue_validation_status = "PENDING_T9"`
     - `uncertainty_validation_status = "PENDING_T10"`
     - `scientific_acceptance = False`
2. **`T10` (Hierarchical bootstrap theo run $\to$ block và cổng adequacy):**
   - Cách lấy mẫu bootstrap phân cấp toàn run và kiểm định độ rộng khoảng tin cậy cho `FINAL` thuộc phạm vi `T10`, chưa được tuyên bố nghiệm thu khoa học ở `T8`.
3. **Trạng thái Gate vận hành (`G0 SAFE_BLOCKED`, `G2` pending):**
   - Toàn bộ kiểm thử `T8` sử dụng dữ liệu tổng hợp `OFFLINE_SYNTHETIC`.
   - Chưa đọc hay mở niêm phong bất kỳ dữ liệu `FINAL` / `sealed-final` thực nghiệm nào.
   - Chưa chạy Docker daemon build, chưa tải trọng số mô hình thật, chưa thuê hay chạy GPU NVIDIA.
