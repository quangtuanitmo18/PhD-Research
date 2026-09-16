# Gate 6 — Synthesis và research gaps

Trạng thái: **đã được người dùng phê duyệt ngày 2026-08-30**.

Ngày chuẩn bị checkpoint: 2026-08-30.

## 1. Corpus và search audit

- 45 search routes được ghi log: 42 `RUN`, 3 `FAILED` do Sider Scholar yêu cầu đăng nhập lại.
- 505 raw exports; 116 duplicate; 389 unique records.
- 287 title/abstract excluded; 62 còn ở title/abstract stage; 40 full-text included.
- Gate 6 thêm 7 record P0383--P0389; 6 record P0383--P0388 đã kiểm tra toàn văn.
- P0389 không được dùng làm evidence RQ4 vì “multi-stage” trong bài là các luồng nội bộ của serving/network architecture. Record vẫn có thể liên quan RQ2 nên được giữ ở title/abstract stage, không loại khỏi toàn corpus.

## 2. Kết luận review quan trọng

Khoảng trống rộng cho Paper 3 bị bác bỏ. Prior art đã có:

- queueing/stability cho DAG và fork--join LLM/AI-agent networks;
- scheduling cho compound multi-call requests với evolving dependencies và deadline;
- composable workflow operators, shared batching và safe retry.

Do đó survey không claim rằng DAG, fork--join, deadline-aware workflow hay retry chưa được nghiên cứu.

## 3. Ba gap được giữ lại

### GAP-001 → Paper 1

Trong corpus đã kiểm tra đến ngày 2026-08-30, chưa phát hiện bài included nào đồng thời:

1. fit conditional elapsed request-service distribution từ traces;
2. giữ output-length uncertainty;
3. kiểm tra tính áp dụng dưới continuous batching;
4. dự đoán distribution/tail của queueing latency.

Continuous batching là ranh giới áp dụng và nguồn model mismatch, không phải novelty riêng. Cross-platform recalibration là yêu cầu validation của Paper 1, không phải một thuộc tính được ghép thêm để tạo gap. Không được claim novelty cho token-length effect, statistical performance prediction, batching theory hoặc queueing riêng lẻ.

### GAP-002 → Paper 2

Trong corpus đã kiểm tra đến ngày 2026-08-30, chưa phát hiện bài included về LLM-serving nào đồng thời định nghĩa các trạng thái NORMAL/DEGRADED/RECOVERING có thể phân biệt bằng quan sát, fit state-conditioned service distributions, hiệu chỉnh state process phù hợp với từng scenario, rồi validate CTMC, semi-Markov hoặc scenario-based performability/timely-service model.

Controlled injection schedule chỉ là experimental protocol, không tự động là natural transition intensity/hazard. CTMC chỉ được chọn nếu assumptions về transitions và sojourn time được dữ liệu ủng hộ; nếu không phải chuyển sang semi-Markov hoặc scenario-based model. Không được claim thiếu graceful degradation, checkpointing, rerouting hoặc recovery systems.

### GAP-003 → Paper 3

Trong corpus đã kiểm tra đến ngày 2026-08-30, chưa phát hiện bài included nào đồng thời tái sử dụng calibrated component completion/sojourn models cho bounded serial + tối đa một fork--join + bounded retry, công khai assumptions và sensitivity analysis đối với inter-stage/shared-resource dependence, rồi validate full completion CDF/deadline probability.

Dependence là assumption cần kiểm tra và phân tích độ nhạy, không phải một đóng góp novelty độc lập. Stage model phải dùng completion/sojourn boundary nhất quán, gồm waiting, service và handoff khi áp dụng; non-LLM tool latency được mô hình riêng. Không được claim thiếu DAG/fork--join models, compound requests, workflow-aware scheduling, deadlines hoặc retry systems.

## 4. Mức bằng chứng và giới hạn

- Cả ba claim mang mức B và chỉ có dạng “không phát hiện trong corpus đã kiểm tra đến 2026-08-30”.
- Sider Scholar cần chạy lại sau khi đăng nhập.
- Trước khi nộp từng paper phải chạy lại forward snowballing, kiểm tra published versions và cập nhật IEEE/ACM/arXiv theo ngày cắt mới; nếu không bổ sung Scopus/Web of Science thì phải giữ cách phát biểu gap giới hạn theo các nguồn đã chọn.
- Kết quả mới có thể thu hẹp hoặc bác bỏ gap; `gap-ledger.csv` ghi rõ falsification boundary.

## 5. Chính sách diễn đạt research gap

- Dùng câu có ranh giới: “Trong corpus/các cơ sở dữ liệu đã tìm đến ngày 2026-08-30 và theo tiêu chí inclusion đã khóa, chưa phát hiện bài included nào đồng thời ...”.
- Khi tổng hợp, ưu tiên: “Bằng chứng hiện tập trung vào A và B riêng rẽ, còn sự kết hợp C chưa xuất hiện trong included corpus” hoặc “vẫn còn hạn chế”.
- Không viết “không có bài nào”, “chưa ai làm”, “chủ đề chưa được nghiên cứu” hoặc “lần đầu trên thế giới”.
- Mỗi gap phải đi kèm closest prior art, search routes có thể lặp lại, contradictory evidence và điều kiện có thể bác bỏ claim.

## 6. Artifact cần duyệt

- Comparative synthesis: `sections/08-comparative-analysis.tex`
- Research gaps: `sections/09-research-gaps.tex`
- Evidence map: `data/gate6-evidence-map.csv`
- Gap ledger: `data/gap-ledger.csv`
- New records: `data/gate6-new-records.csv`
- Full-text extraction: `data/gate6-fulltext-evidence.csv`
- Claim ledger: `data/claim-ledger.csv`
- Search log và PRISMA: `data/search-log.csv`, `data/prisma-counts.json`, `figures/prisma-flow.tex`

## 7. Nội dung cần người dùng phê duyệt

1. Taxonomy và evidence map Gate 6.
2. Việc bác bỏ broad gap Paper 3.
3. Ba bounded gap statements và mapping Paper 1/2/3.
4. Ranh giới claim/falsification cho từng gap.
5. Cho phép chuyển sang Gate 7: Limitations, Conclusion, abstracts và chuẩn hóa cuối.
