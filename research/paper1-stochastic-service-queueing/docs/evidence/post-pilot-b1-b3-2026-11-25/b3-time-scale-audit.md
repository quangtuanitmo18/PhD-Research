# B3: time-scale audit of signed parameters under M* = 1024 (read-only audit, 2026-11-25)

Paths are relative to `research/paper1-stochastic-service-queueing/` of the worktree `paper1-v4-run-limits`. Line numbers are those of HEAD `ef191a1` of that worktree; the files moved by a few lines while the audit ran, so treat them as +-30 lines. Nothing was run on a GPU. Everything below is **inferred from reading code and signed records plus arithmetic on the scaling inputs**, not measured under M*.

## 0. Scaling inputs used

| Quantity | Now (caps 32/128/256/512) | Under M* = 1024 | Basis |
|---|---|---|---|
| Mean output tokens, MIX1 | 222 | 662 (x3.0) | given; per mark 505 / 501 / 784 / 857 |
| Mean service time S at c = 1 (7B) | 2.66 s | about 7.9 s (662 x 11.8 ms + prefill about 0.1 s) | pilot 1 E[S0]; 11.5-12 ms per token |
| Mean S at c = 16 (7B) | about 4.3 s (16 / 3.72) | 11.6 s (662 x 17.5 ms) to 14.5 s (16 / 1.1) | 16-19 ms per token at c = 16 |
| Longest single S at c = 16 | about 9.7 s (512 x 19 ms) | about 20 s (1024 x 19 ms + prefill) | |
| Closed-loop / open-loop capacity (7B) | 3.72 rps (3.3 if mu(16)) | about 1.24 rps (1.1) | x3 |
| 3B | lambda_cap 6.04 rps | about 2.0 rps | x3.0 as instructed |
| Warm-up of 100 / 200 completions, c = 1 | 266 s / 532 s | 790 s / 1 580 s | |
| Warm-up 100 / 200 completions, open loop rho 0.20 | 134 s / 269 s | 403 s / 806 s | warmup_min / (rho x lambda_cap) |
| 2 000 completions at c = 1 | 5 320 s | 15 800 s | |
| 10 000 completions open loop rho 0.92 | 2 920 s | 8 770 s | |
| DEADLINE-CAL, 1 100 rows at rho 0.40 (7B / 3B) | 739 s / 455 s | 2 218 s / 1 375 s | rows / (0.4 x lambda_cap) |

Cross-check of the inputs against rental 1: estimate took 3 346 s there (16:11-17:07Z). My model of the estimate stage (2 x R0 150 s, 2 x 7 probes of 120 s plus drain, DEADLINE-CAL 739 + 455 s) gives about 3 600 s, so the arithmetic is on the right scale.

Scale-free observation used throughout: if every arrival rate scales with capacity, everything counted in *requests or completions* (queue lengths, backlog in requests, counts of windows, batch lengths in completions, outstanding cap) is unchanged at the same rho when the time axis is stretched by 3. Everything counted in *seconds* is 3x too short unless it is derived from a measured time.

## 1. Table

Verdicts: UNAFFECTED, SCALES_AUTOMATICALLY (derived from measured quantities), MUST_RESIZE. "Signed" = in a signed record; "Op" = operational only (class C or code constant not in a signed record).

