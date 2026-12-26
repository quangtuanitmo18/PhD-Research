# Addendum to P1: lower balance floor (15 USD, hourly reads) for the rest of the FINAL stage (2026-12-25)

- **Amends:** `docs/decisions/2026-12-15-paper1-main-rental-pre-authorization.md` (P1, signed), §5.1 balance rows
  (floor action, floor, missed read) and §8 item 13; through it, the sample-size record §6C / 6D.9 floor values.
- **Scope:** the main rental pod `6vzgyrza5jycfn`, from signature until the pod is deleted. Nothing else changes.
- **Status:** SIGNED by the researcher 2026-12-25T20:40:58Z (text at signing: commit `b519ec1`, SHA-256 `d4aeb76e581f126c8d7a81a4b7ac20395e159d29e9031126cb193fefa5a944e1`). The reviewer has not read it.
- **Not touched:** measurements, estimators, splits, thresholds, run plan, caps, the 60 USD alert, the spool rule (12 h
  without a pulled unit → floor action), the KEEP delete rule, any frozen file or pinned script.

## 1. Why

The researcher does not want to keep a 33 USD reserve for the rest of FINAL (chat, 2026-12-25: "kí rồi kí lại thôi tôi ko
muốn trần 33usd nữa"). At the read of 2026-12-25T19:22Z the balance was 51.30 USD and about 22 h of pod time remain
(about 49 USD at 2.23 USD/h, pod billing read), so under the 33 USD floor the floor action would start at about 06:30
Moscow on 26/12, before the 7B block ends and before 3B starts.

## 2. What the floor protects, and what cannot be lowered

- P1 §5.1: at 0 USD running pods stop; **this pod has no network volume, so it is terminated with its data unrecoverable.**
- P1 §5.1: **15.8 USD** is needed to finish safely from the moment the floor action starts (let the run end, `stop-owned`,
  export, copy, verify).
- With reads every 3 h a read can land up to about 6.7 USD below the previous one; that gap and a margin are why the
  floor action sat at 33 USD.
- The 15.8 USD of §6C point 4 is 6.6 (3-hourly read lag) + 7.0 (finish the longest run at its 1.3× cap) + 2.2 (export, copy,
  terminate). With hourly reads the read lag is 2.2, so the need is 11.4 USD with no margin.
- The researcher's 2026-12-15 request to stop at 10 USD was not adopted (round 20 C.1 item 2): 10 USD is below that need.
  15 USD keeps a 3.6 USD margin (about 1.6 h of pod time); below about 12 USD there is none.

## 3. New rule (replaces the three §5.1 rows and §8 item 13 for this pod)

| Row | Old | New |
|---|---|---|
| balance reads | every 3 h | **every 1 h** (Runpod MCP `get-balance`, logged with `mr-mac.sh balance <usd>`) |
| floor action | first read ≤ about 33 USD | **first read ≤ 15 USD** (finish the longest run at its 1.3× cap 7.0 + export, copy, terminate 2.2 + one-hour read gap 2.2 = 11.4; margin 3.6) |
| floor | 26 USD | **11 USD** |
| missed read | gap > 3 h → 26 + 2.19 × hours | **gap > 1 h → 11 + 2.19 × hours since the last read** |

- `mr_checks.py` is pinned and is **not edited**. Its `FLOOR` verdict at 33 USD is read as advisory for this pod; the operator
  applies the table above and writes each decision in `deviations.md`.
- The floor action itself is unchanged: `mr-mac.sh stop-after-run "<reason>"`, let the run end, `stop-owned`, export, copy,
  verify. It does not delete the pod; collection resumes after a top-up.

## 4. Consequences the researcher accepts

1. Total rental cost does not change (about 356 USD expected, 345–365 range). Only the reserve kept in the account changes:
   about 15 USD instead of 33 USD at the floor. Money left in the account is not spent.
2. Minimum top-up to finish without a floor action: about **15 USD** (instead of about 30 USD), if the remaining time is as
   expected. Each extra hour of pod time costs about 2.2 USD.
3. If the Mac or the session misses reads, the missed-read formula raises the level at 2.19 USD per hour of gap; a long gap
   can still trigger the floor action. A gap that lets the balance reach 0 loses the pod and any unpulled data.
4. This is a deviation from a signed record; it is logged in `deviations.md` and reported to the reviewer.

## 5. Signature

| Role | Name | Date | Statement |
|---|---|---|---|
| Researcher | Nguyen Quang Tuan (quangtuanitmo18) | 2026-12-25T20:40:58Z | "Tôi ký phụ lục 2026-12-25-paper1-main-rental-balance-floor-addendum.md, sàn 15 USD, đọc số dư mỗi giờ." (chat) |
