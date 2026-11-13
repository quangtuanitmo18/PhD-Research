---
title: "Real-prompt workload pool and frozen Paper A slice — research plan"
type: plan
created: 2026-11-10
updated: 2026-11-10
status: pre-registered   # 2026-11-10: researcher delegated the threshold choice to Claude in chat ("bạn quyết cho tôi"); H1-H3 and F1-F3 frozen from here
methodology: quantitative
author: mixed
design: "docs/specs/2026-11-09-paper1-workload-dataset-design.md"
category: B
---

# Real-prompt workload pool and frozen Paper A slice — Research Plan

> **For agentic workers:** execute task by task (`research-superpowers:executing-research-plan`);
> code tasks are expanded in Claude Code with `superpowers:writing-plans` -> TDD. All CLAUDE.md
> guardrails apply. Tasks marked **[USER]** need the researcher; tasks marked **[GATE]** stop the
> plan until passed.

**Research Question:** Does a frozen, user-partitioned slice of real WildChat prompts, stratified
by output-length family, give Paper A a realistic and analysable output-length (N) workload with
two distinguishable CV(N) regimes, without leakage across splits or across papers?

**Hypotheses (pre-registered once confirmed):**

- **H1 (coverage):** After filtering and partitioning, every (family F1-F5 x L-bin) cell of the
  Paper A slice that is not declared EMPTY holds >= 64 distinct prompts in each of TRAIN,
  SELECTION and FINAL, and each of the four MIX marks (64, 256, 1024, 4096) has >= 3 non-EMPTY
  families. The total number of EMPTY cells (of 35) is reported, not thresholded.
- **H2 (label reliability):** Agreement between the frozen prompt-only labeller and the
  researcher's hand labels on a stratified sample of 300 prompts reaches Cohen's kappa >= 0.70.
- **H3 (two CV(N) regimes, within-mark; amended 2026-11-11 before any data):** On NVIDIA
  DEVELOPMENT runs, for each MIX mark m with cap M >= 128 (m = 256, 1024, 4096), the ratio
  R_m = CV(N | MIX2, m) / CV(N | MIX1, m) is computed with a 95 % cluster-bootstrap CI
  (resampling prompts within runs, B = 2,000). H3 is supported if the CI lower bound of R_m
  exceeds 1.25 in at least 2 of these 3 marks. The 64 mark (cap 32) is excluded because most
  outputs hit the cap there, so CV(N) is near zero for both mixes and the ratio is unstable.
  Rationale for within-mark: both mixes give each mark 25 % weight and caps differ 32–512, so the
  between-mark spread dominates the whole-mix CV(N) and hides the within-mark polarization that
  MIX2 is designed to create (seen in a synthetic simulation, 2026-11-11: whole-mix ratio 1.06).
  CV enters the M/G/1 mean wait as (1 + CV^2); a 25 % higher CV gives a >= 56 % larger CV^2 term.
  The whole-mix ratio R is still reported, descriptively.

**Falsification Criteria:**

- **F1:** any non-EMPTY cell below 64 prompts in any split, or a MIX mark with < 3 non-EMPTY families -> H1
  rejected; the slice is rebalanced (shares, bins) **before** any GPU run and the change logged;
  if still failing, affected cells are dropped from Paper A and reported.
- **F2:** kappa < 0.70 -> H2 rejected; labelling instruction is revised and re-tested on a
  **fresh** 300-prompt sample (max 2 revisions); if still < 0.70, families are merged
  (pre-declared merge order: F2 into F1, then F5 into F4) and kappa recomputed.
- **F3:** fewer than 2 of the 3 marks have CI lower bound of R_m > 1.25 -> H3 rejected; the MIX2 algorithm may be revised **once**,
  using DEVELOPMENT CV(N) only (never model error), with a decision record; if still rejected, the
  CV(N) axis is reported as not identifiable and novelty point 3 reverts to "boundary along rho".

**Stop Criterion:** pool construction ends when the pool manifest, all partition manifests, the
Paper A slice manifest and the label set are frozen with SHA-256 (Tasks 5-9). H3 is evaluated
once, after all MIX1 and MIX2 OPEN-DEV runs (TRAIN + SELECTION seeds) have completed.

