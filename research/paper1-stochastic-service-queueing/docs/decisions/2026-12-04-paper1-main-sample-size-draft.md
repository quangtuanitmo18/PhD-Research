# Paper 1 decision record (DRAFT): main-campaign sample sizes after pilot 2 (2026-12-04)

- **Status:** DRAFT, not signed. Category B: it changes n, seeds and run tables of signed records.
  - Order: this draft, then the reviewer, then the researcher's signing phrase, then code. **No code, config, image or pod** follows from this file before the signature.
  - Per DR-4 R4.11, the sample-size record is signed after the pilot and before DEV.
- **Trigger:** reviewer brief of 2026-12-04 (Parts 2–6). The design in §2 is **the researcher's choice**, as relayed in that brief. This record writes it down, checks it against the signed rules (§4), and attaches its numbers (§5–§6).
- **Evidence:** `docs/evidence/sample-size-planning-2026-12-04/` (README §1–§6). Pilot data are PILOT_ONLY: nothing frozen is fitted or tuned on them.
- **Unchanged:** hypotheses H1–H4, the six E3 loads, the frozen tolerances (mean 0.10, p95 0.15, p99 0.20, deadline 0.05), both models, E6.

## 1. Why

Pilot 2 (2026-12-03/04, 26/26 runs) gave two readings that bear on n:
- τ̂ at ρ 0.92 is `TAU_UNSTABLE` (86.5, n_eff 32), as in pilot 1 (108). Rule 2 of the R4.6 allocation addendum (2026-11-15) therefore applies: 6 seeds × 10 333 at 0.85 and 0.92.
- The planning rehearsal (evidence §4) shows that per-run errors vary across seeds much less than the within-run p99 projection of R4.7 assumes, **provided each model is simulated on the run's own schedule (R4.5)**.
  - With the schedule held fixed, the per-request waiting-time correlation between a 16-slot model and the measured run is 0.988 on the pilot-2 run at 0.92.
  - The seed-to-seed spread, not the run length, then sets the interval.
  - The design below moves completions from long runs at low loads to more seeds at the top loads.

## 2. The design (researcher's choice, relayed by the reviewer)

| Item | Signed now | Chosen | Label |
|---|---|---|---|
| E3 loads 0.20, 0.40, 0.60 | 6 seeds × 2 000 | 6 seeds × 1 000 (subject to §3 rule A1) | S2 |
| E3 load 0.75 | 6 seeds × 10 000 | 6 seeds × 5 000 (subject to §3 rule A2) | S3 |
| E3 loads 0.85, 0.92 | rule 2: 6 seeds × 10 333 | 8 seeds (reserve 103, 107) × 10 333 | S4 |
| CL-MIX1 K01 (7B) | 4 seeds × 2 000 | TRAIN seeds 11, 29 × 800; SELECTION K01 removed | S1 |
| CL-MIX1 K16 (7B) | 1 000 per run | 2 500 per run | S5 |
| Closing capacity check | none | two closed-loop k = 16 replicates per model after its last FINAL run; estimate protocol; TRAIN pool; descriptive; never used to refit | S6 |
| Sensitivity analysis | none | verdicts at 0.85 and 0.92 recomputed with μ̂(16) at both ends of its 95 % interval and with the closing capacity; each labelled `ROBUST` or `CAPACITY_SENSITIVE`; the primary verdict unchanged | S7 |

- Everything else stays as signed: E1, CL-MIX1 K02–K12, OPEN-DEV, DEV-3B, E5, E6.
- E3 total with S2–S4: 18 000 + 30 000 + 165 328 = **213 328**, within the 220 000 cap (R4.9).
- **Declared before FINAL:** `TAU_UNSTABLE_AT_TOP_LOAD` and `P99_AT_TOP_LOAD_MAY_BE_INCONCLUSIVE`.
- **One descriptive figure at 0.92:** windowed mean waiting time against time, measured, with each model on the same schedule. Descriptive only; no verdict.

## 3. Adoption rules (written before FINAL; applied to the evidence of §5)

