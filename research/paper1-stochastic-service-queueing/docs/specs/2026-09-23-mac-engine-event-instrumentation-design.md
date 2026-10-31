# Mac engine-event instrumentation — design supplement

**Date:** 2026-09-23
**Design ID:** P1-MEI-01
**Status:** Researcher approved the design with the three scoped review clarifications recorded below on 2026-09-23. Implementation planning is next; no implementation, main-experiment signature or new live run is claimed.
**Document revision:** 2 — explicit versioning, sparse engine/admission IDs and measurement-validation limits.
**Role:** Bounded engineering instrumentation follow-on within the Mac/WP2 preparation work, not WP3 scientific collection.
**Parent:** [Paper 1 research design](2026-09-16-paper1-research-design.md), [P1-A01](../decisions/2026-09-20-p1-a01-information-queueing-amendment.md), [protocol record](../protocols/protocol-v1.md).
**Motivation:** [Mac drift/measurement audit](../../results/reports/2026-09-23-mac-drift-measurement-audit/README.md).

## 1. Objective and non-goals

Produce request-attributed engine events on the existing Mac so that a future qualified measurement can distinguish initial engine waiting from post-admission residence. Establish event semantics and joins before statistical fitting or queue propagation.

This supplement does not change the scientific oracle/online contract, introduce a new scheduler, qualify Mac as the main platform, or explain the historical slowdown causally. It does not authorize fitting a service CDF from client latency, rerunning the 720-request pilot, fixed-length experiments, or changing main-study sample targets.

The completed WP2-A series and its raw artifacts remain immutable. The prior client-latency fits and seed47 diagnostics remain exploratory; seed47 is not an untouched test set for future redesign.

## 2. Approach selected and alternatives

Selected: a version-pinned, isolated research copy of the MLX-LM package with a small, reviewable patch at engine-event boundaries, plus a separate recorder/validator and an opt-in harness ID bridge.

- HTTP/proxy-only timing is simpler but cannot identify first engine admission or the internal queue; it cannot meet this objective.
- Direct transition to NVIDIA avoids the Mac instrumentation effort, but is a different execution choice. This supplement remains optional preparation and does not replace vLLM qualification.
- Global monkey-patching of the installed engine is rejected: it makes provenance and the uninstrumented control harder to verify.

Keep the existing installed package unchanged. A preparation utility may copy the pinned package into a new isolated directory, preserve its license, verify original hashes, apply the explicit patch, and record resulting hashes. Do not download new weights or silently upgrade dependencies. Abort on source mismatch. Scope initial support to the existing single-process, batchable, text/chat Qwen path; unsupported paths fail qualification.

The instrumented and control launches use the same isolated patched source with event recording on/off, model and serving settings. This estimates the incremental recorder cost. The patched-off path must additionally be checked against the original source/path; an on/off comparison alone cannot detect behavior changes introduced by the patch.

## 3. Protected configuration and provenance

Preserve byte-for-byte:

- Parent TOML SHA-256: `34fcbdb333fd5b1bb4eeeb62e702931a1bb250c9bb68d5e5373408a2e6dff1c0`.
- WP2-A TOML SHA-256: `1c7c6d6991c0af5529b6d7c704673084f576712ba3458db66621b9d339b282cc`.
- Existing raw bundles, package installation, weights, prompt banks, schemas and previously generated reports.

Audited package: MLX-LM 0.31.3. Installed source hashes:

| File relative to the installed mlx_lm package | SHA-256 |
| --- | --- |
| server.py | cdfcb4ac848636f9927851a0ec7a951584526530cb7832ba58049e4a9144db8b |
| generate.py | 270778ad53eaca55a8533d82e6752660fe5d2605c4aa0879b48a50a91f69345f |

Runtime/model baseline: MLX and MLX Metal 0.32.2, Qwen2.5-3B-Instruct-4bit revision `4f83f8f146fdf28b512a06562b671d7af4fab457`, temperature 0, natural EOS, no model-generation seed, prompt-cache capacity 0, decode concurrency 4, prompt concurrency 1, prefill step 512. Record actual installed versions at launch, including tokenizer version; no assumption of temporal immutability.

Use loopback only. No power-setting changes, privileged sensor installation, or unrelated process termination. Capture AC/low-power state before/after and sampled during a future live run. Missing GPU temperature remains unknown. A positive thermal warning or observed AC loss stops dispatch and retains partial evidence.

### 3.1 Instrumentation version contract