**Method:** Download WildChat-1M (ODC-BY) and verified long-context sources; filter to first user
turns; count tokens with the pinned Qwen2.5 chat template; partition the whole pool once by
hashed user id and MinHash near-duplicate clusters into P1A / VAULT-B / VAULT-P2 / VAULT-P3 /
OPEN; label families from prompt text only with a pinned local model; draw the stratified Paper A
slice; build MIX1/MIX2 and exact-L FIXED_LENGTH prompts; audit; integrate into a new release
asset (v2) and bundle v13 without touching v1/v12.

**Output target:** article (Paper A, НТВ ИТМО) + reproducibility package.
**Language:** en (repo artefacts), ru (manuscript).

---

## Data Sources

| Source | Status | Location (to be created) |
|---|---|---|
| WildChat-1M, allenai, ODC-BY, ~838k conversations | acquire pending (needs chat approval: dataset download, ~3.4 GB) | `data/raw/external/wildchat-1m/` + `SHA256SUMS` |
| Long-context source (LongBench v1 subsets or equivalent) | acquire pending; license per subset unverified (Gate G-LIC) | `data/raw/external/longctx/` |
| Fill-in benchmarks (only if a family is thin; e.g. GSM8K, MBPP) | conditional on H1 shortfall | `data/raw/external/benchmarks/` |
| BurstGPT | acquire pending; realism comparison only | `data/raw/external/burstgpt/` |
| Pinned Qwen2.5 tokenizer snapshots + chat template | on disk (`environment/nvidia/release-assets-v1/snapshots/`) | reuse, read-only |
| v2 prompt bank | on disk, frozen (`release-assets-v1/workloads/prompt-bank.json`) | never modified |

## Tasks

### Task 0 [GATE][USER]: Supervisor answer and decision record
**Files:** `docs/decisions/2026-11-10-paper1-real-prompt-workload-amendment.md`

- [ ] Ask the supervisor question 5 (real prompts in Paper A?). If "synthetic only": switch the source to the design's option B; Tasks 1-2 are replaced by the v3 generator, all later tasks keep their shape.
- [ ] Write the Category B decision record: replaces the v2 bank as Paper A's prompt source, adds MIX2 cells, NATURAL_EOS L-bins, FIXED_LENGTH exact-fit real text, pool partition and vault rules; cites the design doc.
- [ ] Researcher signs off in chat; record date and commit.

### Task 1 [GATE]: License verification (G-LIC)
**Files:** `docs/evidence/workload-licenses-2026-11/licenses.md`

- [ ] Record WildChat-1M license (ODC-BY) and attribution text from the dataset card.
- [ ] For each candidate long-context subset: original source, license, redistribution allowed (yes/no). Keep only subsets with verified licenses.
- [ ] Same for BurstGPT and any fill-in benchmark.
- [ ] If no long-context subset passes: record the fallback (L≈4096 bin = long WildChat prompts, F1/F2 only).

### Task 2 [USER]: Acquire raw data
**Files:** `data/raw/external/*/`, `data/raw/external/*/SHA256SUMS`

- [ ] Request chat approval for each download (name, source, size).
- [ ] Download WildChat-1M at a pinned dataset revision; write `SHA256SUMS` and `SOURCE.md` (URL, revision, date, license).
- [ ] Download the verified long-context subsets and BurstGPT the same way.
- [ ] Mark `data/raw/external/` read-only in practice: no later task writes there.

### Task 3: Pool extraction and token counting
**Files:** `analysis/workload/pool_build.py`, `tests/analysis/workload/test_pool_build.py`, `data/interim/pool-v1/pool.parquet`

- [ ] Extract the first user turn per conversation; keep `conversation_hash`, hashed user id, `language`, `redacted`, `model`, timestamp.
- [ ] Render with the pinned single-user chat template and count tokens via `paper1.tokenization.count_chat_input_tokens()`; record `L_tokens`.
- [ ] Exact-duplicate removal on normalized text; log counts removed.
- [ ] Ingest long-context items as pool units (`source = longctx`, unit id = document id).
- [ ] Tests: template contract, token count against retained snapshot, duplicate removal, no assistant text stored.

### Task 4: Near-duplicate clustering
**Files:** `analysis/workload/near_dup.py`, `tests/analysis/workload/test_near_dup.py`, `data/interim/pool-v1/clusters.parquet`

- [ ] MinHash (character 5-gram shingles, Jaccard threshold 0.80) over normalized text.
- [ ] Merge clusters with user ids into partition units (union-find over user id and cluster id).
- [ ] Report cluster size distribution; tests on synthetic fixtures with known duplicates.

