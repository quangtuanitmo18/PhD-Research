# PILOT planning diagnostics, items 1-4 (rental 1, campaign nvidia-campaign-v4-pilot)

**PILOT / planning only.** Every number below comes from the verified pilot export (`analysis-extract-001`, 23 COMPLETE runs, 3 FAILED runs without data). Nothing here is used to fit or select a model, and the pilot's lambda_cap is never used for DEV or FINAL. Read-only analysis: no repo file, export file or prompt/output text was touched or printed. Seed 11 = TRAIN, seed 47 = SELECTION; no FINAL data were read. SELECTION rows appear only in descriptive counts/diagnostics, labelled as such; no estimate below pools SELECTION into a fit.

Scripts (all in `/private/tmp/claude-502/-Users-quangtuan-Workspace-University-PhD/4d5de379-1355-41f8-b2fe-e0a8a4a5a076/scratchpad/items14/`): `common.py`, `env.sh`, `load1.py` (rows via `analysis.preregistered.campaign_rows.load_rows`), `d1.py`, `d1b.py` (item 1), `d2a.py`, `d2b.py`, `d2c.py` (item 2), `d3.py`, `d3b.py`, `d3c.py`, `d3d.py` (item 3), `d4a.py` ... `d4i.py` (item 4). Run with the main `.venv` Python and the `PYTHONPATH` of the task (see `env.sh`).

## 0. Which rows are "measurement rows" (rule used)

- `raw/<run>/observations.json` holds `observations` and `request_rows`, 220 each for a standard run (1,100 / 5,500 for the longer runs). **All of them are measurement rows**: every `request_id` / `engine_request_id` contains `-measurement-NNNNN`, `request_status` is COMPLETED for all, and `attempted_count == completed_count == len(observations)`. I checked this on all 23 COMPLETE runs.
- **Warm-up is not in `observations.json`.** It is a separate phase stored in `bundle.json -> warmup_evidence` (for RHO040 seed 11: 100 warm-up requests dispatched, `warmup_completed` 100, `unsent_count` 120, reason CONVERGED, planned 220) and in `warmup-evidence.json`. So the "220 rows for a 200-completion run" is the planned 220 measurement attempts; there is nothing to strip.
- Rule used: every row of `observations.json` / `request_rows` (equivalently `load_rows`, `measurement-` request ids), over the 23 COMPLETE runs. The 3 FAILED runs have no `observations.json`. The M4 lag in item 4 uses exactly the rows the code uses (`raw_bundle_fields_v4.py:149-155`: all observations ordered by `request_index`).
- MIX1 "mark" in the code/data is the input-length bin `l_bin` in {64, 256, 1024, 4096}; each mark carries one output cap `output_tokens_max`: **64 -> 32, 256 -> 128, 1024 -> 256, 4096 -> 512** (verified on all 17,270 NATURAL_EOS rows). Below, "mark (max_tokens)" shows both.

## 1. Truncation and service-time variability (NATURAL_EOS)

### 1.1 What the request body sends (code) and what the data can confirm

- NATURAL_EOS body: `src/paper1/backends/openai_stream.py:440-441` -> `vllm_extra_body = {"ignore_eos": False}`; `max_tokens` = `spec.output_tokens_max` at `:451`; temperature 0 (`:452`). **No `min_tokens` is sent for NATURAL_EOS**: `min_tokens` appears only in the FIXED_LENGTH branch (`:436-439`, `ignore_eos: True` plus `min_tokens = output_tokens_max`). Precisely: NATURAL_EOS does send `ignore_eos` explicitly, with value `False` (the vLLM default), never `True`. `extra_body` is merged into the JSON by `_http_sse_stream_factory` (`:383-385`) and is attached only when `vllm_mode` is true (`:465-466`); optional `top_k` / `repetition_penalty` / `top_p` etc. are added if configured (`:444-448`, `:453-460`), I did not check their configured values.
- The runtime derives `ignore_eos` from the generation mode: `src/paper1/nvidia_runtime.py:7493-7495` (measurement) and `:6818-6820` (warm-up); for a backend with `generate` (the OpenAI-streaming backend) it builds `RequestSpec(generation_mode, output_tokens_max)` (`:7507-7516`) and the body above is built from it; the `ignore_eos=` keyword at `:7650-7656` belongs to the legacy `send_streaming_request` fallback.
- **The raw evidence does not store request bodies.** `evidence/` holds `admission-trace.jsonl`, `admission-receipt.json`, `output-text.jsonl.gz`; the bundle and observations carry no `extra_body`, `ignore_eos`, `min_tokens` or payload key (grep over `raw/`, `manifest/`, `qualification/` found none). So `min_tokens` / `ignore_eos` cannot be confirmed from a stored body. What the data do show, indirectly: 1,345 NATURAL_EOS requests ended with `finish_reason = stop` at output lengths down to 2 tokens (mark 64: min 2, 1,024: min 6) - impossible if `min_tokens` equalled the cap or `ignore_eos` were true. The vLLM server was started with `max_num_seqs=16`, prefix caching off, chunked prefill, `max_num_batched_tokens=8192` (server log line 6).

### 1.2 Counts: capped versus natural stop, finish_reason

Definitions: capped = `output_tokens_actual == max_tokens`; natural = `output_tokens_actual < max_tokens`. `finish_reason` counts are taken from the observation (`length` / `stop`; no other value and no `None` occurs). "disagreements" = rows where `finish_reason` and the count disagree: `length` with count < max (0 rows) or `stop` with count == max (9 rows). No row has count > max.


| model | split | stage set | mark (max_tokens) | n | n capped (actual==max) | n natural (actual<max) | finish=length | finish=stop | other/None | disagreements | actual>max |
|---|---|---|---|---|---|---|---|---|---|---|---|
| main7b | TRAIN | CL-MIX1,OPEN-DEV,OPEN-DEV-LONG,PILOT-E6 | 64 (32) | 2021 | 1922 | 99 | 1920 | 101 | 0 | 2 | 0 |
| main7b | TRAIN | CL-MIX1,OPEN-DEV,OPEN-DEV-LONG,PILOT-E6 | 256 (128) | 2025 | 1882 | 143 | 1882 | 143 | 0 | 0 | 0 |
| main7b | TRAIN | CL-MIX1,OPEN-DEV,OPEN-DEV-LONG,PILOT-E6 | 1024 (256) | 1916 | 1727 | 189 | 1727 | 189 | 0 | 0 | 0 |
| main7b | TRAIN | CL-MIX1,OPEN-DEV,OPEN-DEV-LONG,PILOT-E6 | 4096 (512) | 1958 | 1720 | 238 | 1720 | 238 | 0 | 0 | 0 |
| main7b | TRAIN | CL-MIX1,OPEN-DEV,OPEN-DEV-LONG,PILOT-E6 | ALL marks | 7920 | 7251 | 669 | 7249 | 671 | 0 | 2 | 0 |
| main7b | SELECTION | CL-MIX1,OPEN-DEV,OPEN-DEV-LONG,OPEN-DEV-NOSAMPLER | 64 (32) | 2083 | 2020 | 63 | 2016 | 67 | 0 | 4 | 0 |
| main7b | SELECTION | CL-MIX1,OPEN-DEV,OPEN-DEV-LONG,OPEN-DEV-NOSAMPLER | 256 (128) | 2097 | 1993 | 104 | 1991 | 106 | 0 | 2 | 0 |
| main7b | SELECTION | CL-MIX1,OPEN-DEV,OPEN-DEV-LONG,OPEN-DEV-NOSAMPLER | 1024 (256) | 2021 | 1932 | 89 | 1932 | 89 | 0 | 0 | 0 |
| main7b | SELECTION | CL-MIX1,OPEN-DEV,OPEN-DEV-LONG,OPEN-DEV-NOSAMPLER | 4096 (512) | 2049 | 1737 | 312 | 1736 | 313 | 0 | 1 | 0 |
| main7b | SELECTION | CL-MIX1,OPEN-DEV,OPEN-DEV-LONG,OPEN-DEV-NOSAMPLER | ALL marks | 8250 | 7682 | 568 | 7675 | 575 | 0 | 7 | 0 |
| external3b | TRAIN | OPEN-DEV-3B | 64 (32) | 266 | 255 | 11 | 255 | 11 | 0 | 0 | 0 |
| external3b | TRAIN | OPEN-DEV-3B | 256 (128) | 293 | 269 | 24 | 269 | 24 | 0 | 0 | 0 |
| external3b | TRAIN | OPEN-DEV-3B | 1024 (256) | 268 | 244 | 24 | 244 | 24 | 0 | 0 | 0 |
| external3b | TRAIN | OPEN-DEV-3B | 4096 (512) | 273 | 233 | 40 | 233 | 40 | 0 | 0 | 0 |
| external3b | TRAIN | OPEN-DEV-3B | ALL marks | 1100 | 1001 | 99 | 1001 | 99 | 0 | 0 | 0 |
| main7b | TRAIN+SELECTION | all | ALL | 16170 | 14933 | 1237 | 14924 | 1246 | 0 | 9 | 0 |
| external3b | TRAIN+SELECTION | all | ALL | 1100 | 1001 | 99 | 1001 | 99 | 0 | 0 | 0 |
| both | both | all | ALL | 17270 | 15934 | 1336 | 15925 | 1345 | 0 | 9 | 0 |


