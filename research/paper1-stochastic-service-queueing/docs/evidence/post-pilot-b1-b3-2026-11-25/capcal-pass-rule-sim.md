# B1: does the CAP-CAL probe design explain λ̂_cap = 3.72 against μ̂(16) = 3.27–3.57?

Date 2026-11-25. Planning simulation only: no repository edits, no network, no GPU. Numbers in
`capcal-pass-rule-sim.json` (same folder). Scripts (sha256 in the JSON):
`/private/tmp/claude-502/-Users-quangtuan-Workspace-University-PhD/4d5de379-1355-41f8-b2fe-e0a8a4a5a076/scratchpad/b1/`
(`capsim.py`, `main.py`, `replay_pilot.py`, `scan.py`, `clprec.py`, `variants.py`). The pass rule, the
ladder and the bisection are the repository's own functions, imported from the release worktree
(`paper1-v14-b3`), not re-implemented. Only the server is simulated.

## Verdict

1. **The suspected mechanism exists but is not the main effect.** A probe at 1.05 × μ(16) passes
   with probability 0.16 (regime i) and 0.18 (regime ii). But the rule fails *below* capacity just as
   often: a probe at 0.90 × μ(16) passes only 0.66 / 0.57. Over the whole search, the returned λ̂_cap
   is biased **down**, not up: median λ̂/μ(16) = 0.92 (i) and 0.89 (ii), 10–90 % range 0.76–1.05 (i)
   and 0.72–1.06 (ii). λ̂ ≥ 1.043 μ(16) occurs in 10 % (i) and 13 % (ii) of searches.
2. **The pilot's 3.72 does not support μ(16) = 3.27.** In a world with μ(16) = 3.28 (world C), the
   search returns λ̂ ≥ 3.71875 in 1.1 % of replicates. Replayed with the pilot's own arrival sequence
   and prompt order, world C fails the pilot's passing probes at 3.50 and 3.72. Every world with μ(16)
   ≤ 3.54 gets at least one of the six pilot outcomes wrong.
3. **The pilot probes point to μ(16) ≈ 3.6–3.75 on the CAP-CAL mix.** Worlds with μ(16) from 3.57 to
   3.76 reproduce all six pilot pass/fail outcomes. The best slope fit (μ(16) = 3.685) reproduces the
   pilot slopes at 4.375 and 3.94 rps to within 0.001. In that world the pilot's λ̂ = 3.72 is
   1.01 × μ(16), so the 3.72 vs 3.27 gap is mainly on the μ̂(16) side (the item-5 report attributes it
   to mark mix and estimator bias), not on the probe side. This is an inference from a deterministic
   world, not a measurement (see Limitations).
4. **Item 6: 1 600 closed-loop completions are not enough for ±2 % when prompts are drawn at random.**
   With random (iid) marks you need about 7 300 completions (~35 min) in regime i and about 2 600
   (~30 min) in regime ii. With a mark-balanced order, 1 600 suffices in regime i (sd 0.4 %) and is
   borderline in regime ii (sd-based requirement ~1 500–1 700). Server-side noise is not modelled, so
   these are lower bounds.

## 1. The coded rule (with citations)

Repository: `.worktrees/paper1-v14-b3/research/paper1-stochastic-service-queueing/`.

**R0, the starting rate.** `measure_closed_loop_r0` (`src/paper1/nvidia_commands.py:2772-2843`)
calls `measure_closed_loop_throughput` (`src/paper1/nvidia_calibration.py:2134-2228`):
- 16 closed-loop clients with zero think time (`R0_CLOSED_LOOP_CONCURRENCY = 16`, `:1277`).
- 30 s warm-up (`R0_WARMUP_SECONDS`, `:1278`), then a 120 s window (`R0_WINDOW_SECONDS`, `:1279`).
- Clients stop issuing at 150 s (`:2150`, `:2160`). r0 = (completions in (30, 150]) / 120 (`:2201-2206`).
- Requests take prompts `pool[idx]` from index 0 (`nvidia_commands.py:2740-2742`). The server is
  drained afterwards (`:2816-2828`).

**Ladder and bisection.** `capacity_search` (`nvidia_calibration.py:211-300`):
- Ladder: probes at 0.5, 1.0, 1.5 and 2.0 × r0 (`LADDER_MULTIPLIERS`, `:14`). It stops at the first
  fail (`:228-243`).
