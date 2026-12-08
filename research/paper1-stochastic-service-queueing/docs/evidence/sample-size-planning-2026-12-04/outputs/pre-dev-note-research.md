# Pre-DEV note: research for the four items of the reviewer ruling (2026-12-05)

- Read-only research at HEAD `90f79bc` (worktree `paper1-v4-run-limits`). No code, config or signed record edited; no test run; no GPU, network or billable action.
- Greps excluded `release-assets-v2` and `*.jsonl`; no prompt text was read or printed; no FINAL or sealed-final data was read.
- Tags: **[R]** read in the file at the cited line; **[I]** inferred from reading (not run).
- Quotes are verbatim, with `path:line`. Paths are relative to `research/paper1-stochastic-service-queueing/`.

---

## 1. WP5 G5 under v4: metrics, region, tail cells

### 1.1 Verdict on the region

**No signed text fixes a G5 region other than 0.40–0.92, and no signed text fixes any numeric region bounds at all.** [R]
- Signed texts say only "the declared region" / "declared operating region", without bounds (quotes in 1.2).
- The signed texts that name G5's cells name exactly the three OPEN-DEV loads 0.40, 0.75, 0.92 (quotes in 1.3). The ruling's 0.40–0.92 equals that cell set.
- The bound `rho=0.40..0.75` exists only as an **unsigned code default** (quotes in 1.6). It was introduced in commit `100433f` (2026-10-31, "complete three-phase v2 campaign contracts…"; found with `git log -S"rho=0.40..0.75" -- analysis/main/evaluate.py`), not by any decision record. [R]

### 1.2 Signed texts that define the G5 metrics and "declared region"

- WP5 G5 row, `docs/decisions/2026-11-11-paper1-wp5-q1-state-contract.md:104` (SIGNED 2026-11-11, `:3`): [R]
  > | **G5 — Transport (SELECTION adequacy)** | Q1-state predictions on the SELECTION seeds (47, 61, 79) of RHO040/075/092, with the frozen `K` and kernel, compared to measured Q2 under F14. | Every §16 metric labelled `PASS` in the declared region, with no blocking uncertainty flag. `FAIL` or `INCONCLUSIVE` on any metric → not frozen (see §4). The SELECTION comparison is done **once** with the pre-declared `K`; the sensitivity set is reported alongside but does not re-select `K`. | SELECTION adequacy report (`evaluate_selection_adequacy`, pipeline abstraction `Q1-state`) regenerated deterministically and verified | SELECTION |
- WP5 F14 (the thresholds G5 uses), `…wp5-q1-state-contract.md:87`: [R]
  > … the §16 thresholds: mean ≤ 10 %, p95 ≤ 15 %, p99 ≤ 20 % relative, deadline ≤ 0.05 absolute; an interval that straddles a threshold is `INCONCLUSIVE`; near-zero waiting references use the absolute convention of runbook §16.2 (1 ms mean/p95, 2 ms p99). | QueuePolicy defaults; T10 plan; design §16 | fixed (thresholds unchanged) |
- WP5 §4 decision rule, `…wp5-q1-state-contract.md:123`, `:126`, `:129-130`: [R]
  > | G1–G7 all pass | Fill F2–F5, F11, F15, F16; compute F17; set `status = "FROZEN_WP5"`; …
  > | G5 = `INCONCLUSIVE` | Not frozen. One additional OPEN-DEV collection may be planned (new seeds, same cells), versioned as an amendment; FINAL is never used to resolve it. | Report the region as inconclusive. |
  > The record is re-signed at most once with values. A second re-sign requires a new
  > reserved SELECTION set (design §14).
- WP5 F2–F17 (`…wp5-q1-state-contract.md:75-90`): **no field defines a region or load bounds.** F3/F4 define state support (`max_supported_c_adm`, `max_supported_q_adm`), F13 the applicable arrival modes, F14 the thresholds. [R]
- Research design §16, `docs/specs/2026-09-16-paper1-research-design.md:467-473`: [R]
  > The request-level prediction pipeline (service kernel plus its explicitly named queue abstraction) is considered adequate in the declared operating region only if held-out errors meet all relevant targets:
  > - mean latency relative error at most 10%;
  > - p95 latency relative error at most 15%;
  > - p99 latency relative error at most 20%;
  > - deadline-completion probability absolute error at most 0.05;
  > - acceptable calibration and no strong systematic residual pattern.
  - Caveat: the design spec's own status line says "main-platform qualification and researcher/supervisor signature remain pending" (`:3`). Its §16 thresholds reach signed form through WP5 F14 (`:87`), DR-5 (`docs/decisions/2026-11-14-paper1-dr5-inference-and-verdicts.md:15-20`) and the sample-size record ("the frozen tolerances (mean 0.10, p95 0.15, p99 0.20, deadline 0.05)", `docs/decisions/2026-12-04-paper1-main-sample-size-draft.md:10`). [R]
- DR-5 §8, `docs/decisions/2026-11-14-paper1-dr5-inference-and-verdicts.md:143-147` (SIGNED): [R]
  > ## 8. SELECTION (WP5 G5) — unchanged
  > The WP5 qualification on SELECTION (seeds 47, 61, 79) keeps the signed procedure (WP5 F14: T10
  > paired hierarchical bootstrap). The §3 interval with 2 degrees of freedom is reported alongside, not
  > used for G5.