The following fields are mandatory in every new instrumentation-run manifest. The version values designate the first planned implementation, not an already installed or qualified capability.

| Field | First-version contract |
| --- | --- |
| instrumentation_version | `mlx-int-v1` — identifies recorder/hook implementation release |
| event_semantics_version | `p1-mei-events-v1` — identifies event boundaries, clocks, membership and derived-duration meanings |
| event_schema_version | `paper1.mlx_engine_events.v1` — identifies serialization/field contract |
| mlx_version / mlx_metal_version / mlx_lm_version | Actual pinned runtime versions, not a single ambiguous engine version |
| model_revision | Immutable weight snapshot revision |
| scheduler_config | Exact prompt/decode limits, prefill-step and cache settings, plus the supported serving path |
| logger_enabled | Explicit boolean, including for recorder-off overhead controls |
| logger_buffer_mode | `bounded_memory_end_flush` |
| logger_buffer_capacity_events | 8192 |
| clock_domain | Server-instance UUID, monotonic clock primitive and reported resolution |
| source provenance | Original-package, patch, patched-source and recorder digests |

A change in hook meaning, time boundary, state membership or derived-metric convention requires a new event_semantics_version and requalification, even if the JSON fields are unchanged. Implementation changes require an updated instrumentation version/provenance; serialization changes require a schema-version review. Never reuse a version label for silently changed bytes.

Record the semantic/implementation version tuple with each event so that an event stream cannot be paired with an incompatible manifest. Control runs with logger_enabled=false are overhead evidence, not failed attempts to obtain qualified engine events. Old client-only data remain unchanged; any legacy label is applied in an external catalog/report, not written back into raw bundles. Instrumented and client-only datasets must not be pooled as if they measured the same target.

## 4. Measurement boundary and event definitions

All duration endpoints below use server-process `time.perf_counter_ns()` from the same declared clock domain. UTC is metadata only. Integer nanoseconds do not imply nanosecond measurement accuracy; record clock resolution. Do not subtract client and server absolute timestamps or timestamps across server restarts.

| Event | Definition / candidate hook | Required meaning |
| --- | --- | --- |
| FRONTEND_SUBMITTED | At the host request-queue submission in ResponseGenerator.generate | Includes subsequent host waiting/tokenization in a separate pre-engine interval |
| ENGINE_ENQUEUED | Immediately after the sequence is appended to BatchGenerator's unprocessed queue in insert_segments | Starts the modeled engine queue; excludes earlier frontend/tokenization/cache preparation |
| FIRST_ADMITTED | After the full selected group is extended into the prompt batch in BatchGenerator._next, before that group's first prompt/generation work | First assignment to engine service, not merely acceptance into a waiting container |
| FIRST_TOKEN_READY | First concrete token response for the UID in GenerationBatch.next after existing token materialization | Raw engine-visible token event, before control-token filtering and HTTP content delivery |
| GENERATION_FINISHED | Same token-response boundary when the engine identifies a terminal generation outcome | Successful generation completion only; preserve finish reason |
| HTTP_STREAM_FINISHED | Successful completion of the handler's final stream write/flush | Server-side delivery boundary, not client receipt |
| REQUEST_TERMINATED | Rejection, cancellation, disconnect or engine exception | Explicit outcome; never synthesize successful generation finish |

For FIRST_TOKEN_READY and GENERATION_FINISHED, prefer an existing host-visible materialization point inside the generation path. Do not instrument only after the enclosing batch step returns: that step can perform unrelated prompt work after generating responses. The implementation review must trace the precise location through the pinned source and prove the observed token is materialized there; otherwise this event capability remains unqualified.

This is logical engine-event timing. MLX uses asynchronous/lazy execution, so host scheduling/token events are not GPU-kernel start/end measurements. Add no per-token synchronization to manufacture kernel timing. Any necessary synchronization change requires design revision and separate overhead assessment.

GENERATION_FINISHED means the engine has materialized the tagged request's terminal token response and determined its finish reason. It does not mean the entire GPU is idle, all speculative/pipelined work has drained, or the client has received the response. FIRST_ADMITTED denotes logical first service admission, not HTTP handling, tokenization or physical kernel launch.

For successfully completed requests with complete engine evidence:

\[
W_{engine}=(t_a-t_q)/10^6,\qquad
S_{res}=(t_f-t_a)/10^6,\qquad
T_{engine}=(t_f-t_q)/10^6
\]