- If no probe passes, or no probe fails, the result is `CAPACITY_UNRESOLVED` (`:245-255`).
- Otherwise there are 3 bisection steps on [last pass, first fail] (`bisection_steps = 3`, `:22`;
  `:257-270`). A pass moves the low end, a fail moves the high end.
- **λ̂_cap = the low end**, i.e. the highest passing rate (`:277`, `:286`). So λ̂ lies on the grid
  r0·(0.5 + k/16), and λ̂ ≥ r0 exactly when the probe at 1.0 × r0 passes.

**One probe.** `run_poisson_probe` (`nvidia_commands.py:2845-3028`):
- Every probe re-seeds `random.Random(101)` (`:2864-2865`; `poisson_probe_seed` defaults to 101), and
  arrivals are `expovariate(rate)` until 120 s (`:2880-2888`). So all probes, at every rate, use the
  same Exp(1) sequence scaled by 1/rate, and the same prompts `pool[0..]` as R0. This means common
  random numbers across the whole search.
- **No warm-up.** Each probe starts from an empty, drained server; the previous probe is drained at
  `:2950-2963`.
- Waiting count: vLLM `waiting` is sampled 120 times, at elapsed (s + 0.5) s (`:2890-2915`).
- Dispatch is open-loop with a 512 outstanding cap (`dispatch_scheduled_requests`,
  `nvidia_calibration.py:2042-2108`; `DEFAULT_CALIBRATION_OUTSTANDING_CAP = 512`, `:1282`; pilot toml
  `[limits] outstanding_cap = 512`).
- Request timeout is 300 s (`:1281`; pilot toml `request_timeout_s = 300`).
- Observation: `_probe_observation_from_raw_evidence` (`:883-955`) averages the samples into four
  30 s subwindow means (`:936-949`).

**Pass criteria.** `evaluate_probe_pass` (`:137-203`). A probe passes only if none of these fire:
- completion ratio < 0.99 (`:174`);
- any model or server error (`:176`);
- safety cap reached (`:178`);
- resource samples < 120 (`:180`);
- dispatch-lag p99 > max(5 ms, 0.05/λ) (`:183-185`);
- OLS slope of the four subwindow means against subwindow centres > 0.01·λ per s
  (`_queue_slope_per_second`, `:124-134`; `:187-191`);
- q̄₄ > q̄₁ + max(2, 0.02·λ·120) (`:193-195`).

The runbook text (`docs/specs/2026-10-13-paper1-nvidia-rental-runbook.md:244-254`) matches the code
and calls these thresholds an "operational calibration convention", not a stability proof. The DR-4
record (`docs/decisions/2026-11-14-paper1-dr4-campaign-v4.md:205-213`) adds only the ±5 % host-identity
check.

**In the simulation:**
- Dispatch lag is 0 and 120 resource samples are present, so these two checks always pass.
- Timeouts (T > 300 s) count as errors.
- The 512 cap is checked at every arrival.
- `waiting` = requests not yet admitted to one of the K = 16 slots.

## 2. World and capacity

- The truth world is the item-5 world (`sample-size-paired-sim.md` §1): K = 16 slots, FCFS
  admission, serial prefill a_p + b_p·L with priority over decode (φ = 1), and decode step
  s(c) = s1·c^θ.
- Primary world: **A** (scale 1.0). Sensitivity worlds: **B** (×1.03) and **C** (×1.0873, the literal
  μ̂(16) = 3.27).
- Marks (L, M, N) are drawn iid from the 7 920 TRAIN rows (seed 11, NATURAL_EOS).
- **Regime (ii)**, M* = 1024:
  - Keep L from the pool row.
  - Replace N by a draw from the step-2 probe rows (`results-main7b.jsonl`, phase "a", 120 rows per L
    mark), with N := min(n, 1024). Rows at n = 2048 become 1024.
  - The prefill and decode-step laws are unchanged. **The decode law at N up to 1024 (context up to
    about 6.4k tokens) is an extrapolation**: the world's step time does not grow with context.
- True μ(16) is D₁₆/τ₁₆ (completions per second of time with 16 occupied) from closed-loop K = 16
  runs: 3 seeds × 200 000 requests (i) or × 100 000 requests (ii).

