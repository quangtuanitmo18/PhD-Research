# Mac/MLX Engine-Event Overhead Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build, independently review and prepare—but do not live-run—the finite A/B/C Mac/MLX crossover that gates any later use of instrumented engine timings.

**Architecture:** Pure workload, evidence-schema, analysis, source-preparation, collection and C-validation modules feed an independent aggregate validator. A private inner lifecycle worker owns the 18 live condition launches and atomically publishes a finalized lifecycle record; a thin outer supervisor holds the same 3,600-second deadline, supervises the inner worker, independently validates retained evidence, publishes the canonical aggregate, then returns the final OS exit code.

**Tech Stack:** Existing Python 3.12 harness, standard library, existing Pydantic/PyArrow/OpenAI client, pytest and Ruff; pinned MLX-LM 0.31.3, MLX/MLX Metal 0.32.2 and Transformers 5.17.0. No new dependency.

**Spec:** [P1-MEI-OH-01](../specs/2026-09-27-mac-engine-event-overhead-design.md), SHA-256 at planning `0281f2cfc1baf3edcdb4233e46dd55056f797b71354b08af0277638fc4381543`.

**Plan date:** 2026-09-27.

**Plan status:** Revised after implementation-plan review; all implementation checkboxes are deliberately unchecked. Design approval authorizes this plan and software work only, not the 288-request live study.

## Global Constraints

- Work only in `/Users/quangtuan/Workspace/University/PhD/.worktrees/paper1-wp0-wp1/research/paper1-stochastic-service-queueing` on `codex/paper1-wp0-wp1`; preserve dirty/untracked user work.
- Do not stage, commit, merge, push, reset, rebase or relocate the worktree. This overrides commit examples in generic skills; task evidence is tests, exact file inspection and independent review.
- Do not edit installed `.venv-mlx`, model/tokenizer files, old prepared directories, historical raw bundles or finalized reports. Never overwrite or append to a finalized raw directory.
- Preserve `configs/protocol-v1.toml` SHA-256 `34fcbdb333fd5b1bb4eeeb62e702931a1bb250c9bb68d5e5373408a2e6dff1c0` and `configs/wp2a-mac-pilot-v1.toml` SHA-256 `1c7c6d6991c0af5529b6d7c704673084f576712ba3458db66621b9d339b282cc`.
- Preserve patch SHA-256 `66e8f15f01d10d17431fd5bd358e56f80e9a86cc0945ec9bcb20223b1d8a600f` and recorder SHA-256 `ea78bb7174281d7cc10b8df06daa9eeeeedec0ff89b55bab83169ccee0f97931`; attest them without changing semantics.
- Preserve `data/interim/mei-live-smoke-20260927-seed11-v1/` as read-only. Its 4+24 attempts are not pooled, relabeled, copied or used to tune thresholds.
- Pin model revision `4f83f8f146fdf28b512a06562b671d7af4fab457`, natural EOS, maximum output 32, temperature 0, no model-generation seed, prompt cache 0, decode concurrency 4, prompt concurrency 1 and prefill step 512.
- Conditions are A=`ORIGINAL`, B=`PATCHED_OFF`, C=`PATCHED_ON`. A has no `PAPER1_MEI_*` variables. B/C have exactly `PAPER1_MEI_RUN_ID`, `PAPER1_MEI_SERVER_INSTANCE_ID`, `PAPER1_MEI_ENABLED`, `PAPER1_MEI_STAGING_DIR`; only run/server/staging identities and enabled `0`/`1` may differ.
- Schedule is exactly `ABC, ACB, BAC, BCA, CAB, CBA`: 6 blocks, 18 fresh servers, 4 setup + 12 measured attempts per launch, 72 setup + 216 measured = 288 total, no retry/replacement/seventh block.
- Request deadline is 60 s; condition lifecycle including at most 30 s owned cleanup is 240 s; each of 17 cooldowns is exactly 30 s; inner lifecycle, outer supervision, independent validation, canonical report commit, final power/listener/no-owned-process checks and outer-exit artifact commit share one monotonic 3,600 s deadline.
- Primary endpoints are measured-only mean client latency and measured-window makespan. Request endpoints are positive integer `client_send_ns` immediately before stream creation and `client_received_ns` immediately after stream exhaustion/finalization in the same client process/monotonic domain.
- Statistics use six block-level natural-log ratios, `statistics.stdev` divisor 5, fixed `T_CRITICAL_0_95_DF5=2.0150483733330233`, 5% margin, positive/finite checks and `format(value, '.17g')`; no SciPy, bootstrap, outlier deletion, reweighting or runtime quantile lookup.
- Status precedence is `INVALID_EVIDENCE` > `REJECTED` > `INCONCLUSIVE` > `ACCEPTED`; acceptance additionally needs overlap in at least 5/6 C reports and queued-while-active in at least 5/6, not necessarily the same five.
- Preserve historical `validate_engine_events` public behavior and 28/4/24 accounting. Implement a separate 16/4/12 overhead-C validator.
- Ordinary tests must not import MLX, initialize Metal, start a server, download data or mutate prepared/live data. Live behavior uses fake children/clocks in tests.
- `engine_event_workers.run_owned` is permitted only for bounded offline serialization/validation. It must never start or supervise a live model, server or client. Live children use direct `subprocess.Popen` ownership: outer owns inner lifecycle; inner owns each server bootstrap and client worker.
- This plan ends with a reviewed `PREPARED_NOT_AUTHORIZED` manifest. It excludes live execution. The exact live command is written only after manifest review and separate researcher authorization.
- Even a future `ACCEPTED` result only unlocks a separately versioned Mac pilot proposal; it does not qualify Mac as main evidence, fit `F_S`, validate queueing, authorize NVIDIA work or support publication claims.

## Immutable protected-baseline ledger before Task 1

Before any implementation, create one execution ledger at `.superpowers/sdd/2026-09-27-mac-engine-event-overhead-implementation-plan/protected-baseline.sha256` using `apply_patch` from the exact `shasum` output below. The ledger is immutable: no task may regenerate, rewrite or “accept” a changed baseline.

```bash
SMOKE=data/interim/mei-live-smoke-20260927-seed11-v1
RAW=$SMOKE/live-run/raw/mei-a45f89a41dc5495ab4654076fdc79474
{
  shasum -a 256 "$SMOKE/manifest.json"
  shasum -a 256 "$RAW/SHA256SUMS"
  find "$RAW" -type f ! -name SHA256SUMS -print0 | sort -z | xargs -0 shasum -a 256
  shasum -a 256 "$SMOKE/live-run/reports/mei-a45f89a41dc5495ab4654076fdc79474-engine-events.json"
  find .venv-mlx/lib/python3.12/site-packages/mlx_lm -type f \
    ! -path '*/__pycache__/*' ! -name '*.pyc' -print0 | sort -z | xargs -0 shasum -a 256
  shasum -a 256 configs/protocol-v1.toml configs/wp2a-mac-pilot-v1.toml \
    experiments/patches/mlx-lm-0.31.3-engine-events.patch \
    src/paper1/engine_event_runtime.py
}
```

After creating it, run `shasum -a 256 -c` against every ledger line from the project root. Repeat that exact check after **every task** and again in Task 10. Any mismatch stops implementation; the baseline is never updated.

Also record `git status --short`, spec digest and a fresh baseline suite:

```bash
PYTHONDONTWRITEBYTECODE=1 .venv/bin/pytest -q -p no:cacheprovider
.venv/bin/ruff check --no-cache src tests experiments
git diff --check
```

## Required task-file inspection

Every task's GREEN step supplies an explicit zsh `overhead_files` array and runs this deterministic checker, including untracked new files. It rejects missing files, invalid UTF-8, CR bytes, trailing spaces/tabs and missing final newlines. Reviewers then read those exact files with `sed`; they do not rely on `git diff`, which omits untracked content.

```bash
overhead_files=(path/one.py path/two.py)
OVERHEAD_FILE_LIST="${(j: :)overhead_files}" \
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -c '
import os, pathlib, sys
bad = []
for name in os.environ["OVERHEAD_FILE_LIST"].split():
    path = pathlib.Path(name)
    if not path.is_file():
        bad.append(f"missing:{name}")
        continue
    raw = path.read_bytes()
    try:
        raw.decode("utf-8")
    except UnicodeDecodeError:
        bad.append(f"utf8:{name}")
    if b"\r" in raw or (raw and not raw.endswith(b"\n")):
        bad.append(f"newline:{name}")
    for number, line in enumerate(raw.splitlines(), 1):
        if line.endswith((b" ", b"\t")):
            bad.append(f"whitespace:{name}:{number}")
print("\n".join(bad))
sys.exit(bool(bad))'
for file in "${overhead_files[@]}"; do sed -n '1,320p' "$file"; done
```

If a reviewer additionally uses `git diff --no-index --check /dev/null NEW_FILE`, exit 1 means ordinary differences and is accepted; exit 3 means whitespace errors and fails review. Each task also runs the immutable protected-baseline check.

