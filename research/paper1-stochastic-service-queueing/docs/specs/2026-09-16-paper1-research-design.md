# Research Design: Stochastic Service-Time and Queueing Modeling for LLM Inference

**Status:** Research design amended under P1-A01; main-platform qualification and researcher/supervisor signature remain pending

**Date:** 2026-09-16

**Amended:** 2026-09-20 — [P1-A01: prediction information and queueing boundaries](../decisions/2026-09-20-p1-a01-information-queueing-amendment.md)

**Project:** PhD Paper 1

**Working language:** technical documentation in English; manuscript in Russian with English title, abstract, and keywords

## 1. Purpose

The paper will develop and validate a stochastic model of request-level service time for LLM inference under token-dependent workloads and varying system load. It will then propagate the calibrated service-time distribution through queueing models to predict waiting time, end-to-end server latency, tail latency, throughput, and deadline-completion probability.

The paper is deliberately bounded. It studies one LLM service and its queue in normal operation. Resource degradation and recovery belong to Paper 2; multi-stage workflow composition belongs to Paper 3.

The intended contribution is not a new inference scheduler. It is a calibrated, falsifiable modeling method that connects measured LLM serving behavior to queueing-level predictions and explicitly reports where request-level approximations cease to be adequate under continuous batching.

The primary queueing output is a distribution for a declared workload scenario, not a live completion-time forecast for each arriving request. P1-A01 corrects the prediction-information contract and distinguishes the serial queue baseline from a conditional concurrent approximation. It does not add a mandatory prediction service, change the workload arrays or acceptance constants, or authorize a live run.

## 2. Scope

### 2.1 Included

- Request-level stochastic service-time modeling.
- Dependence on input length, actual or uncertain output length, and qualified admitted concurrency; queue state is a candidate covariate, not an automatic requirement.
- An oracle model using actual output length for mechanism identification.
- An admission-time online service model, compared with its actual-output-length oracle at the same information boundary.
- Scenario-level queueing prediction without using measured future admission states or measured waiting times as prediction inputs.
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
- A mandatory per-request arrival-time latency predictor, KV-cache predictor, or new scheduling policy.

## 3. Research questions

**RQ1.** How do token lengths and the observable system state at admission affect the conditional distribution and tail of LLM request service time within a fixed serving configuration?

**RQ2.** To what extent can a calibrated conditional service-time model predict scenario-level queueing outcomes, including waiting time, server latency, tail latency, throughput, and deadline-completion probability?

**RQ3.** How does predictive accuracy change when actual output length is unavailable, comparing an oracle and an admission-time online service model with identical non-output information, held-out requests, and evaluation conditions?

**RQ4.** Under which loads and batching regimes is a request-level model adequate, and when is an iteration-level continuous-batching model justified?

The research questions are answered empirically. A failure to meet the accuracy criteria is a model-boundary result, not a reason to conceal the regime.

P1-A01 explicitly revises RQ3: comparing an admission-state oracle with an arrival-only predictor would mix output-length uncertainty with future-state uncertainty. Arrival-time individualized forecasting is now an optional, separately gated extension; it is not silently renamed as admission-time forecasting.

## 4. Scientific claims permitted by the design

If supported by the final evidence, the paper may claim that:

1. a conditional service-time distribution can be calibrated for a fixed hardware, model, engine, and scheduling configuration;
2. the calibrated distribution improves queueing prediction over simpler token-linear or unconditional baselines in specified operating regimes;
3. the oracle-to-online accuracy gap can be quantified at a matched admission-time information boundary without using actual output length in the online predictor;
4. systematic failure regions motivate testing a more detailed model, after separating service-fit error, output-length error, queue/admission abstraction error, dependence, and measurement error.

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
- `t_arrival`: request enters the modeled engine queue, with an explicitly qualified event source;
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

