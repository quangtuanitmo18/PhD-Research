# Mac pilot: drift diagnosis and server-measurement feasibility

Date: 2026-09-23. This is a post-evaluation diagnostic report, not a model-selection result, implemented instrumentation, or approval to rerun experiments. No production code, installed engine, raw bundle or frozen protocol was changed.

## 1. Display precision

Long coefficients in the earlier fit are the numerical solver output, not evidence of measurement accuracy. Retain full precision in machine-readable results for reproduction; a display formula can use rounded coefficients:

    T_hat_client [seconds] ~= -0.045 + 0.00210 Lin
                              + 0.0206 Nactual + 0.00000830 Mcap

Across the 720 measured requests, the rounded formula differs from the full-precision predictor by at most 0.02331 seconds. This is much smaller than its 0.669-second MAE on seed47. This is display rounding only; no coefficient has been re-estimated and no term removed to improve held-out results. In a paper, present a symbolic equation first and a coefficient table with units/uncertainty, once scientifically justified.

## 2. What was checked

- Existing measurement rows only; no new inference. Thirty raw-file checksum entries remain valid.
- Recorded model revision, engine version, OS version, hardware object and serving configuration are identical across the three run manifests. This does not prove identical competing load, power, thermals or package bytes at historical execution time.
- Compare cells with equal input length, cap32 and actual output32; this removes output-token-count differences for these descriptive comparisons, not prompt-content or environmental differences.
- Decompose client total into client time to first nonempty content and the remaining client interval. Fit each component on seed29 using exactly the same linear design as the original total predictor; their fitted values sum to the original total predictor. This is diagnostic algebra, NOT new online component models and NOT engine prefill/decode measurement.
- Inspect the installed MLX-LM0.31.3 source and current harness without modifying either.

## 3. Cross-run differences persist at equal token counts

All groups below have20observations per run and actual output32. Percentages compare seed47 mean with seed29 mean.

| Input tokens | Client total increase | Time-to-first-content increase | Remaining client interval increase |
| ---: | ---: | ---: | ---: |
| 64 | 7.0% | 5.4% | 7.6% |
| 256 | 9.8% | 13.1% | 6.6% |
| 1024 | 15.0% | 17.6% | 7.1% |
| 4096 | 14.7% | 15.2% | 9.0% |

The seed47 mean underprediction of0.65484seconds decomposes into0.43841seconds before first received content and0.21642seconds afterwards. Approximately67% of this signed mean discrepancy is in the first component. This is not a variance decomposition, causal attribution, or proof of a prefill/queue bottleneck.

## 4. Important confounder: task family and run half coincide

In ALL three runs, positions0–119 are SUMMARIZE_NOTES and120–239 are LIST_PROPERTIES. Grid cells are shuffled within rounds, but task families are not interleaved across the whole run.

Therefore the larger residuals in the second half of seed47 are jointly associated with later time AND the second task family. The pilot cannot identify those effects separately. The earlier report's residual-versus-order correlation remains numerically correct, but must not be interpreted as independent evidence of thermal drift.

This is an engineering pilot design limitation, not a checksum failure or proof of a runtime bug. Source construction and saved plans agree. For a future approved scientific design, interleave task families/prompt groups over time and consider a separate fixed sentinel prompt at predeclared intervals. Do not silently rewrite the completed plans or insert sentinel work into existing evidence.

Root cause of the cross-run slowdown remains unresolved. Equal token counts and recorded configuration weaken a token-count-only explanation; unmeasured runtime state, content and streaming behavior remain possible. Seed11's closer agreement with seed29 does not establish controlled power or justify replacing seed47 evaluation. Warm-up passing at one reference condition does not establish stationarity over the later grid.

## 5. Installed-source measurement audit

Paths below are relative to the Paper1 project. SHA-256 values for inspected source files are retained in diagnostics.json.

