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

---

## Addendum A tasks: persist the generated output text (spec §8, Option A)

**Status: APPROVED by the researcher in chat on 2026-11-10.**

Added 2026-11-10 after the researcher approved Option A in chat. Tasks 7A–7C run **after**
Task 7 and before Task 8. They do not change Tasks 0–7, which were written before the addendum
(Tasks 1–6 are already committed; Task 6 is `ddcaa08`).

**Read first:** spec §8 (OT1–OT8 and the record format in §8.4).

**Extra global constraints (verbatim from spec §8.4):**

- No change to `src/paper1/backends/`. The request payload stays byte-identical (OT7);
  `return_token_ids` is not used.
- Schema `"paper1-nvidia-output-text-v1"`. Blob key and sidecar name `output-text.jsonl.gz`
  (bare name, as Task 6 keys the admission sidecars); on disk `<bundle_dir>/evidence/output-text.jsonl.gz`;
  metadata `path` value `"evidence/output-text.jsonl.gz"`.
- Record line: `json.dumps(rec, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False) + "\n"`,
  records sorted by `(request_index, request_id)`.
- `output_text_sha256 = sha256(text.encode("utf-8", "surrogatepass")).hexdigest()`;
  `output_text_utf8_bytes = len` of those bytes.
- Compression `gzip.compress(data, compresslevel=9, mtime=0)`; metadata `compression` value `"gzip-9-mtime0"`.
- `capture` values `"STREAM_CONTENT"` and `"ABSENT"`; metadata `status` values `"CAPTURED"`,
  `"PARTIAL_CAPTURE"` and `"MISSING"`.
