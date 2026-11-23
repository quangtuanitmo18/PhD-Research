# Paper 1, campaign v4: the warm-up convergence rule fails by construction (W1). Note for decision

Status: **SIGNED 2026-11-23: W-e, with the pilot check of its assumption.** The researcher signed in
chat ("Ký W-e (kèm mục kiểm giả định ở pilot) — Nguyen Quang Tuan (quangtuanitmo18), 2026-11-23").
Signer: Nguyen Quang Tuan (quangtuanitmo18).
- The signed text is this file at the commit that records the signature; its SHA-256 is in that
  commit message. Any later change is an appended amendment.
- History: drafted 2026-11-23, extended after the review of 2026-11-23, and given the pilot-check
  item before signing. This is Category B: it is about a convergence criterion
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

## Why it fails: first, simplified simulation (superseded by the extended one below)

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

## Review of 2026-11-23: the questions to answer before deciding

### 1. What warm-up is for (from code, verified by reading)

After warm-up, every cell drains to empty before measurement.
- `plan_cell_warmup` sets `drain_before_measurement: True` and the label `finite-window empty-start`
  for every cell (`src/paper1/nvidia_campaign.py:307-334`).
- `verify_drain_evidence` refuses unless `drained` is true, `active_after_drain == 0` and
  `waiting_after_drain == 0` (`src/paper1/nvidia_runtime.py:4481-4490`). It runs after the warm-up
  and before the run's measurement (`nvidia_campaign.py`, warm-up/drain block of `resume_collection`).
- The signed Gap 8B-1 (`docs/decisions/2026-11-11-paper1-gap8b-measurement-origin-amendment.md`)
  makes the drained empty state the measurement origin, and the model simulates from empty.

So warm-up's only job is **engine warmth** (allocations, kernels, caches), not a steady-state queue. A
criterion that asks for queue or latency stationarity checks something the measurement does not use.

### 2. Extended simulation (a model of the rule, not a run of the harness)

Tool and output: `docs/evidence/warmup-sim-2026-11-23/` (`warmup_rule_sim.py`, `results.json`,
`run.log`, `cold_power.py`, `cold-power.json`, `natural-lengths-wp2a.json`).

- **Engine (assumed, vLLM-like).** The engine is already warm, so every failure is a **false
  failure**.
  - It runs up to 16 sequences (the signed `max_num_seqs`), with FCFS admission.
  - Prefill is 30 ms (7B) or 15 ms (3B).
  - An iteration takes `t1·(1 + 0.03·(n − 1))` with n running, where `t1` is 12 ms (7B) or 7 ms (3B).
  - Burn-in: 300 completions.
  - `λ_cap` is the throughput of a saturated closed loop at k = 16: 7.37 rps (7B), 12.65 rps (3B).
- **Output lengths N (data source and its limits).**
  - MIX1 is the four marks M ∈ {32, 128, 256, 512} with equal weight, and N = min(M, X).
  - X is drawn from the 240 natural-EOS outputs at M = 512 of the WP2a MLX Qwen2.5-7B runs
    (`data/interim/wp2a-full-seed{11,29,47}-*/raw/*/requests.parquet`).
  - Check: the model gives 59.6 % of N capped at M = 128, and the observed M = 128 rows give 59.6 %.
  - **Limits:**
    - the prompts are the synthetic v2 filler bank, not the real-prompt pool (no real-prompt
      generation exists yet);
    - the runs were on MLX, not vLLM;
    - X is 7B's distribution, also used for 3B.
- **Cells.**
  - Open loop, Poisson at ρ ∈ {0.20, 0.40, 0.60, 0.75, 0.85, 0.92}.
  - Closed loop, k ∈ {1, 2, 4, 8, 12, 16}.
  - 7B and 3B.
  - Pilot warm-up (100 / 200) and main warm-up (200 / 400).
  - 2000 trials per cell.
- **What the harness measures.** Latency is client latency (completion − arrival, as the harness
  windows do). Queue depth is the number waiting at arrival. Window rps = 49 / span.

**Pass rate on a warm engine.** The target is ≥ 0.99 per run in every cell. The table gives the
minimum over cells and the number of cells, out of 48, that meet the target. Full table:
`run.log` / `results.json`.

| Option | What it checks | Min pass rate | Cells ≥ 0.99 |
|---|---|---|---|
| W0 (today) | latency-median, rps and queue drift, all ≤ thresholds, last two windows at 200, 250, … | 0.020 | 0 / 48 |
| W-a | W0 without rps for open loop | 0.104 | 0 / 48 |
| W-b (k = 2) | every term bounded by 2 × its sampling SE | 0.504 | 20 / 48 |
| W-c | W0 terms, checked at every completion past 200 | 0.020 | 9 / 48 |
| W-a-tpt | W-a with the median per-token time S/N instead of latency | 0.455 | 24 / 48 |
| W-b-tpt | W-b with per-token time | 0.291 | 14 / 48 |
| **W-e** | fixed warm-up of `warmup_min`; gate: first-window per-token time ≤ 1.5 × last-window | **1.000** | **48 / 48** |

**Reading.**
- Every convergence *gate* fails the target somewhere.
- The worst cells are the pilot sizes, which have one check, and high ρ.
  - At ρ = 0.92, queue and latency vary heavily between windows even in steady state, as the review
    expected.
  - The latency median of a 16× mixture jumps between modes. W-a fails because of that term, not
    the rps term.
