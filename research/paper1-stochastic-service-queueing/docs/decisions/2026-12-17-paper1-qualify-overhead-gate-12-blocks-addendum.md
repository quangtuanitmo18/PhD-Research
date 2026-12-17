# Paper 1 — qualify overhead gate: 12 blocks per cell and one re-qualify (Category B addendum)

- **Date:** 2026-12-17. **Status:** SIGNED by the researcher in his own words (2026-12-17 14:30 MSK, §6), after the reviewer's read (round 33). Earlier text of this line follows as history: The reviewer read the text at `65a2ff0` (round 33) and does not object.
  Round 33 A: a general delegation ("làm hết") is not a signature of a Category B record; the researcher's own words naming
  this record and the 12-block choice are still to come (§6). The code change (`7ec8184`) is on
  `feature/paper1-main-campaign-code`; no image is pushed and no pod is created before the signature. History: on
  2026-12-17 this line read "SIGNED by the researcher (delegated in chat)" (`c3e69a1`).
- **Option chosen by the researcher:** (B) with **12 blocks** (chat, 2026-12-17, after reviewer round 31 A; confirmed after
  round 32 A, where the reviewer advised 18: the researcher chose 12).
- **Amends:** the NVIDIA qualify overhead gate (`src/paper1/nvidia_qualification.py:2773-2858`, `:3066-3088`, release
  `b248208d…`), which carries the design of `docs/specs/2026-09-27-mac-engine-event-overhead-design.md` (six-permutation
  crossover `:46`, `:88-99`; 5 % margin `:28`; "no extra block can be appended to narrow an interval after results are
  inspected" `:127`; the twelve-block design was "deferred" `:47`). Sits next to `2026-11-14-paper1-dr4-campaign-v4.md` R4.12
  (host identity). Evidence: `docs/evidence/qualify-ba-gate-risk-2026-12-17/` (`ba_boot.py/.out`, `ba_boot12.py/.out`) and
  `docs/evidence/qualify-host-noise-and-eta-2026-12-17/` (`b1-b5.md`), code branch `feature/paper1-main-campaign-code`.

## 1. What changes

1. **12 blocks per cell.** Each model × regime cell runs the six permutations of `OVERHEAD_BLOCK_ORDERS` twice (blocks 0–5,
   then 6–11 in the same order). The B/A and C/B bounds are the 90 % two-sided interval exp(mean ± t(0.95; 11) · sd / √12)
   of the per-block log ratio, t(0.95; 11) = 1.7958848187. **Unchanged:** the thresholds (B/A interval inside [0.95; 1.05]
   for latency and makespan; C/B upper < 1.05), the 90 % level, 64 measured and 20 setup requests per condition, the
   regimes, the models, the decision "any cell fails -> qualify refused". The count checks scale with it (72 -> 144 rows per
   model, 18 -> 36 per cell, the overlap/queue minimums per the same rule); the exact list is in batch plan round 30 B.5.
2. **At most one re-qualify per campaign** after a `BA_FIDELITY_OUT_OF_BOUNDS_*` refusal, signed by the operator under the P1
   pre-authorization with the same qualify cap. A second refusal in the same campaign: **stop and ask the researcher**. Every
   attempt (passed and refused) is kept with its qualification report and listed in the campaign report. A qualify refused
   in DEV before any data are collected is handled the same way (one re-qualify, then stop and ask). **A re-qualify is the whole
   procedure with all 12 blocks per cell; its measurements are never pooled with the refused attempt; the decision rests on
   the re-run alone; both reports are kept and listed** (round 32 A.2).
3. **No host-screen threshold.** `mr-mac.sh host-screen` runs after every qualify and its verdict and per-cell sd are
   written to the report as **description only**; its exit code blocks no step (round 31 A).

## 2. Why, with numbers

- **Pilot 2** (A100 SXM, US-WA-1, 2026-12-04): the external3b/burst4 cell passed with B/A makespan [0.9738; 1.0498] (point
  1.0111) and latency [0.9747; 1.0497]; sd of log(B/A) 0.0457 / 0.0451, about 3.5 × the other cells (0.013–0.015). The
  makespans of all three conditions fall in three levels (≈ 15.4 / 15.9 / 16.5 s) with no order effect; a reused server
  shows the same spread (`b1-b5.md` B.1). **Rental 1** (same data center, same recorded host fields): all cells sd ≤ 0.0125,
  every bound well inside. The cause of the pilot-2 noise is not known; the recorded host fields do not separate the two pods.
- **Reviewer's simulation** (one ratio, normal on log, seed 20261217, 200 000 draws): sd 0.0457 and true B/A 1.00 -> refusal
  0.484 / 0.058 / 0.005 at 6 / 12 / 18 blocks; true B/A 1.05 -> 0.95 at every n (the power to catch a real 5 % slowdown
  does not depend on n); sd 0.0125 -> 0.000.
- **This record's run** (`ba_boot12.out`, both ratios and C/B together, the release formula, n = 6 bounds checked equal to
  the release function; B = 20 000):

  | Pilot-2 data, P(qualify refused) | 6 blocks | 12 blocks | 18 blocks |
  |---|---|---|---|
  | block bootstrap (n blocks drawn from the 6 measured) | 0.466 | 0.102 | 0.019 |
  | normal on log, each cell's measured mean and sd | 0.793 | 0.289 | 0.078 |
  | same, 3 / 5 qualifies in a rental (bootstrap) | 0.85 / 0.96 | 0.28 / 0.42 | 0.06 / 0.09 |
  | Rental-1 data, both methods | 0.000 | 0.000 | 0.000 |

  Power check reproduces the reviewer: true 1.05 -> 0.95 at n = 6, 12, 18; sd 0.0125, true 1.00 -> 0.000.
