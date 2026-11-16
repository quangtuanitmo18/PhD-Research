# Paper 1 — exact-fit builder: no duplicate prompt text within a block

- **Date:** 2026-11-16
- **Status:** **SIGNED by the researcher (quangtuanitmo18) in chat on 2026-11-16** ("Ký: the
  exact-fit builder drops candidates whose text duplicates an earlier one in the same block
  (rule of the builder, signed 2026-11-16)"; the text was prepared in the review session and
  pasted by the researcher). Contains no data.
- **Scope:** the exact-fit (FIXED_LENGTH) prompt builder `analysis/workload/fixed_length_run.py`
  and the slice audit. It changes which exact-fit prompts exist in `fixed-length.json`; it does
  not change the slice cells, the split assignment, any length, estimator or threshold.

## 1. Finding

The audit of the real label-free slice (pass 1, 2026-11-16, evidence
`docs/evidence/label-free-slice-pass1-2026-11/audit-2/`) checked all 1 582 exact-fit entries:
every one recounts to its target, is a word-boundary prefix of its P1A sources and has sources
of its own split. Four entries repeat the text of an earlier entry of the same block
(32|FINAL two pairs, 32|SELECTION one, 64|FINAL one): two different source prompts whose first
32 or 64 tokens are identical give the same exact-fit prompt. No v4 run serves these blocks
(E1 uses TRAIN at 64 / 256 / 1024 / 4096), but a slice with duplicate prompts could later send
one prompt twice without anyone noticing.

## 2. Rule (signed)

**R-XF1.** While building a block `(target L, split)`, an EXACT_FIT candidate whose prompt
text is identical to the prompt of an entry already kept in that block is dropped: it is not
kept, it does not count towards `needed + reserve`, and the walk over the seeded source windows
continues as before. The number of dropped candidates per block is recorded in
`fixed-length.json` (`duplicate_texts_dropped`). Identity is exact string equality.

**R-XF2.** The slice audit fails `fixed_length` if any block holds two entries with the same
prompt text (already implemented as `duplicate_prompts_in_block`).

## 3. Application to the pass-1 slice (required with the signature)

The slice is rebuilt on the Mac without an image, because no length changed in the engine
recount. Requirements: the audit passes 12/12 on the rebuilt slice, and every file of the slice
except `fixed-length.json` is byte-identical to the pass-1 slice. Result: recorded in
`docs/plans/2026-11-15-paper1-v4-release-pod-reading.md` §15.