## File map and dependency order

| Task | Files | Responsibility |
| ---: | --- | --- |
| 1 | create `engine_overhead_workload.py` and its test | Pure schedule, inventory and shared pair-key contract |
| 2 | create `engine_overhead_evidence.py` and its test | Exact immutable versioned evidence schemas and strict serializers/parsers |
| 3 | create `engine_overhead_analysis.py` and its test | Pure metrics, invalid short-circuit, intervals, coverage and status precedence |
| 4 | create source/preparation modules and tests | Isolated A/B/C source trees, non-live manifest and attestation |
| 5 | create collection, private client worker, artifact modules and tests; extend backend test | Async common client path and immutable condition bundles |
| 6 | create separate C validator, fixture and test; extend historical validator test | Exact 16/4/12 C event validation without smoke relaxation |
| 7 | create reports, aggregate validator, commands and tests; modify CLI/test | Worker-safe staging plus parent-only verification/no-replace publication available before launchers |
| 8 | create common server bootstrap, inner lifecycle worker/state machine and tests | Directly owned launches, exact cleanup/publish order and finalized 18-ref `LifecycleRecord` even when stopped |
| 9 | create thin outer supervisor script and tests | Same-deadline inner supervision, offline worker staging, parent publication, final checks/outer-exit and OS code |
| 10 | modify public docs/test and create software-review report | Full audit, review and prepared-only handoff |

Dependency chain: 1 -> 2 -> 3; 1/2 -> 4/5; 2/5 -> 6; 2/3/4/5/6 -> 7; 1/2/4/5/6 -> 8; 7/8 -> 9; 10 follows all software tasks. There is no launcher/validator cycle: Task 7 is complete before Tasks 8–9, inner Task 8 publishes lifecycle evidence only, and outer Task 9 calls Task 7's already-reviewed independent validator.

## Preflight conflict and interface table

| Boundary/conflict | Owner | Exact interface | Rule |
| --- | --- | --- | --- |
| Schedule/pairs | Task 1 | `OverheadStudyPlan`, `workload_payload()` | Later tasks validate manifest-bound inventory; never regenerate after first live start |
| Evidence schemas | Task 2 | four exact dataclasses/parsers below | No arbitrary `Mapping` crosses collection/lifecycle/report boundaries |
| Statistics | Task 3 | `analyze_overhead_study(AggregateEvidence)` | Invalid mandatory evidence returns no metric decisions and invokes no ratio/CI code |
| Source provenance | Task 4 | `load_overhead_manifest`, `attest_overhead_inputs` | Three disjoint roots; B/C identical bytes; A original/no instrumentation env |
| Client collection | Task 5 | async `collect_overhead_condition`; private client worker | Inner lifecycle launches worker; collector never owns OS processes |
| C evidence | Task 6 | `validate_overhead_condition_bundle` | Six strict versioned external C reports; historical smoke validator remains unchanged |
| Aggregate authority | Task 7 | `stage_independent_overhead_report`, `verify_staged_overhead_report`, `publish_verified_overhead_report` | Worker stages only; parent verifies and atomically publishes; launcher cannot promote status |
| Live ownership | Task 8 | inner lifecycle executable and finalized `LifecycleRecord` | Inner directly owns 18 server/client pairs; no `run_owned` for live work |
| Final supervision | Task 9 | outer experiment script | Outer directly owns inner, holds same deadline, publishes report then separate outer-exit record |
| Historical state | Every task | immutable baseline ledger | Recheck after every task; never update baseline hashes |

---

### Task 1: Pure six-block crossover and workload contract

**Files:** create `src/paper1/engine_overhead_workload.py`; create `tests/test_engine_overhead_workload.py`.

**Interfaces:** immutable `OverheadCondition`, `OverheadAttempt`, `ConditionRunPlan(run_id, block_index, order_position, condition, attempts)`, `OverheadStudyPlan`; `build_overhead_workload(count_tokens, *, study_id, seed=11) -> OverheadStudyPlan`; `workload_payload(plan) -> dict[str, object]`.

- [ ] **Step 1 — RED:** write tests for orders `ABC, ACB, BAC, BCA, CAB, CBA`, 18/72/216/288 counts, 4 setup + 4 sequential + two bursts of 4, all four token/task cells, cap 32/natural EOS/temperature 0/no generation seed and exact token counting. Duplicate prompt hashes are forbidden only for **distinct pair keys in one unique block inventory**; A/B/C clones of the same pair key must have equal prompt hashes/settings.

```python
assert [tuple(r.condition.value for r in plan.runs[i:i + 3])
        for i in range(0, 18, 3)] == [
    ("A", "B", "C"), ("A", "C", "B"), ("B", "A", "C"),
    ("B", "C", "A"), ("C", "A", "B"), ("C", "B", "A"),
]
for block in range(1, 7):
    triples = attempts_by_pair_key(plan, block)
    assert all(len(rows) == 3 for rows in triples.values())
    assert all(len({row.prompt_sha256 for row in rows}) == 1 for rows in triples.values())
```

- [ ] **Step 2 — Run RED:** `PYTHONDONTWRITEBYTECODE=1 .venv/bin/pytest tests/test_engine_overhead_workload.py -q -p no:cacheprovider`. Expected: missing module.

- [ ] **Step 3 — GREEN:** implement deterministic prompts/order with `fit_prompt_to_token_budget`, safe pair keys, strict self-validation and no MLX import.

- [ ] **Step 4 — Verify/review:** run `PYTHONDONTWRITEBYTECODE=1 .venv/bin/pytest tests/test_engine_overhead_workload.py -q -p no:cacheprovider`, `.venv/bin/ruff check --no-cache src/paper1/engine_overhead_workload.py tests/test_engine_overhead_workload.py`, then the required checker/review with `overhead_files=(src/paper1/engine_overhead_workload.py tests/test_engine_overhead_workload.py)`; run `shasum -a 256 -c .superpowers/sdd/2026-09-27-mac-engine-event-overhead-implementation-plan/protected-baseline.sha256`.

**Gate:** exact paired inventory is frozen before preparation; condition identity is external and absent from request payload/prompt.

### Task 2: Exact immutable versioned evidence contracts

**Files:** create `src/paper1/engine_overhead_evidence.py`; create `tests/test_engine_overhead_evidence.py`.

**Interfaces and exact mandatory fields:**

- `ConditionEvidenceRow`, schema `paper1.mei_overhead.request.v1`: `schema_version, study_id, run_id, block_index, order_position, condition, pair_key, phase, dispatch_mode, burst_group, sequence_index, cell_id, family, prompt_sha256, expected_input_tokens, output_tokens_max, generation_mode, temperature, client_send_ns, client_received_ns, input_tokens, output_tokens_actual, finish_reason, status, response_id, error_type`. Nullable fields remain present with JSON null; extras are forbidden.
- `ConditionExecution`, schema `paper1.mei_overhead.condition_execution.v1`: `schema_version, study_id, run_id, block_index, order_position, condition, source_root, resolved_module_paths, protected_source_hashes, logger_enabled, logger_schema_version, instrumentation_environment, planned_pair_keys, attempted_pair_keys, terminal_pair_keys, failed_pair_keys, undispatched_pair_keys, planned_count, attempted_count, terminal_count, failed_count, undispatched_count, setup_count, measured_count, started_at_utc, finished_at_utc, power_samples, server_pid, client_pid, server_exit_code, client_exit_code, stop_reasons, cleanup_started, cleanup_complete, listener_released, engine_staging_present, engine_flush_complete`. `engine_flush_complete` is exactly `bool | None`, not a defaulted Boolean. No free-form dictionaries are accepted.
- Condition-specific engine/logger invariants are exact. A has `logger_enabled=null`, `logger_schema_version=null`, empty instrumentation environment, `engine_staging_present=false`, `engine_flush_complete=null` and no engine artifact subtree. B has an attested disabled logger (`logger_enabled=false`, the frozen logger schema version and exact OFF environment), `engine_staging_present=false`, `engine_flush_complete=null` and no engine artifact subtree. C has `logger_enabled=true`, the frozen schema/ON environment, `engine_staging_present=true`, `engine_flush_complete=true` and the checksummed engine artifact subtree consumed by Task 6. For C, false or null flush/staging is a stopping integrity failure; A/B false/true flush values or fabricated placeholder engine-event files are invalid.
- Exact nested types are immutable: `ResolvedModuleEvidence(module_name, resolved_path, sha256)`, `EnvironmentEntry(name, value)`, and `PowerSample(captured_at_utc, monotonic_ns, stage, ac_power, low_power_mode, thermal_warning, raw_capture_sha256)`. `resolved_module_paths`, `instrumentation_environment`, `power_samples` and protected hashes are sorted tuples of these strict entries; `thermal_warning` is exactly true, false or null.
- `ConditionBundleManifest`, schema `paper1.mei_overhead.condition_bundle.v1`: `schema_version, study_id, run_id, block_index, order_position, condition, preparation_manifest_sha256, workload_sha256, source_tree_sha256, request_schema_version, execution_schema_version, files, published_at_utc`. `files` is a sorted tuple of exact `FileDigest(relative_path, sha256, size_bytes)`; no absolute/path-escape names.
- `LifecycleRecord`, schema `paper1.mei_overhead.lifecycle.v1`: `schema_version, study_id, preparation_manifest_sha256, started_at_utc, finished_at_utc, lifecycle_outcome, condition_runs, attempted_launches, completed_launches, cooldowns_completed, retries, replacements, extra_blocks, stop_reasons, final_power_sample, no_owned_processes, listener_released, deadline_exhausted`. `condition_runs` always contains exactly 18 ordered `LifecycleConditionRef` values matching the manifest, even after failure at the first launch.
- Each `LifecycleConditionRef` has exactly `run_id, block_index, order_position, condition, state, condition_bundle, condition_bundle_manifest_sha256, c_validation_report, c_validation_report_sha256`. State invariants are strict: `PLANNED_NOT_STARTED` has all four artifact fields null; `STARTED_NO_BUNDLE` also has all four null; `BUNDLE_PUBLISHED` has non-null condition-bundle path/digest and null C-report path/digest; `C_VALIDATED` is permitted only for C and requires all four non-null. `C_VALIDATED` means the strict C report was published, not that its status passed; an `INVALID_EVIDENCE` C report stops the lifecycle. A/B terminal refs are `BUNDLE_PUBLISHED`; a complete successful C ref is `C_VALIDATED` with report status `OVERHEAD_CONDITION_VERIFIED`. Once one ref is incomplete/stopped, every later ref is `PLANNED_NOT_STARTED`.
- `condition_bundle_manifest_sha256` is the only condition-bundle digest term anywhere: SHA-256 of the exact canonical `ConditionBundleManifest` bytes. That manifest binds every retained file through its `FileDigest` tuple; no directory hash or alternate “raw bundle” digest is accepted.
- Strict `to_json_bytes()` and `from_*_payload()` reject missing/extra keys, booleans as integers, unsafe IDs/paths, non-UTC datetimes, nonfinite values, duplicate IDs/files and invalid enum/status combinations.

