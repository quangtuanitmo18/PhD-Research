# Research Design: Stochastic Service-Time and Queueing Modeling for LLM Inference

**Status:** Approved research design; protocol and implementation are not yet frozen  
**Date:** 2026-09-16  
**Project:** PhD Paper 1  
**Working language:** technical documentation in English; manuscript in Russian with English title, abstract, and keywords

## 1. Purpose

The paper will develop and validate a stochastic model of request-level service time for LLM inference under token-dependent workloads and varying system load. It will then propagate the calibrated service-time distribution through queueing models to predict waiting time, end-to-end server latency, tail latency, throughput, and deadline-completion probability.

The paper is deliberately bounded. It studies one LLM service and its queue in normal operation. Resource degradation and recovery belong to Paper 2; multi-stage workflow composition belongs to Paper 3.

The intended contribution is not a new inference scheduler. It is a calibrated, falsifiable modeling method that connects measured LLM serving behavior to queueing-level predictions and explicitly reports where request-level approximations cease to be adequate under continuous batching.

## 2. Scope

### 2.1 Included

- Request-level stochastic service-time modeling.
- Dependence on input length, actual or predicted output length, admitted concurrency, queue state, and workload regime.
- An oracle model using actual output length for mechanism identification.
- An online model using only information available at request arrival.
- Controlled-concurrency measurements.
- Open-loop Poisson arrivals for classical queueing analysis.
- Bursty or trace-driven arrivals for held-out validation.
- Analytical, request-level simulation, and continuous-batching-aware baselines.
- Internal held-out validation and limited external validation on another model or serving configuration.
- Explicit model-adequacy tests and a predeclared escalation rule.

### 2.2 Excluded

- Designing or optimizing a new scheduler.
- Training or fine-tuning an LLM.
- Output factuality, semantic correctness, hallucination, or model-quality reliability.
- Resource degradation, fail-slow behavior, failures, repair, and recovery.
- Multi-stage, fork-join, agentic, or retry-based workflows.
- Claims of universal transfer across arbitrary hardware, engines, models, or scheduling policies.

## 3. Research questions

**RQ1.** How do token lengths and the observable system state at admission affect the conditional distribution and tail of LLM request service time?

**RQ2.** To what extent can a calibrated conditional service-time model predict queueing outcomes, including waiting time, server latency, tail latency, throughput, and deadline-completion probability?

**RQ3.** How much predictive accuracy is lost when the oracle model based on actual output length is converted into an online model using only arrival-time information?

**RQ4.** Under which loads and batching regimes is a request-level model adequate, and when is an iteration-level continuous-batching model justified?

The research questions are answered empirically. A failure to meet the accuracy criteria is a model-boundary result, not a reason to conceal the regime.

## 4. Scientific claims permitted by the design

If supported by the final evidence, the paper may claim that:

1. a conditional service-time distribution can be calibrated for a fixed hardware, model, engine, and scheduling configuration;
2. the calibrated distribution improves queueing prediction over simpler token-linear or unconditional baselines in specified operating regimes;
3. the oracle-to-online accuracy gap can be quantified without leaking actual output length into deployment-time prediction;
4. systematic failure regions identify when continuous-batching dynamics require a more detailed model.

The paper must not claim that no prior work exists, that the method is the first worldwide, or that calibration parameters transfer unchanged between platforms. Novelty language must remain bounded by the documented literature search and closest-prior-art comparison.

## 5. System and platform strategy

### 5.1 Development platform

- Apple Silicon Mac with 32 GB unified memory.
- MLX-LM for harness development, instrumentation checks, pilot experiments, and pipeline debugging.
- Mac measurements are not assumed to substitute for the main server-GPU results.

### 5.2 Main experimental platform

- vLLM on one NVIDIA GPU.
- One primary 7–8B parameter model.
- One smaller model or a meaningfully different serving configuration for external validation.
- Exact GPU, driver, CUDA, model revision, engine version, quantization, tensor parallelism, KV-cache settings, scheduler policy, and generation parameters must be recorded per run.

