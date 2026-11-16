# Paper 1 — DR-4 R4.6 note, addendum: allocation when τ̂ is unstable

- **Date:** 2026-11-15
- **Status:** SIGNED by the researcher on 2026-11-15 (§6). Implemented in the commit that follows
  the one adding this file.
- **Amends:** `docs/decisions/2026-11-15-paper1-dr4-r46-batch-length-note.md`
  (SHA-256 `b98fdca5…0d64`), rule 4 of its §3, for the case named in rule 2 below; and
  `docs/decisions/2026-11-14-paper1-dr4-campaign-v4.md` R4.9 option (a), replaced by rule 6 below
  for every case in which the total exceeds the cap. Neither signed file is edited.
- **Category:** B (it changes how n is chosen for E3). Written before any pilot v4 run; no v4
  data exist.

## 1. Why

Two gaps of the signed note, found while implementing it (commit `43f8b97`), both by reading
the rule and on synthetic series, not on pilot data:

1. Load 0.85 takes its τ̂ from the pilot run at 0.92 (DR-4 R4.7). When that run is
   `TAU_UNSTABLE`, the R4.8 value at 0.85 can reach 20 000 per run, and the remainder left for
   0.92 falls far below its floor (666 per run in the synthetic case of the tool's test).
2. Loads 0.20–0.60 take their τ̂ from the pilot run at 0.75. When that run is `TAU_UNSTABLE`,
   the four loads 0.20–0.75 can reach 20 000 per run each (480 000 completions), above the
   220 000 cap before 0.85 and 0.92 are counted; the tool then stopped without numbers.

A first proposal held 0.85 at its floor (2 000). The researcher rejected it: H2 (DR-1 §3) uses
p99 at 0.85 **and** 0.92 and is rejected when the interval of Δ contains 0, so too few
completions at 0.85 would bias H2 toward rejection through lack of precision. Holding 0.92 near
its floor instead makes H1 (p99 at 0.92) more likely `INCONCLUSIVE`, which leaves H1 undecided
and does not produce a wrong conclusion.

## 2. Rule (signed; the researcher's words)

1. Loads 0.20-0.60 whose tau source (pilot 0.75) is TAU_UNSTABLE: held at their floor (2 000),
   flag HELD_AT_FLOOR_TAU_UNSTABLE; 0.75 itself when flagged: held at its floor (10 000).
   Projections reported, not used.
2. If the pilot 0.92 is TAU_UNSTABLE: 0.85 and 0.92 split the remainder equally, n = floor(R/2)
   per run with R = (220 000 - sum of other loads)/6, subject to floors (0.92 >= 10 000,
   0.85 >= 2 000); R4.8b not applied at these two loads. This supersedes rule 4 of the signed
   note for that case.
3. If R cannot cover the floors of 0.85 and 0.92: lower 0.20-0.60 to their floors first, then
   0.75. Floors total 168 000 <= 220 000, so the tool always returns numbers; it never stops
   without an n.
4. Everything else in R4.6-R4.9 unchanged.

(There is no rule 5.)

6. Whenever the R4.8 total exceeds 220 000: (i) lower 0.20-0.60 to their floors; (ii) if still
   exceeded, lower 0.75 to its floor; (iii) 0.85 and 0.92 keep their R4.8 n if they fit,
   otherwise split the per-run remainder R equally subject to floors (0.92 >= 10 000,
   0.85 >= 2 000; if floor(R/2) < 10 000, 0.92 takes 10 000 and 0.85 takes R - 10 000), and R4.8b
   is not applied at these loads. Floors total 168 000 <= 220 000, so the tool always returns n
   and 0.92 is never below its tail floor; remove both ValueError paths and the
   TOP_LOAD_BELOW_TAIL_FLOOR outcome. Reason: H1 (p99 at 0.92) and H2 (p99 at 0.85 and 0.92) are
   the only hypotheses that use p99; under the cap, completions go to those loads first.

7. Ở 0,85 và 0,92, khi quy tắc R4.8b chọn được một cặp (số seed, n) thì cặp đó thay cho n của
   R4.8. Tổng dưới trần tính bằng số seed thật của từng mức. Nếu tổng vượt 220 000 thì áp quy
   tắc 6; khi quy tắc 6 phải chia phần còn lại thì cả hai mức quay về 6 seed.
   Clarification signed with it: the fit test in rule 6(iii) counts the actual seed counts.

   In English (implementer's translation of rule 7, for readers of the code): at 0.85 and 0.92,
   when the R4.8b rule selects a pair (number of seeds, n), that pair replaces the n of R4.8.
   The total under the cap is computed with the actual number of seeds at each load. If the
   total exceeds 220 000, rule 6 applies; when rule 6 has to split the remainder, both loads
   return to 6 seeds.

Rule 6 replaces DR-4 R4.9 option (a) in every case, flagged or not. Why (researcher, 2026-11-15):
under option (a) the lower loads keep their n and 0.92 takes what is left, with nothing keeping
that above 10 000. An ordinary unflagged example: 0.20/0.40/0.60 = 5 000, 0.75 = 10 000,
0.85 = 10 000 gives 0.92 = 1 666; with 0.85 = 20 000 it gives 666. p99 at 0.92 then carries
`INSUFFICIENT_COMPLETIONS`, H1 is undecided by construction and the 0.92 half of H2 is lost,
because completions went to loads where p99 decides no hypothesis.

## 3. How the tool reads the rule (implementer's interpretation; the first three items were
accepted by the researcher on 2026-11-15 and are signed with the addendum)

- "Sum of other loads" is the total completions of the loads 0.20–0.75 over the six FINAL
  seeds, so R is the per-run amount available to 0.85 and 0.92 together; R is rounded down to
  an integer.
- "Subject to floors": if ⌊R/2⌋ is below 10 000, 0.92 gets 10 000 and 0.85 gets R − 10 000.
  Rule 3 applies only when R < 12 000 (the two floors together).
- Rule 3 lowers the three loads 0.20–0.60 together, then 0.75, and stops as soon as R ≥ 12 000.
- With every other load at its floor, R = (220 000 − 6 · 16 000) / 6 = 20 666 and each of 0.85
  and 0.92 gets 10 333 per run.
- Rule 7: the R4.8b pair is the one the tool reports as `r4_8b_rule_choice` (smallest total
  seeds × n whose projected per-seed t half-width is at most 10 %, n at or above the floor,
  ties to fewer seeds); when the rule selects no pair, R4.8 with six seeds stands. A flagged
  pilot 0.92 (rule 2) always splits, so rule 7 does not apply there. Reason given by the
  researcher: under the cap, completions go first to the loads of the hypotheses, so eight
  seeds at 0.85 / 0.92 are kept in preference to the loads 0.20–0.75.
- Rule 6 (not yet reviewed by the researcher): steps (i) and (ii) are applied in full, not
  partially — after (i) every one of 0.20–0.60 is at 2 000 even if a smaller reduction would
  fit; the total is re-checked after each step and the procedure stops as soon as it fits.
  Rules 1–3 are applied first when a pilot run is flagged; rule 6 then applies to what is left
  over the cap. When the pilot 0.92 is flagged, rule 2 splits the remainder whether or not the
  total exceeds the cap.

## 4. Cases

| Situation | 0.20–0.60 | 0.75 | 0.85 | 0.92 |
|---|---|---|---|---|
| pilot 0.92 flagged | R4.8 (floors if R < 12 000) | R4.8 (floor if still R < 12 000) | ⌊R/2⌋, or R − 10 000 | ⌊R/2⌋, at least 10 000 |
| pilot 0.75 flagged | 2 000 | 10 000 | R4.8, then rule 6 | R4.8, then rule 6 |
| both flagged | 2 000 | 10 000 | 10 333 | 10 333 |
| no flag, total within the cap | R4.8 | R4.8 | R4.8 (R4.8b applies) | R4.8 (R4.8b applies) |
| no flag, total over the cap | 2 000 | R4.8, or 10 000 | R4.8 if it fits, else split | R4.8 if it fits, else split |

Under rule 7, "R4.8" at 0.85 and 0.92 reads "the R4.8b pair when the rule selects one", the
total counts the actual seeds, and a split means six seeds at both loads.

Worked example of rule 7: 5 000 / 5 000 / 5 000 / 10 000 with six seeds, and the pairs
(8 seeds, 5 000) at 0.85 and (8 seeds, 10 000) at 0.92: 6 · 25 000 + 8 · 15 000 = 270 000.
Step (i) of rule 6 lowers 0.20–0.60 to 2 000: 6 · 16 000 + 8 · 15 000 = 216 000, which fits, so
both loads keep eight seeds.

Worked examples of rule 6 (R4.8 values → result):

- 5 000 / 5 000 / 5 000 / 10 000 / 10 000 / 10 000 (270 000) → 2 000 / 2 000 / 2 000 / 10 000 /
  10 000 / 10 000 (216 000): step (i) is enough.
- 5 000 / 5 000 / 5 000 / 10 000 / 20 000 / 10 000 (330 000) → 2 000 / 2 000 / 2 000 / 10 000 /
  10 333 / 10 333: after (i) the total is still 276 000, 0.75 is at its floor, R = 20 666.

## 5. Cost of rule 6

Table 3 (RQ2) reports p99 verdicts at all six loads. Under the cap, p99 at 0.20–0.75 is the
first to lose completions and is more likely `INCONCLUSIVE` there. No hypothesis uses p99 at
those loads (H1: E[T] at ρ ≤ 0.75 and p99 at 0.92; H2: p99 at 0.85 and 0.92).

## 6. Sign-off

| Role | Name | Date | Signature / words used |
|---|---|---|---|
| Researcher — §2 rules 1–4 | Thanh (quangtuanitmo18) | 2026-11-15 | "Không ký phụ lục như đề xuất. Ký phụ lục R4.6 (2026-11-15) với nội dung sau: …" followed by rules 1–4 of §2 and the reason in §1 (chat) |
| Researcher — §3 first three items; §2 rule 6 | Thanh (quangtuanitmo18) | 2026-11-15 | "Hai diễn giải ở mục 3 của phụ lục … — chấp nhận, ký cùng phụ lục." and "Ký thêm mục 6 của phụ lục R4.6 (2026-11-15), thay R4.9(a) cho mọi trường hợp vượt trần, có cờ hay không: …" followed by rule 6 (chat) |
| Researcher — §2 rule 7 and its clarification | Thanh (quangtuanitmo18) | 2026-11-15 | "Ký mục 7 của phụ lục R4.6 (2026-11-15), câu chữ của bạn: …" followed by rule 7, and "Clarification: the fit test in rule 6(iii) counts the actual seed counts." (chat) |

- Rule 7 was signed in a third message of the same day (text prepared in the review session);
  its wording was proposed by the implementer. This file was first committed (`d19164a`) without
  rule 7; rules 1–4 and 6 are unchanged.
- Signed in chat on 2026-11-15 in two messages, before any pilot v4 or campaign v4 run. Both
  signing messages were sent by the researcher as text prepared in the review session (Claude
  Science). The file was first committed after the second message; no earlier version of it was
  committed. An earlier
  answer of the same day ("Giữ 0,85 ở sàn") is withdrawn by this signature.
