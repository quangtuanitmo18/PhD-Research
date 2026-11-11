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

> **Update 2026-11-11 (researcher approval in chat).** Fixed in v13 as a follow-up to I-1: once
> the reader resolves the running server's trace (one file per Condition C start, holding several
> runs), the fallback became reachable in production. With a request-ID prefix and no matching
> event the parser now raises `no matching Condition C admission events ...`. The pre-v13 golden
> case `fallback_all_non_probe_events` is kept unchanged as history and replayed as an intended
> deviation.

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

---

## 8. Addendum A (2026-11-10): persist the generated output text

**Status: Option A APPROVED by the researcher in chat on 2026-11-10 (Option B rejected for
v13). Nothing here is implemented yet. Open points 2–4 of §8.8 remain open. The plan
(`2026-11-09-nvidia-raw-evidence-persistence-plan.md`) is extended in a separate, reviewed step
before any code changes.**

Trigger: the workload design `docs/specs/2026-11-09-paper1-workload-dataset-design.md`,
section "Text degeneration", item 1, makes "the generated text of every request is persisted
(compressed, SHA-256)" a prerequisite of bundle v13. §1–§7 above do not cover it.

Evidence labels: **[code]** = verified by reading code at commit `7fabfdf` (line numbers drift);
**[vLLM]** = verified by reading vLLM source at tag `v0.25.0` (commit
`702f4814fe54fabff350d43cb753ae3e47c0c276`, the engine version pinned in
`configs/nvidia-campaign-v2-*.toml`); **[inferred]** = not verified by running or reading.

### 8.1 Goal

For every measurement-phase request of an NVIDIA campaign run (every entry of
`outcome["observations"]`: completed, failed, timed out, cancelled; NATURAL_EOS and
FIXED_LENGTH; COMPLETE, FAILED and PARTIAL runs; `raw/` and `sealed-final/`), the immutable
run bundle contains the generated text exactly as the client assembled it from the stream,
compressed, with a SHA-256 per request and a digest of the file, bound into `bundle.json` like
the admission sidecars (§5.2). The text must be readable offline from the bundle alone.

Out of scope: warmup requests (they are not observations; see §8.8), any change to the request
payload (Option A keeps the wire format byte-identical), the degeneration detector itself.

### 8.2 Verified current state (the gap)

| Finding | Evidence |
| :--- | :--- |
| The backend already builds the text for **every** outcome: `content_parts` collects each non-empty `choices[].delta.content`; `content="".join(content_parts)` on success and in `_failure_result`, which is used for cancellation, other exceptions, missing usage and length violations. A stream cut after k deltas keeps the first k deltas. | [code] `backends/openai_stream.py:224, 252-260, 262-296, 300-350, 351-353, 546-576` |
| The NVIDIA campaign uses this backend on the HTTP SSE path. | [code] `nvidia_commands.py:1494-1499, 1760-1765, 1820-1825, 1989-1994, 5082-5086` (`use_http_sse=True`) |
| The stream dispatcher drops the text: `common_fields` has no `content` key. | [code] `nvidia_runtime.py:6629, 6670-6706` |
| Even if a key were added, `execute_run` copies only a fixed whitelist of fields into `obs_entry`, so it would not reach `bundle.json`. | [code] `nvidia_runtime.py:7516-7558` |
| The duck-typed `send_streaming_request` branch has no producer in `src/` (grep finds no definition); it is used only by test doubles. | [code] `nvidia_runtime.py:6748-6830` |
| `_raw_evidence_blobs` exists only when the admission hook returned a well-formed `raw_capture`; PARTIAL early returns carry `observations` but no `raw_evidence`. Every returned outcome, PARTIAL included, goes through `_commit_run_bundle`. | [code] `nvidia_runtime.py:7736-7792`, PARTIAL returns near `:7034-7060, 7117-7141, 7162-7186`; `nvidia_campaign.py:1269` |
| `_commit_run_bundle` still drops `_raw_evidence_blobs` (plan Task 6 pending). | [code] `nvidia_campaign.py:1326` |

