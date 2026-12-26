# Main campaign A2: evidence integrity, safety copies on the pod, rental scripts — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Implement items 5, 6, 7, 8, 9, 10 and 18 of §6D.11 of the signed sample-size record: sealed admission session traces with visible checks (G3 F1/F3/F4), vLLM log cap and marker check (G4), `t_mono_ns` in KV rows (G5), the M8 slice-manifest fix, the per-run spool M1 with `verify-spool`, and the main-rental Mac/pod scripts.

**Architecture:** The harness seals each Condition C session trace from the file once its server process group is dead (`<trace>.seal.json`); campaign-level checks in `nvidia_raw_evidence.py` (session status, segment-equals-slice) are called by `qualify` (post-stop), `export` (refusal) and the measurement report (visible rows). `collect` writes one spool unit per terminal run from its own thread between runs into a directory outside the campaign root (`nvidia_spool.py`); the Mac pulls, SHA-checks and stores the units, and `verify-spool` checks them offline. The rental scripts are new copies in their own folder; the pilot-2 scripts are not touched.

**Tech Stack:** Python 3.12 (`tarfile`, `hashlib`, `json`, `os`), pytest, bash (`rsync`, `ssh`, `nice`), existing `paper1ctl` CLI.

**Spec:** `docs/decisions/2026-12-04-paper1-main-sample-size-draft.md` (SIGNED rev 4): §6D.5, §6D.6 (G4, G5), §6D.7, §6D.2 b, §6D.9 (measure 4, alert/floor levels), §8 (M8), §6D.11 items 5–10 and 18, and the GOVERNING closing rulings §6D.12 items 1, 2, 3, 5; the appended note of 2026-12-05 (no auto-pay). Evidence: `docs/evidence/sample-size-planning-2026-12-04/g3-receipt/README.md` (§4 F1–F4), `outputs/safety-copy-design.md` (§3 M1), `outputs/final-stat-leak-check.md` (§4 S1, S3). Spec anchor for F3: `docs/plans/2026-11-09-nvidia-raw-evidence-persistence-spec.md:519-528`. R-D4.1: `docs/decisions/2026-11-28-paper1-v4-persist-off-send-path-note.md:92-97`.

## Global Constraints

