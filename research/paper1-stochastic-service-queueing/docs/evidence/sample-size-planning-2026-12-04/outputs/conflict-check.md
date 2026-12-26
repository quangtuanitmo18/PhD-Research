<!-- Produced 2026-12-04 by a read-only subagent of this session at adeebd1; verified by the main session at: analysis/main/uncertainty.py:26,50-54,80-98,940-971; r46-allocation-addendum.md rules 2 and 7 (lines 36-39, 56-58, 87-88). Other rows are as the subagent read them. -->
# Conflict check: reviewer's main-campaign design S1–S7 against signed v4 rules (read only)

- Worktree: `.worktrees/paper1-v4-run-limits/research/paper1-stochastic-service-queueing`, branch `feature/paper1-v4-run-limits` at `adeebd1`. Nothing was edited, created, committed or deleted in the repo.
- All paths are relative to the Paper 1 directory. `R1:` means `git show feature/paper1-pilot-rental1:research/paper1-stochastic-service-queueing/<path>` (these files are not on this branch):
  - the post-pilot amendment log `docs/decisions/2026-11-25-paper1-v4-post-pilot-amendment-log.md`;
  - the SIGNED step-3 amendment `docs/decisions/2026-11-25-paper1-v4-uniform-output-cap-amendment-draft.md` (log entry 10). It sets M* = 1 024 and λ̂_cap := μ̂(16) from closed-loop qualification.
- No prompt text was read. Grep excluded `release-assets-v2` and `*.jsonl`. For the asset tree, only manifest keys, seed ids and repeat-subset sizes were printed.
- Tags: **[read]** = verified by reading a file or the output of a read-only command. **[inf]** = inferred, not verified.

## Context that changes the reading of several items

- **[read]** The pilot-2 0.92 long run is flagged `TAU_UNSTABLE` (τ̂ 86.5, n_eff 32). The 0.75 run is stable (τ̂ 2.77) (`docs/evidence/pilot2-rental-2026-12-04/README.md:42-45`). So rule 2 of the signed R4.6 addendum is the rule that applies to the 0.85 and 0.92 loads today.
- **[read]** Under the signed rules, the E3 outcome given that flag is:

  | Load | Per run | Seeds |
  |---|---|---|
  | 0.20, 0.40, 0.60 | 2 000 | 6 |
  | 0.75 | 10 000 | 6 |
  | 0.85 | 10 333 | 6 |
  | 0.92 | 10 333 | 6 |

  This assumes R4.8 lands on the floors. The sizes come from `2026-11-15-paper1-dr4-r46-allocation-addendum.md:36-39`, `:83-84` and are implemented in `analysis/preregistered/sample_size_open_loop.py:299-304`.
- **[read]** The signed step-3 amendment already names the cut candidates: "k = 1 needs at least 800 per TRAIN run; candidates for cuts: CL-MIX1 k = 1 and E3 loads 0.20–0.60; what is freed goes to ρ 0.85 and 0.92" (`R1:docs/decisions/2026-11-25-paper1-v4-uniform-output-cap-amendment-draft.md:111-114`).
  - S1 and S2 are therefore anticipated by a signed record.
  - S3 (0.75) and S4 (eight seeds while `TAU_UNSTABLE`) are not.
- **[read]** No DEV or FINAL data exist. Only pilot 1 and pilot 2 exist (TRAIN seed 11 and SELECTION seed 47). DR-4 R4.11 says the sample-size record is signed after the pilot and before DEV (`docs/decisions/2026-11-14-paper1-dr4-campaign-v4.md:202-203`), so the timing for a Category B change is still open.
- **[read]** Every run of a split starts each mark at the first position of the same slice cell. The selector has `pointers.get(target, 0)` per run (`src/paper1/nvidia_workload.py:3660-3672`), and the R3.11 note says the same (`docs/decisions/2026-11-15-paper1-dr3-r311-repeat-subset-note.md:26-28`).
  - So the seeds of one split serve the **same prompts** per mark. They differ only in mark interleaving and arrival times.
  - This matters for S1 (distinct prompts at k = 1) and for M8.

