# WP2-A Mac pilot — three-seed completion summary

Documentation closed: 2026-09-23.
Scope: engineering validation of the frozen Mac/MLX data-collection pipeline.

## Aggregate outcome

| Seed | Warm-up | Measurement | Total retained | Validator status | Recorded duration | Power evidence |
| ---: | ---: | ---: | ---: | --- | ---: | --- |
| 11 | 200 | 240 | 440 | PILOT_PIPELINE_VERIFIED | 1467.904 s | Pre AC, post battery; transition time unknown |
| 29 | 200 | 240 | 440 | PILOT_PIPELINE_VERIFIED | 1459.682 s | Pre/post AC plus 49 sampled AC observations |
| 47 | 240 | 240 | 480 | PILOT_PIPELINE_VERIFIED | 1681.272 s | Pre/post AC plus 57 sampled AC observations |
| **Total** | **640** | **720** | **1360** | **All three accepted as engineering evidence** | — | Not a controlled-power replicate set |

All 720 planned measurement requests completed: 325 with finish reason `stop` and 395 with `length`. Every seed covered the 12 approved input/output-cap cells with 20 measurement attempts per cell. The 12-request smoke run and historical E0 evidence are separate and are not included in the 1360-row total.

Seed47 required 240 warm-up completions because the frozen two-block stability criterion failed at 200 and 220, then passed at 240. Seeds11 and29 passed at the minimum 200. This difference is protocol-conformant and does not make the seed47 run a retry.

## What this closes

The completed pilot verifies that the project can:

- construct and bind the frozen exact-token prompt inventories and execution plans;
- run the bounded sequential MLX workload once per authorized seed;
- retain warm-up and measurement observations without replacing failures;
- preserve null server queue/service fields under client-only instrumentation;
- produce immutable checksummed bundles and independently regenerate validation reports;
- enforce warm-up, timeout, cleanup and accounting gates.

Each seed received an artifact-focused independent review with no blocking defect for the engineering claim.

## What this does not establish

The three seeds are not scientific replicates for model fitting. In particular:

- seed11 has an unresolved AC-to-battery transition window;
- seed29 and seed47 have sampled AC observations, not continuous power proof;
- GPU temperature is unavailable and absence of throttling is not established;
- natural-EOS output caps are not fixed output lengths;
- workload seeds vary prompts and order, not model-generation randomness;
- client elapsed time is not identified as server service time or queue waiting time.

Therefore this pilot does not establish a service-time distribution, p95/p99, deadline reliability, queue-model adequacy, causal hardware comparisons or NVIDIA/vLLM readiness.

## Next gated scope

WP2-A engineering work is closed. The next research step must be authorized and designed separately: qualify fixed-length generation if retained in the scientific design, obtain main-platform/server telemetry, then execute the main sampling plan before fitting the oracle/online service models or validating queue predictions. No additional inference run follows automatically from this summary.

## Run reports

- [Seed11](2026-09-21-wp2a-full-seed11.md)
- [Seed29](2026-09-21-wp2a-full-seed29.md)
- [Seed47](2026-09-22-wp2a-full-seed47.md)