- Code is authorized by the signed records above for exactly items 5, 6, 7, 8, 9, 10 and 18 of §6D.11; nothing else. Category B items implement only what the signed records say.
- Execution branch: `feature/paper1-main-campaign-code`, cut from commit `63302b6` in a new worktree `.worktrees/paper1-main-campaign-code` (the executor creates it). Never push to main, never merge.
- No GPU runs, pod rentals, image builds or any billable action (item 12, image + T9, is excluded and needs separate approval).
- Never modify frozen releases (`outputs/releases/...`), historical bundles, raw data or existing evidence bundles. No config file changes in this plan.
- Never change expected test values to make a test pass; a test whose expected value changes because a SIGNED record changed it cites that record in the test. Known baseline failures use `@pytest.mark.xfail(strict=True, reason=...)`.
- TRAIN / SELECTION / FINAL isolation; tests use synthetic data only. Never read `sealed-final/` content or pilot prompt/output text; pilot data under `~/paper1-results/` are never written.
- Test command (from the Paper 1 dir of the worktree), written `$PYTEST` below: `PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src:. /Users/quangtuan/Workspace/University/PhD/research/paper1-stochastic-service-queueing/.venv/bin/pytest -q --tb=short -p no:cacheprovider --basetemp=/private/tmp/p1-pytest-$(date +%s) <tests>`. Lint: `/Users/quangtuan/Workspace/University/PhD/research/paper1-stochastic-service-queueing/.venv/bin/ruff check <files>`; `git diff --check`.
- Test cadence: per commit run the task's test files plus the guards `$GUARDS` = `tests/test_nvidia_config_key_guard.py tests/test_release_hash_sync_tool.py tests/test_cli_refusals_are_explained.py tests/test_nvidia_remediation_audit.py tests/test_m4_2_adversarial_challenger.py`. Full suite only at the gate before the image (item 12, not here). Name the tests run in every report.
- Release descriptor: when `tests/test_release_hash_sync_tool.py` fails because a released file changed or was added, run `scripts/sync_release_hashes.py` as its docstring says and commit its outputs separately (`chore(paper1): sync release hashes after <task>`). If the tool refuses (for example on a file-count pin), stop and report; never edit a hash or pin by hand.
- Commit messages in English, ending with the trailer line `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.
- After code changes run `graphify update .` from the worktree root (Task 17).
- R-D4.1: on the request path no file-system I/O, no subprocess, no sleep, no lock held across such a call. The spool write is synchronous on the collect thread, between runs, never in a thread or subprocess.
- Stop rule 13 (pilot-2 run table `:313`) keeps its wording: no `rsync`, `tail -f` or `paper1ctl status` on the campaign directory during collect. Spool pulls name only the spool path.
- Safety copies (6D.7, 6D.12 item 1): at no time more than 12 h of collected data only on the pod; pulls about every 2 h with `rsync --bwlimit` and `nice`, each pull's start and end logged; a spool write failure is fail-open with an alarm and never changes a run status; no unit pulled for 12 h of collection → floor action of §6C; FINAL units stored with SHA-256, never extracted, their inventories never printed or tabulated; `collect --spool-dir` refused inside the campaign root.
- G3 (6D.5, 6D.12 item 3): F1, F3, F4 only; **F2 is not done**. An unsealed session at the first server stop at qualify stops the campaign before DEV.
- G4: cap ≥ 200 MiB (this plan: 256 MiB) plus a report check for the truncation marker. G5: `t_mono_ns = time.monotonic_ns()` in every KV row, sampler stays at 1 Hz.
- Balance (6D.9, 6D.12 item 2, appended note): ≥ 79 USD at pod creation; alert at the first read below 60 USD; floor action at the first read ≤ 33 USD; if the gap since the last read exceeds 3 h, the floor level is 26 + 2.19 × (hours since the last read) USD; auto-pay is not enabled.
- FINAL statistics (6D.2 b, 6D.12 item 5): error tail filtered to error lines; for a failed FINAL run only `reason`, `status`, `post_failure_checks` are shown; during FINAL the operator session opens no vLLM log, no drain-evidence file and no bundle content; the 3-hourly progress line comes from the spool listing only (unit count, elapsed time, balance). Mac free-space check about 5 × the export size.

## Review Focus

1. **Kill mid-line.** A force-killed engine can leave a trace whose last line has no `\n`: the seal must be `SEAL_FAILED` with `TRUNCATED_LAST_LINE`, and qualify/export must refuse (test in Task 3 and Task 6).
2. **Non-drained stops.** After `stop_without_drain` (L4) or `stop-owned`, requests in flight have no terminal event: the seal records the count and stays `SEALED`; only a drained stop fails on a missing terminal event (Task 3, Task 5). Export must not trap a PARTIAL campaign.
3. **L4 scan vs. the spool.** The Mac's server-side `nice -n 19 rsync --server --sender … /workspace/spool/<id>/` must not match `_process_references_campaign`; a spool path that merely *contains* the campaign root string (`/workspace/campaigns/<id>-spool`) must be refused by collect (Task 10, Task 11).
4. **L5 rerun and long sessions.** A rerun of the same run id must produce a new unit (state key changed), and `verify-spool` must chain on the latest unit per run; session files growing during the spool write must be cut at the last `\n` with contiguous offsets across units (Task 10, Task 12).
5. **FINAL leaks in the new outputs.** `spool-status`, `verify-spool`, the Mac ingest, the progress line and `mr-error.sh` in a FINAL campaign must print no per-unit size and no vLLM log line (Tasks 12, 15, 16).

---

### Task 1: G5 — `t_mono_ns` in every KV-sampler row

**Files:**
- Modify: `src/paper1/nvidia_commands.py:8344-8346` (docstring), `:8378` (row)
- Test: `tests/test_nvidia_kv_sampler.py` (new test after `:46`)

**Interfaces:** Produces: KV row keys `{"schema", "t_unix_ns", "t_mono_ns", ...}`; `KV_SAMPLER_SCHEMA` stays `"paper1-kv-sample-v1"` (additive key; the record does not change the schema name).

- [ ] **Step 1: Write the failing test** `test_every_kv_row_has_a_monotonic_stamp_6d6_g5` in `tests/test_nvidia_kv_sampler.py`: run `run_kv_sampler` with a `fetch` that succeeds twice then raises, `max_seconds=None`, `should_stop` true after 3 rows, `sleep=lambda _s: None`; assert every row has `type(row["t_mono_ns"]) is int`, the values are non-decreasing, and the error row has it too. Docstring cites "sample-size record §6D.6, G5".
- [ ] **Step 2: Run** `$PYTEST tests/test_nvidia_kv_sampler.py` — expected FAIL (`KeyError: 't_mono_ns'`).
- [ ] **Step 3: Implement** in `run_kv_sampler` at `:8378`: `row = {"schema": KV_SAMPLER_SCHEMA, "t_unix_ns": time.time_ns(), "t_mono_ns": time.monotonic_ns()}`; add `t_mono_ns` to the docstring at `:8344-8346`.
- [ ] **Step 4: Run** `$PYTEST tests/test_nvidia_kv_sampler.py tests/test_nvidia_preflight_pass2d.py $GUARDS` — expected PASS.
- [ ] **Step 5: Commit** `git add src/paper1/nvidia_commands.py tests/test_nvidia_kv_sampler.py` — `feat(paper1): G5 monotonic stamp in every KV-sampler row (sample-size record 6D.6)`.

### Task 2: G4 — vLLM log cap 256 MiB and a named truncation marker

**Files:**
- Modify: `src/paper1/nvidia_runtime.py:2397-2421`
- Test: `tests/test_nvidia_preflight_pass2d.py` (new test after `:594`)

**Interfaces:** Produces `VLLM_LOG_CAP_BYTES = 256 * 1024 * 1024`; `VLLM_LOG_TRUNCATION_MARKER = b"[paper1: vLLM log truncated at "` (the prefix `_pump_capped_log` writes; Task 9 consumes it).

Choice (6D.6 allows roll-over or cap ≥ 200 MiB): **raise the cap**. One file per server start keeps the file↔session mapping that the spool segmenter (Task 10), `startup-events.jsonl` and the error tail rely on. At the PB1 rate of about 0.9 MB/h at ρ 0.92 (`outputs/pb1-retention-audit.md:72`), 256 MiB lasts about 280 h, longer than the 174.6 h whole-rental cap, so no session of this rental can reach it; worst-case pod disk use stays below 1 % of 200 GB per session.

- [ ] **Step 1: Write the failing test** `test_vllm_log_cap_is_at_least_200_mib_6d6_g4`: `assert rt_module.VLLM_LOG_CAP_BYTES == 256 * 1024 * 1024 and rt_module.VLLM_LOG_CAP_BYTES >= 200 * 1024 * 1024`; and in `test_vllm_log_is_capped` style (monkeypatched cap 64) assert `rt_module.VLLM_LOG_TRUNCATION_MARKER in data`. Cites "sample-size record §6D.6, G4".
- [ ] **Step 2: Run** `$PYTEST tests/test_nvidia_preflight_pass2d.py -k "vllm_log"` — expected FAIL.
- [ ] **Step 3: Implement**: set the constant at `:2399`, add the marker constant, and build the marker line at `:2418` from it (`VLLM_LOG_TRUNCATION_MARKER + f"{cap_bytes} bytes]".encode()`, framed by `\n` as today). Update the comment at `:2397`.
- [ ] **Step 4: Run** `$PYTEST tests/test_nvidia_preflight_pass2d.py $GUARDS` — expected PASS.
- [ ] **Step 5: Commit** `git add src/paper1/nvidia_runtime.py tests/test_nvidia_preflight_pass2d.py` — `feat(paper1): G4 vLLM log cap 256 MiB with a named truncation marker (6D.6)`.

### Task 3: F1 — seal a session trace from the file

**Files:**
- Modify: `src/paper1/vllm_admission.py` (after `collector_confirm_marker_path`, `:430-432`)
- Test: Create `tests/test_admission_seal.py`

**Interfaces (Produces):**
- `ADMISSION_SEAL_SCHEMA = "paper1-admission-seal-v1"`
- `SEAL_STOP_MODES = ("drain", "drain_failed", "no_drain", "startup_failure", "stop_owned")`
- `admission_seal_path(log_path: Path) -> Path` → `<name>.seal.json` (sibling, like `:420-432`)
- `seal_trace_from_file(log_path: Path, *, stop_mode: str, utc: str | None = None) -> dict[str, object]`: reads the trace (no symlink, regular file), writes the seal with `O_CREAT|O_EXCL` + fsync, returns the payload; `FileExistsError` if a seal exists; `ValueError` for an unknown `stop_mode`.
- `load_admission_seal(log_path: Path) -> dict[str, object] | None`

Payload keys: `schema_version, sealed_by="harness-post-stop", status ("SEALED"|"SEAL_FAILED"), defects (list of codes), stop_mode, trace_name, trace_sha256, size_bytes, line_count, last_event_seq, requests, requests_without_terminal, requests_with_extra_terminal, collector_receipt_flush_status (receipt `flush_status` or "MISSING"), captured_count=None, dropped_count="unattested", utc`. Request key: `engine_request_id`, else `external_request_id`. Terminal kinds: `_TERMINAL_EVENT_KINDS` (`:71`).

Defects (any → `SEAL_FAILED`): `TRACE_MISSING`, `TRUNCATED_LAST_LINE` (non-empty file not ending in `\n`), `INVALID_JSON_LINE`, `EVENT_SEQ_NOT_CONTIGUOUS` (not `0..n-1` in file order), `EXTRA_TERMINAL_EVENT`, and `MISSING_TERMINAL_EVENT` **only when `stop_mode == "drain"`** (Open question 2). Counts are recorded in every mode. The collector's receipt files are never touched.

- [ ] **Step 1: Write failing tests** in `tests/test_admission_seal.py` (synthetic traces written with `_serialize_event_bytes` from `AdmissionEvent`s; 3 requests × QUEUED/FIRST_SCHEDULED/COMPLETED):
  - `test_a_complete_drained_trace_is_sealed`: `status == "SEALED"`, `line_count == 9`, `last_event_seq == 8`, `requests == 3`, `trace_sha256 == hashlib.sha256(bytes).hexdigest()`, `dropped_count == "unattested"`, `collector_receipt_flush_status == "MISSING"`; seal file exists at `admission_seal_path(trace)`.
  - `test_a_kill_mid_line_fails_the_seal`: drop the last `\n` → `"TRUNCATED_LAST_LINE" in defects` and `status == "SEAL_FAILED"`.
  - `test_a_gap_in_event_seq_fails_the_seal`: delete line 4 → `EVENT_SEQ_NOT_CONTIGUOUS`.
  - `test_open_requests_fail_only_a_drained_stop`: drop the last COMPLETED line; `stop_mode="drain"` → `SEAL_FAILED` with `MISSING_TERMINAL_EVENT`; a fresh copy with `stop_mode="no_drain"` → `SEALED`, `requests_without_terminal == 1`.
  - `test_two_terminal_events_fail_the_seal`: duplicate the COMPLETED of one request (re-numbered seq) → `EXTRA_TERMINAL_EVENT`.
  - `test_an_empty_trace_is_sealed_with_zero_lines`; `test_a_second_seal_is_refused` (`FileExistsError`); `test_unknown_stop_mode_is_refused`; `test_the_collector_receipt_is_left_untouched` (receipt bytes and mtime unchanged).
- [ ] **Step 2: Run** `$PYTEST tests/test_admission_seal.py` — expected FAIL (ImportError).
- [ ] **Step 3: Implement** the four names in `src/paper1/vllm_admission.py`; reuse `_read_regular` (`:103`) and `_assert_no_symlink_chain` (`:396`).
- [ ] **Step 4: Run** `$PYTEST tests/test_admission_seal.py tests/test_vllm_admission.py $GUARDS` — expected PASS.
- [ ] **Step 5: Commit** `git add src/paper1/vllm_admission.py tests/test_admission_seal.py` — `feat(paper1): G3 F1 seal an admission session trace from the file (6D.5)`.

### Task 4: F3 — session discovery and status in `nvidia_raw_evidence`

**Files:**
- Modify: `src/paper1/nvidia_raw_evidence.py` (new section at the end, after `:945`)
- Test: Create `tests/test_admission_integrity.py`

**Interfaces (Produces):**
- `admission_session_traces(campaign_root: Path, *, include_sealed_final: bool = True) -> list[Path]`: sorted regular, non-symlink `*.jsonl` files under `<root>/logs/admission/` (and, when `include_sealed_final`, anywhere under `<root>/sealed-final/`) whose `collector_receipt_path(p)` exists. Per-run sidecars (`evidence/admission-trace.jsonl`) have no receipt sibling and are never listed.
- `admission_session_status(trace: Path) -> str` in `{"COLLECTOR_FINAL", "SEALED", "SEAL_FAILED", "SEAL_STALE", "UNSEALED"}`: `COLLECTOR_FINAL` when `verify_collector_trace(trace).success`; else from the seal: `SEALED` when its status is SEALED and the file's SHA-256 and size equal the seal's; `SEAL_STALE` when they differ; `SEAL_FAILED`; `UNSEALED` when no seal exists.
- `seal_unsealed_admission_sessions(campaign_root: Path, *, stop_mode: str) -> list[str]`: seals every listed trace whose status is `UNSEALED`; returns the names sealed; an `OSError` on one trace is skipped (the export check then reports it).

- [ ] **Step 1: Write failing tests** in `tests/test_admission_integrity.py` (synthetic campaign tree under `tmp_path/<campaign_id>/`, receipts written as JSON with `flush_status: "IN_PROGRESS"`):
  - `test_only_session_traces_with_a_receipt_are_listed` (a trace with a receipt is listed; `raw/<run>/evidence/admission-trace.jsonl` is not; `include_sealed_final=False` drops `sealed-final/...`).
  - `test_status_follows_the_seal`: UNSEALED before sealing; SEALED after `seal_trace_from_file`; appending one line → `SEAL_STALE`.
  - `test_seal_unsealed_sessions_seals_only_the_unsealed_ones`: returns exactly the unsealed names; a second call returns `[]`.
- [ ] **Step 2: Run** `$PYTEST tests/test_admission_integrity.py` — expected FAIL.
- [ ] **Step 3: Implement** the three functions (import from `paper1.vllm_admission` inside the functions, as the module does today).
- [ ] **Step 4: Run** `$PYTEST tests/test_admission_integrity.py tests/test_admission_seal.py tests/test_nvidia_raw_evidence.py $GUARDS` — expected PASS.
- [ ] **Step 5: Commit** `git add src/paper1/nvidia_raw_evidence.py tests/test_admission_integrity.py` — `feat(paper1): G3 F3 admission session discovery and seal status (6D.5)`.

### Task 5: F1 wiring — seal after every server stop and in `stop-owned`

**Files:**
- Modify: `src/paper1/nvidia_runtime.py:3587-3614` (claimed names), `:3764-3861` (stop path), `:3863-3920` (callers), `:4045`, `:4055`, `:4091` (start-up failure callers), `:3093-3108` and `:3260-3293` (`stop_owned_campaign`)
- Test: Create `tests/test_lifecycle_admission_seal.py`

**Interfaces:**
- Consumes: `seal_trace_from_file` (Task 3), `seal_unsealed_admission_sessions` (Task 4).
- Produces: `_terminate_owned_process_and_release_port(self, server_label, *, term_timeout_s=5.0, kill_timeout_s=5.0, stop_mode: str = "no_drain")`; manager attributes `self.last_admission_seal: dict | None` and `self.admission_seal_errors: list[str]` (initialized in `__init__`, `:3649`); transition-log lines `admission_seal status=<S> trace=<name>` / `admission_seal_error trace=<name> error=<type>`.

Placement: the seal is written once the process group is confirmed dead and before the wait/port check — after the `elif self.active_proc` block ends (`:3837`), before `:3839` — and only when `self.active_admission_log_path` is set. A seal error never raises from the stop path. Callers pass `stop_mode`: `drain_and_stop` → `"drain"` or `"drain_failed"` (when `drain_error` is set); `stop_without_drain` → `"no_drain"`; start-up failure paths → `"startup_failure"`. `condition_c_admission_log_path_for_start` adds `admission_seal_path(cand)` to its claimed tuple (`:3606-3611`). `stop_owned_campaign` calls `seal_unsealed_admission_sessions(cdir, stop_mode="stop_owned")` after every target is confirmed dead (before `:3283`) and in the empty path (before `:3108`); its report schema is unchanged.

- [ ] **Step 1: Write failing tests** in `tests/test_lifecycle_admission_seal.py`, using a child process that writes a synthetic 3-request trace and then sleeps, started with `start_new_session=True`; set the manager's `active_proc/active_pid/active_pgid/active_start_identity/active_admission_log_path` as in `docs/evidence/sample-size-planning-2026-12-04/g3-receipt/scripts/g3_signal_experiment.py:253-316`:
  - `test_drain_stop_writes_a_sealed_seal` (via `_terminate_owned_process_and_release_port(..., stop_mode="drain")`): seal status SEALED, `stop_mode == "drain"`, `mgr.last_admission_seal["trace_sha256"]` equals the file SHA.
  - `test_stop_without_drain_marks_the_seal_no_drain`: `stop_mode == "no_drain"`.
  - `test_a_seal_error_does_not_fail_the_stop`: pre-create the seal file → no exception, `mgr.admission_seal_errors` non-empty, port released.
  - `test_no_seal_without_an_admission_path` (Condition A/B).
  - `test_stop_owned_seals_left_over_sessions`: campaign tree with an unsealed trace + receipt and no owned processes → after `stop_owned_campaign`, status SEALED with `stop_mode == "stop_owned"`.
  - `test_a_seal_file_claims_the_trace_name`: with only `admission-main7b-c.jsonl.seal.json` present, `condition_c_admission_log_path_for_start` returns `...-c-2.jsonl`.
- [ ] **Step 2: Run** `$PYTEST tests/test_lifecycle_admission_seal.py` — expected FAIL.
- [ ] **Step 3: Implement** as placed above; one private helper `_seal_active_admission_trace(self, stop_mode: str) -> None`.
- [ ] **Step 4: Run** `$PYTEST tests/test_lifecycle_admission_seal.py tests/test_lifecycle_server_stop.py tests/test_nvidia_runtime.py tests/test_nvidia_campaign.py $GUARDS` — expected PASS. A test whose expectation changes only because a seal file now exists cites "sample-size record §6D.5 F1".
- [ ] **Step 5: Commit** `git add src/paper1/nvidia_runtime.py tests/test_lifecycle_admission_seal.py` (+ any cited test) — `feat(paper1): G3 F1 seal each Condition C session after server stop and in stop-owned (6D.5)`.

### Task 6: F3 — segment-equals-slice check and the export refusal

**Files:**
- Modify: `src/paper1/nvidia_raw_evidence.py` (same section as Task 4); `src/paper1/nvidia_campaign.py:3048` (export)
- Test: `tests/test_admission_integrity.py`

**Interfaces (Produces):**
- `admission_segment_problems(campaign_root: Path, ledger_runs: Mapping[str, Mapping[str, Any]], *, run_ids: Collection[str] | None = None) -> list[str]`: for each COMPLETE run (filtered by `run_ids`), read `<raw|sealed-final>/<run>/bundle.json` → `outcome.raw_evidence`; when `status == "CAPTURED"`, map `admission_trace_source_path` to the campaign-relative path (the part after the last path component equal to the campaign id) and require `trace[off : off + len(sidecar)] == sidecar`, with `off = admission_trace_segment.byte_offset` or 0 and `sidecar` = `evidence/admission-trace.jsonl`. Problem codes: `ADMISSION_SEGMENT_MISMATCH:<run>`, `ADMISSION_SEGMENT_SOURCE_MISSING:<run>`, `ADMISSION_SEGMENT_UNREADABLE:<run>`. Only bytes are compared; nothing is parsed from observations or printed.
- `admission_integrity_problems(campaign_root: Path, ledger: Mapping[str, Any]) -> list[str]`: `ADMISSION_SESSION_<STATUS>:<trace name>` for each listed trace whose status is not `COLLECTOR_FINAL` or `SEALED`, plus `admission_segment_problems(...)`.
- Export: after `_verify_campaign_quiescent_for_export` at `nvidia_campaign.py:3048`, `problems = admission_integrity_problems(campaign_root, ledger)`; any → `raise ValueError("ADMISSION_EVIDENCE_INVALID: " + "; ".join(problems[:20]))` (the CLI already turns a `ValueError` into a visible refusal, `nvidia_commands.py:8977-8992`). The error names the fix for `UNSEALED`: run `paper1ctl stop-owned` (it seals left-over sessions), then export again.

- [ ] **Step 1: Write failing tests** (synthetic tree; bundle.json carries only `outcome.raw_evidence` with `status`, `admission_trace_source_path` = an absolute path ending in `/<campaign_id>/logs/admission/admission-main7b-c.jsonl`, `admission_trace_segment`):
  - `test_a_segment_equal_to_its_slice_passes` (two runs, offsets 0 and the second run's byte offset).
  - `test_a_changed_byte_is_a_segment_mismatch`; `test_a_missing_session_file_is_reported`; `test_runs_not_complete_are_not_checked`.
  - `test_export_refuses_an_unsealed_session` (use the exportable tree built as in `tests/test_nvidia_campaign.py:434-447` plus an unsealed trace with a receipt) → `ValueError` whose text starts `ADMISSION_EVIDENCE_INVALID: ADMISSION_SESSION_UNSEALED`; after `seal_trace_from_file(..., stop_mode="drain")` the export succeeds.
  - `test_export_refuses_a_failed_seal` (trace without final `\n`).
- [ ] **Step 2: Run** `$PYTEST tests/test_admission_integrity.py` — expected FAIL.
- [ ] **Step 3: Implement** the two functions and the export call.
- [ ] **Step 4: Run** `$PYTEST tests/test_admission_integrity.py tests/test_nvidia_campaign.py tests/test_unconfirmed_stop_resolution.py tests/test_nvidia_run_limits_evidence.py $GUARDS` — expected PASS; a fixture whose export now refuses only because it holds an unsealed session gets the seal written in the fixture, with a comment citing §6D.5 F3.
- [ ] **Step 5: Commit** `git add src/paper1/nvidia_raw_evidence.py src/paper1/nvidia_campaign.py tests/test_admission_integrity.py` (+ cited fixtures) — `feat(paper1): G3 F3 export refuses unsealed sessions and checks segment-equals-slice (6D.5)`.

### Task 7: F3 — visible post-stop check in `qualify`

**Files:**
- Modify: `src/paper1/nvidia_commands.py:3908-3909`
- Test: `tests/test_admission_integrity.py`

**Interfaces:** Consumes `admission_session_traces`, `admission_session_status` (Task 4). Produces qualification-failure reason `ADMISSION_SESSION_UNSEALED` (rc 2), detail `"<trace>:<status>; ..."`.

Right after `cli_lifecycle.drain_and_stop()` (only when `cli_lifecycle is not None`): if any listed trace has a status other than `COLLECTOR_FINAL`/`SEALED`, call `_write_qualification_failure(campaign_dir, ("ADMISSION_SESSION_UNSEALED",), detail=..., invalidate=attempt_started)` and `return 2`. This is the 6D.12 item 3 stop: an unsealed receipt at the first server stop at qualify stops the campaign before DEV.

- [ ] **Step 1: Write the failing test** `test_qualify_refuses_when_a_session_is_not_sealed`: call the extracted helper `_qualify_post_stop_admission_check(campaign_dir) -> tuple[str, ...]` on a tree with one SEALED and one SEAL_FAILED trace → returns `("admission-main7b-c-2.jsonl:SEAL_FAILED",)`; on an all-sealed tree → `()`.
- [ ] **Step 2: Run** — expected FAIL (no helper).
- [ ] **Step 3: Implement** the helper and the call at `:3908-3909`.
- [ ] **Step 4: Run** `$PYTEST tests/test_admission_integrity.py tests/test_nvidia_campaign.py -k "qualify" tests/test_cli_refusals_are_explained.py $GUARDS` — expected PASS.
- [ ] **Step 5: Commit** `git add src/paper1/nvidia_commands.py tests/test_admission_integrity.py` — `feat(paper1): G3 F3 qualify fails visibly on an unsealed session (6D.5, 6D.12 item 3)`.

### Task 8: F4 — split the T3 fake vLLM into an API server and an engine process

**Files:**
- Modify: `tests/t3_fake_vllm/server_pkg/vllm/entrypoints/openai/api_server.py:140-227` (Scheduler hook calls), `:292-467` (main, shutdown)
- Create: `tests/t3_fake_vllm/server_pkg/vllm/v1/__init__.py`, `.../vllm/v1/engine/__init__.py`, `.../vllm/v1/engine/fake_core.py`
- Test: `tests/test_t3_fake_vllm_server.py` (new tests)

**Interfaces (Produces):**
- `fake_core.main() -> int`: the engine process. Builds the real collector exactly as today's `main` does (`maybe_collector_from_env()`, `start_writer()`, `check_health()`), reads one JSON message per line on stdin (`{"hook": "enqueue"|"schedule"|"complete", ...}` carrying request snapshots: `request_id`, `external_req_id`, `status`, `events`, `finish`, and the running/waiting id lists) and replays it on the collector through the same public hooks. On SIGTERM: `SystemExit`, then sleep `FAKE_VLLM_ENGINE_TEARDOWN_S` (default `0.2`), then the copy of the patch's `Scheduler.shutdown` hook (`collector.close(...)`), as `g3_signal_experiment.py:116-175`.
- `api_server.EngineHookProxy(proc: subprocess.Popen)`: same three methods as the collector hooks the Scheduler calls (`record_enqueued_request`, `record_schedule_decision`, `record_natural_completions`), serializing snapshots to the engine's stdin.
- API-server stop path (vLLM 0.25.0 shape, `g3-receipt/README.md:128-132`): on SIGTERM it logs `stopping engine client mode=abort timeout=<t>s`, sends SIGTERM to the engine, waits `FAKE_VLLM_ENGINE_SHUTDOWN_TIMEOUT_S` (default `0`), then SIGKILLs it and logs `force killing remaining processes count=1`. The engine is spawned with `sys.executable -m vllm.v1.engine.fake_core` in the parent's process group (no new session, so the harness's `killpg` reaches it too) and is not routed through the wrapper (the wrapper log stays `["fake_server"]`). There is no single-process mode (6D.5: a single-process fake tests nothing).

- [ ] **Step 1: Write failing tests** in `tests/test_t3_fake_vllm_server.py` (launch as `_launch` does at `:36-47`, with `start_new_session=True`; stop with the real `SingleGpuServerLifecycleManager._terminate_owned_process_and_release_port(..., stop_mode="drain")` after setting its active fields; 20 requests via `_chat`):
  - `test_split_fake_reproduces_the_unsealed_receipt_and_the_harness_seals_it_6d5_f4`: collector receipt `flush_status == "IN_PROGRESS"`, `trace_sha256 is None`, confirm marker 0 bytes (the pilot receipt, `g3-receipt/README.md:179-181`); seal `status == "SEALED"`, `requests == 20`, `trace_sha256` equals the file SHA.
  - `test_split_fake_with_a_10_s_engine_timeout_closes_the_collector`: `FAKE_VLLM_ENGINE_SHUTDOWN_TIMEOUT_S=10` → receipt `COMPLETE` with SHA equal to the file SHA (S3-E).
  - `test_the_engine_runs_in_its_own_process`: the pid in the engine's record file differs from the server pid.
- [ ] **Step 2: Run** `$PYTEST tests/test_t3_fake_vllm_server.py` — expected FAIL (receipt is `COMPLETE` on the single-process fake).
- [ ] **Step 3: Implement** the split as specified.
- [ ] **Step 4: Run** `$PYTEST tests/test_t3_fake_vllm_server.py tests/test_lifecycle_server_stop.py tests/test_t3_rental_day_chain.py tests/t3_fake_vllm/test_estimate_v4_chain_scenarios.py $GUARDS` (the T3 chain files are `slow`; naming them runs them) — expected PASS. Any assertion that expected a `COMPLETE` fake receipt changes to the seal, citing "sample-size record §6D.5 F4".
- [ ] **Step 5: Commit** `git add tests/t3_fake_vllm/server_pkg tests/test_t3_fake_vllm_server.py` (+ cited tests) — `test(paper1): G3 F4 split the T3 fake vLLM into API server and engine with vLLM's 0 s stop (6D.5)`.

