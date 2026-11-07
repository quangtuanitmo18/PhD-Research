# Paper 1 V2 Dataset Audit Report

**Audit Verdict:** `INCONCLUSIVE`  
**Execution Timestamp:** `2026-11-07T10:41:20.357466+00:00`  
**Asset Root:** `environment/nvidia/release-assets-v1`  
**Campaign Config:** `configs/nvidia-campaign-v2-pilot.toml`  
**Observed / Executed Requests in Audited Evidence:** `0` (no observed request execution telemetry is present in the provided offline audit evidence; absence of execution telemetry in audited offline inputs does not by itself prove that no execution occurred outside the audit scope)  

## Executive Summary

This report provides the formal audit verification for Paper 1 synthetic workload dataset assets (Part A).
It validates prompt-bank dimensions, active pilot (`v2-pilot`) planned attempt schedule lineage, full-study (`v2-main`) planned attempt schedule lineage,
retained `v1` pre-materialized attempt inventory lineage, cross-split duplicate hygiene, pairwise 5-gram Jaccard similarity distributions,
and pinned real-tokenizer qualification.

| Audit Subsystem | Status | Key Metric / Verification |
|---|---|---|
| Prompt Bank Cardinality | PASS | 1344 rows (1,344 expected) |
| Retained Pre-Materialized Inventory Lineage (`nvidia-campaign-v1`) | PASS | 427680 pre-materialized attempt slots (369600 measurement + 58080 warmup ceiling across 264 streams; 0 cap violations; 0 observed requests in audited evidence) |
| Active Campaign Schedule (`nvidia-campaign-v2-pilot`) | PASS | 13530 planned attempt slots (6930 measurement attempt budget + 6600 warmup attempt ceiling) across 30 runs; 6300 target post-trim completions; 288 prompts at L=[64, 256, 1024, 4096]; 0 observed requests in audited evidence |
| Full-Study Campaign Schedule (`nvidia-campaign-v2-main`) | PASS | 623040 planned attempt slots (541200 measurement attempt budget + 81840 warmup attempt ceiling) across 186 runs; 492000 target post-trim completions; 744 prompts at L=[32, 64, 128, 256, 1024, 2048, 4096]; 0 observed requests in audited evidence |
| Duplicate & Similarity | PASS | 672 unique texts, 0 cross-split leaks |
| Retained Snapshot BPE Recount (`Qwen2RetainedBPETokenizer`) | `RETAINED_SNAPSHOT_BPE_VERIFIED` | 1344/1344 prompts verified (0 mismatches) |
| BPE vs. Official `AutoTokenizer.from_pretrained` Cross-Check | `INCONCLUSIVE_TOKENIZER_UNAVAILABLE` | `verified=False` (requires `transformers` installed in environment) |
| External `transformers` `AutoTokenizer.from_pretrained` Loader Replay | `INCONCLUSIVE_TOKENIZER_UNAVAILABLE` | 0 context limit violations |
| **Overall Verdict** | **`INCONCLUSIVE`** | **Offline Dataset Verification Closeout (`0` observed requests in audited evidence)** |

## Terminology & Contract Invariants

1. **Planned Attempt Slots (`planned_attempt_slots`) = Measurement Attempt Budget (`measurement_attempt_budget`) + Warmup Attempt Ceiling (`warmup_attempt_ceiling`):**
   - `nvidia-campaign-v2-pilot` (`nvidia-campaign-v2-pilot.toml`, `30` runs / `60` streams): `6,930` measurement attempt budget + `6,600` warmup attempt ceiling = **`13,530` planned attempt slots** (`10,560` static closed-loop/sequential slots + `2,970` open-loop unit-rate skeleton slots).
   - `nvidia-campaign-v2-main` (`nvidia-campaign-v2-main.toml`, `186` runs / `372` streams): `541,200` measurement attempt budget + `81,840` warmup attempt ceiling = **`623,040` planned attempt slots** (`380,160` static closed-loop/sequential slots + `242,880` open-loop unit-rate skeleton slots).
   - `nvidia-campaign-v1` retained pre-materialized inventory (`workloads/*.jsonl`, `132` runs / `264` streams): `369,600` measurement attempt slots + `58,080` warmup attempt ceiling slots = **`427,680` pre-materialized attempt slots** (`253,440` static closed-loop/sequential slots + `174,240` open-loop unit-rate skeleton slots).