- Per-token time helps but still varies with batch occupancy, and occupancy varies with load.
- **The previous recommendation (W-a) is withdrawn**: 0 of 48 cells meet the target.

**W-e's power on a cold engine** (`cold-power.json`).
- **Assumed cold model, not measured:** per-token time × `1 + (f − 1)·e^(−j/τ)` for the j-th
  warm-up request.
- The gate blocks (passes ≤ 8 %) when f ≥ 3 and τ = 30.
- It lets through short transients (τ = 10) and mild long ones (f = 2, τ = 30). Those are warm by
  the end of the fixed warm-up: the residual excess at request `warmup_min` is
  `(f − 1)·e^(−warmup_min/τ)`, i.e. ≤ 4 % of (f − 1) for τ = 30 and `warmup_min = 100`. The drain to
  empty follows anyway.
- What W-e cannot see is an engine that stays slow beyond `warmup_min` with no early peak. No
  window-comparison rule sees that either, since it looks stationary.
- **Limit:** the real cold-start profile of vLLM on an A100 is unknown here. The first real runs
  should record it (the T9/A100 warm-up windows are now in the failure artifact and, under W-e, in
  the run bundle as diagnostics).

## Options (for decision)

- **W-e (recommended after the extended simulation).**
  - Warm-up is a fixed, pre-registered `warmup_min` completions (pilot 100, main 200, as signed). It
    ends there, then drains to empty.
  - The convergence statistics (windows, drifts, per-token time per window) are computed and
    recorded as **diagnostics only**.
  - The one gate is the coarse engine-warmth check: median per-token time S/N of the first
    50-window ≤ 1.5 × that of the last 50-window. If it fails, the run is
    `WARMUP_ENGINE_NOT_WARM` (PARTIAL), and the diagnostics are recorded.
  - `warmup_max` and `warmup_attempt_ceiling` keep their role as safety bounds (an attempt or
    timeout overrun still fails).
- **W-b / W-a-tpt.** They meet the target in about half the cells; to make them pass everywhere,
  larger windows or more checks would be needed, and so a longer warm-up. Not recommended.
- **W0 / W-a / W-c.** They fail by construction (0–9 of 48 cells). Not recommended.
- **W-d.** Keep W0 and accept the PARTIAL runs: at ≥ 70 % false failures, most of the data would be
  lost. Rejected.

**Pilot check of W-e's assumption** (added at the researcher's request before signing, 2026-11-23;
no code change).
- The check: in the pilot analysis, compare the per-token time (S/N, within mark and load) of the
  last warm-up window with the measurement phase. Do this for the first run after each server start
  (the 7B first start, after the 3B switch, …).
- If the measurement phase still shows a warming trend (the engine was not fully warm when the
  warm-up ended), decide **in writing** whether the FINAL warm-up length changes. That decision comes
  **before the sample-size record is signed**. No adjustment after FINAL data has been seen.
- The warm-up windows are already in the bundle as diagnostics.

Before a build, whatever is chosen is validated on the real warm-up path:
1. A test that replaces the `_warmup_runner` stub with the real `run_warmup` against the fake
   engine, with Poisson arrivals, at a low and a high ρ.
2. The T9 reduced pilot, which ran W0 and failed 3 of 3 runs, passes its warm-up.

## Not changed by this note

Measurements after warm-up; the drain to an empty state before measurement (Gap 8B); the warm-up
sizes of main and final unless W-c is chosen; every estimator.

## Decision

- [x] W-e (with the pilot check of its assumption)   - [ ] W-b (k = __ )   - [ ] W-a-tpt   - [ ] other: ______

Signed by: Nguyen Quang Tuan (quangtuanitmo18) Date: 2026-11-23 (in chat: "Ký W-e (kèm mục kiểm giả định ở pilot)")

## Implementation note (appended 2026-11-23, after signature; the signed text above is unchanged)

How W-e is implemented. This is not a change of the rule.

- **"First and last window" means the first and the last 50 requests in dispatch order** among the
  completed warm-up requests.
  - Completion order would hide a cold engine: slow early requests complete late and fall into later
    windows. The first implementation used completion order, and its own cold-engine test caught
    this.
  - The simulation was re-run with the dispatch-order gate
    (`docs/evidence/warmup-sim-2026-11-23/`, option `W-e-dispatch`). It passes 48 / 48 cells, with a
    minimum pass rate of 1.000 on a warm engine.
- **Decode time per token.** The engine-side decode time (vLLM `generation_time`, metric-names note
  M3) divided by N − 1 is used first. The client's first-token-to-last span is used only when the
  engine reports none. Either way it is free of queueing and prefill.
- **Refusal codes.**
  - `WARMUP_ENGINE_NOT_WARM` when the ratio exceeds 1.5.
  - `WARMUP_ENGINE_WARMTH_UNMEASURABLE` when a real warm-up (with observations) has fewer than 100
    per-token times, or fewer than 10 among the first 50.
  - Both are recorded in the ledger and the failure artifact with the warm-up detail.
- The window drifts are returned with `drift_role: DIAGNOSTIC_ONLY`, and `warmup_rule` names W-e.