Findings:
- **About 92 % of all NATURAL_EOS requests hit the output cap** (14,933 of 16,170 for 7B, 1,001 of 1,100 for 3B; 15,934 of 17,270 by count, 15,925 by `finish_reason = length`). Natural stops are 5-14 % per mark. The share capped by mark (7B TRAIN): 95 % (mark 64), 93 % (256), 90 % (1024), 88 % (4096). The share is 89-95 % in every run (table below).
- The 9 disagreements are all `stop` with count exactly equal to the cap (mark 64: 6, mark 256: 2, mark 4096: 1): EOS landed on the last allowed token, so `finish_reason = stop` while the count says capped. They are counted as capped by count and as natural by `finish_reason`; effect on any share is at most 9 of 17,270.
- Among natural stops the median length is 0.43-0.70 of the cap (0.69 for mark 64, 0.59 for 256, 0.43 for 1024, 0.70 for 4096), so natural stops are not clustered just under the cap.

Share capped per run (descriptive; SELECTION rows included, not used in any fit):


| run | split | n | capped | share capped |
|---|---|---|---|---|
| external3b-OPEN-DEV-3B-RHO075-NATURAL_EOS-seed11 | TRAIN | 1100 | 1001 | 0.910 |
| main7b-CL-MIX1-K01-NATURAL_EOS-seed11 | TRAIN | 220 | 196 | 0.891 |
| main7b-CL-MIX1-K01-NATURAL_EOS-seed47 | SELECTION | 220 | 207 | 0.941 |
| main7b-CL-MIX1-K04-NATURAL_EOS-seed11 | TRAIN | 220 | 200 | 0.909 |
| main7b-CL-MIX1-K04-NATURAL_EOS-seed47 | SELECTION | 220 | 208 | 0.945 |
| main7b-CL-MIX1-K16-NATURAL_EOS-seed11 | TRAIN | 220 | 197 | 0.895 |
| main7b-CL-MIX1-K16-NATURAL_EOS-seed47 | SELECTION | 220 | 203 | 0.923 |
| main7b-OPEN-DEV-LONG-RHO075-NATURAL_EOS-seed11 | TRAIN | 5500 | 5057 | 0.919 |
| main7b-OPEN-DEV-LONG-RHO092-NATURAL_EOS-seed47 | SELECTION | 5500 | 5118 | 0.931 |
| main7b-OPEN-DEV-NOSAMPLER-RHO092-NATURAL_EOS-seed47 | SELECTION | 1100 | 1020 | 0.927 |
| main7b-OPEN-DEV-RHO040-NATURAL_EOS-seed11 | TRAIN | 220 | 195 | 0.886 |
| main7b-OPEN-DEV-RHO040-NATURAL_EOS-seed47 | SELECTION | 220 | 205 | 0.932 |
| main7b-OPEN-DEV-RHO075-NATURAL_EOS-seed11 | TRAIN | 220 | 197 | 0.895 |
| main7b-OPEN-DEV-RHO075-NATURAL_EOS-seed47 | SELECTION | 220 | 206 | 0.936 |
| main7b-OPEN-DEV-RHO092-NATURAL_EOS-seed11 | TRAIN | 220 | 199 | 0.905 |
| main7b-OPEN-DEV-RHO092-S-NATURAL_EOS-seed47 | SELECTION | 550 | 515 | 0.936 |
| main7b-PILOT-E6-BURST075-NATURAL_EOS-seed11 | TRAIN | 1100 | 1010 | 0.918 |


### 1.3 SCV of service time

SCV = sample variance (ddof 1) / mean^2. **S field used: `S_ms` of `request_rows` = engine-side `native_output_envelope_ns - native_scheduled_ns` of the admission trace** (`src/paper1/vllm_admission.py:3917`), which the join verifies against vLLM's own `api_ttft_after_schedule_ms + api_decode_ms` (parity check at `:3926-3940`). `W_ms` = `native_scheduled - native_queued` (`:3892`), `T_ms = W + S` (`:3918`). For the k = 1 runs `C_adm` is 1 on all 440 rows, so S is the isolated service time and W is about 0.15 ms (T = S + 0.15 ms). I also show SCV of T and of the client-side completion minus send stamp (`completion_ns - client_send_ns`) and of the output length N for comparison.


