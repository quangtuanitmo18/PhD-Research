# Pre-G1 full-suite run, 2026-12-10 (not G1)

Run by the controller overnight at the researcher's request ("run tests only"). Not G1: no official re-sync, no golden/rehearsal gate, interim (Q9) descriptor in place.

- Code: HEAD `a087865` (branch `feature/paper1-main-campaign-code`), worktree `.worktrees/paper1-main-campaign-code`, Python 3.12 `.venv`.
- Command (from P): `T3_HARNESS_VENV=<scratchpad>/t3-harness-venv-iii PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src:.:tests .venv/bin/pytest -q --tb=line -p no:cacheprovider --basetemp=/private/tmp/p1-pytest-full-1796878819 -rfE tests`
- Result: 94 failed, 5209 passed, 7 skipped, 5 deselected, 576 errors, 1:31:22.
- Disk: the run's own basetemp grew to 28 GB and the disk filled (`Errno 28`, "could not create numbered dir") near the end of `test_nvidia_workload*`; the watcher saw 14 GB free at 08:55 after the summary was printed. The basetemp was deleted afterwards (free 48 GB). Lesson for G1: at least ~35 GB free, or run the suite in parts with a basetemp per part deleted between parts.

## Classification

1. **Environment of this worktree (570 of the 670 failures + errors), inferred from the error messages:** every `tests/test_engine_overhead_*`, `tests/test_engine_event_*` and `tests/test_mlx_*` failure/error. The worktree has no `.venv-mlx` (579 `FileNotFoundError` on `.venv-mlx/lib/python3.12/site-packages/mlx_lm/server.py`; 41 "pinned installed source is unavailable"), no `data/interim/mei-overhead-prepared-…` (16). These suites need the main checkout's `.venv-mlx` and data; a symlink will not do (the source checks refuse symlinks). G1 must run them where those exist, or state that the MLX legacy suite was not run.
2. **Disk-full (92):** rerun of the 100 non-MLX failures with free disk: 92 passed (all `test_nvidia_workload*` disk errors, plus `test_continue_after_local_failure::test_recovery_checks_ignore_whole_ancestor_chain` and `test_d4_interrupt_race::…worker_winning…`, which had seen the controller's disk-watcher process in their process tree).
3. **Remaining 8 (rerun: 8 failed, 92 passed, 49.7 s):**
   - `release-assets-v1/workloads/` is untracked data present in the main checkout but not in this worktree (environment): `test_m2_challenger_adversarial::test_verify_all_36_skeleton_records_integrity_and_monotonicity`, `test_nvidia_calibration::test_estimate_cmd_auto_materializes_skeletons`, `test_nvidia_calibration::test_load_open_loop_skeletons_from_workload_and_records`, `test_nvidia_operator_workflow::test_estimate_open_loop_skeleton_loading_and_freeze_schedule_integration`, `test_nvidia_operator_workflow::test_runtime_config_distinct_model_and_workload_paths_through_consumers`, `test_nvidia_remediation_audit::test_t11_three_phase_campaign_end_to_end_pipeline_audit` (same cause through the transfer bundle).
   - G1 pins: `test_nvidia_release_v4_campaigns::test_descriptor_binds_every_v4_config` (`122 == 112`: record 1 set 122 runs; the pin needs that record cited); `test_release_hash_sync_tool::test_the_operator_guide_pins_the_current_file_count` (the operator guide still says 99 files; the interim descriptor tracks 104).
   - No other failure.
4. **Stale-descriptor IDs for the G1 report (reviewer request):** in this run the only descriptor-related failures left are those in 3 (`t11`, `test_descriptor_binds_every_v4_config`); the other t12 descriptor tests, the release_v4_campaigns staging/count tests and the two `--gate` chain tests did not fail under the interim descriptor `5a62753`. G1 must re-check all 13 IDs after the official re-sync.

## Second run, 2026-12-11: 4 parallel parts + 1 serial part (not G1)

- Code: HEAD `b5b0844`; same worktree and venv; port 8000 free; free disk 59–60 GB throughout (each part's basetemp deleted after it).
- Wall time 1 h 54 min (parallel phase 1 h 12 min, serial 42 min) — not faster than the 1 h 31 min sequential run, because the new slow `tests/analysis/test_s11_v4_run_world_gates.py` (`1257722`, 54 min of one part; runs whenever the file is named) dominated one part, and the CRPS tests already use several processes.
- Parallel parts: 5 309 passed, 7 failed, 1 error. Serial part: 1 043 passed, 72 failed, 500 errors (MLX/engine environment as before).
- New relative to the first run: `tests/test_t3_final_qualify_v4.py::test_final_qualify_on_the_fake_engine_with_the_init_campaign_manifest` (rc 2) and `tests/analysis/workload/test_pool_build.py::test_template_contract` (fixture error). Rerun alone: **2 passed** (17 min 34 s) — so both failed only under parallel load (the T3 test binds port 8000 and other parts were running; the pool test shares a fixture resource). Both now go to the serial part.
- Remaining failures, all known: environment (MLX/engine suites; `release-assets-v1/workloads` missing: m2_challenger, two calibration, two operator_workflow, t11) and the two G1 pins (`122 == 112`; operator guide's 99 files).
- For G1: run the slow world test as its own lane, start the parallel parts with it, and expect about 1 h 15 min wall time plus the MLX suites in the fresh worktree.
