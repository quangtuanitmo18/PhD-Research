# R2 run 3: three-campaign rehearsal on the fake vLLM engine (2026-12-14)

Fake-engine rehearsal on the Mac. This is engineering evidence only: not NVIDIA evidence and not a finding. FINAL was never opened.

- Branch `feature/paper1-main-campaign-code`.
- Base `0de56d4`. The pod side ran at `aa33550`; the Mac side at `aa33550`.
- Release descriptor `4728feac…`, unchanged, so no re-sync was needed: all 104 tracked digests matched.
- Assets: `~/paper1-builds/assets-4728feac`, built with `prepare-assets --require-full-weights` (FULL_WEIGHTS_READY, offline).
- Harness venv: `t3-harness-venv-r2run3`, an installed-layout copy. The `-iii` copy named in the brief has no `paper1ctl` and no `paper1` package, so a copy of `t3-harness-venv-r2run2` was used, with `src/paper1` re-copied byte-identical and the shebangs re-pointed.

## Verdict

**FAIL / STOPPED.** Two new production defects block the run: D8 (pod, FINAL sealed collect) and D9 (analysis, top-up rows). A Category B gap, D10, blocks the FEWER path. None of these was fixed: they are in `src/paper1/` and `analysis/main/`, and D10 needs a signed record.

| Pass point | Result |
|---|---|
| 1. Default path through FINAL's end + item 54 check | **Not met.** DEV, DEV-3B, the top-up and FINAL front, freeze and `qualify --model` (both models) all PASS. **FINAL `collect --model` REFUSED (D8)**, so stop-owned PASS, `stage --scope closing` PASS, `closing-check` REFUSED `AUTH_IS_NONE` (no ledger), and the FINAL export REFUSED (no ledger). The item 54 admission-defect check ran on the DEV, DEV-3B and top-up archives: `admission_evidence_defects: 0` each, rc 0. |
| 2. D6 (d) | **Met** (attempt 2). Details below. |
| 3. Top-up stage reaches its gate | **Pod side met.** Selection, self-qualification (A/B/C 811 s, `qualify --model main7b` 277 s), collect (1 run, COMPLETE, SEALED), export and verify-copy all PASS. **Gate before/after: not met.** `coverage_gates_v4 --topup-campaign-dir` REFUSED (D9). At tiny size the gate would not flip anyway (Q41 unit reproducer). |
| 4. Mac side to `evaluate` | **Not met.** Coverage gates ran (7B and 3B: rc 1, DISTINCT_PROMPTS_PER_MARK, C_ADM_LEVELS and HAZARD_SUPPORT fail). 7B `fit-dev` with the top-up REFUSED (D9); without the top-up it REFUSED (D10). Everything after it is NOT RUN: wp5-attest G1/G3/G6, wp5_gates, wp5-contract, freeze, 3B fit, G1-3B, freeze-3b, evaluate and display. G4 and G7 do not need the fit: both PASS on this checkout at `aa33550`. OPENED lines: 0. |
| 5. Gap 1/6B TRAIN-only report, production B = 2000 | **Partly met.** It ran with `--workers 8` in **1 210 s** on 440 DEV TRAIN rows (20 runs). §1.4 INCONCLUSIVE (reporting only), §1.5 NOT_APPLICABLE (pairs 0), 6B-2 COMPUTED (0 anomalies / 528 observations). It ran without `--dev-fit`, because there is no 7B fit (D10), and without the top-up, because it refused with it (D9). It finished before this bundle was packed. |
| 6. Session-status counts for every run | **Met.** DEV `{SEALED: 43, SESSION_NOT_RECORDED: 1}`: the 1 is the lost run, whose session ended at the unconfirmed stop. DEV-3B `{SEALED: 20}`; top-up `{SEALED: 1}`; FINAL `{}` (nothing collected). |

### D6 (d) details (pass point 2, attempt 2)
- The stall was injected on the first measured request of `OPEN-DEV-RHO040-…-seed47`.
- DEV `collect` stopped: rc 2, CAMPAIGN_NOT_COMPLETE, unconfirmed stop `CLEANUP_DEADLINE_EXCEEDED_AT_PHASE_REQUEST`.
- `stop-owned` PASS; `resolve-unconfirmed-stop` PASS. All four L4 checks passed: lock released, no process references the campaign, no GPU compute process, vLLM port closed.
- **Pre-resume probe: ALREADY_RESOLVED.**
- The resume collect ran the remaining DEV runs (rc 2 as expected: one PARTIAL run).
- **Post-resume probe: NOTHING_TO_RESOLVE** (as the reviewer expected in item 53).
- `loss-check` PASS `UNCONFIRMED_STOP_NOT_REPLACEABLE`. DEV ends 43 COMPLETE + 1 PARTIAL `BUDGET_CEILING_EXCEEDED`, with no replacement named.

