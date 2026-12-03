# Dry-run of the pilot-2 rental-day script set (D1–D2) in the image-2k container, 2026-12-03

**Verdict.** Every pod step and every Mac step of the sheet ran end to end in the image-2k container against the T3 fake vLLM. That covers C0 to C12, L1 a–e, the sign steps, the rehearsal C8R1–C8R9, the C11 branch and the D2 post step. All of them ran with the same scripts the pod will run.
- Every rc was as expected.
- The exceptions are the rows that cannot be exercised locally:
  - C1 and C13: the RunPod MCP or the console;
  - C0: the balance and stock reads;
  - C3: the GPU, vCPU and RAM rows (rc 3, expected);
  - the KV-cache line: the fake server writes none.
- The dry-run found **8 defects, all in my own scripts and none in `src` or in a signed record (D-1 to D-8 below)**. All 8 are fixed and committed. Six of them are cosmetic.
- Three points need the reviewer (below).

This is engineering evidence only (guardrail 8), not a pilot:
- the image is amd64 under emulation on an arm64 Mac (Docker VM: 10 vCPU, 8 GB);
- `/workspace` is a bind mount of the Mac's SSD (`fakeowner`);
- the hardware thresholds of preflight are faked;
- collect is the reduced T3 collect (3 runs).

Sheet: `docs/plans/2026-12-03-paper1-pilot2-rental-day-sheet-plan.md`. Scripts: `docs/plans/2026-12-03-paper1-pilot2-rental-day-scripts/`.

## Setup

- **Image.** Local image 2k, config/index `sha256:303d9905ce9f…` (`mac/container.txt`); release `ea14a2cf…` in the image and on the Mac. No build, no login, no push.
- **Container.**
  - It was started like this: `docker run -d --name p1-p2-dryrun --platform linux/amd64 -p 127.0.0.1:2399:22 -e PUBLIC_KEY=… -v <scratch>/ws:/workspace -v <scratch>/local-runner-marker:/paper1-local-runner:ro 303d9905ce9f`.
  - It started at 09:37:30Z; that time is used as "C1".
  - Every Mac→pod command went over the image's own sshd, by non-interactive SSH, exactly as on the pod.
  - The network was on only for `hf download` (metadata calls) and `uv pip install pytest`, as for T9.
  - At the end it was stopped with `docker stop`, not removed.
  - Scratch on the Mac: `~/paper1-builds/p2-dryrun-2026-12-03/`.
- **Other containers.** The controller's `p1-k6` was running on the same Docker VM during part of the dry-run, so timings include that contention.
- **Rate.** 2.19 USD/h (`mac/c1.env`, `mac/caps.txt`): qualify 19 800 s / 12.1 USD; estimate 21 600 s / 14 USD; collect 56 000 s / 35 USD; ETA limit 39 200 s; elapsed limit 32 053 s.
- **Tests bundle.**
  - The first bundle was built from `09f7d2c`, which contains K6 `fa4eaa0` (`mac/bundle-09f7d2c.sha256`, archive `2a4468ff…`).
  - After fixes D-6 and D-7, the bundle was rebuilt from `e295ada` (`mac/bundle.sha256`) and copied again by `c2`, with SHA OK on both sides (`mac-steps/bundle-c2-second.txt`).
  - Steps up to C8 freeze ran from `09f7d2c`. C8R1 onward ran from `e295ada`.
  - D-8 (`accb782`) changes only the Mac driver.
- **Weights.**
  - The HF cache is an APFS clone (`cp -cR`) of `~/paper1-builds/hf-weights`.
  - `c4` first ran `hf download --dry-run`, which said "Will download 0 files" for both models (`pod-logs/c4-hf-dry-run-*.txt`), and only then the real `hf download`: rc 0/0 in 2 s.
  - **No weights or datasets were downloaded.**

## Dry-run substitutions (the only differences from the pod)