| # | Parameter | Defined at | Signed value | Meant to cover | Implied now -> under M* | Verdict, proposed value, rationale |
|---|---|---|---|---|---|---|
| 1 | `request_timeout_s` (class A, Gap 1) | `configs/nvidia-campaign-v4-main.toml:59`, `-pilot.toml:53`; `src/paper1/nvidia_contract.py:300,309`; `nvidia_runtime.py:60` (NOMINAL_REQUEST_TIMEOUT_S) | 300 s | Censoring threshold of one request (client clock, W + S) | 113 x E[S0] -> 38 x E[S0]; 31x -> 15x the longest S | **UNAFFECTED for S** (S <= about 20 s, so P(S > 300) = 0 barring an engine stall). The risk is T through queueing and it depends on calibration: see section 4. Keep 300 (class A, changing it changes what is measured); the scale-equivalent value would be 900 s, not proposed. |
| 2 | Backend inactivity timeout (note D2, runtime-config sources) | signed 2020-11-20 D2; code defaults `src/paper1/nvidia_commands.py:2311,2571,2631` (15 s), `:7053` (30 s) | = request_timeout_s (300 s) on the production path | Per-read timeout, must never fire before the total deadline | A first byte can wait in vLLM's queue; S up to about 20 s | **UNAFFECTED** provided the runtime-config really carries 300. The 15/30 s code defaults would cut requests that run 20 s, so add `request_timeout_s = 300` to the pre-C check list (Op). |
| 3 | `drain_timeout_s` main / pilot (class B, Gap 8B) | main toml:60, pilot toml:54; contract.py:301,310; D2 applies it to every drain wait (R0, Poisson, DEADLINE-CAL, lifecycle) | 600 s / 300 s | Reach an empty engine before measurement and between runs | Stable run: tail of one S (<= 10 s) plus a few queued -> <= 20 s + backlog, under 60 s. Probe at 2 x r0: backlog 120 s of work at window 120 s (scale-free if the window is **not** stretched) or 360 s if the window becomes 360 s (item 11) | Main **UNAFFECTED** (600 / 360 = 1.67, over 1.5). Pilot **MUST_RESIZE (signed) only if item 11 is adopted**: 300 -> 600 (300 / 360 = 0.83 fails). If the Poisson window stays 120 s, UNAFFECTED. |
| 4 | `warmup_min_completions` (class A, W-e) | main toml:61, pilot toml:55; contract.py:303,312 | 200 / 100 | Fixed warm-up count; engine warmth gate follows | Count unchanged; time 266/532 s -> 790/1 580 s at c = 1 | **UNAFFECTED** (a count, per signed W-e). The gate (item 6) is relative. |
| 5 | `warmup_max_completions`, `warmup_attempt_ceiling` (class B) | main toml:62-63, pilot toml:56-57 | 400/440, 200/220 | A warm-up with more than 10 % failed attempts means a broken engine | Counts | **UNAFFECTED.** |
| 6 | W-e gate: first vs last 50 dispatched, ratio 1.5; W-1 >= 10 per-token times per window | `nvidia_runtime.py:4282-4283`; decisions 2026-11-23 | 1.5, 50, 10 | Engine is warm (decode time per token) | Per-token time does not depend on the cap; more tokens per request reduce noise | **UNAFFECTED.** |
| 7 | `warmup_timeout_s` nominal (class C, floor of T-b) | main toml:64, pilot toml:58; contract.py:305,314; `nvidia_runtime.py:62`, `nvidia_campaign.py:268` | 1 800 s / 600 s | Floor under `max(nominal, ceil(2 x expected))` (`src/paper1/nvidia_feasibility.py:1-20,_entry`) | Pilot K01 (c = 1, 100 x 7.9 s) = 790 s vs 600 s; main K01 1 580 s vs 1 800 s (1.14x, below the 1.5 rule). With E1 at 1024: P05 2 480 s (main), 1 240 s (pilot) | **SCALES_AUTOMATICALLY if, and only if, the timing prior is built from a campaign at M*** (open-loop cells use lambda_cap from CAP-CAL at M*, also automatic). **MUST_RESIZE (signed floor)** if pilot 2 freezes without an M* prior: pilot 600 -> 1 800 s, main 1 800 -> 3 600 s (2 x 1 580 = 3 160 rounded up). Hazard H1 below. |
| 8 | Timing prior reuse across caps | `src/paper1/nvidia_timing_prior.py` (keyed by model/stage/cell and GPU name only; no output cap or amendment id; `validate_timing_prior` and `compute_warmup_timeouts` never read `output_max_tokens`) | not a signed value | Expected warm-up time for T-b | A rental-1 prior says K01 median 2.66 s; real under M* 7.9 s, so T-b = max(600, 2 x 266) = 600 s against a true 790 s: **the same failure as P05 on rental 1** | **MUST_FIX (Op, code A, no signed change):** record the cap table (or the campaign/amendment id) in the prior and refuse a mismatch at freeze. Until then, pilot 2 must not use a rental-1 prior. |
| 9 | `outstanding_cap` (class A) | main toml:65, pilot toml:59; contract.py:307,316 | 512 | Bounds what the client admits under overload | Backlog in requests is scale-free; at 2 x r0 the probe backlog is about 446 requests if the window is 360 s (as now with 120 s), 149 if unchanged | **UNAFFECTED.** |
| 10 | `ordinary/tail_completion_target`, `*_attempt_budget` (class A) | main toml:68-71, pilot toml:62-65 | 2 000/2 200, 10 000/11 000; pilot 200/220, 500/550 | Sample size per run; 10 % reserve for failed attempts | Counts; wall time x3 (2 000 at c = 1: 5 320 -> 15 800 s; 10 000 at rho 0.92: 2 920 -> 8 770 s) | **UNAFFECTED as counts.** Cost is not (item 24). Sample sizes are decided in step 6 anyway. |
| 11 | R0 warm-up and window (closed loop, c = 16) | `src/paper1/nvidia_calibration.py:1313-1314`; methodology revisions 2026-11-01 D2 | 30 s / 120 s | Reach the closed-loop steady state, then count completions | 30 s = 7.0 cycles of S, window about 446 completions (edge error +-16 = 3.6 %) -> 30 s = 2.3-2.6 cycles, window about 149 completions (edge error up to +-11 %) | **MUST_RESIZE (signed): 90 s / 360 s** (same number of cycles and completions). Cost +300 s per model. R0 only anchors the probe ladder, so if amendment entry 7 makes mu_hat(16) from >= 1 600 completions the definition, this matters less, but the signed constants still describe a window of the wrong size. |
| 12 | Poisson probe window, 4 sub-windows, ladder 0.5/1/1.5/2, 3 bisection steps | `nvidia_calibration.py:20-22,14,265`; runbook 2026-10-13 section 9; T3 chain test refuses a different value (`docs/plans/2026-11-21-paper1-pass2e-t3-chain-test-plan.md:259-262`) | 120 s window, 30 s sub-windows | One probe at rate lambda: pass/fail by completion ratio, queue slope, drift | Arrivals per probe at r0: 446 -> 149 (74 at 0.5 x r0). Sub-window 30 s = 7 cycles -> 2.6 cycles, so the 4-point queue slope is noisier and false QUEUE_SLOPE failures rise | **MUST_RESIZE (signed): 360 s window, 90 s sub-windows.** Cost: 7 probes x 240 s extra x 2 models = about 56 min, about 2 USD. Alternative: leave unchanged and demote the probe to a check (entry 7). Side effect to check: at 2 x r0 the last arrivals wait about 360 s > 300 s, so they time out (probe fails on `MODEL_OR_SERVER_ERROR` or on slope, either way a fail; confirm the bisection treats it as a fail, not an abort; not verified). |
| 13 | Probe pass inequalities: completion ratio >= 0.99, slope <= 0.01 lambda, last q <= first q + max(2, 0.02 lambda W), dispatch lag <= max(5 ms, 0.05 / lambda), resource samples >= W (1 Hz) | `nvidia_calibration.py:181-202` (lines about 180-202 in HEAD) | as listed | Technical pass of a probe | Relative to arrivals per window, so scale-free **only if item 12 is resized** (0.01 lambda W = 4.5 requests at W = 360 s; 1.5 at W = 120 s). Lag limit loosens to 40 ms. 1 Hz samples scale with W | **SCALES_AUTOMATICALLY with item 12.** Without it the `max(2, ...)` floor binds (0.02 x 1.24 x 120 = 3.0). |
| 14 | DEADLINE-CAL: rho 0.40, `DEADLINE_CAL_SEGMENT_ROWS`, seed 101, grid q0.50/q0.90/q0.95/2 x q0.95 | `nvidia_calibration.py:1315,1801,311-331`; DR-4 | 0.40, 1 100 rows | Deadline grid d0 from the measured T quantiles of one segment | Rows are a count. Duration 739 s / 455 s -> 2 218 s / 1 375 s. The grid in seconds is read from the data: d0 about x3 | **SCALES_AUTOMATICALLY** (grid) and **UNAFFECTED** (rows). Cost +2 400 s over both models. |
| 15 | Calibration request timeout and outstanding cap defaults | `nvidia_calibration.py:1316` (300 s), `resolve_calibration_*` | 300 s, 512 | Same as items 1 and 9 | | **UNAFFECTED**, follows items 1 and 9. |
| 16 | Qualification A/B/C overhead conditions, E0 | `src/paper1/nvidia_qualification.py:2769-2790` (regimes (256, 128, 4) and (4096, 512, 32), setup 20, measured 64, 3 024 attempts per model) | FIXED_LENGTH regimes with their own caps | Telemetry overhead gate: relative differences A/B/C | Gates are relative, requests are FIXED_LENGTH, not MIX1 marks | **UNAFFECTED** if the amendment leaves these regimes at 128/512. If it moved them to 1 024, per-request time would grow x8 (burst4) and x2 (burst32) and qualify (already about 2 h 45 min on rental 1) would need a larger cap. State in the amendment that they are not changed. |
| 17 | E1 FIXED_LENGTH cells P02-P05, 500 completions each | main toml cells; `nvidia_contract.py` `v4_cell_table` refuses another table | caps 32/128/256/512 | S0 fit gate (both modes), per-token cost | If the caps stay: unchanged (about 5 700 s for the four). If they become 1 024: S = 12.1-12.4 s each, 500 x 12.2 x 4 = 24 400 s (6.8 h), warm-up of main 200 x 12.4 = 2 480 s > 1 800 s nominal | **Decision for the amendment, not a parameter.** If E1 is moved: item 7 must follow (T-b from an M* prior or nominal 3 600 s), and E1 sample size should be reconsidered (500 x 4 at 12 s costs 6.8 h). |
| 18 | `max_model_len` 8192, `max_num_batched_tokens` 8192, `max_num_seqs` 16 | main toml:38-41 | | Engine limits | L 4096 + M* 1 024 = 5 120 (+ chat template) <= 8 192; KV for 16 x 5 120 tokens about 4.7 GB (Qwen2.5-7B, GQA, my estimate) | **UNAFFECTED** (verify the real prompt+output maximum with tokenizer edge margin; not verified here). |
| 19 | IACT batch lengths floor(n^(1/2)), floor(n^(2/3)), block ceil(2 tau), flag 1.5; bootstrap blocks 50/100/200 | `docs/decisions/2026-11-15-paper1-dr4-r46-batch-length-note.md`; `analysis/preregistered/sample_size_open_loop.py`; `analysis/main/uncertainty.py:20-21` | counts | Correlation in the completion-ordered series | All in completions. Pure time stretching leaves tau (in completions) unchanged; the distribution of S is somewhat more spread (min(N, 1 024)) so tau may differ a little | **UNAFFECTED.** Re-estimate tau in pilot 2 as already planned. tau explodes if rho_true approaches 1 (section 4), not through the batch length. |
| 20 | Near-zero cutoff 1 ms, tolerances 10/15/20 %, deadline 0.05; tail policy 10 000, censoring `mean_max_censored_share` 0.01 | `analysis/main/uncertainty.py:36-60` | | Verdict arithmetic | W at low rho is about 0 in both cases; the rest are relative or counts | **UNAFFECTED.** The 1 % censoring share is the one that a T > 300 s problem would trip (section 4). |
| 21 | Drift diagnostics (5 %, 5 %, 2; 50-completion windows) | decisions 2026-11-23 warm-up note | thresholds | Diagnostic only under W-e | Counts | **UNAFFECTED** (not a gate). |
| 22 | L6 feasibility: `FEASIBILITY_MIN_RATIO` 1.5, `FEASIBILITY_MAX_SHARE` 0.70 | `src/paper1/nvidia_feasibility.py:207-208` | 1.5, 0.70 | Freeze refusal rule | Dimensionless; inputs (timing prior, lambda_cap, estimate.json ETA) all measured | **SCALES_AUTOMATICALLY** if the inputs are from M* (hazard H1). |
| 23 | ETA model constants: `drain_s` 60 s, `fixed_overhead_s` 1 200 s, upper bound 1.5 x variable | `nvidia_calibration.py:580-581,605-607` | | Planning ETA of collect | Drain after a run: stable <= 40 s (20 s tail + a few queued) | **UNAFFECTED**; the variable part (rates, schedule offsets) scales automatically. |
| 24 | Watchdog constants: `WARMUP_WATCHDOG_MARGIN_S` 30 s; `QUIESCENCE_PROBE_WAIT_S` 60 s; `LOCAL_FAILURE_WORKER_GRACE_S` 5 s; `SEND_LEAD_S` 0.25 s; telemetry 1 s; startup 180/600 s; lifecycle drain default 30 s | `nvidia_campaign.py:268,271`; `nvidia_runtime.py:4236,4844,3433,3670`; `NOMINAL_STARTUP_TIMEOUT_S` | | Margins and polling | Margin 30 s lets the runtime's own deadline fire first, but requests still in flight at the deadline need up to about 20 s to return (10 s now): 30 / 20 = 1.5 only just; GPU release and the other values are independent of S | `WARMUP_WATCHDOG_MARGIN_S`: **MUST_RESIZE (Op): 30 -> 60 s** (below the 1.5 x rule otherwise). Others **UNAFFECTED**. Lifecycle drain default 30 s is overridden by D2 on the production path. |
| 25 | `CONSECUTIVE_FAILURE_LIMIT` 3, `MAX_ATTEMPTS` 2, rerun rule | `nvidia_campaign.py:276,283` | 3, 2 | Run-limits L4/L5 | Counts; a rerun of a warm-up costs x3 | **UNAFFECTED.** |
| 26 | Stage caps: qualify | operator guide (7 200 s / 5 USD); rental 1 needed about 9 900 s | 7 200 s / 5 USD | Qualify | Not scaled by M* (item 16) | **UNAFFECTED by M*** (already too small per rental-1 evidence; size >= 1.5 x 9 900 s). |
| 27 | Stage caps: estimate | rental 1 used 21 600 s / 14 USD (guide 14 400 s / 10 USD) | | Estimate (R0, probes, DEADLINE-CAL) | 3 346 s actual -> about 6 400 s (windows unchanged) or about 10 400 s (windows 360 s) or about 12 700 s (plus entry 7, 1 600 completions x2 models) | **UNAFFECTED at 21 600 s / 14 USD** (2.1x at 10 400 s; 1.7x with entry 7). The guide's 14 400 s / 10 USD **fails** (1.38x). Keep the rental-1 value as the minimum. |
| 28 | Stage caps: pilot collect | 86 400 s / 55 USD per authorization; pre-C9 check <= 70 % | | Pilot collect | Rental-1 ETA base 7 908 s, upper 11 262 s -> about x3 = 23 700 / 33 800 s (20.6 USD, 39 % of the cap) | **UNAFFECTED** (ratio 2.6x, share under 70 %). Recompute at freeze (L6 does it). |
| 29 | Stage caps: rehearsal | `docs/plans/2026-11-25-paper1-v4-run-limits-operator-addendum-plan.md` (about line 143) | 5 400 s / 3.5 USD (from expected 1 948.5 s, worst 3 451.8 s, x1.5) | Rehearsal incl. L7 extremes | Expected 1 948 s -> about 5 850 s **above the cap at expectation**; worst 3 452 -> about 10 350 s | **MUST_RESIZE (Op, by the signed rule L8.1):** about 15 600 s / 10 USD (10 350 x 1.5, USD at 2.19 / h = 9.5). If E1-P05 stays at 512 the factor is nearer x2.5; keep 15 600 s as the safe value. Without it the rehearsal ends INCONCLUSIVE by construction. |
| 30 | Stage caps: main, rental | per authorization, rental ceiling 85 USD | | Main collect | Projected main at M* about 131 GPU-h (amendment-log entry 6) = about 287 USD at 2.19 USD/h, against 86 400 s / 55 USD per authorization | **MUST_RESIZE (Op):** the main campaign is at least 4 rentals; each authorization is sized by L8.1 on its own stage list (>= 1.5 x ETA of that stage), not copied from the pilot. |