in milliseconds, hence `T_engine = W_engine + S_res`.

`S_res` includes elapsed time after admission under resource sharing or scheduling interruptions. Initial waiting is not counted twice. The separate frontend-to-engine interval is `t_q - t_frontend`; queueing conclusions using W_engine explicitly exclude that upstream interval.

Server first-token latency from enqueue is `t_first_token - t_q`; after-admission first-token latency is `t_first_token - t_a`. Preserve these distinct names. The historical client TTFT is time to first nonempty content, not raw first-token readiness. Likewise client total minus client TTFT is not measured engine decode time.

## 5. Request identity and state contract

Use a bounded, non-secret, run-scoped harness ID in an opt-in `X-Paper1-Request-ID` header. Require 1–128 ASCII characters matching `[A-Za-z0-9][A-Za-z0-9._-]{0,127}`, exactly one header value, and no reuse within the run. Missing, duplicate or invalid IDs are retained as rejected attempts in instrumented mode, with an internal server-attempt ID when no valid harness ID exists. Do not reinterpret the ID as authentication or change the normal serving API when instrumentation is disabled.

Record a join between:

1. run ID and harness request ID;
2. server-generated response ID;
3. server-instance UUID, batch-generator epoch and engine UID.

The epoch is necessary because the engine UID can restart when the batch generator is recreated. Missing/ambiguous joins fail the relevant capability. Do not infer joins from FIFO response order, nearest timestamps or matching prompt text. The opt-in harness also retains the response ID; existing request IDs and default backend behavior stay unchanged.

The identity record travels through the frontend queue and engine insertion. Engine events may be emitted before a later join record; validate the complete mapping offline without requiring write order to equal lifecycle order. Rejected-before-enqueue requests legitimately lack an engine UID and must still retain a terminal outcome.

For a successfully enqueued single-sequence attempt, require an unambiguous one-to-one client/server/engine identity mapping within its run and epoch. This requirement does NOT extend to request–iteration membership: one request can span many engine steps and one step can serve many requests, so that relation is many-to-many. Legitimate absent downstream identities for early rejection are not fabricated.

### 5.1 Sparse step and admission identifiers

- engine_step_id is a monotonically increasing integer within the server-instance/batch-generator epoch, incremented once per outer BatchGenerator._next invocation. It is a host engine-step label, not a GPU-kernel ID, token index or stable batch ID.
- admission_decision_id is a monotonically increasing integer in the same epoch, allocated once per actual group-admission decision. Each admitted request and its shared state snapshot refer to that decision and engine_step_id.
- Engine-generated first-token/finish events carry the current engine_step_id. Frontend events and engine enqueue outside a step use null, not an invented step value.
- Admission snapshots include the active, waiting and newly admitted UID lists already required below. Validate their membership against the same decision, not a later sampled gauge.
- Step IDs are attached to existing boundary/state events only. Gaps are expected: no event is emitted solely to record every engine step.

This sparse trace can audit admission snapshots and the recorded boundary events; it cannot reconstruct complete batching trajectories or per-request membership in unlogged steps. Do not make prefill_tokens, decode_tokens or per-iteration batch_size mandatory in v1. A full iteration-trace mode requires a separate design, resource budget and overhead gate. Such fields must distinguish tokens actually processed in a step from request length and resident-request counts.

At each admission decision, capture one logical snapshot after admitting the complete selected group:

- `C_adm`: size of the deduplicated union of active prompt-processing and generation UIDs, including the newly admitted group;
- `Q_adm`: number still in the engine's unprocessed queue after removing that group;
- active, waiting and newly admitted UID lists for validation;
- the same decision ID and state for requests admitted simultaneously.

These are resident-request counts, not client outstanding counts, physical GPU occupancy, token batch size or independent servers. Ended/cancelled UIDs must be removed from logical active membership before a later admission snapshot. Do not use `batch_results` size, which can include waiting requests. Unsupported resumption/preemption paths invalidate state qualification rather than inventing state.

## 6. Recorder, artifacts and compatibility

Initial event schema: `paper1.mlx_engine_events.v1`. Each event has schema version, run/server/epoch identity, producer sequence, monotonic timestamp, event kind, request identities when available and strictly typed event-specific payload. A separate join record resolves identities. State snapshots are captured on the owning engine thread; buffer append order across threads is not used as proof of event chronology.

Only emit request boundary events, joins and admission snapshots. The token hook emits first-token and terminal events only, not every token or token content. Do not store generated text, secrets, headers, process command lines or prompts in event logs; reference the frozen prompt hashes instead.

