<!-- Produced read-only by a subagent at 3fc7548 (branch feature/paper1-v4-run-limits) on 2026-12-04. No code, config or data was changed. Pilot-2 data was read for counts, sizes and field names only; no prompt or output text was printed; no FINAL or sealed-final data was read. -->

# PB1: what the export keeps for a dynamic-sharing model (Paper B), and does it survive FINAL scale

## Verdict

- **Kept (measured on pilot 2).** Every item asked for is written on the pod and included in the export:
  - admission events with `running_ids` / `waiting_ids`;
  - client send, first-token and completion times;
  - token counts and prompt ids;
  - output text;
  - vLLM server logs and the KV-sampler log.
- **Nothing was dropped in pilot 2.**
  - 19 030 of 19 030 requests have all of: the three engine events, the client times, the token counts, a prompt id, and the output text (`STREAM_CONTENT`).
  - All 26 per-run admission segments are byte-equal to their slice of the session trace, and their digests match the bundle.
- **FINAL runs use the same writers and the same export.** Their bundles go to `sealed-final/<run_id>/`, and the archive includes `sealed-final/`. There is no size cap, rotation or sampling on the export or copy path.
- **What is not kept, or kept in a capped or weak form:**
  1. **Per-SSE-chunk receive times are not recorded.** Confirmed: no.
  2. **No per-scheduler-step records.** There are no step timestamps, no tokens scheduled per request per step, and no prefill/decode phase. Batch membership is known only at join and leave events.
  3. **Session admission traces never get a final receipt.** In pilot 2 all 33 of 33 receipts are the initial `IN_PROGRESS`, `captured_count 0` snapshot, with no SHA. The per-run `admission-receipt.json` copies that stale snapshot.
  4. **vLLM logs are capped at 20 MiB per server start, and nothing checks for it.** A single main-campaign server session longer than about 23–38 h truncates.
  5. **KV samples are 1 Hz and stamped in wall-clock ns.** They have no monotonic stamp, so they cannot be joined exactly to the engine and client times.
  6. **Some FINAL-derived data sits outside `sealed-final/`.** This is a seal problem, not a retention problem:
     - the full FINAL `observations.json` is mirrored to `runs/<run_id>/`;
     - the session admission and vLLM logs and `logs/kv-sampler/<FINAL run>.jsonl` are under `logs/`.
- **Storage is not a constraint.**
  - The collect output is about 24.5 KB per completion at the pilot-2 mix, and about 30 KB per completion at the ρ 0.92 rates.
  - That projects to about 8.4 GB for the whole campaign (10.3 GB at the high rate), 6.3–7.7 GB of it FINAL.
  - With the uncompressed export tar staged on the same disk, the peak is about 21 GB. The pod disk is 200 GB.

Tags used below:

- **[M]** verified by measuring, on the real pilot-2 export.
- **[R]** verified by reading the code at 3fc7548.
- **[I]** inferred.

Paths are relative to `research/paper1-stochastic-service-queueing/` unless they start with `~`.

## Pilot-2 export used

- Location: `~/paper1-results/nvidia-campaign-v4-pilot-pilot2/`.
- Archive: `export-001/nvidia-campaign-v4-pilot.tar`, 640 890 880 bytes, 655 members. It was extracted by the post step into `analysis-extract-001/`.
- The tar member listing matches the extract by directory: same file counts and byte sums. **[M]**
- 26 runs (TRAIN and SELECTION only), 19 030 attempts, 19 030 completed. **[M]**

## 1. Item table

