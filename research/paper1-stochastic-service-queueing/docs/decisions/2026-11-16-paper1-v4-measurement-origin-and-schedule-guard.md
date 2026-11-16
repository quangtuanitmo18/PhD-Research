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

## 5. Not covered

- Nothing was run against vLLM or on a GPU. M4 values of the rehearsal are those of a Mac and
  are engineering evidence only.
- The HTTP path of `collect` (no hooks) was not run with these changes; it shares
  `execute_run`, `_run_collect_cmd` and the freeze with the path that was run.
- `collect` does not itself run `verify_run_evidence` on each bundle after a run; the checks
  of §1 and §2 act when the evidence is verified (offline, before analysis).
