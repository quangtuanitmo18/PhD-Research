# Paper 1 decision record DR-3: label-free MIX1 workload and output-length hazard (2026-11-14)

**Status: SIGNED by the researcher (quangtuanitmo18) in chat on 2026-11-14 ("kí đi"), with the choices of the signature sheet `paper1_chot_truoc_khi_thue_may.md` §A, before any pilot v4 run. Contains no measurement data.** One pre-slice count in §4 was
computed read-only from the pool's `l_tokens` column (no prompt text was read); it is provisional
until the slice is drawn. Values that depend on later data are marked **[SLICE]**, **[PILOT]** or
**[DEV]**.

- Category B: changes the slice rule (no family labels, OTHER included), the MIX1 sampling rule,
  the hazard and service feature sets (estimators), and the role of the κ (labeller agreement)
  gate. Sign-off required before the slice is drawn, before configs v4 and before any change in
  `analysis/main/` or `analysis/workload/` (guardrail 5).
- Authority: decision document D-B1, D-B2, D-B3, D-C2, D-C6, D-E6, D-E7; plan v2.1 §4, §5 notes,
  §5.1, §6.4.
- Amends: real-prompt workload amendment `docs/decisions/2026-11-10-paper1-real-prompt-workload-amendment.md`
  (families F1–F5 for MIX1), workload dataset plan `docs/plans/2026-11-10-paper1-workload-dataset-plan.md`
  (MIX1 family weights, Task 9 slice), labeller record `docs/decisions/2026-11-10-paper1-workload-labeller.md`
  (κ gate blocks Paper 1), Gap 1 record `docs/decisions/2026-11-09-paper1-gap1-gap6b-methodology-amendment.md`
  (hazard covariates), adapter spec C1 (`docs/plans/2026-11-13-paper1-v3-analysis-adapter-spec.md`
  §5, constant task class).
- Unchanged: WildChat-1M source (ODC-BY), English first turns, MinHash near-duplicate removal,
  partition P1A by hashed user id, sealed vaults, L-bins (±25 % construction,
  `analysis/workload/slice_p1a.py:31-39`), split shares 30/30/30/10 and the split seed
  (`:41-44`), FIXED_LENGTH from real text cut to L, the tokenizer gate and recount rules R0–R7
  (`docs/decisions/2026-11-11-paper1-tokenizer-gate-before-slice.md`), the 12b rule (R8 repeat subset).

## 0. Why this record exists

1. Family labels serve only MIX2 and MIX1 family weights. With MIX2 deferred (DR-1) they put the
   labeller and its κ gate on Paper 1's critical path without entering any Paper 1 formula.
2. The current slice excludes OTHER (`slice_p1a.py:166-175`) and the MIX1 selector draws a family
   by frozen family weights (`src/paper1/nvidia_workload.py:1243-1261`). Without labels neither can
   run.
3. The current hazard uses ln C_adm and task-class indicators
   (`analysis/main/length_model.py:127-148`); the service kernel uses task-class indicators
   (`analysis/main/service_model.py:709-731`). In v3 the task class is a constant
   (adapter spec C1), which makes the service indicator column collinear with the intercept and
   leaves nothing for the hazard indicators to estimate. ln C_adm in the hazard has no physical
   basis at temperature 0 and confounds batching with length.

## 1. Rules — prompts and slice

**R3.1 No family labels in Paper 1.** No Paper 1 sampling rule, feature, weight or report reads
a family label. Labelling continues for the thesis pool, off the critical path; the κ gate no
longer blocks any Paper 1 step (it still applies to any later use of labels).

**R3.2 Eligible prompts.** Every P1A prompt (English, first turn) whose engine-recounted token
length falls in an L-bin, **including OTHER** and unlabelled prompts. Split membership is the
existing partition-unit assignment (`balanced_assign` with `SPLIT_SHARES`, `SPLIT_SEED`;
`slice_p1a.py:41-44`, `:150`), unchanged.

