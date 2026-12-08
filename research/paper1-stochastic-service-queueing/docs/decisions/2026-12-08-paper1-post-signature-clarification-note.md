# Paper 1 note of 2026-12-08: clarifications after the signatures of records 1 and 2

- **Status:** SIGNED by the researcher on 2026-12-08 (version `24265df`, seven lines); accepted by the reviewer with seven lines (2026-12-08). Category B. Before the signature, plan task I3 (replacement seeds) and the H3 parts that use replacement runs waited for it; they may now proceed.
- **Ruling implemented:** reviewer ruling of 2026-12-08 on the post-signature batch plan (`docs/plans/2026-12-07-paper1-post-signature-batch-plan.md`, code branch `e119866`), part B; lines 6 and 7 from the reviewer's second ruling of 2026-12-08 (answers Q18 and Q22 (d), part B) and the reviewer's ruling on Q28 (line 6 figures). Both rulings were relayed by the researcher in chat.
- **Clarifies:**
  - record 1 `2026-12-07-paper1-pre-release-campaign-amendment.md` (signed `25a7186`), §6 and §6.1 (a);
  - the pre-DEV note `2026-12-05-paper1-pre-dev-note.md` `:107`;
  - the H3 amendment `2026-12-07-paper1-dr1-h3-amendment.md` §2.8;
  - DR-4 `2026-11-14-paper1-dr4-campaign-v4.md` §5;
  - the sample-size record `2026-12-04-paper1-main-sample-size-draft.md` §6D.8;
  - record 1 §8 and §9 (lines 6 and 7).

  None of these files is edited.

## The seven clarifications

1. **Replacement runs in the SELECTION analyses (record 1 §6.1 (a); the reviewer's answer to Q3).**
   - A run taken with a replacement seed (127, 131, 137, in that order) takes the place of the lost run in every SELECTION analysis:
     - family selection (CRPS);
     - the mean-preservation interval;
     - the G5 diagnostic;
     - H3: the lost run's R_{s,l} is replaced by the replacement run's R, and the replacement is labelled as such.
   - Rows of a PARTIAL run are never used.
   - This changes the role of seeds 127/131/137 from the one written in the pre-DEV note `:107` and H3 §2.8. Those were written for the G5 extra collection, which lapsed under record 2.
2. **Top-up cell table (DR-4 §5; Q4; recorded for transparency, Category A).**
   - The top-up campaign (seed 113) covers every TRAIN cell that feeds a gate, for both 7B and 3B. This includes the RHO020 cells of both models, the three 3B loads and CL-MIX1-3B K12.
   - The limit stays at most one extra seed per gate and cell, as DR-4 §5 says.
3. **Correction to the FIXED_LENGTH figure in record 1 §6 (Q16).**
   - Pilot 2 had **1 540** FIXED_LENGTH attempts, not 1 760: eight E1 runs (P02, P03 and P04 at 220 attempts, P05 at 110, each with seeds 11 and 47; `configs/nvidia-campaign-v4-pilot.toml`, E1 cells).
   - All 1 540 completed, and 17 490 + 1 540 = 19 030 rows (evidence `docs/evidence/pilot2-wst-completeness-2026-12-07/`, code branch `187a286`).
   - The conclusions of record 1 §6 do not change.
4. **PB2 dropped from this campaign (sample-size §6D.8).**
   - Per-token timestamps for Paper B will be collected in Paper B's own DEV campaign.
   - The reviewer agrees to the drop on condition that the researcher confirms it. The signature below is that confirmation.
5. **New caps.** The new caps that answer Q11 and Q12 are set in the pre-authorization draft P1 (plan task P1), which the researcher signs separately:
   - every campaign's cost approval and stage caps satisfy L6 (expected ≤ 70 % of the authorization) and L8.1;
   - FINAL's qualify stage has its own cap line inside the FINAL block.
6. **FINAL's qualify includes blocks A/B/C (record 1 §8 and §9; Q17, Q18, Q19).**
   - In the FINAL v4 campaign, qualify runs blocks A/B/C on prompts from the labelled capacity-measurement set, because A′ and candidate-main need a QUALIFIED report of FINAL itself.
   - Per model (`qualify --model <id>`), it also runs two closed-loop k = 16 repeats of the DEV opening (seeds 1101, 1102) and writes `qualification/final-start-capacity-<model>.json`. Collect refuses a model's FINAL block unless that report has `final_block_may_start = true` and that model's qualify ran after the latest server restart.
   - A/B/C runs once for both models, before FINAL's freeze step; `qualify --model` runs only the two capacity repeats, right before each block. The top-up campaign follows the same scheme (reviewer, Q28, option (a)).
   - FINAL's qualify totals 3.92 h / 8.58 USD, i.e. 2.72 h more than the 1.20 h line of record 1 §8. These figures come from the cost model (`cost_model.closed_run` and the pilot-2 run table, at 2.19 USD/h); they are not measured and do not include server start time. They go into P1, with FINAL's qualify cap line (Q12).
7. **The top-up campaign qualifies on itself (record 1 §9; DR-4 §5; Q22 (d)).**
   - Only the model(s) with topped-up cells are qualified: own preflight, blocks A/B/C, two capacity repeats, and the ratio against the DEV opening.
   - If the ratio deviates by more than 5 %, the top-up is not collected; the gate stays failed and is reported.
   - DEV's report is never copied.
   - P1's top-up cap includes qualify.

## Sign-off

| Role | Name | Date | Words used |
|---|---|---|---|
| Reviewer | (relayed by the researcher in chat) | 2026-12-08 | "The 2026-12-08 clarification note is accepted with seven lines." (translated from Vietnamese) |
| Researcher | Nguyen Quang Tuan (quangtuanitmo18) | 2026-12-08 | "Nhà nghiên cứu ký ghi chú làm rõ 2026-12-08 (bảy dòng, bản 24265df). Chữ ký xác nhận bỏ PB2." (relayed in chat) |
