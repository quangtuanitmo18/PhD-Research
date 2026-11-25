# Paper 1 — campaign v4: sample-size record after pilot v4 (R4.11) — DRAFT

- **Date:** 2026-11-25
- **Status:** **DRAFT, NOT SIGNED.** Prepared for the reviewer before the researcher signs (the reviewer asked to see it before signature). Nothing here changes code, configs, workload assets, M or any other signed workload parameter.
- **Under:** DR-4 §6 (R4.6–R4.9, R4.8b), R4.11 ("the sample-size record is signed after the pilot and before DEV"), the allocation addendum `2026-11-15-paper1-dr4-r46-allocation-addendum.md`, the batch-length note `2026-11-15-paper1-dr4-r46-batch-length-note.md`, and §4 of the run-limits record `2026-11-25-paper1-v4-run-limits-and-continue-rule.md` (missing pilot cells).
- **Data:** pilot v4 rental 1, export `17ac2c82…8991` (COPY_VERIFIED). 23 runs COMPLETE, 3 FAILED (E1-P05 seeds 11 and 47 at warm-up; CL-MIX1-3B-K04 seed 11, harness 404). Seed 11 = TRAIN, seed 47 = SELECTION. The export contains no FINAL data.
- **Label:** every number below is **PILOT**: planning only, never used to fit or select a model (D-G3).

## 1. Evidence

Bundle: `docs/evidence/pilot-v4-rental1-analysis-2026-11-25/`.
- `reports/`: `measurement_report_v4.json` and `diagnostics_v4.json`, computed with release f054e2a9 code (HEAD 3df604a). Asset root is the export's own `workload/`. Both accept a FAILED campaign and exclude the 3 FAILED runs with a reason.
- `items-1-4/`: truncation, μ̂(c), the send-to-QUEUED gap, and the M4 investigation, with scripts.
- `paired-sim/`: a paired simulation of the seed-level error interval, with scripts.

Provenance: the `items-1-4` and `paired-sim` analyses were produced by delegated agents. The controller spot-checked the 12.2 % capacity gap and the measurement-origin facts against the reports and the signed records. Every other number is as the agents reported it.

## 2. What the pilot measured (headline)

| Quantity | Value | Source |
|---|---|---|
| λ̂_cap 7B / 3B | 3.72 rps (CAP-CAL bracket 3.72–3.94; the code takes the highest passing rate, `nvidia_calibration.py:228-291`) / 6.04 rps | diagnostics |
| G (7B) | 9.88 (95 % S₀ interval 9.63–10.13); 1/G ≈ 0.10, below the lowest E3 load 0.20, so L0 (M/G/1) has no stationary solution at any E3 load | diagnostics |
| μ̂(16) 7B | 3.27 raw (D₁₆ = 231, 1/√D ≈ 6.6 %), 12.2 % **below** λ̂_cap. Isotonic: 4.0 % below. Wider TRAIN set: 3.53, 5.0 % below. 3B: consistent (4.8 %) | diagnostics; items-1-4 §2 |
| λ/μ̂(16) at ρ_nom 0.85 / 0.92 | 0.97 / 1.05 (raw μ̂(16)); 0.89 / 0.96 (isotonic) | items-1-4 §2 |
| τ̂ (IACT of T) | ρ 0.75: 5.96 (TRAIN, n_eff 462); ρ 0.92: 108 (SELECTION, n_eff 25). Both TAU_UNSTABLE (long/short batch ratio 1.97 and 3.96) | diagnostics |
| Output cap M | 92 % of NATURAL_EOS completions stop at M (15 934 of 17 270). No `min_tokens` and `ignore_eos=False` in the request body (`openai_stream.py:436-441`; bodies are not stored, so this is shown in code only) | items-1-4 §1 |
| SCV(S) | about 0.7 overall, 0.01–0.03 within a mark: the variability of S is almost entirely the mixture of the four marks | items-1-4 §1 |
| KV peak, preemptions, timeouts | ≤ 6.2 %, 0, 0 | measurement report |
| W-e | last warm-up window vs measurement per-token time: ±1 % at E1/K01, including the first run after a server start | controller, from bundles |
| Qualify overhead | B/A and C/B within 0.999–1.004 (both models) | qualification.json |
| CPU | quota 27.2 CPUs in every run, no throttling during measurement | cpu-accounting.json |
| M4 | 1 FAIL (OPEN-DEV RHO040 seed 11): a single stall of four consecutive requests (517 / 402 / 326 / 54 ms) during worker preparation; cause not determined. Other runs: p99 2.4–4.9 ms | items-1-4 §4 |
| Send-to-QUEUED gap | median 4–21 ms; **p99 134–302 ms at concurrency ≥ 4**; 99.5 % of gaps ≥ 100 ms overlap another request's prefill of ≥ 3 000 tokens | items-1-4 §3 |

