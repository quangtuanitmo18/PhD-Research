# Paper 1 — campaign v4: a rehearsal on the A100 before the pilot

- **Date:** 2026-11-20
- **Status:** SIGNED 2026-11-20 — Tran Quang Tuan (quangtuanitmo18). Implementation in pass 2d.
- **Why:** two A100 attempts stopped early (CPU quota at C3; two preflight defects at O06,
  `docs/evidence/stage-c-attempt2-2026-11/`). Everything after O06 (vLLM start, HTTP streaming,
  samplers, admission logs, trace persistence, freeze, collect, export, verify-copy, measurement
  report, diagnostics) has never run on a real GPU. An audit of host-touching code (2026-11-20)
  found further paths reached by tests only through fakes. The researcher asked for a short but
  sufficient rehearsal ("diễn tập ít thôi mà đủ").
- **Scope:** a run mode of the harness that produces no evidence. It changes nothing for real runs and
  touches no estimator, split, threshold, workload, source digest, hardware contract or measurement
  path of a real campaign.

## 1. What the rehearsal must prove

Each code path of O06–O12 runs once on the A100 SXM 80 GB with the pass-2d image, the pinned
release and the real probes:

| Step | Rehearsal does |
|---|---|
| O06 preflight | real probes; each probe result is read; **expected failures: none** |
| O07 qualify | the full qualification probes (vLLM start, health, streaming, admission, samplers) |
| O08 estimate | all cells at reduced targets (§3) |
| O09 cost approval, approvals, freeze | with the sign helpers, as on the pilot |
| O10 collect | five runs: CL-MIX1 K04 (closed loop), OPEN-DEV RHO092 (with sampler), OPEN-DEV-NOSAMPLER RHO092, PILOT-E6 BURST075 (Gamma generator and request reuse), CL-MIX1-3B K04 (model switch) |
| O11–O12 | export, `verify-copy` to the Mac, the backup step |
| analysis | `analysis/preregistered/measurement_report_v4.py` (with `measurement_checks_v4.py`) and `analysis/preregistered/diagnostics_v4.py`, with `--rehearsal` (§5) |

## 2. What is relaxed (only this)

1. The completion targets and attempt budgets of cells, scaled down (§3).
2. The stage time and money caps, set lower (§4).

Nothing about hardware is relaxed: GPU name, GPU memory, vCPU, RAM, disk, driver, listeners,
foreign GPU processes, release and image digests, model revisions and weight digests, admission and
trace checks, sign-off files and schedule digests all apply exactly as for the pilot.

## 3. Reduced targets

Rehearsal targets are `max(20, ceil(0.05 × completion_target))` per cell, with attempt budgets
scaled the same way; warm-up uses its configured minimum. The scaled values are computed by the code
from the pinned config and written into the rehearsal manifest; the pinned config is not edited.

## 4. Caps

qualify 3600 s / 3 USD; estimate 3600 s / 3 USD; collect 5400 s / 4 USD (five runs, each with at
least 100 warm-up completions, one vLLM restart for 3B); the whole rehearsal 3 h / 7 USD, watched
by the researcher.

## 5. Isolation (rehearsal output can never become evidence)

1. Enabled only by an explicit `--rehearsal` flag at `init-campaign`; never by runtime-config or an
   environment variable. The campaign id gets the suffix `-rehearsal`, and the campaign directory
   must be under `/workspace/rehearsal/`.
2. `init-campaign --rehearsal` writes a marker file `REHEARSAL_NOT_EVIDENCE` and sets
   `"rehearsal": true` in the ledger; every later command reads both and refuses if they disagree.
3. Every JSON the harness writes in a rehearsal campaign carries `"rehearsal": true`.
4. Freeze and collect run inside the rehearsal campaign, and the frozen manifest carries
   `"rehearsal": true`. `measurement_report_v4` and `diagnostics_v4` may read a rehearsal campaign
   **only** with an explicit `--rehearsal` flag; their outputs are flagged rehearsal and written only
   under `~/paper1-results/rehearsal/`. Model fitting, freeze records, evaluation and verdicts,
   DEV/FINAL/main paths and `verify-copy` into the repo's evidence tree refuse a campaign with the
   marker, the ledger flag or a rehearsal-flagged manifest.
5. A real campaign refuses to start or run if its directory, ledger or manifest carries any rehearsal
   marker or flag; a rehearsal campaign refuses any directory outside `/workspace/rehearsal/`.
   Tests cover both directions.
6. **Rehearsal numbers are never cited and never used for any decision** except whether the code
   runs (go/no-go). The sample-size record uses pilot data only, as signed.

## 6. Machine and sequence

The A100 SXM 80 GB of the pilot, Secure Cloud, on-demand, created through the API with
`gpu.minVcpuCountPerGpu` 20 and template `paper1-harness-<pass-2d digest>`.

Same-pod sequence:

1. Rehearsal O06–O12 under `/workspace/rehearsal/` (about 2 h).
2. **Go/no-go gate**: Claude Code reads every probe result, qualify, estimate, freeze, the five
   collect runs, export, verify-copy, the measurement report and the diagnostics (with
   `--rehearsal`); the researcher reviews. The pod keeps billing during the review (15–30 min).
3. Go: `init-campaign nvidia-campaign-v4-pilot` on the same pod and run O06–O13 with the pilot caps
   (36 h / 85 USD). No-go: terminate, fix on the Mac, re-rent.

## 7. Time and cost (estimate, not measured)

Code and tests about 2–3 h, in the same image build as the rest of pass 2d. Rehearsal about 2–3 h of
A100 time, about 5–7 USD.

## 8. Sign-off

