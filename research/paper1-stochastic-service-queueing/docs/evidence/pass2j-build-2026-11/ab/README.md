# A1–A5 (reviewer review of image 2j, 2026-11-27): the two local anomalies

## A1: A/B, image 2i against image 2j, 3 runs each

**Setup:**
- Segment: preflight → qualify, the test `test_production_qualify_on_the_fake_engine`, under `--gate`.
- Faked vCPU, RAM and disk (`T3_LOCAL_FAKE_HARDWARE=1`); same amd64 emulation.
- Same test bundle for both images (`cec17b0` tree, mounted read-only). The fake server's stop-event logging was added at 16:07Z (A2).
- Runs were **sequential and alternating** (2i, 2j, 2i, …), one container at a time as in the original local run. Running two at once in the 8 GB VM would have added an OOM confounder.
- Docker OOM events were recorded throughout (`docker events --filter event=oom`).
- Window: 16:05–17:37Z (`driver.log`).

**Results:**
- Verdicts, intervals and stale pids are in `ab-*.log`, `ba-intervals.txt` and `server-events-tally.txt`.
- B/A is the external3b/burst4 interval: the cell that failed in the original run. Gate: [0.95, 1.05].

| Image | Run | Qualify | B/A latency (3B burst4) | B/A makespan (3B burst4) | Widest B/A latency deviation, any cell | Servers launched / SIGTERM / `finally` reached | Stale pid file |
|---|---|---|---|---|---|---|---|
| 2i | 1 | QUALIFIED, passed | [0.9951, 1.0017] | [0.9960, 1.0001] | 0.0173 (7B burst4) | 70 / 69 / 69 * | none |
| 2i | 2 | QUALIFIED, passed | [0.9899, 1.0017] | [0.9902, 1.0007] | 0.0101 | 70 / 70 / 70 | none |
| 2i | 3 | QUALIFIED, passed | [0.9950, 1.0055] | [0.9945, 1.0052] | 0.0090 | 70 / 70 / 70 | none |
| 2j | 1 | QUALIFIED, passed | [0.9894, 1.0037] | [0.9879, 1.0035] | 0.0167 | 70 / 70 / 70 | none |
| 2j | 2 | QUALIFIED, passed | [0.9930, 1.0071] | [0.9929, 1.0067] | 0.0100 | 70 / 70 / 70 | none |
| 2j | 3 | QUALIFIED, passed | [0.9905, 1.0092] | [0.9860, 1.0271] | 0.0111 | 70 / 70 / 70 | none |

\* 2i run 1 started before the logging existed (16:05Z): one early server has no events. It left no pid file.

**Docker OOM events: none** (`docker-oom-events.txt` is empty).

**Neither anomaly recurred on either image: 0 of 3 on 2i, 0 of 3 on 2j.** Every one of the 419 servers that had logging stopped through SIGTERM and reached its `finally` block, which removes the pid file.

**Earlier for comparison: the first local run on 2j (15:09Z, `../local-chain/`).** Two qualify segments ran, and each showed one anomaly:
- the qualify test failed on fidelity (3B burst4 B/A latency [0.9722, 1.1035]);
- the full chain's qualify passed, but left one stale pid.

## A2: the stale pid of the first 2j run, from the logs

**What the logs show:**
- **Which server:** pid 13180. Fake vLLM server for `external3b`, condition C of the qualify overhead blocks (admission log `admission-external3b-c-8.jsonl`). Launched 15:34:53Z (`launch-13180.json`, `wrapper-calls.jsonl` line 55), during the full chain's qualify, which ended at 15:39:48Z with rc 0.
- **Which code should have removed it:**
  - the fake server's `finally` block (`tests/t3_fake_vllm/server_pkg/vllm/entrypoints/openai/api_server.py`, after `serve_forever`). It runs after SIGTERM/SIGINT;
  - the server is stopped by the lifecycle manager's `drain_and_stop`: SIGTERM, wait `term_timeout_s` (5 s), then SIGKILL (`nvidia_runtime.py:3478`, `_terminate_owned_process_and_release_port`).
- **What the next step did when it found it:** the chain test, after the mid-estimate `/metrics` fault, asserts that no `server-*.pid` exists. That assertion failed, and the chain stopped there.

