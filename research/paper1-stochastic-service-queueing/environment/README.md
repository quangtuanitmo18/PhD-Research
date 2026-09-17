# Environment evidence capture

Capture raw command output before a run is finalized and retain it as checksummed evidence in that run bundle (for example under `environment/`). Do not transcribe command output manually into the manuscript. The finalized bundle is immutable; collection happens in its staging area before finalization.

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

Pin the model to an immutable revision/hash distinct from its mutable model name/tag. Record non-empty hardware, power/thermal, serving, workload, warm-up, logs, and checksums JSON objects; concrete driver, CUDA, and engine versions; plus the complete non-secret serving configuration: quantization, tensor parallelism, KV-cache settings, scheduler policy, and generation parameters. The readiness gate rejects placeholders such as `latest`, `main`, `dev`, `unknown`, `unavailable`, and `not-installed`. Never place API keys, tokens, headers, private URLs, or credential-bearing launch arguments in the bundle.

## Per-request vLLM timing and overhead

Start the compatible vLLM server with exactly `--enable-per-request-metrics` for qualification, retain the sanitized version/flag/parser compatibility manifest, and run E0. The final streaming response must expose usage and the parser must observe per-request queue time, first-token-after-schedule time, and generation/decode time. The validator derives service and total time only from these reported durations; it does not infer missing server timing from client clocks.

Before E3, run paired otherwise-identical vLLM measurements with metrics on and metrics off. Record the pinned configuration, workload/seed, sample policy, and resulting latency/throughput difference as the telemetry-overhead evidence. The metrics-off run is an overhead comparison, not evidence that can qualify server timing.