- [ ] **Step 1 — RED:** mutation-test every schema for one removed key, one extra key, wrong nested type, boolean integer, duplicate list entry, unsafe path and wrong version. Assert serialization is canonical UTF-8 JSON with `sort_keys=True`, compact separators, `allow_nan=False` and final newline. Test every invalid A/B/C combination of logger state, instrumentation environment, `engine_staging_present` and nullable `engine_flush_complete`, including A/B placeholder engine evidence and C false/missing flush. Test all four lifecycle-ref states, every state-specific null/non-null invariant, exactly 18 refs in manifest order, and stopped records after failure at each launch position 1–18.

- [ ] **Step 2 — Run RED:** `PYTHONDONTWRITEBYTECODE=1 .venv/bin/pytest tests/test_engine_overhead_evidence.py -q -p no:cacheprovider`. Expected: missing module.

- [ ] **Step 3 — GREEN:** implement frozen dataclasses plus strict constructors; do not accept a generic execution `Mapping` at any public boundary.

- [ ] **Step 4 — Verify/review:** run `PYTHONDONTWRITEBYTECODE=1 .venv/bin/pytest tests/test_engine_overhead_evidence.py -q -p no:cacheprovider`, `.venv/bin/ruff check --no-cache src/paper1/engine_overhead_evidence.py tests/test_engine_overhead_evidence.py`, required checker/review with `overhead_files=(src/paper1/engine_overhead_evidence.py tests/test_engine_overhead_evidence.py)`, then the immutable-ledger `shasum -a 256 -c` command from Task 1.

**Gate:** the four evidence layers have exact versioned field sets sufficient for spec §10 and cannot silently accept shape drift.

### Task 3: Pure analysis, invalid short-circuit and status precedence

**Files:** create `src/paper1/engine_overhead_analysis.py`; create `tests/test_engine_overhead_analysis.py`.

**Interfaces:** immutable `ConditionBlockMetrics`, `MetricDecision`, `AggregateEvidence(integrity_reasons: tuple[str, ...], rows: tuple[ConditionEvidenceRow, ...], expected_pair_keys: tuple[str, ...], overlap_flags: tuple[bool, ...], queue_flags: tuple[bool, ...])`, `OverheadAnalysisReport`; `compute_condition_metrics(rows, expected_pair_keys, *, block_index, condition)`; `analyze_overhead_study(evidence: AggregateEvidence) -> OverheadAnalysisReport`. Invalid reports have `metric_decisions=()` and `condition_metrics=()`.

- [ ] **Step 1 — RED:** hand-calculate setup exclusion, measured mean, min-send/max-receive makespan, natural-log ratios, sample SD, fixed t constant, `.17g`, strict C/B and inclusive B/A boundaries, 4/6 versus 5/6 coverage and precedence. Monkeypatch `_compute_metric_decisions` to raise and prove missing/corrupt/pairing/nonfinite mandatory evidence returns `INVALID_EVIDENCE` without calling it.

```python
def test_invalid_evidence_never_enters_ratio_or_interval(monkeypatch):
    monkeypatch.setattr(module, "_compute_metric_decisions",
                        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError()))
    report = analyze_overhead_study(invalid_aggregate("PAIRING_MISMATCH"))
    assert report.status == "INVALID_EVIDENCE"
    assert report.metric_decisions == ()
    assert report.condition_metrics == ()
```

- [ ] **Step 2 — Run RED:** `PYTHONDONTWRITEBYTECODE=1 .venv/bin/pytest tests/test_engine_overhead_analysis.py -q -p no:cacheprovider`. Expected: missing module.

- [ ] **Step 3 — GREEN:** validate completeness/integrity/pairing/positive-finite inputs first; only then compute 18 condition metrics, six C/B and B/A ratios per metric and intervals using `2.0150483733330233`. Serialize analytical floats with `.17g`; decisions use unrounded doubles.

- [ ] **Step 4 — Verify/review:** run `PYTHONDONTWRITEBYTECODE=1 .venv/bin/pytest tests/test_engine_overhead_analysis.py -q -p no:cacheprovider`, `.venv/bin/ruff check --no-cache src/paper1/engine_overhead_analysis.py tests/test_engine_overhead_analysis.py`, required checker/review with `overhead_files=(src/paper1/engine_overhead_analysis.py tests/test_engine_overhead_analysis.py)`, then the immutable-ledger `shasum -a 256 -c` command.

**Gate:** mandatory invalidity cannot emit point estimates, intervals or a statistical gate result.

### Task 4: A/B/C source isolation, strict preparation and attestation

**Files:** create `src/paper1/engine_overhead_source.py`, `src/paper1/engine_overhead_prepare.py`, `tests/test_engine_overhead_source.py`, `tests/test_engine_overhead_prepare.py`.

**Interfaces:** `SourcePreparation(a_root, b_root, c_root, a_tree_sha256, b_tree_sha256, c_tree_sha256, protected_files)`; `OverheadPreparation(schema_version, study_id, seed, plan, source_preparation, model_snapshot, model_inventory, analysis_contract, deadlines, environment_contract, paths, approved_phase, live_authorized, authorized_at_utc)`; `prepare_overhead_sources(...) -> SourcePreparation`; `prepare_overhead_inputs(...) -> Path`; `load_overhead_manifest(path, *, require_live=False, now=None) -> OverheadPreparation`; `attest_overhead_inputs(preparation) -> None`. Manifest schema is `paper1.mei_overhead.prepare.v1` and freezes all Task 1/2 versions, 18 IDs, paths, formulas, deadlines, env allowlists and artifact roots.

- [ ] **Step 1 — RED:** test three disjoint roots, A pinned/unmodified/no recorder, B/C identical whole-tree bytes, read-only publication, symlink/path/special-file/existing-destination rejection, source/model/workload/version/digest mutation and prepared-only live rejection.

- [ ] **Step 2 — Run RED:** `PYTHONDONTWRITEBYTECODE=1 .venv/bin/pytest tests/test_engine_overhead_source.py tests/test_engine_overhead_prepare.py -q -p no:cacheprovider`. Expected: missing modules.

- [ ] **Step 3 — GREEN:** prepare B/C independently with reviewed `prepare_engine_copy`, compare normalized inventories, strictly copy pinned A without patch/runtime, publish no-replace, then rehash during attestation. Set `approved_phase=PREPARED_NOT_AUTHORIZED`, `live_authorized=False`, `authorized_at_utc=None`.