### Task 5: Partition the pool and seal vaults
**Files:** `analysis/workload/partition.py`, `tests/analysis/workload/test_partition.py`, `data/processed/pool-v1/partitions/{P1A,VAULT-B,VAULT-P2,VAULT-P3,OPEN}.json`, `data/processed/pool-v1/pool-manifest.json`

- [ ] Deterministic assignment of units to partitions with target shares 40/15/15/15/15 (seeded hash of unit id).
- [ ] Write one manifest per partition (unit ids + SHA-256); vault manifests contain ids only.
- [ ] Tests: disjoint unit ids; no near-duplicate cluster spans two partitions; reproducible from seed.
- [ ] Commit manifests; record their SHA-256 in the decision record. From here vaults are sealed.

### Task 6: Labelling instruction and labeller freeze
**Files:** `analysis/workload/labelling/instruction-v1.md`, `analysis/workload/labelling/labeller.py`, `docs/decisions/2026-11-10-paper1-workload-labeller.md`

- [ ] Choose the pinned open-weight labeller (not Qwen2.5-7B/3B-Instruct), revision hash, runtime (Mac/MLX), temperature 0; record in the decision file.
- [ ] Write the instruction: definitions of F1-F5 and OTHER from the design; output a single label; prompt text only.
- [ ] Freeze instruction and labeller config with SHA-256.

### Task 7 [GATE][USER]: Label reliability (H2)
**Files:** `data/processed/pool-v1/labels/hand-sample-300.csv`, `data/processed/pool-v1/labels/kappa-report.json`

- [ ] Draw 300 prompts from `P1A` + `OPEN` only (never vaults), stratified by labeller output.
- [ ] Researcher hand-labels blind to the labeller output (~3-5 h).
- [ ] Compute Cohen's kappa + per-family precision/recall; apply F2 if kappa < 0.70.
- [ ] Freeze the final instruction version used for the full run.

### Task 8: Full labelling run
**Files:** `data/processed/pool-v1/labels/labels.parquet`, `.../labels-manifest.json`

- [ ] Run the frozen labeller over the English pool units of all partitions (vault rule 5: only per-family counts of vaults are inspected).
- [ ] Record family shares per partition; freeze labels with SHA-256.

### Task 9: Draw the Paper A slice (H1)
**Files:** `analysis/workload/slice_p1a.py`, `tests/analysis/workload/test_slice_p1a.py`, `data/processed/pool-v1/slices/p1a-v1/slice-manifest.json`, `.../coverage-report.json`

- [ ] Within `P1A`, split units into TRAIN / SELECTION / FINAL / WARMUP by user (seeded).
- [ ] Assign prompts to L-bins (target ±25 %, design table); declare EMPTY cells.
- [ ] Draw >= 64 prompts per non-EMPTY cell per split (stratified, seeded); evaluate H1 and apply F1 if needed.
- [ ] Compute MIX1 family weights from English first-turn shares in the whole pool (OTHER excluded), renormalized per mark over non-EMPTY cells; freeze MIX1. MIX2 is NOT defined here: it is computed by the pre-registered polarized algorithm (design doc) after pilot / DEVELOPMENT TRAIN E1 NATURAL_EOS runs, and frozen in a decision record before any MIX2 run.
- [ ] Tests: split disjointness by user and by cluster; every prompt id resolves to `P1A`; weights sum to 1 per mark.

### Task 10: FIXED_LENGTH exact-fit prompts
**Files:** `analysis/workload/exact_fit.py`, `tests/analysis/workload/test_exact_fit.py`, `data/processed/pool-v1/slices/p1a-v1/fixed-length.json`

- [ ] For each FIXED_LENGTH cell target L, cut real text from `P1A` to exactly L tokens under the pinned template; statuses `EXACT_FIT`, `INFEASIBLE_MIN_OVERHEAD`, `SEARCH_BUDGET_EXHAUSTED`, `TOKENIZER_UNAVAILABLE`.
- [ ] Tests: exact token count for every `EXACT_FIT`; no padding with repeated tokens.

### Task 11: Slice audit (Part-A style)
**Files:** `docs/evidence/p1a-slice-audit-v1/` (report + provenance, never overwritten)

- [ ] Cardinality per cell and split; EMPTY list; effective sample size (distinct prompts).
- [ ] Cross-split exact and near-duplicate checks; cross-partition checks against vault manifests (ids only).
- [ ] Token-count recount with the retained BPE and, if installed, `transformers.AutoTokenizer` (closes the v2 `INCONCLUSIVE` item).
- [ ] Context check L + M <= 8192 for every cell.

