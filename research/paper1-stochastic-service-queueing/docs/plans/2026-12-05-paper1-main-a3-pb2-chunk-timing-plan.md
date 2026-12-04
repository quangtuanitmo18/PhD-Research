# PB2 Per-Chunk Token Timing Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** This plan is droppable (lowest priority, item 11 of §6D.11) and runs only after Plans A1 and A2 are done; if it delays the image it is dropped and the record says so. When it runs: add an opt-in, flag-controlled per-chunk receive-time sidecar (`chunk-times`) to the NVIDIA client path, with the §6D.8 a–f evidence and an automatic kill switch.
**Architecture:** `OpenAIStreamingBackend` appends `perf_counter_ns()` and a cumulative content-chunk count to two `array('q')` buffers on the request's own thread, only when the flag is ON, and returns them on `BackendResult`. The runtime keeps them per observation (as `output_texts`), builds one deterministic zlib sidecar at run end beside the output-text sidecar, and `nvidia_raw_evidence` encodes, decodes and verifies it as an optional sidecar. A small gate tool decides ON/OFF from L1 results.
**Tech Stack:** Python 3.12, pytest, `array`, `zlib`, existing T3 fake vLLM server and `tests/t3_fake_vllm/client_ceiling.py`.
**Spec:** `docs/decisions/2026-12-04-paper1-main-sample-size-draft.md` §6B.2 (placement, storage, A/B), §6D.8 a–f (adoption rule, governs), §6D.11 item 11, §9 pin row for Paper B PB2; evidence `docs/evidence/sample-size-planning-2026-12-04/scripts/pb2_chunk_timing_bench.py`, `pb2_storage_estimate.py`, `outputs/pb2-*`.

## Global Constraints

- Code is authorized by the signed records above for exactly the items of §6D.11 named in this task (item 11, PB2); nothing else. Category B items implement only what the signed records say.
- Execution branch: `feature/paper1-main-campaign-code`, cut from commit `63302b6` in a new worktree `.worktrees/paper1-main-campaign-code` (the executor creates it). Never push to main, never merge.
- No GPU runs, pod rentals, image builds or any billable action (item 12, image + T9, is excluded and needs separate approval). The pod L1 run of §6D.8 f belongs to item 12; this plan only prepares its command and decision tool.
- Never modify frozen releases (`outputs/releases/...`), historical bundles, raw data or existing evidence bundles. Existing `configs/nvidia-campaign-v4-*.toml` change only as §9 of the sample-size record pins (this plan changes none).
- Never change expected test values to make a test pass; a test whose expected value changes because a SIGNED record changed it cites that record. Known baseline failures use `@pytest.mark.xfail(strict=True, reason=...)`.
- TRAIN / SELECTION / FINAL isolation; tests use synthetic data only. Never print prompt or model-output text.
- Test command (Paper 1 dir): `PYTHONDONTWRITEBYTECODE=1 /Users/quangtuan/Workspace/University/PhD/research/paper1-stochastic-service-queueing/.venv/bin/pytest -q --tb=short -p no:cacheprovider --basetemp=/private/tmp/p1-pytest-$(date +%s) <tests>`; add `PYTHONPATH=src:.` if imports fail. Lint: `.venv/bin/ruff check <files>` (main venv path); `git diff --check`.
- Per commit: affected test files plus guards; full suite only at the gate before the image.
- Commit messages in English, ending with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.
- After code changes run `graphify update .` from the worktree root.
- Spec-specific: flag OFF means observations, `raw_evidence` and bundle files identical to today's (§6D.8 d). A recording or sidecar failure never fails or delays a request (§6D.8 c). The sidecar is optional; absent in old bundles is not an error (§6B.2). The sidecar is written at run end, never on the request path (R-D4.1).
- Design choices not fixed by the spec (flagged in Open questions): flag = environment variable `PAPER1_CHUNK_TIMING=1`; only COMPLETED requests carry chunk times; "cumulative token count" = cumulative count of content-bearing chunks (as the bench did; one SSE chunk per token is inferred).

