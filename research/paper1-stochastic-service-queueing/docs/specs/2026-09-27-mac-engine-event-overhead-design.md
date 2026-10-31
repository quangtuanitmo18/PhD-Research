# Mac/MLX engine-event recorder overhead — crossover design

**Date:** 2026-09-27

**Design ID:** P1-MEI-OH-01

**Status:** Architectural design approved by the researcher on 2026-09-27; implementation planning is the next gate. No overhead software, prepared manifest, live run or result is claimed by this document.

**Role:** Finite engineering-equivalence gate between the verified engine-event smoke and any separately versioned instrumented Mac pilot.

**Parent design:** [P1-MEI-01 — Mac engine-event instrumentation](2026-09-23-mac-engine-event-instrumentation-design.md)

**Binding protocol:** [Mac/MLX engine-event protocol v1](../protocols/mac-engine-events-v1.md)

**Prerequisite review:** [Mac/MLX engine-event software review](../../results/reports/2026-09-26-mac-engine-event-software-review.md)

**Scientific parent:** [Paper 1 research design](2026-09-16-paper1-research-design.md)

## 1. Objective and decision boundary

Estimate whether the v1 engine-event recorder adds more than a predeclared practically relevant amount of client-visible overhead, while separately checking that the patched-but-disabled source behaves equivalently to the original pinned MLX-LM source. The design answers two different questions:

1. **Logger overhead:** does condition C, the patched source with recording enabled, remain below the accepted overhead margin relative to condition B, the same patched source with recording disabled?
2. **Patch fidelity:** is condition B equivalent within the accepted margin to condition A, the original unmodified source?

The two comparisons cannot be collapsed. C/B alone cannot detect an effect caused by the source patch when its recorder is disabled, while B/A alone does not measure the recorder's incremental cost.

The practical margin is frozen at 5% for this engineering gate. It is a project decision, not a universal acceptable-overhead threshold and not a claim that six blocks provide a predetermined statistical power. If the finite design cannot resolve the decision, the result is `INCONCLUSIVE`; the margin, model, observations and block count are not changed after seeing the result.

Only `ACCEPTED` unlocks planning and collection of a **separate** instrumented Mac pilot under a new versioned measurement contract. Acceptance does not:

- make Mac `QUALIFIED_MAIN`;
- validate queueing assumptions, a service-time distribution or a fitted model;
- authorize an NVIDIA/vLLM experiment;
- authorize the historical 720-request Mac pilot to be repeated;
- promote setup requests or the earlier 4+24 smoke to scientific observations;
- establish negligible overhead outside the exact runtime, source, model and workload contract in this document.

Until a complete accepted run exists, telemetry overhead remains `NOT_ASSESSED` and engine-event timing remains `ENGINE_EVENT_DEBUG_ONLY_NOT_QUALIFIED_MAIN`.

## 2. Alternatives and selected architecture

Three alternatives were considered before approval:

1. **Recorder OFF versus ON only.** This is smaller, but it cannot reveal an effect of the dormant patch itself. Rejected.
2. **Three-condition, six-permutation crossover.** This independently estimates patch fidelity and incremental recorder overhead, while balancing each condition across every order position. Selected.
3. **Three conditions with twelve macro-blocks.** This may narrow uncertainty but doubles the initial budget without evidence that the smaller gate is inadequate. Deferred; it cannot be added after observing the six-block result without a new design and manifest.

The selected system has six independently testable components:

1. **Source preparer and attestor:** creates non-overlapping isolated A and patched B/C source trees from the pinned package, checks exact source/patch/runtime/model hashes and never modifies the installed package.
2. **Frozen workload builder:** produces six balanced macro-block inventories, prompt hashes, request identities, condition order and all analysis constants before live results exist.
3. **Condition lifecycle runner:** starts one fresh owned server for one condition, dispatches its exact workload, collects common client evidence, stops only its own child processes and proves listener cleanup.
4. **Condition evidence publisher:** publishes one immutable raw bundle per condition run. It never overwrites historical evidence or synthesizes engine events for A or B.
5. **Independent overhead validator/analyzer:** validates the overhead-specific 16-attempt condition schema without changing the historical v1 smoke validator, reloads all 18 bundles and the frozen manifest, checks pairing, coverage and integrity, calculates only the predeclared block estimands and confidence intervals, and writes reports outside the raw bundles.
6. **Confirmation-gated study launcher:** enforces the schedule, deadlines, cooldowns, power checks, stop rules and one-time authorization. It has no automatic retry, replacement or block-extension path.

