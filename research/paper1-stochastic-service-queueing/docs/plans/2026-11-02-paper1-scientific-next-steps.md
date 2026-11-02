# Paper 1 — Các bước khoa học và vận hành tiếp theo (Pre-Pilot & Pre-Dev)

Trạng thái: kế hoạch vận hành và nghiên cứu chuẩn hóa theo cấu trúc 3 tác vụ pre-pilot và 3 tác vụ pre-dev.
Không thay đổi frozen study contract hoặc sửa đổi tham số khoa học ngoài phạm vi được phê duyệt.

---

## Phần 1: Ba tác vụ kỹ thuật Pre-Pilot (Trước khi mở GPU Pilot)

Trước khi kích hoạt máy chủ GPU hoặc thực thi chiến dịch chẩn đoán `PILOT_ONLY` (`nvidia-campaign-v2-pilot`), ba tác vụ kỹ thuật bắt buộc phải được hoàn tất và kiểm tra độc lập:

### 1. Tác vụ Pre-Pilot 1 (PP-1) — Đóng gói và xác minh Transfer Bundle v9 Offline
- Đồng bộ hóa toàn diện thư mục tài nguyên `environment/nvidia/release-assets-v1` giữa worktree và repository chính.
- Tạo gói transfer bundle mới `outputs/releases/2026-11-02-transfer-bundle-v9` qua `paper1ctl release-bundle` (tuyệt đối không ghi đè hoặc chỉnh sửa `transfer-bundle-v8`).
- Xác minh offline Layer-1 release descriptor qua `paper1ctl release-check --descriptor-only --offline` trên cả hai bản sao, đảm bảo 81/81 file source được xác nhận toàn vẹn và digest của `transfer-receipt.json` khớp hoàn toàn.

### 2. Tác vụ Pre-Pilot 2 (PP-2) — Quy trình Build Docker Linux/amd64 và Khóa Digest Weights
- RunPod GPU Pod là môi trường container không có Docker daemon (`dockerd`) và không hỗ trợ Docker-in-Docker lồng nhau. Do đó, Docker image `paper1-nvidia-harness:0.1.0` phải được build trên máy chủ Linux/amd64 có Docker daemon và buildx trước khi triển khai.
- Khóa SHA-256 của toàn bộ 8 shard weights (`main7b` và `external3b`) vào `release.json` qua lệnh `prepare-operator-inputs.py lock-weights --download`. **Thao tác này bắt buộc phải diễn ra trước khi build image**, vì thay đổi `release.json` sẽ làm vô hiệu hóa receipt build nếu làm ngược lại.
- Thực thi `environment/nvidia/build-release.sh --out-dir /workspace/nvidia-build --receipt-out /workspace/release-build-receipt.json`, thu được receipt Layer-2.
- Đưa image lên registry / container runtime và đặt `release-build-receipt.json` vào `/workspace/release-build-receipt.json` trên persistent volume của pod.
- Chạy `paper1ctl prepare-assets --require-full-weights` và xác minh Gate `G2` qua `paper1ctl release-check --receipt /workspace/release-build-receipt.json --require-full-weights --asset-root /workspace/models/qwen2.5-v1 --offline`.

### 3. Tác vụ Pre-Pilot 3 (PP-3) — Preflight Qualification thu thập chứng cứ thực trên Linux
- Khởi tạo thư mục campaign qua `prepare-operator-inputs.py init-campaign` cho `nvidia-campaign-v2-pilot`.
- Chạy `paper1ctl preflight`, kích hoạt bộ thu thập chứng cứ thực trên Linux trong `nvidia_qualification.py`:
  - Đọc RAM thực từ `/proc/meminfo` và tôn trọng giới hạn cgroup v1 (`memory.limit_in_bytes`) / cgroup v2 (`memory.max`).
  - Đọc vCPU từ `os.sched_getaffinity` và hạn mức cgroup CFS quota/period (`cpu.max`).
  - Kiểm tra dung lượng lưu trữ còn trống $\ge 100\text{ GB}$ trên mount point thực `/workspace` (thay vì root container).
  - Quét cổng TCP đang lắng nghe từ `/proc/net/tcp` và `/proc/net/tcp6` (state `0A`), loại bỏ hoàn toàn fallback port 22 giả định.
  - Quét process GPU lạ qua `nvidia-smi` với cơ chế xử lý container PID namespace và quyền hạn quan sát.
  - Kiểm tra file `REVISION` của model trên đĩa khớp mã hash release đã ghim, từ chối mọi symlink.
  - Tuyệt đối không tổng hợp (synthesize) phần cứng, bộ nhớ GPU hoặc digest image giả mạo khi thiếu chứng cứ.

