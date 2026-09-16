# Final core-paper recommendation after the cross-database search

Date: 2026-09-11  
Status: approved by the researcher and applied to Zotero on 2026-09-11. The frozen review corpus and PRISMA counts have not yet been migrated.

## Decision

Keep the final `03_Core_Papers` collection at **25 bibliographic items**.

This is a merged decision, not a simple top-20 list from the new search:

- current bibliographic core: 22;
- demote from core to supporting: 8;
- add from the new cross-database shortlist: 11;
- final bibliographic core: `22 - 8 + 11 = 25`.

The pre-change Zotero snapshot also contained one item titled `PDF`; it was an attachment, not a 23rd bibliographic core paper, and was not counted as evidence.

## Applied Zotero state

- `01_Included_Evidence`: 119 bibliographic items.
- `02_Manuscript_Citations`: 121 bibliographic items.
- `03_Core_Papers`: 25 bibliographic items.
- Eleven new records are present in all three collections.
- Eight demoted records remain in Included Evidence and Manuscript Citations and are absent only from Core Papers.
- No duplicate DOI was found in any of the three collections.
- Better BibLaTeX auto-export was refreshed to 121 entries.
- Local Zotero changes and Zotero.org cloud synchronization are complete. After repairing three invalid attachment keys, all 29 changed Zotero objects report `synced=1`.
- Ten new core papers now have verified local PDFs attached to their matching Zotero records. The fork-join paper was verified from the primary full-text web copy and remains the only new core record without a local attachment.

## Selection rule

A paper is core only if it performs at least one indispensable role in the thesis evidence chain:

1. supplies workload/service-process evidence needed to specify Paper 1;
2. provides a queueing, scheduling, or SLO baseline that Paper 1 must compare against;
3. supplies degradation/recovery measurements or a performability model needed by Paper 2;
4. provides an explicit composition, fork-join, or multi-stage validation baseline needed by Paper 3;
5. is the closest prior art that materially constrains a novelty claim.

Publication prestige, recency, and shortlist score were used as secondary checks, not automatic inclusion rules. Redundant mechanism papers were tested with the counterfactual question: “Would removing this paper leave a necessary thesis assumption, baseline, or gap unsupported?”

## Final core set

### RQ1 — stochastic service process and workload evidence (6)

