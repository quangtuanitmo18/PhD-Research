# Paper 1 — campaign v4: amendment "uniform output cap, capacity definition, measurement origin" — DRAFT

- **Date:** 2026-11-25.
- **Status:** **SIGNED by the researcher (Nguyen Quang Tuan (quangtuanitmo18)) in chat on 2026-11-25** ("Ký amendment"), revision 2 with X1–X2. Reviewer: revision 2 accepted on 2026-11-25 with two edits (X1, X2), and the reviewer stated that no re-read is needed if only those two change. This signature fixes **M* = 1 024**. The file name keeps its `-draft` suffix so that earlier references stay valid.
- **Class:** B. This is the only scientific change after pilot 1. Items B and C fix definitions and add reported sensitivities.
- **Amends:** DR-3 R3.4 (output cap per mark); DR-4 (CAP-CAL as the source of λ̂_cap, R4.12 host check, time-based parameters); the run-limits record (rehearsal cap). The amended records are not edited; this record replaces the named passages.
- **Data that existed when this was written:**
  - pilot v4 rental 1 (TRAIN and SELECTION, current caps);
  - the step-2 probe (480 TRAIN prompts per model, `max_tokens` 2 048, no queueing).

  No queueing data under a new cap exist. Amendment log entries 4–7.
- **Evidence:**
  - `docs/evidence/pilot-v4-rental1-analysis-2026-11-25/`, `pilot-v4-rental1-step1-2026-11-25/`;
  - `docs/evidence/step2-natural-length-probe-2026-11-25/`;
  - `docs/evidence/post-pilot-b1-b3-2026-11-25/`: B1 CAP-CAL simulation and B3 time-scale audit. Both were produced by delegated agents; the controller verified the headline numbers of the probe and of the pilot.

- **Supervisor (X2).** The researcher reported in chat on 2026-11-25 that Prof. V.A. Bogatyrev has been informed of the workload change (uniform output cap M* = 1 024 and the capacity definition). No approval by the supervisor is recorded here.

## A. Output cap

- **A1. Change.** One cap M* = 1 024 output tokens for all four MIX1 marks (L 64 / 256 / 1 024 / 4 096) and both models. Unchanged:
  - L marks and their weights;
  - K = 16, `max_model_len` 8 192;
  - splits, seeds, model set, tolerances, H1–H4, temperature 0.
