# Paper 1, campaign v4: run limits by class, the warm-up timeout, and continuing after a failed run. Note for decision

- **Status: SIGNED 2026-11-25: L1–L9 as written, L2 option T-b.** The researcher signed in chat ("Ký T-b" — Nguyen Quang Tuan (quangtuanitmo18), 2026-11-25), in answer to "sign the record (L2 as T-b) or change it first?". Signer: Nguyen Quang Tuan (quangtuanitmo18).
  - The signed text is this file at the commit that records the signature. Its SHA-256 is in that commit message. Any later change is an appended amendment.
  - Drafted 2026-11-25 in 3070f59. Nothing is implemented yet. The implementation follows section 7 on a new image; image 2h and its frozen `src` are not changed.
- **Category B.** It changes when a run is refused and when a campaign stops, and it adds a gate before freeze. No estimator, split, threshold of a measured quantity, or source digest changes (section 5).
- **Found by:** rental 1, 2026-11-24 (`docs/evidence/stage-c-collect-2026-11-24/`). Three of 26 pilot runs failed before measurement. All three failures came from operational limits or a harness bug, not from the engine or the workload. Each one stopped the whole campaign, and every restart needed a manual resume.
- **Related signed records, not edited:**
  - W-e and W-1 (`2026-11-23-paper1-v4-warmup-convergence-note.md`, `2026-11-23-paper1-v4-warmup-w1-measurability-amendment.md`);
  - the budget-scope note (`2026-11-23-paper1-v4-budget-scope-note.md`);
  - the unconfirmed-stop resolution note (`2026-11-21-paper1-v4-unconfirmed-stop-resolution-note.md`);
  - DR4 campaign v4 and its pilot run table.

## 1. What happened (verified from the exported failure artifacts and ledger)

| Run | What the artifact says | Cause |
|---|---|---|
| `main7b-E1-P05-FIXED_LENGTH-seed11` | `WarmupTimeoutError`, `PHASE_DEADLINE_EXCEEDED`. 95 of 100 warm-up requests completed, 1 still in flight, `phase_elapsed_s` 600.1. First window: median service 6 269 ms, median per-token time 11.8 ms. The stop left `unsafe_unconfirmed_stop: true` (1 unresolved in-flight request) | Timeout. 100 sequential requests × about 6.3 s ≈ 630 s, against `warmup_timeout_s` 600 |
| `main7b-E1-P05-FIXED_LENGTH-seed47` | Same error. 93 of 100 completed, 0 in flight, `phase_elapsed_s` 600.0. Median service 6 394 ms. The stop was clean (`stop_confirmed: true`) | Same |
| `external3b-CL-MIX1-3B-K04-NATURAL_EOS-seed11` | 4 dispatched, 4 failed, 0 completed, 0.01 s. vLLM log: `404 The model 'main7b' does not exist` | Harness bug (section 6), not a limit |

- All three runs carry `reason: WARMUP_CONVERGENCE_FAILED`. Under W-e there is no convergence test, so the label is wrong for all three. `WarmupTimeoutError` subclasses `WarmupConvergenceError` and inherits its default reason code (`src/paper1/nvidia_runtime.py`, class `WarmupTimeoutError`; `nvidia_campaign.py`, warm-up `except` branch).
- On a warm-up failure the campaign loop marks the run FAILED and then `break`s (`src/paper1/nvidia_campaign.py`, the `except WarmupConvergenceError` branch of `resume_collection`). The same `break` follows `DrainFailureError`. So one local failure ends the `collect` invocation.
- The rehearsal ran 4 runs (K04, RHO092 ×2, BURST075). None was a long-input sequential cell, and none switched 7B→3B after a failure, so neither problem could show before collect.

## 2. The principle: every limit belongs to one of three classes

- **A. The limit defines the data.** Changing it changes what is measured or how it is censored, so it is pre-registered and never changed after data are seen.
- **B. The limit detects broken measurement.** When it trips, the run's data cannot be trusted, so the run fails. The failure is local to that run, though: the campaign should move on to the next run when it can confirm the engine is quiescent.
- **C. The limit is operational.** It only protects time and money and says nothing about the data. Set it with a wide margin over the expected need (at least 1.5×, sized before the stage starts). When it trips on a run, treat it like class B, never as a scientific result.