Keep an in-memory bounded event buffer, max 8192 records for the initial qualification. Append immutable snapshots, with minimal synchronization; no per-token disk writes. On overflow, record an out-of-band overflow counter, request controlled termination and mark evidence invalid. Never silently discard records or block the scheduler on an unbounded writer.

Flush to an exclusively created staging file after the requests finish or a controlled stop. A hard crash may leave incomplete/missing events: retain what exists and report incomplete coverage; do not reconstruct lost events from client durations. Client and server processes close independently; flushing must not depend solely on an HTTP completion callback.

No background-flush worker is required for this small smoke. Adding one later changes the measurement implementation and introduces additional concurrency/I/O; qualify it under its own version and overhead assessment rather than treating it as automatically cheaper.

For new engineering bundles only, use the existing checksummed auxiliary-artifact mechanism before immutable publication:

- `evidence/engine-events.jsonl`;
- `evidence/request-joins.json`;
- `evidence/instrumentation-manifest.json` with event definitions, version/source/patch hashes, clock metadata, runtime/settings and enabled flags;
- `evidence/execution-summary.json` with planned/attempted/terminal/undispatched accounting and recorder health;
- frozen new workload/authorization manifest and prompt references.

Derived engine-duration tables and validation reports live outside finalized raw bundles, bind the exact raw manifest digest and identify the event schema. Do not inject new values into existing v1 `server_*`, admission-state columns or historical records. Existing Parquet rows remain CLIENT_ONLY with null server/state fields at this stage.

A separate report may issue `ENGINE_EVENT_SMOKE_VERIFIED` for the new event evidence only. It cannot issue `QUALIFIED_MAIN`, bypass existing readiness logic, or call the historical pilot server-qualified. Promoting these measurements into the scientific dataset requires a separately reviewed versioned contract; a separate log does not itself establish scientific qualification.

## 7. Qualification results and failure handling

Report capabilities separately:

- Identity joins.
- Completed-request engine-time event coverage.
- Admission-state consistency.
- Observed overlap and pending-queue coverage.
- Error/cancellation accounting.
- Source/clock/recorder integrity.
- Telemetry overhead: NOT_ASSESSED, INCONCLUSIVE, ACCEPTED or REJECTED.

Overall smoke outcomes:

- `ENGINE_EVENT_SMOKE_VERIFIED`: all four setup and all 24 planned smoke attempts complete with reconciled usage, all required normal-path event/state checks pass, observed overlap and queued-while-active cases exist, and integrity is complete. Error/cancellation tests are required software evidence; successful live smoke does not imply every error path was exercised live.
- `INCONCLUSIVE_COVERAGE`: no integrity defect, but the run did not exercise required live overlap/queue behavior.
- `INVALID_EVIDENCE`: missing required successful-request events, ambiguous IDs, invalid ordering/state, buffer overflow, checksum/source mismatch or inconsistent counts.
- `STOPPED_PARTIAL`: a budget, explicit warning or cancellation stopped dispatch; keep all attempted evidence and list undispatched requests separately.
- `FAILED_SMOKE`: all planned dispatch is finished and integrity is intact, but at least one setup/smoke attempt did not complete successfully. Retain the usable event evidence; do not replace the failed attempt.

Keep execution outcome, evidence integrity and coverage as separate fields. For a single summary label, INVALID_EVIDENCE takes precedence, followed by STOPPED_PARTIAL, FAILED_SMOKE, INCONCLUSIVE_COVERAGE and finally ENGINE_EVENT_SMOKE_VERIFIED. A partial run can still contain valid observations, but is not an accepted complete smoke.

Successful-request order is `t_frontend <= t_q <= t_a <= t_first_token <= t_f <= t_http_finish` when all these endpoints exist. First-token and finish can coincide. Durations are derived from the same integer endpoints; allow only documented floating-conversion tolerance. Negative durations are invalid, not clamped. No missing event defaults to zero.

Because W_engine, S_res and T_engine are derived from the same endpoints, T_engine=W_engine+S_res is primarily an arithmetic consistency invariant. It cannot prove that enqueue, admission or finish hooks have the correct semantics. Qualification additionally requires source-location review, engine-state/membership evidence and known-queue event tests. Store an INVALID_TIMING reason for invalid ordering/durations and classify the affected evidence as invalid; retain the raw record without silently fixing it.