They are switched by one guard: `/paper1-local-runner` and `/workspace/P2_LOCAL_DRYRUN` must both exist (`p2-lib.sh`; `p2-mac.sh` asks the pod the same question). Every log line shows `dryrun=1` here.

| Where | Pod | Dry-run |
|---|---|---|
| vLLM | the image's vLLM | the T3 fake vLLM (`FAKE_VLLM_*`, `PYTHONPATH=tests/t3_fake_vllm/site`, as `chain.py` on Linux) |
| Service time | — | qualify, init, preflight, freeze, candidate-main, rehearsal init: 20 ms + 1 ms/token. Estimate, rehearsal collect, collect: 200 ms + 10 ms/token |
| Preflight | `paper1ctl preflight` | `tests.t3_fake_vllm.preflight_seam`, with `T3_LOCAL_FAKE_HARDWARE=1` |
| Weights | `hf download` | the same command on an APFS clone, after `--dry-run` showed 0 files |
| Signer and statements | `Nguyen Quang Tuan (quangtuanitmo18)` and the researcher's two statements | `T3 chain test (not a researcher signature)` and the chain's test statements |
| Typed confirmation | required | not asked |
| C9 | `paper1ctl collect`, 26 runs | `tests.t3_fake_vllm.reduced_collect`: 7B OPEN-DEV RHO040, 7B CL-MIX1 K04 and 3B OPEN-DEV RHO075 (seed 11), budget 22, target 20 |
| C1, C13, C0 balance and stock | RunPod | not exercisable locally (the action is printed) |

## Steps (rc as expected unless noted; files under `mac-steps/` and `pod-logs/`)

