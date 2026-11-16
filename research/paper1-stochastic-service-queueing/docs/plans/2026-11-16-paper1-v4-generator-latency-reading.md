# Paper 1 — campaign v4: latency of the load generator (reading, fix, numbers)

- **Date:** 2026-11-16. Branch `feature/paper1-v4-model-layer`, after `b6d509b`.
- **Instruction (researcher, chat, 2026-11-16):** investigate and fix before S11; short reading
  first, then the fix. Target design: sleep until shortly before the scheduled send, then a
  short spin; event loop and worker created before the measurement window; `client_send_ns`
  stamped immediately before the socket write. Acceptance on the Mac with the fake engine: p99
  lag below 2 ms and minimum lag below 0.5 ms per run; the fake-clock test stays green.
- **Status:** fixed and measured; acceptance met. One point of the target design is met only
  in part (§4, the stamp and the socket write) and one cause was not in the target design
  (§2, cause C). Signed record and deviation log:
  `docs/decisions/2026-11-16-paper1-v4-measurement-origin-and-schedule-guard.md` §6–§8.

All numbers are from a Mac with a fake engine: engineering evidence, not evidence about the
pod. M4 on the pod is the measurement.

## 1. The path of one open-loop request before the fix (read in the code)

`NvidiaRuntime.execute_run`, open-loop branch (`src/paper1/nvidia_runtime.py`):

1. The main thread waits for `origin + offset` with `abort_event.wait(timeout=min(0.01, rem))`.
2. It submits the request to a thread pool and waits for the worker to start.
3. The worker takes the state lock and calls `watchdog.check_and_advance("dispatch")`, which
   calls `persist()`: `budget-usage.json` is read, **`campaign-ledger.json` is read and parsed**,
   and `budget-usage.json` is rewritten. The same happens again when the request completes.
4. `watchdog.run_with_timeout` starts one more thread for the request.
5. That thread resolves the prompt and calls `asyncio.run(backend.generate(spec))`: a new
   event loop per request.
6. `generate` stamps `client_send_ns` as its first statement, then builds the payload and
   calls `urllib.request.urlopen`, which connects and writes.

Everything in 2–5 happened **after** the scheduled time.

## 2. Where the time went (measured: one run, 300 requests, ρ 0.92, before the fix)

| Stage | min | median | p99 | max (ms) |
|---|---|---|---|---|
| wait overshoot (scheduled time → submit) | 0.02 | 1.21 | 10.29 | 23.25 |
| submit → watchdog wrapper (pool thread, lock, `persist`) | 2.82 | 8.57 | 12.68 | 45.08 |
| watchdog thread start → dispatch | 0.10 | 0.30 | 6.65 | 7.00 |
| prompt resolved → `asyncio.run` | 0.02 | 0.06 | 0.12 | 0.16 |
| `asyncio.run` → send stamp | 0.06 | 0.21 | 0.48 | 0.58 |
| **total lag** | **3.39** | **10.73** | **26.26** | **50.08** |

Causes, in the order of their size:

- **A. Work on the send path after the scheduled time** (stages 2–5): the largest part, and
  it does not depend on the operating system in kind.
- **B. The 10 ms step of the wait loop.**
- **C. The ledger is parsed for every request, twice** (not in the target design). The
  ledger carries the authorised manifest with every frozen schedule: 556 kB in the rehearsal
  (346 kB of it the manifest), and several megabytes for the main campaign (109 runs, up to
  20 000 offsets per run). The parse holds the interpreter lock: 2.2 ms for 556 kB here. It
  delays the request that triggered it, and — found after A and B were fixed — every other
  request that is waiting for its send time at that moment (9 % of the sends were late by
  4–7 ms). On the pod the cost grows with the ledger, at every load.
- **D. macOS only:** `time.sleep` overshoots (median 4 ms for a 100 ms sleep, up to 42 ms
  seen once). Linux timers are far tighter; the staged sleep of §3 does not depend on it.

## 3. The fix

