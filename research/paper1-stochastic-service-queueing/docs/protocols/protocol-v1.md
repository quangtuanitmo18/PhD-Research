# Protocol v1 — WP0/WP1 freeze record

**Status:** software protocol recorded; experimental collection is not started.
**TOML digest:** `sha256:34fcbdb333fd5b1bb4eeeb62e702931a1bb250c9bb68d5e5373408a2e6dff1c0` for [`configs/protocol-v1.toml`](../../configs/protocol-v1.toml). This is the digest of the TOML file only; this record is intentionally not part of its own digest.

**Documentation amendment:** [P1-A01, 2026-09-20](../decisions/2026-09-20-p1-a01-information-queueing-amendment.md) updates the research information boundary and queueing interpretation below. It does not change the TOML bytes, schema v1, pilot configuration or historical evidence. The TOML digest is not a digest of this amended research design. Main-experiment approval must bind the exact design/amendment and concrete manifest as well as the TOML.

## Scope and research questions

This protocol studies conditional request-level service-time distributions for one fixed LLM serving configuration and their propagation to scenario-level queueing predictions. It includes controlled-concurrency measurement, open-loop Poisson arrivals, held-out bursty or trace-driven validation, an actual-output-length oracle and an admission-time online service model compared at a matched information boundary. Individualized arrival-time forecasting is a deferred extension, not a required new subsystem.

It excludes scheduler design, model training or fine-tuning, output quality or factuality, resource degradation/recovery, multi-stage or retrying workflows, and universal transfer claims across platforms or serving policies.

- **RQ1:** How do token lengths and the observable system state at admission affect the conditional distribution and tail of LLM request service time within a fixed serving configuration?
- **RQ2:** To what extent can a calibrated conditional service-time model predict scenario-level queueing outcomes, including waiting time, server latency, tail latency, throughput, and deadline-completion probability?
- **RQ3:** How does predictive accuracy change when actual output length is unavailable, comparing an oracle and an admission-time online service model with identical non-output information, held-out requests, and evaluation conditions?
- **RQ4:** Under which loads and batching regimes is a request-level model adequate, and when is an iteration-level continuous-batching model justified?

The oracle adds actual output length for diagnostic comparison only. Both admission models share request metadata and qualified admission state; the online model marginalizes output length using calibration-trained probabilities. Omitting admission state from the length distribution is an explicit conditional-independence approximation, not an automatic probability identity. Future batch history, measured service time and measured waiting time are not predictors. See research-design Sections 7.1–7.4 for the exact contracts.

The primary result is a workload-scenario latency distribution. Predictive simulation generates its own waiting times and admission states; measured test states may be used only for separately labeled service-model diagnostics or replay. Q0 is the M/G/1 analytical baseline and Q1-serial its single-server FCFS simulation counterpart using the same isolated service law. Q1-state is a distinct, gated concurrent approximation with a predeclared capacity/admission/event contract, not FCFS renamed to imply batching. Q2 remains held-out engine measurements; Model B and trace replay never become independent ground truth.

Before main fitting, qualify the engine-queue arrival boundary, first schedule, completion and per-request state attribution. Client timing and aggregate gauges cannot substitute for missing evidence. Initial waiting and post-first-admission residence time must reconcile without double-counting preemption. All-attempt deadline success is not inferred from a completed-only service CDF; failures and unresolved censoring are reported explicitly.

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
| Target open-loop loads | `rho_nom = 0.20, 0.40, 0.60, 0.75, 0.85, 0.92` |
| Short overload characterization | `rho_nom = 1.00, 1.10`; never stationary inference |

Fixed output length is used for mechanism-identification and scaling tests; natural EOS is used for realistic validation. `max_tokens` and actual output tokens are stored separately. The full Cartesian workload grid is not executed uniformly: space-filling/adaptive refinement is allowed while complete protected cells remain for held-out interpolation and extrapolation tests.

Open-loop Poisson arrivals are dispatched from a precomputed schedule; client blocking must not suppress offered load. Bursty or trace-driven arrivals are held out for validation rather than substituted for the Poisson regime.

The stored `target_rho` / `stress_rho` arrays denote nominal offered-load indices relative to a capacity estimate frozen from calibration, not GPU utilization or the serial M/G/1 load. Freeze the scenario-specific rate mapping and its uncertainty before final runs. The controlled-concurrency array is a client experimental target, not observed per-request admission concurrency. Keep existing sample targets; freeze finite attempt/time ceilings and censoring/precision rules before main collection. E5 external validation remains required.

## Evaluation separation and gates

Splits are by run, seed, workload cell, or time block, never random individual requests from the same run. Group reused prompt families/variants as required by the declared generalization target. The order is calibration/training, model-selection validation, internal held-out workload cells, bursty/trace test, and external model/configuration test. Deadline grids, model families, interactions, feature subsets, admission parameters and escalation decisions are fixed before final tests.

The request-level prediction pipeline is adequate only when held-out mean latency relative error is at most 10%, p95 at most 15%, p99 at most 20%, deadline-completion probability absolute error at most 0.05, calibration is acceptable, and no strong systematic residual pattern remains. Precision is reported; insufficient evidence is inconclusive, not a pass. Repeated model-selection failures across seeds or adjacent regimes can activate Model B after measurement, output prediction, state-support and admission-rule checks; failure of the serial baselines alone is insufficient. Model C requires persistent Model B failure plus identified phase/resource-state evidence. Follow research-design Section 16 for the preselected improvement criterion. Every escalation is recorded before final testing; redesign after final-test failure requires a fresh reserved test set.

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

The signature must also bind the exact amended research-design revision, P1-A01, measurement/state conventions, protected data splits and main stopping rules. Before WP5, bind any activated Q1-state contract and calibration provenance. No changes in this documentation retroactively qualify existing pilot data or implement these future gates in the current runtime.