2. **Target Post-Trim Completions (`target_post_trim_completions`):**
   - `nvidia-campaign-v2-pilot` (`nvidia-campaign-v2-pilot.toml`): **`6,300` target post-trim completions** (`29` ordinary runs $\times 200 = 5,800$ + `1` tail run $\times 500 = 500$).
   - `nvidia-campaign-v2-main` (`nvidia-campaign-v2-main.toml`): **`492,000` target post-trim completions** (`171` ordinary runs $\times 2,000 = 342,000$ + `15` tail runs $\times 10,000 = 150,000$).
   - `nvidia-campaign-v1` (`workloads/campaign.json`): **`336,000` target post-trim completions** (`123` ordinary runs $\times 2,000 = 246,000$ + `9` tail runs $\times 10,000 = 90,000$).
3. **Static Closed-Loop Inventory vs. Open-Loop Unit-Rate Skeleton:**
   - Closed-loop and sequential rows (`SEQUENTIAL`, `CLOSED_LOOP`) in `measurement-closed-inventory.jsonl` and `warmup-closed-inventory.jsonl` are fully materialized static schedules.
   - Open-loop rows (`POISSON_RHO`, `PERIODIC_POISSON`) in `measurement-open-skeleton.jsonl` and `warmup-open-skeleton.jsonl` store only unit-rate exponential increments (`unit_rate_exponential_increment`, `integrated_intensity_draw`). Actual arrival timestamps (`scheduled_offset_s`) are only frozen after runtime $\hat{\lambda}_{\text{cap}}$ capacity calibration.
4. **Observed / Executed Requests in Audited Evidence (`observed_executed_requests`):**
   - **`0` observed / executed requests in the provided offline audit evidence.** Planned attempt slots are pre-execution budgets/ceilings and are never referred to as completed or observed requests. Note that absence of execution telemetry in the audited offline inputs does not by itself prove that no execution occurred outside the audit scope.

## Prompt Bank Cardinality Audit

- **Total Bank Prompts:** 1344
- **Valid Full-Study Cardinality (1,344):** `True`
- **Models:** external3b: 672, main7b: 672
- **Splits:** FINAL: 336, SELECTION: 336, TRAIN: 336, WARMUP: 336
- **Tasks:** BOUNDED_SUMMARIZATION: 448, SYNTHETIC_RETRIEVAL: 448, TEXT_CONTINUATION: 448
- **Active Pilot Exercised Prompts:** 288 (`L = [64, 256, 1024, 4096]`)
- **Active Pilot Unexercised Prompts:** 1056 (`unexercised L = [32, 128, 2048]`, plus `external3b` and `FINAL` split)

### Input Length Targets

| Target Tokens | Count | Expected | Active in Pilot (`v2-pilot`) |
|---|---|---|---|
| 32 | 192 | 192 | NO (Full-Study / Dev / Final) |
| 64 | 192 | 192 | YES |
| 128 | 192 | 192 | NO (Full-Study / Dev / Final) |
| 256 | 192 | 192 | YES |
| 1024 | 192 | 192 | YES |
| 2048 | 192 | 192 | NO (Full-Study / Dev / Final) |
| 4096 | 192 | 192 | YES |

## Active Pilot Lineage & Coverage

### 1. Retained `release-assets-v1` Pre-Materialized Inventory (`workloads/*.jsonl`)

