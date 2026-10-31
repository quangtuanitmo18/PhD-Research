# Mac Engine-Event Instrumentation Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (- [ ]) syntax for tracking.

**Goal:** Build an isolated, opt-in MLX event recorder and an independently validated, bounded smoke workflow without changing historical evidence or promoting Mac to the scientific main platform.

**Architecture:** Patch a hash-verified research copy of MLX-LM, keeping the installed engine unchanged. A standard-library-only recorder emits sparse request/admission events; a harness-side ID bridge joins client records to those events. The launcher collects both processes' evidence before immutable publication, and a separate offline validator issues engineering-only results.

**Tech Stack:** Existing Python 3.12 harness, standard library, existing PyArrow/Pydantic/OpenAI client, pytest and Ruff; existing MLX-LM 0.31.3 / MLX 0.32.2 runtime for the isolated server. No new production dependency.

**Spec:** [P1-MEI-01 revision 2](../specs/2026-09-23-mac-engine-event-instrumentation-design.md).
Spec SHA-256 at planning: 1bb3208dc9effe1043ef800d664164ad6d7d7b1fda73f53b7090973855825dfc.
**Plan date:** 2026-09-23.
**Plan status:** Written for review; all task checkboxes are deliberately unchecked.

## Global Constraints

- Work in /Users/quangtuan/Workspace/University/PhD/.worktrees/paper1-wp0-wp1/research/paper1-stochastic-service-queueing on codex/paper1-wp0-wp1. Preserve dirty/untracked user work.
- All paths and commands below are relative to that project unless explicitly absolute.
- No stage, commit, merge, push or worktree relocation. This overrides skill examples that request commits.
- Preserve configs/protocol-v1.toml SHA-256 34fcbdb333fd5b1bb4eeeb62e702931a1bb250c9bb68d5e5373408a2e6dff1c0 and configs/wp2a-mac-pilot-v1.toml SHA-256 1c7c6d6991c0af5529b6d7c704673084f576712ba3458db66621b9d339b282cc.
- Preserve raw data, prepared banks, installed .venv-mlx package, weights and historical reports. Never add files to a finalized raw bundle.
- Model revision 4f83f8f146fdf28b512a06562b671d7af4fab457; natural EOS; temperature 0; no model-generation seed; prompt cache 0; decode concurrency 4; prompt concurrency 1; prefill step 512.
- Versions: instrumentation_version=mlx-int-v1; event_semantics_version=p1-mei-events-v1; event_schema_version=paper1.mlx_engine_events.v1. Unknown/incompatible versions cannot qualify.
- Logger: bounded_memory_end_flush, capacity 8192 events; no per-token disk writes, background writer, generated content or full iteration trace.
- All engine duration endpoints use the same server-instance monotonic clock. Preserve separate frontend and client intervals.
- Existing Parquet server/admission fields remain null and qualification CLIENT_ONLY. New engine evidence is in checksummed auxiliary artifacts with derived reports outside raw bundles.
- Tests and source review come before live dispatch. This plan's software tasks do not authorize smoke, overhead experiments or the 720-request pilot.
- Smoke design only: 4 setup + 24 smoke attempts, maximum 4 outstanding; request timeout 120 s, setup/dispatch/drain 600 s, readiness 180 s, cleanup 60 s, launcher ceiling 900 s.
- Power checks nominally every 30 s and pre/post; stop on observed AC loss or positive thermal warning. Missing thermal information stays unknown.
- Stop immediately on token mismatch/missing completed usage, recorder failure, user interruption, budget exhaustion, or three consecutive failures in client completion-event order; no replacement/retry.
- Smoke statuses: INVALID_EVIDENCE > STOPPED_PARTIAL > FAILED_SMOKE > INCONCLUSIVE_COVERAGE > ENGINE_EVENT_SMOKE_VERIFIED. Retain component statuses and reasons.
- Overhead remains NOT_ASSESSED. Its finite schedule, metrics, thresholds and uncertainty method require a separate approved manifest before that experiment.
- Main-platform qualification, statistical fitting, queue simulators and forced-output capability remain out of scope.

## Current implementation facts

Read these existing files before implementing the dependent task:

- src/paper1/backends/openai_stream.py: generate, _create_stream and _final_metadata. The client currently stores its own request ID, timestamps first nonempty content, and reads only final-chunk usage/metrics.
- src/paper1/runner.py: run_open_loop and normalization. It takes one workload_cell_id per call; do not call it on a mixed-cell burst and silently assign every row the same cell. It returns rows, not a finalized bundle.
- src/paper1/storage.py: write_run_bundle(..., artifacts=...) supports immutable checksummed auxiliary artifacts.
- src/paper1/pilot.py and experiments/run_wp2a_smoke.sh: examples of existing accounting/owned-process cleanup, not launchers to reuse unchanged. The new server log must be flushed before publication.
- src/paper1/tokenization.py: reuse exact chat token counting and fit_prompt_to_token_budget.
- src/paper1/records.py / arrow_schemas.py / telemetry.py / readiness.py: scientific qualification/schema contracts are not broadened by this plan.
- Installed source under .venv-mlx/lib/python3.12/site-packages/mlx_lm: server.py and generate.py. Read complete affected functions before generating the patch.
- GenerationBatch._step already calls mx.eval on current tokens and converts them to a Python list. Hook the request-visible result in GenerationBatch.next; do not add a GPU synchronize or measure only after the outer BatchGenerator.next returns.

## File map and dependency order