Use one qualified server clock domain or compatible engine-reported durations. If queue timing starts at engine enqueue rather than HTTP acceptance, \(T_{\mathrm{server}}\) covers engine-queue entry to generation completion, not the entire HTTP server path. Record frontend/network overhead separately; do not force an identity by mixing boundaries. Waiting after preemption belongs to \(S\) under this definition and is not counted again in initial \(W\).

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

The deadline starts at the same engine-arrival boundary as \(T_{\mathrm{server}}\). For an all-attempt success metric, define completion as successful completion: definitive failures have \(T=\infty\); unresolved observation censoring remains unknown. A CDF fitted only to completed requests cannot by itself estimate all-attempt deadline success. Report completed-only latency, failure rates and censoring separately. If there are \(m\) known deadline successes and \(u\) unresolved outcomes among \(n\) measured attempts, report the bound \([m/n,(m+u)/n]\) unless a justified censoring model is specified. Stored software flags are not permission to replace missing server evidence.

## 7. Oracle and online service models

### 7.1 Prediction boundaries and notation

Let \(X=(L_{\mathrm{in}},M,k,g)\), where \(M=L_{\mathrm{out}}^{\max}\), \(k\) is a workload class assigned without observing the response, and \(g\) denotes generation settings. Fixed settings are recorded in configuration \(h\), not fitted as gratuitous covariates. Let \(N=L_{\mathrm{out}}^{\mathrm{actual}}\). Counts are discrete; do not describe token counts as continuous without an explicit approximation.

| Quantity | When available | Permitted role |
| --- | --- | --- |
| \(X\), serving configuration \(h\) | Before generation / at arrival | Both oracle and online |
| \(Z^{arr}\), if independently observable | At arrival | Optional arrival predictor only; not a substitute for admission state |
| \(Z^{adm}\) | First scheduling decision | Both matched admission models; generated internally in predictive simulation |
| \(N\) | During/after generation | Only extra feature for the matched diagnostic oracle; never an online input |
| Realized service/queue time, later batch history | During/after execution | Labels or residual diagnostics; not features in the matched oracle/online comparison |

The minimal admission-state model uses \(Z^{adm}=C_{\mathrm{adm}}\). \(Q_{\mathrm{adm}}\) is a predeclared ablation candidate. Extra KV-cache or phase features require evidence and a recorded extension; they are not mandatory initial predictors.

The measurement convention is the state immediately after the scheduler decision that first schedules the tagged request: \(C_{\mathrm{adm}}\) counts requests in the running set, including the tagged request and other requests admitted in that decision; \(Q_{\mathrm{adm}}\) counts requests remaining in the waiting set, excluding those just admitted. Distinguish this running-set count from the number actually executing tokens in that iteration and from client concurrency. The version-specific mapping must be request-attributed and checked against scheduler events. An aggregate sampled gauge is not proof of exact per-request state. Missing state stays null and blocks a claim requiring it; it is never imputed as zero.

A scenario \(\psi\) specifies arrival law/rate, request-mark distribution, generation mode, warm-up/observation policy and initial conditions for a fixed \(h\). This replaces the ambiguous free predictor \(r\): scenario metadata are known simulation inputs, not future observed load or a fitted held-out-regime label. If a service model uses scenario-specific parameters, report a scenario-specific fit, not unrefitted transfer.

### 7.2 Matched diagnostic oracle

\[
\widehat F_S^{or}(s\mid x,z,\ell;\theta_h)
\quad\text{models}\quad
\Pr(S\leq s\mid X=x,Z^{adm}=z,N=\ell,h).
\]

All non-output covariates and held-out records are identical to those of the admission-online comparison. The only extra oracle information is \(N\). Later concurrency averages, future preemptions, realized waiting time and test-set labels cannot be added to this comparison.

This is an information-rich diagnostic reference, not a guaranteed numerical upper bound for fitted estimators and not causal evidence. Report a signed score difference if the fitted oracle performs worse. Service fitting uses the declared successfully completed, uncensored population; the failure/censoring restrictions in Section 6.3 apply to any deadline claim.

### 7.3 Admission-time online service model

