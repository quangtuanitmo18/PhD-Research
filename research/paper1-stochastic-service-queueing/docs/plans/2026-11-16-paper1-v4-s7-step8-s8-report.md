# Paper 1 — spec v4: S7 step 8 (collect end to end, pilot config) and the S8 report

- **Date:** 2026-11-16. Branch `feature/paper1-v4-model-layer`, after `36bc154`.
- **Instruction (researcher, chat, 2026-11-16):** (1) collect end to end with the pilot config
  through fake backend / clock / storage fixtures; (2) the raw-bundle reader exposes the fields
  for M2, M4 and M7, "M4 by its definition, no approximation"; (3) a measurement-checks report
  on the rehearsal tree, one row per check with PASS / FAIL / NOT_COMPUTED and a reason, no
  check silently absent.
- **Status:** (1) and (3) done; (2) done for M2 and M7; **M4 cannot be computed from a bundle
  the runtime writes today** (finding F1). No production code under `src/paper1/` was changed.
  Two decisions are asked in §5; nothing of them is implemented.

Everything below is offline, with a fake engine. It is a rehearsal of the tooling, not NVIDIA
evidence and not evidence about any model.

## 1. What was built

| Item | File |
|---|---|
| Rehearsal fixture: seats the pilot campaign, builds the pilot v4 assets from the synthetic label-free slice, runs `freeze` and `collect` through the commands | `tests/v4_pilot_collect_fixtures.py` |
| Tests: collect end to end, the reader, the report | `tests/test_nvidia_v4_pilot_collect_e2e.py` (15 tests) |
| Raw-bundle reader for M2 / M4 / M7 (and the trace segment for M6, the duration for M3) | `analysis/preregistered/raw_bundle_fields_v4.py` |
| Measurement-checks report and its command | `analysis/preregistered/measurement_report_v4.py` |

What is real and what is fake in the rehearsal:

| Real (production code path) | Fake |
|---|---|
| `freeze` and `collect` commands, both execution gates, `CampaignRunner`, `NvidiaRuntime.execute_run`, the run schedule (frozen at the freeze), the workload bundles of the pilot asset tree, the production admission collector and parser, the raw-evidence writer, `KvSampledBackend` | the engine (`FakeEngine`: answers at once, writes the three admission events per request that the patched vLLM would write); warm-up and drain (hook runners, no warm-up request is sent); the sampler process (a recorder); preflight, qualification and calibration files (seeded by the existing operator-workflow fixture); tokenizer (synthetic) |

Each run is cut to 12 attempts through the runtime config (`attempt_budget_override`,
`completion_target_override`), which the production collect already supports. One rehearsal
takes about 25 s because the eleven open-loop runs are paced in real time.

## 2. Step 8 — what the rehearsal shows (verified by running)

| Requirement | Result |
|---|---|
| Collect completes | exit 0; 26 of 26 runs `COMPLETE / OK`; every bundle `raw_evidence.status = CAPTURED`, admission join valid, 12 observations and 12 request rows per run; 312 requests reached the engine |
| Both execution gates | gate (i) `v4_final_config_refusal` and gate (ii) `v4_e5_receipt_refusal` are each called once on the collect path and return no refusal (the pilot has no FINAL stage and no E5 run). Their refusals are covered by the existing unit tests, not end to end: a refusing case needs a frozen FINAL campaign, which this fixture does not build |
| Gamma run treated as open loop | `PILOT-E6/BURST075` is executed with adapter `open_loop_precomputed`, as the ten Poisson runs are (11 open-loop, 10 sequential, 5 closed-loop). Its planned send offsets are the frozen Gamma schedule of the main manifest; its warm-up and measurement schedules are in the frozen-schedule manifest |
| E6 reuse | the E6 run sends the prompts of `OPEN-DEV-LONG/RHO075` (same texts at the engine) with its own arrival offsets |
| Sampler pair | `OPEN-DEV-NOSAMPLER/RHO092` has the prompts and the planned offsets of the first 12 attempts of `OPEN-DEV-LONG/RHO092` |
| Sampler per run | exactly one sampler start and one stop around each of 25 runs, in run order, never two at once; the start precedes the run's first send and the stop follows its last; argv is `kv-sample --interval 1.0 --out logs/kv-sampler/<run>.jsonl`; no sampler for the sampler-off run, which is measured all the same |
| Model routing | requests of 3B runs are sent under the model name `external3b`, 7B runs under `main7b` |