| ID | Paper | Core function |
|---|---|---|
| P0075 | [CASTILLO: Characterizing response length distributions of large language models](https://doi.org/10.48550/arxiv.2505.16881) | Empirical output-length variability |
| S06 | [FineServe: A Fine-Grained Dataset and Characterization of Global LLM Serving Workloads](https://arxiv.org/abs/2607.19349) | Production arrivals, burstiness, and token distributions |
| S04 | [An Interpretable Latency Model for Speculative Decoding in LLM Serving](https://arxiv.org/abs/2605.15051) | Load-dependent, interpretable latency model with GPU validation |
| S02 | [ReaLLM: A Trace-Driven Framework for Rapid Simulation of Large-Scale LLM Inference](https://doi.org/10.1109/ASAP65064.2025.00022) | Trace-driven simulation with hardware validation |
| P0013 | [A queueing theoretic perspective on low-latency LLM inference with variable token length](https://dl.ifip.org/db/conf/wiopt2024/wiopt2024/1571044062.pdf) | Direct token-length-to-service/queue bridge |
| P0293 | [Splitwise: Efficient generative LLM inference using phase splitting](https://doi.org/10.1109/ISCA59077.2024.00019) | Canonical prefill/decode service separation |

### RQ2 — queueing, batching, scheduling, and SLO baselines (7)

| ID | Paper | Core function |
|---|---|---|
| P0122 | [Efficient memory management for large language model serving with PagedAttention](https://doi.org/10.1145/3600006.3613165) | Continuous-batching/KV-cache systems foundation |
| P0236 | [Optimal scheduling algorithms for LLM inference: Theory and practice](https://doi.org/10.1145/3771574) | Throughput-optimal theory and SLA-aware system baseline |
| P0242 | [Past-future scheduler for LLM serving under SLA guarantees](https://doi.org/10.1145/3676641.3716011) | Output-length uncertainty and future KV occupancy |
| P0260 | [Queue management for SLO-oriented large language model serving](https://doi.org/10.1145/3698038.3698523) | Published waiting-time estimator and mixed-SLO queue baseline |
| S12 | [ExeGPT: Constraint-Aware Resource Scheduling for LLM Inference](https://doi.org/10.1145/3620665.3640383) | Input/output-distribution-aware latency-constrained scheduling |
| S18 | [Geometry-Aware Online Scheduling for LLM Serving: From Theoretical Bound to System Practice](https://arxiv.org/abs/2606.22327) | Burst/Poisson analytical bounds plus A100/vLLM validation |
| S20 | [inference-fleet-sim: A Queueing-Theory-Grounded Fleet Capacity Planner for LLM Inference](https://arxiv.org/abs/2603.16054) | Closest prior art to the proposed M/G/c + DES + P99-SLO validation chain |

### RQ3 — degradation, recovery, and performability (8)

| ID | Paper | Core function |
|---|---|---|
| P0336 | [Translating empirical state-dependent service times into queueing models](https://doi.org/10.1177/10591478241309662) | Prevents invalid conversion of measured state durations into service rates |
| P0136 | [Evaluation of probabilistic-temporal characteristics of a computer system with container virtualization](https://doi.org/10.17586/2226-1494-2024-24-2-249-255) | Supervisor-group-aligned state-dependent calibration example |
| P0038 | [A thermal-aware workload scheduler for high-performance LLM inference in cooling-regulated datacenters](https://doi.org/10.1145/3757892.3757906) | Direct LLM fail-slow/degradation evidence |
| P0059 | [Assessment of the reliability of a recoverable container virtualization cluster](https://doi.org/10.17586/2226-1494-2025-25-5-988-995) | Supervisor-group-aligned recovery/availability model |
| P0085 | [Closed-form solutions of performability](https://doi.org/10.1109/TC.1982.1676062) | Foundational performance-reliability unification |
| S21 | [SpotServe: Serving Generative Large Language Models on Preemptible Instances](https://doi.org/10.1145/3620665.3640411) | Established LLM stateful-recovery system with real preemption traces |
| S25 | [Characterizing CPU-Induced Slowdowns in Multi-GPU LLM Inference](https://arxiv.org/abs/2603.22774) | Controlled fail-slow measurements and TTFT degradation |
| S30 | [Approximating Closed Queueing Networks in Semi-Markov Random Environments](https://www.doc.ic.ac.uk/~gcasale/content/pdfs/mascots24semimarkov.pdf) | Non-exponential sojourns and state-dependent random environments |

### RQ4 — multi-stage workflow composition (4)

| ID | Paper | Core function |
|---|---|---|
| P0395 | [LLMSched: Uncertainty-aware workload scheduling for compound LLM applications](https://doi.org/10.1109/ICDCS63083.2025.00058) | Published compound-workflow baseline with structural/duration uncertainty |
| P0398 | [Compositional safe approximation of response time probability density function of complex workflows](https://doi.org/10.1145/3591205) | Direct response-time-distribution composition foundation |
| S32 | [MIST: A Co-Design Framework for Heterogeneous, Multi-Stage LLM Inference](https://arxiv.org/abs/2504.09775) | End-to-end multi-stage LLM simulation and fidelity evidence |
| S40 | [On the Busy Cycle Maxima in a Heterogeneous Fork-Join Queue](https://doi.org/10.1145/3764944.3764972) | Explicit fork-join maximum-response CDF baseline |

## Changes to the current Zotero core collection

### Add 11 new papers

`S02, S04, S06, S12, S18, S20, S21, S25, S30, S32, S40`.

### Demote 8 current core papers to supporting evidence

These papers remain included and citable; “demote” only means they no longer occupy a scarce core slot.

| Paper | Reason for demotion |
|---|---|
| WindServe | Useful disaggregated-serving mechanism, but redundant with Splitwise and stronger service/queue models |
| SAGA | Strong workflow scheduler, but overlaps LLMSched while not composing completion distributions |
| Deferred continuous batching | Special focus on co-serving PEFT fine-tuning and inference |
| Deadline analysis of workflow graphs and workflow performance optimization | Transferable foundation, but less direct than the selected composition and fork-join papers |
| FailSafe | Preprint recovery system; SpotServe gives stronger published evidence and real preemption traces |
| Towards end-to-end optimization of LLM-based applications with Ayo | Important systems context but no calibrated workflow completion distribution |
| Statistical modeling and uncertainty estimation of LLM inference systems | Replaced in the core by models with more explicit measured validation and clearer assumptions |
| Queueing, predictions, and large language models: Challenges and open problems | Valuable positioning/overview, but not itself the indispensable empirical or mathematical result |

## New-search papers that should not enter the final core

- **Supporting (26):** S01, S03, S05, S07–S11, S13–S17, S19, S24, S26–S29, and S33–S39, after applying the merged-core decision rather than the initial new-shortlist ranking. These remain useful for taxonomy, alternative mechanisms, and novelty checking.
- **Boundary-only (3):** S22, S23, and S31. RetryTrigger and ReaLM primarily concern silent-data corruption/output correctness; Mnimi concerns statistical independence of cached outputs. They should be used to define what the survey means by *system reliability*, not as evidence for the central queueing/performability model.

The full row-level assessment of all 40 new candidates is recorded in `core-paper-fulltext-review-2026-09-11.csv`.

## Full-text audit

- 37/40 new candidates have valid local PDFs.
- S15, S29, and S40 were read from author-uploaded or primary web full text.
- S05, S09, S16, S26, S38, and S39 were retrieved through ITMO institutional access on 2026-09-11, checked against their first page/DOI, and reviewed in full text.
- All 40 candidates therefore have a full-text basis: 37 local PDFs and three primary/author web full texts. The six newly retrieved papers remain supporting rather than final-core papers.
- Their retrieval status and DOI links are retained in `core-shortlist-fulltext-pending-2026-09-11.csv` as an audit trail.

This means the proposed 25-paper merged core has a checked full-text basis. The only practical cleanup still required is to attach local files for web-read items before Zotero synchronization.

## Scientific interpretation

The merged core strengthens the three-paper thesis sequence without changing it:

- Paper 1 now has a clear evidence chain from token/workload distributions → conditional service/latency models → queueing and continuous-batching validation.
- Paper 2 now separates three layers cleanly: measured fail-slow behavior, explicit recovery mechanisms, and Markov/semi-Markov performability foundations.
- Paper 3 now has both an LLM multi-stage simulator and formal response-time/fork-join composition baselines.

The most important novelty constraints are S20 for Paper 1, S30 for Paper 2, and P0398/S40 for Paper 3. Claims should therefore be narrower than “no prior work models deadline probability” or “no prior work combines queueing and LLM inference.” The defensible claim is about the exact combination of calibrated token-dependent service distributions, state-dependent degradation/recovery, and validated multi-stage composition.

## Sources

1. [ReaLLM author manuscript](https://www.bsg.ai/papers/Peng_ReaLLM_ASAP_2025.pdf)
2. [ExeGPT — ACM DOI](https://doi.org/10.1145/3620665.3640383)
3. [SpotServe — ACM DOI](https://doi.org/10.1145/3620665.3640411)
4. [FineServe — arXiv](https://arxiv.org/abs/2607.19349)
5. [Interpretable latency model — arXiv](https://arxiv.org/abs/2605.15051)
6. [Geometry-aware scheduling — arXiv](https://arxiv.org/abs/2606.22327)
7. [inference-fleet-sim — arXiv](https://arxiv.org/abs/2603.16054)
8. [CPU-induced slowdowns — arXiv](https://arxiv.org/abs/2603.22774)
9. [Semi-Markov random environments — author accepted manuscript](https://www.doc.ic.ac.uk/~gcasale/content/pdfs/mascots24semimarkov.pdf)
10. [MIST — arXiv](https://arxiv.org/abs/2504.09775)
11. [Fork-join busy-cycle maxima — ACM DOI](https://doi.org/10.1145/3764944.3764972)
12. [Final row-level selection data](final-core-paper-selection-2026-09-11.csv)