Preparation, collection and aggregate analysis remain separate interfaces. Ordinary test discovery must not load a model, initialize Metal or start a live server.

## 3. Conditions and source isolation

All three conditions use the same Python/runtime dependency versions, model snapshot, tokenizer, serving arguments, loopback interface, client harness and frozen workload. Each condition run starts a new server process; no model process, scheduler state, prompt cache, engine buffer or clock domain is reused across conditions.

| Condition | Source tree | Recorder control | Required interpretation |
| --- | --- | --- | --- |
| A — `ORIGINAL` | Isolated byte-for-byte copy of the pinned, unmodified MLX-LM 0.31.3 source | Instrumentation patch absent; `PAPER1_MEI_ENABLED` is not used | Unmodified reference |
| B — `PATCHED_OFF` | One isolated copy of the exact reviewed patched source | `PAPER1_MEI_ENABLED=0` | Patch-fidelity control; recorder must remain inert |
| C — `PATCHED_ON` | The same patched-source bytes and provenance as B, in a separate launch | `PAPER1_MEI_ENABLED=1` | Instrumented condition |

B and C must resolve imports to source trees with identical patched-source digests. A must resolve to the attested original-source digest. A, B and C may not resolve to the installed package by accident or share a writable source tree. The launcher records the resolved module paths and hashes after process startup; a mismatch stops the study.

All conditions use the identical client implementation and HTTP/streaming path. `send_request_id_header=True` is fixed for A, B and C, and the opt-in response-ID observer follows the same code path in every condition. For a matched attempt, the exact `X-Paper1-Request-ID` bytes equal its shared pair key in all three conditions; condition, server-run and study identities remain external evidence and are not encoded into the HTTP payload. A receives and ignores the header through the original source, B receives it while instrumentation is disabled, and C uses it for the reviewed identity join.

Every environment variable whose name begins `PAPER1_MEI_` is absent from A. The complete B/C allowlist is frozen in the manifest as `PAPER1_MEI_RUN_ID`, `PAPER1_MEI_SERVER_INSTANCE_ID`, `PAPER1_MEI_ENABLED` and `PAPER1_MEI_STAGING_DIR`; unlisted `PAPER1_MEI_*` variables are forbidden. B and C differ only in the values required for their condition-run identity, server-instance identity, isolated staging directory and `PAPER1_MEI_ENABLED=0` versus `PAPER1_MEI_ENABLED=1`. All non-instrumentation client, HTTP, generation and server settings are byte-for-byte or value-for-value identical.

The protected runtime/model contract is inherited from the v1 protocol:

- MLX 0.32.2, MLX Metal 0.32.2, MLX-LM 0.31.3 and Transformers 5.17.0, verified rather than assumed;
- Qwen2.5-3B-Instruct-4bit snapshot `4f83f8f146fdf28b512a06562b671d7af4fab457`;
- single-process batchable chat path, decode concurrency 4, prompt concurrency 1, prefill step 512 and prompt-cache capacity 0;
- temperature 0, natural EOS and no request-level model-generation seed;
- loopback serving only, with no download, package upgrade, weight change, privileged sensor installation or unrelated-process termination.

Condition C must use the reviewed `mlx-int-v1`, `p1-mei-events-v1` and `paper1.mlx_engine_events.v1` tuple and the bounded-memory end-flush recorder. B must prove that its disabled path emits no enabled event stream and does not change generation settings. A has no instrumentation event contract; absent A events are expected, not missing evidence.

## 4. Counterbalanced schedule and workload

The study contains six macro-blocks in this frozen order:

```text
Block 1: A B C
Block 2: A C B
Block 3: B A C
Block 4: B C A
Block 5: C A B
Block 6: C B A
```

These are all six permutations of A, B and C. Each condition therefore appears exactly twice in each first, second and third position. Counterbalancing limits systematic order confounding; it does not prove that thermal, OS or workload drift has been eliminated.

There are 18 independent condition launches. Each launch contains 16 attempts:

- 4 retained `SETUP`/warm-up attempts, one for each input/task cell, run sequentially and excluded from all primary estimands;
- 4 measured `SEQUENTIAL` attempts, one for each cell, drained one at a time;
- 2 measured `BURST` groups of 4 attempts, each burst containing one request from every cell and fully drained before the next burst or lifecycle phase.

The four cells are the Cartesian product:

```text
input tokens: 64, 256
task family:  SUMMARIZE_NOTES, LIST_PROPERTIES
```

Every request uses maximum output length 32, natural EOS, temperature 0 and no generation seed. Output cap 32 is not fixed output length. The workload seed is an inventory/order seed only and must be frozen in the prepared manifest; it is never sent to MLX as a generation seed.

For each macro-block, A, B and C receive identical prompt text hashes, cell assignments, setup/measured labels, sequential/burst grouping, within-group order, output cap and request settings. The shared pair key is the identical request-header value across the matched A/B/C attempts; condition-specific identity is retained only in external condition-run evidence. A block may use different pre-frozen prompt variants from another block, but no prompt, ordering decision or inclusion rule may change after the first live launch.

The exact totals are:

| Unit | Launches | Setup attempts | Measured attempts | All attempts |
| --- | ---: | ---: | ---: | ---: |
| One condition run | 1 | 4 | 12 | 16 |
| One macro-block | 3 | 12 | 36 | 48 |
| One condition label across six blocks | 6 | 24 | 72 | 96 |
| Complete study | 18 | 72 | 216 | 288 |

No failed, timed-out, cancelled or token-mismatched attempt is retried or replaced. No extra block can be appended to narrow an interval after results are inspected.

## 5. Common measurements and pairing validity

The primary analysis uses only measurements with identical meaning in A, B and C. Engine-event durations such as `W_engine`, `S_res` and `T_engine` are unavailable in A/B and therefore cannot be overhead endpoints.

The common client boundary is frozen as follows; both endpoints of an attempt use `time.perf_counter_ns()` in the same client process and monotonic clock domain:

- `client_send_ns` is captured immediately before stream/request creation;
- `client_received_ns` is captured immediately after complete stream exhaustion and response finalization;
- `T_ms = (client_received_ns - client_send_ns) / 1e6`.

Both timestamp fields must be positive Python integers with `client_received_ns > client_send_ns`; derived durations and block metrics must be positive and finite. Task/future creation time, staging reads/writes, UTC timestamps, first-byte/first-content timestamps and planned-list position are not endpoints for either primary metric. They may be retained as secondary diagnostics but never substituted into the gate.

For condition `k` in macro-block `j`, define two primary block metrics from the 12 measured attempts only:

1. **Mean client response latency**

   \[
   \bar{T}_{j,k}=\frac{1}{12}\sum_{i=1}^{12}T_{j,k,i},
   \]

   where `T` is the frozen `T_ms` above for the matched measured attempt.

2. **Measured-workload makespan**

   \[
   M_{j,k}=\frac{
   \max_{i\in\{1,\ldots,12\}}(client\_received\_ns_{j,k,i})
   -\min_{i\in\{1,\ldots,12\}}(client\_send\_ns_{j,k,i})
   }{10^9},
   \]

   in seconds, from the minimum measured send timestamp through the maximum measured receive timestamp. “Last” always means the maximum `client_received_ns` over the 12 measured attempts, never the last entry in a planned list or completion array. The interval includes the prescribed sequential and burst drains but excludes setup, server startup, cleanup and cooldown.

Derived throughput is `12 / M_{j,k}`. Because it is the exact reciprocal of makespan, it is reported for interpretation but is not a third independently tested endpoint. The gate is evaluated on latency and makespan, for which a ratio above one consistently means slower performance.

Pairing is valid only when every matched A/B/C attempt has:

- the same prompt hash, full formatted input-token count, cell, phase, burst group, output cap and request settings;
- successful completion with present client timing and usage;
- identical observed input-token count and output-token count across A/B/C;
- an exactly equal canonical client finish reason across A/B/C: either all three are `stop` or all three are `length`;
- the expected batchable serving path and no generation seed;
- no stale, duplicate, orphan or condition-swapped row.