Not covered by step 8: the frozen warm-up schedule executed against an engine (warm-up is a
hook here; the existing `tests/test_warmup_clock_contract.py` covers that path for v3), the
real sampler process (covered against a local fake endpoint in `tests/test_nvidia_kv_sampler.py`),
`estimate` (calibration files are seeded), 3B receipt sealing and the accepting FINAL freeze
of the original step-8 list (they need a FINAL campaign; not part of the instruction of today).

## 3. Reader and report

### 3.1 Fields

| Check | Field | Source in the bundle |
|---|---|---|
| M2 | preemption count per request | `outcome.request_rows[*].preemption_count`; a row without it makes the check `NOT_COMPUTED` |
| M7 | observations on the output-cap fallback | recomputed with the runtime's own condition (`build_request_rows_from_observations`: no integer count, neither `output_tokens_actual` nor `output_tokens` present, observation completed). Also reported, separately: completed observations that ended at the cap with a reported count |
| M4 | planned send offset; send time; origin | `observations[*].scheduled_offset_s`; `observations[*].client_send_ns`; **the origin is not in the bundle** (F1) |

The reader opens only the runs that `campaign_rows.load_rows` selected (TRAIN and SELECTION,
under `raw/`), re-checks each bundle against the ledger hash and the trace sidecar against the
hash in the bundle, and never opens `sealed-final/`.

### 3.2 Report

`python -m analysis.preregistered.measurement_report_v4 --campaign-dir <dir> --asset-root <dir> --out <file>`
(exit 1 when a blocking check fails, 2 when the output exists). Per run: M1, M2, M3, M4, M5, M6,
M7, M9. Per campaign: M8 (one row per model and split) and the sampler pair. The builder raises
if a run lacks one of the eight rows. A run that is not usable (ledger or bundle not COMPLETE,
raw evidence not captured) keeps its eight rows as `NOT_COMPUTED` with that cause; a FINAL run
is listed as `NOT_COMPUTED` ("FINAL run, not opened").

On the rehearsal tree: 212 rows; 159 PASS, 0 FAIL, 53 NOT_COMPUTED.

| Check | Rehearsal tree | Cause when not computed |
|---|---|---|
| M1, M2, M5, M6, M7, M9 | computed on 26 of 26 runs, all PASS | — |
| M8 | computed for 7B TRAIN, 7B SELECTION, 3B TRAIN | — |
| M3 | not computed, 26 runs | the fake sampler writes no file (25 runs); sampler off by design (1 run). Computed in a test from sampler files written by hand |
| M4 | not computed, 26 runs | 11 open-loop runs: no measurement origin in the bundle (F1); 15 runs: not open-loop |
| Sampler pair | not computed | needs M4 of both runs (F1) |

The PASS rows say that the tooling computes the check on a tree written by the production
runtime; with a fake engine they say nothing about vLLM (W, S and T are constants of the
fixture, N is always 8).

### 3.3 Choices made here (not signed; say if any should change)

1. **Outcome mapping.** The instruction gives three outcomes; the signed checks have more
   statuses. `REPORTED` (a check without a pass criterion) → PASS. `FLAGGED` (M2 above 0.1 %,
   M9 above 1 %), `INCOMPLETE` (M3 with fewer samples than 80 % of the seconds) and
   `INCONCLUSIVE` (sampler pair) → FAIL, conservative, with the original status kept in
   `details.status`. A separate `blocking` flag marks the FAILs that stop something by the
   signed consequences: M1 and M5 (run unusable), M4 where its criterion binds.
2. **M4 scope.** The lag is computed for every open-loop run; the 5 ms criterion is `blocking`
   only at ρ of 0.92 or above and for Gamma runs (DR-4: "at ρ 0.92 and for every E6 run").
