# G3 root cause: unsealed admission session receipts (pilot 2), found by test

Date 2026-12-04. Worktree `feature/paper1-v4-run-limits` at HEAD `8512e86`. No production code,
config, test or existing file was changed. No commit, no network beyond 127.0.0.1, no GPU, no
docker. Pilot data were read only (receipt fields, marker sizes, mtimes, `event_seq` /
`external_request_id` counts, and fixed marker strings in vLLM logs). Nothing under `sealed-final/`
was read.

Tags: **[R]** verified by running (command and output below); **[I]** inferred from reading code or
log text, not executed.

## Verdict

**Root cause.** vLLM 0.25.0 kills its own EngineCore process before the scheduler shutdown hook
runs. On SIGTERM the API server stops the engine client with `mode=abort timeout=0s`, then its
process manager logs `force killing remaining processes count=1`. EngineCore (the process that
holds the collector) never reaches `Scheduler.shutdown`, so `collector.close()` never commits. The
collector writes its receipt only at three points: the claim at `start_writer`, a health failure,
and `close`. Nothing rewrites it in between, so the start-up snapshot stays on disk:
`IN_PROGRESS`, counts 0, SHA null, and an empty confirm marker.

**What the tests prove.**

- [R] S1/S2: the pattern holds in every real-vLLM Condition C session on disk. That is 89
  sessions: pilot 2 (33), rental 1 (48), `rehearsal/extract` (2), the pilot-2 rehearsal (2) and
  stage C attempt 3 (4). Counting the copies (rental-1 running copy 43, stage-C evidence copy 4),
  it is 136 receipt files.
  - All 89 receipts are `IN_PROGRESS`.
  - All 87 sessions that logged a shutdown show `mode=abort timeout=0s` and `force killing`. The
    other 2 stage-C servers died at start-up.
  - None reaches `EngineCore: complete`.
- [R] S1/S2: every fake-vLLM run (T3, T9, dry-runs; about 300 receipts) is `COMPLETE` (plus a few
  `INCOMPLETE`/`IN_PROGRESS` from fault scenarios). The fake server is one process with a SIGTERM
  handler that calls `close()`, so it hides the defect.
- [R] S3: running the real collector under the real harness stop method reproduces the pilot
  receipt field for field (S5).
  - The receipt is identical when the engine is force-killed by an emulated API server with a 0 s
    timeout (10/10 runs).
  - The receipt is `COMPLETE`, with SHA equal to the file SHA, when the engine is allowed to run
    the patch's shutdown hook (10/10 runs, single process or 10 s timeout).
- [R] S4: the receipt bytes and mtime do not change after 60 events, `flush()` or 1.5 s idle. They
  change only at `close()`.

**Hypotheses.**

| Hypothesis | Result |
| :--- | :--- |
| H1 (close never runs because the process is killed) | Confirmed. The killer is vLLM's own process manager with timeout 0, not the harness's SIGKILL. The harness never escalated: the API server exited within the 5 s SIGTERM window in the pilot logs and in S3. |
| H2 (close runs but fails) | Refuted. Clean close gave `COMPLETE` 20/20 in S3 and 1/1 in S4. Pilot files show no trace of a failed or timed-out close: no abort marker, confirm marker present and empty, receipt mtime equals start-up time. |
| H3 (no periodic receipt update) | True by design, and it is why the start-up snapshot survives. It is not the cause on its own. |
| H4 (finalized elsewhere, or copied too early) | Refuted for the session files. Their mtimes show the receipt was never rewritten after start-up. The per-run sidecar copies are taken while the server runs, by design (spec addendum, item 5). |

**Still inferred [I], with no vLLM 0.25.0 source here.**

1. "force killing" means SIGKILL.
2. In EngineCore teardown, `Scheduler.shutdown` comes after the step where the kill lands.
3. vLLM 0.25.0 exposes a CLI/config shutdown timeout that would avoid the kill.

None of these changes the root cause above: the pilot files alone exclude a completed or
timed-out close. Settling them needs the one pod test in the "Smallest pod test" section below.

## 1. Receipt lifecycle (from reading `src/paper1/vllm_admission.py`) [I, then checked by S4 [R]]