**R3.3 Cell definition.** A slice cell is (target L, split), not (family, L, split). All eligible
prompts of the cell are kept in the seeded order of the existing `_order_key` rule. A cell is
usable for Paper 1 if it has at least 64 distinct prompts (`MIN_PROMPTS`, unchanged).

**R3.4 MIX1 sampling.** Mark uniform over the four MIX1 marks (64, 32), (256, 128),
(1024, 256), (4096, 512) — equal weight — as today; within a mark, prompts are taken from the
(L-bin, split) cell in its seeded order, cycling when exhausted. This is the natural proportion of
the bin (each prompt equally likely), not a family-weighted draw. The same slice and splits are
used for 7B and 3B (both Qwen2.5; the tokenizer gate is applied to each model as today).

## 2. Rules — output length and service features

**R3.5 Hazard (D-E7).** h(n | L) = logit⁻¹(α₀ + α₁ ln(1+n) + α₂ ln(1+L)), censored at M (Gap 1,
option 1-A, unchanged: M enters only as the truncation point). Removed: ln C_adm and the
task-class indicators. ln(1+M) is already absent from the hazard in code
(`length_model.py:127-148`, docstring "the cap M is not a feature"); the feature-policy descriptor
still lists `log1p_output_max_tokens` (`service_model.py:1924-1957`) and must be corrected so the
frozen manifest describes the fitted model.

**R3.6 Service kernel.** Task-class indicators are removed from the service kernel features
(DR-2 R4.3). No feature replaces them.

**R3.7 Side check (non-blocking).** On TRAIN, fit an augmented hazard with ln(1+M) and ln C_adm
added; on SELECTION, report the coefficients with 95 % intervals and the paired difference in
log score of the augmented versus the frozen hazard. Expected: coefficients near 0 and no
improvement. The result is reported; it never changes the frozen hazard.
*Correction to the source wording:* the decision document says "side check on SELECTION". Fitting
on SELECTION would break guardrail 7 ("never use SELECTION for fitting"); this draft therefore fits
on TRAIN and evaluates on SELECTION.

**R3.8 Hazard support gate.** Per MIX1 mark, on TRAIN NATURAL_EOS rows: at least 50 cap hits
(N = M) and at least 50 natural stops (N < M). A mark that fails is reported as a limitation of the
N model at that mark; no data are added for it.

## 3. Rules — measurement of L and N

**R3.9 Definitions (D-C2).** L = engine-counted input tokens including the chat template;
N = `output_tokens_actual`; censoring indicator δ = 1 when `finish_reason = length`. The
expected count of the inventory is checked against the engine count and the disagreement rate is
reported (adapter C2 keeps the inventory value for the schedule mark).

**R3.10 EOS counting check.** Before DEV, establish from vLLM 0.25.0 source or a pilot request
whether the EOS token is counted in `completion_tokens`, and record the result in the freeze
record. Related code risk found while drafting: when neither `output_tokens_actual` nor
`output_tokens` is present for a completed observation, the runtime falls back to the cap
(`src/paper1/nvidia_runtime.py:4366-4380`), which would turn a missing count into a cap hit. The
pilot must show that this branch is never taken (count reported per run). **[PILOT]**

**R3.11 N reproducibility across loads (D-C6).** The 10 % repeat subset of 12b R8 is extended to
every open-loop cell at every load: the same subset of prompt ids recurs across loads and seeds.
Reported: share of repeated prompts whose N differs across loads or batch sizes, by mark. The
oracle uses each run's own N, so a non-zero share does not invalidate it; it is reported as a
property of the engine. **[PILOT]/[DEV]**

## 4. Limitation of the 4096 mark (D-B3) and coverage gate

**R3.12 Gate.** Each MIX1 mark must have at least 200 distinct prompts in TRAIN. If it does not,
the limitation is stated in the paper; no prompts can be added (the pool is exhausted).

Pre-slice count (provisional), computed read-only from `data/interim/pool-v1/pool.parquet`
(`l_tokens` only), `clusters.parquet` (`partition_unit_id`), `data/processed/pool-v1/partitions/P1A.json`
(92 060 unit ids), using `l_bin` and `balanced_assign` with the registered shares and seed. It uses
the pool's `l_tokens`, not the engine recount of the tokenizer gate, so bin membership may shift:

