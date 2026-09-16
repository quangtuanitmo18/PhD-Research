# Gói duyệt Gate 3 — Nền tảng khái niệm

**Ngày hoàn thành gói:** 2026-08-29  
**Trạng thái:** đã được người dùng phê duyệt ngày 2026-08-29  
**Phạm vi quyết định:** Introduction, measurement boundary, thuật ngữ và mô hình khái niệm; chưa tổng hợp toàn bộ service/queueing literature và chưa tuyên bố novelty.

## 1. Những nội dung đã chuẩn hóa

- Đơn vị phân tích là một request tại server-side boundary; network/client latency chỉ được đưa vào khi nguồn nói rõ.
- Tách arrival, waiting, execution, transfer/migration và orchestration overhead.
- Tách prefill khỏi decode; định nghĩa TTFT, TBT, TPOT và completion time, kể cả trường hợp TPOT không xác định khi chỉ có một output token.
- Phân biệt intrinsic service demand với realized service time trong batching, contention và resource state.
- Continuous batching được mô tả bằng active batch thay đổi theo thời gian; không mặc định các request độc lập.
- Resource state tối thiểu gồm normal, degraded, recovering và down; tập trạng thái này không tự động biện minh cho CTMC.
- Deadline reliability kết hợp system success và timeliness, nhưng loại semantic correctness khỏi system reliability.

## 2. Bằng chứng toàn văn đã dùng

| ID | Nguồn | Mức kiểm tra | Vai trò |
|---|---|---|---|
| P0122 | PagedAttention / vLLM, SOSP 2023 | Toàn văn, A | prefill/decode, KV-cache, iteration-level batching |
| P0307 | Sarathi-Serve | Toàn văn, B | TTFT/TBT, chunked prefill, batching interference |
| P0112 | DistServe | Toàn văn, B | TTFT/TPOT, disaggregation, transfer, goodput |
| P0070 | BurstGPT | Toàn văn, B | workload burstiness, token-length distributions |
| P0013 | Queueing with variable token length | Toàn văn, B | M/G/1 assumptions và output-dependent service time |
| P0355 | Богатырев, «Теория надежности» | Một phần, C | dependability, degradation, recovery, timeliness |
| P0366 | Плескунов, «Теория массового обслуживания» | Một phần, C | request, stream, queue, discipline, time metrics |

Hai giáo trình Nga là bản scan; các trang cần dùng đã được OCR và đối chiếu trực tiếp. Chúng là bằng chứng phương pháp nền, không phải bằng chứng thực nghiệm về LLM.

## 3. Kiểm toán claim và công thức

- `claim-ledger.csv` có 11 claim đã kiểm tra: không có claim novelty hoặc research gap.
- `formula-ledger.csv` phân loại 9 định nghĩa/công thức thành `STANDARD_CITED`, `ADAPTED_CITED`, `REVIEW_DEFINITION` hoặc `REVIEW_MODEL_SCHEMA`.
- Công thức response time mở rộng và deadline reliability được đánh dấu rõ là phép thích nghi có trích dẫn, không trình bày như định luật phổ quát.
- Mọi lần dùng Poisson, FCFS, independence, stability hoặc CTMC ở các chương sau phải được ghi như assumption cần kiểm tra.

## 4. Những điều Gate 3 chưa khẳng định

- Bảy nguồn này chưa đại diện cho toàn bộ 90 record đã qua title/abstract screening.
- Chưa xác nhận một phân phối service time phổ quát cho LLM inference.
- Chưa chọn CTMC hay semi-Markov làm mô hình cuối cùng.
- Chưa chứng minh research gap hoặc novelty cho Paper 1–3.
- Quan hệ preprint–published của một số bài vẫn phải giải quyết ở full-text corpus freeze.
- Zotero chưa đồng bộ vì Zotero Desktop chưa được cài/mở; biên dịch hình thức vẫn chờ MacTeX theo quyết định hiện tại.

## 5. Tiêu chí duyệt

Gate 3 có thể được duyệt nếu measurement boundary, định nghĩa thời gian, cách biểu diễn batching/resource state và ranh giới system reliability phù hợp với hướng luận án. Sau khi duyệt, Gate 4 mới được phép tổng hợp service và queueing theo assumptions, model, validation và limitations.
