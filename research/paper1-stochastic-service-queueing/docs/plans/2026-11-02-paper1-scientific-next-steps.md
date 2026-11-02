# Paper 1 — Các quyết định khoa học trước chiến dịch chính

Trạng thái: kế hoạch cần chốt sau pilot, không phải amendment đã được phê duyệt.
Không thay đổi code, contract, cỡ mẫu hoặc đề tài luận án ở bước này.

## 1. Đóng góp cần kiểm chứng

Định vị ứng viên: đánh giá độ chính xác và ranh giới áp dụng của các mô hình xác
suất mức request dưới continuous batching. Đây là giả thuyết đóng góp, chưa phải
kết luận novelty hoặc lời hứa xuất bản.

- [ ] So sánh token-only, unconditional, token+admission state, oracle/online tại cùng ranh giới thông tin.
- [ ] Tách service-fit error, output-length uncertainty và queue-abstraction error.
- [ ] Định lượng sai số và chi phí calibration/simulation; không chỉ báo model thắng.
- [ ] Kiểm tra chuyển tải closed-loop → Poisson → bursty, giữ đúng vùng hỗ trợ.

## 2. Bảng prior art cần hoàn tất

Lập bảng: paper/version/venue → dữ liệu profiling → mô hình service/queue → thông tin
đầu vào biết khi nào → mean/tail/CDF/deadline → validation/chi phí → khác biệt có thể
kiểm chứng của Paper 1. Các đầu mối đã xác minh tồn tại trong lượt tra cứu trước:

- Yang–Jiao–Xu, WiOpt 2024: https://arxiv.org/abs/2407.05347
- Vidur, MLSys 2024: https://arxiv.org/abs/2405.05465
- LLMServingSim, IISWC 2024: https://arxiv.org/abs/2408.05499
- Proxy sequence-length prediction, 2024: https://arxiv.org/abs/2404.08509
- Ramani–Tantawi, preprint 2026: https://arxiv.org/abs/2609.20957
- GAUSS, preprint 2026: https://arxiv.org/abs/2610.37989

Đây là danh sách để đối chiếu toàn văn, không phải systematic search đầy đủ.
Không dùng “có tail/CDF” hoặc “token + queueing” đơn lẻ làm novelty. Không tuyên bố
paper khác thiếu một phương pháp khi chưa kiểm tra đúng phiên bản toàn văn.

## 3. Workload validity

Giữ synthetic workload cho kiểm soát cơ chế và instrumentation. Trước main, quyết
định có bổ sung natural prompts hay giới hạn claim vào workload kiểm soát:

- Nếu thêm: ghi nguồn/license, số prompt duy nhất, task/length coverage, split theo
  prompt identity và cách loại trùng; không chia các bản sao của cùng prompt qua splits.
- Nếu chỉ test prompt thực sau khi fit synthetic: gọi rõ là workload-shift/zero-shot
  validation. Nếu cần fit trên prompt thực: dành DEVELOPMENT độc lập trước FINAL.
- Pilot đo N, finish reason, tỷ lệ chạm cap và biến thiên theo prompt. Không suy ra
  đa dạng output chỉ từ số requests hoặc temperature.

## 4. Precision và phạm vi

- [ ] Kiểm tra biến thiên giữa run và phụ thuộc trong run trên pilot.
- [ ] Chốt cỡ mẫu theo mục tiêu ước lượng; 2.000/10.000 là contract hiện tại, không bảo đảm CI đủ hẹp.
- [ ] Không dùng một ESS chung thay cho kiểm tra precision riêng của p99.
- [ ] RQ4b vẫn hoãn khi chưa có external3b DEVELOPMENT; không fit trên E5 FINAL.
- [ ] Nếu cần thay mẫu/workload, viết amendment và cập nhật manifest/traceability/bundle trước main.

Pilot kỹ thuật không cần chờ tất cả mục trên hoàn tất. Chiến dịch chính cần phạm vi
đã khóa và kết quả pilot đủ để quyết định có tiếp tục hay không. Việc chọn tạp chí
và kiểm tra active indexing là bước riêng; chưa xác nhận venue/quartile trong tài liệu này.
