# Paper 1 decision record 1 of 2026-12-07: campaign changes before the release cut (3B loads, capacity replicates, K12-3B, 0.20 TRAIN cells, completion floors, run table)

- **Status:** **DRAFT — not signed.** Category B. Reviewer first, then the researcher (§11). It blocks the release cut and the image (item 12); hash freeze and release cut stay on hold. T9 is not rented.
- **Ruling implemented:** reviewer ruling of 2026-12-07 on the phase-1 audit, part A (relayed by the researcher in chat). **§9 (how FINAL is qualified; rehearsal D1/D2) is PENDING** a separate reviewer ruling of the same day that has not reached this session; nothing in §1–§8 depends on it except the FINAL-start pricing line, which is marked as an assumption.
- **Evidence:** phase-1 audit `docs/evidence/pre-s11-red-team-audit-2026-12-07/` (code branch, `678f9af`); c_adm support check `docs/evidence/pre-s11-cadm-support-check-2026-12-07/` (`53a16ef`); sizing and pricing `docs/evidence/record1-sizing-2026-12-07/` (this branch). Tags: **read**, **ran**, **inferred**. Pilot inputs are PILOT_ONLY.
- **Amends** (files not edited; digests checked 2026-12-07): the sample-size record `2026-12-04-paper1-main-sample-size-draft.md` (`3933d6e7…1c97`) §2 and §6A.6; the pre-DEV note `2026-12-05-paper1-pre-dev-note.md` (`6c59af75…1a9a`) §3; DR-2 `2026-11-14-paper1-dr2-model-set.md` (`dec72b71…98b5`) R4.4 point 2 and R2.5; DR-4 `2026-11-14-paper1-dr4-campaign-v4.md` (`4f9d61c9…4d44`) `:39`, `:41`, `:42`, `:127`; the A-1 addendum `:41`. Configs and contract constants follow after signature (§10). The config-digest note A′ binds the DEV and DEV-3B digests; the new configs produce new digests at freeze, which A′ handles unchanged.

## 1. OPEN-DEV-3B at three loads (ruling A.1)

- **Before (read):** one cell, RHO075, seeds 11 and 29 TRAIN, 2 000 per run (`configs/nvidia-campaign-v4-dev-3b.toml:146-157`; DR-4 `:42`). With one load, ln ρ_nom is constant on 3B TRAIN and γ_ρ is not identified: a `_rho` refit returns γ̂ ≈ 1e-8 and a load-flat CALIBRATED kernel (audit §4, ran).
- **After:** OPEN-DEV-3B at **0.40, 0.75, 0.85**, each 2 TRAIN seeds (11, 29) × 2 000. The signed 0.75 cell is kept. With §5, 3B TRAIN covers 0.20–0.85, which contains E5's loads 0.40 and 0.85 (`configs/nvidia-campaign-v4-final.toml:175`, `:188`).
- Cost: §8.

## 2. Capacity qualification with two replicates (ruling A.2)

- **After:** `replicates = 2` for 7B and 3B at the DEV opening (seeds 1101, 1102).
- **λ̂_cap** (read, `src/paper1/nvidia_capacity_qualification.py:520-542`, already in code): the mean of the two replicates' μ̂(16). Replicate difference d = |a − b| / mean(a, b).
- **Stop rules (read, `:54-56`, unchanged):** d > 0.05 → `CAPACITY_REPLICATES_DISAGREE`: the report stops before DEADLINE-CAL and is reported; d > 0.03 → the next qualification size is 3 200 (instead of 1 600).
- **S6 and the FINAL-start measurement** use the same two seeds and **pair both**: the closing-to-opening ratio used by S6 and S7 is computed on the replicate means; the per-seed ratios (1101/1101, 1102/1102) are reported beside it. This replaces pre-DEV note §3 (`:80-82`): "Seed 1101 is paired … the 1101 pair only".
- **Why (from the audit, ran):** one replicate sets every open-loop arrival rate of DEV and FINAL. The pilot replicate spread (3B 2.4 %, 7B 0.9 %) shows the precision gained; no pilot bias is the reason.
- `configs/nvidia-campaign-v4-final.toml:76-80` already has `replicates = 2` (S6). Whether a FINAL-start qualification runs is §9.

## 3. 3B D16: unchanged (ruling A.3)

Projected D16 ≈ 2 060–2 120 from CL-MIX1-3B K16 alone against the 1 600 rule (`analysis/main/service_rate.py:27`, DR-2 R2.6); no change.

## 4. CL-MIX1-3B K12 (ruling A.4)

