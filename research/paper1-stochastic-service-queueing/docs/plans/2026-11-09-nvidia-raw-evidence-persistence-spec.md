# NVIDIA campaign raw-evidence persistence — design spec (2026-11-09)

**Status: DRAFT for researcher review. Nothing here is implemented.**
Scope is limited to the request in chat on 2026-11-09. Fixed decisions, not reopened:
Gap 1 = Option 1-A, Gap 6B = Option 6B-2. 6B-2 depends on this work: see §2.3 of
`docs/decisions/2026-11-09-paper1-gap1-gap6b-methodology-amendment.md`.

Constraints: no GPU, no merge. Any `src/paper1/` change ships in a new release (**v13**).
`outputs/releases/2026-11-02-transfer-bundle-v12/` is never modified.

Evidence below is **verified by reading code** at `dd81dd4` (plus the uncommitted step-3
working tree, which does not touch these paths), unless marked otherwise.

---

## 1. Goal

For every request that completes normally in an NVIDIA campaign run, the immutable run bundle
contains enough **raw** evidence to:

1. show the raw vLLM per-request metrics (including `mean_itl_ms` when the server emits it),
   the raw `usage` object (including `completion_tokens`), the raw `finish_reason`, and every
   client and engine timestamp together with the clock domain it was read from; and
2. rebuild, offline and from the bundle alone, the qualified request rows the campaign stored,
   **bit-for-bit**.

## 2. Corrections to the premises in the request

| Premise in the request | Finding | Evidence |
| :--- | :--- | :--- |
| "`raw_metrics` is only written to `partial-observations.json` on the interrupted branch" | **Not accurate.** On normal completion, `raw_metrics` is in every observation of `outcome["observations"]`, and `_commit_run_bundle` writes that into `raw/<run_id>/bundle.json` (`sealed-final/` for FINAL), whose SHA-256 goes to the ledger. The real gaps are elsewhere (§3). | `nvidia_runtime.py:6646, 6723, 6759` (`"raw_metrics"` in each result), `:7462-7492` (copied into `obs_entry`), `:7604` (`"observations"` in `result_dict`); `nvidia_campaign.py:1269-1286, 1304-1337` |
| "`RequestRecord` has no raw field" | True, but `RequestRecord` is the **legacy runner** model (`runner.py`). The NVIDIA campaign does not use it: it stores observation dicts and `vllm_admission.RequestRow`/joined rows. The legacy path stays out of scope (decision record §2.3). | `runner.py:149-150`; `nvidia_runtime.py:7629-7690` |

## 3. Gaps that actually block the goal

| ID | Gap | Evidence |
| :--- | :--- | :--- |
| **G1** | **Engine-side raw evidence is not in the bundle.** Admission events (engine `*_ns` timestamps and `clock_domain_id`) are read from a trace file under `logs/admission/` (or a configured path). They are used to compute `request_rows` (`W_ms`, `S_ms`, `T_ms`, `C_adm`, `Q_adm`) and then dropped. The bundle stores only the derived values. The trace file is separate from the bundle, not bound by any digest, and may be shared by several runs. | `nvidia_runtime.py:7620-7690`; `nvidia_commands.py:834-862` (`_resolve_admission_log_path`), `887-1010` (`_read_admission_events_from_disk`) |
| **G2** | **Inputs to the join are not persisted.** `AdmissionConfig` (built from runtime config and the campaign dir) and the client clock probe value change the joined rows but are not stored. The run-plan fields used as fallbacks (`run_id`, `generation_mode`, `output_max_tokens`) are only partly stored. | `nvidia_runtime.py:7624-7632`; `nvidia_commands.py:4989-5011`; `nvidia_runtime.py:4054-4115` |
| **G3** | **Raw `usage` is not persisted on the stream path.** `_final_metadata` reads `usage.prompt_tokens` and `completion_tokens` into ints. The dispatcher's result has no `"usage"` key, so the `"usage"` optional field at `:7483` is never filled on this path. | `backends/openai_stream.py:573-585`; `nvidia_runtime.py:6616-6646` |
| **G4** | **Client timestamps have no clock-domain descriptor.** The client uses `time.perf_counter_ns()`. `client_clock_domain_id` is `None` unless explicitly configured, and that field is also the switch that enables cross-clock comparisons (Gap 5), so it cannot simply be filled in. | `openai_stream.py:222-265`; `nvidia_runtime.py:4058-4065`; reconciliation report §7.3 (Gap 5) |
| **G5** | **The trace is parsed while it may still be growing.** Without a final receipt the reader parses with `allow_incomplete=True` while the collector may still be appending. A copy taken later would differ from what was parsed. | `nvidia_commands.py:917-950` |
| **G6** | **Write-once is not atomic.** `bundle.json` uses `exists()` then `write_bytes` (TOCTOU window). The `observations.json` copies are plain overwrites with no digest of their own. | `nvidia_campaign.py:1313-1316, 1369-1376` |

