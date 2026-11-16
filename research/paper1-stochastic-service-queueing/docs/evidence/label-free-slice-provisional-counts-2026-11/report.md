# Provisional counts of the label-free slice on the real P1A pool

- **Date:** 2026-11-15. Spec v4 S7, step 7 (S7 plan Q8). Code at commit `2a386ca`
  (`analysis/workload/slice_label_free.py`).
- **Status:** PROVISIONAL. The lengths are the pool's `l_tokens` (Mac-side counts). DR-3 R3.2
  defines eligibility by the engine-recounted length, which needs the image; bin membership can
  shift at the bin edges. Nothing here is a slice: no prompt id was written and no file under
  `data/` or `environment/` was created.
- **What was read:** columns `unit_id` and `l_tokens` of `data/interim/pool-v1/pool.parquet`
  (no prompt text, no label), `unit_id` and `partition_unit_id` of `clusters.parquet`, the id
  list of `P1A.json`. FINAL appears only as counts.
- **Command** (from the project directory, Python 3.12.14):
  `PYTHONPATH=src:. .venv/bin/python docs/evidence/label-free-slice-provisional-counts-2026-11/count_label_free_slice.py docs/evidence/label-free-slice-provisional-counts-2026-11/counts.json`
- **Inputs (SHA-256, first 12 hex):** pool `ff42b7913450`, clusters `751af7d482f4`, P1A
  `a80926f74de3`, pool manifest `6734830e15ff`. The pool and clusters digests equal those
  recorded in the pool manifest. The pool and clusters files are git-ignored local copies.
- **Output:** `counts.json` (SHA-256 `6bff5d801c26e54a…`), script `count_label_free_slice.py`
  (`90a4d31e5b975f82…`).

## Result

92 060 P1A prompts in 25 694 partition units; 70 074 in an L-bin; 21 986 outside every bin; none
without a length. Realised split shares: TRAIN 0.2994, SELECTION 0.2994, FINAL 0.3005, WARMUP
0.1006.

| Bin (L) | TRAIN | SELECTION | FINAL | WARMUP | Total |
|---|---|---|---|---|---|
| 32 | 6 128 | 6 255 | 6 454 | 2 133 | 20 970 |
| 64 | 7 309 | 6 901 | 6 915 | 2 442 | 23 567 |
| 128 | 3 196 | 3 135 | 3 456 | 1 045 | 10 832 |
| 256 | 2 158 | 2 256 | 2 233 | 684 | 7 331 |
| 1024 | 1 086 | 1 239 | 1 179 | 320 | 3 824 |
| 2048 | 683 | 776 | 836 | 289 | 2 584 |
| 4096 | 258 | 283 | 292 | 133 | 966 |

The four MIX1 rows (64, 256, 1024, 4096) equal the table of DR-3 §4, which was computed
independently while that record was drafted.

- **R3.3 floor (≥ 64 per split):** passes in every bin.
- **R3.12 (≥ 200 distinct TRAIN prompts per MIX1 mark):** passes: 7 309 / 2 158 / 1 086 / 258.
  The 4096 mark is 58 above the gate.
- **Repeat subset sizes (R3.11 note):** 100 in every MIX1 cell except 4096 (TRAIN 26,
  SELECTION 29, FINAL 30, WARMUP 14).
- **Largest-unit share:** no cell above the 0.25 trigger (largest: 4096 WARMUP 0.21, 1024 FINAL
  0.157).

## A point the gate does not show: partition units per cell

A partition unit is a near-duplicate cluster or a user unit; prompts of one unit are not
independent draws of content. The number of units is well below the number of prompts in every
MIX1 cell:

| Bin (L) | Split | Prompts | Partition units | Largest unit share |
|---|---|---|---|---|
| 64 | TRAIN | 7 309 | 2 747 | 0.057 |
| 64 | SELECTION | 6 901 | 2 786 | 0.028 |
| 64 | FINAL | 6 915 | 2 785 | 0.022 |
| 256 | TRAIN | 2 158 | 867 | 0.045 |
| 256 | SELECTION | 2 256 | 843 | 0.055 |
| 256 | FINAL | 2 233 | 838 | 0.117 |
| 1024 | TRAIN | 1 086 | 427 | 0.080 |
| 1024 | SELECTION | 1 239 | 416 | 0.152 |
| 1024 | FINAL | 1 179 | 428 | 0.157 |
| 4096 | TRAIN | 258 | 114 | 0.085 |
| 4096 | SELECTION | 283 | 123 | 0.127 |
| 4096 | FINAL | 292 | 123 | 0.072 |

DR-3 §4 states that the effective sample size of the N model at 4096 is "the number of distinct
prompts (a few hundred)". R3.12 counts distinct prompts and passes with 258; the number of
partition units in that cell is 114. Whether prompts of one unit are near-duplicates (same
content, hence likely the same N at temperature 0) or different prompts of one user was not
examined here — that needs the cluster ids and, to judge content, the texts. It is reported so
that the limitation statement of the paper can be written against the right number; no rule is
changed by this report.

## Not done

- The engine recount (R0–R2 of the tokenizer gate) and the slice itself.
- The exact-fit file for E1-min (needs the Qwen chat-template counter; `transformers` is not
  installed in `.venv`).