## Attempts and harness changes (test code only; commits on the branch)

- **Profile `a6a5ff5`** (addendum, researcher approval 2026-12-14): `--service-profile {estimate,scenario}`. One option feeds the four places the driver passed `SERVICE_TIME_ESTIMATE_ENV`: estimate, `qualify --model`, collect and closing-check. The default `estimate` is unchanged.
- **Tiny loss probe** (`scripts/loss_probe.py`): DEV only, tiny picks plus the lost run, scenario profile. The stall produced the expected unconfirmed stop. Then `resolve-unconfirmed-stop` refused `PROC_SCAN_UNAVAILABLE`, because the Mac has no `/proc`; the pod is Linux and is not affected.
- **Seam `c7a54d1`**: driver mode `resolve-seam`, used only off Linux. It runs the production command with three Mac stand-ins:
  - the process scan over a `/proc`-shaped snapshot of the real `ps` table;
  - the real `lsof` listening ports;
  - the GPU probe answered "no compute process" (FAKED_ON_MAC: no NVIDIA GPU).
- **Probe continued** (`scripts/loss_probe_continue.py`): resolve PASS, L4 PASS, ALREADY_RESOLVED, loss-check PASS. The lost run was the last tiny run, so no resume ran in the probe.
- **Full run, attempt 1** (`a6a5ff5`+`c7a54d1`): DEV `loss-check` REFUSED `LOSS_NOT_AS_FORCED`. The resume clears the stop flags (item 53), but the driver's check still required an open stop; the D6 fixture had kept the flags set.
- **Fix `aa33550`**: the loss check now binds the loss to the resolution record the ledger names (`run_id` = the lost run, four L4 checks passed). On attempt 1's real tree it passes.
- **Full run, attempt 2** (`aa33550`, fresh scratch): the full order, outcomes as above.

## Fast profile and per-stage times (measured)

Profile `scenario`: `FAKE_VLLM_BASE_MS=1000`, `FAKE_VLLM_PER_TOKEN_MS=0.4`.

Measured ceiling on this Mac with `client_ceiling.measured_ceiling_rps`:

| Run | Ceiling (client closed loop, k = 16) | Persist bound | Service time |
|---|---|---|---|
| Attempt 2 | 266.3 rps | 2 316 rps | not lengthened |
| Probe | 257.6 rps | not recorded | not lengthened |

Motivation (from run 2): 88 % of the DEV and DEV-3B collect time was the signed 200-completion warm-up per run, at the estimate profile (200 ms + 10 ms/token, about 5.3 s per request). The warm-up count was not changed.

| Step | Run 2 (estimate profile), s | Run 3 attempt 2 (scenario profile), s |
|---|---|---|
| DEV qualify (A/B/C; chain env, unchanged) | 839 | 824 |
| DEV estimate | 2 643 | 981 |
| DEV collect, 44 runs | 14 801 (44 COMPLETE, attempt 1) | 3 066 + resume 877 = 3 943 (incl. the 330 s stall; 43 COMPLETE + 1 PARTIAL) |
| DEV-3B qualify | 803 | 799 |
| DEV-3B estimate | 2 634 | 979 |
| DEV-3B collect, 20 runs | 6 372 | 1 464 |
| Top-up qualify | 814 | 811 |
| Top-up `qualify --model main7b` + collect | refused (D7) | 277 + 34 |
| FINAL qualify | 1 031 | 1 030 |
| FINAL `qualify --model` main7b / external3b | refused (D7) | 278 / 278 |
| Whole pod-side order | about 8.5 h (attempt 1 18 417 s + attempt 3 12 042 s) | 12 232 s ≈ 3.4 h, stopped at D8 |

## New defects (not fixed; for a ruling)

### D8 (production, pod): v4 FINAL sealed collect demands a model-freeze bundle
`collect --model main7b` and `--model external3b` refuse:

> ValueError: FINAL phase requires a real model freeze receipt file at `<FINAL>/manifest/frozen-models-main7b/freeze-receipt.json`

