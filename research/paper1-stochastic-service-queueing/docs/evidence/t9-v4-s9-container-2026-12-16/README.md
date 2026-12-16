# T9 step S9 in the image container on the Mac, 2026-12-16 (round 26)

**Verdict: FAIL (S9 not passed; stopped for a decision).** Two attempts, each 12 passed / 1 failed / 0 skipped of 13. The failing test both times is `tests/test_t3_rental_day_chain.py::test_full_rental_day_chain_on_linux`, at two different places:

- **Attempt 1** failed at the chain's SIGKILL stage. The cause is a **test-side defect**, confirmed and fixed in `4d784b4`.
- **Attempt 2** (with that fix) got past the SIGKILL, E1 and R3 stages. It failed at the chain's **last assertion** (T4 `/metrics` fault stage, `_check_launches`): **a stale `server-40142.pid`**.
  - The fake server was sent SIGTERM but never reached its `finally` (no stderr line, no `finally_end` event).
  - By the fake server's own convention this means it was SIGKILLed by the lifecycle's `SIGTERM -> 5 s -> SIGKILL` path.
  - After the run no fake-server process was left.
  - The cause is **not established**: emulation slowness against the 5 s wait, or something in the release's stop path. See "Attempt 2" below.
  - No release file is shown to be defective. Nothing was fixed, re-synced or rebuilt.

S9 was approved by the researcher on 2026-12-16 ("oke duyệt") to run here instead of on the pod, and **must pass before Task 16**. It has not passed.

This is engineering evidence only (CLAUDE.md guardrail 8): amd64 emulated on an arm64 Mac, with faked vCPU/RAM/disk answers and the fake engine. It is not T9 and not NVIDIA evidence.

## Image, release, container

- **Image:** the local `paper1-nvidia-harness:0.1.0`.
  - Index `sha256:273f5359e6bbd365518459e0eaa4ed4131a1738c58a0134ed4cf772048ce3621`; its amd64 manifest is the pushed `8cfe7a89…`.
  - `docker inspect` of both containers gives image `sha256:273f5359…`.
- **Release:** in-container `release.json` is `b248208d21737a5d…` (`*/mac/p2b-c3-hardware.txt`: "RELEASE MATCHES THE BUNDLE").
- **Build receipt:** `docs/evidence/t9-v4-container-dryrun-2026-12-16/release-build-receipt.json` (SHA-256 `a4af76c7…`).
- **Containers:** one fresh container and fresh `/workspace` per attempt. Each was stopped and removed by id; see `mac/containers-history.txt`.

```
docker run -d --platform linux/amd64 --name p1-t9v4-s9-20261216[-a2] \
  -v ~/paper1-builds/t9-v4-s9-container-2026-12-16/ws:/workspace \
  -v ~/paper1-builds/t9-v4-s9-container-2026-12-16/marker-file:/paper1-local-runner:ro \
  -v ~/paper1-builds/assets-b248208d:/Users/quangtuan/paper1-builds/assets-b248208d:ro \
  paper1-nvidia-harness:0.1.0
```

- No host port published.
- `/workspace/T9_LOCAL_DRYRUN` was present, so `T3_LOCAL_FAKE_HARDWARE=1` (`*/s9-t3-env.txt`).
- `T3_ASSET_ROOT` pointed at the read-only asset root.
- The Mac steps reached the container through `scripts/ssh-shim` (put on `PATH` as `ssh`; it maps `ssh_pod` to `docker exec` with `env -i`).

## What ran

Script set `docs/plans/2026-12-16-paper1-t9-v4-r26-scripts/` (commit `e8521e0`):

1. `t9-mac.sh bundle` (`T9_COMMIT` = `e8521e0` for attempt 1, `4d784b4` for attempt 2);
2. `t9-mac.sh p2b` (shim);
3. `t9-mac.sh p3` (shim);
4. `t9-mac.sh s9` with `T9_ASSET_ROOT`. This starts `s9-container.sh` (copy in `scripts/`) in tmux inside the container, waits for `rc-s9`, copies `s9-evidence.tgz` and matches its SHA-256 ("S9 EVIDENCE SHA MATCH" in both attempts).

The S9 command is the round-20 line, unchanged:

```
/workspace/t3-venv/bin/pytest -q --tb=long -p no:cacheprovider -rfEs --gate --junitxml="$EV/junit.xml" --basetemp=/workspace/t3-tmp tests/test_t3_rental_day_chain.py tests/t3_fake_vllm/test_estimate_v4_chain_scenarios.py
```

**Basetemp:** `/workspace/t3-tmp`, a bind mount of the Mac SSD (`fakeowner`), named in `*/s9-basetemp.log`.

## Results

| | Attempt 1 | Attempt 2 |
|---|---|---|
| Bundle commit | `e8521e0` | `4d784b4` |
| Wall time | 12:30:17Z → 15:37:53Z (pytest 11 255 s) | 15:41:07Z → 19:14:22Z (pytest 12 794.5 s = 3 h 33 min) |
| rc | 1 | 1 |
| Counts | 12 passed, 1 failed, 0 skipped | 12 passed, 1 failed, 0 skipped |
| Failing test | chain, SIGKILL stage (`:254`) | chain, end of T4 (`_check_launches`, `:109` via `:312`) |
| Post-checks (pilot) | rc 1: R3 FAIL, M1 FAIL | rc 1: no-orphan FAIL, M1 FAIL; R3 PASS |
| T6 tally / D4 extract | rc 0 / rc 0 | rc 0 / rc 0 |
| `s9-evidence.tgz` SHA-256 (kept on the Mac) | `a979546d…699e` | `baca15a5…4865` |

