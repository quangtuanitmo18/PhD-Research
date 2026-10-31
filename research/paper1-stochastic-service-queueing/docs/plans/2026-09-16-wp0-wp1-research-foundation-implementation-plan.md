# WP0–WP1 Research Foundation Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build and qualify the frozen research protocol, typed data contracts, reproducible run manifests, open-loop load generator, streaming inference client, per-request timing capture, and E0 instrumentation gate required before scientific data collection.

**Architecture:** A small Python package owns protocol validation, workload scheduling, backend adapters, normalized request records, immutable Parquet artifacts, and readiness checks. Client and server clocks remain separate; server queue/service durations come only from engine-reported per-request metrics, while client timing is measured locally. The same OpenAI-compatible client supports MLX-LM pilots and vLLM runs, but only a backend exposing qualified server timing can pass the main-experiment gate.

**Tech Stack:** Python 3.11, `uv`, Pydantic 2, PyArrow, OpenAI Python client, pytest, pytest-asyncio, Ruff, TOML, JSON, and Parquet.

**Spec:** `docs/specs/2026-09-16-paper1-research-design.md`

**Documentation correction (2026-09-20):** [P1-A01](../decisions/2026-09-20-p1-a01-information-queueing-amendment.md) supersedes the original arrival-only wording for the later service-model comparison. WP0/WP1 code, schema and TOML remain unchanged; this plan still does not implement model fitting or queue simulators.

## Global Constraints

- Paper 1 covers service-time modeling and queueing prediction only; degradation/recovery and multi-stage workflows remain outside this project.
- The Mac/MLX-LM path is for development and pilot qualification; the main experiment uses vLLM on one NVIDIA GPU.
- Oracle records may use actual output length after completion. Under P1-A01 the online service predictor uses only request metadata and state available at first admission; matched oracle comparisons share that state. Any arrival-time predictor may use only arrival-time information. Predictive queue simulation must generate, not read from test outcomes, future admission states.
- `L_out_max` and `L_out_actual` are always separate fields.
- Client and server clock values are never subtracted across clock domains.
- `W`, `S`, and `T_server` are accepted only from qualified server telemetry or derived from qualified server durations.
- Raw run directories are immutable after finalization and accompanied by SHA-256 checksums.
- Secrets and API keys are read from the environment and never written to artifacts.
- The workload launcher is open loop; request completion must not delay future scheduled arrivals.
- Default protocol constants are: warm-up at least 200 completions, three seeds, about 2,000 completed requests per ordinary cell, and about 10,000 for cells supporting p99 claims.
- Request-level adequacy limits are: mean error 10%, p95 error 15%, p99 error 20%, and absolute deadline-probability error 0.05.
- Do not stage or commit changes unless the user explicitly authorizes Git operations.

---

## Planned File Map

```text
pyproject.toml                         package metadata, dependencies, test/lint configuration
.python-version                       local Python contract
src/paper1/__init__.py                package version
src/paper1/protocol.py                typed protocol loader and invariant checks
src/paper1/records.py                 run/request/iteration row models
src/paper1/arrow_schemas.py            canonical Arrow schemas
src/paper1/latency.py                 clock-safe latency derivation and QC
src/paper1/artifacts.py               atomic files, manifests, checksums, immutable run bundles
src/paper1/workload.py                deterministic request specs and arrival schedules
src/paper1/backends/base.py           normalized backend interface and result types
src/paper1/backends/openai_stream.py  MLX/vLLM OpenAI-compatible streaming adapter
src/paper1/telemetry.py               vLLM metric normalization and qualification
src/paper1/runner.py                  open-loop asynchronous dispatcher
src/paper1/e0.py                      instrumentation qualification workflow
src/paper1/cli.py                     command-line entry point
src/paper1/readiness.py               WP0/WP1 acceptance validator and report
configs/protocol-v1.toml              frozen scientific constants and acceptance thresholds
docs/protocols/protocol-v1.md         human-readable protocol and freeze record
docs/decisions/                       signed scope/escalation decisions created at gates
environment/README.md                 reproducible environment capture instructions
tests/                                unit, contract, and local smoke tests mirroring the modules
tests/factories.py                   reusable valid row factories for contract tests
tests/fakes.py                       deterministic backend/stream doubles for asynchronous tests
```

The package does not contain statistical fitting or queue simulators in WP0–WP1. Those are introduced in later plans after E0 passes.

---

### Task 1: Establish the tested Python project

**Files:**
- Create: `pyproject.toml`
- Create: `.python-version`
- Create: `src/paper1/__init__.py`
- Create: `tests/test_package.py`

**Interfaces:**
- Produces: importable package `paper1` with `__version__: str`.
- Consumes: no project code.

- [ ] **Step 1: Write the package smoke test**

```python
from paper1 import __version__


def test_package_exposes_version() -> None:
    assert __version__ == "0.1.0"
```

- [ ] **Step 2: Run the test and confirm the package is absent**

Run: `python3 -m pytest tests/test_package.py -q`

Expected: failure because pytest or `paper1` is not installed in the project environment.

- [ ] **Step 3: Add the minimal package configuration**

Use Python `>=3.11,<3.13`. Declare runtime dependencies `pydantic>=2.7`, `pyarrow>=17`, and `openai>=1.40`; declare development dependencies `pytest>=8`, `pytest-asyncio>=0.23`, and `ruff>=0.6`. Configure a `src/` package layout, pytest `testpaths = ["tests"]`, asyncio mode `auto`, and Ruff line length 100.