| world | μ(16) regime (i) | μ(16) regime (ii), M* = 1024 | E[N] (i) / (ii) |
|---|---|---|---|
| A (primary) | 3.564 | 1.497 | 220 / 659 |
| B (×1.03) | 3.460 | 1.453 | |
| C (×1.0873) | 3.277 | 1.376 | |

## 3. Probability that a single coded probe passes

There are 2 000 replicates per cell. Each replicate draws a fresh arrival sequence and a fresh mark
sequence. The 95 % Wilson CI half-width is ≤ 0.022.

| true load λ/μ(16) | 0.80 | 0.85 | **0.90** | **0.95** | **1.00** | 1.025 | **1.05** | 1.075 | **1.10** | 1.15 | 1.20 |
|---|---|---|---|---|---|---|---|---|---|---|---|
| A, regime (i) | 0.90 | 0.82 | **0.66** | **0.49** | **0.31** | 0.22 | **0.16** | 0.09 | **0.05** | 0.01 | 0.005 |
| A, regime (ii) | 0.80 | 0.72 | **0.57** | **0.44** | **0.28** | 0.22 | **0.18** | 0.12 | **0.09** | 0.04 | 0.02 |
| B, (i) / (ii) | 0.89 / 0.81 | 0.80 / 0.70 | 0.68 / 0.57 | 0.48 / 0.41 | 0.30 / 0.30 | 0.23 / 0.21 | 0.15 / 0.16 | 0.10 / 0.12 | 0.07 / 0.10 | 0.02 / 0.04 | 0.00 / 0.02 |
| C, (i) / (ii) | 0.88 / 0.80 | 0.77 / 0.68 | 0.65 / 0.54 | 0.50 / 0.43 | 0.30 / 0.28 | 0.21 / 0.23 | 0.17 / 0.18 | 0.10 / 0.11 | 0.05 / 0.10 | 0.02 / 0.04 | 0.00 / 0.02 |

- Almost all failures come from QUEUE_SLOPE (and QUEUE_DRIFT). There were no timeouts or cap hits at
  these loads.
- The pass curve is flat: about 0.66 at 0.90 and 0.16 at 1.05. A deterministic fluid queue would
  switch from pass to fail at about 1.01. The waiting count over 120 s from an empty start is a noisy
  random walk, and the slope threshold (0.01·λ ≈ 0.036 /s in (i), 0.015 /s in (ii)) is small compared
  with that noise.
- Regime (ii) is noisier: only about 180 arrivals per probe, and mean residence about 11 s.

**Diagnostics** (world A; NOT the coded rule; 1 000 replicates):
- A 120 s pre-warm at the probe rate moves the curve only a little: 0.74 / 0.61 / 0.45 / 0.23 / 0.10
  at 0.90 / 0.95 / 1.00 / 1.05 / 1.10 in (i). Noise, not the empty start, dominates.
- The already-existing knobs `poisson_window_duration_s = 480` and `poisson_subwindow_seconds = 120`
  sharpen the curve to 0.95 / 0.81 / 0.41 / 0.09 / 0.005 (i) and 0.85 / 0.65 / 0.35 / 0.13 / 0.03 (ii).
  The search with them gives λ̂/μ median 0.96 [p10 0.89, p90 1.02] (i) and 0.94 [0.85, 1.03] (ii).
  These knobs change thresholds and an estimator, so using them would be a Category B change.

## 4. What the coded bisection returns

There are 2 000 full `capacity_search` replicates per cell. Each replicate uses common random numbers
across R0 and its probes, exactly as coded.

| world, regime | λ̂/μ(16) p10 | **median** | p90 | mean | P(λ̂ > μ) | P(λ̂ ≥ 1.05 μ) | r0/μ p10–p90 | unresolved |
|---|---|---|---|---|---|---|---|---|
| A, (i) | 0.764 | **0.917** | 1.045 | 0.909 | 0.21 | 0.087 | 0.945–1.052 | 0 |
| A, (ii) | 0.720 | **0.892** | 1.059 | 0.892 | 0.22 | 0.115 | 0.952–1.058 | 3 |
| B, (i) / (ii) | 0.765 / 0.710 | 0.917 / 0.893 | 1.041 / 1.060 | 0.910 / 0.885 | 0.20 / 0.20 | 0.083 / 0.109 | 0.947–1.053 / 0.952–1.055 | 0 / 2 |
| C, (i) / (ii) | 0.761 / 0.696 | 0.910 / 0.890 | 1.042 / 1.059 | 0.906 / 0.886 | 0.20 / 0.21 | 0.088 / 0.113 | 0.946–1.058 / 0.950–1.059 | 0 / 2 |