| Task | Files | Responsibility |
| --- | --- | --- |
| 1 | src/paper1/engine_event_runtime.py; tests/test_engine_event_runtime.py | Standard-library event schema, version constants, bounded recorder and ID registry |
| 2 | src/paper1/engine_event_validation.py; tests/engine_event_fixtures.py; tests/test_engine_event_validation.py | Pure identity/lifecycle/state validation and engine-duration derivation |
| 3 | experiments/patches/mlx-lm-0.31.3-engine-events.patch; src/paper1/engine_event_source.py; tests/test_engine_event_source.py; tests/test_engine_event_hooks.py | Exact-source isolated copy and minimal source hooks |
| 4 | src/paper1/backends/openai_stream.py; tests/fakes.py; tests/backends/test_openai_stream.py | Opt-in request header and response-ID observation without schema change |
| 5 | src/paper1/engine_event_workload.py; src/paper1/engine_event_smoke.py; tests/test_engine_event_smoke.py | New prompt inventory and bounded 28-attempt client collection |
| 6 | src/paper1/engine_event_artifacts.py; tests/test_engine_event_artifacts.py | Collect flushed evidence, publish immutable bundle, offline report |
| 7 | src/paper1/engine_event_commands.py; src/paper1/cli.py; experiments/run_mlx_event_smoke.py; tests/test_engine_event_commands.py; tests/test_engine_event_launcher.py | Preparation/validation CLI, owned-server lifecycle, deferred live authorization |
| 8 | README.md; docs/protocols/mac-engine-events-v1.md; results/reports/ new software-review report | Final review, reproducibility and user handoff |

Dependency chain: 1 -> 2; 1 -> 3; 4 and 5 depend on 1; 6 depends on 2/5; 7 depends on 3/4/5/6; 8 follows all software tasks. Task-scoped independent review is required at each checkpoint; do not dispatch parallel implementers into the same shared files.

The files in the map are planned, not already present. Do not create empty scaffolding for all tasks at once.

## Common execution and review discipline

Before Task 1, record git status, verify the spec digest and protected hashes, and run the existing suite once. Capture a checksum inventory for existing src/tests/configs and historical evidence outside raw bundles. Record exact baseline output; the historical 445-pass result is not a fresh check.

Every task follows RED -> minimal implementation -> GREEN -> task-scoped review. Review changes against a before-task snapshot when uncommitted prior changes share a file. Do not use the aggregate git diff as if it were entirely this task's work.

The commands use the existing harness environment:

~~~bash
PYTHONDONTWRITEBYTECODE=1 .venv/bin/pytest -q -p no:cacheprovider
.venv/bin/ruff check --no-cache src tests experiments
git diff --check
~~~

Pure tests must not import MLX or initialize Metal. Later source-hook tests execute extracted patched methods with fakes, not a real model. A model/server process must never be started by ordinary test discovery. After actual repository code edits, run graphify update . from the worktree root per AGENTS.md, and report graph-update failures separately from code/test results.

---

### Task 1: Standard-library event contract and bounded recorder

**Files:** Create src/paper1/engine_event_runtime.py and tests/test_engine_event_runtime.py.

**Interfaces:**

- Constants INSTRUMENTATION_VERSION, EVENT_SEMANTICS_VERSION, EVENT_SCHEMA_VERSION, BUFFER_CAPACITY=8192.
- EngineEvent: immutable dataclass with version tuple, run_id, server_instance_id, producer_id, producer_seq, timestamp_ns, event kind, attempt_id, optional server_request_id, optional epoch/engine_uid/engine_step_id/admission_decision_id and a strictly validated immutable payload.
- EventRecorder(run_id: str, server_instance_id: str, *, enabled: bool, clock_ns: Callable[[], int], capacity: int=8192).
- record(kind: str, *, producer_id: str, attempt_id: str | None=None, server_request_id: str | None=None, epoch: int | None=None, engine_uid: int | None=None, engine_step_id: int | None=None, admission_decision_id: int | None=None, payload: Mapping[str, object] | None=None) -> bool.
- register_attempt(header_values: Sequence[str], server_request_id: str | None) -> str; bind_server(attempt_id: str, server_request_id: str) -> None; bind_engine(attempt_id: str, epoch: int, engine_uid: int) -> None.
- new_epoch() -> int; begin_step(epoch: int) -> int; next_admission_decision(epoch: int) -> int; snapshot() -> tuple[EngineEvent, ...]; health() -> dict[str, object]; flush(staging_dir: Path) -> None.
- InvalidRequestIdentity(ValueError): carries internal attempt_id and reason without storing invalid header contents.
- Module-local configure_runtime(run_id, server_instance_id, enabled, staging_dir) initializes the recorder before worker threads; get_runtime() returns it or None. Copy this standalone module into the isolated package as mlx_lm/_paper1_events.py, not a module importing the harness dependency tree.

- [ ] **Step 1 — Write failing contract/recorder tests.**

~~~python
from paper1.engine_event_runtime import EventRecorder

def test_capacity_failure_is_visible_and_does_not_overwrite():
    rec = EventRecorder("run-1", "server-1", enabled=True,
                        clock_ns=lambda: 100, capacity=2)
    assert rec.record("FRONTEND_SUBMITTED", producer_id="http-1", attempt_id="a")
    assert rec.record("FRONTEND_SUBMITTED", producer_id="http-2", attempt_id="b")
    assert not rec.record("FRONTEND_SUBMITTED", producer_id="http-3", attempt_id="c")
    assert len(rec.snapshot()) == 2
    assert rec.health()["overflow_count"] == 1
    assert rec.health()["stop_requested"] is True
~~~

Also test exact version fields, duplicate/missing/invalid headers, 128-character boundary, UID reuse allowed only in a new epoch, immutable payload snapshots, boolean-as-integer rejection, negative/nonfinite timestamps, unknown fields, no generated text/header storage, disabled recorder no events, exclusive flush and retained failure state.

- [ ] **Step 2 — Run RED.**

~~~bash
PYTHONDONTWRITEBYTECODE=1 .venv/bin/pytest tests/test_engine_event_runtime.py -q -p no:cacheprovider
~~~

Expected: the missing module/contract fails. Do not create production code before recording the failure.

- [ ] **Step 3 — Implement the bounded synchronous-memory recorder.**

Use dataclasses, threading.Lock and standard-library JSON only. Capture the event timestamp at the hook boundary before the brief append lock; producer sequence numbers reflect producer order, not a fabricated global cross-thread chronology. Recursively freeze supported payloads. Permit only fields appropriate for the event kind, joins or admission snapshots. No arbitrary dictionaries containing unvalidated content.

