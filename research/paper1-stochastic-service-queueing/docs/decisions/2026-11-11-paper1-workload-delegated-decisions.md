# Paper 1 workload pool: open decisions taken by delegation — 2026-11-11

**Status: DECIDED by delegation.**
- In chat on 2026-11-11, the researcher reported that the supervisor delegated the decisions to the researcher ("thầy cho tự quyết r").
- The researcher then delegated the open decisions to the assistant (session c3117a): "quyết hết cho tôi đi".
- The researcher can revoke any item below before the first real labelling run or the first real `write_slice`.
- No labels and no slice existed when this record was written, so no decision here could depend on a result.

**Scope.** These are the open items on `feature/paper1-workload-pool` at head 5d47708, as listed by the workload session on 2026-11-11. The items already settled there by signed records are not re-decided:
- the labeller model and runtime record;
- D1–D3 of `2026-11-11-paper1-4096-mark-and-mix1-base.md`;
- counting parse fallbacks separately from OTHER;
- the GPU rental for labelling.

**Criterion used for every choice.** Pick the option that keeps the workload definition fixed before any label, slice or model number is seen. Prefer reporting over changing a sample. Add a stop rule wherever a silent failure could freeze a wrong artefact. No option was chosen because it would make a model look better (guardrail 9).

## 1. Labeller runtime on a rented CUDA GPU — Category B

Decision: sign `2026-11-11-paper1-labeller-runtime-cuda-amendment.md` **as written (option a)**, with one added stop rule.

- **Why option (a).**
  - It gives one runtime and one run identity for every frozen label.
  - Staying on the Mac (option b) would label P1A on MLX, defer the vaults, and probably mix runtimes later.
  - The vault exception (rule 5 applied to a rented GPU, prompt text as labeller input only, the pod copy deleted before termination, no vault text or per-prompt vault statistic in any output) is the narrowest reading that still lets the five-partition D3 be computed.
- **Added stop rule (pre-registered; it cannot be changed after any GPU label is seen).**
  - Smoke stage: the GPU labels of the 20 smoke prompts must equal the Mac smoke labels on at least 19 of 20.
  - Full run: Mac-vs-GPU agreement on the slice-side units labelled on both runtimes must be at least 0.95.
  - If either check fails, stop before `finalize` and report the disagreeing units. Do not retune the instruction, batch size or decoding, and do not pick the runtime whose labels "look better". A fix then needs its own amendment.
  - **Why:** the amendment records the agreement but does not act on it. A broken vLLM path (template, special tokens, truncation) would otherwise be frozen silently.
  - The thresholds allow for the documented bf16 / batch non-invariance on borderline prompts, which affects a few labels, not 5 %.

## 2. D3 interpretation: MIX1 shares over all five partitions

Decision: **five partitions** (P1A, OPEN and the three vaults, as vault counts only, per rule 5). This is not P1A + OPEN only.

- **Why:** this is the workload session's own recommendation for the case where the vaults are labelled on the GPU pod, which item 1 now makes the case.
- It estimates the population shares from the whole kept pool and does not change the MIX1 definition's population.
- Vault labels enter only as counts. No vault prompt-level information reaches any fit or slice.

## 3. I4 ruling: vault statistics

Decision: **confirm as implemented** in `run_labelling`:
- vault checkpoint rows carry `unit_id`, `label` and `parse_status` only;
- there are no per-vault truncation or special-token flags;
- vault parse fallbacks are reported pooled;
- `finalize` refuses to mix vault and slice-side partitions in one labels file.

**Why:** this is the strict reading of design rule 5. Loosening it would be Category B and has no use before unsealing.

## 4. Effective n per cell

Decision: **report only (option a)**. For each cell, `coverage-report.json` reports:
- the number of distinct partition units;
- the largest single-unit share of the cell.

No per-unit cap is applied in the draw.

- **Pre-registered trigger.** If, after labelling and before the first real `write_slice`, any cell's largest single-unit share exceeds 0.25, draft a Category B amendment (per-unit cap or cell merge) and sign it **before** the slice is written. Otherwise the draw is unchanged.
- **Why:** the 4096 bin already shows no unit above 13 % of a split. A cap now would change the slice without evidence that it is needed.
- The code change in the coverage report is Category A.

## 5. Plan text deviation M4

Decision: record it in the plan's deviations log. Task 8 names `labels.parquet` / `labels-manifest.json`, but the runner writes `labels-<name>.json` (the `write_labels` format) and `labels-<name>-manifest.json`. This is not Category B.

## 6. Not decided here: dataset downloads

The next task, G-LIC long-context subsets (D2, plan Task 1), stays behind its gate. Each dataset download needs the researcher's approval in chat, naming the dataset, source, licence and size (guardrail 9). This delegation does not cover downloads, because none was specified when it was given.

## Sign-off

| Item | Decision | Authority |
| :--- | :--- | :--- |
| §1 CUDA runtime amendment | (a) as written + stop rule | Assistant by delegation ("quyết hết cho tôi đi"), 2026-11-11 |
| §2 D3 population | five partitions | same |
| §3 I4 | confirm as implemented | same |
| §4 effective n | report only + 0.25 trigger | same |
| §5 M4 | deviations log | same |
| Supervisor no-objection | Delegated to the researcher; see "Supervisor response" in the WP5 and Gap records (PR #6) | researcher, chat 2026-11-11 |