### Task 12 [Category B, after Task 0 sign-off]: Integrate into release assets and configs
**Files:** `environment/nvidia/release-assets-v2/` (new), `configs/nvidia-campaign-v3-*.toml` (new; v2 configs untouched), `src/paper1/nvidia_workload.py`, `src/paper1/nvidia_contract.py`, `src/paper1/nvidia_calibration.py`

- [x] New asset directory with the slice prompt bank + manifest; v1 assets untouched. (2026-11-11: `environment/nvidia/release-assets-v2/` + `paper1ctl build-assets-v3`; manifest is the `AWAITING_SLICE` placeholder until Tasks 9-11.)
- [x] New campaign configs: NATURAL_EOS/MIX cells reference L-bins; MIX2 OPEN-DEV and FINAL cells at rho 0.75 / 0.92 (16 runs, tail sampling only FINAL rho 0.92); pilot contract totals updated.
- [x] CAP-CAL prompt selection reads MIX1 from the new slice (`UNIFORM_4_MARK_MIX1` kept).
- [ ] Expanded in Claude Code via `superpowers:writing-plans` with TDD; full test suite and new contract tests pass; build bundle v13 with new receipt.

### Task 12b [Category B, part of v3 configs]: Apply the isolated-cell sample-size rule
**Files:** `configs/nvidia-campaign-v3-*.toml`, `docs/decisions/<date>-paper1-isolated-cell-sample-sizes.md`

Rule (pre-registered 2026-11-11, before any pilot data). Scope: isolated sequential cells only —
E1 (P01–P06, H01, H02) and E5 S01/S02. Queueing cells (OPEN-DEV, E3, E4, MIX2), E2 closed-loop
cells and all seed counts are unchanged.

1. Why: cell-level precision of service-time estimates is limited by between-run variance
   (seeds), not by completions within a run; FIXED_LENGTH fixes N, so S barely varies within a
   run; at temperature 0 repeating a NATURAL_EOS prompt adds no information about N.
2. FIXED_LENGTH runs: **amended 2026-11-13, before any pilot v3 data** by
   `docs/decisions/2026-11-13-paper1-task12b-rule-amendment.md` (R1–R9, signed). Completions per
   run = smallest n in {300, 500, 1000, 2000} such that the projected 95 % relative half-width of
   the **within-run p99 of S** is <= 10 % (projection rules R2–R4 of that record). The 2 % mean
   criterion and the use of pooled between-run variance in the choice of n are withdrawn
   (two TRAIN seeds per cell give no cluster-bootstrap interval, and n cannot move the mean
   criterion); between-run variance is reported only (R6). Never above 2,000 (current design).
   Superseded text: "projected with the pilot's within-run variance ... and the between-run
   variance pooled across all pilot E1 cell × mode combinations on the CV scale ..., the 95 %
   cluster-bootstrap CI half-width of the cell mean of S is <= 2 % and of the cell p99 of S is
   <= 10 %".
3. NATURAL_EOS runs: one pass over every prompt of the cell's slice and split (each prompt once),
   plus a fixed, seeded 10 % subset executed a second time to estimate service-time noise.
4. Tail anchor: for every cell, the first TRAIN seed (11) keeps the full 2,000 completions, so
   rare engine stalls in the S tail are still observed.
5. Fallback: if targets are unreachable at 2,000, the cell keeps 2,000 and the shortfall is
   reported; the rule never increases cost above the current design.
6. Thresholds, splits, RQ1–RQ4 and adequacy criteria are not affected. Applied once, after the
   pilot and before the DEVELOPMENT campaign; n per cell frozen in a decision record.
   Expected saving ≈ 80–90 GPU-h (estimate; recomputed after the pilot).

- [ ] After the pilot: estimate variance components per E1/E5 cell, apply the rule, freeze n per cell in a decision record, write them into the v3 configs.

### Task 12c [Category B, part of v3 configs]: Pilot redesign (pilot v3)
**Files:** `configs/nvidia-campaign-v3-pilot.toml` (new; v2 pilot config untouched), `src/paper1/nvidia_contract.py` (pilot totals), `docs/plans/2026-11-02-pilot-launch-checklist.md` (new version), qualification step O07

Purpose of the pilot: (i) verify the system end to end; (ii) measure decode speed, λ_cap and the
real NATURAL_EOS length distribution to re-project campaign cost; (iii) provide the inputs of the
pre-registered rules (Task 12b variance components, MIX2 family medians).