- **A1 (S2).** S2 holds at a load only if every half-width in evidence §4a at 1 000 per run is at most half its tolerance: e_ET ≤ 0.05, e_p95 ≤ 0.075, P(T ≤ d₀) ≤ 0.025. Otherwise that load keeps 2 000.
- **A2 (S3).** S3 holds only if the p99 half-width at 0.75 with 5 000 per run is at most 10 %. If not:
  - 0.75 stays at 10 000;
  - 0.85 and 0.92 take 10 000 per run, with eight seeds at 0.92 only;
  - the E3 total is then 218 000.
- **A3 (S4–S7).** These are the researcher's choice. Their numbers are reported in §5 and §6.

**Result of A1 and A2 on the evidence (planning world, not the frozen chain; evidence §0):**

| Rule | Largest half-width found | Bar | Outcome |
|---|---|---|---|
| A1, 0.20 | L1 e_p95 0.016; e_ET 0.015; P(T ≤ d₀) 0.003 | 0.075 / 0.05 / 0.025 | holds |
| A1, 0.40 | L1 e_p95 0.022; e_ET 0.015; P(T ≤ d₀) 0.016 | same | holds |
| A1, 0.60 | L1 e_p95 0.028; e_ET 0.017; P(T ≤ d₀) 0.016 | same | holds |
| A2, 0.75 | L1 e_p99 0.081 (SD estimated from 16 seeds, ±18 %: upper end about 0.096) | 0.10 | holds, near the bar |

So by A1 and A2 the chosen n stand.

Caveat. These are lower bounds for the real spread: the planning world has no host drift and a correct-by-construction M3 (evidence §5). The A2 margin is small. If the reviewer wants margin for that, A2's fallback costs **+2.0 h** (evidence §3).

## 4. Conflict check (brief Part 3)

The full table, with `path:line` for every rule, gate, test pin and code path, is in `docs/evidence/sample-size-planning-2026-12-04/outputs/conflict-check.md`.
- It was produced read-only at `adeebd1`.
- The four blocking findings were re-checked by reading the cited lines.
- Signed records that live only on `feature/paper1-pilot-rental1` (the post-pilot amendment log and the signed step-3 amendment) were read with `git show`.

**Blocking. Each needs text in this record before signature, and code after it:**