### Task 9: M8 — the report takes the slice manifest by path and verifies it (item 10)

**Files:**
- Modify: `analysis/preregistered/measurement_report_v4.py:246-276` (`_m8`), `:478` and `:524` (`build_report`), `:557-592` (`main`)
- Test: Create `tests/analysis/test_measurement_report_v4_integrity.py` (Task 10 adds to it)

**Choice (§8 offers two):** the report verifies the manifest by path. Reasons: (1) it is the only option that lets M8 be computed for pilots 1 and 2, whose exports are frozen and cannot gain a member (§8: "M8 can then be computed for pilots 1 and 2"); (2) no pod code, so it does not block the image (6D.11 item 10); (3) the export option would widen `_validate_relative_member_name` (`nvidia_campaign.py:2157-2189`), the G-1 chain and verify-copy for a file the analysis needs only once. Integrity is kept by the SHA check against `asset_root/manifest.json` `slice_bindings.slice_manifest_sha256`, and that manifest is already chained to the scenario-freeze pin by `check_asset_root` (`analysis/preregistered/campaign_rows.py:235-256`).

**Interfaces (Produces):**
- `class SliceManifestError(ValueError)`
- `resolve_slice_manifest(asset_root: Path, slice_manifest: Path | None) -> Path | None`: the given path, else `asset_root/workloads/slice/slice-manifest.json` when it exists, else None; a path whose SHA-256 differs from the binding → `SliceManifestError("SLICE_MANIFEST_MISMATCH: ...")`; a path with no binding in the asset manifest → `SliceManifestError("SLICE_MANIFEST_UNBOUND: ...")`.
- `build_report(campaign_dir, asset_root, *, slice_manifest: Path | None = None)`; `_m8(loaded, by_run, manifest_path: Path | None)`; CLI `--slice-manifest PATH`; a `SliceManifestError` is a refusal (`refused: ...`, rc 2), like `AssetRootMismatchError` at `:576-578`.