~~~python
with self._lock:
    if len(self._events) >= self.capacity:
        self._overflow_count += 1
        self._stop_requested = True
        return False
    self._events.append(event)
    return True
~~~

Keep overflow/recorder-error counters outside the full buffer. Flush events.jsonl, joins.json and recorder-health.json into an exclusively created staging destination only after producers stop. Use exclusive file creation, no symlink following or overwrite. Disk serialization is outside the scheduler loop.

- [ ] **Step 4 — Run GREEN and targeted lint; review.**

~~~bash
PYTHONDONTWRITEBYTECODE=1 .venv/bin/pytest tests/test_engine_event_runtime.py -q -p no:cacheprovider
.venv/bin/ruff check --no-cache src/paper1/engine_event_runtime.py tests/test_engine_event_runtime.py
git diff --check
~~~

**Gate:** disabled mode is inert; records and joins are bounded and loss is explicit. No installed engine edits.

### Task 2: Independent event/state validator

**Files:** Create src/paper1/engine_event_validation.py, tests/engine_event_fixtures.py and tests/test_engine_event_validation.py.

**Interfaces:**

- EngineValidationReport(status: str, reasons: tuple[str, ...], capabilities: dict[str, object], metrics: tuple[dict[str, object], ...]).
- validate_engine_events(events: Sequence[EngineEvent], joins: Sequence[Mapping[str, object]], manifest: Mapping[str, object], execution: Mapping[str, object], client_rows: Sequence[Mapping[str, object]]) -> EngineValidationReport.
- Test-only complete_fixture() -> dict[str, object] returns the five keyword inputs above for four setup plus 24 smoke records.
- complete_fixture includes a known two-request sequence inside the first BURST group, after all setup/sequential records: relative to that group's origin, A enqueue=1 ms, admission=2 ms, first=3 ms, finish=8 ms; B enqueue=4 ms, admission=5 ms, first=6 ms, finish=9 ms; HTTP finish follows generation. B demonstrably waits while A is resident, and residence intervals overlap. Complete the remaining normal records respecting phase/group draining; use unique IDs and explicit state snapshots for all admissions.

- [ ] **Step 1 — Write RED tests using real EngineEvent objects and independent fixture construction.**

~~~python
from dataclasses import replace
from paper1.engine_event_validation import validate_engine_events
from tests.engine_event_fixtures import complete_fixture

def test_reversed_admission_is_not_clamped():
    fixture = complete_fixture()
    events = list(fixture["events"])
    index = next(i for i, e in enumerate(events)
                 if e.kind == "FIRST_ADMITTED")
    events[index] = replace(events[index], timestamp_ns=0)
    fixture["events"] = events
    report = validate_engine_events(**fixture)
    assert report.status == "INVALID_EVIDENCE"
    assert "INVALID_TIMING" in report.reasons
~~~

Add mutation tests: missing first/finish; duplicate IDs; mismatched epoch/versions/hashes; C/Q inconsistent with UID sets; ended UID still active; simultaneous admission snapshots disagree; negative counts; unsupported path; full counts absent; recorder overflow; hard-crash missing tail; successful engine finish with HTTP failure; cancellation before/after admission. Ensure a partial but internally consistent run is STOPPED_PARTIAL, not complete. No overlap/queued-while-active witness produces INCONCLUSIVE_COVERAGE.

- [ ] **Step 2 — Run RED.**

~~~bash
PYTHONDONTWRITEBYTECODE=1 .venv/bin/pytest tests/test_engine_event_validation.py -q -p no:cacheprovider
~~~

- [ ] **Step 3 — Implement independent derivation from raw endpoints.**

Do not accept precomputed W/S or producer-reported validity as authority.

~~~python
queue_ns = admission.timestamp_ns - enqueue.timestamp_ns
service_ns = finish.timestamp_ns - admission.timestamp_ns
total_ns = finish.timestamp_ns - enqueue.timestamp_ns
if min(queue_ns, service_ns, total_ns) < 0:
    reasons.add("INVALID_TIMING")
if total_ns != queue_ns + service_ns:
    reasons.add("INVALID_TIMING")
~~~

Only then convert integer ns to ms. Check full request event order and one clock domain. Validate active membership by admission/terminal events plus recorded admission snapshots; resolve same-time engine events by producer sequence and decision grouping, not arbitrary request-name ordering. If termination/removal timing is missing, mark state coverage unqualified.

For an actual queue witness use a nonempty intersection of one request's [enqueue, admission) interval with another's [admission, finish) interval, supported by lifecycle/state evidence. A tiny positive W alone is insufficient. Request-step relations are many-to-many; sparse step gaps are valid. Early rejection can lack downstream IDs; successful completion cannot.

Derive statuses by the precedence in the spec. Completed smoke requires 28 successful total requests, 4 setup/24 smoke, with corresponding plan joins. Keep error-path software coverage separate from observed live coverage. Metadata for logger-off controls never qualifies engine events.

- [ ] **Step 4 — Run GREEN; review numerical and semantic gates separately.**

~~~bash
PYTHONDONTWRITEBYTECODE=1 .venv/bin/pytest tests/test_engine_event_runtime.py tests/test_engine_event_validation.py -q -p no:cacheprovider
.venv/bin/ruff check --no-cache src/paper1/engine_event_validation.py tests/engine_event_fixtures.py tests/test_engine_event_validation.py
git diff --check
~~~

**Gate:** coherent fake timestamps alone cannot bypass identity/state/coverage checks.

### Task 3: Isolated pinned-source preparation and actual hook placement

**Files:** Create src/paper1/engine_event_source.py, experiments/patches/mlx-lm-0.31.3-engine-events.patch, tests/test_engine_event_source.py and tests/test_engine_event_hooks.py.

**Interfaces:**