- [ ] **Step 4 — Verify/review:** run `PYTHONDONTWRITEBYTECODE=1 .venv/bin/pytest tests/test_engine_overhead_workload.py tests/test_engine_overhead_evidence.py tests/test_engine_overhead_source.py tests/test_engine_overhead_prepare.py -q -p no:cacheprovider`, `.venv/bin/ruff check --no-cache src/paper1/engine_overhead_source.py src/paper1/engine_overhead_prepare.py tests/test_engine_overhead_source.py tests/test_engine_overhead_prepare.py`, required checker/review with `overhead_files=(src/paper1/engine_overhead_source.py src/paper1/engine_overhead_prepare.py tests/test_engine_overhead_source.py tests/test_engine_overhead_prepare.py)`, then immutable-ledger check.

**Gate:** preparation is offline, non-overwriting and cannot accidentally resolve imports to installed/writable/shared source.

### Task 5: Async common collection, private client worker and immutable bundles

**Files:** create `src/paper1/engine_overhead_collection.py`, `src/paper1/engine_overhead_client_worker.py`, `src/paper1/engine_overhead_artifacts.py`, `tests/test_engine_overhead_collection.py`, `tests/test_engine_overhead_client_worker.py`, `tests/test_engine_overhead_artifacts.py`; modify `tests/backends/test_openai_stream.py`.

**Interfaces:**
- `async def collect_overhead_condition(plan: ConditionRunPlan, backend: InferenceBackend, *, staging_dir: Path, response_ids: MutableMapping[str, str], stop_requested: Callable[[], bool], clock: Callable[[], float]=monotonic, request_timeout_s: float=60.0, condition_deadline: float) -> ConditionCollection`.
- `ConditionCollection(rows: tuple[ConditionEvidenceRow, ...], completed_order: tuple[str, ...], stop_reasons: tuple[str, ...], undispatched_pair_keys: tuple[str, ...], started_at_utc: str, finished_at_utc: str)` is immutable and contains no generated text.
- Private executable `python -m paper1.engine_overhead_client_worker --manifest PATH --condition-run-id ID --staging-dir PATH`; it strictly loads/attests manifest, selects exactly one bound `ConditionRunPlan.run_id`, uses its frozen attempts, calls `asyncio.run`, exclusively writes checked staging and exits 0 complete, 2 invalid/preflight, 3 retained stopped/failed.
- `publish_condition_bundle(*, preparation: OverheadPreparation, collection: ConditionCollection, execution: ConditionExecution, client_staging: Path, engine_staging: Path | None, condition_bundle_dir: Path) -> PublishedConditionBundle`; `PublishedConditionBundle(path: Path, condition_bundle_manifest_sha256: str)` computes the digest only from the exact canonical `ConditionBundleManifest` bytes after no-replace publication. No arbitrary execution mapping or directory digest is exposed.

- [ ] **Step 1 — RED:** test identical A/B/C `OpenAIStreamingBackend` options, shared pair-key header, response observer and exact client endpoints/finish reasons. Test collector group semantics: await each setup/sequential attempt alone; for a burst create all four tasks before awaiting any; inspect completions with `asyncio.FIRST_COMPLETED`; on the first unsuccessful terminal result set stop, cancel still-pending tasks exactly once and drain them within the remaining condition deadline. Add a cancellation-resistant fake request proving deadline expiry is retained as incomplete evidence for parent process cleanup, never retried or silently awaited past the deadline.

```python
pending = {asyncio.create_task(run_attempt(item)) for item in burst}
cancellation_sent = False
while pending:
    remaining = condition_deadline - clock()
    if remaining <= 0:
        request_stop("condition_deadline")
    done, pending = await asyncio.wait(
        pending,
        timeout=max(0.0, remaining),
        return_when=asyncio.FIRST_COMPLETED,
    )
    for task in done:
        result = retain_terminal_result(task)
        if not result.success:
            request_stop("unsuccessful_burst_attempt")
    if stop_requested() and not cancellation_sent:
        cancellation_sent = True
        for task in pending:
            task.cancel()
    if not done and pending:
        retain_incomplete(pending)
        break
```

Add private-worker tests for wrong/unbound run ID, workload drift, staging mismatch/existence, `asyncio.run` invocation, exact exit codes and no model import during parser construction. Bundle tests cover exact Task 2 schemas, prove A/B have no engine staging or placeholder engine-event files, prove only C carries a successfully flushed engine artifact subtree, and cover no generated content, no-replace, symlink/path/hardlink attacks and checksum tampering.

- [ ] **Step 2 — Run RED:** `PYTHONDONTWRITEBYTECODE=1 .venv/bin/pytest tests/test_engine_overhead_collection.py tests/test_engine_overhead_client_worker.py tests/test_engine_overhead_artifacts.py tests/backends/test_openai_stream.py -q -p no:cacheprovider`. Expected: overhead modules absent while pre-existing backend tests pass.

- [ ] **Step 3 — GREEN:** implement async collector, bounded private worker and same-parent atomic publication. If cancellation-resistant async work outlives the condition, the parent inner lifecycle kills only that owned client process; the collector never fabricates terminal rows.

- [ ] **Step 4 — Verify/review:** rerun Step 2 expecting PASS; run `.venv/bin/ruff check --no-cache src/paper1/engine_overhead_collection.py src/paper1/engine_overhead_client_worker.py src/paper1/engine_overhead_artifacts.py tests/test_engine_overhead_collection.py tests/test_engine_overhead_client_worker.py tests/test_engine_overhead_artifacts.py tests/backends/test_openai_stream.py`, required checker/review with `overhead_files=(src/paper1/engine_overhead_collection.py src/paper1/engine_overhead_client_worker.py src/paper1/engine_overhead_artifacts.py tests/test_engine_overhead_collection.py tests/test_engine_overhead_client_worker.py tests/test_engine_overhead_artifacts.py tests/backends/test_openai_stream.py)`, then immutable-ledger check.

**Gate:** all conditions share one client implementation/clock/header/finalization path and publish exact immutable request/execution/bundle evidence.

### Task 6: Separate exact 16/4/12 condition-C validator

**Files:** create `src/paper1/engine_overhead_condition_validation.py`, `tests/engine_overhead_condition_fixtures.py`, `tests/test_engine_overhead_condition_validation.py`; modify `tests/test_engine_event_validation.py` only to add historical regression assertions.

**Interfaces:** immutable strict report schema `paper1.mlx_engine_overhead_condition.v1` with exactly `schema_version, study_id, run_id, block_index, order_position, condition, condition_bundle_manifest_sha256, status, reasons, observed_overlap, queued_while_active, capabilities, metrics, published_at_utc`; `validate_overhead_condition_bundle(condition_bundle: Path, report_root: Path) -> OverheadConditionValidationReport`. `condition` must be C. Status is only `OVERHEAD_CONDITION_VERIFIED` or `INVALID_EVIDENCE`; coverage booleans remain separate. `capabilities` has exact Boolean fields `identity_joins, completed_request_engine_time, admission_state_consistency, error_cancellation_accounting, source_clock_recorder_integrity`; every `metrics` entry has exactly `pair_key, W_engine_ms, S_res_ms, T_engine_ms, frontend_to_engine_ms, enqueue_to_first_token_ms, admission_to_first_token_ms`, with nullable durations represented explicitly.

- [ ] **Step 1 — RED:** build a 16-attempt real `EngineEvent` fixture; mutation-test 16/4/12 counts, no retries/extras/duplicates, phase/group, source/version/hash, joins, timing/state, recorder health/flush, tokens, exact finish reasons and checksums. Mutate every C-report field to prove missing/extra keys, wrong schema/identity/bundle-manifest digest and any non-C condition are rejected. Valid evidence with either coverage flag false remains valid. Add a frozen historical fixture assertion proving 28/4/24 counts and historical statuses remain unchanged.

- [ ] **Step 2 — Run RED:** `PYTHONDONTWRITEBYTECODE=1 .venv/bin/pytest tests/test_engine_overhead_condition_validation.py tests/test_engine_event_validation.py -q -p no:cacheprovider`. Expected: new module absent; historical tests pass.

- [ ] **Step 3 — GREEN:** independently validate the exact C schema using raw endpoints and reviewed sparse event/state semantics; do not call the smoke validator with changed counts and do not modify `src/paper1/engine_event_validation.py`. Write a non-overwriting report outside condition-bundle roots bound to `condition_bundle_manifest_sha256`.

- [ ] **Step 4 — Verify/review:** run `PYTHONDONTWRITEBYTECODE=1 .venv/bin/pytest tests/test_engine_event_validation.py tests/test_engine_event_artifacts.py tests/test_engine_overhead_condition_validation.py -q -p no:cacheprovider`, `.venv/bin/ruff check --no-cache src/paper1/engine_overhead_condition_validation.py tests/engine_overhead_condition_fixtures.py tests/test_engine_overhead_condition_validation.py tests/test_engine_event_validation.py`, required checker/review with `overhead_files=(src/paper1/engine_overhead_condition_validation.py tests/engine_overhead_condition_fixtures.py tests/test_engine_overhead_condition_validation.py tests/test_engine_event_validation.py)`, then immutable-ledger check.

