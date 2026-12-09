# Paper 1 addendum of 2026-12-09 to the FEWER_SELECTION_RUNS record: how G2 reads a lost, replaced or topped-up OPEN-DEV run

- **Status:** SIGNED by the researcher on 2026-12-09 (version `abef56a`). Category B (it fixes which runs gate G2 reads). Content as accepted by the reviewer on 2026-12-09 (answer to Q39 of the post-signature batch plan, relayed by the researcher in chat). The reviewer asked for signature now, before P1, so the code can precede rehearsal (iii) R2 and G1.
- **Completes:** the signed record `2026-12-09-paper1-fewer-selection-runs-record.md` (version `0904b7c`, signed in `40adef8`) and WP5 §3 G2. Neither file is edited.
- **Why:** today `analysis.preregistered.wp5_gates.dev_wp5_inputs` reads only the DEV campaign and sets G2 to NOT_EVALUATED when any expected (cell, seed) of RHO040 / RHO075 / RHO092 × seeds 11 / 29 / 47 / 61 / 79 is missing (`G2_EXPECTED_CELLS`, `G2_EXPECTED_SEEDS`). A single lost OPEN-DEV run, even one with a COMPLETE replacement, therefore leaves the WP5 decision INCOMPLETE: no FROZEN_WP5, hence no M3 and no G5.

## 1. A replacement run stands in for the lost run

1. G2 (a)–(c) are computed on the COMPLETE OPEN-DEV main7b runs present.
2. A COMPLETE replacement run (campaign `nvidia-campaign-v4-dev-replacement`, SELECTION, seeds 127 → 131 → 137, record 1 §6.1 (a)) stands in the place of the lost run: same cell, and it fills that (cell, seed) slot in the completeness check.
3. The thresholds of G2 are unchanged.

## 2. A run that is still lost

1. When an OPEN-DEV run is still lost (the scope of the FEWER_SELECTION_RUNS record §1), G2 is computed on the runs present and carries the flag `FEWER_SELECTION_RUNS` with the lost run ids and, for each, the reason.
2. Each load (RHO040, RHO075, RHO092) must keep at least one run. Otherwise G2 is NOT_EVALUATED, as today.

## 3. The lost run's admission trace (descriptive only)

1. The admission trace of the lost run, the part recorded before it stopped, is reported separately: the number of scheduler decisions, the number of blocked decisions, `max_running`, and the number of preempted attempts.
2. It never enters the gate, and it never changes the G2 outcome.
3. Reason: a run lost to a timeout may be exactly the run that shows the behaviour G2 looks for.

## 4. A lost OPEN-DEV TRAIN run and the top-up (seed 113)

1. **Answer to the reviewer's question.** Yes, the same failure occurs.
   - The top-up campaign `nvidia-campaign-v4-dev-topup` holds OPEN-DEV RHO040 / RHO075 / RHO092 with seed 113 (TRAIN).
   - If an OPEN-DEV TRAIN run (seed 11 or 29) is lost, its (cell, seed) slot stays missing even when a COMPLETE seed-113 run of the same cell exists. G2 is then NOT_EVALUATED.
   - Worse, `dev_wp5_inputs` never reads the top-up campaign, so the seed-113 run is not even counted as the "extra seed" the code comment says it includes. The same holds for the replacement campaign.
   - (Inferred from reading `wp5_gates.py`, `configs/nvidia-campaign-v4-dev-topup.toml` and `analysis/main/pipeline_v4.py`; not run.)
2. **Rule.** The same rules apply to a lost OPEN-DEV TRAIN run:
   - A COMPLETE top-up run of the same cell (seed 113) stands in its place under §1.
   - Without one, §2 applies.
3. **Flag.** The flag stays `FEWER_SELECTION_RUNS` (one flag), and each lost run lists its split (TRAIN or SELECTION) next to its id and reason. This record does not extend the FEWER_SELECTION_RUNS rules for CRPS, mean preservation, G5 or H3 to TRAIN; those analyses read SELECTION only.
4. **Top-up run that replaces nothing.** A COMPLETE top-up run that stands in for no lost run is still read by G2 as an extra run, as WP5 §3 G2 already says ("extra seeds (top-ups) are included").

## 5. Rehearsal requirement

Rehearsal (iii) R2 must go through this path with the fake engine's real admission traces:

- one OPEN-DEV SELECTION run of main7b lost (PARTIAL `CLIENT_TIMEOUT_CONFIRMED_STOP`);
- one COMPLETE replacement;
- through to FROZEN_WP5.

The evidence bundle shows the G2 report with the replacement in the lost run's place and the descriptive trace of the lost run.

## 6. What this addendum does not change

- the G2 thresholds and K;
- G1, G3 and G4;
- the replacement rule and the top-up rule;
- the FEWER_SELECTION_RUNS rules for the SELECTION analyses;
- FINAL.

## 7. Not decided here (raised separately)

Outside G2, no analysis entry point reads the top-up campaign (`fit_dev_v4` reads the DEV campaign and the replacement campaign; `coverage_gates_v4` and G3 support read the DEV campaign only). A top-up collected for a failing gate would therefore never reach the gate it was collected for. This is raised as a separate question to the reviewer (Q41); this addendum only fixes G2.

## Sign-off

| Role | Name | Date | Words used |
|---|---|---|---|
| Reviewer | (relayed by the researcher in chat) | 2026-12-09 | content accepted in the answer to Q39; version `abef56a` reviewed again and recommended for signature without change (ruling on Q41–Q43) |
| Researcher | Nguyen Quang Tuan (quangtuanitmo18) | 2026-12-09 | "Nhà nghiên cứu ký phụ lục G2 2026-12-09 (bản abef56a)." (relayed in chat) |