## Review Focus

- Request path with recording ON and a failing buffer append: the result must still be a normal COMPLETED `BackendResult` (Task 2 injection test).
- OFF identity: `BackendResult`, observations and `raw_evidence` keys byte-identical to a run without the code (Tasks 2 and 4).
- First-token stamp reuse: with ON, `client_first_token_ns` must equal `recv_ns[0]` and must not move versus OFF semantics (Tasks 2, 3 verify check).
- Sidecar written deterministically regardless of worker append order, and verify tolerates absence, rejects tampering (Task 3).
- Encode failure at run end keeps the run outcome and writes meta `MISSING` (Task 4).

### Task 1: Flag helper, buffers type, BackendResult field

**Files:**
- Modify: `src/paper1/backends/base.py:53-69` (add `ChunkTimes`, one optional field on `BackendResult`; add helper above `BackendResult`)
- Test: `tests/backends/test_chunk_times_base.py` (create)

**Interfaces:**
- Produces: `CHUNK_TIMING_ENV = "PAPER1_CHUNK_TIMING"`; `chunk_timing_enabled() -> bool` (True only if the env value is exactly `"1"`); `@dataclass(slots=True) class ChunkTimes: recv_ns: array; cum_count: array` (both `array('q')`); `BackendResult.chunk_times: ChunkTimes | None = None` (last field, default None).

- [ ] Write failing test: `test_flag_default_off` (env unset and `"0"`/`"true"` → False; `"1"` → True via `monkeypatch.setenv`); `test_backend_result_default_has_no_chunk_times` (`BackendResult(request_id="r", content="", input_tokens=None, output_tokens_actual=None).chunk_times is None`).
- [ ] Run, expect FAIL (ImportError).
- [ ] Implement `chunk_timing_enabled` and `ChunkTimes` in `src/paper1/backends/base.py`; add the field at the end of `BackendResult`.
- [ ] Run `tests/backends/test_chunk_times_base.py tests/backends/test_openai_stream.py`, expect PASS.
- [ ] Commit: `git add src/paper1/backends/base.py tests/backends/test_chunk_times_base.py`; message `feat(paper1): PB2 chunk-timing flag and BackendResult field (item 11)`.

### Task 2: Recording in the streaming backend

**Files:**
- Modify: `src/paper1/backends/openai_stream.py:136` (ctor param `record_chunk_times: bool = False`, stored as `self.record_chunk_times`), `:201` (`from_generation_contract`/`from_vllm_contract` pass-through, whichever builds the backend: the classmethod at `:196-227`), `:232` (buffers), `:262-269` (loop), `:360-373` (success `BackendResult`)
- Test: `tests/backends/test_openai_stream.py` (append; reuse its fake-stream helpers)

**Interfaces:**
- Consumes: `ChunkTimes` (Task 1).
- Produces: with `record_chunk_times=True`, COMPLETED results carry `chunk_times` with one entry per content-bearing chunk; failure results (`_failure_result`, `:570`) carry none.

- [ ] Write failing tests:
  - `test_recording_on_one_entry_per_content_chunk`: 5 chunks (one empty-content, one usage-only final) → `len(recv_ns) == len(cum_count) == 4`, `cum_count == [1,2,3,4]`, `recv_ns` nondecreasing, `recv_ns[0] == res.client_first_token_ns`, `recv_ns[-1] <= res.client_received_ns`.
  - `test_recording_off_result_identical`: same stream, flag False vs a backend constructed without the arg → `chunk_times is None` and `dataclasses.replace(a, client_send_ns=0, client_first_token_ns=None, client_received_ns=None) == dataclasses.replace(b, ...)`.
  - `test_recording_failure_never_fails_request` (§6D.8 c): `monkeypatch.setattr("paper1.backends.openai_stream.array", boom)` where `boom` raises `MemoryError` on construction or append; result has `request_status is RequestStatus.COMPLETED`, same `content`, `chunk_times is None`.
  - `test_recording_adds_no_await_or_io`: the loop body with ON makes no extra `await` (assert via a counting async iterator that `__anext__` call count equals chunk count and generation completes with `asyncio.run` under a patched `time.perf_counter_ns` counter showing exactly one stamp per content chunk).
