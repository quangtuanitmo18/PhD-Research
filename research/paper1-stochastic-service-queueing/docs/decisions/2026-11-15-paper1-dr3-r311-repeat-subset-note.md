# Paper 1 — DR-3 R3.11 note: the repeat subset in the label-free design

- **Date:** 2026-11-15
- **Status:** SIGNED by the researcher on 2026-11-15 (§5). Not implemented yet (spec v4 S7,
  step 1: the subset is written into the label-free slice manifest).
- **Amends:** nothing. Fixes a detail that the signed
  `docs/decisions/2026-11-14-paper1-dr3-workload-label-free-mix1.md` R3.11 leaves open. The
  signed DR-3 is not edited.
- **Category:** B (it defines which prompts recur across runs). Written before the slice is
  drawn and before any pilot v4 or campaign v4 run; no v4 data exist.

## 1. What the signed record says

R3.11: "The 10 % repeat subset of 12b R8 is extended to every open-loop cell at every load: the
same subset of prompt ids recurs across loads and seeds." 12b R8
(`analysis/preregistered/sample_size_12b.py`, `repeat_subset`) draws 10 % by seeded sampling
stratified by prompt family, for isolated NATURAL_EOS cells. Campaign v4 has no family labels
(DR-3 R3.1–R3.4) and no isolated NATURAL_EOS cell, so R8 cannot be applied as written, and
R3.11 does not say how the subset is drawn.

## 2. Rule (signed)

The R3.11 repeat subset of a `(L, split)` cell is the first
`K = min(⌈0.10 · n⌉, 100)` prompts of the cell in the seeded `_order_key` order
(`analysis/workload/slice_p1a.py:109-110`), `n` being the number of prompts of the cell. It is
written into the label-free slice manifest. No serving rule is added: the MIX1 selector takes the
prompts of a cell in that order and cycles (R3.4), so every run of a split starts each mark at
the first position of the same cell.

## 3. Reasons (researcher, 2026-11-15)

- `_order_key` is a seeded order that does not depend on the content or the length of a prompt,
  so the first K prompts of a cell are a seeded random sample of the cell.
- `K ≤ 100` guarantees that every run serves the whole subset: a run of 2 000 requests draws
  about 500 per mark. A scattered 10 % sample of a large cell (731 prompts in a cell of 7 309)
  would contain many prompts that a run never reaches.
- The family stratification of 12b R8 no longer exists in v4.

## 4. Limits

- The cap of 100 is a deliberate departure from "10 %": in a large cell the subset is smaller
  than 10 % of the cell. In such a cell 10 % could not be served within one run anyway.
- The guarantee "every run serves the whole subset" is for runs with at least 2 000 attempts
  under a uniform mark draw; it is checked by a test on the v4 run plans, not assumed. Closed-loop
  runs of 1 000 completions draw about 275 per mark, still above 100.
- The subset is defined on the slice as drawn. An exclusion after the engine recount changes
  the cell and therefore the subset; the slice must be final before pilot v4 (S7 plan §2.1).
- What is reported (share of repeated prompts whose N differs across loads or batch sizes, by
  mark) is unchanged from R3.11 and belongs to the analysis layer.

## 5. Sign-off

| Role | Name | Date | Signature / words used |
|---|---|---|---|
| Researcher — §2, §3 | Thanh (quangtuanitmo18) | 2026-11-15 | "Q6: ký (2026-11-15) as proposed: the R3.11 repeat subset is the first K = min(ceil(0.10*n), 100) prompts of each (L, split) cell in the seeded _order_key order. Record the reason: …" followed by the three reasons of §3 (chat) |

- Signed in chat on 2026-11-15, before the slice is drawn. The signing message was sent by the
  researcher as text prepared in the review session (Claude Science); the rule was proposed by
  the implementer in the S7 plan (`18858a9`, Q6).