| subset | mark | n | mean S (s) | SD S (s) | SCV S (s_ms) | SCV T=W+S | SCV client completion-send | SCV N (output tokens) | mean N |
|---|---|---|---|---|---|---|---|---|---|
| K01 TRAIN seed11 | 64 | 65 | 0.3725 | 0.0273 | 0.0054 | 0.0053 | 0.0051 | 0.0047 | 31.6 |
| K01 TRAIN seed11 | 256 | 53 | 1.4555 | 0.2276 | 0.0245 | 0.0245 | 0.0242 | 0.0248 | 124.0 |
| K01 TRAIN seed11 | 1024 | 48 | 2.7663 | 0.6870 | 0.0617 | 0.0617 | 0.0610 | 0.0641 | 232.8 |
| K01 TRAIN seed11 | 4096 | 54 | 6.0330 | 0.6648 | 0.0121 | 0.0121 | 0.0121 | 0.0133 | 491.5 |
| K01 TRAIN seed11 | ALL (as sampled, MIX1 composition) | 220 | 2.5451 | 2.2180 | 0.7595 | 0.7594 | 0.7557 | 0.7327 | 210.6 |
| K01 SELECTION seed47 | 64 | 52 | 0.3849 | 0.0504 | 0.0172 | 0.0172 | 0.0167 | 0.0175 | 31.4 |
| K01 SELECTION seed47 | 256 | 60 | 1.4935 | 0.2672 | 0.0320 | 0.0320 | 0.0318 | 0.0321 | 121.8 |
| K01 SELECTION seed47 | 1024 | 57 | 3.1280 | 0.2621 | 0.0070 | 0.0070 | 0.0070 | 0.0071 | 253.2 |
| K01 SELECTION seed47 | 4096 | 51 | 6.2282 | 1.1333 | 0.0331 | 0.0331 | 0.0330 | 0.0350 | 487.4 |
| K01 SELECTION seed47 | ALL (as sampled, MIX1 composition) | 220 | 2.7525 | 2.2239 | 0.6528 | 0.6527 | 0.6506 | 0.6277 | 219.2 |
| K01 both | 64 | 117 | 0.3780 | 0.0396 | 0.0110 | 0.0110 | 0.0105 | 0.0103 | 31.5 |
| K01 both | 256 | 113 | 1.4757 | 0.2491 | 0.0285 | 0.0285 | 0.0282 | 0.0284 | 122.9 |
| K01 both | 1024 | 105 | 2.9626 | 0.5321 | 0.0323 | 0.0322 | 0.0319 | 0.0323 | 243.8 |
| K01 both | 4096 | 105 | 6.1278 | 0.9232 | 0.0227 | 0.0227 | 0.0226 | 0.0235 | 489.5 |
| K01 both | ALL (as sampled, MIX1 composition) | 440 | 2.6488 | 2.2209 | 0.7030 | 0.7029 | 0.7000 | 0.6772 | 214.9 |
| 7B NATURAL_EOS all stages TRAIN | 64 | 2021 | 0.5531 | 0.1997 | 0.1303 | 0.8330 | 0.7732 | 0.0065 | 31.5 |
| 7B NATURAL_EOS all stages TRAIN | 256 | 2025 | 2.1195 | 0.5221 | 0.0607 | 0.1574 | 0.1544 | 0.0239 | 123.5 |
| 7B NATURAL_EOS all stages TRAIN | 1024 | 1916 | 4.2100 | 0.9806 | 0.0543 | 0.0809 | 0.0800 | 0.0313 | 243.2 |
| 7B NATURAL_EOS all stages TRAIN | 4096 | 1958 | 8.6561 | 1.6179 | 0.0349 | 0.0439 | 0.0436 | 0.0192 | 492.6 |
| 7B NATURAL_EOS all stages TRAIN | ALL | 7920 | 3.8415 | 3.2002 | 0.6940 | 0.6429 | 0.6319 | 0.6523 | 220.2 |
| 7B NATURAL_EOS all stages SELECTION | 64 | 2083 | 0.6007 | 0.2126 | 0.1253 | 1.7410 | 1.7044 | 0.0104 | 31.5 |
| 7B NATURAL_EOS all stages SELECTION | 256 | 2097 | 2.3424 | 0.5038 | 0.0463 | 0.8583 | 0.8458 | 0.0117 | 125.4 |
| 7B NATURAL_EOS all stages SELECTION | 1024 | 2021 | 4.6790 | 0.9278 | 0.0393 | 0.4623 | 0.4574 | 0.0191 | 249.3 |
| 7B NATURAL_EOS all stages SELECTION | 4096 | 2049 | 8.9956 | 2.4629 | 0.0750 | 0.2286 | 0.2268 | 0.0647 | 469.2 |
| 7B NATURAL_EOS all stages SELECTION | ALL | 8250 | 4.1274 | 3.4212 | 0.6871 | 0.7127 | 0.7048 | 0.6506 | 217.4 |
| 3B NATURAL_EOS (OPEN-DEV-3B rho .75) TRAIN | 64 | 266 | 0.3352 | 0.0915 | 0.0746 | 0.5602 | 0.5275 | 0.0057 | 31.6 |
| 3B NATURAL_EOS (OPEN-DEV-3B rho .75) TRAIN | 256 | 293 | 1.2635 | 0.2631 | 0.0434 | 0.0653 | 0.0647 | 0.0219 | 123.3 |
| 3B NATURAL_EOS (OPEN-DEV-3B rho .75) TRAIN | 1024 | 268 | 2.5548 | 0.5254 | 0.0423 | 0.0510 | 0.0502 | 0.0308 | 244.0 |
| 3B NATURAL_EOS (OPEN-DEV-3B rho .75) TRAIN | 4096 | 273 | 5.1805 | 0.8792 | 0.0288 | 0.0282 | 0.0279 | 0.0247 | 487.1 |
| 3B NATURAL_EOS (OPEN-DEV-3B rho .75) TRAIN | ALL | 1100 | 2.3258 | 1.8910 | 0.6611 | 0.6401 | 0.6290 | 0.6343 | 220.8 |
| 7B OPEN-DEV-LONG rho.75 TRAIN | 64 | 1397 | 0.5580 | 0.1934 | 0.1201 | 0.8698 | 0.8065 | 0.0067 | 31.5 |
| 7B OPEN-DEV-LONG rho.75 TRAIN | 256 | 1428 | 2.1616 | 0.5091 | 0.0555 | 0.1669 | 0.1631 | 0.0240 | 123.4 |
| 7B OPEN-DEV-LONG rho.75 TRAIN | 1024 | 1327 | 4.3261 | 0.9009 | 0.0434 | 0.0724 | 0.0715 | 0.0267 | 244.8 |
| 7B OPEN-DEV-LONG rho.75 TRAIN | 4096 | 1348 | 8.8804 | 1.5553 | 0.0307 | 0.0402 | 0.0398 | 0.0209 | 492.2 |
| 7B OPEN-DEV-LONG rho.75 TRAIN | ALL | 5500 | 3.9232 | 3.2574 | 0.6894 | 0.6308 | 0.6198 | 0.6521 | 219.7 |
| 7B OPEN-DEV-LONG rho.92 SELECTION | 64 | 1388 | 0.6151 | 0.2048 | 0.1108 | 1.3398 | 1.3166 | 0.0091 | 31.5 |
| 7B OPEN-DEV-LONG rho.92 SELECTION | 256 | 1383 | 2.4353 | 0.4458 | 0.0335 | 0.7285 | 0.7188 | 0.0075 | 126.1 |
| 7B OPEN-DEV-LONG rho.92 SELECTION | 1024 | 1368 | 4.8307 | 0.8567 | 0.0315 | 0.4216 | 0.4173 | 0.0202 | 248.9 |
| 7B OPEN-DEV-LONG rho.92 SELECTION | 4096 | 1361 | 9.2861 | 2.4108 | 0.0674 | 0.2142 | 0.2123 | 0.0662 | 468.3 |
| 7B OPEN-DEV-LONG rho.92 SELECTION | ALL | 5500 | 4.2670 | 3.4935 | 0.6703 | 0.6177 | 0.6113 | 0.6465 | 217.5 |


Reading (verified by running):
- k = 1 (CL-MIX1-K01), within a mark: SCV of S is 0.005-0.06 (seed 11) and 0.007-0.033 (seed 47); both seeds pooled 0.011 (mark 64), 0.029 (256), 0.032 (1024), 0.023 (4096). SCV of S equals SCV of N to within 0.003 absolute, i.e. S variability within a mark is output-length variability, as expected when about 90 % of rows share the same N = cap.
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


**Set A (diagnostics set: TRAIN, stages CL-MIX1+OPEN-DEV) — main7b** — runs: main7b-CL-MIX1-K01-NATURAL_EOS-seed11, main7b-CL-MIX1-K04-NATURAL_EOS-seed11, main7b-CL-MIX1-K16-NATURAL_EOS-seed11, main7b-OPEN-DEV-RHO040-NATURAL_EOS-seed11, main7b-OPEN-DEV-RHO075-NATURAL_EOS-seed11, main7b-OPEN-DEV-RHO092-NATURAL_EOS-seed11