Here "online" means information-feasible at engine admission, not an already implemented client-facing prediction endpoint. State logged at the admission event but delivered after completion can support offline evaluation of this information contract; it does not prove live API availability.

The probability identity at a common information boundary is

\[
F_S^{adm}(s\mid x,z;h)
=\sum_{\ell=0}^{M}
F_S^{or}(s\mid x,z,\ell;h)\,
p_N(\ell\mid x,z;h).
\]

The implemented estimator replaces both terms with calibration-trained estimates. Unsupported output lengths have probability zero. Normalization, cap enforcement and held-out output-length calibration are checked; unknown output length is marginalized, not replaced with the measured test value or merely its mean.

A simpler \(\widehat p_N(\ell\mid x;h)\) may be used only as a declared approximation to the state-conditioned distribution. Dropping \(z\) asserts \(N\perp Z^{adm}\mid X,h\) for the modeled population; check calibration across state strata and do not assume this merely because the LLM normally ignores queue state. Workload/time correlations and selective failures can break it. Fit the output-length component on calibration data only; reuse the same component across service-family comparisons.

For natural EOS, reaching the output cap is a valid observed length for the capped service, not missing data about that service. Fixed-length generation is a separate, qualified experimental mode with a point mass at the forced length; it cannot establish natural-EOS predictive accuracy. No live inference timing is inferred from configured caps.

### 7.4 Scenario-level queue propagation and its assumptions

The primary target is \(F_T(t\mid\psi,h)\), the latency distribution of requests in a declared scenario. Measured test admission states are allowed to score the service model diagnostically, but not to drive a purported end-to-end queue prediction. Predictive simulation must generate waiting and admission states from its own queue evolution.

By total probability, for the declared completion population,

\[
F_T(t\mid\psi,h)
=\int F_{S\mid W,X,Z,\psi,h}(t-w\mid w,x,z,\psi,h)
\,dP_{W,X,Z\mid\psi,h}(w,x,z).
\]

This identity assumes neither \(W\perp S\) nor a Markov admission state. A reduced request-level simulator uses

\[
F_T(t\mid\psi,h)\approx\widehat F_T(t\mid\psi,h)
:=\int\widehat F_S^{adm}(t-w\mid x,z;h)
\,d\widehat G_{\psi,h}(w,x,z),
\]

with the integrand zero for \(w>t\). Here \(\widehat G\) is induced by a fully specified simulator, not independently known from test traces. The approximation requires the selected \(X,Z^{adm}\) to be sufficiently predictive of \(S\), transport from calibration to the declared scenario, and an adequate queue/admission rule. Independent service draws add a conditional-dependence approximation. None follows from the total-probability identity. Diagnose residuals against waiting/history and batch/time blocks; such post-outcome information is diagnostic, not a permitted prediction feature.

The output is Monte Carlo scenario prediction, not a claim to solve the true vLLM queue exactly. An individualized \(F_T(t\mid\mathcal I^{arr})\) additionally needs an observable initial-state contract and a model for future traffic and residual work of running requests; it is deferred unless separately approved. Simply inserting observed future \(C_{\mathrm{adm}},Q_{\mathrm{adm}}\) is prohibited.

### 7.5 Model ladder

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

with only predeclared interactions. An unconditional empirical distribution is also retained as a weak baseline. Instantiate the oracle baseline with actual output length and the online baseline with the same output-length uncertainty treatment as the main model, at the same information boundary. A mean-only fit does not define tail probabilities: either score only its mean or explicitly declare its calibration-derived residual distribution; a deterministic-service version must be labeled as such. Baselines may not receive fewer observations or richer future information selectively.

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
\rho_{\mathrm{nom}}\in\{0.20,0.40,0.60,0.75,0.85,0.92\},
\]

