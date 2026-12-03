# Paper 1 — V2 Dataset Audit & Synthetic-v3-Candidate Design Specification

- **Document Status:**
  - **Part A (`V2 Dataset Audit`):** Implemented & Verified (`227/227` unit tests PASS; Scientific Evidence Reconciliation & Code Review Hardening completed).
  - **Part B (`Synthetic-v3-Candidate`):** **Design Proposal Only (`CANDIDATE_OFFLINE_ONLY`)** — awaits explicit human review and approval before any code implementation.
- **Baseline Commit:** `12a273c2e86ab865ef0ed695c2c95c43e8200194`
- **Implementation Plan:** [`docs/superpowers/plans/2026-11-06-paper1-dataset-audit-and-synthetic-v3.md`](../plans/2026-11-06-paper1-dataset-audit-and-synthetic-v3.md)
- **Committed Final Audit Output Directories:**
  - **Official Acceptance Bundle (`overwrite=False`, new versioned directory):** [`docs/superpowers/evidence/v2-dataset-audit-2026-11-07-final-v2/`](../evidence/v2-dataset-audit-2026-11-07-final-v2/) and [`outputs/v2-dataset-audit-2026-11-07-final-v2/`](../../../outputs/v2-dataset-audit-2026-11-07-final-v2/)
  - **Retained Historical Round 1 Artifact (`overwrite=True`, untouched):** [`docs/superpowers/evidence/v2-dataset-audit-2026-11-06-final-v1/`](../evidence/v2-dataset-audit-2026-11-06-final-v1/) and [`outputs/v2-dataset-audit-2026-11-06-final-v1/`](../../../outputs/v2-dataset-audit-2026-11-06-final-v1/)
  - **Publication Semantics & Evidentiary Guarantee:** When publishing into a new non-existent directory with `overwrite=False` (default and required for official acceptance evidence), `publish_artifacts_atomically()` stages all 6 files in a sibling directory and publishes them via a single `os.replace(stage_dir, output_dir)` rename (without `fsync`). When `--overwrite` is used on an already-existing directory, replacement uses a two-step `os.replace` (`output_dir -> backup_dir`, then `stage_dir -> output_dir`) with best-effort rollback on caught Python exceptions (not a single atomic transaction and not crash-safe across `SIGKILL` or power loss). `--overwrite=False` only guards against accidental CLI overwrite and does not enforce OS-level filesystem immutability — cryptographic SHA-256 checksums, commit provenance, and deterministic CLI replay provide the evidentiary guarantee.

---

## 1. Scientific Rationale & Separation of Verification Layers

Paper 1 models conditional request-level service-time distributions and their propagation to queueing latency predictions under continuous batching (`Q0`, `Q1-serial`, `Q1-state`, `Q2`, `Model A`, and conditional `Model B`).

To prevent conflating software checks with empirical model behavior, this specification enforces three strictly separated verification layers:

1. **Layer 1 — Structural & Lineage Verification (Offline, `0` Observed / Executed Requests in Audited Evidence):**
   - Verifies file integrity (SHA-256), prompt-bank cardinality ($2 \times 4 \times 3 \times 7 \times 8 = 1,344$), request-to-prompt lineage across both the retained `release-assets-v1` pre-materialized inventory (`427,680` pre-materialized attempt slots = `369,600` measurement attempt slots + `58,080` warmup attempt ceiling slots [$132 \times 440$], comprising `253,440` static closed-loop/sequential slots + `174,240` open-loop unit-rate skeleton slots across `132` runs / `264` streams; targeting `336,000` post-trim completions) and the active `v2` campaign schedules:
     - `v2-pilot` (`30` runs / `60` streams): **`13,530` planned attempt slots** (`6,930` measurement attempt budget + `6,600` warmup attempt ceiling [$30 \times 220$]; `10,560` static closed-loop/sequential + `2,970` open-loop unit-rate skeleton), targeting **`6,300` post-trim completions** (`29` ordinary runs $\times 200 = 5,800$ + `1` tail run [`RHO092`, `SELECTION`, seed `47`] $\times 500 = 500$), exercising `288` prompts at $L \in \{64, 256, 1024, 4096\}$.
     - `v2-main` (`186` runs / `372` streams): **`623,040` planned attempt slots** (`541,200` measurement attempt budget + `81,840` warmup attempt ceiling [$186 \times 440$]; `380,160` static closed-loop/sequential + `242,880` open-loop unit-rate skeleton), targeting **`492,000` post-trim completions** (`171` ordinary runs $\times 2,000$ + `15` tail runs $\times 10,000$), exercising `744` prompts across all 7 input targets.
   - Distinguishes **static closed-loop inventory** (`SEQUENTIAL`, `CLOSED_LOOP`) from **open-loop unit-rate skeleton** rows (`POISSON_RHO`, `PERIODIC_POISSON`, which store only `unit_rate_exponential_increment` and `integrated_intensity_draw` statically; actual arrival timestamps `scheduled_offset_s` are only frozen after runtime $\hat{\lambda}_{\text{cap}}$ calibration).
   - Enforces dual-cap envelope validity ($\text{attempt cap} \le \text{bank cap}$), cross-split leakage hygiene (`TRAIN`, `SELECTION`, `FINAL`, `WARMUP`), and records **`observed_executed_requests = 0`** in the provided offline audit evidence (noting that absence of execution telemetry in audited offline inputs does not by itself prove that no execution occurred outside the audit scope; planned attempt slots are never referred to as completed or observed requests).
