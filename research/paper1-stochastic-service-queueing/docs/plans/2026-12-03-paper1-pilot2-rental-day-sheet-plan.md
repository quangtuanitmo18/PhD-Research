# Paper 1, pilot 2: the rental-day sheet as one script set (D0)

- **Date:** 2026-12-03. **Status:** for the reviewer, with the dry-run report (D1–D2, every step run; findings D-1 to D-8 fixed in the scripts;
  `docs/evidence/pilot2-rental-day-dryrun-2026-12-03/`), and the additions A1–A5 of the reviewer's second ruling of
  2026-12-03 (`docs/evidence/pilot2-rev3-additions-2026-12-03/`). Nothing here authorises a rental (D3 is the
  researcher's "go"). **On the day the script set is the only source of commands; the GUIDE is reference text** (ruling).
- **Values:** run table revision 2 (`docs/decisions/2026-12-02-paper1-pilot2-run-table-draft.md`, DRAFT, not signed):
  §1 L1 acceptance, §7.2 caps, §7.3 whole-rental rule, §7.4 stop rules, §8 day plan. Commands: GUIDE stage B/C
  (`docs/plans/2026-11-18-paper1-pilot-v4-rental1-operator-guide-plan.md`), ADD §11.6 (L1), CHK (what to paste).
  Where the GUIDE's command blocks still carry the old caps (C6 7 200 s / 5 USD, C7 14 400 s / 10 USD, C8 86 400 s /
  55 USD), the scripts use the revision-2 values of the GUIDE's current-values table.
- **Rule (renting rule of 2026-11-30, T3 sheet §16):** every command of the day is in the scripts of
  `docs/plans/2026-12-03-paper1-pilot2-rental-day-scripts/`. The pod and the dry-run run the same text; the only
  differences are the dry-run substitutions of §6, switched by one guard.

## 1. How the scripts work

- **Mac driver** `p2-mac.sh <step>` (from the worktree; env `P2_HOST`, `P2_PORT`, `P2_DIR` = a local folder for this
  rental, `P2_NAME` = rehearsal results name, `P2_RESULTS` = pilot results name under `~/paper1-results/`, default
  `nvidia-campaign-v4-pilot-pilot2`, `P2_BACKUP` = the C12 second copy). It ssh-es into the pod non-interactively, as T9 did.
- **Rate, once:** `p2-mac.sh c1 <rate> <created-utc> <dc>` writes `$P2_DIR/c1.env`. Every later step passes `P2_RATE`
  and `P2_C1_EPOCH` to the pod. `p2_checks.py caps` derives the caps (§7.2): qualify 19 800 s and
  ceil(19 800 / 3 600 × rate, 0.1) USD (12.1 at 2.19); estimate 21 600 s / 14 USD; collect 56 000 s / 35 USD;
  ETA limit min(39 200 s, 24.5 USD ÷ rate × 3 600 s).
- **Pod scripts** (one per stage, in the tests bundle under `/workspace/t3/docs/plans/…-scripts/`): each sources
  `p2-lib.sh`, opens the operator session exactly as GUIDE B1/C4 (`/etc/profile.d/paper1-env.sh`, `session.env`,
  `PAPER1_CAMPAIGN_DIR`), logs to `/workspace/p2-logs/<step>.log` (outside the campaign directory) and ends with one
  line: `OK <step>: …` or `STOP: <step>: <reason>; paste …`. rc 0 = OK, rc 3 = STOP.
- **Unattended stages** (C4, C6, C7, C9; also C5 and C8R3) start in `tmux` through `p2-tmux.sh`; the exit code lands in
  `/workspace/p2-logs/<session>.rc`. `p2-mac.sh wait <session>` polls only that file.
- **Signatures:** each signed stage is split into prepare (stage + install + print and check the request), sign, run.
  On the real pod, `p2-mac.sh <stage>-sign` prints the spend, asks the researcher to type an exact phrase (below), and the
  pod script refuses without it (`P2_CONFIRM`). Signer: `Nguyen Quang Tuan (quangtuanitmo18)`, through the sign helpers
  (`/workspace/p1-sign-helpers.sh`, SHA `ab8eeefa…aa4f8`, checked before every `source`).