The engine and model choices become immutable for the main experiment only when the protocol is frozen. A later version change creates a new configuration rather than silently replacing an earlier one.

## 6. Measurement model

### 6.1 Request timestamps

For each request, capture where available:

- `t_send`: client sends the request;
- `t_arrival`: server accepts the request;
- `t_first_scheduled`: request first receives serving capacity;
- `t_first_token`: first output token becomes available;
- `t_finish`: server completes generation;
- `t_received`: client receives the completed response.

### 6.2 Primary quantities

The queueing boundary is the server, not the client network:

\[
W = t_{\mathrm{first\_scheduled}}-t_{\mathrm{arrival}},
\]

\[
S = t_{\mathrm{finish}}-t_{\mathrm{first\_scheduled}},
\]

\[
T_{\mathrm{server}} = t_{\mathrm{finish}}-t_{\mathrm{arrival}} = W+S.
\]

Here, \(S\) is an operational in-service residence time. Under continuous batching it may include changes in the co-running batch and any scheduler-mediated interruption after first admission. This definition must not be confused with isolated GPU kernel time.

Client-observed latency is retained separately:

\[
T_{\mathrm{client}}=t_{\mathrm{received}}-t_{\mathrm{send}}.
\]

Secondary metrics include:

\[
\mathrm{TTFT}=t_{\mathrm{first\_token}}-t_{\mathrm{arrival}},
\]

and, for requests with more than one output token,

\[
\mathrm{TPOT}=\frac{t_{\mathrm{finish}}-t_{\mathrm{first\_token}}}
{L_{\mathrm{out}}^{\mathrm{actual}}-1}.
\]

If the engine cannot expose `t_first_scheduled` reliably, the limitation must be resolved through instrumentation or the paper must use a clearly relabeled decomposition. It must not infer an unobservable waiting time and present it as directly measured.

### 6.3 Deadline metric

For deadline \(D\), timely completion is

\[
R_D=\Pr(T_{\mathrm{server}}\leq D).
\]

Deadlines must be specified before test-set evaluation, either as application-relevant fixed values or as a grid derived from calibration data. Test-set quantiles must not be used to choose favorable deadlines.

## 7. Oracle and online service models

### 7.1 Oracle model

The diagnostic oracle uses actual output length:

\[
F_S^{\mathrm{oracle}}
\!\left(s\mid
L_{\mathrm{in}},L_{\mathrm{out}}^{\mathrm{actual}},
C_{\mathrm{adm}},Q_{\mathrm{adm}},r;\theta_h
\right).
\]

Variables are:

- \(L_{\mathrm{in}}\): input-token count;
- \(L_{\mathrm{out}}^{\mathrm{actual}}\): generated output-token count;
- \(C_{\mathrm{adm}}\): active concurrency observed at admission;
- \(Q_{\mathrm{adm}}\): queue length observed at admission;
- \(r\): workload or arrival regime;
- \(\theta_h\): parameters calibrated for a fixed hardware/model/engine/policy configuration \(h\).

The oracle estimates the explanatory ceiling of token-aware modeling. It is not a deployment-time predictor because actual output length is unknown at arrival.

### 7.2 Online model

Let \(\mathcal I_{\mathrm{arrival}}\) contain only information available when the request arrives, including prompt length, maximum generation length, workload class, and observable system state. The online distribution is

\[
F_S^{\mathrm{online}}(s\mid\mathcal I_{\mathrm{arrival}})
=
\sum_{\ell}
F_S^{\mathrm{oracle}}(s\mid L_{\mathrm{in}},\ell,C_{\mathrm{adm}},Q_{\mathrm{adm}},r;\theta_h)
\widehat{P}(L_{\mathrm{out}}^{\mathrm{actual}}=\ell\mid\mathcal I_{\mathrm{arrival}}).
\]

For continuous output lengths, the corresponding integral is used. The output-length predictor is intentionally simple and is treated as an input component, not the paper's main contribution. It must be trained only on calibration data.