Totals under S1–S5 (computed from the contract table `src/paper1/nvidia_contract.py:1099-1149` and the reviewer's numbers) **[read+arithmetic]**:

| Stage | Signed (after A4) | With S1–S5 |
|---|---|---|
| CL-MIX1 7B | 24 runs / 28 000 | 22 runs / 27 600 (K01 2×800; K02–K12 4×1 000; K16 4×2 500) |
| E3 | 36 runs / 168 000 provisional (rule 2 outcome 6×(3×2 000 + 10 000 + 2×10 333) = 219 996) | 40 runs / 213 328 (18 000 + 30 000 + 165 328) |
| Main campaign | 109 runs / 277 750 | 111 runs / 322 678 |
| FINAL | 204 000 | 249 328 |
| DEV config | 43 runs / 59 750 | 41 runs / 59 350 |
| S6 closing checks | — | 4 qualification runs, each with D16 ≥ 1 600 (outside the run table, like E0 and CAP-QUAL) |

Rough GPU time **[inf]**. Basis: pilot-2 μ̂(16) = 1.525 rps used as λ̂_cap, and E[S₀] = G/λ̂_cap ≈ 7.5 s. Warm-up and drain are excluded, and none of this is measured.

- S1 saves about 13 h (16.6 h → 3.3 h).
- S5 adds about 1 h.
- S2–S4 save about 9 h net on E3 (60 h → 51 h): the lower loads save 17 h and the two top loads add 8.5 h.
- S6 adds about 1–1.5 h plus warm-up and drain.

---

## S1. CL-MIX1 K01 (7B): 4 seeds × 2 000 → TRAIN seeds 11, 29 × 800; SELECTION K01 removed

| Rule / gate / pin / code | path:line | What it says | Conflict? | What must change |
|---|---|---|---|---|
| DR-4 §1 table, CL-MIX1 row | `docs/decisions/2026-11-14-paper1-dr4-campaign-v4.md:38`, `:45-50` | k = 1: 2 000/run; seeds 11, 29 TRAIN and 47, 61 SELECTION; 24 runs / 28 000 | needs amendment | Amendment restating the row: K01 TRAIN-only, 800/run, 22 runs / 27 600 |
| DR-2 R2.6 precision gate, CL levels | `docs/decisions/2026-11-14-paper1-dr2-model-set.md:77-86`; `analysis/main/service_rate.py:27` (`MIN_COMPLETIONS_CL_LEVEL = 1600`) | D_c ≥ 1 600 at k ∈ {1, 2, 4, 8, 12, 16}, pooled over TRAIN CL-MIX1 and OPEN-DEV (R2.5 `:73-75`) | none formally, **zero margin from K01 alone** | 2 × 800 = 1 600 exactly. Any failed or timed-out K01 request drops K01 below 1 600, and the gate then depends on OPEN-DEV TRAIN deaths at c = 1. Pilot 2: pooled D_1 = 226, of which K01 gave ≤ 200, so OPEN-DEV gave ≥ 26 from 600 completions [read, PILOT diagnostics `~/paper1-results/nvidia-campaign-v4-pilot-pilot2/diagnostics-001.json`]. At DEV size that projects to about +100–200 [inf]. State the margin in the record |
| DR-4 §5 μ̂ top-up | `dr4-campaign-v4.md:125`, `:130` | A failing c gets one more TRAIN seed of the nearest CL-MIX1 k | needs amendment (detail) | The top-up run size at K01 is undefined under S1 (800 or 2 000?). State it before DEV |
| Signed step-3 §E gate | `R1:…uniform-output-cap-amendment-draft.md:111-113` | "1 600 per closed-loop level, so k = 1 needs at least 800 per TRAIN run" | none | S1 matches it |
| DR-4 R4.2 (k = 1 declared SEQUENTIAL) | `dr4-campaign-v4.md:71-75`; `src/paper1/nvidia_contract.py:1133-1137` | k = 1 cell has arrival mode SEQUENTIAL so the S₀ filter applies | none | Unchanged; only target and splits change |
| S₀ fit minimum rows | `analysis/main/service_model.py:196` (`min_rows` 200), `:2705-2706` (TRAIN only), `:2717-2726` (SEQUENTIAL), `:2728-2742` (C_adm = 1, Q_adm = 0), `:2786-2797` (per-mode check) | ≥ 200 NATURAL_EOS and ≥ 200 FIXED_LENGTH TRAIN rows | none | 1 600 NATURAL_EOS against 200. FIXED comes from E1-min (1 750). SELECTION K01 never entered S₀ |
| DR-1 H1b (SCV₁) | `docs/decisions/2026-11-14-paper1-dr1-scope-questions-hypotheses.md:81` | 95 % interval of SCV₁ from TRAIN CL-MIX1 k = 1, seeds 11, 29, request bootstrap | none formally; precision drops | Rows 4 000 → 1 600. Distinct prompts per mark drop from about 500 (4096 mark: about 258) to about 200 [inf]: both seeds serve the same first positions. A request bootstrap treats repeats as independent, so the interval is already optimistic and S1 widens the true one about 1.6×. More likely "not applicable" (interval contains 1). **SCV₁ / H1b has no code yet** (grep `scv\|h1b` in `analysis/` finds only `service_model.py:189`, a property) — needs code |
| DR-2 R5.1–R5.2 and G erratum | `dr2-model-set.md:176-182`; `docs/decisions/2026-11-16-paper1-dr2-r52-g-interval-erratum.md:24-33`; `analysis/preregistered/diagnostics_v4.py:52-53`, `:138-194` | E[S₀] from CL-MIX1 K01 TRAIN; t interval with SE ¼·√(Σ s_m²/n_m) | none formally | n_m about 1 000 → 400 per mark. The interval width scales about 1/√(distinct prompts), not 1/√n_m [inf]. Pilot 2 gave G 11.38 [10.64, 12.11] from 220 rows (README `:41`); 1 600 rows is ample for the stated rule |
| DR-3 R3.12 distinct-prompt gate, as coded | `docs/decisions/2026-11-14-paper1-dr3-workload-label-free-mix1.md:107-108`; `analysis/preregistered/coverage_gates_v4.py:35-44` | ≥ 200 distinct prompt ids per mark over all TRAIN rows | none [inf] | OPEN-DEV TRAIN at 2 000/run (about 500 per mark) still covers every cell, including 4096 (about 258 TRAIN prompts) |
| DR-3 R3.8 hazard support | `dr3-…:81-83`; `coverage_gates_v4.py:24-25` | ≥ 50 cap hits and ≥ 50 natural stops per mark on TRAIN NATURAL_EOS rows (all TRAIN stages pooled) | none | OPEN-DEV and other CL levels dominate |
| WP5 C_adm coverage | `dr4-campaign-v4.md:124`; `coverage_gates_v4.py:47-58` | ≥ 100 TRAIN rows per C_adm level | none | 1 600 rows at C_adm = 1 |
| Uses of SELECTION K01 | DR-1 H3 `dr1-…:92-94` (seeds 47, 61, 79 = OPEN-DEV); DR-2 R4.4(1) `dr2-…:153-154` (OPEN-DEV SELECTION rows); DR-5 §8 WP5 G5 `dr5-…:145-147` (47, 61, 79); DR-3 R3.7 `dr3-…:73-79`; DR-2 R4.3 "chosen by CRPS on SELECTION" `dr2-…:144-146` | No signed rule names CL-MIX1 SELECTION K01 as an input. Rules that use SELECTION either pin OPEN-DEV or say "SELECTION" without a stage | needs amendment (one sentence) | **[inf]** If the DEV pipeline pools all SELECTION NATURAL_EOS rows (no stage filter found in `analysis/main/`), S1 removes the C_adm = 1 rows from the M3-family CRPS comparison (D8) and from the R3.7 side check. That changes the selection data set. State it in the record |
| R3.11 repeat subset served by every run | `dr3-r311-repeat-subset-note.md:43-45`; test `tests/test_nvidia_workload_v4.py:329-343` | every MIX run draws each mark ≥ 100 times | none [inf] | 800/run gives about 200 per mark. Re-run the test on the new plans |
| Contract cell table | `src/paper1/nvidia_contract.py:1102` (`cl_splits` shared by all k), `:1134` (`target = 2_000 if k == 1 …`) | code reproduces the signed table; configs must match exactly (`:1288-1291`) | **needs code** (guardrail 4) | Per-k splits and targets; constants `V4_MAIN_RUNS` / `V4_MAIN_COMPLETIONS` `:1054-1055`; check `:1299-1304` (its message still says "278 000") |
| Configs | `configs/nvidia-campaign-v4-main.toml:146`, `:224` (K01 cells); dev config likewise | K01 seed_splits and target | needs config | Rewrite dev and main |
| Test pins | `tests/test_nvidia_contract_v4_rules.py:35-37` (dev 43/59 750, main 109/277 750), `:57-60` (CL-MIX1 24 / 28 000), `:69-72` (K01 target 2 000); `tests/test_uniform_output_cap.py:49`, `:60`; `tests/test_nvidia_release_v4_campaigns.py:40` (109) | pinned counts | needs code (tests follow the signed record; guardrail 6) | Change only after signature, citing the new record |

## S2. E3 loads 0.20, 0.40, 0.60: 6 × 2 000 → 6 × 1 000

| Rule / gate / pin / code | path:line | What it says | Conflict? | What must change |
|---|---|---|---|---|
| DR-4 R4.8 floor | `dr4-campaign-v4.md:147-150` | n never below the floor: 2 000 outside the tail cells | **blocks** (signed) | Amendment lowering the ordinary floor for these loads, or an explicit exception |
| R4.6 addendum rules 1, 3, 6 | `2026-11-15-paper1-dr4-r46-allocation-addendum.md:33-35`, `:40-42`, `:47-54` | lower loads go "to their floors (2 000)"; "floors total 168 000" | **blocks** | Amendment; the floor arithmetic changes |
| Analysis floor (bootstrap path) | `analysis/main/uncertainty.py:26` (`DEFAULT_ORDINARY_MIN_COMPLETIONS = 2000`), `:322-325` (validation refuses any other value), `:1232-1236` (any run < 2 000 → `INSUFFICIENT_COMPLETIONS` on **every** metric) | ordinary floor, pinned | needs code + Category B (threshold) | Under S2 the DR-5 §5 bootstrap sensitivity flags mean, p95, p99 and deadline at 0.20–0.60. It is reported, not used (`dr5-…:104-106`), but it will disagree with every primary verdict there |
| Primary path p99 floor | `analysis/main/evaluation_v4.py:128-137` (`p99_completion_floor` → 2 000), `:178-181` | p99 with any run < floor → `INSUFFICIENT_COMPLETIONS` | **blocks Table 3 meaning** | This flag is blocking even when the interval lies outside the tolerance (`analysis/main/uncertainty.py:944-971`, `classify_interval`: blocking flag → INCONCLUSIVE; the D6-A2 FAIL exemption covers only `DEGENERATE_UNCERTAINTY`). So **p99 at 0.20–0.60 is INCONCLUSIVE by construction**. "Adequate at a load" needs all four quantities PASS (`dr5-…:85-86`), so **full adequacy at 0.20–0.60 becomes impossible by design**. Either amend the floor (Category B), or pre-declare that the Table 3 verdict at these loads is formed from three quantities with p99 descriptive |
| Table 3 / A-1 | `docs/decisions/2026-11-14-paper1-a1-headline-display-items-addendum.md:28`, `:36-41`; headline record `2026-11-13-paper1-headline-display-items.md:122-125` (p95 never promoted to replace p99) | 6 loads × p99 and P(T ≤ d₀) with verdict from all four | needs amendment | Declare before FINAL that the p99 cells at 0.20–0.60 are INCONCLUSIVE by design; it cannot be fixed later by swapping to p95 |
| H4 (E[T] at ≤ 0.75) | `dr1-…:84`; DR-5 R5.7 `dr5-…:123-124` | paired Δ_r of \|e_ET\| over 6 runs, at 3 of 4 loads | none formally | No floor on mean in the primary path (`evaluation_v4.py:183-187` checks censoring only). The per-run mean is noisier at 1 000, so the paired interval is wider and H4 more likely undecided [inf; at τ̂ 2.77 the effect is small] |
| H1 (E[T] PASS at ≤ 0.75) | `dr1-…:80` | E[T] verdicts at 0.20–0.75 | none formally | Same precision remark |
| Deadline / R(t₀) / λ_max | DR-5 R5.6 `dr5-…:112-119`; R5.8 `:129-135` | d₀ from DEADLINE-CAL; λ_max needs P(T ≤ d₀) PASS | none | No floor on the deadline metric in the primary path; d₀ is unaffected |
| R4.7 τ̂ source | `dr4-…:143-145` | 0.20–0.60 take τ̂ from pilot 0.75 (stable, 2.77) | none | S2 overrides the R4.8 projection; the record must say the projection is reported and not used |
| Contract floors | `src/paper1/nvidia_contract.py:1047-1049` (`V4_E3_FLOORS`), `:1268-1273` | a SIGNED E3 target below the floor is refused | **needs code** | `V4_E3_FLOORS` and `load_signed_e3_sizes` (`:1307-1325`) |
| Sample-size tool | `analysis/preregistered/sample_size_open_loop.py:66-68`, `:186-203` | `FLOOR_OTHER = 2000`, R4.8 raises to the floor | needs code | Change, or bypass it with a record that states the sizes |
| Tests | `tests/analysis/test_v4_sample_size_and_gates.py:93-95`, `:376`; `tests/test_nvidia_contract_v4_rules.py:159-160`, `:187-209`; `tests/test_nvidia_v4_execution_gates.py:94-95` | floors, 6 seeds, cap | needs code after signature | — |

## S3. E3 load 0.75: 6 × 10 000 → 6 × 5 000

| Rule / gate / pin / code | path:line | What it says | Conflict? | What must change |
|---|---|---|---|---|
| DR-4 R4.8 tail floor | `dr4-…:147-150` | 10 000 per run in the tail cells 0.75 and 0.92 | **blocks** | Amendment; S3 is not among the cut candidates of signed step-3 §E (`R1:…:113`) |
| Tail policy in code | `analysis/main/uncertainty.py:50-54` (`tail_cells ("E3:0.75","E3:0.92","E4")`, `min_completions_per_run 10000`), `:290-299` (validation refuses any change), `:1385-1390` | p99 in a tail cell with a run < 10 000 → `INSUFFICIENT_COMPLETIONS` | **blocks** (Category B threshold + guardrail 4) | p99 at 0.75 becomes INCONCLUSIVE by construction, and full adequacy at 0.75 becomes impossible (same mechanism as S2). Either remove 0.75 from `tail_cells` (signed policy) or pre-declare it |
| Primary path | `evaluation_v4.py:128-137` | floor 10 000 for `E3:0.75` | as above | — |
| Addendum rules 1 and 6(ii) | `r46-allocation-addendum.md:33-35`, `:47-49` | 0.75 "held at its floor (10 000)" | **blocks** | Amendment |
| Table 3 p99 at 0.75; H1 | A-1 `:28`; `dr1-…:80` | H1 uses E[T] at 0.75 (not p99) | none for H1 | Table 3 p99 at 0.75 INCONCLUSIVE by design; declare it |
| E6 contrast (first 2 000 by arrival index) | `dr4-…:186-191`; `docs/decisions/2026-11-15-paper1-dr4-e6-request-reuse-note.md:23`, `:32-34`, `:41-45`; `src/paper1/nvidia_workload.py` `request_sequence_sources` (refuses a source with fewer attempts than the run) | E6 (attempt budget 2 200) reuses the E3 0.75 sequence; note says "E3 run at 0.75 has at least 11 000 attempt rows" | none | 5 000 → 5 500 attempts ≥ 2 200. The note's factual sentence becomes "at least 5 500". The builder test (first rows independent of the budget) still applies |
| Contract / tool / tests | `nvidia_contract.py:1047-1049`; `sample_size_open_loop.py:66-67` (`TAIL_LOADS (0.75, 0.92)`, `FLOOR_TAIL 10000`) | — | needs code | — |
| DR-4 §5 "tail near saturation" | `dr4-…:128` | p99 half-width ≤ 10 % or declared before FINAL | needs declaration | Declare that 0.75 is no longer a tail cell for sizing |

## S4. E3 0.85 and 0.92: 6 × 10 333 (rule 2) → 8 seeds (reserve 103, 107) × 10 333

| Rule / gate / pin / code | path:line | What it says | Conflict? | What must change |
|---|---|---|---|---|
| Addendum rule 2 | `r46-allocation-addendum.md:36-39` | if pilot 0.92 is `TAU_UNSTABLE`: split equally, **R4.8b not applied** at 0.85 and 0.92 | **blocks** (the flag fired in pilot 2) | Amendment replacing rule 2 for this case |
| Addendum rule 7 and §3 | `:56-58`; `:87-88` ("a flagged pilot 0.92 always splits, so rule 7 does not apply") | a split returns both loads to six seeds | **blocks** | Amendment |
| Batch note rule 4 | `2026-11-15-paper1-dr4-r46-batch-length-note.md:36-39` | flagged 0.92 receives the remainder (as amended by the addendum) | needs amendment | — |
| DR-4 R4.3 reserve seeds | `dr4-…:79-85` | 103, 107 only at E3 0.85/0.92, only if the sample-size record activates them, never after FINAL numbers | none | Activation must be in the signed record before FINAL. S4 also skips the R4.8b projection test (`dr4-…:152-157`), so the record must say the choice is a judgment, as A2 did for M* |
| Reserve seeds in config and contract | `configs/nvidia-campaign-v4-final.toml:9`; `nvidia_contract.py:1043-1044`, `:1258-1266` (only RHO085/RHO092, both together), `:1283` (cap counts actual seeds); `load_signed_e3_sizes` `:1307-1325` (`seeds_by_cell`) | supported | none in the contract | Sizes record with `seeds_by_cell` 8 at RHO085/RHO092 |
| Reserve seeds in the assets | `environment/nvidia/release-assets-v2/workloads/campaign.json` (keys only): `reserve_seeds [103, 107]`, `final_sample_size PROVISIONAL`, E3 cells list seeds 11, 29, 47, 83, 89, 97 only | no inventory exists for seeds 103/107 [read] | needs asset rebuild | Assets are built per run from the config (`manifest.json` keys `run_inventory_sha256`, `request_sequence_sources`); FINAL must rebuild anyway from the signed record (`require_final_executable`, `nvidia_contract.py` after `:1325`) |
| Sample-size tool | `sample_size_open_loop.py:69` (`FINAL_SEEDS = 6`), `:261-267`, `:288-292` | under the top-load flag it always splits and resets to 6 seeds | needs code (or the record overrides the tool) | — |
| DR-5 per-seed t interval | `dr5-…:66-69` ("FINAL: q = 6, t₀.₉₇₅,₅"); `analysis/main/uncertainty.py:1063-1113` (generic q), `:34` (`FINAL_RUNS_PER_CELL = 6`, only q < 6 flags) | formula is general in q | none in code; wording | State q = 8, t₀.₉₇₅,₇ = 2.364624 at 0.85/0.92 |
| DR-5 §5 sign-flip | `dr5-…:107-108` ("six per-run errors … 2/2⁶"); `evaluation_v4.py:319-331` (generic) | — | wording | With 8 runs at 0.85/0.92 the minimum p is 2/2⁸ |
| H2, H1b at 0.85/0.92 | `dr1-…:81-82`; `dr5-…:121-125` | paired over the runs | none | More runs; fine |
| A-1 Рис. 6 | `a1-…:53` | "CDFs pooled over the six FINAL runs at 0.92" | wording | Eight |
| Cap R4.9 / contract | `dr4-…:159`; `nvidia_contract.py:1045`, `:1283` | E3 ≤ 220 000 | none | 213 328 |
| Allocation choice | arithmetic [read] | — | open question | With S2+S3 freeing 8 000 per seed, the signed rule-2 split would give 6 × 14 333 at both loads (total 219 996). S4 gives 8 × 10 333 and leaves 6 672 unused; 8 × 10 750 would reach 220 000. By the R4.8b factor t/√s, 8 seeds are about 20 % narrower at fixed n, and still about 6 % narrower than 6 × 14 333 if the run SE scales with 1/√n [inf] |
| Tests | `tests/analysis/test_v4_sample_size_and_gates.py:93`, `:114-136`, `:234-243`, `:349-355` (10 333 at 6 seeds); `tests/test_nvidia_v4_execution_gates.py:94-95` | pins | needs code after signature | — |

## S5. CL-MIX1 K16 (7B): 1 000 → 2 500 per run

| Rule / gate / pin / code | path:line | What it says | Conflict? | What must change |
|---|---|---|---|---|
| DR-4 §1 CL-MIX1 row | `dr4-…:38` | other k 1 000/run | needs amendment | — |
| DR-2 R2.6 at c = 16 | `dr2-…:77-86` | D_16 ≥ 1 600 | none | The signed design already passes (2 000 TRAIN K16 plus OPEN-DEV 0.92). Pilot 2: D_16 306 from 200 K16 plus OPEN-DEV [read, PILOT]. S5 buys precision (rel SE 1/√5 000 ≈ 1.4 % against 2.2 %), which feeds S7 and R2.7 |
| DR-4 §5 C_adm coverage (n_min 100) | `dr4-…:124`; `coverage_gates_v4.py:47-58` | — | none | More rows at C_adm = 16 |
| DR-4 §5 μ̂ top-up | `dr4-…:125` | top-up to the nearest k | none | — |
| R2.7 capacity consistency | `dr2-…:88-89`; step-3 B2 `R1:…:64-65` | \|μ̂(16) − λ̂_cap\| ≤ 10 % | none | — |
| Scope ambiguity | — | — | open question | Is S5 meant for all 4 seeds (+6 000) or TRAIN only (+3 000)? μ̂ pools TRAIN only (R2.5 `dr2-…:73-75`). SELECTION K16 at 2 500 buys only SELECTION rows at C_adm = 16 for the M3 CRPS selection |
| Contract / configs / tests | `nvidia_contract.py:1134`; `configs/nvidia-campaign-v4-main.toml:211`, `:276`; `tests/test_nvidia_contract_v4_rules.py:73-76` (K16 seed 61 target 1 000), `:57-60` | — | needs code | — |
| Warm-up timeout T-b | `docs/decisions/2026-11-25-paper1-v4-run-limits-and-continue-rule.md:61-68`; `tests/test_nvidia_warmup_timeouts.py:157` | per-cell warm-up timeout | none | Warm-up is not changed by the run length |

## S6. Closing capacity check: two closed-loop k = 16 replicates per model after its last FINAL run (estimate protocol, TRAIN pool, descriptive, never used to refit)

| Rule / gate / pin / code | path:line | What it says | Conflict? | What must change |
|---|---|---|---|---|
| B2 capacity qualification | `R1:…uniform-output-cap-amendment-draft.md:49-65`; `src/paper1/nvidia_capacity_qualification.py:1-33`, `:44-52` (seeds 1101, 1102; agreement 5 %; resize 3 %) | λ̂_cap := μ̂(16) on the TRAIN CAP-CAL pool, mark-balanced, ≥ 1 600 | none in method | S6 reuses the protocol. **Open:** which seeds. Reusing 1101/1102 replays the opening order (paired drift reading); new seeds give independent draws |
| Where CAP-QUAL runs | `src/paper1/nvidia_commands.py:5409-5419` (`v4_estimate_refusal`: refused once `scenario-freeze.json` exists), `:5422-5445` (`v4_estimate_models`: refused in any campaign with FINAL runs); `src/paper1/nvidia_evidence.py:148-151` (stage scopes qualify/estimate/main) | estimate cannot run after freeze or in a FINAL campaign | **needs code** (guardrail 4) | A new post-FINAL command or stage writing to a new path (never the qualification files), with its own stage scope and ledger entries |
| Config | `configs/nvidia-campaign-v4-final.toml:74-76`, `configs/nvidia-campaign-v4-main.toml:74-76` (`replicates = 1`, 1 600); `nvidia_contract.py:216-231` (`replicates ∈ {1, 2}`) | one replicate in DEV and FINAL | needs config/schema | New table or field for the closing check |
| Budget scope B1 | `docs/decisions/2026-11-23-paper1-v4-budget-scope-note.md:59-73` | each authorization's cap counts its own time | needs authorization | The closing stage needs its own signed authorization with ≥ 1.5× margin (run-limits L8 `run-limits…:135-140`). The L6 feasibility report must list it (`:115-125`) |
| Run-limits classes | `run-limits…:32-46` | every new limit gets a class | needs record line | Class C for its time cap; class A for its D16 target |
| FINAL isolation | DR-4 §11 `dr4-…:260` ("FINAL opened once; no FINAL top-up"); DR-1 `dr1-…:131-132` (never change a Paper 1 model after FINAL) | no signed rule forbids TRAIN-pool runs after FINAL [read] | none if descriptive | The record must say: no FINAL prompt, no refit, and no effect on any verdict of record |
| R4.12 host identity | `dr4-…:205-213`; B2 `R1:…:65` | the 5 % λ̂_cap test applies before FINAL on a host change | needs statement | Say what a closing-versus-opening difference above 5 % means: reported only, FINAL kept. Name the reference: DEV qualification μ̂(16) or DEV CL-MIX1 μ̂(16) |
| Rental plan | B3 `R1:…:83` (FINAL = one continuous rental on one host) | — | none | The closing check must run in the same rental, before pod release |
| Measurement report / diagnostics | `analysis/preregistered/diagnostics_v4.py:76-80` reads `capacity-<model>.json` | — | needs code | A separate reader for the closing files so the opening λ̂_cap is never overwritten |

## S7. Sensitivity: verdicts at 0.85 and 0.92 recomputed with μ̂(16) at both ends of its 95 % interval and with the closing capacity; labelled robust or capacity-sensitive; primary verdict unchanged

| Rule / gate / pin / code | path:line | What it says | Conflict? | What must change |
|---|---|---|---|---|
| DR-5 §4–§5 | `dr5-…:80-89`, `:98-108` | verdicts come from §3 only; sensitivity (bootstrap, sign-flip) is reported, never used; never re-label after the numbers | none in principle | The new sensitivity must be pre-registered before FINAL, as step-3 C3 did before DEV (`R1:…:94-96`). The labels "robust" / "capacity-sensitive" are new vocabulary and must not appear as a verdict |
| DR-5 §7 / A-1 | `dr5-…:139-141`; `a1-…:28`, `:59-61` | only Table 3 and H1–H4 are tests; the repro package holds sensitivity results | needs amendment if shown in Table 3 | Choose: a Table 3 footnote mark (changes a signed display item) or the repro package (no change) |
| Interval of μ̂(16) | DR-2 R2.6 `dr2-…:77-86` and `analysis/main/service_rate.py:307` (`rel_se = 1/√D_c`, no interval); G erratum `2026-11-16-paper1-dr2-r52-g-interval-erratum.md:17-20`, `:3-7` ("do not invent a standard error for lambda_cap"); B1 `R1:…:45` ("consistency interval, not a confidence interval"); B2 `R1:…:53` (precision ±2 % simulated; server noise not modelled, lower bounds); `diagnostics_v4.py:187-194` ("lambda_cap_hat has no standard error") | **no signed record defines a 95 % interval for μ̂(16) or λ̂_cap** [read] | **needs amendment** | Define: (a) which μ̂(16) — the DEV pooled μ̂(K) that L1 and L1-const use (R2.5), or the qualification λ̂_cap that sets λ; (b) the form (Wald μ̂(1 ± 1.96/√D), log-scale, or exact χ² for an exponential rate); (c) that it ignores serial dependence and server noise (replicates may differ by up to 5 %, more than 1.96/√1 600 ≈ 4.9 %) |
| Which models move | DR-2 L1 / L1-const `dr2-…:102-110` (μ_n = μ̂(min(n, K))); M3 kernel `dr2-…:143-146` | only L1 and L1-const depend on μ̂(16); M3 does not, unless λ̂_cap enters through ρ_nom (R4.4 ln ρ_nom is a design label) | needs statement | Say S7 applies to L1 and L1-const; M3 is unchanged by construction or excluded |
| R2.8 isotonic, R2.9 | `dr2-…:91-98` | monotone μ̂; c = K failure → not qualified | needs statement | Moving μ̂(16) alone can break monotonicity (lower end below μ̂(12)): re-apply isotonic or not? Stationary stability λ < μ̂(K) may fail at 0.92 at the lower end; verdicts use finite-window simulation (`dr2-…:200-203` R6.1), so say the stationary λ_max is not recomputed |
| Closing capacity in S7 | S6 above | post-FINAL quantity used in a post-FINAL re-evaluation | none if pre-declared and descriptive | It must be declared before FINAL; it never changes a verdict or a model |
| Cost / code | R6.1 200 replications (`dr2-…:200-203`); CRPS runtime record `2026-11-13-paper1-crps-runtime.md` | 3 extra simulations × 2 models × 2 loads × 8 runs | needs code (analysis layer, not `analysis/main` if done as a wrapper [inf]) | — |

## Flags `TAU_UNSTABLE_AT_TOP_LOAD`, `P99_AT_TOP_LOAD_MAY_BE_INCONCLUSIVE`, and the 0.92 figure

| Rule / gate / pin / code | path:line | What it says | Conflict? | What must change |
|---|---|---|---|---|
| Flags in the tool | `analysis/preregistered/sample_size_open_loop.py:297` (`P99_AT_TOP_LOAD_MAY_BE_INCONCLUSIVE`, emitted only inside `split()`), `:301` (`TAU_UNSTABLE_AT_TOP_LOAD`) | the tool emits them under rule 2 | needs code or record | Under S4 there is no split, so the tool's path and the reviewer's sizes diverge. The flags must be written into the signed sample-size record (batch note §6 `…batch-length-note.md:85-86`), not left to the tool |
| Declaration duty | DR-4 R4.9(a) `dr4-…:159-164` (replaced by addendum rule 6 `r46-allocation-addendum.md:67`); batch note rule 4 `:36-39`; DR-4 §5 `dr4-…:128` | "declared before FINAL that p99 at 0.92 may come out INCONCLUSIVE" | none | Consistent; declare in the record. Also declare the by-design INCONCLUSIVE p99 at 0.20–0.75 (S2, S3) |
| New figure: windowed mean waiting time at 0.92, measured against each model on the same schedule | A-1 list `a1-…:20-32` (6 figures, 4 tables); headline record `2026-11-13-…:30`; 8-page fallback `a1-…:74` | the main-text display set is signed | **needs amendment** if main text; none if repro package (`a1-…:59-61`) | Also needs code: per-window W from the simulated replications and the measured rows (FINAL rows, descriptive). Page budget 8–12 pages (AGENTS.md). Рис. 6 text "six runs" → eight |

## M8 (N repeatability, DR-3 R3.11)

| Item | path:line | What it says / found | Conflict? | What must change |
|---|---|---|---|---|
| Signed rule | `dr4-…:113`; `dr3-…:99-104`; `dr3-r311-repeat-subset-note.md:23-28`, `:41-49` | repeat subset = first K = min(⌈0.10·n⌉, 100) prompts per (L, split) cell, in the slice manifest; reported, no gate | none | — |
| Assets | `environment/nvidia/release-assets-v2/workloads/slice/slice-manifest.json` (keys only) [read] | Has `repeat_subset` and `repeat_rule` (`FIRST_K_IN_SEEDED_ORDER_K_MIN_CEIL_SHARE_N_CAP`). Sizes: 100 per cell, except 4096: TRAIN 26, SELECTION 29, FINAL 30; 2048: 69–84; 1024 WARMUP 32. Listed in the asset `manifest.json` `files`, bound by `slice_bindings.slice_manifest_sha256` | none | The assets are already complete |
| Code | `analysis/preregistered/measurement_report_v4.py:246-276` (`_m8`), `analysis/preregistered/measurement_checks_v4.py:205-244` (`m8_n_repeatability`) | Reads `<asset_root>/workloads/slice/slice-manifest.json`; groups by (model, split); compares the first-occurrence N per repeat prompt across runs | needs code (Category A) | — |
| Why never computed | Mac post uses `--asset-root "$R/extract/workload"` (`docs/evidence/t9-2k-dryrun-2026-11-30/scripts/t9-mac.sh:105`); pilot-2 extract `~/paper1-results/nvidia-campaign-v4-pilot-pilot2/analysis-extract-001/workload/` holds only `manifest.json` and `workloads/{measurement-closed-inventory, measurement-open-skeleton}.jsonl` [read: names only] | The campaign's exported workload tree has no slice manifest, so the report returns NOT_COMPUTED (pilot 1 `R1:docs/evidence/pilot-v4-rental1-analysis-2026-11-25/reports/measurement_report_v4.json`; pilot 2 README `:38`). The repo asset root is refused by `check_asset_root` (`measurement_report_v4.py:570-575`) [inf] | Category A | Either export copies `workloads/slice/slice-manifest.json`, or the report takes the slice manifest by path and verifies it against the campaign asset manifest's `slice_manifest_sha256` |
| Runs / completions needed | selector `src/paper1/nvidia_workload.py:3660-3672`; test `tests/test_nvidia_workload_v4.py:329-343` | Every run of a split serves the first positions of each mark, so the subset recurs in every run with ≥ about 100 draws per mark | none | **No extra runs or completions.** Under S1 (800/run, about 200 per mark) and S2 (1 000/run, about 250 per mark) still ≥ 100 [inf]; re-run the test on the new plans |
| Scope gaps | `measurement_report_v4.py:48`, `:481` (splits TRAIN, SELECTION only) | R3.11 asks for differences "across loads or batch sizes, by mark"; the code pools all runs of a split, does not attribute to load against batch size, and never reads FINAL | needs code (Category A) for attribution | M8 on FINAL E3 (across six loads) needs a post-FINAL report path reading FINAL N values only |
| **Recommendation: KEEP** | — | Zero GPU cost; computable offline now for pilot 1 and pilot 2 (TRAIN/SELECTION). It is the in-campaign measurement behind step-3 A5 (oracle N is the run's own N because N moves with batch composition, `R1:…:33-38`). Dropping it needs an amendment of the signed DR-4 M8 and DR-3 R3.11, which is more work than the Category A fix | — | Fix the asset-root gap before the DEV analysis; report per mark, labelled "no gate" |

---

## Blocking conflicts (each needs a signed record before implementation; guardrail 5)

1. **S2 and S3 against the floors.**
   - The floors are DR-4 R4.8 (`dr4-…:147-150`) and R4.6 addendum rules 1, 3 and 6 (`r46-allocation-addendum.md:33-54`).
   - They are enforced in code at four places: `nvidia_contract.py:1047-1049` and `:1268-1273` (a SIGNED target below the floor is refused); `analysis/main/uncertainty.py:26`, `:50-54` and `:290-299`, `:322-325` (pinned values); `evaluation_v4.py:128-137`.
   - Without a threshold amendment, p99 at 0.20–0.75 is INCONCLUSIVE by construction, and "full adequacy" at those four loads is impossible (`dr5-…:85-86`). That changes what RQ2 / Table 3 can conclude, not only its precision.
2. **S4 against addendum rule 2 and rule 7** (`r46-allocation-addendum.md:36-39`, `:56-58`, `:87-88`). Pilot 2 flagged 0.92 `TAU_UNSTABLE`, so the signed rule forbids R4.8b and fixes 6 seeds.
3. **S7 has no signed definition** of the interval of μ̂(16). The G erratum explicitly forbids inventing an SE for λ̂_cap (`…g-interval-erratum.md:3-7`).
4. **S6 is not runnable with today's code.** `estimate` is refused after freeze and in FINAL campaigns (`nvidia_commands.py:5409-5445`). No stage scope or authorization exists for it.

Non-blocking but must be in the same record: the S1 zero margin at D_1 and the K01 top-up size; the SELECTION K01 removal from M3/R3.7 selection data; the S5 scope (TRAIN only or all seeds); the flags transcribed into the record; the new figure (A-1 amendment or repro package); DR-5 wording for q = 8.

## Open questions

1. S4: why 8 × 10 333 (213 328), and not 8 × 10 750 (220 000) or rule-2-style 6 × 14 333?
2. S5: K16 at 2 500 for SELECTION seeds 47 and 61 too?
3. S6: same seeds as the opening qualification (1101, 1102) or new ones? Is the reference the DEV qualification μ̂(16) or the DEV CL-MIX1 μ̂(16)? What does a difference above 5 % mean?
4. S7: which μ̂(16) (L1's pooled μ̂(K) or λ̂_cap)? Which interval form? Is isotonic re-applied? Are M3 rows included or excluded?
5. S2/S3: should the floors be amended (Category B), or the Table 3 verdict at 0.20–0.75 be declared three-quantity with p99 descriptive?
6. H1b (SCV₁) has no implementation yet; does the record want it computed on 1 600 rows with a request bootstrap that ignores the repeated prompts?
7. M8 on FINAL: is a post-FINAL N-only report wanted (R3.11 "across loads")?
8. GPU-h ceiling: step-3 §E names a 110 GPU-h ceiling (`R1:…:111`). The rough net saving of S1–S6 (about −20 h before overhead, inferred) has to be checked against the L6 feasibility report and the collect authorizations.

## Verification

- **[read]** All the decision records cited. The code at the cited lines in `src/paper1/nvidia_contract.py`, `nvidia_commands.py`, `nvidia_capacity_qualification.py`, `nvidia_workload.py`, `analysis/main/uncertainty.py`, `evaluation_v4.py`, `service_model.py`, `service_rate.py`, and `analysis/preregistered/{sample_size_open_loop,coverage_gates_v4,diagnostics_v4,measurement_report_v4,measurement_checks_v4}.py`. Test pins found by grep. Keys and sizes of the asset slice manifest and `campaign.json`. The pilot-2 PILOT diagnostics (TRAIN μ̂ levels). The list of file names in the pilot-2 extract.
- **[inf]** GPU-h figures; the OPEN-DEV c = 1 margin; the SELECTION pooling in the future DEV pipeline; the cause of the M8 asset-root refusal; the precision effects.
- No test was run. No FINAL rows or prompt text were read.