Observed but **out of scope** (recommended as a separate Category A item): if no event matches
the run's request-ID prefix, the reader falls back to **all non-probe events** in the trace
(`nvidia_commands.py:1000-1001`). With a shared trace, that can attach another run's events.
This design reproduces the reader's behaviour exactly, so the fallback stays visible; it does
not fix it.

## 4. Acceptance criteria

A **completed request** means an observation with `completed is True`,
`request_status == "COMPLETED"` and `transport_completed is True`.

- **AC1 — completeness.** For every completed request in a dry-run bundle:
  - `raw_metrics`: a mapping, byte-for-byte what the server's final SSE chunk carried.
  - `usage`: a mapping with the server's verbatim `prompt_tokens`, `completion_tokens` and
    `total_tokens`.
  - `finish_reason`: the key is present, with the raw value (`str` or `None`).
  - `client_send_ns`, `first_token_ns`, `completion_ns`: `int`.
  - `client_clock`: resolves to a run-level client clock descriptor (§5.3), whose `domain_id`
    is a non-empty string.
  - Engine: the bundle's admission-trace sidecar contains, for this request, the QUEUED,
    FIRST_SCHEDULED and terminal events. Each has its `*_ns` timestamp and a non-empty
    `clock_domain_id`.
- **AC2 — verbatim.** The dry-run server sends `mean_itl_ms` as each of: a valid float,
  `-5.0`, `NaN`, `true`, `null`, and absent. Each stored value equals what was sent, compared
  with `type()` and `repr()` (absent stays absent).
- **AC3 — bit-for-bit rebuild.** `reconstruct_run_evidence(bundle_dir)` runs with no
  network, no runtime config and no campaign directory, and returns rows `R`. Define
  `canon(x) = json.dumps(x, sort_keys=True, separators=(",", ":"), allow_nan=False)`. Then
  `canon(R) == canon(stored outcome["request_rows"])`. The reconstructed `admission_valid` and
  `admission_errors` also equal the stored ones. Floats are compared through `repr`
  round-tripping, so this is IEEE-754 bit equality.
- **AC4 — immutability.** `bundle.json` and every sidecar are created with
  `O_CREAT | O_EXCL | O_NOFOLLOW` and fsynced, and a second commit of the same run raises.
  `bundle.json` records each sidecar's SHA-256 and byte length. Changing one byte of any
  sidecar makes `verify_run_evidence` fail with a named error.
- **AC5 — no behaviour change on valid data.** On the dry-run fixture, `request_rows`,
  `status`, `admission_valid` and every pre-existing observation key are identical to the
  pre-change code. This is a golden comparison against the current implementation.
- **AC6 — FINAL handled the same way**, under `sealed-final/<run_id>/`. The offline verifier
  may read sealed-final only when given that path explicitly; nothing in the analysis
  pipeline gains FINAL access (guardrail 7).

## 5. Design

### 5.1 Approaches considered

1. **Embed parsed admission events in `bundle.json`.** Simple, but the events are taken
   *after* reconciliation and ID resolution, so they are not raw. Rebuilding from them would
   skip the very code whose output we want to check. Rejected as the sole record.
2. **Store only the external trace path plus a SHA-256.** The trace is shared and still
   growing, so a hash computed at read time cannot be recomputed later, and the bytes are
   not under the bundle's protection. Rejected.
3. **Capture, then parse, with digest-bound sidecars (recommended).** Read the trace and
   receipt bytes **once**, persist exactly those bytes next to the bundle, and parse them with
   one pure function, used both live and offline. The persisted evidence is by construction
   what was parsed, which closes G5. Offline rebuild runs the same production code path.

### 5.2 Components

| Unit | Responsibility | Depends on |
| :--- | :--- | :--- |
| `paper1.nvidia_commands.parse_admission_trace_bytes(trace_bytes, receipt_bytes, *, request_id_prefix, client_requests)` **(new, extracted)** | Pure function holding today's logic from `_read_admission_events_from_disk` after the file read: receipt interpretation, JSONL validation, `read_jsonl_events`, reconcile, ID resolution, probe filter (including the fallback) and renumbering. `_read_admission_events_from_disk` becomes "resolve path, read bytes once, call this". | `vllm_admission` |
| Admission hook contract (changed) | The production collector returns `(events, admission_cfg, raw_capture)`, where `raw_capture = {trace_bytes, receipt_bytes or None, source_path}`. The runtime still accepts the old 2-tuple from test hooks and records `raw_capture = None`, which makes AC1 fail for that run. | runtime |
| `BackendResult.raw_usage: Mapping[str, object] or None = None` (new optional field) | Verbatim `usage` from the final chunk. The default `None` keeps every existing constructor valid. | `backends/base.py` |
| Stream dispatcher (changed) | Adds `"usage": dict(b_res.raw_usage)` to each result, plus `"client_clock": "run"` (a reference to the run-level descriptor). Existing keys are unchanged. | `nvidia_runtime.py` |
| `paper1.nvidia_evidence` **(new module)** | `client_clock_descriptor()`: `{"source": "time.perf_counter_ns", "clock_info": time.get_clock_info("perf_counter") fields, "monotonic_info": ..., "host_boot_id": ..., "pid": ..., "domain_id": "<source>:<boot_id>:<pid>"}`. This is purely descriptive: it does **not** set `client_clock_domain_id`, so Gap 5 behaviour is unchanged. Also `write_once(path, data)` (O_EXCL, O_NOFOLLOW, fsync) and `verify_run_evidence(bundle_dir)` / `reconstruct_run_evidence(bundle_dir)`. | runtime, `vllm_admission` |
| `execute_run` (changed) | Captures the client clock descriptor once per run. Takes the hook's `raw_capture` and puts it in `result_dict` under the private key `_raw_evidence_blobs` (bytes, never JSON-serialised). Adds `result_dict["raw_evidence"]` with the JSON-able metadata: `schema_version: "paper1-nvidia-raw-evidence-v1"`, `admission_config` (`dataclasses.asdict`, tuples as lists), `client_clock_probe_value`, `client_clock`, `run_plan_fields` `{run_id, generation_mode, output_max_tokens}`, and `admission_trace_source_path`. | runtime |
| `_commit_run_bundle` (changed) | Pops `_raw_evidence_blobs`. Writes the sidecars `evidence/admission-trace.jsonl` and `evidence/admission-receipt.json` with `write_once`, **before** `bundle.json`. Adds their `{sha256, bytes}` to `raw_evidence.sidecars`. Writes `bundle.json` with `write_once`. The `observations.json` copies stay, documented as convenience copies; `bundle.json` is authoritative. | `nvidia_evidence` |

