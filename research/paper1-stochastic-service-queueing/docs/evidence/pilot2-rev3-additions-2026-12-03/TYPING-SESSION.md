# Typing session for the researcher (reviewer ruling 2026-12-03, A4)

**Purpose.** You type once, in your own terminal, every prompt the rental-day scripts will ask on the real pod:
- the balances;
- "supervisor e-mail sent";
- the four sign phrases;
- the two Sign-3b statements;
- the Sign-4 go.

**Where it runs.** Against the local dry-run container `p1-p2-dryrun`, on a throw-away copy of a scratch campaign. Claude Code prepared it and did not type it.

**Nothing is signed with your name.**
- In practice mode (`P2_PRACTICE=1`) the container still writes the test signer `T3 chain test (not a researcher signature)` into every signed file.
- Your two statements are checked for being non-empty and are **not sent** to the container.
- The balances you type here are practice values. Nothing is read from RunPod.

**About 10 minutes. Nothing here costs money. The container must be running** (`docker ps` shows `p1-p2-dryrun`).

## 1. Open a terminal and set the session (copy the whole block)

```bash
cd /Users/quangtuan/Workspace/University/PhD/.worktrees/paper1-v4-run-limits/research/paper1-stochastic-service-queueing
export P2_HOST=127.0.0.1 P2_PORT=2399 P2_KNOWN_HOSTS=$HOME/paper1-builds/p2-dryrun-2026-12-03/known_hosts
export P2_DIR=$HOME/paper1-builds/p2-dryrun-2026-12-03/practice P2_DRYRUN_ROOT=/workspace/campaigns-a4b P2_PRACTICE=1
export P2_RESULTS=nvidia-campaign-v4-pilot-p2-practice
unset P2_BALANCE P2_SUPERVISOR_CONFIRM
M=docs/plans/2026-12-03-paper1-pilot2-rental-day-scripts/p2-mac.sh
mkdir -p "$P2_DIR"
```

## 2. Run these commands one at a time and answer the prompts

| # | Command | What you are asked | What to type |
|---|---|---|---|
| 1 | `bash $M c0 2.19` | `RunPod balance now…>`; then `Supervisor e-mail: type exactly "supervisor e-mail sent"…>` | A practice balance, for example `80`; then `supervisor e-mail sent` |
| 2 | `bash $M c1 2.19 "$(date -u +%Y-%m-%dT%H:%M:%SZ)" practice` | nothing (records the practice C1 time) | — |
| 3 | `bash $M practice-restore pre-c6-sign` | nothing (restores the throw-away campaign to "qualify request ready") | — |
| 4 | `bash $M c6-sign` | balance; then the phrase `SIGN qualify 19800 s 12.1 USD rate 2.19` | A practice balance; then the phrase exactly as printed |
| 5 | `bash $M practice-restore pre-c7-sign` | nothing | — |
| 6 | `bash $M c7-sign` | balance; then `SIGN estimate 21600 s 14 USD rate 2.19` | as above |
| 7 | `bash $M practice-restore pre-c8` | nothing | — |
| 8 | `bash $M c8-prepare` | nothing (1.3 × plan, spend and ETA checks) | — |
| 9 | `bash $M c8-sign-cost` | balance; then `APPROVE collect 56000 s 35 USD rate 2.19` | as above |
| 10 | `bash $M c8-sign` | `researcher approval>` and `supervisor statement>`; then balance; then `SIGN main 56000 s 35 USD rate 2.19` | Two sentences in your own words; the supervisor one must be true as typed (the script suggests no wording). Then a balance and the phrase |
| 11 | `bash $M sign4` | balance (rule: at least 19 × 2.19 = 41.61 USD); then `GO collect 56000 s 35 USD rate 2.19` | A practice balance of at least 41.61; then the phrase |
| 12 | `bash $M spend` and `bash $M status` | balance | A practice balance |

Optional checks you may try:
- a wrong phrase is refused, and nothing is signed;
- a balance of 10 or less gives the whole-rental STOP;
- in step 11, a balance below 41.61 gives "no C9".

After a refusal, rerun from the `practice-restore` line of that step.

Notes:
- Each `practice-restore` moves the previous throw-away copy aside, about 0.3 GB each time. Claude Code deletes these copies after the session.
- Stop and tell Claude Code, rather than working around it, if either of these happens:
  - a step refuses with `clock session changed across restart`. That would mean the container was restarted after the saved states were made.
  - `practice-restore` says a state is missing.
- The container was checked with piped input before this session: wrong phrases are refused, exact phrases are accepted, the test signer is written and the statements are not stored (`a4-practice-mechanism-piped.txt`). That was not your session.

## 3. What to paste back to Claude Code

- The full terminal output of steps 1–12. It contains no token, no key and no prompt text.
- `cat $HOME/paper1-builds/p2-dryrun-2026-12-03/practice/balance-reads.log`, which lists the balances you typed, with time and rule.
- One line: any prompt that was unclear, any phrase that was hard to type exactly, and whether the statements prompt was clear.

**Do not paste your two statements if you would rather keep them private.** They were not stored anywhere by the scripts in practice mode.