- **Limits.** The bootstrap draws 12 blocks from only 6 measured values, so it understates the spread (it cannot produce a
  block worse than the worst seen) and its 0.10 is optimistic. The normal model uses the measured point 1.011 as the truth;
  if the true B/A is 1.000 the per-cell figure falls to the reviewer's 0.058. So on a pilot-2-like host, **12 blocks leaves
  about 6–29 % refusal per qualify** (not 6 %), and with one re-qualify about 0.4–8 % per campaign that the campaign stops and
  asks (p²). 18 blocks: 0.5–8 % per qualify. On a rental-1-like host both are 0.
- **Cost of the re-qualify (round 32 A.3).** With up to two attempts, a true overhead of exactly 1.05 passes the gate with
  probability about 1 − 0.95² ≈ 0.10 instead of 0.05. This is the price of item 2.
- **Post-hoc decision, stated.** This change is decided after seeing the pilot measurements, which the source design forbids
  for a single study (`:127`). It is made before any main-campaign qualify, for all cells and campaigns alike, and it changes
  neither the thresholds nor the confidence level. Its effect is a smaller false-refusal rate on a noisy host at the same
  ≈ 95 % power against a true 5 % slowdown.

## 3. Cost (pilot-2 timing, `b1-b5.md` B.5)

- Pilot-2 qualify of both models: 9 527 s, of which A/B/C ≈ 9 100 s (main7b ≈ 5 290 s, external3b ≈ 3 810 s). 12 blocks adds
  one more A/B/C pass: **+9 100 s ≈ +2.53 h per two-model qualify** (+5.5 USD at 2.19 USD/h); 7B only +1.47 h; 3B only +1.06 h.
- New expected qualify: DEV and DEV-3B 2.6 -> **5.1 h** each; FINAL 3.92 -> **6.45 h**; replacement (7B) 3.46 -> 4.93 h; top-up
  both / 7B / 3B 3.92 / 3.46 / 3.18 -> 6.45 / 4.93 / 4.24 h. Caps by the P1 rule (1.5 × expected, up 0.1 h): DEV and DEV-3B
  3.9 -> **7.7 h**, FINAL 5.9 -> **9.7 h**, replacement 5.2 -> 7.4 h, top-up qualify 5.9 -> 9.7 h (both models).
- Expected whole rental: +3 × 2.53 = **+7.6 h** (132.9–138.8 -> about 140.5–146.4 h; +16.6 USD). Whole-rental cap (sum of
  the planned stage caps): 242.1 + 3 × 3.8 = **253.5 h / 555.2 USD**. **Re-qualify rows (round 32 A.4):** each campaign gets a
  "re-qualify" cap equal to its qualify cap (DEV 7.7 h, DEV-3B 7.7 h, FINAL 9.7 h), added to the whole-rental cap (sum of
  stage caps) and not to the expected cost. Whole-rental cap **without** re-qualify rows **253.5 h / 555.2 USD**; **with** them
  **278.6 h / 610.2 USD**. Contingent campaigns (top-up, replacement) carry their own qualify cap as their re-qualify cap
  if they run.
- Option 18 blocks for comparison: +5.2 h per qualify, expected whole rental +15.6 h, whole cap about +22.8 h.

## 4. What the code change will be (after signature only)

Only `src/paper1/nvidia_qualification.py` and the tests that pin the counts (`tests/test_nvidia_qualification.py:298-299`,
`tests/test_qualify_failure_records_bounds.py`), per batch plan round 30 B.5; then re-sync, a new release descriptor, a full
G1, image build, container dry run to the end of S5 (with S5r 6 runs), and T9 after a "go". The re-qualify limit (item 2) and
the descriptive host screen (item 3) are operator rules on the sheet and in `mr-mac.sh`; no release file.

## 5. Reviewer answers (round 32, 2026-12-17)

1. Block count: the reviewer accepted the 6–29 % finding and advised 18 blocks; **the researcher chose 12**. The 12-block
   figures stand.
2. Re-qualify cost: one "re-qualify" cap row per campaign, equal to its qualify cap, inside the whole-rental cap, not in the
   expected cost (§3).
3. A re-qualify is the whole procedure with all blocks, not pooled with the refused attempt (§1 item 2).

## 6. Sign-off

| Role | Name | Date | Words used |
|---|---|---|---|
| Reviewer | (relayed by the researcher in chat) | 2026-12-17 | "Đã đọc bản ở 65a2ff0 ngày 2026-12-17 (vòng 33), sau khi mã đã đổi; không phản đối nội dung; reviewer khuyên 18 block, nhà nghiên cứu chọn 12." |
| Researcher | Nguyen Quang Tuan (quangtuanitmo18) | 2026-12-17 14:30 MSK | "kí 12 block" — typed in chat in reply to the request for his own confirmation of this addendum (text at `c3e69a1`, revised `65a2ff0`/`5c8a773`) and the 12-block choice; this is the only pending 12-block record. Recorded by Claude Code. |
| Researcher (history, not a signature — round 33 A) | Nguyen Quang Tuan (quangtuanitmo18) | 2026-12-17 | Approval given in chat and delegated to Claude Code to record: "b giúp tôi duyệt nhá, giừo tôi đi ngủ b làm hết nhé" ("please approve it for me; I am going to sleep, do everything"). Recorded by Claude Code on the draft at `eefbff5` + this line. |