- **No skips.** The three G1 Mac skips that S9 owns all ran here:
  - `test_full_rental_day_chain_on_linux` (failed);
  - `test_estimate_replicates_disagree_when_replicate_2_is_slower` (pass);
  - `test_estimate_stops_on_a_check_probe_timeout` (pass).
- Per-test durations are in each `junit.xml`.

### Attempt 1: test-side defect, fixed in `4d784b4`

- **Symptom:** `AssertionError: no run started before the SIGKILL: rc=1`.
- **Cause:** the chain test built its SIGKILL, E1 and fault collects as `argv[:-3] + [ids, argv[-2], argv[-1]]`. Commit `24204df` (2026-12-05) appended a spool argument to `chain.reduced_pilot_collect_argv`. Since then:
  - the slice puts the run ids into the attempt-budget slot;
  - `reduced_collect` raises `ValueError: invalid literal for int()`.
- **Confirmed in the container:** `rc.main()` on the derived argv raises exactly that. The 2k pod T9 (2026-12-01) predates `24204df`. The Linux chain test had not run since, because it skips on the Mac.
- **Fix:** `chain.with_run_ids` swaps only the run ids and keeps budget, target and spool. All three call sites use it. A Mac unit test is in `tests/test_t9_v4_scripts.py`.
- R3 and M1 failed in attempt 1 partly because the chain stopped before its E1 runs.

### Attempt 2: stale pid file after the T4 `/metrics` fault, cause open

**What passed (`chain-logs/`):**
- SIGKILL stage: `pilot-sigkill.log` rc -9, then `stop-owned` rc 0 with `found_by: registry` and port free, then the resume;
- the E1 runs;
- the R3 cap on the wire.

**The T4 fault collect:**
- It ran `CL-MIX1-K01` with `FAKE_VLLM_METRICS_ERROR=1`.
- It exited rc 2 with `collect failed: HTTPError: HTTP Error 500` (`pilot-fault.log`), as designed.
- It then printed `server stop on exit failed: DrainFailureError: … /metrics … HTTP Error 500`.
- That stderr line comes from `src/paper1/nvidia_commands.py:1271`, `_stop_owned_cli_servers` → `drain_and_stop`.
- `drain_and_stop` has a 5 s SIGTERM wait, then SIGKILL (`src/paper1/nvidia_runtime.py`, `drain_and_stop`, `_signal_and_wait`).

**The fake server, pid 40142:**
- Launched at monotonic 20 365.68.
- SIGTERM received at 20 367.36 (`server-events.jsonl`: `signal_15`).
- No `finally_end` event.
- Its stderr log `fault-run-vllm-stderr-40142.log` is **empty**. Every other server log has the `finally` line "stopping engine client …".
- `server-stop-tally.json`: 81 launched, 80 `finally_end`, `stale_pid_files: [40142]`.
- After the test: `ps` in the container showed no fake-server process (checked by `docker exec` before removal). The port check gave empty output from `ss`/`netstat`, which may also mean neither tool is in the image, so the port state is not verified.

**Reading (inferred, not proven):** the server was SIGKILLed after the 5 s SIGTERM wait, before its `finally` ran. Why its shutdown took more than 5 s is not known:
- `httpd.shutdown` plus `serve_forever` exit normally takes about 0.05 s;
- the 2k pod T9 passed this same T4 stage natively.

Candidates:
- (a) amd64 emulation slowness on the Mac, a test-environment effect;
- (b) a change since 2k in the release's stop path after a drain failure.

Telling (a) from (b) needs either another long run or a focused reproduction of the T4 step. Neither was done (stop and decide).

**M1 FAIL in both attempts: stale expectation, test-side, not fixed.**
- `tests/t3_fake_vllm/t9_post_checks.py:235` requires `close_units == 1`.
- Since `24204df` every collect writes a `_close` unit (the sheet's item 5 rule, corrected 2026-12-15). Attempt 2 shows `close_units: 4`, `SPOOL_VERIFIED`, `runs_without_unit: []`.
- Changing the expected count is an expected-value change, so it is left to the reviewer (guardrail 6).

**No-orphan FAIL (attempt 2):** the same stale pid file.

## Disk

- About 26 GB free before; 22 GB free after (`*/mac/disk-before.txt`, `*/mac/disk-watch.txt`). The 8 GB stop line was never reached.
- Kept on the Mac, not committed, under `~/paper1-builds/t9-v4-s9-container-2026-12-16/`:
  - `attempt1-ws/` (1.5 GB) and `ws/` (attempt 2, 1.5 GB);
  - `attempt1-s9-evidence.tgz` and `mac/s9-evidence.tgz`;
  - `attempt1-mac/`, `mac/`, `shim/`, `marker-file`.
- Nothing was deleted, so the chain trees stay available for the T4 diagnosis.

## Release files

- None of the 104 files of `environment/nvidia/release.json` changed in this round: the commits touch `docs/` and `tests/` only.
- The image was not rebuilt.

## Not covered

- S9 at native amd64 speed and on CPU-pod hardware (it ran emulated with faked hardware answers).
- A third attempt.
- A focused reproduction of the T4 stop.