**Gate:** C validation is exact and independent; existing smoke implementation and evidence remain unchanged.

### Task 7: Independent aggregate validator, reports and offline CLI

**Files:** create `src/paper1/engine_overhead_reports.py`, `src/paper1/engine_overhead_aggregate.py`, `src/paper1/engine_overhead_commands.py`, `tests/test_engine_overhead_reports.py`, `tests/test_engine_overhead_aggregate.py`, `tests/test_engine_overhead_commands.py`; modify `src/paper1/cli.py`, `tests/test_cli.py`.

**Interfaces:**
- Worker-safe `stage_independent_overhead_report(manifest_path: Path, lifecycle_record_path: Path | None, fresh_staging_dir: Path) -> StagedOverheadReport` strictly reloads evidence, validates/renders canonical JSON/Markdown into a fresh staging directory, fsyncs it and never publishes/renames into the canonical report root.
- Parent-only `verify_staged_overhead_report(staged: StagedOverheadReport, *, manifest_path: Path, lifecycle_record_path: Path | None) -> VerifiedStagedOverheadReport` reopens staged bytes after the owned worker exits, rechecks exact filenames, schemas, manifest/lifecycle/input digests and JSON/Markdown agreement.
- Parent-only `publish_verified_overhead_report(verified: VerifiedStagedOverheadReport, report_root: Path) -> PublishedOverheadReport` atomically no-replace publishes the already verified staging directory. `run_owned` is not changed and never publishes canonical output.
- `PublishedOverheadReport(status, reasons, json_path, markdown_path)`; JSON schema `paper1.mei_overhead.aggregate.v1` has exact fields `schema_version, study_id, preparation_manifest_sha256, lifecycle_record_sha256, lifecycle_outcome, condition_bundle_manifest_sha256, c_validation_report_sha256, integrity_results, condition_metrics, metric_decisions, overlap_count, queue_count, coverage_sufficient, status_rule_trace, status, bounded_limitations, generated_at_utc`. `condition_bundle_manifest_sha256` is exactly 18 ordered `RunDigest(run_id, sha256)` entries; `c_validation_report_sha256` is exactly six ordered C entries. On missing/corrupt lifecycle evidence, lifecycle digest/outcome are null, both digest lists and condition/metric lists are empty, and status is `INVALID_EVIDENCE`.
- CLI `mei-overhead-prepare --source-package --model-snapshot --output-dir --seed`; offline CLI `validate-mei-overhead --manifest --lifecycle-record --report-root`. Parser construction remains offline.

- [ ] **Step 1 — RED:** create synthetic finalized lifecycle/bundles/C reports and test independent strict reload of exactly 18 refs, 18 condition bundle manifests and six strict C reports, all digest/schema/state/source/pair/token/finish checks and no caller subset. Tamper/missing/swapped/stale evidence must stage `INVALID_EVIDENCE` with no `MetricDecision`. JSON/Markdown must agree on manifest/lifecycle/condition-bundle-manifest/C-report digests, ratios, intervals, coverage, rule trace/status/limitations. Test that worker staging cannot equal/be below the canonical root, worker failure leaves no canonical output, parent rejects post-worker staged tampering, and only parent no-replace publication can create canonical files.

- [ ] **Step 2 — Run RED:** `PYTHONDONTWRITEBYTECODE=1 .venv/bin/pytest tests/test_engine_overhead_reports.py tests/test_engine_overhead_aggregate.py tests/test_engine_overhead_commands.py tests/test_cli.py -q -p no:cacheprovider`. Expected: new modules/commands absent.

- [ ] **Step 3 — GREEN:** strict load preparation/lifecycle record; require exactly 18 ordered refs and state invariants. Any state other than 12 A/B `BUNDLE_PUBLISHED` refs plus six C `C_VALIDATED` refs is mandatory incomplete evidence and short-circuits to `INVALID_EVIDENCE` without statistics. Verify every `condition_bundle_manifest_sha256` and C-report digest; validate A/B/C triples across setup and measured rows; only after integrity passes call Task 3. Worker stages only. After worker exit, parent reopens/verifies and atomically publishes JSON/Markdown outside condition bundles. Canonical aggregate binds inner lifecycle digest/outcome; it does **not** claim the later outer OS exit code. The standalone `validate-mei-overhead` CLI performs staging, parent verification and parent publication in that order without `run_owned`.

- [ ] **Step 4 — Verify/review:** rerun Step 2 expecting PASS plus `tests/test_engine_overhead_analysis.py tests/test_engine_overhead_condition_validation.py`; run `.venv/bin/ruff check --no-cache src/paper1/engine_overhead_reports.py src/paper1/engine_overhead_aggregate.py src/paper1/engine_overhead_commands.py src/paper1/cli.py tests/test_engine_overhead_reports.py tests/test_engine_overhead_aggregate.py tests/test_engine_overhead_commands.py tests/test_cli.py`, required checker/review with `overhead_files=(src/paper1/engine_overhead_reports.py src/paper1/engine_overhead_aggregate.py src/paper1/engine_overhead_commands.py src/paper1/cli.py tests/test_engine_overhead_reports.py tests/test_engine_overhead_aggregate.py tests/test_engine_overhead_commands.py tests/test_cli.py)`, then immutable-ledger check.

**Gate:** independent validation/reporting is fully implemented before any live launcher; missing mandatory evidence cannot enter ratios or yield acceptance.

### Task 8: Common server bootstrap and inner lifecycle worker

**Files:** create `src/paper1/engine_overhead_server_worker.py`, `src/paper1/engine_overhead_lifecycle.py`, `src/paper1/engine_overhead_lifecycle_worker.py`, `tests/test_engine_overhead_server_worker.py`, `tests/test_engine_overhead_lifecycle.py`, `tests/test_engine_overhead_lifecycle_worker.py`.

**Interfaces:**
- Private server executable: `python -m paper1.engine_overhead_server_worker --manifest PATH --condition-run-id ID --startup-attestation PATH -- [pinned server args]`.
- In the same process that serves, the wrapper validates the manifest-bound source root, inserts only that root before importing `mlx_lm`, imports `mlx_lm.server`, captures PID, `mlx_lm.__file__`, `mlx_lm.server.__file__`, `mlx_lm.generate.__file__`, protected hashes and source-tree digest, atomically writes schema `paper1.mei_overhead.server_startup.v1`, then invokes `mlx_lm.server.main()` with the exact pinned argv. Wrong path/hash stops before model construction.
- `run_inner_lifecycle(manifest_path: Path, *, absolute_study_deadline: float, process_factory=Popen, clock=monotonic, sleep=time.sleep, power_check=...) -> LifecycleRecord`.
- Private inner executable: `python -m paper1.engine_overhead_lifecycle_worker --manifest PATH --absolute-study-deadline FLOAT --lifecycle-record PATH`.
- The inner lifecycle directly owns each server-bootstrap and Task 5 client-worker child; it atomically publishes one finalized Task 2 `LifecycleRecord` before exit. Exit 0 means `lifecycle_outcome=COMPLETE`; exit 2 means finalized stopped/failed lifecycle; signal semantics remain nonzero.

- [ ] **Step 1 — RED:** server-worker tests use fake source modules to prove import occurs after root binding, attestation comes from the serving PID/process, resolved paths/hashes are exact and wrong installed/B-vs-C/A path/hash stops before entry. Prove A environment contains no `PAPER1_MEI_*`; B/C exact allowlist and enabled 0/1.

Lifecycle fake-process tests prove exact condition sequence `ABCACBBACBCACABCBA`, 18 fresh servers/clients, 17 full cooldowns, pre/post/nominal power checks, 60/240/30/3,600 clipping, exact `ConditionExecution`/bundle refs and atomic `LifecycleRecord`. The first pre-launch power sample precedes the first server start. For each successful condition 1–17, the call trace is exactly `workload_finished -> client_stopped_reaped -> server_stopped_reaped -> engine_evidence_verified -> listener_release_verified -> post_power_captured -> execution_finalized -> bundle_published -> C_report_published_if_C -> cooldown_30_completed -> next_prelaunch_power`; no adjacent pair may be inverted. Condition 18 ends after `bundle_published -> C_report_published_if_C`, with the same preceding cleanup, engine-evidence verification, listener verification, post-power capture and execution finalization, but no cooldown and no next pre-launch sample. `engine_evidence_verified` means verified engine-staging absence and null flush for A, verified absence plus attested disabled logger for B, and present successfully flushed engine staging for C. Add lifecycle tests for all three meanings; C false/missing flush stops before execution finalization/bundle publication, and A/B placeholder engine evidence also stops. For failure injected at each launch position 1–18, assert all 18 refs remain in manifest order: prior A/B refs are `BUNDLE_PUBLISHED`, prior C refs are `C_VALIDATED`, the failing ref is `STARTED_NO_BUNDLE` or `BUNDLE_PUBLISHED` according to its publication point, and later refs are `PLANNED_NOT_STARTED`. Test occupied port, source/startup mismatch, request/child/flush/validation/publication/power failure, signal/deadline, cleanup/listener leak and cancellation-resistant client. All stop new dispatch, retain partial/undispatched evidence, never retry/replace/substitute port/add block/kill unrelated PID.

