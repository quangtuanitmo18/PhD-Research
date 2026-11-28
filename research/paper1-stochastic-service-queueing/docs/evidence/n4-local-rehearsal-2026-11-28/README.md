# N4 (reviewer ruling 2026-11-28): Mac C8R6–C8R7 on an export from the local faked-hardware chain in image 2j — SMOKE RESULT

**Label: smoke.**
- The export comes from the full T3 chain, run on the Mac in the 2j image under Docker Desktop: amd64 emulation, `T3_LOCAL_FAKE_HARDWARE=1`, with the `/paper1-local-runner` marker mounted (N6).
- It is not T9 evidence and not NVIDIA evidence. Its timing (M4, overheads) says nothing about a pod.

**Verdict: the Mac-side C8R6–C8R7 steps work end to end on a 2j export.**
- `verify-copy`, the release check, both refusals and diagnostics behave as the guide says.
- The report runs. It returns rc 1 with one blocking FAIL: M4 on one run, under emulation (below).

## The chain (`run-local.sh`; tests from `f086e52`, bundle `4d2f34c9…`)

- Image `sha256:ac6dee7a…cb9cb` (2j, loaded locally). Assets from `~/paper1-builds/assets-044b1fd7` (receipt `FULL_WEIGHTS_READY`, release `044b1fd7`), mounted read-only.
- **Attempt 1** (10:26–10:54Z): failed at qualify with `CB_OVERHEAD_EXCEEDED_main7b_burst32` (C/B makespan 1.17). This is the emulation failure seen in the earlier local 2j run. `attempt1/`.
- **Attempt 2** (from 10:58Z):
  - qualify passed;
  - the mid-estimate `/metrics` fault gave the expected refusal;
  - estimate rc 0, freeze rc 0;
  - rehearsal collect, stop, verify, export and in-container verify-copy all rc 0 (14:40Z).
  - The Mac probably slept for part of this, which suspends Docker's VM.
  - After the rehearsal, the reduced-pilot collect refused to run: `clock session changed across restart ('linux_btime:1795862326' -> 'linux_btime:1795868328'); failing closed because uncheckpointed elapsed time cannot be verified`. The chain ended rc 1 after 2 h 06 min (`attempt2/`).
  - Cause (inferred): the Mac slept. Docker's VM then reported a different boot time, and the harness's clock-session guard failed closed, as designed.
  - It concerns the chain steps after the export, not N4. The reduced pilot, SIGKILL and E1 steps were covered on the pod in T9 on 2j.

## C8R6 (verified by running)

- Archive copied to `~/paper1-results/rehearsal/n4-local-2026-11-28/rehearsal-001/`. That is a subfolder, so rental 1's `rehearsal-001` is untouched.
- SHA-256 `ddfd5850…3d2f75` equals the export's `SHA256SUMS` (`tar-sha256-mac.txt`).
- `verify-copy`: rc 0, `"state": "COPY_VERIFIED"`, `"rehearsal": true`, `source_campaign_state` `CAPTURE_COMPLETE` (`copy-receipt-rehearsal-001.json`).

## C8R7 (verified by running; `c8r7.txt`)

| Step | Result |
|---|---|
| `RELEASE-OK` (`044b1fd7…`), `release-check` | yes; `descriptor_verified: true`, `verified_file_count: 98` |
| `workload/manifest.json` and both measurement inventories in the export | present |
| Report without `--rehearsal` | rc 2, as required |
| Report with the repo's asset root | rc 2, `ASSET_ROOT_NOT_CAMPAIGN_INVENTORY`, as required |
| Report `--rehearsal` | **rc 1**: 34 rows, 29 PASS, 4 NOT_COMPUTED, **1 FAIL (blocking)** (`report.json`) |
| Diagnostics `--rehearsal` | rc 0 (`diagnostics.json`) |

**The FAIL.**
- `nvidia-campaign-v4-pilot-main7b-OPEN-DEV-RHO092-NATURAL_EOS-seed11:M4`: p99 generator lag 5.889 ms against a limit of 5 ms.
- It is 22 requests, so the p99 is the maximum: one late send decides it. The other open-loop runs passed M4 (p99 1.1 and 1.7 ms).
- Under amd64 emulation, with the campaign on a Docker bind mount, this is expected noise. The report flagged it correctly as blocking: "fix the generator before DEV".

**The four NOT_COMPUTED, all non-blocking and by design:**
- M4 on a closed-loop run;
- M3 on the sampler-off run;
- M8 (the rehearsal asset tree has no repeat subset);
- SAMPLER_PAIR (the rehearsal has no OPEN-DEV-LONG run).

**Prompt text:** none in `report.json` or `diagnostics.json` (grep for `"prompt`: 0).