where these values are \(\rho_{\mathrm{nom}}=\lambda/\widehat\lambda_{\mathrm{cap}}(P_X,h)\), an offered-load index using a capacity estimate frozen from calibration for the declared request-mark distribution \(P_X\) and generation configuration. Record that calibration's duration, success/queue-drift checks and uncertainty before choosing test arrival rates. Do not estimate the denominator from final-test throughput. It is not GPU utilization and not the M/G/1 \(\rho_0\) defined below. Short stress runs near \(\rho_{\mathrm{nom}}\approx1.0\)–\(1.1\) are allowed for finite-window overload characterization, not stationary inference. Report any actually measured utilization separately; a target below one does not prove stability.

A bursty or trace-driven arrival process is reserved for held-out validation. The load generator must be open loop so client blocking does not suppress offered load and create coordinated omission.

## 10. Experiment phases

- **E0 — Instrumentation qualification:** validate clocks, timestamps, token counts, request IDs, failure recording, and engine telemetry.
- **E1 — Single-request characterization:** isolate token-length scaling and candidate distribution families.
- **E2 — Controlled concurrency:** quantify contention and continuous-batching effects using a declared closed-loop client population. A client target is not measured \(C_{\mathrm{adm}}\), and absence of an external arrival queue does not imply zero internal engine waiting.
- **E3 — Open-loop Poisson queue:** estimate queueing metrics across target load levels. Reserve separate calibration/selection runs if the service kernel or admission abstraction needs open-loop state support; never calibrate from the final E3 evaluation runs.
- **E4 — Bursty/trace validation:** test robustness outside Poisson assumptions.
- **E5 — External validation:** evaluate the frozen model on a second model or serving configuration without refitting, then optionally report calibrated transfer separately.
- **E6 — Targeted iteration experiment:** collect additional iteration-level telemetry only if the Model A escalation gate triggers.

## 11. Queueing models and baselines

### 11.1 Q0 — M/G/1 analytical baseline

The M/G/1 model is a classical reference under single-server, FCFS, stationary Poisson arrivals, IID service times, and stability

\[
\rho_0=\lambda E[S_0]<1.
\]

The Pollaczek–Khinchine mean-waiting-time result is

\[
E[W_0]=\frac{\lambda E[S_0^2]}{2(1-\rho_0)}.
\]

Here \(S_0\) is an isolated, qualified single-request service law mixed over the declared workload, with finite first and second moments. It is not a residence time measured under concurrent sharing and silently reused as single-server work. This baseline ignores queue-state effects and uses the same \(S_0\) law as Q1-serial. If \(\rho_0\geq1\), report no stationary Q0 mean even if the real batched engine is stable at that arrival rate.

Distributional transforms or numerical inversion are used only when their assumptions and numerical stability are verified. The mean formula alone does not give p95/p99 or deadline probabilities. M/G/1 is not treated as a faithful representation of continuous batching.

### 11.2 Q1-serial — FCFS simulation baseline

Retain the original simple FCFS baseline: one non-preemptive server, an infinite waiting queue for the baseline, and the same isolated service law as Q0. For ordered arrivals \(a_i\),

\[
b_i=\max(a_i,d_{i-1}),\quad
S_{0,i}\sim\widehat F_{S_0}(\cdot\mid X_i),\quad
d_i=b_i+S_{0,i},\quad W_i=b_i-a_i.
\]

Mix over identically distributed workload marks independent of Poisson arrivals to recover Q0's IID-service case. Serial simulated means must agree with Q0 within quantified Monte Carlo error under its assumptions. Q1-serial produces a full finite-sample latency distribution; it does not simulate continuous batching or concurrent \(C_{\mathrm{adm}}>1\). FCFS trace replay using held-out service durations is labeled diagnostic replay, not predictive validation.

### 11.3 Q1-state — gated concurrent request-level approximation

This is a distinct Model A propagation candidate, not a silent replacement of Q1-serial and not a new production scheduler. Only implement it after qualified admission telemetry, calibration-state coverage and a recorded WP5 contract are available. The minimal candidate has an FCFS waiting queue and a fixed maximum of \(K\) concurrently resident requests:

