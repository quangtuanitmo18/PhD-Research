# Task 7 report (D3)
Status: DONE_WITH_CONCERNS. Commit: see `git log -1` (fix(paper1): D3 capacity reason order ...).
Files: src/paper1/nvidia_capacity_cl.py (NeverAtKError, share_time_at_c), src/paper1/nvidia_capacity_qualification.py (evaluate_replicate), tests/test_d3_capacity_reason_order.py (5 tests).
Red: new tests failed at import (NeverAtKError missing); in a first partial run the evidence-first and ratio cases also failed on behaviour.
Green: new file 5 passed. Selection (check_probe, closed_loop, capacity_cl, d3, v4_cap_cal_label_free, estimate_v4_chain_scenarios, -k "not linux"): 119 passed, 2 skipped, 1 failed, 1 error.
The failure (test_rental1_measurement_report_unchanged) and the error (test_estimate_unresolved_on_a_forced_error_rate setup: PREFLIGHT_RELEASE_DIGEST_MISMATCH) are identical at HEAD without my change (verified by stashing src). The digest mismatch means any src edit needs the release re-cut.
No existing test asserted the old order (no guardrail 6 stop).
Behaviour note: evidence_errors now win even when the trace does not replay (before, a replay ValueError beat them); brief says evidence reasons stay first.
share_time_at_c uses _replay with k=sys.maxsize; share = time with running >= c over first-to-last event span.
ruff clean. Not pushed.
