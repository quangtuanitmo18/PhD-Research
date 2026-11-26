# Paper 1 — campaign v4: post-pilot amendment log

One log for every change made after pilot v4 rental 1 (final plan of 2026-11-25, rule R4). Each entry records:
- the date;
- what changed;
- why;
- its status (draft, signed or implemented);
- which data existed when the decision was made.

The paper's Methods section quotes this log. Entries are appended and never edited. A correction is a new entry.

Data that existed from 2026-11-25:
- the pilot v4 rental 1 export `17ac2c82…8991` (TRAIN seed 11 and SELECTION seed 47 only; no FINAL data);
- its reports and analyses in `docs/evidence/pilot-v4-rental1-analysis-2026-11-25/`.

No DEV or FINAL data exist.

| # | Date | Change | Class | Why | Status | Data existing at the time |
|---|---|---|---|---|---|---|
| 1 | 2026-11-25 | Run limits L1–L9, warm-up timeout T-b (`2026-11-25-paper1-v4-run-limits-and-continue-rule.md`) | B (operational limits) | Rental 1 lost 3 runs at warm-up and to a harness bug | Signed 2026-11-25; implemented on `feature/paper1-v4-run-limits` (draft PR #18); not yet in an image | Rental 1 ledger and failure artifacts; the pilot reports had not been read |
| 2 | 2026-11-25 | CPU model, sockets, cores and kernel in the qualification and per-run evidence | A (evidence only) | Pod CPU quota varies by data center; λ̂_cap host comparison (R4.12) | Implemented (`afa550c`), not yet in an image | Pilot reports read |
| 3 | 2026-11-25 | Sample-size record DRAFT (`2026-11-25-paper1-v4-sample-size-record-draft.md`, `d3dccae`) | B | R4.11 | **Not signed; superseded.** Under the final plan, sizes are decided in step 6 from pilot 2. Its D4 ("M unchanged") is replaced by the planned entry 4 | Pilot reports, items 1–4, paired simulation |
| 4 | 2026-11-25 | Planned: one uniform output cap M* for all four MIX1 marks (final plan, step 3) | B (the only scientific change) | Pilot 1: 92 % of NATURAL_EOS completions stop at M, so N is in effect a class label. DR-3 R3.8 assumes both cap hits and natural stops in every mark | **Not drafted.** It waits for step 2 (natural length of Qwen) | Pilot 1 truncation per mark (items 1–4 §1) |
| 5 | 2026-11-25 | Step-2 natural-length probe run (design input for entry 4). Approved in chat ("Duyệt thuê A100"); A100 pod 09:40–10:49Z | — (probe, no campaign data) | Fix M* by the pre-set rule of the probe plan §5 | Done. **The rule is not met by any candidate** (7B L 4096 truncated 26.7 % at 2 048). Stopped for the reviewer (`docs/evidence/step2-natural-length-probe-2026-11-25/`) | Pilot 1 reports; probe on 480 TRAIN prompts per model |
| 6 | 2026-11-25 | Reviewer's judgment, proposed: M* = 1 024 for all four marks and both models. The pre-fixed rule (entry 5) was met by no cap. The choice was made after the probe and before any queueing data under a new cap | B (to be drafted in the step-3 amendment) | Natural stops in 47–88 % of answers in every mark; R3.8 holds; projected campaign about 131 GPU-h at signed sizes against 166 at 2 048; marks 1 024 and 4 096 stay about half capped, reported per mark and model | **Proposed; not signed.** Draft → reviewer → signature | Pilot 1; probe (entry 5) |
| 7 | 2026-11-25 | Reviewer's finding, proposed: λ̂_cap redefined as μ̂(16) from a closed-loop k = 16 run with at least 1 600 completions. The Poisson probe is kept only as a check | B (part of the step-3 amendment) | Pilot 1: λ̂_cap 3.72 against μ̂(16) 3.27–3.57 and X(16) 3.23, so ρ_nom 0.92 was 0.96–1.05 of capacity | **Proposed; not signed.** Needs the B1 simulation | Pilot 1 items 1–4 |
| 8 | 2026-11-25 | Correction to entry 7: the B1 simulation finds the CAP-CAL search biased down, not up. The pilot's λ̂_cap of 3.72 is about 1.01 × μ(16) (worlds with μ(16) 3.57–3.76 reproduce all six probe outcomes). The low μ̂(16) of 3.27 is the outlier. ρ_nom 0.92 was about 0.93 of capacity. Entry 7's redefinition is kept as a proposal for lower variance, not to correct a bias | B (step-3 draft §B) | `docs/evidence/post-pilot-b1-b3-2026-11-25/` | Draft written (`2026-11-25-paper1-v4-uniform-output-cap-amendment-draft.md`), **not signed** | Pilot 1; probe; B1 and B3 (simulation and code reading) |
| 9 | 2026-11-25 | Step-3 draft revision 2: B1 wording as ranges (consistency interval, not a confidence interval); the check probe becomes a reported diagnostic at 0.80 × λ̂_cap (480/120 s); the B2 acceptance rule for pilot 2 is fixed (two runs within 5 %, 3 200 if they differ by more than 3 %); the B2 estimand is stated; cost as a range of 111–131 GPU-h; one set of B3 values; budget caps to re-sign listed | B (draft) | Reviewer review of 4939b6b | **Not signed** | Pilot 1; probe; B1; B3 |
| 10 | 2026-11-25 | **Step-3 amendment SIGNED** (`2026-11-25-paper1-v4-uniform-output-cap-amendment-draft.md`, revision 2 with X1 check-probe stop rule and X2 supervisor line). Fixes M* = 1 024, λ̂_cap := μ̂(16) from closed-loop qualification (B2), the B3 values, and the C reporting | B | Entries 4–9 | **Signed** by Nguyen Quang Tuan (quangtuanitmo18) in chat ("Ký amendment"); the supervisor was informed (no approval recorded); not yet implemented | Pilot 1; probe; B1; B3 |
| 11 | 2026-11-26 | Methods note (reviewer O1, no change to the method): λ̂_cap := μ̂(16) is measured on the **TRAIN qualification pool** (mark-balanced order from TRAIN prompts). The two-replicate check of entry 10 (B2: within 5 %, 3 200 completions if more than 3 % apart) runs both replicates on that same pool, so it measures **server and run-to-run noise on one pool**, not variance between prompt pools. The paper must not present the replicate agreement as evidence that λ̂_cap transfers to other prompt pools | A (wording of what an existing check measures) | Reviewer review of release `83dd821e` (O1) | Recorded; implementation of entry 10 on `feature/paper1-v4-run-limits` (release `83dd821e`), not yet in an image | Pilot 1; probe; B1; B3; no DEV or FINAL data |
