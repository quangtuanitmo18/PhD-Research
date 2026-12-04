# Report for the reviewer: sample-size draft, revision 2 (2026-12-04)

**Verdict.** Revision 2 writes every decision of the ruling into the draft. It is not signed, and no code was changed.

One new finding needs a decision before the standing authorization: **the freeze wait, rehearsed as ruled, is about 91 h on this Mac, not 6 h.**
- The time is online CRPS family selection at M* = 1 024 over about 10 000 SELECTION rows; gamma is about 68 % of it.
- With the pod waiting through the freeze (option (a)), the rental is about 211 h and 462 USD.
- Without a pod-billed freeze it is about 120 h and 263 USD.
- The draft lists four options, (a)–(d), in §6 and chooses none.

Revision 1 is commit `78705fd`; revision 2 is the commit that adds this file.

## Ruling items and where they are written

| Ruling item | Draft revision 2 |
|---|---|
| 1 B1: option (a), floors 1 000 at 0.20–0.60, 0.75 out of `tail_cells` at 5 000, with the half-widths cited | §4 |
| 2 S4: 8 × 10 333, remainder unused | §2, §4 |
| 3 H2 at 0.85: declaration with 0.044 | §5, declaration 3 |
| 4 μ̂(16): K16 TRAIN 11, 29 × 10 000; about 16 000 at c = 16; ±1.55 % | §2, §5 |
| 5 S5 scope: TRAIN only at 10 000, SELECTION K16 at 1 000 | §2 |
| 6 S6: paired seeds and protocol, opening value as reference, own path, descriptive, 5 % reported only, standing authorization, plan compares (i) and (ii) | §5 |
| 7 The whole-rental cap replaces the 110 GPU-h figure | §7 |
| 8 A2: S3 adopted | §3 |
| 9 S11 gate at 1.5 × the planning half-width | §3, A3 |
| 10 Second copy: the researcher's action | §10 |
| B2 replacement of rules 2 and 7; q = 8; seeds 103 and 107 activated | §4 |
| B3: Wald interval; uniform speed factor on every model; closing ratio; labels to the reproducibility package and one sentence; A-1 unchanged; batch-means SE beside it | §5 |
| S1: K01 TRAIN 11, 29 × 1 000; SELECTION 47 × 800; 61 removed | §2 |
| M8: keep, Category A fix | §8 |
| Freeze wait rehearsed, expected value stated | §6: about 91 h |
| Balance figures per stage | §7: before DEV 162.1 USD (421.2 USD with option (a)); before FINAL 202.8 USD |
| Part 6 recomputed; pins listed again | §7, §9 |

## New numbers in revision 2

**μ̂(16):**
- About 16 000 completions at c = 16 in TRAIN, so the Wald relative SE is 0.79 % and the 95 % interval ±1.55 %.
- Batch-means SE in the planning world: 0.47 % per run of 10 000, against Wald 1.00 % and a true spread of 0.50 %. There is no server noise in that world.

**Time and cost (2.19 USD/h):**

| Part | Hours |
|---|---|
| DEV collect | 43.6 |
| FINAL collect | 68.9 |
| Setup to rehearsal | 6.2 |
| Exports | 1.4 |
| Freeze, option-dependent | 0 to 91 |

Contract count: 112 runs, 335 878 completions; the 4 S6 runs are added on top.

**Caps:**

| Stage | Cap |
|---|---|
| DEV collect | 56.7 h |
| FINAL collect | 89.6 h |
| Freeze, option (a) | 118.3 h |
| Whole rental | 166.6 h / 365 USD without a pod-billed freeze; 284.9 h / 624 USD with option (a) |

## Diff summary, revision 1 → revision 2

- **Draft record:** fully rewritten as revision 2; §11 of the draft gives the section-by-section changes.
- **Evidence, new:**
  - `scripts/freeze_bench.py`, `outputs/freeze-bench.json` (README §8);
  - `scripts/mu16_se.py`, `outputs/mu16-se.txt` (README §9).
- **Evidence, changed:**
  - `scripts/cost_model.py` (revision-2 run table; E1 P05 at 250 as in the contract), with `outputs/cost-model.txt` and `outputs/cost-main-by-stage.json` regenerated (README §10);
  - README §6 digests;
  - this report.
- **Unchanged:** the erratum. Its researcher line is still empty.

## Not verified

- The v4 freeze glue and S11 (neither exists).
- The CRPS cost on real rows (synthetic truth here).
- The batch-means SE on the real host.
- Option (c) of §6 (not measured).
- No tests were run, because no code changed.
