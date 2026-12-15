# Paper 1 record of 2026-12-15: rehearsal cap for the DEV campaign

- **Status:** **SIGNED by the researcher (Nguyen Quang Tuan (quangtuanitmo18)) in chat on 2026-12-15**, option (b), after the reviewer's round-22 acceptance. Was: DRAFT, for the reviewer, then the researcher's signature. Category B: it raises a signed budget cap and changes a release constant (`src/paper1/nvidia_rehearsal.py`, `REHEARSAL_MAX_SECONDS` / `REHEARSAL_MAX_USD`). No code changes before the signature.
- **Researcher's preference (chat, 2026-12-15):** option (b) below ("oke theo bạn", agreeing with the main session's recommendation). This is not the signature; the signature line below is.
- **Amends:** the rehearsal line of uniform-cap amendment B3 (`2026-11-25-paper1-v4-uniform-output-cap-amendment-draft.md`, B3 "Budget caps to re-sign before rental 2": rehearsal "about 15 600 s / 10 USD"; signed 2026-11-25, branch `feature/paper1-pilot-rental1`, commit `965a934`), and the rehearsal row of the sample-size record §6A.6 (`2026-12-04-paper1-main-sample-size-draft.md:321` and `:885`: 4.33 h / 9.5 USD, expected 0.35 h). Neither file is edited.
- **Why:** the round-20 ruling (C.0 option (a)) makes the DEV campaign rehearse the first run of each stage family plus the run-limits L7 runs, and orders: compute expected and worst-case time exactly as the header of `nvidia_rehearsal.py` describes; if 1.5 × worst exceeds 15 600 s, stop and report. The implementation (code branch `192150c`, not re-synced) stopped there.

## 1. The numbers (verified by the implementing agent by running the module's own time functions; not an A100 measurement)

DEV rehearsal set, 6 runs, all main7b (round-20 rule):

| Run | Why in the set | expected warm-up (s) | warm-up timeout (s) | run (s) |
|---|---|---|---|---|
| CL-MIX1 K16 seed 11 | first of family CL | 127.9 | 3 600 | 458.0 |
| OPEN-DEV RHO075 seed 11 | first of family OPEN-DEV | 174.8 | 3 600 | 271.8 |
| E1 P03 seed 11 | first of family E1 | 289.3 | 3 600 | 327.0 |
| E1 P05 seed 11 | L7, longest warm-up of E1 | 2 409.2 | 4 819 | 2 662.2 |
| OPEN-DEV RHO020 seed 11 | L7, OPEN-DEV | 655.6 | 3 600 | 839.1 |
| CL-MIX1 K01-S seed 47 | L7, CL | 2 047.1 | 4 095 | 2 466.8 |

Inputs: the pilot-2 timing prior (SHA-256 `e5a7d6b6…`), which the pilot-2 run table names as the timing prior for DEV (`2026-12-02-paper1-pilot2-run-table-draft.md:202`), and pilot 2's capacity estimates (main7b 1.5254 rps, external3b 2.4228 rps).

| | seconds | hours |
|---|---|---|
| expected | 7 144.9 | 1.98 |
| worst case (expected + one L5 rerun of E1-P05 after a warm-up timeout) | 12 336.9 | 3.43 |
| 1.5 × worst | 18 505.4 | 5.14 |
| signed cap | 15 600 | 4.33 |

With the rental-1 prior (the literal basis in the module header) the same set gives 1.5 × worst = 10 950–11 829 s. That prior measured E1-P05 at a 512-token output; amendment B4's guard refuses it for a real v4 freeze.

## 2. Options

- **(a)** Read the rule with the rental-1 prior, so the set passes under 15 600 s. Not recommended: it picks the input by the outcome, and the prior is one the code refuses in production.
- **(b) Raise the rehearsal cap to 18 600 s / 11.5 USD** (ceil(18 505.4 / 300) × 300 s; 18 600 s × 2.19 USD/h = 11.32 USD, rounded up to 11.5 USD). Keeps the round-20 rule and its L7 run. **Recommended; the researcher prefers this option.**
- **(c)** Drop E1-P05 from the DEV set. Removes exactly the long warm-up L7 exists to rehearse.
- **(d)** Rehearse DEV without a timing prior (3 runs, about 1 117 s). Contradicts "timing prior for DEV".
  The reviewer proposed (d) for its cost (about 1.7 h and 3.7 USD less expected) and noted that (d) is a deviation from the signed run-limits L7; the researcher chose (b), which keeps L7 as signed (reviewer round 22, A.1).

## 3. What (b) changes

1. `REHEARSAL_MAX_SECONDS` 15 600 → 18 600 and `REHEARSAL_MAX_USD` 10.0 → 11.5 in `src/paper1/nvidia_rehearsal.py`, with a comment citing this record. Expected / cap = 7 144.9 / 18 600 = 0.38 (≤ 0.70, run-limits L6); worst / cap = 0.66.
2. The pilot rehearsal set is unchanged; its time only gets more headroom.
3. P1's cap table: rehearsal row 4.33 h / 9.5 USD → 5.17 h / 11.5 USD; expected 0.35 h → 1.98 h. The whole-rental expected rises by about 1.6 h (about 3.6 USD at 2.19 USD/h).
4. The USD cap is computed at 2.19 USD/h. If the rental day's rate is above 2.23 USD/h, the USD limit is below 1.5 × worst; the worst case still fits in 11.5 USD up to 3.36 USD/h. The operator prints this line with the day's rate before signing the rehearsal stage (reviewer round 22, A.2).
5. Then: re-sync, new descriptor and pins, full G1, as round-20 C.0 (a) 7 orders.

## 4. What this record does not change

The rehearsal selection rule of round 20; run-limits L5, L6, L7, L8; the never-raise-a-running-stage rule; every other cap; every threshold and estimator.

## Sign-off

| Role | Name | Date | Words used |
|---|---|---|---|
| Reviewer | (relayed by the researcher in chat) | 2026-12-15 | read the draft and recomputed the numbers (round 22) |
| Researcher | Nguyen Quang Tuan (quangtuanitmo18) | 2026-12-15 | "Ký, chạy G1" (chat, in reply to the question whether to sign option (b) of this record, d5627f2) |
