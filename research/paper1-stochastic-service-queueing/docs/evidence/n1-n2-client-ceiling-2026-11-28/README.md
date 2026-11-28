# N1–N2 (reviewer ruling 2026-11-28): the load-generator ceiling of T9 on 2j

## N1: root cause, from the T9 bundle (`t9-2j-traces.tgz`, the replicates' `run-timings.json` and `observations.json`)

**Script and output:** `n1_persist.py` → `n1-persist.txt`; `n1_trace_diag.py` → `n1-trace-diag.txt`.

| Replicate | Requests | `persist()` calls per request | Median per call | Calls overlapping | `persist` busy share of the run | Achieved | Serialized bound 1 / Σpersist |
|---|---|---|---|---|---|---|---|
| Chain 7B rep 1 | 2 564 | 2.00 | 53.9 ms | 0 | 0.31 | 2.9 req/s | 9.4 req/s |
| Scenario UNRESOLVED rep 1 | 3 432 | 2.00 | 55.7 ms | 0 | **0.89** | 8.1 | 9.1 |
| Scenario DISAGREE rep 1 | 3 432 | 2.00 | 61.9 ms | 0 | **0.89** | 7.1 | 7.9 |
| Scenario PROBE rep 1 | 3 432 | 2.00 | 54.4 ms | 0 | **0.90** | 8.2 | 9.1 |
| In-process forced-error rep 1 | 532 | 2.00 | 38.6 ms | 0 | **0.91** | 10.7 | 11.8 |

### Verdict on the hypothesis: confirmed, with a measured cost of about 110 ms per request

**The serialized section.**
- `BudgetWatchdog.persist()` runs twice per request in the runtime's request path (`nvidia_runtime.py:8568` and `:8608`).
- Each call runs under the watchdog lock. It reloads `budget-usage.json` and the ledger check, then writes `budget-usage.json` through a temporary file and a rename (`:1623-1634`).
- Never two calls at once (0 overlaps in 26 000 calls).
- On the T9 pod those files sat on the network volume (`mfs#euro-3`, fuse): about 55 ms per call, so about 110 ms per request.

**Where the scenarios ran.**
- Wherever the client tried to exceed about 9 rps, the persist path was busy 89–91 % of the run.
- The achieved rate was about 0.9 of the serialized bound.
- The chain, at about 3 rps, used 31 % of it.

**Per request, not per token:**
- always exactly 2 calls per request;
- about the same duration whatever the output length (chain 7B: about 5.4 s requests; scenarios: about 1.2 s).

**Engine side, for completeness (`n1-trace-diag.txt`):**
- queue to schedule median 0.2 ms;
- the running count matches the client's in-flight count (scenarios mostly 8–11, chain mostly 15–16).

The server was not the limit.

## N2: client-only benchmark (`tests/t3_fake_vllm/client_ceiling.py`)

**The tool:**
- The harness's own `OpenAIStreamingBackend` (vLLM mode, HTTP SSE) against the fake vLLM server.
- Service time 0. **One SSE chunk per token** (`FAKE_VLLM_CHUNK_PER_TOKEN=1`, new and off by default; the server sent three chunks per request before).
- FIXED_LENGTH outputs of 32 and 1 024 tokens.
- Closed loop with k = 16 for 20 s.
- Open loop (Poisson) at doubling rates. "OK" means achieved ≥ 95 % of target and dispatch lag p99 < 50 ms; one retry is allowed.
- Plus `persist()` on a given campaign directory.

**Machines:**
- Mac (arm64, native);
- the 2j image in Docker Desktop (amd64 under emulation), so a lower bound for real amd64.

| | Mac | 2j container (emulated) |
|---|---|---|
| Closed loop, 32 tokens | 675 req/s, 21 600 chunks/s | 398 req/s, 12 700 chunks/s |
| Closed loop, 1 024 tokens | **260 req/s, 266 000 chunks/s** | **162 req/s, 166 000 chunks/s** |
| Open loop, highest OK rate, 32 tokens | 512 req/s | 256 req/s |
| Open loop, highest OK rate, 1 024 tokens | **128 req/s** | **64 req/s** |
| `persist()` median, local disk | 0.19 ms (bound about 2 600 req/s) | 0.17 ms (container disk), 0.65 ms (bind mount; bound about 770 req/s) |
| `persist()` median, T9 network volume (N1) | — | about 55 ms (bound about 9 req/s) |

**Per-request and per-token costs:**
- From 32 to 1 024 tokens, the client time per request grows by about 2.4 µs per chunk (Mac) and 3.7 µs per chunk (container).
- So the client's per-token cost is small. At a planned 3B rate of about 2.4 req/s with up to 1 024 tokens, it is about 2 500 chunks/s, against 166 000 chunks/s measured in the container.
- **The binding cost is per request and depends on the campaign disk:**
  - about 9 req/s on a network volume;
  - hundreds to thousands of req/s on a local disk.

**Data files:**
- `n2-mac.json`;
- `n2-2j-container-local.json`;
- `n2-2j-container-bindmount-persist.json`.

## What follows (inferred)

**Pilot 2 on an A100 pod.**
- ~~Rental 1 kept the campaign on the pod's own disk, so the persist bound there is expected in the hundreds of req/s or more.~~ **Corrected 2026-11-28 (N7):** rental 1's `/workspace` reported 189 153 GB free. It was a shared distributed filesystem like the T9 network volume, not a local disk. The persist bound there is unknown.
- N7 also shows that persist() is on the open-loop **send path**, not only a throughput bound (`../n7-persist-send-path-2026-11-28/README.md`).
- Step L1 (operator addendum §11.6, tightened) measures persist() and the dispatch lag on the campaign disk before qualify.

**T9-type runs on CPU pods** keep the campaigns on the network volume. Two remedies:
- the redesigned scenarios (N3) size themselves to half the measured ceiling;
- or T9b runs the T3 basetemp on the container disk.

## For the DEV image (recorded, not done)

**D3.** In the capacity qualification, report in this order:
1. the completion ratio first;
2. then `D16_BELOW_TARGET`, with the share of time at c = 16;
3. `TRACE_UNREPLAYABLE` only for a trace that cannot be replayed.

**Persist cost.** The request path persists the budget state twice per request under a lock, on the campaign disk. A cheaper path is a DEV-image question (Category A, needs the researcher's approval): for example, one persist per request, or a persist off the request path with the same crash guarantees.

## N3 check on the Mac (2026-11-28, verified by running)

Command: `pytest -q --gate --tb=short -rfEs -p no:cacheprovider tests/t3_fake_vllm/test_estimate_v4_chain_scenarios.py tests/test_local_fake_hardware_guard.py` (Python 3.12 venv). **13 passed, 2 skipped** in 1 091 s (`n3-mac-pytest.txt`).
- Ceiling measured at the scenario's start: 264 req/s (client; persist bound 1 435 req/s), so the scenario service time stays at the designed base 1 000 ms + 0.4 ms/token (`n3-mac-scenario-ceiling.json`).
- UNRESOLVED and the in-process forced-error test passed with unchanged assertions. DISAGREE and PROBE_TIMEOUT are Linux-only (decision 2026-11-21) and were skipped.
- Not verified here: the redesign on a slow campaign disk (the network-volume case). That is T9b.

**D4 (conditional, recorded 2026-11-28 by the reviewer's ruling; now triggered by N7).** N7 shows persist() on the path of every open-loop send. For the DEV image: take persist() off the per-request path, for example by persisting at a bounded interval or from a separate writer thread. Because this changes how the budget record is kept (what a crash can lose), it needs a **Category B note**, the reviewer and the researcher's signature before any code.
