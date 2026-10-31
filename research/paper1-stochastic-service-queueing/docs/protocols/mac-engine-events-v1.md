# Mac/MLX engine-event protocol v1

**Date:** 2026-09-26 (review corrections 2026-09-27)
**Protocol ID:** P1-MEI-PROTOCOL-v1
**Binding design:** [P1-MEI-01](../specs/2026-09-23-mac-engine-event-instrumentation-design.md)
**Implementation plan:** [Mac engine-event instrumentation plan](../plans/2026-09-23-mac-engine-event-instrumentation-implementation-plan.md)

## Status boundaries

### Software implemented

Tasks 1–8 and the final correction wave passed independent software/source review on 2026-09-27 for a bounded Mac/MLX engine-event smoke. This closes the software gate only; no live-ready, overhead, scientific-use or main-platform gate is claimed. The implementation includes the versioned event recorder, independent validator, isolated-source preparation and exact patch, opt-in client/server identity bridge, frozen 4+24 workload and bounded collector, immutable auxiliary artifacts, offline reports, and a confirmation-gated launcher.

Software tests use synthetic traces, fake source dependencies, extracted patched ASTs, fake server/client processes and owned standard-library offline workers. They establish software behavior only. They do not qualify the live hook locations, observed overlap/queue coverage, measured engine timings, recorder overhead or Mac scientific use.

### Authorized live-smoke outcome — 2026-09-27

Tasks 1–8 themselves did not execute a live workload; they remain the historical software-only evidence described below. After the separate authorization, exactly one bounded live smoke was executed with run ID `mei-a45f89a41dc5495ab4654076fdc79474`: the launcher exited 0 and its [canonical report](../../data/interim/mei-live-smoke-20260927-seed11-v1/live-run/reports/mei-a45f89a41dc5495ab4654076fdc79474-engine-events.json) recorded `ENGINE_EVENT_SMOKE_VERIFIED` with `reasons: []`.

The immutable [raw bundle](../../data/interim/mei-live-smoke-20260927-seed11-v1/live-run/raw/mei-a45f89a41dc5495ab4654076fdc79474/) contains all 4 setup plus 24 smoke attempts: 28 attempted and terminal, with 0 unresolved and 0 undispatched. It contains 196 events and 28 joins; overflow and error counts are 0, the recorder was flushed and sealed, `observed_overlap` and `queued_while_active` are true, and no timing invariant violation was reported. The owned server exited 0 and listener/process cleanup was confirmed. A fresh offline `validate-engine-events` run under a real `/private/tmp` report root also exited 0 with `VERIFIED`; `SHA256SUMS` verified all 11 listed files.

This is bounded engine-event instrumentation feasibility evidence only. It is not a service-CDF/model fit, main-study evidence, Mac main qualification, publication result, overhead assessment, or authorization for a larger or second run.

### Historical overhead attempts and current V10 status

Current V10 status is `ACCEPTED` under the predeclared recorder-on/off gate, and engine timing is promoted only to qualified Mac-pilot evidence for the pinned MLX/Mac configuration. The earlier 24-request smoke could not establish negligible overhead, and no default tolerance is implied by that smoke. Any future recorder-on/off comparison still needs its own approved manifest, balanced/interleaved design, practical-effect threshold and run/block uncertainty rule, including comparison of patched-off behavior with the unmodified engine.

V2, v3, and v4 are consumed immutable `INVALID_EVIDENCE`; none is promotable timing evidence. V4 is bound to authorized manifest SHA-256 `e49684fa90fbeca78054a4cf7a0095f669f897a1c897a41b53fa7c26c7db86bf`, lifecycle SHA-256 `81f11770950fb5ed590ad85ef556b214c1ccb096d7e318c83348acb0201f380f`, aggregate SHA-256 `d0aef99ce0b20a8b24d13c9b89e798d3d2ba4621e59f3a65f41871fc1bc9f084`, and outer-exit SHA-256 `0db923ab54dcc3e144d14fb7299e85fa89e8f7e23597a3f76ab1c8da15175058`. Its lifecycle is `FAILED`: 1 attempted, 0 completed, A `STARTED_NO_BUNDLE`, the other 17 not started, and stop reason `listener_leak`. A's client staging has 16 successful requests: 4 setup and 12 measured, split 8 Lin64 and 8 Lin256, all Lout32 with `finish_reason=length`. For this historical V4 attempt, the rows remained staging-only and non-promotable; its aggregate was `INVALID_EVIDENCE`, recorder overhead was `NOT_ASSESSED`, and timing was `ENGINE_EVENT_DEBUG_ONLY_NOT_QUALIFIED_MAIN`.

