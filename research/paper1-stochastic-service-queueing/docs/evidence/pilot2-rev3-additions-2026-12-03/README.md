# Pilot-2 script set: additions A1–A5 of the reviewer's second ruling of 2026-12-03, and the A4 final-text reruns

**Verdict.**
- A1, A2, A3 and A5 are in the script set, and each was exercised in the image-2k container `p1-p2-dryrun`. Every negative check was refused as required.
- A4:
  - c4, c5 (with a forced first failure, then `c5-retry`), and c8 prepare, sign-cost, sign and freeze were rerun on the final text.
  - The researcher's typing session is **prepared and not run**. Instructions: `TYPING-SESSION.md`.
- The work found six more defects in my scripts, D-9 to D-14, all fixed and committed. None is in `src` or in a signed record. D-14 matters for the day: answers typed ahead of a prompt could be swallowed by SSH.
- One observation (O-1): after the Docker restart caused by a full Mac disk, production refused the old campaign (`clock session changed across restart … failing closed`). That is correct fail-closed behaviour, the same as a pod reboot. The A4 chain was rebuilt in a new root.
- Engineering evidence only (guardrail 8): amd64 under emulation, the T3 fake vLLM, faked preflight hardware.

Script commits:
- `9edb36b` A1–A5;
- `3777b70` D-9 to D-13 and the sheet;
- `9bde70e` D-14 and the typing-session instructions.

The final bundle was built from `9bde70e` and copied by `c2` (SHA OK ×3, `mac-steps/bundle-c2-final.txt.gz`). All earlier reruns ran from `3777b70` or `9edb36b`; since then the pod-side scripts are unchanged (D-14 is in the Mac driver only).

Sheet: `docs/plans/2026-12-03-paper1-pilot2-rental-day-sheet-plan.md`, updated as follows:
- step table rows: C0, C6, Sign 4 and A1, C9;
- §3 the balance rules;
- §5 item 6 the KV line;
- §6 substitutions;
- §6b the typing session.

## Setup

- **Container and image.** Same container as the first dry-run (`p1-p2-dryrun`, image config `303d9905ce9f`). It was restarted with `docker start` after Docker Desktop crashed (Mac disk full, 2026-12-03 shortly after 14:05Z; see O-1). It is still running at hand-back, for the typing session.
- **Campaign roots** (dry-run switch `P2_DRYRUN_ROOT`):
  - `/workspace/campaigns-a4` before the crash; dead after it, deleted;
  - `/workspace/campaigns-a4b`, rebuilt from c5 after the restart.
  - The first dry-run's root `/workspace/campaigns` was not touched.
- **C1.** Re-recorded at the start of each chain (`mac/c1.env`, rate 2.19), so that the 1.3 × check measures this chain.
- **Logs.** The first dry-run's pod logs were moved to `/workspace/p2-logs-run1`. This bundle's `pod-logs/` has three parts:
  - the logs after the restart;
  - `pre-crash-a4/`: c4, c5 with the forced failure and the retry, and c6, run before the crash;
  - `void-c7-enospc/` and `void-c7-clock/`: the voided estimates.
  - Logs are gzipped (verbatim, no `git diff --check` noise).
- **Disk.** New disk use stayed under 1.5 GB. Throw-away copies were deleted after use: the snapshot tars on both sides, the kvtest roots, the moved-aside practice roots, and the first run's exports and backup.

## Per item (rc as expected unless noted; files under `mac-steps/` and `pod-logs/`, gzipped)