| # | Item | Conflict | What the record must decide |
|---|---|---|---|
| B1 | S2, S3 | Both go below the signed per-run floors (DR-4 R4.8; R4.6 addendum rules 1, 3, 6). The analysis code pins them: `analysis/main/uncertainty.py:26` (ordinary 2 000), `:50-54` (tail cells E3:0.75 and E3:0.92 at 10 000), both validated against any other value (`:290-299`, `:322-325`), and `analysis/main/evaluation_v4.py:128-137`. A run below the floor gives p99 `INSUFFICIENT_COMPLETIONS`, a blocking flag that turns even a FAIL into INCONCLUSIVE (`uncertainty.py:80-98`, `:940-971`). **So under S2/S3 as written, p99 at 0.20, 0.40, 0.60 and 0.75 is INCONCLUSIVE by construction, and no model can be "adequate" there** (DR-5: adequate means all four quantities PASS). That changes what Table 3 can conclude, not only its precision. The bootstrap sensitivity path (`uncertainty.py:1232-1236`) would also flag every metric at those loads. | Either (a) amend the floors: ordinary floor 1 000 at E3 0.20–0.60, and E3:0.75 out of `tail_cells` with floor 5 000. This is a threshold change in `analysis/main/`. Evidence: the p99 half-widths at 1 000 are at most 0.084 against the 0.20 tolerance (evidence `s11-planning-full.json`, cells 0.20–0.60), and at 0.75 / 5 000 at most 0.081. Or (b) keep the floors and declare before FINAL that the Table 3 verdict at 0.20–0.75 uses three quantities, with p99 descriptive. **Recommendation: (a).** With (b), adequacy at four of six loads could never be shown, while the planning evidence says the precision is there. |
| B2 | S4 | Addendum rule 2 and rule 7 (`2026-11-15-paper1-dr4-r46-allocation-addendum.md:36-39`, `:56-58`, `:87-88`): when the pilot 0.92 is `TAU_UNSTABLE`, as it is in pilot 2, R4.8b is not applied and both loads go back to six seeds. | Replace rule 2 for this case: eight seeds (11, 29, 47, 83, 89, 97 + reserve 103, 107) at 0.85 and 0.92, chosen by judgment on the planning evidence, not by the R4.8b projection. Activation of 103 and 107 under R4.3 is written here, before FINAL. Wording: q = 8, t₀.₉₇₅,₇ = 2.3646, sign-flip minimum p = 2/2⁸, Fig. 6 "eight runs". The assets have no runs for 103 and 107 yet; FINAL assets are rebuilt from the signed record anyway. |
| B3 | S7 | No signed record defines a 95 % interval for μ̂(16) or λ̂_cap. The G erratum says no standard error is to be invented for λ̂_cap. | Define: (i) the quantity, namely the pooled DEV μ̂(16) that L1 and L1-const use (DR-2 R2.5); M3 does not use μ̂(16), so S7 moves L1 and L1-const only; (ii) the form, a Wald interval μ̂(1 ± 1.96/√D₁₆), stated to ignore serial dependence and server noise; (iii) isotonic: re-applied after moving μ̂(16); (iv) the stationary λ_max is not recomputed. Labels `ROBUST` and `CAPACITY_SENSITIVE` are not verdicts. They go in the reproducibility package (A-1 unchanged) unless the researcher wants a Table 3 footnote mark, which would amend A-1. |
| B4 | S6 | Not runnable with today's code. `estimate` is refused after the freeze and in a campaign with FINAL runs (`src/paper1/nvidia_commands.py:5409-5445`). No stage scope or authorization exists for it. | Specify: a new post-FINAL stage, writing to its own path (never the opening qualification files), with its own signed authorization (B1 budget scope, ≥ 1.5× margin); the same rental, before pod release; seeds; and the reference (the DEV qualification λ̂_cap). A closing-versus-opening difference above 5 % is reported, never acted on, and FINAL is kept. No signed rule forbids TRAIN-pool runs after FINAL, provided no FINAL prompt is used and nothing is refitted. |

**Non-blocking. One sentence each in this record:**
- **S1.**
  - K01 alone gives D₁ = 1 600, exactly the R2.6 gate, so the margin comes from OPEN-DEV TRAIN completions at c = 1 (pilot 2: 26 of 226).
  - The K01 top-up size must be stated. Proposed: one TRAIN run of 800.
  - Removing SELECTION K01 takes the C_adm = 1 rows out of the M3-family CRPS selection and the R3.7 side check, if the DEV pipeline pools SELECTION rows across stages.
  - H1b (SCV₁) and G intervals rest on about 200 distinct prompts per mark, and both seeds serve the same prompts. H1b has no code yet.
- **S5.** The cost model in §6 assumes all four seeds at 2 500: +1.3 h over the signed 1 000, against +0.65 h for TRAIN only. μ̂ pools TRAIN only, so SELECTION K16 at 2 500 only adds C_adm = 16 rows to the M3 selection. **Open: the researcher's choice.**
- **Flags.** `TAU_UNSTABLE_AT_TOP_LOAD` and `P99_AT_TOP_LOAD_MAY_BE_INCONCLUSIVE` are written in this record. The sample-size tool emits the second only on the rule-2 split path, which S4 removes.
- **New figure at 0.92.** Reproducibility package (no A-1 change) unless the researcher amends A-1.
- **E6.** The E3 0.75 run at 5 000 still has 5 500 attempt rows, against the 2 200 E6 needs. One sentence of the E6 reuse note changes, from "at least 11 000" to "at least 5 500".
- **Code and test pins to change only after signature (guardrails 4 and 6):**
  - `src/paper1/nvidia_contract.py:1047-1055` (floors, constants 109 / 277 750), `:1102`, `:1134` (per-k targets and splits);
  - `analysis/preregistered/sample_size_open_loop.py:66-69`;
  - the configs `configs/nvidia-campaign-v4-{dev,main,final}.toml`;
  - the tests `tests/test_nvidia_contract_v4_rules.py:35-37, :57-76`, `tests/test_uniform_output_cap.py:49, :60`, `tests/test_nvidia_release_v4_campaigns.py:40`, `tests/analysis/test_v4_sample_size_and_gates.py` (the 10 333 × 6 pins), `tests/test_nvidia_v4_execution_gates.py:94-95`.