| Bin (L) | TRAIN | SELECTION | FINAL | WARMUP | Total |
|---|---|---|---|---|---|
| 64 | 7 309 | 6 901 | 6 915 | 2 442 | 23 567 |
| 256 | 2 158 | 2 256 | 2 233 | 684 | 7 331 |
| 1024 | 1 086 | 1 239 | 1 179 | 320 | 3 824 |
| 4096 | 258 | 283 | 292 | 133 | 966 |

Totals agree with the plan's counts (64 → 23 567; 256 → 7 331; 1024 → 3 824; 4096 → 966). The
4096 mark has 258 TRAIN prompts: above 200, but with little margin. At temperature 0 a prompt
repeated in open-loop runs gives the same N, so the effective sample size of the N model at 4096
is the number of distinct prompts (a few hundred), not the number of completions. This is a
stated limitation (D-H6). The final counts are **[SLICE]**.

## 5. What is measured but not used

- Family labels, where they exist, may be joined to Paper 1 rows for a descriptive table in the
  reproducibility package only. They never enter a fit, a selection or a verdict.

## 6. Consequences for other documents (applied only after signature)

1. Real-prompt workload amendment and dataset plan: MIX1 no longer uses family weights; Task 9
   slice follows R3.2–R3.3; MIX2 tasks are deferred (DR-1).
2. Labeller record: the κ gate does not block Paper 1.
3. Gap 1 record: add a pointer to R3.5 (hazard covariates); the Gap 1 support and censoring rules
   are unchanged.
4. Adapter spec C1: the constant task class becomes "no task-class feature at all" (R3.6).
5. Implementation spec `docs/plans/2026-11-14-paper1-v4-model-layer-spec.md`: items S5 (features),
   S7 (slice and selector).

## 7. What this record does not change

- The pool, the partition, the vaults, the split assignment, the L-bins, MIN_PROMPTS = 64.
- The tokenizer gate and its recount rules R0–R7; the 12b rule.
- The Gap 1 censoring semantics (support 1..M, step M excluded from the likelihood).
- The information boundary: no actual output length in online scoring.
- Any frozen release, config v2/v3 or raw data. No code is changed by this record.

## 8. Verification performed for this draft

Read only, baseline `feature/paper1-v14-analysis-fixes` at `f0dab73`: `analysis/workload/slice_p1a.py`
(`:1-60`, `:96-112`, `:113-180`, `:251-285`), `src/paper1/nvidia_workload.py` (`:1243-1283`),
`analysis/main/length_model.py` (`:119-230`, `:335-372`), `analysis/main/service_model.py`
(`:709-731`, `:1924-1975`), `src/paper1/nvidia_runtime.py` (`:4355-4380`). The §4 count imported
`analysis.workload.slice_p1a` and `analysis.workload.partition` with bytecode writing disabled; nothing
was written to the repository. No test was run.

## 9. Sign-off

| Role | Name | Date | Signature / words used |
|---|---|---|---|
| Researcher — R3.1–R3.12 | quangtuanitmo18 | 2026-11-14 | "1 kí đi" (chat) |
| Researcher — correction in R3.7 (fit on TRAIN, evaluate on SELECTION) | quangtuanitmo18 | 2026-11-14 | "1 kí đi" (chat) |
| Committed after signing (branch, commit) | | | |

- **Supervisor.** Prof. V.A. Bogatyrev replied to the memo of 2026-11-14 (question, hypotheses H1–H4, model set, novelty statement, optional non-Poisson descriptive series): «да, я поддерживаю направление для статьи, жду статью». Items marked [SUPERVISOR] are covered by that reply at the level of direction; changes made after the memo (E6 adopted, R4.12, campaign 109 runs / ≤ 278 000) are reported to him in the next update and do not need re-signature unless he objects.
- **Supersedes.** Where this record conflicts with a record listed in its *Amends* line, this record prevails from 2026-11-14; the amended records are not edited.