Inner and outer JSON both record exit code 2, but the actual OS exit was not independently captured because the controller did not serialize a final process-runner exit field before the session closed. Later external inspection found no listener or worker; that observation is separate from immutable attempt evidence. Outer `no_owned_processes=false` is fail-closed because the A bundle is missing, not evidence of a surviving process. The narrow root cause is that post-cleanup reused bind-based `listener_available`, conflating bind reusability with no `LISTEN` owner; `TIME_WAIT` is plausible but unproven. The approved correction leaves pre-launch bind unchanged and performs a deadline-bounded ownership probe after cleanup: a present owner yields `listener_leak`, while malformed evidence, error, timeout, or deadline exhaustion yields `listener_probe_failed`. Independent review `/private/tmp/mei-v5-listener-release-review.md` returned `APPROVED`; source SHA-256 is `232a980f5c841733e7bcd7787e03ccc659cd16b79d729fde47e62b769b016762`, test SHA-256 is `f1de3b3b2b7bcf541fa8b090ecc7b3946d1684de62daffe4062fc6ba8e36f202`, and checks passed 37 regression, 43 listener/lsof, 385 suite, lint, and whitespace.

V5 was prepared offline at `data/interim/mei-overhead-prepared-20261009-seed11-v5/manifest.json`, SHA-256 `0900a08fe8644b6b9748f4fa9db07619bc3565e1447e71685c1eafbe7982c3ee`. Independent review returned `NOT APPROVED` because its legacy v1 manifest did not bind mutable controller code; it remains `PREPARED_NOT_AUTHORIZED`, must never run, and is not scientific evidence. V6 was prepared offline at `data/interim/mei-overhead-prepared-20261010-seed11-v6/manifest.json`, SHA-256 `82b95f09babc8054a1133848ce04d4d7b7c59a30477a6c0b14675ccb878b8ca3`, remains `PREPARED_NOT_AUTHORIZED`, and must never be authorized or run: site initialization could execute `_virtualenv.pth`/`_virtualenv.py` before attestation, transitive runtime dependencies were not closed, and later controller drift also fails current attestation. The approved schema-v3 closed-runtime correction preserves exact v1/v2 compatibility, uses `-S` and `no_site` for all private Python, captures ordered no-follow base-stdlib (excluding site-packages), `.venv-mlx`, and harness `.venv` roots with path/digest/file-count/byte bindings for `.py`/`.pyc`, and rejects or strips loader-environment overrides; `/private/tmp/mei-closed-runtime-fix-review.md` approved it at SHA-256 `20798719fdaf17315d8dae365f893f07a04f7feed323fca9c3d887914d8e925e`. The approved v3 frozen-controller/actual-exit correction binds the harness root and a snapshot of the package plus both runners, uses exact `env -i`, preserves positive 130/143 across authorization/spawn/reap/cutoff/bounded publication, and requires `reaped=true`; `/private/tmp/mei-actual-exit-runner-final-review.md` approved it at SHA-256 `1f9d6e1268e14bf61efd97e7bb2856c8d103d0e16bc156a1149e9371f55a1a61` after 661 project tests and 10 independent signal probes. V7 was independently offline-attested at `data/interim/mei-overhead-prepared-20261011-seed11-v7/manifest.json` before the one authorized attempt, bound to SHA-256 `5be74556bae06154eb9af884f20ce34b6a5c01d306005db125a30f7aadee73a0`. `SOFTWARE_REVIEW_PASSED_PREPARED_NOT_AUTHORIZED` is retained only as the historical software-review/preparation-gate label; it is not V7's current status. V7 is consumed immutable `INVALID_EVIDENCE`: its lifecycle is `FAILED`, with 1 attempted and 0 completed launches, first A `STARTED_NO_BUNDLE`, and the remaining 17 `PLANNED_NOT_STARTED`. The A client staged 16 successful requests but no condition bundle, making every staged row non-promotable; the canonical aggregate is `INVALID_EVIDENCE`, so no timing promotion occurred. The protected-file ordering mismatch occurred while constructing execution evidence: a traversal-ordered inventory violated the required global lexical order. Retained lifecycle SHA-256 is `61bdf5dec7f5d4a7d56219c802d2b675cac25c35e322c6e99cec803408d94c69`; aggregate SHA-256 is `df561e5b5cf47866e2a56aa4c519f07a690484ad305bb03ee159f5f60dd51969`; outer-exit SHA-256 is `a49f8ac450bec1904863ac076a0e0369e77069a57325d997b30912ae08f59dd9`; and process-runner-exit SHA-256 is `53dfc8af96790e78c55c9b208f0b59f5541178d26153830e9e7880303d42a0c8`. Both outer and process-runner exit codes are 2; the runner was reaped and the lifecycle/outer artifacts record listener release. The approved shared-boundary ordering correction is reviewed in `/private/tmp/mei-v7-ordering-fix-review.md`, SHA-256 `96b0874d358a2cf727e3e05d85a360b0edd1118333deac697ef93d1f2972e463`; it does not repair V7. V7 must never rerun. Any future attempt requires a fresh V8 manifest and exact new authorization. At the V7 checkpoint, recorder overhead was `NOT_ASSESSED` and engine timing was `ENGINE_EVENT_DEBUG_ONLY_NOT_QUALIFIED_MAIN`.