- [ ] **Step 2 — Run RED:** `PYTHONDONTWRITEBYTECODE=1 .venv/bin/pytest tests/test_engine_overhead_server_worker.py tests/test_engine_overhead_lifecycle.py tests/test_engine_overhead_lifecycle_worker.py -q -p no:cacheprovider`. Expected: modules absent.

- [ ] **Step 3 — GREEN:** implement direct `subprocess.Popen` ownership and bounded waits/terminate/kill/reap for live server/client children. Do not call `run_owned` on live work. For conditions 1–17 the only valid order is: finish workload; stop/reap owned client and server; verify condition-specific engine evidence (`A/B` absence, `B` disabled state, `C` successful flush); verify listener release; capture post-condition power; finalize strict `ConditionExecution`; publish immutable condition bundle; for C validate/publish strict C report; wait the full 30-second cooldown; capture next pre-launch power; start the next server. Condition 18 follows the same order only through bundle/C-report publication and then ends. Do not publish a bundle before cleanup, engine-evidence/listener verification, post-power and execution finalization. On any failure stop at its exact lifecycle-ref state and publish one 18-ref `LifecycleRecord` with no-replace; never rewrite it.

- [ ] **Step 4 — Verify/review:** rerun Step 2 expecting PASS plus `PYTHONDONTWRITEBYTECODE=1 .venv/bin/pytest tests/test_engine_event_launcher.py -q -p no:cacheprovider`; run `.venv/bin/ruff check --no-cache src/paper1/engine_overhead_server_worker.py src/paper1/engine_overhead_lifecycle.py src/paper1/engine_overhead_lifecycle_worker.py tests/test_engine_overhead_server_worker.py tests/test_engine_overhead_lifecycle.py tests/test_engine_overhead_lifecycle_worker.py`, required checker/review with `overhead_files=(src/paper1/engine_overhead_server_worker.py src/paper1/engine_overhead_lifecycle.py src/paper1/engine_overhead_lifecycle_worker.py tests/test_engine_overhead_server_worker.py tests/test_engine_overhead_lifecycle.py tests/test_engine_overhead_lifecycle_worker.py)`, then immutable-ledger check.

**Gate:** inner lifecycle is sole direct owner of live server/client children and outputs finalized lifecycle evidence, never a canonical statistical result.

### Task 9: Thin outer supervisor, same deadline, canonical report and OS exit

**Files:** create `experiments/run_mlx_event_overhead.py`, `tests/test_engine_overhead_supervisor.py`.

**Interfaces:** outer script accepts only `--manifest PATH --confirm-overhead-study`. It establishes `study_deadline=monotonic()+3600`, directly starts/owns the inner lifecycle process with that absolute deadline and waits/cleans it within the same deadline. It then uses `run_owned` only to execute Task 7 worker-safe validation/rendering into a fresh staging directory; after the offline worker exits, the parent reopens and verifies staged results, atomically no-replace publishes the canonical aggregate, performs final power/listener/no-owned-process checks, atomically commits the separate outer-exit artifact and returns the selected OS code. Every phase, including final checks and outer-exit commit, must finish before that same deadline.

The outer-exit schema exact fields are `schema_version, study_id, preparation_manifest_sha256, lifecycle_record_sha256, canonical_report_sha256, aggregate_status, inner_exit_code, inner_signal, outer_exit_code, final_power_safe, no_owned_processes, listener_released, deadline_exhausted, finished_at_utc`. It is not an input to the canonical aggregate, avoiding a report/exit cycle.

- [ ] **Step 1 — RED:** fake inner worker tests prove explicit confirmation, fresh authorization, same absolute deadline passed inward, outer deadline covers inner + worker staging + parent verification + canonical publish + final checks + outer-exit commit, direct ownership/reap, and independent validation after inner completion/failure. Prove the `run_owned` worker can write only its fresh staging root, cannot publish canonical files, parent detects staged tampering/contract mismatch, and `run_owned` itself is unchanged. Test absent/corrupt lifecycle, inner nonzero/signal, validation timeout/failure, atomic report failure, final power/listener/process failure, outer-exit commit deadline/failure and interruption.

Assert exit mapping: 0 only when lifecycle COMPLETE, canonical `ACCEPTED`, final checks pass and report/outer-exit commits succeed; 1 for complete valid `REJECTED`/`INCONCLUSIVE`; 2 for `INVALID_EVIDENCE`, incomplete lifecycle, timeout or failed final checks; signal interruption uses `128+signal`. A saved `ACCEPTED` report with nonzero outer exit is not successful launch completion.

- [ ] **Step 2 — Run RED:** `PYTHONDONTWRITEBYTECODE=1 .venv/bin/pytest tests/test_engine_overhead_supervisor.py -q -p no:cacheprovider`. Expected: script absent.

- [ ] **Step 3 — GREEN:** implement a thin supervisor. Directly own only the inner lifecycle process. Use `run_owned` under the remaining deadline solely for `stage_independent_overhead_report`; after it exits, the parent calls `verify_staged_overhead_report` and `publish_verified_overhead_report`. Never change `run_owned`, pass it a canonical root or use it for a model/server/client. Publish canonical report before the separate outer-exit artifact; complete final power/listener/no-owned-process checks and outer-exit no-replace commit before the shared deadline; never rewrite either artifact.

- [ ] **Step 4 — Verify/review:** rerun Step 2 expecting PASS plus `PYTHONDONTWRITEBYTECODE=1 .venv/bin/pytest tests/test_engine_overhead_aggregate.py tests/test_engine_overhead_lifecycle.py tests/test_engine_event_launcher.py -q -p no:cacheprovider`; run `.venv/bin/ruff check --no-cache experiments/run_mlx_event_overhead.py tests/test_engine_overhead_supervisor.py`, required checker/review with `overhead_files=(experiments/run_mlx_event_overhead.py tests/test_engine_overhead_supervisor.py)`, then immutable-ledger check.

**Gate:** no circular dependency exists; canonical status, inner lifecycle outcome and final outer OS exit are distinct, digest-linked evidence and all must satisfy acceptance semantics. Final power/listener/no-owned-process checks and outer-exit commit must finish before the shared 3,600-second deadline.

### Task 10: Full audit, software/source review and prepared-only handoff

**Files:** modify `README.md`, `docs/protocols/mac-engine-events-v1.md`, `tests/test_engine_overhead_commands.py`; create `results/reports/2026-09-27-mac-engine-event-overhead-software-review.md`.

**Interfaces:** the prepared-only Task 10 handoff recorded public status `SOFTWARE_REVIEW_PASSED_PREPARED_NOT_AUTHORIZED`, scientific status `ENGINE_EVENT_DEBUG_ONLY_NOT_QUALIFIED_MAIN`, and overhead `NOT_ASSESSED`; these are historical pre-live statuses, superseded by the dated V10 outcome addendum below. The review report records spec/plan hashes, task reviews, protected ledger verification, A/B/C source review, commands/results, limitations and prepared manifest digest.

- [ ] **Step 1 — RED:** add documentation assertions for all three states and explicit separation of lifecycle record, canonical aggregate and outer exit. Run the named test; expected missing status text.

- [ ] **Step 2 — Full software/source review:** independent reviewer inspects A original, B/C byte equality, OFF inert, ON reviewed hooks, common wrapper/client parity, schemas, invalid short-circuit, formulas/status, 18-launch fake lifecycle, outer supervision and historical smoke regression. Resolve all Critical/Important findings and rerun affected tasks.

- [ ] **Step 3 — Complete verification and exact-marker scan.**

```bash
PYTHONDONTWRITEBYTECODE=1 .venv/bin/pytest -q -p no:cacheprovider
.venv/bin/ruff check --no-cache src tests experiments
git diff --check
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -c '
from pathlib import Path
roots = [Path("src"), Path("tests"), Path("experiments"), Path("docs"), Path("README.md")]
markers = []
for root in roots:
    files = [root] if root.is_file() else [p for p in root.rglob("*") if p.is_file()]
    for path in files:
        try:
            lines = path.read_text(encoding="utf-8").splitlines()
        except UnicodeDecodeError:
            continue
        for number, line in enumerate(lines, 1):
            if line == "=======" or line.startswith("<<<<<<< ") or line.startswith(">>>>>>> "):
                markers.append(f"{path}:{number}:{line}")
print("\n".join(markers))
raise SystemExit(bool(markers))'
```

This checker returns success when exact anchored conflict markers are absent and ignores ordinary repeated equals/angle text. Recheck immutable protected baseline. Run required checker/review with `overhead_files=(README.md docs/protocols/mac-engine-events-v1.md tests/test_engine_overhead_commands.py results/reports/2026-09-27-mac-engine-event-overhead-software-review.md)`.