The cause is in `src/paper1/nvidia_commands.py`:
- In the collect path (about :9099-9122), `if manifest_contract_mode == "FINAL":` calls `resolve_final_model_freeze_paths` and `verify_final_model_freeze_bundle` for every FINAL campaign, v4 included (it only turns off the sibling fallback).
- `prepare_candidate_main_manifest` (:8506-8515) exempts v4 FINAL. That exemption is sample-size record 2026-12-04 §6A.1 C1/C2: a v4 FINAL resolves no model freeze, because the model freezes come after the sealed FINAL collect. `tests/test_nvidia_v4_execution_gates.py::test_v4_final_never_resolves_a_model_freeze_bundle` covers only the candidate manifest.

Likely Category A fix (needs approval and a re-sync): the same `v4_final` exemption in the collect path, plus an in-image test of a v4 sealed collect.

### D9 (production, analysis): top-up rows read with the DEV asset root
Each export carries its own workload inventory, and its scenario freeze pins it:

| Campaign | Workload manifest pinned |
|---|---|
| DEV | `6fd1cf25…` |
| top-up | `7e71357a…` |
| DEV-3B | `d90bbde0…` |

`pipeline_v4.topup_rows_v4` (:1092) reads the top-up rows with the `asset_root` it is given, which is DEV's. So `campaign_rows._require_campaign_inventory` refuses `ASSET_ROOT_NOT_CAMPAIGN_INVENTORY`. The callers are:
- `fit-dev` (:1177);
- `pipeline_v4` :1534 and :2220;
- `coverage_gates_v4` (:174, `topup_loaded_v4`);
- `train_only_report_v4` (:158).

The Q41 unit tests evidently share one asset root between DEV and the top-up. Likely fix: read the top-up rows with `<topup campaign>/workload`, or with a `--topup-asset-root`. This is a CLI and sheet change.

### D10 (Category B question): the D6 loss is outside the signed FEWER_SELECTION_RUNS scope
Ruling item 50 (b) says such a loss is not replaced, and the Mac side goes the FEWER_SELECTION_RUNS path. But:
- The signed record `2026-12-09-paper1-fewer-selection-runs-record.md` §1.1 lists only three causes: a lost replacement, used-up seeds, and the 5 % start stop. §1.3 says that outside this scope the selection step does not run and a new record is needed.
- The code follows the record:
  - `fit-dev` without a replacement campaign refuses (`dev_row_sets`: 8 of 9 SELECTION runs, "lost per the block: []");
  - `fewer_selection_runs_v4` needs a replacement campaign's `replacement-selection.json`;
  - `replacement_plan` returns `([], [])` for a `BUDGET_CEILING_EXCEEDED` loss, so the run would be OUT_OF_SCOPE.

Making the FEWER path cover this loss needs a new or amended signed record (Category B), then code. Not done.

## Deviations from signed G2 addendum §5 (stated as required)
1. "Through FROZEN_WP5" is shown by the world ELIGIBLE run (`run_world(wp5="gates")`), not by R2 (ruling Q47 (3)).
2. The replacement path is shown only by the installed-layout probes and unit tests. With this harness the replacement rule cannot trigger (ruling item 50 (c)(2)-(3)).

In this run the G2 report with the lost run's partial trace could not be produced, because of D10.

## Files
- `outcomes.jsonl`: 199 rows, one per step, every refusal included. Pod rows are tagged `attempt` probe/1/2; Mac rows `mac-1` (with top-up), `mac-2` (without top-up), `mac-3` (manual: G4, G7, TRAIN-only report, and the report with the top-up refused).
- `pod/`:
  - `service-profile.json` (ceiling and env);
  - `session-status.jsonl`;
  - `admission-defects.jsonl`;
  - `dev-unconfirmed-stop-resolution-1.json` (the L4 record);
  - D8 refusal logs (rc and refusal lines only: sealed FINAL);
  - the four driver logs.
- `mac/`:
  - coverage reports (7B, 3B);
  - `attest-g4.json`, `attest-g7.json`;
  - `gap1-6b-train-report.json` and its log;
  - D9 and D10 refusal logs.
- `scripts/`: `mac_side.py` (run 3; `--without-topup` added after D9), `loss_probe.py`, `loss_probe_continue.py`, `admission_check.sh` (sheet E.1 item 6 line).
- `SHA256SUMS`: every file of this bundle except itself.

Paths are written as `<scratchpad>`, `<P>` and `~`. No prompt or output text, and no `sealed-final/` content, is included.
