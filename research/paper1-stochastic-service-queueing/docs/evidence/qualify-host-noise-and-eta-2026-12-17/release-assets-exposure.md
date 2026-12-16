# Exposure of release-assets-v2 lines during the round-30 B.1 analysis (reviewer round 31 C, 2026-12-17)

Metadata only; no value is repeated here. Source: the analysing agent's own transcript (nothing re-run or re-opened).

- Command: `grep -rn "19800\|19 800" src environment configs docs/plans/2026-12-05-paper1-main-rental-scripts | cut -c1-200 | head -12`
  (it did not exclude `release-assets-v2`, against the project rule). 12 lines printed, each cut at 200 characters:
  2 from `environment/nvidia/release.json`, 10 from `environment/nvidia/release-assets-v2/`:
  | File | Lines | Kind |
  |---|---|---|
  | `slice/P1A.json` | 1 | start of a partition unit-id list |
  | `snapshots/external3b/tokenizer.json` | 2 | one tokenizer vocabulary entry each |
  | `snapshots/external3b/vocab.json` | 1 | start of the vocabulary map |
  | `snapshots/main7b/tokenizer.json` | 1 | one tokenizer vocabulary entry |
  | `workloads/warmup-open-skeleton.jsonl` | 5 | numeric schedule fields (warm-up skeleton) |
- Split: no path names TRAIN, SELECTION or FINAL. The tokenizer/vocab lines are model vocabulary, not workload content. The
  warm-up skeleton is numeric schedule data of the warm-up workload. **`slice/P1A.json`: P1A is the partition that holds every
  split (TRAIN, SELECTION and FINAL are assigned inside it by hashed user id; pre-DEV note 2026-12-05 `:87-89`), so the printed
  200-character prefix of its unit-id list may include FINAL unit ids. This was not checked, because checking needs the split
  mapping of those ids.** Per round 31 C this is reported as a possible FINAL exposure: STOP on item C, reviewer to decide.
- Content: unit ids identify prompts (they are not prompt text); vocabulary entries are tokenizer data. The earlier sentence
  "no prompt or output text" in `b1-b5.md` is corrected: lines of encoded / identifying workload metadata were printed.
- Also: an earlier `grep -ril` over the rental-1 result folder scanned (did not print) `running-copy/workload/workloads/slice/pool-texts.jsonl`.
- Signed rules: CLAUDE.md guardrail 7 (never read FINAL-split data) and the project rule to exclude `release-assets-v2` in greps.
  No signed decision record was found that restricts tool reads of these asset files beyond that; not searched exhaustively.
- Nothing printed was used in any computation or written to any file other than the agent transcript.

## Reviewer ruling (round 32 C, 2026-12-17)

Stop lifted. The event is recorded; it is **not** a breach of FINAL result isolation: unit ids, not prompt text or
measurements, and used in no computation. The split of those ids is **not** to be checked (that would need the split
table). Follow-ups: the project CLAUDE.md now carries a model grep line that excludes `release-assets-*` and the workload
folders of exports, to be pasted into every agent brief; P1 carries one line in its reproducibility notes.