2. **Layer 2 — Pinned Real-Tokenizer Qualification (Offline with Local HF Snapshot):**
   - Verifies that every prompt achieves exact target input length $L$ under `paper1.tokenization.count_chat_input_tokens()` using pinned Qwen2.5 tokenizer revisions (`a09a35458c702b33eeacc393d103063234e8bc28` and `aa8e72537993ba99e69dfaafa59ed015b17504d1`) and pinned chat template SHA-256 (`cd8e9439f0570856fd70470bf8889ebd8b5d1107207f67a5efb46e342330527f`).
   - Strictly separates:
     1. **Retained Local Snapshot BPE Qualification (`RETAINED_SNAPSHOT_BPE_VERIFIED`):** Pure-Python `Qwen2RetainedBPETokenizer` recount (`1,344 / 1,344` prompts recounted with `0` mismatches against `environment/nvidia/release-assets-v1/snapshots/{main7b,external3b}`, validated against `tokenizer_config.json["chat_template"]`, `tokenizer_config.json["added_tokens_decoder"]`, and `tokenizer.json["model"]`/`["normalizer"]`/`["pre_tokenizer"]` with exact Unicode `\p{L}`/`\p{N}` pre-tokenization, and automatically cross-checked token-ID-for-token-ID against `tokenizers.Tokenizer.from_file` whenever the `tokenizers` package is installed in the runtime environment [`rust_tokenizer_available=False` in the current offline environment where `tokenizers` is not installed]).
     2. **Official `transformers.AutoTokenizer.from_pretrained(..., local_files_only=True, trust_remote_code=False)` Loader Replay & BPE Cross-Verification (`INCONCLUSIVE_TOKENIZER_UNAVAILABLE`):** Implemented via `verify_bpe_against_autotokenizer()`. When `transformers` is not installed in the runtime environment, both `external_transformers_autotokenizer_loader_replay` and `bpe_vs_autotokenizer_equivalence_cross_check` are recorded as **`INCONCLUSIVE_TOKENIZER_UNAVAILABLE`** (`verified=False`) and are **never** marked `VERIFIED`; synthetic test fixtures can never produce a `LOCAL_TOKENIZER_VERIFIED` pass.
3. **Layer 3 — Empirical Output-Behavior Validation (Requires Real GPU Inference — `NOT_EVALUATED` Offline):**
   - Evaluates the actual distribution of generated output lengths $N$ under `NATURAL_EOS`, EOS-vs-cap termination rates, within-prompt vs. between-prompt variability, and downstream `Model A` / queueing accuracy (CRPS, $p_{99}$).
   - **Cannot be established offline.** Neither `v2` nor `synthetic-v3-candidate` may be claimed to improve `NATURAL_EOS` behavior prior to live GPU measurements.

---

## 2. Part A — V2 Dataset Audit Architecture & Provenance (Implemented)

Part A reuses existing workload validators (`src/paper1/nvidia_workload.py`) and adds five read-only audit modules under [`analysis/datasets/`](../../../analysis/datasets/):