- prepare_engine_copy(source_package: Path, destination: Path, patch_path: Path, runtime_path: Path) -> Path returns the new preparation manifest.
- Preparation directory contains mlx_lm/, the copied license, original/patched whole-package digests and manifest.json. Do not include pycache, credentials, unrelated distributions or weights.
- No network, pip install, server launch or import that initializes Metal during preparation.
- The patch imports only its copied standard-library module, using get_runtime(); when disabled all callbacks leave model/scheduler payloads unchanged.

- [ ] **Step 1 — Write RED preparation and hook tests.**

~~~python
import pytest
from paper1.engine_event_source import prepare_engine_copy

def test_existing_destination_fails_before_copy(tmp_path):
    destination = tmp_path / "already-exists"
    destination.mkdir()
    with pytest.raises(FileExistsError):
        prepare_engine_copy(tmp_path / "absent-source", destination,
                            tmp_path / "absent.patch",
                            tmp_path / "absent-runtime.py")
~~~

Cover source-hash mismatch, destination/source overlap, symlink escapes, exact patch application, unchanged source tree and license retention. Source tests use small fixtures and an explicitly injected expected-hash map in an internal helper; production defaults remain the pinned hashes, not a caller-provided way to bypass qualification.

For hook behavior, extract the actual patched functions with ast into a controlled namespace with fake model/cache/token objects. Test first/terminal token timestamps after the existing _step call and before subsequent outer-step prompt work. No real MLX import or model call.

- [ ] **Step 2 — Run RED and audit the complete affected installed functions.**

~~~bash
PYTHONDONTWRITEBYTECODE=1 .venv/bin/pytest tests/test_engine_event_source.py tests/test_engine_event_hooks.py -q -p no:cacheprovider
~~~

Read server.py CompletionRequest, APIHandler.do_POST/handle_completion, ResponseGenerator.generate/_generate and shutdown; generate.py BatchGenerator.insert_segments/_next/remove and GenerationBatch._step/next. Verify the exact two source hashes from spec before authoring the unified patch.

- [ ] **Step 3 — Implement exclusive copy and strict patch application.**

Use a new staging directory under the destination parent, copy source without following symlinks, and apply the fixed checked-in unified patch only there. Use the system patch executable in noninteractive zero-fuzz mode, dry-run first; reject skipped/reversed/offset/fuzzy hunks and validate resulting expected edits. If that tool cannot provide the contract, stop rather than doing broad text replacement. Hash every copied source file, runtime and patch; atomically publish using the existing no-replace utility after verification. Never write into .venv-mlx.

The executor must write the actual unified diff against the verified source, not patch by line numbers copied from this plan. Hook anchors and required effects:

| Source anchor | Required patch behavior |
| --- | --- |
| APIHandler.do_POST | In enabled mode validate exactly one request-ID header before dispatch; assign a distinct internal attempt ID even on invalid/early rejected requests; preserve existing error responses, suppress prompt/body dumping in enabled-mode diagnostics |
| handle_chat_completions / handle_completion | Bind generated response ID to internal/harness attempt identity; carry identity on CompletionRequest without changing generation arguments |
| ResponseGenerator.generate, requests.put | FRONTEND_SUBMITTED captured before queue put so worker cannot precede its submission stamp |
| BatchGenerator creation / recreation | Allocate monotonically increasing epoch; maintain mapping for this instance |
| insert_segments, after unprocessed append | ENGINE_ENQUEUED under the UID/epoch; bind UID to request identity as soon as insertion returns, retaining early events for offline join |
| start of BatchGenerator._next | Increment one engine_step_id per invocation, including invocations with no newly logged event |
| immediately after prompt_batch.extend(_make_batch(n)) | One admission_decision_id; snapshot active/waiting/admitted UIDs, emit FIRST_ADMITTED for each selected UID with same post-decision C/Q |
| GenerationBatch.next after _step and terminal-state decision | Record first token once and terminal result once, before cache extraction/outer-step prompt work; token values are already materialized by existing _step; do not serialize token text |
| BatchGenerator.remove and actual exception paths | Explicit terminal/removal evidence without inventing successful finish; remove cancelled UIDs from later snapshots |
| handler after final DONE write/flush | HTTP_STREAM_FINISHED, or a distinct recorded disconnect/error; ctx.stop in finally is not itself proof of failed generation |
| server shutdown | Stop accepting, complete/cancel owned handlers and join generation thread; then exclusively flush events/joins/health |

Keep request identity on explicit objects, not a shared global "current request". Generation-thread context may carry current epoch/step because that owner is single-threaded; HTTP-thread state must remain request-local. Newly constructed or split GenerationBatch instances must retain access to the owning epoch/step recorder context. Terminal payloads retain finish_reason and raw generation-token count; HTTP completion retains emitted usage counts. First/terminal counters and the identity bridge must reconcile stop/control-token handling without writing token content.

The audited _step computes a next token asynchronously before materializing the current token. Do not label the hook GPU-idle, subtract speculative work, or insert mx.synchronize. If source tests cannot prove the stated boundary, stop at this task and revise the design rather than silently selecting another timestamp.

Reject distributed, draft/speculative, unsupported nonbatchable, tool/template-override or resumption paths for qualification. Retain an unsupported-path outcome; do not send a generation seed to force fallback.

- [ ] **Step 4 — Test disabled equivalence, stop/flush and source hooks; review.**

~~~bash
PYTHONDONTWRITEBYTECODE=1 .venv/bin/pytest tests/test_engine_event_source.py tests/test_engine_event_hooks.py tests/test_engine_event_runtime.py -q -p no:cacheprovider
.venv/bin/ruff check --no-cache src/paper1/engine_event_source.py tests/test_engine_event_source.py tests/test_engine_event_hooks.py
git diff --check
~~~

**Gate:** a reviewer must inspect the actual source diff/materialization boundary; fake-event validator success is not a substitute. Read-only hash verification must prove installed server.py/generate.py unchanged.

### Task 4: Opt-in harness request/response identity bridge