### 5.3 Clock domains

- Engine: every admission event carries `clock_domain_id` (already in the trace). It is
  preserved verbatim in the sidecar.
- Client: the run-level `client_clock` descriptor in §5.2. Whether the client and engine
  domains are comparable stays an **analysis** decision (Gap 5). The bundle only records the
  facts needed to make it, such as `perf_counter`'s implementation and the boot ID.

### 5.4 Data flow (one run)

```
SSE final chunk ──► BackendResult(raw_metrics, raw_usage, finish_reason, client ns)
                 ──► observation dict (+usage, +client_clock ref)          ─┐
admission hook ──► trace_bytes, receipt_bytes (read once)                   │
               ──► parse_admission_trace_bytes(...) ──► events             │
               ──► reconcile ► validate ► join_state ──► request_rows       │
result_dict{observations, request_rows, raw_evidence, _raw_evidence_blobs} ─┘
_commit_run_bundle: sidecars (O_EXCL) → bundle.json (O_EXCL, includes sidecar sha256s)
                    → ledger bundle_sha256
offline: verify_run_evidence(dir) → digests ok → reconstruct_run_evidence(dir)
         → same parse/reconcile/validate/join code → canon(R) == canon(stored)
```

### 5.5 Error handling

- If the hook cannot provide `raw_capture`, the run still commits (no new failure mode
  during collection). `raw_evidence.status = "RAW_CAPTURE_MISSING"` is recorded, and the
  offline verifier reports the run as non-conforming. It is never silently accepted.
- A sidecar or bundle that already exists raises `FileExistsError` (no replacement).
  Partially written sidecars from a crash are detected by the verifier through the
  digest or length mismatch.
- `NaN` in `raw_metrics` is preserved. `bundle.json` is already written with Python's default
  `allow_nan=True`. AC3 canonicalisation applies only to `request_rows`, which contain no `NaN`
  on valid data. A `NaN` there fails AC3 loudly.

### 5.6 Release

All of these files are release-tracked or become so: `backends/base.py`,
`backends/openai_stream.py`, `nvidia_runtime.py`, `nvidia_campaign.py`, `nvidia_commands.py`
and the new `nvidia_evidence.py`. So this ships in **release v13**: a new `release.json`
descriptor, new digests through the existing `scripts/sync_release_hashes.py` path, a new
transfer bundle directory, and T12 pins updated in the same approved commit. v12 stays
byte-identical. **Recommendation:** release the uncommitted step-3 Category A fixes (2A, 2B, 6A, 8A) and
this work together as one v13, rather than cutting two releases.

## 6. Out of scope

Legacy runner and `RequestRecord` raw persistence (decision record §2.3); implementing Gap 1;
any 6B code change (none is needed under 6B-2); the pilot-audit anomaly counter (it consumes
this evidence; separate task); fixing the reader fallback (§3 note); any GPU or live run.

## 7. Risks and open points

- **Sidecar size.** With a shared, growing trace, each run stores the whole trace read at
  that moment, so total storage grows quadratically with the number of runs per trace.
  The dry-run measures bytes per run. If that is too large, per-run trace files (already
  supported by `_resolve_admission_log_path`'s `{run_id}.jsonl` candidate) are the remedy.
  That is a runtime-config change and needs its own approval.
- **Determinism of the join.** AC3 assumes `reconcile`, `validate` and `join_state` are
  deterministic given identical inputs. Any hidden dependence (set ordering, wall clock) will
  surface as an AC3 failure, which is the intended detection.
- **Hook signature change.** Test hooks returning a 2-tuple keep working (§5.2), but those
  runs are non-conforming by design.