**What the logs cannot show:**
- What killed it (signal, exit code, OOM) is **not in any log of that run**. The lifecycle manager records no signal or exit code; the fake server wrote nothing at that time; Docker OOM events were not being captured then.
- That gap is why the fake server now records `signal_<n>` and `finally_end` per pid (`df379b2`).
- With that logging, no server in the 6 A/B runs was killed before its cleanup.

**Static check: no changed function is on a stop, cleanup or lifecycle path.** Every caller of the functions changed in `2a44f3d`, and their callers one level up, were listed with their enclosing functions:
- `release_root`, `pinned_installed_vllm_files`, `_verify_release_digests`, `_release_descriptor_root`, `_release_tree_or_none`, `_verify_execution_assets_ready` and the workload, config-dir and skeleton fallbacks;
- `resolve_stage_release`, `_checked_release_payload`.

They sit only:
- at the start of `preflight`, `qualify`, `estimate`, `freeze` and `collect`;
- in campaign TOML / config resolution;
- in the installed-vLLM source check (`_probe_installed_vllm_source`, `check_installed_vllm_source`, `derive_v4_source_manifests`, `verify_dockerfile_contract`).

None is called from `stop_owned_campaign`, `stop_lifecycle_servers`, `drain_and_stop`, `_terminate_owned_process_and_release_port`, `stop_server_after_local_failure` or the watchdog's stop paths.

## A3: decision rule

- **No 2j regression is shown.**
  - 2j behaves as 2i in 6 alternating runs (0/3 against 0/3 for both anomalies, intervals of the same width).
  - No changed function is on a cleanup path.
- **The rule's first branch is not met literally.** That branch reads "2i shows the same anomalies at a similar rate". Neither image showed them, so the single occurrences of the first local run stay **unexplained**. The most likely cause is still the emulation (timing noise, slow shutdown). That run was the first after a fresh image load and an assets copy, under heavier load than the A/B. This is inferred.
- **Its second branch is not met either:** 2i is not clean while 2j fails.
- Whether this counts as "emulation effect, proceed" is the reviewer's call.

## A4: pod guard

- `tests/t3_fake_vllm/preflight_seam.py` refuses `T3_LOCAL_FAKE_HARDWARE=1` when `RUNPOD_POD_ID` or `RUNPOD_POD_HOSTNAME` is in its environment or in PID 1's (`/proc/1/environ`). A non-interactive SSH command does not inherit the container environment.
- Tests: `tests/test_local_fake_hardware_guard.py`, 4 passed.
- CPU-pod sheet §14: `run-t3.sh` starts with `unset T3_LOCAL_FAKE_HARDWARE` and records `env | grep T3_`.

## A5: shell mode of the guide's commands

The guide's command lines (B0–C12) were listed (`../a5/`):
- **Every `[Pod]` command** runs in the interactive login shell after `source session.env` (B1/C3); `collect` runs in a `tmux` opened from it.
- **Non-interactive SSH** appears only in `[Mac]` steps: `cat >` (B6) and `rsync` (C8R6, C9, C12). No step runs `paper1ctl` over non-interactive SSH.

Replayed verbatim in image 2j, through its own sshd (`../a5/guide-replay-run.txt`):
- Non-interactive: B6 `cat >` rc 0 (twice). `paper1ctl` over non-interactive SSH gives `command not found` (rc 127), which is why the guide has none.
- Interactive login shell (`-bash`, `login_shell=yes`): B1 (variables set), B3 (`release_ready` true, 98), B7 (rc 0, `release_ready` true), B8 init-campaign (rc 0, skeleton digests), C3 (sign helpers SHA `ab8eeefa…`, function loaded), C5 init-campaign (rc 0).
- Refusals with no GPU and no authorization, neither a release refusal:
  - C5 preflight refused `MISSING_EVIDENCE_HASH`;
  - C7 estimate refused `AUTH_IS_NONE`.
- B5 `prepare-assets` was run in the 2j container earlier (rc 0, 69 s, `../local-chain/prepare-assets-rc.txt`). It was mounted, not repeated, for lack of disk.
- The guide now states the shell mode before B1.
