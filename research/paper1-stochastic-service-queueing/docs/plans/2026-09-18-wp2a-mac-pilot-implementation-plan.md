# WP2-A Mac Pilot Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use `superpowers:subagent-driven-development` (recommended) or `superpowers:executing-plans` to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build a reproducible, bounded Mac/MLX pipeline pilot for the approved 4-by-3 natural-EOS workload, ending with a 12-cell smoke run and stopping before the long 720-attempt pilot series.

**Architecture:** Add a pilot-specific configuration, deterministic prompt-bank builder, sequential orchestrator, checksummed auxiliary bundle artifacts, and an independent pilot validator/report. Reuse the existing tokenizer contract, `RequestSpec`, normalization, backend and Parquet schemas; preserve E0 and open-loop behavior. The full pilot is exposed by the CLI but requires a separate user-authorized live execution after the smoke report is reviewed.

**Tech Stack:** Python 3.12, Pydantic 2, PyArrow, OpenAI-compatible streaming client, MLX-LM 0.31.3, Transformers 5.17.0 in the isolated `.venv-mlx`, pytest, pytest-asyncio, Ruff.

**Spec:** [`docs/specs/2026-09-18-wp2a-mac-pilot-design.md`](../specs/2026-09-18-wp2a-mac-pilot-design.md)

**Research-document amendment:** [P1-A01 (2026-09-20)](../decisions/2026-09-20-p1-a01-information-queueing-amendment.md) corrects the parent model's information/queueing boundaries. It changes no pilot constants, runtime behavior, raw evidence or Task 7 authorization. "Preserve protocol v1 bytes" below refers to the hashed TOML, not a prohibition on explicitly versioned scientific-document corrections.

## Global Constraints

- Preserve protocol v1 bytes and SHA-256 `34fcbdb333fd5b1bb4eeeb62e702931a1bb250c9bb68d5e5373408a2e6dff1c0`.
- Preserve schema version `1.0.0`; do not add or repurpose Parquet columns.
- Mac grid: input tokens `64, 256, 1024, 4096`; output caps `32, 128, 512`; workload seeds `11, 29, 47`.
- Natural EOS only; temperature `0`; no per-request model seed; sequential closed loop with one outstanding attempt.
- Pilot attempts: `20` per cell per run label; warm-up minimum `200`, maximum `400`; deadline field `60000 ms`; request limit `120 s`; run limit `45 min`.
- Prompt bank: two synthetic families, ten variants per family for each input length and seed; prompts reused across output caps.
- Persist all attempted requests and all failures; never create rows for undispatched requests.
- All pilot evidence has usage scope `PILOT_DEBUG`; do not report service time, waiting time, p95/p99 or deadline reliability.
- MLX remains `CLIENT_ONLY`; server queue/service/total fields remain null.
- No new production dependency, model download, engine replacement, schema migration, commit, merge or push.
- Existing user changes and historical E0/tokenizer artifacts must remain intact.

## File map

| File | Responsibility |
| --- | --- |
| `configs/wp2a-mac-pilot-v1.toml` | Approved pilot constants only |
| `src/paper1/pilot_config.py` | Strict pilot config parsing and protocol cross-check |
| `src/paper1/pilot_workload.py` | Deterministic prompt banks, planned cells and execution order |
| `src/paper1/storage.py` | Backward-compatible checksummed auxiliary artifact support |
| `src/paper1/pilot.py` | Warm-up gate, sequential execution, stops and immutable publication |
| `src/paper1/pilot_validation.py` | Read-only accounting/checksum/semantic validation and JSON report |
| `src/paper1/pilot_report.py` | Descriptive Markdown report without forbidden statistical claims |
| `src/paper1/cli.py` | `pilot-prepare`, `pilot-inventory`, `pilot-smoke`, `pilot-run`, `validate-pilot` |
| `tests/test_pilot_*.py` | Focused red/green behavior tests |
| `experiments/run_wp2a_smoke.sh` | Exact local MLX smoke invocation; no full-pilot loop |
| `results/reports/` | External validator and smoke reports, never raw-bundle mutation |

---

### Task 1: Strict pilot configuration and protocol binding

**Files:**
- Create: `configs/wp2a-mac-pilot-v1.toml`
- Create: `src/paper1/pilot_config.py`
- Create: `tests/test_pilot_config.py`

**Interfaces:**
- Produces: `PilotConfig`, `PilotConfigSnapshot`, `load_pilot_config(path)`, and `load_pilot_config_snapshot(path)`.
- Consumes: `ProtocolConfig` and `load_protocol_snapshot()` from `paper1.protocol`.

- [ ] **Step 1: Write failing tests for the exact approved constants and digest binding**