Other "region" texts found (none fixes G5 bounds): [R]
- `docs/decisions/2026-11-13-paper1-headline-display-items.md:100-101` (SIGNED §3): "Within nominal load [a, b] on this configuration, a K-slot request-level model predicts p99 and deadline probability within the pre-declared tolerances on held-out runs" — a FINAL conclusion sentence with [a, b] left open.
- `docs/decisions/2026-11-14-paper1-dr5-inference-and-verdicts.md:132-133`: "The "all four `PASS`" region (R5.4) is reported alongside as the region of full adequacy, but it does not gate λ_max." — FINAL.
- `docs/decisions/2026-11-14-paper1-dr1-scope-questions-hypotheses.md:80` H1: "L1 passes the E[T] tolerance at every ρ_nom ≤ 0.75" — a FINAL hypothesis on L1, not a G5 region.
- `docs/decisions/2026-10-16-nvidia-remediation-acceptance.md:162` mentions `declared_operating_region` only as a code field ("non-empty `declared_operating_region` with verified cell-by-cell `cell_adequacy`"), no bounds.

### 1.3 Signed texts that name G5's cells (0.40, 0.75, 0.92)

- DR-4 `docs/decisions/2026-11-14-paper1-dr4-campaign-v4.md:39` (SIGNED 2026-11-14, `:3`): [R]
  > | **OPEN-DEV** | 7B | Poisson MIX1, NATURAL_EOS, ρ_nom ∈ {0.40, 0.75, 0.92}; ORDINARY at every split (no TAIL at SELECTION) | 11, 29 → TRAIN; 47, 61, 79 → SELECTION | 15 | 30 000 (2 000/run) | M3 fit/selection; WP5 G2–G6; μ̂(c) |
- DR-4 `:254`: "4. WP5 G2 data set is unchanged (OPEN-DEV loads 0.40, 0.75, 0.92, seeds 11/29/47/61/79)." [R]
- WP5 G2 `…wp5-q1-state-contract.md:101`: "Across all DEV open-loop cells (RHO040/075/092, seeds 11/29/47/61/79)". [R]
- WP5 G5 `:104` (above): "the SELECTION seeds (47, 61, 79) of RHO040/075/092". [R]
- Config: `configs/nvidia-campaign-v4-dev.toml:217`, `:230`, `:243` (`RHO040`, `RHO075`, `RHO092`), each `sampling_class = "ORDINARY"`, `completion_target = 2000`, `seed_splits = { "11" = "TRAIN", "29" = "TRAIN", "47" = "SELECTION", "61" = "SELECTION", "79" = "SELECTION" }` (`:226`, `:239`, `:252`). [R]

### 1.4 Tail-cell definitions in signed texts; is any OPEN-DEV SELECTION cell a tail cell?

**No signed text makes an OPEN-DEV SELECTION cell a tail cell under v4.** DR-4 removed it; the code still does it. [R]
- DR-4 `:14-16` (Amends line): [R]
  > … and the v3 "TAIL at SELECTION" rule
  > for OPEN-DEV MIX1 cells at ρ ≥ 0.75 (`src/paper1/nvidia_contract.py:762-769`).
  - (That rule now sits at `src/paper1/nvidia_contract.py:984-991`, `_requires_dev_tail`: "v2 rule "rho >= 0.75 -> TAIL SELECTION"; in v3 it binds MIX1 cells only". [R])
- DR-4 `:148` (R4.8): "the existing tail policy: 10 000 per run in the tail cells E3 0.75 and 0.92". [R]
- Sample-size record §4 B1, `docs/decisions/2026-12-04-paper1-main-sample-size-draft.md:51-55` (SIGNED rev 4, 2026-12-05): [R]
  > **B1, floors (option (a), ruled).**
  > - New values:
  >   - the ordinary per-run floor is **1 000 at E3 0.20, 0.40 and 0.60**, and stays 2 000 elsewhere;
  >   - **E3:0.75 leaves `tail_cells`** with a per-run floor of **5 000**;
  >   - the tail cells are E3:0.92 (10 000) and E4 (unused).
- DR-4 R4.6 batch-length note `docs/decisions/2026-11-15-paper1-dr4-r46-batch-length-note.md:90-94` (SIGNED 2026-11-15): [R]
  > DR-4 R4.9b justifies omitting p99 for E6 by the tail floor. That is inaccurate: the 10 000 floor
  > applies only to the cells listed in `DEFAULT_TAIL_POLICY.tail_cells` (`E3:0.75`, `E3:0.92` and
  > `E4`; E4 is not part of Paper 1 v4 per DR-1); E6 is an ordinary cell (floor 2 000,
  > `analysis/main/uncertainty.py`). The decision is unchanged: p99 is not reported for E6 because E6
  > is descriptive and tail estimation is reserved for the E3 tail cells.
- Code tail policy `analysis/main/uncertainty.py:50-54` (to be changed by B1, sample-size `:911`): [R]
  > DEFAULT_TAIL_POLICY: dict[str, Any] = {
  >     "tail_cells": ("E3:0.75", "E3:0.92", "E4"),
  >     "min_completions_per_run": 10000,
  >     "max_p99_relative_half_width": 0.20,
  > }

### 1.5 "p99 judged on FINAL only": what the signed texts support, and one tension

