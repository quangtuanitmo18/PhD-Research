# T9 on a CPU pod, 2026-11-22: partial run (estimate main7b passed); one src defect found

**Verdict: T9 is NOT green.** It found one production defect: EMFILE in estimate at the container's
open-file soft limit of 1024. The fix is approved (Category A) and implemented in the commit that adds
this README. The chain reached estimate:
- main7b capacity RESOLVED and DEADLINE-CAL completed;
- external3b was in progress when the pod was deleted as instructed;
- freeze, rehearsal and the reduced pilot were not reached.

T9 must be rerun on image 2f, to the end of the chain, before any A100 rental.

## Setup

| Item | Value |
|---|---|
| Pod | Runpod CPU pod `49q66dltqy4f2l`, 32 vCPU. Persistent mounts are disallowed on CPU pods, so a 200 GB network volume `020hhv6iuo` was mounted at `/workspace` (sheet §7) |
| Image | pass 2e, `tuanquang1811/paper1-nvidia-harness@sha256:e4c8867c…6e19`, release `dd44037e…b553`, build code `d3e5ed14…58a2` |
| Code under test | the image's `/opt/paper1` (`T3_PROJECT_ROOT`). `/workspace/t3` held only `tests/` and `docs/` (`p3-copy.txt`) |
| Test tarballs | `t3-tests.tgz` `7efa9ddf…`; after fix 1, `t3-tests-fix1.tgz` `b338ecd4…` (`p6-run2-start.txt`); fix 2 was copied the same way. No `src` file was copied or edited on the pod |
| Timeline | created about 07:37 UTC; runs 07:48–09:20 UTC; deleted about 09:25 UTC (12:25 MSK). About 1 h 48 min, about 2.30 USD |
| Deletion | pod and network volume deleted on the researcher's instruction. Read back on 2026-11-22: `list-pods` and `list-network-volumes` both empty |

## Machine measurements (verified by running on the pod)

| Measure | Result | File |
|---|---|---|
| vCPU / RAM | probe: 32 vCPU, 119.21 GiB | `p2b-hardware.txt` |
| cgroup | `cpu.max = max` (no quota); `nr_throttled = 0`, before and after every run | `p2b-hardware.txt`, `p5-lag-before.txt` |
| Free disk | probe reports 168 934 GB: the network-volume cluster's free space, so this check passes trivially on this pod | `p2b-hardware.txt` |
| `sleep` overshoot | 16 ms: median 0.070 ms, p99 0.086 ms; 160 ms: p99 0.103 ms | `p5-lag-before.txt` |
| Dispatch lag, 6 rps | 362 requests: p99 0.540 ms (limit 8.33 ms) | `p5-lag-before.txt` |
| Dispatch lag, 12 rps | 707 requests: p99 0.441 ms (limit 5.00 ms) | `p5-lag-before.txt` |
| Weights download | 7B and 3B; REVISION hashes recorded; 20 GB in 36 s | `p4-weights.txt` |
| `prepare-assets` | rc 0, release `dd44037e`, verified, `execution_ready` | `p4-prepare-assets.txt` |

## Runs

| Run | UTC | Outcome | Cause, and what changed |
|---|---|---|---|
| 1 | 07:48–07:49 | preflight refused: `IMAGE_DIGEST_MISMATCH`, `WORKSPACE_DISK_PROBE_FAILED`, `INSUFFICIENT_FREE_DISK`, `VLLM_SOURCE_MANIFEST_MISSING` | Test environment, not src: the chain did not source `session.env` (guide C4), so `PAPER1_RELEASE_ROOT` was unset, and the B6 build receipt was missing. **Fix 1** (test code, 2ed592b) |
| 2 | 07:53–07:55 | preflight passed (real probes; only `nvidia-smi` and `vllm --help=all` faked). Qualify failed with `QUALIFY_EXCEPTION_RuntimeError` | The `/proc/<pid>/cmdline` check (production) saw `/bin/bash <wrapper> -m …`. **Fix 2** (test code, 9eb17f5): no wrapper on Linux; real upstream Python plus `tests/t3_fake_vllm/site/sitecustomize.py` |
| 3 | 07:58–08:35 | qualify test PASSED; full chain: qualify passed, estimate died: `ESTIMATE_EXCEPTION_OSError`, `[Errno 24] Too many open files` | **src defect.** 512 outstanding × about 4 fds exceeds the soft limit of 1024. The estimate-failure record (stage-3 decision (c)) worked: `run3-estimate-failure.json` |
| 4 | 08:37–(cut) | full chain only, with `ulimit -n 65536` in the run script. Qualify QUALIFIED. Estimate main7b RESOLVED: r0 = λ_cap = 12.325 rps, bracket [12.325, 13.095], 6 probes. DEADLINE-CAL 1100/1100 completed. external3b in progress | Pod deleted at the researcher's instruction (cost) |

## Open-file hard limit on this pod (added 2026-11-22, review follow-up)