## 2. MUST_RESIZE items that are signed (need the amendment)

1. R0 warm-up/window 30 s / 120 s -> 90 s / 360 s (item 11; methodology revisions 2026-11-01 D2).
2. Poisson probe window/sub-windows 120 s / 30 s -> 360 s / 90 s (item 12; runbook section 9; T3 chain refuses a different value). Alternative: demote the probe to a check and keep it as is, given entry 7.
3. Nominal warm-up floor of the L2 record, pilot 600 s and main 1 800 s -> 1 800 s and 3 600 s (item 7). Not needed if pilot 2 and main freeze with an M* timing prior; state in the amendment which of the two holds.
4. Pilot `drain_timeout_s` 300 s -> 600 s (item 3), only if item 2 stretches the probe window.
5. Not a resize but a text to add: the amendment must say that the E1 FIXED_LENGTH cells and the A/B/C regimes keep their caps (items 16-17), or give their new values and the new E1 sample size.

## 3. Operational items that do not need the amendment

- Timing-prior guard: record the output-cap table in the prior and refuse a mismatch at freeze (item 8; code A, no signed value; a rental-1 prior must not feed pilot 2).
- `WARMUP_WATCHDOG_MARGIN_S` 30 -> 60 s (item 24).
- Rehearsal cap 5 400 s / 3.5 USD -> about 15 600 s / 10 USD (item 29); main authorizations per rental (item 30); estimate stage at least 21 600 s / 14 USD (item 27); qualify cap above 9 900 s x 1.5.
- Pre-C check: runtime-config carries `request_timeout_s = 300` and the three drain values from the TOML (items 2, 3).
- Cost: everything counted in completions takes x3 wall time; that is a budget fact, not a parameter.