"Exactly as received" therefore means: the concatenation, in arrival order, of the
`delta.content` strings after the client's SSE line decoding and JSON parsing. Two limits follow:

1. The SSE reader decodes each line with `errors="replace"` (`openai_stream.py:407`). Invalid
   UTF-8 on the wire would already be U+FFFD in the text. Wire bytes are not kept. [code]
2. The client does not send `skip_special_tokens`, so vLLM's default `True` applies
   ([vLLM] `vllm/entrypoints/openai/chat_completion/protocol.py:258`; [code] no
   `skip_special_tokens` in `src/paper1/` or `configs/`). Special tokens are absent from the
   text. In FIXED_LENGTH runs (`ignore_eos=True`) tokens generated after `<|im_end|>` may be
   special tokens, so re-tokenizing the text need not give back N tokens. [inferred for the
   effect; default verified]

### 8.3 Approaches considered

1. **Add the text to each observation in `bundle.json`.** Uncompressed. It would also land in
   both `observations.json` convenience copies (`nvidia_campaign.py:1376-1385`), so it would be
   stored three times. Rejected.
2. **One file per request.** About 548k small files, each with its own digest entry. Rejected.
3. **One compressed JSONL sidecar per run, written once before `bundle.json` and bound by
   digest (recommended).** Same pattern and same primitives as the admission sidecars (§5.2).

### 8.4 Design (Option A: text only, wire format unchanged)

| Unit | Change |
| :--- | :--- |
| `backends/openai_stream.py`, `backends/base.py` | **None.** `BackendResult.content` already holds the text on every path. |
| Stream dispatcher (`nvidia_runtime.py`, `common_fields`) | Adds the private key `"_output_text": b_res.content` (a `str`, possibly `""`). Every return branch spreads `common_fields`, so the key is present for every outcome. The test-only `send_streaming_request` branch adds it only if `getattr(res, "content", None)` is a `str`. |
| `execute_run` observation loop | Pops `_output_text` from `resp` (it is not in the whitelist, so it never enters `obs_entry`, `bundle.json` or `observations.json`). Appends one record per `obs_entry` to a run-level list. If the key is missing, the record has `capture: "ABSENT"` and `output_text: null`. |
| `paper1.nvidia_raw_evidence` (new pure functions) | `encode_output_text_sidecar(records) -> (gz_bytes, meta)` and `decode_output_text_sidecar(gz_bytes) -> records`. No I/O. Written to disk only through the existing `write_once`. |
| `execute_run` returns | **Every** return that carries `observations` (the final return and the three PARTIAL early returns) adds the blob to `_raw_evidence_blobs` under the bare key `output-text.jsonl.gz` (as Task 6 keys the admission blobs) and the metadata to `raw_evidence["output_text"]`. This no longer depends on the admission capture: `_raw_evidence_blobs` and `raw_evidence` are created when either is present. |
| `_commit_run_bundle` (plan Task 6; extended by Task 7C) | Writes `evidence/output-text.jsonl.gz` with `write_once` **before** `bundle.json`, together with the admission sidecars but independent of their `CAPTURED` condition, and adds `{sha256, bytes}` to `raw_evidence.sidecars`. The `runs/<run_id>/` convenience copy does **not** get the text. |
| `verify_run_evidence` / new `load_output_texts(bundle_dir)` (plan Task 7; extended by Task 7C) | Checks the sidecar digest, decompresses, checks `uncompressed_sha256`, `record_count`, every per-record SHA-256, and that the set of `(request_index, request_id)` equals the observations in `bundle.json`. `load_output_texts` returns `{request_id: text}` only after that check passes. Same FINAL rule as AC6: it reads `sealed-final/` only when given that path explicitly. |

**Record format** (one line per observation, sorted by `request_index`, then `request_id`):

