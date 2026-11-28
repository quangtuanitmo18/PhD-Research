# N7 (reviewer ruling 2026-11-28): persist() is on the send path; schedule fidelity depends on the campaign disk

**Verdict: schedule fidelity is NOT independent of the campaign disk's speed.**
- With persist() at 20 ms or less, the 250 ms send lead absorbs it: no late send, dispatch lag p99 below 0.3 ms.
- At the 55 ms measured on the T9 network volume, open-loop sends leave late at every rate tried: lag p99 158–869 ms.

## What the T9-2j bundle could and could not answer

The bundle holds only the closed-loop capacity runs. Those runs have no send gate (`gate.enabled: false` in `run-timings.json`).
- The chain's open-loop runs (rehearsal collect, reduced pilot, E1) were not packed. Their logs hold no timing.
- So the hand-over-to-gate distribution on the pod is **not available**.
- The question was answered locally instead, on the production `collect` path, as below.

## From the code (`src/paper1/nvidia_runtime.py`, read, not run)

Between a request's hand-over and `urlopen`, the worker thread waits on the watchdog lock and calls persist() itself.
1. The dispatch loop paces the hand-over with `self.watchdog.sync_clock()` (`:8899`). That takes the watchdog `RLock`, which another thread holds for the whole of a persist() (`_persist_unmeasured`, `:1623-1634`). So the hand-over itself can be late.
2. The worker (`_execute_single_request`, `:8460`) enters `state_lock`. Completion handlers hold the same lock while they run `check_and_advance("await")`, which persists (`:8546-8558`).
3. Inside `state_lock` the worker calls `effective_timeout` and `check_and_advance("dispatch")` (`:8496-8497`). The second **persists**.
4. `run_with_timeout` (`:1743`) calls `require_stop_confirmed`, `effective_timeout` and `sync_clock`, all under the watchdog lock. Then it starts the request thread.
5. Only then: the backend builds the request, waits at the send gate (raw clock, no lock) and calls `urlopen`.

Each send therefore carries one persist of its own, plus any wait for persists in progress. The only protection is `SEND_LEAD_S = 0.25` (`:4848`).

## Measurement (verified by running): `n7_persist_on_send_path.py` → `n7-results.jsonl`

**Setup:**
- The production `collect` with lead-gate pacing, on the fake engine. This is the fixture of `test_open_loop_runs_are_paced_by_the_gate_and_sent_on_time`.
- 3 open-loop runs of 110 requests each.
- `BudgetWatchdog._persist_unmeasured` was slowed by a fixed delay held **inside** the watchdog lock, as a slow write and rename are. This was a monkeypatch in the script's process; no src change.
- Mac, Python 3.12. persist() came to about 2.0 calls per request.

| persist() median | Rate | Late at gate | Hand-over→gate p99 / max | Dispatch lag median / p99 / max |
|---|---|---|---|---|
| 1.5 ms (Mac disk) | 4.3–6.7 req/s | 0 | 4–5 / 5–48 ms | 0.004 / 0.02–2.1 / 0.03–5.8 ms |
| 8 ms | 4.3–6.7 | 0 | 17–18 / 18–19 ms | 0.005 / 0.05–0.25 / 0.1–1.7 ms |
| 14 ms | 4.3–6.7 | 0 | 29–30 / 30 ms | 0.004 / 0.03–0.19 / 0.1–0.26 ms |
| 26 ms | 4.3–6.7 | 0 | 55–81 / 57–89 ms | 0.005 / 0.02–0.28 / 0.1–0.7 ms |
| 41 ms | 4.3–4.6 | 0 | 86–121 / 125 ms | 0.004 / 0.02–0.14 / 0.8–1.7 ms |
| 41 ms | **6.7** | **27 of 110** | 161 / 164 ms | 0.014 / **199** / 209 ms |
| 61 ms | **4.3–4.6** | **7–11** | 184–249 / 184–308 ms | 0.005 / **158–165** / 261–276 ms |
| 61 ms | **6.7** | **70 of 110** | 252 / 311 ms | **135 / 869** / 905 ms |

**Overlap.** In every run, 100 % of hand-over-to-gate intervals overlap a persist() call. That includes the worker's own dispatch persist, so the share does not discriminate. The informative measures are lateness and lag.

**Rule of thumb (inferred from the table).** Sends start to leave late when the persist path is busy about half the time: busy share ≈ 2 × rate × persist. For example, 0.55 at 41 ms and 6.7 req/s, and 0.53 at 61 ms and 4.3 req/s. Up to about 0.35 (26 ms at 6.7 req/s) every send was on time.

## Consequences

**Rental 1 (inferred).**
- Its preflight report shows `/workspace` with **189 153 GB free**. That is a shared distributed filesystem, the same kind as the T9 network volume (about 525 000 GB free). It is not a 200 GB local disk.
- The earlier statement in `../n1-n2-client-ceiling-2026-11-28/README.md`, that rental 1 kept the campaign on the pod's own disk, was wrong. It is corrected there.
- Rental 1's dispatch lag p99 was 2.4–4.9 ms at its rates. By the table above, persist() there was well below about 25 ms. That was the host on that day, not a property of the setup.

**Pilot 2.**
- The campaign directory's storage is now a condition of the measurement.
- L1 measures persist() median and p99 there, and the dispatch lag **through the harness path**, before qualify (operator addendum §11.6).
- Option: place the campaign directory on the container disk. That is a change of the guide's layout, for the researcher.

**DEV image (D4, recorded; Category B note before any change).** Take persist() off the per-request send path, for example by persisting at a bounded interval or from a separate thread. This changes how the budget record is kept on a crash.