| c | D_c | tau_c (s) | raw mu (1/s) | isotonic mu (1/s) | 1/sqrt(D_c) | runs with D_c>0: (D) |
|---|---|---|---|---|---|---|
| 1 | 226 | 571.23 | 0.396 | 0.396 | 0.067 | CL-MIX1-K01:220; CL-MIX1-K04:1; CL-MIX1-K16:1; OPEN-DEV-RHO040:2; OPEN-DEV-RHO075:1; OPEN-DEV-RHO092:1 |
| 2 | 12 | 16.57 | 0.724 | 0.724 | 0.289 | CL-MIX1-K04:1; CL-MIX1-K16:1; OPEN-DEV-RHO040:6; OPEN-DEV-RHO075:2; OPEN-DEV-RHO092:2 |
| 3 | 39 | 29.72 | 1.312 | 1.312 | 0.160 | CL-MIX1-K04:11; CL-MIX1-K16:1; OPEN-DEV-RHO040:17; OPEN-DEV-RHO075:7; OPEN-DEV-RHO092:3 |
| 4 | 242 | 179.73 | 1.346 | 1.346 | 0.064 | CL-MIX1-K04:207; CL-MIX1-K16:1; OPEN-DEV-RHO040:27; OPEN-DEV-RHO075:4; OPEN-DEV-RHO092:3 |
| 5 | 54 | 31.90 | 1.693 | 1.675 | 0.136 | CL-MIX1-K16:1; OPEN-DEV-RHO040:41; OPEN-DEV-RHO075:8; OPEN-DEV-RHO092:4 |
| 6 | 53 | 31.99 | 1.657 | 1.675 | 0.137 | CL-MIX1-K16:1; OPEN-DEV-RHO040:40; OPEN-DEV-RHO075:5; OPEN-DEV-RHO092:7 |
| 7 | 57 | 24.86 | 2.293 | 2.216 | 0.132 | CL-MIX1-K16:1; OPEN-DEV-RHO040:27; OPEN-DEV-RHO075:14; OPEN-DEV-RHO092:15 |
| 8 | 59 | 27.49 | 2.146 | 2.216 | 0.130 | CL-MIX1-K16:1; OPEN-DEV-RHO040:31; OPEN-DEV-RHO075:18; OPEN-DEV-RHO092:9 |
| 9 | 57 | 23.37 | 2.439 | 2.439 | 0.132 | CL-MIX1-K16:1; OPEN-DEV-RHO040:18; OPEN-DEV-RHO075:26; OPEN-DEV-RHO092:12 |
| 10 | 58 | 19.86 | 2.921 | 2.779 | 0.131 | CL-MIX1-K16:1; OPEN-DEV-RHO040:8; OPEN-DEV-RHO075:28; OPEN-DEV-RHO092:21 |
| 11 | 40 | 15.40 | 2.597 | 2.779 | 0.158 | CL-MIX1-K16:1; OPEN-DEV-RHO040:3; OPEN-DEV-RHO075:18; OPEN-DEV-RHO092:18 |
| 12 | 41 | 10.05 | 4.081 | 3.571 | 0.156 | CL-MIX1-K16:1; OPEN-DEV-RHO075:18; OPEN-DEV-RHO092:22 |
| 13 | 40 | 9.94 | 4.026 | 3.571 | 0.158 | CL-MIX1-K16:6; OPEN-DEV-RHO075:16; OPEN-DEV-RHO092:18 |
| 14 | 43 | 10.81 | 3.979 | 3.571 | 0.152 | CL-MIX1-K16:10; OPEN-DEV-RHO075:18; OPEN-DEV-RHO092:15 |
| 15 | 68 | 16.92 | 4.019 | 3.571 | 0.121 | CL-MIX1-K16:41; OPEN-DEV-RHO075:19; OPEN-DEV-RHO092:8 |
| 16 | 231 | 70.74 | 3.265 | 3.571 | 0.066 | CL-MIX1-K16:151; OPEN-DEV-RHO075:18; OPEN-DEV-RHO092:62 |

mu(16): raw 3.2653, isotonic 3.5711; lambda_cap_hat 3.71875; gap(raw top, as the code computes) = 0.1219 (below); gap(iso) = 0.0397 (below); status NOT_QUALIFIED: level c=K=16 fails the precision gate (D=231 < 1600)


**Set A (diagnostics set: TRAIN, stages CL-MIX1+OPEN-DEV) — external3b** — runs: external3b-OPEN-DEV-3B-RHO075-NATURAL_EOS-seed11

| c | D_c | tau_c (s) | raw mu (1/s) | isotonic mu (1/s) | 1/sqrt(D_c) | runs with D_c>0: (D) |
|---|---|---|---|---|---|---|
| 1 | 1 | 0.58 | 1.716 | 1.184 | 1.000 | OPEN-DEV-3B-RHO075:1 |
| 2 | 2 | 1.95 | 1.025 | 1.184 | 0.707 | OPEN-DEV-3B-RHO075:2 |
| 3 | 10 | 3.70 | 2.703 | 2.680 | 0.316 | OPEN-DEV-3B-RHO075:10 |
| 4 | 14 | 5.25 | 2.664 | 2.680 | 0.267 | OPEN-DEV-3B-RHO075:14 |
| 5 | 32 | 7.59 | 4.219 | 3.491 | 0.177 | OPEN-DEV-3B-RHO075:32 |
| 6 | 34 | 11.32 | 3.003 | 3.491 | 0.171 | OPEN-DEV-3B-RHO075:34 |
| 7 | 49 | 14.02 | 3.494 | 3.494 | 0.143 | OPEN-DEV-3B-RHO075:49 |
| 8 | 78 | 16.13 | 4.836 | 4.112 | 0.113 | OPEN-DEV-3B-RHO075:78 |
| 9 | 85 | 23.52 | 3.615 | 4.112 | 0.108 | OPEN-DEV-3B-RHO075:85 |
| 10 | 94 | 21.11 | 4.454 | 4.298 | 0.103 | OPEN-DEV-3B-RHO075:94 |
| 11 | 106 | 25.42 | 4.170 | 4.298 | 0.097 | OPEN-DEV-3B-RHO075:106 |
| 12 | 123 | 27.06 | 4.546 | 4.546 | 0.090 | OPEN-DEV-3B-RHO075:123 |
| 13 | 130 | 23.25 | 5.590 | 5.590 | 0.088 | OPEN-DEV-3B-RHO075:130 |
| 14 | 119 | 19.81 | 6.007 | 5.998 | 0.092 | OPEN-DEV-3B-RHO075:119 |
| 15 | 87 | 13.57 | 6.412 | 5.998 | 0.107 | OPEN-DEV-3B-RHO075:87 |
| 16 | 136 | 23.64 | 5.753 | 5.998 | 0.086 | OPEN-DEV-3B-RHO075:136 |

mu(16): raw 5.7531, isotonic 5.9979; lambda_cap_hat 6.04167; gap(raw top, as the code computes) = 0.0478 (below); gap(iso) = 0.0072 (below); status NOT_QUALIFIED: level c=K=16 fails the precision gate (D=136 < 1600)


**Set B (all TRAIN NATURAL_EOS runs: A + OPEN-DEV-LONG rho .75 + PILOT-E6 burst .75) — main7b** — runs: main7b-CL-MIX1-K01-NATURAL_EOS-seed11, main7b-CL-MIX1-K04-NATURAL_EOS-seed11, main7b-CL-MIX1-K16-NATURAL_EOS-seed11, main7b-OPEN-DEV-LONG-RHO075-NATURAL_EOS-seed11, main7b-OPEN-DEV-RHO040-NATURAL_EOS-seed11, main7b-OPEN-DEV-RHO075-NATURAL_EOS-seed11, main7b-OPEN-DEV-RHO092-NATURAL_EOS-seed11, main7b-PILOT-E6-BURST075-NATURAL_EOS-seed11

