# Paper 1, campaign v4: the warm-up convergence rule fails by construction (W1). Note for decision

Status: **DRAFT, 2026-11-23, not signed.** This is Category B: it is about a convergence criterion
and warm-up sizes. Nothing is changed here. Found by the T9 rerun, finding W1
(`docs/evidence/t9-rerun-2026-11-23/`).

## What T9 showed (verified by running)

- In the reduced pilot on the CPU pod, every main7b run failed with `WARMUP_CONVERGENCE_FAILED`, each
  within about a minute of its server start.
- The runs: `OPEN-DEV-RHO040` (open loop), `CL-MIX1-K04` (closed loop) and `CL-MIX1-K01`.
- Calibration (estimate) on the same fake engine converged.
- The failure artifact had no numbers. The commit with this note adds them (Category A,
  `warmup_failure_detail`): the error, thresholds, plan, counts, every window, and the consecutive
  drifts.

## Why the rule was never exercised before

`tests/v4_pilot_collect_fixtures.py` replaces the whole warm-up with `_warmup_runner`. That stub
returns `converged: True` and synthetic windows (`default_converged_warmup_windows()`). So the e2e
collect tests, the rehearsal tests and T8 pass without running the real convergence check on real
arrivals. T9 was the first run of it (inferred from reading).

## The rule (from code, `src/paper1/nvidia_runtime.py`)

- Warm-up completions are grouped into 50-completion windows, ordered by completion time.
  - Each window has a median service time, `rps = 49 / span`, and a mean queue depth.
  - At most `max(4, warmup_max // 50)` windows exist.
- Convergence is checked only when `completed` is a multiple of 50, between `warmup_min` and
  `warmup_max`, and at least 4 windows exist.
- It compares the **last two** windows: latency drift ≤ 5 %, rps drift ≤ 5 %, queue drift ≤ 2.
- `verify_warmup_result` applies the same test to the last two windows of the returned result.
- **Pilot** (`warmup_min 100`, `warmup_max 200`, ceiling 220): the cap is 4 windows, so there is
  **exactly one check**, at 200 completions.
- **Main, final and dev** (200 / 400 / 440): checks at 200, 250, …, 400, so at most 5.

## Why it fails (simulation of the decision rule, not a run of the harness)

**The rps criterion measures the arrival process, not the engine.** With open-loop Poisson arrivals,
a 50-completion window's rate has a relative standard error of about `1/√49 ≈ 14 %`. Two consecutive
windows then differ by more than 5 % most of the time.

Simulation, 20 000 trials: Poisson arrivals at 4.9 rps, which is `0.4 × λ_cap` of the T9 7B; service
200 ms plus 10 ms per token, tokens uniform 50–300.

| Case | P(one rps check ≤ 5 %) |
|---|---|
| Open loop, Poisson | **0.20** |
| Closed loop, concurrency 4 | **0.47** |

These numbers are for the rps term alone. The latency-median and queue terms can only lower them.

- **Pilot:** one check, so a run passes warm-up roughly 1 time in 5 (open loop). That matches T9:
  3 of 3 failed.
- **Main:** up to 5 correlated checks. The chance that none passes is still large, so on the A100,
  whose arrivals are just as random, a substantial share of real runs would fail warm-up. This is
  inferred, not measured.

The fake engine is not the cause. Its service is less variable than an A100's, which makes it
*easier* to pass.

## Options (for decision)

- **W-a. Drop the rps term for open-loop cells** (recommended).
  - In an open-loop cell the arrival rate is fixed by the frozen schedule, so the window rps
    measures sampling noise.
  - Keep latency-median drift and queue drift as the "engine is warm" signals.
  - For closed-loop cells rps is an engine output, so it stays, with W-b's tolerance.
- **W-b. Make the tolerances sampling-aware.**
  - The drift bound becomes a multiple of the expected sampling error of a 50-completion window:
    rps bound ≈ `k·√(2/49)`, and the latency bound from a bootstrap of the window's service times.
  - `k` is signed, e.g. 2.
- **W-c. More checks.**
  - Let convergence be checked at every completion past `warmup_min`, over a sliding pair of
    windows, not only at multiples of 50.
  - Or raise the pilot's warm-up to 200 / 400 like main, so that it has as many checks as main.
  - On its own this does not fix the open-loop rps term.
- **W-d. Keep the rule and accept the failures**: runs would be PARTIAL. Not recommended, because
  it cuts collected data for a non-engine reason.

Whatever is chosen, it must be validated before a build by exercising the real warm-up path:
1. A test that replaces `_warmup_runner` with the real `run_warmup` against the fake engine, with
   Poisson arrivals.
2. A simulation of pass rates under the A100 service-time spread.

## Not changed by this note

Measurements after warm-up; the drain to an empty state before measurement (Gap 8B); the warm-up
sizes of main and final unless W-c is chosen; every estimator.

## Decision

- [ ] W-a   - [ ] W-b (k = __ )   - [ ] W-c (which part: ______ )   - [ ] W-d

Signed by: __________________ Date: __________
