# Record 1 sizing evidence (2026-12-07)

Numbers behind `docs/decisions/2026-12-07-paper1-pre-release-campaign-amendment.md` (record 1), reviewer ruling 2026-12-07 part A.

- `reviewer-ruling-2026-12-07.txt`: working English translation of the ruling relayed in chat (the Vietnamese original is in the chat).
- Planning world: the signed `docs/evidence/sample-size-planning-2026-12-04/scripts/s11_planning.py` with `world-cal-pilot2.json`, imported unchanged; `scripts/cadm_world.py` adds one line that records c_adm at admission and asserts that waits and totals equal `world_run` at ρ 0.20 and 0.92.
- Commands (Python 3.12 main venv for the world scripts; `python3 -I` for pricing), from this folder's `scripts/`, with `REC` = the Paper 1 directory of branch `feature/paper1-v4-run-limits`:
  - `$PY cadm_world.py $REC ../outputs/cadm_base.json 1000` (signed world, 1 000 replications of the full TRAIN design);
  - `RHO_NEW=0.217 $PY cadm_world.py … cadm_slowS.json 1000` (mean service time +8.5 %);
  - `PILOT_ROWS=pilot_rows_ts.json $PY cadm_world.py … cadm_shape3b.json 1000 shape3b` (3B service-time shape and 3B lengths); the PILOT_ONLY row dumps (`train_rows.json`, `pilot_rows_ts.json`, made by `load_pilot_rows.py` from `~/paper1-results/nvidia-campaign-v4-pilot-pilot2/analysis-extract-001`) are not committed (3.5 and 4.2 MB);
  - `crosscheck.py` (pilot runs vs world, 400 reps), `rhofit.py`, `table_a5d.py`, `pilot_status.py` (pilot failure counts);
  - `python3 -I price_a7.py $REC ../outputs/price_a7.json` (signed cost model `cost_model.py`, OV = 0, 2.19 USD/h).
- Bound: 5 % across-replication quantile of the simulated row count (one-sided 95 % prediction bound), per c level.
- All pilot inputs are PILOT_ONLY. No FINAL data were read. Computed by a subagent; the pricing output was re-run by the controller and matched.