Inventory of the v4 limits (pilot / main values from `configs/nvidia-campaign-v4-pilot.toml`, `…-main.toml`, `PILOT_LIMITS` / `DEFAULT_LIMITS` in `src/paper1/nvidia_contract.py`):

| Limit | Pilot / main | Class | Why |
|---|---|---|---|
| `warmup_min_completions` | 100 / 200 | A | Signed W-e: the warm-up length |
| W-e gate (first vs last 50, ratio 1.5), W-1 (at least 10 per window) | — | A | Signed; decides whether a run is measured |
| `request_timeout_s` | 300 / 300 | A | Censoring threshold for a measured request (Gap 1) |
| `ordinary/tail_completion_target`, `…_attempt_budget` | 200, 500 / 2000, 10000 | A | Sample size per run |
| `outstanding_cap` | 512 / 512 | A | Bounds what the client admits under overload |
| Drift thresholds (5 %, 5 %, 2) | — | none (diagnostic only under W-e) | — |
| `drain_timeout_s` | 300 / 600 | B | Measurement must start from empty (Gap 8B) |
| `warmup_max_completions`, `warmup_attempt_ceiling` | 200, 220 / 400, 440 | B | A warm-up with many failed requests means a broken engine or client |
| `warmup_timeout_s` | 600 / 1800 | **C** | Under W-e the warm-up is a fixed count of requests. Time only bounds cost |
| Startup timeout (`NOMINAL_STARTUP_TIMEOUT_S`) | 600 | C | Server start |
| Stage budget caps (seconds, USD) per authorization | per authorization | C | Money; hard by approval |

## 3. Proposals

### L1. Adopt the classification of section 2 as binding

Every new limit is assigned a class in the record that introduces it. Class A limits are frozen with the scenario. Class B and C limits follow L3–L6.

### L2. The warm-up timeout is computed per cell, not fixed (class C)

**Why this does not change the science.** The warm-up ends at `warmup_min` completions (W-e), and then the queue drains to empty before measurement (Gap 8B). The timeout only decides *whether* a run gets measured, never *what* is measured. A fixed timeout does the opposite of neutral: it removes exactly the cells with the slowest requests, the longest inputs and outputs. Here it removed both P05 runs, and that is a selection bias against one end of the E1 axis. Making the timeout fit the cell removes that bias. **Lowering `warmup_min` or loosening the W-e gate would change the science, and both stay as signed.**

Options:

- **T-a. One larger fixed value** (for example pilot 1800 s, main 3600 s). Simple, but it is still wrong for some future cell, and it is generous where it isn't needed.
- **T-b (recommended). Per cell:** `warmup_timeout_s(cell) = max(nominal, 2 × warmup_min × t̂(cell) / c)`.
  - `nominal` is today's value (pilot 600, main 1800).
  - `c` is the client concurrency (1 for SEQUENTIAL).
  - `t̂(cell)` is the expected time per request, taken from the first source that exists:
    1. the median service time of that cell on the same GPU class in an earlier campaign (for main: the pilot, including the warm-up windows of failed runs);
    2. for open-loop cells, the arrival schedule (`warmup_min / λ`), which the plan already knows;
    3. otherwise, a conservative bound stated in the feasibility report (L6).
  - `t̂` and the resulting timeout are written into the scenario freeze, so they are fixed before collect.
  - Using pilot timings to set an operational limit is not fitting: no model parameter or estimator sees them.
- **T-c. No warm-up timeout;** only the attempt ceiling and the stage budget. Rejected: a slow but live engine could then burn the whole budget on one warm-up.

What T-b gives on the cells that failed (`t̂` = 6.4 s, the slower of the two medians):

| Campaign | Today | T-b | Expected need | Margin |
|---|---|---|---|---|
| Pilot P05 (100 requests) | 600 s | 1 280 s | about 640 s | 2.0× |
| Main P05 (200 requests) | 1 800 s | 2 560 s | about 1 280 s | 2.0× (today only 1.4×) |

