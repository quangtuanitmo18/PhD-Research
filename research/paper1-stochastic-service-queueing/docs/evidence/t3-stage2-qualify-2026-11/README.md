# T3 stage 2: production qualify on the fake engine (Mac, 2026-11-21)

Engineering evidence only (Mac, Apple M4, Python 3.12.14). These numbers measure the harness and the
fake engine, not an A100 or vLLM.

## What ran

Each run used a fresh scratch campaign and the same chain an operator runs, each step in its own
process of the T3 harness venv (`paper1` editable from this worktree):

1. `prepare-operator-inputs.py init-campaign` (real weights receipt `~/paper1-builds/assets-qwen2.5-v1`);
2. `preflight` (`tests/t3_fake_vllm/mac_preflight.py`; the only seam, Mac probes in `FAKED_ON_MAC`);
3. `stage --hourly-rate-usd 2.19`, then install the active stage manifest and write a test signature;
4. `qualify`. The server is the fake vLLM (`tests/t3_fake_vllm`), a real subprocess per condition.

Fake service time: `FAKE_VLLM_BASE_MS=20`, `FAKE_VLLM_PER_TOKEN_MS=1`. The defaults (5 ms and 0.2 ms)
gave `CB_OVERHEAD_EXCEEDED` on burst32 for both models in the first manual run. **The signed gate is unchanged:**
C/B upper < 1.05; B/A within [0.95, 1.05].

A failed qualify persists no measurement rows (only `qualification-failure.json` with reasons). To see the
bounds in every run, `measure_qualify.py` runs qualify in-process with an observation-only wrapper on
`nvidia_qualification._paired_log_ratio_bounds`; the server is still a subprocess. Production
`paper1ctl qualify` (subprocess, no wrapper) is the test
`tests/test_t3_rental_day_chain.py::test_production_qualify_on_the_fake_engine`.

## Results: 5 runs (`bounds.jsonl`), all QUALIFIED, rc 0, 70 server launches each

Paired log-ratio 95 % upper bound of C/B (latency, makespan), per model/regime:

| run | qualify s | main7b b4 | main7b b32 | ext3b b4 | ext3b b32 | max C/B | min B/A lower | max B/A upper |
|---|---|---|---|---|---|---|---|---|
| 0 | 766.3 | 1.0118 / 1.0286 | 1.0027 / 1.0022 | 1.0023 / 1.0022 | 1.0081 / 1.0041 | 1.0286 | 0.9891 | 1.0111 |
| 1 | 763.8 | 1.0096 / 1.0093 | 1.0110 / 1.0102 | 1.0044 / 1.0039 | 1.0063 / 1.0070 | 1.0110 | 0.9852 | 1.0134 |
| 2 | 765.2 | 1.0120 / 1.0121 | 1.0034 / 1.0030 | 1.0037 / 1.0038 | 1.0060 / 1.0106 | 1.0121 | 0.9923 | 1.0099 |
| 3 | 763.6 | 1.0061 / 1.0054 | 1.0164 / 1.0173 | 1.0067 / 1.0062 | 1.0027 / 1.0024 | 1.0173 | 0.9745 | 1.0094 |
| 4 | 765.0 | 1.0070 / 1.0068 | 1.0046 / 1.0036 | 1.0115 / 1.0101 | 1.0040 / 1.0035 | 1.0115 | 0.9894 | 1.0130 |

Largest C/B upper bound over 5 runs: 1.0286, margin 0.021 to the gate. Smallest B/A lower bound: 0.9745,
margin 0.025. The qualify wall time with 70 server restarts was 763.6–766.3 s. Most of it is fake
service time; restarts are a small part.

Production test, one run via `paper1ctl qualify` subprocess: `1 passed in 782.50s`. It asserts:
- the venv's `paper1` is under this worktree's `src`;
- D5 hashing goes through the wrapper's `fake_installed` branch;
- `preflight_ok`;
- the signed hourly rate is in the authorization;
- the result is QUALIFIED with `main_allowed`;
- there were 70 launches, each with preflight's `effective_serving_config_sha256` and `PAPER1_CLOCK_DOMAIN_ID`;
- only the intended `FAKE_VLLM_*` keys were set;
- no orphan pid files remain.

## Fake-server defect found and fixed (test code only)

After the five runs, the cadence tests failed once:
`test_t3_fake_vllm_server.py::test_a_mid_stream_stall_is_recorded_as_timed_out` (normal request TIMED_OUT).
Under CPU load (10 × `yes`) it failed 9/10. With curl, short requests (8 tokens) hung even on an idle
machine.

Cause: the fake scheduler removed a request whose `done_at` had passed *before* the loop that
sets `first_token`. When the loop woke later than the decode window (8 × 0.2 ms = 1.6 ms), the handler
waited for `first_token` forever.

Fix: `first_token` is set when a request finishes (`server_pkg/.../api_server.py`). After the fix, 30/30
curl requests were fast and the stall test failed 0/10 under the same load; the test itself is unchanged.

The five bounds runs above used the pre-fix server. Their outputs (hundreds of tokens at 1 ms) leave a
long decode window, and all 70 × 5 launches completed QUALIFIED. The production chain test was rerun
after the fix (see the commit message).

## Not verified here

- The image run (stage 6).
- Stages 3–5.
- Whether the A100 margins are similar: the A100's service times are longer, so the fixed per-request cost is a smaller share.

Observation for later (no code change made): a failed qualify leaves the operator without the bounds,
so on the pod one cannot see how far a `CB_OVERHEAD_EXCEEDED` was from the gate.
