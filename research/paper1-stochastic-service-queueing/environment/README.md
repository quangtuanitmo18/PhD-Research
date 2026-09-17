# Environment evidence capture

Capture raw command output before a run is finalized. E0 embeds the allowed raw captures in `run.parquet` (`logs_json`) and computes their SHA-256 map in `checksums_json`; because `run.parquet` is itself covered by the bundle's `SHA256SUMS`, this retains the evidence in the immutable finalized bundle without dangling file references. Do not transcribe command output manually into the manuscript. Collection happens in the staging area before finalization.

## E0 environment manifest

Before starting E0, create a separate non-secret JSON manifest and pass it with `--environment-manifest`. It is deliberately separate from the narrowly scoped vLLM server qualification manifest. E0 rejects missing or malformed evidence before dispatching a request.

```json
{
  "model_revision": "immutable-revision-or-commit",
  "hardware_json": "{\"gpu_name\":\"NVIDIA H100\",\"gpu_uuid\":\"GPU-immutable-id\"}",
  "os_version": "captured OS version",
  "driver_version": "captured driver version or null for MLX",
  "cuda_version": "captured CUDA version or null for MLX",
  "power_thermal_settings_json": "{\"power_limit_w\":\"300\",\"thermal_state\":\"nominal\"}",
  "engine_version": "captured MLX-LM or vLLM version",
  "serving_config_json": "{\"max_num_seqs\":\"32\",\"scheduler_policy\":\"fcfs\"}",
  "raw_captures": {
    "linux_release": "NAME=Example Linux\\n",
    "nvidia_smi": "GPU 0: NVIDIA H100 (UUID: GPU-immutable-id)\\n",
    "cuda_version": "CUDA Version 12.8\\n",
    "vllm_version": "vLLM 0.25.0\\n"
  }
}
```

Every `*_json` value is a non-empty JSON object encoded as a string so it can be retained in the typed run record. The producer rejects duplicate keys at every JSON-object level, validates the object, and persists its canonical JSON representation rather than the input spelling. It accepts no arbitrary commands, names, external paths, or digest/reference objects: it accepts only the backend-specific capture keys below, stores their non-empty raw output (including its trailing command newline) unchanged, and recomputes the digest map itself. It rejects common credential-bearing keys and values; never include credentials, headers, tokens, private URLs, or launch arguments in captures.

The exact required structured keys and raw capture names are:

| Backend | `hardware_json` | `power_thermal_settings_json` | `serving_config_json` | `raw_captures` |
| --- | --- | --- | --- | --- |
| MLX | `platform`, `chip` | `power_mode`, `thermal_state` | `context_length`, `generation_mode` | `macos_version`, `system_info`, `mlx_version` |
| vLLM | `gpu_name`, `gpu_uuid` | `power_limit_w`, `thermal_state` | `max_num_seqs`, `scheduler_policy` | `linux_release`, `nvidia_smi`, `cuda_version`, `vllm_version` |

The model revision must differ from the model name and must not be a mutable alias. Engine versions must be concrete rather than placeholders. For vLLM, driver and CUDA versions are required, and `engine_version` must equal the qualified vLLM version. Readiness reparses the typed evidence with the same duplicate-key rejection, requires these exact key sets, normalizes surrounding whitespace only when classifying a capture as a path/reference, recomputes every capture hash over the unchanged stored output, and compares it with the embedded map.

## Mac / Apple Silicon / MLX pilot

```bash
sw_vers
uname -a
system_profiler SPHardwareDataType SPDisplaysDataType
python --version
python -m pip show mlx mlx-lm
python -c 'import mlx.core as mx; print(mx.__version__)'
```

Record the exact model identifier and immutable revision/commit (not a mutable tag), MLX/MLX-LM version, generation settings, and thermal/power conditions. Mac evidence supports harness and pilot work only.

## Linux / NVIDIA / vLLM main candidate

```bash
uname -a
cat /etc/os-release
nvidia-smi
nvidia-smi --query-gpu=name,uuid,driver_version,power.limit,temperature.gpu --format=csv,noheader
nvcc --version
python --version
python -m pip show vllm torch
python -c 'import vllm, torch; print(vllm.__version__); print(torch.version.cuda)'
```

Pin the model to an immutable revision/hash distinct from its mutable model name/tag. Record the exact non-empty hardware, power/thermal, serving, and capture fields above; concrete driver, CUDA, and engine versions; and the complete non-secret serving configuration needed by the experiment. The readiness gate rejects placeholders such as `latest`, `main`, `dev`, `unknown`, `unavailable`, and `not-installed`. Never place API keys, tokens, headers, private URLs, or credential-bearing launch arguments in the bundle.

## Per-request vLLM timing and overhead

Start the compatible vLLM server with exactly `--enable-per-request-metrics` for qualification, retain the sanitized version/flag/parser compatibility manifest, and run E0. The final streaming response must expose usage and the parser must observe per-request queue time, first-token-after-schedule time, and generation/decode time. The validator derives service and total time only from these reported durations; it does not infer missing server timing from client clocks.

For either backend, invoke E0 with its environment evidence:

```bash
paper1 e0 --base-url "$PAPER1_BASE_URL" --model "$PAPER1_MODEL" --backend "$PAPER1_BACKEND" \
  --protocol configs/protocol-v1.toml --seed 11 --output-root data/raw \
  --environment-manifest environment-evidence.json
```

For vLLM, also provide `--server-manifest` with its exact qualification evidence.

Before E3, run paired otherwise-identical vLLM measurements with metrics on and metrics off. Record the pinned configuration, workload/seed, sample policy, and resulting latency/throughput difference as the telemetry-overhead evidence. The metrics-off run is an overhead comparison, not evidence that can qualify server timing.
