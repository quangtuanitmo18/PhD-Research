# S9 attempt 4 (chain test only) in the image container on the Mac, 2026-12-16

**Verdict: the chain test PASSES.** `tests/test_t3_rental_day_chain.py::test_full_rental_day_chain_on_linux` under `--gate`: 1 passed in 9 465.3 s (2 h 37 min 45 s).

- The stale-pid defect of attempt 2 is gone with the `95a45e1` fix: the server-stop tally shows 81 launched, 81 `finally_end`, no stale pid file.
- The pilot post-checks pass except **M1**, whose `close_units == 1` expectation is unchanged and awaits the reviewer's ruling.

With attempts 1 and 2, every S9 test has now passed in the image container:
- the two estimate scenarios and the other 10 tests of the S9 files passed in attempts 1 and 2;
- the chain passes here.

This is engineering evidence only (guardrail 8): amd64 emulated on an arm64 Mac, faked vCPU/RAM/disk answers, fake engine. It is not T9 on a pod.

## Setup (as attempt 3, fresh workspace)

- **Image:** local `paper1-nvidia-harness:0.1.0`, `docker inspect` image `sha256:273f5359…` (amd64 manifest `8cfe7a89…`). No port bindings (`mac/container-image.txt`).
- **Mounts:** marker file, `/workspace/T9_LOCAL_DRYRUN`, assets `assets-b248208d` read-only, `T3_ASSET_ROOT` set (`s9-t3-env.txt`).
- **Bundle:** `T9_COMMIT` = `ef43d1b`, the HEAD of `feature/paper1-main-campaign-code` at the cut. The only commit after `95a45e1` is `ef43d1b`, which is docs only (checked: no file outside `docs/` changed).
  - `t3-tests.tgz` SHA-256: `21836a34…598e`.
  - p2b: "RELEASE MATCHES THE BUNDLE" (b248208d).
  - p3: SHA OK.
  - The `_log` fix is present in the extracted tree.
- **Script:** `scripts/s9-attempt4.sh`, the attempt-3 script with only its header line changed. It is the round-26 `s9-container.sh` with the pytest target narrowed to the chain test; `--gate` and `--basetemp=/workspace/t3-tmp` are unchanged.
- **Commands:** every container command went through the shim (`shim/ssh` → `docker exec`, checked first on `PATH`) or read the workspace bind mount.
- **Container:** `p1-t9v4-s9-20261216-a4`, stopped and removed by id (`mac/containers-history.txt`).

## Results

| Item | Value |
|---|---|
| Wall time | 19:50:38Z → 22:28:23Z; pytest 9 465.3 s |
| pytest | 1 passed, 0 failed, 0 skipped (`junit.xml`) |
| Stage times (`chain-logs/timings.json`, s) | to qualified 925.6, estimate fault 648.5, estimate 5 955.4, freeze 173.0, rehearsal 440.3, pilot 417.7, SIGKILL 651.1, E1 181.1 |
| D-1 SIGKILL stage | `pilot-sigkill.log` rc -9; `stop-owned` rc 0 with `found_by: registry` and port free; resume OK |
| T4 `/metrics` fault | ran; `_check_launches` passed (no orphan pid) |
| Server-stop tally | rc 0: launched 81, `finally_end` 81, `stale_pid_files: []`, `not_finished_pids: []` |
| Post-checks (pilot) | rc 1, only because of M1 (lines below) |
| D4 extract | rc 0 |
| `s9-evidence.tgz` | SHA-256 `163d9aba…9298`, equal to the in-container `/workspace/s9.sha256` |

Post-check lines (`post-checks.log`):

```
PASS no orphan, port free, stop-owned rc 0
PASS W-1 window counts recorded for every run
PASS warmup_rule names W-1
PASS R3 cap on the wire (MIX1 NATURAL_EOS 1024 without min_tokens; E1 fixed pairs)
PASS rehearsal export holds the workload manifest and inventories, chained to the freeze pin
PASS G3: every Condition C session is sealed
PASS G5: every KV row has t_mono_ns
PASS G4: vLLM log cap >= 200 MiB and no truncation marker
FAIL M1: spool units verify and the L4 scan stayed clean
```