| Step | rc | Result | File |
|---|---|---|---|
| c0 | 3, then 0 | First run: **D-1**. Rerun: `RELEASE-OK` `ea14a2cf`. Researcher actions printed | `c0.txt`, `c0-rerun.txt` |
| c1 | 0 | Caps printed; MCP create action printed (not exercisable) | `c1.txt` |
| bundle, c2 | 0, 0 | SHA OK ×3 on both sides | `bundle.txt`, `c2.txt` |
| c3 | 3 (expected) | Release `ea14a2cf` and `nofile` hard 1 048 576 pass. GPU, driver, vCPU (10) and RAM (7.75) rows are not exercisable locally | `c3.txt`, `c3-host.log` |
| c4 (tmux) | 0 | B3 99 files; hf 0 files; REVISION `0ea063dd`/`702c40b8`; prepare-assets 79 s, verified, full weights; B7 `release_ready`; helpers `ab8eeefa`; t3-venv with pytest 9.1.1 | `c4-prepare.log` |
| c5 (tmux, 420 s with no SSH) | 0 | Init rc 0: `clock_domain_id` paper1-host-monotonic, `request_timeout_s` 300, `max_num_seqs` 16, `source-manifests.json`. Preflight (seam) rc 0, `preflight_ok` true, about 70 s | `c5-preflight.log` |
| l1 | 0 | L1-a: bind mount, `fakeowner`. L1-b: persist median 0.65 ms. L1-c at 1 024 tokens: closed loop 142 req/s, open loop 64 req/s. L1-d: `late_at_gate` 0 in all 3 runs, lag p99 1.42 / 1.26 / 1.21 ms (above 1 ms, reported; under 5 ms). L1-e: lag_probe p99 11 ms (emulation). `l1-probe` and `l1-lag` deleted | `l1.log`, `pod-l1/` |
| c6-prepare | 0 | Request is qualify, 19 800 s, 12.1 USD, 2.19, checked by the script | `c6-prepare.txt` |
| **Negative:** c6 sign in real mode (guard file moved aside) | 3, 3 | Refused with no confirmation and with a wrong phrase; no authorization written | `neg-c6-sign-real-mode.txt` |
| c6-sign, c6-run | 0, 0 | `QUALIFIED`, `main_allowed` true, 10:03:14–10:17:32Z | `c6-qualify-run.log` |
| kv | — | Not exercisable locally (no KV line from the fake server). Run as found: **D-5**, **D-6**. After the fix: "no line in 72 logs" | `kv-early.txt`, `kv-rerun-d6.txt` |
| c7 prepare, sign, run, check | 0 | Estimate 10:17:47–11:46:07Z (88 min). main7b and external3b `RESOLVED`: λ̂ 3.02 / 2.94 rps, replicate difference 0.8 % / 0.5 %, share at k 0.98, no probe reasons. ETA 13 596 s / 8.27 USD, within the limits | `c7-*.txt`, `c7-estimate-run.log` |
| c8-prepare | 0 | 1.3× plan check, spend and ETA all OK | `c8-prepare.txt` |
| **Negative:** 1.3× guard, C1 start simulated 32 100 s back | 3, 3, 3 | prepare, sign-cost and sign each refused; no cost approval, approvals or main authorization written | `neg-c8-1.3x.txt` |
| **Negative:** 60 USD stop, C1 start simulated 99 000 s back | 3 | `spend` STOP at 60.22 USD; sign-cost refused before signing | `neg-spend-60.txt` |
| c8 sign-cost, sign, freeze | 0, 0, 0 | Cost approval 56 000 s / 35 USD; signed approvals and main authorization; freeze rc 0, `NO_TIMING_PRIOR` (expected), feasibility share 0.24. Run count: **D-7** | `c8-*.txt`, `d7-check.txt` |
| c8r1–c8r5 | 0 | 280 files hashed. Rehearsal init. Rehearsal collect rc 0 in 7 min: 4 base runs, `REHEARSAL_L7_NOT_APPLIED`. stop-owned rc 0. r3b `NOTHING_TO_DO`. verify rc 0, export rc 0. `PILOT-UNCHANGED`. Wait output: **D-8** | `c8r*.txt`, `c8r-r*.log` |
| c8r6–c8r9 (Mac) | 0 | `COPY_VERIFIED` (rehearsal). `RELEASE-OK`, true / 99. No-flag report rc 2; repo-root report rc 2 (`ASSET_ROOT_NOT_CAMPAIGN_INVENTORY`). Report and diagnostics rc 0. C8R8: 28 OK rows, no NO row, `l7_applied` false; draft note written | `c8r6.txt`–`c8r9.txt`, `mac/c8r8-gonogo.txt` |
| c9-check, c9-run | 0, 0 | Pre-C9 ETA 13 596 s against 0.7 × the remaining authorization. Reduced collect rc 0 (12:01:28–12:08:00Z), verify rc 0, ledger `CAPTURE_COMPLETE` with 3 runs COMPLETE. `status` read only tmux and p2-logs | `c9-*.txt`, `c9-collect-run.log`, `status-during-c9.txt` |
| c10 | 0 | stop-owned rc 0; export rc 0, `archive_sha256` `bd556ba9…`, 157 MB; Mac free space 31 GiB | `c10.txt` |
| c12 | 0 | Release check; `COPY_VERIFIED`; the Mac copy, the backup and the pod's `archive_sha256` are equal | `c12.txt` |
| post (D2) | 0 | Report rc 0; diagnostics rc 0; `--rehearsal` on the pilot rc 2 (`REHEARSAL_FLAG_ON_REAL_DATA`); timing-prior rc 0 (3 cells, `gpu_name` from the faked probe) | `post.txt`, `pilot-mac/` |
| c11 stop, resolve, incident, incident-copy | 0 | Run after C12 as exercises. stop-owned rc 0 and port 8000 free; resolve `NOTHING_TO_RESOLVE` (rc 2, read as OK); incident tar; SHA on the Mac equals the pod's | `c11-*.txt` |
| c13 | 0 | Spend printed; terminate action printed (not exercisable) | `c13.txt` |

Rehearsal results on the Mac: `~/paper1-results/rehearsal/p2-dryrun-2026-12-03/`. Pilot copy: `~/paper1-results/nvidia-campaign-v4-pilot-p2-dryrun-2026-12-03/`.

