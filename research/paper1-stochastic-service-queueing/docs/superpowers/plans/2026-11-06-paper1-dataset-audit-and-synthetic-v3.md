# Paper 1 — Dataset Audit & Synthetic-v3-Candidate Implementation Plan

- **Status:** PART A (`V2 Dataset Audit`) **COMPLETED & VERIFIED**; PART B (`Synthetic-v3-Candidate`) **PROPOSED DESIGN ONLY — BLOCKED PENDING HUMAN REVIEW & APPROVAL**
- **Baseline Commit:** `12a273c2e86ab865ef0ed695c2c95c43e8200194`
- **Target Specification:** [`docs/superpowers/specs/2026-11-06-paper1-dataset-audit-v3-design.md`](../specs/2026-11-06-paper1-dataset-audit-v3-design.md)
- **Committed Final Audit Output Directory:** [`docs/superpowers/evidence/v2-dataset-audit-2026-11-06-final-v1/`](../evidence/v2-dataset-audit-2026-11-06-final-v1/) and [`outputs/v2-dataset-audit-2026-11-06-final-v1/`](../../../outputs/v2-dataset-audit-2026-11-06-final-v1/) (synchronized with [`outputs/v2-dataset-audit/`](../../../outputs/v2-dataset-audit/); note that `--overwrite=False` only prevents accidental CLI overwrites and does not enforce OS-level filesystem immutability — cryptographic SHA-256 checksums, commit provenance, and deterministic CLI replay provide the evidentiary guarantee)

---

## 1. Scope & Governance Gate

1. **Part A — V2 Dataset Audit (Executed & Verified):**
   - Reuses `verify_assets()` and `_validate_prompt_rows()` (`src/paper1/nvidia_workload.py`) before performing independent read-only audits of cardinality, unique UTF-8 prompt content, prompt repetition, cross-split similarity, schedule coverage, request-to-prompt lineage, and pinned real-tokenizer qualification.
   - Separates true integrity failures (`FAIL`) from expected synthetic template repetitions (`SYNTHETIC_TEMPLATE_DESIGN_LIMITATION`), pure-Python retained-snapshot BPE verification (`RETAINED_SNAPSHOT_BPE_VERIFIED`), and official `transformers.AutoTokenizer` runtime availability (`INCONCLUSIVE_TOKENIZER_UNAVAILABLE`).
   - Records **`0` observed / executed requests in the provided offline audit evidence** (noting that absence of execution telemetry in audited offline inputs does not by itself prove that no execution occurred outside the audit scope) and makes **no claims** about natural-EOS output-length variability (`N`), CRPS, or tail latency (`p99`) without live GPU measurements.
2. **Part B — Synthetic-v3-Candidate (Design Proposal Only — Do Not Execute Until Approved):**
   - Retained strictly as a design specification in [`docs/superpowers/specs/2026-11-06-paper1-dataset-audit-v3-design.md`](../specs/2026-11-06-paper1-dataset-audit-v3-design.md).
   - Incorporates the four mandatory Codex review amendments:
     1. **Single-user-message contract** matching `src/paper1/tokenization.py` (`messages = [{"role": "user", "content": ...}]`).
     2. **Explicit token-budget search statuses** (`EXACT_FIT`, `INFEASIBLE_MIN_OVERHEAD`, `SEARCH_BUDGET_EXHAUSTED`, `TOKENIZER_UNAVAILABLE`).
     3. **No cherry-picking for Model A accuracy** (prompts selected purely by deterministic pre-inference structural rules; never filtered or tuned on runtime service-time or queueing residuals).
     4. **Independent candidate provenance** (distinct schema, generator version, and manifest digests; zero automatic activation in `configs/nvidia-campaign-v2-*.toml` or `environment/nvidia/release.json`).

---

## 2. Part A Implementation Mapping (Completed)