| When | What is written | Where |
| :--- | :--- | :--- |
| `start_writer()` (patch hunk `@@ -93`, `Scheduler.__init__`) claims the paths | Receipt = initial snapshot, `IN_PROGRESS`. Counts are those at claim time (0, because the claim happens before any event). The confirm marker `.confirmed.json` is created **empty** with `O_EXCL` and the fd is kept open. | `start_writer` :1156-1196, claim at :1173. `_claim_output_paths_and_open_stream` :975: snapshot :987-993, `_write_receipt_file_exclusive` :1068-1071, confirm `os.open(... O_EXCL)` :1073-1083 |
| Writer thread, every batch | Trace lines only. Flushed per batch (`stream.flush()` on the last event of a batch). `_sha256_hasher` and `_persisted_count` are updated **in memory**. The receipt is never touched. | `_writer_loop` :1198-1280 |
| `flush()` | Drains the queue only. Docstring: "without finalizing the close receipt". | :1408-1417 |
| Health failure (write error, overflow, start failure) | Aborted receipt written directly (`WRITE_ERROR`/`OVERFLOW`). | `_notify_and_persist_health_failure` :956-973 |
| `close()` → `_close_worker_entry` | Phase 1 drain :1481. Phase 2 fsync and close :1495. Phase 3 disk SHA equals hasher :1502. Phase 4 status `COMPLETE`/`INCOMPLETE`/`WRITE_ERROR`/`OVERFLOW` :1534. Phase 5 atomic receipt write :1612-1639. Phase 5b: receipt bytes written into the confirm marker, **only when success** :1641-1693. Phase 6 commit; a non-success close unlinks the confirm marker :1744-1757. | :1474-1777, `close` :1779 |
| `close()` timeout (default 5 s) | Abort marker `.aborted.json` and timeout receipt written; confirm marker unlinked. | :1867-1902 |
| Who calls `close()` in production | Only the patch hunk `@@ -2339` in `Scheduler.shutdown`. | `experiments/patches/vllm-0.25.0-admission.patch:148-160` |

Consequence [R by S3/S4]. A receipt that reads `IN_PROGRESS`, 0, 0, SHA null, with an **empty
but present** confirm marker and **no** abort marker, can only be the claim snapshot of a process
that died before close Phase 5. A close that ran and failed would leave a different receipt and
no confirm marker. A close that timed out would leave an abort marker.

Why nothing failed visibly [I]. `_admission_receipt_is_final`
(`src/paper1/nvidia_commands.py:1553-1570`) treats a healthy `IN_PROGRESS` receipt as "trace may
still grow". Readers then parse it non-strictly (`parse_admission_trace_bytes`, :1605-1640), and no
post-stop or export check asks for a final receipt.

## 2. Tests run

Python: `/Users/quangtuan/Workspace/University/PhD/research/paper1-stochastic-service-queueing/.venv/bin/python`
(3.12), written `$P` below. Working directory for all commands is this folder. Scratch output
went to
`/private/tmp/claude-502/-Users-quangtuan-Workspace-University-PhD/4d5de379-1355-41f8-b2fe-e0a8a4a5a076/scratchpad/`
(`$S`), which is not kept. `ruff check scripts/` gives "All checks passed!".

### S1: receipt survey of every result set on disk [R]

`$P -I -B scripts/survey_receipts.py ~/paper1-results ../../../evidence/stage-c-attempt3-2026-11 > outputs/s1-receipt-survey.tsv`

Output: `outputs/s1-receipt-survey.tsv`.

- Every directory written by real vLLM is 100% `IN_PROGRESS`, with confirm markers 0 bytes, no
  abort markers and no SHA. That covers pilot 2 (33), rental 1 (48), the rental-1 running copy
  (43), `rehearsal/extract` (2), `pilot2-rehearsal-20261203` (2) and stage C attempt 3 (4 + 4).
- Fake-server directories are `COMPLETE`. That covers the p2 dry-runs (32 + 32), T3 on the CPU pod,
  T9 2g/2h/2k, `n4-local`, and the T9 rerun. The exceptions are 1 `IN_PROGRESS` and 4
  `INCOMPLETE` in fault or qualification scenarios.

### S2: which server wrote each set, and how it shut down [R]

