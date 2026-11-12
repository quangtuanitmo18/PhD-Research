---
title: "Real-prompt workload pool and frozen Paper A slice for Paper 1 (NATURAL_EOS realism, two CV(N) regimes)"
type: design
created: 2026-11-09
updated: 2026-11-09
tags: [paper1, workload, dataset, wildchat, output-length, queueing]
status: draft
author: mixed
supersedes_in_part: "docs/superpowers/specs/2026-11-06-paper1-dataset-audit-v3-design.md (Part B, synthetic-v3-candidate) as the primary prompt source"
category: B (protocol amendment; requires decision record + user sign-off before implementation)
---

# Real-prompt workload pool and frozen Paper A slice

## Research Question

Which prompt workload lets Paper A measure output-length (N) uncertainty and its
effect on queueing-tail prediction error on a realistic basis, while keeping the
controlled factorial structure (L grid, caps M, rho grid) and the split hygiene
of campaign v2?

Testable design claim: under the new slice, (i) the empirical CV(N) of MIX2 is
larger than that of MIX1 on DEVELOPMENT data, and (ii) every (family x L-bin x
split) cell that is not declared EMPTY holds at least 64 distinct prompts. Either
claim can fail and is reported if it does.

## Motivation (why the v2 bank must be replaced)

The v2 prompt bank (`environment/nvidia/release-assets-v1/workloads/prompt-bank.json`)
is filler text of the form `Fact:amber fact fact fact ...`, `Sum:amber note note ...`,
`Next:amber word word ...` (3 task prefixes x 8 identity words per split). With
`temperature = 0`, each prompt yields one deterministic N, so a NATURAL_EOS cell has
at most 24 distinct N values per L and split, and each prompt is repeated ~83x per
2,000-completion run. Consequences:

1. The N distribution is an artefact of how Qwen reacts to nonsense text, not a workload property.
2. The length model L1 effectively learns from ~24 points per L.
3. Task-class labels (`SYNTHETIC_RETRIEVAL`, `BOUNDED_SUMMARIZATION`, `TEXT_CONTINUATION`)
   do not describe the prompt content.
4. All open-loop queueing cells use one mix (MIX1), so CV(N) is never varied; the
   novelty claim "applicability boundary along CV(N)" had no supporting design.

The Part A audit already flagged (1)-(3) as `SYNTHETIC_TEMPLATE_DESIGN_LIMITATION`.

## Scope decision

A thesis-wide **prompt pool** (all eligible WildChat-1M first turns, all languages,
plus long-context material) is built once. Paper A uses a **frozen, stratified
slice** of it. Later papers draw their own frozen slices from the same pool.

## Pool partitioning and reserved vaults (cross-paper test-set integrity)

