# K6: the three test-side fixes of the 2026-12-03 ruling, on the slow-disk shim and on the Mac

**Verdict.** The three fixed tests pass on the K1 slow-disk shim (profile C), with the K5 marker lifted for this
check only. They also pass on the container's fast disk and on the Mac.

My first version of the fake-engine fix had a defect, which run 1 below found. Run 2 is the committed version.

This is engineering evidence only. It is not pod evidence: the image ran amd64 under emulation on the arm64 Mac.

## The ruling

Quoted from the reviewer, 2026-12-03:

> Apply the three test-side fixes (fake engine writes its trace through a writer thread; ceiling-test budget 0.6 s; S1–S2 timings × 3) and keep the K5 disk markers. Tests are outside the release: no image change.

## What changed (tests only; no `src`, no release file)

| Fix | File | Change |
|---|---|---|
| Fake engine writer thread | `tests/test_nvidia_capacity_closed_loop.py` (`ConcurrentFakeEngine`) | Under the engine lock, an event only gets its `event_seq` and is queued. One writer thread appends the queued batches in order. The event order, the seq numbers and the running sets are those of the lock, as before. `generate` returns once its COMPLETED event is queued. |
| Ceiling test budget | `tests/test_d4_interrupt_race.py` | `max_seconds` 0.10 → `CEILING_DURING_AWAIT_BUDGET_S = 0.6`. The dispatcher still waits 5 s, so the ceiling is still crossed during the await. |
| S1–S2 timings × 3 | `tests/test_d4_o4_confirmed_timeout.py` | `S1_BUDGET_S` 0.3 → 0.9, `S1_GRACE_S` 0.3 → 0.9, `S1_DISPATCH_SLEEP_S` 0.4 → 1.2. These are the K2 values; the ratios are unchanged. |
| K5 markers | the three files above, plus `tests/test_d4_closed_loop_stop.py` | Kept, as ruled. Only their comments are updated. |

No expected value or assertion changed.

## Setup

The setup is the K1 setup (`../k1-k5-2026-12-02/README.md`):
- the local 2k image (config `303d9905…`);
- the `slowfs` LD_PRELOAD shim, profile C, under `/slow`: open 3 ms, write 0.5 ms, fsync 80 ms, close 4 ms, rename 10 ms (`run2-final/profile.txt`);
- the K1 tests tree, with the changed files copied in.

Runner: `scripts/run-k6.sh` (the run-2 version). It runs the same selection twice:
1. basetemp on `/slow`, with `scripts/k6_marker_off.py` loaded as a pytest plugin. The plugin raises the probe limit to 1e9, so the marked tests run on the slow disk. **This is for the check only**: it is not in the repository's tests, and the marker stays in force everywhere else.
2. basetemp on `/fast`, with the marker in force.

Selection:
- `test_late_stop_owned_s1_s2_repeated` (3 variants);
- the ceiling-during-await test;
- all of `tests/test_d4_closed_loop_stop.py`;
- all of `tests/test_nvidia_capacity_closed_loop.py` (the fake engine's home);
- all of `tests/test_d4_r3_sweep.py` (it runs the fake engine on the send-path tracer).

## Results

| Run | Disk | Result | File |
|---|---|---|---|
| run 1 (first fake-engine version) | `/slow`, marker lifted | **4 failed**, 69 passed, 2 skipped (5 min 56 s) | `run1-wait-written/slow.log.gz` |
| run 1 | `/fast` | 73 passed, 2 skipped | `run1-wait-written/fast.log` |
| **run 2 (committed version)** | `/slow`, marker lifted | **66 passed, 2 skipped** (5 min 27 s) | `run2-final/slow.log`, `slow-junit.xml` |
| run 2 | `/fast` | 66 passed, 2 skipped (2 min 52 s) | `run2-final/fast.log`, `fast-junit.xml` |
| Mac (main `.venv`, Python 3.12, `PYTHONPATH=src`), committed version | APFS | **109 passed, 2 skipped** (21 min 40 s): the four changed test files, `tests/test_d4_r3_sweep.py`, `tests/t3_fake_vllm/test_estimate_v4_chain_scenarios.py`, `tests/test_basetemp_disk.py` | this README |

**Skips.** The 2 skips are the same in every run: `tests/test_nvidia_capacity_closed_loop.py:914`, "rental-1 export not present". They are tests that read the rental-1 export, which is not in the container.

**Run 1 vs run 2.** Run 1 included `tests/test_basetemp_disk.py`. Its failure there (`test_a_fast_disk_passes_and_a_slow_one_is_named_with_its_value`) is caused by the marker-lifting plugin, not by a defect. Run 2 leaves that file out, and it runs on the Mac.

**Durations of the fixed tests on the slow disk** (run 2, junit):
- S1 variants: 7.0 / 7.0 / 6.9 s;
- ceiling: 1.8 s;
- closed-loop stop: 4.8 s;
- `test_closed_loop_capacity_resolves_and_writes_v3`: 5.7 s;
- `test_real_path_stops_at_d16_equal_n`: 17.3 s.

### Run 1: the defect in my first version

In the first version, `generate` waited for its COMPLETED event to be on disk before returning. It did so outside the lock, but after the request had already left the engine's running set.

On the slow disk that wait (one append, about 8–11 ms) left each slot outside the running set for one flush. So c = 16 was almost never reached:
- closed-loop stop: UNRESOLVED `D16_BELOW_TARGET`, D16 19 of 1 032 completions;
- capacity tests: D16 11 of 532 in both replicates.

The K4 writer variant (`../k1-k5-2026-12-02/scripts/k4_attribution_scratch.py`, `BufferedEngine`) had no such wait, and it was RESOLVED at 295 req/s. The committed version drops the wait, as K4 did. Like the real admission collector, the trace now lags the response by the writer's flush.

## Not verified

- No pod run. The shim is a model of the fuse volume (K1 README, "Not verified").
- The marker-lifted slow run is a check of the fixes, not a change to the rule. On a pod's network volume, the marked tests still stop in setup with the probe's message (K5).
- The trace now lags the response. A reader that reads the trace right after the last response could miss the last events on a slow disk. The capacity and closed-loop tests above read it after the run's drain and bundle steps, and they passed on both disks. No test forces that race.
Logs with trailing whitespace from pytest are kept gzipped, byte for byte (`run1-wait-written/slow.log.gz`, `slow-junit.xml.gz`).