| Task | Module | Test Suite | Test Count | Status |
|---|---|---|---:|---|
| **A1 — Strict Read-Only Asset Loader** | [`analysis/datasets/v2_loader.py`](../../../analysis/datasets/v2_loader.py) | [`tests/analysis/datasets/test_v2_loader.py`](../../../tests/analysis/datasets/test_v2_loader.py) | 38 | **DONE (PASS)** |
| **A2 — Cardinality, Coverage & Lineage** | [`analysis/datasets/v2_cardinality.py`](../../../analysis/datasets/v2_cardinality.py) | [`tests/analysis/datasets/test_v2_cardinality.py`](../../../tests/analysis/datasets/test_v2_cardinality.py) | 39 | **DONE (PASS)** |
| **A3 — Duplicate, Similarity & Provenance** | [`analysis/datasets/v2_duplicates.py`](../../../analysis/datasets/v2_duplicates.py) | [`tests/analysis/datasets/test_v2_duplicates.py`](../../../tests/analysis/datasets/test_v2_duplicates.py) | 49 | **DONE (PASS)** |
| **A4 — Real-Tokenizer Qualification** | [`analysis/datasets/v2_tokenizer.py`](../../../analysis/datasets/v2_tokenizer.py) | [`tests/analysis/datasets/test_v2_tokenizer.py`](../../../tests/analysis/datasets/test_v2_tokenizer.py) | 53 | **DONE (PASS)** |
| **A5 — V2 Audit CLI & Atomic Reporting** | [`analysis/datasets/cli.py`](../../../analysis/datasets/cli.py) | [`tests/analysis/datasets/test_cli.py`](../../../tests/analysis/datasets/test_cli.py) | 42 | **DONE (PASS)** |
| **Total Part A Suite** | [`analysis/datasets/__init__.py`](../../../analysis/datasets/__init__.py) | `tests/analysis/datasets/` | **221** | **221/221 PASS** |

---

## 3. Part A Scientific Findings Summary (Reconciled)

From [`outputs/v2-dataset-audit-2026-11-06-final-v1/v2-audit-report.json`](../../../outputs/v2-dataset-audit-2026-11-06-final-v1/v2-audit-report.json) and [`outputs/v2-dataset-audit-2026-11-06-final-v1/v2-audit-report.md`](../../../outputs/v2-dataset-audit-2026-11-06-final-v1/v2-audit-report.md):

1. **Prompt-Bank Cardinality & Active Pilot Scoping (`VERIFIED`):**
   - Full-study bank (`environment/nvidia/release-assets-v1/workloads/prompt-bank.json`) contains **1,344 rows** ($2\text{ models} \times 4\text{ splits} \times 3\text{ task classes} \times 7\text{ input lengths} \times 8\text{ variants}$), byte-identical in `prompt_id`, `messages`, `prompt_sha256`, and `expected_input_tokens` to the bank generated by `configs/nvidia-campaign-v2-main.toml`.
   - Active pilot (`configs/nvidia-campaign-v2-pilot.toml`, `30` runs across `9` cells: `P02`–`P05`, `Q01`, `Q03`, `RHO040`, `RHO075`, `RHO092`) exercises **288 prompt-bank rows** (`192` measurement rows in `TRAIN`/`SELECTION` + `96` warmup rows in `WARMUP`, all on `main7b`) at input token targets **$L \in \{64, 256, 1024, 4096\}$** and $(L, M) \in \{(64, 32), (256, 128), (1024, 256), (4096, 512)\}$.
   - **1,056 rows** are explicitly cataloged as unexercised in `PILOT_ONLY` (`672` `external3b` rows + `168` `main7b` `FINAL` rows + `216` `main7b` non-`FINAL` rows at unexercised targets **$L \in \{32, 128, 2048\}$**).