**Main P05 would fail under today's limit if a request takes more than 9 s.** Nothing has shown that it would, but a 1.4× margin is less than the 1.5× minimum of L6.

### L3. A warm-up timeout gets its own reason code (label only)

- `WARMUP_TIMEOUT` for `WarmupTimeoutError`.
- `WARMUP_REQUEST_FAILED` for a warm-up aborted by a failed request (the 3B case).
- `WARMUP_CONVERGENCE_FAILED` is no longer emitted under W-e. Existing ledgers keep their old labels; the reports map them.

This changes no data. It is listed here only because it changes the reason codes in the ledger schema.

### L4. A failed run does not end the campaign when quiescence is confirmed

When a run fails with a class B or C reason, the harness:
1. stops the server it owns;
2. runs, by itself, the checks that the rental-1 scripts ran by hand: no launcher lock or stop fence, no GPU compute process, port 8000 closed, no process referring to the campaign directory, and `stop-owned` rc 0 (`docs/evidence/stage-c-collect-2026-11-24/c11-resume-checks-c9c-*.json`);
3. writes the result to the run's failure artifact;
4. if every check passes, clears the halted state, restarts the server for the next run and continues;
5. if any check fails, stops the campaign PARTIAL, as today.

The class B and C reasons are warm-up timeout, warm-up request failed, warm-up attempt ceiling, `WARMUP_ENGINE_NOT_WARM`, `WARMUP_ENGINE_WARMTH_UNMEASURABLE` and drain failed.

- **Still stop at once** on budget exhaustion, signal or termination, client disconnect, fingerprint change, a failed server start, or an unconfirmed stop that the checks cannot clear.
- **Circuit breaker:** stop the campaign PARTIAL after **3 consecutive** failed runs, whatever the model. That pattern points to a broken engine or harness, not to a cell. Every failed run is still reported.

Under L4 the rental-1 collect would have run all 26 runs in one invocation. The P05 seed 11 stop would have needed the checks. Seed 47 stopped cleanly.

### L5. Rerunning a failed run

- A run that failed **before measurement started** (warm-up or drain) may be rerun **once**, at the end of the same campaign, with the same seed and request sequence. Conditions:
  - its reason is class C, or class B with a cause found and fixed *before* the rerun;
  - the rerun is decided by this rule, not case by case.
- Both attempts are kept and reported (attempt 1 FAILED with its reason, attempt 2 with its result).
- No measured value of the run exists before the rerun, so the rerun cannot select on an outcome.
- A run that failed **after measurement started** is never rerun. It is reported as FAILED or PARTIAL with what was recorded.
- **Cost:** the rerun moves to the end of the run order. That is reported, and the run-order diagnostics (boot id, time since start) cover it.

### L6. Feasibility check after estimate, before freeze

After estimate and before `freeze`, a new read-only step writes a feasibility report for every planned run:
- expected warm-up time, measurement time and drain time from the time model of L2;
- the limit each phase would get;
- the ratio of the two;
- the expected whole-campaign time and cost against the main authorization.

`freeze` refuses when any ratio is below 1.5, or when the expected total is more than 70 % of the authorization (the pre-C9 rule of the operator guide, now enforced instead of read by hand).

The report also lists the cells whose `t̂` came from source 3 (a bound, not a measurement).

### L7. The rehearsal includes the extremes

The rehearsal runs, besides today's 4 runs, the following (rehearsal data are never evidence):
- the slowest cell of each run family by the L6 time model (here E1-P05 and the slowest CL and OPEN-DEV cells);
- every model switch that occurs in the run order (here 7B→3B and 3B→7B), each in the same process as an earlier run.

Its warm-up count is `warmup_min` and its measurement is cut short, as now. Cost on rental 1 would have been about 15–25 extra minutes, which is less than one manual resume.

### L8. Stage budgets