```python
def test_wp2a_config_matches_approved_design() -> None:
    snapshot = load_pilot_config_snapshot(Path("configs/wp2a-mac-pilot-v1.toml"))
    assert snapshot.config.input_lengths == [64, 256, 1024, 4096]
    assert snapshot.config.output_max_lengths == [32, 128, 512]
    assert snapshot.config.seeds == [11, 29, 47]
    assert snapshot.config.attempts_per_cell == 20
    assert snapshot.config.warmup_min_completions == 200
    assert snapshot.config.warmup_max_attempts == 400
    assert snapshot.config.request_timeout_s == 120
    assert snapshot.config.run_timeout_s == 2700
    assert snapshot.config.generation_mode == "NATURAL_EOS"
    assert snapshot.config.temperature == 0.0
    assert snapshot.config.request_seed_enabled is False


def test_pilot_config_must_match_parent_protocol_grid(tmp_path: Path) -> None:
    config = valid_pilot_toml().replace("input_lengths = [64, 256, 1024, 4096]", "input_lengths = [64]")
    path = tmp_path / "pilot.toml"
    path.write_text(config)
    with pytest.raises(ValueError, match="parent protocol"):
        load_pilot_config_snapshot(path, protocol_path=Path("configs/protocol-v1.toml"))
```

Also test: unknown TOML keys; duplicate/non-increasing grid values; seed mismatch; attempts other than 20; warm-up maximum below minimum; nonpositive block size/time limits; generation mode other than `NATURAL_EOS`; nonzero temperature; enabled request seed; digest change when one byte changes.

- [ ] **Step 2: Run the tests and verify the missing module/config failure**

Run:

```bash
PYTHONDONTWRITEBYTECODE=1 .venv/bin/pytest tests/test_pilot_config.py -q -p no:cacheprovider
```

Expected: collection fails because `paper1.pilot_config` does not exist.

- [ ] **Step 3: Add the exact pilot TOML**

```toml
schema_version = "1.0.0"
usage_scope = "PILOT_DEBUG"
input_lengths = [64, 256, 1024, 4096]
output_max_lengths = [32, 128, 512]
seeds = [11, 29, 47]
attempts_per_cell = 20
prompt_families = ["SUMMARIZE_NOTES", "LIST_PROPERTIES"]
variants_per_family = 10
generation_mode = "NATURAL_EOS"
temperature = 0.0
request_seed_enabled = false
client_deadline_ms = 60000.0
request_timeout_s = 120
run_timeout_s = 2700
warmup_input_tokens = 256
warmup_output_max = 32
warmup_min_completions = 200
warmup_max_attempts = 400
warmup_block_size = 20
warmup_relative_median_tolerance = 0.10
warmup_max_seconds = 900
consecutive_failure_limit = 3
target_load = 1.0
target_load_kind = "outstanding_client_request_limit"
arrival_process = "SEQUENTIAL_CLOSED_LOOP_PILOT"
```

- [ ] **Step 4: Implement strict models and byte-level snapshots**

Use `ConfigDict(extra="forbid", allow_inf_nan=False)`. Define:

```python
class PilotConfig(BaseModel):
    schema_version: str
    usage_scope: Literal["PILOT_DEBUG"]
    input_lengths: list[int]
    output_max_lengths: list[int]
    seeds: list[int]
    attempts_per_cell: int
    prompt_families: list[Literal["SUMMARIZE_NOTES", "LIST_PROPERTIES"]]
    variants_per_family: int
    generation_mode: Literal["NATURAL_EOS"]
    temperature: float
    request_seed_enabled: Literal[False]
    client_deadline_ms: float
    request_timeout_s: int
    run_timeout_s: int
    warmup_input_tokens: int
    warmup_output_max: int
    warmup_min_completions: int
    warmup_max_attempts: int
    warmup_block_size: int
    warmup_relative_median_tolerance: float
    warmup_max_seconds: int
    consecutive_failure_limit: int
    target_load: float
    target_load_kind: Literal["outstanding_client_request_limit"]
    arrival_process: Literal["SEQUENTIAL_CLOSED_LOOP_PILOT"]


@dataclass(frozen=True, slots=True)
class PilotConfigSnapshot:
    config: PilotConfig
    digest: str
    protocol_digest: str
```

`load_pilot_config_snapshot(path, protocol_path=Path("configs/protocol-v1.toml"))` reads each file once, hashes the loaded bytes, validates exact equality with the parent Mac grid/seeds/warm-up minimum, and returns the snapshot. It rejects changes to the locked pilot constants rather than treating the file as a user-tunable experiment.

- [ ] **Step 5: Verify Task 1 and review without committing**