`$P -I -B scripts/survey_server_logs.py ~/paper1-results ../../../evidence/stage-c-attempt3-2026-11 > outputs/s2-server-log-survey.tsv`

The script counts fixed marker strings only; no log line is printed. Output:
`outputs/s2-server-log-survey.tsv`.

| Set | C logs | real vLLM | `mode=abort timeout=0s` | force kill | EngineCore SIGTERM | EngineCore "exiting busy loop" | `EngineCore: complete` / `Scheduler: complete` | receipts |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | :--- |
| pilot 2 | 33 | 33 | 33 | 33 | 33 | 32 | 0 / 0 | 33 IN_PROGRESS |
| rental 1 | 48 | 48 | 48 | 48 | 48 | 48 | 0 / 0 | 48 IN_PROGRESS |
| pilot-2 rehearsal | 2 | 2 | 2 | 2 | 2 | 2 | 0 / 0 | 2 IN_PROGRESS |
| stage C attempt 3 | 4 | 4 | 2 | 2 | 2 | 2 | 0 / 0 | 4 IN_PROGRESS |
| every fake-server set | — | 0 | 0 | 0 | 0 | 0 | — | COMPLETE (bar fault cases) |

Two of the four stage-C servers have no shutdown lines. They presumably died at start-up; that
attempt stopped at C3 [I].

`outputs/s2b-pilot2-shutdown-sequence.txt` holds the `[shutdown]` lines of two pilot-2 C servers,
taken with `grep -E "\[shutdown\]|Application shutdown complete"` on `external3b-C-20261203T223033Z-a47e7c.log`
and `main7b-C-20261204T062618Z-8f3649.log` (shutdown lines only). The sequence, all within one
second:

1. API server: "shutdown triggered", then "stopping engine client mode=abort timeout=0s".
2. EngineCore: "trigger received signal=SIGTERM", "start mode=abort timeout=0s", "request
   processing complete; starting resource teardown", "exiting busy loop".
3. API server: "Process manager: force killing remaining processes count=1", then "Application
   shutdown complete".

EngineCore writes nothing after "exiting busy loop".

Two side observations from the counts:

- 5 of the 33 pilot-2 logs show a second EngineCore SIGTERM. This fits the harness's `killpg`
  plus the parent's own `terminate()` [I].
- One log has a `reentrant call inside BufferedWriter` logging error in EngineCore at the moment
  of the kill.

Neither changes the outcome.

### S3: real collector, real harness stop path, five process shapes, 10 runs each [R]

`PYTHONDONTWRITEBYTECODE=1 $P -P -B scripts/g3_signal_experiment.py --reps 10 --n-requests 20 --out-root $S/g3-run > outputs/s3-signal-experiment.jsonl 2> outputs/s3-signal-experiment.stderr`

Took 35.5 s wall time; stderr was empty. Summary:
`$P -I -B scripts/summarize_s3.py outputs/s3-signal-experiment.jsonl > outputs/s3-summary.txt`.

What the emulation **does**:

- **Collector.** The real `paper1.vllm_admission` collector, built as the patch builds it
  (`maybe_collector_from_env()`, `start_writer()`, `check_health()`).
- **Events.** 20 synthetic requests (60 events) through the real public hooks
  (`record_enqueued_request`, `record_schedule_decision`, `record_natural_completions`).
- **Shutdown hook.** A line-for-line copy of the patch's `Scheduler.shutdown` hook.
- **Launch.** `start_new_session=True`, as at `nvidia_runtime.py:4001-4004`.
- **Stop.** The real `SingleGpuServerLifecycleManager._terminate_owned_process_and_release_port`
  (`nvidia_runtime.py:3764-3861`). It calls `proc.terminate()` and `killpg(SIGTERM)`, polls for
  5 s, then sends `kill()` and `killpg(SIGKILL)` and polls for 5 s.
- **Split shapes.** An "apiserver" parent spawns an "engine" child in its own process group.
  - On SIGTERM the parent calls `terminate()` on the child, waits the shutdown timeout, then
    SIGKILLs it. This mirrors the pilot log lines.
  - On SIGTERM the engine raises `SystemExit`, sleeps `teardown_s` (a stand-in for executor/GPU
    teardown before `Scheduler.shutdown`), then runs the copied hook.

