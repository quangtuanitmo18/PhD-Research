# B1: final-text tail run of the pilot-2 script set on campaigns-a4b, 2026-12-03 (reviewer's third ruling)

**Verdict.** Every step of the tail ran on the final text, in one uninterrupted pass (17:36:01–17:53:31Z), and every step returned rc 0. Steps, in order:
- c8 freeze;
- c8r1–c8r9;
- sign4, c8s-snapshot, c9-check, c9-run;
- status during C9, wait c9;
- c10, c12, post;
- c13 (printed action).

These steps exercise three things for the first time:
- `wait` as changed by D-10;
- every Mac-to-pod call as changed by D-14 (`ssh -n`, and `ssh_pod_in` for `c2`);
- **the pass branch of the `c9-run` guard.** With Sign 4 and the snapshot present, collect started.

One defect was found by reading before the run (D-15, in the Mac driver; fixed in `161ab43` before the bundle). No defect was found during the run.

Engineering evidence only (guardrail 8): amd64 under emulation, the T3 fake vLLM, faked preflight hardware, and the reduced collect (3 runs).

## Setup

- **HEAD and bundle.**
  - HEAD `161ab43` = the controller's `2ecfe09` (B2 `no_prefill`; stop rule 16) plus D-15, which touches `p2-mac.sh` only.
  - The tests bundle was built from `161ab43`; `c2` copied it with SHA OK on both sides: `p2-tests.tgz` `d0110c9e…df9`, receipt `758ce476…b9`, sign helpers `ab8eeefa…f8` (`mac-steps/c1-bundle-c2.txt.gz`, `mac/bundle.sha256`).
  - The pod-side scripts in this bundle are byte-identical to those of `2ecfe09`.
- **Container.** `p1-p2-dryrun`, as before, still running. Dry-run root `P2_DRYRUN_ROOT=/workspace/campaigns-a4b`.
  - Fresh Mac folder `~/paper1-builds/p2-dryrun-2026-12-03/mac-tail`.
  - C1 recorded at 17:35:48Z, rate 2.19.
  - Result names: rehearsal `p2-dryrun-tail-2026-12-03`; pilot `nvidia-campaign-v4-pilot-p2-dryrun-tail-2026-12-03`.
- **Starting state.** The post-freeze state of the A4 c8 rerun was no longer there: the A4 practice test had moved it aside and deleted it. campaigns-a4b was in the state that test left:
  - restored to `pre-c8`;
  - cost approval, human approvals and main authorization signed with the **test signer** through the practice-mode prompts;
  - not frozen.

  So the tail starts with `c8-freeze` on that state.
- **Rehearsal root.** The first dry-run's `/workspace/rehearsal` was moved to `/workspace/rehearsal-run1` (not deleted). Otherwise `c8r2` would refuse with `REHEARSAL_TARGET_EXISTS`.
- **Balance.** `sign4` and `status` were given `P2_BALANCE=50`. Under the dry-run guard, B2 accepts it and prints `dry-run substitution: P2_BALANCE prefilled` (`mac-steps/sign4.txt`, `mac-steps/status-during-c9.txt`).
- **Kept.** `/workspace/practice/` (`pre-c6-sign`, `pre-c7-sign`, `pre-c8` and their SHA files) is untouched, for the researcher's typing session. campaigns-a4b stays in place, now post-collect.

## Steps (driver: `mac/rc-table.txt`; outputs in `mac-steps/`, pod logs in `pod-logs/`)