```python
# src/paper1/__init__.py
__version__ = "0.1.0"
```

- [ ] **Step 4: Resolve the environment and run the smoke test**

Run: `uv sync --dev && uv run pytest tests/test_package.py -q`

Expected: one passing test and a generated `uv.lock`.

- [ ] **Step 5: Run the initial lint gate**

Run: `uv run ruff check src tests`

Expected: no violations.

- [ ] **Step 6: Stop for review**

Review only `pyproject.toml`, `.python-version`, `uv.lock`, package initialization, and the smoke test. Do not commit without explicit user authorization.

---

### Task 2: Encode and validate protocol version 1

**Files:**
- Create: `configs/protocol-v1.toml`
- Create: `src/paper1/protocol.py`
- Create: `tests/test_protocol.py`

**Interfaces:**
- Produces: `load_protocol(path: Path) -> ProtocolConfig`.
- Produces: Pydantic models `ProtocolConfig`, `WorkloadGrid`, `SamplingPolicy`, and `AdequacyThresholds`.
- Consumes: standard-library `tomllib` and Pydantic.

- [ ] **Step 1: Write tests for the approved constants and invalid configurations**

```python
from pathlib import Path

import pytest
from pydantic import ValidationError

from paper1.protocol import ProtocolConfig, load_protocol


def test_protocol_v1_matches_approved_design() -> None:
    protocol = load_protocol(Path("configs/protocol-v1.toml"))
    assert protocol.schema_version == "1.0.0"
    assert protocol.mac_pilot.input_lengths == [64, 256, 1024, 4096]
    assert protocol.mac_pilot.output_max_lengths == [32, 128, 512]
    assert protocol.nvidia_main.input_lengths == [32, 64, 128, 256, 512, 1024, 2048, 4096]
    assert protocol.nvidia_main.optional_input_lengths == [8192]
    assert protocol.nvidia_main.output_max_lengths == [16, 32, 64, 128, 256, 512, 1024]
    assert protocol.controlled_concurrency == [1, 2, 4, 8, 16]
    assert protocol.target_rho == [0.20, 0.40, 0.60, 0.75, 0.85, 0.92]
    assert protocol.seeds == [11, 29, 47]


def test_protocol_rejects_inadequate_tail_sample() -> None:
    valid = load_protocol(Path("configs/protocol-v1.toml")).model_dump()
    valid["tail_cell_completions"] = 1999
    with pytest.raises(ValidationError):
        ProtocolConfig.model_validate(valid)
```

- [ ] **Step 2: Run the protocol tests and confirm failure**

Run: `uv run pytest tests/test_protocol.py -q`

Expected: import or file-not-found failure.

- [ ] **Step 3: Write the exact TOML protocol**

The file must encode:

```toml
schema_version = "1.0.0"
seeds = [11, 29, 47]
warmup_min_completions = 200
ordinary_cell_completions = 2000
tail_cell_completions = 10000
controlled_concurrency = [1, 2, 4, 8, 16]
target_rho = [0.20, 0.40, 0.60, 0.75, 0.85, 0.92]
stress_rho = [1.00, 1.10]

[mac_pilot]
input_lengths = [64, 256, 1024, 4096]
optional_input_lengths = []
output_max_lengths = [32, 128, 512]

[nvidia_main]
input_lengths = [32, 64, 128, 256, 512, 1024, 2048, 4096]
optional_input_lengths = [8192]
output_max_lengths = [16, 32, 64, 128, 256, 512, 1024]

[adequacy]
mean_relative_error_max = 0.10
p95_relative_error_max = 0.15
p99_relative_error_max = 0.20
deadline_probability_absolute_error_max = 0.05
```

- [ ] **Step 4: Implement typed loading and cross-field invariants**

Validate positive, strictly increasing length/load arrays; unique seeds; warm-up of at least 200; three or more seeds; tail sample not smaller than ordinary sample; `target_rho` strictly below one; and stress loads at least one.

```python
def load_protocol(path: Path) -> ProtocolConfig:
    with path.open("rb") as handle:
        return ProtocolConfig.model_validate(tomllib.load(handle))
```

- [ ] **Step 5: Run protocol tests and lint**

Run: `uv run pytest tests/test_protocol.py -q && uv run ruff check src tests`

Expected: all checks pass.

- [ ] **Step 6: Stop for review**

Confirm every numeric value matches the approved design. Model IDs and hardware IDs are deliberately run-manifest fields, not invented protocol constants.

---

### Task 3: Define normalized row contracts and Arrow schemas

**Files:**
- Create: `src/paper1/records.py`
- Create: `src/paper1/arrow_schemas.py`
- Create: `tests/test_records.py`
- Create: `tests/test_arrow_schemas.py`
- Create: `tests/factories.py`

**Interfaces:**
- Produces: enums `RunStatus`, `BackendKind`, `GenerationMode`, `RequestStatus`, `MetricQualification`.
- Produces: models `RunRecord`, `RequestRecord`, and `IterationRecord`, plus immutable dataclass `ServerTiming`.
- Produces: `run_schema()`, `request_schema()`, and `iteration_schema()` returning `pyarrow.Schema`.
- Produces test factories `make_run(**overrides)`, `make_request(**overrides)`, and `make_iteration(**overrides)` with valid defaults.
- Consumes: protocol version string and PyArrow/Pydantic.

