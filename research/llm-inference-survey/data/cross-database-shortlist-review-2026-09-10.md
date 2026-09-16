# Cross-database shortlist for researcher review

This file is a review aid, not a set of automated inclusion decisions.

## Audit summary

- Input screening records: 5965
- Cross-database clusters: 5682
- Duplicate records collapsed: 283
- Clusters already represented in the frozen corpus: 70
- Conservative fuzzy pairs left for manual review: 0
- Primary shortlist: 40

## Required decision

For each row, set `review_decision` in the CSV to `TITLE_ABSTRACT_INCLUDE` or `TITLE_ABSTRACT_EXCLUDE`; use a controlled exclusion reason for exclusions.

## Primary shortlist

| Rank | RQ | Year | Score | Paper | Sources |
|---:|---|---:|---:|---|---|
| 1 | RQ1 | 2026 | 39 | [Analytical Provisioning for Attention-FFN Disaggregated LLM Serving under Stochastic Workloads](https://arxiv.org/abs/2601.21351) | arXiv |
| 2 | RQ1 | 2025 | 42 | [ReaLLM: A Trace-Driven Framework for Rapid Simulation of Large-Scale LLM Inference](https://doi.org/10.1109/asap65064.2025.00022) | IEEE Xplore |
| 3 | RQ1 | 2026 | 26 | [SLIM: Saturation-Aware Lightweight Performance Modeling for LLM Serving](https://arxiv.org/abs/2607.29575) | arXiv |
| 4 | RQ1 | 2026 | 23 | [An Interpretable Latency Model for Speculative Decoding in LLM Serving](https://arxiv.org/abs/2605.15051) | arXiv |
| 5 | RQ1 | 2026 | 37 | [BYSTANDER: State-Aware End-to-End Latency Prediction for Heterogeneous LLM Inference Scheduling](https://doi.org/10.1109/cloud72782.2026.00037) | IEEE Xplore |
| 6 | RQ1 | 2026 | 39 | [FineServe: A Fine-Grained Dataset and Characterization of Global LLM Serving Workloads](https://arxiv.org/abs/2607.19349) | arXiv |
| 7 | RQ1 | 2026 | 39 | [LLM-Emu: Native Runtime Emulation of LLM Inference via Profile-Driven Sampling](https://arxiv.org/abs/2605.00616) | arXiv |
| 8 | RQ1 | 2026 | 31 | [A Measurement Study of LLM Inference Trade-offs Across Edge Continuum Hardware](https://arxiv.org/abs/2609.08307) | arXiv |
| 9 | RQ1 | 2026 | 44 | [Characterizing Prefill and Decode Regimes for Edge LLM Inference](https://doi.org/10.1109/mipro70003.2026.11591742) | IEEE Xplore |
| 10 | RQ1 | 2026 | 39 | [Robust KV Cache Management for LLM Serving under Output Token Length Uncertainty](https://arxiv.org/abs/2607.16892) | arXiv |
| 11 | RQ2 | 2026 | 44 | [AlignedServe: Orchestrating Prefix-aware Batching to Build a High-throughput and Computing-efficient LLM Serving System](https://dl.acm.org/doi/10.1145/3802009) | ACM Digital Library;arXiv |
| 12 | RQ2 | 2024 | 44 | [ExeGPT: Constraint-Aware Resource Scheduling for LLM Inference](https://dl.acm.org/doi/10.1145/3620665.3640383) | ACM Digital Library;arXiv |
| 13 | RQ2 | 2026 | 44 | [AdaServe: Accelerating Multi-SLO LLM Serving with SLO-Customized Speculative Decoding](https://dl.acm.org/doi/10.1145/3767295.3769315) | ACM Digital Library;arXiv |
| 14 | RQ2 | 2025 | 44 | [ALISE: Accelerating Large Language Model Serving with Speculative Scheduling](https://dl.acm.org/doi/10.1145/3676536.3676659) | ACM Digital Library;IEEE Xplore;arXiv |
| 15 | RQ2 | 2026 | 42 | [Kairos: SLO-Aware Scheduling and a Benchmark for Multi-Tenant LLM Inference Serving under Bursty, Heterogeneous Load](https://doi.org/10.1109/icera72709.2026.11666706) | IEEE Xplore |
| 16 | RQ2 | 2026 | 42 | [GoodServe: A SLO-Aware Scheduling Framework for Improving Goodput in LLM Inference Serving](https://doi.org/10.1109/tsc.2026.3732701) | IEEE Xplore |
| 17 | RQ2 | 2026 | 49 | [Cascade: Exploiting SLO-Aware latency budget for fair and high goodput LLM inference serving](https://arxiv.org/abs/2608.06557) | arXiv |
| 18 | RQ2 | 2026 | 41 | [Geometry-Aware Online Scheduling for LLM Serving: From Theoretical Bound to System Practice](https://arxiv.org/abs/2606.22327) | arXiv |
| 19 | RQ2 | 2026 | 36 | [TokenFlow: Responsive LLM Text Streaming Serving under Request Burst via Preemptive Scheduling](https://dl.acm.org/doi/10.1145/3767295.3769328) | ACM Digital Library;arXiv |
| 20 | RQ2 | 2026 | 39 | [inference-fleet-sim: A Queueing-Theory-Grounded Fleet Capacity Planner for LLM Inference](https://arxiv.org/abs/2603.16054) | arXiv |
| 21 | RQ3 | 2024 | 54 | [SpotServe: Serving Generative Large Language Models on Preemptible Instances](https://dl.acm.org/doi/10.1145/3620665.3640411) | ACM Digital Library;arXiv |
| 22 | RQ3 | 2026 | 46 | [RetryTrigger: Intelligent Inference Duplication for Enhancing LLM Resilience to Hardware Transient Faults](https://doi.org/10.1631/eng.itee.2025.0104) | IEEE Xplore |
| 23 | RQ3 | 2025 | 38 | [ReaLM: Reliable and Efficient Large Language Model Inference with Statistical Algorithm-Based Fault Tolerance](https://dl.acm.org/doi/10.1109/DAC63849.2025.11132610) | ACM Digital Library;IEEE Xplore;arXiv |
| 24 | RQ3 | 2026 | 36 | [On the Availability Risks of Production LLM Services Under Unbounded Inference](https://doi.org/10.1109/tdsc.2026.3689535) | IEEE Xplore |
| 25 | RQ3 | 2026 | 34 | [Characterizing CPU-Induced Slowdowns in Multi-GPU LLM Inference](https://arxiv.org/abs/2603.22774) | arXiv |
| 26 | RQ3 | 2026 | 47 | [ShadowLLM: Resource-Efficient Hot Standby for Heterogeneous Edge LLM Serving](https://doi.org/10.1109/2575-8411.2026.00051) | IEEE Xplore |
| 27 | RQ3 | 2026 | 44 | [Concordia: JIT-Compiled Persistent-Kernel Checkpointing for Fault-Tolerant LLM Inference](https://arxiv.org/abs/2606.23521) | arXiv |
| 28 | RQ3 | 2025 | 36 | [AnchorTP: Resilient LLM Inference with State-Preserving Elastic Tensor Parallelism](https://arxiv.org/abs/2511.11617) | arXiv |
| 29 | RQ3 | 2019 | 34 | [Condition-Based Maintenance for Queues With Degrading Servers](https://doi.org/10.1109/tase.2019.2893870) | IEEE Xplore |
| 30 | RQ3 | 2024 | 36 | [Approximating Closed Queueing Networks in Semi-Markov Random Environments](https://doi.org/10.1109/mascots64422.2024.10786512) | IEEE Xplore |
| 31 | RQ4 | 2026 | 42 | [Statistical Independence Aware Caching for LLM Workflows](https://dl.acm.org/doi/10.1145/3786181.3788729) | ACM Digital Library;arXiv |
| 32 | RQ4 | 2025 | 45 | [MIST: A Co-Design Framework for Heterogeneous, Multi-Stage LLM Inference](https://arxiv.org/abs/2504.09775) | arXiv |
| 33 | RQ4 | 2026 | 41 | [FATE: Future-State-Aware Scheduling for Heterogeneous LLM Workflows](https://arxiv.org/abs/2605.07238) | arXiv |
| 34 | RQ4 | 2026 | 41 | [OpRAG: A Resource-Deterministic Runtime for GPU-Backed Multi-Stage RAG Workflows](https://arxiv.org/abs/2608.08340) | arXiv |
| 35 | RQ4 | 2026 | 33 | [Scepsy: Serving Agentic Workflows Using Aggregate LLM Pipelines](https://arxiv.org/abs/2604.15186) | arXiv |
| 36 | RQ4 | 2026 | 44 | [HexAGenT: Efficient Agentic LLM Serving via Workflow- and Heterogeneity-Aware Scheduling](https://arxiv.org/abs/2605.16637) | arXiv |
| 37 | RQ4 | 2026 | 44 | [TOPAS: Workflow-Aware Prefix-State Scheduling for Multi-Agent LLM Serving](https://arxiv.org/abs/2608.25523) | arXiv |
| 38 | RQ4 | 2026 | 62 | [QueueBreak: A Trace-to-Diagnosis Pipeline for Tail Latency in Agentic LLM Services](https://doi.org/10.1109/icws72778.2026.00129) | IEEE Xplore |
| 39 | RQ4 | 2026 | 47 | [FlowGuard: Slack-Aware Overload Control for Multi-Agent LLM Serving](https://doi.org/10.1109/icccn69946.2026.11662939) | IEEE Xplore |
| 40 | RQ4 | 2025 | 31 | [On the Busy Cycle Maxima in a Heterogeneous Fork-Join Queue](https://dl.acm.org/doi/10.1145/3764944.3764972) | ACM Digital Library |

## Interpretation boundary

The score is a transparent prioritization heuristic. It must not be used as an automatic exclusion rule or as evidence for a novelty claim.
