# Gate 5 — Reliability/Recovery và Workflow Composition

Trạng thái: **ĐÃ ĐƯỢC NGƯỜI DÙNG PHÊ DUYỆT**  
Ngày chuẩn bị: 2026-08-30
Ngày phê duyệt: 2026-08-30

## 1. Phạm vi đã xử lý

Gate 5 tổng hợp hai phần:

- resource degradation, fail-stop/fail-slow, checkpoint, recovery, CTMC/semi-Markov và performability;
- serial workflow, fork--join, bounded retry, dynamic agent programs, shared-resource dependence và verification/rollback.

Research gap và novelty chưa được tuyên bố; chúng thuộc Gate 6.

## 2. Corpus dùng trực tiếp

- 17 bài được kiểm tra toàn văn trong Gate 5: 9 reliability/recovery và 8 workflow.
- Mức A: P0038, P0059, P0085, P0136 và P0330.
- Mức B: 12 nguồn còn lại, chủ yếu là preprint trực tiếp hoặc foundation cần giới hạn transfer.
- Hai bài P0059 và P0136 giữ alignment với nhóm hướng dẫn: Markov recovery/availability và calibration service rate theo shared-resource state.
- `SNOWBALL-G5-001` kiểm tra 12 candidate nhưng không thêm record mới; candidate hợp lệ đã có trong corpus hoặc không đạt protocol scope.

Corpus vẫn có 382 record duy nhất: 287 title/abstract excluded, 61 title/abstract included đang chờ, 34 full-text included từ Gate 4--5.

## 3. Kết luận synthesis để duyệt

1. System reliability khác semantic correctness; verifier accuracy không phải availability.
2. Worker failure có thể đồng thời làm mất KV-state và serving capacity.
3. Checkpoint/replication đổi replay cost lấy steady-state memory/transfer overhead.
4. Recovery ảnh hưởng cả interrupted và uninterrupted requests qua shared surviving queues.
5. Artificial injection chỉ đo conditional recovery; không cung cấp natural failure intensity.
6. Thermal throttling là fail-slow state với reduced capacity, không mặc định là fail-stop.
7. CTMC chỉ dùng khi state, transition intensity và holding-time assumptions được kiểm chứng; nếu không, dùng semi-Markov hoặc scenario simulation.
8. Performability dùng state rewards để kết hợp availability với latency/capacity.
9. Workflow có thể là static DAG, primitive dataflow hoặc dynamic program graph.
10. Convolution và product-CDF chỉ đúng khi independence được nêu và kiểm tra.
11. Fork--join completion dùng maximum, không dùng tổng branch means.
12. Bounded retry là random sum; attempts có thể phụ thuộc qua reused state và shared environment.
13. Workflow-aware schedulers tối ưu application objective/critical path thay vì isolated LLM calls.
14. Verification/rollback thay đổi accuracy--latency--cost nhưng thuộc semantic reliability.

## 4. Kiểm toán toán học

Gate 5 thêm 10 formula entries:

- recovery-time decomposition;
- state-conditioned deadline reliability;
- CTMC stationary balance;
- availability over operational states;
- stationary state reward;
- serial workflow duration;
- independent-stage convolution;
- fork--join maximum;
- independent-branch maximum CDF;
- bounded-retry random sum.

Không formula nào mang nhãn `NEW_CONTRIBUTION`. Mỗi formula có origin status và assumption boundary trong `data/formula-ledger.csv`.

## 5. Claim ledger

Gate 5 thêm 16 claim `VERIFIED`:

- 8 claim `C-REL-001`--`C-REL-008`;
- 8 claim `C-WORK-001`--`C-WORK-008`.

Không có claim loại `NOVELTY` hoặc `GAP`.

## 6. Tính khả thi trên Mac 32 GB

Máy local không thể tái tạo multi-H100 datapath của FailSafe, LUMEN hoặc Tarragon. Tuy nhiên Gate 5 vẫn thực nghiệm được ở quy mô PhD bằng:

- discrete-event simulation cho normal/degraded/recovery states;
- local small-model hoặc mocked empirical service distributions;
- fault/retry injection có kiểm soát;
- sensitivity analysis cho exponential sojourn, shared environment và dependence;
- validation convolution, maximum, bounded retry và deadline reliability.

Kết luận phù hợp: khả thi để phát triển và kiểm chứng mô hình; không nên claim datacenter-scale systems benchmark từ hardware local.

## 7. Artifact để duyệt

- Evidence map: `data/gate5-evidence-map.csv`
- Full-text extraction: `data/gate5-fulltext-evidence.csv`
- Reliability draft: `sections/06-reliability-recovery.tex`
- Workflow draft: `sections/07-workflows.tex`
- Claim ledger: `data/claim-ledger.csv`
- Formula ledger: `data/formula-ledger.csv`
- Search log: `data/search-log.csv`
- PRISMA: `data/prisma-counts.json` và `figures/prisma-flow.tex`

## 8. Quyết định phê duyệt

Người dùng đã phê duyệt:

- taxonomy reliability/workflow;
- ranh giới system reliability so với semantic correctness;
- CTMC/semi-Markov/scenario decision rule;
- assumptions của serial, fork--join và bounded retry;
- 16 claim và 10 formula entries;
- cho phép chuyển sang Gate 6 synthesis, evidence map và research gaps ở lượt tiếp theo.
