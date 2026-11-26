# T9 on image 2g (CPU pod), 2026-11-23: RED, with one production defect and one W-e defect found

**Verdict: T9 is NOT green. No A100 rental.**

`test_production_qualify_on_the_fake_engine` passed. `test_full_rental_day_chain_on_linux` failed at
line 192: the reduced pilot's resume, after the SIGTERM, was refused with `PORT_IN_USE`.

The chain ran further than ever before. Everything up to and including the rehearsal passed:
- the mid-estimate fault, estimate 7B and 3B, freeze;
- rehearsal init with a fresh budget, collect, stop-owned, verify, export, verify-copy.

A by-hand diagnostic (`stage5b_diag.py`, not a gate result) then covered the rest of stage 5. It
found:
- **D-1 (production, Category A):** `collect` does not stop its vLLM server on SIGTERM.
- **W-1 (W-e implementation, Category B):** a warm 3B engine was refused as
  `WARMUP_ENGINE_WARMTH_UNMEASURABLE`, with 99 of 100 per-token times.
- **G-1 (guide):** C8R7's asset root is wrong, so report and diagnostics crash when it is followed.

## Setup and cost

| Item | Value |
|---|---|
| Pod | `nx6hy19txjn8wa`, Runpod `cpu3g` 32 vCPU / 128 GB, Secure, EU-RO-1, 1.28 USD/h; template `iqohd78gsq` (`paper1-harness-2g`), image `…@sha256:478acd92…2a85` |
| First pod | `b7kn36gfm6un2i`, same create body: its container never started (`runtime` null, no port 22) for 18 min, and the Runpod log and REST APIs timed out. Deleted on the researcher's word ("Xoá pod, thử lại") at 13:10Z. The second pod pulled the image within seconds. Cause not established |
| Volume | network volume `fttyvibsgv`, 200 GB STANDARD at `/workspace` |
| Code under test | the image's `/opt/paper1` (release `8ab788a6…`, build code `bea2f0bd…`). `/workspace/t3` held `tests/` and the sign helper from commit `f7e14f7` (`t3-tests.tgz` `004325c2…`, `p3-copy-venv.txt`). No `src` file was copied or edited |
| Timeline (UTC) | first pod 12:52–13:10; second pod created 13:10; T3 13:24:16–14:49:52 (qualify test about 15 min, full chain about 70 min); diagnostic 14:56–15:05; evidence packed 15:07; pod and volume deleted about 15:09 |
| Cost | about 2 h 17 min of pods in all, about 2.9 USD |
| Deletion | evidence archive `t9-2g-evidence.tgz`: SHA-256 `8ef19685…d7f6`, matched on pod and Mac, kept off-repo at `~/paper1-results/t9-2g-2026-11-23/`. Then the pod and the volume were deleted; `list-pods` and `list-network-volumes` read back empty |
| SSH | the first connection was often closed at once ("Connection closed"); the retry worked. Recorded; no effect on the tests seen |

## Coverage list (CPU-pod sheet §10): each item