2. **Standardized Schedule Terminology, Coverage & Request-to-Prompt Lineage Across `v1` and `v2` (`VERIFIED`):**
   - **Observed / Executed Requests in Audited Evidence:** **`0`** across all campaigns in the provided offline audit evidence (no request execution telemetry is present in the audited offline inputs; absence of execution telemetry in audited offline inputs does not by itself prove that no execution occurred outside the audit scope). Planned attempt slots are pre-execution budgets/ceilings and are never referred to as completed or observed requests.
   - **Static Closed-Loop Inventory vs. Open-Loop Unit-Rate Skeleton:** Closed-loop and sequential rows (`SEQUENTIAL`, `CLOSED_LOOP`) in `measurement-closed-inventory.jsonl` and `warmup-closed-inventory.jsonl` are fully materialized static schedules. Open-loop rows (`POISSON_RHO`, `PERIODIC_POISSON`) in `measurement-open-skeleton.jsonl` and `warmup-open-skeleton.jsonl` store only unit-rate exponential increments (`unit_rate_exponential_increment`, `integrated_intensity_draw`); actual arrival timestamps (`scheduled_offset_s`) are only frozen after runtime $\hat{\lambda}_{\text{cap}}$ calibration.
   - **Retained `release-assets-v1` Pre-Materialized Inventory (`workloads/*.jsonl`, built from `configs/nvidia-campaign-v1.toml`):** **132 runs** (`96` closed-loop/sequential + `36` open-loop; **264** phase streams), **427,680 pre-materialized attempt slots** (**369,600** measurement attempt slots + **58,080** warmup attempt ceiling slots [$132 \times 440$]; comprising **253,440** static closed-loop/sequential slots + **174,240** open-loop unit-rate skeleton slots), targeting **336,000 post-trim completions** (`123` ordinary runs $\times 2,000$ + `9` tail runs $\times 10,000$), and exercising **744** unique prompt IDs (**480** measurement + **264** warmup) across all 7 targets $L \in \{32, 64, 128, 256, 1024, 2048, 4096\}$. Dual-cap envelope check: **368,195** exact cap matches (`attempt == bank`) + **59,485** valid envelope reductions (`attempt < bank`, all at $L=64, M=32 < 1024$), **0 violations**.
   - **Active `v2-pilot` Schedule (`configs/nvidia-campaign-v2-pilot.toml`):** **30 runs** (`24` closed-loop/sequential + `6` open-loop; **60** phase streams), **13,530 planned attempt slots** (**6,930** measurement attempt budget + **6,600** warmup attempt ceiling [$30 \times 220$]; comprising **10,560** static closed-loop/sequential slots + **2,970** open-loop unit-rate skeleton slots), targeting **6,300 post-trim completions** (in `configs/nvidia-campaign-v2-pilot.toml`: `29` ordinary runs $\times 200 = 5,800$ + `1` tail run [`RHO092`, `SELECTION`, seed `47`] $\times 500 = 500$; matches the `6,300` post-trim completion budget also expressible as `27` ordinary runs $\times 200$ + `3` tail runs $\times 300$), and exercising **288** unique prompt IDs (**192** measurement + **96** warmup) at $L \in \{64, 256, 1024, 4096\}$. Dual-cap envelope check against the 1,344-row bank: **11,048** exact matches + **2,482** valid envelope reductions, **0 violations**.
   - **Full `v2-main` Schedule (`configs/nvidia-campaign-v2-main.toml`):** **186 runs** (`144` closed-loop/sequential + `42` open-loop; **372** phase streams), **623,040 planned attempt slots** (**541,200** measurement attempt budget + **81,840** warmup attempt ceiling [$186 \times 440$]; comprising **380,160** static closed-loop/sequential slots + **242,880** open-loop unit-rate skeleton slots), targeting **492,000 post-trim completions** (`171` ordinary runs $\times 2,000$ + `15` tail runs $\times 10,000$), and exercising **744** unique prompt IDs (**480** measurement + **264** warmup) across all 7 targets $L \in \{32, 64, 128, 256, 1024, 2048, 4096\}$ (**536,228** exact cap matches + **86,812** valid envelope reductions, **0 violations**).
