# T9 rerun on a CPU pod, image 2f, 2026-11-23: RED, with three src defects found

**Verdict: T9 is NOT green. No A100 rental.**

What passed:
- The EMFILE fix works on the pod **without any `ulimit`**: the shell started with soft 1024 and
  every server start recorded soft 65536 / hard 524288.
- Estimate resolved both models.
- Freeze passed.

The chain stopped at the rehearsal's collect, and the run found:
- **three production defects**: the rehearsal budget carried over from the pilot, an orphan server
  after a `/metrics` fault, and `stop-owned` blind to that orphan;
- one unexplained failure: warm-up never converged in the reduced pilot;
- two flaky launch/preflight races;
- two test-chain defects.

## Setup and cost

| Item | Value |
|---|---|
| Pod | `4b36mv1tmjhjfv`, Runpod `cpu3g` 32 vCPU / 128 GB, Secure, EU-RO-1, 1.28 USD/h; template `iqohd78gsq` (`paper1-harness-2f`), image `…@sha256:dbf7e1fb…4d60` |
| Volume | network volume `t4rw6hdoce`, 200 GB STANDARD at `/workspace` |
| Code under test | the image's `/opt/paper1` (release `93aa54ac…`, build code `82a1793c…`). `/workspace/t3` held `tests/` and the sign helper from commit `f93c75b` (`t3-tests.tgz` `82aff5dd…`, `p3-copy-venv.txt`). No `src` file was copied or edited |
| Timeline (UTC) | created 06:45; T3 07:04–08:01; stage-5 diagnostic 08:03–08:21; qualify rerun 08:24–08:25; evidence packed 08:31; pod and volume deleted about 08:33 |
| Cost | about 1 h 48 min, about 2.3 USD |
| Deletion | evidence archive `t9-rerun-evidence.tgz`: SHA-256 `110b3308…dfea` matched on pod and Mac, kept off-repo at `~/paper1-results/t9-rerun-2026-11-23/`. Then the pod and the volume were deleted; `list-pods` and `list-network-volumes` read back empty |

## Machine and the open-file fix (verified by running)

| Check | Result | File |
|---|---|---|
| **C3, before anything else** | `nofile soft 1024 hard 524288`. Hard is at least 2304, so it passes | `p2b-c3-hardware.txt` |
| vCPU / RAM / cgroup | probe 32 vCPU, 119.21 GiB; `cpu.max` `max`; `nr_throttled` 0 before and after | `p2b-c3-hardware.txt` |
| Run script | **no `ulimit`**. It only records the shell's value (`soft 1024 hard 524288`) | `run-t3.sh` |
| `open_files_*` in startup events | **all 75** server starts of the full chain: soft **65536**, hard 524288. The harness raised the soft limit itself | `full-chain-startup-events.jsonl` |
| Estimate without `ulimit` | completed for both models; no EMFILE (in the first T9 it died at 1024) | `capacity-*.json` |
| Lag / sleep | sleep p99 0.094 ms (16 ms) and 0.093 ms (160 ms); dispatch lag p99 0.563 ms at 6 rps (limit 8.33) and 0.404 ms at 12 rps (limit 5.00) | `p5-lag-before.txt` |
| Weights / assets | 20 GB in 36 s; `prepare-assets` 56 s, `verified`, `execution_ready` | `p4-*.txt` |

## Coverage: every check the review listed

| Check | Outcome | Evidence |
|---|---|---|
| Preflight, real, with only `nvidia-smi` and `vllm_cli_flags` faked | **passed** in the full chain: `preflight_ok`, every probe `ok` except `serving_config` = `planned_launcher`. `paper1_environment` recorded; no GPU-loosening variable set | campaign `qualification/preflight-report.json` (in the archive) |
| D5 on the real vLLM | **passed**: hash call on branch `real_python`; A vs B differ in exactly `{vllm/v1/core/sched/scheduler.py, vllm/v1/request.py}`; B = C | `wrapper-calls.jsonl`, `source-manifests.json` |
| Qualify | **passed inside the full chain** (`QUALIFIED`, main allowed). **The stand-alone qualify test failed twice**, on races F1 and F2 below | `full-run-pytest-summary.txt`, `qualify-*` |
| Estimate 7B | **passed**: RESOLVED, λ_cap 12.325 rps, bracket [12.325, 13.095], 6 probes; DEADLINE-CAL done | `capacity-main7b.json` |
| Estimate 3B | **passed**: RESOLVED, λ_cap 11.992 rps, bracket [11.992, 12.741], 6 probes | `capacity-external3b.json` |
| Freeze (candidate-main → approvals → freeze) | **passed** (rc 0) | archive `logs/` |
| Rehearsal init-from-frozen | **passed** | archive `logs/rehearsal-init.log` |
| Rehearsal collect | **FAILED: defect D1** | `full-chain-rehearsal-collect.log`, `rehearsal-budget-usage.json` |
| Rehearsal stop-owned, verify, export | rc 0, but on a rehearsal that collected nothing. Not a meaningful pass | archive |
| Rehearsal verify-copy | **FAILED: test defect C1** (the chain uses a destination production refuses) | `full-chain-rehearsal-verify-copy.log` |
| Report / diagnostics with and without `--rehearsal` | **not covered**: test defect C2 (module absent on the pod) | `full-chain-report.log`, `full-chain-diagnostics.log` |
| Reduced pilot collect (3 runs) | **not covered as a gate**. It ran only as a by-hand diagnostic of stage 5 on the frozen pilot (`stage5_diag.py`). All runs failed with `WARMUP_CONVERGENCE_FAILED` (finding W1) | `stage5-result.json` |
| Request with a 35 s first token | the delay fired, but on **warm-up request 0**, not on a measured request, and that run then failed warm-up. "Completed with no timeout" is therefore **not shown** | `stage5-result.json` (`ttft_delays`) |
| SIGTERM + resume | **not covered**: collect ended (warm-up failure) before the interrupt point. Resume ran and refused with `CAMPAIGN_NOT_COMPLETE` | `stage5-result.json` |
| T4 fault mid-collect (`/metrics` 500) | **FAILED: defects D2 and D3**: an orphan server, and `stop-owned` does not see it | `stage5-result.json`, `stage5-stop-owned.txt` |
| T4 fault mid-estimate | **not covered**: the chain has no such step | — |
| C3 ulimit soft/hard; `open_files_*` | **passed** (above) | — |

