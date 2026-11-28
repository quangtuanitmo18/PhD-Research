# T9 on image 2j (2026-11-27/28): the full chain passed; the three estimate scenarios failed on a client throughput limit

The run used a Runpod CPU pod after the researcher approved the push and T9 ("duyệt cả 2"). It followed the CPU-pod sheet section 14: checkpoint at 6.6 h, hard cap 10 h, must-show list T1–T6. Image `tuanquang1811/paper1-nvidia-harness@sha256:4def3ac2…a53ad`, release `044b1fd7…2eeb`.

**Verdict: not green.**
- **The full chain passed under `--gate`.** It is the first full run of the v4 estimate path on real Linux.
- **The three estimate scenarios failed**, as did the in-process forced-error test.
- **Cause, shown in the traces:** the closed-loop client on this pod sustains only about 8 requests/s. The scenarios are designed at about 13 rps, so the server never holds k = 16 running, and the reason codes are not the designed ones.
- No rerun, per the sheet.

| Item | Value |
|---|---|
| Pod | `dqq3agwmzcf7qw`, `cpu3g` 32 vCPU / 128 GB, Secure, EU-RO-1, 1.28 USD/h, template `sy54lcl3fo`. The pull log printed digest `4def3ac2…` |
| First pod | `4uf7cd2kwm6ctf` went EXITED before its container ran. Runpod's log API was timing out at the time. Deleted on the researcher's word; a few cents |
| Volume | `9ckh1bfrlo`, 200 GB STANDARD |
| Host | **cgroup v1**, unlike the earlier T9 pods (v2): CPU quota -1, memory limit 128 GB. Host load average 65–70 on 32 vCPU from other tenants; our processes were near 0 % CPU |
| Code under test | The image's `/opt/paper1`. `/workspace/t3` came from `t3-tests.tgz` `7088422a…`, commit `ce4cef9` (tests, analysis, configs, sign helper) |
| Timeline (UTC) | Pod 20:20:01. Container 20:23:56. P2b–P5 20:24–20:31. T3 20:32:13–00:59:49 (4 h 28 min). Pod-side wrap-up 01:00:16–01:00:54. Copied and SHA-matched 01:02. Pod and volume deleted 01:03 |
| Cost | Balance 56.98 → 50.58 USD (`get-balance`): **6.40 USD**, both pods included |
| Evidence | `t9-2j-evidence.tgz` `13b19833…` and `t9-2j-traces.tgz` `97b13c0c…` (the capacity-cl JSON files and admission traces; `"prompt_text_stored": false`, no prompt text). Both matched on the pod and the Mac (`pod/remote-tar.txt`, `pod/sha256-mac.txt`). Kept at `~/paper1-results/t9-2j-2026-11-28/`. `list-pods` and `list-network-volumes` read back empty |

## Pre-run (all passed)

**C3 and resources:**
- `nofile` soft 1024, hard 1048576.
- 32 vCPU, release `044b1fd7`, `/workspace` on its own fuse mount.
- `T3_LOCAL_FAKE_HARDWARE=<unset>` (`t3-env.txt`).

**Assets:**
- Weights 20 GB in 30 s.
- `REVISION` digests `0ea063dd…` (7B) and `702c40b8…` (3B).
- `prepare-assets` rc 0 in 113 s: `verified`, `execution_ready`.

**Lag and probes:**
- Dispatch lag p99 0.642 ms at 6 rps (limit 8.33) and 0.662 ms at 12 rps (limit 5.00).
- The four Linux probe groups of `test_nvidia_preflight_pass2d` (cgroup accounting, disk, sockets, mounts) passed on cgroup v1: 9 tests.

## T1: the three Linux-only T3 tests (`junit.xml.gz`, `pytest.log.gz`; rc 1, 4 failed, 9 passed)

| Test | Result | Time |
|---|---|---|
| `test_production_qualify_on_the_fake_engine` | passed | 1 103 s |
| **`test_full_rental_day_chain_on_linux`** | **passed** | 10 976 s |
| `test_estimate_unresolved_on_a_forced_error_rate` | **failed**: reason `TRACE_UNREPLAYABLE: no completions between the skipped completions and the final drop below k` where `COMPLETION_RATIO_BELOW_099` is expected (completion ratio 0.950) | 2 005 s |
| `test_estimate_replicates_disagree_when_replicate_2_is_slower` | **failed**: UNRESOLVED `D16_BELOW_TARGET`, D16 = 1 and 2 | 995 s |
| `test_estimate_stops_on_a_check_probe_timeout` | **failed**: capacity UNRESOLVED, so the check probe was never reached | 852 s |
| `test_forced_error_rate_is_unresolved_through_the_real_runtime` (in-process) | **failed**: `TRACE_UNREPLAYABLE: the running count never reaches k=16`. It passed on the Mac and in the 2j container | 106 s |
| The seven scenario-file unit tests | passed | — |

**Full chain** (`chain-logs/`, `timings.json`). Stages and their times:

| Stage | Time | Result |
|---|---|---|
| qualify | 1 058 s | passed |
| mid-estimate `/metrics` fault | 658 s | rc 2 as expected; no stale pid this time |
| estimate | about 6 522 s | rc 0 |
| freeze | 213 s | passed |
| rehearsal | 487 s | collect, stop-owned, verify, export, verify-copy |
| reduced pilot | 437 s | passed |
| SIGKILL, then `stop-owned`, then resume | 692 s | passed |
| E1 runs | 198 s | passed |

