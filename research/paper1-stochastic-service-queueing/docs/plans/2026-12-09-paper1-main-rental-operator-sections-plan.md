# Main rental: operator sections for the contingent campaigns and the per-model FINAL order (Paper 1, 2026-12-09)

**Status:** DRAFT for the reviewer. Appendix of P1's main-rental day sheet (P1 itself is not written here). Engineering text only: no figure here is a measurement.

**Authority (signed, read only).** Record 1 of 2026-12-07 §6.1 (a)–(c), §8, §9.4–§9.6; sample-size record 2026-12-04 §6A.4–§6A.6, §6C; pre-DEV note 2026-12-05 §4 (seed 113); signed clarification note 2026-12-08 line 1; FEWER_SELECTION_RUNS record (SIGNED 2026-12-09); reviewer rulings of the post-signature batch plan `docs/plans/2026-12-07-paper1-post-signature-batch-plan.md`: Q17–Q19 and Q28 (per-model FINAL qualify, plain A/B/C once), Q22 (d) (top-up self-qualifies), Q33 (f) (stop-and-ask on `MU_HAT_USED_HAS_NULL`), Q35 (lost runs in DEV run-table order), Round-6 Q38 (the replacement always self-qualifies, option (a)).

**Conventions.** Every collect of a campaign whose id starts with `nvidia-campaign-v4-dev` or `-final` runs with `--spool-dir` (`SPOOL_DIR_REQUIRED`, sample-size record 6D.7), one spool directory per campaign under `MR_SPOOL_ROOT` as in `mr-lib.sh`. Pod commands run from `/opt/paper1` in a shell that sourced `environment/nvidia/session.env` (`PAPER1_REMOTE_CAMPAIGN_ROOT`, `PAPER1_RELEASE_MANIFEST`, `PAPER1_PREPARE_INPUTS_SCRIPT`, `PAPER1_WORKLOAD_ASSET_ROOT_V2`, `PAPER1_MODEL_ASSET_ROOT` as in the pilot-2 scripts). `MR_*` variables are set by P1 (caps, rate, output folders); the cap variables and the rate come from `docs/plans/2026-12-05-paper1-main-rental-scripts/mr-caps.env` (P1 §3.2 cap table at `3f88a25`, pinned by `tests/test_main_rental_caps.py`; the operator shell sources it before the first stage call: `set -a; . mr-caps.env; set +a`). Stage authorizations (`stage` → `install_active_stage_manifest` → `p1_sign_auth`) and the cost approval / `candidate-main` / `p1_sign_approvals` / `p1_sign_auth` / `freeze` steps are written out for DEV and DEV-3B in section I (with section G.2), for the replacement and the top-up in A.3 and B.3, and for FINAL in section C (reviewer round 36 C.9); section I.1 gives the order of every pod command. The replacement (A.3) and the top-up (B.3) carry the same lines with their own campaign id and caps (`MR_REPL_*`, `MR_TOPUP_*`). The DEV and DEV-3B `candidate-main` and `freeze` lines, which carry the timing prior, are in section G (reviewer round-24 ruling B.1). Every command line in the `bash` blocks below is parsed by `tests/test_main_rental_operator_sections.py` with the parser that runs it on the pod or the Mac.

**Variable bindings** (files the commands below take through a variable; `tests/test_operator_sheet_file_writers.py` reads this table):

| Variable | File | Written by |
|---|---|---|
| `MR_PRE_FINAL_GATE` | `${MR_RESULTS}/h1b-scv1.json` | E.1 item 3 (b), `h1b_scv1` |
| `MR_WP5_DECISION` | `${MR_RESULTS}/wp5-decision.json` | E.2 `wp5_gates` |
| `MR_WP5_CONTRACT` | `${MR_RESULTS}/wp5-contract/wp5-contract.json` | C.2 `wp5-contract` |
| `MR_FREEZE_7B_MANIFEST` | `${MR_RESULTS}/freeze-main7b/model-freeze/manifest.json` | C.3 `freeze` |
| `MR_FREEZE_7B_RECEIPT` | `${MR_RESULTS}/freeze-main7b/model-freeze/freeze-receipt.json` | C.3 `freeze` |
| `MR_FINAL_SCHEDULE_HASHES` | `${MR_RESULTS}/final-schedule-hashes/final-schedule-hashes.json` | C.3 `analysis.adapter schedule-hashes` (reviewer round-19 ruling item 68) |
| `MR_FREEZE_3B_MANIFEST` | `${MR_RESULTS}/freeze-external3b/model-freeze/manifest.json` | C.4 `freeze-3b` |
| `MR_FREEZE_3B_RECEIPT` | `${MR_RESULTS}/freeze-external3b/model-freeze/freeze-receipt.json` | C.4 `freeze-3b` |
| `MR_TIMING_PRIOR` | `/workspace/timing-prior/pilot2-timing-prior.json` | G.1 `mr-mac.sh push-prior` (the pilot-2 timing prior copied to the pod, SHA-256 `e5a7d6b6…` checked on both ends; reviewer round-24 ruling B.1) |

**Mac-side values** (reviewer round-19 ruling item 68: every Mac command from after the DEV export to `evaluate` is a line below; the values its flags take are read as follows, never typed from memory):