```bash
PYTHONDONTWRITEBYTECODE=1 .venv/bin/pytest tests/test_pilot_config.py tests/test_protocol.py -q -p no:cacheprovider
.venv/bin/ruff check --no-cache src/paper1/pilot_config.py tests/test_pilot_config.py
git diff --check
git status --short
```

Expected: tests and Ruff pass; protocol v1 digest is unchanged. Do not stage or commit.

---

### Task 2: Deterministic exact-token prompt banks and planned workload

**Files:**
- Create: `src/paper1/pilot_workload.py`
- Create: `tests/test_pilot_workload.py`
- Modify: `src/paper1/tokenization.py`
- Modify: `tests/test_tokenization.py`

**Interfaces:**
- Consumes: `PilotConfig`, an injected `count_tokens(prompt: str) -> int`, and existing `RequestSpec`.
- Produces: `PromptEntry`, `PlannedAttempt`, `build_prompt_bank()`, `build_smoke_prompt_bank()`, `build_warmup_prompt()`, `build_measurement_plan()`, `canonical_json_bytes()`, and `verify_prompt_bank()`.

- [ ] **Step 1: Write failing pure tests for deterministic, distinct, exact-token prompt banks**

Test these contracts:

```python
def test_prompt_bank_has_twenty_distinct_variants_per_seed_and_input() -> None:
    bank = build_prompt_bank(config, seed=11, count_tokens=fake_counter)
    assert len(bank) == 4 * 20
    assert Counter(entry.family for entry in bank) == {
        PromptFamily.SUMMARIZE_NOTES: 40,
        PromptFamily.LIST_PROPERTIES: 40,
    }
    assert {(entry.input_tokens, entry.variant_index) for entry in bank} == {
        (length, index) for length in [64, 256, 1024, 4096] for index in range(20)
    }
    assert len({entry.prompt_sha256 for entry in bank}) == len(bank)
    assert all(fake_counter(entry.prompt) == entry.input_tokens for entry in bank)


def test_measurement_plan_is_twenty_complete_shuffled_rounds() -> None:
    plan = build_measurement_plan(config, prompt_bank, seed=11, smoke=False)
    assert len(plan) == 240
    assert all(len([row for row in plan if row.round_index == index]) == 12 for index in range(20))
    cell_counts = Counter((row.input_tokens, row.output_tokens_max) for row in plan)
    assert len(cell_counts) == 12
    assert set(cell_counts.values()) == {20}
    assert max_consecutive_same_cell(plan) == 1
```

Also test: same inputs produce byte-identical bank/plan; different seed changes content/order; the same prompt IDs are paired across three caps; variant text occurs before padding; no duplicate IDs/text; smoke plan has exactly 12 rows and uses a separate `smoke-` ID namespace; missing/changed/extra bank rows fail verification; unreachable budget raises; the complete workload inventory includes planned sequence indexes and zero fabricated observations.

`build_prompt_bank()` returns the 80 measurement prompts. `build_smoke_prompt_bank()` returns four separate prompts, one for each input length, with IDs and content not present in the measurement bank. `build_warmup_prompt()` returns one separately identified 256-token reference prompt. Each builder verifies the full chat-formatted count before returning.

- [ ] **Step 2: Run tests and verify red**

```bash
PYTHONDONTWRITEBYTECODE=1 .venv/bin/pytest tests/test_pilot_workload.py tests/test_tokenization.py -q -p no:cacheprovider
```

Expected: imports or new behavior fail.

- [ ] **Step 3: Add bounded exact-token construction to the tokenizer helper**

Keep `count_chat_input_tokens()` unchanged. Add:

```python
def fit_prompt_to_token_budget(
    *,
    target: int,
    prefix: str,
    content_units: Sequence[str],
    count_tokens: Callable[[str], int],
    padding_units: Sequence[str] = (" detail", " note", " item", "."),
    max_candidates: int = 20_000,
) -> str:
```

The function tokenizes every full candidate, uses deterministic bounded search, does not assume BPE additivity/monotonicity, and returns only an exact target. It raises with the target and candidate limit when unreachable.

- [ ] **Step 4: Implement immutable workload types and canonical serialization**

```python
class PromptFamily(str, Enum):
    SUMMARIZE_NOTES = "SUMMARIZE_NOTES"
    LIST_PROPERTIES = "LIST_PROPERTIES"


@dataclass(frozen=True, slots=True)
class PromptEntry:
    prompt_id: str
    seed: int
    input_tokens: int
    variant_index: int
    family: PromptFamily
    prompt: str
    prompt_sha256: str


@dataclass(frozen=True, slots=True)
class PlannedAttempt:
    sequence_index: int
    round_index: int
    request_id: str
    prompt_id: str
    workload_cell_id: str
    input_tokens: int
    output_tokens_max: int
    phase: Literal["MEASUREMENT", "SMOKE"]
```