1. **Prompts:** the pilot uses the frozen Paper A slice (P1A TRAIN/SELECTION/WARMUP prompts,
   FIXED_LENGTH exact-fit prompts), never the v2 filler bank. Consequence: the pilot runs only
   after plan Tasks 9–11 and this Task 12 (hence after the supervisor's no-objection).
2. **Bundle:** the pilot runs on release/bundle v13 (raw evidence + output-text sidecar), not v12.
3. **Variance input:** Task 12b uses the within-run distribution of each pilot cell (amendment 2026-11-13, R2); pooled between-run variance is reported only; no extra pilot seeds.
4. **Qualification additions (O07):** record vLLM's KV-cache capacity at start-up (tokens / GPU
   blocks); confirm prefix-cache hits = 0 during every run (APC truly disabled); record whether
   `usage.completion_tokens` counts EOS (Gap 1 check); try `nvidia-smi -pl` / clock query and
   record whether the Pod permits power/clock capping (input for Paper 2; no capping is applied).
5. **Optional saturating cell:** one short closed-loop cell with 16 clients at (256, 128),
   NATURAL_EOS, 200 completions, seed 11 TRAIN — early look at whether the running set reaches 16.
   Diagnostic only; WP5 gate G2 is still evaluated on DEVELOPMENT open-loop cells as signed.
6. Cell structure otherwise unchanged (P02–P05, Q01, Q03, RHO040, RHO075, RHO092; seeds 11 TRAIN,
   47 SELECTION; 200 completions, 500 for the RHO092 SELECTION tail run). Pilot data are never
   used for final claims (research design §9.1).

- [x] Write the pilot v3 config and contract totals with TDD in Claude Code; update the launch checklist and O07. (2026-11-11: pilot v3 config with DIAG16 and totals in code; the four O07 additions are manual run-log records per checklist §0b, `qualify` does not record them.)

### Task 13 (optional, diagnostic): Mac N preview
**Files:** `docs/evidence/mac-n-preview-2026-11/` labelled `DIAGNOSTIC_MAC`

- [ ] Generate N for ~20 TRAIN prompts per family at (256,128) and (1024,256) with Qwen2.5-7B-Instruct, temperature 0, natural EOS.
- [ ] Report per-family N summaries and cap-hit rate. Not used for H3, fitting or selection.

### Task 13b [prerequisite for any GPU run]: Persist generated text (bundle v13)
**Files:** `docs/plans/2026-11-09-nvidia-raw-evidence-persistence-spec.md` (addendum), `src/paper1/nvidia_runtime.py`, tests (expanded in Claude Code)

- [ ] Addendum to the v13 raw-evidence spec: every request observation (completed and failed) carries the generated text, stored compressed with SHA-256 in the immutable run bundle.
- [ ] Implement with TDD in Claude Code on the v13 branch; dry-run bundle shows text for every completed request.

### Task 13c: Freeze and validate the degeneration detector
**Files:** `analysis/workload/degeneration.py`, `tests/analysis/workload/test_degeneration.py`, `docs/decisions/<date>-paper1-degeneration-detector.md`

- [ ] Implement the pre-registered rule: `finish_reason == "length"` and repeated-4-gram share in the last 128 tokens >= 0.50.
- [ ] Unit tests on synthetic outputs (clean long answer, loop, short loop near cap).
- [ ] After pilot/DEVELOPMENT TRAIN runs: researcher hand-checks >= 100 cap-hit outputs; report precision/recall; adjust the threshold at most once, by decision record, before looking at any queueing result.

### Task 14: Evaluate H3 on NVIDIA DEVELOPMENT data
**Files:** `analysis/workload/cv_regimes.py`, `results/reports/h3-cv-regimes.json`

- [ ] After all MIX1 and MIX2 OPEN-DEV TRAIN + SELECTION runs: compute R_m per mark (256, 1024, 4096) and the 95 % cluster-bootstrap CIs (prompts within runs, B = 2,000); report the whole-mix R descriptively.
- [ ] Descriptive, not deciding H3/F3 (added 2026-11-13 before any data, `docs/decisions/2026-11-13-paper1-mix2-rules-before-data.md` M-i): R_m per mark on SELECTION prompts only, same bootstrap.
- [ ] Apply F3 if needed; never read FINAL.

### Task 15: Realism comparison (report only)
**Files:** `analysis/workload/realism_burstgpt.py`, `results/reports/realism-burstgpt.json`