- Module name: the primitives live in `src/paper1/nvidia_raw_evidence.py` (renamed from the
  plan's `nvidia_evidence.py` in `5f6ddf1`, because `paper1.nvidia_evidence` already exists).
- Warmup requests are out of scope (spec §8.8 item 2).

**Review Focus (Addendum A):**

1. **Closed-loop workers append records concurrently**, so arrival order varies. The sidecar bytes
   must not depend on it (Task 7A, shuffled-input test).
2. **The same `request_id` at two `request_index` values** (retry with a reused ID) must give two
   records, not one (Task 7A).
3. **A run with zero observations** must still get a valid, empty sidecar with `record_count == 0`
   (Task 7A); the verifier's existing `NO_COMPLETED_REQUESTS` covers its conformance.
4. **Text with NUL, ` `, CR/LF and a lone surrogate** must round-trip exactly (Task 7A).
5. **A failed request in a FAILED run** (admission trace invalid) must still get its text in the
   bundle (Task 7B, stream-cut test).

### Task 7A: Output-text sidecar codec (pure functions)

**Files:**
- Modify: `src/paper1/nvidia_raw_evidence.py`
- Test: `tests/test_nvidia_raw_evidence.py`

**Interfaces:**
- Produces: `OUTPUT_TEXT_SCHEMA = "paper1-nvidia-output-text-v1"`,
  `OUTPUT_TEXT_SIDECAR = "output-text.jsonl.gz"`.
- Produces: `build_output_text_record(obs_entry: Mapping[str, object], output_text: object) -> dict[str, object]`.
  Copies `request_index`, `request_id`, `request_status`, `finish_reason`, `generation_mode` and
  `output_tokens_actual` from `obs_entry` (missing key gives `None`). When `type(output_text) is str`:
  `capture="STREAM_CONTENT"` plus text, SHA-256 and UTF-8 length. Otherwise `capture="ABSENT"`
  and the three text fields are `None`.
- Produces: `encode_output_text_sidecar(records: Sequence[Mapping[str, object]]) -> tuple[bytes, dict[str, object]]`.
  Returns the gzip bytes and the metadata dict with keys `schema_version`, `path`, `compression`,
  `record_count`, `absent_count`, `uncompressed_sha256`, `uncompressed_bytes`, `status`
  (`"PARTIAL_CAPTURE"` if `absent_count > 0`, else `"CAPTURED"`). No I/O.
- Produces: `decode_output_text_sidecar(gz_bytes: bytes) -> list[dict[str, object]]`. Raises
  `ValueError` on bad gzip, a non-JSON line, or a missing final newline.

- [ ] **Step 1:** Test `test_output_text_record_hashes_exact_text`, parametrised over
  `["", "tok!", "Привет 世界 🙂", "a\r\nb\tc d\x00e", "x\ud800y"]`: `capture == "STREAM_CONTENT"`,
  SHA-256 and byte length follow the global formula, and
  `decode_output_text_sidecar(encode_output_text_sidecar([rec])[0])[0]["output_text"]` equals the
  input under `==` and `repr` (Review Focus A4).
- [ ] **Step 2:** Test `test_output_text_record_absent_when_text_missing` for `None` and `b"x"`:
  `capture == "ABSENT"`, text fields `None`; the encoded metadata has `absent_count == 1` and
  `status == "PARTIAL_CAPTURE"`.
- [ ] **Step 3:** Test `test_encode_is_sorted_canonical_and_deterministic`. Five records, one pair
  sharing a `request_id` at two indices: encoding them in two different orders gives identical
  bytes (Review Focus A1); `gz[4:8] == b"\x00\x00\x00\x00"`; the decompressed bytes are ASCII,
  each line equals the global line formula, lines are sorted, and both shared-ID records are
  present (Review Focus A2); `uncompressed_sha256` and `uncompressed_bytes` match the
  decompressed bytes.
- [ ] **Step 4:** Test `test_encode_empty_run_gives_valid_empty_sidecar` (Review Focus A3):
  `encode_output_text_sidecar([])` decodes to `[]` with `record_count == 0` and `status == "CAPTURED"`.
- [ ] **Step 5:** Test `test_decode_rejects_malformed`: non-gzip bytes, a gzip of `b"{bad\n"`, and a
  gzip of a valid line without its trailing newline each raise `ValueError`.
- [ ] **Step 6:** Run. Expected: FAIL (ImportError).
- [ ] **Step 7:** Implement the interfaces above.
- [ ] **Step 8:** Run Task 7A tests and all of `tests/test_nvidia_raw_evidence.py`. Expected: PASS.
- [ ] **Step 9:** Commit: `feat(paper1): add output-text sidecar codec for raw evidence`.

### Task 7B: Runtime capture of output text (OT1–OT4, OT6)

**Files:**
- Modify: `src/paper1/nvidia_runtime.py`: dispatcher `common_fields` (`:6670-6706`), the
  test-double `send_streaming_request` branch `base_res` (`:6789-6830`), the `execute_run`
  observation loop (`:7516-7558`), the three PARTIAL early returns (near `:7034-7060`,
  `:7117-7141`, `:7162-7186`) and the final return (`:7786-7793`). Line numbers are as of `7fabfdf`.
- Modify: `tests/raw_evidence_dryrun.py`
- Test: `tests/test_nvidia_raw_evidence.py`

**Interfaces:**
- Consumes: `build_output_text_record`, `encode_output_text_sidecar`, `OUTPUT_TEXT_SIDECAR` (Task 7A).
- Produces: every dispatcher result carries `"_output_text": b_res.content`. The test-double
  branch adds it only when `getattr(res, "content", None)` is a `str`.
- Produces: `execute_run` pops `_output_text` from `resp` before the whitelist copy, so it never
  appears in `obs_entry`. It builds one record per `obs_entry` with `build_output_text_record`.
- Produces: every `execute_run` return that has `"observations"` also has
  `result["_raw_evidence_blobs"][OUTPUT_TEXT_SIDECAR]` and `result["raw_evidence"]["output_text"]`
  (the Task 7A metadata). Where no `raw_evidence` exists yet (the PARTIAL early returns), create
  `{"schema_version": RAW_EVIDENCE_SCHEMA, "status": "RAW_CAPTURE_MISSING", "output_text": meta}`.
  The admission blob keys and `raw_evidence["status"]` keep their Task 5 meaning.
- Produces (harness): `run_dryrun_campaign(..., content_script: Callable[[str], Sequence[str] | None] | None = None, stream_cut: Callable[[str], int | None] | None = None)`.
  For a measurement request (`"-req-"` in the ID, not warmup), when `content_script(req_id)` returns
  deltas, the server sends one chunk per delta (the first also has `"role": "assistant"`) and then
  the existing final chunk (finish reason, usage, metrics) with `"content": ""`. When
  `stream_cut(req_id)` returns `k`, the server sends only the first `k` delta chunks and closes the
  connection (no final chunk, no `[DONE]`). `DryRun` gains `sent_deltas: dict[str, tuple[str, ...]]`
  (default empty). With both arguments `None` the server output is byte-identical to today.

- [ ] **Step 1:** Test `test_dispatcher_carries_output_text_for_every_status`. A fake backend whose
  `generate` returns `BackendResult(content="ab", request_status=s, ...)` for each `s` in
  `COMPLETED, FAILED, CANCELLED, TIMED_OUT, HTTP_ERROR, CONNECTION_ERROR` gives
  `resp["_output_text"] == "ab"`.
- [ ] **Step 2:** Test `test_backend_failure_paths_keep_partial_content`, parametrised over a fake
  `_stream_factory` that yields `k` delta chunks and then raises `TimeoutError` (`TIMED_OUT`),
  `APIConnectionError` (`CONNECTION_ERROR`), `asyncio.CancelledError` (`CANCELLED`), or raises
  `APIStatusError` before any chunk (`HTTP_ERROR`, `k = 0`): `result.content == "".join(first k deltas)`.
  This pins **existing** backend behaviour (spec §8.2), so it passes before the change; say so in
  the commit message.
- [ ] **Step 3:** Test `test_output_text_sidecar_one_record_per_observation` (OT1, OT2, OT4). Dry run
  with `content_script` returning `("tok", "Привет ", "世界🙂", "\n", "\ud800", "")` and enough runs to
  include one FIXED_LENGTH and one NATURAL_EOS run. For each run, decoding the blob gives the same
  multiset of `(request_index, request_id)` as `result["observations"]`; each `output_text` equals
  `"".join(sent_deltas[request_id])`; both generation modes occur; no observation has a key
  `_output_text`; `raw_evidence["output_text"]["status"] == "CAPTURED"`.
- [ ] **Step 4:** Test `test_stream_cut_keeps_partial_text` (OT3, Review Focus A5). In the first run,
  `stream_cut` returns `2` for one measurement request and `0` for another. Their records have
  `request_status != "COMPLETED"`, `capture == "STREAM_CONTENT"`, and `output_text` equal to the
  first two deltas joined and `""`. This must hold whatever the run's `status` is (it may be FAILED).
- [ ] **Step 5:** Test `test_partial_early_return_carries_output_text`. Copy the setup of
  `tests/test_nvidia_runtime.py::test_budget_watchdog_bounds_nominal_timeouts_and_stops_mid_run_with_partial_counts`
  (do not import or edit that file), with the dispatcher adding `"_output_text": f"text-{req_idx}"`.
  The result has `status == "PARTIAL"`, `raw_evidence["status"] == "RAW_CAPTURE_MISSING"`, and one
  decoded record per observation with those texts.
- [ ] **Step 6:** Test `test_output_text_independent_of_admission_capture` (OT6). With the setup of
  `test_two_tuple_hook_marks_raw_capture_missing`: `raw_evidence["status"] == "RAW_CAPTURE_MISSING"`,
  `raw_evidence["output_text"]["status"] == "CAPTURED"`, the output-text blob is present and no
  admission blob is.
- [ ] **Step 7:** Run. Expected: Step 2 PASS (characterisation); Steps 1, 3–6 FAIL.
- [ ] **Step 8:** Implement the interfaces above (harness first, then runtime).
- [ ] **Step 9:** Run Task 7B tests, the Task 1 golden test **with `golden-pre-v13.json` unchanged**
  (observation keys must not change: OT7), `tests/test_nvidia_runtime.py` and
  `tests/test_nvidia_campaign.py`. Expected: PASS.
- [ ] **Step 10:** Commit: `feat(paper1): capture generated output text per run as raw evidence`.

### Task 7C: Commit and verify the output-text sidecar (OT5, OT8)

**Files:**
- Modify: `src/paper1/nvidia_campaign.py:1333-1348` (`_commit_run_bundle` sidecar block, as of `ddcaa08`)
- Modify: the module holding `verify_run_evidence` after Task 7 (expected `src/paper1/nvidia_raw_evidence.py`)
- Test: `tests/test_nvidia_raw_evidence.py`

**Interfaces:**
- Consumes: `decode_output_text_sidecar`, `OUTPUT_TEXT_SIDECAR` (7A); the 7B outcome keys;
  `verify_run_evidence` and `EvidenceReport` (Task 7).
- Produces: `_commit_run_bundle` writes `OUTPUT_TEXT_SIDECAR` with `write_once` into
  `<bundle_dir>/evidence/` whenever the blob is present, **independent of**
  `raw_evidence["status"]`, before `bundle.json`, and records it in
  `raw_evidence["sidecars"][OUTPUT_TEXT_SIDECAR] = {"sha256", "bytes"}`. The admission sidecars
  keep their Task 6 condition. Nothing is written to `runs/<run_id>/`.
- Produces: `verify_run_evidence` adds these error codes. A tampered compressed file is caught by
  Task 7's generic `SIDECAR_DIGEST_MISMATCH:output-text.jsonl.gz` (this is spec OT5's
  sidecar-digest check; no second code). New: `OUTPUT_TEXT_MISSING`,
  `OUTPUT_TEXT_CONTENT_DIGEST_MISMATCH`, `OUTPUT_TEXT_RECORD_DIGEST_MISMATCH:<request_id>`,
  `OUTPUT_TEXT_RECORD_SET_MISMATCH`, `OUTPUT_TEXT_FIELD_MISMATCH:<request_id>:<field>` (the four
  copied observation fields), and `OUTPUT_TEXT_ABSENT:<request_id>` (an `ABSENT` record is never
  accepted silently).