| c | D_c | tau_c (s) | raw mu (1/s) | isotonic mu (1/s) | 1/sqrt(D_c) | runs with D_c>0: (D) |
|---|---|---|---|---|---|---|
| 1 | 230 | 576.52 | 0.399 | 0.399 | 0.066 | CL-MIX1-K01:220; CL-MIX1-K04:1; CL-MIX1-K16:1; OPEN-DEV-LONG-RHO075:1; OPEN-DEV-RHO040:2; OPEN-DEV-RHO075:1; OPEN-DEV-RHO092:1; PILOT-E6-BURST075:3 |
| 2 | 29 | 43.58 | 0.665 | 0.665 | 0.186 | CL-MIX1-K04:1; CL-MIX1-K16:1; OPEN-DEV-LONG-RHO075:13; OPEN-DEV-RHO040:6; OPEN-DEV-RHO075:2; OPEN-DEV-RHO092:2; PILOT-E6-BURST075:4 |
| 3 | 99 | 86.60 | 1.143 | 1.143 | 0.101 | CL-MIX1-K04:11; CL-MIX1-K16:1; OPEN-DEV-LONG-RHO075:46; OPEN-DEV-RHO040:17; OPEN-DEV-RHO075:7; OPEN-DEV-RHO092:3; PILOT-E6-BURST075:14 |
| 4 | 376 | 263.97 | 1.424 | 1.424 | 0.052 | CL-MIX1-K04:207; CL-MIX1-K16:1; OPEN-DEV-LONG-RHO075:109; OPEN-DEV-RHO040:27; OPEN-DEV-RHO075:4; OPEN-DEV-RHO092:3; PILOT-E6-BURST075:25 |
| 5 | 238 | 134.90 | 1.764 | 1.764 | 0.065 | CL-MIX1-K16:1; OPEN-DEV-LONG-RHO075:145; OPEN-DEV-RHO040:41; OPEN-DEV-RHO075:8; OPEN-DEV-RHO092:4; PILOT-E6-BURST075:39 |
| 6 | 319 | 164.12 | 1.944 | 1.944 | 0.056 | CL-MIX1-K16:1; OPEN-DEV-LONG-RHO075:209; OPEN-DEV-RHO040:40; OPEN-DEV-RHO075:5; OPEN-DEV-RHO092:7; PILOT-E6-BURST075:57 |
| 7 | 400 | 181.61 | 2.203 | 2.203 | 0.050 | CL-MIX1-K16:1; OPEN-DEV-LONG-RHO075:276; OPEN-DEV-RHO040:27; OPEN-DEV-RHO075:14; OPEN-DEV-RHO092:15; PILOT-E6-BURST075:67 |
| 8 | 456 | 194.63 | 2.343 | 2.343 | 0.047 | CL-MIX1-K16:1; OPEN-DEV-LONG-RHO075:342; OPEN-DEV-RHO040:31; OPEN-DEV-RHO075:18; OPEN-DEV-RHO092:9; PILOT-E6-BURST075:55 |
| 9 | 478 | 189.23 | 2.526 | 2.526 | 0.046 | CL-MIX1-K16:1; OPEN-DEV-LONG-RHO075:364; OPEN-DEV-RHO040:18; OPEN-DEV-RHO075:26; OPEN-DEV-RHO092:12; PILOT-E6-BURST075:57 |
| 10 | 504 | 180.44 | 2.793 | 2.793 | 0.045 | CL-MIX1-K16:1; OPEN-DEV-LONG-RHO075:390; OPEN-DEV-RHO040:8; OPEN-DEV-RHO075:28; OPEN-DEV-RHO092:21; PILOT-E6-BURST075:56 |
| 11 | 502 | 168.94 | 2.971 | 2.971 | 0.045 | CL-MIX1-K16:1; OPEN-DEV-LONG-RHO075:391; OPEN-DEV-RHO040:3; OPEN-DEV-RHO075:18; OPEN-DEV-RHO092:18; PILOT-E6-BURST075:71 |
| 12 | 517 | 170.77 | 3.027 | 3.027 | 0.044 | CL-MIX1-K16:1; OPEN-DEV-LONG-RHO075:402; OPEN-DEV-RHO075:18; OPEN-DEV-RHO092:22; PILOT-E6-BURST075:74 |
| 13 | 508 | 151.67 | 3.349 | 3.294 | 0.044 | CL-MIX1-K16:6; OPEN-DEV-LONG-RHO075:387; OPEN-DEV-RHO075:16; OPEN-DEV-RHO092:18; PILOT-E6-BURST075:81 |
| 14 | 458 | 141.59 | 3.235 | 3.294 | 0.047 | CL-MIX1-K16:10; OPEN-DEV-LONG-RHO075:351; OPEN-DEV-RHO075:18; OPEN-DEV-RHO092:15; PILOT-E6-BURST075:64 |
| 15 | 452 | 128.32 | 3.522 | 3.522 | 0.047 | CL-MIX1-K16:41; OPEN-DEV-LONG-RHO075:320; OPEN-DEV-RHO075:19; OPEN-DEV-RHO092:8; PILOT-E6-BURST075:64 |
| 16 | 2354 | 666.38 | 3.533 | 3.533 | 0.021 | CL-MIX1-K16:151; OPEN-DEV-LONG-RHO075:1754; OPEN-DEV-RHO075:18; OPEN-DEV-RHO092:62; PILOT-E6-BURST075:369 |

mu(16): raw 3.5325, isotonic 3.5325; lambda_cap_hat 3.71875; gap(raw top, as the code computes) = 0.0501 (below); gap(iso) = 0.0501 (below); status QUALIFIED: None


**Set B (all TRAIN NATURAL_EOS runs: A + OPEN-DEV-LONG rho .75 + PILOT-E6 burst .75) — external3b** — runs: external3b-OPEN-DEV-3B-RHO075-NATURAL_EOS-seed11

| c | D_c | tau_c (s) | raw mu (1/s) | isotonic mu (1/s) | 1/sqrt(D_c) | runs with D_c>0: (D) |
|---|---|---|---|---|---|---|
| 1 | 1 | 0.58 | 1.716 | 1.184 | 1.000 | OPEN-DEV-3B-RHO075:1 |
| 2 | 2 | 1.95 | 1.025 | 1.184 | 0.707 | OPEN-DEV-3B-RHO075:2 |
| 3 | 10 | 3.70 | 2.703 | 2.680 | 0.316 | OPEN-DEV-3B-RHO075:10 |
| 4 | 14 | 5.25 | 2.664 | 2.680 | 0.267 | OPEN-DEV-3B-RHO075:14 |
| 5 | 32 | 7.59 | 4.219 | 3.491 | 0.177 | OPEN-DEV-3B-RHO075:32 |
| 6 | 34 | 11.32 | 3.003 | 3.491 | 0.171 | OPEN-DEV-3B-RHO075:34 |
| 7 | 49 | 14.02 | 3.494 | 3.494 | 0.143 | OPEN-DEV-3B-RHO075:49 |
| 8 | 78 | 16.13 | 4.836 | 4.112 | 0.113 | OPEN-DEV-3B-RHO075:78 |
| 9 | 85 | 23.52 | 3.615 | 4.112 | 0.108 | OPEN-DEV-3B-RHO075:85 |
| 10 | 94 | 21.11 | 4.454 | 4.298 | 0.103 | OPEN-DEV-3B-RHO075:94 |
| 11 | 106 | 25.42 | 4.170 | 4.298 | 0.097 | OPEN-DEV-3B-RHO075:106 |
| 12 | 123 | 27.06 | 4.546 | 4.546 | 0.090 | OPEN-DEV-3B-RHO075:123 |
| 13 | 130 | 23.25 | 5.590 | 5.590 | 0.088 | OPEN-DEV-3B-RHO075:130 |
| 14 | 119 | 19.81 | 6.007 | 5.998 | 0.092 | OPEN-DEV-3B-RHO075:119 |
| 15 | 87 | 13.57 | 6.412 | 5.998 | 0.107 | OPEN-DEV-3B-RHO075:87 |
| 16 | 136 | 23.64 | 5.753 | 5.998 | 0.086 | OPEN-DEV-3B-RHO075:136 |

mu(16): raw 5.7531, isotonic 5.9979; lambda_cap_hat 6.04167; gap(raw top, as the code computes) = 0.0478 (below); gap(iso) = 0.0072 (below); status NOT_QUALIFIED: level c=K=16 fails the precision gate (D=136 < 1600)



### 2.3 Closed-loop throughput X(k) per CL-MIX1 run

X client = completed / (last completion - first send) from the observations; X trace = completed / run window from the admission trace (they agree to 4 decimals). Mean running = time average of the running count in the window. SELECTION rows are descriptive only.