| | Change | Where |
|---|---|---|
| A | **Lead and gate.** For an open-loop run of campaign v4 on a real clock, with a backend that honours the gate: the origin is placed 0.25 s ahead; request *i* is handed to its worker at `send time − 0.25 s`; the worker does all of stages 2–5 and then waits at a *send gate* for its own send time; the backend passes the gate as its last statement before the transport and stamps `client_send_ns` there | `execute_run`, `_dispatch`; `paper1/backends/base.py` (`SendGate`, `SEND_GATE`, `stamp_send`); `OpenAIStreamingBackend` |
| B, D | **Staged wait at the gate** (`wait_until_send_time`): sleeps that halve the distance to 20 ms before the time, then sleeps of 0.5 ms, then a spin for the last 1 ms that yields the interpreter lock on every turn (other requests' streams keep being read) | `nvidia_runtime.py` |
| C | **The ledger is parsed once per version** (inode, size, mtime; the runner replaces it atomically at run boundaries). The values `persist` uses are the same | `BudgetWatchdog._read_ledger_once_per_version` |

What does not change: which requests are sent, their planned offsets, the frozen schedule and
its digest, every estimator. Earlier campaigns, a fake clock, and a hook dispatcher keep
dispatch-at-target (`outcome.send_pacing.mode = DISPATCH_AT_TARGET`); the fake-clock test of
D1 ("send sequence unchanged") is green and now also shows that path is untouched. A v4
open-loop bundle records `outcome.send_pacing` (mode and the four constants).

## 4. What is only partly met, and side effects to know

1. **The stamp is before `urlopen`, not before the socket write.** `urlopen` opens a new TCP
   connection and writes the request; the stamp precedes both. Moving the stamp to the write
   needs `http.client` with a connection opened before the gate, instead of `urllib`; the
   existing transport tests replace `urllib.request.urlopen`, among them a digest-pinned file.
   Not done; for the researcher (§5). The time between stamp and write is not measured here
   (the fake engine has no socket); on a loopback interface it is a connect and a write.
2. **A request counts as attempted and in flight up to 0.25 s before it is sent.** The
   outstanding-request cap and `max_in_flight_observed` see it that early, and its request
   timeout starts that early (300 s nominal, so 0.25 s less after the send).
3. **The origin is 0.25 s later than before** (after the drain, on an empty system), and is
   written as `perf_counter` reading plus the lead; the gate times use the watchdog clock plus
   the lead. Both clocks are assumed to run at the same rate over a run, as the pacing already
   assumed.
4. **A request that is prepared too late is sent late, not dropped** (visible in M4). With
   0.25 s of lead this was not seen; the smallest slack at the gate was 142 ms.
5. `client_send_ns` of every v4 request sent through the production backend is now stamped at
   the gate position (closed-loop requests get a gate without a wait), not at the entry of
   `generate`. Client-side intervals of v4 start that much later (payload encoding, tens of
   microseconds). W, S and T of the analysis come from the engine trace and are not affected.

## 5. Numbers after the fix (Mac, fake engine, 300 requests per run, three repetitions)

| Run | min | median | p99 (ms), three repetitions | max (ms) |
|---|---|---|---|---|
| OPEN-DEV-LONG / RHO075 | 0.001 | 0.003–0.004 | 0.076 / 0.132 / 0.030 | 30.2 / 20.5 / 0.04 |
| OPEN-DEV-LONG / RHO092 | 0.001 | 0.003 | 0.195 / 0.165 / 0.041 | 0.48 / 0.53 / 0.09 |
| OPEN-DEV-NOSAMPLER / RHO092 | 0.001 | 0.003 | 0.163 / 0.333 / 0.170 | 1.04 / 8.74 / 1.34 |
| PILOT-E6 / BURST075 (Gamma) | 0.001 | 0.003–0.004 | 0.125 / 0.117 / 0.278 | 0.25 / 0.43 / 7.09 |
| OPEN-DEV-3B / RHO075 | 0.000–0.001 | 0.003 | 0.149 / 0.241 / 0.142 | 0.45 / 0.54 / 0.22 |

Before (same machine, `b6d509b`): minimum 3.1–9.7 ms and p99 12.6–43.2 ms per run (12
requests per run), and 3.39 / 10.73 / 26.26 ms (min / median / p99) on the 300-request run
of §2. **Acceptance: p99 at most 0.33 ms (limit 2 ms), minimum about 1 µs (limit 0.5 ms):
met in all 15 runs.** No send precedes its scheduled time.

**Not met by anything: the maximum.** In 5 of the 15 runs one request of 300 was 7–30 ms
late. Where it was traced, a single `time.sleep` overshot by tens of milliseconds (cause D).
It does not move the p99 of a 300-request run; in a 5 000-request run of the pilot, the p99
tolerates 50 such events. Whether Linux shows them at all is for the pilot to say.

Open, for the researcher:

- **Q1.** Stamp before the socket write (§4.1): keep the stamp before `urlopen` (now), or
  move the transport to `http.client` with a pre-opened connection — a change of the
  transport of every request, with the transport tests to be adapted (one of them is
  digest-pinned)? My view: measure the gap first, in the pilot's qualification, by comparing
  `client_send_ns` with the engine's QUEUED time on the shared clock; decide then.
- **Q2.** The lead of 0.25 s and its side effects (§4.2–4.3): accepted as they are?

## 6. Tests

Python 3.12 (main `.venv`), `PYTHONPATH=src`, worktree, 2026-11-16. New file
`tests/test_nvidia_v4_send_pacing.py` (9 tests: the wait, the gate, the production backend
passing the gate before the transport call, the ledger parsed once per version, collect
stopping at a bundle that does not verify, the acceptance limits on 3 runs of 60 requests, the
sampler-pair mapping). **Full suite: 3 669 passed, 15 failed in 51 min; the 15 are the
baseline set of this worktree, no new failure.** `ruff` clean on the changed files; release
hashes synced. The acceptance test is a timing test on the machine that runs it: it passed in
the full-suite run and in the separate runs; a loaded machine can fail it.