**Not measured.** No probe read `ulimit -Hn` or `/proc/self/limits`. What is known:
- The soft limit was 1024: run 3 failed at it, with `[Errno 24]`.
- `ulimit -n 65536` succeeded as root in run 4's script. In bash this sets both soft and hard.
  - If the container lacked `CAP_SYS_RESOURCE` (Docker's default set does not include it), the hard
    limit was at least 65536. This is inferred, not measured.
  - With that capability, root could have raised the hard limit itself.

The rental guide's C3 hardware check (step C2 in the review's naming) now records `ulimit -Sn` and
`ulimit -Hn` and stops when the hard limit is below 2304. The T9 rerun will record both values, and
every server start event now carries `open_files_soft` and `open_files_hard`.

## The three questions of the 2026-11-22 review

**(a) How run 4 got past EMFILE.**
- It used the shell only: line 3 of `run-t3-run4.sh` is
  `ulimit -n 65536  # T9 run 4: operator workaround for the fd defect`.
- No `src` file was patched on the pod. Every run-4 artefact records `source_sha256`
  `d3e5ed14bb60f650d1cfb1e01a37e75ffd3c5c16cc5f5f187d44b8a1451258a2`, image 2e's build code digest:
  `run4-capacity-main7b.json`, `run4-deadline-cal-main7b.json` and the capacity-workload file.
- So the code tested is the image's code. Run 4 shows that a higher soft limit alone removes the
  failure, which validates the fix's approach. The fix itself runs only from image 2f.

**(b) D5 reads the real vLLM.**
- `run4-wrapper-calls.jsonl` is the sitecustomize log of run 4. Its second entry is the D5 hash
  probe: `{"branch": "real_python", "arg1": "-c", "arg2": "import hashlib, importlib.util, json, …"}`.
- All 72 `-m vllm.entrypoints.openai.api_server` launches are `fake_server`. The 4 `-c` calls are
  `real_python`.
- In `run4-source-manifests.json`, the A manifest (pinned upstream) and B = C (installed) differ in
  exactly `{vllm/v1/core/sched/scheduler.py, vllm/v1/request.py}`.
- The installed hashes `cdd78890…` (scheduler.py) and `60c15723…` (request.py) equal the patched
  hashes pinned in `src/paper1/nvidia_release.py`. They are also identical to the stage-C A100
  manifests (`docs/evidence/stage-c-attempt3-2026-11/`). The fake installed tree used on the Mac
  could not produce them.
- So the hash call went into the real patched vLLM of the image, not the fake package.

**(c) The numbers.** They are in the tables above: lag and sleep, cgroup, runs 1–4, cost and timeline.

Fix 2 (sitecustomize instead of the wrapper) was accepted on condition (b); (b) holds.

## The EMFILE fix (approved 2026-11-22, Category A; implemented with this README)

- `raise_open_file_limit` raises the soft limit to `min(65536, hard)` at the CLI entry point. On macOS
  it steps down when `kern.maxfilesperproc` refuses the value.
- Fail closed: qualify, estimate and collect compute `required = outstanding_cap × 4 + 256`.
  - The cap is read from the campaign TOML's `[limits]` (the signed config). The larger of that and
    any runtime-config value is used.
  - If the soft limit after raising is lower, the command refuses with `OPEN_FILE_LIMIT_TOO_LOW`
    (T11) before anything starts. A failed `setrlimit` cannot pass silently.
- The record: every server start appends `open_files_soft` and `open_files_hard`, the limits in effect,
  which the server inherits, to its event in `<campaign>/logs/vllm/startup-events.jsonl`. The gate
  itself writes nothing into the campaign, because a refused command must leave the campaign
  unchanged; the first draft wrote there, and `test_estimate_refuses_a_campaign_v4_with_final_runs`
  caught it. On refusal the numbers go to stderr.
- Tests are in `tests/test_open_file_limit.py`. They include a real process with a hard limit of 1024
  (refused with `soft=1024 hard=1024 required=2304`), each gated command on a frozen pilot campaign
  (the cap read from the TOML, nothing written), and the server start event.

## Not verified

- Freeze, rehearsal, the reduced pilot, and estimate for external3b on Linux.
- The fix on the pod: it is first exercised in image 2f during the T9 rerun.
- The free-disk preflight check on a pod-local disk; here the network volume made it pass trivially.

## Files

| File | Content |
|---|---|
| `p2b-hardware.txt`, `p3-*.txt`, `p4-*.txt`, `p5-lag-before.txt` | pod-side probe outputs (trailing whitespace stripped) |
| `run1/2/3-pytest-summary.txt` | the error and summary lines of each pytest log (an extract; trailing whitespace stripped) |
| `run3-estimate-failure.json` | the EMFILE failure record |
| `run4-capacity-main7b.json`, `run4-deadline-cal-main7b.json`, `run4-preflight-report.json`, `run4-source-manifests.json`, `run4-wrapper-calls.jsonl` | run-4 artefacts for (a) and (b) |
| `t9-evidence.tgz.sha256` | SHA-256 of the full evidence archive, kept off-repo at `~/paper1-results/t3-cpu-pod-2026-11-22/t9-evidence.tgz` (7.2 MB; SHA matched on the pod and on the Mac) |