| Sign | Phrase typed by the researcher (values at the C1 rate) |
|---|---|
| Sign 1 (qualify) | `SIGN qualify 19800 s <USD> USD rate <rate>` |
| Sign 2 (estimate) | `SIGN estimate 21600 s 14 USD rate <rate>` |
| Sign 3a (cost approval) | `APPROVE collect 56000 s 35 USD rate <rate>` |
| Sign 3b (approvals + main authorization) | two statements in the researcher's own words (the supervisor statement must be true as typed; the script suggests no wording), then `SIGN main 56000 s 35 USD rate <rate>` |
| Sign 4 (go for C9) | `GO collect 56000 s 35 USD rate <rate>` |

**Balance (ruling A2).** The researcher reads the balance on the RunPod billing page and types it when a step asks
(`RunPod balance now…>`, or `P2_BALANCE=<usd>` on the command line); no tool reads it. Rules (`p2_checks.py balance`):
C0 needs ≥ 19 h × the rate listed at C0 (the same amount as Sign 4: top up before Sign 4); Sign 4 needs ≥ 19 h × rate (56 000 s + 4 800 s + 2 h), otherwise no
C9 (`c10` export what exists, `c12`, `c13`); at any read (C0, every sign step, `spend`, `status`) a balance ≤ 4.6 h × rate is
the whole-rental stop with the actions of the spend stop. Every read is logged in `$P2_DIR/balance-reads.log`. The
computed-spend rule (stop at 27.4 h × rate on rate × hours) stays alongside. These hour counts come from the tier addendum
(`docs/decisions/2026-12-03-paper1-pilot2-community-tier-addendum.md`, DRAFT until signed); at 2.19 USD/h they give the
values 41.61 (C0), 60.006, 10.074 and 41.61 USD; at 1.39 USD/h (Community) 26.41, 38.086, 6.394 and 26.41 USD.

**Tier (tier addendum).** `P2_TIER=COMMUNITY` (pilot 2) or `SECURE` (fallback) is required by `c0` and `c1`; `c1` records it
with the data center and the host id (`machineId` from get-pod) in `c1.env` as conditions of the measurement.

**Real-pod rule (fourth ruling of 2026-12-03, C1).** On a real pod the balance, the sign phrases, the two Sign-3b statements and the Sign-4 go are typed by the researcher in person. No `expect`, pipe or other automation answers these prompts outside the dry-run guard. Claude Code may run the non-sign steps.

## 2. Day order (revision 2 §8), commands, acceptance and stop rules

Elapsed = from pod creation (C1), central plan. "Spend" = `p2-mac.sh spend` (read at every sign point and unattended check).