- **A2. Why, and how it was chosen.**
  - DR-3 meant N to be random: R3.8 asks for cap hits and natural stops in every mark.
  - Pilot 1 gave 92 % cap hits, so N acted as a class label. RQ3/H2 and the oracle/online decomposition were empty by construction.
  - The rule fixed before the probe (at most 10 % truncated in every mark, smallest of 512 / 1 024 / 2 048) was met by no cap: at 2 048, L 4 096 is still 26.7 % truncated.
  - 1 024 is **the reviewer's judgment, taken after the probe and before any queueing data under a new cap**. Natural stops are 47–88 % in every mark, and R3.8 holds for both models.
  - Projected campaign at the signed sizes: **about 111–131 GPU-h** at M* = 1 024, against about 166 at 2 048 (reviewer's projection). The low end assumes μ(16) ≈ 1.50 rps at M* (the B1 world A value, which the B1 report calls optimistic); the high end assumes the reviewer's 1.29 rps. Run sizes are decided in step 6 under the 110 GPU-h ceiling. The money goes to sample size at high load.
- **A3. Known cost.** Marks 1 024 and 4 096 stay about half capped (7B 45 % and 53 %; 3B 47 % and 63 %). Reported per mark and model.
- **A4. E1 FIXED_LENGTH.** Pairs P02–P04 keep their (L, output) values. P05 becomes (4 096, 1 024) with n per run halved, because its warm-up takes about 2× the old time. Qualification regimes A/B/C keep their caps (B3 §2 item 5).
- **A5. What N is.** At temperature 0, N for the same prompt varies a little with batch composition:
  - 7B: changes in 80 % of 100 pairs between c = 1 and c = 16, median relative change 4.5 %, correlation 0.96;
  - 3B: 75 %, 3.4 %, correlation 0.82, with a wider tail;
  - pilot 1 across runs: 64 % of prompts with a natural stop.

  **Oracle N** is therefore defined as the realised N of the same request in the scored run (as in `analysis/main/evaluate.py:1140-1170`, keyed by `request_id`), not as a property of the prompt.

## B. Capacity (λ̂_cap)

- **B1. Finding, changed by the simulation.** The reviewer's hypothesis was that the 120 s empty-start probe overestimates capacity. The simulation of the coded rule (`post-pilot-b1-b3-2026-11-25/capcal-pass-rule-sim.md`) does not support it.
  - The CAP-CAL search is noisy and biased **down**: median λ̂/μ(16) is 0.92 at the old caps and 0.89 at M* = 1 024 (10–90 % range 0.72–1.06).
  - Replaying pilot 1's own arrivals, every world with μ(16) ≤ 3.54 gets at least one of the six pilot probe outcomes wrong. Worlds with μ(16) 3.57–3.76 reproduce all six.
  - So the pilot's λ̂_cap = 3.72 is about **0.99–1.04 × μ(16)**, and ρ_nom 0.92 was about **0.91–0.96** of capacity, not 0.96–1.05. These ranges are a **consistency interval from a deterministic world** (the worlds that reproduce all six probe outcomes), **not a confidence interval**. Pilot 2 measures μ(16) directly.
  - The low raw μ̂(16) = 3.27 is the outlier: only 231 departures at c = 16, and heavier marks than the population.
  - τ̂ = 108 at ρ_nom 0.92 **is consistent with** a nearly saturated, stable queue rather than an overload. The extra sample size at high load therefore remains a real cost.
  - Two independent CAP-CALs would differ by more than 5 % in about 80 % of cases (about ±14 % between runs), so CAP-CAL is too noisy to anchor ρ, and R4.12's 5 % host test is weak on it.
- **B2. Proposed definition, for a lower-variance estimator rather than to correct a bias.** λ̂_cap := μ̂(16) = D₁₆/τ₁₆ from a closed-loop k = 16 qualification run per model.
  - **Estimand.** λ̂_cap estimates the saturation completion rate at c = 16 **under the R3.4 sampler (MIX1, uniform over the four marks)**.
  - **Order of prompts.** The qualification run uses a **mark-balanced order**: each block of 4 attempts has one prompt per mark, randomized within the block, with a fixed seed. This order is used **only in the qualification run**. CL-MIX1 and every open-loop stage keep the signed sampler.
  - **Known offset.** In the B1 simulation, the uniform-mark μ differs from the pool-mix μ by about 1.3 %. This is an offset of the simulation's reference, not of the campaign: the campaign's estimand is the uniform mix.
  - **Size.** At least 1 600 completions at c = 16. With the balanced order, the simulated precision is ±0.4 % at the old caps and about ±2 % at M* (B1 item 6). Server noise is not modelled, so these are lower bounds.
  - **Check probe (a reported diagnostic, not a gate).**
    - One Poisson probe at 0.80 × λ̂_cap, with the 480 s window and 120 s sub-windows.
    - Simulated pass probability: the coded 120 s probe passes only 57–66 % at 0.90 × μ(16), so it cannot be a must-pass gate. With 480 / 120 s windows it passes 0.95 (old caps) and 0.85 (M*) at 0.90 × μ(16). At 0.80 it is at least that high; 0.80 itself was not simulated.
    - **Stop rule (X1).** A fail is always recorded and reported. It **stops the stage only on a hard sign of overload in that probe**: a completion ratio below 0.99, any request timeout, or the outstanding cap reached. A fail on slope or drift alone does not stop the stage; the reviewer reads it afterwards. A fail never refuses the qualification by itself. The pass probability at 0.80 × λ̂_cap was not simulated; that simulation is added to the evidence when convenient.
    - The CAP-CAL bisection and its R0 step are no longer run to set λ̂_cap.
  - **Acceptance in pilot 2 (fixed now).**
    - Two independent qualification runs per model (different seeds, each at least 1 600 completions at c = 16, balanced order) must agree within **5 %**, the R4.12 threshold.
    - If they differ by more than **3 %**, the qualification size becomes **3 200** completions for DEV and FINAL.
    - The pilot also reports μ̂(16) from CL-MIX1 K16 against both runs (R2.7).
    - If the two runs differ by more than 5 %, B2 is not confirmed and the reviewer decides before DEV.
  - **R2.7** then compares μ̂(16) from CL-MIX1 DEV with the qualification μ̂(16): the same estimator on independent runs.
  - **R4.12** compares the qualification μ̂(16) between hosts (5 %).
- **B3. Time-based parameters under M*** (B3 audit; parameters signed for S ≈ 2.6 s). One set of values, with B2 adopted:
  - Signed, to resize:
    - CAP-CAL: no bisection and no R0 step for λ̂_cap (B2). The single check probe uses the 480 s window and 120 s sub-windows at 0.80 × λ̂_cap.
    - Nominal warm-up timeout floors: pilot 600 → 1 800 s, main 1 800 → 3 600 s. Pilot 2 has no timing prior at M*, so it runs on the floor. Main freezes with a prior built from pilot 2 (required; the B4 guard refuses a rental-1 prior), and T-b takes the larger of the floor and 2 × expected.
    - Pilot `drain_timeout_s` 300 → 600 s (the check probe's 480 s window).
    - E1 P05 → (4 096, 1 024) with n per run halved (A4). P02–P04 and the qualification regimes A/B/C keep their caps.
  - Unchanged: signed counts (warm-up minimum and maximum, targets, batch lengths), tolerances, `request_timeout_s` 300.
    - At M*, S ≤ about 20 s.
    - P(T > 300 s) at a true ρ of 0.92 is about 1e-13 (Erlang-C approximation).
    - The timeout bites only if λ̂_cap overestimates capacity by about 12 % or more; B2 is the protection.
  - Operational: `WARMUP_WATCHDOG_MARGIN_S` 30 → 60 s.
  - **Budget caps to re-sign before rental 2, in one place** (each sized with at least 50 % margin, and never raised while a stage runs):
    - rehearsal: 5 400 s / 3.5 USD → about 15 600 s / 10 USD (expected time is already about 5 850 s);
    - estimate: at least 21 600 s / 14 USD (the operator guide's 14 400 s / 10 USD is not enough);
    - qualify: at least 9 900 s × 1.5, with the B2 runs added (two per model in pilot 2);
    - per-authorization collect: 86 400 s / 55 USD as signed; the main campaign needs at least 4 authorizations;
    - whole rental: set in the pilot-2 run table for review.
  - **FINAL** (E3, E5, E6) is planned as **one continuous rental on one host** (R4.12), with several collect authorizations.
- **B4. Hazard.** The timing prior is keyed by GPU name only and ignores the output cap (B3 §5). A rental-1 prior would give pilot-2 K01 a 600 s timeout against a true 790 s: the E1-P05 failure again. Code guard: freeze refuses a prior built at a different `output_max_tokens` per cell (Category A, run-limits branch). No pilot 2 or main freeze may reuse a rental-1 prior.

## C. Measurement origin

- **C1.** T, W and S keep the engine QUEUED origin as signed. Methods state it.
- **C2.** Reported per run and load:
  - the send-to-QUEUED gap (median, p99, share above 100 ms, share of mean T);
  - T_client = T + gap.

  Pilot 1: median 4–21 ms, p99 134–302 ms at concurrency 4 or more, and 11–15 % above 100 ms in the long runs. The gaps line up with other requests' long prefills; this is inferred from correlation, with no engine-step trace.
- **C3.** Declared before DEV as sensitivity analyses, not tests:
  - (a) verdicts recomputed on T_client;
  - (b) models simulated on the realised QUEUED times instead of the planned schedule.

## D. Evidence added to the new image (Category A, no signature needed; listed for completeness)

- **D1.** Per run, the generation parameters actually sent (body without messages) and the count of deviating requests.
- **D2.** Per request, hand-over-to-gate time; per `persist()` call, its duration.
- **D3.** Pilot 2 reruns `lag_probe.py` on the A100 pod.
- Also the CPU identity (`afa550c`) and the B4 guard (`6ec49ef`, `4cc6547`).
- **Code check C1 (controller, read in `feature/paper1-v4-run-limits` at `4cc6547`).** The open-loop order is: gate wait → send stamp (`SendGate.pass_and_stamp`, `backends/base.py:28-31`) → `urlopen` (`backends/openai_stream.py:396-397`) → generation-parameter record in a `finally` after the transport call (`:479-487`).
  - The gate evidence is one in-memory dict assignment taken before the wait (`nvidia_runtime.py:8122-8131`), under a lock used only by the gate statistics, not by `persist()`.
  - Nothing runs between the wait and the stamp.
  - The rows are built when the run drains.

## E. Not decided here

- **Run sizes and the 110 GPU-h ceiling.** These belong to step 6, after pilot 2; the `d3dccae` draft is void. Gates to respect:
  - 1 600 completions per closed-loop level, so k = 1 needs at least 800 per TRAIN run;
  - candidates for cuts: CL-MIX1 k = 1 and E3 loads 0.20–0.60;
  - what is freed goes to ρ 0.85 and 0.92, as the paired simulation indicates.
- **Pilot 2 run table** (step 5, about 7 h), sized by the controller after signature.

## Signature

| Role | Name | Date | Choice |
|---|---|---|---|
| Reviewer | reviewer (chat) | 2026-11-25 | A, B (B2 as proposed, check probe per X1), C; X1–X2 required before signature |
| Researcher | Nguyen Quang Tuan (quangtuanitmo18) | 2026-11-25 | "Ký amendment" (chat): A–E as written in revision 2 with X1–X2 |