The v1 overhead contract defines no finish-reason aliases. A missing reason, any other reason or any A/B/C mismatch yields `INVALID_EVIDENCE`; an alias is permitted only in a future contract whose complete mapping was frozen in its manifest before collection. Generated text is not needed by the aggregate analysis and is not used to repair pairing. If matched token work or finish behavior differs, the study is invalid rather than normalized per token, censored or selectively discarded.

Setup attempts, per-request median/p95, startup time, individual burst summaries, engine-event durations, token summaries and environment diagnostics are secondary. They may explain a result or expose invalid evidence, but they cannot make the gate pass.

## 6. Estimands and confidence intervals

Let `X` denote either primary metric, mean client response latency or measured-workload makespan. Every A/B/C block metric must first pass a positive-finite check. For each of the six macro-blocks, calculate the paired natural-log ratios (`log` means `math.log`, base `e`):

\[
d^{CB}_{j,X}=\log\left(\frac{X_{j,C}}{X_{j,B}}\right),
\qquad
d^{BA}_{j,X}=\log\left(\frac{X_{j,B}}{X_{j,A}}\right).
\]

The two point estimates are the geometric means of their paired block ratios:

\[
\widehat{R}^{CB}_{X}=\exp(\bar d^{CB}_X),
\qquad
\widehat{R}^{BA}_{X}=\exp(\bar d^{BA}_X),
\]

where uncertainty is computed across the six macro-block ratios, not across 72 request rows as if they were IID replicates. With `n=6`, `s_d` is `statistics.stdev` of the six log ratios, hence the sample standard deviation with divisor `n-1=5`. The implementation freezes:

```text
T_CRITICAL_0_95_DF5 = 2.0150483733330233
```

No SciPy or new statistics dependency is introduced, and no runtime quantile lookup may change this constant.

For logger overhead C/B, the one-sided 95% upper confidence bound is:

\[
U^{CB}_{95,X}=\exp\left(
\bar d^{CB}_X+2.0150483733330233\frac{s^{CB}_{d,X}}{\sqrt{6}}
\right).
\]

The corresponding lower bound used only to distinguish clear rejection from unresolved evidence is:

\[
L^{CB}_{95,X}=\exp\left(
\bar d^{CB}_X-2.0150483733330233\frac{s^{CB}_{d,X}}{\sqrt{6}}
\right).
\]

For patch fidelity B/A, use the two-sided 90% interval:

\[
[L^{BA}_{90,X},U^{BA}_{90,X}]
=\exp\left(
\bar d^{BA}_X\pm 2.0150483733330233\frac{s^{BA}_{d,X}}{\sqrt{6}}
\right).
\]

This is a predeclared paired t interval on block-level log ratios. It assumes the six block log ratios are approximately independent and normally distributed. Counterbalancing reduces a specific order imbalance but proves neither independence nor normality. With `n=6`, the result is an exact-contract engineering gate for this workload and machine state, not a general precision, power or distributional claim.

All calculations and gate comparisons use unrounded IEEE-754 double-precision values. Every input to division, natural log, mean, sample standard deviation and exponentiation, and every calculated output, must pass `math.isfinite`; ratios and log inputs must also be strictly positive. Analytical JSON serializes each calculated floating-point value as deterministic round-trip decimal text using `format(value, '.17g')`. Human-facing tables may show rounded values, but those strings are never parsed back or used for a decision.

All six raw block ratios must be reported. No request-level bootstrap, outlier deletion, normality-triggered method switch, block reweighting or data-dependent transformation is allowed. The small `n=6` is handled by an explicit `INCONCLUSIVE` outcome when intervals are too wide; the design does not claim precision in advance.

