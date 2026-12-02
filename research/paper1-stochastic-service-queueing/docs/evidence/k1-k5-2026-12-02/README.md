# K1–K5: the five D4 tests that failed in T9 on image 2k, reproduced and explained locally (2026-12-02)

Reviewer ruling of 2026-12-02 ("T9 ON IMAGE 2k — reviewer ruling"), items K1–K5. Everything ran on the Mac, at no cost. No pod, no `src` change, no image build.

## Verdict

- **K1: reproduced.** The 2k image container ran with file writes under the basetemp slowed to the pod's measured level (persist about 100 ms). The same five tests failed with the same signatures as on the pod. The other 106 tests passed. One more failure is the known emulation baseline (`test_slow_write_does_not_delay_sends`, p99 above 1 ms on amd64 emulation, 0 late sends), the same as in the 2k dry-run.
- **K2 (S1–S2, the signed U-semantics): no violation.** On the slow disk with the original timings, the S1 scenario never forms. The 0.3 s budget is spent by synchronous writes before the first request. The stop is confirmed at `stage_boundary` (`stop_confirmed` true, BUDGET_CEILING_EXCEEDED, no run directory), so there is no late stop to test. Extending the late-stop wait to 30 s changes nothing. With the S1 timings scaled ×3 (budget 0.9 s, grace 0.9 s, dispatch 1.2 s), **all three variants pass on the slow disk**, with every assertion of S1 and S2. The stop id and flags survive in budget-usage.json and the ledger, resume is refused without a resolution record, resolve succeeds after stop-owned, and step 5 gives U7/U4.
- **K3 (ceiling test): explained, with one correction to the reviewer's reading.** The elapsed time at `stage_boundary` (0.146 s here, 0.110 s on the pod) is **the synchronous writes before the first request**, not one stage-boundary write:
  - `launcher.lock.json` (write and fsync, about 100 ms);
  - two `budget-usage.json` persists on the writer thread that `persist_now` waits for (about 48 ms).

  With a budget of 0.60 s or 1.00 s the test passes on the slow disk.
- **K4 (59 req/s): the bound is in the test's fake engine, measured.** Moving only the fake engine's admission trace to the slow disk cuts the closed loop from about 293 to about 43 req/s and gives UNRESOLVED D16_BELOW_TARGET. Moving only the campaign directory to the slow disk leaves it at 292.6 req/s, RESOLVED. The request threads do no slowed I/O at all in that case.
  - The cause is that the fake engine (`ConcurrentFakeEngine._write`, tests only) opens, appends and closes the trace twice per request under its own lock, on the request thread.
  - The same fake with a writer thread (as the real collector has) runs at 294.7 req/s on the slow disk. The stop then fires within the bound: 5 sent after the crossing.
  - It is not on the client path (R-D4.1 holds), and it is not the admission collector.
- **K5: done.**
  - The five tests carry `@pytest.mark.basetemp_disk("local")`. A probe fails them in setup, with the measured value, when `tmp_path` is slower than 20 ms per persist.
  - The sheet names the basetemp disk of every T9 step (§16.1). The next D4 step uses `/root/t3-tmp-d4`.

## Setup (verified by running)

- Image: the local 2k image, config digest `303d9905…`, the build that was pushed as manifest `ff1e9ef0…9528` (`~/paper1-builds/pass2k-2026-11-30/push.log`). It ran under amd64 emulation on the arm64 Mac (Docker VM, 10 vCPU).
- Tests: the exact T9 bundle, `t3-tests.tgz` SHA-256 `ee4f660d…2d4e9b`, tests commit `3dec3ec`. The venv is the one the dry-run built, with pytest 9.1.1.
- Slow disk: `scripts/slowfs.c`, an LD_PRELOAD shim compiled in the image (gcc). It adds a fixed delay to `open`, `write`, `fsync`, `close` (of a written fd) and `rename` on paths under `/slow`, and logs every delayed call with pid, tid, op, delay and path. The log is the per-thread blocking-call tracer for K4. `/fast` is the container disk, with no delay.
- Profiles:

  | Profile | open | write | fsync | close (written) | rename | persist | append (open+write+close) |
  |---|---|---|---|---|---|---|---|
  | A | 20 ms | 2 ms | 100 ms | 30 ms | 30 ms | about 200 ms | about 64 ms |
  | **C (used for every result below)** | 3 ms | 0.5 ms | 80 ms | 4 ms | 10 ms | 109–110 ms measured by the K5 probe | 10.9 ms measured in K4 |

  - Profile C is calibrated to two pod numbers: persist 75–110 ms in the T9 ceiling runs and at the stage boundary, and the 59 req/s closed loop.
  - Profile C's append (10.9 ms) gives 43 req/s; the pod's 59 req/s implies about 8 ms per append. So profile C is slightly harsher on appends than the pod.