#### V8–V10 outcome addendum — 2026-10-13

V8 and V9 are historical, consumed outcomes, not current readiness states. V8 stopped `power_unsafe` before launch: 0/18 attempted and completed, all conditions `PLANNED_NOT_STARTED`, aggregate `INVALID_EVIDENCE`. V9 completed 3/18 conditions and then stopped `occupied_listener`; its aggregate is also `INVALID_EVIDENCE`. The retained V9 bind-only probe captured neither a bind errno nor a contemporaneous owner record, so it did not prove a `LISTEN` owner and does not establish `TIME_WAIT` as the cause. The reviewed correction used for V10 sets `SO_REUSEADDR` immediately before the exact AF_INET/TCP loopback bind, matching the frozen `ThreadingHTTPServer` policy. It neither enables multi-listener behavior nor changes the fail-closed `EADDRINUSE` behavior for a genuine/foreign listener.

V10 is the accepted, configuration-pinned Mac/MLX pilot result. Its preparation manifest is `a03f2a38865756f53c3c38ea4571822bd4629791a2c1308b603d93872d7d6127`; lifecycle `bc886c05163fd6839655638f1f04b26e42359b8505966fb75c39300a19472319`; aggregate `d4d5dba803a0cc3cbcfde7bf12f3292982c3835f9d7312d52067a533b43d828b`; outer exit `5d8a307936611d9bda753d79518f7d3b5cd5511c054c7e26fa5a02fd6b77369b`; and process-runner exit `17486a545bc01db9645fb748dcadbe2e2121da487b354227b0bd6662f6bcd522`. Its lifecycle is `COMPLETE`: 18/18 launches attempted and completed, 12 `BUNDLE_PUBLISHED`, 6 `C_VALIDATED`, no retries/replacements/stop reasons, and final listener/owned-process/deadline checks safe. The aggregate is `ACCEPTED`, binds all 18 bundles and six C reports, and has complete 6/6 overlap and 6/6 queued-while-active coverage.