What it **does not** cover:

- Real vLLM code: the ZMQ engine client, multiprocessing spawn, the real teardown order and
  duration, CUDA.
- Real request load and real drain behaviour.

The emulated parent's kill policy is copied from the log text, not from vLLM source.

| Scenario | Shape | Receipt | captured | SHA = file SHA | confirm bytes | abort marker | trace lines / contiguous / events per request | harness SIGKILL |
| :--- | :--- | :--- | ---: | :--- | ---: | :--- | :--- | :--- |
| A_single_default | 1 process, default SIGTERM action | IN_PROGRESS ×10 | 0 | — | 0 | no | 60 / yes / 3 | no |
| B_single_handler | 1 process, SIGTERM→SystemExit→hook→close (T3 fake shape) | COMPLETE ×10 | 60 | yes | 833 | no | 60 / yes / 3 | no |
| **C_split_t0** | API server + engine, timeout 0 s, teardown 0.2 s | **IN_PROGRESS ×10** | 0 | — | **0** | **no** | 60 / yes / 3 | no |
| D_split_t0_fast | as C, teardown 0 s | COMPLETE ×8, IN_PROGRESS ×2 | 60 / 0 | yes / — | 831 / 0 | no | 60 / yes / 3 | no |
| E_split_t10 | as C, timeout 10 s | COMPLETE ×10 | 60 | yes | 823 | no | 60 / yes / 3 | no |

How to read the table:

- C reproduces pilot 2 exactly, including the force-kill log line and "exiting busy loop" without
  "Scheduler.shutdown start".
- D shows that with timeout 0 it is a race the hook can only win when teardown is near zero. Real
  vLLM lost it in 87 of 87 logged shutdowns.
- E and B show that the collector and its close path work whenever the engine gets time.
- In every scenario `harness_escalated_to_sigkill` is false: the harness never reached its own
  SIGKILL.
- `server_returncode` is not meaningful. The harness's `is_process_alive` reaps the child with
  `os.waitpid` (`nvidia_runtime.py:751`), so `Popen` sometimes reports 0 instead of -15.

### S4: in-process receipt timeline (H3) [R]

`PYTHONDONTWRITEBYTECODE=1 $P -P -B scripts/s4_receipt_lifecycle.py $S/g3-s4b > outputs/s4-receipt-lifecycle.jsonl`

Receipt sha256 prefix and mtime at each step:

| Step | Receipt | Trace lines | Confirm bytes |
| :--- | :--- | ---: | ---: |
| t0 after `start_writer` | IN_PROGRESS, 0/0 | 0 | 0 |
| t1 after 60 events written | **unchanged** (same bytes, same mtime_ns) | 60 | 0 |
| t2 after `flush()` | **unchanged** | 60 | 0 |
| t3 after 1.5 s idle | **unchanged** | 60 | 0 |
| t4 after `close()` | COMPLETE, 60/60, SHA set (new bytes, new mtime) | 60 | 793 |

### S5: pilot receipts against the reproduced ones (H4) [R]

`$P -I -B scripts/s5_pilot_vs_repro.py ~/paper1-results/nvidia-campaign-v4-pilot-pilot2/analysis-extract-001/logs/admission $S/g3-run > outputs/s5-pilot-vs-repro.txt`

- All 33 pilot receipts have one identical field set (paths ignored). S3 scenarios A and C produce
  exactly that field set; B and E do not.
- All 33 pilot traces pass four checks: `event_seq` contiguous from 0, confirm marker 0 bytes,
  confirm mtime equal to receipt mtime (±1 s), and receipt mtime ≤ trace mtime.
- Events per `external_request_id` is 3 for every one of 34,492 requests.
- Trace mtime minus receipt mtime: min 2 s, median 110 s, max 14,349 s. The receipt was written at
  server start and never again; the trace kept growing until the stop.

So no final receipt was ever written to these paths. H4 (finalized elsewhere, or copied too
early) does not explain the session files.

## 3. Conclusion