3. **Unique Content & Cross-Split Hygiene (`VERIFIED`):**
   - Across 1,344 model-specific rows, there are **672 unique UTF-8 prompt texts** (`672` per model).
   - **0 cross-split exact duplicates** across `TRAIN`, `SELECTION`, `FINAL`, and `WARMUP`.
   - **1,440 within-split pairs** exceed 5-gram Jaccard similarity $\ge 0.75$ (sensitivity reported at `0.75`, `0.85`, `0.90`); all 1,440 are classified as `SYNTHETIC_TEMPLATE_DESIGN_LIMITATION` (repetitive `fact`/`note`/`word` filler inside the v2 generator) rather than split-leakage defects.
4. **Real-Tokenizer Qualification (`RETAINED_SNAPSHOT_BPE_VERIFIED` / `INCONCLUSIVE_TOKENIZER_UNAVAILABLE` for official `AutoTokenizer`):**
   - Pinned chat template SHA-256 (**`cd8e9439f0570856fd70470bf8889ebd8b5d1107207f67a5efb46e342330527f`**) and model revisions (`a09a35458c702b33eeacc393d103063234e8bc28` and `aa8e72537993ba99e69dfaafa59ed015b17504d1`), along with all 16 retained snapshot files in `environment/nvidia/release-assets-v1/snapshots/{main7b,external3b}`, are **100% byte-verified** (`0` context-length violations; $\max(L + M) = 4,608 \le 8,192$).
   - **Retained Local Snapshot BPE Recount (`RETAINED_SNAPSHOT_BPE_VERIFIED`):** Executing the custom pure-Python `Qwen2RetainedBPETokenizer` (byte-level BPE + NFC normalizer + exact Unicode `\p{L}`/`\p{N}` pre-tokenization + special tokens + pinned chat template validated against `tokenizer_config.json["chat_template"]`, `tokenizer_config.json["added_tokens_decoder"]`, and `tokenizer.json["model"]`/`["normalizer"]`/`["pre_tokenizer"]`) directly from the retained `vocab.json`, `merges.txt`, `tokenizer.json`, and `tokenizer_config.json` in `snapshots/{main7b,external3b}` via `count_chat_input_tokens()` verifies **1,344 / 1,344** prompts with **0 token mismatches**, and automatically cross-checks `encode()` token-ID-for-token-ID against `tokenizers.Tokenizer.from_file` whenever the `tokenizers` package is installed in the runtime environment (`rust_tokenizer_available=False` in the current offline environment where `tokenizers` is not installed).
   - **Official `transformers.AutoTokenizer.from_pretrained(..., local_files_only=True, trust_remote_code=False)` Loader Replay & BPE Cross-Verification (`INCONCLUSIVE_TOKENIZER_UNAVAILABLE`):** Implemented via `verify_bpe_against_autotokenizer()` in `analysis/datasets/v2_tokenizer.py`. Because `transformers` is not installed in the current environment, both `external_transformers_autotokenizer_loader_replay` and `bpe_vs_autotokenizer_equivalence_cross_check` are recorded as **`INCONCLUSIVE_TOKENIZER_UNAVAILABLE`** (`verified=False`) and are **never** marked `VERIFIED` without `transformers`.
   - **Empirical `NATURAL_EOS` Output-Length Distribution ($N$), CRPS, and Queueing Tail Latency ($p_{99}$):** **`NOT_EVALUATED`** (requires live GPU inference).

---

## 4. Protected Asset Checksums & Final Output Provenance

