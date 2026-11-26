# T9 on image 2h (2026-11-23 UTC): GREEN by the section-12 rule

Run on a Runpod CPU pod after the researcher's "Go T9 on 2h (§12 settings, cap 4 h)". CPU-pod sheet
`docs/plans/2026-11-21-paper1-pass2e-t3-cpu-pod-sheet-plan.md` section 12.

**Verdict:** every item below was assessed and passed:
- the chain test passed under `--gate` (2 passed, no skip);
- the Linux unit tests passed with no skip (5 passed), the `PORT_IN_USE` branch included;
- every post-check passed, and every Mac step passed.

Two qualifications are stated, not hidden:
- **The post-check script's first run crashed**, before it assessed anything: `paper1ctl` was not on
  `PATH` in a non-login SSH shell (`post-checks-run1-crashed.log`). By the researcher's rule that run
  assessed nothing. The script was rerun unchanged, with only `PATH=/opt/paper1-harness-venv/bin:$PATH`
  set, and printed PASS for all four checks. Each item was also checked by hand from the evidence files
  (column "by hand").
- Five observations (O1–O5 below) are not gate failures. O1 was a stale pin in the guide, now fixed.

| Item | Value |
|---|---|
| Pod | `rvxgavura4dcg7`, `cpu3g` 32 vCPU / 128 GB, Secure, EU-RO-1, 1.28 USD/h; template `iqohd78gsq` (`paper1-harness-2h`), image `…@sha256:66d430de…9c67` |
| Volume | network volume `xr9gn4nbu0`, 200 GB STANDARD at `/workspace` (fuse, `mfs#euro-3`) |
| Code under test | the image's `/opt/paper1` (release `f054e2a9…be2c`). `/workspace/t3` held `tests/` and the sign helper from commit `19c51db` (`t3-tests.tgz` `b55f1956…a22e`, `pod/p3-copy-venv.txt`). No `src` file was copied or edited |
| Timeline (UTC) | pod RUNNING 21:51:09; SSH up about 21:54; P2b–P5 21:54–21:58; T3 21:59:11–23:33:17 (qualify test 862 s, full chain 4781 s); unit tests, post-checks, Mac C8R6–C8R7 23:34–23:36; evidence packed 23:36; pod and volume deleted 23:37 |
| Cost | about 1 h 46 min of pod at 1.28 USD/h, about **2.3 USD**, plus a few cents of volume |
| Deletion | evidence archive `t9-2h-evidence.tgz`: SHA-256 `012e781f…7ff0`, matched on the pod and the Mac (`pod/remote-tar.txt`, `t9-2h-evidence.tgz.sha256`), kept off-repo at `~/paper1-results/t9-2h-2026-11-24/`. Then the pod and the volume were deleted; `list-pods` and `list-network-volumes` read back empty |
| SSH during preflight | none. The run script waited 30 s; the watcher's first connection was at 22:24Z or later (T+25 min), after the chain's preflight (`pod/watch.log`) |

## Per-item table