- [ ] Run, expect FAIL.
- [ ] Implement in `generate`: `ct = ChunkTimes(array("q"), array("q")) if self.record_chunk_times else None` inside `try/except Exception: ct = None`; in the content branch take one `now = time.perf_counter_ns()`, use it for first-token stamp (replacing the existing call) and for the append, the append wrapped in `try/except Exception: ct = None` (recording off for the rest of this request, no log, no raise); pass `chunk_times=ct` to the success `BackendResult`.
- [ ] Run `tests/backends/test_openai_stream.py tests/backends/test_chunk_times_base.py tests/test_t3_fake_vllm_server.py`, expect PASS; `ruff check` both files.
- [ ] Commit: `git add src/paper1/backends/openai_stream.py tests/backends/test_openai_stream.py`; message `feat(paper1): PB2 per-chunk receive times in the streaming client, flag OFF identical (item 11)`.

### Task 3: Sidecar encoder, decoder, verify

**Files:**
- Modify: `src/paper1/nvidia_raw_evidence.py` after `:150` (constants `CHUNK_TIMES_SCHEMA = "paper1-nvidia-chunk-times-v1"`, `CHUNK_TIMES_SIDECAR = "chunk-times.zlib"`, `_CHUNK_TIMES_COMPRESSION = "zlib-6"`; `encode_chunk_times_sidecar`, `decode_chunk_times_sidecar`), `:219` (`SIDECAR_NAMES` add the new name), `:437` (required only when meta status present, as output text), `:723-800` (new `_chunk_times_errors`, called next to `_output_text_errors` at `:894`)
- Test: `tests/test_nvidia_raw_evidence.py` (append; reuse `dry_lf`, `_copy_bundle`)

**Interfaces:**
- Produces: `encode_chunk_times_sidecar(records: Sequence[Mapping]) -> tuple[bytes, dict]` where a record is `{"request_index": int, "request_id": str, "recv_ns": array('q'), "cum_count": array('q')}`; sorted by `(request_index, request_id)` like `encode_output_text_sidecar` (`:88`). Uncompressed layout per record: one ASCII JSON header line `{"request_id","request_index","n"}` plus `\n`, then `n` int64-LE deltas (first value absolute), then `n` int64-LE cumulative counts; whole stream `zlib.compress(level=6)`. Meta: `schema_version, path "evidence/chunk-times.zlib", compression, record_count, chunk_count, uncompressed_sha256, uncompressed_bytes, status "CAPTURED"`.
- `decode_chunk_times_sidecar(blob: bytes) -> list[dict]` (absolute `recv_ns` and `cum_count` as `array('q')`; every failure `ValueError`).
- Verify codes: `CHUNK_TIMES_METADATA_INVALID:<field>`, `CHUNK_TIMES_UNDECODABLE`, `CHUNK_TIMES_CONTENT_DIGEST_MISMATCH`, `CHUNK_TIMES_RECORD_SET_MISMATCH` (a record with no matching observation), `CHUNK_TIMES_NOT_MONOTONE:<label>`, `CHUNK_TIMES_FIRST_TOKEN_MISMATCH:<label>` (`recv_ns[0] != first_token_ns`), `CHUNK_TIMES_AFTER_COMPLETION:<label>` (`recv_ns[-1] > completion_ns`). Meta absent or `status == "MISSING"`: no error.