```json
{"capture":"STREAM_CONTENT","finish_reason":"length","generation_mode":"NATURAL_EOS",
 "output_text":"...","output_text_sha256":"<hex>","output_text_utf8_bytes":1234,
 "output_tokens_actual":512,"request_id":"...","request_index":17,"request_status":"COMPLETED"}
```

- `capture`: `STREAM_CONTENT` (text from the backend, possibly `""`) or `ABSENT` (no text
  available; `output_text`, `output_text_sha256` and `output_text_utf8_bytes` are `null`).
- Line serialisation:
  `json.dumps(rec, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False)`
  plus `"\n"`. `ensure_ascii=True` keeps any lone surrogate round-trippable and the file pure
  ASCII; the size cost of escaping non-English text is mostly removed by compression.
- `output_text_sha256 = sha256(output_text.encode("utf-8", "surrogatepass"))`, and
  `output_text_utf8_bytes` is the length of those bytes.
- `request_status`, `finish_reason`, `generation_mode` and `output_tokens_actual` are copied
  from the observation so the file can be read on its own. The observation in `bundle.json`
  stays the authority; the verifier checks that they agree.

**Compression:** gzip from the standard library, `gzip.compress(data, compresslevel=9, mtime=0)`
(no file name, no timestamp in the header). Zstandard is only in the standard library from
Python 3.14 and the project runs on 3.11–3.12; xz gave about 25 % smaller files in the
stand-in measurement of §8.6, which does not matter at this size. The gzip bytes are
deterministic for one zlib build only, so the verifier never recompresses. It checks the
compressed digest (integrity of the stored file) and `uncompressed_sha256` (content).

**Metadata** in `raw_evidence["output_text"]`:
`{schema_version: "paper1-nvidia-output-text-v1", path: "evidence/output-text.jsonl.gz",
compression: "gzip-9-mtime0", record_count, absent_count, uncompressed_sha256,
uncompressed_bytes, status}` with `status` = `CAPTURED` (no `ABSENT` record),
`PARTIAL_CAPTURE` (at least one `ABSENT`), or `MISSING` (no sidecar: non-conforming).

**Write-once and crash behaviour:** identical to §5.5. An existing sidecar raises
`FileExistsError`; a torn sidecar from a crash fails the digest or length check. If
`execute_run` raises instead of returning (for example `BudgetExceededError` or
`ConnectionError` reaching `nvidia_campaign.py:1235-1262`), no outcome exists and the texts held
in memory are lost, exactly like the observations themselves. This is reported, not fixed here.

**Hot path:** nothing new runs while requests are in flight. The text was already accumulated;
the only change is that a reference to it is kept until the run ends. Encoding and compression
run in `_commit_run_bundle`, after the run's measurement window. Peak memory per run is a few
tens of MB at most (§8.6). [inferred]

### 8.5 Acceptance criteria (testable on the dry-run harness, no GPU)

- **OT1 — one record per observation.** For every bundle produced by the dry-run harness
  (COMPLETE, FAILED, PARTIAL; `raw/` and `sealed-final/`), the multiset of
  `(request_index, request_id)` in `evidence/output-text.jsonl.gz` equals the one in
  `outcome["observations"]`, and lines are sorted as specified.
- **OT2 — exact text.** The dry-run server streams scripted deltas: ASCII, multi-byte UTF-8
  (Cyrillic, CJK, emoji), `"\n"`, `"\t"`, a JSON-escaped lone surrogate `"\ud800"`, and an empty
  `content`. For each request, `output_text == "".join(non-empty sent deltas)` (compared with
  `==` and `repr`), and `output_text_sha256` matches the formula in §8.4.
- **OT3 — failed and partial streams.** The server cuts the stream after k deltas by closing the
  connection, exceeding the client timeout, and returning an error status before any delta; the
  client also cancels a request mid-stream. Each record has the observed non-COMPLETED
  `request_status` and `output_text` equal to the first k deltas (`""` when k = 0), with
  `capture == "STREAM_CONTENT"`.
