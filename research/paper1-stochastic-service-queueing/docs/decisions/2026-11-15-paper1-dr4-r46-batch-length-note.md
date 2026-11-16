# Paper 1 — DR-4 R4.6 batch length for the IACT estimate (note)

- **Date:** 2026-11-15
- **Status:** SIGNED by the researcher on 2026-11-15 (§8). Implemented in the commit that adds this file.
- **Amends:** nothing. Fixes an interpretation that the signed record
  `docs/decisions/2026-11-14-paper1-dr4-campaign-v4.md` (SHA-256 `4f9d61c9…4d44`) leaves open.
  The signed text and its digest are unchanged.
- **Category:** B (it changes how n is chosen for E3). Written before any pilot v4 run; no v4
  data exist.

## 1. What the signed record says

R4.6: the integrated autocorrelation time τ̂ of the completion-ordered series T is estimated
"by non-overlapping batch means; n_eff = n / (2τ̂)". R4.7 uses ⌈2τ̂⌉ as the block length of the
moving-block bootstrap. The record does not state the batch length.

## 2. Problem

The tool `analysis/preregistered/sample_size_open_loop.py` (commit `495bb17`) uses one batch
length, ⌊√n⌋ (70 for n = 5 000). If the correlation time of the queue at ρ_nom = 0.92 is of the
order of a hundred completions or more, batches of 70 are shorter than the correlation time
and τ̂ is biased low; the bootstrap blocks are then too short, the projected p99 half-width too
small and the chosen n too small. This affects efficiency (p99 at 0.92 may come out
`INCONCLUSIVE`), not validity: FINAL verdicts use the per-seed t interval (DR-5 §3), which
does not depend on τ̂. The size of the correlation time at 0.92 is not measured yet.

## 3. Rule (signed)

For each long pilot run of length n:

1. τ̂_short = batch-means estimate with batch length ⌊n^(1/2)⌋; τ̂_long = the same with batch
   length ⌊n^(2/3)⌋ (floor of the real power). Both are reported.
2. τ̂ = max(τ̂_short, τ̂_long). This value is used for n_eff and for the block length ⌈2τ̂⌉ in
   R4.7.
3. If τ̂_long > 1.5 · τ̂_short, the run is flagged `TAU_UNSTABLE`.
4. If the run that supplies τ̂ for the load 0.92 is flagged `TAU_UNSTABLE`, the per-run n at 0.92
   is not taken from R4.8: 0.92 receives the remainder under the 220 000 cap after the other
   loads have their R4.8 values (R4.9 option (a), as signed), with the same declaration that p99
   at 0.92 may come out `INCONCLUSIVE`.
5. Nothing else in R4.6–R4.9 changes: candidates, the 10 % target, the floors, R4.8b, the cap.

The rule can only keep or raise τ̂ against the current tool, so n can only stay or grow, within
the signed cap.

## 4. What a simulation says about the rule (not pilot data)

AR(1) series of length n = 5 000 (batch lengths 70 and 292, i.e. 71 and 17 batches), 400
series per value of the lag-1 coefficient φ; true τ = (1 + φ) / (2(1 − φ)). Computed on
2026-11-15 with a standalone script (not in the repository).

| φ | true τ | mean τ̂_short | mean τ̂_long | mean of max | sd of τ̂_long | share flagged |
|---|---|---|---|---|---|---|
| 0.0 | 0.5 | 0.5 | 0.6 | 0.6 | 0.1 | 3 % |
| 0.5 | 1.5 | 1.5 | 1.5 | 1.6 | 0.5 | 6 % |
| 0.9 | 9.5 | 8.1 | 9.0 | 9.6 | 2.9 | 10 % |
| 0.97 | 32.8 | 19.1 | 28.4 | 28.7 | 8.1 | 47 % |
| 0.99 | 99.5 | 27.8 | 65.3 | 65.3 | 13.5 | 97 % |

Reading:

- The short batch alone underestimates τ by 40 % at τ ≈ 33 and by 70 % at τ ≈ 100; the concern
  in §2 is real if the correlation time is of that order.
- The long batch is closer but still about 35 % low at τ ≈ 100: a run of 5 000 cannot estimate
  such a τ. In that range the flag fires almost always, so step 4 applies; the rule does not
  depend on τ̂ being right there.
- Cost of the rule: with 17 batches τ̂_long is noisy (coefficient of variation about 30 %). The
  maximum is therefore biased upward by a few percent when the correlation is weak, and the flag
  fires in 3–10 % of weakly correlated series by chance. A false flag at 0.92 sends the
  remainder under the cap to 0.92 (at most (220 000 − Σ others) / 6 per run; 18 666 per run if
  every other load is at its floor). That costs GPU time and does not change any estimand.

## 5. Limits

- AR(1) is a stand-in; the series T at 0.92 is not AR(1). The table shows how the estimator
  behaves, not what the pilot will give.
- The thresholds (exponent 2/3, factor 1.5) are choices, not derived values.
- The rule is fixed before the pilot. It is not revised after the pilot numbers are seen; a
  change would need a new signed note written before DEV.

## 6. Consequences after signature

- `sample_size_open_loop.py`: `iact_batch_means` returns both estimates, the maximum and the
  flag; `compute` applies step 4. Test: AR(1) with known τ where the short batch underestimates
  and the flag fires; an uncorrelated series where it does not.
- The sample-size record signed after the pilot (R4.11) transcribes τ̂_short, τ̂_long, the flag
  and the resulting n.

## 7. Erratum to DR-4 R4.9b (the signed DR-4 is not edited)

DR-4 R4.9b justifies omitting p99 for E6 by the tail floor. That is inaccurate: the 10 000 floor
applies only to the cells listed in `DEFAULT_TAIL_POLICY.tail_cells` (`E3:0.75`, `E3:0.92` and
`E4`; E4 is not part of Paper 1 v4 per DR-1); E6 is an ordinary cell (floor 2 000,
`analysis/main/uncertainty.py`). The decision is unchanged: p99 is not reported for E6 because E6
is descriptive and tail estimation is reserved for the E3 tail cells.

## 8. Sign-off

| Role | Name | Date | Signature / words used |
|---|---|---|---|
| Researcher — §3 rule, §7 erratum | Thanh (quangtuanitmo18) | 2026-11-15 | "Ký ghi chú R4.6 (2026-11-15), như bản nháp: tau_hat = max(batch floor(n^(1/2)), batch floor(n^(2/3))), báo cả hai, cờ TAU_UNSTABLE khi tỉ lệ > 1,5, khi đó 0,92 nhận phần còn lại dưới trần (R4.9 phương án a)." (chat) |

- Signed in chat on 2026-11-15, before any pilot v4 or campaign v4 run; no v4 data exist. The
  signing message was sent by the researcher as text prepared in the review session (Claude
  Science); it also asked for the §4 table to be kept and labelled as a simulation, and for §7.
- The table in §4 is a simulation on AR(1) series, not pilot data.