- **Problem (read):** `CL_LEVELS = (1, 2, 4, 8, 12, 16)` (`analysis/main/service_rate.py:26`) applies the 1 600 tier at c = 12 to both models, but CL-MIX1-3B has no K12 cell (`src/paper1/nvidia_contract.py:1143`: levels 1, 2, 4, 8, 16).
- **After:** add CL-MIX1-3B K12, 2 TRAIN seeds × 1 000. The rule is unchanged.

## 5. 0.20 OPEN-DEV TRAIN cells for C_adm = 1 support (ruling A.5)

**Problem (ran, `53a16ef`).** WP5 F3 counts support on the rows that fit the winning kernel; a `_rho` kernel is fitted on OPEN-DEV TRAIN rows only (DR-2 R4.4 point 1). At 0.40–0.92 those give about 24 rows at c_adm = 1 (5 % bound 26), so `max_supported_c_adm = 0` and a `_rho` winner could not be simulated at any load. F3, n_min = 100 and R4.4 point 1 stay unchanged.

**After.** One OPEN-DEV TRAIN cell at **ρ 0.20** for 7B and one OPEN-DEV-3B TRAIN cell at ρ 0.20 for 3B, seeds 11 and 29.

**a. Run size (ran; rule: the smallest multiple of 500 such that the 95 % lower bound of rows at c = 1, summed over all OPEN-DEV TRAIN cells of the model, is ≥ 150 and every level 1..16 is ≥ 100).** Signed planning world (`s11_planning.py` + `world-cal-pilot2.json`, K = 16, empty start, 1 000 replications of the full TRAIN design; first request of each run at c = 1):

