# Paper 1 decision note (DRAFT): four points before DEV: G5 under v4, the C3 checks, S6 pairing, seeds (2026-12-05)

- **Status:** **SIGNED** 2026-12-05 (reviewer acceptance with the two additions of 2026-12-05, §4; researcher's signature §5). **Category B.** It reads signed procedure (WP5 G5 under DR-4) and fixes pre-registered seeds. It changes no estimator, threshold or tolerance.
- **Trigger:** the reviewer's ruling on the code index plan, item A (`docs/plans/2026-12-05-paper1-main-campaign-code-index-plan.md` §6).
- **Evidence:** `docs/evidence/sample-size-planning-2026-12-04/outputs/pre-dev-note-research.md`, written by a read-only subagent at `90f79bc`. It holds every quotation below, verbatim with path:line, tagged read or inferred.
- **Order:** reviewer → researcher's signature → code (plans C and D) → DEV. **It blocks plan D tasks 4 and 10, and plan A1 task 6.**

## 1. WP5 G5 under campaign v4

**Signed texts relied on:**
- **DR-4 `:39`** (signed 2026-11-14): OPEN-DEV is "Poisson MIX1, NATURAL_EOS, ρ_nom ∈ {0.40, 0.75, 0.92}; ORDINARY at every split (no TAIL at SELECTION)", with 2 000 completions per run.
- **WP5 G5 `:104`** (signed 2026-11-11): "Q1-state predictions on the SELECTION seeds (47, 61, 79) of RHO040/075/092 … Every §16 metric labelled `PASS` in the declared region, with no blocking uncertainty flag."
- **WP5 F14 `:87`:** mean ≤ 10 %, p95 ≤ 15 %, p99 ≤ 20 % relative, deadline ≤ 0.05 absolute.
- **R4.6 note `:93-94`:** "tail estimation is reserved for the E3 tail cells".
- **Sample-size record B1 `§4`:** the tail cells are E3:0.92 and E4; E3:0.75 leaves `tail_cells`.

**Region.**
- **No signed text fixes a numeric G5 region.** The signed texts say only "the declared region" (WP5 `:104`, `:126`; design §16 `:467`).
- The signed texts that name G5's cells name exactly RHO040, RHO075 and RHO092 (WP5 `:101`, `:104`; DR-4 `:39`, `:254`).
- The bound "rho = 0.40..0.75" is an **unsigned code default** (`analysis/main/evaluate.py:4295-4298`, `:6164-6167`, commit `100433f` of 2026-10-31). It also contains an `E2` entry that v4 data cannot cover.
- **So nothing signed conflicts with the region 0.40–0.92.**

**The tension, stated (this is why the item is Category B).**
- WP5 G5 says "every §16 metric", and §16 includes p99.
- WP5 was signed when OPEN-DEV SELECTION at 0.75 and 0.92 *was* a tail cell (`configs/nvidia-campaign-v2-dev.toml:231`, `:243`; `v3-dev.toml:242`, `:254`).
- DR-4 `:39` then made those cells ordinary, while listing WP5 as unchanged (`:20`). No signed line drops p99 from G5 in words.
- This note fixes the reading.

**Decision (as ruled by the reviewer):**
1. DR-4 governs. In SELECTION adequacy **no OPEN-DEV cell is a tail cell**, and p99 is `NOT_TAIL_CELL` at 0.40, 0.75 and 0.92.
2. The "at least one tail open cell" requirement **does not apply to G5**.
3. G5 judges the remaining metrics at the three loads, with the WP5 F14 tolerances unchanged:
   - mean (0.10), p95 (0.15), deadline (0.05 absolute);
   - calibration coverage and residual diagnostics, as the adequacy report computes them.
4. **The declared region for G5 is RHO040, RHO075 and RHO092, ρ 0.40–0.92**, passed explicitly by the v4 call. The code default is not used.
5. **M3's p99 is judged on FINAL only**, in the E3 tail cell, as H1 and H2 require.

**Code sites this changes** (all in `analysis/main/evaluate.py`; implemented by plan C or D after signature):
- tail classification `:4015-4022`, `:4078-4105`: OPEN-DEV is no longer matched to E3 for tail purposes;
- `tail_open_cids` and the representative p99 `:5211-5216`, `:5233`;
- the overall decision `:5258-5266`;
- the verifier floor `:5895-5903`;
- the "missing tail cell" refusal `:6124-6128`;
- the top-level target check `:6130-6133`.

Earlier campaigns keep today's behaviour: the reading is keyed to the v4 contract.

**Risk the reviewer named, not measured yet:** G5 may still be INCONCLUSIVE at 0.92 with 3 runs × 2 000. S11 (plan D task 16) reports P(G5 = PASS) in the planning world WP at the signed sizes, per load and overall. **If it is below 0.8, work stops and is reported to the reviewer before DEV**; the option then is to collect the G5 extra seeds of §4 inside DEV.

## 2. The C3 checks when C3 leaves the pod

**What `verify_final_model_freeze_bundle` checks today** (`src/paper1/nvidia_evidence.py:1612-1695`, called at the C3 site `src/paper1/nvidia_commands.py:7441-7465`):
1. receipt and manifest integrity, and the O2 deadline check (already moving to the analysis gate, §6A.3);
2. `evidence_kind` not PILOT and not FINAL;
3. `source_phase` (or `contract_mode`) equal to DEVELOPMENT;
4. `source_campaign_id` not a pilot campaign;
5. `train_run_ids` and `selection_run_ids` non-empty, and containing no pilot run id;
6. `model_a_selection_adequacy` equal to `ADEQUATE_IN_DECLARED_REGION`;
7. `declared_operating_region` non-empty;
8. SHA formats of the adequacy report, the fitted model, TRAIN and SELECTION;
9. `shared_calibration_config_sha256` equal to the main manifest's.

**Decision (as ruled):**
- **Checks 2–5, 8 and 9 move to the analysis gate. They are required before FINAL is opened, and the gate refuses without them.** This is not a later follow-up.
  - No analysis module writes `source_phase`, `source_campaign_id` or `model_a_selection_adequacy` today (research §2). So the model-freeze receipt writer (plan D task 5) must write them, and the sealed gate (plan C tasks 4–7) must check them.
- **Check 6 is dropped as a gate.** §6A.5 applies: if M3 is not qualified, M3 is descriptive and H2 is "not tested", while L1 and L1-const are still scored.
  - The adequacy status is **written in the receipt**, and the FINAL report states it.
- Check 7 stays as a field the receipt must carry, with the G5 region of item 1.
- Plan A1 task 6 (C3 and C5 removal) may proceed once plans C and D carry these tasks.

## 3. S6 pairing

**Facts:**
- The closing seeds 1101 and 1102 are fixed in code (`src/paper1/nvidia_capacity_qualification.py:52`), not in configs.
- The v4 dev, dev-3b, final and main configs run `replicates = 1` at the opening; pilot 2 ran 2.
- `-final.toml` has no S6 lines; only `:73-76` capacity qualification.
- **So only seed 1101 has an opening value to pair with.**

**Decision (clarification of §5 S6, as ruled):**
- Seed 1101 is paired.
- The closing check runs with `replicates = 2`. The second replicate (seed 1102) is unpaired and descriptive.
- The closing-to-opening ratio of S6 and S7 uses the 1101 pair only.

## 4. Seeds

**How a seed selects prompts (research §4.2):**
- The **split label** decides the prompts, not the seed number. Every run of a split serves the same P1A cell prompts from position 0 (R3.11 note `:26-28`; `src/paper1/nvidia_workload.py:3660-3672`).
- A new seed changes only the mark order and the arrival schedule.
- **So isolation from FINAL and VAULT-B comes from the P1A split partition, not from the seed number.**
- A TRAIN top-up re-serves the TRAIN prompts of its cell, and a G5 extra SELECTION run re-serves the SELECTION prompts of RHO040/075/092. Stated plainly: the extra G5 runs are **new arrival schedules over the same SELECTION prompts**. They are not new prompts.

**Seeds fixed by this note:**

| Use | Seed | Split / partition | Cells | Runs | Size |
|---|---|---|---|---|---|
| top-up (DR-4 §5, at most one per gate and cell) | **113** | TRAIN / P1A TRAIN | the nine one-seed top-up cells of plan A1 tasks 9–10, run only as a gate needs | ≤ 9 | per cell size |
| G5 extra collection (WP5 §4 `:126`, 6D.12 item 4) | **127, 131, 137** | SELECTION / P1A SELECTION | RHO040, RHO075, RHO092 (OPEN-DEV, 2 000 per run) | 9 | 18 000 completions, about 6.3 h, cap 8.2 h, about 18 USD |

None of these seeds is used anywhere else. The seeds used elsewhere are 11, 29, 47, 61, 79, 83, 89, 97, 103, 107, 1101 and 1102. Seed 113 appears only in the unsigned 2026-12-05 plans. 127, 131 and 137 have no hit as a seed. 109 and 114 are skipped because tests use them as invalid values. The grep is in research §4.1.

**Second G5: pooled (ruled by the reviewer, 2026-12-05).** If the extra collection runs, the second G5 uses all six SELECTION seeds: 47, 61, 79, 127, 131 and 137. These rules are declared now, before any DEV number exists:
- A first G5 = **FAIL is final**. No extra collection follows it.
- Only a first G5 = **INCONCLUSIVE** leads to the extra collection (WP5 §4 `:126`, inside the whole-rental cap, 6D.12 item 4).
- The pooled G5 is **evaluated once, and its outcome is final**. INCONCLUSIVE again means M3 is descriptive and H2 is reported as not tested.
- This is a **two-look design** at the G5 gate. It does not affect the confirmatory tests: G5 only decides whether M3 enters the test set, and H1–H4 are tested on FINAL with their signed procedures. WP5's limit of one re-sign is kept (`:129-130`).

**The extra rows are used for G5 only (ruled).** The rows of seeds 127, 131 and 137 are not used for family selection, for μ̂(c), for H3, or for any fit. Family selection keeps the OPEN-DEV SELECTION rows of seeds 47, 61 and 79 (b4 record §8 point 2), and so does H3.

**For the manuscript's limitations:** the extra runs are new arrival schedules over the same SELECTION prompts, and every FINAL run likewise serves the same FINAL prompt cells. Inference is therefore conditional on the prompt set, in SELECTION and in FINAL. One sentence in the limitations states this.

## 5. Sign-off

| Role | Name | Date | Words used |
|---|---|---|---|
| Reviewer | (reviewer) | 2026-12-05 | "Pre-DEV note accepted with the two additions of 2026-12-05." (relayed by the researcher in chat, 2026-12-05) |
| Researcher | Nguyen Quang Tuan (quangtuanitmo18) | 2026-12-05 | "kí hết" (in chat, 2026-12-05, after the reviewer acceptance was recorded) |
