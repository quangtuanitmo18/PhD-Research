# NVIDIA Raw-Evidence Persistence Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Status: DRAFT for researcher approval. Do not execute before approval.**

**Goal:** Every normally completed request of an NVIDIA campaign run is stored in a write-once,
digest-bound run bundle with its raw evidence, and an offline function rebuilds the stored
qualified `request_rows` bit-for-bit from that bundle alone.

**Architecture:** "Capture, then parse." The runtime reads the admission trace and receipt
bytes once, parses exactly those bytes through one pure function, and hands the bytes to
`_commit_run_bundle`. That function writes them as `O_EXCL` sidecars next to `bundle.json`,
which records their SHA-256 values. Raw `usage` and a run-level client clock descriptor are
added to each observation and to the run evidence block. `paper1.nvidia_evidence` verifies
and rebuilds offline using the same production parse, reconcile, validate and join code.

**Tech Stack:** Python 3.12 (`.venv`), pytest, existing `paper1` modules; no new dependencies.

**Spec:** `docs/plans/2026-11-09-nvidia-raw-evidence-persistence-spec.md`. Read it first.
§4 defines AC1–AC6; tasks cite them.

All paths are relative to `research/paper1-stochastic-service-queueing/`.

## Global Constraints

- No GPU, no model or weight download, no Docker build, no billable action. Only fake or
  local backends.
- Work on a new branch `feature/paper1-raw-evidence-v13`, created from the commit that contains
  the reviewed step-3 Category A fixes. Never push to `main`, never touch PR #2's branch, no merge.
- Never modify `outputs/releases/2026-11-02-transfer-bundle-v12/`, `configs/nvidia-campaign-v2-*.toml`,
  raw data or historical bundles.
- Do **not** edit any of the 67 test files pinned in `PREEXISTING_67_TEST_FILE_DIGESTS`
  (`tests/test_nvidia_remediation_audit.py`). In particular `tests/test_nvidia_campaign.py`,
  `tests/test_nvidia_runtime.py` and `tests/test_vllm_admission.py` are pinned. New tests go in
  the **new** file `tests/test_nvidia_raw_evidence.py`. Helpers go in
  `tests/raw_evidence_dryrun.py` (its name does not match `test_*.py`, so T12 counts are unaffected).
- Do not touch `analysis/main/`.
- Never change an expected value to make a test pass. Each task's tests must fail before its
  code change, except Task 1's golden capture, which pins **current** behaviour.
- Test command: `PYTHONDONTWRITEBYTECODE=1 .venv/bin/pytest -q --tb=short -p no:cacheprovider --basetemp=/private/tmp/p1-pytest-$(date +%s) <tests>`.
  Lint: `.venv/bin/ruff check <changed files>`. Run `git diff --check` before each commit.
