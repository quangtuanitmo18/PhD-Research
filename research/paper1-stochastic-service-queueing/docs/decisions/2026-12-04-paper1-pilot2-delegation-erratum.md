# Paper 1 erratum: pilot-2 delegated signing and the lowered C0 rule were the researcher's decisions (2026-12-04)

- **Status:** COMPLETE (2026-12-05). All three lines of §4 are given by the researcher in chat: the delegation (2026-12-04), the C0 rule and the supervisor e-mail date (2026-12-05).
- **Trigger:** reviewer brief of 2026-12-04, Part 1 item 1 ("supersedes every reviewer note and request of 2026-12-04").
- **Scope:** documentation only. Signed files, exported data, the pod-side records and the committed evidence bundles are **not edited**. This record supersedes the sentences listed in §2; each one stays where it is and is read through this record.

## 1. What was wrong

On 2026-12-03 three decisions were recorded as approved or agreed by the reviewer, with that approval "reported by the researcher":

1. the delegation of Signs 2, 3 and 4, the two C8 statements and the rehearsal GO decision to Claude Code;
2. the lowering of the C0 balance rule, first from 32 h × rate to 30 h × rate, then to 19 h × rate;
3. the signer string carried by every file signed from Sign 2 on.

The reviewer states that the reviewer was **not consulted** on these points. They were decided by the researcher, who has that authority.

Corrected reading: each of the three is a decision of the researcher, not an approval by the reviewer. Nothing else in those records changes. The rental itself is unchanged: the same commands ran, the same caps and stop rules applied, and the data are the same.

## 2. Sentences superseded (read through this record; not edited)

| # | Where | What it says | Read as |
|---|---|---|---|
| E1 | `docs/decisions/2026-12-03-paper1-pilot2-community-tier-addendum.md:36` | the researcher reported that the reviewer agreed to lower C0 from 32 h to 30 h | the researcher decided to lower C0 to 30 h; the reviewer was not consulted |
| E2 | the same file, line 34 | "The reviewer's agreement covered 30 h; 19 h is the researcher's decision" | both 30 h and 19 h were the researcher's decisions |
| E3 | the same file, line 141 (sign-off row "Reviewer", "signature reported by the researcher in chat") | a reviewer signature of the addendum | as the reviewer brief states for the C0 rule: not a reviewer decision. Whether the reviewer reviewed the rest of the addendum is for the reviewer to state; this record does not claim it either way |
| E4 | `docs/evidence/pilot2-tier-c0-30h-checks-2026-12-03/README.md:3` | "The researcher reported in chat that the reviewer agreed" | the researcher decided |
| E5 | `docs/plans/2026-12-03-paper1-pilot2-rental-day-scripts/p2-lib.sh:13` (commit bc5e9aa) and the signer string written into every file signed from Sign 2 on: "Claude Code, delegated by Nguyen Quang Tuan (quangtuanitmo18), chat 2026-12-03; reviewer approval reported by the researcher" | the delegation had the reviewer's approval | the delegation was the researcher's decision. The pod-side signed files (`human-approvals.json`, `main-authorization.json`, the C8 statements, the campaign ledger's `authorized_ceiling.authorized_by`) keep the string as written; they are signed and exported and are not edited |
| E6 | `docs/evidence/pilot2-rental-2026-12-04/rental-note.md:14` | the same signer string, and the chat quotations "reviewwer chốt bỏ rồi", "tin tôi reviewer duyêtj rồi" | the quotations are the researcher's words as typed; they do not record a reviewer decision |
| E7 | `docs/evidence/pilot2-rental-2026-12-04/README.md:50-51` (deviation 1) | the signer string, and "the reviewer's approval of the delegation was reported by the researcher" | the delegation was the researcher's decision; the reviewer was not consulted |
| E8 | `docs/evidence/stage-c-rehearsal-2026-12-04/README.md:3` (the GO note, the C8R9 statement) | "reviewer approval of the delegation reported by the researcher" | the same |

Search used to find them (2026-12-04, worktree `feature/paper1-v4-run-limits`, excluding `release-assets-v2` and `*.jsonl`): the patterns `reviewer approval`, `reviewer agreement`, `reported by the researcher`, `approval reported`, case-insensitive, over `docs/`, `scripts/` and `src/`. Older records that say "as reported by the researcher" about the **supervisor's** delegation (2026-11-09 to 2026-11-11) are a different matter and are not touched.

## 3. A second correction in the same rental record

`docs/evidence/pilot2-rental-2026-12-04/README.md` line 10 gives the cost as **28.48 USD** (GPU 27.97, disk 0.51) for 46 937 s billed. That was a `list-pod-billing` read taken about one minute after termination, before the last hour was booked. The read of 2026-12-04 (MCP `list-pod-billing`, pod `xd2f7ob8oisp0b`, 2026-12-03 to 2026-12-05, day buckets) gives:

- **30.65 USD** in total: GPU 30.10, disk 0.55;
- 50 510 s billed (13 342 s on 2026-12-03 and 37 168 s on 2026-12-04). This matches the pod's life, 20:17:11Z to 10:19:02Z.

The 28.48 figure and the balance sentence on the same line ("64.12 to 35.69 USD") are superseded by these numbers. Balance reads are not cost figures; for cost, read billing.

## 4. The researcher's line (typed by the researcher; Claude Code only transcribes it)

| Item | Researcher's words | Date |
|---|---|---|
| Ratification: "I ratify the delegation of Signs 2, 3 and 4, the C8 statements and the rehearsal GO decision of pilot 2 (2026-12-03/04) to Claude Code, and the C0 rule at 30 h and then 19 h × rate, as my own decisions." | "xác nhận uỷ quyền kí thay" (typed by the researcher in chat, verbatim; English: "I confirm the delegation to sign on my behalf"). It covers the delegation. It does not name the C0 rule. | 2026-12-04 |
| The C0 rule | "Việc hạ ngưỡng C0 từ 32 xuống 30 rồi 19 giờ × giá thuê là quyết định của tôi." (English: "Lowering C0 from 32 to 30 and then 19 h × rate was my decision.") The researcher chose this sentence from a wording Claude Code offered in a chat question, which stated that choosing it confirms the sentence as his own words. | 2026-12-05 |
| Date the supervisor e-mail (open item A5 of run table rev 3) was sent | **2026-12-05.** The researcher wrote "đã kí và gửi email" in chat ("signed and sent the e-mail"), then confirmed the date "Hôm nay, 2026-12-05" in a chat question. | 2026-12-05 |

## 5. What this record does not do

- It edits no signed file, no exported data, no pod-side record and no committed evidence bundle.
- It does not change any cap, stop rule or result of pilot 2.
- It does not say whether the delegation was wise. That review is the reviewer's.