---

## Phần 2: Ba tác vụ quyết định khoa học Pre-Dev (Sau Pilot, trước Development)

Sau khi hoàn tất thu thập pilot `PILOT_ONLY` (`30` run, `6.300` completions mục tiêu) và kiểm tra audit dữ liệu trên Mac, hệ thống **bắt buộc dừng lại**. Không được mở chiến dịch `DEVELOPMENT` (`135` run, `318.000` completions) cho đến khi 3 tác vụ khoa học sau được phê duyệt:

### 1. Tác vụ Pre-Dev 1 (PD-1) — Hoàn tất bảng so sánh có hệ thống với Prior Art
Xây dựng ma trận đối chiếu chi tiết giữa Paper 1 và các công trình liên quan trực tiếp:
- **Yang–Jiao–Xu (WiOpt 2024)**: mô hình hàng đợi ngẫu nhiên mức request dưới continuous batching.
- **Vidur (MLSys 2024)**: mô phỏng thực thi độ trung thực cao dựa trên profiling toán tử.
- **LLMServingSim (IISWC 2024)**: mô phỏng chu kỳ và giai đoạn phục vụ prefill/decode.
- **Proxy sequence-length prediction (2024)**: dự đoán chiều dài chuỗi sinh sớm.
- **Ramani–Tantawi (preprint 2026)**: xấp xỉ hàng đợi fluid và diffusion cho LLM.
- **GAUSS (preprint 2026)**: lập lịch ưu tiên và cam kết SLA cho serving.

Bảng đối chiếu phải làm rõ: ranh giới thông tin đầu vào (biết prompt length, chưa biết output length), mức độ trừu tượng hàng đợi, đánh giá phân phối xác suất tail ($p_{99}$) thay vì chỉ mean, và chi phí hiệu chuẩn thực nghiệm.

### 2. Tác vụ Pre-Dev 2 (PD-2) — Xác thực Workload và giao thức Prompt Identity
- Đo lường thực tế từ pilot về phân bố độ dài token ($N$), tỷ lệ kết thúc tự nhiên (`NATURAL_EOS`), và tỷ lệ chạm ngưỡng cắt (`max_tokens`).
- Quyết định phương án: giữ nguyên workload tổng hợp kiểm soát cao cho toàn bộ nghiên cứu, hay bổ sung nhánh natural prompts (từ ShareGPT / LMSYS).
- Nếu bổ sung natural prompts: bắt buộc xác định rõ nguồn/license, loại bỏ prompt trùng lặp, và áp dụng chia tách theo **danh tính prompt (prompt identity isolation)** hoàn toàn độc lập giữa các tập TRAIN, SELECTION, và FINAL trước khi đóng băng mô hình.

### 3. Tác vụ Pre-Dev 3 (PD-3) — Độ chính xác thống kê, Cỡ mẫu Tail (p99) và Phạm vi RQ4b
- Đánh giá biến thiên giữa các run (run-to-run variation) và mức độ tự tương quan nội tại trong từng run từ dữ liệu pilot.
- Kiểm tra cỡ mẫu hiệu dụng (Effective Sample Size - ESS) và sai số Monte Carlo riêng biệt cho phân vị đuôi $p_{99}$ tại tải cao (`OPEN-DEV:RHO092` từ `500` mẫu pilot lên `10.000` mẫu hợp đồng).
- Chốt cỡ mẫu chính thức cho `DEVELOPMENT` và xác nhận liệu bài toán `RQ4b` (đánh giá chuyển giao trên model thứ hai `external3b`) có cần mở tập `DEVELOPMENT` riêng hay tiếp tục hoãn lại sau luận án.
