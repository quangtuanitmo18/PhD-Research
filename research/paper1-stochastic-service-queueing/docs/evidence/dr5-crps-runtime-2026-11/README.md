# Evidence bundle: D-R5 online CRPS runtime and subsample sizing (2026-11)

For `docs/decisions/2026-11-13-paper1-crps-runtime.md`. **Synthetic rehearsal data only. No real
measurements, no GPU, no FINAL data.** Engineering evidence; not scientific evidence about real
service times.

| File | Produced by | What it is |
|---|---|---|
| `score_rows.py` | session "Paper1 prior art simulators design", detached worktree at `4bfea9e` | Scores rehearsal SELECTION rows (E1 cells) with the four service families; writes per-row CRPS, error and seconds |
| `lognormal.json`, `lognormal.log` | `score_rows.py`, truth = lognormal (correctly specified) | 960 rows, wall 1,610 s |
| `gamma_stall.json`, `gamma_stall.log` | `score_rows.py`, truth = gamma with stall (misspecified) | 960 rows, wall 1,323 s |
| `analyse.py` | same session | Runtime by cap; selection stability on 2,000 seeded per-run stratified subsamples (selection rule mirrored from `select_service_family`) |
| `time_single.py`, `same_rows.py` | same session | Single-process re-timing of identical rows (pool slowdown check, bit-identity) |
| `bench_b1_speedup.py` | this session, at `c79ad0f` (b1 implementation) | Serial vs `crps_mixture_many` with 4 / 8 / 10 workers, synthetic M = 512 mixtures, 20 rows |

Copied unchanged from the producing session's scratchpad on 2026-11-14 (except
`bench_b1_speedup.py`, renamed from `bench_b1.py`). Run commands: see each file's docstring;
`bench_b1_speedup.py` runs as
`PYTHONPATH=<paper1 dir> .venv/bin/python bench_b1_speedup.py 20` (needs the `__main__` guard,
because the pool uses the spawn start method).

Results quoted in the record (§1, §2) come from these files. Not verified: real data may behave
differently. The M = 16 and M = 1,024 costs in the projection are extrapolated from the O(M²) fit
(M = 1,024 spot-checked once). The other session's pool timing ran at a load average up to 35.