GENERATION_FINISHED and HTTP outcome are distinct: engine completion can exist even when a client disconnects; that must not become client success. Cancellation after a completed engine event must not rewrite that event. A cancellation before admission has no S_res, and a cancelled admitted request has no successful S_res label; record elapsed exposure/outcome separately.

If cancellation is detected too late to attribute a precise stop, report that timing unavailable. Client and engine token counts can differ because of EOS/control-token filtering; retain both with explicit conventions and reconcile the mapping. Never force raw-engine counts to equal usage by dropping tokens.

## 8. Tests before any live run

1. Identity mapping under out-of-order completion, duplicate headers, invalid IDs, UID reuse across epochs and rejected-before-enqueue cases.
2. Synthetic multi-request traces with simultaneous admissions: correct post-decision C/Q, active/waiting disjointness and exactly one first admission.
3. First raw token versus empty/control-token content; one-token completion; stop/cap terminal events; accounting for raw and emitted token conventions.
4. Monotonic event order, engine decomposition, missing events, cross-clock/cross-restart rejection and HTTP failure after engine completion.
5. Queue wait exercised with known fake scheduler state, not merely a positive timestamp difference.
6. Buffer overflow, flush failure, source mismatch, cancellation and partial-output preservation; raw overwrite and path-escape protections.
7. Disabled instrumentation preserves payload and scheduler/model choices; no generation seed is injected and no extra GPU synchronization occurs.
8. Existing harness/E0/pilot tests remain passing; lint and diff checks pass.
9. Reviewer inspects the exact patch and token materialization/admission hooks against pinned source. Fake traces alone cannot qualify live timing semantics.
10. Reject incompatible event/manifest versions; verify recorded logger mode and source hashes. A semantic boundary change must not pass under the old semantics version.
11. Check epoch-scoped step/decision IDs, shared simultaneous-admission snapshots, legitimate null step IDs and sparse gaps. Test many-to-many request–step membership without requiring one-to-one joins or claiming complete trajectories.

Failures remain visible. Do not weaken tests, reduce event requirements or change the scheduler to produce a passing queue example.

## 9. Proposed bounded live qualification — separate authorization required

This is a measurement smoke, not a stationary-latency experiment or a replacement for WP2-A. New constants below belong to this proposed qualification only.

- Existing model/generation/cache/batch settings from Section 3.
- Fresh small prompt inventory: fully formatted input budgets 64 and 256, output cap32, both synthetic task families.
- Readiness/model load allowance: at most 180 seconds.
- Four sequential setup requests, one per input/family combination, retained under SETUP and excluded from smoke counts. They do not establish warm-up stability.
- Twelve sequential smoke attempts, three per input/family combination, shuffled so both families occur throughout.
- Three controlled groups of four concurrent client attempts, one per input/family combination in each group. Drain each group before the next. This is not Poisson traffic or a throughput experiment.
- Total 24 smoke attempts plus 4 setup attempts; no replacement of failures. Maximum 4 client attempts outstanding.
- Per-request 120 seconds; dispatched-request phase at most 600 seconds including setup/drain; total launcher ceiling 900 seconds, with at most 60 seconds for graceful cleanup inside that ceiling.
- The 900-second ceiling is an application-controlled lifecycle deadline, including owned offline workers and the atomic canonical-report commit; all waits and terminate/kill/reap allowances share that deadline. It is not a hard-real-time guarantee against an uninterruptible local-filesystem/kernel syscall or OS scheduling. No additional cleanup or recovery budget is permitted after it.
- Canonical publication has one atomic commit point. The parent selects the report snapshot after post-run guards and retention/validation, and an owned worker atomically publishes it. A block before replacement cannot publish that snapshot; a replacement already completed before a later stall/signal remains an authoritative snapshot at that commit point, not evidence of subsequent launcher completion. Return 0 additionally requires timely worker acknowledgement and no observed interruption/deadline failure. Late timeout/signal returns nonzero without a racing recovery writer or retry. Consumers must not equate a saved VERIFIED snapshot alone with a successfully completed launcher.
- Stop on a completed-request token mismatch/missing usage, known recorder failure, positive thermal warning, observed AC loss, explicit user interruption or three consecutive unsuccessful attempts in client completion-event order. On stop, dispatch nothing further, request cancellation of outstanding attempts, and retain both client and later observed server outcomes. No automatic retry.
- Capture power/warnings at a nominal 30-second interval plus pre/post-run captures; this is sampled evidence, not proof of continuous state or absence of throttling.
- Retain run-specific environment, power samples, source/patch/config digests and actual duration.
- A valid concurrency test requires evidence of at least two overlapping admitted-residence intervals; a valid queue test requires a request pending while at least one other is active, with subsequent admission and consistent state. Tiny nonzero enqueue/admission duration alone is insufficient.
- If coverage is absent at the bounded settings, report INCONCLUSIVE_COVERAGE. Do not increase concurrency, lengths, time limits or rerun without review.
- Passing smoke does not authorize long collection or scientific timing comparisons.