- **Profile A run (`k1/k1-slowA/`) is not used for conclusions.**
  - Its first instrumentation added a thread-name hook (`scripts/sitecustomize.py`) that opens a file in every new thread. The R3 sweep's tracer caught that: 7 extra failures from my instrument, not from the code.
  - At about 200 ms per persist, S1 also failed differently (BudgetExceededError raised out of S1, not PARTIAL).
  - The hook was used again only in K4, which has no tracer assertions.

## K1 — same five, same signatures (`k1/k1-slowC/`)

Command: `scripts/run-d4.sh k1-slowC /slow/t3-tmp-d4`, which runs the same 11 files as T9 step 2. Result: **6 failed, 106 passed in 1 408.91 s.**

| Test | T9 pod (network volume) | K1, profile C |
|---|---|---|
| `test_late_stop_owned_s1_s2_repeated` [before, after, direct6072] | `{'fired_before': False, 'late_finished': False, 'state': 'PARTIAL'}` | identical |
| `test_execute_run_genuine_ceiling_during_await…` | BudgetExceededError at `stage_boundary`, elapsed 0.110 s (budget 0.1 s) | same, elapsed 0.121 s |
| `test_the_stop_fires_late_by_at_most_the_interval` | `stopped_early` False; UNRESOLVED D16_BELOW_TARGET, D16 11, μ16 58.8, 1 032/1 032 | same; D16 3, μ16 89.4, 1 032/1 032 |
| `test_slow_write_does_not_delay_sends` | passed | failed: lag p99 1.00–1.41 ms against the Linux limit of 1 ms, `late_at_gate` 0 in all runs. **The emulation baseline**, the same single failure as the 2k dry-run (its README, "The failure") |

`test_qualification_ceiling_independent_of_the_trace_read` passed. Base was 42.1 and 41.7 req/s, slowed 41.8 and 42.1 req/s; both are bound by the same fake-engine write.

## K2 — S1–S2 under slow writes (`k2/`, `scripts/k2_o4_scratch.diff`)

The scratch copy reads the S1 timings and the late-stop waits from the environment (defaults unchanged). It also prints the ledger, budget-usage and failure artifacts from S1.

| Case | Disk | Timings (budget / grace / dispatch, late wait) | Result | What S1 left |
|---|---|---|---|---|
| fast-default | `/fast` | 0.3 / 0.3 / 0.4, 10 s | **3 passed** | — |
| slow-default | `/slow` | 0.3 / 0.3 / 0.4, 10 s | 3 failed (pod signature) | `stop_confirmed` True, BUDGET_CEILING_EXCEEDED, elapsed 0.35–0.42 s, no run directory, no failure artifact |
| slow-latewait30 | `/slow` | 0.3 / 0.3 / 0.4, 30 s | 3 failed | as above: the wait is not the cause |
| slow-x2 | `/slow` | 0.6 / 0.6 / 0.8, 30 s | 3 failed | the run starts (run directory present) but the stop is still confirmed; not the S1 scenario |
| **slow-x3** | `/slow` | **0.9 / 0.9 / 1.2, 30 s** | **3 passed** | the full S1 and S2 assertions, including step 5 (U7, U4) |

