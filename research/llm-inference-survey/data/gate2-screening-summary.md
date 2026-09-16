# Gói duyệt Gate 2 — Corpus và Methodology

**Ngày chốt sơ bộ:** 2026-08-29  
**Trạng thái:** đã được người dùng phê duyệt ngày 2026-08-29  
**Phạm vi quyết định:** tìm kiếm ban đầu, loại trùng và title/abstract screening; chưa đọc toàn văn.

## 1. Kết quả định lượng

| Chỉ số | Số lượng |
|---|---:|
| Tuyến tìm kiếm/seed được ghi log | 34 |
| Truy vấn OpenAlex | 22 |
| Record xuất ban đầu | 488 |
| Trùng bị loại | 111 |
| Record duy nhất được sàng lọc | 377 |
| Giữ sau title/abstract | 90 |
| Loại sau title/abstract | 287 |
| Chờ quyết định | 0 |
| Đã đánh giá toàn văn | 0 |

90 record được giữ gồm 64 bài thuộc `CORE_LLM` và 26 nguồn `FOUNDATIONAL`. Trạng thái xuất bản hiện tại: 32 `PEER_REVIEWED`, 43 `PREPRINT`, 10 `UNKNOWN`, 3 luận án và 2 sách. Các giá trị `UNKNOWN` và quan hệ preprint–published sẽ được kiểm tra lại ở full-text stage.

Độ phủ theo query family là không loại trừ lẫn nhau: Q1 có 12 record, Q2 có 35, Q3 có 14, Q4 có 10, Q5 có 8 và Q6 có 22. Một record có thể thuộc nhiều family.

## 2. Những quyết định sàng lọc quan trọng

- Phân biệt rõ system reliability với factuality/hallucination/output correctness.
- Giữ system-measurement paper khi số đo có thể kiểm tra giả định về service time, token length, batching, contention hoặc degradation.
- Loại Teola preprint (`10.48550/arxiv.2407.00326`) vì đã giữ bản Ayo xuất bản (`10.1145/3676641.3716278`).
- Loại các survey/use case rộng về software engineering, cybersecurity, DevOps, operating systems và industrial fault detection nếu không có mô hình/đo lường LLM serving phù hợp.
- Ba narrow checks của Consensus không được dùng như bằng chứng tự thân. Bảy ứng viên mới chỉ được nhập sau khi đối chiếu metadata/abstract trên arXiv và Sider Scholar.

## 3. Priority full-text candidates (24 bài)

Đây là danh sách ưu tiên đọc, **chưa phải 24 bài lõi đã được kiểm chứng toàn văn**.

### Paper 1 — service process, queueing và scheduling

1. P0013 — *A Queueing Theoretic Perspective on Low-Latency LLM Inference with Variable Token Length*.
2. P0261 — *Queueing, Predictions, and Large Language Models: Challenges and Open Problems*.
3. P0371 — *Queueing-Aware Optimization of Reasoning Tokens for Accuracy-Latency Trade-offs in LLM Servers*.
4. P0372 — *LLM Serving Optimization with Variable Prefill and Decode Lengths*.
5. P0373 — *Scheduling LLM Inference with Uncertainty-Aware Output Length Predictions*.
6. P0374 — *Large-Scale LLM Inference with Heterogeneous Workloads: Prefill-Decode Contention and Asymptotically Optimal Control*.
7. P0070 — *BurstGPT: A Real-world Workload Dataset to Optimize LLM Serving Systems*.
8. P0075 — *CASTILLO: Characterizing Response Length Distributions of Large Language Models*.
9. P0122 — *Efficient Memory Management for Large Language Model Serving with PagedAttention*.
10. P0307 — *Taming Throughput-Latency Tradeoff in LLM Inference with Sarathi-Serve*.
11. P0112 — *DistServe: Disaggregating Prefill and Decoding for Goodput-optimized Large Language Model Serving*.
12. P0212 — *Llumnix: Dynamic Scheduling for Large Language Model Serving*.

### Paper 2 — degradation, recovery và performability

13. P0104 — *DéjàVu: KV-cache Streaming for Fast, Fault-tolerant Generative LLM Serving*.
14. P0142 — *FailSafe: High-performance Resilient Serving*.
15. P0157 — *GhostServe: A Lightweight Checkpointing System in the Shadow for Fault-Tolerant LLM Serving*.
16. P0216 — *LUMEN: Coordinated Failure Recovery for Distributed LLM Serving*.
17. P0222 — *Making MoE-based LLM Inference Resilient with Tarragon*.
18. P0038 — *A Thermal-Aware Workload Scheduler for High-Performance LLM Inference in Cooling-Regulated Datacenters*.

### Paper 3 — multi-stage workflow

19. P0330 — *Towards End-to-End Optimization of LLM-based Applications with Ayo*.
20. P0241 — *Parrot: Efficient Serving of LLM-based Applications with Semantic Variable*.
21. P0182 — *Kairos: Low-latency Multi-Agent Serving with Shared LLMs and Excessive Loads in the Public Cloud*.
22. P0375 — *Chimera: Latency- and Performance-Aware Multi-agent Serving for Heterogeneous LLMs*.
23. P0376 — *Nalar: An agent serving framework*.
24. P0377 — *Autellix: An Efficient Serving Engine for LLM Agents as General Programs*.

## 4. Giới hạn còn mở trước full-text screening

- OpenAlex mới lấy trang đầu theo relevance cho từng truy vấn; chưa thể coi là search toàn diện.
- Cần chạy tiếp IEEE Xplore, ACM DL, Scopus/WoS, Springer, ScienceDirect, eLIBRARY và CyberLeninka khi có quyền truy cập phù hợp.
- Cần backward/forward snowballing từ 24 ứng viên ưu tiên.
- Q3/Q4 về degradation–performability và Q5 về fork–join/bounded retry vẫn thưa hơn Q1/Q2; không được tuyên bố novelty ở giai đoạn này.
- Hai sách Nga đã có file local nhưng mới xác minh metadata/trang đầu; chưa trích xuất và kiểm tra theo chương.
- Zotero Desktop chưa được cài/mở, nên collection `PhD - LLM Inference Survey` và `90_Included` chưa thể tạo/đồng bộ.
- `full_text_verified=NO` và `evidence_strength=U` vẫn áp dụng cho toàn bộ 90 record.

## 5. Cổng duyệt

Gate 2 đạt yêu cầu kỹ thuật khi số liệu trong search log, literature matrix và PRISMA khớp nhau; không có DOI/paper ID trùng và không còn `PENDING_REVIEW`. Phê duyệt Gate 2 chỉ cho phép chuyển sang đọc toàn văn và viết nền tảng khái niệm; không biến các claim hiện tại thành `VERIFIED`.
