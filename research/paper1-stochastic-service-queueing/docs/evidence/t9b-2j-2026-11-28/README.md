# T9b on image 2j (2026-11-28): benchmarks on both disks done; the three scenarios did not run (my basetemp choice)

**Approval.** The researcher wrote "duyệt t9b" in chat on 2026-11-28, after N7. The run followed sheet §15.

**Verdict: partly done, not green.**
- **Step 1 is complete on real Linux, on both disks.** It is the main new evidence. It confirms N1 and N7 on a pod.
- **The in-process forced-error test passed** on Linux. It failed in T9 on 2j.
- **The three estimate scenarios did not run.** The production preflight refused their campaign: `WORKSPACE_DISK_PROBE_FAILED, INSUFFICIENT_FREE_DISK`.
  - Cause: my sheet §15 put `--basetemp` on the container disk (`/root`, 80 GB).
  - The preflight requires the campaign directory on the persistent `/workspace` mount (same device; `src/paper1/nvidia_qualification.py:486-550`), with enough free space.
  - The Mac dry-run covered only step 1, so it did not catch this.
- Per the sheet, no rerun.

| Item | Value |
|---|---|
| Pod | `79ov18c369sxde`, **`cpu3m` 16 vCPU / 128 GB**, Secure, EU-RO-1, 0.88 USD/h, template `sy54lcl3fo`. Pull digest `4def3ac2…` (pod log). cgroup v2, `cpu.max` unlimited, memory 128 000 000 000 B. Host load average 22–53 |
| Why not `cpu3g` 32 vCPU as in §15 | Refused for capacity, twice in EUR-IS-1 and once in EU-CZ-1. `cpu3m` 32 was also refused in both. Two empty volumes I made there were deleted at once. `cpu3m` 16 meets the release minimum (16 vCPU, 64 GB) |
| Volume | `j1wbh3r45n`, 200 GB STANDARD, `mfs#euro-3.runpod.net` (fuse), 489 TB free |
| Timeline (UTC) | Pod 12:21:30. Container 12:24:30. P2b–P5 12:25–12:30. Run 12:30:13–12:42:26: step 1 12:30–12:41, scenario file 12:41–12:42. Wrap-up packed 12:42:44 |
| Copy | I did not copy in time: my progress watch fell silent. The wrap-up therefore stopped the container at 13:42:45 (`kill 1`, as designed). At 14:27 the pod still answered SSH. The packed files and a step-1 tarball were copied and matched (`pod/remote-sha.txt`, `pod/sha256-mac.txt`). Then pod and volume were deleted; `list-pods` and `list-network-volumes` read back empty |
| Cost | Balance 50.51 → 48.62 USD (`get-balance`): **1.89 USD**, including the about 1 h 45 min the pod stayed up after the run |
| Pre-run | `nofile` 1024/524288. Release `044b1fd7`. No `/paper1-local-runner`. `RUNPOD_*` in PID 1: 0. `T3_LOCAL_FAKE_HARDWARE=<unset>`. Weights 20 GB in 35 s. `REVISION` `0ea063dd…` / `702c40b8…`. `prepare-assets` rc 0, `execution_ready`. Lag probe p99 0.53 ms at 6 rps, 0.40 ms at 12 rps |

## Step 1 (verified by running): `step1/`

Tool versions are those of commit `f086e52` (`scripts/tests-commit.txt`, bundle `1519a683…`).

| | Network volume (`/workspace`, MooseFS fuse) | Container disk (`/`, overlay) |
|---|---|---|
| persist() median / p90 / p99 / max | **47.6 / 68.1 / 99.2 / 106.3 ms** | 0.19 / 0.23 / 0.39 / 0.46 ms |
| Persist bound | **10.5 req/s** | 2 621 req/s |
| Client closed loop, 32 tokens | 890 req/s, 28 500 chunks/s | 885 req/s |
| Client closed loop, 1 024 tokens | 199 req/s, 203 000 chunks/s | 199 req/s, 204 000 chunks/s |
| Client open loop, highest OK rate, 32 / 1 024 tokens | 512 / 128 req/s | 512 / 128 req/s |
| **Harness ceiling** (min of the two) | **10.5 req/s** | 128–885 req/s |

**N7 send-path tool**: production `collect`, lead gate, 3 runs × 110 requests, no added delay.

| Disk | Rate | persist median / p99 | Late at gate | Hand-over→gate p99 / max | Dispatch lag median / p99 / max |
|---|---|---|---|---|---|
| Network volume | 4.6 req/s | 45 / 84 ms | **2** | 173 / 216 ms | 0.04 / **36.9** / 91.6 ms |
| Network volume | 4.3 req/s | 50 / 90 ms | **1** | 171 / 183 ms | 0.04 / 0.10 / 23.6 ms |
| Network volume | 6.7 req/s | 42 / 98 ms | **36 of 110** | 198 / 218 ms | 0.04 / **467** / 467 ms |
| Container disk | 4.3–6.7 req/s | 1.2–1.3 / 1.7 ms | 0 | 2.8–3.6 / 2.9–3.9 ms | 0.03 / 0.06–0.11 / 0.13–0.18 ms |

## Other results (`pod/junit.xml`, `pod/pytest.log.gz`)

- **`test_forced_error_rate_is_unresolved_through_the_real_runtime`: passed** (4.3 s). It sized its service time from the measured ceiling (N3), with its campaign on the container disk.
- **The seven scenario-file unit tests: passed.**
- **UNRESOLVED:** error at setup (the qualify fixture's preflight).
- **DISAGREE and PROBE_TIMEOUT:** failed at once; they depend on that fixture. Not run.
- **T6 (`pod/server-stop-tally.json`):** every launched server reached `finally_end`; no stale pid file.
- **Prompt scan of the packed files:** none.

## What this means (inferred)

**1. N7 holds on a real pod.**
- With a network-volume campaign directory, sends leave late at the rates of the pilot.
- At about 4.5 req/s it is occasional (lag p99 up to 37 ms, max 92 ms). At 6.7 req/s it is massive.
- The same harness on the container disk is on time.

**2. The campaign directory cannot simply move to the container disk.**
- The production preflight requires it on the persistent `/workspace` mount.
- On Runpod Secure, `/workspace` was MooseFS in every pod so far, including rental 1's pod volume (189 153 GB free).
- So the "choose the storage type" option in L1 / guide C4b is, under the present code, a choice between Runpod storage tiers for `/workspace`, not "use the local disk".
  - Untested: `HIGH_PERFORMANCE` network volumes.
  - A pod without a network volume gets a pod volume, which was also MooseFS in rental 1.

**3. D4 looks necessary before pilot 2, not conditional.** D4 takes persist() off the per-request send path. It is Category B: a note, the reviewer, then the researcher's signature.
- Alternative for the researcher: accept the risk, and stop on L1(d) when the pod's disk is slow. Rental 1 happened to be fast enough (lag p99 2.4–4.9 ms).

**4. The scenarios still need a Linux run.**
- Their campaign must be on `/workspace`; the N3 sizing then sets the service time from the about 10 req/s ceiling.
- That makes them slower: service about 3.2 s instead of 1.2 s, so roughly 2–3 × the earlier about 50 min.
- Sheet §15 is corrected below. A new run needs new caps and the researcher's approval.