- **Expanded Runs / Streams:** 132 runs (96 closed-loop/sequential + 36 open-loop; 264 phase streams)
- **Pre-Materialized Planned Attempt Slots:** 427680 (369600 measurement attempt slots + 58080 warmup attempt ceiling slots across 264 phase streams)
- **Static Closed-Loop Attempt Slots:** 253440 (211200 measurement + 42240 warmup ceiling)
- **Open-Loop Unit-Rate Skeleton Slots:** 174240 (158400 measurement + 15840 warmup ceiling; arrival timestamps frozen only after runtime $\hat{\lambda}_{\text{cap}}$ calibration)
- **Target Post-Trim Completions (`nvidia-campaign-v1`):** 336000 (123 ordinary runs $\times 2000$ + 9 tail runs $\times 10000$)
- **Observed / Executed Requests in Audited Evidence:** 0
- **Unique Prompt IDs Exercised:** 744
- **Input Token Targets Exercised:** `[32, 64, 128, 256, 1024, 2048, 4096]`
- **Lineage Integrity Valid:** `True`
- **Dual-Cap Matches (attempt == bank):** 368195
- **Dual-Cap Envelopes (attempt < bank):** 59485
- **Dual-Cap Violations (attempt > bank):** 0
- **Unresolved Prompt IDs:** 0
- **Duplicate Request IDs:** 0

### 2. Active Campaign Schedule (`nvidia-campaign-v2-pilot`, `nvidia-campaign-v2-pilot.toml`)

- **Expanded Runs / Streams:** 30 runs (24 closed-loop/sequential + 6 open-loop; 60 phase streams)
- **Planned Attempt Slots:** 13530 (6930 measurement attempt budget + 6600 warmup attempt ceiling)
- **Static Closed-Loop Attempt Slots:** 10560 (5280 measurement + 5280 warmup ceiling)
- **Open-Loop Unit-Rate Skeleton Slots:** 2970 (1650 measurement + 1320 warmup ceiling)
- **Target Post-Trim Completions:** 6300 (29 ordinary runs $\times 200$ + 1 tail run $\times 500$)
- **Observed / Executed Requests in Audited Evidence:** 0
- **Unique Prompt IDs Exercised:** 288 (192 measurement + 96 warmup)
- **Exercised Models:** `['main7b']`
- **Exercised Splits:** `['SELECTION', 'TRAIN', 'WARMUP']`
- **Exercised Input Token Targets (`L`):** `[64, 256, 1024, 4096]`
- **Exercised `(L, M)` Pairs:** `[(64, 32), (256, 128), (1024, 256), (4096, 512)]`
- **Schedule Lineage Valid:** `True`
- **Dual-Cap Matches (attempt == bank):** 11048
- **Dual-Cap Envelopes (attempt < bank):** 2482
- **Dual-Cap Violations (attempt > bank):** 0

### 3. Full-Study Campaign Schedule (`nvidia-campaign-v2-main`, `nvidia-campaign-v2-main.toml`)

- **Expanded Runs / Streams:** 186 runs (144 closed-loop/sequential + 42 open-loop; 372 phase streams)
- **Planned Attempt Slots:** 623040 (541200 measurement attempt budget + 81840 warmup attempt ceiling)
- **Static Closed-Loop Attempt Slots:** 380160 (316800 measurement + 63360 warmup ceiling)
- **Open-Loop Unit-Rate Skeleton Slots:** 242880 (224400 measurement + 18480 warmup ceiling)
- **Target Post-Trim Completions:** 492000 (171 ordinary runs $\times 2000$ + 15 tail runs $\times 10000$)
- **Observed / Executed Requests in Audited Evidence:** 0
- **Unique Prompt IDs Exercised:** 744 (480 measurement + 264 warmup)
- **Exercised Models:** `['external3b', 'main7b']`
- **Exercised Splits:** `['FINAL', 'SELECTION', 'TRAIN', 'WARMUP']`
- **Exercised Input Token Targets (`L`):** `[32, 64, 128, 256, 1024, 2048, 4096]`
- **Exercised `(L, M)` Pairs:** `[(32, 16), (64, 32), (64, 1024), (128, 64), (256, 128), (1024, 256), (2048, 512), (4096, 512)]`
- **Schedule Lineage Valid:** `True`
- **Dual-Cap Matches (attempt == bank):** 536228
- **Dual-Cap Envelopes (attempt < bank):** 86812
- **Dual-Cap Violations (attempt > bank):** 0

