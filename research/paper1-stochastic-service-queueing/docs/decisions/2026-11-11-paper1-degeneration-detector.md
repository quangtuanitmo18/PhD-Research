# Paper 1: text-degeneration detector, frozen rule — 2026-11-11

**Status: DRAFT (implementation of a pre-registered rule; no sign-off needed for the rule itself,
which is already signed in the real-prompt amendment item 8 and the design section "Text
degeneration"). The validation step and any threshold change need the researcher's signature.**

## 1. Rule as implemented (`analysis/workload/degeneration.py`, plan Task 13c)

- Input per request: `finish_reason` (`"length"` or `"stop"`, as the v13 runtime records it) and
  the stored generated text (bundle v13 output-text persistence), re-tokenized with the pinned
  Qwen2.5-7B-Instruct tokenizer (revision `a09a3545`, the counting tokenizer of the pool).
- `repeated_4gram_share`: among the 4-grams of the last 128 generated tokens, the share that
  repeats an earlier 4-gram of the same window (0.0 when the window holds fewer than 4 tokens).
- `DEGENERATE` iff `finish_reason == "length"` and the share is at least 0.50.
- `classify()` returns the inputs and verdict for the per-request record; never excludes a request
  from any result (degenerate requests are real load).

## 2. Validation (to do, after pilot / DEVELOPMENT TRAIN runs)

- The researcher hand-checks at least 100 cap-hit outputs from TRAIN runs (never FINAL), blind to
  the detector's verdict; report precision and recall.
- The threshold may be adjusted once, here, before any queueing result is looked at; the adjusted
  value and the confusion counts are recorded in §3.

## 3. Sign-off (validation)

- Researcher: ____ Date: ____ Threshold kept / changed to ____ Precision ____ Recall ____