- [ ] **Step 1: Write failing tests** (synthetic asset root: `manifest.json` = `{"slice_bindings": {"slice_manifest_sha256": <sha>}}`, slice manifest `{"repeat_subset": {}}`):
  - `test_a_bound_manifest_given_by_path_is_used`; `test_a_manifest_with_another_sha_is_refused` (`SLICE_MANIFEST_MISMATCH`); `test_an_unbound_asset_manifest_is_refused`; `test_without_a_path_the_default_location_is_used_and_checked`; `test_no_manifest_anywhere_gives_none`.
- [ ] **Step 2: Run** `$PYTEST tests/analysis/test_measurement_report_v4_integrity.py` — expected FAIL.
- [ ] **Step 3: Implement**; `_m8` keeps its NOT_COMPUTED reason text when the path is None.
- [ ] **Step 4: Run** `$PYTEST tests/analysis/test_measurement_report_v4_integrity.py tests/test_nvidia_v4_pilot_collect_e2e.py $GUARDS` — expected PASS (the e2e asset tree is a built release-assets tree with `slice_bindings`; its M8 stays PASS).
- [ ] **Step 5: Commit** `git add analysis/preregistered/measurement_report_v4.py tests/analysis/test_measurement_report_v4_integrity.py` — `feat(paper1): M8 slice manifest by path, verified against the asset binding (sample-size record §8)`.