New totals: the main campaign has 111 runs and 322 678 completions in the contract count (115 runs and 329 472 completions with the four S6 runs); E3 has 40 runs and 213 328 completions.

## 5. Numbers for S4–S7 (researcher's choice; evidence §4c–§4e)

- **S4 (8 seeds × 10 333 at 0.85 and 0.92).** Half-widths with 8 seeds, schedule held fixed:

| Load | L1 e_p99 | M3-online e_p99 | M3-oracle e_p99 | L1 e_ET | M3-online e_ET |
|---|---|---|---|---|---|
| 0.85 | 0.107 | 0.061 | 0.005 | 0.018 | 0.012 |
| 0.92 | 0.195 | 0.076 | 0.005 | 0.044 | 0.029 |

  - With 6 seeds at 0.92: L1 0.245, M3-online 0.096. With (6, 20 000): L1 0.155, M3-online 0.078; that design costs +16.8 h and breaks the 220 000 cap.
  - The H2 contrast half-width at 0.85 is 0.044 with 8 seeds. In the planning world the effect is +0.035, so H2 would be rejected for lack of precision at 0.85. That is the asymmetry named in the R4.6 addendum §1. At 0.92 the interval excludes 0.
- **S5 (K16 2 500 per run).** About 4 000 completions at c = 16 in TRAIN (range 3 500–4 400), so the relative SE of μ̂(16) is about 1.6 % and the 95 % interval about ±3.1 %.
- **S6.** Four runs, about 1.2 h. Descriptive. See §4 for the rules it touches.
- **S7.** At ±3.1 % of μ(16), interpolated from evidence §4d:
  - at 0.92, e_ET moves by about −18 to +44 pp for L1 and −12 to +28 pp for M3-online, and e_p99 by about −19 to +42 pp, against tolerances of 10 and 20 pp;
  - at 0.85, the shift is about −12 to +13 pp.
  - So with S5 as chosen, **most 0.92 verdicts are expected to be labelled `CAPACITY_SENSITIVE`**, and some 0.85 verdicts too.
  - That is an honest label, not a defect of S7. It does say that the precision of μ̂(16), not the number of FINAL completions, limits what 0.92 can show.
  - If the researcher wants 0.92 verdicts that are not capacity-sensitive: a relative SE of about 1 % needs about 10 000 completions at c = 16 in TRAIN, about five TRAIN runs of 2 500 (three more than S5, about +1.7 h); about 0.5 % needs about 40 000. This is a choice, not part of this draft.

## 6. Time and cost (brief Part 6; evidence §3)

- One continuous rental on one host (R4.12), at 2.19 USD/h.
- Central: **121 h, about 266 USD**. Range 113–138 h, 247–303 USD.
- Split: setup to estimate 6.2 h; DEV collect 38.9 h; freeze wait 6 h (assumed); FINAL collect 68.9 h; exports 1.4 h.
- The advisor's estimate, about 122 h and 267 USD, agrees.

| Stage | Expected (h) | Proposed cap (h) | Cap (USD at 2.19) | Basis |
|---|---|---|---|---|
| qualify | 2.6 | 5.2 | 11.4 | 2 × pilot-2 actual |
| estimate | 2.65 | 5.3 | 11.6 | 2 × pilot-2 actual |
| DEV collect | 38.9 | 50.6 | 110.8 | 1.3 × expected (the open-loop part is fixed by schedule; the closed-loop part was modelled within 0.5 % on pilot 2) |
| FINAL collect | 68.9 | 89.6 | 196.2 | 1.3 × expected |
| whole rental | 121 | 160 | 350 | the sum of the caps above plus setup, freeze (12 h) and exports |