| Item | Result | By hand | Evidence |
|---|---|---|---|
| C3 soft / hard | **passed**: `nofile soft 1024 hard 524288` (hard ≥ 2304); run script has no `ulimit` | yes | `pod/p2b-c3-hardware.txt`, `run-t3.sh`, `shell-ulimit.txt` |
| `open_files_*` | **passed**: all 150 server starts record soft **65536**, hard 524288 (the harness raised the soft limit) | yes | `full-chain-startup-events.jsonl` (plus the qualify test's and the rehearsal's, counted in the archive) |
| Preflight | **passed**: `preflight_ok` true, no error or warning; `vcpu` 32, RAM 119.21 GB, vLLM 0.25.0, `/workspace` free disk, listeners, image digest all `ok`. Only `nvidia-smi` (incl. `foreign_gpu_pids`) and `vllm_cli_flags` are faked; that is read from the seam code, as in T9 on 2g | yes | `preflight-report.json`, `chain-logs/preflight.log` |
| D5 on the real vLLM | **passed**: A vs B differ in exactly `{vllm/v1/core/sched/scheduler.py, vllm/v1/request.py}` (24 files each); wrapper branches `real_python` 4, `fake_server` 80 | yes | `source-manifests.json`, `wrapper-calls.jsonl` |
| qualify | **passed** (the qualify test, 862 s, and the chain's own qualify) | junit | `junit.xml.gz`, `chain-logs/qualify.log` |
| mid-estimate fault | **passed** (asserted: reason printed, no server, port free) | junit | `chain-logs/estimate-fault.log` |
| estimate 7B and 3B | **passed**: both `RESOLVED`, λ̂_cap 12.325 rps (7B), 11.992 rps (3B) | yes | `capacity-*.json` |
| freeze | **passed** | junit | `chain-logs/freeze.log` |
| rehearsal: fresh budget, collect, stop-owned, verify, export, pilot unchanged, verify-copy on the pod | **passed**: all asserted; 4 of 4 rehearsal runs COMPLETE; `pilot-provenance/budget-usage.json` present; the rehearsal's own count starts at 0 and reached 115 s; `PER_AUTHORIZATION` | yes | `chain-logs/rehearsal-*.log`, `rehearsal-*.json` |
| export holds workload manifest + inventories | **passed**: `workload/manifest.json` and both measurement inventories, each equal to `manifest/export-inventory.json`; manifest SHA equals the freeze pin; no other `workload/` member | yes (`tar tf`) | `post-checks.json` → `rehearsal_export` |
| Mac verify-copy | **passed**: `COPY_VERIFIED`, `rehearsal: true`, 0 failed runs | yes | `mac/mac-c8r6-c8r7.txt`, `mac/copy-receipt-rehearsal-001.json` |
| Mac report / diagnostics (C8R7 as rewritten) | **passed**: release `f054e2a9…` `RELEASE-OK`, `release-check` true / 93; without `--rehearsal` rc 2 (`REHEARSAL_DATA_WITHOUT_FLAG`); with the repo's `release-assets-v2` rc 2 `ASSET_ROOT_NOT_CAMPAIGN_INVENTORY` (report and diagnostics); report `--rehearsal` rc 0 (PASS 30, FAIL 0, NOT_COMPUTED 4); diagnostics `--rehearsal` rc 0. The 4 NOT_COMPUTED are by design and the same as on 2g (M8 no repeat subset; SAMPLER_PAIR no LONG partner; M4 closed-loop run; M3 sampler-off run); none is a read error | yes | `mac/` |
| reduced pilot, 35 s on a measured request | **passed**: delays on `…RHO040…seed11-measurement-00000` and `…seed47-measurement-00000` (no `-warmup-`); no `TIMED_OUT`; boot ids equal | yes | `ttft-delay-*.json`, `pilot-campaign-ledger.json` |
| **SIGTERM** | **passed**: collect rc 143, `SIGNAL_TERMINATED (SIGTERM)` printed; no `server-*.pid`, port free; direct resume (no `stop-owned`); run 2 PARTIAL / `SIGNAL_TERMINATED`; run 1 kept as it was | yes | `chain-logs/pilot-collect-1.log`, `pilot-collect-2.log`, ledger |
| **3B run after the SIGTERM** | **passed**: `external3b-OPEN-DEV-3B-RHO075` COMPLETE (the run that failed W-1 on 2g) | yes | ledger |
| **SIGKILL → stop-owned → resume** | **passed**: collect rc −9; orphan present and port bound (asserted); `stop-owned` rc 0, `found_by: registry`, port free; resume: killed run PARTIAL / `previously_started_unclean_exit`, the other run COMPLETE | yes | `chain-logs/pilot-sigkill*.log`, ledger |
| **`PORT_IN_USE`** (Linux unit test, decision 2026-11-24) | **passed, not skipped**: `test_after_a_sigkill_stop_owned_cleans_up_and_the_next_start_proceeds`; its `PORT_IN_USE` assertion runs only when `platform.system() == "Linux"`, which it was. With it: both signal-mid-command cases (15, 1), the handler test and the port-holder test, 5 passed, 0 skipped | — | `unit-pytest.log`, `unit-junit.xml.gz`, `pod/unit-tests.txt` |
| **`/metrics` fault mid-collect** | **passed**: rc 2, `collect failed: HTTPError: HTTP Error 500` printed; afterwards no `server-*.pid`, no vLLM process, port 8000 free, registry empty, `stop-owned` rc 0 with nothing to stop (O3, O4) | yes | `chain-logs/pilot-fault.log`, `post-checks.json` → `no_orphan` |
| **W-e / W-1 per run** | **passed**: every run that finished its warm-up has `warmup_rule` naming W-1, `engine_warmth_gate` PASSED and window counts (table below); no missing share above 0.10 | yes | `post-checks.json` → `warmup`, `mac/report.json` → `warmup_per_token` |
| budget per stage | **passed**: `PER_AUTHORIZATION`; the pilot's three authorizations counted apart (3176 s, 836 s, 418 s); no stage refused on another's time | yes | `pilot-budget-usage.json` |
| lag, cgroup | **passed**: sleep p99 0.072 / 0.086 ms; dispatch lag p99 0.424 ms at 6 rps (limit 8.33), 0.272 ms at 12 rps (limit 5.00); `cpu.max` max | yes | `pod/p5-lag-before.txt` |
| weights, assets | **passed**: 20 GB in 35 s; `prepare-assets` 45 s, `verified`, `execution_ready` | yes | `pod/p4-*.txt` |

## W-1 window counts per run (first 50 / last 50 dispatched warm-up requests)

| Campaign | Run | Gate | Ratio | First window (per-token times / requests) | Last window | Missing share |
|---|---|---|---|---|---|---|
| pilot | `main7b-OPEN-DEV-RHO040-…-seed11` | PASSED | 0.992 | 50 / 50 | 50 / 50 | 0.00 |
| pilot | `external3b-OPEN-DEV-3B-RHO075-…-seed11` | PASSED | 0.997 | 50 / 50 | **49** / 50 | **0.01** |
| pilot | `main7b-OPEN-DEV-RHO040-…-seed47` | PASSED | 0.984 | 50 / 50 | 50 / 50 | 0.00 |
| rehearsal | `main7b-OPEN-DEV-RHO092-…-seed11` | PASSED | 0.981 | 50 / 50 | 50 / 50 | 0.00 |
| rehearsal | `main7b-OPEN-DEV-NOSAMPLER-RHO092-…-seed47` | PASSED | 0.997 | 50 / 50 | 50 / 50 | 0.00 |
| rehearsal | `main7b-PILOT-E6-BURST075-…-seed11` | PASSED | 0.987 | 50 / 50 | 50 / 50 | 0.00 |
| rehearsal | `external3b-CL-MIX1-3B-K04-…-seed11` | PASSED | 0.996 | 50 / 50 | 50 / 50 | 0.00 |

- The 3B run shows the T9-on-2g case again: one of 100 warm-up requests had no per-token time. Under
  W-1 it is measured (49 ≥ 10) and passes. On 2g it was refused.
- The other three pilot runs never finished a warm-up, so they have no counts. These are the
  SIGTERMed run, the SIGKILLed run and the `/metrics`-fault run. The script counts only the runs
  that wrote warm-up evidence.

## Observations (not gate failures)

- **O1, stale pin in the guide (fixed here).** C8R7's code line `C0_RELEASE=` still held 2g's
  `8ab788a6…`. The sweep of 2026-11-23 had changed the text around it but not the variable. Following
  the guide on the pilot day would not print `RELEASE-OK`, so the report would not run. The rule
  works, but it is a false stop. On the Mac I used `f054e2a9…`, and the guide line is now corrected
  in the same commit. No other full digest in the guide is stale. The sign-helper pin `ab8eeefa…`
  matches the file.
- **O2, a resume ends with rc 2 when any run is PARTIAL.** Both resumes printed `collect refused:
  CAMPAIGN_NOT_COMPLETE: final campaign state PARTIAL`, after running every remaining run. This is
  intended: a PARTIAL run is never rerun, so the campaign is not COMPLETE. The test asserts the
  statuses, not the rc. The guide should say that rc 2 with this message after a resume is expected,
  and that the ledger is what to read.
- **O3, the `/metrics`-fault run stays `STARTED / in_progress` in the ledger.** The SIGTERM path (D-1)
  records PARTIAL at once, but a generic exception does not. The next resume would record it as PARTIAL
  / `previously_started_unclean_exit` and never rerun it, so no data is lost or duplicated. This is
  recorded for the researcher's decision; nothing was changed.
- **O4, misleading message.** On the `/metrics` fault, collect printed `server stop on exit failed:
  DrainFailureError …`. The server was in fact stopped: `drain_and_stop` stops it anyway, then raises
  the drain failure. Process, PID file, registry entry and port were all gone. The wording could make
  an operator think a server survived. Running `stop-owned` (the guide's next step) is harmless either
  way.
- **O5, post-check script defect.** `t9_post_checks.py` calls `paper1ctl` by name. It should use the
  harness venv's path. This is test code; it needs a one-line fix before reuse.

## Not covered here

- Real GPU behaviour: vLLM is the fake server except for the 4 `real_python` D5 calls.
- `nvidia-smi` and `vllm_cli_flags` are faked.
- The A100's local volume: here `/workspace` is a network volume.
- The A100's `ulimit`: this pod's hard limit was 524288, on 2g's pod 1048576.
