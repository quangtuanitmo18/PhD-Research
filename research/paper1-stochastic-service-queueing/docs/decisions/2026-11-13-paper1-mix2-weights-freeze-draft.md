# Paper 1 decision record (DRAFT TEMPLATE): MIX2 weights freeze — prepared 2026-11-13

**Status: DRAFT TEMPLATE. NOT SIGNED. Contains no data.** Prepared before any pilot run. Values
marked **[DATA]** are blank until the input runs are verified on the Mac. When filled, copy to
`docs/decisions/<sign-date>-paper1-mix2-weights-freeze.md` and sign that copy. No MIX2 run may
start, and `mix2-weights.json` may not be created, before the filled record is signed
(`build-assets-v3` reports `mix2_status: "BLOCKED_UNTIL_WEIGHTS"` until then; ruling R26).

- Authority: `docs/specs/2026-11-09-paper1-workload-dataset-design.md` (MIX2 "polarized"
  algorithm and anti-cherry-picking rule); `docs/plans/2026-11-10-paper1-workload-dataset-plan.md`
  (Task 9 note, H3 / F3); Task 12 spec §2.4.
- Category B: adds a weights file that changes asset digests. Sign before building.

## 1. Algorithm (copied from the design; do not edit here)

At each of the four marks: take the non-EMPTY family with the lowest median N and the one with the
highest median N, measured on pilot / DEVELOPMENT **TRAIN** E1 NATURAL_EOS runs at that mark, and
weight them 50/50; marks have equal weight (as MIX1). Inputs are N only; never model error, never
SELECTION or FINAL data. The algorithm may be revised at most once, only if H3 fails, using
DEVELOPMENT CV(N) only, under its own decision record.

## 2. Choices fixed before data (SIGNED 2026-11-13)

The former choices a–g are replaced by rules M-a to M-j of
`docs/decisions/2026-11-13-paper1-mix2-rules-before-data.md`, signed by the researcher in chat on
2026-11-13 ("Ký theo đề xuất"), before any pilot v3 run. In short: input = pilot TRAIN seed 11 if
every (mark, non-EMPTY family) has ≥ 30 distinct prompts there, else DEVELOPMENT TRAIN 11 + 29
(decided on counts before any N is read); ties broken by mean N, then cap-hit share, then family
index; one eligible family → weight 1.0; full tie → MIX1 weights at that mark; no mark dropped;
cap hits kept at N = cap; old 2g deleted. Do not restate the rules here.

| Item | Value |
|---|---|
| Input branch chosen by M-a (pilot / DEVELOPMENT) and the counts table that decided it | **[DATA]** |
| Marks under M-d (single family / full tie), if any | **[DATA]** |

## 3. Inputs

| Item | Value |
|---|---|
| Source campaign id and archive SHA-256 | **[DATA]** |
| Run ids used (cell, seed, split = TRAIN only) | **[DATA]** |
| Slice id and `labels` SHA-256 (family of each prompt) | **[DATA]** |
| Analysis code commit; tool and exact command | **[DATA]** (see §6: tool not yet written) |

## 4. Median N per mark and family (TRAIN, NATURAL_EOS)

| Mark | F1 | F2 | F3 | F4 | F5 | Lowest | Highest |
|---|---|---|---|---|---|---|---|
| 64 | **[DATA]** | | | | | | |
| 256 | **[DATA]** | | | | | | |
| 1024 | **[DATA]** | | | | | | |
| 4096 | **[DATA]** | | | | | | |

Each cell: median N (distinct prompts n, mean N, cap-hit share). Ineligible (M-b) cells marked.

## 5. Frozen weights

`mix2-weights.json` SHA-256: **[DATA]**. Content: per mark, two families at 0.5 each (or the M-d note: single family at 1.0, or MIX1 weights on a full tie). Assets rebuilt with the weights file, hashes synced, bundle version
**[DATA]**, `mix2_status` after rebuild **[DATA]** (expected `READY`-equivalent, not BLOCKED).

## 6. Open before the pilot (found 2026-11-13 by grep over `analysis/` and `src/`)

The code gates on the presence and digest of `mix2-weights.json` (`mix2_gate_v2`,
`mix2_blocked_collect_refusal`) but no function was found that computes it from run data. The
writer (schema parallel to `p1a-mix1-weights-v1`, bindings to the input archive and labels
digests, tests on a synthetic fixture) should be specified and reviewed BEFORE the pilot, so the
algorithm cannot be shaped by the observed N.

Scheduling note: if M-a selects the DEVELOPMENT branch, the DEVELOPMENT session needs a planned
pause (E1 done -> compute -> sign -> rebuild assets -> image rebuild if asset digests enter the
image -> MIX2 runs). Under the pilot branch the record is filled in the S2 -> S3 pause with Task 12b.

## Sign-off

- Rules (§2): SIGNED 2026-11-13 in `2026-11-13-paper1-mix2-rules-before-data.md`.
- Filled record: Researcher ____ (date), before any MIX2 run.