### Task 10: Report — admission seal rows and vLLM truncation marker (F3 report check, G4 report check)

**Files:**
- Modify: `analysis/preregistered/measurement_report_v4.py:478-554` (`build_report` result and summary), `:589-591` (printed summary, `:590`)
- Test: `tests/analysis/test_measurement_report_v4_integrity.py`

**Interfaces (Produces):** report key `"evidence_integrity"` = `{"role": "INTEGRITY (sample-size record 6D.5 F3, 6D.6 G4)", "admission_sessions": {name: status}, "segment_problems": [...], "vllm_logs_truncated": [names], "failures": [codes]}`; `summary["integrity_failures"]` = that `failures` list; the printed one-line summary gains `"integrity_failures": <count>`. The run/campaign check lists, `summary["rows"]` and the rc rule stay as they are (pilot trees are unsealed by history and must still produce a report; the failure is visible, not blocking).

Uses `admission_session_traces(campaign_dir, include_sealed_final=False)`, `admission_session_status`, `admission_segment_problems(..., run_ids=<TRAIN/SELECTION runs read>)`; the marker scan streams every `logs/vllm/*.log` for `VLLM_LOG_TRUNCATION_MARKER` (Task 2). `sealed-final/` is never opened.

- [ ] **Step 1: Write failing tests**: `test_an_unsealed_session_is_a_visible_integrity_failure` (tree with an IN_PROGRESS receipt → `"ADMISSION_SESSION_UNSEALED:<name>" in report["summary"]["integrity_failures"]`); `test_a_truncated_vllm_log_is_listed`; `test_a_clean_tree_has_no_integrity_failure`; `test_sealed_final_is_not_listed` — run `_evidence_integrity(campaign_dir, ledger_runs, run_ids)` directly on synthetic trees.
- [ ] **Step 2: Run** — expected FAIL.
- [ ] **Step 3: Implement** `_evidence_integrity(campaign_dir: Path, ledger_runs: Mapping[str, Mapping[str, Any]], run_ids: Collection[str]) -> dict[str, Any]` and wire it into `build_report` and `main`.
- [ ] **Step 4: Run** `$PYTEST tests/analysis/test_measurement_report_v4_integrity.py tests/test_nvidia_v4_pilot_collect_e2e.py $GUARDS` — expected PASS.
- [ ] **Step 5: Commit** `git add analysis/preregistered/measurement_report_v4.py tests/analysis/` — `feat(paper1): report lists unsealed sessions, segment problems and truncated vLLM logs (6D.5 F3, 6D.6 G4)`.

### Task 11: Spool unit writer `nvidia_spool.py` (M1, pod side)

**Files:**
- Create: `src/paper1/nvidia_spool.py`
- Test: Create `tests/test_nvidia_spool.py`

**Interfaces (Produces):**
- Constants: `SPOOL_UNIT_SCHEMA = "paper1-spool-unit-v1"`, `SPOOL_INDEX_NAME = "spool-index.json"`, `SPOOL_ERRORS_NAME = "spool-errors.jsonl"`, `STOP_AFTER_RUN_NAME = "STOP_AFTER_RUN"`, `UNIT_INVENTORY_MEMBER = "spool-inventory.json"`, `DEFAULT_SESSION_DIRS = ("logs/admission", "logs/vllm")`.
- `class SpoolDirRefused(ValueError)`.
- `validate_spool_dir(spool_dir: Path, campaign_root: Path) -> Path`: absolute; no symlink in the path; refused (`SPOOL_DIR_INSIDE_CAMPAIGN`) when the resolved spool dir is inside the resolved campaign root, or when `str(campaign_root)` or its resolved form is a substring of the spool path (the L4 joined-argv test, `nvidia_campaign.py:2365-2376`); creates the directory.
- `class SpoolWriter(spool_dir: Path, campaign_root: Path, campaign_id: str, *, sealed: bool, session_dirs: Sequence[str] = DEFAULT_SESSION_DIRS, clock: Callable[[], float] = time.time)` with `spool_pending(self, *, closing: bool = False) -> list[str]` (unit names written; **never raises `Exception`**: any failure appends `{utc, run_id, error_type, message[:300]}` to `<spool_dir>/spool-errors.jsonl` and to `<campaign_root>/logs/spool-errors.jsonl`, each write itself guarded; `KeyboardInterrupt`/`SignalTerminated` propagate) and `error_count(self) -> int`.
- `spool_status(spool_dir: Path, *, now: float) -> dict[str, object]` = `{"units", "newest_unit_age_s", "spool_errors", "stop_after_run_requested"}` (no sizes).

Unit rules:
- A run is due when its ledger status is COMPLETE, PARTIAL or FAILED and its state key `[status, bundle_sha256, len(attempts or [])]` differs from the index (so an L5 rerun gives a new unit). Due runs are spooled in ledger order, one unit each; `closing=True` adds one unit `<seq>-_close.tar` with no run.
- Members of a run unit: every regular file under `<raw|sealed-final>/<run>/` (bundle, evidence, failure artifact, attempt dirs), under `runs/<run>/` when it exists, `logs/kv-sampler/<run>.jsonl` and `<run>.attempt*.jsonl`; a snapshot of `manifest/campaign-ledger.json` and of `manifest/budget-usage.json` when present. Every unit (run or close) also carries, for each file in `session_dirs`: append files (`*.jsonl`, `*.log`) as a segment member `segments/<relpath>@<offset>` from the index offset to the last `\n` of the bytes present at `os.fstat` time (read with `os.pread`; a file that grows during the read is never refused); other files (`*.json`: receipts, confirm markers, seals) as whole members when their SHA-256 changed since the index.
- `sealed` is campaign-level: the collect command passes `any(run.split == "FINAL" for run in runs)`, because session segments of such a campaign may hold FINAL events (6D.7 "FINAL units are marked sealed: true").
- Inventory (inside the tar as `spool-inventory.json`, and a byte-equal sidecar `<name>.inventory.json`): `schema_version, campaign_id, seq, run_id|None, split, status, bundle_sha256, sealed, created_utc, members: {name: {sha256, size_bytes}}, segments: {name: {source, offset, length}}`.
- Write order (atomic, `nvidia_campaign.py:3094-3104` pattern): `.sha256` (`<hex>  <name>.tar\n`) and `.inventory.json` via `.part` + fsync + rename; the tar last via `<name>.tar.part` + fsync + `rename_no_replace`; fsync the directory; then the index (atomic replace). A unit exists iff its `.tar` exists. Names `<seq:04d>-<run_id>.tar`, `seq` from 1.
- In-process `tarfile` only: no subprocess, no thread.

- [ ] **Step 1: Write failing tests** in `tests/test_nvidia_spool.py` (synthetic campaign tree under `tmp_path/campaigns/<id>`, spool at `tmp_path/spool/<id>`):
  - `test_a_terminal_run_gives_one_unit_with_its_members_and_inventory` (members as listed; inventory SHA/size equal to the files; sidecar inventory byte-equal to the tar member; `.sha256` equals the tar SHA).
  - `test_planned_and_started_runs_are_not_spooled`; `test_a_second_call_writes_nothing_new`; `test_a_rerun_of_the_same_run_id_gives_a_new_unit` (L5).
  - `test_session_segments_are_contiguous_and_end_at_a_newline` (append a partial line between calls: the first segment ends before it, the next starts at that offset).
  - `test_a_changed_receipt_or_seal_is_spooled_whole_again`.
  - `test_a_final_campaign_marks_every_unit_sealed`.
  - `test_a_write_failure_is_fail_open_with_an_alarm` (make the spool dir read-only: `spool_pending` returns `[]`, raises nothing, `error_count() == 1`, `<campaign>/logs/spool-errors.jsonl` has one line, the ledger bytes are unchanged).
  - `test_no_partial_unit_is_ever_visible` (patch `os.fsync` to raise on the tar: no `.tar` exists, the error is counted).
  - `test_no_subprocess_is_started` (monkeypatch `subprocess.Popen` to raise).
  - `test_spool_dir_inside_or_naming_the_campaign_root_is_refused` (`<root>/spool`, `<root>-spool`, symlinked path) and `test_rsync_server_argv_on_the_spool_passes_the_l4_scan`: `_process_references_campaign(["nice", "-n", "19", "rsync", "--server", "--sender", "-logDtpre.iLsfxCIvu", ".", "/workspace/spool/<id>/"], Path("/workspace/campaigns/<id>"), "<id>") is False`.
  - `test_spool_status_prints_counts_and_age_only` (keys exactly the four above).
- [ ] **Step 2: Run** `$PYTEST tests/test_nvidia_spool.py` — expected FAIL (ImportError).
- [ ] **Step 3: Implement** `src/paper1/nvidia_spool.py`; reuse `_stream_file_sha256_and_stat` for run files and a local member-name validator with the rules of `_validate_relative_member_name` minus the top-directory list.
- [ ] **Step 4: Run** `$PYTEST tests/test_nvidia_spool.py $GUARDS` — expected PASS.
- [ ] **Step 5: Commit** `git add src/paper1/nvidia_spool.py tests/test_nvidia_spool.py` — `feat(paper1): M1 spool unit writer for safety copies (sample-size record 6D.7, 6D.12 item 1)`.