- [ ] **Step 4 — Offline parser/import preflight and prepared handoff.**

```bash
PYTHONPATH=src:.venv/lib/python3.12/site-packages \
  .venv-mlx/bin/python -B -c \
  'import sys; from paper1.cli import build_parser; p=build_parser(); assert "mlx" not in sys.modules; p.parse_args(["mei-overhead-prepare","--source-package","S","--model-snapshot","M","--output-dir","O","--seed","11"])'

PYTHONPATH=src:.venv/lib/python3.12/site-packages \
  .venv-mlx/bin/python -B -m paper1.cli mei-overhead-prepare \
  --source-package .venv-mlx/lib/python3.12/site-packages/mlx_lm \
  --model-snapshot /Users/quangtuan/.cache/huggingface/hub/models--mlx-community--Qwen2.5-3B-Instruct-4bit/snapshots/4f83f8f146fdf28b512a06562b671d7af4fab457 \
  --output-dir data/interim/mei-overhead-prepared-20260927-seed11-v1 \
  --seed 11
```

Expected: parser/import preflight succeeds without MLX/Metal import; preparation exits 0 with `PREPARED_NOT_AUTHORIZED`. Reload without live mode, attest, verify 18/72/216/288 and record manifest digest. Do not edit authorization, write a live command, start a server or run 288 attempts.

- [ ] **Step 5 — Final verification/review:** run required inspection for Task 10, `git diff --check`, link resolution, plan/spec hash check and immutable protected baseline. Refresh repository graph after actual code changes; report graph failures separately.

**Gate:** full suite/review/audits pass and one exact prepared manifest exists; live work remains separately unauthorized.

## Requirement-to-task traceability

| Spec/review requirement | Tasks | Authoritative proof |
| --- | --- | --- |
| §1 distinct C/B overhead and B/A fidelity | 3, 7 | four interval decisions and rule trace |
| §2 separated components/no dependency cycle | 1–9 | file map/interfaces; Task 7 precedes inner/outer launchers |
| §3 A original, B/C identical, same-process server attestation/env | 4, 8 | source and server-worker wrong-path/hash tests |
| §4 six permutations, exact cells/counts, clone hash rule | 1, 8 | workload and 18-launch tests |
| §5 common async client/header/timing/finish/token pairing | 5, 7 | backend/collector and aggregate mutation tests |
| §6 formulas/fixed t/sample SD/finite/`.17g` | 3 | hand-calculated tests |
| Invalid evidence emits no statistics | 3, 7 | monkeypatched interval short-circuit tests |
| §6.1 separate 16/4/12 C validator and 5/6 coverage | 3, 6, 7 | both validator suites and boundary tests |
| §7 strict status precedence | 3 | edge/precedence matrix |
| §8 integrity/environment/source/pairing/cleanup | 4–9 | adversarial preparation/collection/validator/lifecycle/supervisor tests |
| §9 60/240/30/30/3600, 17 cooldowns, no retry | 5, 8, 9 | fake clock/process tests |
| §10 exact evidence schemas and immutable bundles/lifecycle | 2, 5, 8 | schema mutation, checksum and no-replace tests |
| Stopped lifecycle always retains 18 ordered stateful refs | 2, 7, 8 | state/nullability mutations and failure injection at launches 1–18 |
| Cleanup/flush/post-power precede execution finalization and bundle publication | 5, 8 | exact lifecycle call-order assertions |
| Canonical condition digest is only manifest-byte SHA-256 | 2, 5–8 | producer/consumer digest mutation and recomputation tests |
| Strict versioned C report is C-only | 6, 7 | missing/extra/wrong-condition/digest tests |
| Offline worker stages; parent verifies and publishes | 7, 9 | canonical-root denial, staged-tamper and parent no-replace tests |
| Inner lifecycle vs outer aggregate/exit distinction | 7–9 | digest binding and exit mapping tests |
| Private executable client worker | 5, 8 | bound-run/parser/exit and child-launch tests |
| Burst failure reacts at first completion and drains boundedly | 5 | `FIRST_COMPLETED` plus cancellation-resistant fake |
| Final checks and outer-exit commit remain inside 3,600 s | 9 | shared-deadline exhaustion at every final phase |
| §11 TDD/review/prepared/separate live gates | 1–10 | RED/GREEN, independent reviews and prepared-only output |
| Historical/install/config protection after every task | all | immutable baseline ledger checks |
| Untracked file whitespace/direct content review | all | per-task deterministic checker and `sed` inspection |
| §12 deliverables 1–8; live deliverables conditional | 1–10 | modules, reports, review and manifest; no live result |
| §13 non-goals/no scientific promotion | 7, 10 | report language/status tests |
| §14 smoke separation/overhead not assessed | 4, 7, 10 | input-set tests and protected ledger |
| §15 method frozen, not data-selected | 3, 10 | spec hash and constant/formula tests |

## Final plan self-review

- [ ] Verify all 15 spec sections, the prior 12 corrections and the current 8 re-review corrections map to tasks/tests above.
- [ ] Verify exact type/function/schema names match across producer and consumer tasks; no generic execution mapping remains.
- [ ] Verify every production task has an explicit RED failure before GREEN and exact focused commands.
- [ ] Scan for unresolved placeholder language, empty implementation steps and undefined interfaces; replace any hit with exact behavior.
- [ ] Verify every task lists exact files for deterministic whitespace/direct-content inspection and immutable baseline recheck.
- [ ] Verify outer/inner/validator direction is Task 7 -> Task 8 -> Task 9 with no import or report/exit cycle.
- [ ] Verify only inner directly owns server/client, outer directly owns inner, and `run_owned` is offline-only.
- [ ] Verify the preparation command uses `PYTHONPATH=src:.venv/lib/python3.12/site-packages .venv-mlx/bin/python -B` and parser preflight imports no MLX.
- [ ] Verify no exact live command, authorization mutation, model execution, Git operation or historical edit appears.
- [ ] Run placeholder, interface, command, relative-link and deterministic whitespace checks on this plan; compute its final SHA-256.

## Execution handoff

After review, use `superpowers:subagent-driven-development`: one fresh implementer followed by spec-compliance and quality review for each task. With commits prohibited, use scoped file snapshots, exact tests, immutable baseline checks and written reviews. Stop after Task 10's prepared-only manifest; a live command requires a new explicit authorization.

## Execution progress ledger — 2026-10-09