1. Order equal-time events as departures, arrivals, then admission; break arrival ties by a frozen request-ID rule.
2. Admit the oldest waiting requests into all free slots in one decision. Set \(C_{\mathrm{adm}}\) to the post-decision resident count and \(Q_{\mathrm{adm}}\) to the remaining waiting count, consistently for simultaneous admissions.
3. Sample each newly admitted request's duration once from the frozen admission-online service kernel; set its departure to admission plus that duration.
4. Do not resample or retrospectively change existing departures when later requests arrive. This is an explicit frozen-at-admission approximation, not exact resource sharing.
5. Remove departing requests, free slots and repeat. Waiting and state are generated internally; measured future states and completion times are not supplied.

\(K\) is a declared abstraction parameter fixed from serving constraints/calibration before final evaluation, not the number of GPUs or a fit to test latencies. Record whether it is configured or estimated, its calibration rule and sensitivity. GPU capacity is shared: the slots are not \(K\) independent GPU servers. Match the measured running-set semantics; unsupported preemption or KV-memory admission effects are reported as limitations rather than silently simulated.

Conditional draws approximate joint dependence and future contention. Open-loop calibration must cover the state support used by simulation; closed-loop E2 fit quality alone is not proof of transfer. With a state-independent isolated kernel and \(K=1\), Q1-state must reduce to Q1-serial. Queue drift, finite-window sensitivity and completion accounting must be checked; neither \(\lambda E[S]/K<1\) nor \(\rho_{\mathrm{nom}}<1\) is asserted to prove stability for this model.

The WP5 freeze must name the chosen state subset, \(K\), event rules, calibration provenance, out-of-support policy and uncertainty procedure. If these cannot be qualified, keep Q1-serial as a baseline and report a limitation or invoke the predeclared Model B gate. Do not call scenario prediction demonstrated from a service fit alone.

### 11.4 Q2 — Continuous-batching reference and Model B

Direct held-out engine measurements are the empirical continuous-batching reference. Trace replay is a separately labeled diagnostic reference; it cannot independently validate a model that was given the same trace's service/state outcomes. Model B is a separate iteration-level simulator, fitted only to calibration/E6 development data and validated against untouched measurements. It never replaces measured Q2 as ground truth.