### Task 12: Collect wiring — `--spool-dir`, calls between runs, closing unit

**Files:**
- Modify: `src/paper1/nvidia_campaign.py:622-624` (`CampaignRunner.__init__`: add `self.spool = None` after `self.rehearsal`), `:1618` (loop top), `:1971-1972` (`finally`); `src/paper1/nvidia_commands.py:180-184` (parser), `:7277` (validation), `:7740-7758` (runner and closing unit)
- Test: Create `tests/test_nvidia_spool_collect.py`

**Interfaces:**
- Consumes `SpoolWriter`, `validate_spool_dir`, `SpoolDirRefused` (Task 11).
- Produces `CampaignRunner.spool: SpoolWriter | None` and `CampaignRunner._spool_between_runs(self) -> None` (calls `self.spool.spool_pending()` when set); CLI `collect --spool-dir PATH`; refusals `SPOOL_DIR_REFUSED` and `SPOOL_DIR_REQUIRED` via `_refuse('collect', ...)`.

Placement: `_spool_between_runs()` is the first statement inside the `try:` at `nvidia_campaign.py:1618`, before `self.watchdog.check_and_advance("stage_boundary")` (so the budget watchdog counts its time; the previous run is committed, its D4 writer drained and its KV sampler stopped, and the next warm-up has not started); and in the `finally:` at `:1971` before `self.release_lock()`, guarded by `contextlib.suppress(Exception)`. In `_run_collect_cmd`, after `cli_lifecycle.drain_and_stop()` (`:7757-7758`), `runner.spool.spool_pending(closing=True)` so the last seal and session tails are copied. Validation right after `campaign_dir` is resolved (`:7277`), before any server start: `SPOOL_DIR_REFUSED` on `SpoolDirRefused`; `SPOOL_DIR_REQUIRED` when the campaign id starts with `nvidia-campaign-v4-dev`, `nvidia-campaign-v4-final` or `nvidia-campaign-v4-main`, the command is not a rehearsal and no `--spool-dir` is given (6D.7: "at no time"; the pilot id and rehearsals are unaffected). `SpoolWriter(..., sealed=any(r.split == "FINAL" for r in runs))`.

- [ ] **Step 1: Write failing tests** with `_make_test_runner` + `FakeBackend` (`tests/test_nvidia_campaign.py:32-96`, `:97-256`) on the first 4 runs of `configs/nvidia-campaign-v1.toml` (as `:412-431`):
  - `test_collect_writes_one_unit_per_terminal_run`: `runner.spool = SpoolWriter(...)`; after `resume_collection()`, 4 units, `seq` 1..4, statuses equal the ledger.
  - `test_a_spool_failure_never_changes_a_run_status`: a `SpoolWriter` whose `spool_pending` writes into a read-only dir → final state and every run status equal to a run without spool.
  - `test_spool_runs_between_runs_not_inside_one`: a FakeBackend whose `execute_run` records whether a unit for the current run already exists → never.
  - CLI: `test_collect_refuses_a_spool_dir_inside_the_campaign_root` and `test_collect_requires_a_spool_dir_for_a_main_campaign_id` (assert rc 2 and the refusal code on stderr; call `campaign_main` with the minimal argv; the refusal comes before any backend is built).
- [ ] **Step 2: Run** `$PYTEST tests/test_nvidia_spool_collect.py` — expected FAIL.
- [ ] **Step 3: Implement** as placed above.
- [ ] **Step 4: Run** `$PYTEST tests/test_nvidia_spool_collect.py tests/test_nvidia_campaign.py tests/test_d4_o4_confirmed_timeout.py tests/test_cli_refusals_are_explained.py $GUARDS` — expected PASS.
- [ ] **Step 5: Commit** `git add src/paper1/nvidia_campaign.py src/paper1/nvidia_commands.py tests/test_nvidia_spool_collect.py` — `feat(paper1): collect writes spool units between runs; --spool-dir required for main campaigns (6D.7)`.

### Task 13: `spool-status` and `verify-spool` commands

**Files:**
- Modify: `src/paper1/nvidia_spool.py` (verifier); `src/paper1/nvidia_commands.py` (parsers next to `p_vcopy` at `:200-203`; dispatch next to `verify-copy` at `:8994`)
- Test: `tests/test_nvidia_spool.py`

**Interfaces (Produces):**
- `verify_spool(spool_dir: Path, *, archive: Path | None = None, sums: Path | None = None) -> dict[str, object]` → `{"schema_version": "paper1-spool-verify-v1", "status": "SPOOL_VERIFIED"|"SPOOL_INVALID", "units": n, "sealed_units": m, "problems": [codes], "export_cross_check": None | {"members_checked": k, "mismatches": [codes]}}`. No member size, name list or inventory row is ever in the output; problem codes name the unit by `seq` only.
- Checks per unit, streaming members with `tarfile.extractfile` (nothing written to disk): tar SHA equals `.sha256`; member set equals the inventory; each member's SHA-256 and size equal the inventory; sidecar inventory byte-equal to `spool-inventory.json`; `seq` contiguous from 1 and equal to the name prefix; segments per source contiguous from offset 0. **Ledger chain:** in each run unit, the ledger snapshot's entry for its run has `bundle_sha256` equal to the SHA of its `bundle.json` member (when the run has one); in the highest-`seq` unit's ledger, every run's `bundle_sha256` equals that of the run's latest unit.
- With `--archive/--sums` (after `COPY_VERIFIED`): `verify_archive_against_sums` (`nvidia_campaign.py:3115`), then read `manifest/export-inventory.json` from the archive; every spool member under `raw/`, `sealed-final/`, `runs/`, `logs/kv-sampler/` must have the export's SHA; per session source, the SHA-256 of the concatenated segments must equal the SHA-256 of the first `Σ length` bytes of the export member (streamed). Mutable snapshots (ledger, budget, receipts, seals) are not compared.
- CLI: `paper1ctl spool-status --spool-dir DIR` prints `spool_status(...)` as JSON (rc 0); `paper1ctl verify-spool --spool-dir DIR --receipt-out FILE [--archive TAR --sums SUMS]` writes the receipt outside the spool dir (refused inside it), prints it, rc 0 when verified, 1 when invalid, 2 on a refusal. Neither takes `--root` or `--campaign`, so neither argv names the campaign (stop rule 13).

- [ ] **Step 1: Write failing tests**: `test_verify_spool_accepts_units_written_by_the_writer`; `test_a_flipped_byte_in_a_unit_is_found` (problem names the seq only); `test_a_gap_in_seq_is_found`; `test_the_ledger_chain_catches_a_rewritten_bundle_digest`; `test_a_rerun_chains_on_the_latest_unit`; `test_export_cross_check_matches_run_files_and_session_prefixes` (export built with `export_campaign_archive` from the same synthetic tree after sealing); `test_verify_spool_output_has_no_sizes_or_member_names` (serialize the receipt; assert no inventory member name and no `size_bytes` key appears); CLI tests for rc 0/1/2 and the receipt-inside-spool refusal.
- [ ] **Step 2: Run** `$PYTEST tests/test_nvidia_spool.py` — expected FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** `$PYTEST tests/test_nvidia_spool.py tests/test_cli_refusals_are_explained.py $GUARDS` — expected PASS.
- [ ] **Step 5: Commit** `git add src/paper1/nvidia_spool.py src/paper1/nvidia_commands.py tests/test_nvidia_spool.py` — `feat(paper1): spool-status and offline verify-spool with ledger-chain and export cross-check (6D.12 item 1c)`.

### Task 14 (gated on Open question 1): stop at the end of the current run

**Files:**
- Modify: `src/paper1/nvidia_campaign.py:1618` (after `_spool_between_runs()`)
- Test: `tests/test_nvidia_spool_collect.py`

**Interfaces:** Consumes `STOP_AFTER_RUN_NAME` (Task 11). Produces ledger `state = "PARTIAL"`, `stop_reason = "OPERATOR_STOP_AFTER_RUN"`, return `CampaignState.PARTIAL` when `<spool_dir>/STOP_AFTER_RUN` exists at the loop top (the previous run is committed and spooled; the next run is still `PLANNED_NOT_STARTED`, so a later `collect` resumes it). The operator creates the file with `touch` on the spool path only (no campaign path in argv).

- [ ] **Step 1: Write the failing test** `test_a_stop_file_ends_collect_after_the_current_run`: create the file after the 2nd run's `execute_run` (FakeBackend hook) → state PARTIAL, `stop_reason == "OPERATOR_STOP_AFTER_RUN"`, runs 1–2 COMPLETE, runs 3–4 `PLANNED_NOT_STARTED`, 2 units; then remove the file, resume → CAPTURE_COMPLETE.
- [ ] **Step 2: Run** — expected FAIL. **Step 3: Implement.** **Step 4: Run** `$PYTEST tests/test_nvidia_spool_collect.py tests/test_nvidia_campaign.py $GUARDS` — expected PASS.
- [ ] **Step 5: Commit** `git add src/paper1/nvidia_campaign.py tests/test_nvidia_spool_collect.py` — `feat(paper1): operator stop after the current run through the spool directory (floor action of sample-size record 6C)`.