| Item | Result | Evidence |
|---|---|---|
| C3 soft / hard | **passed**: `nofile soft 1024 hard 1048576` (hard ≥ 2304); run script has no `ulimit` | `p2b-c3-hardware.txt.gz`, `run-t3.sh`, `shell-ulimit.txt` |
| `open_files_*` | **passed**: all 148 server starts (both tests and the diagnostic) record soft **65536**, hard 1048576; the harness raised the soft limit itself | `full-chain-startup-events.jsonl` |
| Preflight, only `nvidia-smi` and `vllm_cli_flags` faked | **passed**: `preflight_ok` true, no error or warning; every other probe `ok` (vCPU 32, RAM 119.21 GB, free disk, vLLM 0.25.0, listeners). That the seam fakes only those two is read from the seam code, not shown in the report | `preflight-report.json`, `chain-logs/preflight.log` |
| D5 on the real vLLM | **passed**: A vs B differ in exactly `{vllm/v1/core/sched/scheduler.py, vllm/v1/request.py}`; wrapper branches `real_python` 4, `fake_server` 78 | `source-manifests.json`, `wrapper-calls.jsonl` |
| qualify | **passed** (the qualify test, and the chain's own qualify) | `junit.xml.gz`, `chain-logs/qualify.log` |
| mid-estimate fault | **passed**: rc 2, `estimate failed: HTTPError: HTTP Error 500` printed; no server left, port free (the test asserts both, then ran on) | `chain-logs/estimate-fault.log` |
| estimate 7B and 3B | **passed**: both `RESOLVED`, λ̂_cap 12.325 rps (7B) and 12.0 rps (3B) | `capacity-*.json` |
| freeze | **passed** | `chain-logs/freeze.log` |
| rehearsal init, fresh budget | **passed**: `manifest/pilot-provenance/` holds the pilot's `budget-usage.json` (3703 s); the rehearsal's own record starts at 0 and reached 114 s; `budget_scope` `PER_AUTHORIZATION` | `rehearsal-budget-usage.json`, `rehearsal-pilot-provenance-budget-usage.json` |
| rehearsal collect, stop-owned, verify, export | **passed**: all rc 0; stop-owned `port_free: true`, nothing left; archive `99c8586a…a818` | `chain-logs/rehearsal-*.log` |
| verify-copy under `~/paper1-results/rehearsal/` (pod) | **passed** | `chain-logs/rehearsal-verify-copy.log` |
| verify-copy on the Mac | **passed** at `~/paper1-results/rehearsal/t9-2g-2026-11-23/`: `COPY_VERIFIED`, `rehearsal: true`, 4 runs complete, 0 failed. A first try under another path was refused, as designed (`mac/mac-steps-1-wrong-path.txt`) | `mac/mac-verify-copy.txt` |
| report and diagnostics on the Mac | **failed as the guide is written (G-1)**, **passed** with the campaign's own inventory: see G-1 | `mac/` |
| W-e gate outcome per run | rehearsal 4/4 **PASSED** (ratio 0.981–0.997); pilot run 1 PASSED (0.992); pilot 3B run **UNMEASURABLE** (W-1) | `mac/rehearsal-we-per-run.txt`, `stage5b-result.json`, `pilot-3b-warmup-unmeasurable-failure-artifact.json` |
| reduced pilot, 35 s on a measured request | **passed** (diagnostic): the delay landed on `…RHO040…-measurement-00000`; no `TIMED_OUT` in any bundle; boot ids equal | `stage5b-result.json` |
| SIGTERM and resume | **failed (D-1)**: SIGTERM left the server; resume refused | `chain-logs/pilot-collect-1.log.gz`, `chain-logs/pilot-collect-2.log`, `full-run-pytest.log.gz` |
| `/metrics` fault mid-collect, no orphan, stop-owned rc | **passed** (diagnostic): rc 2 with `collect failed: HTTPError: HTTP Error 500` printed; no vLLM process left; port free; `stop-owned` then rc 0, nothing to stop | `chain-logs/diag-pilot-fault.log`, `chain-logs/diag-stop-owned-2.log` |
| budget per stage | **passed**: no stage refused on another authorization's time; the 3B failure artifact shows three authorizations counted apart | `pilot-3b-warmup-unmeasurable-failure-artifact.json` |
| lag, cgroup | **passed**: sleep p99 0.107 / 0.133 ms; dispatch lag p99 0.883 ms at 6 rps (limit 8.33), 0.461 ms at 12 rps (limit 5.00); `cpu.max` max, `nr_throttled` 0 | `p5-lag-before.txt`, `p2b-c3-hardware.txt.gz` |
| weights, assets | **passed**: 20 GB in 54 s; `prepare-assets` 67 s, `verified`, `execution_ready` | `p4-*.txt` |

## D-1: `collect` leaves its vLLM server running on SIGTERM (production; Category A)

- The test sent SIGTERM to `paper1ctl collect` after run 1 was COMPLETE and run 2 STARTED. Collect
  ended with rc −15 (`chain-logs/pilot-collect-1.log.gz`).
- Its server (`main7b-C`, pid 48139, own process group) survived and was re-parented to pid 1. It
  was still listening on 127.0.0.1:8000 and was still in `manifest/lifecycle-servers.json`.
- The resume was refused (`pilot-collect-2.log`): `PORT_IN_USE: port 8000 is held by pid(s) [48139];
  not starting external3b-C (run paper1ctl stop-owned)`. The pre-spawn check works as intended.
- Cause, from the code: `collect` installs no SIGTERM handler. Python's default action ends the process
  without running `finally`, so the server stop never runs. The server is in its own process group,
  so the signal does not reach it.
- **What works:** `stop-owned` found the orphan through the registry and stopped it, with rc 0 and the
  port free (`diag-stop-owned-1.log`, `found_by: registry`). This is the D3 fix of the 2f rerun,
  shown on a real orphan.
- The guide already runs `stop-owned` before any resume, so following the guide is safe. But a SIGTERM
  (an operator's kill, a tmux kill) leaves a GPU-holding server until someone runs `stop-owned`. The
  chain test expects the resume to work right after the SIGTERM.

## W-1: a warm engine refused as UNMEASURABLE (W-e implementation note; Category B)

- Pilot run `external3b-OPEN-DEV-3B-RHO075` (in the resume of the diagnostic): 100 of 100 warm-up
  requests completed, with no timeout or failure.
- Window 0: median per-token time 10.127 ms over 50 values. Window 1: 10.104 ms over **49** values.
  The engine was plainly warm (ratio about 1.00).
- The run was still refused, `WARMUP_ENGINE_WARMTH_UNMEASURABLE: fewer than 100 per-token times`, and
  marked FAILED. The campaign stopped there (`CAMPAIGN_NOT_COMPLETE`).
- Cause: the implementation note (appended to the signed W-e note) requires at least 100 per-token
  times. The pilot's `warmup_min` is exactly 100, so the rule needs every warm-up request to have one.
  A request with fewer than 2 output tokens, or with no decode time, has none.
- The signed rule itself compares medians of the first and last 50-window. Its simulation defined
  S/N for every request.
- On real models a natural EOS at 1 token is rare but not impossible. Over many runs this
  implementation would mark warm engines as failed.
- A change is a threshold change, so it needs a signed amendment first (see "Decisions needed").

## G-1: guide C8R7 points the Mac report at the wrong inventory (guide; no code change)

- C8R7 runs `measurement_report_v4` and `diagnostics_v4` with
  `--asset-root environment/nvidia/release-assets-v2`.
- That inventory holds the `nvidia-campaign-v4-main-…` runs only (38 closed, 71 open). The pilot
  campaign's run ids are not in it, and `--rehearsal` crashed with `ValueError: … not in the
  measurement inventory`, rc 1 (`mac/mac-report-diagnostics.txt`).
- The tests use the campaign's own `workload/` tree (built by `init-campaign` on the pod), and the
  export does not carry it.
- With `manifest.json` and the two measurement inventories of that tree copied to the Mac
  (`--asset-root <copy>`; `mac/mac-report-diagnostics-workload-root.txt`):
  - `measurement_report_v4 --rehearsal`: rc 0, `PASS 30, FAIL 0, NOT_COMPUTED 4, blocking_failures 0`;
  - `diagnostics_v4 --rehearsal`: rc 0;
  - both without `--rehearsal`: rc 2, `REHEARSAL_DATA_WITHOUT_FLAG`.
- The loader verifies the two inventories' SHA-256 against that `manifest.json` (`_load_inventory`).
  The copy is therefore checked against the campaign's own manifest, but not yet against the release.
- The same asset root is likely wrong in the pilot's C12/C13 report steps. Not checked.

## Not covered in this run

- The full chain test as a gate after the resume: its later assertions ran only in the diagnostic.
- The pilot runs after the 3B run, and the switch back to 7B. The campaign stopped at W-1.
- `/metrics` fault: run `main7b-CL-MIX1-K01` stays `STARTED` in the ledger after the fault exit.
  The test does not check this; `resolve-unconfirmed-stop` was not run.

## Decisions needed before the next T9

1. **D-1:** whether `collect` stops its own server on SIGTERM (a handler that runs the normal stop
   path and exits), or the resume cleans up servers in the registry, or the procedure stays
   "`stop-owned` before any resume" and the chain test is changed to do that.
2. **W-1 (Category B, needs a signed amendment):** the measurability rule. For example: at least 10
   per-token times within each of the first and the last 50 dispatched requests, with no total of
   100.
3. **G-1:** the guide's report and diagnostics use the campaign's own `workload/` inventory copied
   from the pod, and that copy is checked against the release.
- Verbatim logs with trailing whitespace are stored gzipped (`*.gz`), unedited.