- [ ] Write failing tests: `test_chunk_times_round_trip` (3 records, unsorted input → decoded sorted, arrays equal); `test_chunk_times_encode_deterministic_across_input_order`; `test_chunk_times_meta_counts` (`chunk_count` equals total n); `test_verify_without_chunk_times_unchanged` (`dry_lf` bundle verifies ok, no `CHUNK_TIMES_` code); `test_verify_with_chunk_times_ok` (add a sidecar built from a bundle's observations via `_copy_bundle`, record in `raw_evidence.sidecars` and `raw_evidence.chunk_times`); one test per error code above by editing the copy (tampered byte → `SIDECAR_DIGEST_MISMATCH:chunk-times.zlib`; non-monotone array; wrong first value; extra record).
- [ ] Run, expect FAIL.
- [ ] Implement the functions above; `_chunk_times_errors(outcome, raw, blobs)` mirrors `_output_text_errors` (`:723`) join by `_output_text_join_key` (`:666`).
- [ ] Run `tests/test_nvidia_raw_evidence.py`, expect PASS (existing output-text tests unchanged).
- [ ] Commit: `git add src/paper1/nvidia_raw_evidence.py tests/test_nvidia_raw_evidence.py`; message `feat(paper1): PB2 chunk-times sidecar codec and optional verify (item 11)`.

### Task 4: Runtime carry, run-end attach, bundle write

**Files:**
- Modify: `src/paper1/nvidia_runtime.py:8131` (add `"_chunk_times": b_res.chunk_times` beside `"_output_text"` in `common_fields`), `:8472` (`chunk_timings: dict[int, object] = {}`), `:8897` (pop `_chunk_times` next to `_output_text`), `:9227` (store `chunk_timings[id(obs_entry)]` beside `output_texts[id(obs_entry)]`), new `_attach_chunk_times_evidence` after `:5333`, called at `:9360` and `:9588` after `_attach_output_text_evidence`; `src/paper1/nvidia_campaign.py:504-520` (write `chunk-times.zlib` when its blob is present, after the output-text name)
- Test: `tests/test_nvidia_raw_evidence.py` (append, same style as `test_output_text_sidecar_one_record_per_observation` `:2271` and `test_output_text_encode_failure_keeps_run` `:2458`)

**Interfaces:**
- Consumes: Tasks 1-3; `chunk_timing_enabled()`.
- Produces: `_attach_chunk_times_evidence(result: dict, observations: Sequence[Mapping], chunk_timings: Mapping[int, object], enabled: bool) -> dict`: when `enabled` is False returns `result` untouched (no key added); else builds records for observations that have a `ChunkTimes`, sets `raw_evidence["chunk_times"]` (meta, `status` `CAPTURED`, or `PARTIAL_CAPTURE` with `absent_count` when some completed observations have none) and `_raw_evidence_blobs["chunk-times.zlib"]`; on `ValueError/TypeError/MemoryError` sets meta `{"status": "MISSING", "missing_reason": "ENCODE_FAILED", "error": ...}` and keeps the outcome. `execute_run` passes `enabled=chunk_timing_enabled()`.

- [ ] Write failing tests: `test_off_run_bundle_has_no_chunk_times` (flag unset: `raw_evidence` has no `chunk_times` key, blobs have no new name; compare key sets with an unmodified dry run); `test_on_run_writes_sidecar_and_verifies` (flag ON, fake dispatcher returning `ChunkTimes`; sidecar one record per completed observation; `verify` ok); `test_failed_request_has_no_record`; `test_chunk_times_encode_failure_keeps_run` (monkeypatch `encode_chunk_times_sidecar` to raise `ValueError`; run status unchanged, meta `MISSING`/`ENCODE_FAILED`); `test_attach_runs_after_last_completion` (the attach is called once per `execute_run`, from the return sites only: assert via monkeypatch call count, none during dispatch).
- [ ] Run, expect FAIL.
- [ ] Implement as listed; no lock is added to the worker path (a plain dict write per observation, as `output_texts`).
- [ ] Run `tests/test_nvidia_raw_evidence.py tests/test_nvidia_run_limits_evidence.py tests/test_nvidia_v4_send_pacing.py tests/test_warmup_clock_contract.py` plus the release/audit pin tests named by the executor's grep for `nvidia_runtime.py` hashes (a source-digest pin changing is expected to fail until the image cut; report, do not edit expected values), expect PASS.
- [ ] Commit: `git add src/paper1/nvidia_runtime.py src/paper1/nvidia_campaign.py tests/test_nvidia_raw_evidence.py`; message `feat(paper1): PB2 carry chunk times per observation, write sidecar at run end (item 11)`.

### Task 5: Backend construction wiring and L1 tool flag

**Files:**
- Modify: `src/paper1/nvidia_commands.py:7613` (collect backend: `record_chunk_times=chunk_timing_enabled()`; the other `use_http_sse=True` sites at `:2484, :2744, :2804, :3019, :4374` are not campaign-collect paths and stay unchanged); `tests/t3_fake_vllm/client_ceiling.py:106-110` (`_backend` passes `record_chunk_times=chunk_timing_enabled()`)
- Test: `tests/test_nvidia_raw_evidence.py` or the existing commands test that builds the collect backend (executor greps `from_generation_contract` in tests)

**Interfaces:** Consumes `chunk_timing_enabled`, `OpenAIStreamingBackend(record_chunk_times=...)`.

- [ ] Write failing test: `test_collect_backend_flag_follows_env` (env `1` → `backend.record_chunk_times is True`; unset → False) building the backend through the collect path with a fake runtime config; `test_client_ceiling_backend_flag_follows_env`.
- [ ] Run, expect FAIL.
- [ ] Implement the two one-line wirings.
- [ ] Run the test files touched, expect PASS; `ruff check` changed files.
- [ ] Commit: `git add src/paper1/nvidia_commands.py tests/t3_fake_vllm/client_ceiling.py <test file>`; message `feat(paper1): PB2 flag reaches the collect backend and the L1 client tool (item 11)`.

### Task 6: Evidence tools for §6D.8 b, e, f and the kill-switch decision

**Files:**
- Create: `docs/evidence/pb2-chunk-timing-2026-12/scripts/size_memory_check.py` (e), `.../scripts/l1_ab_gate.py` (b, f), `tests/test_pb2_chunk_timing_gate.py`
- Reuse (read-only): `docs/evidence/sample-size-planning-2026-12-04/scripts/pb2_chunk_timing_bench.py`, `pb2_storage_estimate.py`

**Interfaces:**
- Produces: `l1_ab_verdict(off: Sequence[float], on: Sequence[float]) -> dict` over dispatch-lag p99 values (ms) at 3 × the planned rate: `within_spread = max(on) <= max(off) + (max(off) - min(off))`, plus `on_spikes = [v for v in on if v > max(off)]`; `l1_passes(result: Mapping, closed_min=10.0, open_min=10.0, lag_p99_max_ms=5.0) -> bool` (defaults are the L1 values of `docs/plans/2026-12-03-paper1-pilot2-rental-day-sheet-plan.md:70`; the executor replaces them with the main-campaign L1 thresholds if the signed L1 rule differs); `decide_flag(run_l1: Callable[[bool], Mapping]) -> dict` implementing §6D.8 f: run with ON; if `l1_passes` keep `{"flag": "ON"}`; else run with OFF and return `{"flag": "OFF", "reason": ..., "l1_on": ..., "l1_off": ...}` with no human step.
- `size_memory_check.py <workdir> [requests=10333] [chunks_per_request=642]`: drives `execute_run` with a fake dispatcher returning jittered `ChunkTimes`, prints peak RSS (`resource.getrusage`), in-memory buffer bytes, sidecar bytes and bytes per chunk as JSON.

- [ ] Write failing tests: `test_verdict_within_spread`, `test_verdict_flags_99ms_spike` (ON contains 99.1 with OFF in 10.9-15.1 → `within_spread False`, `on_spikes == [99.1]`), `test_decide_flag_keeps_on_when_pass`, `test_decide_flag_goes_off_and_reruns_when_fail` (fake `run_l1` records calls: `[True, False]`), `test_size_memory_check_small` (50 requests × 64 chunks: sidecar bytes under 16 × chunks, in-memory bytes exactly 16 × chunks).
- [ ] Run, expect FAIL.
- [ ] Implement both scripts; `size_memory_check.py` reuses the Task 3 encoder, so its sidecar size is the shipped format's.
- [ ] Run `tests/test_pb2_chunk_timing_gate.py`, expect PASS. Then run once on the Mac (no pod): `size_memory_check.py` at 10 333 × 642 and the Mac A/B for (b) via `pb2_chunk_timing_bench.py`-style loop (≥ 12 reps per arm at the 64 req/s step, alternating order), commit outputs under `docs/evidence/pb2-chunk-timing-2026-12/outputs/` with sha256 list; compare with the §6B.2 estimate (sidecar about 40 MB, memory about 106 MB for the largest run) and state the bounds used in the output (plan-chosen: 1.5 × those).
- [ ] Write `docs/evidence/pb2-chunk-timing-2026-12/README.md` (new directory, new file) with: the exact pod command for §6D.8 f (`PAPER1_CHUNK_TIMING=1 ... client_ceiling.py` then `l1_ab_gate.py`), the result of (b) and (e) on the Mac, and the line "PB2 delayed the image: dropped" or "ready for the image cut".
- [ ] Commit: `git add docs/evidence/pb2-chunk-timing-2026-12 tests/test_pb2_chunk_timing_gate.py`; message `test(paper1): PB2 A/B verdict, size/memory check and kill-switch decision tool (item 11)`.
- [ ] Run `graphify update .` from the worktree root; report if it does not finish.

## Self-review

| Spec requirement | Task |
|---|---|
| §6B.2 record in the loop, two `array('q')`, request's own thread | 2 |
| §6B.2 optional field on `BackendResult` | 1 |
| §6B.2 keep per observation like `output_texts` | 4 |
| §6B.2 sidecar at run end beside output-text sidecar, delta + compressed | 3, 4 |
| §6B.2 encoder/decoder/verify, absent not an error | 3 |
| §6D.8 a: L1 thresholds with recording ON | 6 (`l1_passes`; pod run is item 12) |
| §6D.8 b: lag at 3x planned within OFF spread, repeat 64 req/s arm | 6 |
| §6D.8 c: failure never fails or delays a request, by injection | 2, 4 |
| §6D.8 d: flag OFF identical | 2, 4 |
| §6D.8 e: peak memory and sidecar size on 10 333 requests | 6 |
| §6D.8 f: kill switch, no human decision | 6 (`decide_flag`) |
| Droppable, after A1/A2 | Goal, 6 README line |

Gaps: (a) and (f) final results need the A100 pod (item 12, excluded); this plan delivers the tool and command only. The §9 pin row for PB2 lists `nvidia_runtime.py` changes, which move source digests: release/audit pin tests will need the image-cut update, outside this plan. Line numbers in the spec (`openai_stream.py:266-269`, `nvidia_runtime.py:8059-8070`) are shifted at `63302b6`; this plan uses the re-verified ones (`:262-269`, `:8085-8140`).

## Open questions for the researcher

1. Flag mechanism: spec says "flag" without a form. Recommended: environment variable `PAPER1_CHUNK_TIMING=1` (switchable on the pod without a code change, which the kill switch needs).
2. Failed or timed-out requests: recommended no chunk times (COMPLETED only), keeping `_failure_result` untouched; partial timings would need five call-site changes.
3. "Within the run-to-run spread" in §6D.8 b is not numeric. Recommended: ON max lag p99 at most OFF max plus (OFF max minus OFF min), with at least 12 repetitions per arm at 64 req/s.
4. The main-campaign L1 thresholds are not quoted in the sample-size record; Task 6 defaults to the L1 sheet values (closed loop and open loop at least 10 req/s, lag p99 under 5 ms). Recommended: confirm or give the signed values before Task 6.
