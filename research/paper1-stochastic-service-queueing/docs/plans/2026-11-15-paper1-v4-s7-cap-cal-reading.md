# Paper 1 — spec v4 S7 (Q7): reading of the CAP-CAL and DEADLINE-CAL workload path

- **Date:** 2026-11-15
- **Status:** READING REPORT for review, before any change. No code is changed by this document.
- **Principle to keep (researcher, 2026-11-15):** λ̂_cap must be estimated on the same MIX1 mark
  mixture that E3 uses, so that ρ_nom is the load of the workload under test.
- **Method:** a delegated read-only pass over `src/paper1/nvidia_calibration.py`,
  `src/paper1/nvidia_commands.py`, `src/paper1/nvidia_workload.py` and the tests, on `2a386ca`.
  The author re-read these points on `8b9561d`: the constants at `nvidia_calibration.py:1268-1279`,
  the pool choice (`:1729-1731`), the missing-weights refusal (`:1519-1527`), the pool
  composition tolerance (`:1420-1426`), `_request_spec` (`nvidia_commands.py:2320-2335`) and
  the DEADLINE-CAL request list (`:2674-2680`). The other references come from the delegated
  pass. No test was run for this document and no live path was executed.

## 1. How calibration gets its requests today

1. **Calibration draws nothing.** `select_cap_cal_prompt_pool` picks one already-built campaign
   run and uses its MEASUREMENT inventory rows, in order, as the pool. A run is a candidate only
   if it is NATURAL_EOS, its rows cover the four MIX1 marks in near-uniform proportion, the
   family check passes, and it has a single split label that is TRAIN or SELECTION. Among
   candidates: same model first, TRAIN before SELECTION, then the smallest run id
   (`nvidia_calibration.py:1729-1731`). The run's `workload_id` or stage is not looked at.
2. **Request i is pool row i mod len(pool)** (`nvidia_commands.py:2326`), with NATURAL_EOS and
   temperature 0. The index restarts at 0 for the closed-loop R0 measurement (16 clients, 30 s
   warm-up + 120 s window), for every Poisson probe (≈ rate × 120 s requests, at most seven
   probes) and for DEADLINE-CAL (1 100 requests at 0.40 · λ̂_cap, seed 101). All of them replay
   the same prefix of that one run's sequence.
3. **The mark mixture is checked on the whole pool only** (`_validate_mix1_pool_composition`:
   all four marks present, each share within 4·√(0.25·0.75/n) of 0.25). The mixture of the
   requests actually sent in R0, in each probe and in DEADLINE-CAL is neither recorded nor
   checked.
4. **Family weights are a hard requirement for a real-prompt pool.** A pool whose rows carry
   `l_bin` is refused without `mix1-weights.json` (`:1519-1527`), and with weights every row must
   carry a `family` whose realised share matches the weight. The family also enters the pool
   digest. A label-free tree has neither weights nor families, so every candidate is refused.
5. **The refusal is silent and late.** `estimate` turns it into exit code 2 with no message
   (`nvidia_commands.py:3681-3682`), and the pool is resolved only after the model server has
   been started.
6. **FINAL prompts cannot be used on the normal path** (a FINAL or mixed-split run is not a
   candidate). Two residual holes: an explicitly supplied `cap_cal` bundle whose rows have no
   split label is accepted and recorded as `UNLABELLED`; and the split is taken from the
   inventory row, not cross-checked against the slice.
7. **What is written.** `capacity-<model>.json` (R0, probes, λ̂_cap) and
   `deadline-cal-<model>.json` carry no workload information. The pool fingerprint goes to
   `capacity-workload-<model>.json`, which no code reads and which is not part of what the
   scenario freeze binds.

## 2. What changes in campaign v4 without anyone deciding it

1. **The pool source moves.** In v3-dev the first TRAIN MIX1 run by name was an OPEN-DEV run. In
   v4 it is `…-CL-MIX1-K01-NATURAL_EOS-seed11` (7B, 2 200 rows) and
   `…-CL-MIX1-3B-K01-NATURAL_EOS-seed11` (3B, 1 100 rows), only because "CL-" sorts before
   "OPEN-DEV-". The mark law is the same (uniform over the four marks, TRAIN cells); the
   realised sequence is that run's own stream.
2. **`estimate` always calibrates both models.** The production path builds runners for
   `main7b` and `external3b` whatever the campaign contains. Under order A this matters twice:
   running `estimate` in the 7B DEV directory would also calibrate 3B (through tokenizer
   equivalence, on 7B-run prompts); and running it in the 3B calibration directory would
   re-measure 7B and overwrite `capacity-main7b.json`, after which the 7B-copy check of the
   FINAL freeze refuses. There is no "this campaign's models only" mode on the production path.
3. **`nvidia-campaign-v4-final` has no candidate run** (all its MIX1 runs are FINAL), so
   `estimate` there finds no pool. That is consistent with the rule that FINAL uses verbatim
   copies of the DEV calibration, but it is an accident of the candidate rule, not a refusal.

## 3. Proposals (each needs a decision; none is implemented)

