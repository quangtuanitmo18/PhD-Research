# Report for the reviewer: brief of 2026-12-04 (main-campaign sample size)

**Verdict.** The design S1–S7 is drafted, not signed. It cannot be adopted as written, for two reasons:
- S2 and S3 fall below floors that the signed rules and `analysis/main/` pin. As written, they make p99 INCONCLUSIVE by construction at 0.20–0.75, so no model can be shown adequate at those four loads.
- S4, S6 and S7 each need a rule that does not exist yet.

The adoption tests A1 and A2 pass on the planning evidence, A2 close to its bar.

Cost: central 121 h, about 266 USD, at 2.19 USD/h. This agrees with the advisor's 122 h and 267 USD.

Deliverables:
- `docs/decisions/2026-12-04-paper1-main-sample-size-draft.md`: the draft record, with the adoption rules, the conflicts, the numbers for S4–S7, cost, M8 and open points.
- `docs/decisions/2026-12-04-paper1-pilot2-delegation-erratum.md`: Part 1 item 1, plus a bill correction.
- `docs/evidence/sample-size-planning-2026-12-04/`: the README with the tables and the scripts, `outputs/conflict-check.md` (the full `path:line` table), and digests.

## Part 1, housekeeping

| Item | Done | Where / what remains |
|---|---|---|
| 1 Erratum | drafted | Lines E1–E8 superseded, nothing edited. **The researcher's own line (ratification, date of the supervisor e-mail) is empty: he must type it.** The same record corrects the pilot-2 bill from 28.48 to **30.65 USD** (GPU 30.10, disk 0.55, 50 510 s); 28.48 was a read taken before the last hour was booked. |
| 2 Read-only and second copy | read-only: done (`chmod -R a-w` on the data and the backup). **Second physical copy: not done.** No external disk was attached. | Export SHA-256 to check: `a44144016f31d73c4becd4102ae214fb08d7e385c81f8ec750e772e4ec2acf7f` |
| 3 Host comparison | done | Per-token decode time at c = 1 differs by 2–3 % between the pilot hosts (pilot 2 faster; one pilot-1 run 6 %); step-2 probe 11.87 ms/token. Consistent with the reviewer's reading that G moved with the cap and the estimator. |
| 4 Actual against estimated | done | Open-loop runs 1.05×. Closed-loop and sequential runs 7.8× (the estimator divides by λ̂_cap at k = 16 and ignores warm-up, which was 23 % of collect). The upper factor 1.5 hid it, so the overrun showed as 1.22×. |

## Part 3, conflicts (detail in the draft §4)

Blocking:
- **B1 (S2, S3) — floors.** Recommendation: amend the floors. p99 half-widths at 1 000 are ≤ 0.084 and at 0.75 / 5 000 ≤ 0.081, against a 0.20 tolerance.
- **B2 (S4) — addendum rules 2 and 7.** These force six seeds when 0.92 is `TAU_UNSTABLE`.
- **B3 (S7) — no defined interval for μ̂(16).** The G erratum forbids inventing one; a definition is proposed.
- **B4 (S6) — not runnable with today's code.** `estimate` is refused after the freeze.

Non-blocking: S1 has zero margin at D₁ from K01 alone, the scope of S5 is open, the flags must be written into the record, the new figure goes to the reproducibility package, and the E6 note needs one line.

M8: **keep.** It needs no runs, only a Category A export or report fix.

## Part 4, numbers (detail in the evidence README §4)

Not S11. The frozen v4 chain does not exist; this is a planning harness that uses the frozen `simulate_lps_once`, `run_metrics` and tolerances. World validated on pilot 2: mean T at 0.92 within 3 %, W correlation 0.988.

Half-widths with the schedule held fixed:

| Load | 6 seeds | 8 seeds |
|---|---|---|
| 0.20–0.60, n = 1 000 | ≤ 0.028 on e_ET, e_p95, P(T ≤ d₀) | |
| 0.75, n = 5 000, e_p99 | L1 0.081, M3-online 0.024 | |
| 0.92, n = 10 333, e_p99 | L1 0.245, M3-online 0.096 | L1 0.195, M3-online 0.076 |

Without a fixed schedule the 0.92 half-widths are 3 to 50 times larger.

H2 at 0.85, eight seeds: half-width 0.044, against the world's effect of 0.035.

Error per 1 % error in μ(16), at 0.92: 5–7 pp for +1 %, 6–12 pp for −1 %. μ̂(16) relative SE with S5 is about 1.6 %, so most 0.92 verdicts would be `CAPACITY_SENSITIVE`.

Advisor's numbers:
- the 0.98 correlation is reproduced (0.988);
- 11 / 9 % matches M3-online (9.6 / 7.6 %), not L1 (24.5 / 19.5 %);
- 5 pp per 1 % holds for an overestimate only.

## Part 6, time and cost (detail in the draft §6)

- 121 h, range 113–138 h; 266 USD, range 247–303 USD.
- DEV collect 38.9 h; FINAL collect 68.9 h; freeze wait 6 h assumed.
- Proposed caps: DEV 50.6 h, FINAL 89.6 h, whole rental 160 h / 350 USD.
- The modelled collect (107.8 h) is 2 % under the 110 GPU-h ceiling of step-3 §E.

## Not verified

- The frozen chain (it does not exist).
- M3 as fitted in production.
- Host drift.
- 3B in the planning world.
- Coverage top-ups.
- No test was run, because no code changed.