- [ ] **Step 1: Write record validation tests**

```python
import pytest
from pydantic import ValidationError

from paper1.records import RequestRecord
from tests.factories import make_request


def test_request_keeps_max_and_actual_output_separate() -> None:
    row = make_request(
        input_tokens=512, output_tokens_max=256, output_tokens_actual=187
    )
    assert row.output_tokens_max == 256
    assert row.output_tokens_actual == 187


def test_completed_request_rejects_output_beyond_max() -> None:
    with pytest.raises(ValidationError):
        RequestRecord.model_validate(
            make_request().model_dump()
            | {"output_tokens_max": 16, "output_tokens_actual": 17}
        )
```

- [ ] **Step 2: Write Arrow contract tests**

```python
from paper1.arrow_schemas import request_schema


def test_request_arrow_schema_has_clock_domains_and_qualification() -> None:
    names = set(request_schema().names)
    assert {"client_send_ns", "client_received_ns"} <= names
    assert {"server_queue_ms", "server_service_ms", "server_total_ms"} <= names
    assert {"metric_source", "metric_qualification"} <= names
```

- [ ] **Step 3: Run both tests and confirm failure**

Run: `uv run pytest tests/test_records.py tests/test_arrow_schemas.py -q`

Expected: imports fail.

- [ ] **Step 4: Implement the Pydantic records**

Use UTC datetimes for run wall-clock metadata and monotonic integer nanoseconds only within the client process. Store server observations as durations in milliseconds unless the backend supplies absolute timestamps with a documented clock domain.

`RequestRecord` must include:

```python
class RequestRecord(BaseModel):
    schema_version: str
    run_id: str
    request_id: str
    seed: int
    workload_cell_id: str
    input_tokens: int
    output_tokens_max: int
    output_tokens_actual: int | None
    admitted_concurrency: int | None = None
    admitted_queue_length: int | None = None
    request_status: RequestStatus
    finish_reason: str | None = None
    client_send_ns: int
    client_first_token_ns: int | None = None
    client_received_ns: int | None = None
    client_ttft_ms: float | None = None
    client_total_ms: float | None = None
    server_queue_ms: float | None = None
    server_service_ms: float | None = None
    server_total_ms: float | None = None
    server_ttft_after_schedule_ms: float | None = None
    server_decode_ms: float | None = None
    server_tpot_ms: float | None = None
    metric_source: str
    metric_qualification: MetricQualification
    censored: bool = False
    error_type: str | None = None
```

Define complete `RunRecord` and `IterationRecord` from Section 12 of the design spec. Use strict non-negative validation and explicit enums.

`ServerTiming` contains nullable `queue_ms`, `ttft_after_schedule_ms`, `decode_ms`, `service_ms`, `total_ms`, and `tpot_ms` values plus `source` and `qualification`. The test factories use fixed IDs, seed 11, UTC timestamps, and internally consistent timing; overrides are merged before model validation.

- [ ] **Step 5: Implement matching Arrow schemas**

Map IDs and enums to strings, monotonic times to `int64`, durations to `float64`, counts to `int32`, booleans to `bool_`, and UTC run timestamps to `timestamp("us", tz="UTC")`. Attach `schema_version=1.0.0` metadata to every schema.

- [ ] **Step 6: Run contract tests and lint**

Run: `uv run pytest tests/test_records.py tests/test_arrow_schemas.py -q && uv run ruff check src tests`

Expected: all checks pass.

- [ ] **Step 7: Stop for review**

Compare every stored field against Sections 6 and 12 of the design spec. Reject any derived metric that would mix client and server clocks.

---

### Task 4: Derive latency metrics and enforce timestamp invariants

**Files:**
- Create: `src/paper1/latency.py`
- Create: `tests/test_latency.py`

**Interfaces:**
- Produces: `derive_client_metrics(record: RequestRecord) -> RequestRecord`.
- Produces: `apply_server_metrics(record: RequestRecord, metrics: ServerTiming) -> RequestRecord`.
- Produces: `validate_request_timing(record: RequestRecord, tolerance_ms: float = 0.01) -> list[str]`.
- Consumes: `RequestRecord` and `ServerTiming` from Task 3.

- [ ] **Step 1: Write clock-safe derivation tests**

```python
from paper1.latency import derive_client_metrics, validate_request_timing
from paper1.records import RequestRecord
from tests.factories import make_request


def test_client_metrics_use_only_client_clock() -> None:
    row = RequestRecord.model_validate({
        "schema_version": "1.0.0", "run_id": "r", "request_id": "q",
        "seed": 11, "workload_cell_id": "e0", "input_tokens": 8,
        "output_tokens_max": 4, "output_tokens_actual": 4,
        "request_status": "COMPLETED", "client_send_ns": 1_000_000,
        "client_first_token_ns": 3_000_000, "client_received_ns": 6_000_000,
        "metric_source": "client", "metric_qualification": "CLIENT_ONLY",
    })
    derived = derive_client_metrics(row)
    assert derived.client_ttft_ms == 2.0
    assert derived.client_total_ms == 5.0


def test_server_decomposition_detects_inconsistency() -> None:
    row = make_request(server_queue_ms=2.0, server_service_ms=7.0, server_total_ms=10.0)
    assert "server_total_ms != server_queue_ms + server_service_ms" in validate_request_timing(row)
```

