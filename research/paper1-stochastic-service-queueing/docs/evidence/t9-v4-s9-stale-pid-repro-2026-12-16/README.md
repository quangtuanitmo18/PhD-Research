# S9 attempt 2 failure — focused reproduction (2026-12-16)

Verdict: **cause found; test-side (fake server), not a release defect, not emulation.**

## The failure
S9 attempt 2 (`../t9-v4-s9-container-2026-12-16/`): `test_full_rental_day_chain_on_linux` failed on a stale
`server-40142.pid`. Read from the kept workspace (`~/paper1-builds/t9-v4-s9-container-2026-12-16/ws/…/t3`):
server 40142 is the one orphaned by the **D-1 SIGKILL stage** (`logs/pilot-sigkill-stop-owned.log`: stop-owned
`stopped [{"found_by": "registry", "pid": 40142}]`, port free), not by the `/metrics` fault stage. Its record has
`signal_15` and no `finally_end`.

## Cause
- The release starts the server with `stdout=PIPE, stderr=STDOUT` (`src/paper1/nvidia_runtime.py`, `start_server`,
  Popen); the pipe is read by the collect process.
- D-1 SIGKILLs the collect process, so the pipe has no reader.
- At stop-owned's SIGTERM the fake server's `finally` calls `_stop_engine`, whose first statement is
  `print(..., file=sys.stderr, flush=True)` (`tests/t3_fake_vllm/server_pkg/vllm/entrypoints/openai/api_server.py`).
  It raises `BrokenPipeError`; the `finally` ends before the pid-file unlink and `finally_end`.
- This print entered with the separate fake engine process (sample-size record 6D.5 F4), after the 2k build
  (`git diff d390e76 HEAD` on the fake server). The Linux chain test has not run natively since (it skips on the Mac),
  which is why 2k passed this stage and v4 never ran it.

## Reproduction (this folder)
| Script | Where | Result |
|---|---|---|
| `stop_repro.py` (SIGTERM to the group at 1.7 / 3 / 8 s, 5 s wait; parent alive, stderr to a file) | image `8cfe7a89` (local id 273f5359), linux/amd64 emulated, 9 trials | all `finally_end`, no stale pid, group dead in 0.05–0.11 s → emulation is not slow enough to matter |
| `brokenpipe_repro.py kill_parent` (parent holds stdout PIPE, stderr=STDOUT, parent SIGKILLed, then SIGTERM with 5 s wait) | container, 3 trials | 3/3: `signal_15` only, stale `server-*.pid`, server gone in 0.27 s (exception exit, no SIGKILL needed) |
| same, `keep_parent` | container, 2 trials | `signal_15` + `finally_end`, no stale pid |
| `brokenpipe_repro.py kill_parent` | Mac, native (no emulation) | same as container: stale pid |

(`keep_parent` reports `dead_within_5s` false only because the harness does not reap the server before the
group check; `finally_end` is recorded.)

## What it means
- Deterministic, host-independent; a pod or a third container run would fail the same way.
- Release code behaves as designed: stop-owned found the server by registry, the port is free, no process left.
- Proposed fix (test code only; not applied): make the fake server's `finally` survive a closed stdout/stderr
  (suppress `OSError` on its log prints, or unlink the pid file and write `finally_end` before them). Then rerun only
  the chain test in the container (about 3.5 h).