- **OT4 — both generation modes.** FIXED_LENGTH and NATURAL_EOS runs both produce complete
  sidecars; FIXED_LENGTH records have `finish_reason == "length"` as served.
- **OT5 — binding and immutability.** The sidecar is created with `write_once` before
  `bundle.json`; `bundle.json` lists its `sha256` and `bytes`; a second commit raises
  `FileExistsError`. Flipping one byte of the compressed file makes `verify_run_evidence` fail
  with the generic `SIDECAR_DIGEST_MISMATCH:output-text.jsonl.gz` (plan Task 7; no separate
  code). Changing one character of a text and
  recompressing (with the sidecar digest updated to match) still fails with
  `OUTPUT_TEXT_RECORD_DIGEST_MISMATCH` and `OUTPUT_TEXT_CONTENT_DIGEST_MISMATCH`.
- **OT6 — independence from admission capture.** A run whose admission hook returns the legacy
  2-tuple (`RAW_CAPTURE_MISSING`) still gets the output-text sidecar with `status: CAPTURED`.
- **OT7 — no change on the wire or in the analysis inputs.** No file under
  `src/paper1/backends/` changes for this addendum (`git diff 7fabfdf..HEAD -- src/paper1/backends/`
  is empty), so the request bodies are unchanged. AC5 holds: `request_rows`, `status`,
  `admission_valid`, every pre-existing observation key, and the content of both
  `observations.json` copies are identical to the golden; `bundle.json` differs only by the
  `raw_evidence.output_text` block and the new `raw_evidence.sidecars` entry.
- **OT8 — offline read.** `load_output_texts(bundle_dir)` works with no network, runtime config
  or campaign directory, returns exactly the texts of OT2/OT3, and raises on any OT5 corruption.
  Like AC6, it reads only the directory it is given and never globs sibling or FINAL
  directories, so a `sealed-final/` bundle is read only when its path is passed explicitly.

### 8.6 Storage estimate (Option A)

**Completions.** Counted from `configs/nvidia-campaign-v2-main.toml` (2,000 per ORDINARY run,
10,000 per TAIL run, including SELECTION seeds of cells with `selection_sampling_class = "TAIL"`)
plus the MIX2 proposal of the workload design (16 runs: 3 × 10,000 + 13 × 2,000):

| Group | Completions | Sum of caps M (tokens) |
| :--- | ---: | ---: |
| FIXED_LENGTH (E1, E2) | 132,000 | 38.5 M |
| NATURAL_EOS, fixed-cap cells (E1, E2, E5) | 156,000 | 43.9 M |
| NATURAL_EOS, MIX1 open-loop cells (E3, E4, E5, OPEN-DEV), mean cap 232 | 204,000 | 47.3 M |
| MIX2 proposal, mean cap 232 | 56,000 | 13.0 M |
| **Total** | **548,000** | **142.7 M** |

The 492k + 56k total matches the workload design. MIX caps are the equal-weight mean of the four
marks (32, 128, 256, 512).

**Assumptions** (all [inferred] unless stated):

- Tokens per completion: FIXED_LENGTH is exactly M. For NATURAL_EOS, the mean N/M is 0.4 (low),
  0.7 (mid) or 1.0 (all cap-hit, an upper bound). Real-prompt N is not yet measured.
- Failed or cancelled attempts: up to the 10 % extra attempt budget
  (`ordinary_attempt_budget = 2200`, `tail_attempt_budget = 11000`), added at full M in the
  upper bound only.
- Bytes per token: 3.5–4.5 UTF-8 bytes for English output of the Qwen2.5 tokenizer. Not measured
  here: `.venv` has no tokenizer library.