**Files:** Modify src/paper1/backends/openai_stream.py; extend tests/fakes.py FakeChunk with optional id default None; extend tests/backends/test_openai_stream.py. Do not change BackendResult, RequestRecord or Arrow schema.

**Interfaces:**

- Add keyword-only instrumentation options to OpenAIStreamingBackend.__init__: send_request_id_header: bool=False and response_id_observer: Callable[[str, str], None] | None=None.
- Observer arguments are (harness_request_id, server_response_id); never place bridge metadata inside raw_metrics, because runner currently interprets that mapping as vLLM timing.
- In the enabled path observe each non-null response ID and reject changes within a stream through bridge evidence. Retain observation before any later stream exception; absence of ID remains explicit.

- [ ] **Step 1 — Write RED opt-in/default payload tests.**

~~~python
import pytest
from tests.fakes import FakeAsyncStream, backend_with_fake_stream, make_spec

@pytest.mark.asyncio
async def test_default_path_does_not_send_instrumentation_header():
    backend = backend_with_fake_stream(FakeAsyncStream([]))
    calls = []
    async def factory(**payload):
        calls.append(payload)
        return FakeAsyncStream([])
    backend._stream_factory = factory
    await backend.generate(make_spec())
    assert "extra_headers" not in calls[0]
    assert "seed" not in calls[0]
~~~

Add enabled-header test with request_id="probe-1"; response IDs stable across usage-only/empty chunks; two simultaneous streams cannot cross-assign IDs; inconsistent IDs fail bridge integrity; cancellation retains IDs already seen. Use the optional FakeChunk.id, not attributes absent from the fixture type.

- [ ] **Step 2 — Run RED for the new enabled-mode tests.**

~~~bash
PYTHONDONTWRITEBYTECODE=1 .venv/bin/pytest tests/backends/test_openai_stream.py -q -p no:cacheprovider
~~~

- [ ] **Step 3 — Implement only the opt-in bridge.**

~~~python
if self.send_request_id_header:
    payload["extra_headers"] = {"X-Paper1-Request-ID": spec.request_id}
~~~

Put response-ID observations in a separate callback/sink, not generated content or ServerTiming. Callback failure marks bridge evidence invalid and triggers a controlled stop without silently rewriting an already successful generation outcome. Keep client timing definitions unchanged; in disabled mode do not add new payload fields or callbacks.

When using any SDK parameter not already supported by the installed client, inspect the installed signature and official version-specific documentation before coding; do not assume another provider's API. Tests must still cover exactly one user message, n=1, stream usage and no retries.

- [ ] **Step 4 — Run backward compatibility tests and review.**

~~~bash
PYTHONDONTWRITEBYTECODE=1 .venv/bin/pytest tests/backends/test_openai_stream.py tests/test_runner.py tests/test_e0.py tests/test_pilot.py -q -p no:cacheprovider
.venv/bin/ruff check --no-cache src/paper1/backends/openai_stream.py tests/fakes.py tests/backends/test_openai_stream.py
git diff --check
~~~

**Gate:** default behavior and existing clock tests are unchanged; no server fields are synthesized.

### Task 5: Frozen small workload and bounded client collection

**Files:** Create src/paper1/engine_event_workload.py, src/paper1/engine_event_smoke.py and tests/test_engine_event_smoke.py.

**Interfaces:**

- SmokeAttempt: frozen dataclass containing spec: RequestSpec, phase: str, family: str, group_index: int, sequence_index: int, workload_cell_id: str, prompt_sha256: str.
- build_event_workload(count_tokens: Callable[[str], int], *, seed: int=11) -> tuple[SmokeAttempt, ...].
- SmokeCollection: rows: tuple[RequestRecord, ...], response_ids: dict[str, str], completed_order: tuple[str, ...], stop_reasons: tuple[str, ...], undispatched_ids: tuple[str, ...], started_at/finished_at UTC metadata.
- collect_event_smoke(plan: Sequence[SmokeAttempt], backend: InferenceBackend, *, run_id: str, seed: int, staging_dir: Path, response_ids: Mapping[str, str], stop_requested: Callable[[], bool]) -> Awaitable[SmokeCollection].
- serialize_collection(collection: SmokeCollection, staging_dir: Path) -> None writes exclusive recoverable client staging records, never final raw publication.
- Test injection supports a clock and short test-only budgets; real CLI budgets stay strict.

The caller supplies response_ids backed by the Task4 observer's run-local mapping, and copies its final state into SmokeCollection. The observer records bridge conflicts in shared run health and sets the stop flag; it must not throw through the streaming loop and discard a completed response. Fake backends receive an explicit fake bridge mapping. The collector never assumes every InferenceBackend exposes private OpenAI client attributes.

- [ ] **Step 1 — Write RED plan and lifecycle tests.**

~~~python
from collections import Counter
from paper1.engine_event_workload import build_event_workload

def test_small_plan_counts_and_family_balance():
    plan = build_event_workload(lambda text: len(text.split()), seed=11)
    assert Counter(a.phase for a in plan) == {"SETUP": 4, "SEQUENTIAL": 12, "BURST": 12}
    assert len({a.spec.request_id for a in plan}) == 28
    assert all(a.spec.output_tokens_max == 32 for a in plan)
    for phase in ("SETUP", "SEQUENTIAL", "BURST"):
        families = Counter(a.family for a in plan if a.phase == phase)
        assert len(set(families.values())) == 1
~~~

Use deterministic fake token construction that can reach both budgets with the injected counter. Test no reachable budget -> preparation error, no live dispatch. Test maximum4outstanding with a delayed fake backend; singletons await completion; bursts drain before next group; timeout/cancel retained; token mismatch stops; no undispatched fake rows; completion-order three-failure rule.

- [ ] **Step 2 — Run RED.**

~~~bash
PYTHONDONTWRITEBYTECODE=1 .venv/bin/pytest tests/test_engine_event_smoke.py -q -p no:cacheprovider
~~~

