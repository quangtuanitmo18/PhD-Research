import pathlib
S=pathlib.Path('.')
def f(n): return (S/n).read_text()
out=[]
A=out.append
A("""# PILOT planning diagnostics, items 1-4 (rental 1, campaign nvidia-campaign-v4-pilot)

**PILOT / planning only.** Every number below comes from the verified pilot export (`analysis-extract-001`, 23 COMPLETE runs, 3 FAILED runs without data). Nothing here is used to fit or select a model, and the pilot's lambda_cap is never used for DEV or FINAL. Read-only analysis: no repo file, export file or prompt/output text was touched or printed. Seed 11 = TRAIN, seed 47 = SELECTION; no FINAL data were read. SELECTION rows appear only in descriptive counts/diagnostics, labelled as such; no estimate below pools SELECTION into a fit.

Scripts (all in `/private/tmp/claude-502/-Users-quangtuan-Workspace-University-PhD/4d5de379-1355-41f8-b2fe-e0a8a4a5a076/scratchpad/items14/`): `common.py`, `env.sh`, `load1.py` (rows via `analysis.preregistered.campaign_rows.load_rows`), `d1.py`, `d1b.py` (item 1), `d2a.py`, `d2b.py`, `d2c.py` (item 2), `d3.py`, `d3b.py`, `d3c.py`, `d3d.py` (item 3), `d4a.py` ... `d4i.py` (item 4). Run with the main `.venv` Python and the `PYTHONPATH` of the task (see `env.sh`).

## 0. Which rows are "measurement rows" (rule used)

- `raw/<run>/observations.json` holds `observations` and `request_rows`, 220 each for a standard run (1,100 / 5,500 for the longer runs). **All of them are measurement rows**: every `request_id` / `engine_request_id` contains `-measurement-NNNNN`, `request_status` is COMPLETED for all, and `attempted_count == completed_count == len(observations)`. I checked this on all 23 COMPLETE runs.
- **Warm-up is not in `observations.json`.** It is a separate phase stored in `bundle.json -> warmup_evidence` (for RHO040 seed 11: 100 warm-up requests dispatched, `warmup_completed` 100, `unsent_count` 120, reason CONVERGED, planned 220) and in `warmup-evidence.json`. So the "220 rows for a 200-completion run" is the planned 220 measurement attempts; there is nothing to strip.
- Rule used: every row of `observations.json` / `request_rows` (equivalently `load_rows`, `measurement-` request ids), over the 23 COMPLETE runs. The 3 FAILED runs have no `observations.json`. The M4 lag in item 4 uses exactly the rows the code uses (`raw_bundle_fields_v4.py:149-155`: all observations ordered by `request_index`).
- MIX1 "mark" in the code/data is the input-length bin `l_bin` in {64, 256, 1024, 4096}; each mark carries one output cap `output_tokens_max`: **64 -> 32, 256 -> 128, 1024 -> 256, 4096 -> 512** (verified on all 17,270 NATURAL_EOS rows). Below, "mark (max_tokens)" shows both.

## 1. Truncation and service-time variability (NATURAL_EOS)

### 1.1 What the request body sends (code) and what the data can confirm

- NATURAL_EOS body: `src/paper1/backends/openai_stream.py:440-441` -> `vllm_extra_body = {"ignore_eos": False}`; `max_tokens` = `spec.output_tokens_max` at `:451`; temperature 0 (`:452`). **No `min_tokens` is sent for NATURAL_EOS**: `min_tokens` appears only in the FIXED_LENGTH branch (`:436-439`, `ignore_eos: True` plus `min_tokens = output_tokens_max`). Precisely: NATURAL_EOS does send `ignore_eos` explicitly, with value `False` (the vLLM default), never `True`. `extra_body` is merged into the JSON by `_http_sse_stream_factory` (`:386-389`) and only when `vllm_mode` is true (`:465`).
- The runtime derives `ignore_eos` from the generation mode: `src/paper1/nvidia_runtime.py:7493-7495` (measurement) and `:6818-6820` (warm-up); it passes `generation_mode` and `max_tokens` into `RequestSpec` (`:7511-7513`, `:7653-7655`).
- **The raw evidence does not store request bodies.** `evidence/` holds `admission-trace.jsonl`, `admission-receipt.json`, `output-text.jsonl.gz`; the bundle and observations carry no `extra_body`, `ignore_eos`, `min_tokens` or payload key (grep over `raw/`, `manifest/`, `qualification/` found none). So `min_tokens` / `ignore_eos` cannot be confirmed from a stored body. What the data do show, indirectly: 1,345 NATURAL_EOS requests ended with `finish_reason = stop` at output lengths down to 2 tokens (mark 64: min 2, 1,024: min 6) - impossible if `min_tokens` equalled the cap or `ignore_eos` were true. The vLLM server was started with `max_num_seqs=16`, prefix caching off, chunked prefill, `max_num_batched_tokens=8192` (server log line 6).

### 1.2 Counts: capped versus natural stop, finish_reason

Definitions: capped = `output_tokens_actual == max_tokens`; natural = `output_tokens_actual < max_tokens`. `finish_reason` counts are taken from the observation (`length` / `stop`; no other value and no `None` occurs). "disagreements" = rows where `finish_reason` and the count disagree: `length` with count < max (0 rows) or `stop` with count == max (9 rows). No row has count > max.

""")
A(f("d1_counts.md"))
A("""

Findings:
- **About 92 % of all NATURAL_EOS requests hit the output cap** (14,933 of 16,170 for 7B, 1,001 of 1,100 for 3B; 15,934 of 17,270 by count, 15,925 by `finish_reason = length`). Natural stops are 5-14 % per mark. The share capped by mark (7B TRAIN): 95 % (mark 64), 93 % (256), 90 % (1024), 88 % (4096). The share is 89-95 % in every run (table below).
- The 9 disagreements are all `stop` with count exactly equal to the cap (mark 64: 6, mark 256: 2, mark 4096: 1): EOS landed on the last allowed token, so `finish_reason = stop` while the count says capped. They are counted as capped by count and as natural by `finish_reason`; effect on any share is at most 9 of 17,270.
- Among natural stops the median length is 0.43-0.70 of the cap (0.69 for mark 64, 0.59 for 256, 0.43 for 1024, 0.70 for 4096), so natural stops are not clustered just under the cap.

Share capped per run (descriptive; SELECTION rows included, not used in any fit):

""")
A(f("d1_byrun.md"))
A("""

### 1.3 SCV of service time

SCV = sample variance (ddof 1) / mean^2. **S field used: `S_ms` of `request_rows` = engine-side `native_output_envelope_ns - native_scheduled_ns` of the admission trace** (`src/paper1/vllm_admission.py:3917`), which the join verifies against vLLM's own `api_ttft_after_schedule_ms + api_decode_ms` (parity check at `:3926-3940`). `W_ms` = `native_scheduled - native_queued` (`:3892`), `T_ms = W + S` (`:3918`). For the k = 1 runs `C_adm` is 1 on all 440 rows, so S is the isolated service time and W is about 0.15 ms (T = S + 0.15 ms). I also show SCV of T and of the client-side completion minus send stamp (`completion_ns - client_send_ns`) and of the output length N for comparison.

""")
A(f("d1_scv.md"))
A("""

Reading (verified by running):
- k = 1 (CL-MIX1-K01), within a mark: SCV of S is 0.005-0.06 (seed 11) and 0.007-0.033 (seed 47); both seeds pooled 0.011 (mark 64), 0.029 (256), 0.032 (1024), 0.023 (4096). SCV of S equals SCV of N to within 0.002-0.005 absolute, i.e. S variability within a mark is output-length variability, as expected when about 90 % of rows share the same N = cap.
- k = 1, all marks as sampled: SCV of S 0.76 (seed 11, 220 rows), 0.65 (seed 47), 0.70 pooled. Equal-weight mixture over the four marks, the quantity the diagnostics use for G (`E[S0]` = equal-weight mean of per-mark means): TRAIN seed 11 gives E[S] = 2.657 s, E[S^2] = 11.814 s^2, SCV 0.674 (matches `diagnostics_v4.json` `e_s0_s` 2.6569 and `e_s0_squared_s2` 11.8137); both seeds 0.664. **So the overall SCV of about 0.7 is almost entirely the between-mark mixture; the within-mark part is 0.01-0.03.**
- Open-loop / all NATURAL_EOS stages: SCV of S is 0.69 (7B TRAIN, 7,920 rows), 0.69 (7B SELECTION, 8,250 rows), 0.66 (3B TRAIN, 1,100 rows). Within a mark it is 0.03-0.13 (mark 64 is highest, 0.11-0.13: short requests are the most affected by co-running batches). Under load S itself grows (mark-256 mean S 1.46 s at k = 1 versus 2.12 s over all TRAIN rows), so S in open-loop rows includes batching slowdown and is not the isolated S0.
- T and the client-side completion-send have much larger within-mark SCV under load (0.16-1.74 for mark 64/256) because W (queueing) enters; for k = 1 they equal S's SCV to 3 decimals.

## 2. mu_hat(c), capacity, and the E3 loads

### 2.1 How mu_hat is built (code)

- `analysis/main/service_rate.py`: mu_hat(c) = D_c / tau_c, birth-death MLE. D_c = COMPLETED events of running requests with window.start < t <= window.end, attributed to the running count just before their scheduler step; tau_c = time with exactly c running (`occupancy_counts`, `:158-197`; `estimate_mu`, `:259-367`). Raw = D_c / tau_c; `1/sqrt(D_c)` = `rel_se`; isotonic = weighted PAVA on raw with weights tau_c (`:192-212`, `:313-322`). Gates: 1,600 completions at the CL levels {1,2,4,8,12,16}, 200 elsewhere (`:27-28`); if level K = 16 fails, status NOT_QUALIFIED and `used` is empty (`:331-333`).
- Window of a run: first event of its trace segment (minus 1 ns) to its last terminal event (`analysis/preregistered/diagnostics_v4.py:84-92`). Running count c = size of vLLM's running set (max 16 = `max_num_seqs`).
- Diagnostics' set (R2.5): TRAIN runs of stages CL-MIX1 and OPEN-DEV only, per model (`diagnostics_v4.py:47`, `:96-99`; `estimate_mu` refuses non-TRAIN input). 7B: CL-MIX1 K01/K04/K16 and OPEN-DEV RHO040/RHO075/RHO092, all seed 11 (6 runs). 3B: OPEN-DEV-3B RHO075 seed 11 only (the 3B CL-MIX1-3B-K04 run FAILED at warm-up; no 3B K01/K16 exists).
- **"Diagnostics' set" and "TRAIN-only" are the same set**: the diagnostics already use only TRAIN. I therefore show (A) the diagnostics' set, reproduced exactly, and (B) a wider all-TRAIN NATURAL_EOS set that adds the OPEN-DEV-LONG RHO075 run (5,500 requests) and the PILOT-E6 Gamma-burst run (1,100). Set B is **outside the signed stage list** (exploratory, to show how much of the 12.2 % is sampling noise); E1 FIXED_LENGTH runs are excluded from B (different generation mode). I did not pool SELECTION runs.
- Reproduction check: set A gives D_16 = 231, tau_16 = 70.74 s, raw 3.2653, isotonic 3.5711, gap 0.12193 for 7B, identical to `diagnostics_v4.json`.

### 2.2 mu_hat(c) tables (units: completions per second, total over the c running requests)
""")
A(f("d2_mu.md"))
A("""

### 2.3 Closed-loop throughput X(k) per CL-MIX1 run

X client = completed / (last completion - first send) from the observations; X trace = completed / run window from the admission trace (they agree to 4 decimals). Mean running = time average of the running count in the window. SELECTION rows are descriptive only.

""")
A(f("d2_X.md"))
A("""

X(1) = 0.387 / s on TRAIN equals 1 / (E[S] + client overhead) for the sampled mix (mean S 2.545 s, 1/2.545 = 0.393), and mu_hat(1) = 0.396 (pooled). X(4) 1.37, X(16) 3.23 / s; the CAP-CAL closed-loop r0 at concurrency 16 (30 s warm-up, 120 s window, 420 completions) is 3.5 / s (`qualification/capacity-workload-main7b.json`, `r0`). The k = 16 TRAIN run spends only 70 % of its window at c = 16 (mean running 14.85) because of ramp-up and tail with 220 requests.

### 2.4 CAP-CAL bracket and the rule that picks lambda_cap_hat

- `estimate.json` / `qualification/capacity-<model>.json`: 7B bracket [3.71875, 3.9375] rps, lambda_cap_hat 3.71875, r0 = 3.5 (closed loop, concurrency 16), 6 probes: 1.75 pass, 3.5 pass, 5.25 fail (queue slope 1.51/s), 4.375 fail (0.57), 3.9375 fail (0.121, QUEUE_SLOPE_EXCEEDED and QUEUE_DRIFT_EXCEEDED), 3.71875 pass (slope -0.054). 3B bracket [6.041667, 6.419271], lambda_cap_hat 6.041667 (= its r0), probes 3.02 pass, 6.04 pass, 9.06 fail, 7.55 fail, 6.80 fail (also DISPATCH_LAG_EXCEEDED), 6.42 fail (slope 0.131).
- **Rule: lambda_cap_hat is the lower end of the bracket, i.e. the highest rate that passed.** `src/paper1/nvidia_calibration.py:228-257` (ladder 0.5, 1.0, 1.5, 2.0 x r0, `LADDER_MULTIPLIERS` at `:14`, stops at the first fail), `:259-270` (three bisections; a pass sets `low = mid`, a fail sets `high = mid`), `:276` and `:291` (`lambda_cap_hat=low`, `bracket=(low, high)`). The probe passes if completion ratio >= 0.99, no errors, queue slope <= 0.01 x rate and drift limit, dispatch lag p99 <= max(5 ms, 0.05 / rate) (`:160-195`).
- `diagnostics_v4.py:73-80` reads `lambda_cap_hat_rps` and `bracket_rps` from `qualification/capacity-<model>.json`.

### 2.5 Direction and formula of the 12.2 % capacity gap

- Formula: `gap = |top - lambda_cap_hat| / lambda_cap_hat` with `top = used[K]` if the estimate is qualified, otherwise **raw mu_hat(K)** (`analysis/main/service_rate.py:347-348`); consistent if gap <= 0.10 (`:29`, R2.7). The sign is not kept in the output.
- 7B: the estimate is NOT_QUALIFIED (D_16 = 231 < 1,600), so `top` is the raw 3.2653. **mu_hat(16) is BELOW lambda_cap_hat**: (3.2653 - 3.71875) / 3.71875 = -12.19 %. The isotonic value (3.5711, PAVA pools c = 12-16 because raw mu(12..15) is about 4.0 but mu(16) is 3.27) would give -3.97 %; the 3B gap is -4.78 % raw (5.7531 vs 6.0417) and -0.72 % isotonic.
- Noise scale: 1/sqrt(231) = 6.6 % (rel_se at c = 16), so the raw 12.2 % is about 1.9 rel_se; the isotonic fit to levels 12-16 moves the same point by 8 points. With the wider set B (D_16 = 2,354, rel_se 2.1 %, QUALIFIED, raw = isotonic) mu_hat(16) = 3.5325, gap **-5.01 %** (within 10 %). So the data say mu_hat(16) is below lambda_cap_hat in every variant, by 4-12 % in set A and 5 % in set B; the closed-loop throughputs X(16) = 3.23 (TRAIN) and r0 = 3.5 point the same way.
- Note on direction of the contradiction: CAP-CAL passed a Poisson probe at 3.71875 rps (120 s window, empty start), while the occupancy-based and closed-loop estimates of saturation throughput at c = 16 are 3.2-3.5 rps. A pass above mu_hat(16) is possible in a finite empty-start window; I did not test why (see Not determined).

### 2.6 E3 loads: lambda = rho_nom x lambda_cap_hat and lambda / mu_hat(16)

lambda_cap_hat 7B = 3.71875, 3B = 6.041667. Columns: raw/isotonic mu_hat(16) of set A (diagnostics) and set B (wider TRAIN set); 3B from its single run.

""")
A(f("d2_e3.md"))
A("""

Reading: with the diagnostics' raw mu_hat(16) = 3.265, rho_nom 0.92 gives lambda / mu_hat(16) = 1.048 (above 1: nominally overloaded) and 0.85 gives 0.968; with the isotonic or set-B value (3.57 / 3.53) they are 0.96-0.97 and 0.885-0.895. So the 0.85 and 0.92 cells are within 3-12 % of the engine's estimated saturation rate in every variant, and the answer to "is rho_nom = 0.92 below saturation" depends on which mu_hat(16) is trusted (descriptive aside: the SELECTION LONG-RHO092 run, 5,500 requests at lambda = 3.42, completed at 3.40 / s with mean running count 14.5 of 16, and its tau_hat is flagged TAU_UNSTABLE: 108).

## 3. Send stamp versus engine QUEUED

### 3.1 Definitions as the code and records have them

- **T's origin is the engine's QUEUED timestamp, not the client send.** `W = native_scheduled_ns - native_queued_ns` (`src/paper1/vllm_admission.py:3892`), `S = native_output_envelope_ns - native_scheduled_ns` (`:3917`), `T = W + S` (`:3918`). The client send stamp `client_send_ns` (`time.perf_counter_ns()`, `src/paper1/backends/base.py:31`, stamped by `stamp_send()` immediately before `urlopen`: `openai_stream.py:392`) is not part of T, W or S. Whatever happens between the stamp and the QUEUED event (connect, HTTP parse, chat-template and tokenisation in the API server, hand-over to the engine core and the engine core's pick-up) is outside T.
- Engine side: `admission-trace.jsonl`, event `QUEUED`, field `native_queued_ns` (vLLM's own QUEUED event time) and the logging time `monotonic_ns` (`vllm_admission.py:2145-2158`: `time.monotonic_ns()` when the scheduler logs it).
- **The clocks are comparable.** Client stamp: `perf_counter_ns`; engine: vLLM `monotonic`; both CLOCK_MONOTONIC of the same host and the same pod; trace and observations carry the same `clock_domain_id` = `paper1-host-monotonic`; the validator rejects any event earlier than the request's `client_send_ns` (`vllm_admission.py:3318-3340`, INVALID_TIMESTAMP_ORDER). In the data: the gap is positive for all 16,170+ rows of all 23 runs (global minimum 2.57 ms), and `native_queued_ns` and the QUEUED event's `monotonic_ns` differ by about 0.01 ms. What cannot be proven from data alone is a zero offset between the two clock readings; a constant bias below the 2.57 ms floor cannot be excluded, but the floor is a plausible HTTP plus tokenisation cost.
- Join: observation `request_id` -> `request_rows.engine_request_id` -> trace QUEUED (all 100 % of rows join in every run). Gap = `native_queued_ns - client_send_ns`.

### 3.2 Per run: gap median and p99, and as a share of median T (T = `T_ms`)

""")
A(f("d3_gap.md"))
A("""

(The last column uses the QUEUED event's `monotonic_ns` instead of `native_queued_ns`; they differ by about 0.01 ms.)

Reading:
- Median gap 4-8 ms for k = 1 and fixed-length runs, 14-21 ms under load; **0.25-1.2 % of median T** (0.3-0.9 % for the OPEN-DEV / LONG runs). The median gap grows with prompt length: k = 1 mark 64 / 256 / 1024 / 4096 = 4.9 / 6.5 / 10.4 / 18.3 ms (seed 11).
- **p99 gap is 190-300 ms (max 200-510 ms) in every run with concurrency 4 or more, versus 13-29 ms at k = 1**, i.e. 5-14 % of median T (up to 0.14). It does not depend on the sampler: LONG-RHO092 (sampler on) p99 281 ms, NOSAMPLER-RHO092 p99 273 ms.
- **The tail is explained by long prefills, verified by association on data.** For each request I checked whether its send-to-QUEUED interval overlaps the prefill window (`native_scheduled` to `native_scheduled + api_ttft_after_schedule`) of another request with at least 3,000 input tokens: LONG-RHO075: 99.5 % of requests with gap >= 100 ms overlap one, versus 36.9 % of 30-100 ms and 2.2 % of gap < 30 ms; K04: 4 of 4; RHO040: 12 of 12 versus 2.7 %.
""")
A(f("d3_overlap.md"))
A("""

  One 4,096-mark prefill step takes about 0.25 s (e.g. TTFT after schedule 267 ms for a 4,256-token prompt in RHO040), which is also the scale of the p99 gap (267-300 ms) and the maximum of about 500 ms (two such steps). The mechanism (inferred, not shown by a direct engine-loop trace): the engine core stamps QUEUED when it picks the request up after the running step, so a request arriving during a long-prefill step is queued only when that step ends. Consequence for planning: T and W, as defined, omit this ingestion wait: 11-15 % of requests in the LONG runs have more than 100 ms between send and QUEUED.
- Per mark in the LONG runs (T median, gap median/p99, share with gap > 100 ms):

""")
A(f("d3_bymark_ratio.md"))
A("""

  For the shortest class (max_tokens 32) at rho 0.75, the mean gap is 4.0 % of mean T and the median gap is 2.6 % of the median T; for the other classes below 1.6 %.
- Gap by mark and by outstanding requests (client side), for the record:

""")
A(f("d3_marks.md"))
A("""

## 4. M4 FAIL: `main7b-OPEN-DEV-OPEN-DEV-RHO040-NATURAL_EOS-seed11`

### 4.1 Definition (code)

- Lag per request = send time minus planned send time, both from the run origin: `analysis/preregistered/measurement_checks_v4.py:145-152` (`generator_lags_ms`), with send offset = `(client_send_ns - measurement_origin_ns) / 1e9` and planned = `scheduled_offset_s` (`analysis/preregistered/raw_bundle_fields_v4.py:68-79`, rows `:149-155`, all observations ordered by `request_index`). M4 = p99 of the lags by the "higher" rule (`quantile_higher`, `:48-55`; for n = 220 it is the 218th order statistic, i.e. the **3rd largest** lag) below 5 ms (`:38`, `:155-168`). It binds (blocking) only at rho >= 0.92 and for Gamma runs (`measurement_report_v4.py:171-182`); for RHO040 the criterion is reported, not blocking (outcome FAIL, `blocking: false`).
- Pacing (`src/paper1/nvidia_runtime.py:4683-4710`, `:8565-8615`): lead and gate. The main thread hands request i to a worker at (send time - 0.25 s), polling in 10 ms steps (`abort_event.wait`), and then waits up to 0.5 s for the worker to signal it has started (`started_evt.wait(timeout=0.5)`, `:8610`); the worker takes `state_lock`, runs `watchdog.check_and_advance("dispatch")` (which calls `persist()`, i.e. reads and rewrites `budget-usage.json` under the watchdog lock, `:1538-1550`; the run's campaign directory is `/workspace/campaigns/...` on the pod), resolves the prompt, then waits at the gate (`wait_until_send_time`, `:4699-4719`) and stamps `client_send_ns` (`openai_stream.py:392`). `send_pacing.late_at_gate` / `min_gate_slack_s` count the requests that reached the gate after their send time (`:7865-7880`).

### 4.2 Lag series summary (measured)

All 220 rows: median lag 0.032 ms, p90 0.072 ms, p99 **326.1 ms**, max **517.0 ms**, min about 0. Only 8 requests have lag above 1 ms; **4 have lag above 50 ms** and they are consecutive: request indices 177-180.
""")
A(f("d4_lagtable.md"))
A("""

(All A100-pod open-loop runs, same definition. `late_at_gate` = number of requests that reached the gate late; `cpu use / quota-time` is the container's CPU use over the run divided by quota x duration, from `cpu-accounting.json`.)

The four late requests (mono = `client_send_ns` in seconds on the pod's monotonic clock; wall = mono + 1794871618.583 s, an offset obtained by aligning the KV sampler's `running` samples with the trace-derived running count: 16 of 144 samples off by one, i.e. the offset is good to a few milliseconds):

| request index | planned offset (s) | actual send offset (s) | lag (ms) | send mono (s) | send wall (UTC, 2026-11-24) |
|---|---|---|---|---|---|
| 177 | 112.367 | 112.883 | 516.98 | 675170.083 | 18:59:48.666Z |
| 178 | 112.512 | 112.914 | 401.86 | 675170.114 | 18:59:48.697Z |
| 179 | 112.610 | 112.936 | 326.11 | 675170.136 | 18:59:48.719Z |
| 180 | 112.900 | 112.955 | 54.43 | 675170.155 | 18:59:48.738Z |

Lag versus scheduled offset (10 s buckets, n / median ms / max ms): 0-10 s 16/0.022/0.1; 10-20 s 16/0.016/0.1; 20-30 s 17/0.025/0.1; 30-40 s 18/0.033/2.4; 40-50 s 20/0.043/0.2; 50-60 s 18/0.028/0.2; 60-70 s 13/0.044/0.1; 70-80 s 9/0.024/0.0; 80-90 s 15/0.028/1.8; 90-100 s 17/0.029/0.0; 100-110 s 14/0.040/2.0; **110-120 s 22/0.023/517.0**; 120-130 s 10/0.046/0.6; 130-140 s 15/0.040/2.7. **The big lags are not spread over the run: one single stall, offsets 112.1-112.9 s.** Requests 175 and 176 (planned 112.223 and 112.252) left on time (lag 0.01 and 0.03 ms); 181 (planned 112.970) was on time again (0.03 ms). The three other requests above 1 ms before the stall (2.43, 1.77, 2.00 ms, idx 52, 134, 170) and one after (2.67 ms, idx 206) are the ordinary 1-3 ms tail (see 4.4).

Timing of the stall relative to the run: measurement origin (monotonic 675057.200 s, includes the 0.25 s lead) = 18:57:55.78Z; the stall is 112.1-112.9 s after it (18:59:48.1-48.74Z), 21 s before the measurement window ends (19:00:21.5Z). Warm-up (100 requests, 70.2 s, campaign_elapsed 23540.8 to 23611.0 s) ended 0.4 s before the origin, so the stall is at campaign_elapsed of about **23,724 s** (23,611.0 + 113.1; derived from the monotonic clock). The client held 3-6 requests in flight at that time.

### 4.3 What ran at that time (pod logs, KV sampler, Mac copy)

Pod clock = UTC; the Mac's file mtimes are MSK = UTC + 3 (checked: the vLLM log name `...T150341Z` has mtime 18:05 local).

| UTC (2026-11-24) | event | source |
|---|---|---|
| 18:50:06 | `stop-owned` (c11) | mtime of `c11-stop-owned.out` (21:50:06 MSK) |
| 18:54:27 | resolve-unconfirmed-stop (one shot) | mtime of `c11-resolve-1.out` |
| 18:55:12 | resume 1 `collect` starts (`c9b.sh`, log line "resume 1 2026-11-24T18:55:12Z") | `pod-c-logs/c-logs/c9b-collect.log` |
| 18:56:07 / 18:56:16-18:56:28 | vLLM main7b server starts / engine init | `logs/vllm/main7b-C-20261124T185607Z-745068.log` |
| about 18:56:45-18:57:55 | warm-up of this run | warm-up evidence |
| 18:57:55.78 | measurement origin | derived |
| **18:59:48.15-18:59:48.74** | **the stall** | derived |
| 19:00:21 | window end | derived |
| 19:23:15 | resume 1 collect ends, rc 2 (partial) | `c9b-collect.log` |

- **No operator command, resume, stop-owned or resolve command is logged within 4.5 minutes of the stall**; the `c-logs` have no line between 18:55:12 and 19:23:15. Verified: nothing at 18:59:48 in `pod-c-logs`. Not verifiable: shell commands typed on the pod or ssh sessions that left no file.
- **Mac copy:** `running-copy/` holds 385 files with pod-side mtimes ending at 18:47 UTC (the last 7 files at 18:47); it contains no file of this run (its `raw/` has 7 older runs). `receipts/copy-receipt-001.json` is the final verified copy (state COPY_VERIFIED, 23 complete, 3 failed). I cannot tell from the data whether an rsync was running at 18:59:48; the data show no new files pulled after 18:47, so nothing links a Mac pull to the stall.
- **KV sampler (separate process, 1 Hz scrape of vLLM /metrics):** 144 samples, interval median 1.0085 s, max 1.0173 s, no interval above 1.05 s. The sample at measurement offset 112.59 s (inside the stall) and its neighbours were taken on schedule (running 4, 6, 7; waiting 0). **The sampler process and vLLM's /metrics endpoint were not stalled; the engine was not stalled** (the four late requests have send-to-QUEUED gaps of 14.9, 18.2, 30.2 and 31.9 ms, as usual; vLLM's log lines at 18:59:44 and 18:59:54 show 8 and 7 running requests, no warning). Peak KV usage in the run 2.9 %.
- **CPU:** `cpu-accounting.json` for the run: quota 27.2 CPUs, `nr_throttled` delta 0, `throttled_time` delta 0, 1,460 periods, CPU use 0.4 CPU of 27.2. The pod's throttling counters (cgroup v1) were not incremented during this run, so CFS throttling did not cause it.
- **Client side:** completions of requests already in flight were recorded normally during the stall (e.g. idx 175: engine output envelope 112.726 s, client completion 112.728 s; idx 172: 112.848 / 112.850; idx 165: 112.798 / 112.800; client-minus-engine median 2.3 ms, p99 8.0 ms, max 10.6 ms over the whole run). The streaming threads were not frozen. The send path was: `late_at_gate` = 4 and `min_gate_slack_s` = -0.517 s match the four requests exactly (request 177 reached the gate 516.98 ms late and was stamped immediately, lag 516.98 ms), so the delay was in the preparation before the gate: request 177 was handed over at about 112.117 s and reached the gate at 112.883 s, 0.77 s later (normal: a few ms).
- Cascade shape (inferred from the stamps): requests 177-180 left at 112.883, 112.914, 112.936, 112.955 s, 19-31 ms apart, as if they queued behind one blocked step and then passed it one at a time; the main thread's `started_evt.wait(timeout=0.5)` can hold the hand-over of 178-180 for up to 0.5 s once 177's worker is blocked.

**Verified from data:** one stall, 112.1-112.9 s into the run, hitting exactly 4 consecutive requests; harness-side preparation before the gate; engine, sampler and OS timers not stalled; no CPU throttling; the lag definition and the p99 mechanism (3rd largest of 220). **Inferred, not verifiable:** which lock holder or call blocked the worker. The code paths that sit between hand-over and the gate and can block are `state_lock` and the watchdog lock with `persist()` file I/O on `/workspace` (vLLM's log reports `/workspace` as a FUSE filesystem, line 19-20), and Python garbage collection; the data contain no timestamps of lock waits, so neither can be confirmed or ruled out. A single 0.5-0.8 s I/O or GC stall in `persist()` fits the cascade, but so would any other blocking call under the lock.

### 4.4 Why the other A100 runs have p99 2.4-4.9 ms, and the CPU pod 0.5 ms

Numbers (all "same definition" unless said):
- A100 pod, lead-gate runs (this table, section 4.2): p99 2.44-4.87 ms; median 0.032-0.041 ms; p90 0.06-0.64 ms; 1-5 % of requests have lag above 1 ms; maxima 4.1-35.6 ms (92 ms once).
- A100-pod CAP-CAL probes (`estimate.json`, dispatch lag p99 of the Poisson probes): 7B 3.82, 4.50, 6.53, 1.81, 3.18, 2.96 ms; 3B 2.95, 2.65, 5.50, 3.79, 7.59, 3.66 ms (limit max(5 ms, 0.05 / rate)).
- CPU pod (T9, pass 2e; `docs/evidence/t9-cpu-pod-2026-11-22/p5-lag-before.txt`): 32 vCPU, `cpu.max` unlimited (cgroup v2), kernel 6.8, probe `lag_probe.py`: sleep overshoot p99 0.086-0.103 ms; dispatch lag p99 0.540 ms at 6 rps (362 requests) and 0.441 ms at 12 rps (707 requests), median 0.17-0.18 ms. Earlier Mac / amd64-in-Docker measurement of the same probe (T3 plan section 10): 5.0-9.4 ms (Mac), 6.1-6.4 ms (Rosetta image). The fake-engine acceptance numbers of the latency reading doc (Mac, 15 runs): p99 0.03-0.33 ms.
- A100 pod: A100-SXM4-80GB, 27 vCPU (quota 27.2, cgroup v1), 233 GB RAM, Python 3.12.13 (`preflight.json`); CPU use 0.4-0.7 CPU, no throttling in any run (`nr_throttled` delta 0 in all 11 open-loop runs).

What the data allow:
- **Verified:** the A100 tail is a generic 1-5 ms tail, not a few events: in LONG-RHO075, 2.5-4.7 % of requests have lag above 1 ms and 1.2-2.8 % above 2 ms, in every in-flight bucket, including 0-3 outstanding requests (p99 2.5 ms) and rising mildly to 16+ outstanding (p99 4.0 ms; LONG-RHO092: 3.1 ms at 0-3 up to 5.2 ms at 16+). The lag histogram of LONG-RHO075 (ms): <0.05: 3,888; 0.05-0.1: 969; 0.1-0.2: 155; 0.2-0.5: 167; 0.5-1: 101; 1-2: 102; 2-3: 47; 3-4: 31; 4-5: 14; 5-6: 14; 6-8: 11; 8-10: 1. It is not associated with other discrete events at the same moment: the share of tail requests (lag > 1 ms, > 2 ms) with another request's completion, first token, or send in the 12 ms around the planned send equals the base rate (completions 3.2 / 3.4 % versus 3.3 % base; sends 1.4 / 0.0 % versus 2.9 %, if anything fewer). The sampler is not the cause either: sampler pair p99 4.70 ms (on) versus 3.79 ms (off), difference 0.90 ms, 95 % interval [-1.23, 2.66], status INCONCLUSIVE (`measurement_report_v4.json`, `campaign_checks`); the off run itself has p99 3.79 ms.
- **Verified:** the CPU-pod probe is a different workload: `run_one` sleeps 1.3 s (no socket, no streaming, no JSON parsing, no vLLM process beside it), so its threads are idle while waiting. The A100 harness reads up to 16 SSE streams at once (about 14 tokens / s each at k = 16, JSON per chunk) in the same Python process, next to a vLLM API server and an EngineCore process.
- **Inferred, not verified:** the tail is thread-scheduling jitter in the harness process (Python's 5 ms GIL switch interval caps typical waits near 5 ms, and the observed tail is 1-5 ms with a thin extension to 10 ms, p99 up to 5.2 ms) plus host timer jitter on a virtualised A100 host; the median overshoot (0.035 ms) shows the staged sleep itself is accurate. I cannot separate GIL contention from hypervisor/OS jitter on this evidence: there is no per-thread timing, no `lag_probe.py` rerun on the A100 pod, and the CPU-pod probe is not like for like.

## Not determined

1. Whether the **0.5-0.8 s harness stall** (RHO040 seed 11, 18:59:48Z) was a `persist()`/FUSE I/O stall, lock contention, Python GC, or something else; no lock-wait or I/O timing was recorded.
2. Whether a **Mac rsync** was running at 18:59:48Z; no pull record exists after 18:47Z in `running-copy/`, and shell activity on the pod left no record.
3. Whether **`min_tokens` / `ignore_eos`** were absent on the wire for every request: raw evidence stores no request bodies; only the code and indirect evidence (natural stops at 2-6 tokens) support it.
4. The mechanism of the **send-to-QUEUED tail** (engine core picks up requests only between steps) is inferred from association with long prefills (99.5 % overlap); no engine step trace exists to measure the step boundaries directly. A constant offset below 2.57 ms between the client and engine clocks cannot be excluded.
5. **Why CAP-CAL passed a probe at 3.71875 rps** while mu_hat(16) is 3.27-3.53 and X(16) 3.23: not analysed (finite 120 s empty-start window, workload sample, or a real difference between the objects are all possible).
6. Whether the **12.2 % gap** would persist with a qualified mu_hat(16): set B (outside the signed stage list) says 5.0 %, but it mixes in a Gamma-burst run and a long run at rho 0.75; no run with c = 16 occupancy for at least 1,600 completions exists inside the signed set.
7. **3B**: only one run (OPEN-DEV-3B RHO075) exists; no k = 1 run, so no 3B S0, G or within-mark SCV at k = 1; no 3B mu_hat qualification.
8. The **GIL versus hypervisor** split of the 1-5 ms lag tail (section 4.4).
9. The **SCV of S under the final N-support**: 92 % of NATURAL_EOS rows are cap-limited, so SCV(S) per mark here mostly reflects the cap, not the model's natural stopping distribution; the pilot cannot say how SCV would look without the cap.
""")
txt="\n".join(out)
txt=txt.replace("main7b-OPEN-DEV-OPEN-DEV-RHO040","main7b-OPEN-DEV-RHO040")
open('/Users/quangtuan/paper1-results/nvidia-campaign-v4-pilot-rental1/reports-001/pilot-items-1-4.md','w').write(txt)
print(len(txt))
