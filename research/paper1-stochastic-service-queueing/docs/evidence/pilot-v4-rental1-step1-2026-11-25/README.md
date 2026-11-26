# Pilot v4 rental 1 — final-plan step 1 additions (2026-11-25)

Items 1.2–1.5 are in `../pilot-v4-rental1-analysis-2026-11-25/` (reports, items-1-4). This bundle adds the following.

- **1.1** The second FAIL of the measurement report is the campaign check `SAMPLER_PAIR`. Its status is `INCONCLUSIVE`: the difference is 0.90 ms, with a 95 % interval of [−1.23, 2.66] against a 1 ms limit. The report maps it to FAIL, but it does not block, and the sampler stays on. The first FAIL is M4 in OPEN-DEV RHO040 seed 11.
- **1.6** N reproducibility at temperature 0 (`nrepro.py`, output in `n-reproducibility.txt`).
  - Method: prompts are matched across runs by `prompt_id` (from the workload skeleton). Only NATURAL_EOS rows with status COMPLETED count. The request body has temperature 0 (`src/paper1/backends/openai_stream.py:445-470`, config `temperature = 0.0`).
  - 7B: 2 182 prompts were served in more than one run. N differs for 120 of them (5.5 %).
  - Among the 188 with at least one natural stop, N differs for 120 (64 %). The median |ΔN| is 35 tokens and the maximum 420. 46 prompts flip between a cap hit and a natural stop.
  - 3B had no prompt served in more than one run.
  - All numbers are PILOT. No prompt or output text was read.