### Task 15: T9 support — the chain writes a spool and the post-checks show the new evidence

**Files:**
- Modify: `tests/t3_fake_vllm/reduced_collect.py:19-33` (optional 7th argument `spool_dir` → `--spool-dir`), `tests/t3_fake_vllm/chain.py:429-433` (`reduced_pilot_collect_argv` passes `<root>/../spool/<CAMPAIGN_ID>`), `tests/t3_fake_vllm/t9_post_checks.py:91-156`
- Test: `tests/test_t9_post_checks_paper1ctl.py`

**Interfaces:** Produces four post-checks (names as printed): `"G3: every Condition C session is sealed"` (every `admission_session_status` in the chain campaign is `SEALED` or `COLLECTOR_FINAL`, and at least one `.seal.json` exists), `"G5: every KV row has t_mono_ns"` (rows of `logs/kv-sampler/*.jsonl`), `"G4: vLLM log cap >= 200 MiB and no truncation marker"`, `"M1: spool units verify and the L4 scan stayed clean"` (`verify_spool(...)["status"] == "SPOOL_VERIFIED"`, every terminal run has a unit and there is one `_close` unit, and no ledger run has reason `POST_FAILURE_CHECKS_FAILED`).

- [ ] **Step 1: Write failing tests** in `tests/test_t9_post_checks_paper1ctl.py` that call new pure helpers `pc.g3_sealed(camp) -> tuple[bool, dict]`, `pc.g5_mono(camp)`, `pc.g4_cap(camp)`, `pc.m1_spool(spool_dir, ledger)` on synthetic trees (pass and fail case each).
- [ ] **Step 2: Run** — expected FAIL. **Step 3: Implement** the helpers and add their four checks to `main`. **Step 4: Run** `$PYTEST tests/test_t9_post_checks_paper1ctl.py tests/test_t3_rental_day_chain.py $GUARDS` — expected PASS.
- [ ] **Step 5: Commit** `git add tests/t3_fake_vllm tests/test_t9_post_checks_paper1ctl.py` — `test(paper1): T9 post-checks for sealed sessions, KV t_mono_ns, log cap and spool units (6D.11 item 12 acceptance)`.

### Task 16: Main-rental checks module `mr_checks.py` (item 18, logic)

**Files:**
- Create: `docs/plans/2026-12-05-paper1-main-rental-scripts/mr_checks.py`
- Test: Create `tests/test_main_rental_checks.py` (imports the module by path with `importlib.util.spec_from_file_location`)

