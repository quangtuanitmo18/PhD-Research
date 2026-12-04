# Report for the reviewer: sample-size draft, revision 3 (2026-12-04)

**Verdict.** Revision 3 writes decision (e), sealed FINAL, into the draft as a new §6A and checks it as the ruling asked. It is not signed, and no code was changed. Everything else in revision 2 is unchanged.

**(e) is compatible with the signed records but blocked by pod code today.**
- Four record sentences need rewording: DR-1 H1b, DR-2 R4.6, DR-4 R4.12, DR-4 §5.
- Five pod-side gates in `src/paper1/` (C1–C5) refuse a FINAL scenario freeze or FINAL collect without a verified model freeze. Removing them is Category B, guardrail 4, and needs a new image with its T9 cycle (billable; approval).
- The analysis side already refuses FINAL without a frozen manifest. Missing there: the O2 deadline check and the 3B-receipt binding for E5, which are on the pod today and must move before the pod checks go.

**Rental under (e):** about 120.2 h ≈ 263 USD expected; caps 174.6 h ≈ 382 USD. Balance check before DEV 162.1 USD; before FINAL 202.8 USD (216.0 USD with top-ups). Without a mid-rental top-up the starting balance must be about 313 USD.

Revision 1 is `78705fd`, revision 2 is `68bc7e2`; revision 3 is the commit that adds this file.

## Ruling items and where they are written

| Ruling item | Draft revision 3 | Evidence |
|---|---|---|
| 1 Conflict check: rules and code that tie FINAL collection to the freeze | §6A.1 (records table, code C1–C13, new pod order) | `outputs/sealed-final-conflicts.md` (README §11.1) |
| 2 Definition of "opened"; operations allowed on sealed data | §6A.2 | — |
| 3 Seal mechanics: SHA recorded, MF record cites it, analysis refuses FINAL without a frozen manifest | §6A.3 (it already does; O2 and 3B binding missing) | README §11.1 |
| 4 Fast pre-FINAL gate, rehearsed and timed; top-ups before FINAL | §6A.4: 2 s + 58 s on pilot 2, about 5 min at DEV, pod idle about 0.5 h (cap 2 h), top-ups cap 6 h | `outputs/pre-final-gate-timing.txt` (README §11.2) |
| 5 What can go wrong after FINAL is collected | §6A.5 | — |
| 6 Time, cost, caps, the two balance figures without a pod-billed freeze | §6A.6 | — |
| 7 Mac time for FINAL CRPS at M = 1 024, winner + B0, per family | §6A.7: gamma 209 h, lognormal 63 h, weibull 53 h, token_linear 31 h | README §11.3 |
| 8 b4 prototype outside `analysis/main`: speed, largest abs difference on ≥ 100 rows per family; no adoption | §6A.8 | `crps-b4/` (README §11.4) |
| Unchanged: the Wald interval for S7 with the batch-means SE beside it | §5 (not touched) | — |

## New findings in revision 3

1. **b4 is 250–1 050× faster than the current CRPS routine**, single process, on synthetic rows at M = 1 024 (100 rows per family). The largest differences are 3.5e-13 to 5.6e-13 s for three families. With b4 the freeze step would take about 0.56 h instead of 91 h. Not adopted: it is Category B, and it lacks a roundoff term in its error estimate and coverage of small shapes, other caps and mixed-shape mixtures.
2. **The current routine is biased on weibull** by 0.85–3.66 × 10⁻¹⁰ s, always upward, up to 12× its own error estimate. A brute-force check on 10 rows sides with b4. The bias is 27× below the 1e-8 s cap and cannot change a family ranking, but the current error estimate is not a bound for weibull. Root cause not looked for; no change proposed.
3. **Order A has a cycle (inferred):** the frozen MF bundle needs the FINAL schedule hashes, which come from the FINAL scenario freeze, which needs the MF. (e) removes it. One fixture test would confirm it.
4. **Pre-FINAL gate gaps:** no coverage-gate CLI or v4 row adapter, no SCV₁ code for H1b, and a top-up needs a new campaign id because the v4-dev seeds are fixed.

## Decisions for the reviewer and the researcher

- Whether the MF receipt commits to the sealed-final inventory digest (§6A.3, proposed).
- The host rule for a WP5 G5 collection after FINAL: requalification within 5 % of the DEV λ̂_cap, else M3 descriptive (§6A.1, proposed).
- Whether `paper1ctl collect` / `status` prints any FINAL outcome statistic; it must be checked before FINAL (§6A.2).

## Diff summary, revision 2 → revision 3

- **Draft record:** title and status; §6 note (options (a)–(d) not taken); new §6A; §9 (e) pins; §10 open point 1 replaced; §11 change table.
- **Evidence, new:**
  - `outputs/sealed-final-conflicts.md`, `outputs/pre-final-gate-timing.txt`;
  - `crps-b4/` (prototype, bench, edge-case and weibull checks, outputs, its own README with SHA-256 values);
  - README §11 and §12 (revision-3 digests).