| Item | Check | rc | Result | File |
|---|---|---|---|---|
| **A1** snapshot | `c8s-snapshot` before `sign4` | 3 | refused: "Sign 4 first" | `a1-a2-sign4-gates.txt` |
| A1 | a process named `paper1ctl-…` running (synthetic `sleep` with that name, killed by PID afterwards) | 3 | refused; the process is listed | `a1-snapshot-neg-process.txt` |
| A1 | `c8s-snapshot` after freeze and Sign 4 (campaigns-a4b) | 0 | No paper1 process. Tar of 280 files, 371 MB, under `/workspace/snapshots/`. Copied to `~/paper1-results/…-rev3-…/pre-collect-snapshot-<UTC>/` with `SAFETY_COPY_NOT_EXPORT`. SHA-256 `a9e49699…` equal on the pod and the Mac. Tar size and Mac free space printed | `a1-snapshot.txt`, `c8s-snapshot.log` |
| A1 | read-only: `tar -d` of the snapshot against the campaign directory | 0 | `identical` | `a1-snapshot-readonly-and-c9check.txt` |
| A1 | `c9-run` before `sign4`; after `sign4` but before the snapshot | 3, 3 | both refused | `a1-a2-sign4-gates.txt` |
| A1 | `c9-check` after both | 0 | pre-C9 OK. `c9-run` was not started: C9 was exercised in the first dry-run | `a1-snapshot-readonly-and-c9check.txt` |
| **A2** C0 | balance 80 at 2.19 | 0 | ≥ max(70, 70.08) | `a2-a5-c0-checks.txt` |
| A2 | balance 70.07 at 2.19; 90 at 3.00 (needs 96); 9; nothing typed | 3 ×4 | no rental; 9 → whole-rental stop; nothing typed → "not a number" | same |
| A2 Sign 4 | balance 41.60 (needs 19 × 2.19 = 41.61); 9; nothing typed | 3 ×3 | "no C9: run c10, c12, c13"; 9 → whole-rental stop | `a1-a2-sign4-gates.txt` |
| A2 Sign 4 | balance 41.61 | 0 | go recorded | same |
| A2 any read | `spend` with 9; `status` with 10 (after D-9); `spend` and `status` with 50 | 3, 3, 0, 0 | ≤ 10 USD → whole-rental stop with the 60 USD actions | `a2-spend-status-checks.txt`, `a2-status-after-d9.txt` |
| A2 sign steps | every sign step asked the balance (rule `any`) before signing | 0 | logged in `mac/balance-reads.log` | `c6-a4b.txt`, `c7-a4b.txt`, `c7check-c8-a4b.txt` |
| **A3** parser | the real rental-1 line (`GPU KV cache size: 1,046,448 tokens`, one line copied into `a3-kv-fixture/`); the same line edited to 103,999; an empty file; a file without the line | 0, 3, 3, 3 | OK; STOP below 104 000; no-line STOP | `a3-kv-fixture/parser-mac.txt` |
| A3 watcher | in the container on the three fixtures (window 70 s, dry-run switch), final text | 0, 3, 3 | pass: `OK`. Stop: `STOP` plus "stop qualify now". No line: `WAITING`, then `STOP-AND-READ`; rc file 3 | `a3-watcher-fixtures-3777b70.txt` |
| A3 watcher | the full 1 800 s window, started by `c6-run` on campaigns-a4b (the fake server writes no KV line) | 3 | `STOP-AND-READ` at 16:03:30Z. `p2-mac.sh kv` rc 3; `status` prints the line and `c6-kv.rc 3` | `a3-watcher-final-full-window-a4b.txt`, `a3-kv-step-a4b.txt`, `a3-status-shows-kv.txt` |
| **A4** c4 | rerun at `9edb36b`: assets dir and t3-venv deleted first | 0 | hf `--dry-run` reported "Will download 0 files" for both, printed (D-3); prepare-assets 81 s verified; release_ready | `pre-crash-a4/c4-prepare.log` |
| A4 c5 | forced first failure: a one-shot dry-run switch file makes preflight run once without `T3_LOCAL_FAKE_HARDWARE` | 3 | `preflight_ok` false: `INSUFFICIENT_FREE_DISK`, `INSUFFICIENT_HOST_CPU_OR_RAM`. The Mac step returned rc 0 here: **D-10** | `c5-forced-fail.txt`, `pre-crash-a4/c5-preflight.log` |
| A4 c5-retry | | 0 | preflight rc 0 on retry | `c5-retry.txt` |
| A4 c5 | at `3777b70` on campaigns-a4b (D-4 timeout keys printed) | 0 | init and preflight OK | `c5-a4b.txt`, `c5-preflight.log` |
| A4 c6, c7 | qualify 15:33–15:47Z `QUALIFIED`. Estimate 15:48–17:16Z: `RESOLVED` for both models (λ̂ 3.00 / 2.94 rps, replicate difference 0.2 % / 0.8 %). ETA within the limits | 0 | | `c6-a4b.txt`, `c7-a4b.txt`, `c7check-c8-a4b.txt` |
| A4 c8 | prepare, sign-cost, sign, freeze at `3777b70` (D-7: `candidate-main` fields printed, contract 26 runs / 17 300 completions) | 0 ×4 | 1.3 × check OK; freeze rc 0, feasibility share 0.24 | `c7check-c8-a4b.txt`, `c8-main-*.log` |
| A4 typing session | prepared: practice mode `P2_PRACTICE=1`; states `pre-c6-sign`, `pre-c7-sign`, `pre-c8` saved in `/workspace/practice/` | — | **Not run** (the researcher's step) | `TYPING-SESSION.md` |
| A4 practice mechanism | piped input, not the researcher's session. Wrong phrase refused (rc 3). Exact phrases accepted for c6, c7, c8 sign-cost, c8 sign and sign4. Statements not sent. Test signer written. Found **D-14** first | 0 | `grep` in the container finds no "Nguyen Quang Tuan" and no practice statement in the campaigns, the practice tars or the pod logs | `a4-practice-mechanism-piped.txt`, `a4-no-real-signer-check.txt` |
| **A5** | `c0` with nothing typed, or a different text, for "supervisor e-mail sent" | 3, 3 | no rental | `a2-a5-c0-checks.txt` |
| A5 | grep for "supervisor" in the scripts | — | The only sentence is the dry-run test statement, inside `if [ "$P2_DRYRUN" = 1 ]` in `c8-main.sh`. No suggested wording and no default for Sign 3b | `a5-grep.txt` |

## Findings (my scripts; all fixed and committed)

- **D-9** (`3777b70`) `status` printed the balance STOP but returned rc 0. Now rc 3 with a closing STOP line; rerun.
- **D-10** (`3777b70`) `wait` (and `c5`, `c5-retry`, `c8r3`) printed the stage rc but returned 0. Now they return it. Checked with a synthetic rc file (`d10-wait-rc-check.txt`), and c5 on campaigns-a4b returned 0 as expected.
- **D-11** (`3777b70`) the retry verdict repeated "init rc 0". Cosmetic; verdict text only.
- **D-12** (`3777b70`) the WAITING line nested `STOP: KV:`. Cosmetic.
- **D-13** (`3777b70`) the KV watcher exited 0 on STOP and on STOP-AND-READ. Now it exits 3 (the fixtures above).
- **D-14** (`9bde70e`) the Mac driver's SSH calls read the Mac's stdin. Answers piped or typed ahead were swallowed, so the exact phrase was refused.
  - Fix: `ssh -n` everywhere, and `ssh_pod_in` only for the `cat >` copies.
  - Reruns: the piped mechanism test, and `c2`, which uses `ssh_pod_in`.
- **O-1** (not a defect) after the Docker restart, estimate on the old campaign refused at its start with a fail-closed clock-session error. On a pod, a reboot means C11. The chain was rebuilt in `campaigns-a4b`.

## Dry-run substitutions added by this round

| Switch | Use | On a pod |
|---|---|---|
| `P2_DRYRUN_ROOT` / `P2_DRYRUN_CAMPAIGN_ROOT` | another campaign root | refused by `p2_session` |
| `P2_PRACTICE=1` | typing session: real prompts, exact phrases checked, test signer written, statements not sent | refused by `p2_session`; the Mac refuses it unless the dry-run guard answers |
| `/workspace/P2_DRYRUN_FORCE_PREFLIGHT_FAIL` (one shot) | forced preflight failure for `c5-retry` | read only under the guard |
| `P2_DRYRUN_KV_WINDOW_S` | short KV window for the fixture checks | read only under the guard |
| typed balance | `P2_BALANCE=` on the command line in the scripted runs; piped in the mechanism test | the researcher types it |

## Not verified

- **The researcher's typing session** (A4): prepared, not run.
- **Real hardware and RunPod:**
  - the KV line on a real vLLM start; the parser was tested on a real rental-1 line;
  - the real balance page;
  - the snapshot on a pod disk.
- **Snapshot size** at pilot scale: 371 MB here; the A100 campaign before collect is expected to be of the same order (qualification and estimate bundles), but this was not measured.
- **C9 after the snapshot** was not started in this round.
- **The aborted A4 estimate:** the estimate that was running at the crash is void.