Iteration-level scheduling is documented by [Orca, OSDI 2022](https://www.usenix.org/conference/osdi22/presentation/yu). Request-event and queue-timing semantics must be checked against the pinned engine; the [upstream vLLM metric implementation](https://github.com/vllm-project/vllm/blob/main/vllm/v1/metrics/stats.py) is context, not qualification of an installed version. The conditional mixtures above are standard probability decompositions; Q1-state and its closure assumptions are research approximations, not established laws or novelty evidence.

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

The protocol must define units, nullable fields, clocks, categorical vocabularies, and schema versions before the first main run. P1-A01 does not change existing Parquet schemas or raw records. Prediction outputs must later carry the information boundary, feature/model version, scenario and amendment identifier. Additional request-attributed telemetry is separately qualified and versioned before use.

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

Freeze a finite maximum attempt count/duration and the precise stopping rule per main condition before collection; completion targets do not authorize unlimited replacement of failures. Tail sample targets are not precision guarantees. Report effective uncertainty under temporal dependence and classify insufficiently precise regimes as inconclusive, not passing. Existing WP2-A engineering budgets remain separate and unchanged.

## 14. Training, validation, and test separation

Individual requests from the same run are not randomly split across training and test data. Splits occur by run, seed, workload cell, or time block to reduce leakage from shared serving conditions.

The frozen evaluation structure is:

1. calibration/training set;
2. model-selection validation set;
3. internal held-out workload cells;
4. bursty/trace test set;
5. external model or configuration test set.

No model family, interaction, deadline grid, or escalation decision is chosen after inspecting final test outcomes. External results distinguish zero-shot transfer from post-hoc recalibration.

All feature selection (including \(Q_{\mathrm{adm}}\)), output-length fitting, \(K\) selection and decision to build Model B use development/model-selection data only. Final-test failure is reported; any subsequent redesign requires a newly reserved test set and versioned amendment. Where prompts are reused across caps or runs, group related prompt variants in the split or label the resulting task as known-prompt prediction; run separation alone does not establish unseen-prompt generalization.

## 15. Evaluation metrics

### 15.1 Service-distribution quality

- Negative log predictive density, \(-\log \widehat f_S(S\mid\cdot)\), with lower values better; do not call a positive log score a lower-is-better metric.
- Continuous ranked probability score.
- Probability integral transform diagnostics.
- Prediction-interval coverage.
- Quantile error, especially p95 and p99.
- Wasserstein distance and descriptive KS statistics.
- Residual plots against lengths, load, concurrency, queue state, batch composition, and time.

Report oracle-versus-online scores on the same held-out admission records, with identical non-output features. Separate output-length calibration, service-kernel fit, and end-to-end queue error; do not attribute their combined error to output uncertainty alone. Measured admission states used here do not make the separate scenario experiment predictive.

### 15.2 Queueing quality

- Mean waiting time and mean server latency.
- p50, p95, and p99 of waiting and server latency.
- \(\Pr(T_{\mathrm{server}}\leq D)\) over the frozen deadline grid.
- Throughput and goodput.
- Rejection, timeout, and censoring rates.
- Queue-length distribution.
- Fairness or starvation diagnostics when workload classes differ materially.

Uncertainty intervals use run-level or time-block bootstrap resampling. Model comparisons are paired on shared held-out runs where possible.

Separate measurement uncertainty, calibration uncertainty and simulation Monte Carlo error. Repeated independent simulation seeds reduce Monte Carlo error but do not create new real-engine replicates. Throughput in an infinite-buffer stable queue is constrained by the offered load and completion accounting; matching it alone is not evidence of correct tail latency or service dynamics.

## 16. Model-adequacy and escalation gates

The request-level prediction pipeline (service kernel plus its explicitly named queue abstraction) is considered adequate in the declared operating region only if held-out errors meet all relevant targets:

- mean latency relative error at most 10%;
- p95 latency relative error at most 15%;
- p99 latency relative error at most 20%;
- deadline-completion probability absolute error at most 0.05;
- acceptable calibration and no strong systematic residual pattern.

Model B is activated using model-selection runs when failures are repeated across seeds or adjacent regimes and are consistent with missing load, batch-composition or prefill/decode dynamics after checking measurement, output prediction, state support and admission-rule defects. Failure of Q0 or Q1-serial alone is not this trigger. Final tests confirm or reject the frozen model; they do not select its replacement. Random isolated misses do not trigger a redesign.

Before final testing, fix the nominal coverage levels, allowable calibration deviations, residual checks, interval method and precision criteria in the evaluation manifest. Report uncertainty on each adequacy error and classify a threshold-straddling interval as inconclusive rather than automatically passing it from a favorable point estimate. For near-zero mean/quantile references (especially waiting time), use a predeclared absolute-error criterion rather than an unstable relative percentage. The main latency/deadline thresholds above are unchanged.

Before fitting Model B, record one primary improvement measure: paired relative CRPS reduction of at least 10%, or paired relative p95/p99 prediction-error reduction of at least 10% on designated model-selection regimes, with uncertainty excluding no improvement. A baseline error indistinguishable from zero cannot support a relative-gain claim. Log score and other metrics are secondary checks. Also require no material regression on other adequacy targets and report runtime/complexity cost. Do not pick whichever metric happens to win after seeing results.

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

Before WP3 scientific collection, freeze the concrete measurement/sampling/split manifest; before WP4 fitting, freeze the matched admission-information contract; before WP5, freeze Q0/Q1-serial and, if activated, the Q1-state contract from Section 11.3. These are prerequisite decisions, not permission to invent parameters during final evaluation. E5 external validation remains required by this design.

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

- **NVIDIA access is delayed:** develop the harness and client-only pilot on Mac; do not claim server-side E1/E2 service characterization without qualified server telemetry.
- **`t_first_scheduled` is unavailable:** add engine instrumentation or revise the measurement boundary and terminology before main data collection.
- **Experiment matrix becomes too large:** use space-filling selection, adaptive refinement, and protected held-out cells.
- **p99 estimates are unstable:** increase sample size and report interval width; do not report false precision.
- **Queue is unstable near saturation:** separate finite-window overload behavior from stationary inference.
- **Maximum output length is confused with actual length:** store both fields and preserve the oracle/online distinction.
- **Software or model versions drift:** use immutable revisions and treat changes as new configurations.
- **Mac thermal behavior or background load contaminates pilots:** monitor and report thermals and competing processes; retain invalid runs and follow the approved pilot restart/version policy, never selectively rerun cells and conceal the originals.
- **Request service times are dependent:** diagnose temporal and batch-level dependence and use blocked uncertainty estimates.
- **Output-length prediction dominates error:** report its contribution separately and keep it out of the central novelty claim.
- **External transfer fails:** publish the transfer boundary and the improvement after explicit recalibration.
- **Trace licensing prevents release:** publish the generator or derived non-sensitive workload description and clearly state restrictions.
- **Arrival/admission information is mixed:** enforce prediction-time feature contracts and generate future states inside predictive simulation.
- **Request-level closure fails:** distinguish admission-rule, missing-state and cross-request dependence errors before escalating; a model failure does not by itself prove its cause.

## 21. Definition of done

Paper 1 is scientifically complete when:

1. the protocol, schemas, test splits, deadlines, and escalation criteria were frozen before final testing;
2. raw data are immutable, checksummed, and linked to exact environment manifests;
3. all main conditions have independent replicates and adequate tail samples;
4. oracle and admission-online models are evaluated at the same information boundary without output-length leakage;
5. Q0, Q1-serial, any activated Q1-state/Model B model, and measured Q2 are compared under their stated assumptions, with predictive and replay results separated;
6. both Poisson and bursty/trace regimes are evaluated;
7. an external model or configuration is tested;
8. uncertainty intervals and residual diagnostics accompany central claims;
9. the Model A/B/C escalation rule is followed and documented;
10. reported figures and tables are reproduced automatically from frozen processed data;
11. limitations and negative results are reported explicitly;
12. the manuscript compiles cleanly and the reproduction instructions work from a clean environment;
13. scenario predictions use internally generated states, state/dependence assumptions have been tested, and no individualized arrival-time prediction is claimed without its separate contract;
14. the published scope states supported, failed and inconclusive regimes, and the main manifest references the versioned design and P1-A01 as well as the TOML digest.

## 22. Approved design decisions

- Paper 1 includes service-time modeling and queueing prediction.
- The measurement target is a distribution, not only a mean.
- Oracle and admission-online models are separate and both are required; their non-output information is matched.
- M/G/1 is an analytical baseline, not the final continuous-batching model.
- Q1-serial FCFS discrete-event simulation is the second baseline; Q1-state is a separately gated concurrent approximation.
- Measured continuous batching is the primary empirical reference; replay is diagnostic.
- Scenario-level queueing prediction is primary; individualized arrival-time prediction is deferred.
- Iteration-level modeling is conditional on a documented failure of the request-level model.
- The Mac is used for development and pilots; an NVIDIA GPU is used for the main experiments.
- The project lives at `research/paper1-stochastic-service-queueing/` and contains its own specifications, protocols, plans, and decisions.
- Venue selection and journal-template conversion occur only after frozen results, external validation, and supervisor feedback.

## 23. Amendment and implementation handoff

WP0/WP1 and the WP2-A engineering plan already exist. P1-A01 documents this revision, its information-boundary changes, unchanged frozen artifacts and implementation gates. It does not retroactively qualify telemetry, implement a queue simulator, or authorize Task 7 / the full pilot.

The next scientific implementation plans must satisfy Sections 7, 11 and 14 before fitting models or running final validation. Record concrete platform-dependent choices in a signed, versioned main manifest; preserve historical TOML/configuration snapshots and raw bundles. Researcher approval to correct this spec is not a supervisor signature or a guarantee of publication.