3. **M6 is computed here**, by calling the reconstruction gate of the service-rate estimator
   (`analysis.main.service_rate.running_trajectory`) on the run's stored trace segment. The S8
   module text said M6 "is not duplicated here"; a row that only pointed elsewhere would have
   been a check that is absent in practice.
4. **M7 with a non-zero count is FAIL** (non-blocking): R3.10 says the pilot must show the
   fallback branch is never taken.
5. **M8 is grouped by model and split** (N depends on the model), on NATURAL_EOS rows of the
   four MIX1 marks. The E6 and sampler-off runs reuse request sequences, so their prompts are
   compared with those of their source runs too.
6. **M9 counts unsent attempts** (`outcome.unsent_count`) as unresolved.
7. **Sampler pair** is identified by stage names (`OPEN-DEV-NOSAMPLER` against
   `OPEN-DEV-LONG` with the same model and seed) and is refused as a pair (FAIL) when the
   planned offsets of the two runs differ.

## 4. Findings

**F1 — the measurement origin is not recorded (blocks M4 and the sampler pair).**
`NvidiaRuntime.execute_run` takes the origin of an open-loop run as
`run_origin_s = self.watchdog.sync_clock()` (`src/paper1/nvidia_runtime.py:7812`,
`time.monotonic`) and sends request *i* when that clock reaches `run_origin_s + offset_i`. The
value is not written anywhere. The send time is stamped by the backend with
`time.perf_counter_ns()` (`src/paper1/backends/openai_stream.py:223`). A bundle therefore holds
`client_send_ns` and `scheduled_offset_s` but not the origin, and "send time minus planned send
time, both from the run origin" cannot be formed. Verified by running: no bundle of the
rehearsal has an origin; inferred from reading: the same holds for the HTTP path, which shares
`execute_run`. The reader takes `outcome.measurement_origin_ns` when present and computes M4
and the pair by the definition (shown by a test on a tree whose bundles were given an origin);
it computes no substitute otherwise.

**F2 — an open-loop run without a frozen measurement schedule is paced silently at 10 ms.**
Seen in the first rehearsal attempt (verified by running): the seeded fixture had a stale
`qualification/skeletons.json`; `freeze` built `scenario_freeze.schedules` from it, so none of
the eleven pilot runs had an entry, and `execute_run` fell back to `offset_i = 0.01 · i`
(`nvidia_runtime.py:7822`, also `:7803` and `:7856`). All eleven runs ended `COMPLETE / OK`,
with the frozen-schedule directory (built from the asset tree) saying something else and no
check comparing the two. In production the file is written by `estimate` from the asset tree,
so the fallback should not be reached; but nothing refuses a run when it is (a stale file after
a config change would be enough), and the result is a run at about 100 requests per second
labelled with its nominal ρ. Whether the HTTP path has another guard was checked by reading
only: none found. The rehearsal now freezes from the asset tree's skeletons, and a test asserts
that the planned offsets are the frozen ones and not the fallback.

**F3 — minor, not on the production path.** For a stream backend without `generate`, the
runtime passes `api_queue_ms = None` explicitly into `_extract_api_durations`, which then does
not fall back to `raw_metrics` (`dict.get` with a present key), and the run fails with
`API_DURATION_MISSING`. The production backend has `generate`; the fake engine uses it too.
Not changed.

**Observation, not a finding yet.** The generator waits with
`abort_event.wait(timeout=min(0.01, rem_s))`. On this Mac the relative lags between sends of a
run were several ms, up to about 20 ms. That is a property of macOS timed waits, engineering
evidence only, and says nothing about the Linux pod; it is the reason M4 has to be measured in
the pilot rather than assumed.

## 5. Decisions asked

**D1 (needed for M4). Record the measurement origin.** Proposal: in the open-loop branch of
`execute_run`, immediately after `run_origin_s = self.watchdog.sync_clock()`, read
`time.perf_counter_ns()` once and write it as `outcome.measurement_origin_ns` (the clock that
stamps `client_send_ns`). One clock read before the first send, no change to pacing, to any
estimator or to any existing field. It touches the measurement path and adds a field to the
run bundle, so it is not done without approval; the raw-evidence verify / rebuild tests and
the pinned bundle expectations have to be run against it, and a test must show the pacing is
unchanged. Until then M4 and the sampler pair are `NOT_COMPUTED` in every report, including
the pilot's.

