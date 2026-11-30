# Task 6 report
Status: DONE. Commit e5cbbef (feat(paper1): D4 readers ...).
- measurement_report_v4.py: per usable run `budget_record = {run_timings_schema, record_age_max_ms}` (None for v1/missing/unreadable); no check row, RUN_CHECKS/CAMPAIGN_CHECKS untouched.
- N7 tool: new `build_row(outcome, timings, delay_s, rc, run_id)`; v2 rows give `record_writes_per_request` (not persist_calls_per_request), v1 keep `persist_calls_per_request`; new keys run_timings_schema, record_age_max_ms.
- t9_post_checks.py does not read run-timings; unchanged.
- Addendum 11.6: one Vietnamese line added.
- Tests: tests/test_d4_readers.py + tests/analysis/test_v4_send_queued_gap.py = 6 passed; tests/test_nvidia_v4_pilot_collect_e2e.py (calls build_report) = 26 passed; ruff clean.
- Brief's tests/test_measurement_report_v4*.py does not exist; used the two files above that exercise build_report.
- Red phase not run separately; full suite not run.