- Commit after each task, with no push. End each commit message with
  `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.
- Schema identifiers, verbatim: `"paper1-nvidia-raw-evidence-v1"`; sidecar names
  `evidence/admission-trace.jsonl` and `evidence/admission-receipt.json`; status value
  `"RAW_CAPTURE_MISSING"`.

## Review Focus

1. **A run with zero completed requests** must not pass verification vacuously.
   `verify_run_evidence` reports `NO_COMPLETED_REQUESTS` (Task 7).
2. **Trace lines appended after capture** (late events from a still-running collector) must not
   change the sidecar or break the rebuild. The rebuild uses the captured bytes (Task 5).
3. **Two runs sharing one trace file**, including the reader's all-non-probe fallback, must each
   rebuild their own stored rows exactly (Task 7).
4. **Trace bytes with CRLF line endings, non-ASCII content or no trailing newline** must be stored
   and parsed byte-identically: compare bytes, not text (Task 3).
5. **A crash between the sidecar write and the `bundle.json` write** leaves orphan sidecars.
   A retry raises `FileExistsError`, and the verifier reports `ORPHAN_SIDECARS_NO_BUNDLE`
   (Tasks 6 and 7).

---

### Task 0: Preconditions

**Files:** none.

- [ ] **Step 1:** Confirm the step-3 work (2A, 2B, 6A, 8A) is committed and reviewed on
  `audit/paper1-gap-reconciliation-12a273c`. Record that commit hash as `BASE`.
- [ ] **Step 2:** `git switch -c feature/paper1-raw-evidence-v13 BASE`.
- [ ] **Step 3:** Record the v12 tree digest so it can be checked unchanged at the end:
  `find outputs/releases/2026-11-02-transfer-bundle-v12 -type f -print0 | sort -z | xargs -0 shasum -a 256 | shasum -a 256`.
  Write the value into the Task 9 checklist.

### Task 1: Dry-run harness and golden baseline (AC5)

**Files:**
- Create: `tests/raw_evidence_dryrun.py`
- Create: `tests/test_nvidia_raw_evidence.py`
- Create: `tests/fixtures/raw_evidence/golden-pre-v13.json`

**Interfaces:**
- Produces: `run_dryrun_campaign(tmp_path: Path, *, mean_itl_variants: Sequence[object], runs: int = 2, shared_trace: bool = True, crlf_trace: bool = False) -> DryRun`.
  `DryRun` is a frozen dataclass with `campaign_dir: Path`, `run_dirs: tuple[Path, ...]`,
  `trace_path: Path`, `sent_metrics: dict[str, dict[str, object]]` (request_id → the exact
  `metrics` dict the server sent) and `sent_usage: dict[str, dict[str, object]]`.
  Use the sentinel `ABSENT = object()` in `mean_itl_variants` to mean "omit the key".

- [ ] **Step 1:** Build `run_dryrun_campaign` by **copying** (not importing or editing) the
  local HTTP SSE server, admission-trace writer and CLI invocation sequence from
  `tests/test_nvidia_campaign.py::test_t5_remediation_production_runtime_hooks_none_with_local_http_server`.
  Request *i* cycles through `mean_itl_variants` for `metrics["mean_itl_ms"]`. When
  `shared_trace` is set, all runs append to one trace file. When `crlf_trace` is set, trace lines
  end with `\r\n`.
- [ ] **Step 2:** Write `test_golden_pre_v13_request_rows_capture`. It runs
  `run_dryrun_campaign(..., mean_itl_variants=(12.5,), runs=2)` on the **unchanged** code and
  compares, per run, `canon(outcome["request_rows"])`, `outcome["status"]`,
  `outcome["admission_valid"]` and `sorted(observation keys)` with
  `golden-pre-v13.json`. `canon` is defined in spec AC3. On the first run, generate the
  JSON with a one-off `--update-golden` env flag, then commit it.
- [ ] **Step 3:** Run the test. Expected: PASS against the committed golden file.
- [ ] **Step 4:** Commit: `test(paper1): add raw-evidence dry-run harness and pre-v13 golden rows`.

### Task 2: Verbatim `usage` capture in the stream backend (G3)

**Files:**
- Modify: `src/paper1/backends/base.py` (`BackendResult`)
- Modify: `src/paper1/backends/openai_stream.py:64-95` (`_parse_sse_chunk_dict`) and `:573-585` (`_final_metadata`), plus both call sites (`:296`, `:556`)
- Test: `tests/test_nvidia_raw_evidence.py`

**Interfaces:**
- Produces: `BackendResult.raw_usage: Mapping[str, object] | None = None`.
- Produces: `_final_metadata(last_chunk) -> tuple[int | None, int | None, dict[str, object], dict[str, object] | None]`.
  The 4th item is raw usage.
- SSE path: `_parse_sse_chunk_dict` sets `chunk.raw_usage = dict(payload["usage"])` when it is
  a mapping. SDK path: `usage.model_dump(exclude_unset=True)`, documented in the docstring as
  "SDK-normalised".

- [ ] **Step 1:** Test `test_sse_final_metadata_keeps_usage_verbatim`. A payload with
  `usage = {"prompt_tokens": 64, "completion_tokens": 7, "total_tokens": 71, "prompt_tokens_details": None, "x_extra": 1}`
  gives `raw_usage == that dict`, compared with `==` and identical key order.
- [ ] **Step 2:** Test `test_backend_result_raw_usage_defaults_none`: constructing it
  without `raw_usage` gives `None`.
- [ ] **Step 3:** Run both. Expected: FAIL (attribute missing).
- [ ] **Step 4:** Implement the interfaces above.
- [ ] **Step 5:** Run both, plus `tests/test_backends.py`, `tests/test_nvidia_runtime.py` and
  `tests/test_nvidia_campaign.py`. Expected: PASS.
- [ ] **Step 6:** Commit: `feat(paper1): keep raw usage from final SSE chunk in BackendResult`.

### Task 3: Pure admission-trace parser (G5 groundwork)

**Files:**
- Modify: `src/paper1/nvidia_commands.py:887-1010`
- Test: `tests/test_nvidia_raw_evidence.py`

**Interfaces:**
- Produces: `parse_admission_trace_bytes(trace_bytes: bytes, receipt_bytes: bytes | None, *, request_id_prefix: str | None = None, target_request_ids: set[str] | None = None, client_requests: list[Any] | None = None) -> tuple[AdmissionEvent, ...]`.
  This is today's logic after the file read, moved unchanged: receipt interpretation, strict
  UTF-8 decode, JSONL validation, events, reconcile (mutating `client_requests` in place, as
  today), ID resolution, probe filter **including the fallback**, and `event_seq` renumbering.
- `_read_admission_events_from_disk` keeps its signature. It resolves the path, reads trace and
  receipt bytes once (`Path.read_bytes`, symlinks refused as today) and delegates.
- `VllmAdmissionCollector.read_jsonl_events` takes a path. If it has no bytes or text
  variant, add `read_jsonl_events_from_text(text: str, *, allow_incomplete: bool)` in
  `src/paper1/vllm_admission.py`, holding the logic the path version already uses, and make the
  path version delegate.

- [ ] **Step 1:** Test `test_bytes_parser_equals_disk_reader_on_dryrun_trace`. On the Task 1
  trace (with and without receipt, and `crlf_trace=True`), the old `_read_admission_events_from_disk`
  output equals `parse_admission_trace_bytes(trace.read_bytes(), receipt or None, ...)` output
  (compare `dataclasses.astuple` per event).
  Write this test **before** refactoring. It fails only because the function does not exist yet.
- [ ] **Step 2:** Test `test_bytes_parser_rejects_invalid_utf8`: `b"\xff\n"` raises `UnicodeDecodeError`.
- [ ] **Step 3:** Run. Expected: FAIL (ImportError).
- [ ] **Step 4:** Implement the extraction.
- [ ] **Step 5:** Run Task 3 tests, `tests/test_nvidia_campaign.py` and `tests/test_vllm_admission.py`. Expected: PASS.
- [ ] **Step 6:** Commit: `refactor(paper1): extract pure admission-trace byte parser`.

### Task 4: `paper1.nvidia_evidence` primitives (G4, G6)

**Files:**
- Create: `src/paper1/nvidia_evidence.py`
- Test: `tests/test_nvidia_raw_evidence.py`

**Interfaces:**
- Produces: `RAW_EVIDENCE_SCHEMA = "paper1-nvidia-raw-evidence-v1"`.
- Produces: `write_once(path: Path, data: bytes) -> str`. Creates parent dirs, uses
  `os.open(path, O_WRONLY | O_CREAT | O_EXCL | O_NOFOLLOW, 0o444)`, does a full write and
  `fsync`, and returns the SHA-256 hex digest. Raises `FileExistsError` if the path exists
  (including as a symlink).
- Produces: `client_clock_descriptor() -> dict[str, object]` with keys `source`
  (`"time.perf_counter_ns"`), `perf_counter_info` and `monotonic_info` (from
  `time.get_clock_info`: `implementation`, `monotonic`, `adjustable`, `resolution`),
  `host_boot_id` (Linux `/proc/sys/kernel/random/boot_id`, macOS `sysctl -n kern.bootsessionuuid`,
  else `None`), `pid`, and `domain_id = f"perf_counter:{host_boot_id or 'unknown-boot'}:{pid}"`.

- [ ] **Step 1:** Test `test_write_once_refuses_existing_and_symlink` (second call raises
  `FileExistsError`; a pre-existing symlink at the path raises and its target is untouched) and
  `test_write_once_returns_sha256` (equals `hashlib.sha256(data).hexdigest()`).
- [ ] **Step 2:** Test `test_client_clock_descriptor_shape_and_stability`. Two calls in one
  process are equal, `domain_id` is non-empty, and it never equals the dry-run engine
  `clock_domain_id`.
- [ ] **Step 3:** Run. Expected: FAIL (module missing).
- [ ] **Step 4:** Implement.
- [ ] **Step 5:** Run. Expected: PASS.
- [ ] **Step 6:** Commit: `feat(paper1): add write-once and client clock descriptor evidence primitives`.

### Task 5: Runtime capture (G1, G2, G3, G4, G5)

**Files:**
- Modify: `src/paper1/nvidia_runtime.py`: the stream dispatcher result dicts (`:6616-6650`
  and the `res` path `:6705-6760`); `execute_run` evidence block (`:7604-7690`); hook type at
  `:4428`
- Modify: `src/paper1/nvidia_commands.py:4989-5011` (`_prod_admission_collector`)
- Test: `tests/test_nvidia_raw_evidence.py`

**Interfaces:**
- Consumes: `BackendResult.raw_usage` (Task 2), `parse_admission_trace_bytes` (Task 3),
  `client_clock_descriptor`, `RAW_EVIDENCE_SCHEMA` (Task 4).
- Produces: each observation gains `"usage": dict | None` and `"client_clock": "run"`.
- Produces: the admission hook may return `(events, admission_cfg, raw_capture)`, where
  `raw_capture = {"trace_bytes": bytes, "receipt_bytes": bytes | None, "source_path": str}`.
  The production hook reads the bytes once and parses those same bytes. A 2-tuple is still accepted.
- Produces: `result_dict["raw_evidence"]` with keys `schema_version`, `status` (`"CAPTURED"` or
  `"RAW_CAPTURE_MISSING"`), `admission_config` (`dataclasses.asdict`, tuples as lists),
  `client_clock_probe_value`, `client_clock`, `run_plan_fields`
  (`{"run_id", "generation_mode", "output_max_tokens"}`), and `admission_trace_source_path`.
  Also `result_dict["_raw_evidence_blobs"] = {"admission-trace.jsonl": bytes, "admission-receipt.json": bytes}`
  (receipt omitted when `None`).

- [ ] **Step 1:** Test `test_execute_run_outcome_carries_raw_evidence`. A dry-run single run gives
  `raw_evidence.status == "CAPTURED"`, `_raw_evidence_blobs["admission-trace.jsonl"]` equals the
  trace bytes as they were at capture time, and every completed observation has `usage` equal
  to `sent_usage[request_id]`.
- [ ] **Step 2:** Test `test_late_trace_append_does_not_change_captured_bytes` (Review Focus 2).
  After `execute_run` returns, append a line to the trace file. The blob still equals the
  pre-append bytes, and the stored `request_rows` are unchanged.
- [ ] **Step 3:** Test `test_two_tuple_hook_marks_raw_capture_missing`. A hook returning
  `(events, cfg)` gives `raw_evidence.status == "RAW_CAPTURE_MISSING"`, no blob, and an unchanged
  `status`.
- [ ] **Step 4:** Run. Expected: FAIL.
- [ ] **Step 5:** Implement. Do **not** set `client_clock_domain_id` from the descriptor (Gap 5 unchanged).
- [ ] **Step 6:** Run Task 5 tests, the Task 1 golden test, `tests/test_nvidia_runtime.py` and
  `tests/test_nvidia_campaign.py`. Expected: PASS. The golden test passes because existing keys
  and rows are unchanged. The golden comparison of `sorted(observation keys)` is updated **only**
  by adding the two documented keys `usage` and `client_clock`. List this explicitly in the commit
  message as an approved schema addition from spec §5.2, not an expectation change.
- [ ] **Step 7:** Commit: `feat(paper1): capture raw admission trace, usage and clock evidence per run`.

### Task 6: Write-once bundle commit with sidecars (G1, G6, AC4, AC6)

**Files:**
- Modify: `src/paper1/nvidia_campaign.py:1304-1376` (`_commit_run_bundle`)
- Test: `tests/test_nvidia_raw_evidence.py`

**Interfaces:**
- Consumes: `write_once` (Task 4); `_raw_evidence_blobs` and `raw_evidence` (Task 5).
- Produces: `raw/<run_id>/evidence/admission-trace.jsonl` and `admission-receipt.json`
  (`sealed-final/<run_id>/…` for FINAL), written **before** `bundle.json`.
  `bundle.json["outcome"]["raw_evidence"]["sidecars"] = {name: {"sha256": str, "bytes": int}}`.
  `_raw_evidence_blobs` is popped and never serialised. `bundle.json` itself goes through
  `write_once`. The `observations.json`, `warmup-evidence.json` and `drain-evidence.json` copies
  keep their current behaviour.

- [ ] **Step 1:** Test `test_commit_writes_sidecars_then_bundle_and_records_digests`. Each sidecar's
  digest in `bundle.json` matches the file, and no `bytes` objects or `_raw_evidence_blobs` key
  appear in `bundle.json`.
- [ ] **Step 2:** Test `test_second_commit_of_same_run_raises` (`FileExistsError`, and the existing
  files are byte-identical afterwards).
- [ ] **Step 3:** Test `test_orphan_sidecars_block_retry` (Review Focus 5). Pre-create
  `evidence/admission-trace.jsonl`; the commit raises `FileExistsError` and creates no `bundle.json`.
- [ ] **Step 4:** Test `test_final_split_commits_under_sealed_final`.
- [ ] **Step 5:** Run. Expected: FAIL.
- [ ] **Step 6:** Implement.
- [ ] **Step 7:** Run Task 6 tests, the Task 1 golden test and `tests/test_nvidia_campaign.py`. Expected: PASS.
- [ ] **Step 8:** Commit: `feat(paper1): write-once run bundle with digest-bound raw evidence sidecars`.

### Task 7: Offline verify and bit-for-bit rebuild (AC1, AC2, AC3)

**Files:**
- Modify: `src/paper1/nvidia_evidence.py`
- Test: `tests/test_nvidia_raw_evidence.py`

**Interfaces:**
- Consumes: `parse_admission_trace_bytes` (Task 3), `build_request_rows_from_observations`,
  `reconcile_admission_events_and_requests`, `validate_admission_trace`, `join_state`, and
  `AdmissionConfig` (the existing production functions, called exactly as `execute_run`
  calls them at `nvidia_runtime.py:7629-7690`).
- Produces: `canonical_json(obj: object) -> str` (spec AC3 `canon`).
- Produces: `reconstruct_run_evidence(bundle_dir: Path) -> ReconstructedRun`, a frozen
  dataclass with `request_rows: list[dict]`, `admission_valid: bool` and
  `admission_errors: list[str]`. It uses the same row-dict construction as `execute_run`; factor
  that into one helper `request_row_to_dict(qr) -> dict` in `nvidia_runtime.py` and use it in both places.
- Produces: `verify_run_evidence(bundle_dir: Path) -> EvidenceReport`, a frozen dataclass with
  `ok: bool`, `errors: tuple[str, ...]` and `completed_count: int`. Error codes:
  `SIDECAR_DIGEST_MISMATCH:<name>`, `SIDECAR_MISSING:<name>`, `ORPHAN_SIDECARS_NO_BUNDLE`,
  `RAW_CAPTURE_MISSING`, `NO_COMPLETED_REQUESTS`, `INCOMPLETE_REQUEST_EVIDENCE:<request_id>:<field>`,
  `MISSING_ENGINE_EVENT:<request_id>:<kind>`, and `REBUILD_MISMATCH`. AC1 field checks are
  exactly the spec §4 AC1 list. `ok` is true only when `errors` is empty.
- It reads only `bundle_dir`. It takes no runtime config, no campaign dir and no network, and it
  never globs sibling or FINAL directories.

- [ ] **Step 1:** Test `test_rebuild_matches_stored_rows_bit_for_bit` (AC3). For every run of
  `run_dryrun_campaign(..., runs=2, shared_trace=True)`, the rebuilt rows, `admission_valid` and
  `admission_errors` give `canonical_json` equal to the stored values (Review Focus 3).
- [ ] **Step 2:** Test `test_mean_itl_variants_stored_verbatim` (AC2). With variants
  `(12.5, -5.0, float("nan"), True, None, ABSENT)`, each stored `raw_metrics` matches
  `sent_metrics` on key presence, `type()` and `repr()`.
- [ ] **Step 3:** Test `test_verify_reports_complete_evidence` (AC1): `ok is True` and
  `completed_count` equals the number of completed requests.
- [ ] **Step 4:** Test `test_verify_detects_one_byte_tamper` (AC4). Flip one byte in each
  sidecar in turn (copy the bundle dir first). The result contains
  `SIDECAR_DIGEST_MISMATCH:<name>`.
- [ ] **Step 5:** Test `test_verify_rejects_zero_completed_run` (Review Focus 1) and
  `test_verify_reports_orphan_sidecars` (Review Focus 5).
- [ ] **Step 6:** Test `test_crlf_trace_round_trip` (Review Focus 4): with `crlf_trace=True`,
  the sidecar bytes equal the trace bytes and Step 1's assertion holds.
- [ ] **Step 7:** Run. Expected: FAIL.
- [ ] **Step 8:** Implement.
- [ ] **Step 9:** Run all of `tests/test_nvidia_raw_evidence.py`. Expected: PASS.
- [ ] **Step 10:** Commit: `feat(paper1): offline raw-evidence verifier and bit-for-bit request-row rebuild`.

### Task 8: Whole-branch verification

**Files:** none, unless a failure needs a fix in the owning task's files.

- [ ] **Step 1:** Run the full `tests/` suite. Report passed / failed / xfailed / errors, separating
  the known environmental failures (missing `.venv-mlx` and `data/interim`) and the known
  `test_vllm_admission` timing flake from new failures. The release-digest tests
  (`test_t12_protected_historical_checkpoints_and_readonly_release_digests` and release-descriptor
  tests) **are expected to fail** until Task 9. List them by name.
- [ ] **Step 2:** `ruff check` on all changed files; `git diff --check`.
- [ ] **Step 3:** Record sidecar bytes per run from the dry-run (spec §7 storage risk) in the Task 8
  report.
- [ ] **Step 4:** Run `graphify update .` (repo root). If it does not finish, say so.
- [ ] **Step 5:** **STOP** and report to the researcher. Task 9 needs separate approval.

### Task 9: Release v13 (separate approval gate)

**Files:**
- Modify: `src/paper1/nvidia_release.py:214` (`REQUIRED_RELEASE_SOURCE_FILES`: add `src/paper1/nvidia_evidence.py`)
- Modify: `environment/nvidia/release.json` (via `scripts/sync_release_hashes.py`)
- Modify: `tests/test_nvidia_remediation_audit.py` (release pins: `release.json` SHA-256, `len(file_digests)`; currently 81, which becomes 82)
- Create: a new transfer bundle directory `outputs/releases/<date>-transfer-bundle-v13/`, using the
  existing packaging function `package_release_transfer_bundle`

- [ ] **Step 1:** Confirm with the researcher that v13 also carries the step-3 fixes (spec §5.6).
- [ ] **Step 2:** Add the module to `REQUIRED_RELEASE_SOURCE_FILES`, run `scripts/sync_release_hashes.py`,
  and update the T12 pins to the new values. These are approved release identity changes,
  recorded in the commit message.
- [ ] **Step 3:** Package v13. Verify `verify_release_descriptor` returns `descriptor_verified is True`.
- [ ] **Step 4:** Recompute the v12 tree digest from Task 0 Step 3. It must be identical.
- [ ] **Step 5:** Full suite again; same reporting as Task 8 Step 1. The release-digest tests must
  now pass.
- [ ] **Step 6:** Commit: `release(paper1): v13 descriptor with Category A fixes and raw-evidence persistence`. No push.