1. Every stage cap is sized before the stage starts at **at least 1.5×** its worst-case expected time and cost. A running stage is never stopped and restarted over a cap.
2. Stages check the budget **during** the stage (as collect already does per phase), not only at the start and end. On rental 1, qualify checked only at its start and end; whether estimate does the same was not checked for this record.
3. A stage that finished its work, and is found over its cap only at the final check, keeps its result. The overrun is recorded in the ledger and the evidence note, and the next stage's authorization must cover it. The rental-1 qualify attempt 1 lost about 1 h of A100 time to this.
4. A stage stopped by a signal is billed in the ledger at its elapsed time. Today it is recorded at about 0 USD (rental 1, authorization `3cf2a43c…`).

### L9. An unconfirmed-stop resolution covers one stop only

`resolve-unconfirmed-stop` runs once per campaign, and its record stays valid for later resumes. A later unsafe stop would then pass without a new check (fail-open). The resolution should bind to the stop it resolves: its reason, the run id, and the ledger digest at that time. A new unsafe stop needs a new resolution, or the L4 checks. This is a safety fix with no effect on data. It is listed here because L4 depends on it.

## 4. Rental-1 data under this record

- Nothing changes in the rental-1 campaign. The 3 failed runs stay FAILED, and none is rerun into that campaign.
- The pilot therefore has **no measured P05 run** and **no 3B closed-loop K04 run**. How the sample-size record handles that is decided there, not here. Two possible ways:
  1. derive main P05 from P02–P04 and the P05 warm-up timings, and say so;
  2. run the missing cells first on the main rental, as a separately reported top-up under these rules. A separate small rental would need qualify and estimate again, about 4 h, so it is not proposed.

## 5. Not changed by this record

- `warmup_min` (100 / 200), the W-e gate and W-1;
- `request_timeout_s` and Gap 1 censoring;
- the sample targets, the measurement windows and every estimator;
- the TRAIN / SELECTION / FINAL splits;
- the drain to empty (Gap 8B);
- the frozen pilot campaign and its data.

## 6. Out of scope: the 3B model-name 404 (Category A bug, own fix)

**A lead, inferred from reading, not verified by running.**
- `restart_server` updates the client's model name only `if not self._halted_by_watchdog` (`src/paper1/nvidia_runtime.py`).
- The backend sets `_halted_by_watchdog` at construction from the persisted `unsafe_unconfirmed_stop` (same file). The P05 seed 11 timeout persisted that flag as true. Resume 1 then started after `resolve-unconfirmed-stop`, whose record validates the stop but does not clear the persisted flag.
- `_halted_by_watchdog` is cleared only inside `stop_owned()`. If that did not run in resume 1, the first model switch (7B→3B) kept the name `main7b`.
- This fits all three observations:
  - the rehearsal switch worked (fresh campaign, flag false);
  - resume 1 failed at its first 3B run;
  - resume 2 started at a 3B run and worked, because the K04 failure did not set the flag.
- To be reproduced with a test fixture before any fix.

## 7. Validation before a build (after signature)

1. **L2:** the per-cell timeout is computed and frozen. A fixture with a 6.4 s sequential request and `warmup_min` 100 passes warm-up. A request that hangs still trips the timeout.
2. **L3:** a fixture timeout gives `WARMUP_TIMEOUT`, and a failed warm-up request gives `WARMUP_REQUEST_FAILED`.
3. **L4:**
   - a fixture campaign whose second run fails warm-up runs to the end;
   - the failed run has the check result in its artifact;
   - a fixture whose checks fail stops PARTIAL;
   - 3 consecutive failures stop PARTIAL.
4. **L6:** `freeze` refuses a plan whose P05 margin is 1.4× and accepts it at 2×.
5. **L9:** a second unsafe stop after a resolution refuses resume.
6. **Section 6:** a fixture of the rental-1 sequence (timeout, resolve, resume, 7B→3B) reproduces the 404 before the fix and passes after it.
7. The guards and the release and audit pins (test cadence rule), then the full suite at the image-build gate.

## 8. Decision

- [x] Sign L1–L9 as written.
- [ ] Sign with changes: ______
- [ ] Not now.

L2 option: [x] T-b (recommended)   [ ] T-a, values: ______   [ ] other: ______

Signed by: Nguyen Quang Tuan (quangtuanitmo18) Date: 2026-11-25 (in chat: "Ký T-b")