- [`analysis/datasets/v2_loader.py`](../../../analysis/datasets/v2_loader.py): Strict read-only ingestion (`O_NOFOLLOW`, path-traversal guards, raw byte SHA-256 verification, duplicate ID rejection, streaming JSONL reader).
- [`analysis/datasets/v2_cardinality.py`](../../../analysis/datasets/v2_cardinality.py): Full-study bank cardinality ($1,344$ rows) vs. active pilot coverage ($288$ exercised rows at $L \in \{64, 256, 1024, 4096\}$ and $1,056$ unexercised rows in `configs/nvidia-campaign-v2-pilot.toml`), 1-to-1 attempt resolution across the retained `release-assets-v1` inventory ($427,680$ pre-materialized attempt slots: $368,195$ exact cap matches + $59,485$ valid envelope reductions, $0$ violations) as well as deterministic schedule lineage for `v2-pilot` ($13,530$ planned attempt slots across $30$ runs, $6,300$ target post-trim completions: $11,048$ exact cap matches + $2,482$ valid envelope reductions, $0$ violations) and `v2-main` ($623,040$ planned attempt slots across $186$ runs, $492,000$ target post-trim completions: $536,228$ exact cap matches + $86,812$ valid envelope reductions, $0$ violations), with `observed_executed_requests = 0` in the provided offline audit evidence.
- [`analysis/datasets/v2_duplicates.py`](../../../analysis/datasets/v2_duplicates.py): Exact UTF-8 text deduplication ($672$ unique texts across $1,344$ model-specific rows), cross-split duplicate verification ($0$ cross-split leaks), and character 5-gram Jaccard similarity scanning at sensitivity thresholds `0.75`, `0.85`, and `0.90` ($1,440$ within-split template pairs flagged as `SYNTHETIC_TEMPLATE_DESIGN_LIMITATION`).
- [`analysis/datasets/v2_tokenizer.py`](../../../analysis/datasets/v2_tokenizer.py): Pinned chat-template SHA-256 (`cd8e9439f0570856fd70470bf8889ebd8b5d1107207f67a5efb46e342330527f`) and model revision checks, context-length verification ($\max(L + M) = 4,608 \le 8,192$), direct Qwen2 BPE recount against retained snapshots (`RETAINED_SNAPSHOT_BPE_VERIFIED`: `1,344 / 1,344` prompts verified with `0` mismatches), `verify_bpe_against_autotokenizer()` equivalence check against `transformers.AutoTokenizer.from_pretrained(..., local_files_only=True, trust_remote_code=False)`, anti-spoofing fixture guards, and explicit `INCONCLUSIVE_TOKENIZER_UNAVAILABLE` reporting when offline environments lack the external `transformers` package.
- [`analysis/datasets/cli.py`](../../../analysis/datasets/cli.py): Staged report generator (single `os.replace(stage_dir, output_dir)` rename without `fsync` when publishing into a new non-existent directory with `overwrite=False`; best-effort two-step `os.replace` with caught-Python-exception rollback when `--overwrite` is used on an existing directory, which is not crash-safe across `SIGKILL` or power loss) producing the 6 canonical artifacts:
  - **Official Acceptance Bundle (`overwrite=False`, new versioned directory: [`docs/superpowers/evidence/v2-dataset-audit-2026-11-07-final-v2/`](../evidence/v2-dataset-audit-2026-11-07-final-v2/) and [`outputs/v2-dataset-audit-2026-11-07-final-v2/`](../../../outputs/v2-dataset-audit-2026-11-07-final-v2/)):**
    - `v2-audit-report.json`: `882fd25c99d1557f110efb4228781c4c0c3a1905452efd74c2462ea48fdfbd07` (`11,306` bytes)
    - `v2-audit-report.md`: `06bf8f403dba8a0055dc1b345188e5c4730657c6c3d22dfd83199470cd002693` (`13,412` bytes)
    - `v2-bank-inventory.csv`: `b41ac0b6f71010a8baab929963d6f1f78857796888f8b333110278da0d26d621` (`329,213` bytes)
    - `v2-attempt-lineage-summary.csv`: `eaaffa4586a9d5f093d0716e0fdeb13b3386867072f0e9f89315465e5f3392fc` (`21,541` bytes)
    - `v2-duplicate-review.csv`: `5948ae39abf70424c36b360b0fc3b49f3793fb67ded58ce019207176b41820f0` (`459,856` bytes)
    - `v2-audit-provenance.json`: `47bbbaa447febb021a3888bbbd325f7124ffe723c641fc8ebfa5380276591efd` (`12,985` bytes; `provenance_canonical_sha256`: `652ee025f0ca0b46029875d74c5d6face84efa0789ea883befe04e79fe239976`, `git_commit` / `git_head_at_execution`: `430dd15ec86fdaca01b90263c8de94a88e29080a`, `git_worktree_dirty`: `true`, `arguments.overwrite`: `"False"`)
  - **Retained Historical Round 1 Artifact (`overwrite=True`, untouched: [`docs/superpowers/evidence/v2-dataset-audit-2026-11-06-final-v1/`](../evidence/v2-dataset-audit-2026-11-06-final-v1/) and [`outputs/v2-dataset-audit-2026-11-06-final-v1/`](../../../outputs/v2-dataset-audit-2026-11-06-final-v1/)):**
    - `v2-audit-report.json`: `cbefab55b771c68594f5551bc9c2db3f93d5d2f57090b3b09860378e96f43101` (`11,306` bytes)
    - `v2-audit-report.md`: `06ae116df61a14a4e1167f9b12c8f650212f49431c05d54647379b2a638f3884` (`12,696` bytes)
    - `v2-bank-inventory.csv`: `b41ac0b6f71010a8baab929963d6f1f78857796888f8b333110278da0d26d621` (`329,213` bytes)
    - `v2-attempt-lineage-summary.csv`: `eaaffa4586a9d5f093d0716e0fdeb13b3386867072f0e9f89315465e5f3392fc` (`21,541` bytes)
    - `v2-duplicate-review.csv`: `5948ae39abf70424c36b360b0fc3b49f3793fb67ded58ce019207176b41820f0` (`459,856` bytes)
    - `v2-audit-provenance.json`: `0404cad3b431fa4945a54d41aae8fc44c4088afa1233773e8112ab88dc656e62` (`12,984` bytes; `provenance_canonical_sha256`: `663c058f794cae2a62d9cb5d9ed8edebf2f8b68253bffc0f87db433125623372`, `git_commit` / `git_head_at_execution`: `e8be16553099f312ab1cf25f30a0a49059784e86`, `git_worktree_dirty`: `true`, `arguments.overwrite`: `"True"`)

