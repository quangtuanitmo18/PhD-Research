# W-1 measurability simulation (2026-11-23)

Evidence for the draft amendment
`docs/decisions/2026-11-23-paper1-v4-warmup-w1-measurability-amendment.md` (not signed).

| File | What |
|---|---|
| `mlx_per_token_availability.py`, `mlx-per-token-availability.json` | Requests without a per-token time in the MLX WP2a data, per mark: 0 / 1,360 (M = 32: 0/880; M = 128: 0/240; M = 512: 0/240). Rule-of-three upper bounds 0.34 % and 1.25 %. |
| `w1_measurability_sim.py` | The simulation. It imports the signed study's model (`../warmup-sim-2026-11-23/warmup_rule_sim.py`) unchanged; only the mark is attached to each drawn length. |
| `results.json` | Per-cell rates: warm engine 48 cells × 1,000 trials; cold engine 64 cells × 500 trials. |
| `summary.txt` | The tables the note quotes. |
| `run.log` | Each cell as it finished, then the exit code and end time (UTC). Started 2026-11-23T15:40:46Z. |

Reproduce from this directory:

```bash
/Users/quangtuan/Workspace/University/PhD/research/paper1-stochastic-service-queueing/.venv/bin/python w1_measurability_sim.py 1000 500
```

The MLX table needs the repository root of the main checkout (where `data/interim/` is):

```bash
/Users/quangtuan/Workspace/University/PhD/research/paper1-stochastic-service-queueing/.venv/bin/python mlx_per_token_availability.py /Users/quangtuan/Workspace/University/PhD/research/paper1-stochastic-service-queueing
```

Seeds are fixed (warm cells from 20261125, cold cells after them), so a rerun gives the same numbers.
This is a model study: the engine, the missingness (independent per request) and the cold model are
assumptions, as in the signed study. It is not NVIDIA evidence.