## 3. The signed rules applied mechanically (R4.6–R4.9)

`diagnostics_v4.json` → `sections.tau_hat.sample_size_projection` applies the signed rules unchanged:

| ρ_nom | 0.20 | 0.40 | 0.60 | 0.75 | 0.85 | 0.92 |
|---|---|---|---|---|---|---|
| n per run | 2 000 | 2 000 | 2 000 | 10 000 | 10 333 | 10 333 |
| seeds | 6 | 6 | 6 | 6 | 6 | 6 |

- Total 219 996, within the cap (R4.9 option (a)).
- Flags: `TAU_UNSTABLE_AT_TOP_LOAD`, `REMAINDER_SPLIT_BETWEEN_0_85_AND_0_92`, `P99_AT_TOP_LOAD_MAY_BE_INCONCLUSIVE`.
- R4.8b is not triggered (`r4_8b_applicable_at: []`).

**This is the default if nothing in §4 is signed.** Under R4.9(a), the record must then declare before FINAL that p99 at 0.92 may be inconclusive.

## 4. Why the mechanical result may be the wrong basis (paired simulation)

R4.7 projects the **within-run** precision of the **measured** p99 by a moving-block bootstrap of one pilot run. The verdicts, however, use a t-interval of the **error** e = prediction − measured over seeds. Each model is simulated on the same planned arrival schedule as its run, so the scoring is paired. `paired-sim/` (code reading plus simulation) finds:

1. **S9/R4.7 ignores pairing.** `projected_half_width` and `seed_option` (`analysis/preregistered/sample_size_open_loop.py:152-220`) use only the spread of the measured p99. No prediction enters.
2. **R4.7 understates the spread between seeds.** In a world calibrated to the TRAIN pilot, S9 run on pilot-length runs projects a half-width of 0.026 at ρ 0.92 and n = 10 000. The actual half-width between seeds is 0.21 (relative to p99).
3. **At ρ 0.92 longer runs buy almost nothing for p99.** Relative half-widths at n = 10k / 20k / 40k:

   | ρ 0.92, p99, relative half-width | 10k | 20k | 40k |
   |---|---|---|---|
   | M3, paired | 0.082 | 0.081 | 0.077 |
   | L1, paired | 0.25 | 0.25 | 0.23 |
   | measured p99 alone | 0.21 | 0.20 | 0.18 |

   With 3 % less capacity the figures rise to 0.33 measured-only and 0.11–0.12 for M3 paired, still flat in n. P(T ≤ d0), and every metric at 0.85, do shrink with n (roughly as 1/√n).
4. **Pairing helps M3 (ratio about 0.4 at 0.92) but not L1** (0.8–1.4): L1 ignores the marks and carries a large bias.

Limitations:
- The world assumes its mechanism: FCFS admission into 16 slots, a linear prefill law, and a per-token time rising with occupancy. Its biases (M3 −25 to −33 %, L1 +43 to +50 % at 0.92) do not transfer to the real system; only the variance ratios are used here.
- Its saturation was set to 3.57 rps instead of the raw μ̂(16) = 3.27, because a world at 3.27 contradicts both pilot long runs (the K16 run had heavier marks than the population). The pilot's 0.92 run sits in the upper fifth of the primary world on both p99 and τ̂, so the primary world may be optimistic.

## 5. Decisions proposed for signature

### D1 — E3 sizes at 0.85 and 0.92 (choose one)

- **D1-A (default, no amendment).**
  - What: the table in §3, plus the R4.9(a) declaration.
  - Cost: none beyond the plan.
  - Risk: p99 at 0.92 likely inconclusive for every model; the record then knowingly relies on R4.7, which §4 shows understates the spread between seeds.
- **D1-B (amendment: seeds instead of length at 0.92).**
  - What:
    - 0.92: 8 seeds (reserve seeds 103 and 107, already fixed in R4.3) × 10 000 = 80 000.
    - 0.85: 6 × 5 000 = 30 000.
    - Other loads as in §3.
    - Total 206 000, within the cap.
  - Effect: the t-interval half-width at 0.92 shrinks by about 20 % (t₀.₉₇₅,₇/√8 against t₀.₉₇₅,₅/√6). Longer runs give about 0 % there, per §4.
  - Cost: 0.85 loses half its length. In the simulation, 0.85 still shrinks with n, so its half-width grows by about √2.
  - Rule change: replaces the R4.7 bootstrap as the R4.8b criterion with the paired seed-level criterion. That is a change of method, hence an amendment.