### 7.3 Model ladder

The design uses the simplest model that passes the validation gates:

- **Model A — request level:** conditional parametric distribution of \(S\).
- **Model B — iteration level:** dynamic or bulk-service representation driven by batch composition and per-iteration work.
- **Model C — phase/state dependent:** explicit prefill/decode or richer resource-state model.

Model B is activated only if Model A fails systematically. Model C is activated only if Model B remains inadequate and the residual evidence is clearly associated with prefill/decode mixture, KV-cache pressure, or another observable serving state. Otherwise Model C is deferred to Paper 2.

## 8. Candidate statistical models

### 8.1 Baseline B0

A simple token-linear regression provides the minimum benchmark, for example

\[
E[S\mid x]=\beta_0+\beta_1L_{\mathrm{in}}+\beta_2L_{\mathrm{out}}+\beta_3C_{\mathrm{adm}},
\]

with only predeclared interactions. An unconditional empirical distribution is also retained as a weak baseline.

### 8.2 Primary request-level family A1

Candidate positive-support distributions are LogNormal, Gamma, and Weibull. Their location/scale or shape/rate parameters depend on the covariates. Selection is based on validation log score, CRPS, calibration, tail error, and residual structure rather than in-sample fit alone.

### 8.3 Robustness family A2

If clear curvature remains, a generalized additive distributional model or quantile-regression model may be evaluated as a robustness model. Neural networks and normalizing flows are outside the initial scope and require separate justification.

## 9. Workload design

### 9.1 Mac pilot grid

- \(L_{\mathrm{in}}\in\{64,256,1024,4096\}\).
- \(L_{\mathrm{out}}^{\max}\in\{32,128,512\}\).

The pilot validates workload generation, timestamps, logs, schemas, and analysis scripts. It is not used to make final NVIDIA performance claims.

### 9.2 Main NVIDIA candidate grid

- \(L_{\mathrm{in}}\in\{32,64,128,256,512,1024,2048,4096\}\).
- Optional \(L_{\mathrm{in}}=8192\) as a stress point if memory and model context permit.
- \(L_{\mathrm{out}}^{\max}\in\{16,32,64,128,256,512,1024\}\).
- Controlled concurrency \(C\in\{1,2,4,8,16\}\), subject to safe platform capacity.

The experiment does not execute the full Cartesian product uniformly. It uses an adaptive or space-filling design, adds density where curvature or tail transitions appear, and reserves complete cells for held-out interpolation and extrapolation tests.

### 9.3 Generation modes

- Fixed output length is used for mechanism identification and controlled scaling tests.
- Natural EOS termination is used for realistic validation.
- `max_tokens` and actual output length are stored separately.

### 9.4 Arrival processes

The open-loop Poisson regime targets

\[
\rho\in\{0.20,0.40,0.60,0.75,0.85,0.92\},
\]

where the nominal \(\rho\) is calibrated from an initial service-capacity estimate and subsequently reported with measured utilization. Short stress runs near \(\rho\approx1.0\)–\(1.1\) are allowed for overload characterization but not stationary M/G/1 inference.

A bursty or trace-driven arrival process is reserved for held-out validation. The load generator must be open loop so client blocking does not suppress offered load and create coordinated omission.

## 10. Experiment phases

- **E0 — Instrumentation qualification:** validate clocks, timestamps, token counts, request IDs, failure recording, and engine telemetry.
- **E1 — Single-request characterization:** isolate token-length scaling and candidate distribution families.
- **E2 — Controlled concurrency:** quantify contention and continuous-batching effects without an external arrival queue.
- **E3 — Open-loop Poisson queue:** estimate queueing metrics across target load levels.
- **E4 — Bursty/trace validation:** test robustness outside Poisson assumptions.
- **E5 — External validation:** evaluate the frozen model on a second model or serving configuration without refitting, then optionally report calibrated transfer separately.
- **E6 — Targeted iteration experiment:** collect additional iteration-level telemetry only if the Model A escalation gate triggers.