For mean client latency, logger C/B is `ACCEPTED` (upper 95% ratio bound 1.0079498896909722) and patch B/A is `EQUIVALENT` (90% ratio interval [0.99377900684455056, 1.0049666865634954]). For measured makespan, those values are 1.0080140888396896 and [0.9905439276278033, 1.0103502332590881]. This is the only promotion: engine timing is qualified Mac-pilot evidence for the pinned MLX/Mac configuration. It is not `QUALIFIED_MAIN`, NVIDIA/main evidence, a broad performance result, or authorization for another run.

The approved no-replace export is `results/derived/mei-v10-mlx-instrumented-v1/`: 96 complete capped-output rows (24 setup, 24 measured sequential, 48 measured burst), `timing-rows.jsonl` SHA-256 `aa8d2e4e04d77fe51d39d3a5cac152645a673f27595f52f5f580dbaa79d04194`, manifest SHA-256 `7e2f2df7bb40d76fde2fec90d5f499436505ca22fb1e85e3c7e7521bc75cd4a6`. It is auxiliary `mlx-instrumented-v1` evidence only; it is not an uncapped service/output-length law or a stationary queue result.

The exploratory residence diagnostic at `results/reports/2026-10-12-v10-engine-residence-diagnostic/` is `DIAGNOSTIC_EXECUTED` and `MODEL_CALIBRATION_UNESTABLISHED`. It audits `S_res_ms/1000`, with `x=(Lin-64)/192`; its frozen sequential log-mean form is `a+b*x` and burst form `a+b*x+c*(C-1)`. Six grouped LOBO folds train/test 20/4 sequential and 40/8 burst, yielding 456 out-of-block predictions. Primary lognormal equal-block results are sequential RMSE 0.024985973492148112 s, CRPS 0.017028212110418845 s, 90% hits 21/24; burst RMSE 0.13974973297976676 s, CRPS 0.08422197030628038 s, 90% hits 40/48. The sequential block-1 90% result is 1/4 and block-1 NLPD is 6.136303138873759, versus pooled/equal-block mean -1.0168880216737666; it blocks an adequacy/winner claim.

The cited closed-runtime review path is a transient historical artifact and is not present in the current workspace, so its reported SHA-256 cannot be reverified here. The prior independent outcome was recorded as `APPROVED` with reported review SHA-256 `20798719fdaf17315d8dae365f893f07a04f7feed323fca9c3d887914d8e925e`; current support for the correction comes from the independently attested v7 closed-runtime checks and the present tests and review artifacts.

#### Overhead-study evidence boundaries

The inner lifecycle record describes the 18 condition launches and retains their ordered stateful references, cleanup outcome and evidence digests. It is finalized before independent aggregation and cannot report the later outer exit.

The canonical aggregate independently validates retained evidence, binds the finalized lifecycle record and applies the frozen statistical decision rules. Its status is not proof that final power, listener, owned-process and deadline checks passed afterward.

The outer-exit artifact records completion after final checks and binds the preparation, lifecycle and canonical-aggregate digests without becoming an aggregate input. The actual process return still controls launch success; an earlier saved aggregate or outer-exit snapshot cannot erase a later timeout or signal.

### Mac remains not QUALIFIED_MAIN

The historical `ENGINE_EVENT_DEBUG_ONLY_NOT_QUALIFIED_MAIN` status remains correct for V1–V9 and existing Mac/WP2-A rows remain `CLIENT_ONLY`; no server/admission fields are backfilled. V10's qualified Mac-pilot timing evidence does not make Mac `QUALIFIED_MAIN`, authorize main collection, or establish NVIDIA/main qualification, calibrated service law or tails, causal concurrency, output-length/oracle-online resolution, or queue validation. It remains limited by six blocks, overlapping LOBO fits, within-burst dependence, thermal-warning unknowns, four setup rows without warm-up-stability proof, a single non-NVIDIA Mac, two inputs, synthetic task families, and sequential-before-burst time confounding; it provides no p95/p99 precision claim.

## Implemented components and actual Task 1–7 evidence

