# Protocol v1 — WP0/WP1 freeze record

**Status:** software protocol recorded; experimental collection is not started.
**TOML digest:** `sha256:34fcbdb333fd5b1bb4eeeb62e702931a1bb250c9bb68d5e5373408a2e6dff1c0` for [`configs/protocol-v1.toml`](../../configs/protocol-v1.toml). This is the digest of the TOML file only; this record is intentionally not part of its own digest.

## Scope and research questions

This protocol studies conditional request-level service-time distributions for one fixed LLM serving configuration and their propagation to queueing predictions. It includes controlled-concurrency measurement, open-loop Poisson arrivals, held-out bursty or trace-driven validation, an oracle using actual output length, and an online model restricted to arrival-time information.

It excludes scheduler design, model training or fine-tuning, output quality or factuality, resource degradation/recovery, multi-stage or retrying workflows, and universal transfer claims across platforms or serving policies.

- **RQ1:** How do token lengths and observable admission state affect the conditional distribution and tail of request service time?
- **RQ2:** How accurately does a calibrated service-time model predict waiting time, server latency, tails, throughput, and deadline completion?
- **RQ3:** What predictive loss follows when the actual-output-length oracle is converted to an arrival-time online model?
- **RQ4:** Which load and batching regimes retain request-level adequacy, and when is iteration-level continuous-batching modeling justified?

The oracle contains actual output length only for mechanism identification. The online model may use only information available on arrival (including prompt length, maximum generation length, workload class, and observed state); its output-length component is trained only on calibration data. No actual output length may leak into deployment-time prediction.

## Frozen workload and sampling constants

| Item | Value |
| --- | --- |
| Seeds / independent replicates | `11`, `29`, `47` |
| Warm-up | at least 200 completed requests, then the predeclared stability check |
| Ordinary cell target | 2,000 completed requests |
| p99-relevant cell target | 10,000 completed requests |
| Controlled concurrency | `1, 2, 4, 8, 16` (subject to safe capacity) |
| Mac pilot input tokens | `64, 256, 1024, 4096` |
| Mac pilot maximum output tokens | `32, 128, 512` |
| NVIDIA main input tokens | `32, 64, 128, 256, 512, 1024, 2048, 4096` |
| Optional NVIDIA stress input | `8192`, only if memory and context permit |
| NVIDIA main maximum output tokens | `16, 32, 64, 128, 256, 512, 1024` |
| Target open-loop loads | `rho = 0.20, 0.40, 0.60, 0.75, 0.85, 0.92` |
| Short overload characterization | `rho = 1.00, 1.10`; never stationary M/G/1 inference |

Fixed output length is used for mechanism-identification and scaling tests; natural EOS is used for realistic validation. `max_tokens` and actual output tokens are stored separately. The full Cartesian workload grid is not executed uniformly: space-filling/adaptive refinement is allowed while complete protected cells remain for held-out interpolation and extrapolation tests.

Open-loop Poisson arrivals are dispatched from a precomputed schedule; client blocking must not suppress offered load. Bursty or trace-driven arrivals are held out for validation rather than substituted for the Poisson regime.

## Evaluation separation and gates

Splits are by run, seed, workload cell, or time block, never random individual requests from the same run. The order is calibration/training, model-selection validation, internal held-out workload cells, bursty/trace test, and external model/configuration test. Deadline grids, model families, interactions, and escalation decisions are fixed before final tests.

Model A is adequate only when held-out mean latency relative error is at most 10%, p95 at most 15%, p99 at most 20%, deadline-completion probability absolute error at most 0.05, calibration is acceptable, and no strong systematic residual pattern remains. Repeated failures across seeds or adjacent regimes associated with load, batch composition, or prefill/decode interaction activate Model B. Model C requires persistent Model B failure plus identified phase/resource-state evidence. Every escalation is recorded before the final test set is inspected.

## E0 blocking gate

E0 validates request IDs, retained failed attempts, token counts, client timestamp order and client-total reconciliation for completed requests, server timing decomposition where available, schema metadata, Parquet row counts, manifest/checksum integrity, and immutable finalized bundle publication. Every attempted request is retained as a completed, rejected, timed-out, cancelled, connection-error, HTTP-error, or failed record. Iteration-state request-ID lists are individually unique and mutually disjoint by default; an overlap requires a future protocol amendment that states and tests its semantics.

Only vLLM can be `QUALIFIED_MAIN`. Its capability evidence must name a concrete non-placeholder vLLM version equal to the run engine version, exact parser identifier `vllm-per-request-metrics-v1`, true version compatibility, and exactly one qualification flag: `--enable-per-request-metrics`. Every completed vLLM request must have qualified queue, service, total, first-token-after-schedule, and decode timings whose source is exactly `vllm.per_request_metrics`; missing server metrics are not imputed. The run requires non-empty JSON environment/config objects, a model revision distinct from the model name and not a mutable alias, a concrete engine version, and for vLLM concrete driver/CUDA plus hardware and serving-configuration evidence.

E0 receives this run evidence through a separate strict, non-secret environment manifest before dispatch. It records model revision, hardware, OS, driver/CUDA where applicable, power/thermal settings, engine version, and serving settings. Duplicate object keys at every nested JSON level are rejected and accepted structured objects are canonically serialized. The only allowed backend-specific raw command captures are embedded in `run.parquet`, with SHA-256 values recomputed by E0 and retained in that checksummed record; whitespace cannot disguise external log/path references, while valid raw command output is retained unchanged for hashing. This manifest is not the vLLM server-qualification manifest and cannot include credentials.

`admitted_concurrency` and `admitted_queue_length` remain nullable until request-attributed engine telemetry exists. MLX is development/pilot-only and is never a main-ready result; even `PILOT_ONLY` requires at least one uncensored, token-bearing completed request with valid client completion timing. Readiness reports are written only outside finalized raw bundles; report roots resolving inside a bundle, including through symlinks, are rejected.

Each request persists the exact finite, non-negative `deadline_ms` from its `RequestSpec`. `client_deadline_met` is an inclusive `client_total_ms <= deadline_ms` comparison for completed rows; a non-completed row with an observed client total is `false`, and an unavailable client total produces `null`. `server_deadline_met` uses the same inclusive comparison against `server_total_ms` only for `QUALIFIED_SERVER` timing; completed client-only rows remain `null` for this field. These indicators are derived after client/server timing normalization and are checked for consistency by readiness.

Schema v1 was corrected to include these deadline provenance and indicator fields before experimental collection began. No migration of live data is defined or fabricated: the protocol status remains not started, so the corrected schema is the only v1 schema accepted for the first run.

Before E3, a paired vLLM metrics-on/metrics-off experiment quantifies telemetry overhead. A failed E0 or missing evidence blocks E1–E5 collection; it is not downgraded to a warning.

## Main-configuration signature required before freeze

The researcher and supervisor must review and explicitly approve the protocol digest plus a concrete main manifest: GPU/hardware identifier, OS, driver, CUDA, power/thermal settings, model name and immutable revision, vLLM version, quantization, tensor parallelism, KV-cache/scheduler settings, generation settings, workload-generator version/configuration, parser identifier/version compatibility evidence, exact metrics flag, E0 report, and metrics-overhead result. A changed model, engine, hardware, or serving configuration is a new configuration, not a silent replacement.