- Compression: gzip-9 ratio 2.5–4.0. Measured on a stand-in, not on LLM output: non-overlapping
  slices of the repo's English Markdown docs packed in the record format above gave 2.95–3.5×
  for gzip-9 and 3.8–4.3× for xz-9, about 60–70 compressed bytes of per-record overhead (mostly
  the hex SHA-256), and 43× for a repeated phrase (a degenerate loop compresses very well).

| Scenario | Output tokens | Raw text | Records, uncompressed | Sidecars, gzip |
| :--- | ---: | ---: | ---: | ---: |
| Low (N/M = 0.4, 3.5 B/token, ratio 4.0) | 80 M | 0.28 GB | ~0.42 GB | **~0.11 GB** |
| Mid (N/M = 0.7, 4.0 B/token, ratio 3.0) | 111 M | 0.45 GB | ~0.58 GB | **~0.19 GB** |
| Upper (N = M, +10 % failed attempts, 4.5 B/token, ratio 2.5) | 157 M | 0.71 GB | ~0.86 GB | **~0.32 GB** |

**Range: about 0.1–0.35 GB of compressed sidecars for the whole campaign**, against
`persistent_volume_gb = 200`. The largest single sidecar is a TAIL MIX run (≤ 11,000 attempts ×
≤ 512 tokens; mean cap 232) or P06 FIXED_LENGTH (2,000 × 1,024 tokens): ≤ 10–25 MB raw and a few
MB compressed. The pilot's first run measures the real ratio and bytes per token and reports
them; if they fall outside these ranges, the estimate is updated, not the design.

### 8.7 Option B: generated token IDs as well (researcher decision)

**What vLLM 0.25.0 offers [vLLM]:**

- `ChatCompletionRequest.return_token_ids: bool | None = None`. Its description: in streaming
  mode `prompt_token_ids` is included only in the first chunk, and `token_ids` holds the
  per-chunk delta tokens. (`vllm/entrypoints/openai/chat_completion/protocol.py:378-386`)
- `ChatCompletionResponseStreamChoice.token_ids` and `ChatCompletionStreamResponse.prompt_token_ids`
  carry them (`protocol.py:140-166`). The serving code fills `token_ids` with
  `as_list(output.token_ids)` on every delta and on the final chunk when the flag is set, and
  `prompt_token_ids` on the first (role) chunk
  (`vllm/entrypoints/openai/chat_completion/serving.py:502-515, 666-712`).
- **Sampling is not changed:** `to_sampling_params` (`protocol.py:588-699`) does not pass
  `return_token_ids` to `SamplingParams`; the flag appears only in the response building and in
  `build_tok_params`, where it affects prompt detokenization only when `echo` is set
  (`protocol.py:555`). It does not require `logprobs`, so there are no logprob side effects.
  `repetition_detection` (`protocol.py:450-458`), which would stop degenerate outputs early,
  defaults to `None` and must stay unset.

**Effects on the stream (verified from the code paths; magnitudes [inferred]):**

1. The first (role) chunk carries the whole `prompt_token_ids` list. It is emitted on the first
   engine output, before the first content chunk (`serving.py:479-527`). At L = 4096 (bin up to
   5,461) that is about 25–35 KB of JSON to serialise, send and parse before the client sees the
   first content delta. This adds a small, **L-dependent** delay to the client-side
   first-token timestamp (`client_first_token_ns`), likely well under 1 ms at localhost, but not
   measured. Engine-side timestamps (`raw_metrics`, admission trace) are produced in the engine
   and are not affected [inferred].
2. Chunks are sent even when the detokenizer holds text back (`delta_message is None`;
   `serving.py:630-639`). Those chunks have empty `content`, so the meaning of
   `client_first_token_ns` (first non-empty content, `openai_stream.py:256-259`) is unchanged,
   but the number of chunks and the per-token JSON size grow slightly (about 15–20 bytes per
   chunk).