- [ ] **Step 3 — Implement new inventory, not modification of WP2-A banks.**

Use existing fit_prompt_to_token_budget and count_chat_input_tokens with the pinned tokenizer. Distinct names/content for setup and each smoke attempt; namespace mei-v1-*. Each group covers both input budgets64/256 and both families SUMMARIZE_NOTES/LIST_PROPERTIES. Use seeded permutations within four-condition blocks; alternate/freeze family ordering so no whole phase is one family. Save actual order/prompt hashes before dispatch. All request deadline fields are60000ms for engineering accounting only, not a scientific reliability grid.

Generate with the existing pilot._generate_with_timeout(backend, spec, timeout_s) and normalize its retained result through pilot._OneResultBackend(result) plus a single-entry run_open_loop call with the correct workload_cell_id. These existing internal helpers are explicit reuse dependencies, not public API promises; do not refactor them in this task. Schedule up to four attempt wrappers concurrently for a burst. Returned offered_concurrency from singleton normalization must be replaced with the actual harness outstanding count captured at dispatch, explicitly labeled client offered state. It never becomes C_adm.

Follow the existing pilot's preservation rules before normalization: remove raw_metrics from the client-only result, and retain an over-cap completion as a FAILED/censored token-mismatch row with observed counts rather than losing the evidence to schema rejection. Record its stop reason. All other server data stay in the separate event artifacts.

A timeout wrapper around backend.generate must retain partial BackendResult/cancellation data using the existing pilot timeout approach. Do not assume asyncio.wait_for cancels a backend that consumes cancellation, and do not lose the row when normalization suppresses cancellation. Completion callbacks feed one ordered collection queue; a stop request cancels outstanding wrappers and prevents later groups. Preserve normalized rows on interruption via the returned collection and its staging serialization. Existing backend drain can wait indefinitely if a backend ignores cancellation: the external launcher enforces the final wall-clock ceiling and reports incomplete evidence instead of claiming a bounded helper.

To survive a killed client process, write a small exclusive per-attempt dispatch record when local dispatch begins and a separate result record after each normalized completion, in client staging only. No request content is written. This staging I/O occurs outside the measured backend call. Recover completed rows and the unresolved dispatch ledger after interruption; unresolved attempts are not fabricated as successful/fully timed request rows. Missing final collection or unknown outcomes prevent smoke acceptance.

~~~python
phase_counts = Counter(a.phase for a in plan)
if phase_counts != {"SETUP": 4, "SEQUENTIAL": 12, "BURST": 12}:
    raise ValueError("unexpected engine-event smoke inventory")
~~~

No statistical warm-up/stability claim for four setup requests; no hidden retries or adaptive concurrency. Maximum real request120s and dispatched phase600s include setup and drain. All failures remain in output. If drain cannot finish within the external cleanup allowance, publish partial client evidence and mark unobserved server outcomes unknown.

- [ ] **Step 4 — Run GREEN and existing runner/pilot regressions; review.**

~~~bash
PYTHONDONTWRITEBYTECODE=1 .venv/bin/pytest tests/test_engine_event_smoke.py tests/test_runner.py tests/test_pilot.py -q -p no:cacheprovider
.venv/bin/ruff check --no-cache src/paper1/engine_event_workload.py src/paper1/engine_event_smoke.py tests/test_engine_event_smoke.py
git diff --check
~~~

**Gate:** 28-attempt fake completion works with exact accounting, mixed-cell identity and no server inference.

### Task 6: Publication after flush and independently bound reports

**Files:** Create src/paper1/engine_event_artifacts.py and tests/test_engine_event_artifacts.py.

**Interfaces:**

- finalize_event_bundle(*, run: RunRecord, collection: SmokeCollection, server_staging: Path, preparation_manifest: Path, workload_manifest: Path, output_dir: Path) -> Path.
- validate_event_bundle(run_dir: Path, report_root: Path) -> EngineValidationReport.
- The new launcher, not the client collector, creates the final RunRecord and calls publication only after collecting server-exit/flush state.

- [ ] **Step 1 — Write RED immutability and missing-flush tests.**

~~~python
import pytest
from paper1.engine_event_artifacts import validate_event_bundle

def test_reports_cannot_target_raw_bundle(tmp_path):
    run_dir = tmp_path / "raw"
    run_dir.mkdir()
    with pytest.raises(ValueError, match="raw"):
        validate_event_bundle(run_dir, run_dir / "reports")
~~~

Add fixture-based publication tests using Task2 complete_fixture and existing make_run/make_request factories: valid all28rows; client-only fields stay null; source mismatch; missing server log produces retained invalid/partial evidence, never verified; symlink/report-root escape; raw exists rejection; original digest unchanged after revalidation; orphan/duplicated joins; mismatched token counts; failure before response ID.

- [ ] **Step 2 — Run RED.**

~~~bash
PYTHONDONTWRITEBYTECODE=1 .venv/bin/pytest tests/test_engine_event_artifacts.py -q -p no:cacheprovider
~~~

- [ ] **Step 3 — Use the existing immutable bundle API without changing schemas.**

~~~python
write_run_bundle(
    output_dir, run, collection.rows, (),
    artifacts={
        "evidence/engine-events.jsonl": event_bytes,
        "evidence/request-joins.json": join_bytes,
        "evidence/instrumentation-manifest.json": manifest_bytes,
        "evidence/execution-summary.json": execution_bytes,
        "evidence/workload.json": workload_bytes,
        "evidence/recorder-health.json": health_bytes,
    },
)
~~~

The listed bytes must be loaded from validated staging files and exact frozen inputs, not fabricated defaults. If an artifact is missing after a failed shutdown, preserve available files and an explicit missing-artifact list; omit absent bytes and require non-verified output. Retain preparation digest, versions, counters, clock info, server outcome, environment and all budgets in the manifest/execution record. Use scope ENGINE_EVENT_DEBUG and a descriptive grouped-smoke arrival_process, never Poisson. Tokenize/record input expectations and observed counts separately.