## 11. Queueing models and baselines

### 11.1 Q0 — M/G/1 analytical baseline

The M/G/1 model is a classical reference under single-server, FCFS, stationary Poisson arrivals, IID service times, and stability

\[
\rho=\lambda E[S]<1.
\]

The Pollaczek–Khinchine mean-waiting-time result is

\[
E[W]=\frac{\lambda E[S^2]}{2(1-\rho)}.
\]

Distributional transforms or numerical inversion are used only when their assumptions and numerical stability are verified. M/G/1 is not treated as a faithful representation of continuous batching.

### 11.2 Q1 — Request-level FCFS discrete-event simulation

Q1 samples from the calibrated conditional service-time model and simulates an FCFS queue. It tests whether distributional service modeling improves full and tail latency prediction while retaining a request-level abstraction.

### 11.3 Q2 — Continuous-batching reference

Measured engine behavior or trace replay is the empirical continuous-batching reference. If Model A fails its adequacy gate, Q2 is extended to an iteration-level discrete-event model using the E6 telemetry. The higher-complexity simulator is not built merely because it is possible.

## 12. Data products

### 12.1 `runs.parquet`

One record per run, containing:

- run ID, timestamps, status, and seed;
- hardware, OS, driver, CUDA, and power/thermal settings;
- model name and immutable revision;
- engine version and complete serving configuration;
- workload generator version and configuration;
- warm-up policy and measurement window;
- arrival process, target load, generation mode, and deadline set;
- paths or identifiers for logs and checksums.

### 12.2 `requests.parquet`

One record per request, containing:

- run and request IDs;
- all available timestamps from Section 6;
- input, maximum output, and actual output token counts;
- admitted concurrency, admitted queue length, and workload regime;
- \(W\), \(S\), \(T_{\mathrm{server}}\), \(T_{\mathrm{client}}\), TTFT, and TPOT;
- response status, timeout, rejection, cancellation, and censoring indicators;
- deadline values and completion indicators;
- the non-null finite `deadline_ms` copied from the request specification;
- `client_deadline_met` (nullable): for a completed request, `client_total_ms <= deadline_ms`; for a non-completed attempt with an observed client total it is `false`, and it is `null` when the client completion measurement is unavailable;
- `server_deadline_met` (nullable): the same inclusive comparison using `server_total_ms`, but only when server timing is `QUALIFIED_SERVER`; client-only rows remain `null` on the server indicator;
- model-prediction version when predictions are materialized.

### 12.3 `iterations.parquet`

Collected in full when supported and required for E6:

- run ID and iteration index;
- iteration start, end, and duration;
- running, waiting, admitted, preempted, and completed request IDs/counts;
- prefill tokens, decode tokens, and batch size;
- KV-cache utilization and available resource telemetry;
- scheduler event or phase label.

The protocol must define units, nullable fields, clocks, categorical vocabularies, and schema versions before the first main run.

## 13. Data quality and sampling

- Warm-up lasts for at least 200 completed requests and continues until the predeclared stability check passes.
- Each main condition uses three independent seeds or run replicates.
- A typical condition targets approximately 2,000 completed requests.
- Conditions central to p99 claims target approximately 10,000 completed requests or continue until the predeclared interval-precision criterion is met.
- Queues are drained after the measurement window; timeouts, rejections, and censored requests remain in the data.
- Raw files are append-only and checksummed.
- Token counts must reconcile with engine output.
- Timestamp ordering and \(T_{\mathrm{server}}=W+S\) must pass automated tolerance checks.
- Request-to-iteration membership must be consistent when iteration logs are used.
- Thermal throttling, competing processes, and resource saturation are monitored and reported rather than silently filtered.

## 14. Training, validation, and test separation

Individual requests from the same run are not randomly split across training and test data. Splits occur by run, seed, workload cell, or time block to reduce leakage from shared serving conditions.