**Interfaces (Produces, all pure except the CLI):**
- `RATE_USD_PER_H = Decimal("2.19")`, `CREATION_MIN_USD = 79`, `ALERT_BELOW_USD = 60`, `FLOOR_AT_OR_BELOW_USD = 33`, `MISSED_READ_GAP_H = 3`, `MISSED_READ_BASE_USD = 26`, `SPOOL_FLOOR_H = 12`, `FREE_SPACE_FACTOR = 5` (each with a comment citing its record line).
- `error_tail(lines: Iterable[str], limit: int = 80) -> list[str]`: keep lines matching `ERROR|CRITICAL|Traceback|Exception|Error|OOM|out of memory|CUDA|shutdown|Shutting down|killed`, drop lines matching `throughput|KV cache usage|Prefix cache hit rate` (`outputs/final-stat-leak-check.md` §4 S1), last `limit`.
- `is_sealed_campaign(campaign_id: str) -> bool`: true for ids starting `nvidia-campaign-v4-final` or `nvidia-campaign-v4-main`.
- `failure_keys(campaign_dir: Path) -> list[dict]`: for ledger runs with a `failure_artifact`: `{run_id, status, reason, post_failure_checks: {name: passed}}` only (6D.2 b S3).
- `balance_verdict(usd: Decimal, read_utc: datetime, prev_read_utc: datetime | None) -> tuple[str, Decimal]`: floor level `33`, or `26 + 2.19 × hours since the previous read` when that gap exceeds 3 h; `"FLOOR"` if `usd <= level`, else `"ALERT"` if `usd < 60`, else `"OK"`.
- `creation_ok(usd: Decimal) -> bool` (≥ 79).
- `spool_verdict(last_unit_utc: datetime | None, collect_start_utc: datetime, now: datetime) -> str`: `"FLOOR"` when `now - max(last_unit_utc, collect_start_utc) >= 12 h`, else `"OK"`.
- `ingest_spool(spool_dir: Path, receipts: Path, now: datetime) -> dict`: for each `<n>.tar` with its `.sha256` and `.inventory.json` not yet in `receipts`: SHA check (`hashlib`), `chmod a-w` on the three files, append `{name, sha256, received_utc, sealed}` (`sealed` read from the sidecar's one key); returns `{"new_units", "bad_units"}` counts and names of bad units only; never extracts, never reads sizes.
- `progress_line(...) -> str` = `PROGRESS <utc> campaign=<id> units=<n> elapsed_h=<x.x> balance_usd=<b> balance_read_age_h=<y> last_unit_age_h=<z> balance=<OK|ALERT|FLOOR> spool=<OK|FLOOR>`, from the receipts, the balance log and the collect start only.
- `free_space_ok(free_bytes: int, export_bytes: int) -> bool` (≥ 5 × export).
- CLI subcommands: `error-tail <log>`, `failure-keys <campaign_dir>`, `balance <usd> <log>` (appends `{utc, usd, source}` to the log, prints the verdict, exit 3 on FLOOR, 4 on ALERT), `creation <usd>`, `ingest <spool_dir> <receipts>`, `progress <campaign> <receipts> <balance_log> <collect_start_utc>`, `pull-log <log> <start_utc> <end_utc> <rc> <new_units>`, `free-space <path> <export_bytes>`.

- [ ] **Step 1: Write failing tests** with the record's values: `balance_verdict(Decimal("59.99"), t, t - 3h)` → `("ALERT", 33)`; `Decimal("33")` → FLOOR; `Decimal("60")` → OK; gap 5 h with 36.9 USD → `("FLOOR", Decimal("36.95"))` (26 + 2.19 × 5); gap exactly 3 h uses 33; `creation_ok(Decimal("78.99")) is False`; `spool_verdict` FLOOR at 12 h 0 min, OK at 11 h 59 min; `free_space_ok(5 * 10, 10) is True`, `(49, 10) is False`; `error_tail` keeps `ERROR ... Traceback` and drops `Avg prompt throughput: 1.0 tokens/s, Running: 3 reqs, Waiting: 0 reqs, GPU KV cache usage: 5.0%`; `failure_keys` returns no `detail` key from an artifact that has one; `ingest_spool` makes files read-only, records `sealed`, flags a unit whose SHA differs and does not record it; `progress_line` contains no `size`.
- [ ] **Step 2: Run** `$PYTEST tests/test_main_rental_checks.py` — expected FAIL. **Step 3: Implement.** **Step 4: Run** `$PYTEST tests/test_main_rental_checks.py` and `ruff check` on the module — expected PASS.
- [ ] **Step 5: Commit** `git add docs/plans/2026-12-05-paper1-main-rental-scripts/mr_checks.py tests/test_main_rental_checks.py` — `feat(paper1): main-rental checks: error tail, balance and missed-read floor, spool ingest and progress (6D.2 b, 6D.9, 6D.12)`.

### Task 17: Main-rental shell scripts (item 18, commands) and closing checks

**Files:**
- Create: `docs/plans/2026-12-05-paper1-main-rental-scripts/mr-lib.sh`, `mr-error.sh`, `mr-mac.sh`
- Test: `tests/test_main_rental_checks.py` (static script checks)

**Interfaces:**
- `mr-lib.sh` (pod): copy of the `p2_start/p2_ok/p2_stop/p2_run/p2_session` pattern of `docs/plans/2026-12-03-paper1-pilot2-rental-day-scripts/p2-lib.sh:23-40` renamed `mr_*`, logs to `/workspace/mr-logs/`, campaign id from `MR_CAMPAIGN_ID` validated against `^nvidia-campaign-v4-(dev|dev-3b|final|main)([-a-z0-9]*)?$`.
- `mr-error.sh stop|resolve|incident` (pod): `c11-error.sh` (`:15-35`) with one change in `stop`: when `is_sealed_campaign` (`mr_checks.py`), **no vLLM log line is printed** (6D.12 item 5 governs over the filtered tail of 6D.2 b); otherwise `mr_checks.py error-tail <newest log>`; in both cases `mr_checks.py failure-keys "$PAPER1_CAMPAIGN_DIR"`.
- `mr-mac.sh` (Mac), with `ssh_pod`/`RSYNC_SSH` copied from `p2-mac.sh:53-62` and `MR_DIR` (rental folder), `MR_CAMPAIGN_ID`, `MR_BWLIMIT_KBPS` (default `4000`, about 40 % of the 10 MB/s measured in pilot 2):
  - `spool-pull`: log start; `nice -n 19 rsync -a --partial --exclude '*.part' --exclude STOP_AFTER_RUN --bwlimit="$MR_BWLIMIT_KBPS" --rsync-path="nice -n 19 rsync" -e "$(RSYNC_SSH)" "root@$HOST:/workspace/spool/$MR_CAMPAIGN_ID/" "$HOME/paper1-results/spool/$MR_CAMPAIGN_ID/"`; `mr_checks.py ingest`; `mr_checks.py pull-log` with start, end, rc and the new-unit count. The Mac spool folder is outside every results folder that C12's `cp -R` backs up; a sealed campaign's folder gets a `SEALED_DO_NOT_EXTRACT` marker. Intended cadence about every 2 h (6D.12 item 1 b).
  - `progress`: `mr_checks.py progress` (every 3 h with the balance read).
  - `balance <usd>`: `mr_checks.py balance <usd> "$MR_DIR/balance-reads.jsonl"`; on FLOOR it prints the floor action (touch `STOP_AFTER_RUN` on the spool path if Task 14 is adopted, else the operator's stop per §6C), export and copy.
  - `creation <usd>`, `free-space [bytes]` (default the PB1 high archive figure, 10.3 GB, `outputs/safety-copy-design.md:187-190`), `error-stop` (runs `mr-error.sh stop` on the pod), `verify-spool [archive sums]` (Mac `paper1ctl verify-spool` from the repo, receipt to `$MR_DIR/receipts/`), `stop-after-run` (only if Task 14 is adopted: `ssh_pod "touch /workspace/spool/$MR_CAMPAIGN_ID/STOP_AFTER_RUN"`).

- [ ] **Step 1: Write failing static tests**: `test_mac_pull_names_only_the_spool_path` (the `spool-pull` text contains `/workspace/spool/`, `--bwlimit`, `nice -n 19`, `--rsync-path="nice -n 19 rsync"` and never `/workspace/campaigns`); `test_error_script_prints_no_vllm_line_for_a_sealed_campaign` (run `mr-error.sh` logic through a bash function `mr_error_tail_or_nothing` with `MR_CAMPAIGN_ID=nvidia-campaign-v4-final` on a temp log → empty output; with `nvidia-campaign-v4-dev` → only filtered lines); `test_no_pilot2_script_changed` (`git diff --quiet 63302b6 -- docs/plans/2026-12-03-paper1-pilot2-rental-day-scripts`); `bash -n` on the three scripts.
- [ ] **Step 2: Run** `$PYTEST tests/test_main_rental_checks.py` — expected FAIL. **Step 3: Implement** the three scripts. **Step 4: Run** `$PYTEST tests/test_main_rental_checks.py $GUARDS` — expected PASS.
- [ ] **Step 5: Commit** `git add docs/plans/2026-12-05-paper1-main-rental-scripts tests/test_main_rental_checks.py` — `feat(paper1): main-rental scripts: FINAL-safe error branch, spool pull, progress, balance and free-space (6D.11 item 18)`.
- [ ] **Step 6: Closing checks** (no commit unless a step changes a file): `$PYTEST` on every test file named in Tasks 1–17 plus `$GUARDS`; `ruff check` on every changed Python file; `git diff --check 63302b6..HEAD`; `graphify update .` from the worktree root (if it does not finish, say so); report commit hashes, tests run with counts, and what was not verified.

## Self-review

| Spec requirement (record section) | Task |
|---|---|
| F1 seal after each Condition C stop: line count, `event_seq` contiguity from 0, one terminal event per request, SHA-256 (6D.5) | 3, 5 |
| F3 visible post-stop check (6D.5; first stop at qualify stops the campaign, 6D.12 item 3) | 7 |
| F3 export/report check failing visibly on an unsealed session (6D.5) | 6, 10 |
| F3 segment-equals-slice check (spec `:519-528`) | 6, 10 |
| F2 not done (6D.12 item 3) | not implemented (Global Constraints) |
| F4 split fake server, same stop path; T3/T9 reproduce the unsealed receipt and show sealed ones (6D.5, 6D.11 item 6) | 8, 15 |
| G4 cap ≥ 200 MiB + report marker check (6D.6) | 2, 10 |
| G5 `t_mono_ns` in every KV row (6D.6) | 1 |
| M8 Category A fix, one option chosen with reasons (§8) | 9 |
| M1 per-run spool written by collect, outside the campaign root, `.part` + fsync + rename, FINAL units `sealed` (6D.7) | 11, 12 |
| Spool failure fail-open with alarm, never changes a run status (6D.12 item 1 a) | 11, 12 |
| No unit pulled for 12 h → floor action (6D.12 item 1 a) | 16 (`spool_verdict`), 14 (mechanism, gated) |
| Pulls about every 2 h, `--bwlimit`, `nice`, start/end logged (6D.12 item 1 b) | 17 |
| `verify-spool` offline + ledger chain; spool units as evidence after pod loss (6D.12 item 1 c) | 13 |
| FINAL inventories never printed or tabulated (6D.12 item 1 d) | 11, 13, 16 |
| `collect --spool-dir` refused inside the campaign root; stop rule 13 kept (6D.7) | 11, 12 |
| Cross-check of spool members against the final export by hashing (6D.7) | 13 |
| FINAL-safe error tail; FINAL failure: only reason/status/post_failure_checks (6D.2 b) | 16, 17 |
| No vLLM log, drain evidence or bundle content opened during FINAL; progress line from the spool listing only (6D.12 item 5) | 16, 17 |
| Spool age in a status command (6D.11 item 18) | 11 (`spool_status`), 13 (`spool-status` CLI) |
| Free-space check about 5 × the export size (6D.7, 6D.11 item 18) | 16, 17 |
| Balance-read log, missed-read floor rule, alert < 60, floor ≤ 33, ≥ 79 at creation, no auto-pay (6D.9, 6D.12 item 2, appended note) | 16, 17 |

Gaps, stated: (1) the L1 dispatch-lag test with a pull in progress (6D.12 item 1 b) and the first real server stop at qualify (6D.12 item 3) are pod steps, not code; (2) the share of requests that overlap a pull (6D.12 item 1 b) is computed later from `spool-pulls.jsonl` and the run timestamps, in the reproducibility package, not here; (3) the full main-rental day sheet (all steps C0–C13) is not part of item 18 and is not written here; (4) FINAL session logs moved under `sealed-final/` by item 3 (another plan) are covered by `admission_session_traces(..., include_sealed_final=True)` and by `SpoolWriter(session_dirs=...)`, which that plan must extend with its directory name.

**Contradictions or ambiguities found in the spec:**
- 6D.2 b applies the filtered vLLM tail "in every stage", while 6D.12 item 5 forbids opening any vLLM log during FINAL. 6D.12 governs: `mr-error.sh` prints no vLLM line for a FINAL (or mixed) campaign (Task 17).
- §6C, 6D.9 and 6D.12 item 1 a require a floor action "stop at the end of the current run", but collect has no stop-after-run switch (`outputs/safety-copy-design.md:48`), and the only stop switch proposed (with M2) was rejected along with M2 (6D.7). A SIGTERM ends the current run PARTIAL, and L5 never reruns it. Open question 1.
- 6D.11 item 18 asks for "the spool age in `status`", but stop rule 13 (`docs/decisions/2026-12-02-paper1-pilot2-run-table-draft.md:313`) forbids `paper1ctl status` on the campaign directory during collect. Resolved by a separate `spool-status` that reads only the spool directory (Task 13).
- 6D.7 states pulls every 30–60 min and a ≤ 4 h bound; 6D.12 item 1 b (governing) sets about every 2 h and ≤ about 5 h. This plan follows 6D.12.

## Open questions for the researcher

1. **Stop at the end of the current run (Task 14).** The floor action of §6C (balance floor, missed-read floor, 12 h without a pulled unit) needs collect to stop between runs; no switch exists today. Proposed: `collect` checks `<spool_dir>/STOP_AFTER_RUN` at the loop top and ends PARTIAL with `OPERATOR_STOP_AFTER_RUN`; the operator creates it with `touch` on the spool path (no campaign path in argv, so the L4 scan is not touched). **Recommended: yes.** Without it, the floor action is a SIGTERM that loses the run in progress (for FINAL, for good under L5). It adds one reason code and changes no data.
2. **Seal on a non-drained stop.** After `stop_without_drain` (L4), a failed drain, a start-up failure or `stop-owned`, requests that were in flight have no terminal event. Proposed: the seal records `requests_without_terminal` and stays `SEALED` in those modes; only a drained stop fails on it (structural defects fail in every mode). **Recommended: yes**; otherwise every L4 recovery would leave a session that blocks the export of the whole campaign.
3. **Export fail-closed on an admission defect (Task 6).** A missing seal is fixed by `stop-owned` (it seals left-over sessions); a failed or stale seal or a segment mismatch has no fix. Proposed: export refuses in all these cases and the data stay recoverable through the spool units and the C11 incident tar, for the researcher to rule on. **Recommended: refuse**, as 6D.5 asks for a visible failure; an override flag would be new procedure that the record does not name.