| Task | Implemented software | Verified behavior and present limit |
| --- | --- | --- |
| 1 | `engine_event_runtime.py`: immutable versioned events, epoch/identity joins, bounded 8192-record memory buffer, failure/stop accounting and exclusive end flush. | Synthetic recorder/identity/overflow/flush tests pass. No live engine emitted these records. |
| 2 | `engine_event_validation.py`: independent manifest/event/join/state/timing validation and status precedence. | Synthetic adversarial traces cover missing/duplicate IDs, ordering, cancellation, source/version mismatch, queue witnesses and arithmetic. Correct arithmetic alone does not prove hook semantics. |
| 3 | `engine_event_source.py` plus the checked MLX-LM 0.31.3 patch: exact source pins, isolated no-replace copy, provenance, frontend/enqueue/admission/token/finish/termination hooks and shutdown flush. | The installed originals are read-only inputs; tests patch temporary copies, parse patched ASTs and execute extracted code with fakes. This is not a live MLX/Metal or original-versus-patched behavior result. |
| 4 | Opt-in `X-Paper1-Request-ID` and response-ID observer in `OpenAIStreamingBackend`, disabled by default. | Default payload remains unchanged; bounded response IDs and conflicting/missing IDs are tested. Bridge data stays outside legacy schemas and `raw_metrics`. |
| 5 | Deterministic 28-attempt inventory and bounded collector with no retries/replacements, completion-order stopping and crash-recoverable client staging. | Inventory is 4 `SETUP`, 12 `SEQUENTIAL` and three drained groups of four `BURST` attempts; fake transports test dispatch/stop/recovery. The workload seed selects prompt/order only. |
| 6 | Immutable ENGINE_EVENT_DEBUG auxiliary bundle and independent offline JSON/Markdown validator reports outside raw data. | Missing artifacts remain visible and nonverified; raw checksums, source binding, joins, workload and client-only schema scope are rechecked. No legacy or client-only data are pooled with event data. |
| 7 | `mei-prepare`, `mei-collect`, `validate-engine-events` and the sole confirmed full-lifecycle launcher. | Preparation/validation/import/help paths are offline. Launcher lifecycle is exercised with fake children and owned offline workers only; live launch still requires a real approved manifest and explicit confirmation. |

Task 8 added this protocol, the README handoff and the [dated software review](../../results/reports/2026-09-26-mac-engine-event-software-review.md); its historical scope did not execute a live gate. The later, separately authorized smoke outcome is recorded above.

## Version and provenance contract

Every event and future instrumentation manifest must bind:

- `instrumentation_version=mlx-int-v1`;
- `event_semantics_version=p1-mei-events-v1`;
- `event_schema_version=paper1.mlx_engine_events.v1`;
- MLX 0.32.2, MLX Metal 0.32.2, MLX-LM 0.31.3 and Transformers 5.17.0 as actual checked runtime versions;
- immutable model revision `4f83f8f146fdf28b512a06562b671d7af4fab457`;
- original source, exact patch, patched-source, recorder, prepared-inventory and configuration digests;
- scheduler settings: single-process batchable chat path, decode concurrency 4, prompt concurrency 1, prefill step 512, prompt-cache capacity 0, temperature 0 and natural EOS;
- `logger_buffer_mode=bounded_memory_end_flush`, capacity 8192, server-instance clock domain, `time.perf_counter_ns` and recorded clock resolution.

The installed package must remain unchanged. Preparation copies and patches the exact pinned source into a fresh isolated directory and aborts on mismatch. Changing event meaning, hook boundary or membership rules requires a new semantics version; changing implementation or serialization requires corresponding implementation/schema review.

## Boundary and timing semantics

All engine-event timestamps use one server-process monotonic clock domain. UTC is metadata only; client and server absolute timestamps are never subtracted.

`FRONTEND_SUBMITTED` is recorded at host request-queue submission. `ENGINE_ENQUEUED` is recorded immediately after insertion into the engine's unprocessed queue. The modeled engine queue starts at `ENGINE_ENQUEUED`, so frontend waiting, tokenization and cache preparation are excluded from `W_engine` and retained as a separate frontend-to-engine interval.