## 4. `request_timeout_s` 300 s under M* = 1 024 (c = 16)

**How the clock starts** (`docs/decisions/2026-11-16-paper1-v4-measurement-origin-and-schedule-guard.md` section 9, and the runtime-config note, "Timeout semantics"). For an open-loop request the 300 s deadline starts when the request is handed to its worker, up to 0.25 s before its scheduled send (SEND_LEAD_S), so after the send it has at least 299.75 s. It is a total per-attempt deadline (`asyncio.wait_for`) on the client clock, so it covers vLLM's waiting queue (K = 16 running) plus service: it is a limit on T = W + S (plus at most 0.25 s), not on S. The stream backend's per-read inactivity timeout is set to the same 300 s by D2 and cannot fire first. Both end the attempt as TIMED_OUT, which counts as censored at 300 s and a miss for P(T <= d).

**P(S > 300 s) = 0.** S is bounded by 1 024 tokens x 19 ms + prefill, about 20 s, 15 times below the limit. Only an engine stall or a preemption storm (M2 expects 0 preemptions) could change that.

**P(T > 300 s) is a calibration question, not a service-time question.**

(a) Stable queue (Erlang-C approximation with 16 servers and capacity 1.24 rps; vLLM is not 16 independent servers, and bounded S gives a lighter tail, so these are rough):