| # | Question | Proposal | Why |
|---|---|---|---|
| C1 | Label-free pool acceptance | For schema 1.3.0 only, an explicit label-free mode: the pool must carry `l_bin` and no `family`; the family-weight check is replaced by the existing four-mark composition check; fingerprint schema `paper1-cap-cal-workload-v3`, rule `UNIFORM_4_MARK_MIX1_LABEL_FREE`, no family in the pool digest. The default (no schema information) keeps refusing an L-bin pool without weights. | Finding 1.4. An opt-in keeps `test_cap_cal_bin_pool_without_weights_never_fails_open` and the v2/v3 fingerprints unchanged. |
| C2 | Which run is the pool | For 1.3.0 the pool run is named, not found by sorting: the OPEN-DEV run at ρ_nom = 0.40, seed 11, TRAIN, of the same model's calibration campaign (7B: `OPEN-DEV/RHO040`; 3B: `OPEN-DEV-3B/RHO075`, the only 3B open-loop TRAIN cell). | Finding 2.1. An open-loop MIX1 run is the same kind of workload as E3; the choice is then a stated rule. Alternative: keep the lexicographic rule and state that the pool is the CL-MIX1 K01 run. |
| C3 | Mixture of the requests actually sent | Record, per model, the realised mark counts of R0, of every probe and of DEADLINE-CAL in `capacity-workload-<model>.json`. Because request i is pool row i, the counts of any prefix are known before the server starts: check the prefixes of 1 100 rows (DEADLINE-CAL) and of the whole pool against the 4σ tolerance before starting, refuse otherwise. Probes and R0 have data-dependent lengths: recorded, not gated. | Finding 1.3 and the principle. A gate on a probe that has already run would waste a rented hour; a pre-check costs nothing. |
| C4 | Models calibrated by `estimate` | For a v4 campaign, calibrate only the models that have runs in that campaign: `v4-dev` → 7B; `v4-dev-3b` → 3B (the 7B files there are verbatim copies and are not touched); `v4-final` → explicit refusal ("FINAL uses the DEV calibration"); `v4-main` is not executed. | Finding 2.2 and 2.3; required by the 7B-copy check and by "FINAL equals DEV". |
| C5 | Late and silent refusal | Resolve and validate the pool before the model server is started, and print `estimate refused: <reason>` for a workload refusal. The exit code stays 2. | Finding 1.5. Stderr text only; proposed for every campaign. |
| C6 | Residual FINAL holes | For 1.3.0: an explicit `cap_cal` bundle without split labels is refused; the pool rows' split is checked against the bank (`TRAIN` only for calibration). | Finding 1.6. |
| C7 | The workload evidence is not bound | Add the SHA-256 of `capacity-workload-<model>.json` to the raw-file inventory that the scenario freeze binds, for 1.3.0. | Finding 1.7: today nothing ties the frozen λ̂_cap to the statement that it was measured on MIX1. This touches the freeze payload; it may be left for the pilot runbook if the reviewer prefers. |

Not proposed: a separate calibration split or separate calibration prompts. Calibration keeps
using TRAIN prompts of a TRAIN run, as today.

## 4. Where this would be tested

All of C1–C6 can be tested without assets or a server: in-memory `WorkloadBundle` /
`PromptSpecRecord` objects with `family=None` for the pool rules, and the fake-backend pattern
of `tests/test_cap_cal_construct_validity.py` (not digest-pinned; helpers to be copied into a new
file) for the live probe objects. `nvidia_calibration.py` and `nvidia_commands.py` are tracked by
the release hashes, so each change needs the hash sync.

## 5. Not verified

- No live path was executed and no asset tree was built; the statements are read from code,
  except two in-memory checks of the refusal messages made by the delegated pass.
- That `estimate` always builds runners for both models on the production path, and what a
  1.3.0 config without `slice_dir` would do in the builder, are read from code only.

## 6. Decisions (researcher, chat, 2026-11-15; text prepared in the review session)

All seven proposals accepted, with C2 changed and C3 specified.

- **C1** accepted: explicit label-free mode for 1.3.0; four-mark mixture check; the old default
  still refuses.
- **C2 changed.** The source is named as **OPEN-DEV ρ_nom = 0.75, seed 11, TRAIN for both
  models** (7B: `OPEN-DEV/RHO075`; 3B: `OPEN-DEV-3B/RHO075`). CAP-CAL replays the row sequence
  with its own probe rates, so the source run's ρ does not enter the measurement; one rule for
  both models is simpler to state. Continuity with v3 has no value (never run on a GPU).
- **C3** accepted with a fixed tolerance: the share of each mark in the replayed segment must be
  within ±3 percentage points of the MIX1 weight (0.25), for the DEADLINE-CAL segment (the
  first 1 100 rows) and for the whole pool. The check runs offline on the generated rows in the
  P3 dry run. If the named source fails, the same cell with **seed 29** (TRAIN) is used; this is
  fixed in P3, before any GPU run. The realised mark counts of R0, of each probe and of
  DEADLINE-CAL are recorded.
- **C4** accepted (required for order A). Consequence: since `v4-final` refuses `estimate`, the
  host-change CAP-CAL of R4.12 needs its own command writing to a separate
  qualification-evidence file, never to a freeze input; needed before the second rental (P6),
  not before the pilot.
- **C5, C6** accepted.
- **C7** accepted now, for schema 1.3.0 only.

Implementer's notes on these decisions (not reviewed):

- With 1 100 rows the standard deviation of a mark share is about 1.3 percentage points, so
  ±3 points is about 2.3 σ per mark; a correct uniform draw fails the DEADLINE-CAL check in
  roughly one case in twelve. That is what the seed-29 fallback is for. If seed 29 fails too,
  the tool refuses and reports both; no third source is defined.
- For 1.3.0 the ±3-point rule replaces the 4 σ pool tolerance of the v2/v3 check; v2/v3 keep
  theirs.