The 90% equivalence interval corresponds to two one-sided 5% tests for the frozen equivalence region. [NIST TN 2106](https://www.nist.gov/publications/comparing-instruments) motivates predeclaring an indifference region and using equivalence/TOST logic rather than interpreting failure to find a difference as equivalence. The [NIST paired ratio reference](https://itl.nist.gov/div898/software/dataplot/refman1/auxillar/ratimean.htm) supplies methodological context for ratio confidence intervals and log-scale treatment; this project nevertheless predeclares the block-log-ratio estimator above rather than claiming every NIST ratio-of-means assumption applies unchanged.

The two primary metrics each use their stated interval and both must pass. No familywise 95% coverage claim is made across the pair. The design's all-endpoints pass rule is part of the engineering gate, not a post-hoc multiplicity correction.

### 6.1 Overhead-condition validation and C coverage

The historical v1 smoke validator, schema, 4+24 accounting and status meanings remain unchanged. The overhead study must not call that smoke validator with different expected counts or relax its invariants. Implement either:

- a separate `paper1.mlx_engine_overhead_condition.v1` validator/schema that reuses the reviewed event/identity/timing/recorder invariants; or
- generic invariant functions extracted behind adapters that preserve the historical smoke validator's public inputs, outputs and accounting exactly.

Every C condition run must validate exactly 16 attempts: 4 retained setup plus 12 measured, with no retry, replacement, missing, duplicate or extra row. All six C runs require valid source, event, join, identity, timing, recorder, token and checksum evidence. Failure in any of those invariants is `INVALID_EVIDENCE`.

Coverage is a separate acceptance qualifier rather than an evidence-integrity rule. Count the C runs whose independently validated report has `observed_overlap=true`, and separately count those with `queued_while_active=true`. `COVERAGE_SUFFICIENT` requires each count to be at least 5 of 6; the qualifying sets need not be identical. A lower count does not corrupt otherwise valid evidence, but it blocks `ACCEPTED` and forces at most `INCONCLUSIVE` unless a higher-precedence `INVALID_EVIDENCE` or `REJECTED` rule applies.

## 7. Decision rules and status precedence

For each primary metric `X`:

- **Logger acceptable for X:** `U_C/B(95%, one-sided) < 1.05`.
- **Logger rejected for X:** `L_C/B(95%, one-sided) >= 1.05`.
- **Logger unresolved for X:** neither rule above holds.
- **Patch equivalent for X:** the full two-sided 90% B/A interval lies within `[0.95, 1.05]`, including the endpoints.
- **Patch rejected for X:** the full interval lies below the region (`U_B/A < 0.95`) or above it (`L_B/A > 1.05`). A material speedup still fails patch fidelity because the purpose is equivalence, not optimization.
- **Patch unresolved for X:** neither equivalence nor rejection is established.

The single study status uses this strict precedence:

| Precedence | Status | Exact rule |
| ---: | --- | --- |
| 1 | `INVALID_EVIDENCE` | Any mandatory integrity, completeness, provenance, environment, lifecycle or pairing rule fails. No statistical gate result is issued. |
| 2 | `REJECTED` | Evidence is valid and complete, and at least one primary metric clearly rejects either logger overhead or patch fidelity under the rules above. |
| 3 | `INCONCLUSIVE` | Evidence is valid and complete, no metric meets a rejection rule, but either `COVERAGE_SUFFICIENT` is false or all four required statistical acceptance statements (C/B and B/A for both primary metrics) are not established. |
| 4 | `ACCEPTED` | Evidence is valid and complete, `COVERAGE_SUFFICIENT` is true, and for both latency and makespan the C/B upper bound is below 1.05 and the B/A 90% interval lies entirely within `[0.95,1.05]`. |

A point estimate inside the margin is not sufficient. Likewise, failure to reject a difference is not equivalence. Secondary metrics cannot override this table.

## 8. Integrity and environment gate

Statistical analysis is eligible only if all of the following hold:

- all 18 intended server launches, 72 setup attempts and 216 measured attempts reach a retained terminal record, for exactly 288 attempts and no retry/replacement;
- the schedule uses each of the six frozen permutations once and exactly once;
- source paths, original/patched hashes, patch digest, recorder digest, runtime versions, model snapshot, tokenizer, server settings and workload digests match the finalized manifest;
- B and C use identical patched-source bytes, with `PAPER1_MEI_ENABLED=0` and `1` respectively; A uses the pinned unmodified bytes;
- A has no `PAPER1_MEI_*` environment variables; B/C have exactly the frozen allowlist and differ only in the permitted condition/run/staging identities and enabled flag;
- all A/B/C attempts use the same client/HTTP/observer path, `send_request_id_header=True` and the exact shared pair-key header bytes specified in Section 3;
- every request has valid positive same-clock `client_send_ns` and `client_received_ns`, positive finite duration, exact input-token expectation, output cap and usage;
- every setup and measured A/B/C triple satisfies the pairing, token and exact canonical finish-reason rules in Section 5;
- all six C launches pass the separate overhead-condition source, event, identity, timing, recorder and checksum validation with exact 16/4/12 accounting; A/B do not fabricate engine-event evidence;
- no required row or artifact is missing, duplicated, stale, condition-swapped, outside its run root or modified after publication;
- every condition raw bundle and aggregate input passes checksum verification;
- AC power is observed, low-power mode is false and no positive thermal/performance warning is observed at required checks;
- every owned server/client/worker exits within budget, only owned processes are signaled, the listener is released and no port/process leak remains.

Unavailable thermal information is recorded as `null`/unknown with the exact failed capture and bounded sampling history. It may not be rewritten as `false`, described as nominal or treated as proof that throttling was absent. Under the existing Mac policy, an unknown direct thermal value may proceed only while AC is positively observed, low-power mode is false and no positive OS warning is present. The limitation remains in the final report.

An observed AC loss, enabled low-power mode, positive warning, integrity failure, mismatch or incomplete study yields `INVALID_EVIDENCE`. Partial observations remain engineering diagnostics but do not enter the six-block estimator.

The overlap/queue threshold is not part of this invalidity list. When all six C launches are valid but either `observed_overlap` or `queued_while_active` occurs in fewer than five C launches, evidence remains analyzable and `COVERAGE_SUFFICIENT=false`; under Section 7 the final result can be `REJECTED` or `INCONCLUSIVE`, never `ACCEPTED`.

## 9. Deadlines, cooldown and failure lifecycle

All deadlines use monotonic clocks. The frozen limits are:

| Scope | Limit |
| --- | ---: |
| One request | 60 seconds |
| One complete condition lifecycle | 240 seconds |
| Owned graceful cleanup within that lifecycle | 30 seconds maximum |
| Cooldown between consecutive condition launches | exactly 30 seconds |
| Entire 18-launch study, validation and canonical aggregate commit | 3,600 seconds |

The condition deadline covers server start/readiness, four setup attempts, twelve measured attempts, evidence flush, shutdown and cleanup. The cleanup allowance is inside, not after, the 240-second condition budget. Each wait is clipped by the remaining condition and study time, so a 60-second request allowance never extends a condition or the study. The study deadline includes all 17 planned cooldown intervals and is authoritative over remaining condition budgets. These are application-controlled bounds, not hard-real-time guarantees against an uninterruptible OS/filesystem/kernel call and not a promise that the study will finish successfully within the cap.

After each successful condition cleanup, wait the full 30-second cooldown, then capture a fresh AC/low-power/warning check before the next server starts. Capture power state before and after each condition and at a nominal 30-second interval while it runs. Sampling does not prove continuous AC or absence of throttling.

Any request failure, timeout, token/finish mismatch, child-process failure, recorder failure, source or manifest mismatch, power violation, explicit interruption or deadline exhaustion stops all new dispatch. Outstanding owned work is cancelled or drained within the remaining cleanup budget; available logs, terminal outcomes, undispatched inventory and failure reasons are retained. The launcher never:

- retries or replaces the failed attempt;
- substitutes a new port or source tree after a mismatch;
- continues later conditions to fill missing pairs;
- adds a seventh block;
- kills a pre-existing listener or unrelated process;
- changes a threshold or deadline after failure.

An occupied configured port is a preflight failure and is preserved. A saved report snapshot alone is not successful completion: acceptance requires both an `ACCEPTED` canonical aggregate report and successful launcher exit after cleanup and final power/process checks.

## 10. Manifest and evidence contract

Before any result is observed, preparation freezes a non-overwriting, content-addressed manifest containing:

- design/protocol/implementation/schema versions and approved phase;
- study ID, all 18 condition-run IDs, macro-block order and condition positions;
- every request/pair ID, prompt reference/hash, cell, phase, group and dispatch order;
- all source/runtime/model/tokenizer/server/patch/recorder paths and digests;
- the exact A/B/C `PAPER1_MEI_*` absence/allowlist, common HTTP/header/observer controls and resolved-path expectations;
- the exact client timestamp boundaries, both primary metric definitions, formulas, 5% margins, confidence levels, `n=6` block unit, fixed t critical value, float serialization and status precedence;
- the separate overhead-condition schema plus the 5-of-6 overlap and queue-coverage thresholds;
- all request/condition/cleanup/cooldown/study deadlines and stop rules;
- expected artifact roots, environment evidence and live authorization binding.

The final authorized manifest must exist before the first server launch and becomes immutable at that point. Authorization is either a separate attestation bound to its digest or a newly finalized non-overwriting manifest; an already-started study manifest is never edited. Preparation alone remains `PREPARED_NOT_AUTHORIZED` and cannot start a model.

Each condition run publishes an immutable raw bundle. At minimum, the evidence model retains:

### Per request

- study, block and condition-run identity outside the HTTP payload, plus the shared pair key used as the identical request-header bytes;
- setup/measured phase, sequential/burst mode, burst group, cell and frozen prompt hash;
- positive integer `client_send_ns` and `client_received_ns` from the frozen same-process monotonic boundaries, plus derived `T_ms`;
- terminal status, response identity from the common observer, observed input/output usage and exact canonical `stop` or `length` finish reason;
- timeout/cancellation/error and attempted/terminal/undispatched classification;
- for C only, references to the separately validated engine-event and join evidence.

### Per condition run

- condition label/order position, resolved source path and complete source/runtime/model controls;
- logger presence/state, server instance and process identities;
- planned/attempted/terminal/failed/undispatched counts;
- setup exclusion, 12-request mean latency, measured makespan and reciprocal throughput;
- for C, exact overhead-validator status plus `observed_overlap` and `queued_while_active`;
- power samples, lifecycle timestamps, exit/cleanup/listener outcomes and bundle checksum manifest.

### Aggregate report

- exact finalized-manifest and 18 raw-bundle digests;
- the six raw C/B and B/A block ratios for each primary metric;
- point estimates, stated confidence bounds and every intermediate block metric needed to recompute them, serialized as finite round-trip decimal text with `.17g`;
- integrity results, both C coverage counts/qualifier, status-rule trace, single final status and bounded limitations;
- launcher exit outcome and confirmation that no retry/replacement/extra block occurred.

Raw condition bundles live under condition-specific immutable directories. JSON/Markdown aggregate reports and any tables/figures live outside all raw directories and bind their digests. Recoverable staging remains visibly separate from evidence. Publication is atomic and refuses overwrite, path escape and symlink substitution. Historical raw bundles, installed MLX source and the earlier smoke remain read-only.

## 11. Testing, review and authorization gates

Implementation may begin only from a separate reviewed plan. The minimum gates are:

1. **Specification review:** verify totals, formulas, status precedence, deadlines, relative links and all non-goals; no unresolved placeholders.
2. **Test-first software work:** tests must fail before implementing the schedule builder, source isolation, launcher lifecycle, evidence publication, aggregate estimator and status logic.
3. **Pure unit/property tests:** cover all six permutations, exact 18/72/216/288 accounting, paired inventories, setup exclusion, frozen send/receive boundaries, max/min makespan, natural-log formulas, sample-SD divisor, fixed t critical value, finite/positive guards, `.17g` output, status precedence, incomplete/mismatched evidence, strict C/B threshold and inclusive B/A equivalence bounds.
4. **HTTP/control parity tests:** prove all conditions use the same client and response-observer path with `send_request_id_header=True`, identical pair-key header bytes, external condition identity, no A instrumentation variables and the exact B/C environment allowlist.
5. **Validator/coverage tests:** prove the historical smoke validator remains unchanged; cover the overhead schema's exact 16/4/12 C accounting, six valid C bundles, both 5-of-6 boundaries and the rule that insufficient coverage is noninvalid but cannot be accepted.
6. **Adversarial lifecycle tests:** use fake children and clocks to cover occupied ports, wrong imports/hashes, stale manifests, finish-reason missing/mismatch/unsupported values, AC loss, low-power mode, positive/unknown thermal evidence, request/condition/overall deadlines, cleanup failure, interruption, partial retention and prohibition of retry/extra blocks.
7. **Source-path review:** independently inspect that A is unmodified, B/C bytes are identical, OFF is inert, ON uses the reviewed hook semantics and no condition changes generation or synchronization behavior.
8. **Evidence/analysis review:** independently recompute the block metrics and intervals from synthetic fixtures; verify raw immutability, checksums and aggregate-report binding.
9. **Full project verification:** run focused tests, the complete existing suite, Ruff, whitespace/conflict checks, protected-source/config/data hashes and local-link validation. Refresh the repository graph after actual code changes as required by the repository instructions.
10. **Software review gate:** an implementer and an independent reviewer must agree that code, exact source paths, fake-process lifecycle and formulas satisfy this spec. Passing tests alone are insufficient.
11. **Prepared-manifest gate:** generate and inspect the exact immutable workload/source/environment manifest without starting a model.
12. **Separate live-authorization gate:** only after software/source review passes may the exact live command be written and authorized. Approval of this design does not itself authorize 288 live attempts.
13. **Post-run independent validation:** require valid raw evidence, the canonical status and successful launcher exit. No result is promoted by the launcher alone.

Exact executable commands belong in the implementation plan and, for the live command, only in the final reviewed authorization checkpoint with real manifest paths. This design intentionally records no live invocation.

## 12. Deliverables

A completed implementation package must eventually provide:

1. the implementation plan and requirement-to-test traceability table;
2. versioned source/workload preparation and strict source attestation;
3. the three-condition launcher with counterbalanced scheduling, bounded lifecycle and owned cleanup;
4. immutable per-condition raw bundles plus checksums;
5. an independent aggregate validator/analyzer implementing the exact block-log-ratio rules;
6. machine-readable and Markdown reports with full status-rule trace;
7. a software/source review record and protected-artifact audit;
8. one finalized prepared manifest for researcher review;
9. if separately authorized, the retained live evidence and independent post-run review;
10. if and only if the result is `ACCEPTED`, a new proposal for the separately versioned instrumented Mac pilot.

## 13. Explicit non-goals

This design does not:

- alter the event boundary, identity, state or sparse-step semantics of `p1-mei-events-v1`;
- add a background flush worker, full iteration trace, per-token synchronization or GPU-kernel timing;
- fit `F_S`, estimate queue waiting, validate M/G/1 or continuous-batching simulation, or calculate deadline reliability;
- make p95, p99, startup time or token throughput a gate endpoint;
- infer thermal stability from missing sensors or sampled warnings;
- establish representativeness of the two synthetic task families;
- modify the installed MLX package, model weights, historical raw bundles or previous reports;
- pool the previous smoke, client-only Mac pilot or setup attempts into the six-block analysis;
- authorize any main experiment, NVIDIA access or publication claim.

## 14. Current status and prior-smoke separation

The prerequisite live smoke `mei-a45f89a41dc5495ab4654076fdc79474` contains four setup and 24 smoke attempts and is recorded as `ENGINE_EVENT_SMOKE_VERIFIED`. It establishes bounded instrumentation feasibility and event coverage only. Those 28 attempts were not generated under this crossover design, have no A/B controls and are never pooled, relabeled, treated as a seventh block or used to tune the 5% margin.

**Current status:** this architectural design is approved and written. The overhead study itself remains `NOT_ASSESSED`. No implementation plan, overhead-specific software, immutable prepared manifest, 288-attempt live execution or acceptance result is claimed here.

## 15. Methodological references

- Yen, Leber and Pibida, [Comparing Instruments, NIST Technical Note 2106](https://www.nist.gov/publications/comparing-instruments): equivalence testing, indifference regions and TOST framing.
- NIST/SEMATECH, [Ratio of Means Confidence Interval](https://itl.nist.gov/div898/software/dataplot/refman1/auxillar/ratimean.htm): paired ratio and log-ratio confidence-interval context.
- Bulej et al., [Duet Benchmarking: Improving Measurement Accuracy in the Cloud](https://research.spec.org/icpe_proceedings/2020/proceedings/p100.pdf): paired performance-ratio motivation under shared disturbance. The present design is a sequential counterbalanced crossover, not a claim to implement concurrent duet execution.
- Abedi and Brecht, [Conducting Repeatable Experiments in Highly Variable Cloud Computing Environments](https://research.spec.org/icpe_proceedings/2017/proceedings/p287.pdf): interleaving and randomized/counterbalanced ordering motivation. These methods reduce specific order risks but do not prove drift removal in this Mac study.
