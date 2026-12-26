# Pilot-2 typing session (D5): run in a real pseudo-terminal by Claude Code, not by the researcher

## Verdict

Every Mac prompt of the rental day was answered on a pseudo-terminal (pty) against the dry-run container `p1-p2-dryrun`, in practice mode (`P2_PRACTICE=1`), at HEAD `b573a90`. Every step gave the expected rc:
- a wrong sign phrase was refused (rc 3, nothing signed);
- a Sign-4 balance one cent below the rule was refused with "no C9" (rc 3);
- an answer typed before its prompt appeared reached the prompt (D-14 holds).

Nothing was written with the researcher's name: `grep -rl "Nguyen Quang Tuan"` over `/workspace/campaigns-a4b` finds 0 files. The two statements were not sent to the container.

**Deviation from the ruling.** A4 and B4 ask for this session to be typed by the researcher. On 2026-12-03 the researcher asked Claude Code to run it for him. So the answers were typed by an `expect` script (`typing-tty.exp`), not by a person.

What this adds over the earlier piped check (`../pilot2-rev3-additions-2026-12-03/`, `a4-practice-mechanism-piped.txt`): every prompt was read from a terminal (pty), not from a pipe, and one answer was typed ahead of its prompt.

What it does not replace is a human reading the prompts and typing the phrases. Whether this is enough is the reviewer's decision.

## Setup

- Container `p1-p2-dryrun` (image config `303d9905ce9f`), guard present, campaign root `P2_DRYRUN_ROOT=/workspace/campaigns-a4b`.
- `P2_BALANCE` and `P2_SUPERVISOR_CONFIRM` unset, so every balance and the supervisor confirmation were read from the terminal.
- Mac driver `docs/plans/2026-12-03-paper1-pilot2-rental-day-scripts/p2-mac.sh` at `b573a90`; the pod-side scripts are the bundle of `161ab43` (copied by `c2` in B1, `../pilot2-rev3-tail-2026-12-03/`).
- Answers:
  - balances `80`, `41.60` and `50`;
  - `supervisor e-mail sent`;
  - each sign phrase exactly as the script printed it (the wrong-phrase check drops its last character);
  - the two statements as text marked "Practice text typed by Claude Code … not the researcher's statement".

## Steps (file `typing-tty.stdout.gz`)

| # | Step | Typed | rc | Verdict line |
|---|---|---|---|---|
| 1 | `c0 2.19` | 80; `supervisor e-mail sent` | 0 | `OK c0` (C0 needs ≥ 70.08) |
| 2 | `c1 2.19 <now> practice` | — | 0 | `OK c1`, qualify USD 12.1 |
| 3 | `practice-restore pre-c6-sign` | — | 0 | restored |
| 4a | `c6-sign`, **wrong phrase** | 80; phrase without its last character | **3** | `STOP: typed text differs; nothing signed` |
| 4b | `practice-restore pre-c6-sign` | — | 0 | restored |
| 4c | `c6-sign` | 80; `SIGN qualify 19800 s 12.1 USD rate 2.19` | 0 | `typed confirmation: matched`; qualify authorization signed (test signer) |
| 5 | `practice-restore pre-c7-sign` | — | 0 | restored |
| 6 | `c7-sign` | 80; `SIGN estimate 21600 s 14 USD rate 2.19` | 0 | estimate authorization signed (test signer) |
| 7 | `practice-restore pre-c8` | — | 0 | restored |
| 8 | `c8-prepare` | — | 0 | 1.3 × plan, spend and ETA OK |
| 9 | `c8-sign-cost` | 80; `APPROVE collect 56000 s 35 USD rate 2.19` | 0 | cost approval written |
| 10 | `c8-sign` | two practice statements; 80; `SIGN main 56000 s 35 USD rate 2.19` | 0 | `PRACTICE: both statements typed (95 and 73 characters); not sent`; approvals and main authorization signed (test signer, test statements) |
| 11a | `sign4`, **balance 41.60** | 41.60 | **3** | `STOP: … needs >= 19 x 2.19 = 41.61 USD; typed 41.60: no C9: run c10 …, c12, c13` |
| 11b | `sign4` | 50; `GO collect 56000 s 35 USD rate 2.19` | 0 | `OK sign4` |
| 12a | `spend` | 80 | 0 | `OK spend`, `OK balance` |
| 12b | `status`, **answer typed before the prompt** | 80 (sent at spawn) | 0 | `OK balance: 80 USD above the 10 USD stop` |

`balance-reads.log` lists the ten balance reads, each with its time, step and rule.

## Attempt 1 (void, defect in the expect script)

- Attempt 1 stopped at step 4a: the expect pattern for the `> ` prompt never matched, so no phrase was sent.
- This was a defect in `typing-tty.exp`, not in the scripts. It was fixed in the script kept here, and the run was killed by PID.
- Nothing was signed in attempt 1. Its logs are kept as `attempt1-*.gz`.

## Clean-up

- The four throw-away copies that `practice-restore` moved aside during this run were deleted.
- `/workspace/practice/aside-campaigns-a4b-20261203T180210Z` is the B1 campaign, moved aside by the first restore. It is kept until the reviewer has read B1.

## Not verified

- A human reading the prompts and typing the phrases (the purpose of D5 as ruled).
- Pasting from a clipboard, stray spaces, and the researcher's own statements.
- Anything on a real pod or the real RunPod balance page.