| run | split | k | N completed | X client = N/(last completion - first send) | X trace = N/window | mean running (time-avg) | share of time at c=k | mu_hat-set contribution: D_k/tau_k |
|---|---|---|---|---|---|---|---|---|
| main7b-CL-MIX1-K01-seed11 | TRAIN | 1 | 220 | 0.3873 | 0.3873 | 0.99 | 0.986 | 220/559.90 = 0.393 |
| main7b-CL-MIX1-K01-seed47 | SELECTION (descriptive only) | 1 | 220 | 0.3586 | 0.3586 | 0.99 | 0.987 | 220/605.53 = 0.363 |
| main7b-CL-MIX1-K04-seed11 | TRAIN | 4 | 220 | 1.3714 | 1.3714 | 3.86 | 0.904 | 207/144.94 = 1.428 |
| main7b-CL-MIX1-K04-seed47 | SELECTION (descriptive only) | 4 | 220 | 1.3310 | 1.3311 | 3.85 | 0.902 | 203/149.09 = 1.362 |
| main7b-CL-MIX1-K16-seed11 | TRAIN | 16 | 220 | 3.2344 | 3.2348 | 14.85 | 0.701 | 151/47.66 = 3.168 |
| main7b-CL-MIX1-K16-seed47 | SELECTION (descriptive only) | 16 | 220 | 3.1750 | 3.1753 | 14.83 | 0.695 | 150/48.18 = 3.114 |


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


| rho_nom | lambda (7B) = rho*3.71875 | /mu(16) raw A | /mu(16) iso A | /mu(16) raw B | /mu(16) iso B | lambda (3B)=rho*6.04167 | /mu(16) raw 3B | /mu(16) iso 3B |
|---|---|---|---|---|---|---|---|---|
| 0.20 | 0.7438 | 0.228 | 0.208 | 0.211 | 0.211 | 1.2083 | 0.210 | 0.201 |
| 0.40 | 1.4875 | 0.456 | 0.417 | 0.421 | 0.421 | 2.4167 | 0.420 | 0.403 |
| 0.60 | 2.2312 | 0.683 | 0.625 | 0.632 | 0.632 | 3.6250 | 0.630 | 0.604 |
| 0.75 | 2.7891 | 0.854 | 0.781 | 0.790 | 0.790 | 4.5312 | 0.788 | 0.755 |
| 0.85 | 3.1609 | 0.968 | 0.885 | 0.895 | 0.895 | 5.1354 | 0.893 | 0.856 |
| 0.92 | 3.4213 | 1.048 | 0.958 | 0.969 | 0.969 | 5.5583 | 0.966 | 0.927 |


Reading: with the diagnostics' raw mu_hat(16) = 3.265, rho_nom 0.92 gives lambda / mu_hat(16) = 1.048 (above 1: nominally overloaded) and 0.85 gives 0.968; with the isotonic or set-B value (3.57 / 3.53) they are 0.96-0.97 and 0.885-0.895. So the 0.85 and 0.92 cells are within 3-12 % of the engine's estimated saturation rate in every variant, and the answer to "is rho_nom = 0.92 below saturation" depends on which mu_hat(16) is trusted (descriptive aside: the SELECTION LONG-RHO092 run, 5,500 requests at lambda = 3.42, completed at 3.40 / s with mean running count 14.5 of 16, and its tau_hat is flagged TAU_UNSTABLE: 108).

## 3. Send stamp versus engine QUEUED

### 3.1 Definitions as the code and records have them