- Support [R]: DR-4 `:39` ("ORDINARY at every split (no TAIL at SELECTION)"); R4.6 note `:93-94` ("tail estimation is reserved for the E3 tail cells"); sample-size B1 `:54-55` (tail cells are E3 only); design §13 `docs/specs/2026-09-16-paper1-research-design.md:411` ("Conditions central to p99 claims target approximately 10,000 completed requests or continue until the predeclared interval-precision criterion is met.").
- **Tension the note should state, not hide** [R]+[I]:
  - WP5 G5 `:104` says "**Every** §16 metric labelled `PASS`", and §16 includes p99 (`design:471`).
  - WP5 was signed on 2026-11-11, when OPEN-DEV SELECTION at 0.75 and 0.92 **was** TAIL: `configs/nvidia-campaign-v2-dev.toml:231`, `:243` and `configs/nvidia-campaign-v3-dev.toml:242`, `:254` carry `selection_sampling_class = "TAIL"`.
  - DR-4 then made those cells ORDINARY (`:39`) while listing "the WP5 contract" as unchanged (`:20`) and "WP5 thresholds" as unchanged (`:259`).
  - No signed text says in words that p99 is dropped from G5. Dropping it is the reading the ruling now fixes (DR-4 `:39` prevails where it conflicts with an amended record, DR-4 `:287`; but WP5 is not in DR-4's Amends list, `:13-16`). [I] The note should therefore say explicitly that it is a Category B reading of WP5 G5 under DR-4 `:39`.

### 1.6 Code path: where 0.40–0.75 comes from and how the tail requirement is enforced

Region default (unsigned):
- `analysis/main/evaluate.py:4295-4298` (signature of `evaluate_selection_adequacy`): [R]
  > declared_operating_region: Sequence[str] = (
  >     "E2:CONCURRENCY_CAP:C=1..8",
  >     "E3:POISSON_RHO:rho=0.40..0.75",
  > ),
- `analysis/main/evaluate.py:6164-6167` (`DEFAULT_DECLARED_OPERATING_REGION`, used by `verify_campaign_selection_gate_compatibility`, `:6186-6190`): [R]
  > DEFAULT_DECLARED_OPERATING_REGION: tuple[str, ...] = (
  >     "E2:CONCURRENCY_CAP:C=1..8",
  >     "E3:POISSON_RHO:rho=0.40..0.75",
  > )
- Tests pin `("E3:POISSON_RHO:rho=0.40..0.75",)` as a call argument (e.g. `tests/test_nvidia_remediation_audit.py:2442`, `:2471`, `:3417`; `tests/analysis/test_measurement_integrity_reproducers.py:668`). [R]
- [I] With v4 SELECTION data the default would also fail for a second reason: v4 has no `E2` stage (closed-loop is `CL-MIX1`), and stage matching treats only E3/OPEN-DEV as equivalent (`:4015-4022`). The `E2:CONCURRENCY_CAP:C=1..8` entry would cover no cell, `has_uncovered_region` (`:5252`) is True, and the overall decision is `INCONCLUSIVE` (`:5258-5267`). So the v4 G5 call must pass an explicit region.

Stage equivalence and tail classification:
- `analysis/main/evaluate.py:4015-4022`: [R]
  > def _stages_equivalent_for_region(cell_stage: str, reg_stage: str, arrival_mode: str) -> bool:
  >     """Return True iff cell_stage and reg_stage denote the same logical stage for region matching."""
  >     if cell_stage == reg_stage:
  >         return True
  >     return arrival_mode in ("POISSON_RHO", "PERIODIC_POISSON") and {
  >         cell_stage,
  >         reg_stage,
  >     } <= {"E3", "OPEN-DEV"}
- `analysis/main/evaluate.py:4078-4105` (`_is_tail_selection_cell`): reads `uncertainty_policy.tail.get("tail_cells", ("E3:0.75", "E3:0.92", "E4"))` (`:4089-4092`) and returns True when `_stages_equivalent_for_region(stage, tc_stg, arrival_mode)` and the ρ matches (`:4096-4104`). [R]
  - [I] Consequence: OPEN-DEV SELECTION RHO092 is a tail cell today and after B1 (`E3:0.92` stays); RHO075 is one today and stops being one after B1. This contradicts DR-4 `:39`.

Where the "tail open cell" requirement and the tail floor are enforced (all in `analysis/main/`, so changing them is guardrail 4 / Category B): [R]
- `:5211-5216` builds `tail_open_cids` from `cell_states[cid]["is_tail_cell"]`; `:5233` `top_p99 = _pick_representative_target("p99_latency", tail_open_cids)` (empty list → `INCONCLUSIVE`, `:5221-5222`).
- `:5258-5267`:
  > elif (
  >     has_uncovered_region
  >     or not open_cids
  >     or not tail_open_cids
  >     or any(d != "ADEQUATE_IN_DECLARED_REGION" for d in cell_decisions)
  > ):
  >     evaluation_mode = "PREDICTIVE_QUEUE_SIMULATION"
  >     overall_decision = (
  >         "NOT_ADEQUATE" if "NOT_ADEQUATE" in cell_decisions else "INCONCLUSIVE"
  >     )
- `:5073-5096`: in a non-tail cell the p99 target is written with `"status": "NOT_TAIL_CELL"`, `"tolerance": None`, `"interval": None`.
- Verifier `:5895-5903`: per-run floor is `tail["min_completions_per_run"]` (10 000) when `is_tail`, else `ordinary_min_completions`; with OPEN-DEV at 2 000 per run a tail cell fails verification.
- Verifier `:6124-6128` **also** refuses a report without a tail cell in the region:
  > if open_cell_count == 0 or tail_cell_count == 0:
  >     raise RuntimeError(
  >         "Model A SELECTION pipeline adequacy evidence failed verification against §16 "
  >         "contract (missing open-arrival or tail queueing cell in declared operating region)"
  >     )
- Verifier `:6130-6133` checks the top-level `pipeline_targets` with `is_tail_cell=True`, so a top-level p99 of `NOT_TAIL_CELL` would also fail (`:5428-5434` accepts `NOT_TAIL_CELL` only when `is_tail_cell` is False).
- [I] So implementing the ruling touches at least `:4078-4105` (or the policy passed for SELECTION), `:5211-5216`/`:5233`/`:5258-5266`, `:5895-5903`, `:6124-6128` and `:6130-6133`. The 2026-12-05 plans already flag this: `docs/plans/2026-12-05-paper1-main-campaign-code-index-plan.md:54-59` ("So G5 is INCONCLUSIVE by construction … The code contradicts DR-4. **Needs a ruling**"), `docs/plans/2026-12-05-paper1-main-c-analysis-gate-s7-prefinal-plan.md:835-840`.

### 1.7 G5 metrics that remain under the ruling

[R] The code's pipeline targets are `mean_latency`, `p95_latency`, `p99_latency`, `deadline_completion_probability`, `calibration_coverage`, `residual_diagnostics` (`:5231-5250`; list also in `docs/decisions/2026-10-16-nvidia-remediation-acceptance.md:162`). With p99 `NOT_TAIL_CELL` at 0.40, 0.75, 0.92, the G5 metrics judged are mean (0.10), p95 (0.15), deadline per frozen deadline (0.05 absolute), calibration coverage 80/90 (tolerance 0.05, `uncertainty.py:61-64`) and residual diagnostics, each at the three loads. [I]

---

## 2. C3 removal: what the pod check does today

### 2.1 The C3 site, `src/paper1/nvidia_commands.py:7441-7465` [R]

```python
            if manifest_contract_mode == "FINAL":
                m_freeze_p, r_freeze_p = resolve_final_model_freeze_paths(
                    campaign_dir,
                    hooks={**dict(rt_cfg), **dict(runtime_hooks)},
                    allow_sibling_fallback=not is_v4_campaign(args.campaign),
                )
                # O2 (deadline-grid binding, signed 2026-11-13): the frozen evaluation deadlines
                # must equal this campaign's main7b DEADLINE-CAL grid in seconds, before any FINAL
                # run is collected.
                scen_freeze_path = qual_dir_col / "scenario-freeze.json"
                scen_freeze_obj = json.loads(scen_freeze_path.read_text(encoding="utf-8"))
                verify_final_model_freeze_bundle(
                    expected_deadline_grids_ms=scen_freeze_obj.get("deadline_grids_ms") or {},
                    deadline_model_id="main7b",
                    manifest_path=m_freeze_p,
                    receipt_path=r_freeze_p,
                    expected_shared_calibration_config_sha256=(
                        str(main_manifest["shared_calibration_config_sha256"])
                        if main_manifest.get("shared_calibration_config_sha256") is not None
                        else None
                    ),
                    expected_receipt_sha256=str(
                        main_manifest.get("model_freeze_receipt_sha256") or ""
                    ),
                )
```

Inputs it passes [R]: `scenario-freeze.json` `deadline_grids_ms` (O2), `deadline_model_id="main7b"`, the MF `manifest.json` / `freeze-receipt.json` paths, `main_manifest["shared_calibration_config_sha256"]`, `main_manifest["model_freeze_receipt_sha256"]`.
Note: the block just above it (`:7427-7440`, `_verify_cli_shared_calibration_reuse`) is **not** part of C3 as listed (sample-size `:210`, `:921` name `:7441-7466`). [R]

### 2.2 Checks inside `verify_final_model_freeze_bundle` (`src/paper1/nvidia_evidence.py:1407-1715`) [R]

Bundle integrity (`:1421-1611`):
1. receipt and manifest are real files, not symlinks (`:1425-1430`);
2. receipt keys = `_EXPECTED_MODEL_FREEZE_RECEIPT_KEYS`; `schema_version == "paper1-model-freeze-receipt-v1"`; `manifest_schema_version == "paper1-frozen-model-manifest-v2"` (`:1441-1452`);
3. `receipt_sha256` recomputed; equals `expected_receipt_sha256` (= `main_manifest.model_freeze_receipt_sha256`) (`:1453-1469`);
4. `manifest_file_sha256` and `manifest_payload_sha256` (`:1471-1524`); manifest key set, `frozen is True`, schema v2 (`:1490-1507`);
5. `analysis.main.service_model.load_frozen_model_bundle` when importable (`:1526-1541`);
6. **O2**: `_verify_frozen_deadlines` (`:1550-1555`, body `:1367-1404`): `freeze_context.evaluation_policy.deadlines_s` equals the main7b grid ÷ 1000, and `deadline_source.model_id` / `deadline_grid_ms` match;
7. `selection_provenance_sha256`, `source_inventory_sha256` against the receipt (`:1556-1581`); `winning_family` equal across receipt, manifest, `service_model`, `selection_report` (`:1597-1604`); `units`, `crps_policy_schema_version` (`:1605-1610`).

Provenance and adequacy (`:1612-1695`; the part the ruling names). Each check, with the field it reads from `freeze_context.selection_provenance`:

| # | Check | Field read | Lines |
|---|---|---|---|
| P1 | evidence kind non-empty and contains neither "PILOT" nor "FINAL" | `evidence_kind` | `:1613-1617` |
| P2 | source phase is `DEVELOPMENT` | `source_phase`, falling back to `contract_mode` | `:1618-1624` |
| P3 | source campaign id present, valid, and not containing "pilot" | `source_campaign_id` | `:1625-1634` |
| P4 | TRAIN and SELECTION run-id lists non-empty, strings, no id ending `-pilot` or containing `-pilot-` | `train_run_ids`, `selection_run_ids` | `:1635-1650` |
| P5 | **model adequate**: equals `"ADEQUATE_IN_DECLARED_REGION"` | `model_a_selection_adequacy` | `:1652-1656` |
| P6 | declared region a non-empty list of non-empty strings | `declared_operating_region` | `:1657-1665` |
| P7 | SHA-256 format of the adequacy report, fitted model, TRAIN split, SELECTION split | `selection_adequacy_report_sha256`, `fitted_model_sha256`, `train_split_sha256`, `selection_split_sha256` | `:1666-1681` |
| P8 | shared calibration config SHA present; equals the FINAL main manifest's when given | `shared_calibration_config_sha256` vs `main_manifest["shared_calibration_config_sha256"]` | `:1682-1695` |

Verbatim, the adequacy check (P5), `:1652-1656`:
```python
    adequacy = str(sel_prov.get("model_a_selection_adequacy") or "").strip()
    if adequacy != "ADEQUATE_IN_DECLARED_REGION":
        raise ValueError(
            f"FINAL requires selection_provenance.model_a_selection_adequacy='ADEQUATE_IN_DECLARED_REGION' (got {adequacy!r})"
        )
```

Facts for the note [R]+[I]:
- The analysis side already requires `train_split_sha256`, `selection_split_sha256`, `train_run_ids`, `selection_run_ids`, `evidence_kind` (no "FINAL"), and forbids any provenance key containing "final" (`analysis/main/service_model.py:3358-3410`). It does **not** check DEVELOPMENT phase, pilot ids or `shared_calibration_config_sha256`. [R]
- No module under `analysis/` writes `model_a_selection_adequacy`, `source_phase` or `source_campaign_id` (grep at HEAD; only `src/paper1/nvidia_evidence.py` reads them). So a v4 MF bundle built by the analysis chain would fail P2, P3 and P5 at collect today. [I] Plan C says these keys are fixed by item 17 (`docs/plans/2026-12-05-paper1-main-c-analysis-gate-s7-prefinal-plan.md:834`). [R]
- Under the ruling: P1–P4, P7, P8 (and O2, item 6) move to the analysis gate; P5 is dropped as a gate and the adequacy status is written into the opening receipt; P6 becomes the declared G5 region of §1. [I]

### 2.3 §6A.5 of the sample-size record (M3 not qualified → descriptive)

`docs/decisions/2026-12-04-paper1-main-sample-size-draft.md:289-292`: [R]
> | Event (found on the Mac, FINAL sealed) | What the record says |
> |---|---|
> | M3 not qualified (no eligible kernel, `select_service_family_v4` step 3) or WP5 not `FROZEN_WP5` | M3 is descriptive only; **H2 is not tested** (reported as "not tested", never as rejected); L1 and L1-const are scored as planned |
> | WP5 G5 INCONCLUSIVE | **Superseded by 6D.2 c (same pod only, after FINAL and S6; otherwise H2 not tested).** …

And `:299`: "Nothing in this table reads FINAL to decide what to do." [R]
Related signed basis: DR-2 R4.1, `docs/decisions/2026-11-14-paper1-dr2-model-set.md:135-137`: "M3 produces FINAL numbers only if the signed WP5 contract reaches `FROZEN_WP5` (gates G1–G7 unchanged). Otherwise scenario C of DR-1 §5 applies and Table 3 prints "not evaluated" with the failing gate." [R] Also C3 row of §6A.1, `:210`: "| C3 | `nvidia_commands.py:7441-7466` | FINAL collect re-verifies the MF and the O2 deadline equality | removed from collect; O2 moves to the analysis gate |". [R]
[I] P5 contradicts §6A.5: it would refuse FINAL collection when M3 is not adequate, while §6A.5 scores L1 and L1-const in that case (and under decision (e) FINAL is collected before the MF exists, `:163-165`).

---

## 3. S6 pairing: facts

- Sample-size §5 S6, `docs/decisions/2026-12-04-paper1-main-sample-size-draft.md:104-114` (SIGNED): [R]
  > **S6, closing capacity check (ruled).**
  > - Two closed-loop k = 16 replicates per model after the model's last FINAL run, in the same rental, before pod release.
  > - **Same seeds and protocol as the opening qualification replicates** (`nvidia_capacity_qualification.py` seeds 1101, 1102; TRAIN pool; mark-balanced; ≥ 1 600 at c = 16), so the drift is a **paired difference**.
  > - The reference is the opening value.
  > - Results go to their own path, never to the qualification files.
  > - Descriptive. A closing-versus-opening difference above 5 % is reported and never acted on: FINAL is kept and nothing is refitted.
  > - Authorized through the standing authorization, not in person.
  > - No FINAL prompt is used.
  > - The implementation plan compares two forms and takes the one with the smaller change:
  >   - (i) a post-FINAL stage with its own scope;
  >   - (ii) closing cells inside the FINAL collect.
- `configs/nvidia-campaign-v4-dev.toml:60-75`: [R]
  > [sampling]
  > ordinary_completion_target = 2000
  > ordinary_attempt_budget = 2200
  > tail_completion_target = 10000
  > tail_attempt_budget = 11000
  >
  > # Closed-loop mu_hat(16) capacity qualification: by the signed uniform-cap amendment B2 (2026-11-25)
  > [capacity_qualification]
  > replicates = 1
  > qualification_completions = 1600
  >
  > [[models]]
  > model_id = "main7b"
  > repository_id = "Qwen/Qwen2.5-7B-Instruct"
  > revision = "a09a35458c702b33eeacc393d103063234e8bc28"
- **The seeds 1101 and 1102 are not in any config.** They are code: `src/paper1/nvidia_capacity_qualification.py:52` `QUALIFICATION_SEEDS: tuple[int, ...] = (1101, 1102)`, used as `for replicate, seed in enumerate(QUALIFICATION_SEEDS[:replicates], start=1):` (`:584`); docstring `:16` "Seeds 1101 and 1102 for replicates 1 and 2."; pinned by `tests/test_nvidia_capacity_closed_loop.py:111`. [R]
- Replicates per config [R]: `-dev.toml:68` 1; `-dev-3b.toml:68` 1; `-final.toml:75` 1; `-main.toml:75` 1; `-pilot.toml:69` **2**.
- `configs/nvidia-campaign-v4-final.toml` has **no S6 lines**. Its only capacity lines are `:73-76` (same comment, `[capacity_qualification]`, `replicates = 1`, `qualification_completions = 1600`); no "closing", "S6", 1101 or 1102 appears (grep). S6 is not implemented yet (sample-size §9 `:915-916` lists it as a change after signature). [R]
- Pool: "the v4 label-free CAP-CAL TRAIN pool" (`nvidia_capacity_qualification.py:4`); the qualification RunPlan has `split=Split.TRAIN` (`:702`); prompt order is seeded by the replicate seed (`:9-11`, `:134-143`). [R]
- Fact for the note [I]: with `replicates = 1` the main-campaign opening runs only seed 1101, so only seed 1101 has a paired opening value; a closing replicate with seed 1102 has no opening partner. This is Plan A1 open question 2 (`docs/plans/2026-12-05-paper1-main-a1-contract-final-path-plan.md:510`) and index item 4.1.4 (`docs/plans/2026-12-05-paper1-main-campaign-code-index-plan.md:65-67`). The uniform-cap amendment B2 itself was not found as a file in this repository (only cited in config comments and `docs/decisions/2026-12-02-paper1-pilot2-run-table-draft.md:92`, `:153`). [R]

---

## 4. Seeds

### 4.1 (a) Every seed used anywhere

Campaign seeds (select prompts' split and, through the run id, mark order and arrival stream) [R]:

| Seed | Where |
|---|---|
| 11, 29 | TRAIN in all DEV configs (`-dev.toml:8`, `-dev-3b.toml:8`, v1–v3 dev/main); FINAL in `-final.toml:8`; CAP-CAL source seeds `src/paper1/nvidia_calibration.py:1940` |
| 47 | SELECTION in DEV; FINAL in `-final.toml:8`; pilot (`-pilot.toml:9`, v2/v3 pilot `:4`) |
| 61, 79 | SELECTION in DEV (`-dev.toml:8`, v2/v3 dev and main) |
| 83, 89, 97 | FINAL (`-final.toml:8`; `src/paper1/nvidia_contract.py:1042`) |
| 103, 107 | FINAL reserve, activated by sample-size B2 (`-final.toml:9`; `nvidia_contract.py:1043`; sample-size `:65`) |
| 101 | DEADLINE-CAL (`nvidia_calibration.py:1196`, `:1217`); Poisson probe default (`nvidia_commands.py:3049`, `:3121`); rehearsal (`analysis/rehearsal/pipeline.py:195`) |
| 1101, 1102 | CAP-QUAL replicates (`nvidia_capacity_qualification.py:52`) |
| 11 + block index | E0 overhead probe (`nvidia_commands.py:2473`); 6 block orders (`src/paper1/nvidia_qualification.py:2773-2780`), so at most 11–17 |

Seed lists by config file (grep `^seeds|^reserve_seeds`) [R]: v1, protocol-v1, wp2a-mac-pilot-v1, v2-final, v3-final `[11, 29, 47]`; v2-dev, v2-main, v3-dev, v3-main, v4-dev `[11, 29, 47, 61, 79]`; v2-pilot, v3-pilot, v4-pilot `[11, 47]`; v4-dev-3b `[11, 29]`; v4-final `[11, 29, 47, 83, 89, 97]` + reserve `[103, 107]`; v4-main `[11, 29, 47, 61, 79, 83, 89, 97]` + reserve `[103, 107]`. Contract map: `nvidia_contract.py:1073-1080`. Analysis constants: `analysis/rehearsal/pipeline.py:27-29` (TRAIN 11, 29; SELECTION 47, 61, 79; FINAL 11, 29, 47), `analysis/preregistered/sample_size_12b.py:57` (11, 47), `analysis/workload/mix2_weights.py:331-332` (11; 11, 29). Pilot result directories (`~/paper1-results`, names only): only `seed11` and `seed47` occur. [R]

Not prompt-selecting (RNG seeds of analysis or synthetic fixtures) [R]: 20261013 (`analysis/main/uncertainty.py:19`, WP5 F14), 20261113 (`analysis/rehearsal/pipeline.py:44`), 1001–1003 (synthetic worlds in `tests/analysis/fixtures/v4_reference/runs_errors.json`).

Mentioned but not used as a run seed [R]:
- 113: proposed top-up seed in **unsigned** plans only (`docs/plans/2026-12-05-paper1-main-a1-contract-final-path-plan.md:401`, `:410`, `:511`; index plan `:77`). Plan A1 `:511`: "**Top-up seed.** No signed record names it. Recommended: 113. … The G5 extra OPEN-DEV seeds (6D.12 item 4, written before DEV) must then avoid 113."
- 109: only as an invalid value in a refusal test (`tests/test_nvidia_contract_v4_rules.py:130`, `reserve_seeds [103, 109]`); 114: only as a mutation in Plan A1's refusal test (`:423`).

Check of candidate seeds (grep over the worktree, excluding `release-assets-v2`, `.venv`, `*.jsonl`, for `seed…N`, `"N" = "<SPLIT>"`, `seeds = […N…]`, `…SEEDS… = …N`) [R]:

| Candidate | Hits in seed context |
|---|---|
| 113 | 7, all in the two unsigned 2026-12-05 plans |
| 127 | 0 |
| 131 | 0 |
| 137 | 0 |
| 139 | 0 |
| 149 | 0 |

### 4.2 (b) How a seed maps to prompts, and which partition each new seed draws from

Pool partitions (signed) [R]:
- `docs/decisions/2026-11-10-paper1-real-prompt-workload-amendment.md:22-25`: "The whole pool is partitioned once by hashed user id and MinHash near-duplicate clusters into P1A (40 %), VAULT-B, VAULT-P2, VAULT-P3, OPEN (15 % each). Vaults are sealed until the corresponding paper freezes its method. Any earlier paper's data may be reused as TRAIN/SELECTION later; a FINAL set comes only from the paper's own vault."
- Design `docs/specs/2026-11-09-paper1-workload-dataset-design.md:65-66`: "| `P1A` | Paper A slice: TRAIN / SELECTION / FINAL / WARMUP | 40 % |" and "| `VAULT-B` | Paper B FINAL only | 15 % |".
- Splits inside P1A, `docs/decisions/2026-11-10-paper1-partition-balance-amendment.md:54`: "The same procedure is applied again inside P1A for TRAIN / SELECTION / FINAL / WARMUP." and `:110`: "Split shares: TRAIN / SELECTION / FINAL / WARMUP = 30/30/30/10. Split seed: `paper1-p1a-v1`. Partition seed: `paper1-pool-v1`." (SIGNED "Ký B2", `:3`).
- DR-3 R3.2–R3.4, `docs/decisions/2026-11-14-paper1-dr3-workload-label-free-mix1.md:46-58`: "Split membership is the existing partition-unit assignment (`balanced_assign` with `SPLIT_SHARES`, `SPLIT_SEED`; …), unchanged." / "A slice cell is (target L, split) … All eligible prompts of the cell are kept in the seeded order of the existing `_order_key` rule." / "within a mark, prompts are taken from the (L-bin, split) cell in its seeded order, cycling when exhausted."
- R3.11 note, `docs/decisions/2026-11-15-paper1-dr3-r311-repeat-subset-note.md:26-28` (SIGNED): "No serving rule is added: the MIX1 selector takes the prompts of a cell in that order and cycles (R3.4), so every run of a split starts each mark at the first position of the same cell."

Code [R]:
- The run's split comes from the config's `seed_splits`; the run id is `f"{config.campaign_id}-{cell.model_id}-{cell.stage}-{cell.cell_id}-{generation_mode.value}-seed{seed}"` (`src/paper1/nvidia_contract.py:1650-1651`).
- `src/paper1/nvidia_workload.py:1348`: `split = run.split.value if phase == "MEASUREMENT" else "WARMUP"`; `:1369-1370` refuses any prompt whose split differs ("crosses into split").
- `:3660-3672` (`_select_mix_label_free`): the mark is drawn by `random.Random(_seed(run.run_id, phase, "mix-marks"))`; within the mark, `ids = _cell_ids_v2(ctx, _LABEL_FREE_KEY, target, split, run)` and `pointers` start at 0 for each run, cycling `ids[position % len(ids)]`.
- Arrival times: `unit_increments(run_id, phase, …)` seeded by `_seed(run_id, phase, stream)` (`:68-90`); `_seed` is SHA-256 of the joined parts (`:3348-3349`).
- The slice holds P1A units only: `load_slice_assets_v4` checks `P1A.json` against the manifest binding and refuses cell prompts outside P1A (`:3569-3595`, with the v3 analogue `:626-629`); `_reject_vault` refuses any "VAULT" string (`:312-320`).

What follows [I]:
- **The split label, not the seed number, decides which prompts a run serves.** A TRAIN seed serves the P1A TRAIN cells; a SELECTION seed serves the P1A SELECTION cells; warm-up always serves the P1A WARMUP cells.
- **Within a split, every run serves the same prompts in the same per-mark order from position 0.** A new seed changes only the mark interleaving and the arrival schedule (both through the run id). So:
  - a TRAIN top-up seed re-serves the TRAIN prompts already served by seeds 11 and 29: it adds rows for C_adm coverage and μ̂(c), and **no new distinct prompts** (consistent with DR-4 §5 `:123`, "limitation stated; no top-up possible" for the distinct-prompt gate);
  - the G5 extra seeds re-serve the SELECTION prompts of seeds 47, 61, 79: they add new arrival schedules and mark orders on the same prompts, not new prompts. At temperature 0 a repeated prompt gives the same N (DR-4 `:24-26`).
- Isolation: P1A TRAIN, SELECTION, FINAL and WARMUP are disjoint by partition unit (user and near-duplicate cluster), and VAULT-B is a different partition that the slice cannot contain. So a TRAIN top-up seed and SELECTION G5 seeds share no prompt with FINAL or VAULT-B **because of their split labels**, whatever their numbers. The "unused anywhere" requirement is hygiene (unambiguous run ids and audit), not what isolates prompts; DR-4 R4.3 already re-uses 11, 29, 47 across DEV and FINAL for this reason (`:84-85`: "Re-using 11, 29, 47 in both DEV and FINAL is valid because FINAL prompts come from the FINAL split").
- Required partitions: **top-up seed → P1A TRAIN** (`seed_splits = { "<seed>" = "TRAIN" }`); **G5 extra seeds → P1A SELECTION** (`= "SELECTION"`). Both under a new DEVELOPMENT campaign id, since the v4-dev seeds are fixed in the contract (sample-size §6A.4 `:285`; `nvidia_contract.py:1075`).

### 4.3 (c) How many seeds, and sizes

G5 extra collection [R]:
- WP5 §4 `:126`: "One additional OPEN-DEV collection may be planned (new seeds, same cells), versioned as an amendment; FINAL is never used to resolve it."
- Sample-size 6D.2 c, `:595-602`: "allowed **only on the same pod, after FINAL and S6, before the pod is released, with FINAL still sealed.**" … "Size, for the standing authorization (Claude Code's estimate): the OPEN-DEV SELECTION part is 9 of its 15 runs, about 6.3 h. Cap 1.3 × = 8.2 h, about 18 USD. Its seeds and the amendment are written before DEV, so that nothing is chosen after seeing G5."
- Sample-size 6D.12 item 4, `:843-848`: "**A G5 PASS freezes M3 normally, whenever it arrives.**" / "The pod may wait **at most 2 h after S6** …" / "The extra OPEN-DEV collection (about 6.3 h, cap 8.2 h) **must fit inside the whole-rental cap of 174.6 h**; otherwise it is not run. Checked before it starts: rental hours so far + 8.2 h + the export reserve ≤ 174.6 h." / "**Its seeds and amendment are written before DEV and shown to the reviewer.**"
- Arithmetic [I]: "same cells" = RHO040, RHO075, RHO092 SELECTION, 2 000 per run, ORDINARY; "9 of its 15 runs" = 3 cells × 3 seeds, i.e. **three new SELECTION seeds**, like 47, 61, 79. 18 000 completions. Hours: OPEN-DEV 15 runs = 10.45 h (`outputs/cost-model.txt:10`); each load has 5 runs of equal size, so 3/5 × 10.45 = 6.27 h; × 1.3 = 8.15 h; × 2.19 USD/h ≈ 17.9 USD.

Top-up [R]:
- DR-4 §5 `:118-119`: "A top-up uses only new TRAIN (or SELECTION) seeds, only before the freeze, never FINAL. Each top-up is reported." `:124`: C_adm gate fails → "one more TRAIN seed for the OPEN-DEV cell nearest to the missing level (nearest in mean running count)". `:125`: μ̂(c) precision fails → "one more TRAIN seed for the CL-MIX1 k nearest to the failing c (ties to the larger k)". `:130`: "Top-ups are capped at one extra seed per gate and cell. **[SIGNED 2026-11-14]**"
- Under (e), sample-size 6A.1 `:181`: "top-ups run **before FINAL collection** (6A.4); after FINAL collection there are none (6A.5)"; 6A.4 `:273-280`: `MAX_TOP_UPS_PER_GATE_AND_CELL = 1`; OPEN-DEV TRAIN seed 2 000, ≤ about 1 h; CL-MIX1 TRAIN seed at the cell's size, ≤ about 2.5 h; expected 0 h, cap 6 h. Code: `analysis/preregistered/coverage_gates_v4.py:27`.
- Plan A1 (unsigned) proposes one campaign `nvidia-campaign-v4-dev-topup`, seed 113 TRAIN, nine one-seed cells: CL-MIX1 K01, K02, K04, K08, K12, K16 (1 000; K16 10 000) and OPEN-DEV RHO040, RHO075, RHO092 (2 000) (`…a1-contract-final-path-plan.md:401`, `:410`). [R]
- [I] One seed number serves all top-up cells: it is one extra TRAIN seed per cell, and the cap is per gate and cell, so a single number does not breach "one extra seed per gate and cell".

### 4.4 Proposed seeds [I]

| Use | Seed(s) | Split / partition | Cells | Unused check |
|---|---|---|---|---|
| Top-up (DR-4 §5) | **113** | TRAIN → P1A TRAIN | the failing gate's cell(s), at most one per gate and cell | only in the two unsigned plans proposing it |
| G5 extra collection (WP5 §4 `:126`) | **127, 131, 137** | SELECTION → P1A SELECTION | RHO040, RHO075, RHO092 (OPEN-DEV, 2 000 per run) | 0 hits each |

- All are primes above 107, outside {11, 29, 47, 61, 79, 83, 89, 97, 101, 103, 107, 1101, 1102} and the probe range 11–17; 109 and 114 are skipped because tests use them as invalid values.
- Run ids stay distinct from DEV even for a reused number, because the campaign id is part of the run id (`nvidia_contract.py:1650-1651`).

### 4.5 Points the note must still fix (no signed text settles them) [I]

1. **How the second G5 is computed.** WP5 `:104` says "The SELECTION comparison is done **once**", and `:129-130` allows one values re-sign. No signed text says whether G5 after the extra collection uses the 3 new seeds alone or pools them with 47, 61, 79 (6 seeds per cell). Since the new seeds re-serve the same SELECTION prompts (4.2), pooling adds schedule replicates, not prompt diversity. The note should choose before DEV.
2. **The p99 wording of WP5 G5** (§1.5): state it as a Category B reading of "Every §16 metric" under DR-4 `:39`.
3. **The explicit G5 region string** for `evaluate_selection_adequacy`, e.g. `("OPEN-DEV:POISSON_RHO:rho=0.40..0.92",)`. The default also carries an `E2` entry that v4 cannot cover (§1.6).
4. **The verifier changes** (§1.6, `:6124-6128`, `:6130-6133`, `:5895-5903`) as well as `:5258-5266`. Otherwise a G5 report built under the ruling is refused at verification.