| # | Elapsed | Step and command | Who | Acceptance (verdict `OK`) | Stop rule |
|---|---|---|---|---|---|
| 0 | before | C0 `p2-mac.sh c0 <rate listed now>` | Present | `RELEASE-OK` (`ea14a2cf…`); `P2_TIER` set; typed balance ≥ 19 × rate; typed `supervisor e-mail sent` (A5); A100 SXM stock read for that tier | balance below the rule or ≤ 4.6 h × rate, or e-mail not confirmed: no rental. **Sign 0: "tạo"** |
| 1 | 0:00 | C1 (MCP create, printed by `p2-mac.sh c1`), then `p2-mac.sh c1 <rate> <created-utc> <dc>` | Present | `c1.env` written; caps printed | — |
| 1b | 0:02 | `p2-mac.sh bundle` (from the commit of this sheet), `p2-mac.sh c2` (SSH; B6: receipt, sign helpers, tests bundle; SHA on both sides) | Present | `SHA OK` ×3 | SHA mismatch: copy again |
| 2 | 0:05 | C3 `p2-mac.sh c3` | Present | A100-SXM4-80GB, driver ≥ 550, `probe_vcpu` ≥ 16, `ram_gb` ≥ 64, `nofile` hard ≥ 2 304, release `ea14a2cf` | any row: terminate (C13), new pod |
| 3 | 0:15 | C4 `p2-mac.sh c4`, then `p2-mac.sh wait c4` | **Unattended** ≈ 40 min | B3 99 files; B4 rc 0/0; B4b `0ea063dd`/`702c40b8`; B5 verified, full weights; B7 `release_ready`; helpers SHA; t3-venv with pytest | stop, paste the named file |
| 4 | 1:00 | C5 `p2-mac.sh c5` (tmux; the Mac makes no SSH connection for 420 s) | Present | init rc 0 with D1–D5 values, `source-manifests.json`; preflight rc 0 | `FOREIGN_LISTENER_DETECTED` with sshd owner: `p2-mac.sh c5-retry` once; else C11 |
| 5 | 1:15 | C4b L1 a–e `p2-mac.sh l1` | Present | §1: at 1 024 tokens closed loop ≥ 10 req/s and highest OK open-loop rate ≥ 10 req/s; L1-d `late_at_gate` 0 and lag p99 < 5 ms in all 3 runs (p99 > 1 ms reported); persist, `harness_ceiling` and L1-a reported; `l1-probe`, `l1-lag` deleted | stop rule 1: no qualify |
| 5b | 1:30 | `p2-mac.sh c6-prepare`, `p2-mac.sh c6-sign` | Present | request = qualify, 19 800 s, USD, rate | **Sign 1** |
| 6 | 1:35 | C6 `p2-mac.sh c6-run`; the researcher stays until `p2-mac.sh kv` shows the first KV line (rc 0), a STOP or a `STOP-AND-READ` (30 min window) | **Unattended** (checkpoint 4 h 05 min after start) | qualify rc 0, `QUALIFIED`; KV line ≥ 104 000 tokens for each logged start | rule 2 (KV): stop and ask; rule 3: paste `qualification-failure.json`, C11 |
| 7 | 4:18 | `p2-mac.sh wait c6`; `c7-prepare`, `c7-sign` | Present | request = estimate, 21 600 s, 14 USD, rate | **Sign 2** |
| 8 | 4:25 | C7 `p2-mac.sh c7-run`, `wait c7` | **Unattended** | estimate rc 0; capacity `RESOLVED` for both models | rules 4–6: no rerun, paste `estimate-failure.json`, `capacity-*.json`, `c7-cpu.stat` |
| 9 | 6:58 | `p2-mac.sh c7-check`; `c8-prepare`; `c8-sign-cost`; `c8-sign`; `c8-freeze` | Present | ETA ≤ min(39 200 s, 24.5 USD ÷ rate × 3 600 s) and ≤ 24.5 USD; **elapsed ≤ 32 053 s** (1.3 × plan); spend < 60 USD; 26 candidate runs; freeze rc 0; feasibility report read | over ETA: stop before freeze; over 1.3 ×: the script refuses the cost approval, report. **Sign 3** |
| 10 | 7:05 | C8R1–C8R5 `p2-mac.sh c8r1`, `c8r2`, `c8r3`, (`c8r3b`), `c8r4`, `c8r5`; Mac C8R6–C8R9 `c8r6`, `c8r7`, `c8r8`, `c8r9` | Present | GUIDE C8R8 table (`c8r8` prints every row; `l7_applied` false, `attempts`, `rerun_order` read); `PILOT-UNCHANGED`; `COPY_VERIFIED`; negatives rc 2; report, diagnostics rc 0 | code-path failure: no-go (C11 no-go branch); cap stop: INCONCLUSIVE, never rerun. **Sign 4: "go"** (note committed) |
| 10b | 7:30 | **Sign 4** `p2-mac.sh sign4` (typed balance ≥ 19 × rate, typed go); **A1** `p2-mac.sh c8s-snapshot` (no paper1 process; pod tar of the campaign directory to `/workspace/snapshots/`, copy to `~/paper1-results/<results>/pre-collect-snapshot-<UTC>/` with `SAFETY_COPY_NOT_EXPORT`, SHA-256 equal on both sides; tar size and Mac free space printed) | Present | `OK sign4`; `OK c8s-snapshot` | balance < 19 × rate: no C9 (`c10`, `c12`, `c13`); a paper1 process running or SHA differs: no C9 until fixed. A safety copy, not an export |
| 11 | 7:35 | C9 `p2-mac.sh c9-check`, `c9-run` (refused without `sign4` and `c8s-snapshot`); then `status` / `spend` every few hours | **Unattended** (overnight) | collect rc 0 (rc 2 `CAMPAIGN_NOT_COMPLETE` with a PARTIAL run is O2), verify rc 0 | rules 7–11, 13; spend ≥ 60 USD: stop the stage (SIGTERM in tmux) and go to C10–C12 |
| 12 | 17:00 | C10 `p2-mac.sh c10`; C12 `p2-mac.sh c12`; C13 `p2-mac.sh c13` | Present | export rc 0 (`archive_sha256`); Mac free space; `COPY_VERIFIED`; Mac, backup and pod digests equal | terminate only after `OK c12` |
| — | after | D2 `p2-mac.sh post` | Mac | report, diagnostics and `timing-prior` rc 0 on the pilot export | — |