| Variable | Value |
|---|---|
| `MR_COPIES` | the folder holding each verified campaign copy, extracted to `${MR_COPIES}/<campaign id>/` (P1: copy, `verify-copy`, extract) |
| `MR_ASSET_ROOT`, `MR_ASSET_ROOT_3B`, `MR_FINAL_ASSET_ROOT` | `workload/` of the DEV, DEV-3B and FINAL copy (each export carries its own asset root; D9) |
| `MR_FINAL_ARCHIVE`, `MR_FINAL_COPY_RECEIPT` | the FINAL archive on the Mac and its `verify-copy` receipt (P1 copy step) |
| `MR_FINAL_OPENING_LOG` | `${MR_COPIES}/nvidia-campaign-v4-final.final-opening-log.jsonl` (`sealed_final.opening_log_path`: beside the FINAL copy) |
| `MR_DEV_FIT_SHA256`, `MR_DEV3B_FIT_SHA256` | SHA-256 of `${MR_RESULTS}/fit-dev-main7b/dev-fit.json` / `fit-dev-external3b/dev-fit.json` (also printed in the fit's `pipeline-v4-run.json`) |
| `MR_WINNING_FAMILY` | `selection_report.winning_family` of the 7B DEV fit; with no eligible kernel (`selection_report` null) the flag is left out |
| `MR_WP5_DECISION_SHA256`, `MR_G1_3B_SHA256` | SHA-256 of `${MR_WP5_DECISION}` / `${MR_RESULTS}/wp5-attest/g1-3b.json` |
| `MR_SEALED_FINAL_INVENTORY_SHA256` | the one line printed by the C.3 `sealed_final digest` line |
| `MR_FINAL_WORKLOAD_MANIFEST_SHA256` | the SHA-256 the FINAL copy's `manifest/export-inventory.json` lists for `workload/manifest.json` (checked by `verify-copy`), read by the C.3 `sh` line; never re-hashed at that step (reviewer round-20 ruling B.1). Not the release descriptor's `workload_assets_v2.manifest_sha256`: the campaign's `workload/` is its own prepared slice, and `schedule-hashes` refuses that value (C10; R2 run 4 copy, 2026-12-15; pilot-2 copy: manifest 835375b9… against release.json a8e903cc…). No entry → `STOP` (the sh line and the Mac runner print FINAL_WORKLOAD_MANIFEST_NOT_IN_INVENTORY; not a paper1 refusal code), no `schedule-hashes` |
| `MR_ANALYSIS_CHECKOUT` | the Mac checkout the analysis runs from; `schedule-hashes` refuses it when `analysis/adapter` or `analysis/preregistered` is dirty |
| `MR_FREEZE_7B_RECEIPT_SHA256`, `MR_FREEZE_3B_RECEIPT_SHA256` | `model_freeze.receipt_sha256` of the freeze's `pipeline-v4-run.json` (C.3 / C.4) |

## A. Replacement campaign `nvidia-campaign-v4-dev-replacement` (record 1 §6.1 a)

### A.1 When it is allowed

- Only for a DEV **OPEN-DEV SELECTION** run of main7b (cells RHO040/075/092, seeds 47/61/79) that ended **PARTIAL `CLIENT_TIMEOUT_CONFIRMED_STOP`** (a client timeout after measurement started). Anything else is refused by the tool:
  - a run lost before measurement (FAILED with a rerun reason, or still planned/started) follows run-limits L5 (`REPLACEMENT_LOST_BEFORE_MEASUREMENT`);
  - another PARTIAL/FAILED reason (`REPLACEMENT_NOT_A_CLIENT_TIMEOUT_LOSS`);
  - TRAIN (takes the top-up, §6.1 b), FINAL (never replaced, §6.1 c), a lost replacement (accepted and reported, never replaced) (`REPLACEMENT_RUN_NOT_ELIGIBLE`).
- **After DEV is complete:** no DEV run planned or started and no L5 rerun still due (`REPLACEMENT_BEFORE_DEV_COMPLETE`).
- **Before the pre-FINAL gate:** refused once the top-up has a selection or a ledger, or FINAL has a scenario freeze or any FINAL run artefact (`REPLACEMENT_AFTER_PRE_FINAL_GATE`). So the order is: DEV → DEV-3B → DEV exports → **replacement** → pre-FINAL gate (Mac) → top-up (if a gate failed) → FINAL.
- It always qualifies on itself, as the top-up does (Round-6 Q38, option (a)): own preflight, plain `qualify` (A/B/C), `qualify --model main7b` (two capacity repeats, seeds 1101/1102, ratio against the DEV opening, 5 % stop). DEV's qualification is never copied or referenced.

### A.2 Ordering of the lost runs

The tool, not the operator, picks the order: lost runs are taken in DEV's run-table order (`expand_runs` of the DEV config) and get seeds 127, 131, 137 in that order (Q35). With more than three lost runs, the first three are replaced and the rest are reported as `MORE_LOST_RUNS_THAN_REPLACEMENT_SEEDS` (`REPLACEMENT_NOT_REPLACED` if one of them is named). Run `name-replacement` once per lost run to be replaced, **all before the replacement collect starts** (after that: `REPLACEMENT_SELECTION_CLOSED`; collect and `qualify --model` refuse a selection that leaves one of the first three unnamed: `REPLACEMENT_SELECTION_INCOMPLETE`). `--lost-run <id>` is an optional cross-check: it must be the run the table order names next (`REPLACEMENT_ORDER` otherwise; nothing is written).

### A.3 Commands (pod)

```bash
# 1. name each lost run (repeat until the tool answers REPLACEMENT_NOTHING_TO_NAME or the three seeds are used)
python3 "${PAPER1_PREPARE_INPUTS_SCRIPT}" name-replacement --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}"
python3 "${PAPER1_PREPARE_INPUTS_SCRIPT}" name-replacement --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}" --lost-run "${MR_LOST_RUN_ID}"
# 2. the campaign, its own preflight and its own A/B/C qualify (stage, install, sign, qualify)
python3 "${PAPER1_PREPARE_INPUTS_SCRIPT}" init-campaign --campaign nvidia-campaign-v4-dev-replacement --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}" --workload-root "${PAPER1_WORKLOAD_ASSET_ROOT_V2}" --release "${PAPER1_RELEASE_MANIFEST}" --receipt "${PAPER1_MODEL_ASSET_ROOT}/prepared-assets-receipt.json"
paper1ctl preflight --campaign nvidia-campaign-v4-dev-replacement --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}" --release "${PAPER1_RELEASE_MANIFEST}"
python3 "${PAPER1_PREPARE_INPUTS_SCRIPT}" stage --campaign nvidia-campaign-v4-dev-replacement --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}" --scope qualify --release "${PAPER1_RELEASE_MANIFEST}" --max-seconds "${MR_REPL_QUALIFY_S}" --max-usd "${MR_REPL_QUALIFY_USD}" --hourly-rate-usd "${MR_RATE}" --output-dir "${PAPER1_REMOTE_CAMPAIGN_ROOT}/nvidia-campaign-v4-dev-replacement/manifest/prepared-qualify"
python3 -c 'import importlib.util, pathlib, sys; spec = importlib.util.spec_from_file_location("prep", sys.argv[1]); mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod); mod.install_active_stage_manifest(pathlib.Path(sys.argv[2]), campaign_id=sys.argv[3], stage_scope=sys.argv[4], candidate_stage_manifest=pathlib.Path(sys.argv[5]))' "${PAPER1_PREPARE_INPUTS_SCRIPT}" "${PAPER1_REMOTE_CAMPAIGN_ROOT}/nvidia-campaign-v4-dev-replacement" nvidia-campaign-v4-dev-replacement qualify "${PAPER1_REMOTE_CAMPAIGN_ROOT}/nvidia-campaign-v4-dev-replacement/manifest/prepared-qualify/stage-manifest.json"
p1_sign_auth "${PAPER1_REMOTE_CAMPAIGN_ROOT}/nvidia-campaign-v4-dev-replacement/manifest/prepared-qualify/authorization.request.json" "${PAPER1_REMOTE_CAMPAIGN_ROOT}/nvidia-campaign-v4-dev-replacement/manifest/qualify-authorization.json" "${MR_OPERATOR}"
paper1ctl qualify --campaign nvidia-campaign-v4-dev-replacement --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}" --authorization "${PAPER1_REMOTE_CAMPAIGN_ROOT}/nvidia-campaign-v4-dev-replacement/manifest/qualify-authorization.json"
# 3. the DEV calibration (both models), both DEV preflights, both DEV scenario freezes; the cost approval (MR_REPL_COST_*), candidate-main, signatures, freeze
python3 "${PAPER1_PREPARE_INPUTS_SCRIPT}" copy-calibration --campaign nvidia-campaign-v4-dev-replacement --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}" --source "${PAPER1_REMOTE_CAMPAIGN_ROOT}/nvidia-campaign-v4-dev-3b" --receipt-out "${MR_RECEIPTS}/nvidia-campaign-v4-dev-replacement.copy-calibration-from-dev-3b.json" --model main7b --model external3b
python3 "${PAPER1_PREPARE_INPUTS_SCRIPT}" source-preflights --campaign nvidia-campaign-v4-dev-replacement --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}" --source "${PAPER1_REMOTE_CAMPAIGN_ROOT}/nvidia-campaign-v4-dev" --source "${PAPER1_REMOTE_CAMPAIGN_ROOT}/nvidia-campaign-v4-dev-3b"
python3 "${PAPER1_PREPARE_INPUTS_SCRIPT}" name-dev-scenario-freezes --campaign nvidia-campaign-v4-dev-replacement --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}" --source "${PAPER1_REMOTE_CAMPAIGN_ROOT}/nvidia-campaign-v4-dev" --source "${PAPER1_REMOTE_CAMPAIGN_ROOT}/nvidia-campaign-v4-dev-3b" --receipt-out "${MR_RECEIPTS}/nvidia-campaign-v4-dev-replacement.name-dev-scenario-freezes.json"
python3 -c 'import json, sys; out, cid, who, *src = sys.argv[1:]; l6 = json.load(open(src[0], encoding="utf-8")) if len(src) == 1 else {"verdict": "OK", "estimate": "/" + cid + "/", "max_seconds": src[0], "max_usd": src[1], "rate_usd_per_h": src[2]}; bad = l6.get("verdict") != "OK" or "/" + cid + "/" not in str(l6.get("estimate")); bad and sys.exit("STOP: l6-cap " + str(l6.get("verdict")) + " for " + str(l6.get("estimate")) + ": stop and ask the researcher"); body = {"schema_version": "paper1-nvidia-cost-approval-v1", "campaign_id": cid, "max_seconds": float(l6["max_seconds"]), "max_usd": float(l6["max_usd"]), "hourly_rate_usd": float(l6["rate_usd_per_h"]), "operator_cost_approved": True, "approved_by": who}; open(out, "x", encoding="utf-8").write(json.dumps(body, indent=2, sort_keys=True) + "\n"); print(json.dumps(body, sort_keys=True))' "${PAPER1_REMOTE_CAMPAIGN_ROOT}/nvidia-campaign-v4-dev-replacement/manifest/operator-cost-approval.json" nvidia-campaign-v4-dev-replacement "${MR_OPERATOR}" "${MR_REPL_COST_S}" "${MR_REPL_COST_USD}" "${MR_RATE}"
python3 "${PAPER1_PREPARE_INPUTS_SCRIPT}" candidate-main --campaign nvidia-campaign-v4-dev-replacement --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}" --cost-approval "${PAPER1_REMOTE_CAMPAIGN_ROOT}/nvidia-campaign-v4-dev-replacement/manifest/operator-cost-approval.json" --output-dir "${PAPER1_REMOTE_CAMPAIGN_ROOT}/nvidia-campaign-v4-dev-replacement/manifest/prepared-main"
p1_sign_approvals "${PAPER1_REMOTE_CAMPAIGN_ROOT}/nvidia-campaign-v4-dev-replacement/manifest/prepared-main/approvals.request.json" "${PAPER1_REMOTE_CAMPAIGN_ROOT}/nvidia-campaign-v4-dev-replacement/manifest/human-approvals.json" "${MR_RESEARCHER_STATEMENT}" "${MR_SUPERVISOR_STATEMENT}"
p1_sign_auth "${PAPER1_REMOTE_CAMPAIGN_ROOT}/nvidia-campaign-v4-dev-replacement/manifest/prepared-main/main-authorization.request.json" "${PAPER1_REMOTE_CAMPAIGN_ROOT}/nvidia-campaign-v4-dev-replacement/manifest/main-authorization.json" "${MR_OPERATOR}"
paper1ctl freeze --campaign nvidia-campaign-v4-dev-replacement --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}" --approvals "${PAPER1_REMOTE_CAMPAIGN_ROOT}/nvidia-campaign-v4-dev-replacement/manifest/human-approvals.json"
# 4. right before the block: the two capacity repeats of main7b, then the block (nothing that starts a server in between)
paper1ctl qualify --campaign nvidia-campaign-v4-dev-replacement --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}" --authorization "${PAPER1_REMOTE_CAMPAIGN_ROOT}/nvidia-campaign-v4-dev-replacement/manifest/qualify-authorization.json" --model main7b --release "${PAPER1_RELEASE_MANIFEST}"
paper1ctl collect --campaign nvidia-campaign-v4-dev-replacement --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}" --manifest "${PAPER1_REMOTE_CAMPAIGN_ROOT}/nvidia-campaign-v4-dev-replacement/manifest/main-authorization.json" --release "${PAPER1_RELEASE_MANIFEST}" --spool-dir "${MR_SPOOL_ROOT}/nvidia-campaign-v4-dev-replacement" --model main7b
# 5. close, report, export
paper1ctl stop-owned --campaign nvidia-campaign-v4-dev-replacement --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}"
paper1ctl verify --campaign nvidia-campaign-v4-dev-replacement --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}" --measurement-only
python3 "${PAPER1_PREPARE_INPUTS_SCRIPT}" replacement-report --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}"
paper1ctl export --campaign nvidia-campaign-v4-dev-replacement --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}" --destination "${MR_EXPORTS}/nvidia-campaign-v4-dev-replacement"
```

`estimate` is refused for this campaign (it uses the DEV calibration). The freeze must equal both DEV freezes (refused otherwise).

### A.4 Stops and what they mean

| Answer | Meaning | Operator action |
|---|---|---|
| `REPLACEMENT_NOTHING_TO_NAME` at the first `name-replacement` | no replaceable loss | skip section A |
| any other `name-replacement` refusal (A.1, A.2) | nothing written | do not retry with another id; paste the line and continue with the gate (the run stays lost) |
| `qualify --model main7b` exit 2, `REPLACEMENT_START_NOT_COLLECTED` (ratio outside 1 ± 0.05) or `START_CHECK_STOPPED` | the replacement is not collected; each lost run stays lost, its cell is accepted with fewer runs and reported (record 1 §6.1 a; FEWER_SELECTION_RUNS) | do not collect; run step 5 (`replacement-report`, export); no retry |
| collect `QUALIFY_NOT_AFTER_LATEST_RESTART` | a server started after `qualify --model` (another command, a reboot, an interrupted collect) | run `qualify --model main7b` again, then collect (no other command in between) |
| a replacement run ends PARTIAL/FAILED | `REPLACEMENT_LOST_ACCEPTED_FEWER_RUNS` in the report; never replaced, never rerun (L5) | continue; the report carries it |
| `replacement-report` lists `not_replaced` | more than three losses | continue; reported |

### A.5 Cost (cost model, not measured; Round-6 ruling Q38)

`cost_model.closed_run` on the pilot-2 run table at 2.19 USD/h, server start and preflight not priced: replacement qualify (A/B/C + two repeats, 7B) 3.46 h / 7.57 USD; one replacement run (n = 2 000) RHO040 1.06 h / 2.31 USD, RHO075 0.57 h / 1.24 USD, RHO092 0.47 h / 1.02 USD; worst case three RHO040 replacements 6.63 h / 14.52 USD. These replace record 1 §6.1 (a)'s "≤ about 1 h". The replacement is not in the §6A.6 stage table; P1 sets its caps (`MR_REPL_*`) and the balance check before step 2.

### A.6 Mac side: the DEV fit sees the replacement

After `verify-copy` of the DEV and replacement exports, the 7B DEV fit and the 7B freeze take both directories; the COMPLETE replacement runs fill the lost runs' places (note of 2026-12-08 line 1) and a lost run without a completed replacement is read under FEWER_SELECTION_RUNS (F13). Without a replacement campaign, the two flags are left out. When a top-up ran (section B), the 7B DEV fit also takes the top-up copy and its config (`--topup-campaign-dir`, `--topup-config`), so the DEV fit, the Gap 1/6B TRAIN-only report and `wp5-attest` read the same TRAIN rows; without a top-up campaign the two top-up flags are left out. Every command of these sections that reads the DEV copy names the same campaign set (DEV, replacement, top-up, as far as its parser takes them; reviewer round-15 ruling (a), (b); test `tests/test_operator_sheet_campaign_set.py`).

```bash
python -m analysis.main.pipeline_v4 fit-dev --model-id main7b --out "${MR_RESULTS}/fit-dev-main7b" --campaign-dir "${MR_COPIES}/nvidia-campaign-v4-dev" --asset-root "${MR_ASSET_ROOT}" --config "${MR_COPIES}/nvidia-campaign-v4-dev/manifest/nvidia-campaign-v4-dev.toml" --replacement-campaign-dir "${MR_COPIES}/nvidia-campaign-v4-dev-replacement" --replacement-config "${MR_COPIES}/nvidia-campaign-v4-dev-replacement/manifest/nvidia-campaign-v4-dev-replacement.toml" --topup-campaign-dir "${MR_COPIES}/nvidia-campaign-v4-dev-topup" --topup-config "${MR_COPIES}/nvidia-campaign-v4-dev-topup/manifest/nvidia-campaign-v4-dev-topup.toml"
```

The 3B fit takes no replacement (refused with one). The 7B `freeze` and `evaluate` take the same replacement and top-up flags; `wp5-contract` takes `--topup-campaign-dir` exactly when the DEV fit read a top-up (`WP5_DECISION_NOT_BOUND`).

## B. Top-up campaign `nvidia-campaign-v4-dev-topup` (record 1 §6.1 b; DR-4 §5; sample-size record §6A.4–§6A.6)

### B.1 When it is allowed

- Only after the pre-FINAL gate names a failed coverage gate, and only before FINAL collection: refused once FINAL has any run artefact (`TOPUP_AFTER_FINAL`; "after FINAL collection there are none", §6A.5). Writing the selection closes the replacement window (A.1).
- One round, seed 113, at most one extra seed per gate and cell (`MAX_TOP_UPS_PER_GATE_AND_CELL`). Cells and gates (`V4_TOPUP_GATE_BY_STAGE`): `CL-MIX1` K01/K02/K04/K08/K12/K16 → `R2.6`; `OPEN-DEV` RHO020/040/075/092 → `C_ADM`; `CL-MIX1-3B` K01/K02/K04/K08/K12/K16 → `R2.6`; `OPEN-DEV-3B` RHO020/040/075/085 → `C_ADM`.
- It qualifies on itself (Q22 d), only for the model(s) with topped-up cells: own preflight, plain A/B/C, then per model `qualify --model` right before that model's block. `estimate` is refused; the freeze equals both DEV freezes.

### B.2 The selection file

No tool writes it. The operator writes `manifest/topup-selection.json` with exactly the cells the gate report names (one entry per failed gate and cell), before `init-campaign`; `qualify --model` and `collect` check it (`TOPUP_SELECTION_MISSING`, `_INVALID`, `_EMPTY`, `TOPUP_CELL_UNKNOWN`, `TOPUP_GATE_MISMATCH`, `MAX_TOP_UPS_PER_GATE_AND_CELL`; once the ledger exists, a changed selection is `TOPUP_SELECTION_CHANGED`). Example with one 7B and one 3B cell:

```json
{"schema": "paper1-v4-topup-selection-v1", "cells": [
  {"stage": "OPEN-DEV", "cell_id": "RHO040", "gate": "C_ADM"},
  {"stage": "CL-MIX1-3B", "cell_id": "K04", "gate": "R2.6"}]}
```

### B.3 Commands (pod)

```bash
# own front: init, preflight, A/B/C qualify (stage, install, sign, qualify)
python3 "${PAPER1_PREPARE_INPUTS_SCRIPT}" init-campaign --campaign nvidia-campaign-v4-dev-topup --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}" --workload-root "${PAPER1_WORKLOAD_ASSET_ROOT_V2}" --release "${PAPER1_RELEASE_MANIFEST}" --receipt "${PAPER1_MODEL_ASSET_ROOT}/prepared-assets-receipt.json"
paper1ctl preflight --campaign nvidia-campaign-v4-dev-topup --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}" --release "${PAPER1_RELEASE_MANIFEST}"
python3 "${PAPER1_PREPARE_INPUTS_SCRIPT}" stage --campaign nvidia-campaign-v4-dev-topup --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}" --scope qualify --release "${PAPER1_RELEASE_MANIFEST}" --max-seconds "${MR_TOPUP_QUALIFY_S}" --max-usd "${MR_TOPUP_QUALIFY_USD}" --hourly-rate-usd "${MR_RATE}" --output-dir "${PAPER1_REMOTE_CAMPAIGN_ROOT}/nvidia-campaign-v4-dev-topup/manifest/prepared-qualify"
python3 -c 'import importlib.util, pathlib, sys; spec = importlib.util.spec_from_file_location("prep", sys.argv[1]); mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod); mod.install_active_stage_manifest(pathlib.Path(sys.argv[2]), campaign_id=sys.argv[3], stage_scope=sys.argv[4], candidate_stage_manifest=pathlib.Path(sys.argv[5]))' "${PAPER1_PREPARE_INPUTS_SCRIPT}" "${PAPER1_REMOTE_CAMPAIGN_ROOT}/nvidia-campaign-v4-dev-topup" nvidia-campaign-v4-dev-topup qualify "${PAPER1_REMOTE_CAMPAIGN_ROOT}/nvidia-campaign-v4-dev-topup/manifest/prepared-qualify/stage-manifest.json"
p1_sign_auth "${PAPER1_REMOTE_CAMPAIGN_ROOT}/nvidia-campaign-v4-dev-topup/manifest/prepared-qualify/authorization.request.json" "${PAPER1_REMOTE_CAMPAIGN_ROOT}/nvidia-campaign-v4-dev-topup/manifest/qualify-authorization.json" "${MR_OPERATOR}"
paper1ctl qualify --campaign nvidia-campaign-v4-dev-topup --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}" --authorization "${PAPER1_REMOTE_CAMPAIGN_ROOT}/nvidia-campaign-v4-dev-topup/manifest/qualify-authorization.json"
# the DEV calibration and freezes; the cost approval (MR_TOPUP_COST_*, see below), candidate-main, signatures, freeze
python3 "${PAPER1_PREPARE_INPUTS_SCRIPT}" copy-calibration --campaign nvidia-campaign-v4-dev-topup --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}" --source "${PAPER1_REMOTE_CAMPAIGN_ROOT}/nvidia-campaign-v4-dev-3b" --receipt-out "${MR_RECEIPTS}/nvidia-campaign-v4-dev-topup.copy-calibration-from-dev-3b.json" --model main7b --model external3b
python3 "${PAPER1_PREPARE_INPUTS_SCRIPT}" source-preflights --campaign nvidia-campaign-v4-dev-topup --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}" --source "${PAPER1_REMOTE_CAMPAIGN_ROOT}/nvidia-campaign-v4-dev" --source "${PAPER1_REMOTE_CAMPAIGN_ROOT}/nvidia-campaign-v4-dev-3b"
python3 "${PAPER1_PREPARE_INPUTS_SCRIPT}" name-dev-scenario-freezes --campaign nvidia-campaign-v4-dev-topup --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}" --source "${PAPER1_REMOTE_CAMPAIGN_ROOT}/nvidia-campaign-v4-dev" --source "${PAPER1_REMOTE_CAMPAIGN_ROOT}/nvidia-campaign-v4-dev-3b" --receipt-out "${MR_RECEIPTS}/nvidia-campaign-v4-dev-topup.name-dev-scenario-freezes.json"
python3 -c 'import json, sys; out, cid, who, *src = sys.argv[1:]; l6 = json.load(open(src[0], encoding="utf-8")) if len(src) == 1 else {"verdict": "OK", "estimate": "/" + cid + "/", "max_seconds": src[0], "max_usd": src[1], "rate_usd_per_h": src[2]}; bad = l6.get("verdict") != "OK" or "/" + cid + "/" not in str(l6.get("estimate")); bad and sys.exit("STOP: l6-cap " + str(l6.get("verdict")) + " for " + str(l6.get("estimate")) + ": stop and ask the researcher"); body = {"schema_version": "paper1-nvidia-cost-approval-v1", "campaign_id": cid, "max_seconds": float(l6["max_seconds"]), "max_usd": float(l6["max_usd"]), "hourly_rate_usd": float(l6["rate_usd_per_h"]), "operator_cost_approved": True, "approved_by": who}; open(out, "x", encoding="utf-8").write(json.dumps(body, indent=2, sort_keys=True) + "\n"); print(json.dumps(body, sort_keys=True))' "${PAPER1_REMOTE_CAMPAIGN_ROOT}/nvidia-campaign-v4-dev-topup/manifest/operator-cost-approval.json" nvidia-campaign-v4-dev-topup "${MR_OPERATOR}" "${MR_TOPUP_COST_S}" "${MR_TOPUP_COST_USD}" "${MR_RATE}"
python3 "${PAPER1_PREPARE_INPUTS_SCRIPT}" candidate-main --campaign nvidia-campaign-v4-dev-topup --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}" --cost-approval "${PAPER1_REMOTE_CAMPAIGN_ROOT}/nvidia-campaign-v4-dev-topup/manifest/operator-cost-approval.json" --output-dir "${PAPER1_REMOTE_CAMPAIGN_ROOT}/nvidia-campaign-v4-dev-topup/manifest/prepared-main"
p1_sign_approvals "${PAPER1_REMOTE_CAMPAIGN_ROOT}/nvidia-campaign-v4-dev-topup/manifest/prepared-main/approvals.request.json" "${PAPER1_REMOTE_CAMPAIGN_ROOT}/nvidia-campaign-v4-dev-topup/manifest/human-approvals.json" "${MR_RESEARCHER_STATEMENT}" "${MR_SUPERVISOR_STATEMENT}"
p1_sign_auth "${PAPER1_REMOTE_CAMPAIGN_ROOT}/nvidia-campaign-v4-dev-topup/manifest/prepared-main/main-authorization.request.json" "${PAPER1_REMOTE_CAMPAIGN_ROOT}/nvidia-campaign-v4-dev-topup/manifest/main-authorization.json" "${MR_OPERATOR}"
paper1ctl freeze --campaign nvidia-campaign-v4-dev-topup --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}" --approvals "${PAPER1_REMOTE_CAMPAIGN_ROOT}/nvidia-campaign-v4-dev-topup/manifest/human-approvals.json"
# per model with topped-up cells (main7b first, then external3b); skip a model that has none (TOPUP_MODEL_HAS_NO_CELLS)
paper1ctl qualify --campaign nvidia-campaign-v4-dev-topup --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}" --authorization "${PAPER1_REMOTE_CAMPAIGN_ROOT}/nvidia-campaign-v4-dev-topup/manifest/qualify-authorization.json" --model main7b --release "${PAPER1_RELEASE_MANIFEST}"
paper1ctl collect --campaign nvidia-campaign-v4-dev-topup --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}" --manifest "${PAPER1_REMOTE_CAMPAIGN_ROOT}/nvidia-campaign-v4-dev-topup/manifest/main-authorization.json" --release "${PAPER1_RELEASE_MANIFEST}" --spool-dir "${MR_SPOOL_ROOT}/nvidia-campaign-v4-dev-topup" --model main7b
paper1ctl qualify --campaign nvidia-campaign-v4-dev-topup --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}" --authorization "${PAPER1_REMOTE_CAMPAIGN_ROOT}/nvidia-campaign-v4-dev-topup/manifest/qualify-authorization.json" --model external3b --release "${PAPER1_RELEASE_MANIFEST}"
paper1ctl collect --campaign nvidia-campaign-v4-dev-topup --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}" --manifest "${PAPER1_REMOTE_CAMPAIGN_ROOT}/nvidia-campaign-v4-dev-topup/manifest/main-authorization.json" --release "${PAPER1_RELEASE_MANIFEST}" --spool-dir "${MR_SPOOL_ROOT}/nvidia-campaign-v4-dev-topup" --model external3b
paper1ctl stop-owned --campaign nvidia-campaign-v4-dev-topup --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}"
paper1ctl verify --campaign nvidia-campaign-v4-dev-topup --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}" --measurement-only
paper1ctl export --campaign nvidia-campaign-v4-dev-topup --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}" --destination "${MR_EXPORTS}/nvidia-campaign-v4-dev-topup"
```

The cost approval line writes the pre-authorized ceiling of P1 §3.2 row C4 (`MR_TOPUP_COST_*`, 6.0 h). P1's rule for that row is max(1.5 × the named runs' cost-model time, 4.6 h if the timing prior is used) ≤ 6.0 h (F1); no tool on the pod or the Mac computes the named runs' cost-model time, and the top-up lines take no `--timing-prior` (G.3), so the line writes the ceiling. **Open for the reviewer:** ceiling, or a computed value written by hand (round 36 C.9).

### B.4 Stops