| Claim | Status |
| :--- | :--- |
| The receipt is the start-up claim snapshot; close never committed | **Proven** [R]: S4 lifecycle, S5 marker and mtime pattern, S3-C exact reproduction |
| The engine process is killed by vLLM's own process manager (`mode=abort timeout=0s`, force kill), not by the harness's SIGKILL | **Proven from real-vLLM logs** [R], 87/87 logged shutdowns (89 distinct sessions all IN_PROGRESS). S3 shows the harness does not escalate. |
| The collector is correct when close runs | **Proven** [R]: S3-B/E 20/20, S4 |
| The T3 fake server cannot catch this (single process, close in its `finally`) | **Proven** [R]: S1/S2 fake sets are COMPLETE; S3-B is its shape |
| "force killing" = SIGKILL; `Scheduler.shutdown` sits after the kill point in EngineCore teardown; a vLLM 0.25.0 shutdown-timeout option exists | **Inferred** [I]: log text only, no vLLM source in this environment |

**Smallest pod test** (T9-class, image 2k, one A100-hour fraction; needs approval because it is
billable). Do the following once:

1. Run `vllm serve --help | grep -i -A3 shutdown` in the image (no GPU needed).
2. Start one Condition C `main7b` server with `VLLM_LOGGING_LEVEL=DEBUG` and send 3 requests.
3. Stop it with the harness (`stop_without_drain` or `drain_and_stop`). Expect `IN_PROGRESS`, an
   empty confirm marker, and no "[shutdown] Scheduler: complete" debug line.
4. Repeat with the shutdown-timeout option set to, for example, 30 s (if step 1 shows it). Expect
   `COMPLETE`, a confirm marker with bytes, and the SHA equal to `sha256sum` of the trace.

That settles all three [I] items. Running the existing `docs/evidence/t9-2k-dryrun-2026-11-30/`
scripts against the fake server cannot settle them (see S3-B).

## 4. Proposed fix (not implemented)

**F1. Post-stop seal from the file (harness side; no image change; can also run offline on
pilot 2 and rental 1).**

- **What it does.** After `_terminate_owned_process_and_release_port` confirms that a Condition C
  server is dead, and before `active_admission_log_path` is cleared (`nvidia_runtime.py:3856`),
  the harness reads the session trace and checks:
  - the last line is terminated by a newline;
  - every line is valid JSON;
  - `event_seq` is contiguous from 0;
  - every request has a terminal event;
  - the line count;
  - the SHA-256.
- **Where it writes.** A **new** sidecar, for example `<trace>.seal.json`, with
  `sealed_by="harness-post-stop"`, the collector receipt's status, `persisted_lines`,
  `trace_sha256`, and `captured_count=null` / `dropped_count="unattested"`. The collector's own
  receipt stays untouched as raw evidence.
- **Limit.** A file seal cannot attest events captured in memory but lost at the kill. The drained
  stop (`quiesce_and_drain`, plus "request processing complete" in the EngineCore log) and the
  terminal-event-per-request check bound that risk, but do not remove it. The spec text has to
  state this.
- **Files.**
  - `src/paper1/vllm_admission.py`: a new `seal_trace_from_file()`.
  - `src/paper1/nvidia_runtime.py`: call it in the stop path.
  - The export/verify code in `src/paper1/nvidia_commands.py` (and `nvidia_campaign.py` if the
    export check lives there): see F3.
  - New tests.

**F2. Let close run (restores the collector-attested receipt, including `dropped_count`).**

- Either pass vLLM's shutdown timeout (if 0.25.0 has it; [I]), so that EngineCore runs
  `Scheduler.shutdown` before any kill.
- Or change the patch so EngineCore's SIGTERM path calls `collector.close()` before teardown.
- Both change the signed serving launch contract or the patch, so both need a new image build and
  a T9 run.
- **Files.** `src/paper1/nvidia_runtime.py` (launch command) or
  `experiments/patches/vllm-0.25.0-admission.patch`; the `[serving]` section of
  `configs/nvidia-campaign-v4-*.toml` if the flag is made explicit; the fake server's
  `EXPECTED_VALUE_FLAGS`.

**F3. Make it fail visibly (needed with F1 or F2).**

- A post-stop check: each Condition C session trace must end with a final collector receipt
  (`success`) or, under F1, a valid seal. Otherwise the stop is reported as an evidence error.