- [x] V4 manifest SHA-256 `e49684fa90fbeca78054a4cf7a0095f669f897a1c897a41b53fa7c26c7db86bf` was separately authorized and consumed once.
- [x] V4 was retained as immutable `INVALID_EVIDENCE`: lifecycle SHA-256 `81f11770950fb5ed590ad85ef556b214c1ccb096d7e318c83348acb0201f380f`, aggregate SHA-256 `d0aef99ce0b20a8b24d13c9b89e798d3d2ba4621e59f3a65f41871fc1bc9f084`, outer-exit SHA-256 `0db923ab54dcc3e144d14fb7299e85fa89e8f7e23597a3f76ab1c8da15175058`.
- [x] Lifecycle outcome recorded: `FAILED`, 1 attempted, 0 completed, A `STARTED_NO_BUNDLE`, 17 not started, stop reason `listener_leak`. A client staging contains 4 setup plus 12 measured successful requests (8 Lin64, 8 Lin256, Lout32, `finish_reason=length`), but no condition bundle; staging is non-promotable.
- [x] Exit limitation recorded: inner and outer JSON both say 2, but no final process-runner OS-exit field was serialized before session close. Later no-listener/no-worker inspection is separate evidence; outer `no_owned_processes=false` is fail-closed due to the missing A bundle.
- [x] Narrow root cause recorded: post-cleanup bind-based `listener_available` conflated bind reusability with no `LISTEN` owner; `TIME_WAIT` is plausible but unproven.
- [x] Corrective behavior approved: retain pre-launch bind; after cleanup use a deadline-bounded ownership probe, mapping an owner to `listener_leak` and malformed/error/timeout/deadline outcomes to `listener_probe_failed`.
- [x] Independent review `/private/tmp/mei-v5-listener-release-review.md` returned `APPROVED` for source SHA-256 `232a980f5c841733e7bcd7787e03ccc659cd16b79d729fde47e62b769b016762` and test SHA-256 `f1de3b3b2b7bcf541fa8b090ecc7b3946d1684de62daffe4062fc6ba8e36f202`; 37 regression, 43 listener/lsof, 385 suite, lint, and whitespace checks passed.
- [x] V5 was prepared offline at `data/interim/mei-overhead-prepared-20261009-seed11-v5/manifest.json`, SHA-256 `0900a08fe8644b6b9748f4fa9db07619bc3565e1447e71685c1eafbe7982c3ee`. `/private/tmp/mei-v5-independent-review.md` returned `NOT APPROVED` because legacy schema v1 did not bind mutable controller code; all other v5 checks passed. V5 remains `PREPARED_NOT_AUTHORIZED`, must never run, and is not scientific evidence.
- [x] Controller provenance was added with strict TDD in `paper1.mei_overhead.prepare.v2`: inventory every `src/paper1/**/*.py` plus `experiments/run_mlx_event_overhead.py` by canonical relative path/SHA/size; reject mutation/addition/removal/symlink/path escape; recheck before publication and every attestation; preserve exact legacy v1 loading/attestation for v1–v5.
- [x] `/private/tmp/mei-controller-provenance-fix-review.md` returned `APPROVED` with no findings for source SHA-256 `6d734ccdeb3f9f6c9733d000f53eca59f9d89a89b315518f24b681c53a978dc0` and test SHA-256 `70828dbb8f41d438a556c07b9cef6af9a815377cacfd4d7eff5f752e1c4cae78`; RED 8, GREEN 8, preparation 181, workers 44, lifecycle/supervisor 295, aggregate 46, Ruff, and whitespace passed, and v1–v5 re-attested.
- [x] V6 was prepared at `data/interim/mei-overhead-prepared-20261010-seed11-v6/manifest.json`, SHA-256 `82b95f09babc8054a1133848ce04d4d7b7c59a30477a6c0b14675ccb878b8ca3`, remains `PREPARED_NOT_AUTHORIZED`, and is rejected and must never be authorized or run: site initialization could execute `_virtualenv.pth`/`_virtualenv.py` before attestation, transitive runtime dependencies were not closed, and later controller drift fails current attestation.
- [x] Closed-runtime schema-v3 correction approved: preserve exact v1/v2 compatibility; use `-S`/`no_site` for private Python; bind ordered no-follow closed base-stdlib (excluding site-packages), `.venv-mlx`, and harness `.venv` roots by path/digest/file count/bytes including `.py`/`.pyc`; reject or strip loader-environment overrides. Review `/private/tmp/mei-closed-runtime-fix-review.md`, SHA-256 `20798719fdaf17315d8dae365f893f07a04f7feed323fca9c3d887914d8e925e`.
- The cited closed-runtime review path is a transient historical artifact and is not present in the current workspace, so its reported SHA-256 cannot be reverified here. The prior independent outcome was recorded as `APPROVED` with reported review SHA-256 `20798719fdaf17315d8dae365f893f07a04f7feed323fca9c3d887914d8e925e`; current support for the correction comes from the independently attested v7 closed-runtime checks and the present tests and review artifacts.
- [x] Frozen-controller/actual-OS-exit v3 correction approved: manifest-bound harness root; package plus both runners frozen; exact `env -i`; positive 130/143 and signal handling across authorization/spawn/reap/cutoff/bounded publication; `reaped=true`. Review `/private/tmp/mei-actual-exit-runner-final-review.md`, SHA-256 `1f9d6e1268e14bf61efd97e7bb2856c8d103d0e16bc156a1149e9371f55a1a61`; 661 project tests and 10 independent signal probes.
- [x] V7 was prepared and independently offline-attested before use: `data/interim/mei-overhead-prepared-20261011-seed11-v7/manifest.json`, authorized SHA-256 `5be74556bae06154eb9af884f20ce34b6a5c01d306005db125a30f7aadee73a0`; strict v3, 18 launches/72 setup/216 measured/288 total, empty future-output roots, frozen controller/closed runtime/B-C identity/permissions/exact-`env -i` checks, and 14 harmless offline tests. Review `/private/tmp/mei-v7-attestation-review.md`, SHA-256 `f6ac10c26996f5401d485103a688a5d089bc386979cb72c422b95cd47f57b8a8`.
- [x] Exactly one authorized V7 lifecycle attempt was consumed: lifecycle `FAILED`, 1 attempted/0 completed, first A `STARTED_NO_BUNDLE`, and remaining 17 `PLANNED_NOT_STARTED`. The A staging collection has 16 successful requests but no condition bundle, so it is non-promotable. The canonical aggregate is `INVALID_EVIDENCE`; no timing promotion occurred.
- [x] The immutable V7 failure was a protected-file ordering mismatch during evidence construction. Retained lifecycle/aggregate/outer-exit/process-runner-exit SHA-256 values are `61bdf5dec7f5d4a7d56219c802d2b675cac25c35e322c6e99cec803408d94c69`, `df561e5b5cf47866e2a56aa4c519f07a690484ad305bb03ee159f5f60dd51969`, `a49f8ac450bec1904863ac076a0e0369e77069a57325d997b30912ae08f59dd9`, and `53dfc8af96790e78c55c9b208f0b59f5541178d26153830e9e7880303d42a0c8`. Both outer and process-runner exit codes are 2; the process runner is `reaped=true` and listener release is recorded.
- [x] Shared-boundary protected-source ordering correction approved by `/private/tmp/mei-v7-ordering-fix-review.md`, SHA-256 `96b0874d358a2cf727e3e05d85a360b0edd1118333deac697ef93d1f2972e463`. It does not repair or promote V7. V7 must never rerun; any future attempt requires a fresh V8 manifest and exact new authorization. `PREPARED_NOT_AUTHORIZED` remains a historical preparation-gate label, not the current V7 outcome.

At the V7 checkpoint, recorder overhead was `NOT_ASSESSED` and timing was `ENGINE_EVENT_DEBUG_ONLY_NOT_QUALIFIED_MAIN`.

## Post-plan execution-status addendum — 2026-10-13

This plan's prepared-only status literals above are historical Task 10 handoff states, not the current result. V8 is immutable `INVALID_EVIDENCE` after `power_unsafe` stopped 0/18 launches. V9 is immutable `INVALID_EVIDENCE` after 3/18 completed conditions and `occupied_listener`; the reviewed V10 correction places `SO_REUSEADDR` before the exact AF_INET/TCP pre-launch bind, preserves real-listener rejection, and does not prove `TIME_WAIT` caused V9.

V10 was consumed once and accepted: manifest `a03f2a38865756f53c3c38ea4571822bd4629791a2c1308b603d93872d7d6127`, lifecycle `bc886c05163fd6839655638f1f04b26e42359b8505966fb75c39300a19472319`, aggregate `d4d5dba803a0cc3cbcfde7bf12f3292982c3835f9d7312d52067a533b43d828b`, outer exit `5d8a307936611d9bda753d79518f7d3b5cd5511c054c7e26fa5a02fd6b77369b`, process-runner exit `17486a545bc01db9645fb748dcadbe2e2121da487b354227b0bd6662f6bcd522`, and outcome-review SHA-256 `49bdd5878809d44efa207ccfde5829bb88e58317c55efe69642aa2ea646d3335`. The lifecycle is `COMPLETE` at 18/18; the aggregate is `ACCEPTED`; all 18 bundle and six C-report bindings, overlap 6/6, and queued-while-active 6/6 are complete. Logger C/B is `ACCEPTED` and patch B/A `EQUIVALENT` for both primary metrics: mean latency 1.0079498896909722 and [0.99377900684455056, 1.0049666865634954], measured makespan 1.0080140888396896 and [0.9905439276278033, 1.0103502332590881]. The promotion is limited to qualified Mac-pilot evidence, never `QUALIFIED_MAIN` or NVIDIA/main evidence.

The reviewed append-only `mlx-instrumented-v1` export is `results/derived/mei-v10-mlx-instrumented-v1/`: 96 complete capped-output rows (24 setup, 24 sequential, 48 burst), table SHA-256 `aa8d2e4e04d77fe51d39d3a5cac152645a673f27595f52f5f580dbaa79d04194`, manifest SHA-256 `7e2f2df7bb40d76fde2fec90d5f499436505ca22fb1e85e3c7e7521bc75cd4a6`, and independent export-review SHA-256 `8591dac01f587bc495f55631064be177c6c7402013cc87b348f4c8981d95b7e1`. The exploratory diagnostic at `results/reports/2026-10-12-v10-engine-residence-diagnostic/` uses `S_res_ms/1000`, `x=(Lin-64)/192`, sequential `a+b*x`, burst `a+b*x+c*(C-1)`, and grouped six-fold LOBO 20/4 and 40/8. It remains `DIAGNOSTIC_EXECUTED` plus `MODEL_CALIBRATION_UNESTABLISHED`; its primary LogNormal results are sequential RMSE/CRPS 0.024985973492148112/0.017028212110418845 s with 21/24 90% hits and burst 0.13974973297976676/0.08422197030628038 s with 40/48. The diagnostic-review SHA-256 is `1eb654ecfd99ce74240ebf7d06e26cf75943244c2fd1973539020759c8fa5aa6`. The sequential block-1 90% result is 1/4 and block-1 NLPD is 6.136303138873759 versus pooled/equal-block mean -1.0168880216737666; this and dependent/overlapping folds preclude adequacy or winner claims. It does not establish a calibrated service law/tails, causal concurrency, output-length or oracle-online conclusion, or queue validation.