- `qualify --model <m>` exit 2 with `TOPUP_START_NOT_COLLECTED` (ratio outside 1 ± 0.05) or `START_CHECK_STOPPED`: no top-up of that model is collected, the gate stays failed (printed `gate status GATE_STAYS_FAILED`), reported (Q22 d). Go on with the other model's pair if it has cells; no retry.
- collect `QUALIFY_NOT_AFTER_LATEST_RESTART`: run that model's `qualify --model` again, then its collect.
- Cap: top-ups 6.0 h in the §6A.6 stage table, qualify included (Q22 d). Cost model (Q28 (a), not measured): top-up including qualify 7B only 3.46 h, 3B only 3.18 h, both models 3.92 h, plus the topped-up runs.

## C. FINAL `nvidia-campaign-v4-final`: per-model order (record 1 §9.4–§9.5; Q17–Q19, Q28)

1. `init-campaign`, `preflight`, then the qualify stage authorization (stage, install, sign) and, before candidate-main, once: plain `qualify` runs both models' A/B/C on the labelled capacity set (Q28 (a)). Then the copies (`copy-calibration` from DEV-3B, `source-preflights`, `name-dev-scenario-freezes`, `install-e3-sizes`), the cost approval at the cap-table value (`MR_FINAL_COST_*`, P1 §3.2 row 11; FINAL has no `estimate`, so no L6 cap line), candidate-main, signatures, `freeze` (lines below, in the driver's order; round 36 C.9).
2. **7B block.** `qualify --model main7b` (its server start is the restart; it runs the two k = 16 repeats, seeds 1101/1102, and writes `qualification/final-start-capacity-main7b.json`), then at once `collect --model main7b` (E3, E6).
3. **3B block.** `qualify --model external3b`, then at once `collect --model external3b` (E5).
4. `stop-owned`, then S6: `stage --scope closing` → `install_active_stage_manifest` → `p1_sign_auth` (P1 sets `MR_FINAL_CLOSING_S` / `MR_FINAL_CLOSING_USD`), then `closing-check --authorization …/closing-authorization.json`, then export, verify-copy (P1). This is the driver's order (round 36 C.9; the earlier text put `stop-owned` after `closing-check`); FINAL has no `verify` step (the driver's `stop_verify(FINAL, verify=False)`). Without the install and the signature `closing-check` refuses `AUTH_IS_NONE` (R2 runs 2–3; reviewer round-17 ruling item 62).

```bash
# front (round 36 C.9): init, preflight, the qualify stage authorization, plain qualify
python3 "${PAPER1_PREPARE_INPUTS_SCRIPT}" init-campaign --campaign nvidia-campaign-v4-final --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}" --workload-root "${PAPER1_WORKLOAD_ASSET_ROOT_V2}" --release "${PAPER1_RELEASE_MANIFEST}" --receipt "${PAPER1_MODEL_ASSET_ROOT}/prepared-assets-receipt.json"
paper1ctl preflight --campaign nvidia-campaign-v4-final --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}" --release "${PAPER1_RELEASE_MANIFEST}"
python3 "${PAPER1_PREPARE_INPUTS_SCRIPT}" stage --campaign nvidia-campaign-v4-final --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}" --scope qualify --release "${PAPER1_RELEASE_MANIFEST}" --max-seconds "${MR_FINAL_QUALIFY_S}" --max-usd "${MR_FINAL_QUALIFY_USD}" --hourly-rate-usd "${MR_RATE}" --output-dir "${PAPER1_REMOTE_CAMPAIGN_ROOT}/nvidia-campaign-v4-final/manifest/prepared-qualify"
python3 -c 'import importlib.util, pathlib, sys; spec = importlib.util.spec_from_file_location("prep", sys.argv[1]); mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod); mod.install_active_stage_manifest(pathlib.Path(sys.argv[2]), campaign_id=sys.argv[3], stage_scope=sys.argv[4], candidate_stage_manifest=pathlib.Path(sys.argv[5]))' "${PAPER1_PREPARE_INPUTS_SCRIPT}" "${PAPER1_REMOTE_CAMPAIGN_ROOT}/nvidia-campaign-v4-final" nvidia-campaign-v4-final qualify "${PAPER1_REMOTE_CAMPAIGN_ROOT}/nvidia-campaign-v4-final/manifest/prepared-qualify/stage-manifest.json"
p1_sign_auth "${PAPER1_REMOTE_CAMPAIGN_ROOT}/nvidia-campaign-v4-final/manifest/prepared-qualify/authorization.request.json" "${PAPER1_REMOTE_CAMPAIGN_ROOT}/nvidia-campaign-v4-final/manifest/qualify-authorization.json" "${MR_OPERATOR}"
paper1ctl qualify --campaign nvidia-campaign-v4-final --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}" --authorization "${PAPER1_REMOTE_CAMPAIGN_ROOT}/nvidia-campaign-v4-final/manifest/qualify-authorization.json"
# copies, cost approval (cap-table value), candidate-main, signatures, freeze
python3 "${PAPER1_PREPARE_INPUTS_SCRIPT}" copy-calibration --campaign nvidia-campaign-v4-final --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}" --source "${PAPER1_REMOTE_CAMPAIGN_ROOT}/nvidia-campaign-v4-dev-3b" --receipt-out "${MR_RECEIPTS}/nvidia-campaign-v4-final.copy-calibration-from-dev-3b.json" --model main7b --model external3b
python3 "${PAPER1_PREPARE_INPUTS_SCRIPT}" source-preflights --campaign nvidia-campaign-v4-final --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}" --source "${PAPER1_REMOTE_CAMPAIGN_ROOT}/nvidia-campaign-v4-dev" --source "${PAPER1_REMOTE_CAMPAIGN_ROOT}/nvidia-campaign-v4-dev-3b"
python3 "${PAPER1_PREPARE_INPUTS_SCRIPT}" name-dev-scenario-freezes --campaign nvidia-campaign-v4-final --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}" --source "${PAPER1_REMOTE_CAMPAIGN_ROOT}/nvidia-campaign-v4-dev" --source "${PAPER1_REMOTE_CAMPAIGN_ROOT}/nvidia-campaign-v4-dev-3b" --receipt-out "${MR_RECEIPTS}/nvidia-campaign-v4-final.name-dev-scenario-freezes.json"
python3 "${PAPER1_PREPARE_INPUTS_SCRIPT}" install-e3-sizes --campaign nvidia-campaign-v4-final --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}" --record /opt/paper1/configs/nvidia-campaign-v4-e3-final-sizes.json --campaign-config /opt/paper1/configs/nvidia-campaign-v4-final.toml --receipt-out "${MR_RECEIPTS}/nvidia-campaign-v4-final.copy-e3-sizes-record.json"
python3 -c 'import json, sys; out, cid, who, *src = sys.argv[1:]; l6 = json.load(open(src[0], encoding="utf-8")) if len(src) == 1 else {"verdict": "OK", "estimate": "/" + cid + "/", "max_seconds": src[0], "max_usd": src[1], "rate_usd_per_h": src[2]}; bad = l6.get("verdict") != "OK" or "/" + cid + "/" not in str(l6.get("estimate")); bad and sys.exit("STOP: l6-cap " + str(l6.get("verdict")) + " for " + str(l6.get("estimate")) + ": stop and ask the researcher"); body = {"schema_version": "paper1-nvidia-cost-approval-v1", "campaign_id": cid, "max_seconds": float(l6["max_seconds"]), "max_usd": float(l6["max_usd"]), "hourly_rate_usd": float(l6["rate_usd_per_h"]), "operator_cost_approved": True, "approved_by": who}; open(out, "x", encoding="utf-8").write(json.dumps(body, indent=2, sort_keys=True) + "\n"); print(json.dumps(body, sort_keys=True))' "${PAPER1_REMOTE_CAMPAIGN_ROOT}/nvidia-campaign-v4-final/manifest/operator-cost-approval.json" nvidia-campaign-v4-final "${MR_OPERATOR}" "${MR_FINAL_COST_S}" "${MR_FINAL_COST_USD}" "${MR_RATE}"
python3 "${PAPER1_PREPARE_INPUTS_SCRIPT}" candidate-main --campaign nvidia-campaign-v4-final --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}" --cost-approval "${PAPER1_REMOTE_CAMPAIGN_ROOT}/nvidia-campaign-v4-final/manifest/operator-cost-approval.json" --output-dir "${PAPER1_REMOTE_CAMPAIGN_ROOT}/nvidia-campaign-v4-final/manifest/prepared-main"
p1_sign_approvals "${PAPER1_REMOTE_CAMPAIGN_ROOT}/nvidia-campaign-v4-final/manifest/prepared-main/approvals.request.json" "${PAPER1_REMOTE_CAMPAIGN_ROOT}/nvidia-campaign-v4-final/manifest/human-approvals.json" "${MR_RESEARCHER_STATEMENT}" "${MR_SUPERVISOR_STATEMENT}"
p1_sign_auth "${PAPER1_REMOTE_CAMPAIGN_ROOT}/nvidia-campaign-v4-final/manifest/prepared-main/main-authorization.request.json" "${PAPER1_REMOTE_CAMPAIGN_ROOT}/nvidia-campaign-v4-final/manifest/main-authorization.json" "${MR_OPERATOR}"
paper1ctl freeze --campaign nvidia-campaign-v4-final --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}" --approvals "${PAPER1_REMOTE_CAMPAIGN_ROOT}/nvidia-campaign-v4-final/manifest/human-approvals.json"
# the two per-model blocks
paper1ctl qualify --campaign nvidia-campaign-v4-final --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}" --authorization "${PAPER1_REMOTE_CAMPAIGN_ROOT}/nvidia-campaign-v4-final/manifest/qualify-authorization.json" --model main7b --release "${PAPER1_RELEASE_MANIFEST}"
paper1ctl collect --campaign nvidia-campaign-v4-final --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}" --manifest "${PAPER1_REMOTE_CAMPAIGN_ROOT}/nvidia-campaign-v4-final/manifest/main-authorization.json" --release "${PAPER1_RELEASE_MANIFEST}" --spool-dir "${MR_SPOOL_ROOT}/nvidia-campaign-v4-final" --model main7b
paper1ctl qualify --campaign nvidia-campaign-v4-final --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}" --authorization "${PAPER1_REMOTE_CAMPAIGN_ROOT}/nvidia-campaign-v4-final/manifest/qualify-authorization.json" --model external3b --release "${PAPER1_RELEASE_MANIFEST}"
paper1ctl collect --campaign nvidia-campaign-v4-final --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}" --manifest "${PAPER1_REMOTE_CAMPAIGN_ROOT}/nvidia-campaign-v4-final/manifest/main-authorization.json" --release "${PAPER1_RELEASE_MANIFEST}" --spool-dir "${MR_SPOOL_ROOT}/nvidia-campaign-v4-final" --model external3b
# after both blocks: stop-owned (driver order), then S6
paper1ctl stop-owned --campaign nvidia-campaign-v4-final --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}"
# S6: stage, install and sign the closing scope (reviewer round-17 ruling item 62; R2 runs 2-3 refused AUTH_IS_NONE without them)
python3 "${PAPER1_PREPARE_INPUTS_SCRIPT}" stage --campaign nvidia-campaign-v4-final --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}" --scope closing --release "${PAPER1_RELEASE_MANIFEST}" --max-seconds "${MR_FINAL_CLOSING_S}" --max-usd "${MR_FINAL_CLOSING_USD}" --hourly-rate-usd "${MR_RATE}" --output-dir "${PAPER1_REMOTE_CAMPAIGN_ROOT}/nvidia-campaign-v4-final/manifest/prepared-closing"
python3 -c 'import importlib.util, pathlib, sys; spec = importlib.util.spec_from_file_location("prep", sys.argv[1]); mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod); mod.install_active_stage_manifest(pathlib.Path(sys.argv[2]), campaign_id=sys.argv[3], stage_scope=sys.argv[4], candidate_stage_manifest=pathlib.Path(sys.argv[5]))' "${PAPER1_PREPARE_INPUTS_SCRIPT}" "${PAPER1_REMOTE_CAMPAIGN_ROOT}/nvidia-campaign-v4-final" nvidia-campaign-v4-final closing "${PAPER1_REMOTE_CAMPAIGN_ROOT}/nvidia-campaign-v4-final/manifest/prepared-closing/stage-manifest.json"
p1_sign_auth "${PAPER1_REMOTE_CAMPAIGN_ROOT}/nvidia-campaign-v4-final/manifest/prepared-closing/authorization.request.json" "${PAPER1_REMOTE_CAMPAIGN_ROOT}/nvidia-campaign-v4-final/manifest/closing-authorization.json" "${MR_OPERATOR}"
paper1ctl closing-check --campaign nvidia-campaign-v4-final --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}" --authorization "${PAPER1_REMOTE_CAMPAIGN_ROOT}/nvidia-campaign-v4-final/manifest/closing-authorization.json" --release "${PAPER1_RELEASE_MANIFEST}"
# export (then the admission-defect check, copy and verify-copy of E.1 item 6)
paper1ctl export --campaign nvidia-campaign-v4-final --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}" --destination "${MR_EXPORTS}/nvidia-campaign-v4-final"
```

Rules between the steps (no researcher needs to be present, Q19):