- The export/report check that the spec lists as an open follow-up: every run segment must equal
  `trace[byte_offset : byte_offset + len]` of the sealed session trace.
- `_admission_receipt_is_final` stays as it is for live reads. The new check runs **after** stop,
  when `IN_PROGRESS` is no longer a legitimate state.

**F4. Make the T3 fake server reproduce production.** Split it into an API-server parent and an
engine child that hosts the collector, and use a 0 s force-kill on stop. Then T3/T9 would have
shown G3 (S3-C is the template). The fix's regression test is S3-C turning green.

**Category.** F1 + F3 + F4 are **Category A**: they restore what the signed spec already requires
and change no estimator, split, threshold, source digest or measurement taken during runs. The
spec (`docs/plans/2026-11-09-nvidia-raw-evidence-persistence-spec.md`, addendum 2026-11-11):

- :520-522: "**What is anchored.** The final trace file of each server start stays in
  `logs/admission/`, and its receipt SHA-256 covers that file."
- :526: "in `collect` almost every run is captured while the receipt is `IN_PROGRESS`."
- :527-528: "**Not implemented in v13.** An export-time check that ties every segment to the
  receipt-verified full trace is a follow-up."
- :42 (G5): "Without a final receipt the reader parses with `allow_incomplete=True` …"

The anchor that :520-522 assumes has never existed on real vLLM (89/89 distinct sessions). F1/F3 supply
it.

Two caveats for the researcher's decision:

- A harness seal is weaker provenance than the collector receipt: `dropped_count` is not attested.
  That limitation should be written into the spec as a dated addendum.
- F2 changes a signed or frozen artefact (serving launch contract, or patch plus image). It does
  not change an estimator, so it is not Category B by the CLAUDE.md definition. It still needs
  explicit approval, a new image and T9.

Retroactively sealing pilot-2 / rental-1 traces offline (into a new evidence folder, never in place)
is a read-only Category A step. It is what the PB1 audit already did by hand for 26/26 segments.

## 5. Files created (SHA-256)

All files below were created by this investigation. README.md's own digest is reported
separately in the hand-back, since a file cannot contain its own hash.

```
ac5d9462a7f7a0f37f721a49f3d4b37a2d47fbef6ad0459de550ccd3a84120e3  outputs/s1-receipt-survey.tsv
5610ce084d1916aa6488502e75ad1406748f6a8f1a6410db3497aae53aec87d8  outputs/s2-server-log-survey.tsv
6618134fe44b9a9ca4af0e8d8feb6d85de1ebced13ba91b60e2e8944e0c24254  outputs/s2b-pilot2-shutdown-sequence.txt
e3b14e51070677d3a33b28be2419e74ee9dc125a436ea4835a64b3e3561275ab  outputs/s3-signal-experiment.jsonl
e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855  outputs/s3-signal-experiment.stderr
a0e3e90ae1f85c6c48f33dc3e5fbba99f2fad063b526e918839ec2b4ee91d984  outputs/s3-summary.txt
b589d533af78fa69b03c6b9eabe4d6a2bb11c253dcf72b57e68ba49f13559306  outputs/s4-receipt-lifecycle.jsonl
6e80bdc5c7175545dd5c10cbbb1cec45cdc49fa08994e7688ddc6c01dbc8db9c  outputs/s5-pilot-vs-repro.txt
fa9df872a93d93058eed2176d972cbb850f6e4cfd6fb67f887afff90aaf8c3e6  scripts/g3_signal_experiment.py
ca43b02997fee5d1f6bd10daffcfc889f2f3dec78b6ce2ce74f5e2609bb42904  scripts/s4_receipt_lifecycle.py
02874d29f25a8f8b6b15bc9646ebc95ab593e7ebd1ab19bd562f59cadf73a85d  scripts/s5_pilot_vs_repro.py
6a1c3276f7c03ef80472025ff57bfb1044b4b33c583de7e646e6dc01adabcc3e  scripts/summarize_s3.py
756d50326c9c4a68b92e8cd81b95c8906882c7eed5293eaa6000d04323ade9e1  scripts/survey_receipts.py
87258465d542992b9e6f6b39f6bad2f0b4703195145773dbf6f7053b6b1566b8  scripts/survey_server_logs.py
```