## T2: cap on the wire

- The chain asserts it: `chain-logs/cap-on-the-wire.json` lists 13 runs checked and no problem.
- The post-check `PASS R3 cap on the wire (MIX1 NATURAL_EOS 1024 without min_tokens; E1 fixed pairs)` agrees.

## T3: estimate duration and replicate differences

**Duration:**
- The estimate command took **about 6 522 s**: `estimate_s` 7 180.7 minus `estimate_fault_s` 658.5. The chain timer starts before the fault step.
- That is **60 % of the 10 800 s command timeout**, exactly at the reviewer's 60 % line, and 45 % of the 14 400 s stage limit.

**Replicate differences (`replicate-diffs.txt`):**

| Model | λ̂_cap | Replicate μ̂(16) | Relative difference |
|---|---|---|---|
| 7B (chain) | 3.043 rps | 3.068 / 3.018 | **1.66 %** |
| 3B (chain) | 3.029 rps | — | **0.91 %** |

- Both RESOLVED with D16 = 1 600, and both below the 3 % resize line. The fake engine did not disagree by chance in this run.
- The scenario runs did not resolve, so they give no replicate difference.

## T4: Linux unit tests, post-checks, Mac side

- **Unit tests: 5 passed, 0 skipped.** Signal mid-command 15 and 1; SIGKILL then `stop-owned`, with `PORT_IN_USE`; handler raises once; port holder found without a registry.
- **Post-checks: all PASS.** No orphan, port free, stop-owned rc 0; W-1 counts for every run; `warmup_rule` W-1; R3 wire cap; rehearsal export holds the workload manifest and inventories chained to the freeze pin.
- **Mac steps C8R6–C8R7: NOT RUN (my omission).** The pod-side pack took the rehearsal logs and JSON, not the rehearsal export tar, and the pod was deleted before this was noticed. The chain itself ran verify-copy on the pod (`rehearsal-verify-copy.log`). The Mac-side report and diagnostics on this export are not covered.

## T5: findings (steps or states outside the guide)

- **F1 (client throughput, blocks the scenarios).** See the diagnosis below.
- **F2 (Runpod).** The first pod went EXITED before its container ran, while the log API timed out. A second pod on another host ran.
- **F3 (A4 guard).** On this pod, PID 1's environment holds no `RUNPOD_*` variable, so the seam's pod guard would **not** detect it. This run was unaffected: the variable was unset and `t3-env.txt` records it. The guard needs another marker.
- **F4 (host).** cgroup v1; load average 65–70 from other tenants. The probes passed, but the client limit below may depend on it.
- **F5 (procedure).** No direct SSH address came through the API for the first pod. On the second, the API gave it after the container started.
- **F6 (procedure, mine).** The rehearsal export was not copied before deletion (T4).

## T6: fake-server stop log

`server-stop-tally.json`:
- **229 servers launched; 229 received a terminating signal and reached `finally_end`.**
- 0 not finished, **0 stale pid files.**
- The two anomalies of the first local 2j run did not occur.

## Diagnosis of F1 (from the traces and client observations; `diag/`)

**Running count at the engine, as time shares** (`diag/trace-diag.txt`):

| Trace | Time shares | Share at 16 |
|---|---|---|
| Chain 7B rep 1 (service about 5.4 s) | 16: 0.62, 15: 0.27, 14: 0.08 | 0.62 |
| Scenario UNRESOLVED (service about 1.2 s) | mostly 8–11 | 0.001 |
| Scenario DISAGREE | mostly 7–10 | 0.001 |
| Scenario PROBE | mostly 9–11 | 0.002 |
| In-process forced-error test (service about 76 ms) | 0–2 | 0 |

**Other measurements:**
- Queue to schedule: median 0.2 ms. The server schedules at once.
- The client's own in-flight count shows the same profile: the scenario holds about 10, never 16.
- The client's per-request time matches the server's (scenario: send to completion 1.35–1.41 s for about 870 tokens).
- So the gap is between a completion and the same slot's next send.
- From occupancy: 16 × S/(S + d), with about 10 in flight at S ≈ 1.35 s. That puts the client's closed-loop throughput at **about 7–8 requests/s on this pod**.

**Interpretation:**
- The chain needs about 3 rps and is unaffected.
- The scenarios were designed at about 13 rps, inside the A100-like 10–15 rps range; the comment in `chain.py`, `SCENARIO_SERVICE_TIME_ENV`, says so. That demand is above what the client can sustain here.
- On the Mac the client is faster, so UNRESOLVED passed there.

**Where the per-request client cost comes from: not determined.** It may be Python work per completion, made worse by the loaded host.

**Consequence for real runs (inferred):**
- If a real engine's capacity at k = 16 is above the client's limit, the qualification cannot reach D16 = 1 600 within its attempt budget. It ends UNRESOLVED instead of giving a client-bound λ̂_cap. That is safe, but it would stop a pilot.
- Rental 1 measured 7B at about 3.7 rps and 3B at about 6.0 rps, both below 7–8 rps but 3B not by much. The client limit on an A100 host is unknown.

**Not done:**
- No client-only throughput benchmark was run.
- No fix was made.