| true rho | old caps (3.72 rps) P(W > 300 s) | M* (1.24 rps) P(W > 300 s) | M*: wait exceeded about once per 10 000 completions |
|---|---|---|---|
| 0.85 | 1e-73 | 3e-25 | about 45 s |
| 0.92 | 1e-39 | 8e-14 | about 89 s |
| 0.96 | 3e-20 | 3e-7 | about 182 s |
| 0.98 | 2e-10 | 5e-4 | about 368 s |

So at a true rho of 0.92 or 0.96 the limit is far; it starts to bite at about 0.98.

(b) Overload by miscalibration (model-free: the wait at the end of a run of n completions is (n / mu) x (1 - 1 / rho_true)). For n = 10 000 and mu = 1.1 rps:

| rho_true | end-of-run wait, M* (old caps, n = 10 000, mu = 3.26) |
|---|---|
| 1.02 | 178 s (60 s) |
| 1.03 | 265 s (89 s) |
| 1.05 | 433 s (146 s) |
| 1.08 | 673 s (227 s) |

The cliff is at rho_true about 1.034, i.e. when lambda_hat_cap overestimates the real capacity by about 12 % at rho_nom 0.92 (old caps: cliff at about 1.108, overestimate about 20 %; n = 20 000, the E3 per-run maximum, `nvidia_contract.py:948`: about +10.6 %). At rho_true 1.05, requests arriving after about 6 300 s of a 9 091 s run (about 31 % of the run) exceed 300 s, which is far beyond the 1 % censoring share (`uncertainty.py:56`, M9 in DR-4). **Pilot 1 had rho_true 0.96-1.05 at rho_nom 0.92**: the same error under M* is the difference between harmless and a ruined tail cell. Therefore the real protection is amendment entry 7 (lambda_cap = mu_hat(16) from a closed-loop run of >= 1 600 completions), with a pre-registered check that rho_true at rho_nom 0.92 stays below about 1.0 before the long runs start.

Recommendation: keep 300 s (class A); do not scale it to 900 s without a reason, because DR-5 R6.4 and the censoring policy use 300 s too. If the reviewer wants the scale-equivalent, it is a signed Category-B change made before data.

## 5. Hazards found

- **H1, stale prior.** A rental-1 timing prior is accepted for any later campaign on the same GPU name (item 8). Under M* it understates S by x3, so T-b gives max(nominal, 2 x one third) = nominal, and K01 (790 s warm-up vs 600 s pilot nominal) fails exactly like E1-P05 on rental 1.
- **H2, no prior at all.** `compute_warmup_timeouts` raises `FEASIBILITY_NO_TIMING_SOURCE` for a client-driven run without a prior; pilot freeze without prior falls back to the nominal values (item 7). Under M* the pilot nominal 600 s is below K01's warm-up.
- **H3, R0 and probe windows** (items 11-12) keep describing 120 s of about 450 completions that are now 150.
- Not verified: how a TIMED_OUT request inside a probe is classified and whether the bisection aborts or fails the probe; whether the rehearsal "cut short" measurement count scales; the E1/qualify decisions in the amendment text, which was not drafted when I read the log (entries 4, 6, 7 are "proposed, not signed").