- Nothing that starts a server runs between a model's `qualify --model` and its `collect --model` (no preflight, plain `qualify`, `closing-check`, the other model's `qualify --model`); a reboot counts too. Otherwise collect refuses `QUALIFY_NOT_AFTER_LATEST_RESTART`: run that model's `qualify --model` again, then collect. The same holds after an interrupted collect (its start is a server-session line): `qualify --model` again before resuming.
- `qualify --model <m>` exit 2 with `FINAL_START_STOP` (FINAL-start / DEV-opening ratio outside 1 ± 0.05, record 1 §9.4) or `START_CHECK_STOPPED` (a repeat unresolved, or `CAPACITY_REPLICATES_DISAGREE`, d > 0.05): **that model's** FINAL block is not collected; it is reported. Go on with the other model's pair; do not retry the stopped one. Collect refuses the block anyway (`FINAL_START_STOP` / `START_CHECK_REPORT_MISSING`).
- One model's block per collect; without `--model` a two-model run set is refused (`PER_MODEL_BLOCK_REQUIRED`). FINAL is never replaced (§6.1 c) and nothing is rerun after measurement starts (L5).
- `estimate` stays refused for FINAL. The FINAL collect output is sealed; no command here reads it.
- Cost (Q28 (a), cost model, not measured): FINAL qualify 3.92 h / 8.58 USD (A/B/C once +2.72 h / +5.95 USD over record 1 §8's 1.20 h for the repeats).

### C.1 Stop-and-ask: `MU_HAT_USED_HAS_NULL` (Q33 f), at the 7B `fit-dev`, before the FINAL block

The pre-FINAL gate does not stop on it (inferred from code: no `analysis/preregistered` gate module reads `mu_hat_used`), and the pod commands cannot see it. μ̂ is known on the Mac as soon as the 7B DEV fit exists, after DEV export and before any FINAL command (batch plan (iii), reviewer Q33 (f) intent "before the FINAL block"): `fit-dev` computes the values the freeze will freeze, records the check in its run record (`pipeline-v4-run.json` → `mu_hat_check`), prints `"mu_hat_check": "MU_HAT_USED_HAS_NULL"` in its summary and `WARNING: MU_HAT_USED_HAS_NULL: <model> mu_hat_used is null at c = [...]` on stderr. The model freeze (7B `freeze`, 3B `freeze-3b`) repeats the same check later; it needs the sealed-FINAL inventory digest and so runs only after FINAL collection and export (decision (e)).

**If it appears at the 7B `fit-dev` (section A.6 command): stop before the FINAL block (before FINAL `init-campaign` on the pod) and ask the researcher.** With a null, L1 / L1-const are `NOT_EVALUATED_NO_MU_HAT` and H1 / H4 `NOT_EVALUATED`; the decision to collect FINAL anyway is the researcher's (nothing is refused). The 3B `fit-dev` prints the same check for 3B, but it needs the 7B model freeze as its parent and so runs only after FINAL; there the 3B check is reported, as at the freeze.

```bash
python -m analysis.main.pipeline_v4 fit-dev --model-id main7b --out "${MR_RESULTS}/fit-dev-main7b" --campaign-dir "${MR_COPIES}/nvidia-campaign-v4-dev" --asset-root "${MR_ASSET_ROOT}" --config "${MR_COPIES}/nvidia-campaign-v4-dev/manifest/nvidia-campaign-v4-dev.toml" --replacement-campaign-dir "${MR_COPIES}/nvidia-campaign-v4-dev-replacement" --replacement-config "${MR_COPIES}/nvidia-campaign-v4-dev-replacement/manifest/nvidia-campaign-v4-dev-replacement.toml" --topup-campaign-dir "${MR_COPIES}/nvidia-campaign-v4-dev-topup" --topup-config "${MR_COPIES}/nvidia-campaign-v4-dev-topup/manifest/nvidia-campaign-v4-dev-topup.toml"
```

Read the printed `mu_hat_check` (and stderr) before anything else; `COMPLETE` → go on to the FINAL block; `MU_HAT_USED_HAS_NULL` → stop and ask.

### C.2 Mac side: the WP5 contract (after the WP5 decision, before the 7B freeze)

Reviewer ruling 2026-12-09 WP5 contract writer; signed WP5 record §4 row "G1–G7 all pass". Inputs: the WP5 decision report of the pre-FINAL gate (`analysis.preregistered.wp5_gates`, run with `--winning-family` and `--dev-fit`; P1 sets `MR_WP5_DECISION` to its `--out` file and `MR_WP5_DECISION_SHA256` to its SHA-256), the 7B DEV fit of C.1, the DEV and replacement copies. Do it right after the WP5 decision; since reviewer ruling 2026-12-11 (round 11 point 4) the WP5 decision and this step run after the pod is returned and before the freeze (section E (ii)); the values are DEV values and FINAL is never read. Without a replacement campaign the two replacement flags are left out; without a top-up campaign `--topup-campaign-dir` is left out. If the decision is not eligible, `wp5-contract` refuses `WP5_DECISION_NOT_ELIGIBLE`: steps 1–3 are skipped and the UNSUPPORTED branch below is run instead.

1. Dry run: prints the value rows of the re-sign template (`docs/plans/2026-12-09-paper1-wp5-resign-template-plan.md`), writes nothing.
2. Re-sign: the researcher copies the template to `docs/decisions/<date>-paper1-wp5-resign-values.md`, pastes the printed rows unchanged, fills `code_commit`, signs the sign-off row and commits the file; P1 sets `MR_WP5_RESIGN_RECORD` to it. Nobody else signs; an empty row refuses `WP5_RESIGN_NOT_SIGNED`, a changed value `WP5_RESIGN_VALUES_DIFFER`.
3. Write: the contract goes to `${MR_RESULTS}/wp5-contract/wp5-contract.json` (written once); set `MR_WP5_CONTRACT` to that path. The command prints its SHA-256, `contract_sha256` and `decision_record_sha256`; the researcher records them in the WP5 record's "Values filled (re-sign)" row.

```bash
python -m analysis.main.pipeline_v4 wp5-contract --campaign-dir "${MR_COPIES}/nvidia-campaign-v4-dev" --replacement-campaign-dir "${MR_COPIES}/nvidia-campaign-v4-dev-replacement" --replacement-config "${MR_COPIES}/nvidia-campaign-v4-dev-replacement/manifest/nvidia-campaign-v4-dev-replacement.toml" --topup-campaign-dir "${MR_COPIES}/nvidia-campaign-v4-dev-topup" --wp5-decision "${MR_WP5_DECISION}" --wp5-decision-sha256 "${MR_WP5_DECISION_SHA256}" --dev-fit "${MR_RESULTS}/fit-dev-main7b/dev-fit.json" --dev-fit-sha256 "${MR_DEV_FIT_SHA256}" --out "${MR_RESULTS}/wp5-contract" --dry-run
python -m analysis.main.pipeline_v4 wp5-contract --campaign-dir "${MR_COPIES}/nvidia-campaign-v4-dev" --replacement-campaign-dir "${MR_COPIES}/nvidia-campaign-v4-dev-replacement" --replacement-config "${MR_COPIES}/nvidia-campaign-v4-dev-replacement/manifest/nvidia-campaign-v4-dev-replacement.toml" --topup-campaign-dir "${MR_COPIES}/nvidia-campaign-v4-dev-topup" --wp5-decision "${MR_WP5_DECISION}" --wp5-decision-sha256 "${MR_WP5_DECISION_SHA256}" --dev-fit "${MR_RESULTS}/fit-dev-main7b/dev-fit.json" --dev-fit-sha256 "${MR_DEV_FIT_SHA256}" --resign-record "${MR_WP5_RESIGN_RECORD}" --out "${MR_RESULTS}/wp5-contract"
```

Refusals (each names its cause): `WP5_DECISION_NOT_BOUND` (decision report, DEV fit and DEV ledger are not one chain, or a SHA-256 differs), `WP5_SUPPORT_PROVISIONAL` (G3 support not counted on the winning kernel's rows), `WP5_VALUE_MISSING`, `WP5_RELEASE_NOT_RECORDED` / `WP5_RELEASE_COPY_NOT_CANONICAL` (no preflight copy `manifest/release.json`), `WP5_CAPACITY_WORKLOAD_NOT_RECORDED`, `WP5_ADMISSION_RECEIPT_MISSING` / `WP5_ADMISSION_RECEIPT_SCHEMA`, `WP5_KERNEL_USES_Q_ADM`, `WP5_RESIGN_VALUE_MISSING`. Each is a stop and report; nothing is edited by hand.

**UNSUPPORTED branch** (reviewer ruling 2026-12-10 Q47 (1)): when the decision is not ELIGIBLE (`UNSUPPORTED_SUPPORT_OR_TELEMETRY`, `UNSUPPORTED_NO_ELIGIBLE_KERNEL`, `NOT_FROZEN_G6`, `NOT_FROZEN_G4_OR_G7`, `NOT_FROZEN_GATE_INCONCLUSIVE`), the tool writes the UNSUPPORTED contract; nothing is written by hand and nobody re-signs (the WP5 record re-signs only its FROZEN_WP5 row, §4). The contract is `{"status": "UNSUPPORTED", "reason": ...}`; the reason is the decision code and its action text from the report, followed by the bound digests (decision report, DEV fit, DEV ledger, and the release copy and capacity workload where the DEV campaign records them, else `NOT_RECORDED`). It is written once to `${MR_RESULTS}/wp5-contract/wp5-contract.json`; set `MR_WP5_CONTRACT` to that path as in step 3. Refusals: `WP5_DECISION_ELIGIBLE` (use steps 1–3), `WP5_DECISION_INCOMPLETE` (a gate has no outcome yet: evaluate it, then rerun the WP5 decision), `WP5_DECISION_UNREADABLE`, `WP5_DECISION_NOT_BOUND`. Both branches also report on stderr `release_json_check` (reviewer ruling 2026-12-10 Q45 (b)): `MATCH`, `DIFFERS` or `NOT_COMPARED` between the DEV copy of `release.json` and the checkout's `environment/nvidia/release.json`; it never refuses, and a `DIFFERS` is reported to the researcher.

```bash
python -m analysis.main.pipeline_v4 wp5-contract --unsupported --campaign-dir "${MR_COPIES}/nvidia-campaign-v4-dev" --replacement-campaign-dir "${MR_COPIES}/nvidia-campaign-v4-dev-replacement" --replacement-config "${MR_COPIES}/nvidia-campaign-v4-dev-replacement/manifest/nvidia-campaign-v4-dev-replacement.toml" --topup-campaign-dir "${MR_COPIES}/nvidia-campaign-v4-dev-topup" --wp5-decision "${MR_WP5_DECISION}" --wp5-decision-sha256 "${MR_WP5_DECISION_SHA256}" --dev-fit "${MR_RESULTS}/fit-dev-main7b/dev-fit.json" --dev-fit-sha256 "${MR_DEV_FIT_SHA256}" --out "${MR_RESULTS}/wp5-contract"
```

### C.3 Mac side: the 7B freeze (after FINAL)

After FINAL, the freeze prints the same μ̂ check (it must agree with the fit-dev one; a disagreement is a stop and report). It compares the contract's `release_json_sha256` and `capacity_workload_sha256` with the DEV campaign's records (`WP5_CONTRACT_RELEASE_MISMATCH`, `WP5_CONTRACT_CAPACITY_WORKLOAD_MISMATCH`) and refuses a synthetic or rehearsal contract (`WP5_CONTRACT_NOT_PRODUCTION`). An UNSUPPORTED contract of the C.2 branch is not compared (`NOT_APPLICABLE` in the run file); with no eligible kernel the freeze has no M3 (`UNSUPPORTED_NO_ELIGIBLE_KERNEL`), otherwise G5 is `NOT_EVALUATED` with the WP5 reason:

First the two FINAL design inputs of the freeze (reviewer round-19 ruling item 68): the sealed-FINAL inventory digest of the verified FINAL archive (it prints only the digest; set `MR_SEALED_FINAL_INVENTORY_SHA256` to it) and the FINAL schedule hashes with the production command (`analysis.adapter schedule-hashes`, FINAL design data from the run table, the FINAL copy's asset inventory and scenario freeze; it reads no `sealed-final/` content; written once, with a `manifest.json` of its inputs and code state). R2 runs 1–4 took the hashes from an inline script calling the same function (`analysis.adapter.schedule.final_schedule_hashes`); on the R2 run 4 copy the production command wrote a byte-identical file.

`--expected-asset-manifest-sha256` (reviewer round-20 ruling B.1) is the SHA-256 that the FINAL copy's `manifest/export-inventory.json` records for `workload/manifest.json`; it is read from that entry, never re-hashed and never taken from the release descriptor. No entry: `STOP`, do not run `schedule-hashes`, report. The Mac runner (`tests/t3_fake_vllm/mac_side_sheet.py`, `final_workload_manifest_sha256`) reads the same entry and refuses the same way.

```sh
MR_FINAL_WORKLOAD_MANIFEST_SHA256=$(python3 -c 'import json, re, sys; f = json.load(open(sys.argv[1])).get("files") or {}; e = f.get("workload/manifest.json"); s = e.get("sha256") if isinstance(e, dict) else None; print(s) if isinstance(s, str) and re.fullmatch("[0-9a-f]{64}", s) else sys.exit("FINAL_WORKLOAD_MANIFEST_NOT_IN_INVENTORY: " + sys.argv[1])' "${MR_COPIES}/nvidia-campaign-v4-final/manifest/export-inventory.json") && export MR_FINAL_WORKLOAD_MANIFEST_SHA256 && echo "MR_FINAL_WORKLOAD_MANIFEST_SHA256=${MR_FINAL_WORKLOAD_MANIFEST_SHA256}" || echo "STOP: no workload/manifest.json entry in the FINAL inventory; do not run schedule-hashes"
```

```bash
python -m analysis.preregistered.sealed_final digest --archive "${MR_FINAL_ARCHIVE}" --copy-receipt "${MR_FINAL_COPY_RECEIPT}"
python -m analysis.adapter schedule-hashes --campaign "${MR_COPIES}/nvidia-campaign-v4-final" --asset-root "${MR_FINAL_ASSET_ROOT}" --campaign-config "${MR_COPIES}/nvidia-campaign-v4-final/manifest/nvidia-campaign-v4-final.toml" --repo-root "${MR_ANALYSIS_CHECKOUT}" --expected-asset-manifest-sha256 "${MR_FINAL_WORKLOAD_MANIFEST_SHA256}" --out "${MR_RESULTS}/final-schedule-hashes"
python -m analysis.main.pipeline_v4 freeze --out "${MR_RESULTS}/freeze-main7b" --campaign-dir "${MR_COPIES}/nvidia-campaign-v4-dev" --asset-root "${MR_ASSET_ROOT}" --config "${MR_COPIES}/nvidia-campaign-v4-dev/manifest/nvidia-campaign-v4-dev.toml" --replacement-campaign-dir "${MR_COPIES}/nvidia-campaign-v4-dev-replacement" --replacement-config "${MR_COPIES}/nvidia-campaign-v4-dev-replacement/manifest/nvidia-campaign-v4-dev-replacement.toml" --topup-campaign-dir "${MR_COPIES}/nvidia-campaign-v4-dev-topup" --topup-config "${MR_COPIES}/nvidia-campaign-v4-dev-topup/manifest/nvidia-campaign-v4-dev-topup.toml" --dev-fit "${MR_RESULTS}/fit-dev-main7b/dev-fit.json" --dev-fit-sha256 "${MR_DEV_FIT_SHA256}" --wp5-contract "${MR_WP5_CONTRACT}" --final-config "${MR_COPIES}/nvidia-campaign-v4-final/manifest/nvidia-campaign-v4-final.toml" --final-schedule-hashes "${MR_FINAL_SCHEDULE_HASHES}" --sealed-final-inventory-sha256 "${MR_SEALED_FINAL_INVENTORY_SHA256}" --pre-final-gate "${MR_PRE_FINAL_GATE}"
```

### C.4 Mac side: the 3B fit, G1-3B and `freeze-3b` (after the 7B freeze, before `evaluate`)

The 3B `fit-dev` takes the 7B model freeze as its parent (C.3), so it runs after FINAL; then G1-3B (E.2) on the DEV-3B copy with the 3B DEV fit, then `freeze-3b` with that file (`--g1-3b`; a file that did not pass makes the 3B M3 UNSUPPORTED, `G1_3B_NOT_PASSED`). The 3B lines take no replacement (none exists for 3B) and no top-up flags unless a 3B top-up ran (then `--topup-campaign-dir` / `--topup-config` of the top-up copy, as in the 7B lines; reviewer item 65). With no eligible 7B kernel these three lines are not run and `evaluate` takes `--external3b-not-frozen` (E.2, item 52). The 3B `fit-dev` prints the μ̂ check for 3B (C.1); it is reported, as at the freeze.

```bash
python -m analysis.main.pipeline_v4 fit-dev --model-id external3b --out "${MR_RESULTS}/fit-dev-external3b" --campaign-dir "${MR_COPIES}/nvidia-campaign-v4-dev-3b" --asset-root "${MR_ASSET_ROOT_3B}" --config "${MR_COPIES}/nvidia-campaign-v4-dev-3b/manifest/nvidia-campaign-v4-dev-3b.toml" --parent-manifest "${MR_FREEZE_7B_MANIFEST}" --parent-receipt "${MR_FREEZE_7B_RECEIPT}" --parent-receipt-sha256 "${MR_FREEZE_7B_RECEIPT_SHA256}"
python -m analysis.preregistered.wp5_attest --gate G1-3B --out "${MR_RESULTS}/wp5-attest/g1-3b.json" --campaign-dir "${MR_COPIES}/nvidia-campaign-v4-dev-3b" --asset-root "${MR_ASSET_ROOT_3B}" --config "${MR_COPIES}/nvidia-campaign-v4-dev-3b/manifest/nvidia-campaign-v4-dev-3b.toml" --dev-fit "${MR_RESULTS}/fit-dev-external3b/dev-fit.json" --expected-dev-fit-sha256 "${MR_DEV3B_FIT_SHA256}"
python -m analysis.main.pipeline_v4 freeze-3b --out "${MR_RESULTS}/freeze-external3b" --campaign-dir "${MR_COPIES}/nvidia-campaign-v4-dev-3b" --asset-root "${MR_ASSET_ROOT_3B}" --config "${MR_COPIES}/nvidia-campaign-v4-dev-3b/manifest/nvidia-campaign-v4-dev-3b.toml" --dev-fit "${MR_RESULTS}/fit-dev-external3b/dev-fit.json" --dev-fit-sha256 "${MR_DEV3B_FIT_SHA256}" --parent-manifest "${MR_FREEZE_7B_MANIFEST}" --parent-receipt "${MR_FREEZE_7B_RECEIPT}" --parent-receipt-sha256 "${MR_FREEZE_7B_RECEIPT_SHA256}" --wp5-contract "${MR_WP5_CONTRACT}" --final-config "${MR_COPIES}/nvidia-campaign-v4-final/manifest/nvidia-campaign-v4-final.toml" --final-schedule-hashes "${MR_FINAL_SCHEDULE_HASHES}" --sealed-final-inventory-sha256 "${MR_SEALED_FINAL_INVENTORY_SHA256}" --g1-3b "${MR_RESULTS}/wp5-attest/g1-3b.json" --g1-3b-sha256 "${MR_G1_3B_SHA256}"
```

## E. Mac side: what runs while the pod is rented, and what runs after it is returned (reviewer ruling 2026-12-11 round 11 point 4)

Two groups. Group (i) holds the checks whose answer can still change what the pod does (a top-up, a stop before FINAL, an unsealed session); they run while the pod is rented. Group (ii) holds `wp5-attest`, the WP5 decision and `wp5-contract`; nothing in them changes a pod command, so they run after the pod is returned and before `freeze` (signed gate readings note of 2026-12-11). The Gap 1/6B TRAIN-only report runs off the critical path: it starts on the Mac once the 7B TRAIN set is final, while the pod collects FINAL; `freeze` does not wait for it, and `evaluate` comes after it is written (reviewer ruling 2026-12-14 item 51; E.1 item 5, E.4).

### E.1 Group (i): while the pod is rented

1. DEV and DEV-3B export, `verify-copy` (P1).
2. The replacement campaign when a DEV OPEN-DEV SELECTION run was lost to `CLIENT_TIMEOUT_CONFIRMED_STOP` (section A). A run cut by an unconfirmed stop (D6, ruling 2026-12-11 item 50) is not replaced: it stays PARTIAL and the Mac side reads it under FEWER_SELECTION_RUNS.
3. The pre-FINAL gate (sample-size record §6A.4), two reports. (a) The coverage gates (`coverage_gates_v4`): a failed cell is topped up (section B) before FINAL; after a top-up's export and `verify-copy`, run it again with `--topup-campaign-dir` to a new `--out` (before/after, Q41; without a top-up the second line is left out). (b) H1b (`h1b_scv1`): SCV₁ of the TRAIN CL-MIX1 K01 runs, seeds 11 and 29, and its predicted direction, written before FINAL is collected; `MR_PRE_FINAL_GATE` is this report, the one `freeze --pre-final-gate` (C.3) accepts (`paper1-h1b-scv1-v1`; reviewer round-17 ruling item 64: the coverage report was refused there in R2 run 4). H1b reads the DEV copy only, no top-up: its signed rule (DR-1 H1b, `docs/decisions/2026-11-14-paper1-dr1-scope-questions-hypotheses.md:81`) names seeds 11 and 29, and a top-up run is seed 113.

```bash
python -m analysis.preregistered.coverage_gates_v4 --campaign-dir "${MR_COPIES}/nvidia-campaign-v4-dev" --asset-root "${MR_ASSET_ROOT}" --out "${MR_RESULTS}/coverage-gates-main7b.json"
python -m analysis.preregistered.coverage_gates_v4 --campaign-dir "${MR_COPIES}/nvidia-campaign-v4-dev" --asset-root "${MR_ASSET_ROOT}" --topup-campaign-dir "${MR_COPIES}/nvidia-campaign-v4-dev-topup" --out "${MR_RESULTS}/coverage-gates-main7b-with-topup.json"
python -m analysis.preregistered.h1b_scv1 --campaign-dir "${MR_COPIES}/nvidia-campaign-v4-dev" --asset-root "${MR_ASSET_ROOT}" --out "${MR_RESULTS}/h1b-scv1.json"
```
4. The 7B `fit-dev` (C.1): `MU_HAT_USED_HAS_NULL` is a stop-and-ask before the FINAL block.
5. **The Gap 1/6B TRAIN-only report** (reviewer ruling 2026-12-14 item 51), started on the Mac as soon as the 7B TRAIN set is final: after the pre-FINAL gate (item 3), after the top-up export and `verify-copy` if a top-up ran, and with the 7B DEV fit those TRAIN rows were fitted with. It runs in the background while the pod collects FINAL; nothing on the pod or the Mac waits for it, except `evaluate` (E.4). §1.4 uses B = 2 000 and the signed estimator; `--workers` only spreads the refits over processes (all bootstrap index sets are drawn first, results gathered in index order; the report bytes are the same for every `--workers`, test `tests/analysis/test_train_only_report_v4.py::test_report_b10_is_byte_identical_sequential_vs_parallel`). The report records `train_split_sha256` and `analysis_code_hash`; it is not a gate and `evaluate` does not read it. Its printed `section_1_5` `STOP_AND_ASK_BEFORE_FREEZE` is a stop: ask the researcher before `freeze`. Run time: E.3.

```bash
python -m analysis.preregistered.train_only_report_v4 --workers 8 --out "${MR_RESULTS}/gap1-6b-train-report.json" --campaign-dir "${MR_COPIES}/nvidia-campaign-v4-dev" --asset-root "${MR_ASSET_ROOT}" --config "${MR_COPIES}/nvidia-campaign-v4-dev/manifest/nvidia-campaign-v4-dev.toml" --topup-campaign-dir "${MR_COPIES}/nvidia-campaign-v4-dev-topup" --topup-config "${MR_COPIES}/nvidia-campaign-v4-dev-topup/manifest/nvidia-campaign-v4-dev-topup.toml" --dev-fit "${MR_RESULTS}/fit-dev-main7b/dev-fit.json" --expected-dev-fit-sha256 "${MR_DEV_FIT_SHA256}"
```

Start it detached (for example `nohup <line above> > "${MR_RESULTS}/gap1-6b-train-report.log" 2>&1 &`) and note its PID; without a top-up campaign the two top-up flags are left out.

6. **Admission evidence of every exported campaign** (reviewer ruling 2026-12-14 item 54 (1)), per campaign (DEV, DEV-3B, replacement, top-up, FINAL), after its export and before the pod is returned. An UNSEALED session of a COMPLETE run fails G1 (no M3) and can be fixed only while the pod exists. The export prints `admission_evidence_defects` in its result line and one `WARNING` per defect class (`admission_defect_warnings`; rc stays 0); read the list from the archive's inventory with the code's own reader (`nvidia_campaign.read_export_admission_defects`), on the pod, from `/opt/paper1` (`CID` is the campaign id, `MR_EXPORT_DIR` the export's `--destination`; a REHEARSAL export's archive is `${CID}-REHEARSAL.tar`):

```sh
python3 -c 'import sys; from paper1.nvidia_campaign import read_export_admission_defects as r; d = r(sys.argv[1]); print(f"admission_evidence_defects: {len(d)}"); print(*d, sep="\n"); sys.exit(1 if d else 0)' "${MR_EXPORT_DIR}/${CID}.tar"
```

   - rc 0, `admission_evidence_defects: 0`: go on.
   - rc 1 (defects listed): run `stop-owned` for that campaign (it seals left-over sessions, `seal_unsealed_admission_sessions`), export again to a new destination (an export directory is never reused), and run the check above on the new archive. Copy and `verify-copy` the new archive, not the first one.
   - Still defects after the second export: **stop and ask the researcher before the pod is returned** (a SEAL_STALE, SEAL_FAILED or segment defect has no remedy on the pod; the report check and G1 fail on it).

```bash
paper1ctl stop-owned --campaign "${MR_CAMPAIGN}" --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}"
paper1ctl export --campaign "${MR_CAMPAIGN}" --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}" --destination "${MR_EXPORTS}/${MR_CAMPAIGN}-export-2"
```

Neither `verify-copy` nor the pre-FINAL gate looks at these defects today (no refusal, no warning: `nvidia_campaign.verify_campaign_copy` checks digests, inventory and ledger only; `coverage_gates_v4` reads no admission evidence); only the export's own warning, the measurement report's integrity section (`measurement_report_v4._evidence_integrity`) and G1 (a) of `wp5-attest` see them, the last two after the pod is gone. So this check is the operator's.

### E.2 Group (ii): after the pod is returned, before `freeze`

Inputs are the verified copies under `${MR_COPIES}` and the 7B DEV fit of C.1 (`MR_DEV_FIT_SHA256`). Each `wp5-attest` file is computed from the named inputs and written once to `${MR_RESULTS}/wp5-attest/`; a missing or unreadable input refuses (`WP5_ATTEST_INPUT_MISSING`, `WP5_ATTEST_INPUT_UNREADABLE`, `WP5_ATTEST_OUT_EXISTS`, `WP5_ATTEST_DEV_FIT_NOT_BOUND`); nobody types an outcome. Without a replacement or top-up campaign the corresponding flags are left out. G4 runs on a clean checkout of the release commit with the release Python (P1 sets `MR_RELEASE_CHECKOUT`, `MR_RELEASE_COMMIT`, `MR_RELEASE_PYTHON`); its pytest log is written beside the file (`<out>.pytest.log`).

```bash
python -m analysis.preregistered.wp5_attest --gate G1 --out "${MR_RESULTS}/wp5-attest/g1.json" --campaign-dir "${MR_COPIES}/nvidia-campaign-v4-dev" --asset-root "${MR_ASSET_ROOT}" --config "${MR_COPIES}/nvidia-campaign-v4-dev/manifest/nvidia-campaign-v4-dev.toml" --dev-fit "${MR_RESULTS}/fit-dev-main7b/dev-fit.json" --expected-dev-fit-sha256 "${MR_DEV_FIT_SHA256}" --replacement-campaign-dir "${MR_COPIES}/nvidia-campaign-v4-dev-replacement" --replacement-config "${MR_COPIES}/nvidia-campaign-v4-dev-replacement/manifest/nvidia-campaign-v4-dev-replacement.toml" --topup-campaign-dir "${MR_COPIES}/nvidia-campaign-v4-dev-topup" --topup-config "${MR_COPIES}/nvidia-campaign-v4-dev-topup/manifest/nvidia-campaign-v4-dev-topup.toml"
python -m analysis.preregistered.wp5_attest --gate G3 --out "${MR_RESULTS}/wp5-attest/g3-dry-run.json" --campaign-dir "${MR_COPIES}/nvidia-campaign-v4-dev" --asset-root "${MR_ASSET_ROOT}" --config "${MR_COPIES}/nvidia-campaign-v4-dev/manifest/nvidia-campaign-v4-dev.toml" --dev-fit "${MR_RESULTS}/fit-dev-main7b/dev-fit.json" --expected-dev-fit-sha256 "${MR_DEV_FIT_SHA256}" --replacement-campaign-dir "${MR_COPIES}/nvidia-campaign-v4-dev-replacement" --replacement-config "${MR_COPIES}/nvidia-campaign-v4-dev-replacement/manifest/nvidia-campaign-v4-dev-replacement.toml" --topup-campaign-dir "${MR_COPIES}/nvidia-campaign-v4-dev-topup" --topup-config "${MR_COPIES}/nvidia-campaign-v4-dev-topup/manifest/nvidia-campaign-v4-dev-topup.toml"
python -m analysis.preregistered.wp5_attest --gate G6 --out "${MR_RESULTS}/wp5-attest/g6.json" --campaign-dir "${MR_COPIES}/nvidia-campaign-v4-dev" --asset-root "${MR_ASSET_ROOT}" --config "${MR_COPIES}/nvidia-campaign-v4-dev/manifest/nvidia-campaign-v4-dev.toml" --dev-fit "${MR_RESULTS}/fit-dev-main7b/dev-fit.json" --expected-dev-fit-sha256 "${MR_DEV_FIT_SHA256}" --replacement-campaign-dir "${MR_COPIES}/nvidia-campaign-v4-dev-replacement" --replacement-config "${MR_COPIES}/nvidia-campaign-v4-dev-replacement/manifest/nvidia-campaign-v4-dev-replacement.toml" --topup-campaign-dir "${MR_COPIES}/nvidia-campaign-v4-dev-topup" --topup-config "${MR_COPIES}/nvidia-campaign-v4-dev-topup/manifest/nvidia-campaign-v4-dev-topup.toml"
python -m analysis.preregistered.wp5_attest --gate G4 --out "${MR_RESULTS}/wp5-attest/g4.json" --repo "${MR_RELEASE_CHECKOUT}" --release-commit "${MR_RELEASE_COMMIT}" --python "${MR_RELEASE_PYTHON}"
python -m analysis.preregistered.wp5_attest --gate G7 --out "${MR_RESULTS}/wp5-attest/g7.json" --repo "${MR_RELEASE_CHECKOUT}" --release-commit "${MR_RELEASE_COMMIT}"
python -m analysis.preregistered.wp5_gates --out "${MR_RESULTS}/wp5-decision.json" --campaign-dir "${MR_COPIES}/nvidia-campaign-v4-dev" --asset-root "${MR_ASSET_ROOT}" --winning-family "${MR_WINNING_FAMILY}" --dev-fit "${MR_RESULTS}/fit-dev-main7b/dev-fit.json" --expected-dev-fit-sha256 "${MR_DEV_FIT_SHA256}" --replacement-campaign-dir "${MR_COPIES}/nvidia-campaign-v4-dev-replacement" --replacement-campaign-config "${MR_COPIES}/nvidia-campaign-v4-dev-replacement/manifest/nvidia-campaign-v4-dev-replacement.toml" --topup-campaign-dir "${MR_COPIES}/nvidia-campaign-v4-dev-topup" --g1 "${MR_RESULTS}/wp5-attest/g1.json" --g3-dry-run "${MR_RESULTS}/wp5-attest/g3-dry-run.json" --g4 "${MR_RESULTS}/wp5-attest/g4.json" --g6 "${MR_RESULTS}/wp5-attest/g6.json" --g7 "${MR_RESULTS}/wp5-attest/g7.json"
```

Then C.2 (`wp5-contract`, FROZEN_WP5 steps 1–3 or the UNSUPPORTED branch) with `MR_WP5_DECISION` = `${MR_RESULTS}/wp5-decision.json`, then the 7B freeze (C.3).

- **Gap 1/6B TRAIN-only report** (not a gate; nothing from it enters a selection, a fit or the freeze). It refuses SELECTION or FINAL rows (`TRAIN_ONLY_REPORT_NON_TRAIN_ROW`) and a DEV fit whose TRAIN rows differ (`TRAIN_ONLY_REPORT_NOT_THE_FITS_ROWS`). Read its printed summary: `section_1_5` `NOT_APPLICABLE` with `n_pairs` 0 is the expected v4 answer (one cap, 1024; never a PASS); `STOP_AND_ASK_BEFORE_FREEZE` (match rate below 0.95) is a **stop: ask the researcher before `freeze`**. `section_6b2` `NOT_COMPUTABLE` is a P1 deviation line (no `mean_itl_ms` in the v4 raw evidence). Run time: see the table; §1.4 (B = 2000) is the long part.
- **G1-3B** runs after the 3B `fit-dev` (it needs the 7B model freeze as parent, so after FINAL) and before `freeze-3b`, on the DEV-3B copy (and its top-up, if a 3B top-up ran), with the 3B DEV fit; `freeze-3b` then takes `--g1-3b <file> --g1-3b-sha256 <its SHA-256>`, and a file that did not pass makes the 3B M3 UNSUPPORTED (`G1_3B_NOT_PASSED`); the 7B gate is not affected. The command line is in C.4 (reviewer round-19 ruling item 68).
- **No eligible kernel** in the 7B DEV fit (reviewer ruling 2026-12-14 item 52; record 2 of 2026-12-07 §1.1): the DEV fit evaluated kernel selection and none is eligible, so `wp5-attest` writes the G3 and G6 files with outcome `NOT_EVALUATED`, reason `NO_ELIGIBLE_KERNEL` and the DEV fit's SHA-256 (`dev_fit_sha256`); G1, G4 and G7 are attested as usual and `wp5_gates` still computes G2 and the G3 support. Run the same commands. With `--dev-fit` the decision is `UNSUPPORTED_NO_ELIGIBLE_KERNEL` (or `UNSUPPORTED_SUPPORT_OR_TELEMETRY` when G1, G2 or the G3 support fails), never `INCOMPLETE`; then C.2's UNSUPPORTED branch (`wp5-contract --unsupported`) and the 7B freeze without M3. `INCOMPLETE` means a gate file or the DEV fit was not given (kernel selection not evaluated): give it and rerun the decision. A `NO_ELIGIBLE_KERNEL` file of another DEV fit (or of a fit with a kernel) is refused (exit 2). The 3B model has no 7B family to carry (the 3B `fit-dev` refuses); `evaluate` then runs with `--external3b-not-frozen`.

### E.3 Measured run time per command

Measured on the Mac (Apple Silicon, main `.venv`, Python 3.12) on 2026-12-11, on a synthetic W3 world tree at the reference DEV sizes (CL-MIX1 K01 2 000 attempts, other CL-MIX1 1 000, OPEN-DEV 2 000, other cells 40; 9 SELECTION runs of 2 000 attempts; 30 000 TRAIN kernel rows), labelled rehearsal data, `--rehearsal`; another test ran on the same machine at the same time. The main DEV has more rows (OPEN-DEV SELECTION runs of 2 200 attempts), so the real times are longer; the §1.4 line is the one that matters.

| Command (group) | Measured | On what | Note |
|---|---|---|---|
| `coverage_gates_v4` (i) | 0.5 s | world tree | pre-FINAL coverage gates |
| `pipeline_v4 fit-dev` 7B (i) | 230 s | world tree | |
| `wp5_attest --gate G1` (ii) | 4.7 s to the refusal | world tree | the world tree has no qualification report: refused `WP5_ATTEST_INPUT_MISSING` (expected); on handmade fixtures with 2 runs below 1 s; on the pilot-2 extract (24 runs, 8 690 kernel rows, read only) 1.5 s for checks (a)-(d) |
| `wp5_attest --gate G3` (ii) | 62 s | world tree | 9 runs x 200 replications x 2 000 attempts |
| `wp5_attest --gate G6` (ii) | 64 s | world tree | the same simulation plus the drift table and the reconciliation |
| `wp5_attest --gate G4` (ii) | 1.2 s (PASS, outcome `passed`) | this checkout at d76dfdc | one pytest process plus the `analysis_code_hash` process |
| `wp5_attest --gate G7` (ii) | 0.1 s | this checkout | |
| `train_only_report_v4` (i, item 5; off the critical path) | 197 s with B = 2 (test value), sequential; **B = 2 000 not run** | world tree; pilot-2 | Sequential (before item 51): one hazard refit about 65 s on 30 000 world rows; on pilot-2 main7b TRAIN rows (7 920 rows, 8 runs; read only) B = 10 took 762 s (about 70 s per resample), so B = 2 000 about 39 h. **Parallel path (reviewer ruling 2026-12-14 item 51), measured 2026-12-14 on the same pilot-2 rows, `--workers 8`, Mac otherwise idle:** B = 10 in 314 s, B = 40 in 629 s, so about 10.5 s per further resample (30 resamples in 315 s); projection for B = 2 000: about 50 s point fit + 2 000 x 10.5 s, about 5.9 h (upper bound with the B = 40 average of 15.7 s per resample: about 8.7 h). On the 30 000-row world tree each refit is about 1.3 times longer, so about 8 to 11 h for the main DEV rows (projection, not measured). The B = 10 interval was the same with 8 and 10 workers (PILOT_ONLY: a run time, not a result). It runs in the background while the pod collects FINAL; `freeze` does not wait for it; `evaluate` (E.4) does. |
| `wp5_gates` (ii) | 3.1 s | world tree | with the five attested files |

### E.4 Mac side: `evaluate`, after the TRAIN-only report is written

`evaluate` opens FINAL once (the sealed gate). It runs after the 7B `freeze` (C.3) and the 3B `freeze-3b`, and after the Gap 1/6B TRAIN-only report of E.1 item 5 is written (reviewer ruling 2026-12-14 item 51 (3)). That order is the operator's: `evaluate` neither reads nor refuses on the report. Check first that the report exists and is not empty (`test -s "${MR_RESULTS}/gap1-6b-train-report.json"`; while the background job still runs, wait for its PID). With no eligible 7B kernel the three 3B flags are replaced by `--external3b-not-frozen` (E.2, item 52).

```bash
python -m analysis.main.pipeline_v4 evaluate --manifest "${MR_FREEZE_7B_MANIFEST}" --receipt "${MR_FREEZE_7B_RECEIPT}" --receipt-sha256 "${MR_FREEZE_7B_RECEIPT_SHA256}" --manifest-3b "${MR_FREEZE_3B_MANIFEST}" --receipt-3b "${MR_FREEZE_3B_RECEIPT}" --receipt-3b-sha256 "${MR_FREEZE_3B_RECEIPT_SHA256}" --campaign-dir "${MR_COPIES}/nvidia-campaign-v4-final" --copy-receipt "${MR_FINAL_COPY_RECEIPT}" --asset-root "${MR_FINAL_ASSET_ROOT}" --final-config "${MR_COPIES}/nvidia-campaign-v4-final/manifest/nvidia-campaign-v4-final.toml" --opening-log "${MR_FINAL_OPENING_LOG}" --dev-campaign-dir "${MR_COPIES}/nvidia-campaign-v4-dev" --dev-config "${MR_COPIES}/nvidia-campaign-v4-dev/manifest/nvidia-campaign-v4-dev.toml" --dev-asset-root "${MR_ASSET_ROOT}" --replacement-campaign-dir "${MR_COPIES}/nvidia-campaign-v4-dev-replacement" --replacement-config "${MR_COPIES}/nvidia-campaign-v4-dev-replacement/manifest/nvidia-campaign-v4-dev-replacement.toml" --topup-campaign-dir "${MR_COPIES}/nvidia-campaign-v4-dev-topup" --topup-config "${MR_COPIES}/nvidia-campaign-v4-dev-topup/manifest/nvidia-campaign-v4-dev-topup.toml" --out "${MR_RESULTS}/evaluate"
```

## F. Pod: an unconfirmed stop and the pre-delegated self-resolve (reviewer ruling 2026-12-14 item 53)

The pre-delegation covers **one** `resolve-unconfirmed-stop` per campaign (round 13; L9: one resolution per stop). The code does not enforce "one per campaign": `ALREADY_RESOLVED` refuses only a second resolve of the SAME stop before the runs move on, and a new stop, or the old one after the resume, is resolved again with a new record (L9). The operator enforces it by counting the campaign's resolution records before resolving (`CID` is the campaign id; the v2 records are `manifest/unconfirmed-stop-resolutions/<n>.json`, the v1 record `manifest/unconfirmed-stop-resolution.json`):

```sh
find "${PAPER1_REMOTE_CAMPAIGN_ROOT}/${CID}/manifest" -maxdepth 2 -type f \( -path '*/manifest/unconfirmed-stop-resolutions/*.json' -o -path '*/manifest/unconfirmed-stop-resolution.json' \) | wc -l
```

- `0`: `stop-owned`, then the self-resolve (it runs the four L4 checks itself, U2); on rc 0 resume with the campaign's own collect command (P1). A refusal is a stop and report.
- `1` or more: **stop and wait for the researcher** (a second unconfirmed stop in the campaign is a new stop; the data collected stay). Do not run `resolve-unconfirmed-stop`.

```bash
paper1ctl stop-owned --campaign "${MR_CAMPAIGN}" --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}"
paper1ctl resolve-unconfirmed-stop --campaign "${MR_CAMPAIGN}" --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}" --operator "${MR_OPERATOR}"
```

## D. Rehearsal

The three-campaign rehearsal driver runs sections A and B on the T3 fake engine only when asked: `--lose-open-dev-selection-run` (fake-hardware switch: the first replaceable DEV OPEN-DEV SELECTION run in DEV run-table order loses its first measured request to a stall past the 300 s client timeout, so it ends PARTIAL `CLIENT_TIMEOUT_CONFIRMED_STOP`) and `--topup STAGE/CELL` (repeatable; stands in for the Mac-side gate). Section C is the driver's default FINAL path. Mac part: `mac-fit-dev <DEV copy> <asset root> <out>` passes the replacement directory beside the DEV copy when it holds a selection. Driver: `tests/t3_fake_vllm/rehearsal_three_campaigns.py`; tests: `tests/test_rehearsal_contingent_stages.py`.

### D.1 DEV rehearsal on the pod (reviewer round-20 ruling C.0 (a) points 2, 4, 5)

Only DEV (7B) is rehearsed; DEV-3B, FINAL, top-up and replacement are refused by the code (`REHEARSAL_NOT_FOR_CAMPAIGN`). When: after DEV `freeze` (section G.2), before the DEV `collect` (section I.3), on the same pod. The rehearsal set is the code's (`select_rehearsal_runs`: the first run in plan order of each stage family, plus the L7 runs; ruling C.0 (a) 1) at reduced targets. **Cap: per the signed rehearsal-cap record (docs/decisions/2026-12-15-paper1-dev-rehearsal-cap-record.md, option (b), signed 2026-12-15): 18 600 s / 11.5 USD** (the code enforces its rehearsal cap, `REHEARSAL_MAX_*`; no `--max-seconds` here). Before signing the rehearsal stage the operator prints the day's rate with this line: the USD cap is 1.5 x worst only up to 2.23 USD/h; the worst case fits in 11.5 USD up to 3.36 USD/h (record §3 item 4). The rehearsal root `/workspace/rehearsal` is fixed in the code. The rehearsal collect takes **no `--spool-dir`**: a rehearsal is exempt from `SPOOL_DIR_REQUIRED`, and its units must never go into DEV's spool. Nothing of the rehearsal is evidence or cited (decision 2026-11-20 §9).

Before (pilot 2 C8R1): hash the DEV directory.

```sh
(cd "${PAPER1_REMOTE_CAMPAIGN_ROOT}/nvidia-campaign-v4-dev" && find . -type f -print0 | sort -z | xargs -0 sha256sum) > /workspace/dev-hash-before-rehearsal.txt; wc -l < /workspace/dev-hash-before-rehearsal.txt
```

Init (C8R2; pass: JSON `"rehearsal": true` and `REHEARSAL_NOT_EVIDENCE` present), collect in `tmux` and stop (C8R3), verify and export (C8R4):

```bash
python3 "${PAPER1_PREPARE_INPUTS_SCRIPT}" init-campaign --campaign nvidia-campaign-v4-dev --root /workspace/rehearsal --rehearsal --from-frozen "${PAPER1_REMOTE_CAMPAIGN_ROOT}/nvidia-campaign-v4-dev"
paper1ctl collect --campaign nvidia-campaign-v4-dev --root /workspace/rehearsal --manifest /workspace/rehearsal/nvidia-campaign-v4-dev/manifest/main-authorization.json --release "${PAPER1_RELEASE_MANIFEST}"
paper1ctl stop-owned --campaign nvidia-campaign-v4-dev --root /workspace/rehearsal
paper1ctl verify --campaign nvidia-campaign-v4-dev --root /workspace/rehearsal --measurement-only
paper1ctl export --campaign nvidia-campaign-v4-dev --root /workspace/rehearsal --destination /workspace/rehearsal/exports/dev-rehearsal-001
```

After (C8R5): the DEV directory must be unchanged.

```sh
(cd "${PAPER1_REMOTE_CAMPAIGN_ROOT}/nvidia-campaign-v4-dev" && find . -type f -print0 | sort -z | xargs -0 sha256sum) | diff /workspace/dev-hash-before-rehearsal.txt - && echo DEV-UNCHANGED
```

Mac (C8R6–C8R8 of the rental-1 operator guide, `docs/plans/2026-11-18-paper1-pilot-v4-rental1-operator-guide-plan.md`, with campaign `nvidia-campaign-v4-dev` and folder `dev-rehearsal-001` in place of the pilot's): copy the export under `~/paper1-results/rehearsal/dev-rehearsal-001/`, `verify-copy` (`COPY_VERIFIED`, `REHEARSAL`), then `measurement_report_v4` and `diagnostics_v4` with `--rehearsal` (rc 0) and the report without the flag (rc 2), read by the C8R8 reading rule: every check computable, no rehearsal number compared with any threshold. The PILOT-E6 and NOSAMPLER rows of the C8R8 table do not apply to DEV (no such runs).

**Pass criterion (ruling C.0 (a) point 5, as pilot 2's C8R).** PASS: init, collect, stop-owned, verify and export as required (export holds `nvidia-campaign-v4-dev-REHEARSAL.tar`), no unconfirmed stop in the rehearsal ledger, `DEV-UNCHANGED`, `verify-copy` `COPY_VERIFIED`, report and diagnostics as required → **the operator continues to the DEV collect without asking**. Fail → **stop and ask the researcher**: any command refused or crashed, a row not as required, no `DEV-UNCHANGED` (no-go); a collect stopped by its cap (`BUDGET_CEILING_EXCEEDED`: INCONCLUSIVE, the researcher decides; never rerun the rehearsal collect, never a second `init-campaign --rehearsal`, `REHEARSAL_TARGET_EXISTS`); an unconfirmed stop (the researcher decides whether to resolve it, pilot 2 C8R3b). The R2 driver runs this section with `--rehearse-dev` (T9 S5; `Rehearsal.dev_rehearsal`, verdict `dev_rehearsal_verdict`); off Linux it records the steps NOT_RUN.

## G. DEV and DEV-3B: the timing prior, `candidate-main` and `freeze` (reviewer round-24 ruling B.1)

Run-limits operator addendum of 2026-11-25 (`docs/plans/2026-11-25-paper1-v4-run-limits-operator-addendum-plan.md`, records branch) §3 and checklist: `candidate-main` and the main `freeze` both take `--timing-prior` with **the same file**; a main freeze without a prior is a procedure error (**stop**); main freezes only with the prior built from pilot 2. The file is the `timing-prior` output of the pilot-2 export, `~/paper1-results/nvidia-campaign-v4-pilot-pilot2/timing-prior-001.json` (Mac, read only), byte-identical to `tests/data/pilot2-timing-prior.json`: **SHA-256 `e5a7d6b65e993cd1fbaa17cd4328def198ea6808a95f74b78d18c200cd616ad7`**, `gpu_name` `NVIDIA A100-SXM4-80GB`, 17 cells. It is the prior the signed rehearsal-cap record (2026-12-15) is computed on. Without it the freeze prints `NO_TIMING_PRIOR`, keeps the nominal warm-up timeouts (no L2), skips L6's per-run ratio checks, binds no feasibility report, and the DEV rehearsal has 3 runs instead of 6 (`src/paper1/nvidia_commands.py:8582-8584`, `:9246-9250`). The R2 driver's DEV `candidate-main` and `freeze` carry the same file (`tests/t3_fake_vllm/rehearsal_three_campaigns.py`, `timing_prior_args`); `tests/test_main_rental_timing_prior.py` compares this section with the driver.

### G.1 Copy the main-rental scripts and the prior to the pod (Mac, once, after the pod exists and before the DEV `init-campaign` of I.2)

```sh
docs/plans/2026-12-05-paper1-main-rental-scripts/mr-mac.sh push-scripts
docs/plans/2026-12-05-paper1-main-rental-scripts/mr-mac.sh push-prior
```

`push-scripts` copies the pod-side scripts `mr-lib.sh`, `mr-error.sh` and `mr_checks.py` to `/workspace/mr-scripts/` on the pod (read-only) and checks their SHA-256 there against the Mac files (prints `MR SCRIPTS ON POD: SHA MATCH`; any other line is a stop). The pod has no copy of this repository (the main-rental image holds the release under `/opt/paper1` only); the `l6-cap` lines (I.2, I.4) and the `mr-mac.sh` subcommands that run on the pod (`stop-owned`, `error-stop`, `requalify`) use that folder.

`push-prior` checks the Mac file's SHA-256 against the pinned value (stop if it differs), copies it to `${MR_TIMING_PRIOR}` on the pod (read-only), and checks the SHA-256 there (prints `TIMING PRIOR ON POD: SHA MATCH`; any other line is a stop). On the pod, the operator shell sets `MR_TIMING_PRIOR=/workspace/timing-prior/pilot2-timing-prior.json` and, before each `l6-cap` line (I.2, I.4) and each `candidate-main` below, checks it again:

```sh
echo "e5a7d6b65e993cd1fbaa17cd4328def198ea6808a95f74b78d18c200cd616ad7  ${MR_TIMING_PRIOR}" | sha256sum -c -
```

Also before the DEV `candidate-main`: the `gpu_name` of the DEV `qualification/preflight-report.json` must equal the prior's, `NVIDIA A100-SXM4-80GB`, exact string (addendum §3; a different GPU makes the prior no source and the freeze refuses `FEASIBILITY_NO_TIMING_SOURCE` for the closed-loop and sequential runs).

### G.2 DEV (P1 R6) and DEV-3B (P1 R9): cost approval, `candidate-main`, signatures, `freeze`

The cost approval (`operator-cost-approval.json`, P1 §3.2 rows 5 and 8) is written at the L6 cap by the last line of I.2 / I.4; between `candidate-main` and `freeze` the operator signs the approvals (`p1_sign_approvals`) and the main authorization (`p1_sign_auth`) (round 36 C.9; the R2 driver's `sign-approvals`, `sign-main`). After each `freeze`, read `qualification/feasibility-report.json` (addendum §4): `timing` must be `TIMING_PRIOR` (anything else: stop), no refusal, every `warmup_ratio` and `drain_ratio` at least 1.5, `share_of_max_seconds` and `share_of_max_usd` at most 0.70; read `bound_sourced_runs` (derived bounds, not measurements). The freeze's stderr must not contain `NO_TIMING_PRIOR`.

```bash
python3 "${PAPER1_PREPARE_INPUTS_SCRIPT}" candidate-main --campaign nvidia-campaign-v4-dev --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}" --cost-approval "${PAPER1_REMOTE_CAMPAIGN_ROOT}/nvidia-campaign-v4-dev/manifest/operator-cost-approval.json" --output-dir "${PAPER1_REMOTE_CAMPAIGN_ROOT}/nvidia-campaign-v4-dev/manifest/prepared-main" --timing-prior "${MR_TIMING_PRIOR}"
p1_sign_approvals "${PAPER1_REMOTE_CAMPAIGN_ROOT}/nvidia-campaign-v4-dev/manifest/prepared-main/approvals.request.json" "${PAPER1_REMOTE_CAMPAIGN_ROOT}/nvidia-campaign-v4-dev/manifest/human-approvals.json" "${MR_RESEARCHER_STATEMENT}" "${MR_SUPERVISOR_STATEMENT}"
p1_sign_auth "${PAPER1_REMOTE_CAMPAIGN_ROOT}/nvidia-campaign-v4-dev/manifest/prepared-main/main-authorization.request.json" "${PAPER1_REMOTE_CAMPAIGN_ROOT}/nvidia-campaign-v4-dev/manifest/main-authorization.json" "${MR_OPERATOR}"
paper1ctl freeze --campaign nvidia-campaign-v4-dev --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}" --approvals "${PAPER1_REMOTE_CAMPAIGN_ROOT}/nvidia-campaign-v4-dev/manifest/human-approvals.json" --timing-prior "${MR_TIMING_PRIOR}"
python3 "${PAPER1_PREPARE_INPUTS_SCRIPT}" candidate-main --campaign nvidia-campaign-v4-dev-3b --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}" --cost-approval "${PAPER1_REMOTE_CAMPAIGN_ROOT}/nvidia-campaign-v4-dev-3b/manifest/operator-cost-approval.json" --output-dir "${PAPER1_REMOTE_CAMPAIGN_ROOT}/nvidia-campaign-v4-dev-3b/manifest/prepared-main" --timing-prior "${MR_TIMING_PRIOR}"
p1_sign_approvals "${PAPER1_REMOTE_CAMPAIGN_ROOT}/nvidia-campaign-v4-dev-3b/manifest/prepared-main/approvals.request.json" "${PAPER1_REMOTE_CAMPAIGN_ROOT}/nvidia-campaign-v4-dev-3b/manifest/human-approvals.json" "${MR_RESEARCHER_STATEMENT}" "${MR_SUPERVISOR_STATEMENT}"
p1_sign_auth "${PAPER1_REMOTE_CAMPAIGN_ROOT}/nvidia-campaign-v4-dev-3b/manifest/prepared-main/main-authorization.request.json" "${PAPER1_REMOTE_CAMPAIGN_ROOT}/nvidia-campaign-v4-dev-3b/manifest/main-authorization.json" "${MR_OPERATOR}"
paper1ctl freeze --campaign nvidia-campaign-v4-dev-3b --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}" --approvals "${PAPER1_REMOTE_CAMPAIGN_ROOT}/nvidia-campaign-v4-dev-3b/manifest/human-approvals.json" --timing-prior "${MR_TIMING_PRIOR}"
```

### G.3 The other campaigns (round-24 ruling B.2; not changed here)

FINAL, replacement and top-up keep their lines as they are (sections A.3, B.3, C, without `--timing-prior`): the code then prints `NO_TIMING_PRIOR`, keeps the nominal warm-up timeouts and checks only L6's total, which is the ETA alone. Whether they take the prior is open for the reviewer (batch plan, round-24 report). On the Mac with the pilot-2 prior and caps every run of these configs has a source; FINAL and replacement are all open-loop (`OPEN_LOOP_SCHEDULE`, no prior cell used), the top-up config uses prior cells.

## H. Re-qualify (at most one per campaign; signed addendum 2026-12-17 §1 item 2; P1 §3.3b "re-qualify" rows)

Only after a `BA_FIDELITY_OUT_OF_BOUNDS_*` refusal of the campaign's own qualify (DEV before any data are collected counts the same). The cap is the campaign's qualify cap, nothing else: DEV and DEV-3B 7.7 h (`MR_DEV_QUALIFY_*`, `MR_DEV3B_QUALIFY_*`), FINAL 9.7 h (`MR_FINAL_QUALIFY_*`), top-up 9.7 h (`MR_TOPUP_QUALIFY_*`), replacement 7.4 h (`MR_REPL_QUALIFY_*`); the whole-rental cap 278.6 h already holds the three planned rows. A re-qualify is the whole 12-block procedure, decided on the re-run alone, not pooled with the refused attempt.

```sh
MR_CAMPAIGN_ID=nvidia-campaign-v4-dev docs/plans/2026-12-05-paper1-main-rental-scripts/mr-mac.sh requalify "${MR_REFUSAL_REASON}"
MR_CAMPAIGN_ID=nvidia-campaign-v4-dev-3b docs/plans/2026-12-05-paper1-main-rental-scripts/mr-mac.sh requalify "${MR_REFUSAL_REASON}"
MR_CAMPAIGN_ID=nvidia-campaign-v4-final docs/plans/2026-12-05-paper1-main-rental-scripts/mr-mac.sh requalify "${MR_REFUSAL_REASON}"
MR_CAMPAIGN_ID=nvidia-campaign-v4-dev-topup docs/plans/2026-12-05-paper1-main-rental-scripts/mr-mac.sh requalify "${MR_REFUSAL_REASON}"
MR_CAMPAIGN_ID=nvidia-campaign-v4-dev-replacement docs/plans/2026-12-05-paper1-main-rental-scripts/mr-mac.sh requalify "${MR_REFUSAL_REASON}"
```

`MR_REFUSAL_REASON` is the printed `BA_FIDELITY_OUT_OF_BOUNDS_<model>_<regime>`; any other text is refused. The driver counts the re-qualify in `$MR_DIR/requalify/<campaign>` before it stages, stages `--scope qualify` on the pod with the caps above into `manifest/prepared-qualify-requalify`, and a **second call for the same campaign exits 3: stop and ask the researcher** (nothing is staged). Then: the operator signs the new authorization under P1 §6 (`p1_sign_auth`, as for the first qualify), runs the same plain `paper1ctl qualify` line of that campaign again (and the per-model `qualify --model` lines as in that campaign's section), and runs `mr-mac.sh host-screen` on the new report. Every attempt, passed and refused, is kept and listed.

## I. DEV, DEV-3B, replacement, top-up and FINAL: every pod command in order (reviewer round 36 C.9; P1 §10 gap S1)

The rental-day order of every DEV, DEV-3B, replacement, top-up and FINAL pod command. The command text is in the `bash` blocks of I.2–I.5 (DEV and DEV-3B), G.2 (their `candidate-main`, signatures and `freeze`, with the timing prior) and C (FINAL); A.3 and B.3 (replacement, top-up); this section adds the lines that were missing and gives their order in I.1 (the replacement and top-up rows as R2 run 4 ran them: one loss, both models topped up). Source of every line: the argv of the three-campaign rehearsal driver (`tests/t3_fake_vllm/rehearsal_three_campaigns.py`, default path; R2 run 4 and the full T9 on image 2k ran it end to end, and the reduced T9 on the pod of 2026-12-17 ran its DEV part from `init` to `freeze`, `docs/plans/2026-12-17-paper1-t9-v4-reduced-scripts/t9_reduced_dev.py`). `tests/test_operator_sheet_dev_final_order.py` checks that the I.1 table lists the driver's steps in the driver's order (the default path pinned in `tests/test_rehearsal_contingent_stages.py`, with the replacement and top-up of the loss and top-up switches) and that each step is exactly one sheet line whose argv equals the driver's, through the variable bindings below and the two seams (`preflight-seam`, `collect-tiny`) that run the production `preflight` and `collect` with the same argv.

Sheet-only lines (no driver argv): the L6 collect cap and the cost approval. The driver writes a fixed cost approval in Python; on the rental day the DEV and DEV-3B cost approval is the `l6-cap` value (P1 §3.3: cap = max(table value, 1.02 × (ETA upper + Σ warm-up + Σ drain) / 0.70), rounded up to 0.1 h; table value 56.0 h / 19.3 h = `MR_DEV_COST_S` / `MR_DEV3B_COST_S` in hours; ceiling 75.0 h / 27.5 h = `mr_checks.L6_CEILING_H`) and the FINAL and replacement ones are the cap-table values (`MR_FINAL_COST_*`, `MR_REPL_COST_*`); the top-up one is its pre-authorized ceiling (`MR_TOPUP_COST_*`, B.3, open for the reviewer). The cost line writes the driver's keys (`schema_version`, `campaign_id`, `max_seconds`, `max_usd`, `hourly_rate_usd`, `operator_cost_approved`, `approved_by`), refuses an `l6-cap` answer that is not OK or names another campaign (prints "stop and ask the researcher"), and never overwrites. `l6-cap` runs on the pod, with the image's harness venv Python (`paper1` importable), from the copy that G.1 `push-scripts` puts in `/workspace/mr-scripts/`: its inputs (`estimate.json`, `qualification/preflight-report.json`, `qualification/capacity-*.json`, `manifest/<id>.toml`) and the cost approval it feeds are on the pod, so running it on the Mac would need a pull of four files and a push of the answer; on the pod it needs the one copy of G.1 (round 36 C.9 follow-up). `tests/test_operator_sheet_dev_final_order.py` fails when a sheet line names a pod path that no earlier sheet step or the image creates.

Values of the signer variables (P1 §6.3, set in the operator shell with the other `MR_*` variables; the signing helpers are sourced on the pod, P1 R3):

| Variable | Value |
|---|---|
| `MR_OPERATOR` | P1 §6.3 signer string (`authorized_by`, `approved_by`) |
| `MR_RESEARCHER_STATEMENT` | P1 §6.3 researcher statement (`researcher_approval`) |
| `MR_SUPERVISOR_STATEMENT` | P1 §6.3 `supervisor_approval` line, written by the researcher himself |
| `MR_RECEIPTS`, `MR_EXPORTS` | pod folders for the operator receipts (copies, `l6-cap` answers) and the exports (P1) |

### I.1 Order

Numbered rows are the driver's steps (one sheet line each); "—" rows are sheet-only steps or references to other sections.

| # | Step (driver step name) | Section | Note |
|---|---|---|---|
| — | `mac.push-scripts` | G.1 | sheet only: `mr-mac.sh push-scripts`: the pod-side scripts to `/workspace/mr-scripts/`, SHA-256 checked |
| — | `mac.push-prior` | G.1 | sheet only: `mr-mac.sh push-prior` and the pod `sha256sum -c` line |
| 1 | `nvidia-campaign-v4-dev.init` | I.2 | |
| 2 | `nvidia-campaign-v4-dev.preflight` | I.2 | |
| 3 | `nvidia-campaign-v4-dev.stage-qualify` | I.2 | |
| 4 | `nvidia-campaign-v4-dev.install-qualify` | I.2 | |
| 5 | `nvidia-campaign-v4-dev.sign-qualify` | I.2 | |
| 6 | `nvidia-campaign-v4-dev.qualify` | I.2 | |
| — | `nvidia-campaign-v4-dev.host-screen` | H | sheet only: `mr-mac.sh host-screen` on the qualification report (description only); after a `BA_FIDELITY_OUT_OF_BOUNDS_*` refusal the one re-qualify of H |
| 7 | `nvidia-campaign-v4-dev.stage-estimate` | I.2 | |
| 8 | `nvidia-campaign-v4-dev.install-estimate` | I.2 | |
| 9 | `nvidia-campaign-v4-dev.sign-estimate` | I.2 | |
| 10 | `nvidia-campaign-v4-dev.estimate` | I.2 | |
| — | `nvidia-campaign-v4-dev.l6-cap` | I.2 | sheet only: `mr_checks.py l6-cap`: the collect cap (P1 §3.3); exit 3 (above the ceiling) or 2: stop and ask |
| — | `nvidia-campaign-v4-dev.cost-approval` | I.2 | sheet only: the operator's cost approval (the driver writes a fixed one in Python) |
| 11 | `nvidia-campaign-v4-dev.candidate-main` | G.2 | |
| 12 | `nvidia-campaign-v4-dev.sign-approvals` | G.2 | |
| 13 | `nvidia-campaign-v4-dev.sign-main` | G.2 | |
| 14 | `nvidia-campaign-v4-dev.freeze` | G.2 | |
| — | `nvidia-campaign-v4-dev.rehearsal` | D.1 | sheet only: the DEV rehearsal (C8R1–C8R8); pass → continue, fail → stop and ask |
| 15 | `nvidia-campaign-v4-dev.collect` | I.3 | |
| 16 | `nvidia-campaign-v4-dev.stop-owned` | I.3 | |
| 17 | `nvidia-campaign-v4-dev.verify` | I.3 | |
| 18 | `nvidia-campaign-v4-dev-3b.init` | I.4 | |
| 19 | `nvidia-campaign-v4-dev-3b.preflight` | I.4 | |
| 20 | `nvidia-campaign-v4-dev-3b.stage-qualify` | I.4 | |
| 21 | `nvidia-campaign-v4-dev-3b.install-qualify` | I.4 | |
| 22 | `nvidia-campaign-v4-dev-3b.sign-qualify` | I.4 | |
| 23 | `nvidia-campaign-v4-dev-3b.qualify` | I.4 | |
| — | `nvidia-campaign-v4-dev-3b.host-screen` | H | sheet only: `mr-mac.sh host-screen` on the qualification report (description only); after a `BA_FIDELITY_OUT_OF_BOUNDS_*` refusal the one re-qualify of H |
| 24 | `nvidia-campaign-v4-dev-3b.stage-estimate` | I.4 | |
| 25 | `nvidia-campaign-v4-dev-3b.install-estimate` | I.4 | |
| 26 | `nvidia-campaign-v4-dev-3b.sign-estimate` | I.4 | |
| 27 | `nvidia-campaign-v4-dev-3b.estimate` | I.4 | |
| 28 | `nvidia-campaign-v4-dev-3b.copy-calibration-from-dev` | I.4 | |
| 29 | `nvidia-campaign-v4-dev-3b.source-preflights` | I.4 | |
| — | `nvidia-campaign-v4-dev-3b.l6-cap` | I.4 | sheet only: `mr_checks.py l6-cap`: the collect cap (P1 §3.3); exit 3 (above the ceiling) or 2: stop and ask |
| — | `nvidia-campaign-v4-dev-3b.cost-approval` | I.4 | sheet only: the operator's cost approval (the driver writes a fixed one in Python) |
| 30 | `nvidia-campaign-v4-dev-3b.candidate-main` | G.2 | |
| 31 | `nvidia-campaign-v4-dev-3b.sign-approvals` | G.2 | |
| 32 | `nvidia-campaign-v4-dev-3b.sign-main` | G.2 | |
| 33 | `nvidia-campaign-v4-dev-3b.freeze` | G.2 | |
| 34 | `nvidia-campaign-v4-dev-3b.collect` | I.5 | |
| 35 | `nvidia-campaign-v4-dev-3b.stop-owned` | I.5 | |
| 36 | `nvidia-campaign-v4-dev-3b.verify` | I.5 | |
| 37 | `nvidia-campaign-v4-dev.export` | I.5 | |
| 38 | `nvidia-campaign-v4-dev-3b.export` | I.5 | |
| 39 | `nvidia-campaign-v4-dev-replacement.name-replacement-1` | A.3 | |
| — | `nvidia-campaign-v4-dev-replacement.name-replacement-lost-run` | A.3 | sheet only: optional `--lost-run` cross-check of the next name (A.2) |
| 40 | `nvidia-campaign-v4-dev-replacement.init` | A.3 | |
| 41 | `nvidia-campaign-v4-dev-replacement.preflight` | A.3 | |
| 42 | `nvidia-campaign-v4-dev-replacement.stage-qualify` | A.3 | |
| 43 | `nvidia-campaign-v4-dev-replacement.install-qualify` | A.3 | |
| 44 | `nvidia-campaign-v4-dev-replacement.sign-qualify` | A.3 | |
| 45 | `nvidia-campaign-v4-dev-replacement.qualify` | A.3 | |
| — | `nvidia-campaign-v4-dev-replacement.host-screen` | H | sheet only: `mr-mac.sh host-screen` on the qualification report (description only); after a `BA_FIDELITY_OUT_OF_BOUNDS_*` refusal the one re-qualify of H |
| 46 | `nvidia-campaign-v4-dev-replacement.copy-calibration-from-dev-3b` | A.3 | |
| 47 | `nvidia-campaign-v4-dev-replacement.source-preflights` | A.3 | |
| 48 | `nvidia-campaign-v4-dev-replacement.name-dev-scenario-freezes` | A.3 | |
| — | `nvidia-campaign-v4-dev-replacement.cost-approval` | A.3 | sheet only: the operator's cost approval (the driver writes a fixed one in Python) |
| 49 | `nvidia-campaign-v4-dev-replacement.candidate-main` | A.3 | |
| 50 | `nvidia-campaign-v4-dev-replacement.sign-approvals` | A.3 | |
| 51 | `nvidia-campaign-v4-dev-replacement.sign-main` | A.3 | |
| 52 | `nvidia-campaign-v4-dev-replacement.freeze` | A.3 | |
| 53 | `nvidia-campaign-v4-dev-replacement.qualify-main7b` | A.3 | |
| 54 | `nvidia-campaign-v4-dev-replacement.collect-main7b` | A.3 | |
| 55 | `nvidia-campaign-v4-dev-replacement.stop-owned` | A.3 | |
| 56 | `nvidia-campaign-v4-dev-replacement.verify` | A.3 | |
| 57 | `nvidia-campaign-v4-dev-replacement.replacement-report` | A.3 | |
| 58 | `nvidia-campaign-v4-dev-replacement.export` | A.3 | |
| — | `mac.pre-final-gate` | E.1 | sheet only: Mac: the pre-FINAL gate (coverage, H1b); a failed cell → the top-up |
| — | `nvidia-campaign-v4-dev-topup.topup-selection` | B.2 | sheet only: the operator writes `manifest/topup-selection.json` (no tool writes it) |
| 59 | `nvidia-campaign-v4-dev-topup.init` | B.3 | |
| 60 | `nvidia-campaign-v4-dev-topup.preflight` | B.3 | |
| 61 | `nvidia-campaign-v4-dev-topup.stage-qualify` | B.3 | |
| 62 | `nvidia-campaign-v4-dev-topup.install-qualify` | B.3 | |
| 63 | `nvidia-campaign-v4-dev-topup.sign-qualify` | B.3 | |
| 64 | `nvidia-campaign-v4-dev-topup.qualify` | B.3 | |
| — | `nvidia-campaign-v4-dev-topup.host-screen` | H | sheet only: `mr-mac.sh host-screen` on the qualification report (description only); after a `BA_FIDELITY_OUT_OF_BOUNDS_*` refusal the one re-qualify of H |
| 65 | `nvidia-campaign-v4-dev-topup.copy-calibration-from-dev-3b` | B.3 | |
| 66 | `nvidia-campaign-v4-dev-topup.source-preflights` | B.3 | |
| 67 | `nvidia-campaign-v4-dev-topup.name-dev-scenario-freezes` | B.3 | |
| — | `nvidia-campaign-v4-dev-topup.cost-approval` | B.3 | sheet only: the operator's cost approval (the driver writes a fixed one in Python) |
| 68 | `nvidia-campaign-v4-dev-topup.candidate-main` | B.3 | |
| 69 | `nvidia-campaign-v4-dev-topup.sign-approvals` | B.3 | |
| 70 | `nvidia-campaign-v4-dev-topup.sign-main` | B.3 | |
| 71 | `nvidia-campaign-v4-dev-topup.freeze` | B.3 | |
| 72 | `nvidia-campaign-v4-dev-topup.qualify-main7b` | B.3 | |
| 73 | `nvidia-campaign-v4-dev-topup.collect-main7b` | B.3 | |
| 74 | `nvidia-campaign-v4-dev-topup.qualify-external3b` | B.3 | |
| 75 | `nvidia-campaign-v4-dev-topup.collect-external3b` | B.3 | |
| 76 | `nvidia-campaign-v4-dev-topup.stop-owned` | B.3 | |
| 77 | `nvidia-campaign-v4-dev-topup.verify` | B.3 | |
| 78 | `nvidia-campaign-v4-dev-topup.export` | B.3 | |
| 79 | `nvidia-campaign-v4-final.init` | C | |
| 80 | `nvidia-campaign-v4-final.preflight` | C | |
| 81 | `nvidia-campaign-v4-final.stage-qualify` | C | |
| 82 | `nvidia-campaign-v4-final.install-qualify` | C | |
| 83 | `nvidia-campaign-v4-final.sign-qualify` | C | |
| 84 | `nvidia-campaign-v4-final.qualify` | C | |
| — | `nvidia-campaign-v4-final.host-screen` | H | sheet only: `mr-mac.sh host-screen` on the qualification report (description only); after a `BA_FIDELITY_OUT_OF_BOUNDS_*` refusal the one re-qualify of H |
| 85 | `nvidia-campaign-v4-final.copy-calibration-from-dev-3b` | C | |
| 86 | `nvidia-campaign-v4-final.source-preflights` | C | |
| 87 | `nvidia-campaign-v4-final.name-dev-scenario-freezes` | C | |
| 88 | `nvidia-campaign-v4-final.copy-e3-sizes-record` | C | |
| — | `nvidia-campaign-v4-final.cost-approval` | C | sheet only: the operator's cost approval (the driver writes a fixed one in Python) |
| 89 | `nvidia-campaign-v4-final.candidate-main` | C | |
| 90 | `nvidia-campaign-v4-final.sign-approvals` | C | |
| 91 | `nvidia-campaign-v4-final.sign-main` | C | |
| 92 | `nvidia-campaign-v4-final.freeze` | C | |
| 93 | `nvidia-campaign-v4-final.qualify-main7b` | C | |
| 94 | `nvidia-campaign-v4-final.collect-sealed-main7b` | C | |
| 95 | `nvidia-campaign-v4-final.qualify-external3b` | C | |
| 96 | `nvidia-campaign-v4-final.collect-sealed-external3b` | C | |
| 97 | `nvidia-campaign-v4-final.stop-owned` | C | |
| 98 | `nvidia-campaign-v4-final.stage-closing` | C | |
| 99 | `nvidia-campaign-v4-final.install-closing` | C | |
| 100 | `nvidia-campaign-v4-final.sign-closing` | C | |
| 101 | `nvidia-campaign-v4-final.closing-check` | C | |
| 102 | `nvidia-campaign-v4-final.export` | C | |

### I.2 DEV: front, estimate, L6 cap, cost approval (P1 R4–R5)

After `qualify`: `mr-mac.sh host-screen` on `qualification/qualification-report.json` (description only) and, after a `BA_FIDELITY_OUT_OF_BOUNDS_*` refusal, the one re-qualify of section H. Before `l6-cap`: the `sha256sum -c` line of G.1 and the preflight `gpu_name` check (equal to the prior's).

```bash
python3 "${PAPER1_PREPARE_INPUTS_SCRIPT}" init-campaign --campaign nvidia-campaign-v4-dev --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}" --workload-root "${PAPER1_WORKLOAD_ASSET_ROOT_V2}" --release "${PAPER1_RELEASE_MANIFEST}" --receipt "${PAPER1_MODEL_ASSET_ROOT}/prepared-assets-receipt.json"
paper1ctl preflight --campaign nvidia-campaign-v4-dev --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}" --release "${PAPER1_RELEASE_MANIFEST}"
python3 "${PAPER1_PREPARE_INPUTS_SCRIPT}" stage --campaign nvidia-campaign-v4-dev --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}" --scope qualify --release "${PAPER1_RELEASE_MANIFEST}" --max-seconds "${MR_DEV_QUALIFY_S}" --max-usd "${MR_DEV_QUALIFY_USD}" --hourly-rate-usd "${MR_RATE}" --output-dir "${PAPER1_REMOTE_CAMPAIGN_ROOT}/nvidia-campaign-v4-dev/manifest/prepared-qualify"
python3 -c 'import importlib.util, pathlib, sys; spec = importlib.util.spec_from_file_location("prep", sys.argv[1]); mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod); mod.install_active_stage_manifest(pathlib.Path(sys.argv[2]), campaign_id=sys.argv[3], stage_scope=sys.argv[4], candidate_stage_manifest=pathlib.Path(sys.argv[5]))' "${PAPER1_PREPARE_INPUTS_SCRIPT}" "${PAPER1_REMOTE_CAMPAIGN_ROOT}/nvidia-campaign-v4-dev" nvidia-campaign-v4-dev qualify "${PAPER1_REMOTE_CAMPAIGN_ROOT}/nvidia-campaign-v4-dev/manifest/prepared-qualify/stage-manifest.json"
p1_sign_auth "${PAPER1_REMOTE_CAMPAIGN_ROOT}/nvidia-campaign-v4-dev/manifest/prepared-qualify/authorization.request.json" "${PAPER1_REMOTE_CAMPAIGN_ROOT}/nvidia-campaign-v4-dev/manifest/qualify-authorization.json" "${MR_OPERATOR}"
paper1ctl qualify --campaign nvidia-campaign-v4-dev --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}" --authorization "${PAPER1_REMOTE_CAMPAIGN_ROOT}/nvidia-campaign-v4-dev/manifest/qualify-authorization.json"
python3 "${PAPER1_PREPARE_INPUTS_SCRIPT}" stage --campaign nvidia-campaign-v4-dev --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}" --scope estimate --release "${PAPER1_RELEASE_MANIFEST}" --max-seconds "${MR_DEV_ESTIMATE_S}" --max-usd "${MR_DEV_ESTIMATE_USD}" --hourly-rate-usd "${MR_RATE}" --output-dir "${PAPER1_REMOTE_CAMPAIGN_ROOT}/nvidia-campaign-v4-dev/manifest/prepared-estimate"
python3 -c 'import importlib.util, pathlib, sys; spec = importlib.util.spec_from_file_location("prep", sys.argv[1]); mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod); mod.install_active_stage_manifest(pathlib.Path(sys.argv[2]), campaign_id=sys.argv[3], stage_scope=sys.argv[4], candidate_stage_manifest=pathlib.Path(sys.argv[5]))' "${PAPER1_PREPARE_INPUTS_SCRIPT}" "${PAPER1_REMOTE_CAMPAIGN_ROOT}/nvidia-campaign-v4-dev" nvidia-campaign-v4-dev estimate "${PAPER1_REMOTE_CAMPAIGN_ROOT}/nvidia-campaign-v4-dev/manifest/prepared-estimate/stage-manifest.json"
p1_sign_auth "${PAPER1_REMOTE_CAMPAIGN_ROOT}/nvidia-campaign-v4-dev/manifest/prepared-estimate/authorization.request.json" "${PAPER1_REMOTE_CAMPAIGN_ROOT}/nvidia-campaign-v4-dev/manifest/estimate-authorization.json" "${MR_OPERATOR}"
paper1ctl estimate --campaign nvidia-campaign-v4-dev --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}" --authorization "${PAPER1_REMOTE_CAMPAIGN_ROOT}/nvidia-campaign-v4-dev/manifest/estimate-authorization.json" --release "${PAPER1_RELEASE_MANIFEST}"
/opt/paper1-harness-venv/bin/python /workspace/mr-scripts/mr_checks.py l6-cap "${PAPER1_REMOTE_CAMPAIGN_ROOT}/nvidia-campaign-v4-dev/estimate.json" 56.0 75.0 --timing-prior "${MR_TIMING_PRIOR}" --campaign-config "${PAPER1_REMOTE_CAMPAIGN_ROOT}/nvidia-campaign-v4-dev/manifest/nvidia-campaign-v4-dev.toml" --rate "${MR_RATE}" > "${MR_RECEIPTS}/nvidia-campaign-v4-dev.l6-cap.json"
python3 -c 'import json, sys; out, cid, who, *src = sys.argv[1:]; l6 = json.load(open(src[0], encoding="utf-8")) if len(src) == 1 else {"verdict": "OK", "estimate": "/" + cid + "/", "max_seconds": src[0], "max_usd": src[1], "rate_usd_per_h": src[2]}; bad = l6.get("verdict") != "OK" or "/" + cid + "/" not in str(l6.get("estimate")); bad and sys.exit("STOP: l6-cap " + str(l6.get("verdict")) + " for " + str(l6.get("estimate")) + ": stop and ask the researcher"); body = {"schema_version": "paper1-nvidia-cost-approval-v1", "campaign_id": cid, "max_seconds": float(l6["max_seconds"]), "max_usd": float(l6["max_usd"]), "hourly_rate_usd": float(l6["rate_usd_per_h"]), "operator_cost_approved": True, "approved_by": who}; open(out, "x", encoding="utf-8").write(json.dumps(body, indent=2, sort_keys=True) + "\n"); print(json.dumps(body, sort_keys=True))' "${PAPER1_REMOTE_CAMPAIGN_ROOT}/nvidia-campaign-v4-dev/manifest/operator-cost-approval.json" nvidia-campaign-v4-dev "${MR_OPERATOR}" "${MR_RECEIPTS}/nvidia-campaign-v4-dev.l6-cap.json"
```

Then G.2 (DEV `candidate-main`, `p1_sign_approvals`, main `p1_sign_auth`, `freeze`, feasibility read), then the DEV rehearsal (D.1).

### I.3 DEV: collect, stop-owned, verify (P1 R8)

Before the collect: `mr-mac.sh set-campaign`, the spool-pull loop (P1 §10a), `mr-mac.sh collect-start`. An unconfirmed stop: section F.

```bash
paper1ctl collect --campaign nvidia-campaign-v4-dev --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}" --manifest "${PAPER1_REMOTE_CAMPAIGN_ROOT}/nvidia-campaign-v4-dev/manifest/main-authorization.json" --release "${PAPER1_RELEASE_MANIFEST}" --spool-dir "${MR_SPOOL_ROOT}/nvidia-campaign-v4-dev"
paper1ctl stop-owned --campaign nvidia-campaign-v4-dev --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}"
paper1ctl verify --campaign nvidia-campaign-v4-dev --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}" --measurement-only
```

### I.4 DEV-3B: front, estimate, copies, L6 cap, cost approval (P1 R9)

`mr-mac.sh set-campaign` first; host-screen and the one re-qualify as in I.2. The copies follow `estimate` (driver order): the 7B calibration from DEV and DEV's preflight.

```bash
python3 "${PAPER1_PREPARE_INPUTS_SCRIPT}" init-campaign --campaign nvidia-campaign-v4-dev-3b --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}" --workload-root "${PAPER1_WORKLOAD_ASSET_ROOT_V2}" --release "${PAPER1_RELEASE_MANIFEST}" --receipt "${PAPER1_MODEL_ASSET_ROOT}/prepared-assets-receipt.json"
paper1ctl preflight --campaign nvidia-campaign-v4-dev-3b --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}" --release "${PAPER1_RELEASE_MANIFEST}"
python3 "${PAPER1_PREPARE_INPUTS_SCRIPT}" stage --campaign nvidia-campaign-v4-dev-3b --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}" --scope qualify --release "${PAPER1_RELEASE_MANIFEST}" --max-seconds "${MR_DEV3B_QUALIFY_S}" --max-usd "${MR_DEV3B_QUALIFY_USD}" --hourly-rate-usd "${MR_RATE}" --output-dir "${PAPER1_REMOTE_CAMPAIGN_ROOT}/nvidia-campaign-v4-dev-3b/manifest/prepared-qualify"
python3 -c 'import importlib.util, pathlib, sys; spec = importlib.util.spec_from_file_location("prep", sys.argv[1]); mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod); mod.install_active_stage_manifest(pathlib.Path(sys.argv[2]), campaign_id=sys.argv[3], stage_scope=sys.argv[4], candidate_stage_manifest=pathlib.Path(sys.argv[5]))' "${PAPER1_PREPARE_INPUTS_SCRIPT}" "${PAPER1_REMOTE_CAMPAIGN_ROOT}/nvidia-campaign-v4-dev-3b" nvidia-campaign-v4-dev-3b qualify "${PAPER1_REMOTE_CAMPAIGN_ROOT}/nvidia-campaign-v4-dev-3b/manifest/prepared-qualify/stage-manifest.json"
p1_sign_auth "${PAPER1_REMOTE_CAMPAIGN_ROOT}/nvidia-campaign-v4-dev-3b/manifest/prepared-qualify/authorization.request.json" "${PAPER1_REMOTE_CAMPAIGN_ROOT}/nvidia-campaign-v4-dev-3b/manifest/qualify-authorization.json" "${MR_OPERATOR}"
paper1ctl qualify --campaign nvidia-campaign-v4-dev-3b --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}" --authorization "${PAPER1_REMOTE_CAMPAIGN_ROOT}/nvidia-campaign-v4-dev-3b/manifest/qualify-authorization.json"
python3 "${PAPER1_PREPARE_INPUTS_SCRIPT}" stage --campaign nvidia-campaign-v4-dev-3b --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}" --scope estimate --release "${PAPER1_RELEASE_MANIFEST}" --max-seconds "${MR_DEV3B_ESTIMATE_S}" --max-usd "${MR_DEV3B_ESTIMATE_USD}" --hourly-rate-usd "${MR_RATE}" --output-dir "${PAPER1_REMOTE_CAMPAIGN_ROOT}/nvidia-campaign-v4-dev-3b/manifest/prepared-estimate"
python3 -c 'import importlib.util, pathlib, sys; spec = importlib.util.spec_from_file_location("prep", sys.argv[1]); mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod); mod.install_active_stage_manifest(pathlib.Path(sys.argv[2]), campaign_id=sys.argv[3], stage_scope=sys.argv[4], candidate_stage_manifest=pathlib.Path(sys.argv[5]))' "${PAPER1_PREPARE_INPUTS_SCRIPT}" "${PAPER1_REMOTE_CAMPAIGN_ROOT}/nvidia-campaign-v4-dev-3b" nvidia-campaign-v4-dev-3b estimate "${PAPER1_REMOTE_CAMPAIGN_ROOT}/nvidia-campaign-v4-dev-3b/manifest/prepared-estimate/stage-manifest.json"
p1_sign_auth "${PAPER1_REMOTE_CAMPAIGN_ROOT}/nvidia-campaign-v4-dev-3b/manifest/prepared-estimate/authorization.request.json" "${PAPER1_REMOTE_CAMPAIGN_ROOT}/nvidia-campaign-v4-dev-3b/manifest/estimate-authorization.json" "${MR_OPERATOR}"
paper1ctl estimate --campaign nvidia-campaign-v4-dev-3b --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}" --authorization "${PAPER1_REMOTE_CAMPAIGN_ROOT}/nvidia-campaign-v4-dev-3b/manifest/estimate-authorization.json" --release "${PAPER1_RELEASE_MANIFEST}"
python3 "${PAPER1_PREPARE_INPUTS_SCRIPT}" copy-calibration --campaign nvidia-campaign-v4-dev-3b --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}" --source "${PAPER1_REMOTE_CAMPAIGN_ROOT}/nvidia-campaign-v4-dev" --receipt-out "${MR_RECEIPTS}/nvidia-campaign-v4-dev-3b.copy-calibration-from-dev.json" --model main7b
python3 "${PAPER1_PREPARE_INPUTS_SCRIPT}" source-preflights --campaign nvidia-campaign-v4-dev-3b --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}" --source "${PAPER1_REMOTE_CAMPAIGN_ROOT}/nvidia-campaign-v4-dev"
/opt/paper1-harness-venv/bin/python /workspace/mr-scripts/mr_checks.py l6-cap "${PAPER1_REMOTE_CAMPAIGN_ROOT}/nvidia-campaign-v4-dev-3b/estimate.json" 19.3 27.5 --timing-prior "${MR_TIMING_PRIOR}" --campaign-config "${PAPER1_REMOTE_CAMPAIGN_ROOT}/nvidia-campaign-v4-dev-3b/manifest/nvidia-campaign-v4-dev-3b.toml" --rate "${MR_RATE}" > "${MR_RECEIPTS}/nvidia-campaign-v4-dev-3b.l6-cap.json"
python3 -c 'import json, sys; out, cid, who, *src = sys.argv[1:]; l6 = json.load(open(src[0], encoding="utf-8")) if len(src) == 1 else {"verdict": "OK", "estimate": "/" + cid + "/", "max_seconds": src[0], "max_usd": src[1], "rate_usd_per_h": src[2]}; bad = l6.get("verdict") != "OK" or "/" + cid + "/" not in str(l6.get("estimate")); bad and sys.exit("STOP: l6-cap " + str(l6.get("verdict")) + " for " + str(l6.get("estimate")) + ": stop and ask the researcher"); body = {"schema_version": "paper1-nvidia-cost-approval-v1", "campaign_id": cid, "max_seconds": float(l6["max_seconds"]), "max_usd": float(l6["max_usd"]), "hourly_rate_usd": float(l6["rate_usd_per_h"]), "operator_cost_approved": True, "approved_by": who}; open(out, "x", encoding="utf-8").write(json.dumps(body, indent=2, sort_keys=True) + "\n"); print(json.dumps(body, sort_keys=True))' "${PAPER1_REMOTE_CAMPAIGN_ROOT}/nvidia-campaign-v4-dev-3b/manifest/operator-cost-approval.json" nvidia-campaign-v4-dev-3b "${MR_OPERATOR}" "${MR_RECEIPTS}/nvidia-campaign-v4-dev-3b.l6-cap.json"
```

Then G.2 (DEV-3B `candidate-main`, signatures, `freeze`, feasibility read).

### I.5 DEV-3B: collect, stop-owned, verify; DEV and DEV-3B export (P1 R9–R10)

After each export: the admission-defect check, copy and `verify-copy` of E.1 item 6, `mr-mac.sh verify-copy-log`. Then the contingent sections (A, B) and FINAL (C).

```bash
paper1ctl collect --campaign nvidia-campaign-v4-dev-3b --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}" --manifest "${PAPER1_REMOTE_CAMPAIGN_ROOT}/nvidia-campaign-v4-dev-3b/manifest/main-authorization.json" --release "${PAPER1_RELEASE_MANIFEST}" --spool-dir "${MR_SPOOL_ROOT}/nvidia-campaign-v4-dev-3b"
paper1ctl stop-owned --campaign nvidia-campaign-v4-dev-3b --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}"
paper1ctl verify --campaign nvidia-campaign-v4-dev-3b --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}" --measurement-only
paper1ctl export --campaign nvidia-campaign-v4-dev --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}" --destination "${MR_EXPORTS}/nvidia-campaign-v4-dev"
paper1ctl export --campaign nvidia-campaign-v4-dev-3b --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}" --destination "${MR_EXPORTS}/nvidia-campaign-v4-dev-3b"
```