- **M1 record:** `verify_status SPOOL_VERIFIED`, units 11, `runs_without_unit []`, `close_units 4`, `post_failure_checks_failed []`.
  - The FAIL comes only from `t9_post_checks.py:235` requiring `close_units == 1`.
  - Since `24204df` every collect writes a `_close` unit, and the chain runs several collects against the spool. Which collects wrote the 4 units was not checked.
  - The expectation is unchanged and awaits the reviewer's ruling.
- **No orphan:** `server_pid_files []`, `vllm_processes []`, `port_8000_free true`, `stop_owned_rc 0`.

## Mac load (`mac/load-before.txt`, `mac/load-during.txt`)

- **Before the start:**
  - load average 3.37 / 3.09 / 2.71;
  - top CPU users: BackgroundShortcutRunner 65 %, siriactionsd 32 %, fseventsd 20 %, the Claude renderer 9 %, a Chrome renderer 8 %;
  - `docker ps`: only `nervous_chaum` (GitHub MCP server, not started by this task, left running).
- **During the run (sampled each minute, 158 samples):** 1-minute load average min 1.37, median 1.87, max 4.26.
- No timing gate refused in this attempt.

## Disk

- 22 GB free before; 21 GB free after (`mac/disk-after.txt`).
- The attempt-3 workspace (248 MB, evidence in `ef43d1b`) was deleted before the start, as allowed.
- The attempt-1 and attempt-2 workspaces are kept. The attempt-4 workspace is kept at `~/paper1-builds/t9-v4-s9-container-2026-12-16/ws/`.

## Not covered

- Native amd64 speed and CPU-pod hardware.
- A single run of all 13 S9 tests in one session: the 12 non-chain tests passed in attempts 1 and 2; the chain passes here.

## All four S9 attempts (added 2026-12-17, reviewer round 27 D.1)

Thresholds unchanged in every attempt (qualify B/A in [0.95, 1.05], C/B upper < 1.05).

| Attempt | Bundle | Scope | Result | Cause | Evidence |
|---|---|---|---|---|---|
| 1 | before `4d784b4` | both S9 files | 12 passed, 1 failed | chain test sliced the collect argv the old way (test-side; fixed `4d784b4`) | `docs/evidence/t9-v4-s9-container-2026-12-16/` |
| 2 | `4d784b4` | both S9 files | 12 passed, 1 failed | stale `server-*.pid`: fake server's `finally` died on BrokenPipe after the D-1 SIGKILL of collect (test-side; fixed `95a45e1`, file `tests/t3_fake_vllm/server_pkg/vllm/entrypoints/openai/api_server.py`, not a release file) | same bundle; repro `docs/evidence/t9-v4-s9-stale-pid-repro-2026-12-16/` |
| 3 | `95a45e1` | chain test only | 1 failed at `qualify` after 920 s | `BA_FIDELITY_OUT_OF_BOUNDS_external3b_burst32`, makespan B/A lower 0.9414 < 0.95; classified by the reviewer (round 27 D) as an environment failure under amd64 emulation | `docs/evidence/t9-v4-s9-container-2026-12-16-attempt3/` |
| 4 | `ef43d1b` | chain test only | **1 passed** in 9 465 s | — | this bundle |

Attempt 4 ran the whole S9 chain (`test_full_rental_day_chain_on_linux`: pilot collect, SIGTERM, resume, D-1 SIGKILL,
stop-owned, resume, E1 cap on the wire, T4 `/metrics` fault, rehearsal) and every post-check line passed except M1
(`close_units` 4 against the unchanged expectation of 1). The two estimate scenarios and the other S9 tests passed in
attempts 1 and 2.