### 2.1 Architecture & LOC Justification (Reviewer Notes)

1. **Reuse of Existing Workload & Tokenization Validators (`src/paper1/`):**
   - `verify_assets()`, `_validate_prompt_rows()`, `_iter_attempt_rows()`, `_verify_tokenizer_receipt()`, and `_verify_source_inventory()` in `src/paper1/nvidia_workload.py` remain the single source of truth for schema parsing, deterministic schedule expansion (`v2-pilot` / `v2-main`), and baseline asset verification (`read_v2_assets()` invokes `verify_assets()`, `_verify_tokenizer_receipt()`, and `_verify_source_inventory()` on Task 2 manifests, and `audit_campaign_schedule_lineage()` invokes `_validate_prompt_rows()` and `_iter_attempt_rows()` directly rather than re-implementing schedule generation).
   - `paper1.tokenization.count_chat_input_tokens()` is called directly by `audit_tokenization()` so that offline BPE recounting exercises the exact production token-counting entrypoint and chat-template SHA-256 enforcement.
   - Where `analysis/datasets/` adds dedicated logic (`v2_loader.py`, `v2_cardinality.py`, `v2_duplicates.py`, `v2_tokenizer.py`), it provides capabilities absent from `nvidia_workload.py`: OS-level `O_NOFOLLOW` symlink/hardlink rejection, cross-campaign (`v1` retained inventory vs. `v2-pilot` vs. `v2-main`) schedule reconciliation, 5-gram Jaccard near-duplicate sensitivity analysis, and offline BPE recounting without `transformers`.
2. **Test Independence (`tests/analysis/datasets/`):**
   - The `227` dataset audit tests construct independent synthetic JSONL/TOML fixtures, adversarial symlink/hardlink/path-traversal attacks, mutated BPE merges/vocabularies, and corrupted chat templates rather than mirroring implementation formulas or importing internal constants from the functions under test.
3. **Single-User Chat Template Rendering & Dual-Path BPE Verification (`Qwen2RetainedBPETokenizer`):**
   - `Qwen2RetainedBPETokenizer` extracts the default system prompt and `<|im_start|>`/`<|im_end|>` message framing directly from `tokenizer_config.json["chat_template"]` (verifying `verify_template_sha256()` against the pinned digest `cd8e9439...`), enforces the single-user-message contract (`[{"role": "user", "content": prompt_text}]`) via `_render_single_user_chat_template()` and `apply_chat_template(..., tokenize=True, add_generation_prompt=True)`, and validates special tokens against `tokenizer_config.json["added_tokens_decoder"]` and normalizer/pre-tokenizer rules against `tokenizer.json`.
   - When the Rust `tokenizers` library is installed, `Qwen2RetainedBPETokenizer.encode()` automatically cross-checks every rendered prompt token-ID-for-token-ID against `tokenizers.Tokenizer.from_file(snapshot_dir / "tokenizer.json").encode(text, add_special_tokens=False).ids`. Full `transformers.AutoTokenizer.apply_chat_template()` replay remains honestly reported as `INCONCLUSIVE_TOKENIZER_UNAVAILABLE` until `transformers` is installed.