| Item | Written on the pod (path pattern; writer) | In the export? | In pilot-2's export (measured) | FINAL runs: same path? |
|---|---|---|---|---|
| **Admission events, session trace** (`event_kind`, `monotonic_ns`, `running_ids`, `waiting_ids`, `preempted_ids`, `native_*_ns`, `engine_request_id`, `external_request_id`, `event_seq`) | `logs/admission/admission-{model}-c[-N].jsonl`, one file per Condition C server start. Path: `src/paper1/nvidia_runtime.py:3587-3612`; env `PAPER1_ADMISSION_LOG_PATH` at `:4150-4162`. Rows: `src/paper1/vllm_admission.py:574-595` (`_serialize_event_bytes`); writer thread `:1198-1270`. Hooks: `record_schedule_decision` `:2180`, `record_natural_completions` `:2272`, `record_preempted_request` `:2234`, wired into the vLLM scheduler by `experiments/patches/vllm-0.25.0-admission.patch:20-60,140-160`. **[R]** | Yes. `logs` is in `_ALLOWED_EXPORT_SUBDIRS` (`src/paper1/nvidia_campaign.py:2063-2070`), and every file under it is walked and packed (`:2856-2931`, `tf.add` at `:3079`). **[R]** | 33 traces, 99 files with receipts and markers, 204 483 228 B. Collect sessions: `admission-main7b-c-16.jsonl` (55 042 269 B, 29 670 events), `-c-17` (80 522 936 B, 30 660), `admission-external3b-c-16` (8 448 878 B, 4 560). Each has `event_seq` contiguous from 0 with no gaps, exactly QUEUED, FIRST_SCHEDULED and COMPLETED per request, max running 16 and max waiting 42. No PREEMPTED events occurred. These session logs include about 100 warm-up requests per run. **[M]** | Same file. A session trace is per server start, not per split, so FINAL runs' events go to `logs/admission/` **outside** `sealed-final/`. **[R]** |
| **Admission events, per-run segment** (same rows, only the run's measured requests) | `<raw\|sealed-final>/<run_id>/evidence/admission-trace.jsonl` plus `admission-receipt.json`. Segment mark and read: `src/paper1/nvidia_commands.py:1742-1820` (`_make_production_admission_collector`), `:1821-1910` (`_read_admission_capture`), `:1940-1975` (`_trace_segment_start`). Recorded at `src/paper1/nvidia_runtime.py:5270-5281`; written once at `src/paper1/nvidia_campaign.py:504-518`. **[R]** | Yes (`raw`, `sealed-final`: `nvidia_campaign.py:2063-2070`). The export refuses a COMPLETE run without its bundle and checks the bundle digest against the ledger (`:2791-2803`). **[R]** | 26 of 26 runs, 57 090 events = 3 × 19 030, 132 950 555 B. 26 of 26 segments are byte-equal to `session[byte_offset : byte_offset+len]` and to the `sidecars` SHA-256 in `bundle.json`. **[M]** | Yes: `sealed-final/<run_id>/evidence/` (`nvidia_campaign.py:1984-1987`). **[R]** |
| **Client send / first-token / completion times** (`client_send_ns`, `first_token_ns`, `completion_ns`, `send_start_ns`, `arrival_s`, `scheduled_offset_s`) | Stamped in `src/paper1/backends/openai_stream.py:231-270` (`perf_counter_ns` at send, at the first content chunk, at stream end). Persisted in `observations.json` and in `bundle.json` `outcome.observations` (`src/paper1/nvidia_campaign.py:520-582`). **[R]** | Yes. | 19 030 of 19 030 observations have all three as int. Clock label `paper1-host-monotonic` equals the admission `clock_domain_id`. **[M]** | Yes: `sealed-final/<run_id>/observations.json` and `bundle.json`. **Also mirrored to `runs/<run_id>/observations.json`** (`nvidia_campaign.py:568-582,1987`), which is outside the seal. **[R]** |
| **Input/output token counts** (`input_tokens`, `prompt_tokens`, `output_tokens`, `output_tokens_actual`, `usage.{prompt,completion,total}_tokens`, `raw_metrics`) | Same writers as the row above. `raw_metrics` holds the server's final-chunk metrics: `generation_time_ms`, `mean_itl_ms`, `queue_time_ms`, `time_to_first_token_ms`, `tokens_per_second`. **[R]** | Yes. | 19 030 of 19 030 present. **[M]** | Same as above. **[R]** |
| **Prompt ids** | `observations[].prompt_id`. The workload inventories (ids and token counts, no text) are exported only after their digests chain to the freeze (`nvidia_campaign.py:2079-2088,2955-3000`). Prompt text is not exported by design; it lives in the pinned release assets. **[R]** | Yes. | 19 030 of 19 030 have a `prompt_id`. `workload/` has 3 files, 9 606 485 B. **[M]** | Same. **[R]** |
| **Output text** | `<raw\|sealed-final>/<run_id>/evidence/output-text.jsonl.gz`, one record per observation. Fields: `capture`, `output_text`, `output_text_sha256`, `output_text_utf8_bytes`, `output_tokens_actual`, `request_id`, `request_index`, `request_status`, `finish_reason`, `generation_mode`. Built at `src/paper1/nvidia_raw_evidence.py:65-119` and `src/paper1/nvidia_runtime.py:5284-5333`; written at `nvidia_campaign.py:510-518`. **[R]** | Yes. | 26 files, 20 183 996 B, 19 030 records, all `STREAM_CONTENT`, none `ABSENT`. Text was not printed. **[M]** | Yes (`sealed-final/<run_id>/evidence/`). The `runs/` mirror does not get the text (`nvidia_campaign.py:502-503`). **[R]** |
| **vLLM server logs** | `logs/vllm/{model}-{A\|B\|C}-{UTC}-{hex}.log`, one per server start, piped through `_pump_capped_log` (`src/paper1/nvidia_runtime.py:3994-4012`; cap at `:2397-2421`). Also `logs/vllm/startup-events.jsonl` (`:2437-2441`). **[R]** | Yes (`logs`). | 76 files, 7 873 399 B. Collect sessions: `main7b-C-20261204T020755Z` 2 204 179 B (9 890 POST lines, 10 987 `/metrics` lines, 1 434 stats lines), `main7b-C-20261204T062618Z` 2 106 451 B, `external3b-C-20261204T060741Z` 258 392 B. No truncation marker. 75 startup events. **[M]** | Same files, under `logs/`, outside the seal. **[R]** |
| **KV-cache sampler log** (`t_unix_ns`, `kv_cache_usage_perc`, `running`, `waiting`) | `logs/kv-sampler/<run_id>.jsonl` (`.attempt<k>.jsonl` on a rerun). Writer: `src/paper1/nvidia_commands.py:8332-8394` (`run_kv_sampler`, 1 Hz). Launcher: `:8402-8462` (`KvSampledBackend`); wiring `:7697-7703`. Off for stage `OPEN-DEV-NOSAMPLER` (`src/paper1/nvidia_contract.py:1066`). **[R]** | Yes (`logs`). | 25 files (the NOSAMPLER run has none, as designed), 4 098 709 B, 21 422 samples, all `ok` (no scrape errors, no missing KV metric). **[M]** | A FINAL run's sampler file is `logs/kv-sampler/<FINAL run_id>.jsonl`, outside the seal. **[R]** |
| Run bundle, timings, warm-up and drain (context) | `bundle.json`, `run-timings.json`, `warmup-evidence.json`, `drain-evidence.json`, `cpu-accounting.json`, `boot-id.json`, `generation-params.json` (`nvidia_campaign.py:468-582`; `nvidia_runtime.py:7984-7996`). **[R]** | Yes. | `bundle.json` 53 780 125 B; `run-timings.json` 4 729 275 B; `runs/` mirror 51 087 183 B (78 files). **[M]** | `sealed-final/<run_id>/`, plus the `runs/` mirror. **[R]** |

How the session and per-run traces relate:

- A run's segment is the bytes from a mark taken just before its first measured request up to EOF at capture (`nvidia_commands.py:1742-1820,1895-1908`). **[R]**
- Warm-up events are therefore only in the session trace. The pilot shows this:
  - 64 890 collect-session events against 57 090 segment events;
  - the difference, 7 800 events = 3 × 2 600, is the warm-up requests. **[M]**
- The `running_ids` of a segment's first events can name warm-up requests. Those are resolvable only from the session trace. **[I]**

## 2. Truncation, rotation, sampling, caps and drops

| Mechanism | Where | Effect at FINAL scale | Tag |
|---|---|---|---|
| **vLLM log cap, 20 MiB per server start, then a marker line; the rest is drained and discarded** | `VLLM_LOG_CAP_BYTES` `src/paper1/nvidia_runtime.py:2399`; `_pump_capped_log` `:2401-2421` | Growth is about 0.55 MB/h at pilot-2 load. In bytes per request: about 95 per POST line, about 82 per `/metrics` scrape (about 1 Hz from the sampler), and about 242 per 10-s stats line. At ρ 0.92 the projection is about 0.9 MB/h. So the cap is reached after about 38 h, or about 23 h at high load, of **one** server session. The E3 0.85/0.92 block is planned at 38 h. If it runs in one main7b session, its log truncates. The only reader of the marker is a test (`tests/test_nvidia_preflight_pass2d.py:591-595`); no report check looks for it. | [R] cap; [M] rates; [I] session length |
| vLLM log rotation | none | No rotation. A session is one file until the cap. | [R] |
| **Admission collector queue bound `max_events` = 131 072** (env `PAPER1_ADMISSION_MAX_EVENTS`) | `src/paper1/vllm_admission.py:794,866-868,2088-2094`; back-pressure wait at half full `:2074-2087` | This bounds the in-memory queue, not the total. On overflow the collector does not drop silently: it sets `overflowed`, counts the event in `dropped_count`, writes an `OVERFLOW` health-failure receipt, and `check_health` (called from every patched hook) raises. Pilot-2 peak rate is a few events per second, far below the bound. | [R]; [I] no risk |
| Admission id map eviction ("keep last N") | `register_client_mapping` `src/paper1/vllm_admission.py:2037-2046` | The external→request id map evicts its oldest entry at 131 072 live entries. Entries are popped at terminal events (`:2052-2053`), so this matters only for requests that never terminate. | [R]; [I] negligible |
| Admission writer buffering | 64 KiB `fdopen` buffer (`vllm_admission.py:561`), flushed after each batch of up to 512 events (`:1222,1245-1246`) | Captured segments were complete in pilot 2 (3 × N events in every run). | [R]; [M] |
| **Session trace never finalized** | Close is called only from `Scheduler.shutdown` (patch `:148-160`). Servers are stopped by SIGTERM→SIGKILL to the process group (`src/paper1/nvidia_runtime.py:2999-3004,3195-3229`). | In pilot 2 all 33 of 33 `*.receipt.json` are the initial snapshot: `IN_PROGRESS`, `complete false`, `captured_count 0`, `trace_sha256 null`. All 33 `.confirmed.json` are 0 bytes. The anchor the spec relies on ("its receipt SHA-256 covers that file", `docs/plans/2026-11-09-nvidia-raw-evidence-persistence-spec.md:520-522`) does not exist in practice. The per-run `admission-receipt.json` (26 of 26) is a copy of that stale snapshot, so the bundle's receipt cannot attest `dropped_count`. Completeness rests on `event_seq` contiguity and on 3 events per request. | [M]; root cause [I] |
| KV sampler sampling | 1 Hz (`KV_SAMPLER_MIN_INTERVAL_S = 1.0`, `src/paper1/nvidia_commands.py:8323`); off for `OPEN-DEV-NOSAMPLER` | KV occupancy is only seen at 1 s resolution. A scrape failure becomes an `error` row and sampling continues (`:8386-8387`). | [R]; [M] 0 errors |
| KV sampler clock | `t_unix_ns = time.time_ns()` (`nvidia_commands.py:8378`) | Wall clock. The admission and client times use CLOCK_MONOTONIC. No (wall, monotonic) pair is recorded per sample or per run; `client_clock` holds clock descriptors only (`src/paper1/nvidia_raw_evidence.py:196-212`). | [R]; [M] fields |
| Run-timings persist-call list cap 100 000 | `PERSIST_TIMINGS_MAX` `src/paper1/nvidia_runtime.py:2300,1761-1764` | Diagnostic only (budget-record write timings). Pilot 2 had at most 3 857 per run. Not needed by Paper B. | [R]; [M] |
| `_trace_segment_start` 1 MiB tail window | `src/paper1/nvidia_commands.py:1940-1975` | A lookup window only. It falls back to a full scan, so nothing is dropped. | [R] |
| Export | `export_campaign_archive` `src/paper1/nvidia_campaign.py:3002-3112` | Every file under `raw`, `logs`, `manifest`, `qualification`, `sealed-final` and `runs` is packed. There is no size limit and no sampling. It refuses symlinks, weights and secrets (`:2046-2062`). The tar is uncompressed (`tarfile.open(..., "w")`, `:3077`), the PAX default in Python 3.12, so a multi-GB member is fine. The file set is re-snapshotted after packing and the export fails on any change (`:3087-3090`). | [R] |
| Copy check | `verify_campaign_copy` `src/paper1/nvidia_campaign.py:3153-…` | Hashes every member against the inventory; detects truncated members (`:3226`). Pilot 2 gave `COPY_VERIFIED`. | [R]; [M] (receipt in `receipts/`) |
| Output text | `nvidia_runtime.py:5284-5333` | Whole streamed text per request, gzip-9. Not truncated. An encode failure marks the sidecar MISSING but keeps the run. | [R]; [M] 0 ABSENT |

**Are per-SSE-chunk receive times recorded anywhere? No (confirmed).**

- `OpenAIStreamingBackend.generate` keeps three times: `client_send_ns`, `client_first_token_ns` (the first chunk with content) and `client_received_ns` (stream end). It appends chunk content to `content_parts` without a timestamp (`src/paper1/backends/openai_stream.py:231-270`). **[R]**
- No observation field holds chunk times. The observation keys were listed on pilot 2. **[M]**
- `per_token_times` in the runtime is a warm-up-window count of `per_token_ms` values, not chunk times (`src/paper1/nvidia_runtime.py:4996-5015`). **[R]**
- The only within-request decode information is the server's `raw_metrics.mean_itl_ms` (a per-request mean) and `api_decode_ms`. **[M]**

**Per-scheduler-step data: not recorded.**

- The schedule hook fires only on steps that schedule a new or resumed request (patch `:30`).
- Completions and preemptions fire their own events.
- No step timestamps, per-request token budget, prefill progress or decode-step durations are written. **[R]**

## 3. Storage projection

**Basis.** Pilot-2 collect stage: 26 runs, N = 19 030 completions, measured byte sums. **[M]**

**Central rate.** Collect-stage totals divided by 19 030.

**High rate.** The ρ 0.92 LONG run (5 500 completions). The session trace is scaled from its segment by the pilot ratio 144.01 / 132.95 = 1.083, which accounts for the warm-up events.

The main campaign puts about half of its completions at ρ 0.85/0.92 (cost model: 165 328 of 342 422), so the truth is between the two rates and closer to the high one for FINAL. **[I]**

Admission bytes grow with batch size, because each row carries the full `running_ids` / `waiting_ids` lists at 107 characters per id. Measured per-completion segment bytes are:

- 2.35 KB at c = 1;
- 3.3 KB at K04;
- 6.8 KB at K16;
- 9.7–9.9 KB at ρ 0.92. **[M]**

| Category (B per completion) | Central | High | DEV 86 550 (GB) | FINAL 256 000 (GB) | FINAL, high (GB) | Campaign 342 550 (GB) |
|---|---|---|---|---|---|---|
| Admission, per-run segments | 6 986 | 9 691 | 0.60 | 1.79 | 2.48 | 2.39 |
| Admission, session traces | 7 568 | 10 498 | 0.66 | 1.94 | 2.69 | 2.59 |
| Output text (gz) | 1 061 | 1 115 | 0.09 | 0.27 | 0.29 | 0.36 |
| `observations.json` (raw or sealed-final) | 2 589 | 2 600 | 0.22 | 0.66 | 0.67 | 0.89 |
| `runs/` mirror | 2 685 | 2 613 | 0.23 | 0.69 | 0.67 | 0.92 |
| `bundle.json` | 2 826 | 2 748 | 0.25 | 0.72 | 0.70 | 0.97 |
| `run-timings.json` and other per-run files | 352 | 432 | 0.03 | 0.09 | 0.11 | 0.12 |
| vLLM logs | 240 | 240 | 0.02 | 0.06 | 0.06 | 0.08 |
| KV sampler | 215 | 215 | 0.02 | 0.06 | 0.06 | 0.07 |
| **Total** | **24 522** | **30 152** | **2.12** | **6.28** | **7.72** | **8.40 (high 10.33)** |

Arithmetic:

- Each cell is rate × completions. Example: FINAL central total = 24 522 B × 256 000 = 6.28 GB.
- The vLLM and KV logs actually scale with hours, not completions:
  - vLLM about 0.55 MB/h, KV about 0.69 MB/h (191 B × 3 600);
  - over about 121 h that is about 0.15 GB. This is the same order as the per-completion figure.
- Fixed non-collect data is the qualification, estimate and workload files. In pilot 2: 640.9 MB tar − 466.6 MB collect = about 0.17 GB per qualify/estimate cycle. **[M]**
- The task's figures do not add up: 54 + 62 = 116 runs, not 112, and 86 550 + 256 000 = 342 550 completions, not about 336 000. At 336 000 the totals are 8.2 GB central and 10.1 GB high.

**Against the 200 GB pod disk.**

- Campaign data: about 8.6–10.5 GB including fixed data.
- Export: the tar is uncompressed and staged in `export_dir.parent` (`nvidia_campaign.py:3067-3072`), so at export time the data is on disk twice. Peak about 17–21 GB. **[R]** for the staging, **[I]** for the sizes.
- Model weights: about 15 GB for the 7B and about 6–7 GB for the 3B, assuming bf16. Not checked. **[I]**
- Total peak about 45 GB, well under 200 GB. **[I]**

**Copy path.**

- About 9–11 GB to copy, against 0.64 GB for pilot 2. **[I]**
- The Mac has 85 GiB free (`df`, 2026-12-04). **[M]**
- The tar plus a full extract (the pilot `post` step, `docs/plans/2026-12-03-paper1-pilot2-rental-day-scripts/p2-mac.sh:357`) plus the backup tar come to about 30 GB. It fits. **[I]**

**Removable duplication.** The `runs/` mirror and the session traces together are about 42 % of the bytes. They are what makes the data redundant, not what makes it large. **[M]**

## 4. Gaps that would bite Paper B

| # | Gap | Where | Proposed fix (not implemented; Category B where it touches the measurement path) | Tag |
|---|---|---|---|---|
| G1 | No per-chunk (per-token) client receive times, so per-request speed inside a batch cannot be observed directly. Only TTFT, end time and the server's `mean_itl_ms` exist. | `src/paper1/backends/openai_stream.py:259-270` | Record `perf_counter_ns` per content chunk into a per-run gzip sidecar (delta-encoded int list per request, about 2–4 B per token). Measure client overhead first; `scripts/pb2_chunk_timing_bench.py` already exists in this evidence folder. Category B, needs a new image and T9. | [R]; size [I] |
| G2 | No per-scheduler-step events. Batch membership is known only at join and leave. Step times, chunked-prefill progress and tokens per step are missing, so per-step service rate as a function of batch composition cannot be fitted. | patch `experiments/patches/vllm-0.25.0-admission.patch:28-41`; `src/paper1/vllm_admission.py:2180-2232` | Add an optional compact STEP event per `schedule()` call: `monotonic_ns`, `num_scheduled_tokens` per request id, and whether each request is in prefill. Size it on the pilot first: at about 20–50 steps/s it can exceed the admission trace. Category B. | [R]; [I] |
| G3 | Session admission traces have no final receipt or SHA. The per-run `admission-receipt.json` is a stale `IN_PROGRESS`/`captured 0` copy, so `dropped_count` is never attested. | close only in `Scheduler.shutdown` (patch `:148-160`); stop by SIGTERM/SIGKILL (`src/paper1/nvidia_runtime.py:2999-3004`); copied at `src/paper1/nvidia_commands.py:1859-1866`, `src/paper1/nvidia_campaign.py:508-517` | Seal each session trace after server stop: a lifecycle step that writes a final receipt from the file (line count, contiguity, SHA-256), or a SIGTERM handler in the engine core that calls `collector.close()`. Add the export-time check that each segment equals its session slice. That check is the spec's open follow-up (`docs/plans/2026-11-09-nvidia-raw-evidence-persistence-spec.md:526-527`); it passed 26 of 26 here when run by hand. | [M]; cause [I] |
| G4 | vLLM log truncates at 20 MiB per server start, silently for reports. | `src/paper1/nvidia_runtime.py:2399,2401-2421` | Roll over to `-part2`, `-part3`, … instead of truncating (or raise the cap to ≥ 200 MiB), and add a report check for the marker. | [R]; [I] for whether a session exceeds the cap |
| G5 | KV samples are 1 Hz in wall-clock ns, with no monotonic anchor. They cannot be aligned exactly with admission and client events. | `src/paper1/nvidia_commands.py:8378` | Add `t_mono_ns = time.monotonic_ns()` to each row (same host, so the same CLOCK_MONOTONIC as `paper1-host-monotonic`). Keep 1 Hz: the admission trace already gives exact running and waiting counts. | [R] |
| G6 | Warm-up requests appear in a segment's `running_ids` but their own events are only in the session trace. | `src/paper1/nvidia_commands.py:1764-1782` (mark after warm-up) | Document that Paper B reconstruction reads the session trace, or record in `raw_evidence` the ids that were in flight at the mark. | [R]; [M] counts; [I] for the in-flight effect |
| G7 | FINAL-derived data sits outside `sealed-final/`: the `runs/<FINAL run>/observations.json` mirror, `logs/admission` sessions, `logs/kv-sampler/<FINAL run>.jsonl` and `logs/vllm`. The pilot `post` step extracts the whole archive. Not a retention loss, but decision (e) and guardrail 7 depend on it. Not listed in `outputs/sealed-final-conflicts.md`. | `src/paper1/nvidia_campaign.py:568-582,1984-1990`; `src/paper1/nvidia_commands.py:7697-7703,8430-8436`; `p2-mac.sh:357` | Skip the `runs/` mirror for FINAL. Write FINAL runs' KV files under `sealed-final/<run_id>/`. Split or seal session traces at the DEV/FINAL boundary (a server restart). Extract with `--exclude sealed-final` on the Mac. Category B (FINAL handling). | [R] |
| G8 | Output token ids are not kept, only text and counts. Re-tokenizing is possible but not guaranteed to round-trip. | `src/paper1/nvidia_raw_evidence.py:65-82` | Optional: store `token_ids` from the final chunk or a request flag, if Paper B needs per-token lengths. Low priority. | [R]; [I] |

## 5. What was not verified

- Server-session length in the main campaign: the run order and the model-switch points were not read. G4 depends on it. **[I]**
- Model-weight sizes and image layout on the pod disk. **[I]**
- Whether `measurement_report_v4` or another check reads the `runs/` mirror or the vLLM-log marker. Only grepped (`src`, `analysis`, `tests`): no marker check found.
- The root cause of the non-final session receipts. SIGTERM bypassing `Scheduler.shutdown` is inferred, not tested.
- No tests were run, and no FINAL or `sealed-final/` data exists or was read.
