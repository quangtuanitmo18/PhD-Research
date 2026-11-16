# Paper 1 — spec v4: S11 (worlds W1–W3 end to end) and the wiring of S10 — plan with questions

- **Date:** 2026-11-16. Branch `feature/paper1-v4-model-layer`. **Status: plan only, no code.**
- **Q1 answered (researcher, chat, 2026-11-16):** S11 and the wiring of S10 gate DEV (G-lock),
  not the pilot, because the pilot fits no model. Condition: before the pilot the v4 analysis
  chain must exist for the diagnostic part — reading the v4 tree → μ̂(c), G, τ̂ and M1–M9 — so
  that G-pilot is met for it; model scoring and verdicts follow before DEV. Order: P4–P6 of the
  release / pod reading → diagnostic chain → pass 2 → pilot rental; S11 and S10 in parallel with
  the pilot analysis. Q2–Q10 are open.
- **Spec:** `docs/plans/2026-11-14-paper1-v4-model-layer-spec.md` §S10, §S11; DR-2 §8 (D-G1,
  D-G2); A-1 (display items); signature record §4 (S10 and S11 may change `analysis/main/` and
  its tests).
- **Acceptance of S11 (spec):** W1: μ̂(c) within 3 SE (3 % at the CL levels) and L1 `PASS`; W2:
  M3 `PASS`; W3: L1 `PASS` on the mean and `FAIL` on p99 at 0.92; every D-G2 check within 2 MC
  SE; outputs match the reference fixtures where defined; the full chain runs through the
  adapter and produces Tables 3–4 and Figs. 2–6 with units and labels.

## 1. What exists (read in the code; nothing run for this plan)

| Piece | State |
|---|---|
| Models: `analysis/main/queue_models.py` (`lps_stationary`, `lps_sojourn_cdf`, `simulate_scenario_lps` for L1 / L1-const, `simulate_scenario_state` for M3, `run_metrics`) | present, tested against the reference fixtures (stationary curves, μ of the worlds) |
| μ̂(c): `analysis/main/service_rate.py` (`occupancy_counts`, `estimate_mu`, reconstruction gate) | present; tested against `mu_hat.json` of the reference |
| Evaluation layer: `analysis/main/evaluation_v4.py` (`cell_errors`, `evaluate_cell`, per-seed t verdicts, H3, paired differences, E6 contrast, `lambda_max`, `build_report`) | present and unit-tested, **imported by nothing but its tests** |
| Gates and sample size: `analysis/preregistered/coverage_gates_v4.py`, `sample_size_open_loop.py` | present |
| Rehearsal: `analysis/rehearsal/` (`truth.py`, `pipeline.py`, `v3_tree.py`, `via_adapter.py`, `headline.py`, `run.py`) | **the v3 chain**: one FIFO server, families F1–F5, `evaluate_final` of v3, Table R and Figures R1–R2, v3 campaign ids, no admission event log in the tree |
| Adapter: `analysis/adapter/` (625 lines) | reads v3 trees; no branch for campaign v4, label-free rows or event trajectories |
| Reference: `tests/analysis/fixtures/v4_reference/` (μ̂, per-run errors 2 016 rows, verdicts 336 rows, curves) and the pinned archive (`paper1_reference_numerics.zip`, SHA-256 `bb716a1f…`, on this host under `Claude outputs/paper1-2026-11-14/05_reference_numerics/`) | the archive holds the world generators (`queueref/worlds.py`, `sim.py`) and its own end-to-end pipeline (`queueref/pipeline.py`); it uses numpy, pandas and scipy |

So S11 is not a test added on top of an existing v4 chain. **The v4 chain itself does not
exist**: nothing takes a campaign v4 tree to a v4 report. "Wiring S10" is that chain, and S11
is the three worlds that exercise it.

## 2. Proposed shape (three commits, each reviewable)

**Step A — worlds that write campaign v4 trees.** `analysis/rehearsal/worlds_v4.py`: W1
(birth–death LPS, exponential work, known μ(c)), W2 (K slots, service drawn at admission from
the known kernel), W3 (LPS with the capped lognormal N), with the central scenario of the
reference (τ(c), κ, MIX1 marks, N law). `analysis/rehearsal/v4_tree.py`: writes what the
runtime writes — ledger, bundles with request rows and observations, the admission-trace
sidecar of each run, the scenario freeze with the schedules, and since today the measurement
origin and the schedule evidence — so that `verify_run_evidence`, the reconstruction gate and
the measurement report of S8 run on a world tree as they will on the pilot tree.