- The mechanism is structural:
  - r0 is itself a C16 closed-loop throughput, so r0 ≈ μ(16) ± 5 %.
  - The ladder probe at 1.0 × r0 passes in only 29 % of searches (A, i). When it fails, the search
    bisects inside [0.5, 1.0] × r0, so λ̂ < r0.
  - λ̂/r0 in A (i): 0.9375 in 26 % of searches, 1.0 in 20 %, 1.0625 (the pilot's outcome) in 7.4 %,
    and 1.125 or more in 1.6 %.
- "Unresolved" means the 0.5 × r0 probe failed. This happened 2–3 times per 2 000 searches in
  regime (ii).

## 5. Does this explain the pilot's 3.72 against 3.27–3.57?

**Pilot path** (main7b, `analysis-extract-001/estimate.json`): r0 = 3.50. The probes went pass 1.75,
pass 3.50, fail 5.25, fail 4.375, fail 3.9375, pass 3.71875, so λ̂ = 1.0625 × r0.

**Exact replay.** The pool order is the TRAIN OPEN-DEV-LONG-RHO075 seed-11 run in idx order. Its
first 546 rows reproduce the R0 mark counts exactly. N for those prompts comes from that run.
- World A, at the pilot's six rates, gives the same six pass/fail outcomes as the pilot, with similar
  queue traces. At 5.25 rps: world [28.0, 72.0, 119.0, 170.9], pilot [25.9, 68.6, 113.5, 161.6].
- World A's own search gives r0 = 3.433 and λ̂ = 3.648, along the same path.
- World C fails at 3.50 and 3.72, and its own search returns 3.233.

**Scale scan.** All world times were multiplied by 0.88–1.18, with the exact pilot sequence:
- Scales 0.95–1.00 match all six outcomes. That is μ(16) = 3.57–3.76 on the population mix.
- Scales ≥ 1.01 (μ ≤ 3.54) miss the 3.72 pass. Scales ≥ 1.07 (μ ≤ 3.34) also miss the 3.50 pass.
- The best slope fit is scale 0.97: μ(16) = 3.685, r0 = 3.55 (pilot 3.50), λ̂ = 3.77. Its slopes at
  4.375 / 3.94 rps are 0.568 / 0.120, against the pilot's 0.568 / 0.121.

**Probability of the pilot outcome**, P(λ̂ ≥ 3.71875) over random replicates:
- 10.4 % in world A (μ = 3.56);
- 4.5 % in world B (μ = 3.46);
- 1.1 % in world C (μ = 3.28).

**Conclusion.** The probe design can return a λ̂ above μ(16), but only in a minority of searches, and
on average it under-reads. Against μ = 3.57 (world A), 3.72 is a roughly 90th-percentile outcome. It
is not implausible, but the rule does not systematically produce it. Against μ = 3.27 it is a roughly
1-in-100 outcome, and it contradicts the pilot's own probe traces. The pilot probe data fit
μ(16) ≈ 3.6–3.75 best. So the reviewer's premise ("μ̂(16) = 3.27 is the saturation rate and λ̂_cap is
inflated by the probe") is not supported. The more likely reading:
- μ(16) on the uniform 4-mark mix is about 3.6–3.7.
- λ̂_cap = 3.72 is about 1.00–1.04 × μ(16).
- μ̂(16) = 3.27 is low, because the 220-request K16 run is heavier than the mix and the estimator has
  its own downward bias (item 5).

The probe rule still has a real weakness: its run-to-run spread is about ±14 % (p10–p90 of λ̂/μ). A
single CAP-CAL is therefore a weak basis for ρ_nom, and for the ±5 % host-identity check (DR-4 R4.12)
it is almost uninformative. Two independent coded CAP-CALs on the same world differ by more than 5 % in
78 % (i) and 81 % (ii) of pairs (1 000 pairs, `hostid.py`). This ignores the fact that a real re-run reuses the
same pool and seed 101, which removes the mark and arrival components; the server-noise share is not modelled.

## 6. Closed-loop k = 16 length for ±2 % (95 %) on μ(16)

Setup: world A, 1 000 replicates per n. The estimator X is the number of completions in a window of
n/μ seconds after a 30 s warm-up, divided by the window length, as R0 computes it. "n needed" is
n·(1.96·sd/0.02)². Minutes include the 30 s warm-up.

| regime | n = 1 600: sd, q95 abs err | n = 3 200 | n = 6 400 | n needed (iid marks) | minutes | D₁₆/τ₁₆ needed |
|---|---|---|---|---|---|---|
| (i) iid marks | 2.25 %, 4.4 % (8.0 min) | 1.53 %, 3.0 % | 1.05 %, 2.0 % | **≈ 7 300** | **≈ 35** | ≈ 5 500 (q95 1.9 % at 6 400) |
| (ii) iid marks | 1.30 %, 2.6 % (18.3 min) | 0.92 %, 1.8 % | 0.65 %, 1.4 % | **≈ 2 600** | **≈ 30** | ≈ 2 000 |
| (i) mark-balanced order | sd 0.37 % | 0.24 % | 0.18 % | ≈ 200 | — | — |
| (ii) mark-balanced order | sd 1.04 % | 0.69 % | 0.49 % | ≈ 1 500–1 700 | ≈ 18–19 | — |

- In regime (i), the variance comes almost entirely from the mark mix (E[N | M] ranges from 32 to
  492).
- The mark-balanced rows use blocks of the four marks in shuffled order. Their q95 absolute error
  (about 1.3–1.7 %) is mostly a target shift: the uniform-mark μ differs about 1.3 % from the pool-mix
  μ. Only the sd column is comparable.
- **Check of the reviewer's 1 600:**
  - Not sufficient with random marks: ±4.4 % in (i), ±2.6 % in (ii).
  - Sufficient in (i) only if the mark order is balanced.
  - About right in (ii) with a balanced order.
  - All of these exclude server noise, so they are lower bounds.

## 7. Limitations

1. **The world is deterministic given the marks.** It has no batch nondeterminism (the step-2 probe
   found N changes with batch composition: median |ΔN| 24–48 tokens), no client turnaround gap in the
   closed loop, no dispatch lag and no vLLM scheduler detail (chunked-prefill token budget, KV block
   waits). Real pass curves are probably even flatter, and §6 sizes are lower bounds.
2. **Regime (ii) decode law is extrapolated.** Step time does not grow with context length, and
   KV-cache preemption is not modelled. μ(16) = 1.50 for M* = 1024 is likely optimistic, and
   continuous-batching behaviour at N ≈ 1 000 has not been measured.
3. **Regime (ii) N sample is small and simplified.** N is 120 rows per mark, phase "a" only, drawn
   independently of L within a mark (the probe shows Spearman L–N = 0.29 for mark 1024). L comes from
   the TRAIN pool, not from the probe prompts.
4. **The replay and scale scan reuse N from the ρ = 0.75 run.** The probes' actual N for the same
   prompts may differ. The scale scan is one-dimensional and deterministic, so "μ ≈ 3.57–3.76" is a
   consistency interval, not a confidence interval.
5. **Replicates use iid TRAIN-pool marks.** A real campaign uses one fixed ordered pool (5 500 rows of
   one run), so its replicate is the choice of pool. Common random numbers within a search are
   modelled.
6. **vLLM `waiting` is treated as "not admitted to the 16 slots".** The pilot replay suggests the
   magnitudes agree (§5), but the semantics were not verified.
7. **Data.** Inputs were TRAIN data, the pilot CAP-CAL evidence and the step-2 probe (TRAIN sample).
   No FINAL or SELECTION rows were read or fitted here. The inherited world A was validated against a
   SELECTION run in item 5, for comparison only.
8. **Nothing here is a recommendation that has been approved.** The 480 s window variant and the
   balanced-mark closed loop would change thresholds and estimators. Both are Category B and need a
   decision record and sign-off first.