**D2 (guard for F2). Refuse instead of falling back.** Proposal: `collect` refuses an
open-loop run of a campaign v4 whose `scenario_freeze.schedules` has no entry for it or fewer
offsets than its attempt budget, and the freeze refuses when its measurement offsets differ
from the MEASUREMENT rows of the frozen-schedule directory. Measurement path, v4 only; not
done without approval.

## 6. Tests run

Python 3.12 (main `.venv`), `PYTHONPATH=src`, in the worktree, 2026-11-16:

- `tests/test_nvidia_v4_pilot_collect_e2e.py` alone: 15 passed (about 25 s).
- With the related suites (`tests/analysis`, `test_v4_measurement_checks`, `test_nvidia_v4_pilot`,
  `test_nvidia_kv_sampler`, `test_nvidia_v4_execution_gates`, `test_nvidia_v4_freeze_estimate_e2e`,
  `test_nvidia_workload_v4`, `test_nvidia_v4_cap_cal_label_free`, `test_nvidia_patch_evidence_gaps`,
  `test_nvidia_remediation_audit`): 1 024 passed, 0 failed (34 min).
- `ruff check` on the four new files: clean. `git diff --check`: clean. The release hash sync
  changed nothing (no tracked release source was edited).

Not run: the full suite (last full run `780a8d8`).

## 7. After the signature of D1 and D2 (2026-11-16)

Signed record with the implementation tables and the deviation log:
`docs/decisions/2026-11-16-paper1-v4-measurement-origin-and-schedule-guard.md`. The four
choices of §3.3 are accepted; the sampler pair joined the blocking set. §3.2 and F1 above
describe the tree before D1 and are kept as written.

Rehearsal re-run with D1 and D2 in place (verified by running, Mac, fake engine):

| | Before (4b5026e) | Now |
|---|---|---|
| Collect | 26 / 26 `COMPLETE / OK` | same; every bundle passes `verify_run_evidence`, the eleven open-loop ones with origin and schedule evidence |
| M4 | not computed, 26 runs | computed on the 11 open-loop runs; not computed on 15 (not open-loop) |
| Sampler pair | not computed | computed |
| Report rows | 159 PASS, 0 FAIL, 53 NOT_COMPUTED | 160 PASS, 11 FAIL, 41 NOT_COMPUTED (M3: 26, no sampler file; M4: 15) |
| F2 state (stale `skeletons.json`) | 11 runs `COMPLETE / OK` at 10 ms spacing | `freeze` refuses; with the freeze check switched off, `collect` refuses before any request; the runtime refuses too |

**The 11 FAIL rows are M4 on this Mac, and they are the point of having M4, not a result.**
p99 generator lag between 12.6 and 43.2 ms per run (12 requests each, limit 5 ms); the
*smallest* lag of a run is between 3.1 and 9.7 ms, so part of it is a fixed delay between the
planned time and the stamp of `client_send_ns` (the wait loop wakes in steps of up to 10 ms,
then the request is handed to a worker thread, an event loop is started, and only then the
backend stamps the send). This is engineering evidence from macOS with a fake engine; it says
nothing about the pod. It does say that M4 can fail for a reason that sits in the generator
and not in the engine, and that the pilot's M4 has to be read before DEV, as DR-4 requires.
The sampler pair came out PASS here (difference −1.1 ms over 12 pairs), which with 12
requests and a fake sampler means only that the computation runs.

Tests (Python 3.12, `PYTHONPATH=src`, worktree): `tests/test_nvidia_v4_pilot_collect_e2e.py`
25 passed; `tests/test_nvidia_v4_origin_and_schedule_guard.py` 7 passed; **full suite: 3 660
passed, 15 failed in 50 min — the 15 are the baseline set of this worktree** (13 in
`test_engine_overhead_child_environment.py`, 1 in `test_engine_event_launcher.py`, 1 in
`test_engine_overhead_prepare.py`; `pyarrow` is not installed in the main `.venv`), no new
failure. Release hashes synced (three sources under `src/paper1/` changed).