## Findings (all in my scripts; none in `src` or in a signed record)

- **D-1** `p2-mac.sh`: the project root resolved to `docs/`, so `c0` stopped. Fixed before `09f7d2c`; c0 rerun OK.
- **D-2** `p2_checks.py pre-c9`: it keyed the collect authorization by the file SHA. The key is the ledger's `authorization_sha256`. Found offline on the T9 dry-run campaign (read-only) and fixed before `09f7d2c`.
- **D-3** (`9c5b336`) c4 printed the hf hint lines instead of the "Will download" line. Cosmetic.
- **D-4** (`9c5b336`) c5 printed a guessed timeout key. Cosmetic.
- **D-5** (`9c5b336`) `kv` printed nothing while the watcher's file was empty. Cosmetic.
- **D-6** (`e295ada`) The KV watcher:
  - it was a child of the tmux command, so it died when qualify ended;
  - it published only a final verdict.
  - Fixed: it now runs under `setsid nohup` and rewrites its file every 30 s.
  - Rerun on the qualify logs; the processes were killed by PID before the rehearsal.
- **D-7** (`e295ada`) `candidate-main.json` has no run list (the GUIDE says "read candidate-main.json (26 runs)"). The script now prints the fields the file binds and the contract's 26 runs / 17 300 completions. Checked read-only; sign-cost was not rerun because the cost approval exists.
- **D-8** (`accb782`) The tmux session `c8r3` did not match its log name. Cosmetic.

## For the reviewer

1. **KV line at C5.** Rev. 2 §2 and CHK §4 put the KV-cache line at C5, before qualify. It cannot be read there: preflight starts no vLLM server.
   - The sheet reads it from qualify's first vLLM logs a few minutes after C6 starts, while the researcher is still present, and stops qualify if it is below 104 000 tokens.
   - Confirm this, or name another place.
2. **L1-d interpreter.** ADD §11.6 (d), as written, runs the N7 tool with the harness venv, which has no pytest; the tool imports pytest.
   - The sheet runs it with the t3-venv, as T9 step 1 did.
   - It ran here with rc 0.
3. **Old caps in the GUIDE command blocks.** The GUIDE's C6, C7 and C8 command blocks still carry the old caps (7 200 s / 5 USD, 14 400 s / 10 USD, 86 400 s / 55 USD).
   - The scripts use the revision-2 values of the current-values table.
   - The GUIDE text itself was not edited (it is the controller's file).

## Not verified

- **Real hardware:**
  - A100 timing, the KV line, the real C3 rows;
  - a RunPod volume and its `persist()` cost;
  - the L1 acceptance on the pod. L1 passed here under emulation; L1-e lag_probe p99 was 11 ms, an emulation effect.
- **RunPod actions:** pod creation (C1), terminate (C13), the balance and stock reads, the image pull.
- **The full 26-run collect.** Its overnight unattended checks, the 60 USD stop reached during a running stage, and the hard-cap paths. The guards themselves were exercised by the negative checks above.
- **The interactive paths of the sign steps:** the Mac `read` prompt and the two statements (`c8-sign`). The pod-side refusal without the exact phrase was exercised.
- **The KV watcher's final 30-minute line**, after the D-6 fix.
- **`c5-retry`**, because preflight passed the first time.
- **D-3, D-4, D-7:** the fixes were checked by inspection and offline runs, without rerunning their steps. The steps had already passed, and C8 sign-cost cannot be redone (`open(…, "x")`).

## Files

- `mac-steps/`: the output of each `p2-mac.sh` step, and the negative checks.
- `pod-logs/`: `/workspace/p2-logs/` from the container.
- `pod-l1/`: L1 outputs.
- `mac/`: `c1.env`, caps, bundle SHAs, container, findings, C8R8 table and draft note.
- `rehearsal-mac/`: C8R6–C8R7 logs and receipt.
- `pilot-mac/`: C12 receipt, post logs, timing prior.
- The collection script scans for prompt text: none found.