| World | n per 0.20 run | c = 1 total, mean | c = 1 total, 5 % bound | P(all levels met) |
|---|---|---|---|---|
| signed, 7B | 500 | 127 | 107 ✗ | 0.03 |
| signed, 7B | **1 000** | 217 | **192 ✓** | 1.00 |
| signed, 3B (7B world at the 3B λ̂_cap) | **1 000** | 218 | **193 ✓** | 1.00 |
| mean service time +8.5 % (the reviewer's 8.4 s), 7B / 3B | 1 000 | 183 / 184 | 160 / 160 ✓ | 0.99 |
| 3B service-time shape and 3B lengths (from pilot 3B), 3B | 1 000 | 156 | **135 ✗** | 0.71 |
| same, 3B | **1 500** | 223 | **197 ✓** | 1.00 |

- Pilot check (ran, 400 reps at pilot sizes): every pilot count of c = 1, c ≤ 2, c ≤ 4 and mean c lies inside the world's 5–95 % band; at 0.40 the world is 15–25 % high on low-c rows (best-fitting effective load ≈ 0.42, between the signed and the +8.5 % worlds, both passing at 1 000). The 3B-shape world matches the pilot 3B 0.75 run better on c ≤ 4 (8.7 predicted vs 7 observed; signed world 13.7).
- The reviewer's rough figure (0.20 cell alone, 2 × 1 000 ≈ 154 rows) compares with 182 in the signed world and 148 at +8.5 % service time; the signed world's mean service time at c = 1 is 7.74 s.
- **Proposed sizes: 7B 2 × 1 000; 3B 2 × 1 500.** 7B meets the rule in every world. 3B meets it at 1 000 only in the signed world, which is the 7B world rescaled; in the world built from the pilot 3B's own service-time shape it fails at 1 000 and passes at 1 500. The extra cost is 0.63 h (≈ 1.4 USD). **Decision point for the reviewer:** the rule applied literally to the signed world gives 1 000 for 3B.

**b. Clamp (amends DR-2 R4.4 point 2, `:156-159`).** TRAIN now contains 0.20, so the ln ρ_nom clamp becomes **per model**: 7B [ln 0.20, ln 0.92]; 3B [ln 0.20, ln 0.85]. FINAL's 0.20 is no longer marked "clamped" (A-1 addendum `:41`; plan D `:48`, `:521`, `:563`, `:642`). Inside TRAIN range after this record: 7B E3 at 0.20, 0.40, 0.60, 0.75, 0.85, 0.92 and E6 at 0.75; 3B E5 at 0.40 and 0.85. Code today has one global constant `RHO_NOM_CLAMP = (0.40, 0.92)` (`analysis/main/service_model.py:123-125`, used at `:908`, `:1198`, `:1711`, `:2303`; pinned by `tests/analysis/test_v4_feature_sets.py:96-97`); the per-model clamp is implemented after signature.

**c. SELECTION unchanged.** Family selection (CRPS), the mean-preservation gate, G5 and H3 use 0.40, 0.75 and 0.92 SELECTION runs only; the 0.20 cells are TRAIN only.

**d. Per-level support under the new design** (ran, signed world, 0.20 at 2 × 1 000; mean, 5 % bound in brackets). `_rho` rows = OPEN-DEV TRAIN of the model; non-rho rows = those plus CL-MIX1(-3B) TRAIN (7B K01, K02, K04, K08, K12 at 1 000 and K16 at 10 000 per seed; 3B K01–K08, the new K12-3B and K16 at 1 000; closed-loop shares at c = K assumed 1.0 / 0.99 / 0.99 / 0.95 / 0.93 / 0.92, pilot K04 0.99, K16 0.91–0.94):

| c | 7B `_rho` | 7B non-rho | 3B `_rho` | 3B non-rho | 3B `_rho`, 3B-shape world |
|---|---|---|---|---|---|
| 1 | 217 (192) | 2 227 (2 202) | 218 (193) | 2 228 (2 203) | 156 (135) |
| 2 | 573 (530) | 2 551 | 573 (531) | 2 551 | 443 (405) |
| 3 | 855 (803) | 855 | 856 (804) | 856 | 711 |
| 4 | 978 (922) | 2 956 | 982 (923) | 2 960 | 867 |
| 5 | 978 (918) | 978 | 991 (928) | 991 | 932 |
| 6 | 918 (864) | 918 | 945 (883) | 945 | 931 |
| 7 | 837 (778) | 837 | 884 (819) | 884 | 898 |
| 8 | 764 (699) | 2 662 | 836 (763) | 2 734 | 856 |
| 9 | 712 (643) | 712 | 808 (735) | 808 | 826 |
| 10 | 686 (610) | 686 | 798 (716) | 798 | 818 |
| 11 | 671 (591) | 671 | 792 (712) | 792 | 819 |
| 12 | 654 (573) | 2 513 | 774 (699) | 2 632 | 815 |
| 13 | 629 (547) | 629 | 737 (664) | 737 | 789 |
| 14 | 590 (507) | 590 | 678 (611) | 678 | 735 |
| 15 | 539 (456) | 539 | 600 (536) | 600 | 658 |
| 16 | 3 400 (2 975) | 21 798 | 2 529 (2 175) | 4 367 | 2 745 |
| **max_supported_c_adm** | **16** | **16** | **16** | **16** | **16** (at 1 500) |

Only c = 1 binds; without the 0.20 cells the 5 % bounds are 26 at c = 1 and 122 at c = 2.

**e. Consequences stated.**
- DR-4 `:127` held 0.20 out of DEV "on purpose" to test interpolation in load. After this record 7B's FINAL 0.20 is a TRAIN load, and 3B's E5 loads 0.40 and 0.85 are TRAIN loads, so neither model has a FINAL load outside its TRAIN load set: FINAL tests prediction on new runs at trained loads, not load interpolation. 0.60 (7B) is still between TRAIN loads.
- **DR-2 R2.5 μ̂ pooling** (`:73-75`, "OPEN-DEV (all three loads)"): proposed that μ̂(c) pools the OPEN-DEV TRAIN cells of the model at all their loads, including 0.20 and the new 3B loads (they add mostly low-c completions; D16 comes from K16). **Decision point for the reviewer.**

## 6. Completion floors and failed requests (ruling A.6) — STOP: a hole, options below

**Read.**
- The runtime sends the whole attempt budget, 1.1 × target (`src/paper1/nvidia_contract.py:1089-1091`; `nvidia_runtime.py:8402`, send loop `:9343`); a run is COMPLETE if completions ≥ target (`:9430`; `nvidia_campaign.py:1937-1939`), else PARTIAL.
- A completion is NATURAL_EOS with usage and 0 < output_tokens ≤ max_tokens; cap hits count. HTTP errors, cancellations, missing usage and timeouts do not (`nvidia_runtime.py:9218-9246`).
- **A single client timeout with a request in flight aborts the run** (`abort_event`, PARTIAL `CLIENT_TIMEOUT_CONFIRMED_STOP`, `:9122-9136`, `:9180-9200`), whatever the completed count. A run that fails after measurement started is never rerun (run-limits L5, `2026-11-25-paper1-v4-run-limits-and-continue-rule.md:112`). The analysis loader drops non-COMPLETE runs (`analysis/preregistered/campaign_rows.py:24`, `:500`, `:522`).

**Slack against the signed floors** (attempts − floor; the 1 % censoring column is the number of unresolved requests that triggers `CENSORED_TAIL` / `CENSORED_MEAN`, `analysis/main/evaluation_v4.py:174-187`):

| Cell | Target | Attempts | Signed floor | Non-completions tolerated | At 1 % censoring |
|---|---|---|---|---|---|
| E3 0.20 / 0.40 / 0.60 | 1 000 | 1 100 | 1 000 | 100 | 11 |
| E3 0.75 | 5 000 | 5 500 | 5 000 | 500 | 55 |
| E3 0.85 | 10 333 | 11 366 | 2 000 (runtime 10 333) | 1 033 | 113 |
| E3 0.92 | 10 333 | 11 366 | 10 000 | 1 033 (runtime) | 113 |
| E5, E6, OPEN-DEV SELECTION | 2 000 | 2 200 | 2 000 | 200 | 22 |

**Ran (pilot 2).** 26/26 runs COMPLETE; 17 490 NATURAL_EOS, 1 760 FIXED_LENGTH and 7 141 CAP-QUAL attempts with 0 timeouts and 0 HTTP errors; longest request 43.0 s against the 300 s timeout. Rule-of-three upper bound on the per-request failure rate 1.7 × 10⁻⁴: expected failures ≤ 0.38 per 2 200-attempt run, ≤ 1.9 per 11 366; P(above tolerance) ≈ 0. **A single failed request does not push a run below its floor** (the audit's D5 assumed 2 000 attempts; the runtime sends 2 200).

**The hole: a client timeout loses the whole run.** Pilot 2 bounds it only loosely (point estimate 0; P(≥ 1 timeout) ≤ 22 % per 2 200-attempt run and ≤ 73 % per 11 366 at the upper bound). A timeout means T > 300 s, about 7 × the longest observed request, i.e. an engine fault rather than load. Consequences: at OPEN-DEV SELECTION a lost run leaves 2 runs at that load, below the 3-cluster minimum (`analysis/main/evaluate.py:5970`), so G5 is not decided there (a diagnostic under record 2) and the mean-preservation interval loses a run; on FINAL q = 5 is flagged `FEWER_THAN_SIX_RUNS` (not blocking), and at 0.85 / 0.92 q = 7 has no flag. DR-2 R6.4 counts a timeout as a miss in the analysis, but the runtime never yields a COMPLETE run that contains one.

**Options (not decided; cost per replacement run from the signed cost model):**
- (a) A pre-registered replacement seed for a lost OPEN-DEV SELECTION run (a new seed, not a rerun, so L5 holds; seeds 127, 131, 137 are reserved and unused under record 2 and could be named): 1.06 h at 0.40, 0.57 h at 0.75, 0.47 h at 0.92 (≤ 2.3 USD).
- (b) The same for a lost E3 run: ≈ 1.1 h at 0.20, 1.37 h at 0.75, 2.28 h at 0.92 (≤ 5.0 USD).
- (c) Accept the cell with fewer runs (today's code; no cost; interval ≈ 18 % wider at q = 5; no remedy at SELECTION where q = 2 blocks).
- (d) More attempt slack: does not help, because a timeout aborts the run at once.

**Related gap (read; a signed pin not yet in code, not a new rule):** the signed B1 floors (sample-size §9 pins, `:911-912`) are not in the analysis policy: `analysis/main/uncertainty.py:49-53`, `:295-325` and `analysis/main/evaluation_v4.py:128-137` still use 2 000 / 10 000 with E3:0.75 as a tail cell, so E3 p99 at 0.20–0.75 is always `INSUFFICIENT_COMPLETIONS` today. Implementing the signed floors is Category A but is not among the six items the ruling released (part C); it needs the reviewer's go.

## 7. Run counts (amends sample-size §2)

Contract count **112 → 122 runs** (OPEN-DEV 7B +2; OPEN-DEV-3B +4 at 0.40 and 0.85 + 2 at 0.20; CL-MIX1-3B K12 +2). Completions 335 878 → **349 878** with 3B 0.20 at 1 000, **350 878** at 1 500. `dev.toml` 42 runs / 72 550 → 44 / 74 550; `dev-3b.toml` 12 / 14 000 → 20 / 26 000 (27 000 at 1 500).

## 8. Time and cost (amends sample-size §6A.6)

Signed cost model (`docs/evidence/sample-size-planning-2026-12-04/scripts/cost_model.py`, OV = 0, 2.19 USD/h), pilot λ̂_cap 7B 1.5254, 3B 2.4228 rps (open-loop minutes scale with 1/λ̂_cap(DEV)); ran, `docs/evidence/record1-sizing-2026-12-07/outputs/price_a7.json`, re-run by the controller:

| Stage | Addition | h | USD |
|---|---|---|---|
| DEV collect | OPEN-DEV RHO020 7B, 2 × 1 000 | 2.20 | 4.83 |
| DEV collect | OPEN-DEV-3B RHO020, 2 × 1 500 (2 × 1 000) | 2.03 (1.40) | 4.44 (3.06) |
| DEV collect | OPEN-DEV-3B RHO040, 2 × 2 000 | 1.34 | 2.93 |
| DEV collect | OPEN-DEV-3B RHO085, 2 × 2 000 | 0.64 | 1.40 |
| DEV collect | CL-MIX1-3B K12, 2 × 1 000 (0.56 s/request assumed) | 0.37 | 0.82 |
| Estimate | +1 CAP-QUAL replicate 7B and 3B (1 → 2 vs the configs; the signed 2.65 h was the pilot-2 actual, which ran 2) | 0.60 | 1.32 |
| FINAL start | CAP-QUAL 2 replicates per model, seeds 1101/1102 — **assumption pending §9** | 1.20 | 2.64 |

| | Expected h | USD | Signed cap |
|---|---|---|---|
| DEV collect | 43.6 + 6.58 = **50.2** (49.6 with 3B at 1 000) | ≈ 110 | 56.7 h (headroom × 1.13) |
| Estimate | 2.65 (3.25 on the config basis) | | 5.3 h |
| FINAL collect + FINAL-start CAP-QUAL | 68.9 + 1.2 = 70.1 | | 89.6 h |
| **Whole rental** | 120.2 + 7.8 (+0.6) = **≈ 128.0–128.6** | **≈ 280–282** | **174.6 h / ≈ 382 USD — inside** |

- If record 2 lapses the G5 extra-seed branch: the contingent 6.27 h / 13.7 USD (9 runs) is no longer needed; it was not in the 120.2 h.
- S11's planning world (`s11_planning.py` configs) must include the new cells (ruling A.7, D).

## 9. How FINAL is qualified (rehearsal D1/D2) — PENDING

The rehearsal of 2026-12-07 (`docs/evidence/three-campaign-rehearsal-2026-12-07/`, code branch `fe9db92`) found: D1, FINAL cannot run its own qualify because its workload holds only FINAL prompts (`src/paper1/nvidia_commands.py:2318-2324`), while the A′ check and candidate-main require FINAL's own qualification report; D2, no other path exists (a copied DEV report carries the DEV contract digest). The reviewer ruled on this in a separate block of 2026-12-07 that has not reached this session. This section is written from that block once it is relayed; §8's FINAL-start line is priced as an assumption until then.

## 10. After both signatures (configs, contract, code)

- `configs/nvidia-campaign-v4-dev.toml` (header `:4-5`, `replicates` `:68-69`, new RHO020 cell after `:279`); `configs/nvidia-campaign-v4-dev-3b.toml` (header `:4`, `replicates` `:69`, K12 after `:131`, RHO020/040/085 next to `:146-157`); `configs/nvidia-campaign-v4-main.toml` (header `:4`, `replicates` `:78`, CL-MIX1-3B `:252-315`, OPEN-DEV `:317-354`, OPEN-DEV-3B `:356-368`).
- `src/paper1/nvidia_contract.py:1054-1055` (`V4_MAIN_RUNS`, `V4_MAIN_COMPLETIONS`), `:1143` (3B levels + 12), `:1154-1158` (OPEN-DEV loads, OPEN-DEV-3B); validation `:1318`.
- `analysis/main/service_model.py:123-125` per-model clamp (+ test pin `test_v4_feature_sets.py:96-97`); the S6/S7 pairing on replicate means.
- The S11 world's cell list; then the release re-sync, a new image (item 12, billable, explicit yes), and the local three-campaign rehearsal through FINAL before T9.
- **Further finding (read, Category A candidate, not released by part C):** `analysis/preregistered/wp5_gates.py:268-293` counts G3 support on all main7b MIX1 TRAIN rows (the non-rho basis, 7B only, labelled provisional), not on the rows of the winning kernel as F3 says, and has no 3B count.

## 11. Sign-off

| Role | Name | Date | Words used |
|---|---|---|---|
| Reviewer | | | |
| Researcher | Nguyen Quang Tuan (quangtuanitmo18) | | |
