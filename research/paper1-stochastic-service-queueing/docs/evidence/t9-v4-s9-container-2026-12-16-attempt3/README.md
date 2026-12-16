# S9 attempt 3 (chain test only) in the image container on the Mac, 2026-12-16

**Verdict: FAIL, early, at a different place. Stopped as instructed: no fix, no rerun.**

`tests/test_t3_rental_day_chain.py::test_full_rental_day_chain_on_linux`: **1 failed** in 920.5 s. It never reached the D-1 SIGKILL stage, so the BrokenPipe fix `95a45e1` was **not exercised**.

The chain's production `qualify` refused:

- **Refusal:** `qualify rc=2 reasons=['BA_FIDELITY_OUT_OF_BOUNDS_external3b_burst32']` (`chain-logs/qualification-failure.json`, `pytest.log.gz`).
- **The measured bounds that failed:**
  - `external3b/burst32` B/A latency [0.9588, 1.0112], makespan **[0.9414, 1.0213]**;
  - the gate is B/A in [0.95, 1.05], so the lower makespan bound fails;
  - C/B upper is 1.0101 < 1.05 (pass);
  - the other three model/regime cells pass.
- **Inferred cause:** a timing-fidelity gate of the signed qualify, measured on the fake engine under amd64 emulation. In attempts 1 and 2 the same qualify stage passed, as did the separate test `test_production_qualify_on_the_fake_engine` in both.
  - Inferred: Mac host load or jitter during this run. Not proven.
  - The only other container running on the Docker VM (`nervous_chaum`, a GitHub MCP server) was idle (0 % CPU) when read after the run. Host processes outside Docker were not checked.
- No release file is implicated as defective. Nothing was changed.

This is engineering evidence only (guardrail 8): amd64 emulated, faked hardware answers, fake engine.

## Setup (same as attempt 2, fresh workspace)

- **Image:** local `paper1-nvidia-harness:0.1.0`, `docker inspect` image `sha256:273f5359…` (amd64 manifest `8cfe7a89…`). No port bindings (`mac/container-image.txt`).
- **Mounts:** marker file, `/workspace/T9_LOCAL_DRYRUN`, assets `assets-b248208d` read-only, `T3_ASSET_ROOT` set (`s9-t3-env.txt`: `T3_LOCAL_FAKE_HARDWARE=1`).
- **Bundle:** `T9_COMMIT` = `95a45e1`, which was HEAD at the cut. The bundle `t3-tests.tgz` has SHA-256 `05f9295c…`.
  - p2b: "RELEASE MATCHES THE BUNDLE" (b248208d).
  - p3: SHA OK for both files.
  - The fix is present in the extracted tree (`_log` in the fake server).
- **Script:** `scripts/s9-attempt3.sh`, which is `docs/plans/2026-12-16-paper1-t9-v4-r26-scripts/s9-container.sh` with **only** the pytest target narrowed to the chain test node id. The diff is 2 lines plus a header. `--gate` and `--basetemp=/workspace/t3-tmp` are unchanged. It was started in tmux in the container.
- **Container:** `2dc8dca45a00…` (`p1-t9v4-s9-20261216-a3`), stopped and removed by id (`mac/containers-history.txt`).

## Results

| Item | Value |
|---|---|
| Wall time | 19:32:01Z → 19:47:22Z; pytest 920.5 s |
| pytest | 1 failed, 0 passed, 0 skipped (`junit.xml`) |
| Post-checks (pilot) | rc 1. The only output line is "expected one chain campaign under /workspace/t3-tmp, found []", because the chain stopped before its campaign tree was complete. **No M1 line and no no-orphan line were produced.** |
| T6 server-stop tally | rc 0: launched 70, `finally_end` 70, **`stale_pid_files: []`**, `not_finished_pids: []` |
| D4 extract | rc 0 |
| `s9-evidence.tgz` | SHA-256 `ea6426f0…6583`, matches the in-container `/workspace/s9.sha256` |

**M1** (the `_close` expectation in `t9_post_checks.py:235`) is not changed and awaits the reviewer's ruling. It was not evaluated in this attempt.

## Disk

- 22 GB free before (`mac/disk-before.txt`), 20 GB free after (`mac/disk-after.txt`).
- Workspace: 248 MB, kept at `~/paper1-builds/t9-v4-s9-container-2026-12-16/ws/`.
- The attempt-1 and attempt-2 workspaces are kept (`attempt1-ws/`, `attempt2-ws/`).

## Operator slip (recorded)

After the run, two `ssh x '…'` reads of `/workspace/s9.sha256` and `s9-evidence.tgz` were issued from a shell **without** the shim on `PATH`.

- The real `ssh` tried a host named `x`, which resolved to 198.20.2.186.
- The connection closed without a login (no key accepted, nothing read or sent beyond the SSH handshake).
- The two files were then read from the workspace bind mount instead.