**Unattended checks** (`p2-mac.sh status`, `spend`): `tmux ls`, the last lines of the two newest `/workspace/p2-logs/*.log`
and the `.rc` files; never the campaign directory (stop rule 13). No `rsync`, `tail -f` or `paper1ctl status` on the
campaign directory during collect; no copy until C10 (the GUIDE header's running copy is superseded; rev. 2 §11 point 3).

## 3. Whole-rental guard (§7.3)

- `p2-mac.sh spend`: elapsed since C1, spend = rate × hours, the time of the whole-rental stop (27.4 h × rate), and the
  1.3 × plan figure. Its verdict is `STOP` at ≥ 27.4 h × rate. Every sign step prints it first and refuses to continue at the stop.
  This figure is the pod's hourly rate × hours only. It leaves out the disk charge and any other line on the bill, so it
  is a lower bound. The whole-rental stop is watched by the researcher on the RunPod balance (ruling 2026-12-03 no. 2); the
  balance read wins when the two differ.
- `c8-main.sh prepare`, `sign-cost` and `sign` refuse (STOP, nothing written) when elapsed > 32 053 s (checked once, at C8).
- The typed balance (above): ≤ 4.6 h × rate at any read → the same actions as the spend stop; Sign 4 below 19 × rate → no C9.
- **No prefill on a pod (B2).** `P2_BALANCE` and `P2_SUPERVISOR_CONFIRM` are dry-run switches: outside the dry-run guard (and before the pod exists, at C0) `p2-mac.sh` stops with `STOP: <variable> is set … Run: unset <variable>`. On the day both are typed when asked.
- At the whole-rental stop: SIGTERM the running stage in its tmux window (RL L8.4), then `c10`, `c12`, `c13`.

## 4. Error branch (C11)

`p2-mac.sh c11-stop` (stop-owned, port 8000, last 80 lines of the newest vLLM log) → decide within 15 min: one resume
(`c9-run`, same signed authorization) or `c11-incident` + `c11-incident-copy` (SHA must match) → `c12` → `c13`.
`c11-resolve` after an unconfirmed stop (after the reviewer has read the evidence for `CLIENT_TIMEOUT_UNCONFIRMED`).
No-go at C8R9: `p2-mac.sh c10 nvidia-campaign-v4-pilot-frozen-001`, then `c12 nvidia-campaign-v4-pilot-frozen-001`.

**Pod restart or reboot (stop rule 16, third ruling of 2026-12-03, B3).** After a host reboot every budgeted stage refuses (`clock session changed across restart … failing closed`; O-1, and C2 of the fourth ruling); export, copy and verify still work (C2, `docs/evidence/pilot2-rule16-c2-2026-12-03/`). A container-only restart keeps the clock session. For either, do not work around it: `c11-stop`, `c11-incident` + `c11-incident-copy`, then `c10` (export what exists), `c12`, `c13`. No new `init` on that rental without the reviewer.

## 5. Deviations from the GUIDE text (for the reviewer)

1. **KV cache line (rev. 2 §2, CHK §4) cannot be read at C5.** Preflight starts no vLLM server; the first
   `GPU KV cache size` line is written by qualify's first server (regime C). The sheet reads it from the first vLLM logs
   of qualify (`c6-qualify.sh kv-watch`, read-only, to `/workspace/p2-logs/c6-kv.txt`; `p2-mac.sh kv`) a few minutes
   after C6 starts, while the researcher is still present. Below 104 000 tokens: stop qualify (SIGTERM) and ask.
2. **L1-d runs with `/workspace/t3-venv/bin/python`**, not the harness venv of ADD §11.6 (d): the N7 tool imports
   `pytest` (through `tests/test_nvidia_v4_send_pacing.py`), which the harness venv does not have (T9 p3). T9 step 1
   used the t3-venv too. C4 builds it.
3. **L1 after C5**, as rev. 2 §8 orders it (the GUIDE's C4b says "before C5"). L1 writes only `l1-probe` and `l1-lag`
   next to the campaign and deletes them.
4. **B6 copies (receipt, sign helpers, tests bundle) happen at C2**, before C3, so that C3 runs from the bundle. A C3
   failure terminates the pod anyway.
5. **GUIDE C8 "read `candidate-main.json` (26 runs)":** the file has no run list (it binds the caps, the rate, the
   capacities and the 11 open-loop schedules). `c8-main.sh sign-cost` prints those fields and the contract's run table
   (`V4_PILOT_RUNS` 26, `V4_PILOT_COMPLETIONS` 17 300) instead (dry-run finding D-7).
6. **KV line (ruling: agreed).** Read at the first vLLM start of qualify with the researcher present. The watcher writes
   `WAITING` while it looks, `OK`/`STOP` when it reads a line, and `STOP-AND-READ` (rc 3, shown by `status` and `kv`)
   when 30 min pass without a line; never a silent pass.

## 6. Dry-run substitutions (the only differences between the pod and the dry-run)

Switched by one guard in `p2-lib.sh` (and `p2-mac.sh` asks the pod the same question): both `/paper1-local-runner`
(a read-only mount of the local runner) and `/workspace/P2_LOCAL_DRYRUN` exist. Neither exists on a pod.

| Where | Pod | Dry-run |
|---|---|---|
| vLLM (every stage that starts a server) | the image's vLLM | the T3 fake vLLM as `tests/t3_fake_vllm/chain.py` on Linux: `FAKE_VLLM_*` env, `PYTHONPATH=tests/t3_fake_vllm/site` |
| fake service time | — | qualify, init, preflight, freeze, candidate-main, rehearsal init: 20 ms + 1 ms/token; estimate, rehearsal collect, collect: 200 ms + 10 ms/token (chain values) |
| preflight (C5) | `paper1ctl preflight` | `tests.t3_fake_vllm.preflight_seam` (fake GPU probes; `T3_LOCAL_FAKE_HARDWARE=1`: vCPU, RAM, free disk) |
| B4 weights | `hf download` | the same `hf download` on an APFS clone of the Mac's HF cache, after `hf download --dry-run` shows "Will download 0 files" (else STOP) |
| signer | `Nguyen Quang Tuan (quangtuanitmo18)` | `T3 chain test (not a researcher signature)`; C8 statements: the chain's test statements |
| typed confirmation | required | not asked |
| C9 collect | `paper1ctl collect` (26 runs) | `tests.t3_fake_vllm.reduced_collect`: 3 runs (7B OPEN-DEV RHO040, 7B CL-MIX1 K04, 3B OPEN-DEV RHO075; seed 11), budget 22, target 20 |
| C1, C13, C0 balance/stock | RunPod MCP / console | not exercisable locally (printed action); C1 time = the container's start |
| results names | `nvidia-campaign-v4-pilot-pilot2` | `…-p2-dryrun-2026-12-03`; rehearsal `p2-dryrun-2026-12-03` |
| campaign root (rev. 3 reruns, typing session) | `/workspace/campaigns` | `P2_DRYRUN_ROOT=/workspace/campaigns-a4b` (pod scripts refuse it outside the dry-run) |
| forced preflight failure (c5-retry test) | — | one-shot file `/workspace/P2_DRYRUN_FORCE_PREFLIGHT_FAIL`: preflight once without `T3_LOCAL_FAKE_HARDWARE` |
| KV watch window | 1 800 s | `P2_DRYRUN_KV_WINDOW_S` (only for the fixture checks of A3) |
| typing session | — | `P2_PRACTICE=1`: the real prompts are asked and the phrases checked, the pod writes the test signer, the two statements are not sent; `practice-save` / `practice-restore` reset a throw-away root |
| balance | read on RunPod and typed | typed practice values (`P2_BALANCE=` in the scripted runs) |

## 6b. Typing session (A4)

Ruled 2026-12-03 (fourth): the session run by `expect` on a pty (`docs/evidence/pilot2-typing-session-tty-2026-12-03/`) is accepted as a check of the mechanism; on the day the researcher types (real-pod rule, §1).
The researcher types every prompt once against the dry-run container before the rental:
`docs/evidence/pilot2-rev3-additions-2026-12-03/TYPING-SESSION.md` (commands, prompts, what to paste back).

## 7. Files

`p2-mac.sh` (Mac driver), `p2-lib.sh` (pod session, logging, guard, substitutions), `p2-tmux.sh`, `c3-host.sh`,
`c4-prepare.sh`, `c5-preflight.sh`, `l1-check.sh`, `c6-qualify.sh`, `c7-estimate.sh`, `c8-main.sh`,
`c8r-rehearsal.sh`, `c8s-snapshot.sh` (A1), `c9-collect.sh`, `c10-export.sh`, `c11-error.sh`, `practice-restore.sh`
(typing session, dry-run only), `p2_checks.py` (caps, spend, balance, L1, KV, ETA, pre-C9 and the C8R8 reader;
standard library only).