The frozen evaluation structure is:

1. calibration/training set;
2. model-selection validation set;
3. internal held-out workload cells;
4. bursty/trace test set;
5. external model or configuration test set.

No model family, interaction, deadline grid, or escalation decision is chosen after inspecting final test outcomes. External results distinguish zero-shot transfer from post-hoc recalibration.

## 15. Evaluation metrics

### 15.1 Service-distribution quality

- Negative log likelihood or log score.
- Continuous ranked probability score.
- Probability integral transform diagnostics.
- Prediction-interval coverage.
- Quantile error, especially p95 and p99.
- Wasserstein distance and descriptive KS statistics.
- Residual plots against lengths, load, concurrency, queue state, batch composition, and time.

### 15.2 Queueing quality

- Mean waiting time and mean server latency.
- p50, p95, and p99 of waiting and server latency.
- \(\Pr(T_{\mathrm{server}}\leq D)\) over the frozen deadline grid.
- Throughput and goodput.
- Rejection, timeout, and censoring rates.
- Queue-length distribution.
- Fairness or starvation diagnostics when workload classes differ materially.

Uncertainty intervals use run-level or time-block bootstrap resampling. Model comparisons are paired on shared held-out runs where possible.

## 16. Model-adequacy and escalation gates

Model A is considered adequate in the declared operating region only if held-out errors meet all relevant targets:

- mean latency relative error at most 10%;
- p95 latency relative error at most 15%;
- p99 latency relative error at most 20%;
- deadline-completion probability absolute error at most 0.05;
- acceptable calibration and no strong systematic residual pattern.

Model B is activated when failures are repeated across seeds or adjacent regimes and correlate with load, batch composition, or prefill/decode interaction. Random isolated misses do not trigger a redesign.

Model B is retained only if it improves out-of-sample CRPS or log score, or reduces tail error by roughly 10% across relevant regimes, with a complexity and runtime cost justified by the gain.

Model C is activated only when Model B still fails and diagnostics identify a phase- or resource-state mechanism that Model B cannot represent. Every escalation decision is recorded in `docs/decisions/` before the new model sees the final test set.

## 17. Work packages and schedule

- **WP0, weeks 1–2:** freeze protocol, variables, hypotheses, exclusions, schemas, workload design, and test splits.
- **WP1, weeks 3–5:** implement and validate the load generator, timestamps, telemetry, storage, and quality checks.
- **WP2, weeks 6–7:** run the Mac pilot and correct measurement defects.
- **WP3, weeks 8–11:** run NVIDIA calibration and controlled-concurrency experiments.
- **WP4, weeks 12–15:** fit, select, and freeze oracle and online service models.
- **WP5, weeks 16–19:** implement Q0/Q1, compare against Q2 measurements, and evaluate queueing predictions.
- **WP6, weeks 20–25:** execute the iteration-level extension only if the gate triggers.
- **WP7, weeks 20–22 or 26–28:** run external validation, depending on whether WP6 is required.
- **WP8, weeks 8–24 or 30:** maintain automated analysis, figures, tables, artifact documentation, and manuscript sections.

The main path is approximately 24 weeks. A justified iteration-level extension adds approximately 6–8 weeks.

Supervisor checkpoints occur after protocol freeze, instrumentation qualification, Mac pilot, NVIDIA calibration, service-model freeze, queueing validation, external validation, and final artifact assembly.

## 18. Manuscript architecture

1. Introduction.
2. Related Work and Bounded Novelty Positioning.
3. System and Measurement Boundary.
4. Conditional Stochastic Service-Time Model.
5. Queueing Propagation.
6. Experimental Methodology.
7. Results.
8. Oracle–Online Gap.
9. Model Adequacy and Escalation Analysis.
10. Limitations and Threats to Validity.
11. Conclusion.

The main manuscript is written in Russian. The title, abstract, and keywords are also provided in English. Mathematical notation, code, schema names, and citation metadata retain standard international forms. The paper uses one consistent Russian terminology set after terms are defined at first occurrence.

