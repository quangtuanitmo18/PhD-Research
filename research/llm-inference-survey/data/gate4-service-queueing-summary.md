# Gate 4 — Service models và Queueing models

Trạng thái: **ĐÃ ĐƯỢC NGƯỜI DÙNG PHÊ DUYỆT**  
Ngày chuẩn bị gói: 2026-08-30
Ngày phê duyệt: 2026-08-30

## 1. Phạm vi đã xử lý

Gate 4 chỉ tổng hợp hai phần:

- stochastic/token-dependent service process;
- queueing, continuous batching, scheduling, KV-cache contention và stability.

Reliability/recovery và workflow composition chưa được suy luận từ Gate 4; chúng thuộc Gate 5. Research gap/novelty chưa được tuyên bố; việc đó thuộc Gate 6.

## 2. Corpus dùng trực tiếp

- 17 bài đã kiểm tra toàn văn và đưa vào synthesis.
- 2 bài mức A: P0122 (SOSP/PagedAttention) và P0212 (OSDI/Llumnix).
- 15 bài mức B: preprint trực tiếp hoặc bài phương pháp thiếu real-system validation đầy đủ cho claim tương ứng.
- 5 bài mới P0378–P0382 được thêm qua citation snowballing có log tái lập `SNOWBALL-G4-001`.
- Không có full-text exclusion trong gói Gate 4; đây chỉ là tập ưu tiên cho RQ1/RQ2, không phải kết thúc full-text screening toàn corpus.

Corpus hiện tại có 382 record duy nhất: 287 title/abstract excluded, 78 title/abstract included đang chờ các Gate sau, và 17 full-text included.

## 3. Kết luận synthesis đã khóa

1. Không có một phân phối service time phổ quát cho mọi LLM workload. Log-t và exponential trong corpus là fit/approximation có điều kiện, không phải định luật chung.
2. `max_tokens` khác realized output length. Khi output length chưa biết, service distribution phải marginalize theo phân phối có điều kiện của realized length.
3. Affine token model phù hợp làm baseline dễ hiểu, nhưng không biểu diễn đầy đủ batch composition, KV growth, prefill/decode contention hoặc migration.
4. M/G/1 và công thức Pollaczek–Khinchine chỉ hợp lệ khi nêu rõ Poisson arrivals, iid service, single server, discipline và moment hữu hạn.
5. Continuous batching làm active set thay đổi và tạo phụ thuộc giữa request qua iteration time và KV-cache; không được mặc định service time của các request độc lập.
6. KV-cache capacity và memory growth thay đổi batch feasibility, online scheduling và stability region.
7. Stability là thuộc tính của từng mô hình. Điều kiện `rho < 1` không thể thay thế trực tiếp memory-aware stability region.
8. Prediction-aware scheduling phải ghi rõ biểu diễn uncertainty, prediction cost, preemption/migration overhead và starvation control.

## 4. Kiểm toán toán học

Gate 4 thêm 9 mục vào formula ledger:

- conditional service CDF;
- marginalization theo realized output length;
- iteration-state service decomposition;
- M/G/1 load/stability;
- Pollaczek–Khinchine mean wait;
- KV-cache feasibility;
- fluid memory feasibility;
- memory-aware effective-service stability;
- state-dependent iteration time.

Không công thức nào được gắn `NEW_CONTRIBUTION`. Chúng được phân loại là `STANDARD_CITED`, `ADAPTED_CITED` hoặc `REVIEW_MODEL_SCHEMA`, kèm paper hỗ trợ và giới hạn assumptions.

## 5. Claim ledger

Gate 4 thêm 12 claim `VERIFIED`:

- 4 claim về service process (`C-SERVICE-001`–`004`);
- 8 claim về queueing/scheduling (`C-QUEUE-001`–`008`).

Không có claim loại `NOVELTY` hoặc `GAP`.

## 6. Artifact để duyệt

- Evidence table: `data/gate4-evidence-map.csv`
- Full-text extraction: `data/gate4-fulltext-evidence.csv`
- New snowball records: `data/gate4-new-records.csv`
- Service draft: `sections/04-service-models.tex`
- Queueing draft: `sections/05-queueing-models.tex`
- Claim ledger: `data/claim-ledger.csv`
- Formula ledger: `data/formula-ledger.csv`
- Search log: `data/search-log.csv`
- PRISMA hiện tại: `data/prisma-counts.json` và `figures/prisma-flow.tex`

## 7. Quyết định phê duyệt

Người dùng đã phê duyệt Gate 4, bao gồm:

- taxonomy service/queueing hiện tại;
- ranh giới M/G/1 so với continuous-batching/memory-aware models;
- cách trình bày log-t/exponential chỉ là conditional fit/approximation;
- 12 claim và 9 formula entries nêu trên;
- cho phép chuyển sang Gate 5 về reliability/recovery và workflow composition.

Gate 5 chưa được bắt đầu trong lần cập nhật trạng thái này; corpus và claim mới của Gate 5 phải được audit riêng.