3. The client must change: `extra_body["return_token_ids"] = True` in `_create_stream`
   (`openai_stream.py:427-461`), and `_parse_sse_chunk_dict` (`:64-107`), which today keeps only
   `delta`, `finish_reason` and `index`, must also keep `choices[].token_ids` and the first
   chunk's `prompt_token_ids`. `BackendResult` gains `output_token_ids`.

So Option B is a **change to the measured request and stream**, not only to what is stored. It
should be treated like a Category B measurement-protocol change: a decision record, and a pilot
A/B check (same cell, flag on and off) of client TTFT and inter-chunk times before it is used in
any run whose timings enter the analysis.

**What B buys:** the degeneration detector can use the exact generated token sequence instead of
re-tokenizing text. Re-tokenization can differ from the generated sequence (non-canonical BPE
splits; special tokens dropped by `skip_special_tokens`, §8.2), and `len(token_ids)` can be
checked against `usage.completion_tokens`. The prompt list also allows checking the server's
prompt tokenization against L; store only its SHA-256 and length, not the list.

**Storage (Option B, in addition to A):** same 80–157 M output tokens. As JSON int lists (Qwen
vocabulary IDs up to 6 digits): about 6–7 bytes per token raw, so 0.5–1.1 GB; with gzip at an
assumed 2–2.5× ratio, **about 0.2–0.55 GB** compressed. The prompt digest and length add about
40 MB. So A + B is about 0.3–0.9 GB in total. [inferred; no tokenizer available to measure]

| | Option A (text only) | Option B (text + token IDs) |
| :--- | :--- | :--- |
| Wire format | unchanged (OT7) | changed; needs decision record and pilot A/B |
| Client TTFT | unaffected | small L-dependent increase, unmeasured |
| Code touched | runtime, campaign, `nvidia_raw_evidence` | also `backends/openai_stream.py`, `backends/base.py`, dry-run server |
| Detector input | re-tokenized text (approximation) | exact generated tokens |
| Size (compressed) | ~0.1–0.35 GB | ~0.3–0.9 GB |

**Recommendation: Option A for v13.** It meets item 1 of "Text degeneration" with no effect on
what is measured. The detector is already pre-registered on re-tokenized text, and the 4-gram
repetition share at a 0.50 threshold is unlikely to depend on rare non-canonical splits
[inferred]. If the researcher wants that assumption checked, the cheaper path is a one-off
engineering probe outside the measured runs (the same prompts sent once with
`return_token_ids` on, comparing re-tokenized text with the returned IDs) rather than turning
the flag on in every run. That probe is a GPU action and needs its own approval.

### 8.8 Open points for the researcher

1. ~~Option A or B~~ (§8.7). **Resolved 2026-11-10: Option A** (researcher, in chat). The
   request payload stays byte-identical (OT7); `return_token_ids` is not used in v13.
2. **Warmup requests** (200–400 per run, about 40–90k in total; `nvidia_runtime.py:5949-6050`
   also discards their text). Recommended: exclude; they are not observations and are not
   analysed. Including them would add a second sidecar per run and roughly 10–15 % to §8.6.
3. **Detector scope (observation on the workload design, not changed here).** The detector
   requires `finish_reason == "length"`, which is true for every FIXED_LENGTH request
   (`ignore_eos`). The design probably means NATURAL_EOS only; this should be stated in the
   design before the detector is frozen.
4. **`partial-observations.json`** is still written by a plain overwrite
   (`nvidia_runtime.py:6570-6581`). The output-text sidecar of a PARTIAL run is protected through
   `bundle.json` as described above, but that file itself is outside v13's write-once scope
   (existing behaviour, not changed here).

### 8.9 Plan impact

Implemented by plan Tasks 7A (codec), 7B (runtime capture and dry-run harness) and 7C (commit
and offline verification), added on 2026-11-10 after Task 7 and before Task 8. Tasks 1–6 were
already committed when the addendum was approved, so they are not reopened. Release impact is
unchanged from §5.6 (v13); `nvidia_raw_evidence.py` is already planned for the release source
list.