- [ ] **Step 2: Run the test and confirm failure**

Run: `uv run pytest tests/test_latency.py -q`

Expected: module import failure.

- [ ] **Step 3: Implement derivation and validation**

Use `1_000_000 ns = 1 ms`. Enforce monotonic client timestamp order. For qualified server metrics enforce

```python
abs(server_total_ms - (server_queue_ms + server_service_ms)) <= tolerance_ms
```

and, when both parts exist, require

```python
abs(
    server_service_ms - (server_ttft_after_schedule_ms + server_decode_ms)
) <= tolerance_ms
```

within tolerance. Compute TPOT only when `output_tokens_actual > 1`.

- [ ] **Step 4: Run tests and lint**

Run: `uv run pytest tests/test_latency.py -q && uv run ruff check src tests`

Expected: all checks pass.

- [ ] **Step 5: Stop for review**

Confirm the implementation never calculates server queue time from client timestamps.

---

### Task 5: Create immutable run manifests and checksums

**Files:**
- Create: `src/paper1/artifacts.py`
- Create: `tests/test_artifacts.py`

**Interfaces:**
- Produces: `sha256_file(path: Path) -> str`.
- Produces: `write_json_atomic(path: Path, payload: Mapping[str, object]) -> None`.
- Produces: `finalize_run_bundle(run_dir: Path, manifest: Mapping[str, object]) -> Path`.
- Consumes: artifact paths created by later tasks.

- [ ] **Step 1: Write immutability and checksum tests**

```python
import json

import pytest

from paper1.artifacts import finalize_run_bundle, sha256_file


def test_finalize_writes_manifest_and_checksums(tmp_path) -> None:
    run_dir = tmp_path / "run-001"
    run_dir.mkdir()
    (run_dir / "requests.parquet").write_bytes(b"test")
    finalize_run_bundle(run_dir, {"run_id": "run-001", "schema_version": "1.0.0"})
    assert (run_dir / "manifest.json").exists()
    assert sha256_file(run_dir / "requests.parquet") in (run_dir / "SHA256SUMS").read_text()
    assert json.loads((run_dir / "manifest.json").read_text())["finalized"] is True


def test_finalized_bundle_cannot_be_finalized_twice(tmp_path) -> None:
    run_dir = tmp_path / "run-001"
    run_dir.mkdir()
    (run_dir / "requests.parquet").write_bytes(b"test")
    finalize_run_bundle(run_dir, {"run_id": "run-001", "schema_version": "1.0.0"})
    with pytest.raises(FileExistsError):
        finalize_run_bundle(run_dir, {"run_id": "run-001"})
```

- [ ] **Step 2: Run the tests and confirm failure**

Run: `uv run pytest tests/test_artifacts.py -q`

Expected: module import failure.

- [ ] **Step 3: Implement atomic manifest creation**

Write temporary files in the same directory, flush and `os.fsync`, then replace atomically. Sort checksum entries by relative POSIX path. Refuse finalization when `manifest.json` or `SHA256SUMS` already exists.

- [ ] **Step 4: Add secret-key rejection**

Before writing the manifest, recursively reject normalized exact keys `api_key`, `access_token`, `auth_token`, `secret`, `password`, and `authorization`, case-insensitively. Do not use substring matching because legitimate scientific fields include `input_tokens` and `output_tokens_actual`. Add a test that verifies rejection without printing the secret value.

- [ ] **Step 5: Run tests and lint**

Run: `uv run pytest tests/test_artifacts.py -q && uv run ruff check src tests`

Expected: all checks pass.

- [ ] **Step 6: Stop for review**

Inspect a temporary bundle and verify its paths are relative and portable.

---

### Task 6: Generate deterministic workloads and arrival schedules

**Files:**
- Create: `src/paper1/workload.py`
- Create: `tests/test_workload.py`

**Interfaces:**
- Produces: immutable `RequestSpec` and `ScheduledRequest` dataclasses.
- Produces: `poisson_schedule(rate_per_second: float, count: int, seed: int) -> list[float]`.
- Produces: `build_scheduled_requests(specs: Sequence[RequestSpec], offsets_s: Sequence[float]) -> list[ScheduledRequest]`.
- Consumes: exact prompt/token fixtures supplied by the experiment configuration.

- [ ] **Step 1: Write deterministic schedule tests**

```python
from paper1.workload import poisson_schedule


def test_poisson_schedule_is_seeded_and_open_loop() -> None:
    first = poisson_schedule(rate_per_second=5.0, count=5, seed=11)
    second = poisson_schedule(rate_per_second=5.0, count=5, seed=11)
    assert first == second
    assert first[0] >= 0
    assert all(a < b for a, b in zip(first, first[1:]))


def test_poisson_schedule_rejects_nonpositive_rate() -> None:
    with pytest.raises(ValueError, match="rate_per_second"):
        poisson_schedule(0.0, 5, 11)
```

- [ ] **Step 2: Run the tests and confirm failure**

Run: `uv run pytest tests/test_workload.py -q`

Expected: module import failure.

- [ ] **Step 3: Implement request and schedule contracts**