`canonical_json_bytes()` emits UTF-8 JSON with sorted keys, compact separators and a final newline. IDs include config version, seed, input, family, variant, cap and phase but no timestamps. `workload_cell_id` is `lin-{input_tokens}__loutmax-{output_tokens_max}__natural-eos`.

- [ ] **Step 5: Implement the two synthetic families and seeded round layout**

Use fixed local vocabularies of neutral objects, colors, locations and numeric properties. The instruction and early notes vary by seed/family/index; deterministic padding only closes the token budget. `build_measurement_plan()` uses `random.Random(seed)` and independently shuffles the 12 cells within each round. It validates the full 4-by-3 grid before returning.

- [ ] **Step 6: Verify Task 2 using fake and real pinned tokenizers**

```bash
PYTHONDONTWRITEBYTECODE=1 .venv/bin/pytest tests/test_pilot_workload.py tests/test_tokenization.py -q -p no:cacheprovider
.venv/bin/ruff check --no-cache src/paper1/pilot_workload.py src/paper1/tokenization.py tests/test_pilot_workload.py tests/test_tokenization.py
HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src \
  .venv-mlx/bin/python - <<'PY'
from pathlib import Path
from transformers import AutoTokenizer
from paper1.pilot_config import load_pilot_config
from paper1.pilot_workload import build_prompt_bank
from paper1.tokenization import count_chat_input_tokens

snapshot = Path("/Users/quangtuan/.cache/huggingface/hub/models--mlx-community--Qwen2.5-3B-Instruct-4bit/snapshots/4f83f8f146fdf28b512a06562b671d7af4fab457")
tokenizer = AutoTokenizer.from_pretrained(snapshot, local_files_only=True, trust_remote_code=False)
config = load_pilot_config(Path("configs/wp2a-mac-pilot-v1.toml"))
bank = build_prompt_bank(
    config,
    seed=11,
    count_tokens=lambda prompt: count_chat_input_tokens(tokenizer, prompt),
)
assert len(bank) == 80
assert all(count_chat_input_tokens(tokenizer, row.prompt) == row.input_tokens for row in bank)
print("80/80 exact-token prompts verified with the pinned tokenizer")
PY
```

Expected: all 80 prompts for seed 11 re-count exactly with the pinned tokenizer and no server is contacted. The immutable prepared-directory behavior is added and verified through `pilot-prepare` in Task 6. Do not stage or commit.

---

### Task 3: Checksummed auxiliary artifacts inside immutable bundles

**Files:**
- Modify: `src/paper1/storage.py`
- Modify: `tests/test_storage.py`

**Interfaces:**
- Changes `write_run_bundle()` by adding a backward-compatible keyword-only argument `artifacts: Mapping[str, bytes] | None = None`.
- E0 callers remain source-compatible and emit the same three-Parquet bundle shape.
- Pilot callers supply `pilot-config.toml`, the phase-specific prompt bank, `planned-workload.json`, `execution-summary.json`, `environment.json`, and `warmup-prompt.json` for full runs.

- [ ] **Step 1: Write failing storage security and integrity tests**

```python
def test_bundle_checksums_auxiliary_artifacts(tmp_path: Path) -> None:
    write_run_bundle(
        tmp_path / "run",
        make_run(),
        [make_request()],
        [],
        artifacts={"evidence/prompt-bank.json": b'{"version":1}\n'},
    )
    sums = (tmp_path / "run/SHA256SUMS").read_text()
    assert "evidence/prompt-bank.json" in sums
    assert json.loads((tmp_path / "run/manifest.json").read_text())["artifact_files"] == {
        "evidence/prompt-bank.json": {"byte_count": 14}
    }
```

Parametrize rejection for absolute paths; `..`; empty/dot paths; reserved `manifest.json` and `SHA256SUMS`; Parquet filenames; duplicate normalized paths; directory/symlink collisions. Assert no published target and no auxiliary file outside staging.

- [ ] **Step 2: Run storage tests and verify red**

```bash
PYTHONDONTWRITEBYTECODE=1 .venv/bin/pytest tests/test_storage.py -q -p no:cacheprovider
```

- [ ] **Step 3: Implement staging-only auxiliary writes**

Validate every relative POSIX path before creating staging content. Write bytes with exclusive creation, create only validated parents under staging, and add `artifact_files: {path: {byte_count}}` to the manifest. Let `finalize_run_bundle()` hash all files. On any error before finalization, remove only the unique staging directory; never touch an existing target.