- Produces: `load_output_texts(bundle_dir: Path) -> dict[str, str | None]`, keyed by `request_id`
  (if a `request_id` occurs twice, key `f"{request_id}#{request_index}"` for both). It runs
  `verify_run_evidence` first and raises `ValueError` listing the errors if `ok` is false. Like
  Task 7, it reads only `bundle_dir`: no runtime config, no campaign dir, no network, no globbing
  of sibling or FINAL directories.

- [ ] **Step 1:** Test `test_commit_writes_output_text_sidecar_before_bundle`. Commit an outcome
  with the output-text blob: the file exists under `evidence/`, its digest and size are in
  `raw_evidence["sidecars"]`, and `runs/<run_id>/` has no output-text file. Order: wrap
  `paper1.nvidia_raw_evidence.write_once` with monkeypatch (the commit imports it at call time)
  and assert the output-text path is written before `bundle.json`.
- [ ] **Step 2:** Test `test_commit_writes_output_text_when_admission_capture_missing` (OT6 at
  commit level): `raw_evidence["status"] == "RAW_CAPTURE_MISSING"` still gives the output-text
  sidecar and only that sidecar.
- [ ] **Step 3:** Test `test_verify_output_text_tamper` (OT5) on copies of a dry-run bundle dir:
  (a) flipping one byte of the compressed file gives `SIDECAR_DIGEST_MISMATCH:output-text.jsonl.gz`;
  (b) changing one character of one text and recompressing, with the sidecar digest in
  `bundle.json` patched to match, gives both `OUTPUT_TEXT_RECORD_DIGEST_MISMATCH:<id>` and
  `OUTPUT_TEXT_CONTENT_DIGEST_MISMATCH`; (c) dropping one record gives
  `OUTPUT_TEXT_RECORD_SET_MISMATCH`; (d) deleting the file gives `SIDECAR_MISSING:output-text.jsonl.gz`.