- **Evidence, unchanged:** every revision-2 file; the §6 digests were re-checked and still match.
- **Unchanged:** the erratum. Still missing there: the C0 rule in the researcher's own words and the date of the supervisor e-mail.

## Not verified

- Any of the code changes C1–C5, the analysis-side O2 and 3B checks, the coverage CLI or SCV₁: none exists.
- The order-A cycle (inferred from reading, no test).
- Whether collect or status logs print FINAL statistics.
- b4 on real rows, small shapes, other caps, the oracle and `FIXED_LENGTH` paths, the rho families; the root cause of the weibull bias.
- The FINAL CRPS projection on real rows, and E5 scored with the 3B kernel.
- No tests were run, because no code under `src/`, `analysis/`, `tests/` or `configs/` changed.

## Addition: Paper B provisions PB1–PB3 (second commit of revision 3)

**Verdict.** PB1: the export keeps everything a dynamic-sharing model needs, and nothing is dropped at FINAL scale. Three gaps should be fixed, one of which also concerns Paper 1. PB2: feasible, but **dropped under the ruled adoption rule** on the Mac evidence. PB3: written as withdrawn. No GPU time, no source change.

| Item | Draft | Evidence |
|---|---|---|
| PB1 retention, two copies | §6B.1 (item table, storage, gaps G1–G8; two copies required after the rental) | `outputs/pb1-retention-audit.md` (README §13.1) |
| PB2 feasibility: where in src, R-D4.1, storage, ceiling and lag, size and risk, adoption rule | §6B.2 | `scripts/pb2_storage_estimate.py`, `outputs/pb2-storage-estimate.txt`, `scripts/pb2_chunk_timing_bench.py`, `outputs/pb2-chunk-timing-ab.json` (README §13.2–§13.3) |
| PB3 no reserve FINAL seed | §6B.3 | — |

**Findings to decide on:**
1. **The session admission traces are never sealed (G3, also Paper 1).** All 33 receipts in pilot 2 are the initial `IN_PROGRESS`, `captured_count 0`, no-SHA snapshot (checked on the extract). The raw-evidence spec's receipt anchor does not exist in practice; completeness rests on `event_seq` contiguity, which held. Proposed: seal each trace after server stop, plus the segment-equals-slice export check.
2. **FINAL data outside `sealed-final/` (G7), a correction to §6A:** the `runs/<run>/observations.json` mirror of every bundle, and the FINAL runs' session traces, vLLM logs and KV files under `logs/`. §6A.9 proposes how to seal them (Category B, with C1–C5).
3. **vLLM log cap 20 MiB per server start (G4):** the about 38 h E3 block may truncate; no report check sees it.
4. **KV rows carry wall-clock time only (G5):** add a monotonic stamp.
5. **PB2:** the recording costs −5.9 % on the closed-loop L1 ceiling (237.9 against 252.7 req/s, all reps below base). Lag and open-loop ceilings are unchanged. By the rule as written it is dropped. The reviewer may weigh the caveats in §6B.2: it is a stand-in, the ceiling is about 25× the campaign's rate, and a criterion at the operating point would pass. Changing the rule is the reviewer's call.
6. Storage: campaign data about 8.4–10.3 GB (PB2 would add about 1.3 GB); peak on the pod about 21 GB of 200 GB.

**Not verified:** the cause of the unsealed receipts (SIGTERM bypassing `Scheduler.shutdown`, inferred); the main-campaign server-session lengths (for G4); PB2 on the pod with real code; one SSE chunk per token on the real vLLM (inferred).

## Addition: rolling balance rule (third commit of revision 3)

**Verdict.** The rule (79 USD at creation, 53 USD running level with 3-hourly reads, 26 USD floor → stop at the end of the run, export, copy) and the top-up plan are written into draft §6C. The arithmetic of the plan holds. Your English "balance and progress" block was not pasted to Claude Code: §6C is transcribed from the researcher's relay and needs your check.

**Runpod auto-pay exists** (read-only, `outputs/runpod-balance-autopay-check.md`):
- threshold and amount on a saved card, at most one charge per hour;
- it turns off after 10 consecutive declines;
- a separate daily low-balance e-mail exists.

Enabling it is the researcher's action. Suggested: threshold 60 USD, amount 55 USD, e-mail at 53 USD. The 3-hourly reads and the floor stay.

**Points for your ruling** (draft §6C, 1–6):
1. The rolling rule replaces the stage balance checks of §6A.6 (162.1 USD before DEV, 202.8 USD before FINAL); the stage spend caps stay. Please confirm.
2. At 0 USD Runpod terminates a pod without a network volume and its data is lost. The floor protects data, not only time.
3. With 3-hourly reads, alert at about 60 USD and start the floor action at about 33 USD, so neither is late.
4. Floor margin checked: about 10 USD left after read lag, the longest run (about 3.2 h at cap) and the export. It depends on the reads actually happening.
5. "Cannot continue on another machine" is stronger than R4.12 / §6A.5, which allow a requalified host within 5 %.
6. Proposed: an intermediate export and copy during FINAL (after each E3 block), not decided.

Balance read on 2026-12-04: 35.52 USD.