## Duplicate & Similarity Review

- **Unique UTF-8 Texts:** 672
- **Unique SHA-256 Hashes (Global):** 672
- **Cross-Split Duplicates:** 0
- **High-Similarity Pairs (>= 0.75 Jaccard):** 1440
- **Duplicate Hygiene Clean:** `True`

All flagged similarity pairs correspond to deterministic synthetic template design constraints
within expected parameter variants, with zero cross-split data leakage.

## Tokenizer Qualification

- **External `transformers.AutoTokenizer.from_pretrained` Loader Status:** `INCONCLUSIVE_TOKENIZER_UNAVAILABLE`
- **BPE (`Qwen2RetainedBPETokenizer`) vs. Official `AutoTokenizer.from_pretrained` Equivalence Status:** `INCONCLUSIVE_TOKENIZER_UNAVAILABLE` (`verified=False`, `0` mismatches)
- **Retained Local Snapshot BPE Recount Status:** `RETAINED_SNAPSHOT_BPE_VERIFIED` (`1344` prompts checked, `0` mismatches)
- **Pinned Chat Template SHA-256 (`cd8e9439f0570856fd70470bf8889ebd8b5d1107207f67a5efb46e342330527f`):** `True`
- **Model Revisions Verified:** `True`
- **Snapshot File Provenance Verified:** `True`
- **Context Length Violations (> 8192):** 0
- **Token Count Mismatches:** 0
- **Details:** INCONCLUSIVE: transformers library not available (No module named 'transformers'). Retained snapshot BPE recount: 1344/1344 prompts verified with 0 mismatches.
Official AutoTokenizer.from_pretrained loader replay and BPE-vs-AutoTokenizer cross-verification remain INCONCLUSIVE_TOKENIZER_UNAVAILABLE.
Operator instruction: Install transformers in the runtime environment.

## Reproducibility & Artifact Integrity

To reproduce all 6 audit artifacts (`v2-audit-report.json`, `v2-audit-report.md`, `v2-bank-inventory.csv`, `v2-attempt-lineage-summary.csv`, `v2-duplicate-review.csv`, `v2-audit-provenance.json`) into a fresh output directory:

```bash
PYTHONPATH=src:. python3 -m analysis.datasets.cli \
  --asset-root environment/nvidia/release-assets-v1 \
  --campaign-config configs/nvidia-campaign-v2-pilot.toml \
  --output-dir outputs/v2-dataset-audit-repro-check \
  --allow-inconclusive-tokenizer
```

- **Committed Closeout Bundle Locations:** `docs/superpowers/evidence/v2-dataset-audit-2026-11-07-final-v2/` (official acceptance bundle published into a new non-existent versioned directory with `overwrite=False`) and `docs/superpowers/evidence/v2-dataset-audit-2026-11-06-final-v1/` (retained untouched as a historical Round 1 artifact whose `v2-audit-provenance.json` records `overwrite=True`)
- **Publication Semantics, Provenance & Checksum Guarantee:** When `--output-dir` is a new non-existent directory and `--overwrite=False` (default and required for official acceptance evidence), `publish_artifacts_atomically()` stages all 6 artifacts in a sibling directory and publishes them via a single `os.replace(stage_dir, output_dir)` directory rename (without `fsync`). When `--output-dir` already exists (such as when `--overwrite` is enabled), replacement uses a two-step `os.replace` (`output_dir -> backup_dir`, then `stage_dir -> output_dir`) with best-effort rollback on caught Python exceptions; this two-step overwrite path is not an atomic transaction and is not crash-safe across process kill (`SIGKILL`) or power loss. Furthermore, `--overwrite=False` only guards against accidental CLI overwrite and does not enforce OS-level filesystem immutability; `v2-audit-provenance.json` (`git_commit` / `git_head_at_execution`, `git_worktree_dirty`, `source_file_hashes`, and `output_artifact_hashes`) plus deterministic CLI replay provide the evidentiary guarantee.
