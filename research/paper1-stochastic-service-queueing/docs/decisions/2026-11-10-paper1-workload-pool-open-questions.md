# Workload pool: answers to implementation questions Q1–Q5 — 2026-11-10

**Status: SIGNED by the researcher in chat on 2026-11-10 ("Đồng ý cả 5").**

Refers to: plan `docs/plans/2026-11-10-paper1-workload-dataset-plan.md` (pre-registered),
implementation plan `docs/plans/2026-11-10-paper1-workload-pool-plan.md`, license evidence
`docs/evidence/workload-licenses-2026-11/licenses.md`, decision record
`docs/decisions/2026-11-10-paper1-real-prompt-workload-amendment.md`.

These answers operationalize points the design left open. Q4 defines a split and is therefore
Category B; it is recorded here before any slice is drawn. None of them was chosen after seeing
any model output or any pool statistic (no pool data has been read at signing time).

| # | Question | Decision |
|---|---|---|
| Q1 | "Hashed WildChat user id" (WildChat-1M has no user-id field) | Partition user key = conversation-level `hashed_ip` alone. Coarser than `hashed_ip`+`header`: may merge users sharing an IP, never splits one user. |
| Q2 | Source for the L≈4096 bin | WildChat-only fallback: long English WildChat first turns, F1/F2; cells below the minimum are declared EMPTY. No long-context dataset enters the pool. LongBench package failed G-LIC; Qasper/GovReport are not adopted. |
| Q3 | Real Qwen2.5 token counting | Separate environment `.venv-workload` (Python 3.12) with `transformers`, `tokenizers`, `jinja2` pinned in `analysis/workload/requirements.lock`; tokenizer loaded offline from `environment/nvidia/release-assets-v1/snapshots/main7b` (read-only). `pyproject.toml` unchanged; no model weights downloaded. |
| Q4 | Within-P1A unit shares | TRAIN 0.30 / SELECTION 0.30 / FINAL 0.30 / WARMUP 0.10, by seeded hash of the partition-unit id (seed `paper1-p1a-v1`). Fixed before any slice is drawn; never changed after a slice is used. |
| Q5 | Pre-load fill-in benchmarks (GSM8K, MBPP) before sealing | No. Thin cells are declared EMPTY, never filled artificially. Plan F1's "rebalance" option remains limited to shares and bins. |

Consequence for the research plan: the long-context row of "Data Sources" and the conditional
fill-in benchmark row are not used for pool-v1; Task 2 downloads are WildChat-1M and BurstGPT only.