`FIRST_ADMITTED` occurs after the complete selected group is added to the prompt batch and before its first engine work. `FIRST_TOKEN_READY` is the first concrete raw token response after existing token materialization, before control-token filtering and HTTP delivery. `GENERATION_FINISHED` is the request's terminal raw token response and finish reason. `HTTP_STREAM_FINISHED` is the successful final server stream write/flush. Rejection, cancellation, disconnect and engine exceptions use `REQUEST_TERMINATED`; success is never synthesized.

For a successfully completed request with complete evidence:

```text
W_engine = (t_admitted - t_enqueued) / 1e6
S_res    = (t_finished - t_admitted) / 1e6
T_engine = (t_finished - t_enqueued) / 1e6
```

`S_res` is logical residence after first admission under sharing and scheduling interruptions. These are host-visible logical engine-event durations, not GPU-kernel start/end times, GPU occupancy or exclusive compute time. The implementation adds no per-token MLX synchronization.

## Identity, state and sparse-step semantics

The opt-in harness ID must be unique within a run and match `[A-Za-z0-9][A-Za-z0-9._-]{0,127}`. Joins bind run/harness ID, server response ID, server-instance UUID, batch-generator epoch and engine UID. Epoch prevents UID reuse across generator restarts. Missing or ambiguous joins invalidate the relevant capability; joins are never inferred from FIFO order, timestamps or prompt text.

Client/server/engine identity is one-to-one for a successfully enqueued single-sequence attempt. Request-to-engine-step membership is intentionally many-to-many: a request can span many steps and a step can serve many requests.

`engine_step_id` increases once per outer engine step within an epoch. `admission_decision_id` increases once per actual group admission. Frontend/enqueue events outside a step carry null step IDs. Only existing boundary/state events carry step IDs, so gaps are expected. This sparse trace cannot reconstruct every batch trajectory, token batch or unlogged iteration.

Each admission decision records one post-decision snapshot shared by the whole admitted group:

- `C_adm`: deduplicated active prompt/generation UIDs, including the newly admitted group;
- `Q_adm`: UIDs still waiting after that group is removed;
- exact active, waiting and newly admitted UID lists;
- the common epoch, step and decision IDs.

These are logical resident-request and engine-queue counts, not client outstanding requests, physical GPU occupancy, token batch size or independent servers.

## Token and seed conventions

`FIRST_TOKEN_READY.raw_generation_token_count` counts raw engine-visible generated tokens and must begin at one. `GENERATION_FINISHED.raw_generation_token_count` retains the terminal raw count. In the pinned batchable MLX-LM path, control-token processing blanks token text but retains every token response, including EOS; the HTTP handler counts each yielded token. Thus this supported path requires raw count = HTTP emitted count = client completion usage, with zero count-filtered tokens. A difference is invalid, not explained by subtracting counts. Empty content does not mean zero generated tokens. Other paths need independently evidenced conventions before support.

Offline validation binds each row to its frozen input expectation (64 or 256) and output cap (32), rechecks actual input usage and completed usage, and requires a `length` engine finish to occur at the cap. Successful client/engine finish reasons must agree. Raw counts above the cap fail even after a client error; no raw count is rewritten.

Output cap 32 uses natural EOS and is not a fixed output length. The workload seed deterministically chooses prompt variants and order. No model-generation seed is introduced, because doing so would change the audited batchable MLX execution path.

## Workload, lifecycle and failure states

The proposed separately authorized smoke contains 4 setup attempts plus 24 smoke attempts: 12 sequential attempts followed by three drained groups of four concurrent attempts. It covers formatted input budgets 64/256 and both synthetic task families with output cap 32. Setup is retained but excluded from smoke acceptance and does not prove warm-up stability. No failure is retried or replaced, and concurrency/length/time limits cannot be increased after observing insufficient coverage.