- [x] Rehearsal on the A100 SXM, as in §1–§7 — signed by: Tran Quang Tuan (quangtuanitmo18) —
  2026-11-20 (relayed in chat; it replaces the draft with GPU-name/VRAM relaxation and four
  changes: five collect runs, `--rehearsal` analysis reading, flag only at `init-campaign` with
  tests both ways, no expected preflight failures).

## 9. Amendments (signed 2026-11-20, Tran Quang Tuan (quangtuanitmo18), relayed in chat)

### 9.1 Same campaign id, flags on key documents (adjustments 1 and 2)

- The rehearsal keeps the campaign id (`nvidia-campaign-v4-pilot`); isolation rests on the directory
  (`/workspace/rehearsal/`), the marker `REHEARSAL_NOT_EVIDENCE` and the runtime-config flag, which
  must agree. §5.1's id suffix is dropped.
- `export` of a rehearsal campaign writes under `/workspace/rehearsal/exports/`; the archive file
  name carries the suffix `-REHEARSAL`; the archive manifest carries `"rehearsal": true`.
  `verify-copy` prints `REHEARSAL` and accepts only a destination under `~/paper1-results/rehearsal/`.
- `"rehearsal": true` is written on key documents only (stage manifests, signing requests, frozen
  manifest, every bundle's run manifest, report and diagnostics outputs), not on every JSON. Test:
  a rehearsal bundle copied into a real campaign directory without the marker is refused by
  `verify`, `collect` and the analysis entry points, based on the run-manifest flag.

### 9.2 Option A replaces the full O06–O12 rehearsal

Qualify, estimate and freeze do not shrink with cell targets (calibration windows, 2–5 h in the
plan); rehearsing them would double that time or require shrinking signed calibration windows
(option C, **rejected**). Sequence on one A100 pod:

1. Real pilot O06–O09 (preflight, qualify, estimate, freeze) under `/workspace/campaigns/`.
2. `init-campaign --rehearsal --from-frozen <pilot campaign dir>` creates the rehearsal campaign under
   `/workspace/rehearsal/`, copying the pilot's frozen outputs **read-only**; the rehearsal writes
   nothing under the pilot directory (test: hashes of every file in the pilot directory identical
   before and after a rehearsal).
3. Five collect runs at the §3 reduced targets (§1 O10 list), export, `verify-copy`, measurement
   report and diagnostics with `--rehearsal`.
4. Go/no-go gate (Claude Code reads every output; the researcher reviews).
5. Real pilot collect O10–O13 with the pilot caps (36 h / 85 USD; per-step caps as signed).

Rehearsal caps: **1.5 h / 4 USD**. §1 rows O06–O09 and §4's qualify/estimate caps no longer apply to
the rehearsal (those steps run once, as the pilot).

### 9.3 Target overrides

`completion_target_override` and `attempt_budget_override` in a runtime-config are **forbidden in
every real v4 campaign** and allowed only in a rehearsal campaign; tests both ways. Without this the
signed sample size could be changed through runtime-config unnoticed.

The researcher asked to keep the rehearsal moderate ("diễn tập vừa thôi"): five runs, reduced
targets, one pass.

### 9.4 About 30 minutes: four runs, cap 45 min / 2 USD

The researcher asked for a rehearsal of about 30 minutes ("diễn tập tầm 30p thôi đc ko", agreed
"OKE", 2026-11-20). The 7B closed-loop run CL-MIX1 K04 is dropped: CL-MIX1-3B K04 already covers the
closed loop and the model switch. The four rehearsal runs: OPEN-DEV RHO092 (with sampler),
OPEN-DEV-NOSAMPLER RHO092, PILOT-E6 BURST075 (Gamma generator and request reuse), CL-MIX1-3B K04.
Warm-up keeps the configured minimum (100 completions; signed config, not reduced). Expected
25–35 min (inferred, not measured). Rehearsal cap: **45 min / 2 USD** (replaces 1.5 h / 4 USD of §9.2).

### 9.5 Cap kept at 45 min (researcher, 2026-11-20: "Giữ 45 phút")

The cap stays 45 min / 2 USD after the reviewer's concern that a low cap can stop the rehearsal
early. Reading rule at the go/no-go gate: a rehearsal stopped by the cap
(`BUDGET_CEILING_EXCEEDED`) is **inconclusive, not a no-go**; it says nothing about the code. The
gate then reads what did run (the vLLM startup events, the completed runs) and the researcher
decides whether to go to the pilot collect or to rerun the missing rehearsal runs. Only an error in
the code path (a refused command, a crash, a failed check) is a no-go.

Observed behaviour (test `test_rehearsal_resume_after_the_cap`, tests only, no src change, 2026-11-20):
after `BUDGET_CEILING_EXCEEDED` a second rehearsal collect with the same cap makes no progress (the used
time is cumulative in the ledger); a `PARTIAL` run is not retried; with room left under a larger cap the
not-started runs do complete. On the pod the rehearsal cap is fixed, so a capped rehearsal is not
rerun: it ends INCONCLUSIVE and the researcher decides; if the 3B run was cut, the 3B switch is first
exercised in the real pilot (with the pilot's own caps). No src defect was found.

## Erratum 2026-11-20: signer name (appended; the text above is not edited)

The signer recorded above as `Tran Quang Tuan (quangtuanitmo18)` is the researcher **Nguyễn Quang Tuấn**
(GitHub `quangtuanitmo18`); the name was written wrongly by Claude Code. The sign-offs were given by the
researcher in chat and stand. From 2026-11-20 every signed file uses the signer string
`Nguyen Quang Tuan (quangtuanitmo18)` (chosen by the researcher).