4. **Scoped Provenance Checks for Paper 1 Frozen Assets:**
   - Provenance verification (`v2-audit-provenance.json` and `cli.py`) is strictly scoped to Paper 1's frozen release descriptors (`environment/nvidia/release.json`, `environment/nvidia/release-assets-v1/manifest.json`, `environment/nvidia/release-assets-v1/snapshots/{main7b,external3b}`, and `outputs/releases/2026-11-02-transfer-bundle-v12/transfer-receipt.json`) plus the 6 audit output artifacts, ensuring reviewers can cryptographically verify that no frozen Paper 1 asset was mutated during the audit.

---

## 3. Part B — Synthetic-v3-Candidate Design Proposal (Pending Approval)

> **Governance Gate:** This section is a design proposal only. If approved after Part A review, implementation must strictly enforce the four Codex review amendments specified below.

### 3.1 Mandatory Codex Review Amendments for Part B

1. **Single-User-Message Contract (`messages` Format):**
   - Every candidate prompt row must conform to the exact single-user-message structure enforced by `paper1.tokenization.count_chat_input_tokens()`:
     ```json
     [{"role": "user", "content": "<rendered prompt text>"}]
     ```
   - Multi-turn chat histories or custom system messages that bypass the pinned Qwen chat-template prefix/suffix contract are prohibited.
2. **Explicit Token-Budget Search Statuses:**
   - The exact token-budget fitter (`fit_exact_prompt`) must never silently truncate, pad with meaningless repeated tokens, or alter target $L$.
   - Every `(model_id, split, task_class, input_tokens_target, variant_index)` cell must terminate in one of four explicit machine-readable statuses:
     - `EXACT_FIT`: Verified $L_{\text{actual}} == L_{\text{target}}$ under the pinned real Qwen tokenizer.
     - `INFEASIBLE_MIN_OVERHEAD`: The minimum semantically coherent prompt plus pinned chat-template framing already exceeds $L_{\text{target}}$ (expected risk at $L = 32$).
     - `SEARCH_BUDGET_EXHAUSTED`: Bounded combinatorial expansion over coherent clauses terminated without hitting exact $L_{\text{target}}$.
     - `TOKENIZER_UNAVAILABLE`: Pinned real tokenizer snapshot is absent offline; candidate cell remains `INCONCLUSIVE`.
3. **No Cherry-Picking for Model A Accuracy:**
   - Candidate prompts must be generated and frozen purely from deterministic, pre-inference structural rules (SHA-256 seed derivation from `(schema_version, generator_version, split, task_class, variant_index)`).
   - Prompts must **never** be selected, filtered, or re-seeded based on observed model outputs, EOS stopping rates, service-time residuals, or `Model A` / queueing prediction error.
4. **Independent Candidate Provenance & Non-Activation:**
   - `synthetic-v3-candidate` must carry its own `schema_version` (`paper1-synthetic-v3-candidate-v1`), `generator_version`, `source_group_id`, and `candidate-manifest.json` SHA-256 ledger.
   - It must remain `CANDIDATE_OFFLINE_ONLY` and must not overwrite or replace `environment/nvidia/release-assets-v1` or modify any `configs/nvidia-campaign-v2-*.toml` file unless authorized by a separate, human-approved protocol amendment.

### 3.2 Proposed Controlled Semantic Families (`v3_candidate`)

- **`SYNTHETIC_RETRIEVAL` (In-Prompt Fact Lookup):**
  - Embeds a structured synthetic key-value ledger or fact table with distractor entries and a single deterministic lookup question.
  - Stores a deterministic reference answer for structural verification (honestly labeled as in-prompt lookup rather than external RAG).
- **`BOUNDED_SUMMARIZATION` (Multi-Fact Report Summarization):**
  - Embeds a coherent synthetic incident/operations report containing distinct factual clauses and a bounded summarization instruction.
  - Stores the checklist of source facts without fabricating a gold model completion.
- **`TEXT_CONTINUATION` (Structured Context Continuation):**
  - Provides a grammatically complete, domain-neutral opening passage with explicit style and continuation instructions, avoiding repetitive token padding.

### 3.3 Split Isolation & Group Disjointness

- Semantic `source_group_id` values are partitioned across `TRAIN`, `SELECTION`, `FINAL`, and `WARMUP` **before** length fitting so that length realizations ($L \in \{32, 64, 128, 256, 1024, 2048, 4096\}$) of the same semantic scenario remain confined to a single split.
- Cross-split reuse of any `source_group_id` or normalized clause inventory is a hard validation failure (`FAIL`).
