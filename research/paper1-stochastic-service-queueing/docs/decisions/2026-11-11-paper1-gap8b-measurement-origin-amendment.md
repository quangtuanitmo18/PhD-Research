# Paper 1 methodology amendment: Gap 8B — measurement origin and queue initial condition — 2026-11-11

**Status: SIGNED by the researcher in chat on 2026-11-11 ("Duyệt cả hai"): Option 8B-1 approved. Implemented at ced2b22, merged to `main` in PR #3 (a5d9f35).**
Sub-choice taken as the recommended default unless the researcher states otherwise: `FROZEN_WARMUP_PREFIX_MIN`
is kept as a diagnostic-only variant with the departure-anchored origin (§4.4), not deleted.
Implementation (§5) was done at ced2b22 (merged to `main` in PR #3, a5d9f35);
the supervisor delegated the no-objection to the researcher (reported in chat 2026-11-11; see
"Supervisor response" at the end).
Category B per `reconciliation_and_gap_audit_report.md` §7.5: the choice changes the queueing
initial-condition definition and therefore the alignment between Q0/Q1 predictions and the
measured Q2 reference. No code change is authorized by this text; the sign-off table in §6 is
the authorization, and implementation is a separate step.

- Context: audit report §4.8 (Gap 8, sub-issues 8A/8B/8C), §3 matrix rows Gap 8, §7.5;
  T9 plan §4.3 decision D2; NVIDIA runbook §7 (drain / empty start, line 211) and §16.1 item 7;
  research design §11.3 ("queue drift, finite-window sensitivity and completion accounting
  must be checked"); WP5 Q1-state record field F11 and gate G7, which this record unblocks.
- Code baseline read: branch `feature/paper1-raw-evidence-v13`, HEAD `c6f3d38`. Gap 8A is
  already fixed at `beed836`. Evidence below is **verified by reading code and documents**;
  no test, GPU, download or billable action was run for this draft.

---

## 1. What the measured system actually does (verified)

| Fact | Where |
|---|---|
| Every cell's warm-up plan sets `drain_before_measurement: True` and labels the window `finite-window empty-start` (`controlled` for closed-loop/sequential). | `src/paper1/nvidia_campaign.py:275–335` (`plan_cell_warmup`) |
| The runner executes warm-up, then `drain_queue`, then `verify_drain_evidence`; the run is marked `FAILED` with reason `DRAIN_FAILED_BEFORE_MEASUREMENT` if the drain is not confirmed. | `src/paper1/nvidia_campaign.py:1100–1156` |
| A drain is confirmed only when `drained is True`, `active_after_drain == 0` and `waiting_after_drain == 0`. | `src/paper1/nvidia_runtime.py:3981–3993` |
| `drain-evidence.json` (schema `paper1-nvidia-drain-evidence-v1`) is a required file of every complete run directory. | `src/paper1/nvidia_campaign.py:1390–1406, 1485–1490` |
| Each phase (warm-up, measurement) has its own monotonic origin; measurement `planned_offset_s` is relative to the measurement phase origin, which starts after the drain. | `src/paper1/nvidia_runtime.py:5921, 6295, 6387` |
| Warm-up and measurement schedules are generated independently per phase with phase-specific seeds; both start at offset 0. | `src/paper1/nvidia_workload.py:1202–1271` |

Consequence: at the first measurement arrival the engine queue is empty and no request is
running. The warm-up changes engine *state* (KV/prefix caches, allocator, clocks), which is
absorbed by the service law `S`; it leaves no *queue backlog* at the measurement origin.

## 2. What the simulators currently do (verified)

`QueuePolicy.initial_condition` accepts two labels (`service_model.py:333`):

- `FINITE_WINDOW_EMPTY_START` (default, `service_model.py:295`): `_prepare_scenario_attempts`
  returns no warm-up attempts (`queue_models.py:480–484`); both simulators start at `t = 0`
  with an empty system and simulate measurement attempts only.
- `FROZEN_WARMUP_PREFIX_MIN`: the first `warmup_min_completions` planned warm-up attempts are
  simulated first; the measurement origin is `meas_origin_s = max(last warm-up planned
  offset, warmup_min_s)` (`queue_models.py:553–556`, `:712–717`), i.e. anchored at the last
  warm-up **arrival**, not at warm-up **completion**. Q1-serial carries `free_at` across the
  origin (`:542–568`); Q1-state carries the active departures across it (`:718–722`). Warm-up
  service that is still running at the origin is therefore charged to the first measurement
  waits.

The two labels are not two views of the same system. Under `FROZEN_WARMUP_PREFIX_MIN` the
simulator predicts a queue that the runner, by construction and by verified evidence, never
presents to the measurement phase. That is Gap 8B. The T9 plan (§4.3, D2) already recommended
option A (empty start) and left the choice to the frozen policy; nothing in the release
manifests fixes the value (only the code files carry both labels).

Related:

- Gap 8A (fixed at `beed836`) made the tie order consistent between the two simulators; it
  did not decide where the origin is.
- Gap 8C (`build_queue_scenario` rejects `WARMUP` rows in `bundle["records"]`,
  `evaluate.py:359–379`) is consistent with the decision below, because warm-up outcomes are
  never needed by the simulator.
- Under `FROZEN_WARMUP_PREFIX_MIN` the evaluator additionally requires every warm-up mark to be
  inside S0 support (`evaluate.py:1736`, `:4246`). Warm-up prompts are not predicted, so this
  is an unnecessary coupling that the decision below removes from the main pipeline.

## 3. Options

| Option | Definition | Assessment |
|---|---|---|
| **8B-1 (recommended)** | The measurement origin **is** the drained empty state. Campaign-valid scenarios (`arrival_source = FROZEN_CONCRETE_SCHEDULE`) are simulated with `FINITE_WINDOW_EMPTY_START` only, and a bundle is a valid Q2 reference for that simulation only if its `drain-evidence.json` passes `verify_drain_evidence`. `FROZEN_WARMUP_PREFIX_MIN` is kept solely as a labelled diagnostic variant (allowed with `DIAGNOSTIC_REPLAY` only), and if kept its origin is redefined to `max(last warm-up departure, warmup_min_s)` so that it is a pure "engine warm" sensitivity, not a backlog injection. | Matches §1 exactly; no outcome of the warm-up (observed or simulated) enters the prediction; removes the S0-support coupling on warm-up marks; the Gap 8A `K = 1` reduction holds trivially. Finite-window transient mismatch against the stationary Q0 mean remains a declared limitation (runbook §7), not a defect. |
| 8B-2 | Keep `FROZEN_WARMUP_PREFIX_MIN` as the main-pipeline condition but anchor `meas_origin_s` at warm-up completion in both simulators. | Yields an empty system at the origin, so measurement outcomes are identical in distribution to 8B-1, but consumes extra RNG draws (changes replication streams), keeps the warm-up S0-support requirement, costs more compute, and simulates warm-up service that is never scored. No scientific content beyond 8B-1. |
| 8B-3 | Status quo (origin at last warm-up arrival, carry-over). | Rejected: contradicts verified drain evidence; charges unobserved warm-up service to measurement waits; biases every waiting-time prediction upward at the window start; makes Q1 predictions depend on the warm-up schedule length, which the runbook forbids as a predictive input. |

## 4. Decision (proposed): 8B-1

1. **Definition.** For every campaign-valid scenario the queueing initial condition is the
   drained empty state at the measurement phase origin: no resident request, no waiting
   request, measurement arrivals at their frozen `planned_offset_s` from `t = 0`.
   Label: `FINITE_WINDOW_EMPTY_START`.
2. **Evidence binding.** `build_queue_scenario` (or the bundle verifier that feeds it) must
   check the run's drain evidence (`drained = True`, `active_after_drain = 0`,
   `waiting_after_drain = 0`, schema `paper1-nvidia-drain-evidence-v1`) and record its digest in
   the scenario lineage. A `FROZEN_CONCRETE_SCHEDULE` bundle without passing drain evidence is
   not an empty-start reference: its strata are reported as `UNSUPPORTED_INITIAL_CONDITION`
   with no Q0/Q1 number. No fallback to the warm-up prefix.
3. **Policy validation.** `QueuePolicy.__post_init__` rejects
   `initial_condition = "FROZEN_WARMUP_PREFIX_MIN"` when `arrival_source =
   "FROZEN_CONCRETE_SCHEDULE"`. The combination is allowed only with `DIAGNOSTIC_REPLAY`, and
   outputs under it carry the diagnostic label already enforced for replay.
4. **Diagnostic variant origin (if retained).** In both `simulate_scenario_serial` and
   `simulate_scenario_state`, `meas_origin_s = max(last simulated warm-up departure,
   warmup_min_s)`. Both simulators must use the identical rule so that the Gap 8A `K = 1`
   agreement also holds for the diagnostic variant. The researcher may instead choose to delete
   the variant (☐ in §6).
5. **Reporting.** Every queue output keeps the regime label `finite-window empty-start`; the
   manuscript states that Q0's stationary mean is a baseline that can carry transient mismatch
   and that the simulators reproduce the protocol's empty start, not a stationary regime.
6. **WP5 contract.** Field F11 of the WP5 Q1-state record resolves to
   `FINITE_WINDOW_EMPTY_START`; gate G4 (reduction) and G6 (drift and completion accounting)
   are evaluated under this condition.

## 5. Implementation scope after sign-off (Category B)

- `analysis/main/service_model.py`: policy validation of item 3; the default is already
  `FINITE_WINDOW_EMPTY_START`.
- `analysis/main/evaluate.py`: drain-evidence binding of item 2; drop the warm-up S0-support
  check from the `FROZEN_CONCRETE_SCHEDULE` path (`:1736`, `:4246` become diagnostic-only).
- `analysis/main/queue_models.py`: origin rule of item 4 in both simulators, or removal of the
  prefix branch if the researcher chooses deletion.
- Tests (RED first): (a) a `FROZEN_CONCRETE_SCHEDULE` scenario with passing drain evidence
  gives a zero wait for the first measurement attempt in both simulators across all
  replications; (b) a bundle without drain evidence yields `UNSUPPORTED_INITIAL_CONDITION` and
  no number; (c) `QueuePolicy(FROZEN_WARMUP_PREFIX_MIN, FROZEN_CONCRETE_SCHEDULE)` raises;
  (d) if the variant is retained, serial and state agree at `K = 1` under the new origin.
- Digest consequence: all three files are release-tracked; `environment/nvidia/release.json`
  must be re-synced in the pending v13 release together with the Gap 8A change. v12 is not
  touched.
- No frozen SELECTION or FINAL evidence exists yet, so no reported number changes; the
  reconciliation report §7.5 and the WP5 record are updated to cite this decision.

## 6. Sign-off

| Item | Decision | Researcher signature / date |
| :--- | :--- | :--- |
| Measurement origin = drained empty state; main pipeline uses `FINITE_WINDOW_EMPTY_START` only (§4.1–4.3) | ☑ approve | Thanh, 2026-11-11 (chat) |
| Drain-evidence binding; missing evidence → `UNSUPPORTED_INITIAL_CONDITION` (§4.2) | ☑ approve | Thanh, 2026-11-11 (chat) |
| `FROZEN_WARMUP_PREFIX_MIN`: ☑ keep as diagnostic with departure-anchored origin (§4.4) ☐ delete | recommended default | Thanh, 2026-11-11 (chat; default, may be overridden) |
| Reporting wording (§4.5) | ☑ approve | Thanh, 2026-11-11 (chat) |
| WP5 record F11 resolves to `FINITE_WINDOW_EMPTY_START` (§4.6) | ☑ approve | Thanh, 2026-11-11 (chat) |
| Supervisor no-objection | delegated to the researcher (as reported in chat); treated as no-objection | Thanh, 2026-11-11 |

## Supervisor response (recorded 2026-11-11)

- **Source:** the researcher's statement in chat on 2026-11-11, quoted verbatim: "b tự quyết đi, thầy bảo
  tự quyết" (on the real-prompt workload amendment) and "oke" (on sending this record together with
  the other signed records for the same no-objection). This is *as reported by the researcher; it is
  not the supervisor's own words*, and no verbatim supervisor text exists. The form of the exchange was
  not stated.
- **Interpretation:** the supervisor delegated the decision to the researcher. Consistent with §4 of
  `2026-11-10-paper1-real-prompt-workload-amendment.md`, the delegation is treated as the no-objection
  this record required, and the researcher's signature above stands as the decision.
- **Not confirmed:** whether the supervisor read this record; its content remains to be communicated
  to the supervisor and is reported in threats to validity regardless.