`RequestSpec` contains `request_id`, `prompt`, `expected_input_tokens`, `output_tokens_max`, `generation_mode`, `temperature`, and `deadline_ms`. `ScheduledRequest` adds an absolute offset from run start. Generate exponential inter-arrivals with a local `random.Random(seed)` instance; never use global random state.

- [ ] **Step 4: Add schedule property tests**

Verify zero-count behavior, increasing offsets, stable IDs, equal-length input arrays, and absence of dependence on completion times. Do not sleep in unit tests.

- [ ] **Step 5: Run tests and lint**

Run: `uv run pytest tests/test_workload.py -q && uv run ruff check src tests`

Expected: all checks pass.

- [ ] **Step 6: Stop for review**

Confirm that `expected_input_tokens` is verified against server-reported usage rather than treated as ground truth.

---

### Task 7: Implement the normalized streaming backend

**Files:**
- Create: `src/paper1/backends/__init__.py`
- Create: `src/paper1/backends/base.py`
- Create: `src/paper1/backends/openai_stream.py`
- Create: `tests/backends/test_openai_stream.py`
- Create: `tests/fakes.py`

**Interfaces:**
- Produces: `BackendResult`, containing content, usage, raw per-request metrics, client timestamps, finish reason, and error classification.
- Produces: protocol `InferenceBackend.generate(spec: RequestSpec) -> BackendResult`.
- Produces: `OpenAIStreamingBackend(base_url: str, model: str, api_key_env: str | None)`.
- Produces test doubles `FakeChunk`, `FakeAsyncStream`, `backend_with_fake_stream(...)`, and `make_spec(...)` in `tests/fakes.py`.
- Consumes: `RequestSpec` from Task 6.

- [ ] **Step 1: Write a streaming parser test with a fake async stream**

```python
import pytest

from tests.fakes import FakeAsyncStream, backend_with_fake_stream, make_spec


@pytest.mark.asyncio
async def test_streaming_backend_records_first_and_last_chunk(monkeypatch) -> None:
    stream = FakeAsyncStream.from_payloads(
        content_chunks=["one", " two"],
        usage={"prompt_tokens": 8, "completion_tokens": 2},
        metrics={
            "queue_time_ms": 3.0,
            "time_to_first_token_ms": 20.0,
            "generation_time_ms": 10.0,
            "mean_itl_ms": 10.0,
        },
    )
    backend = backend_with_fake_stream(stream)
    result = await backend.generate(make_spec(request_id="req-stream"))
    assert result.content == "one two"
    assert result.input_tokens == 8
    assert result.output_tokens_actual == 2
    assert result.client_send_ns < result.client_first_token_ns <= result.client_received_ns
    assert result.raw_metrics["queue_time_ms"] == 3.0
```

- [ ] **Step 2: Run the test and confirm failure**

Run: `uv run pytest tests/backends/test_openai_stream.py -q`

Expected: module import failure.

- [ ] **Step 3: Implement the backend interface**

Use `AsyncOpenAI` with `stream=True` and `stream_options={"include_usage": True}`. Record client timestamps with `time.perf_counter_ns()`. Read an API key only from the configured environment variable; for unauthenticated localhost servers pass a constant local dummy value directly without persisting it.

In `tests/fakes.py`, `FakeChunk` exposes the same `choices`, `usage`, and `model_extra` attributes read by the adapter. `FakeAsyncStream` implements `__aiter__`/`__anext__` over a fixed list of chunks. `backend_with_fake_stream` injects that stream without network access, and `make_spec` returns a valid eight-token, two-output-token request specification.

- [ ] **Step 4: Normalize failures without dropping requests**

Map timeout, connection, HTTP, cancellation, and unknown failures to explicit `RequestStatus`/`error_type` values. Return a record for every attempted request, including zero-token and censored responses.

- [ ] **Step 5: Add tests for missing usage, missing metrics, timeout, and cancellation**

Expected behavior: missing server metrics still yields client timing with `CLIENT_ONLY`; it never invents queue or service durations.

- [ ] **Step 6: Run backend tests and lint**

Run: `uv run pytest tests/backends/test_openai_stream.py -q && uv run ruff check src tests`

Expected: all checks pass.

- [ ] **Step 7: Stop for review**

Check captured payloads and logs to confirm prompts may be excluded from artifacts by configuration and credentials are absent.

---

### Task 8: Normalize and qualify vLLM per-request metrics

**Files:**
- Create: `src/paper1/telemetry.py`
- Create: `tests/test_telemetry.py`

**Interfaces:**
- Produces: `parse_vllm_metrics(raw: Mapping[str, object]) -> ServerTiming`.
- Produces: `qualify_server_timing(timing: ServerTiming) -> MetricQualification`.
- Consumes: the final vLLM streaming response metrics captured in Task 7.

- [ ] **Step 1: Write exact normalization tests**

```python
from paper1.telemetry import parse_vllm_metrics, qualify_server_timing


def test_vllm_metrics_define_w_s_and_t() -> None:
    timing = parse_vllm_metrics({
        "queue_time_ms": 3.0,
        "time_to_first_token_ms": 20.0,
        "generation_time_ms": 70.0,
        "mean_itl_ms": 7.0,
    })
    assert timing.queue_ms == 3.0
    assert timing.service_ms == 90.0
    assert timing.total_ms == 93.0
    assert qualify_server_timing(timing).value == "QUALIFIED_SERVER"


def test_missing_queue_time_is_client_only() -> None:
    timing = parse_vllm_metrics({"time_to_first_token_ms": 20.0})
    assert qualify_server_timing(timing).value == "CLIENT_ONLY"
```