- [ ] **Step 4: Verify the unchanged E0 readiness contract with extra artifacts**

No readiness source change is expected: its manifest reader already permits additional top-level metadata, requires exactly the three declared Parquet entries, and checks every SHA line. Add a storage integration assertion that the historical manifest shape is unchanged when `artifacts=None`, then run the existing readiness suite to prove compatibility. Extra checksummed pilot artifacts do not make an MLX bundle main-ready.

- [ ] **Step 5: Verify backward compatibility**

```bash
PYTHONDONTWRITEBYTECODE=1 .venv/bin/pytest tests/test_storage.py tests/test_artifacts.py tests/test_readiness.py tests/test_e0.py -q -p no:cacheprovider
.venv/bin/ruff check --no-cache src/paper1/storage.py tests/test_storage.py
shasum -a 256 -c SHA256SUMS
```

Run the checksum command inside the historical E0 directory. Expected: all historical hashes remain `OK`; no historical file changes. Do not stage or commit.

---

### Task 4: Sequential orchestration, warm-up gate and bounded stops

**Files:**
- Create: `src/paper1/pilot.py`
- Create: `tests/test_pilot.py`
- Modify: `tests/fakes.py`

**Interfaces:**
- Consumes: `InferenceBackend`, `PilotConfigSnapshot`, verified phase-specific prompt-bank bytes, optional warm-up-prompt bytes, planned-workload bytes, protocol snapshot, and canonical environment-manifest bytes.
- Produces: `PilotExecutionReport` and `run_pilot(config: PilotRunConfig) -> PilotExecutionReport`.
- Reuses: `run_open_loop()` with one `ScheduledRequest(offset_s=0.0)` at a time; `write_run_bundle()` with auxiliary artifacts.

- [ ] **Step 1: Write failing tests for one-outstanding-request and timeout normalization**

```python
async def test_pilot_never_has_more_than_one_outstanding_attempt() -> None:
    backend = ConcurrencyTrackingBackend(delay_s=0.001)
    report = await run_pilot(minimal_config(backend=backend, warmup_min=0, smoke=True))
    assert backend.maximum_active == 1
    assert report.attempted_measurement == 12


async def test_attempt_timeout_is_retained_as_timed_out() -> None:
    backend = ControlledBackend(completion_delay_s=60)
    report = await run_pilot(minimal_config(backend=backend, request_timeout_s=0.01))
    row = report.requests[0]
    assert row.request_status is RequestStatus.TIMED_OUT
    assert row.censored is True
    assert row.error_type == "PilotAttemptTimeout"
```

Also test: timed-out inner tasks are cancelled/drained; user cancellation retains the active attempt and stops new dispatch; three consecutive failures stop the run; a success resets the consecutive counter; token mismatch/missing completed usage stops after the offending row; run-time limit stops before the next attempt; no undispatched row appears in Parquet; prompt/config/environment digests bind to the run; no per-request seed enters the backend payload.

- [ ] **Step 2: Write failing tests for the warm-up state machine**

Cover `199` valid completions (cannot pass), `200` stable completions (passes), exactly `400` unstable attempts (fails), a block with one failure (not eligible), relative median denominator floor `1 ms`, TTFT instability with stable total time, total-time instability with stable TTFT, and the 15-minute limit.

Use the pure interface:

```python
@dataclass(frozen=True, slots=True)
class WarmupDecision:
    passed: bool
    terminal: bool
    reason: str
    attempts: int
    valid_completions: int


def evaluate_warmup(rows: Sequence[RequestRecord], config: PilotConfig, elapsed_s: float) -> WarmupDecision:
```

- [ ] **Step 3: Run the focused tests and verify red**

```bash
PYTHONDONTWRITEBYTECODE=1 .venv/bin/pytest tests/test_pilot.py -q -p no:cacheprovider
```

- [ ] **Step 4: Implement a timeout wrapper that drains the underlying backend task**

Define `_generate_with_timeout(backend, spec, timeout_s) -> BackendResult`. Use `asyncio.wait()` rather than relying on `wait_for()` because the installed backend converts cancellation into a returned `CANCELLED` result. At timeout, cancel and await the inner task, retain any observable partial token/content metadata, but normalize status to `TIMED_OUT`, `censored=True`, and `error_type="PilotAttemptTimeout"`. Then pass the normalized result through a one-result `InferenceBackend` adapter to existing `run_open_loop()` so record construction stays centralized.

- [ ] **Step 5: Implement warm-up and measurement control flow**

Define:

```python
@dataclass(frozen=True, slots=True)
class PilotRunConfig:
    backend: InferenceBackend
    backend_kind: BackendKind
    model: str
    protocol_path: Path
    pilot_config_path: Path
    prompt_bank_path: Path
    warmup_prompt_path: Path | None
    planned_workload_path: Path
    environment_manifest_path: Path
    output_root: Path
    seed: int
    smoke: bool = False
    run_id: str = field(default_factory=lambda: f"wp2a-{uuid.uuid4().hex}")


@dataclass(frozen=True, slots=True)
class PilotExecutionReport:
    status: Literal["COMPLETE_UNVALIDATED", "SMOKE_COMPLETE_UNVALIDATED", "WARMUP_NOT_STABLE", "PARTIAL", "FAILED"]
    reasons: tuple[str, ...]
    run_id: str
    run_dir: Path | None
    planned_measurement: int
    attempted_measurement: int
    completed_measurement: int
    undispatched_measurement: int
    warmup_attempted: int
```

Smoke skips warm-up and requires exactly one attempt for each of 12 cells. Full mode executes warm-up then the 240-row measurement plan for one seed. Use separate `workload_cell_id="warmup-reference"` for warm-up. Store warm-up and measurement rows in the same requests Parquet; the checksummed planned-workload and execution-summary artifacts identify phase membership.

- [ ] **Step 6: Build the schema-v1 `RunRecord` without relabeling client metrics**

Use `arrival_process="SEQUENTIAL_CLOSED_LOOP_PILOT"`, `target_load=1.0`, `generation_mode=NATURAL_EOS`, and `deadlines_ms=[60000.0]`. Put `target_load_kind`, usage scope, config/protocol/prompt/workload/environment digests, phase counts and no-request-seed statement in canonical `workload_config_json`. Set `measurement_window_*` only around measurement/smoke attempts. MLX server fields stay null in request rows.

Map terminal execution to the existing enum: full success and smoke success → `RunStatus.COMPLETED`; warm-up/stopping with retained rows → `RunStatus.ABORTED`; pre-dispatch validation failure → no bundle and `FAILED`. The finer pilot status lives in `execution-summary.json` and the external validation report.

- [ ] **Step 7: Publish all evidence atomically**

Auxiliary files inside the finalized bundle:

```text
evidence/protocol.toml
evidence/pilot-config.toml
evidence/prompt-bank.json
evidence/warmup-prompt.json  # full runs only
evidence/planned-workload.json
evidence/execution-summary.json
evidence/environment.json
```

Use the exact loaded bytes for every input artifact and compute digests from those same bytes. Reject a model snapshot/config mismatch before dispatch. The published bundle includes partial attempts when a runtime stop occurs; validation failures before dispatch create no raw bundle.

- [ ] **Step 8: Verify Task 4**

```bash
PYTHONDONTWRITEBYTECODE=1 .venv/bin/pytest tests/test_pilot.py tests/test_runner.py tests/test_storage.py -q -p no:cacheprovider
.venv/bin/ruff check --no-cache src/paper1/pilot.py tests/test_pilot.py tests/fakes.py
git diff --check
```

Expected: bounded stop behavior is deterministic under fake clocks/backends; no live model is contacted. Do not stage or commit.

---

### Task 5: Independent pilot validation and bounded reporting

**Files:**
- Create: `src/paper1/pilot_validation.py`
- Create: `src/paper1/pilot_report.py`
- Create: `tests/test_pilot_validation.py`
- Create: `tests/test_pilot_report.py`

**Interfaces:**
- Produces: `PilotValidationReport`, `validate_pilot_bundle(run_dir, report_root)`, and `render_pilot_markdown(validation, requests) -> str`.
- Reads raw bundles but writes reports only under the external `report_root`.

- [ ] **Step 1: Write failing validator tests using real temporary bundles**

Test an accepted complete smoke bundle and independent failures for: changed SHA; missing/extra artifact; protocol/config/prompt/workload digest mismatch; duplicate planned index/request ID; observed request not planned; fabricated row for undispatched work; attempted + undispatched != planned; warm-up included in measurement count; wrong 12-cell smoke grid; wrong 240-row full grid; completed token mismatch; output above cap; `offered_concurrency != 1`; non-null server metric; qualification other than `CLIENT_ONLY`; full success without a passing warm-up; existing report root inside raw bundle; report overwrite attempt.

- [ ] **Step 2: Run validator tests and verify red**

```bash
PYTHONDONTWRITEBYTECODE=1 .venv/bin/pytest tests/test_pilot_validation.py -q -p no:cacheprovider
```

- [ ] **Step 3: Implement read-only validation with exact accounting**

```python
@dataclass(frozen=True, slots=True)
class PilotValidationReport:
    valid: bool
    status: Literal["PILOT_PIPELINE_VERIFIED", "SMOKE_VERIFIED", "PARTIAL", "FAILED"]
    reasons: tuple[str, ...]
    run_id: str
    report_path: Path
```