Each paper is designed after seeing the results of the previous ones (Paper B is
built on Paper A's FINAL failure regions). A paper's FINAL test set is therefore
valid only if it was never seen while that paper's method was designed. Rules:

1. **Partition the whole pool once, by hashed WildChat user id**, before any slice
   is drawn. Near-duplicate clusters (MinHash, Jaccard >= 0.8) that span users are
   merged into one unit and assigned whole. Long-context and benchmark sources are
   partitioned by document/item id in the same way.
2. Partitions (target shares of eligible units; exact counts frozen in the pool manifest):

   | Partition | Use | Target share |
   |---|---|---|
   | `P1A` | Paper A slice: TRAIN / SELECTION / FINAL / WARMUP | 40 % |
   | `VAULT-B` | Paper B FINAL only | 15 % |
   | `VAULT-P2` | Paper 2 (degradation) FINAL only | 15 % |
   | `VAULT-P3` | Paper 3 (workflows) FINAL only | 15 % |
   | `OPEN` | development data for any later paper | 15 % |

3. **Reuse is allowed downward, never into a FINAL.** Any earlier paper's data,
   including its FINAL split and its GPU measurements, may be reused as TRAIN /
   SELECTION by a later paper (cited and declared). A paper's FINAL must come only
   from its own vault.
4. **Vaults are sealed.** Each vault is stored as a separate manifest (unit ids +
   SHA-256); no prompt text from a vault is read, labelled for analysis, or sent to
   a GPU until that paper's method, features and thresholds are frozen in a decision
   record. Unsealing is itself a dated decision record.
5. **Labelling exception:** the prompt-only family labeller may run over vaults to
   compute family shares, because labels never see responses or model errors; the
   per-family prompt counts of vaults are the only vault statistics allowed before
   unsealing.
6. Automated tests assert: disjoint unit ids across all partitions; no near-duplicate
   cluster spans two partitions; every Paper A prompt id resolves to `P1A`.
7. Shares are targets; if a vault cannot reach >= 64 prompts per non-EMPTY
   (family x L-bin) cell, shares are rebalanced **before** any slice is drawn and
   the change is recorded. Shares are never changed after a slice is used.

## Data sources

| Source | Role | License (as checked 2026-11-09) |
|---|---|---|
| WildChat-1M (allenai), ~838k conversations | Primary prompt source; first user turn only | ODC-BY; non-toxic subset; PII de-identified (`redacted` flag); fields `language`, `turn`, hashed user id |
| Long-context documents + instruction (LongBench v1 or equivalent) | Fill the L ~ 4096 bin for F1/F2 | Repo MIT; per-subset data licenses NOT yet verified - see Gate G-LIC |
| Public benchmarks (e.g. GSM8K, MBPP) | Only to fill a family that WildChat leaves below threshold; labelled `BENCHMARK` in the slice | Per-dataset check required |
| BurstGPT | Realism comparison of N-distribution shape only; never used for fitting | Per its own license |

WildChat assistant responses are never used: N is always generated by the measured Qwen model.

## Task taxonomy (defined by output-length regime)

| Family | Operational definition (prompt only) | Expected N regime |
|---|---|---|
| F1 Short answer | factual QA, extraction, classification, yes/no | short, low variance |
| F2 Transform | summarize, rewrite, translate, proofread | grows with L, bounded |
| F3 Open writing | essays, stories, emails, advice, chit-chat | long, dispersed |
| F4 Code | write, debug, explain code | long, often cap-hit |
| F5 Math/reasoning | calculation, word problems, proofs | high variance, tail |
| OTHER | ambiguous or multi-family | kept in pool; excluded from Paper A slice; share reported |

Rationale recorded for pre-registration: families are chosen to span distinct N
regimes, not to be an exhaustive list of uses. Mapping to the WildChat paper's own
task categories is to be reported in the manuscript.

### Labelling protocol

1. Label is a function of the **prompt text only** (research design §161: class assigned without observing the response).
2. Labeller: a pinned open-weight instruction model run locally at temperature 0, **different from the measured Qwen models**; labelling instruction frozen with SHA-256 before use.
3. Reliability gate: the author hand-labels ~300 prompts, stratified by predicted family. Report Cohen's kappa and per-family accuracy. Pre-set threshold kappa >= 0.70. If not met, revise the instruction **before any GPU run**; never after.
4. Ambiguous prompts go to OTHER rather than being forced.
5. Labels are frozen (SHA-256) before the first GPU run and never re-assigned after N is observed.

## Slice structure for Paper A

### Filters
English only (`language == "English"`); first user turn; single-user-message chat
contract (`[{"role":"user","content":...}]`) as enforced by
`paper1.tokenization.count_chat_input_tokens()`; exact-duplicate removal; WildChat
non-toxic subset only.

### L bins (NATURAL_EOS and MIX cells)

Token counts include the pinned Qwen2.5 chat template. Bin = target +/- 25 %.

| Target L | Bin (tokens) | Caps M used in v2 cells |
|---|---|---|
| 32 | 24-42 | 16 (P01) |
| 64 | 48-85 | 32 (P02, MIX), 1024 (P06) |
| 128 | 96-170 | 64 (H01) |
| 256 | 192-341 | 128 (P03, Q01-Q04, S01/S03/S04, MIX) |
| 1024 | 768-1365 | 256 (P04, MIX) |
| 2048 | 1536-2730 | 512 (H02) |
| 4096 | 3072-5461 | 512 (P05, Q05/Q06, S02, MIX) |

L + M <= 8192 for every cell. A (family x bin) cell with fewer than the minimum
number of prompts is declared `EMPTY` and excluded; prompts are never padded or
truncated to fill a NATURAL_EOS cell.

### FIXED_LENGTH cells
Replace the filler bank by real text (from the pool) **cut to the exact target L**
with the exact-fit statuses of the v3 spec (`EXACT_FIT`, `INFEASIBLE_MIN_OVERHEAD`,
`SEARCH_BUDGET_EXHAUSTED`, `TOKENIZER_UNAVAILABLE`). Output length is forced, so
content does not affect N; the change removes nonsense prompts from the study.

### Sample size
At least 64 distinct prompts per (family x L-bin x split) for TRAIN, SELECTION and
FINAL; WARMUP uses a separate disjoint set. Within a run, prompts are drawn without
replacement until exhausted. Because N is deterministic per prompt at temperature 0,
the effective sample size of the length model is the number of distinct prompts; it
is reported. Sensitivity analysis (DEVELOPMENT only): refit L1 on 32/64/128 prompts
per cell and report the change in CRPS.

### Split construction
1. Partition by hashed WildChat user id: each user belongs to exactly one split.
2. Near-duplicate clusters (MinHash, Jaccard >= 0.8 on normalized text) are assigned whole to one split.
3. Automated tests assert 0 exact duplicates and 0 near-duplicate clusters across splits (same style as the Part A audit).
4. Slice sampling is stratified and deterministic (fixed seed); the slice manifest is frozen with SHA-256.

### Mixes for open-loop queueing cells
- **MIX1 (representative by task family):** the four MIX marks (64,32), (256,128), (1024,256), (4096,512) keep equal weight (preserves `UNIFORM_4_MARK_MIX1` for CAP-CAL); within each mark, family weights equal the empirical F1-F5 shares of English first-turn WildChat prompts (OTHER excluded), renormalized over non-EMPTY cells. Computed on the pool and frozen before any GPU run.
- **MIX2 (high CV(N), "polarized"):** CV of a mixture is driven by the spread *between* components, so a mix of long-output families alone (F3-F5) can have a *lower* CV(N) than MIX1 (cap hits compress variance). MIX2 is therefore defined by a pre-registered algorithm, not by family names: at each of the four marks, take the non-EMPTY family with the lowest median N and the one with the highest median N, measured on pilot / DEVELOPMENT **TRAIN** E1 NATURAL_EOS runs at that mark, and weight them 50/50 (marks equal weight, as MIX1). Inputs are N only; never model error, SELECTION or FINAL data. The resulting weights are frozen in a decision record before any MIX2 run.
- MIX2 cells (proposal, see Track S doc): rho in {0.75, 0.92}; 5 DEVELOPMENT seeds + 3 FINAL seeds per rho = 16 runs; 10,000-completion tail sampling only for FINAL rho = 0.92, 2,000 elsewhere: ~56k completions (~+11 % over 492k).
- **Anti-cherry-picking rule:** the MIX2 algorithm may be revised at most once, only if H3 fails, using DEVELOPMENT CV(N) only, never model error; any revision requires a decision record.

### Realism check (report only)
Compare the shape of per-family N distributions generated by Qwen with BurstGPT
response-token distributions (quantile plot, KS distance). No fitting, no selection.
Arrivals stay Poisson by design; burstiness of real traffic is a stated limitation
(E4 periodic arrivals cover non-stationarity partially).

## Text degeneration (minimal treatment, added 2026-11-10)

Greedy decoding (temperature 0, `repetition_penalty = 1.0`) is the setting most prone to
repetition loops (Holtzman et al., ICLR 2020). Such requests run to the cap (N = M), lengthen
service time and inflate tails. They are real load and are **never excluded** from main results.
The Option 1-A length model already absorbs the mass at N = M; what is missing is the ability to
say how much of that mass is degeneration.

1. **Prerequisite (bundle v13):** the generated text of every request is persisted (compressed,
   SHA-256), because the NVIDIA runtime currently stores token counts, `finish_reason`,
   timestamps and `raw_metrics` but not the output text. Without it degeneration cannot be
   measured after the GPU runs.
2. **Detector (pre-registered):** a request is `DEGENERATE` iff `finish_reason == "length"` and
   the share of repeated 4-grams among the last 128 generated tokens (pinned Qwen tokenizer,
   re-tokenized from the stored text) is >= 0.50. Validated once on >= 100 hand-checked cap-hit
   outputs from pilot/DEVELOPMENT TRAIN data; the threshold may be adjusted once there, with a
   decision record, before any queueing result is looked at. Never tuned on FINAL or on model error.
3. **Reporting in Paper A:** degeneration rate per family (and its share of cap-hits) in one
   table row; one limitation sentence (rates are conditional on greedy decoding without
   repetition penalty). Sensitivity analyses and per-cell detail are deferred to Paper B.
4. Decoding settings are not changed (they underpin the Gap 1 assumptions).

## Wording for the manuscript (draft, Russian)

*Выбор корпуса.* В качестве источника запросов использован корпус WildChat-1M (лицензия ODC-BY):
он содержит реальные первые запросы пользователей, допускает публикацию производных данных с
указанием источника и сопровождается обезличенными идентификаторами пользователей, что позволяет
разделять выборки по пользователям и исключить утечку стиля запросов между обучающей и
контрольной выборками.

*Ограничения.* Распределение длины выходной последовательности зависит от семейства модели и
способа её дообучения; перенос 7B → 3B (E5) проверяет лишь масштаб внутри одного семейства
Qwen2.5. Поэтому количественные оценки относятся к исследованной конфигурации, тогда как
предложенная методика проверки от модели не зависит; обобщение на другие семейства моделей —
предмет дальнейшей работы.

(Before use: verify the exact licence/terms wording for ShareGPT and LMSYS-Chat-1M if they are
named as the alternatives not chosen.)

## Method justification (alternatives considered)

| Option | Verdict |
|---|---|
| A. Real prompts (WildChat + long-context) | **Chosen**: real N behaviour; MIX1 weights grounded in data; redistributable (ODC-BY) |
| B. Meaningful synthetic prompts (v3) | Fallback if the supervisor requires synthetic-only for Paper A; taxonomy, bins, splits and mixes stay identical, only the source changes |
| C. Benchmark collage | Rejected as primary: benchmark items are not serving workload; used only to fill thin families, labelled |

## Output target
Journal article (Paper A, НТВ ИТМО) + public reproducibility package (slice
manifest, prompt IDs and, as ODC-BY permits, the frozen prompt texts with
attribution; build scripts).

## Expected results
Positive: non-EMPTY cells meet >= 64 prompts; kappa >= 0.70; CV(N|MIX2) >
CV(N|MIX1) on DEVELOPMENT; the N distributions span the short / bounded / heavy-tail
regimes. Null: if MIX2 does not separate from MIX1 in CV(N), the CV(N) axis is
reported as not identifiable in this configuration and the novelty claim reverts
to "boundary along rho".

## Risks and gates
| Risk | Mitigation / gate |
|---|---|
| WildChat selection bias (free ChatGPT proxy users, 2023-24, English-heavy) | Stated limitation; MIX1 claimed representative of WildChat task families only, not of production traffic or of the L distribution |
| Pool exclusion (added 2026-11-11, `docs/decisions/2026-11-10-paper1-partition-balance-amendment.md`) | Leakage-safe partitioning excludes 31–41 % of the English first-turn pool: the template-chained unit (Midjourney prompt generator) and heavy-user units. "Real workload" therefore means the WildChat pool after excluding templated generation and heavy API-style users. The exclusion is concentrated in the 1024 bin. This is stated as a limitation, with excluded counts per L-bin, and goes to the supervisor with Track S |
| Label noise | Gate G-KAPPA (kappa >= 0.70) before GPU; OTHER bucket |
| EMPTY cells (e.g. F4/F5 at 4096) | Declared and reported, never filled artificially |
| Long-context data license | **Gate G-LIC**: use only subsets with verified licenses; otherwise the 4096 bin uses long WildChat prompts for F1/F2 only |
| Qwen refusals give short N | Real behaviour; refusal rate per family reported |
| Deterministic N per prompt | Effective sample size = distinct prompts; cluster bootstrap by prompt and run |
| Supervisor keeps Paper A synthetic-only | Switch source to option B; rest of design unchanged |
| A vault is touched before its paper's method is frozen | Sealed manifests; unsealing only by decision record; partition-disjointness tests |
| Category B change | Decision record, bundle v13, update pilot contract (`nvidia_contract.py` pilot totals/MIX marks) and CAP-CAL prompt selection, rerun a Part-A-style audit on the new slice |

## Feasibility
Estimated 1-2 weeks of pipeline work (download, filter, local LLM labelling on the
Mac, MinHash clustering, L-binning, exact-fit cutting for FIXED_LENGTH, tests) plus
3-5 h of author hand-labelling. Pilot target ~January 2027. Fallback: delay the
pilot by at most 4 weeks rather than run NATURAL_EOS cells on the v2 filler bank.
No GPU spending is required to build or audit the slice.

## Scope boundaries (not investigated in Paper A)
Multilingual prompts; multi-turn conversations; trace-driven (bursty) arrivals;
temperature > 0; other models or hardware; response-quality evaluation. The pool
retains the data for later papers.

## Next step
After user sign-off: decision record in `docs/decisions/`, then
`writing-research-plan` / implementation plan for Claude Code
(`superpowers:writing-plans` -> TDD), executed on the v13 branch.
