# Paper 1: the 4096 mark under rule F1, and the MIX1 share base — 2026-11-11

**Status: SIGNED by the researcher in chat on 2026-11-11 ("A + B, MIX1 sau"), on the basis of the
step-4 report `docs/evidence/p1a-4096-feasibility-2026-11/report.md` (commit 26d6e3a). Category B
(coverage handling at one mark; definition of the MIX1 share base). Not yet implemented: no
labels exist, no slice has been drawn, nothing downloaded.**

Builds on, without editing: `2026-11-10-paper1-real-prompt-workload-amendment.md` (items 2, 5, 7),
`2026-11-10-paper1-partition-balance-amendment.md` (B2, c* = 921), the tokenizer-gate record
`2026-11-11-paper1-tokenizer-gate-before-slice.md`, and plan
`docs/plans/2026-11-10-paper1-workload-dataset-plan.md` (H1, F1, Tasks 1, 9).

## 1. Decisions

**D1 (option A). The 4096 mark keeps only its non-EMPTY (family × 4096) cells.** The EMPTY rule
(≥ 64 distinct prompts in each of TRAIN, SELECTION, FINAL) and MIN_PROMPTS are unchanged. If,
after labelling, fewer than three families are non-EMPTY at 4096, H1 is recorded as rejected at
that mark exactly as pre-registered, rule F1's log entry is written, and the mark is served with
the non-EMPTY families only; MIX1 and MIX2 weights at 4096 renormalize over those cells. No
threshold, bin edge or family definition is lowered or merged to rescue the mark.

**D2 (option B). The long-context source is pursued for F1/F2 at 4096.** Plan Task 1 (gate G-LIC)
runs next: per candidate subset, source, license and redistribution status are verified and only
subsets with verified licenses are kept. Items are ingested as pool units with `source = longctx`
(plan Task 3) and are eligible for the 4096 bin only; they are labelled by the same frozen
labeller and carry their source in the slice manifest. If no subset passes G-LIC, the design's
fallback stands: the 4096 bin holds long WildChat prompts only and D1 applies alone. Every dataset
download still needs approval in chat (name, source, size).

**D3. MIX1 family shares are computed on the kept pool-v1, after the c\* unit-cap exclusion.**
"The whole pool" in plan Task 9 and in the design's MIX1 definition means the 230,307 prompts of
the five sealed partitions (P1A, VAULT-B, VAULT-P2, VAULT-P3, OPEN), never the 161,375 prompts
excluded under B2. Shares are over F1–F5 with OTHER excluded, pool-wide, then renormalized per mark
over non-EMPTY cells (design). Vault prompts contribute counts only (vault rule 5).

Interpretation recorded for confirmation: D3 uses all five partitions. A preliminary estimate on
P1A + OPEN (available before the vault pass) may be reported but is not the frozen value.

## 2. Rationale (from the report)

- P1A holds 258 / 283 / 292 prompts in the 4096 bin per split; a keyword proxy on TRAIN +
  SELECTION shows F4 ≈ 39 %, F1 ≈ 10 %, F2 ≈ 8 %, F5 ≈ 1 %. Three families at ≥ 64 each is
  structurally unlikely from WildChat alone; the design already named this case and its remedy (B).
- The excluded set is dominated by one 100,213-prompt template unit (25.6 % of the pre-exclusion
  pool) and 28 heavy users; computing MIX1 on it would weight families by prompts that can never be
  served and would add ≈ 111 M tokens to the labelling run.

## 3. What this record does not decide

- Which long-context subsets pass G-LIC (Task 1 output), and the exact longctx extraction rule.
- Whether an F1 rebalance at other marks is needed (decided after labelling, per the plan).
- Anything about MIX2 (separate record after pilot/DEVELOPMENT TRAIN E1 runs).

## 4. Sign-off

- Researcher: Thanh (quangtuanitmo18). Date: 2026-11-11. Decision: D1, D2, D3 as written
  ("A + B, MIX1 sau"). The five-partition interpretation in D3 is to be confirmed or amended in
  chat before MIX1 is frozen.