The launcher applies readiness/model-load allowance 180 seconds, per-request ceiling 120 seconds, dispatched-request phase ceiling 600 seconds, total lifecycle deadline 900 seconds and at most 60 seconds of graceful cleanup inside that same total. The 900-second limit is an application-controlled lifecycle deadline across owned offline workers and canonical-report commit, not a hard-real-time guarantee against an uninterruptible local-filesystem/kernel syscall or OS scheduling.

Canonical report publication has one atomic commit point. A block before replacement cannot publish that snapshot. A snapshot atomically replaced before a later stall or signal is authoritative only for `lifecycle_outcome_at_canonical_commit`; it is not evidence of later launcher completion. Successful launcher exit additionally requires timely worker acknowledgement and no observed signal/deadline failure. Consumers must require both the canonical report and successful launcher exit; a saved `ENGINE_EVENT_SMOKE_VERIFIED` report alone is insufficient.

Stop dispatch on token mismatch or missing completed usage, response-ID bridge failure (including cross-request reuse), recorder failure, positive thermal warning, observed AC loss, explicit interruption, phase/total deadline, or three consecutive unsuccessful completions. Retain attempted, terminal and undispatched IDs separately. No automatic retry occurs. Server worker/cleanup errors flush available evidence before failing the server process; the owned server's nonzero exit prevents verified launcher success and is retained in execution evidence.

Outcome, integrity and coverage remain separate. Single-label precedence is:

1. `INVALID_EVIDENCE` for missing/ambiguous/invalid events, joins, ordering, state, source/checksum mismatch or recorder overflow;
2. `STOPPED_PARTIAL` for explicit stop/budget/interruption with undispatched work;
3. `FAILED_SMOKE` after all planned dispatch when any required attempt fails;
4. `INCONCLUSIVE_COVERAGE` when evidence is intact but required live overlap/queue coverage is absent;
5. `ENGINE_EVENT_SMOKE_VERIFIED` only when all 4 setup and 24 smoke attempts finish successfully, accounting/integrity checks pass and overlap plus queued-while-active behavior are observed.

## Artifacts and dataset separation

Server staging uses `events.jsonl`, `joins.json`, `instrumentation-manifest.json`, `execution-summary.json` and recorder health. Immutable bundle publication maps them to:

- `evidence/engine-events.jsonl`;
- `evidence/request-joins.json`;
- `evidence/instrumentation-manifest.json`;
- `evidence/execution-summary.json`;
- `evidence/recorder-health.json`;
- `evidence/preparation-manifest.json`;
- `evidence/workload.json`;
- `evidence/publication-status.json`.

The final checksummed bundle retains client rows and summarized attempted/terminal/unresolved/undispatched accounting, not the client staging records themselves. Checked recovery staging (`collection.json`, `dispatch-*.json`, `result-*.json`) remains outside the immutable bundle. JSON and Markdown validation reports live outside the raw bundle and bind its exact manifest digest and event schema. Event logs contain no prompt text, generated text, token content, secrets, headers or command lines.

Historical and new data are not pooled. Existing client-only bundles remain unchanged and keep null server/admission fields. Any catalog label for legacy data is external; no old raw bundle is rewritten. New instrumented observations cannot be combined with legacy/client-only timings as if they measured the same target.

## Safe command discovery

These commands print usage only; they do not authorize or start a live run:

```bash
.venv/bin/paper1 mei-prepare --help
.venv/bin/paper1 validate-engine-events --help
.venv/bin/python experiments/run_mlx_event_smoke.py --help
```

No executable live command is recorded here. A future live invocation may be written only at the separate checkpoint with a real reviewed manifest path and explicit authorization. There is no command that starts all pilot seeds.

## Gate

The final correction wave and 4+24 smoke are historical software/feasibility evidence only; no further live authorization follows from that smoke. The dated V8–V10 addendum above records the later, separately authorized V10 `ACCEPTED` overhead outcome. That qualified Mac-pilot result still is neither a main-experiment signature nor publication result nor Mac main-platform qualification.