- [ ] **Step 2: Run the tests and confirm failure**

Run: `uv run pytest tests/test_telemetry.py -q`

Expected: module import failure.

- [ ] **Step 3: Implement strict metric normalization**

For supported vLLM responses define:

```text
W = queue_time_ms
S = time_to_first_token_ms + generation_time_ms
T_server = W + S
```

Treat missing, negative, non-finite, or multi-sequence metrics as unqualified. Preserve the raw metric map for audit but expose only validated values to scientific analysis.

- [ ] **Step 4: Add a versioned capability record**

Write a function returning the exact vLLM version, command-line flags, endpoint type, whether streaming usage was enabled, and whether all timing fields were observed. Require `--enable-per-request-metrics` and usage-bearing final chunks for main vLLM qualification. Document that the feature's overhead must be measured by paired runs with metrics enabled and disabled before E3.

- [ ] **Step 5: Run tests and lint**

Run: `uv run pytest tests/test_telemetry.py -q && uv run ruff check src tests`

Expected: all checks pass.

- [ ] **Step 6: Stop for review**

Cross-check the installed vLLM version against its official per-request metrics documentation. If field semantics differ, create a version-specific parser and retain the raw response rather than silently adapting names.

---

### Task 9: Build the open-loop asynchronous runner

**Files:**
- Create: `src/paper1/runner.py`
- Create: `tests/test_runner.py`

**Interfaces:**
- Produces: `run_open_loop(schedule: Sequence[ScheduledRequest], backend: InferenceBackend, run_id: str, seed: int) -> list[RequestRecord]`.
- Consumes: `ScheduledRequest`, `InferenceBackend`, telemetry normalization, and latency derivation.
- Consumes test doubles from `tests/fakes.py`; extends that file with `ControlledBackend` and `make_schedule(offsets_s)`.

- [ ] **Step 1: Write a test proving dispatch does not wait for completion**

```python
import pytest

from paper1.runner import run_open_loop
from tests.fakes import ControlledBackend, make_schedule


@pytest.mark.asyncio
async def test_runner_dispatches_open_loop() -> None:
    backend = ControlledBackend(completion_delay_s=0.05)
    schedule = make_schedule(offsets_s=[0.0, 0.005, 0.010])
    rows = await run_open_loop(schedule, backend, run_id="r", seed=11)
    assert backend.dispatch_times[1] - backend.dispatch_times[0] < 0.02
    assert backend.dispatch_times[2] - backend.dispatch_times[1] < 0.02
    assert len(rows) == 3
```

- [ ] **Step 2: Run the test and confirm failure**

Run: `uv run pytest tests/test_runner.py -q`

Expected: module import failure.

- [ ] **Step 3: Implement absolute-time dispatch**

Capture one monotonic run origin. Create each request task at its precomputed absolute offset. Do not compute the next arrival after a response. Gather tasks with `return_exceptions=True`, normalize every failure into a `RequestRecord`, and retain original schedule order in the returned list.

- [ ] **Step 4: Track offered and admitted concurrency separately**

Maintain the number of outstanding client tasks as `offered_concurrency`. Populate `admitted_concurrency` and `admitted_queue_length` only from qualified engine telemetry; do not copy client concurrency into server-state fields.

- [ ] **Step 5: Add overload and cancellation tests**

Verify that rejected, timed-out, and cancelled requests remain in output; the offered schedule remains unchanged; and queue drain time is recorded outside the measurement-window duration.

- [ ] **Step 6: Run tests and lint**

Run: `uv run pytest tests/test_runner.py -q && uv run ruff check src tests`

Expected: all checks pass.

- [ ] **Step 7: Stop for review**

Inspect dispatch timestamps from the controlled test and verify there is no coordinated omission.

---

### Task 10: Write atomic Parquet run bundles

**Files:**
- Create: `src/paper1/storage.py`
- Create: `tests/test_storage.py`

**Interfaces:**
- Produces: `write_run_bundle(run_dir: Path, run: RunRecord, requests: Sequence[RequestRecord], iterations: Sequence[IterationRecord]) -> None`.
- Consumes: row models, Arrow schemas, and artifact finalization.
- Consumes: `make_run` and `make_request` from `tests/factories.py` for tests.

- [ ] **Step 1: Write round-trip and overwrite-protection tests**

```python
import pyarrow.parquet as pq
import pytest

from paper1.storage import write_run_bundle
from tests.factories import make_request, make_run


def test_run_bundle_round_trips_exact_schema(tmp_path) -> None:
    run_dir = tmp_path / "run-001"
    write_run_bundle(run_dir, make_run(), [make_request()], [])
    table = pq.read_table(run_dir / "requests.parquet")
    assert table.schema.metadata[b"schema_version"] == b"1.0.0"
    assert table.column("request_id").to_pylist() == ["req-001"]
    assert (run_dir / "SHA256SUMS").exists()


def test_run_bundle_refuses_existing_directory(tmp_path) -> None:
    run_dir = tmp_path / "run-001"
    write_run_bundle(run_dir, make_run(), [make_request()], [])
    with pytest.raises(FileExistsError):
        write_run_bundle(run_dir, make_run(), [make_request()], [])
```