The validator reloads raw checksums, rows, immutable artifacts and compares joins to harness-observed response IDs. It derives engine metrics from events using Task2. Report JSON/Markdown outside raw includes source manifest digest, per-request derived values and invalid reason codes. Do not hide client-disconnected cases behind successful generation. Do not expose generated prompt/content in reports.

- [ ] **Step 4 — Run GREEN and storage/readiness regressions; review.**

~~~bash
PYTHONDONTWRITEBYTECODE=1 .venv/bin/pytest tests/test_engine_event_artifacts.py tests/test_engine_event_validation.py tests/test_storage.py tests/test_readiness.py -q -p no:cacheprovider
.venv/bin/ruff check --no-cache src/paper1/engine_event_artifacts.py tests/test_engine_event_artifacts.py
git diff --check
~~~

**Gate:** publishing cannot race server flush; revalidation cannot mutate raw data; engine-only result does not promote v1 metrics.

### Task 7: Preparation/validation commands and safe launcher

**Files:** Create src/paper1/engine_event_commands.py, experiments/run_mlx_event_smoke.py, tests/test_engine_event_commands.py and tests/test_engine_event_launcher.py; modify src/paper1/cli.py only for command registration/delegation.

**Interfaces:**

- register_engine_event_commands(subparsers) -> None; handlers return exit status.
- New commands: mei-prepare --source-package PATH --model-snapshot PATH --output-dir PATH --seed 11 (isolated source and exact prompt inventory; no server); mei-collect --manifest PATH --staging-root PATH --confirm-engine-event-smoke (client staging only); validate-engine-events --run-dir PATH --report-root PATH (offline only). Require every listed option, except seed defaults to 11 and remains a workload seed.
- experiments/run_mlx_event_smoke.py --manifest PATH --confirm-engine-event-smoke is the sole full-lifecycle live entry point. It loads a strict manifest, launches owned server/client subprocesses, joins/flushes and publishes.
- Expose launcher main(argv: Sequence[str] | None=None) -> int and injectable process/clock/power-check functions for fake-process tests; retain actual resource bounds in production.
- Do not add live actions to --help, module import, default CLI invocation, pytest or preparation.

- [ ] **Step 1 — Write RED launcher safety tests.**

~~~python
import subprocess
import sys

def test_launcher_requires_explicit_confirmation():
    result = subprocess.run(
        [sys.executable, "experiments/run_mlx_event_smoke.py"],
        capture_output=True, text=True, timeout=30,
    )
    assert result.returncode != 0
    assert "--confirm-engine-event-smoke" in result.stderr
~~~

Test missing/invalid manifest before process launch, occupied port preserved, incompatible source/model manifest, invalid/outside output path, readiness timeout, AC-loss stop, server early exit, log overflow, timeout/cancellation retained, flush before raw publication, post-run power check, own-PID-only shutdown and no retry. Include repeated signal handling with bounded cleanup and missing-server-flush INVALID_EVIDENCE result. Fake process watchdogs must accommodate startup overhead without altering real inference budgets.

- [ ] **Step 2 — Run RED.**

~~~bash
PYTHONDONTWRITEBYTECODE=1 .venv/bin/pytest tests/test_engine_event_commands.py tests/test_engine_event_launcher.py -q -p no:cacheprovider
~~~

- [ ] **Step 3 — Implement thin commands, strict manifest and owned-process lifecycle.**

The manifest freezes run/output/prepared/source paths and digests; all versions; exact model path/revision; enabled flag; 28request inventory digest; server/client budgets; loopback base URL; approved phase; fresh environment evidence. Preparation can use a draft manifest, but live launch rejects missing approval confirmation and stale/incompatible source inventory. Do not store credentials or private tokens in manifests.

Preparation must count prompts with the already pinned tokenizer. Run mei-prepare through .venv-mlx/bin/python -m paper1.cli with the existing harness dependencies/src explicitly on PYTHONPATH, following the established pilot-prepare runtime convention. Keep imports for tokenizer preparation lazy: the normal harness can import --help and validate-engine-events without Transformers/MLX. Do not install NumPy/Transformers into the harness or launch a model just to count tokens. Persist preparation/inventory independently of fresh live environment evidence.

Launch the isolated package using .venv-mlx/bin/python with its copy directory first in PYTHONPATH; verify imported mlx_lm source resolves under that directory. Its copied recorder is stdlib-only. The harness client uses .venv. Keep both environments unchanged. Use offline model flags and no shell interpolation of caller-provided commands. The existing pinned server arguments remain fixed. Pass only the non-secret runtime controls PAPER1_MEI_RUN_ID, PAPER1_MEI_SERVER_INSTANCE_ID, PAPER1_MEI_ENABLED and PAPER1_MEI_STAGING_DIR; initialize configure_runtime before ResponseGenerator starts its thread. Absent controls select an inert recorder, malformed partial controls fail before server startup.

Core lifecycle:

~~~text
strict preflight / exclusive run root / unused-port check
  -> fresh environment + source attestation
  -> owned isolated server (readiness <=180s)
  -> client staging collector (setup+dispatch+drain <=600s)
  -> stop dispatch, retain/cancel outstanding work if needed
  -> stop accepting HTTP; join handlers and generation; flush
  -> owned-process cleanup (<=60s, within total900s)
  -> post power/state capture and exit evidence
  -> immutable publication of available evidence
  -> independent offline validation and external report
~~~

Observe recorder stop/health without adding a new public HTTP endpoint: the server control path polls the in-memory stop flag between steps and terminates owned work with a health record; unexpected server exit is observed by the launcher. The launcher polls power/state nominally30s; checks do not change power settings.

The patched server must make SIGINT/SIGTERM cleanup flush-safe; atexit alone is insufficient for forced termination. Handler/generation joins must be bounded. If graceful termination fails, terminate only the exact owned child process, retain incomplete evidence and do not issue verified status. Do not hunt or kill other processes by name/port. A failed post-run guard cannot be masked by a valid event file.