Prior to live dispatch, freeze exact prompt contents/order, request IDs and operational manifest. The natural-EOS cap is not forced output length. The engine gate, not the output cap, must establish whether all required event paths were observed.

## 10. Overhead and drift: separate decision gates

The smoke cannot establish negligible logging overhead. Before using new S_res observations for fitting, require a separately approved finite on/off comparison with:

- the same isolated patch/runtime/settings, comparable engine state and balanced/interleaved task families;
- paired blocks with counterbalanced recorder-on/off order and independent restart/run handling;
- predeclared sample/attempt/time budgets, warm-up, comparison metric, practical-effect tolerance and uncertainty rule;
- correct-token/path checks, retained failures and recorded environment;
- explicit comparison of patched-off behavior against the unmodified engine;
- uncertainty based on blocks/runs, not a claim of IID independent requests.

The exact overhead schedule and acceptance tolerance must be frozen in its own execution manifest after smoke feasibility is known and before overhead outcomes are observed. Absence of that approved manifest keeps overhead NOT_ASSESSED and blocks scientific timing use; implementation must not invent a default passing threshold.

Paired workload seeds identify prompts and their order; they are not model-generation seeds. Do not inject a generation seed into MLX to make the comparison look paired, because that changes the batchable execution path in the audited version. Figures such as 1%, 5% or 10% are not acceptance thresholds in this design. Mean/tail latency and throughput comparisons need declared workload/load conditions and sufficient block/run uncertainty; the 24-request smoke does not establish stable p95 overhead.

New data for investigating drift must interleave task families across time. Fixed sentinel prompts are an optional separately designed diagnostic; they add work and cannot be silently inserted into open-loop evaluation traffic. No root cause is assigned to thermals or power from the existing residual/order correlation. Historical seed47 outcomes cannot be reused as a fresh final test after redesign.

## 11. Deliverables and approval sequence

Implementation-plan deliverables, after written-spec review:

1. Reproducible isolated-source preparation and explicit minimal patch with original/patched provenance.
2. Pure event/identity schema, bounded recorder and deterministic validators/tests.
3. Engine/frontend event hooks and opt-in harness join capture, disabled by default.
4. Immutable engineering-bundle integration with external reports; no v1 scientific-schema promotion.
5. Bounded smoke launcher with environment capture and owned-process cleanup; no automatic live launch.
6. Code/source review and software verification report.
7. Separate live-run authorization, then evidence review. Overhead manifest/experiment follows only under its own approval.

Use existing project `docs/specs/` and `docs/plans/`; do not relocate the worktree. No staging, commit, merge or push. The scope approval permits writing this design, not claiming experimental validation. This design creates no new required scientific model dimension.

## 12. Definition of done and current status

Design complete means event semantics, ID/state mapping, immutable evidence, compatibility, failure handling and execution gates are explicit and reviewed. Implementation complete additionally requires the passing software/source checks; live qualification complete requires its separate run evidence. Scientific use remains blocked until overhead and a versioned measurement contract are accepted.

**Current status after review:** design approved with the scoped clarifications above; ready for implementation planning. No instrumentation implemented, no live smoke, no overhead measurement, no newly qualified W/S/C/Q, no queueing validation.

Review disposition: accepted explicit version fields, sparse engine/admission IDs and measurement-invariant/membership clarifications. Retained the existing same-clock contract, bounded in-memory end-flush recorder, separate overhead gate, unchanged pilot data and main-platform boundary. Full iteration traces and background flushing remain outside v1. This approval is not live-execution authorization.

Reference evidence: [completed Mac pilot](../../results/reports/2026-09-22-wp2a-pilot-summary.md), [exploratory client fit](../../results/reports/2026-09-23-mac-client-fit-spike/checked/README.md), [drift and installed-source audit](../../results/reports/2026-09-23-mac-drift-measurement-audit/README.md).