- [ ] **Step 2: Run the tests and confirm failure**

Run: `uv run pytest tests/test_storage.py -q`

Expected: module import failure.

- [ ] **Step 3: Implement staging then finalization**

Write to a uniquely named sibling staging directory, validate row counts and schemas, finalize the manifest/checksums, then rename the complete directory atomically to `data/raw/$RUN_ID/`. Delete only the unfinalized staging directory on failure; never delete or overwrite a finalized run.

- [ ] **Step 4: Add cross-table integrity checks**

Require one `RunRecord`; unique request IDs; every request/iteration uses the same run ID; every iteration request ID exists in `requests.parquet`; and manifest row counts match Parquet metadata.

- [ ] **Step 5: Run tests and lint**

Run: `uv run pytest tests/test_storage.py -q && uv run ruff check src tests`

Expected: all checks pass.

- [ ] **Step 6: Stop for review**

Open the Parquet metadata and manifest from the test bundle and verify the schema version, row counts, and checksums.

---

### Task 11: Implement the E0 qualification command

**Files:**
- Create: `src/paper1/e0.py`
- Create: `src/paper1/cli.py`
- Create: `tests/test_e0.py`
- Modify: `tests/fakes.py`
- Modify: `pyproject.toml`

**Interfaces:**
- Produces: CLI `paper1 e0`.
- Produces: `run_e0(config: E0Config) -> QualificationReport`.
- Consumes: protocol, backend, runner, telemetry, records, and storage.
- Produces test helpers `run_e0_with_backend(tmp_path, backend, metrics)` and `valid_vllm_metrics()` in `tests/fakes.py`; they use the deterministic fake backend and never open a network socket.

- [ ] **Step 1: Write qualification-state tests**

```python
from tests.fakes import run_e0_with_backend, valid_vllm_metrics


def test_vllm_e0_requires_server_metrics(tmp_path) -> None:
    report = run_e0_with_backend(tmp_path, backend="vllm", metrics=None)
    assert report.status == "FAILED"
    assert "qualified server timing" in report.reasons


def test_mlx_e0_is_explicitly_pilot_only(tmp_path) -> None:
    report = run_e0_with_backend(tmp_path, backend="mlx", metrics=None)
    assert report.status == "PILOT_ONLY"


def test_vllm_e0_passes_with_consistent_metrics(tmp_path) -> None:
    report = run_e0_with_backend(tmp_path, backend="vllm", metrics=valid_vllm_metrics())
    assert report.status == "QUALIFIED_MAIN"
```

- [ ] **Step 2: Run the tests and confirm failure**

Run: `uv run pytest tests/test_e0.py -q`

Expected: module import failure.

- [ ] **Step 3: Implement E0 preflight**

Require a reachable `/models` endpoint, concrete model identifier, protocol file, unique run ID, writable staging directory, and empty final destination. For vLLM require per-request metrics in a one-request probe. For MLX mark server queue/service telemetry unavailable without failing client-side pilot qualification.

- [ ] **Step 4: Implement the 20-request smoke run**

Use fixed small prompts, output maximum 16, temperature zero, one sequential sanity request, then a small open-loop burst. Validate token usage, timestamp order, request cardinality, failure retention, server decomposition when available, Parquet round-trip, manifest, and checksums.

- [ ] **Step 5: Add the console entry point**

Configure:

```toml
[project.scripts]
paper1 = "paper1.cli:main"
```

The command accepts `--base-url`, `--model`, `--backend {mlx,vllm}`, `--protocol`, `--seed`, `--requests`, and `--output-root`. It prints paths and qualification reasons, never prompt contents or credentials.

- [ ] **Step 6: Run E0 tests and all local checks**

Run: `uv run pytest tests/test_e0.py -q && uv run ruff check src tests`

Expected: all checks pass.

- [ ] **Step 7: Run a live Mac pilot when MLX-LM is available**

Run:

```bash
uv run paper1 e0 \
  --base-url http://127.0.0.1:8080/v1 \
  --model "$PAPER1_MODEL_ID" \
  --backend mlx \
  --protocol configs/protocol-v1.toml \
  --seed 11 \
  --requests 20 \
  --output-root data/raw
```

Expected: `PILOT_ONLY`, 20 attempted request records, valid client timing, immutable run bundle, and an explicit statement that queue/service timing is not qualified.

- [ ] **Step 8: Run a live vLLM gate when NVIDIA access is available**

Start the version-pinned server with per-request metrics enabled, then run the same command with `--backend vllm`. Expected: `QUALIFIED_MAIN` only if all required metric fields are present and consistent. A failed gate blocks E1–E5 data collection; it does not get downgraded to a warning.

- [ ] **Step 9: Stop for review**

Review the E0 report, raw bundle, and server command/version manifest. Do not begin scientific runs from a `PILOT_ONLY` or `FAILED` backend.

---

### Task 12: Add the final WP0–WP1 readiness validator and protocol record

**Files:**
- Create: `src/paper1/readiness.py`
- Create: `tests/test_readiness.py`
- Create: `docs/protocols/protocol-v1.md`
- Create: `environment/README.md`
- Modify: `README.md`