**Step B — the v4 chain (the wiring of S10).** One entry point (proposed:
`analysis/main/pipeline_v4.py`, with a thin adapter branch for v4 trees): TRAIN rows and event
trajectories → length model (L-only hazard), service family and M3 kernel, μ̂(c), λ̂_cap →
frozen model bundle → FINAL gate → per run `run_metrics` on the measured side and the
finite-window predictions of L1-const, L1, M3-online and M3-oracle on the predicted side →
`evaluation_v4` (cell errors, per-seed t, verdicts, paired differences for H2 / H4, RQ3) →
report `paper1-final-evaluation-report-v4`. FINAL isolation as today: no FINAL row before the
freeze receipt verifies (the existing spy tests extended to the new entry point).

**Step C — display items and the verification suite.** Table 3, Table 4, Figs. 2–6 from the
v4 report (extension of `analysis/rehearsal/headline.py`), and one test per world with the
acceptance above, plus the D-G2 checks that are not yet tests of the production simulators.

## 3. Questions

| # | Question | Proposal | Why it is yours |
|---|---|---|---|
| Q1 | **Order against the pilot.** DR-2 §8 is titled "Verification before any GPU run". The pilot is a GPU run. Does S11 block the pilot, or only DEV? | S11 step A and the world checks on μ̂ and the models (already in the unit tests) do not block the pilot; steps B–C block DEV, not the pilot. The pilot needs P4–P6, pass 2 and the generator fix of today; nothing it measures is fitted. | Changes what is done first: S11 in full is several days; the pilot path is P4–P6 and pass 2. |
| Q2 | **Worlds: port the reference generators or write them again?** The archive has them, with numpy / scipy. | Re-implement in the style of `analysis/rehearsal` (the definitions are short and are in the archive's docstring), with their own seeded streams, and compare with the reference fixtures **statistically** (μ̂ within 3 SE of the true μ(c); per-cell verdicts equal to `verdicts.json`; mean errors within 2 MC SE of `runs_errors.json` aggregates), not bit for bit. | Bit-for-bit needs the reference's numpy streams and its simulator inside the repo, i.e. the oracle would be testing a copy of itself. A statistical match keeps the oracle independent, at the price of tolerance bands. |
| Q3 | **Dependencies.** May `analysis/rehearsal` use numpy (the event simulation of 6 loads × 6 seeds × 2 000 requests × 3 worlds, plus R replications per model, is slow in pure Python)? | Yes for `analysis/rehearsal` and its tests only, if numpy is already in `analysis/main/requirements.lock`; otherwise pure Python and the tests marked slow. To be checked before step A; no new dependency without your word. | A dependency of the analysis code is part of the frozen source digests. |
| Q4 | **Which stages does a world tree hold?** The reference has CL (k = 1, 2, 4, 8, 12, 16 × 2 seeds), OPEN-DEV (3 loads × 2 seeds), DEADLINE-CAL and FINAL E3 (6 loads × 6 seeds). Campaign v4 also has E1, E6 and E5 (3B). | Tree = the run ids of `nvidia-campaign-v4-dev` and the E3 runs of `nvidia-campaign-v4-main`, at reduced n (as the pilot rehearsal does through the attempt override). E6: one cell, to exercise the E6 contrast. Table 4 (3B): the same world with a second parameter set (τ scaled), recalibrated and zero-shot; W1 only. E1: generated because the length and S0 fits need it. | Decides how much of the campaign the rehearsal covers, and how long it runs. |
| Q5 | **n per run and replications.** Reference: 2 000 requests per FINAL run, 200 replications. | Tests: the reference sizes for W1 (the acceptance is stated at them), smaller for W2 / W3 if the verdicts are stable there; replications as the frozen queue policy (to be read). Slow tests marked as the repo marks them. Expected run time stated in the step-A report before step B. | Trade-off between run time of the suite and the tightness of "within 2 MC SE". |
| Q6 | **W3 expected to FAIL on p99 at 0.92.** The test asserts a `FAIL`. | Assert exactly the reference verdict per (world, model, load, metric), and name the H1 cell explicitly. | A test that asserts FAIL must be read as "the method detects the planted misfit", and I want that on record. |
| Q7 | **Adapter.** Its changes are not named in the signature record (S10 / S11 list `analysis/main/` and tests). | Treat the v4 branch of the adapter as part of S11 (it is analysis code and has no measurement path); v3 behaviour pinned by its existing tests. | Scope of the authorisation. |
| Q8 | **Figures.** Existing figures are hand-written SVG (no plotting library). A-1 wants Figs. 2–6 with Russian and English captions in the manuscript. | Rehearsal figures as SVG, English labels with units, marked "synthetic rehearsal"; captions and Russian text are manuscript work, not S11. | Editing the manuscript is not authorised; the figure code will be reused for it later. |
| Q9 | **M3-oracle and Fig. 5.** RQ3 needs M3 with the realised N (oracle) next to M3-online. | Both through the existing `simulate_scenario_state`, as v3 does; Fig. 5a (CRPS of S: B0 / online / oracle) from the existing probability scores. | Confirms that no new model code is expected in S11. |
| Q10 | **Old rehearsal.** `analysis/rehearsal` v3 files and `tests/analysis/test_rehearsal.py`. | Kept and untouched; v4 files are added next to them. | The v3 rehearsal is evidence of record for bundle v13. |

## 4. What I would do first, if Q1 is answered as proposed

P4–P6 of the release / pod reading and the pass-2 build (needs approval in chat), then the
pilot gates; S11 step A in parallel only in the sense of "next on this branch", then B and C
before DEV.

## 5. Risks

- Step B is where a quiet error would cost most: it decides which rows feed which fit. The
  FINAL spy tests and the split refusals of the estimators are the guard; they are extended
  first, before any chain code.
- "Match the reference" can be satisfied loosely. The tolerance bands of Q2 are written into
  the tests before the worlds are run, not after.
- Run time. If the three world tests take more than a few minutes each, they are marked slow
  and the default suite keeps one reduced world.

## 6. Answers to Q2–Q10 (researcher, chat, 2026-11-16)

| # | Answer |
|---|---|
| Q2 | Re-implement; statistical comparison. μ̂ within 3 SE of the true μ(c); mean errors within 2 MC SE of the aggregates of `runs_errors.json`; **per-cell verdicts equal `verdicts.json` exactly, no band**. |
| Q3 | numpy only if already in `analysis/main/requirements.lock`. **It is not** (the lock file states pure Python standard library, read 2026-11-16), so the worlds are pure Python and their tests are marked slow. No new dependency. |
| Q4 | Accepted, plus: every stage of the real v4 campaigns appears in the rehearsal tree with at least one run, so that the reader never meets a stage for the first time on real data. |
| Q5 | Accepted: W1 at the reference sizes; W2 / W3 smaller only if the verdicts are stable; replications per the frozen queue policy; expected run time in the step-A report, before step B. |
| Q6 | Accepted: the exact reference verdict per (world, model, load, metric) is asserted, the H1 cell is named, and **W1 L1 p99 at 0.92 = PASS is asserted too** (the method must not reject a correct model). |
| Q7 | Accepted: the v4 branch of the adapter is S11 scope (analysis code, no measurement path); clarifying line added to the signature record. |
| Q8 | Accepted; the figure code takes the label texts as parameters, so that the Russian manuscript version reuses it. |
| Q9, Q10 | Accepted. |

A consequence of Q2 and Q3 together, stated before any code: the reference fixtures were
produced at 2 000 requests per FINAL run and 200 replications with a numpy simulator. A pure
Python event simulation of three worlds at those sizes is slow, and "verdicts equal exactly"
leaves no slack for a cell whose reference interval ends near its tolerance: a re-implemented
world with other random streams can land on the other side by chance. The step-A report will
list, from `verdicts.json`, the cells whose interval end is within 2 MC SE of the tolerance,
before the worlds are run; if there are any, they are reported to the researcher rather than
tuned.

## 7. Diagnostic part of the chain, done before the pilot (2026-11-16)

`analysis/preregistered/diagnostics_v4.py`: campaign v4 tree → μ̂(c) (DR-2 R2.1–R2.9, TRAIN
runs of CL-MIX1 and OPEN-DEV, per model), G (R5.1–R5.2), τ̂ of each long open-loop run (DR-4
R4.6) with the sample-size projection when both pilot loads are present, and the measurement
checks M1–M9. Each section is `COMPUTED` or `NOT_COMPUTED` with a reason. No model is fitted
or scored. Tests: `tests/analysis/test_v4_diagnostics.py` (8) on a rehearsal of five pilot
runs at 120 requests.

Two points for the researcher:

- **Interval of G.** R5.2 asks for the delta method "over the CAP-CAL estimate and the
  per-mark means". The capacity report gives λ̂_cap as the lower end of a bracket and no
  standard error, so the interval here covers the per-mark means only, and G at both ends of
  the bracket is printed next to it. If a standard error of λ̂_cap is wanted, its definition is
  a decision.
- **Window of R2.3.** Taken from the first event of the run's trace segment to its last
  terminal event. The segment starts at the drained origin, so no running time precedes its
  first event and the counts D_c, τ_c for c ≥ 1 do not depend on where exactly the origin is
  placed before that event.

## 8. Near-threshold rule for the verdict comparison (researcher, chat, 2026-11-16; fixed before any world is run)

- A reference cell is **near-threshold** if |interval endpoint − tolerance| < 2 MC SE in
  `verdicts.json`.
- For a near-threshold cell the test accepts {reference verdict, `INCONCLUSIVE`}; every other
  cell must equal the reference verdict exactly.
- **Key cells must match exactly, with no exception:** H1 — L1, p99 at 0.92, in W1, W2 and W3;
  H4 — E[T] at the four loads at or below 0.75. If a key cell turns out to be near-threshold,
  that is reported to the researcher before anything else is done.
- The interval of G follows the erratum to DR-2 R5.2
  (`docs/decisions/2026-11-16-paper1-dr2-r52-g-interval-erratum.md`).