| Step | rc | Result | File |
|---|---|---|---|
| c8-freeze | 0 | freeze rc 0 | `c8-freeze.txt`, `c8-main-freeze.log` |
| c8r1 | 0 | 280 files hashed | `c8r1.txt` |
| c8r2 | 0 | rehearsal init; `REHEARSAL_NOT_EVIDENCE` | `c8r2.txt` |
| c8r3 (tmux, `wait` after D-10) | 0 | Rehearsal collect rc 0 (4 base runs, `REHEARSAL_L7_NOT_APPLIED`), 8 min; stop-owned rc 0. `wait` returned the stage rc 0 | `c8r3.txt`, `c8r-r3.log` |
| c8r3b | 0 | `NOTHING_TO_DO` | `c8r3b.txt` |
| c8r4 | 0 | verify rc 0, export rc 0 | `c8r4.txt` |
| c8r5 | 0 | `PILOT-UNCHANGED` | `c8r5.txt` |
| c8r6 | 0 | `COPY_VERIFIED`, rehearsal | `c8r6.txt` |
| c8r7 | 0 | `RELEASE-OK`, true / 99; no-flag rc 2 (`REHEARSAL_DATA_WITHOUT_FLAG`); repo-root rc 2 (`ASSET_ROOT_NOT_CAMPAIGN_INVENTORY`); report and diagnostics rc 0 | `c8r7.txt` |
| c8r8 | 0 | Every code-path row as required. The pod facts now read `preflight-failure.json` under campaigns-a4b (D-15): absent, as required | `c8r8.txt`, `mac/c8r8-gonogo.txt` |
| c8r9 | 0 | draft note written | `c8r9.txt` |
| sign4 | 0 | Typed balance 50 ≥ 19 × 2.19 = 41.61 (prefilled, dry-run); `sign4.ok` written | `sign4.txt`, `mac/sign4.ok.txt` |
| c8s-snapshot | 0 | No paper1 process. 280 files, tar 370 MB. SHA-256 `8cb3716e…de78` equal on the pod and the Mac; `SAFETY_COPY_NOT_EXPORT`; `snapshot.ok` written | `c8s-snapshot.txt`, `mac/snapshot.ok.txt` |
| c9-check | 0 | pre-C9 OK: ETA 13 656 s against 0.7 × 56 000 s | `c9-check.txt` |
| **c9-run: pass branch of the guard** | 0 | **`sign4.ok` (17:46:08Z) and `snapshot.ok` (17:46:15Z) present, so the guard passed and printed no STOP**, and `OK tmux: c9 started 2026-12-03T17:46:17Z (c9-collect.sh run)`. The earlier refusals of the same guard (no Sign 4; Sign 4 without a snapshot) are in `../pilot2-rev3-additions-2026-12-03/` (`a1-a2-sign4-gates.txt`) | `c9-run.txt` |
| status during C9 | 0 | At 17:47:17Z, while collect ran: spend; balance OK; `tmux ls` shows `c9`; tails of `c9-collect-run.log` and `c9-collect-check.log`; `.rc` list without c9. It reads only tmux and `/workspace/p2-logs`. It also shows the qualify stage's last KV line (`STOP-AND-READ`, the fake engine has none): history, not a C9 alarm | `status-during-c9.txt` |
| wait c9 (D-10) | 0 | collect rc 0 (17:46:17–17:52:46Z), verify rc 0, ledger `CAPTURE_COMPLETE` with 3 runs COMPLETE | `wait-c9.txt`, `c9-collect-run.log` |
| c10 | 0 | stop-owned rc 0; export rc 0; `archive_sha256` `404ecb7b…caef` | `c10.txt` |
| c12 | 0 | Release check; `COPY_VERIFIED`; the Mac copy, the backup and the pod's archive digest are equal | `c12.txt` |
| post | 0 | Report rc 0; diagnostics rc 0; `--rehearsal` on the pilot rc 2 (expected); timing-prior rc 0 | `post.txt`, `pilot-mac/` |
| c13 | 0 | spend printed; terminate action printed (not exercisable) | `c13.txt` |

## B2 checks (the controller's, `b2-prefill-checks.txt`, copied verbatim)

With the dry-run guard file moved aside (real mode), or with no pod address:

| Check | rc | Result |
|---|---|---|
| N1 | 3 | `P2_BALANCE=80 spend`: STOP, "Run: unset P2_BALANCE" |
| N2 | 3 | `P2_SUPERVISOR_CONFIRM` set, `c0 2.19`: STOP |
| N3 | 3 | `P2_BALANCE=80 c0 2.19`: STOP |
| N4 | 3 | no `P2_HOST` (as at C0), both variables set: STOP |

With the guard file present (dry-run):

| Check | rc | Result |
|---|---|---|
| P1 | 0 | `P2_BALANCE=80 spend`: `dry-run substitution: P2_BALANCE prefilled`, OK |
| P2 | 0 | both prefilled, `c0 2.19`: both substitutions printed, c0 OK |

## Findings

- **D-15** (`161ab43`, `p2-mac.sh`). `c8r8` checked `qualification/preflight-failure.json` under the fixed `/workspace/campaigns`. With a dry-run root it would have read the first run's campaign.
  - On a pod the default root is the same path, so there was no pod effect.
  - It now uses `${P2_DRYRUN_ROOT:-/workspace/campaigns}`.
  - Found by reading before the run; the run used the fixed text.
  - The same commit restores a header comment's lost line break.
- No defect was found during the run.

## Dry-run substitutions

These are the same as the first dry-run and the A1–A5 round, as listed in the sheet §6: the fake vLLM, the preflight seam, the reduced collect, the test signer, no typed confirmation, `P2_DRYRUN_ROOT`, and the prefilled `P2_BALANCE` (B2).

## Not verified

- **Rows not exercisable locally:** the C13 terminate and C1, A100 hardware and timing, and the real RunPod balance page.
- **The full 26-run collect.** Here the reduced collect ran 3 runs.
- **A typed (not prefilled) balance at `sign4` and `status`.** It was typed through piped input in the A4 practice test, and the researcher's typing session will type it.
- **A post-freeze state taken straight from the A4 c8 rerun.** It no longer existed, so the tail started from the practice-signed `pre-c8` state.

## Clean-up

Removed as throw-away copies:
- the snapshot tar on the pod and its Mac copy;
- the pod's export folder;
- the C12 backup copy.

Kept:
- `~/paper1-results/…p2-dryrun-tail…` (rehearsal 201 MB, pilot 314 MB);
- `/workspace/rehearsal` (the tail's rehearsal);
- `/workspace/rehearsal-run1`;
- `/workspace/practice/`.