**Interfaces:**
- Produces: CLI `paper1 validate-readiness --run-dir "$PAPER1_E0_RUN_DIR" --backend "$PAPER1_BACKEND"`.
- Produces: machine-readable `results/reports/$RUN_ID-readiness.json` and concise terminal report; the validator never writes into a finalized raw bundle.
- Consumes: protocol, schemas, QC functions, run artifacts, and qualification report.
- Produces local test fixtures `valid_bundle` and `mutate_bundle(bundle, mutation)` inside `tests/test_readiness.py`; each mutation rewrites checksums except the checksum-failure case so the asserted failure is isolated.

- [ ] **Step 1: Write a readiness failure matrix**

```python
import pytest

from paper1.readiness import validate_readiness


@pytest.mark.parametrize(
    ("mutation", "expected_reason"),
    [
        ("missing_checksum", "checksum verification failed"),
        ("wrong_schema", "schema version mismatch"),
        ("duplicate_request", "duplicate request_id"),
        ("missing_request", "attempted/completed accounting mismatch"),
        ("bad_timing", "server timing invariant failed"),
        ("client_only_vllm", "vLLM server timing is not qualified"),
    ],
)
def test_readiness_rejects_invalid_bundle(valid_bundle, mutation, expected_reason) -> None:
    mutate_bundle(valid_bundle, mutation)
    report = validate_readiness(valid_bundle, backend="vllm")
    assert report.ready is False
    assert expected_reason in report.reasons
```

- [ ] **Step 2: Run the test and confirm failure**

Run: `uv run pytest tests/test_readiness.py -q`

Expected: module import failure.

- [ ] **Step 3: Implement deterministic readiness checks**

Check protocol digest, schema versions, checksums, uniqueness, cross-table run IDs, attempted/completed/failed accounting, timestamp order, token-count constraints, required environment fields, backend capability, server-metric coverage, and E0 status. A main-ready report requires zero blocking reasons.

- [ ] **Step 4: Write the human-readable protocol record**

`docs/protocols/protocol-v1.md` must state RQ1–RQ4, inclusion/exclusion boundaries, oracle/online distinction, exact workload arrays, arrival processes, sample-size policy, splits, adequacy thresholds, E0 blocking rules, and the signatures required to freeze a main hardware/model/engine configuration. Record the protocol file's SHA-256 digest.

- [ ] **Step 5: Document environment capture**

`environment/README.md` must list commands for capturing macOS/Apple Silicon/MLX versions and Linux/GPU/driver/CUDA/vLLM versions; require immutable model revision; explain how to enable vLLM per-request metrics; and specify the paired metrics-on/metrics-off overhead experiment. It must state that raw command output is stored in the run bundle, not copied by hand into the manuscript.

- [ ] **Step 6: Update the project README status**

After all local tests pass, mark the WP0/WP1 software foundation complete but keep experimental status as `not started`. Link the protocol, plan, and first E0 report. Only mark the main backend qualified after a successful live vLLM E0 run.

- [ ] **Step 7: Run the complete local acceptance suite**

Run:

```bash
uv run pytest -q
uv run ruff check src tests
PAPER1_E0_RUN_DIR="$(find data/raw -mindepth 1 -maxdepth 1 -type d | sort | tail -n 1)"
uv run paper1 validate-readiness --run-dir "$PAPER1_E0_RUN_DIR" --backend mlx
```

Expected: all unit and contract tests pass; lint passes; the Mac report returns `PILOT_ONLY` rather than falsely returning main-ready.

- [ ] **Step 8: Run the main-backend acceptance suite when available**

Run the validator on the actual vLLM E0 bundle. Expected: `ready=true`, no blocking reasons, qualified server-metric coverage for every successfully completed request, and verified checksums.

- [ ] **Step 9: Stop for supervisor/researcher gate**

Approve WP0–WP1 only after reviewing the protocol digest, concrete hardware/model/engine revisions, E0 qualification report, and telemetry-overhead result. E1 data collection starts under a new plan.

---

## Acceptance Criteria

WP0–WP1 are complete only when all of the following are true:

1. `uv run pytest -q` and `uv run ruff check src tests` pass.
2. `configs/protocol-v1.toml` matches the approved design and its digest is recorded.
3. Request, run, and iteration schemas are versioned and round-trip through Parquet.
4. Client and server clock domains remain separate.
5. No missing server metric is silently imputed.
6. The load generator dispatches from a precomputed open-loop schedule.
7. Every attempted request produces a retained success, rejection, timeout, cancellation, or error record.
8. Raw bundles are finalized atomically and cannot be overwritten.
9. A Mac/MLX E0 produces a valid `PILOT_ONLY` bundle.
10. Before E1–E5 on NVIDIA, a vLLM E0 produces `QUALIFIED_MAIN` with exact version/configuration metadata.
11. The paired vLLM metrics-on/metrics-off check quantifies instrumentation overhead.
12. The researcher explicitly approves the protocol digest and concrete main-platform manifest.

## Out-of-Scope Follow-on Plans

After this plan passes, create separate plans for:

- WP2 Mac pilot workload construction and stability analysis;
- WP3 NVIDIA calibration and adaptive experimental design;
- WP4 oracle/online distribution fitting and frozen evaluation;
- WP5 M/G/1, FCFS discrete-event simulation, and queueing validation;
- WP6 iteration-level modeling only if the Model A gate fails;
- WP7 external validation and transfer analysis;
- WP8 manuscript and reproducibility package.