The existing survey remains frozen as a prior-art and vocabulary resource. It is not expanded in place of producing Paper 1 results, consistent with the supervisor's instruction to begin with the research article and write a review article after results exist.

## 19. Reproducibility and artifact policy

- Raw data are immutable and addressed by manifest and checksum.
- Interim data record transformations and provenance.
- Processed datasets are frozen per manuscript result version.
- Large data, model weights, and licensed traces remain outside Git.
- Source code, configurations, schemas, manifests, tests, environment locks, and figure/table generators are versioned.
- Exploratory notebooks cannot be the sole source of a reported number.
- Every manuscript table and figure is generated from a named processed-data version.
- Random seeds, exclusions, failed runs, and rerun reasons are recorded.
- No credentials, institutional access tokens, private URLs, or licensed raw traces are published.

## 20. Risks and mitigations

- **NVIDIA access is delayed:** complete E0–E2 and the analysis pipeline on Mac; do not generalize Mac results as server-GPU evidence.
- **`t_first_scheduled` is unavailable:** add engine instrumentation or revise the measurement boundary and terminology before main data collection.
- **Experiment matrix becomes too large:** use space-filling selection, adaptive refinement, and protected held-out cells.
- **p99 estimates are unstable:** increase sample size and report interval width; do not report false precision.
- **Queue is unstable near saturation:** separate finite-window overload behavior from stationary inference.
- **Maximum output length is confused with actual length:** store both fields and preserve the oracle/online distinction.
- **Software or model versions drift:** use immutable revisions and treat changes as new configurations.
- **Mac thermal behavior or background load contaminates pilots:** monitor and report thermals and competing processes; rerun invalid pilot cells.
- **Request service times are dependent:** diagnose temporal and batch-level dependence and use blocked uncertainty estimates.
- **Output-length prediction dominates error:** report its contribution separately and keep it out of the central novelty claim.
- **External transfer fails:** publish the transfer boundary and the improvement after explicit recalibration.
- **Trace licensing prevents release:** publish the generator or derived non-sensitive workload description and clearly state restrictions.

## 21. Definition of done

Paper 1 is scientifically complete when:

1. the protocol, schemas, test splits, deadlines, and escalation criteria were frozen before final testing;
2. raw data are immutable, checksummed, and linked to exact environment manifests;
3. all main conditions have independent replicates and adequate tail samples;
4. oracle and online models are evaluated on held-out data without output-length leakage;
5. Q0, Q1, and the measured Q2 reference are compared under their stated assumptions;
6. both Poisson and bursty/trace regimes are evaluated;
7. an external model or configuration is tested;
8. uncertainty intervals and residual diagnostics accompany central claims;
9. the Model A/B/C escalation rule is followed and documented;
10. reported figures and tables are reproduced automatically from frozen processed data;
11. limitations and negative results are reported explicitly;
12. the manuscript compiles cleanly and the reproduction instructions work from a clean environment.

## 22. Approved design decisions

- Paper 1 includes service-time modeling and queueing prediction.
- The measurement target is a distribution, not only a mean.
- Oracle and online models are separate and both are required.
- M/G/1 is an analytical baseline, not the final continuous-batching model.
- FCFS discrete-event simulation is the second baseline.
- Measured/replayed continuous batching is the primary empirical reference.
- Iteration-level modeling is conditional on a documented failure of the request-level model.
- The Mac is used for development and pilots; an NVIDIA GPU is used for the main experiments.
- The project lives at `research/paper1-stochastic-service-queueing/` and contains its own specifications, protocols, plans, and decisions.
- Venue selection and journal-template conversion occur only after frozen results, external validation, and supervisor feedback.

## 23. Next document

After this written design is reviewed, the next artifact is a detailed implementation and experiment plan under `docs/plans/`. That plan will decompose WP0 and WP1 into small, testable tasks with exact files, validation commands, and checkpoints. It must not silently change the scientific scope defined here.