- [ ] **Step 4:** Test `test_load_output_texts_offline` (OT8). Copy one dry-run bundle dir alone to a
  fresh temporary directory; `load_output_texts` returns exactly the texts of Task 7B Steps 3–4 for
  that run, and raises `ValueError` on each Step 3 corruption.
- [ ] **Step 5:** Run. Expected: FAIL.
- [ ] **Step 6:** Implement.
- [ ] **Step 7:** Run all of `tests/test_nvidia_raw_evidence.py`, `tests/test_nvidia_campaign.py`
  and the Task 1 golden test. Expected: PASS.
- [ ] **Step 8:** Commit: `feat(paper1): write-once output-text sidecar and offline text verifier`.

---

### Task 8: Whole-branch verification

**Files:** none, unless a failure needs a fix in the owning task's files.

- [ ] **Step 1:** Run the full `tests/` suite. Report passed / failed / xfailed / errors, separating
  the known environmental failures (missing `.venv-mlx` and `data/interim`) and the known
  `test_vllm_admission` timing flake from new failures. The release-digest tests
  (`test_t12_protected_historical_checkpoints_and_readonly_release_digests` and release-descriptor
  tests) **are expected to fail** until Task 9. List them by name.
- [ ] **Step 2:** `ruff check` on all changed files; `git diff --check`.
- [ ] **Step 3:** Record sidecar bytes per run from the dry-run (spec §7 storage risk) in the Task 8
  report, including `output-text.jsonl.gz` and its compression ratio. The dry-run text is
  synthetic, so these numbers do not test the spec §8.6 estimate; the pilot does.
- [ ] **Step 3a (Addendum A, OT7):** `git diff 7fabfdf..HEAD -- src/paper1/backends/` is empty, so the
  request payload is unchanged since Task 5.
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