- **T's origin is the engine's QUEUED timestamp, not the client send.** `W = native_scheduled_ns - native_queued_ns` (`src/paper1/vllm_admission.py:3892`), `S = native_output_envelope_ns - native_scheduled_ns` (`:3917`), `T = W + S` (`:3918`). The client send stamp `client_send_ns` (`time.perf_counter_ns()`, `src/paper1/backends/base.py:31`, stamped by `stamp_send()` immediately before `urlopen`: `openai_stream.py:392`) is not part of T, W or S. Whatever happens between the stamp and the QUEUED event (connect, HTTP parse, chat-template and tokenisation in the API server, hand-over to the engine core and the engine core's pick-up) is outside T.
- Engine side: `admission-trace.jsonl`, event `QUEUED`, field `native_queued_ns` (vLLM's own QUEUED event time) and the logging time `monotonic_ns` (`vllm_admission.py:2145-2158`: `time.monotonic_ns()` when the scheduler logs it).
- **The clocks are comparable.** Client stamp: `perf_counter_ns`; engine: vLLM `monotonic`; both CLOCK_MONOTONIC of the same host and the same pod; trace and observations carry the same `clock_domain_id` = `paper1-host-monotonic`; the validator rejects any event earlier than the request's `client_send_ns` (`vllm_admission.py:3318-3340`, INVALID_TIMESTAMP_ORDER). In the data: the gap is positive for all 18,590 rows of all 23 runs (global minimum 2.57 ms), and `native_queued_ns` and the QUEUED event's `monotonic_ns` differ by about 0.01 ms. What cannot be proven from data alone is a zero offset between the two clock readings; a constant bias below the 2.57 ms floor cannot be excluded, but the floor is a plausible HTTP plus tokenisation cost.
- Join: observation `request_id` -> `request_rows.engine_request_id` -> trace QUEUED (all 100 % of rows join in every run). Gap = `native_queued_ns - client_send_ns`.

### 3.2 Per run: gap median and p99, and as a share of median T (T = `T_ms`)


| run | split | n | median gap ms | p99 gap ms | min | max | median T ms | median gap / median T | p99 gap / median T | median gap(monotonic_ns of QUEUED event) ms |
|---|---|---|---|---|---|---|---|---|---|---|
| external3b-OPEN-DEV-3B-RHO075-seed11 | TRAIN | 1100/1100 | 14.03 | 134.09 | 3.87 | 222.75 | 1639 | 0.0086 | 0.0818 | 14.03 |
| main7b-CL-MIX1-K01-seed11 | TRAIN | 220/220 | 8.21 | 28.07 | 3.03 | 29.39 | 1513 | 0.0054 | 0.0185 | 8.22 |
| main7b-CL-MIX1-K01-seed47 | SELECTION | 220/220 | 6.74 | 25.04 | 2.80 | 26.63 | 1614 | 0.0042 | 0.0155 | 6.74 |
| main7b-CL-MIX1-K04-seed11 | TRAIN | 220/220 | 13.59 | 191.54 | 4.20 | 270.88 | 1843 | 0.0074 | 0.1039 | 13.59 |
| main7b-CL-MIX1-K04-seed47 | SELECTION | 220/220 | 13.85 | 221.89 | 4.84 | 268.95 | 1775 | 0.0078 | 0.1250 | 13.85 |
| main7b-CL-MIX1-K16-seed11 | TRAIN | 220/220 | 18.77 | 262.59 | 3.84 | 273.23 | 4104 | 0.0046 | 0.0640 | 18.77 |
| main7b-CL-MIX1-K16-seed47 | SELECTION | 220/220 | 19.34 | 491.48 | 5.13 | 506.59 | 4007 | 0.0048 | 0.1227 | 19.34 |
| main7b-E1-P02-FIXED_LENGTH-seed11 | TRAIN | 220/220 | 4.29 | 9.01 | 2.90 | 10.80 | 374 | 0.0115 | 0.0241 | 4.30 |
| main7b-E1-P02-FIXED_LENGTH-seed47 | SELECTION | 220/220 | 3.71 | 8.83 | 2.57 | 9.80 | 373 | 0.0099 | 0.0236 | 3.72 |
| main7b-E1-P03-FIXED_LENGTH-seed11 | TRAIN | 220/220 | 6.17 | 15.76 | 3.83 | 16.81 | 1479 | 0.0042 | 0.0107 | 6.17 |
| main7b-E1-P03-FIXED_LENGTH-seed47 | SELECTION | 220/220 | 5.96 | 13.33 | 4.00 | 13.80 | 1483 | 0.0040 | 0.0090 | 5.97 |
| main7b-E1-P04-FIXED_LENGTH-seed11 | TRAIN | 220/220 | 7.52 | 13.69 | 5.35 | 16.00 | 2970 | 0.0025 | 0.0046 | 7.53 |
| main7b-E1-P04-FIXED_LENGTH-seed47 | SELECTION | 220/220 | 7.86 | 13.83 | 5.60 | 18.87 | 3138 | 0.0025 | 0.0044 | 7.86 |
| main7b-OPEN-DEV-LONG-RHO075-seed11 | TRAIN | 5500/5500 | 18.85 | 268.86 | 3.08 | 506.47 | 3441 | 0.0055 | 0.0781 | 18.85 |
| main7b-OPEN-DEV-LONG-RHO092-seed47 | SELECTION | 5500/5500 | 20.84 | 281.00 | 3.63 | 420.57 | 6968 | 0.0030 | 0.0403 | 20.84 |
| main7b-OPEN-DEV-NOSAMPLER-RHO092-seed47 | SELECTION | 1100/1100 | 20.52 | 272.86 | 4.19 | 504.43 | 5756 | 0.0036 | 0.0474 | 20.53 |
| main7b-OPEN-DEV-RHO040-seed11 | TRAIN | 220/220 | 16.76 | 186.94 | 3.61 | 197.47 | 2825 | 0.0059 | 0.0662 | 16.76 |
| main7b-OPEN-DEV-RHO040-seed47 | SELECTION | 220/220 | 15.55 | 290.11 | 4.32 | 317.40 | 2026 | 0.0077 | 0.1432 | 15.55 |
| main7b-OPEN-DEV-RHO075-seed11 | TRAIN | 220/220 | 17.34 | 256.69 | 3.81 | 280.97 | 2317 | 0.0075 | 0.1108 | 17.35 |
| main7b-OPEN-DEV-RHO075-seed47 | SELECTION | 220/220 | 16.77 | 286.77 | 3.34 | 291.63 | 2511 | 0.0067 | 0.1142 | 16.77 |
| main7b-OPEN-DEV-RHO092-seed11 | TRAIN | 220/220 | 16.07 | 237.86 | 3.46 | 255.33 | 2803 | 0.0057 | 0.0849 | 16.07 |
| main7b-OPEN-DEV-RHO092-S-seed47 | SELECTION | 550/550 | 17.95 | 284.90 | 3.39 | 448.02 | 3911 | 0.0046 | 0.0729 | 17.95 |
| main7b-PILOT-E6-BURST075-seed11 | TRAIN | 1100/1100 | 19.75 | 302.19 | 3.00 | 497.98 | 3392 | 0.0058 | 0.0891 | 19.75 |


(The last column uses the QUEUED event's `monotonic_ns` instead of `native_queued_ns`; they differ by about 0.01 ms.)

Reading:
- Median gap 4-8 ms for k = 1 and fixed-length runs, 14-21 ms under load; **0.25-1.2 % of median T** (0.3-0.9 % for the OPEN-DEV / LONG runs). The median gap grows with prompt length: k = 1 mark 64 / 256 / 1024 / 4096 = 4.9 / 6.5 / 10.4 / 18.3 ms (seed 11).
- **p99 gap is 134-302 ms (max 197-507 ms) in every run with concurrency 4 or more, versus 25-28 ms at k = 1 and 9-16 ms in the fixed-length k = 1 runs**, i.e. 6-14 % of median T. It does not depend on the sampler: LONG-RHO092 (sampler on) p99 281 ms, NOSAMPLER-RHO092 p99 273 ms.
- **The tail is explained by long prefills, verified by association on data.** For each request I checked whether its send-to-QUEUED interval overlaps the prefill window (`native_scheduled` to `native_scheduled + api_ttft_after_schedule`) of another request with at least 3,000 input tokens: LONG-RHO075: 99.5 % of requests with gap >= 100 ms overlap one, versus 36.9 % of 30-100 ms and 2.2 % of gap < 30 ms; K04: 4 of 4; RHO040: 12 of 12 versus 2.7 %.

| run | gap class | n | share overlapping the prefill window of some other request with >=3000 input tokens | share overlapping any other request prefill window (>=1 token) |
|---|---|---|---|---|
| main7b-OPEN-DEV-LONG-RHO075-seed11 | gap < 30 ms | 4072 | 0.022 | 0.095 |
| main7b-OPEN-DEV-LONG-RHO075-seed11 | 30-100 ms | 793 | 0.369 | 0.716 |
| main7b-OPEN-DEV-LONG-RHO075-seed11 | gap >= 100 ms | 635 | 0.995 | 1.000 |
| main7b-CL-MIX1-K04-seed11 | gap < 30 ms | 206 | 0.000 | 0.039 |
| main7b-CL-MIX1-K04-seed11 | 30-100 ms | 10 | 0.000 | 0.300 |
| main7b-CL-MIX1-K04-seed11 | gap >= 100 ms | 4 | 1.000 | 1.000 |
| main7b-OPEN-DEV-RHO040-seed11 | gap < 30 ms | 188 | 0.027 | 0.080 |
| main7b-OPEN-DEV-RHO040-seed11 | 30-100 ms | 20 | 0.250 | 0.500 |
| main7b-OPEN-DEV-RHO040-seed11 | gap >= 100 ms | 12 | 1.000 | 1.000 |


  One 4,096-mark prefill step takes about 0.25 s (e.g. TTFT after schedule 267 ms for a 4,256-token prompt in RHO040), which is also the scale of the p99 gap (267-300 ms) and the maximum of about 500 ms (two such steps). The mechanism (inferred, not shown by a direct engine-loop trace): the engine core stamps QUEUED when it picks the request up after the running step, so a request arriving during a long-prefill step is queued only when that step ends. Consequence for planning: T and W, as defined, omit this ingestion wait: 11-15 % of requests in the LONG runs have more than 100 ms between send and QUEUED.
- Per mark in the LONG runs (T median, gap median/p99, share with gap > 100 ms):


| run | max_tokens | n | median T ms | median gap ms | p99 gap ms | median gap/median T | share of requests with gap > 100 ms | mean gap/mean T |
|---|---|---|---|---|---|---|---|---|
| main7b-OPEN-DEV-LONG-RHO075-seed11 | 32 | 1397 | 529 | 13.9 | 274 | 0.026 | 0.112 | 0.0402 |
| main7b-OPEN-DEV-LONG-RHO075-seed11 | 128 | 1428 | 2269 | 15.5 | 268 | 0.007 | 0.113 | 0.0157 |
| main7b-OPEN-DEV-LONG-RHO075-seed11 | 256 | 1327 | 4553 | 18.6 | 270 | 0.004 | 0.112 | 0.0087 |
| main7b-OPEN-DEV-LONG-RHO075-seed11 | 512 | 1348 | 9338 | 27.9 | 267 | 0.003 | 0.125 | 0.0053 |
| main7b-OPEN-DEV-LONG-RHO092-seed47 | 32 | 1388 | 2681 | 15.4 | 272 | 0.006 | 0.120 | 0.0084 |
| main7b-OPEN-DEV-LONG-RHO092-seed47 | 128 | 1383 | 4502 | 16.6 | 267 | 0.004 | 0.150 | 0.0066 |
| main7b-OPEN-DEV-LONG-RHO092-seed47 | 256 | 1368 | 6887 | 19.6 | 284 | 0.003 | 0.137 | 0.0048 |
| main7b-OPEN-DEV-LONG-RHO092-seed47 | 512 | 1361 | 11750 | 31.1 | 300 | 0.003 | 0.148 | 0.0043 |


  For the shortest class (max_tokens 32) at rho 0.75, the mean gap is 4.0 % of mean T and the median gap is 2.6 % of the median T; for the other classes below 1.6 %.
- Gap by mark and by outstanding requests (client side), for the record:


| run | max_tokens (mark) | n | median gap ms | p99 gap ms |
|---|---|---|---|---|
| main7b-CL-MIX1-K01-seed11 | 32 | 65 | 4.85 | 13.33 |
| main7b-CL-MIX1-K01-seed11 | 128 | 53 | 6.50 | 10.23 |
| main7b-CL-MIX1-K01-seed11 | 256 | 48 | 10.36 | 20.08 |
| main7b-CL-MIX1-K01-seed11 | 512 | 54 | 18.30 | 29.39 |
| main7b-OPEN-DEV-LONG-RHO075-seed11 | 32 | 1397 | 13.94 | 274.47 |
| main7b-OPEN-DEV-LONG-RHO075-seed11 | 128 | 1428 | 15.49 | 268.11 |
| main7b-OPEN-DEV-LONG-RHO075-seed11 | 256 | 1327 | 18.57 | 269.55 |
| main7b-OPEN-DEV-LONG-RHO075-seed11 | 512 | 1348 | 27.86 | 267.25 |

| run | outstanding at send (client) | n | median gap ms | p99 gap ms |
|---|---|---|---|---|
| main7b-OPEN-DEV-LONG-RHO075-seed11 | 0-0 | 1 | 10.37 | 10.37 |
| main7b-OPEN-DEV-LONG-RHO075-seed11 | 1-4 | 304 | 16.18 | 223.83 |
| main7b-OPEN-DEV-LONG-RHO075-seed11 | 5-9 | 1565 | 17.48 | 249.58 |
| main7b-OPEN-DEV-LONG-RHO075-seed11 | 10-13 | 1538 | 19.12 | 279.78 |
| main7b-OPEN-DEV-LONG-RHO075-seed11 | 14-16 | 860 | 21.29 | 308.71 |
| main7b-OPEN-DEV-LONG-RHO075-seed11 | 17-99 | 1232 | 19.52 | 257.67 |


## 4. M4 FAIL: `main7b-OPEN-DEV-RHO040-NATURAL_EOS-seed11`

### 4.1 Definition (code)

- Lag per request = send time minus planned send time, both from the run origin: `analysis/preregistered/measurement_checks_v4.py:145-152` (`generator_lags_ms`), with send offset = `(client_send_ns - measurement_origin_ns) / 1e9` and planned = `scheduled_offset_s` (`analysis/preregistered/raw_bundle_fields_v4.py:68-79`, rows `:149-155`, all observations ordered by `request_index`). M4 = p99 of the lags by the "higher" rule (`quantile_higher`, `:48-55`; for n = 220 it is the 218th order statistic, i.e. the **3rd largest** lag) below 5 ms (`:38`, `:155-168`). It binds (blocking) only at rho >= 0.92 and for Gamma runs (`measurement_report_v4.py:171-182`); for RHO040 the criterion is reported, not blocking (outcome FAIL, `blocking: false`).
- Pacing (`src/paper1/nvidia_runtime.py:4683-4710`, `:8565-8615`): lead and gate. The main thread hands request i to a worker at (send time - 0.25 s), polling in 10 ms steps (`abort_event.wait`), and then waits up to 0.5 s for the worker to signal it has started (`started_evt.wait(timeout=0.5)`, `:8610`); the worker takes `state_lock`, runs `watchdog.check_and_advance("dispatch")` (which calls `persist()`, i.e. reads and rewrites `budget-usage.json` under the watchdog lock, `:1538-1550`; the run's campaign directory is `/workspace/campaigns/...` on the pod), resolves the prompt, then waits at the gate (`wait_until_send_time`, `:4699-4719`) and stamps `client_send_ns` (`openai_stream.py:392`). `send_pacing.late_at_gate` / `min_gate_slack_s` count the requests that reached the gate after their send time (`:7865-7880`).

### 4.2 Lag series summary (measured)

All 220 rows: median lag 0.032 ms, p90 0.072 ms, p99 **326.1 ms**, max **517.0 ms**, min about 0. Only 8 requests have lag above 1 ms; **4 have lag above 50 ms** and they are consecutive: request indices 177-180.

| run | split | rho | n | median lag ms | p90 | p99 | max | n>5ms | n>50ms | late_at_gate | min_gate_slack_s | origin->first planned (s) | CPU quota | nr_throttled delta | throttled_time delta (s) | cpu use / quota-time |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| external3b-OPEN-DEV-3B-RHO075-seed11 | TRAIN | 0.75 | 1100 | 0.037 | 0.171 | 3.660 | 9.7 | 5 | 0 | 0 | 0.190 | 0.121 | 27.2 | 0 | 0.000 | 0.027 (=0.7 cpu) |
| main7b-OPEN-DEV-LONG-RHO075-seed11 | TRAIN | 0.75 | 5500 | 0.036 | 0.155 | 3.406 | 9.0 | 26 | 0 | 0 | 0.095 | 2.559 | 27.2 | 0 | 0.000 | 0.019 (=0.5 cpu) |
| main7b-OPEN-DEV-LONG-RHO092-seed47 | SELECTION | 0.92 | 5500 | 0.040 | 0.396 | 4.699 | 92.0 | 51 | 2 | 0 | 0.023 | 0.391 | 27.2 | 0 | 0.000 | 0.026 (=0.7 cpu) |
| main7b-OPEN-DEV-NOSAMPLER-RHO092-seed47 | SELECTION | 0.92 | 1100 | 0.039 | 0.301 | 3.794 | 10.6 | 7 | 0 | 0 | 0.125 | 0.391 | 27.2 | 0 | 0.000 | 0.023 (=0.6 cpu) |
| main7b-OPEN-DEV-RHO040-seed11 | TRAIN | 0.4 | 220 | 0.032 | 0.072 | 326.108 | 517.0 | 4 | 4 | 4 | -0.517 | 0.256 | 27.2 | 0 | 0.000 | 0.014 (=0.4 cpu) |
| main7b-OPEN-DEV-RHO040-seed47 | SELECTION | 0.4 | 220 | 0.032 | 0.057 | 3.000 | 4.1 | 0 | 0 | 0 | 0.124 | 0.522 | 27.2 | 0 | 0.000 | 0.014 (=0.4 cpu) |
| main7b-OPEN-DEV-RHO075-seed11 | TRAIN | 0.75 | 220 | 0.037 | 0.119 | 2.997 | 7.1 | 2 | 0 | 0 | 0.220 | 0.073 | 27.2 | 0 | 0.000 | 0.017 (=0.5 cpu) |
| main7b-OPEN-DEV-RHO075-seed47 | SELECTION | 0.75 | 220 | 0.036 | 0.188 | 4.054 | 6.7 | 1 | 0 | 0 | 0.192 | 0.073 | 27.2 | 0 | 0.000 | 0.016 (=0.4 cpu) |
| main7b-OPEN-DEV-RHO092-seed11 | TRAIN | 0.92 | 220 | 0.037 | 0.090 | 3.125 | 4.7 | 0 | 0 | 0 | 0.213 | 0.265 | 27.2 | 0 | 0.000 | 0.017 (=0.5 cpu) |
| main7b-OPEN-DEV-RHO092-S-seed47 | SELECTION | 0.92 | 550 | 0.041 | 0.642 | 4.870 | 7.3 | 3 | 0 | 0 | 0.168 | 0.207 | 27.2 | 0 | 0.000 | 0.020 (=0.5 cpu) |
| main7b-PILOT-E6-BURST075-seed11 | TRAIN | 0.75 | 1100 | 0.035 | 0.111 | 2.439 | 35.6 | 5 | 0 | 0 | 0.117 | 0.025 | 27.2 | 0 | 0.000 | 0.017 (=0.5 cpu) |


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
- A100 pod, lead-gate runs (this table, section 4.2): p99 2.44-4.87 ms; median 0.032-0.041 ms; p90 0.06-0.64 ms; 2-7 % of requests in the long runs have lag above 1 ms (in-flight buckets below); maxima 4.1-35.6 ms, except 92 ms once (LONG-RHO092).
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