- **D1-C (amendment: raise the cap).** As D1-B at 0.92, with 0.85 kept at 10 000, for 236 000 in total. It needs an amendment of R4.9; cost about +16 000 completions (about 1.4 h at 0.85).

**Controller's recommendation:** D1-B. Signing D1-A means signing a precision claim that the evidence above contradicts. D1-B stays inside the cap and uses seeds that are already reserved. Its weak point is the 0.85 cell.

### D2 — the meaning of ρ_nom 0.92

ρ_nom is defined against λ̂_cap (CAP-CAL). The pilot puts λ/μ̂(16) at 0.96–1.05 for ρ_nom 0.92, so the top E3 load may be at or past saturation. The proposal changes no load and no label (both pre-registered):
- (a) report λ/μ̂(16) next to every ρ_nom in the paper;
- (b) before DEV, explain why CAP-CAL passed 3.72 rps while μ̂(16) is 3.27–3.53 (short probe against steady state, heavier marks in the K16 run, or a defect). The result goes to the reviewer before DEV starts.

If (b) shows that λ̂_cap overstates sustainable capacity, a separate amendment is needed before FINAL. This record does not decide it.

### D3 — missing pilot cells (run-limits record §4)

- **E1-P05: option 1** (derive, no top-up). E1 feeds no model scored on FINAL; μ̂(c) comes from CL-MIX1 and OPEN-DEV. The per-request time at P05 is known from the warm-up: 95 and 93 completed requests, median service 6.27 and 6.39 s, already in the timing prior. Main P05 timeouts follow L2 (T-b).
- **CL-MIX1-3B: option 1 with a signed timing bound, no top-up.** The run-limits L6 gate (`nvidia_feasibility.py:197`) refuses any closed-loop run without a same-cell or same-stage prior, and the pilot has no successful CL-MIX1-3B run.
  - Proposed bound: for a 3B closed-loop cell at concurrency k, the expected warm-up time is the one computed from the **7B CL-MIX1** prior: the same-k cell when it exists (k = 1, 4, 16), otherwise the existing stage-bound rule over the 7B cells (k = 2, 8). The source is recorded as `PRIOR_CROSS_MODEL_BOUND`.
  - Why it is conservative: 3B is faster (λ̂_cap 6.04 against 3.72 rps).
  - Implementation: a Category A code change after signature. It affects only the warm-up timeout and the L6 feasibility margin, never what is measured.
  - The harness bug behind the K04 failure is fixed on `feature/paper1-v4-run-limits`, and the L7 rehearsal must include both model switches.

### D4 — output cap M: no change

M stays as signed (DR-3 R3.4). With 92 % of completions at the cap:
- the paper reports the share of completions at the cap for each mark;
- it says that S varies mainly between marks (SCV about 0.7 overall, 0.01–0.03 within a mark);
- it says that the coefficients of L and N in the kernel are not separately interpretable on MIX1, because L and M rise together across marks.

R3.8 (at least 50 natural stops per mark) holds on the 7B TRAIN pilot (99–238 per mark). For 3B the pilot gives 11–40 per mark; DEV is expected to give about 175 per mark (about 5 % of the roughly 14 000 3B rows), and R3.8 is checked on DEV as signed.

## 6. Not decided here (separate records or checks before DEV)

1. **Measurement origin (Gap 8B).**
   - Finding: T starts at the engine's QUEUED event. The p99 of the send-to-QUEUED gap is 134–302 ms under load, caused by server-side ingestion behind long prefills.
   - Why the signed option does not help: the 2026-11-16 record (§9) foresaw only moving the client stamp to the socket write, and this gap is on the server side.
   - Question for a Category B record: should T (and W) start at the client send?
2. **M4 stall.** Find the cause before DEV (candidates: state I/O on the FUSE `/workspace`, Python GC).
3. **CPU identity** in the qualification and per-run evidence (Category A, being added on `feature/paper1-v4-run-limits`).
4. **Supervisor.** The researcher reports the pilot results, chiefly D4, to Prof. В.А. Богатырев before DEV.

## 7. Signature

| Role | Name | Date | Choice |
|---|---|---|---|
| Reviewer | | | |
| Researcher | | | D1-…, D2, D3, D4 |