- [ ] Quantile plots and KS distance between per-family N (DEVELOPMENT) and BurstGPT response-token distributions; no fitting or selection.
- [ ] Report refusal rate, cap-hit rate and degeneration rate (share of cap-hits) per family (DEVELOPMENT); refusals and degenerate requests are kept as real behaviour.
- [ ] Sample-size sensitivity: refit L1 on 32 / 64 / 128 prompts per cell (DEVELOPMENT only) and report the change in SELECTION CRPS.

### Task 16: Propagate to manuscript and supervisor doc
**Files:** `manuscript/paper1_ru.tex` (method/data section), Claude Doc "Статья 1: научная новизна…"

- [ ] Describe the source, families, labelling reliability, L-bins, MIX1/MIX2, partitions/vaults, limitations (WildChat bias, English only, temperature 0, Poisson arrivals, equal mark weights).
- [ ] Draft the data subsection at 600-900 words (Russian), within the 12-page budget.

## Verification

The plan is complete when:

- [ ] Decision record signed (Task 0) and license file complete (Task 1).
- [ ] `data/raw/external/*/SHA256SUMS` verify; no file under `data/raw/` modified after acquisition.
- [ ] Pool, partition, label and slice manifests exist with SHA-256 recorded in the decision record.
- [ ] Partition and slice tests pass: 0 shared unit ids, 0 cross-partition or cross-split near-duplicate clusters.
- [ ] H1 and H2 each explicitly marked supported / rejected (with F1/F2 actions logged).
- [ ] Slice audit bundle published with `overwrite=False`.
- [ ] Bundle v13 built; full test suite passes on Python 3.12 (exact counts reported).
- [ ] H3 marked supported / rejected / inconclusive after DEVELOPMENT runs.
- [ ] No vault manifest was opened beyond ids and per-family counts (checked in the audit).

## Deviations Log

- 2026-11-13 (before any pilot v3 data): MIX2 weight rules fixed (`docs/decisions/2026-11-13-paper1-mix2-rules-before-data.md`, M-a to M-j, signed): input branch by prompt counts, tie-breaks, degenerate marks; Task 14 gains a descriptive SELECTION-only R_m. H3 unchanged; if a mark among 256/1024/4096 is degenerate, H3 effectively requires both other marks (stated before data). Does not change H1-H3 or F1-F3.
- 2026-11-13 (before any pilot v3 data): Task 12b item 2 amended to a within-run p99 criterion (`docs/decisions/2026-11-13-paper1-task12b-rule-amendment.md`, R1–R9, signed); Task 12c item 3 aligned. Thresholds (10 % p99), candidate n, fallback, tail anchor and NATURAL_EOS rule unchanged; 2 % mean criterion withdrawn from the choice of n. Does not change H1-H3 or F1-F3.
- 2026-11-11 (before any data): Task 12 implemented as release assets v2 + campaign v3 (schema 1.2.0) with a tokenizer-gate recount loop at image build; MIX2 cells blocked until the weights record; DIAG16 diagnostic cell; FINAL text shipped for serving only. Does not change H1-H3 or F1-F3.
- 2026-11-11 (before any label): Task 8 output files are `labels-<name>.json` (harness
  `write_labels` format) and `labels-<name>-manifest.json`, not `labels.parquet` /
  `labels-manifest.json`; slice-side and vault partitions are finalized into separate files.
  Recorded by delegation (`docs/decisions/2026-11-11-paper1-workload-delegated-decisions.md` §5).
  Does not change H1-H3 or F1-F3.
- 2026-11-11 (before any data): H3/F3 changed from whole-mix CV(N) ratio to within-mark ratios (marks 256/1024/4096, >= 2 of 3), after a synthetic simulation showed cap differences between marks mask MIX2's within-mark polarization. Thresholds (1.25, B = 2,000) unchanged.
- 2026-11-11 (before any data): pilot redesign (Task 12c) and pooled between-run variance in Task 12b. Does not change H1-H3 or F1-F3.
- 2026-11-11 (before any data): added the isolated-cell sample-size rule (Task 12b). Does not change H1-H3 or F1-F3.
- 2026-11-10 (before any data): added text-degeneration measurement (design section "Text degeneration", Tasks 13b, 13c). Does not change H1-H3 or F1-F3.

Every change to scope, thresholds, shares, bins or families after pre-registration is appended
to `docs/decisions/` as a dated record referencing this plan; results affected are labelled
exploratory.