- The caps are proposals for the standing authorization, which is drafted only after this record is signed (brief).
- The estimator's ETA (`paper1ctl estimate`) understates closed-loop and sequential runs about 7.8× and ignores warm-up (evidence §2). Read against the proposed caps, it would pass a design that then overruns. **The caps must not be checked against that ETA alone.** Changing the estimator is code and is not part of this record.

## 7. M8 (repeatability of N) — keep or drop

**Proposal: keep.**

Why M8 was never computed:
- The asset slice manifest already holds `repeat_subset`. It has 100 prompts per (mark, split) cell, fewer at 4096 (TRAIN 26, SELECTION 29, FINAL 30) and at 2048 (69–84).
- Every run of a split serves those prompts, because each run starts each mark at the first position of the same slice cell.
- The Mac `post` reads the campaign's exported workload folder, and that folder has no slice manifest. So the report returned NOT_COMPUTED in both pilots.

What a repeat subset needs:
- No new runs and no new completions. S1 (about 200 per mark) and S2 (about 250 per mark) still give at least 100 draws per mark.
- A Category A fix: either the export copies `workloads/slice/slice-manifest.json`, or the report takes the slice manifest by path and verifies it against the campaign asset manifest's `slice_manifest_sha256`.

What M8 gives:
- It can then be computed offline now for pilots 1 and 2.
- It is the in-campaign measurement behind step-3 A5, that N moves with batch composition.
- Dropping it would need amendments to the signed DR-4 M8 and DR-3 R3.11.

Open: R3.11 also asks for differences "across loads". That needs a post-FINAL N-only report, which does not exist.

## 8. Open points for the reviewer and the researcher

1. **B1: amend the floors (recommended) or declare p99 descriptive at 0.20–0.75.** Without one of the two, S2/S3 make adequacy unreachable at four loads.
2. **S4 amount.** 8 × 10 333 leaves 6 672 completions under the cap; 8 × 10 750 reaches 220 000 (+1.5 h). Keep 10 333 or use the remainder?
3. **H2 at 0.85.**
   - In the planning world the half-width of the H2 contrast at 0.85 with eight seeds (0.044) exceeds the world's effect (+0.035). H2 is rejected when its interval contains 0, so this is the bias toward rejection that the R4.6 addendum §1 warned about.
   - Moving completions from 0.92 to 0.85 would trade it against H1.
   - Reported, not proposed.
4. **μ̂(16) precision against S7.** With S5, ±3.1 % of μ(16) moves the 0.92 errors by more than the tolerance, so most 0.92 verdicts will be `CAPACITY_SENSITIVE`. Five TRAIN K16 runs would give about 1 % relative SE (+1.7 h).
5. **S5 scope.** TRAIN only, or SELECTION too?
6. **S6.** Which seeds (1101/1102 again, or new)? Which reference?
7. **GPU-h ceiling.** The signed step-3 §E names a 110 GPU-h ceiling for run sizes. The modelled collect is 107.8 h (2 % below it); the whole rental is 121 h. Which one does the ceiling bound?
8. **A2 margin.** The S3 test passes at 0.081 against 0.10, but with a planning world that has no host drift (evidence §5). The A2 fallback costs +2.0 h.
9. **Not S11.** The evidence comes from a planning harness, not from the frozen chain, which does not exist yet (evidence §0). S11 is still a gate for DEV.
10. **Second physical copy of the pilot-2 data** (brief Part 1 item 2). Not made: no external disk was attached on 2026-12-04. The data and the backup were set read-only (`chmod -R a-w`) on 2026-12-04. The export SHA-256 to check on the copy is `a44144016f31d73c4becd4102ae214fb08d7e385c81f8ec750e772e4ec2acf7f`.

## 9. Sign-off

| Role | Name | Date | Words used |
|---|---|---|---|
| Reviewer | | | |
| Researcher | Nguyen Quang Tuan (quangtuanitmo18) | | |