Reading: the test's timings assume a fast `tmp_path`, so on a slow disk it tests a different path (a confirmed stop at the boundary), and fails on `late_finished`. Nothing in the runs contradicts U1–U7. When the scenario forms (×3), every invariant holds on the slow disk.

## K3 — the ceiling test (`k3/`, `scripts/k3_ceiling_scratch.diff`)

| Case | Result |
|---|---|
| slow, budget 0.10 s | failed: BudgetExceededError at `stage_boundary`, elapsed 0.146 s |
| fast, budget 0.10 s | passed |
| slow, budget 0.60 s | passed |
| slow, budget 1.00 s | passed |

Timeline of the slowed calls in the 0.10 s case (`k3/k3-slow-0.10/slowfs.log`, ms from the first):

| ms | Thread | What |
|---|---|---|
| 0–34 | main | test fixture: release files |
| 45–77 | main | `.consumed-authorizations.json` persist |
| 84–185 | main | `launcher.lock.json` write and **fsync (88 ms)** |
| 189–237 | budget writer | two `budget-usage.json` persists (about 48 ms) |

The ceiling check at `stage_boundary` then sees 0.146 s. So the elapsed time is the synchronous pre-request writes: the lock with fsync, and the budget records the boundary waits for. A budget that allows them (0.6 s, with the dispatcher still awaiting 5 s) keeps the test's meaning, a genuine ceiling during the await.

## K4 — where the 59 req/s comes from (`k4/`, `scripts/k4_attribution_scratch.py`)

