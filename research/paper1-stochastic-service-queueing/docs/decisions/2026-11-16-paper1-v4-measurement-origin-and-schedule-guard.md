# Paper 1 — campaign v4: measurement origin in the bundle (D1) and no run without its frozen schedule (D2)

**Status: SIGNED by the researcher in chat on 2026-11-16** (text pasted into the session:
"Step 8 + S8 report (4b5026e): accepted. F1 and F2 are real measurement defects; both fixes
approved. D1 approved: … D2 approved: … Your four choices: accepted. Add the sampler-pair M4 to
the blocking set."). Implemented after the signature, on `feature/paper1-v4-model-layer`.

- Findings behind it: `docs/plans/2026-11-16-paper1-v4-s7-step8-s8-report.md`, F1 and F2.
- Scope: campaign v4 only (campaign id starting with `nvidia-campaign-v4`). Bundles and
  behaviour of earlier campaigns are unchanged, and a test shows it.
- Both changes are on the measurement path. Neither changes an estimator, a split, a threshold,
  a source digest of a frozen release, or when a request is sent.

## 1. D1 — the measurement origin is recorded

**Signed text.** "Read perf_counter_ns once right after the origin is taken and write
outcome.measurement_origin_ns into the bundle (same clock as client_send_ns). The field is
mandatory for every v4 open-loop run in the contract/raw-evidence check (missing -> bundle
invalid, not merely NOT_COMPUTED). Add a test that the sequence of send times is unchanged by
this change; log it in the v4 deviation log as 'field added, send behaviour unchanged'."

**Implemented.**

| Where | What |
|---|---|
| `NvidiaRuntime.execute_run` (`src/paper1/nvidia_runtime.py`) | In the open-loop branch, right after `run_origin_s = self.watchdog.sync_clock()`, one `time.perf_counter_ns()` read. Pacing still uses `run_origin_s` only. For an open-loop run of campaign v4 the value is written as `outcome.measurement_origin_ns` |
| `verify_run_evidence` (`src/paper1/nvidia_raw_evidence.py`, `v4_open_loop_errors`) | For a campaign v4 open-loop bundle: `MEASUREMENT_ORIGIN_MISSING` when the field is absent or not a positive integer; `MEASUREMENT_ORIGIN_AFTER_SEND` when a send precedes it. The bundle then does not verify |
| `analysis/preregistered/measurement_report_v4.py` | An open-loop bundle without the origin: M4 is `FAIL`, blocking, "invalid bundle"; the run is not usable; the sampler pair is `FAIL`, blocking |

Not assumed: that `time.monotonic` and `time.perf_counter` are the same clock. The origin used
for M4 is the `perf_counter_ns` reading; the two reads are adjacent statements.

## 2. D2 — a run without its frozen measurement schedule is refused, and the schedule used is bound

**Signed text.** "Collect refuses a v4 open-loop run without a measurement schedule or with a
schedule shorter than its attempt budget; freeze refuses when the schedule disagrees with the
frozen-schedule directory. Add: the digest of the schedule actually used is written into the
bundle and compared with the frozen digest at raw-evidence verification, so the silent 10 ms
branch is caught after the fact even if another path reaches it. Add an end-to-end test
reproducing F2 (stale skeletons.json) that must now be refused."

**Implemented.**

| Layer | Rule |
|---|---|
| `freeze` (`v4_freeze_schedule_agreement_refusal`) | The measurement schedules of the scenario freeze (built from `skeletons.json`) must equal the MEASUREMENT rows of the frozen-schedule directory (built from the asset tree): same runs, same offsets, compared exactly. Otherwise `freeze refused: …`, nothing is written. Not compared when the campaign has no frozen-schedule directory (no asset tree) |
| `collect` (`v4_measurement_schedule_refusal`) | Every open-loop run to be collected has a schedule in `scenario_freeze.schedules` with at least `attempt_budget` offsets. Otherwise `collect refused: …` before anything is sent |
| runtime (`MeasurementScheduleMissingError`) | `execute_run` raises for a v4 open-loop run whose offsets do not come from the frozen schedule or do not cover its attempts. The 10 ms spacing can no longer be taken by a v4 run, whichever path calls the runtime |
| bundle | `outcome.measurement_schedule = {schema_version, source, offsets, sha256}`: the SHA-256 of the offsets the run was paced by (JSON list of floats) |
| `verify_run_evidence` | `MEASUREMENT_SCHEDULE_EVIDENCE_MISSING`, `MEASUREMENT_SCHEDULE_NOT_FROZEN`, `FROZEN_MEASUREMENT_SCHEDULE_UNAVAILABLE` (no `manifest/main-manifest.json` two levels above the bundle), `MEASUREMENT_SCHEDULE_LENGTH_MISMATCH`, `MEASUREMENT_SCHEDULE_DIGEST_MISMATCH` (digest of the frozen offsets of the main manifest), `MEASUREMENT_SCHEDULE_OFFSET_MISMATCH` (an observation's planned offset is not the frozen one) |

Consequence to know: a campaign v4 open-loop bundle can only be verified inside its campaign
tree (or an export of it), because the frozen schedule is in the campaign's main manifest.

## 3. Report: blocking set

Signed with the four choices of the step-8 report: `blocking` is set for M1, M5, M4 where its
criterion binds (ρ of 0.92 or above, or Gamma arrivals), and — added by this signature — for
the **sampler pair**. An `INCONCLUSIVE` pair is still mapped to `FAIL` (conservative mapping,
signed) and is therefore blocking too; `details.status` keeps `INCONCLUSIVE`, whose signed
consequence is "reported; the sampler stays on". If that combination should not block, the
mapping of `INCONCLUSIVE` is the place to change; it was not changed here.

## 4. Deviation log of campaign v4

No deviation log of campaign v4 existed in the repository before this record; this section
starts it. Later entries are appended here (this record is not pinned by any digest).

| Date | Item | Entry |
|---|---|---|
| 2026-11-16 | D1 | Field added (`outcome.measurement_origin_ns`), send behaviour unchanged. Evidence: `tests/test_nvidia_v4_origin_and_schedule_guard.py::test_recording_the_origin_does_not_change_the_send_times` (fake clock; the send times of a v4 run with the field equal those of a run on the earlier path without it, and equal the planned offsets) |
| 2026-11-16 | D2 | A v4 open-loop run is no longer executed without its frozen measurement schedule (refused at freeze, at collect and in the runtime). Field added (`outcome.measurement_schedule`). For a run that has its schedule, send behaviour is unchanged (same test). Before D2 such a run was spaced 10 ms apart and reported `COMPLETE / OK`; no campaign v4 run was ever collected on a GPU in that state |
| 2026-11-16 | Generator latency | Open-loop requests of campaign v4 are prepared 0.25 s ahead and wait at a send gate; the ledger is parsed once per version; `client_send_ns` is stamped at the gate position (before the transport call). Which requests are sent and their planned offsets are unchanged; **the time at which a request is actually sent changes: it is now within microseconds of its planned time (before: 3–43 ms late on the Mac)**. Field added (`outcome.send_pacing`). The origin is 0.25 s later after the drain. Evidence: `docs/plans/2026-11-16-paper1-v4-generator-latency-reading.md` |
| 2026-11-16 | collect | Every v4 bundle is verified right after its run; a bundle that does not verify fails the run (`RAW_EVIDENCE_INVALID:<codes>`) and stops the campaign before the next run |

## 6. Generator latency (signed 2026-11-16, second message)

**Signed text.** "Generator fixed latency: investigate and fix BEFORE S11 (short reading first,
then the fix; it touches the measurement path). Target design: sleep until shortly before the
scheduled send, then a short spin for the last few hundred microseconds (no 10 ms step); event
loop and worker created before the measurement window, never at send time; client_send_ns
stamped immediately before the socket write. Acceptance on the Mac with the fake engine: p99
lag < 2 ms and minimum lag < 0.5 ms per run; the 'send sequence unchanged' fake-clock test
stays green. Record the before/after numbers in the decision record. Mac numbers remain
engineering evidence only; M4 on the pod is the measurement."

**Implemented, and the numbers.** Reading, causes, the fix and the full table:
`docs/plans/2026-11-16-paper1-v4-generator-latency-reading.md`.

| Mac, fake engine | Before (`b6d509b`) | After |
|---|---|---|
| minimum lag per run | 3.1–9.7 ms | about 0.001 ms |
| median lag (300 requests) | 10.7 ms | 0.003–0.004 ms |
| p99 lag per run | 12.6–43.2 ms (12 requests); 26.3 ms (300 requests) | 0.030–0.333 ms (15 runs of 300 requests) |
| maximum | 50 ms | below 1.4 ms in 10 runs; one request of 300 late by 7–30 ms in 5 runs |

Acceptance (p99 below 2 ms, minimum below 0.5 ms per run): met. Departures from the signed
target design, both stated in the reading:

1. The spin is 1 ms, preceded by 0.5 ms sleeps, not "a few hundred microseconds": the short
   sleeps of this machine overshoot by up to 0.3 ms.
2. The stamp is taken before the transport call (`urlopen`), which then connects and writes;
   it is not immediately before the socket write (reading §4.1, question Q1).
3. A cause outside the target design was fixed because the acceptance could not be met
   without it: the campaign ledger was parsed for every request (reading §2, cause C). The
   change is in the budget watchdog; the values it uses are unchanged.

## 7. Sampler pair: INCONCLUSIVE does not block (signed 2026-11-16, second message)

**Signed text.** "Sampler pair: INCONCLUSIVE does not block (the signed consequence 'report;
sampler kept' prevails). Change the mapping for the sampler pair only; other checks keep the
conservative mapping." This resolves the contradiction recorded in §3. Implemented: the row of
an inconclusive pair keeps the outcome `FAIL` (conservative mapping of outcomes, unchanged),
with `blocking = false`, `details.status = INCONCLUSIVE` and the reason "inconclusive:
reported, the sampler stays on; not blocking". A pair whose status is `FAIL` blocks.

## 8. collect verifies each v4 bundle after its run (signed 2026-11-16, second message)

**Signed text.** "collect runs verify_run_evidence after each v4 run and stops before the next
run on failure (so a broken bundle is caught while the host is still rented and the run can be
repeated with the same seed, DR-4 §8). The un-hooked HTTP path stays unexercised until pilot;
note it." Implemented in `CampaignRunner` (`src/paper1/nvidia_campaign.py`): after the bundle
of a `COMPLETE` run of campaign v4 is written, it is verified; if it does not verify, the run
is recorded `FAILED` with reason `RAW_EVIDENCE_INVALID:<codes>` and the campaign stops before
the next run. Noted as asked: the path of `collect` without hooks (real HTTP transport) has not
been run with any change of this record; the pilot is its first run.

## 9. Review of the generator fix (signed 2026-11-16, third message)

**Signed text.** "Generator latency (84a92bb): accepted. Three departures accepted: (1) send
stamp before urlopen; measure the gap at pilot qualification (client_send_ns vs engine QUEUED)
and decide then; (2) 1 ms spin with GIL release; (3) ledger cache, add a test that cached
watchdog values equal a fresh parse. Lead 0.25 s accepted; record in the decision record that
the request timeout now starts up to 0.25 s before the scheduled send (0.08 % of 300 s); add a
late_at_gate counter to the bundle. M4 criterion unchanged (p99 < 5 ms); the isolated 7-30 ms
outliers are for the pilot to answer. Sampler pair mapping and per-run verify in collect:
accepted."

Recorded as asked:

- **Request timeout.** For an open-loop request of campaign v4 the request timeout (300 s in
  the v4 configs) starts when the request is handed to its worker, up to 0.25 s before its
  scheduled send. After the send the request therefore has at least 299.75 s (0.08 % less).
  The observation's `elapsed_s` includes that wait as well; W, S and T are not affected.
- **`late_at_gate`.** `outcome.send_pacing` now also holds `late_at_gate` (requests that
  reached their gate after their scheduled send time: prepared too late, sent late, not
  dropped) and `min_gate_slack_s` (the smallest time left at a gate). In the rehearsal:
  0 late, slack between 0 and 0.25 s; with the lead set to zero in a test, every request is
  counted late and is still sent.
- **Ledger cache.** Test added: throughout a collect, the value the watchdog computes with the
  cache equals the value computed after a forced fresh parse, and the cached ledger equals the
  file, across the run boundaries at which the ledger changes.
- **Open for the pilot.** (a) The time between the send stamp and the engine's QUEUED event,
  at qualification, on the shared clock: it decides whether the transport is changed so that
  the stamp sits at the socket write. (b) Whether isolated late sends of some milliseconds
  occur on the pod. M4 stays p99 below 5 ms.

## 5. Not covered

- Nothing was run against vLLM or on a GPU. M4 values of the rehearsal are those of a Mac and
  are engineering evidence only.
- The HTTP path of `collect` (no hooks) was not run with these changes; it shares
  `execute_run`, `_run_collect_cmd` and the freeze with the path that was run.
- `collect` does not itself run `verify_run_evidence` on each bundle after a run; the checks
  of §1 and §2 act when the evidence is verified (offline, before analysis).

## 10. Schedule digests are those of the platform that built them (signed 2026-11-17, chat)

Found in the stage-0 report (`docs/plans/2026-11-17-paper1-pilot-v4-stage0-in-image-report.md`,
F2): the pilot's open-loop skeletons built on the Mac (arm64) and in the harness image
(x86-64, emulated) differ in 19 of 15 950 measurement rows by one unit in the last place
(about 3e-17) of `unit_rate_exponential_increment` / `unit_rate_gamma_increment`; every other
field and the closed-loop inventories are identical.

Decision of the researcher:

- The schedule digests in `docs/evidence/p3-dry-run-2026-11/` (built on the Mac) are
  **reference values, not pod expectations**. The binding digest of a run is the one of the
  schedule generated and frozen on the pod (D2, §2); bundles are verified against it.
- **No code change.** The difference is below any clock resolution by many orders of magnitude.
- After the pilot: compare the schedule digests from the x86-64 pod with the Mac ones and the
  emulated-image ones, and record the result here (whether a real x86-64 host equals the
  emulated one is not verified).

### 10.1 Result (2026-11-20)

On a real x86-64 pod (Runpod, stage B) the pilot's open-loop skeletons and workload manifest
have exactly the digests of the emulated image on the Mac (`669e5971…`, `395160b7…`,
`bc037f72…`); only the Mac (arm64) build differs in the last bit. Evidence:
`docs/evidence/stage-b-2026-11/README.md`.