1. **Protected Asset SHA-256 Verification (`100%` Intact on Disk):**
   - `environment/nvidia/release.json` (`sha256: d86dc0316721b37eed59ba7862766649acd36d3037a9373bfa753ba15296ed9d`): **`81 / 81`** protected repository files in `file_digests` verified byte-identical.
   - `environment/nvidia/release-assets-v1/manifest.json` (`sha256: ae468d4dee39dae357166091bbae0f31d7f909d031c5148b896866ab7c640d1b`): **`91 / 91`** asset files in `files`, **`16 / 16`** tokenizer snapshot files in `snapshot_inputs`, and **`68 / 68`** retained `source/` snapshot files in `source_inventory` verified byte-identical via `verify_assets()`, `_verify_tokenizer_receipt()`, and `_verify_source_inventory()` (`0` errors).
   - `outputs/releases/2026-11-02-transfer-bundle-v12/transfer-receipt.json` (`sha256: 44343512fe0e98cf1e02e095ed68f2c713759c1304ffb7e506a95df92299ac1a`): **`149 / 149`** tracked bundle files in `outputs/releases/2026-11-02-transfer-bundle-v12/bundle` verified byte-identical (`0` mismatches, `0` missing; `release_descriptor_sha256` matches `d86dc031...`).
2. **Final Acceptance Output ([`docs/superpowers/evidence/v2-dataset-audit-2026-11-06-final-v1/`](../evidence/v2-dataset-audit-2026-11-06-final-v1/) and [`outputs/v2-dataset-audit-2026-11-06-final-v1/`](../../../outputs/v2-dataset-audit-2026-11-06-final-v1/)):**
   - `v2-audit-report.json`: `a523690c8ff1b0881b1e22c4e54f1e0f6cb8f89cf8fba46d61f91dd1ce5b2115` (`11,034` bytes)
   - `v2-audit-report.md`: `f3de8eaca44c1b6aa2cad00f978d4665bf07eda85a6e301430326330649c7227` (`12,641` bytes)
   - `v2-bank-inventory.csv`: `b41ac0b6f71010a8baab929963d6f1f78857796888f8b333110278da0d26d621` (`329,213` bytes)
   - `v2-attempt-lineage-summary.csv`: `eaaffa4586a9d5f093d0716e0fdeb13b3386867072f0e9f89315465e5f3392fc` (`21,541` bytes)
   - `v2-duplicate-review.csv`: `5948ae39abf70424c36b360b0fc3b49f3793fb67ded58ce019207176b41820f0` (`459,856` bytes)
   - `v2-audit-provenance.json`: `4040b22d8137c7b372b5a6a8a75dc904895a3c76cc6b8415df04dd42cfcd4fdf` (`12,578` bytes in `docs/superpowers/evidence/v2-dataset-audit-2026-11-06-final-v1/`, `provenance_canonical_sha256`: `1e4320ea188e60457442e45c73a5727b219cb3eba73ca8346fe711961439eb6d`; `outputs/v2-dataset-audit-2026-11-06-final-v1/v2-audit-provenance.json` has `sha256: e2bbbe76fec19d835ca2f8ab014d3869a1194dd92bfd6be390931115a9c838c3`, `12,560` bytes, `provenance_canonical_sha256: 55d8dbe8296bcb0ec7c33a9700adf84934465da048fcce8c1cbd1170a57dd1f6` reflecting its own `output_dir`)
3. **Exact Reproduction Command:**
   ```bash
   PYTHONPATH=src:. python3 -m analysis.datasets.cli \
     --asset-root environment/nvidia/release-assets-v1 \
     --campaign-config configs/nvidia-campaign-v2-pilot.toml \
     --output-dir outputs/v2-dataset-audit-repro-check \
     --allow-inconclusive-tokenizer
   ```

---

## 5. Stop Gate Before Part B

Per operator instructions, execution is **stopped after Part A** for human review. No Part B code has been executed, and all 81 files tracked in `environment/nvidia/release.json` as well as all 149 files in `outputs/releases/2026-11-02-transfer-bundle-v12/bundle` remain 100% byte-identical.