Read each file once where feasible, verify `SHA256SUMS`, exact Arrow schemas and all artifact semantics. Never edit raw evidence. `PILOT_PIPELINE_VERIFIED` requires a full 240-attempt measurement plan for one seed, a passed warm-up, no token mismatch, exact accounting and all checks. `SMOKE_VERIFIED` requires exactly 12 planned/attempted cells and no warm-up. A partial bundle can be internally valid but is never promoted to either verified status.

- [ ] **Step 4: Write report-language tests before the renderer**

Assert the Markdown contains attempted/completed/failed/undispatched counts, per-cell counts, EOS/cap stop counts, client mean/median/min/max, warm-up exclusion, and explicit `CLIENT_ONLY`/missing server metrics. Assert it does not contain `p95`, `p99`, `service time =`, `waiting time =`, or a deadline-probability estimate.

- [ ] **Step 5: Implement the descriptive renderer**

Only summarize measurement or smoke rows, never warm-up. Group by input and output cap. Label all durations `client-observed`. Report timeout/rejection/censoring counts and the exact pilot scope. Do not compare cells inferentially or fit a distribution.

- [ ] **Step 6: Verify Task 5**

```bash
PYTHONDONTWRITEBYTECODE=1 .venv/bin/pytest tests/test_pilot_validation.py tests/test_pilot_report.py -q -p no:cacheprovider
.venv/bin/ruff check --no-cache src/paper1/pilot_validation.py src/paper1/pilot_report.py tests/test_pilot_validation.py tests/test_pilot_report.py
```

Expected: clean independent validation and bounded report language. Do not stage or commit.

---

### Task 6: CLI workflow, dry-run inventory and smoke script

**Files:**
- Modify: `src/paper1/cli.py`
- Modify: `tests/test_cli.py`
- Create: `experiments/run_wp2a_smoke.sh`
- Modify: `README.md`

**Interfaces:**
- Adds commands: `pilot-prepare`, `pilot-inventory`, `pilot-smoke`, `pilot-run`, `validate-pilot`.
- Does not change `e0` or `validate-readiness` arguments/exit behavior.

- [ ] **Step 1: Write failing CLI parsing and dispatch tests**

Required command contracts:

```text
paper1 pilot-prepare --pilot-config PATH --protocol PATH --model-snapshot PATH --output-root PATH
paper1 pilot-inventory --pilot-config PATH --prompt-bank PATH --planned-workload PATH --seed {11,29,47} [--smoke]
paper1 pilot-smoke --base-url URL --model PATH --protocol PATH --pilot-config PATH --prompt-bank PATH --planned-workload PATH --environment-manifest PATH --seed {11,29,47} --output-root PATH
paper1 pilot-run   --base-url URL --model PATH --protocol PATH --pilot-config PATH --prompt-bank PATH --warmup-prompt PATH --planned-workload PATH --environment-manifest PATH --seed {11,29,47} --output-root PATH --confirm-full-pilot
paper1 validate-pilot --run-dir PATH --report-root PATH
```

Test that `pilot-run` rejects missing `--confirm-full-pilot`, smoke cannot load a 240-row plan, full run cannot load a 12-row plan, output roots that already contain the run ID fail, and CLI errors do not echo prompt content or environment payloads.

- [ ] **Step 2: Run CLI tests and verify red**

```bash
PYTHONDONTWRITEBYTECODE=1 .venv/bin/pytest tests/test_cli.py -q -p no:cacheprovider
```

- [ ] **Step 3: Implement preparation/inventory without contacting the server**

`pilot-prepare` runs under `.venv-mlx` and writes one immutable directory containing the config snapshot, three prompt banks and full/smoke workload inventories with hashes. `pilot-inventory` reads and verifies them, then prints counts/digests only; it never prints prompts.

- [ ] **Step 4: Implement smoke/run/validator dispatch**

Both live commands use the existing `OpenAIStreamingBackend`. Always close its async client in `finally`. After raw publication, invoke the independent validator and renderer; print execution status, validation status, raw bundle path, external report path and bounded reasons. Exit `0` only for validator status `SMOKE_VERIFIED`/`PILOT_PIPELINE_VERIFIED`, `2` for partial/failed states, and preserve Ctrl-C semantics after finalizing attempted evidence.

- [ ] **Step 5: Add the exact smoke script and README procedure**

The script uses `set -euo pipefail`, validates it is run from the project root, checks that port 8080 is unused, starts the pinned offline MLX server, installs an EXIT trap that stops only that captured PID, waits for `/v1/models`, runs `pilot-smoke`, validates the new bundle and exits. It must not invoke `pilot-run`, alter model files, or kill unrelated processes.