Return0 only for complete ENGINE_EVENT_SMOKE_VERIFIED with successful cleanup/post-checks; return2 for nonverified evidence; preserve explicit user interruption status after retention. No implicit retries or next-run dispatch.

Task 7 deadline ruling (2026-09-26): the 900-second total is an application-controlled lifecycle deadline, not a hard-real-time guarantee against an uninterruptible local-filesystem/kernel syscall or OS scheduling. Supervise final canonical replacement in an owned stdlib worker under the same absolute deadline, including terminate/kill/reap; do not add another recovery budget or race a second writer. The parent's selected report is authoritative for the atomic commit-point snapshot. If replacement completed before a later worker stall or signal, retain that snapshot, but return nonzero on missing timely acknowledgement or observed interruption/deadline failure. A saved VERIFIED snapshot alone does not establish successful launcher completion. Preserve the 900/60-second budgets, selected failure variants, post-run guards, and no-scientific-promotion boundary.

- [ ] **Step 4 — Run GREEN and CLI regressions without a real server; review.**

~~~bash
PYTHONDONTWRITEBYTECODE=1 .venv/bin/pytest tests/test_engine_event_commands.py tests/test_engine_event_launcher.py tests/test_cli.py -q -p no:cacheprovider
.venv/bin/ruff check --no-cache src/paper1/engine_event_commands.py src/paper1/cli.py experiments/run_mlx_event_smoke.py tests/test_engine_event_commands.py tests/test_engine_event_launcher.py
git diff --check
~~~

**Gate:** zero real model requests during software tests; no existing listener/process touched.

### Task 8: Final software verification and handoff, not live execution

**Files:** Modify README.md; create docs/protocols/mac-engine-events-v1.md and a dated software-review report under results/reports/. Keep spec links and approval semantics accurate.

**Interfaces:** Documentation uses the command names and statuses from Tasks1–7; reports cite exact source/config/test evidence, not planned results.

- [ ] **Step 1 — Document commands, identity/event semantics, artifacts, versions and failure states.**

Include separate sections "software implemented", "live smoke not executed", "overhead NOT_ASSESSED", "Mac not QUALIFIED_MAIN". Include the engine-ready queue boundary and frontend exclusion, logical residence versus GPU time, many-to-many membership, sparse-step limitation and token-count conventions. Document no new generation seed and no pooling of legacy/client-only with new event data.

Commands to document, not run as an implicit step:

~~~bash
.venv/bin/paper1 mei-prepare --help
.venv/bin/paper1 validate-engine-events --help
.venv/bin/python experiments/run_mlx_event_smoke.py --help
~~~

Show a live command only with explicit warning and a real approved manifest path at the later checkpoint. Do not include a command that starts all pilot seeds.

- [ ] **Step 2 — Execute final software checks.**

~~~bash
PYTHONDONTWRITEBYTECODE=1 .venv/bin/pytest -q -p no:cacheprovider
.venv/bin/ruff check --no-cache src tests experiments
git diff --check
shasum -a 256 configs/protocol-v1.toml configs/wp2a-mac-pilot-v1.toml
~~~

Verify all historical bundle SHA256SUMS, installed source hashes and original prepared data against the baseline inventory; expected changes are only planned implementation/test/doc files. Check all new local Markdown links. Refresh local graph with graphify update . at the worktree root after code changes. Record tests that are explicitly fake-source tests versus any later live capability evidence.

- [ ] **Step 3 — Review exact patched-source diff and adversarial evidence cases.**

Request task-scoped review of the isolated patch, validator and lifecycle together. Supply the approved spec, plan, current scoped diff and test output; no automatic live run. Reviewer must challenge false positives: wrong admission hook, token-ready stamp after unrelated prefill, drop/duplicate UID, misclassified cancellation, unflushed log, changed generation path, hidden overhead, accepted source mismatch and inappropriate scientific labels. Fix blocking findings and rerun affected checks plus final suite.

- [ ] **Step 4 — Handoff the software outcome and stop at the live gate.**

Report changed files, fresh checks, exact installed/config hashes, remaining limits and the proposed24+4smoke inventory/time ceiling. Ask for separate live authorization only after software/source review passes. Do not mark instrumented measurements available before that run. Overhead requires its own subsequent design/manifest; neither a blank threshold nor the 24-request smoke can qualify scientific timings.

**Gate:** software/reproducibility package ready for a separately authorized smoke, not main-experiment or publication readiness.

---

## Spec coverage self-review

| Spec requirements | Implementation task(s) |
| --- | --- |
| Isolated copy, pinned hashes, unchanged installed engine | 3, 7, 8 |
| Version tuple and strict compatibility | 1, 2, 3, 6 |
| Same-clock enqueue/admission/token/finish boundaries | 1, 2, 3 |
| IDs, epochs and sparse many-to-many membership | 1, 2, 3, 4 |
| C/Q snapshot semantics and actual queue witness | 2, 3, 7 |
| Bounded buffer, no token logging, explicit loss | 1, 3, 7 |
| Cancellation, HTTP/engine outcome separation | 2, 3, 4, 5, 7 |
| Flush-before-publication and immutable auxiliary evidence | 1, 6, 7 |
| 4setup+24smoke, family interleaving, client concurrency<=4 | 5, 7 |
| Time/power limits, owned cleanup, partial/no-retry behavior | 5, 7 |
| No schema/main qualification promotion | 2, 4, 6, 8 |
| Separate overhead gate and no large-run authority | Global constraints, 7, 8 |

No implementation task silently supplies an overhead acceptance threshold, forced-length mode, scientific sampling budget or full iteration trajectory. Those are deliberately separate research decisions under the approved spec, not omissions to fill during coding.

## Execution choice

After reviewing this plan, choose task-by-task execution with fresh implementer/reviewer agents (superpowers:subagent-driven-development), or inline execution with checkpoints (superpowers:executing-plans). Both preserve the no-commit/no-live-run constraints. Writing this plan alone executes none of its tasks.