## Findings

**Production defects (src):**

- **D1. A rehearsal can never run after a real pilot's calibration.**
  - What happens: `init_rehearsal_from_frozen` copies `manifest/`, including `budget-usage.json`
    and `campaign-ledger.json` with the pilot's cumulative elapsed time.
  - Here that was 3369 s of qualify and estimate. The rehearsal cap is
    `min(signed, REHEARSAL_MAX_SECONDS = 2700)`, so the first stage-boundary check refuses:
    `BudgetExceededError … ceiling (2700.0s) exceeded … elapsed=3369.258s`.
  - On the A100, qualify and estimate take hours, so the guide's rehearsal (C8R) would always be
    refused.
  - Why the e2e test missed it: its fixture has no prior elapsed time.
  - A fix changes budget accounting: the rehearsal starts its own budget at zero, with the pilot's
    budget files left out of the copy or archived as provenance. That needs the researcher's
    decision (rehearsal-mode note §9.4).
- **D2. A `/metrics` failure leaves the server running.**
  - What happens: with `FAKE_VLLM_METRICS_ERROR`, collect failed with `DrainFailureError`, and the
    command's stop-on-exit failed the same way: `server stop on exit failed: DrainFailureError … HTTP Error 500`.
  - The fake server (pid 39425) was still alive and listening on 8000 after the command exited.
  - On the A100 this is a real vLLM holding the GPU. T4 requires that no server survives.
- **D3. `stop-owned` does not see that orphan.**
  - What happens: run afterwards, `stop-owned` returned rc 0 with `stopped_owned_pids: []` and
    `terminated_via: NONE`; the server kept port 8000.
  - The orphan had left the owned-process registry, so the recovery command reports success and
    stops nothing. It was killed by hand (test fake only).

**Failures not yet explained:**

- **W1. Warm-up never converges in the reduced pilot.**
  - Three main7b runs all failed with `WARMUP_CONVERGENCE_FAILED`. One of them (`K04`) had no
    first-token delay.
  - Each failed within about a minute of server start, and the failure artifact gives no detail.
  - Calibration on the same engine was fine (estimate converged). Cause unknown; to be reproduced
    on the Mac from the archive. It may be a fake-engine artefact or a real warm-up defect; until
    then it is **open**, not dismissed.

**Races, flaky; neither changes a measurement:**

- **F1. Preflight versus an SSH pre-auth child.**
  - The first stand-alone qualify run hit `FOREIGN_LISTENER_DETECTED`. Its preflight ran at
    07:04:09, while an SSH connection was being set up.
  - sshd's pre-auth child runs as uid 104. The container lacks `CAP_SYS_PTRACE` (CapEff
    `a80405fb`), so root cannot read that child's `/proc/<pid>/fd`.
  - The socket-owner scan is then marked incomplete, and the Docker DNS socket loses its
    exemption. The full-chain preflight 40 s later passed.
  - **Rental-day risk:** a preflight run while someone opens an SSH session can fail closed. The
    remedy is a rerun.
  - Possible fix: tolerate unreadable fd tables of processes whose uid differs and that hold no
    listening socket. That needs a decision.
- **F2. A launched server gone before the cmdline check.**
  - In the second stand-alone qualify run, the fourth fake server (external3b) had exited before
    the post-launch check: `Empty /proc/43230/cmdline`, giving `QUALIFY_EXCEPTION_RuntimeError`.
  - The fake server writes no log, so the cause is unknown. A suspected cause, not shown, is
    port 8000 not yet released by the previous server.
  - The full chain's qualify ran 70 launches without this.

**Test-chain defects (tests only):**

- **C1.** The chain's `verify-copy` keeps the archive and receipt outside
  `~/paper1-results/rehearsal/`, which production refuses (correctly). The chain must copy them
  there, as the guide does.
- **C2.** The chain runs report and diagnostics on the pod with `/opt/paper1` on the path. The
  image ships only `analysis/main`, not `analysis/preregistered`, so both fail with
  `ModuleNotFoundError`. The guide runs them on the Mac with the repo code, so the chain should use
  the copied test tree (or ship `analysis/preregistered` in the test tarball).

## Not verified

- Rehearsal collect, export of real data, and report/diagnostics.
- The reduced pilot.
- SIGTERM and resume.
- The 35 s first-token request on a measured request.
- The mid-estimate fault.
- The cause of W1 and F2.

## Files

- Logs and records copied from the archive: `full-chain-*`, `qualify-*`, `stage5-*`,
  `source-manifests.json`, `wrapper-calls.jsonl`, `capacity-*.json`,
  `rehearsal-budget-usage.json`.
- Pod-side probe outputs: `p*.txt`. Trailing whitespace was stripped; the pytest summaries are
  extracts.
- Scripts: `run-t3.sh`, `run-qualify.sh`, `run-stage5.sh`, `stage5_diag.py`.
- `t9-rerun-evidence.tgz.sha256` is the hash of the full archive, kept off-repo.
