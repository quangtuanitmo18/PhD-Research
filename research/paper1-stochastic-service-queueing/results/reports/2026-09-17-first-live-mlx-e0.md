# First live Mac/MLX E0 — 2026-09-17

Status: **PILOT_ONLY**. The actual local MLX server completed all 20 requests, and the independent readiness command accepted the finalized bundle as pilot-only. Main-backend qualification remains pending.

## Evidence

- Run ID: `e0-eaae8f016de047959d59529cf84c3aaf`.
- Raw bundle: `data/raw/e0-eaae8f016de047959d59529cf84c3aaf/`.
- Machine report: [readiness JSON](e0-eaae8f016de047959d59529cf84c3aaf-readiness.json).
- Environment manifest: [captured evidence](../../environment/live-e0-20260917T123744Z/environment-manifest.json).
- Server invocation: [exact argv and offline environment](../../environment/live-e0-20260917T123744Z/server-launch.json).
- Server packages: [pinned installed versions](../../environment/live-e0-20260917T123744Z/mlx-requirements.txt).
- Harness revision: `1fdec1afa06f303742ef4fa4b3ec9b8defa7aa10`; harness source was unchanged for this run.
- Protocol SHA-256: `34fcbdb333fd5b1bb4eeeb62e702931a1bb250c9bb68d5e5373408a2e6dff1c0`.
- Run interval: `2026-09-17 12:38:22.273477 UTC` to `2026-09-17 12:38:29.256404 UTC`.

## Actual platform and configuration

- MacBook Pro, Apple M4, 32 GB unified memory; macOS 26.5.2 (25F84).
- Separate server environment: `.venv-mlx`; harness remains in `.venv`.
- MLX-LM `0.31.3`, MLX and MLX Metal `0.32.2`; full dependencies are pinned in the evidence above.
- Existing cached model: `mlx-community/Qwen2.5-3B-Instruct-4bit`.
- Snapshot: `4f83f8f146fdf28b512a06562b671d7af4fab457`; requests used the absolute snapshot path. No new model download was needed.
- Eleven snapshot files were hashed; weight file size is 1,736,293,090 bytes. Files backed by SHA-256-named cache blobs were compared against those names.
- Local endpoint: `http://127.0.0.1:8080/v1`; server was stopped after validation.
- Seed 11; one sequential sanity request plus 19 precomputed open-loop burst arrivals; temperature 0; output cap 16; natural EOS.
- MLX server settings: decode concurrency 4, prompt concurrency 1, prefill step 512, prompt cache capacity 0. These server capacities are not measurements of admitted per-request concurrency.
- The context value 32768 is the model's `max_position_embeddings`, not an independently enforced server limit.
- No warm-up request was excluded. This is the E0 smoke workload, not a stable latency benchmark.

## Verification results

| Check | Result |
| --- | --- |
| Attempted / retained / completed | 20 / 20 / 20 |
| Failed requests | 0 |
| Metric qualification | 20 `CLIENT_ONLY` |
| Observed input tokens per request | 35 |
| Observed output tokens per request | 2 |
| Client receive timestamps and total durations | Present for every request |
| Server queue/service/total time and server deadline indicator | Null for every request |
| Maximum outstanding client attempts | 19 |
| Run / requests / iterations Parquet SHA-256 | All match `SHA256SUMS` |
| Readiness result | `PILOT_ONLY`, `ready=false` |

The readiness reason is `MLX is pilot-only and not main-ready`; no additional blocking reasons were reported. Readiness covers exact Arrow schemas, IDs, accounting, timing, token constraints, protocol digest and captured environment evidence. It did not modify the finalized bundle.

## Boundaries and next work

The E0 request builder still sets `expected_input_tokens=4`, whereas the model's actual chat-formatted usage is 35 tokens. Both values are retained separately, so no measured value was replaced. Before workload-controlled WP2/E1 collection, construct prompts using this exact tokenizer and chat template and verify the target lengths. Do not treat this run as a four-token workload cell.

Power settings and power-source output were captured. `pmset` reported no recorded thermal/performance warning; this does not establish a GPU temperature or sustained thermal stability. E0 ran with the Mac's existing power settings.

Twenty very short requests do not support p95/p99 claims, a fitted service distribution, an arrival-load performance study, or queueing-model validation. MLX provides client timing here; server-side W/S/T, main NVIDIA/vLLM E0, overhead calibration and main-platform protocol approval are still pending.

## Re-run

Start the server with the recorded argv and offline environment in `server-launch.json`. Use the snapshot path from that file as `PAPER1_MODEL_SNAPSHOT`, then capture a fresh environment manifest for a new run. Do not reuse the earlier power/thermal capture as fresh evidence.

```bash
.venv/bin/paper1 e0 \
  --base-url http://127.0.0.1:8080/v1 \
  --model "$PAPER1_MODEL_SNAPSHOT" \
  --backend mlx --protocol configs/protocol-v1.toml \
  --seed 11 --requests 20 --output-root data/raw \
  --environment-manifest "$PAPER1_FRESH_ENVIRONMENT_MANIFEST"

.venv/bin/paper1 validate-readiness \
  --run-dir "$PAPER1_NEW_RUN_DIR" --backend mlx
```

Server options were checked against the installed `mlx_lm.server --help` and the [official MLX-LM server documentation](https://github.com/ml-explore/mlx-lm/blob/main/mlx_lm/SERVER.md). No source-code changes were needed to complete this live run.