---

## Addendum 2026-11-11: per-run trace segments (researcher approval in chat: "Duyệt, làm luôn")

**Problem.** Since I-1, the lifecycle manager gives each Condition C server start one trace file,
and `collect` keeps one server per model across runs (`switch_model` is a no-op for the same
model). Each run's capture read and parsed the whole, growing file and stored it as its
`admission-trace.jsonl` sidecar. Sidecar storage and parse time are therefore quadratic in the
number of runs. Pilot (30 runs, about 6.9k attempts) is unaffected in practice. Dev (135 runs,
about 350k attempts) and main (186 runs, about 540k) would store tens of GB and reparse
hundreds of MB per run.

**Decision.** The capture becomes the run's own segment of the trace. The vLLM-side writer is
unchanged, so B/C overhead qualification and the methodology are unaffected, and no server is
restarted.

1. **Mark.** At the start of `execute_run`, after warm-up and drain and before the first
   measurement request, the admission hook records the run's segment start:
   - `byte_offset`: the end of the last complete line;
   - `first_event_seq`: the `event_seq` of the next line, i.e. last complete line's
     `event_seq` + 1, or 0 for an empty file;
   - the resolved trace path.
2. **Capture.** The capture reads the trace from `byte_offset` to EOF, exactly once.
   - The on-disk checks are unchanged: symlinks, abort marker, and a full-file
     `verify_collector_trace` when the receipt is final.
   - The capture fails when the trace path at capture differs from the marked path (the run
     would span two server starts) or the byte before `byte_offset` is not `\n`.
   - Without a mark, for example for injected hooks, the whole file is read as before.
3. **Parse.** `parse_admission_trace_bytes(..., first_event_seq=s0)` checks `event_seq`
   contiguity from `s0`.
   - `s0 = 0` is byte-for-byte the previous behaviour.
   - With `s0 > 0` and a final receipt, the segment check
     `verify_collector_trace_segment_bytes` requires receipt success, a terminated last line
     and `s0 + lines == persisted_count`.
   - The receipt's SHA-256 covers the whole file, so it is checked on disk at capture
     (point 2), not on the segment.
4. **Evidence.** A CAPTURED `raw_evidence` adds `admission_trace_segment` =
   `{"byte_offset", "first_event_seq"}`, or `null` when the whole file was read. The
   `admission-trace.jsonl` sidecar holds exactly the segment bytes that were parsed. The
   offline rebuild passes `first_event_seq` from this field, so live and replay stay identical
   (AC4).
5. **Integrity chain, and its limit.**
   - **What is anchored.** The final trace file of each server start stays in
     `logs/admission/`, and its receipt SHA-256 covers that file. For any run, the sidecar
     must equal `trace[byte_offset : byte_offset + len(sidecar)]`.
   - **What is weaker.** Offline, inside a bundle, a segment is bound only by the bundle's
     sidecar digests and the receipt's `persisted_count`. The receipt SHA cannot be checked
     on a segment. Before this change it could be, but only for runs captured after a final
     receipt; in `collect` almost every run is captured while the receipt is `IN_PROGRESS`.
   - **Not implemented in v13.** An export-time check that ties every segment to the
     receipt-verified full trace is a follow-up.
6. **Mark source.** A mark records whether its path is the running server's own trace
   (lifecycle manager, `live_server: true`).
   - Only then does a different path at capture mean the run spanned two server starts,
     and the capture fails.
   - A name-resolved mark on another file means the whole file is read. Example: a per-run
     `{run_id}.jsonl` that did not exist yet at mark time.
   - A new mark first drops any stale mark of the same run, left by an early return. A
     failing mark is recorded as `raw_evidence.admission_trace_segment_mark_error`, and the
     whole file is read.

Storage and parse time become linear in the run's own events. Raw-evidence schema stays `paper1-nvidia-raw-evidence-v1` (unreleased; additive key).