Document three boundaries in README: tokenizer preflight is complete; smoke is engineering validation; full seed runs require explicit authorization and review of actual duration.

- [ ] **Step 6: Verify all software before any live smoke**

```bash
PYTHONDONTWRITEBYTECODE=1 .venv/bin/pytest -q -p no:cacheprovider
.venv/bin/ruff check --no-cache src tests experiments
git diff --check
shasum -a 256 configs/protocol-v1.toml
```

Expected: all tests pass; Ruff and diff checks pass; protocol digest remains `34fcbdb333fd5b1bb4eeeb62e702931a1bb250c9bb68d5e5373408a2e6dff1c0`. Review `git status --short`; do not stage or commit.

---

### Task 7: Live 12-cell smoke and evidence review

**Files:**
- Create at runtime: `data/interim/wp2a-prepared-v1/`
- Create at runtime: `data/raw/wp2a-smoke-<unique-id>/`
- Create at runtime: `results/reports/wp2a-smoke-<unique-id>-validation.json`
- Create at runtime: `results/reports/wp2a-smoke-<unique-id>.md`
- Modify: `README.md` only after verified results exist

**Interfaces:**
- Consumes the pinned local Qwen snapshot and a fresh, non-secret environment capture.
- Produces 12 engineering attempts and external validation/report artifacts.

- [ ] **Step 1: Capture fresh environment evidence without reusing the 2026-09-17 thermal state**

Use the established filtered capture procedure to record current hardware, OS, power source/settings, available thermal/performance warnings, MLX versions, model revision and exact server arguments. Write a new timestamped directory under `environment/`; never modify `environment/live-e0-20260917T123744Z/`.

- [ ] **Step 2: Prepare and verify the three prompt banks offline**

Run `pilot-prepare`, then `pilot-inventory --smoke` for seed 11. Record the generated artifact paths and hashes. Confirm exactly 80 measurement prompts, four separate smoke prompts and one warm-up prompt per seed, plus 12 planned smoke attempts.

- [ ] **Step 3: Run the smoke script with the pinned local model**

```bash
experiments/run_wp2a_smoke.sh
```

Expected: the script creates a unique raw bundle, validates it externally, stops its own server and leaves port 8080 unused.

- [ ] **Step 4: Inspect every smoke cell and artifact**

Confirm: all 12 input/output-cap cells attempted; observed input equals expected for every completion; actual output is within cap; one outstanding attempt; client timestamps reconcile; server timing remains null; every SHA verifies; planned/attempted/retained/undispatched counts agree; environment/config/protocol/prompt/workload digests match.

- [ ] **Step 5: Render and review the bounded smoke report**

The report must say `SMOKE_VERIFIED` only if the validator passes. It must state that 12 observations do not estimate a distribution, tail latency, service time, waiting time, deadline reliability or model adequacy. If any cell fails, preserve the bundle and report `PARTIAL`/`FAILED`; do not rerun selectively or remove the failing cell.

- [ ] **Step 6: Run final verification and stop before the full pilot**

```bash
PYTHONDONTWRITEBYTECODE=1 .venv/bin/pytest -q -p no:cacheprovider
.venv/bin/ruff check --no-cache src tests experiments
git diff --check
git status --short
lsof -nP -iTCP:8080 -sTCP:LISTEN
```

Expected: tests and Ruff pass, no diff whitespace errors, current changes remain uncommitted, and no server listens on port 8080. Update README with the exact smoke run ID/status. Do **not** start seed 11's warm-up or 240 measurement attempts in this task.

## Final acceptance for this implementation plan

- The approved spec, protocol v1 and schema v1 remain internally consistent.
- The prompt bank is deterministic, exact-token, hashed and distinct across its defined variants.
- The smoke exercises every 4-by-3 cell exactly once through the actual pinned Qwen/MLX server.
- Sequential execution, timeouts, warm-up rules and failure stops have red/green test evidence.
- Raw evidence is immutable and includes all provenance as checksummed bundle artifacts.
- Pilot validation is independent of execution and writes outside the raw bundle.
- Reports use only client-observed terminology and exclude p95/p99/deadline/service-time claims.
- E0 behavior and historical raw bundles remain unchanged and valid.
- The full pilot is available only behind `--confirm-full-pilot` and is not run until the smoke is reviewed with the researcher.
- No files are staged, committed, merged or pushed.

## Execution handoff

Recommended execution is task-by-task with an independent review after each task. The immediate stopping point is Task 7: one 12-cell smoke. The three full WP2-A runs are a separate live-execution decision after smoke duration and evidence are known.