| Boundary | Existing source location | Measurement implication |
| --- | --- | --- |
| Client first event | src/paper1/backends/openai_stream.py:57 | Timestamp is set on first nonempty delta.content; not on the first raw engine token |
| Server response ID | .venv-mlx/lib/python3.12/site-packages/mlx_lm/server.py:1590 | Server creates its own chatcmpl UUID; the harness currently records its local request ID, so an explicit join contract is needed |
| Frontend submission queue | server.py:1033, ResponseGenerator.generate | A host-side queue-put boundary; do not confuse it with engine-ready scheduling |
| Tokenized engine queue | generate.py:1649, BatchGenerator.insert_segments | Queues unprocessed sequences; insertion is NOT first service/admission |
| First prompt-batch admission | generate.py:1735, BatchGenerator._make_batch, used by _next | Candidate hook for first scheduling in the batchable path; needs UID/request attribution and a frozen definition |
| Token response / terminal response | generate.py:1405 and server.py generation-response loop | Candidate server-visible token/finish events, before HTTP delivery; not isolated GPU-kernel time |
| Control-token buffering | server.py:236, _process_control_tokens | Client-visible content can lag raw token events |
| Final usage payload | server.py:1554, completion_usage_response | Emits token usage, not the required queue/admission/service timestamps |

The installed BatchGenerator has separate waiting, prompt-processing and generation containers. Counting all submitted batch_results as running concurrency would be wrong. Use a declared post-admission snapshot of active prompt/generation membership and remaining engine waiting membership, deduplicated by UID. The mapping must be tested, including simultaneous admissions and cancellations.

The single-request fallback is a separate serving path. Any experimental logger must record which path was used and reject unsupported paths rather than silently applying batched semantics. Do not add a model-generation seed to force a different path: in this version batchability depends on args.seed being None.

## 6. Proposed next measurement design — NOT implemented

Smallest credible scope: an isolated, version-pinned MLX engineering instrumentation branch/adapter with an explicit capability gate, without modifying the existing installed engine or relabeling historical data.

1. Preserve raw/pilot evidence and freeze source digests. Define a request-ID mapping from harness ID to server response ID and batch UID; joins must work under concurrency, not just row ordering.
2. Log server monotonic timestamps for frontend submission, engine-ready enqueue, first admission, first raw token, terminal generation response and HTTP completion. Store event names/clock/unit definitions, path identifier and failures/cancellation separately.
3. Define W as engine-ready enqueue to first admission; S as first admission to terminal generation response. Frontend/tokenization and HTTP delivery remain separate. Check T_engine=W+S on one server clock. Do not mix frontend arrival with engine-only queue timing or subtract clocks across machines.
4. Log qualified admission C/Q at the same post-decision boundary. Missing events/state remain unavailable and must fail the relevant qualification gate.
5. Observe existing engine event boundaries first; do not add per-token GPU synchronization without assessing its effect on execution. CPU event timing measures operational residence, not GPU kernel time.
6. Start with fake/event-replay tests (ID joins, order, cancellation, absent events and decomposition), then a separately approved tiny live smoke with known queued/overlapping requests. Compare instrumentation on/off before interpreting timing results. Logging should not synchronously write every token to disk.
7. Keep the existing MLX CLIENT_ONLY policy and raw schema intact until a versioned research/software amendment explicitly approves any new telemetry capability. Never label MLX as QUALIFIED_MAIN under the current protocol, whose main platform is vLLM/NVIDIA.

This requires an implementation design and approval because it changes the measurement interface; it is not merely turning on an existing response flag. A proxy-only timer is cheaper but cannot identify internal W/S and would not resolve this gap. Instrumenting MLX is optional engineering work, not a substitute for the already planned main-platform qualification. NVIDIA access timing should inform whether that extra effort is worthwhile.

## 7. Current conclusion and verification

The coefficient display can be shortened without materially changing current predictions. The cross-run discrepancy is real in the retained observations, but its cause is not identified. The pilot cannot separate later-time effects from task-family effects. Existing client measurements cannot retrospectively reconstruct server queue/service times.

diagnose.py is a scratch diagnostic snapshot; diagnostics.json contains exact computations and source hashes. verify.py independently recomputes equal-token comparisons, the component-bias sum, group ordering and source integrity using the standard library. No final-test metric was used to update the original predictor. Future redesign must reserve new evaluation data.