Each case is one process: k = 16, service 0.05 s, n = 400 (the stop test's setup), with the fake engine's lock and trace write timed.

| Case (trace / campaign) | req/s | Status | D16 | Fake-engine write, mean | Lock held, total | Lock wait summed over request threads | Sent after the crossing |
|---|---|---|---|---|---|---|---|
| fast / fast | 294.0 | RESOLVED, stopped early | 404 | 0.145 ms | 0.24 s | 0.14 s | 5 |
| fast / **slow** | **292.6** | RESOLVED, stopped early | 404 | 0.133 ms | 0.22 s | 0.13 s | 7 |
| **slow** / fast | **43.0** | UNRESOLVED D16_BELOW_TARGET | 10 | **10.9 ms** | **22.7 s** | **301 s** | — |
| **slow** / slow | 43.8 | UNRESOLVED D16_BELOW_TARGET | 1 | 10.7 ms | 22.3 s | 295 s | — |
| slow / slow, fake engine with a writer thread | **294.7** | RESOLVED, stopped early | 404 | 0.035 ms | 0.09 s | 0.002 s | 5 |

Per-thread slowed I/O, from the shim logs joined to the thread map:

- **trace slow / campaign fast:**
  - the request threads (`paper1-watchdog-request`, `BudgetWatchdog.run_with_timeout._worker`, where the fake engine's `generate` runs) spent **20.72 s** in 6 192 slowed calls, 2 064 of them opens of `condition-c-admission.jsonl`, two per request;
  - the poller (`paper1-trace-tail-stop`) spent 3.66 s reading the trace, off the slot path.
- **trace fast / campaign slow:**
  - the request threads have **no** slowed calls;
  - the budget writer (`paper1-budget-writer`) did 74 calls (0.29 s);
  - the main thread did 2 331 calls (4.5 s). Most are reads of the run's `admission-trace.jsonl` evidence, outside the request path; the throughput is unchanged.

So the bound is the fake server's synchronous trace append under its own lock. Two appends of about 8–11 ms per request, serialised, give 43–59 req/s. This is a test artefact. The client path has no blocking call on the slow disk, as the R3 sweep found.

**The admission collector, for completeness** (`k4-collector/result.txt`, `scripts/k4_collector_slow_writer.py`; Mac, `src` from this branch; engineering evidence only).

The real `VllmAdmissionCollector` was fed through `_append`, the path every `record_*` hook ends in. Its stream's flush slept 280 ms, and in two cases every write also slept 8 ms.

| Events/s, 10 s | write sleep | `_append` p50 / p99 / max | Dropped | Queue max (sampled) |
|---|---|---|---|---|
| 20 | 0 | 5.1 / 28.9 / 39.5 µs | 0 | 5 |
| 1 000 | 0 | 2.8 / 8.7 / 575 µs | 0 | 309 |
| 5 000 | 0 | 2.7 / 7.1 / 792 µs | 0 | 34 215 |
| 20 | 8 ms | 5.2 / 35.9 / 82.8 µs | 0 | 8 |
| 200 | 8 ms | 3.1 / 10.4 / 37.0 µs | 0 | 1 103 |

From the code (`src/paper1/vllm_admission.py`), inferred and consistent with the table:

- the engine thread holds the collector's lock only to enqueue;
- the writer serialises and writes outside the lock, in batches of up to 512, with one flush per batch;
- the caller waits (at most 2 ms per event) only when 65 536 events are queued (`max_events // 2`), and the queue overflows at 131 072 with a loud `OVERFLOW` health failure, not silently;
- with a 280 ms flush the writer drains about 1 800 events/s (512 per flush), far above the few events per second of a 7B run.

## K5 — the disk each test needs (`k5/`; code in `tests/`)

- `tests/basetemp_disk.py` holds the probe: three small persists (write, fsync, replace) in `tmp_path`, median against 20 ms. `tests/conftest.py` registers `basetemp_disk(kind)` and fails a marked test in setup when the probe is slow.
- The five tests carry `@pytest.mark.basetemp_disk("local")`, each with a one-line reason.
- `tests/test_basetemp_disk.py` (7 tests): the probe, the message, the markers on the five, and the real conftest fixture in a child pytest (fails on slow, passes on fast).
- Results:
  - in the 2k container: on `/slow`, **7 passed, 5 errors**, each error "needs its basetemp on a local disk … took 109–110 ms"; on `/fast`, **12 passed**;
  - on the Mac: `tests/test_basetemp_disk.py`, `tests/test_slow_test_policy.py` and the five tests, **16 passed**.
- The sheet's §16.1 names the basetemp and disk of every T9 step. The T9 scripts in `docs/evidence/t9-2k-dryrun-2026-11-30/scripts/` are evidence and were not changed.

## Options for the reviewer (not done; tests only, no `src`)

- **Closed-loop stop test:** give `ConcurrentFakeEngine` a writer thread, as the real collector has. That makes the test independent of the disk (294.7 req/s and the stop bound met on the slow disk, above). Then its marker can go.
- **Ceiling test:** budget 0.60 s instead of 0.10 s. It passes on the slow disk and still tests a genuine ceiling during the await.
- **S1–S2:** timings ×3, which pass on the slow disk, or keep the marker. The ×3 timings make the test about 3× slower.
- Without these, the marker states the need and fails clearly.

## Not verified

- The shim is a model of the fuse volume. It slows `open`, `write`, `fsync`, `close` and `rename`, not `stat`, `mkdir` or reads, and it uses fixed delays rather than the pod's variable ones. Profile C was calibrated to two pod numbers, not measured per call on the pod.
- Everything ran under amd64 emulation. The absolute rates (about 294 req/s here) are not the pod's; the conclusions rest on the within-run comparisons.
- No pod rerun of the five tests with `--basetemp=/root`.
- The collector check ran on the Mac.
- The 106 passes in K1 are under profile C only.

## Files

- `scripts/`:
  - the shim and thread map: `slowfs.c`, `sitecustomize.py`;
  - the container runners `run-*.sh`;
  - the K4 scratch test and the collector check;
  - the K2/K3 scratch diffs against the T9 bundle (the scratch files are not in `tests/`).
- `k1/`: both K1 runs (logs and junit gzipped). The two full shim logs (3–6 MB) stay on the Mac under `~/paper1-builds/k1k5-2026-12-02/out/`; their SHA-256 values are in `k1/slowfs-logs-kept-on-mac.sha256`.
- `k2/`, `k3/`, `k4/`, `k4-collector/`, `k5/`: per case, `pytest.log`, the shim log and `rc.log`.
