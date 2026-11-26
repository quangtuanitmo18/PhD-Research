#!/bin/sh
# Step-2 natural-length probe, pod side. Mirrors the harness's locked vLLM serving flags
# (src/paper1/nvidia_runtime.py:3017-3035, :3926-3955). No prompt or output text is logged
# (no --enable-log-requests / --enable-log-outputs).
set -u
D=/workspace/probe
export HF_HOME=/workspace/hf
export HF_HUB_OFFLINE=0
PY=/usr/bin/python3
cd "$D" || exit 1
echo "start $(date -u +%FT%TZ)" >> "$D/progress.log"
run_model() {
  name="$1"; repo="$2"; rev="$3"
  echo "$name server-start $(date -u +%FT%TZ)" >> "$D/progress.log"
  "$PY" -m vllm.entrypoints.openai.api_server \
    --model "$repo" --revision "$rev" --served-model-name "$name" \
    --host 127.0.0.1 --port 8000 --dtype bfloat16 \
    --tensor-parallel-size 1 --pipeline-parallel-size 1 \
    --max-model-len 8192 --max-num-seqs 16 --max-num-batched-tokens 8192 \
    --scheduling-policy fcfs --no-async-scheduling --enable-chunked-prefill \
    --no-enable-prefix-caching --gpu-memory-utilization 0.90 --kv-cache-dtype auto \
    --enable-per-request-metrics > "$D/vllm-$name.log" 2>&1 &
  spid=$!
  i=0
  until curl -sf http://127.0.0.1:8000/health > /dev/null; do
    i=$((i+1)); sleep 5
    if ! kill -0 "$spid" 2>/dev/null; then echo "$name server-died $(date -u +%FT%TZ)" >> "$D/progress.log"; return 1; fi
    if [ "$i" -gt 360 ]; then echo "$name server-timeout" >> "$D/progress.log"; kill "$spid"; return 1; fi
  done
  echo "$name server-ready $(date -u +%FT%TZ)" >> "$D/progress.log"
  "$PY" "$D/natural_length_probe.py" run --transfer "$D/probe-transfer.jsonl" \
    --base-url http://127.0.0.1:8000/v1 --model "$name" \
    --out "$D/results-$name.jsonl" --summary-out "$D/summary-$name.json" > "$D/client-$name.log" 2>&1
  echo "$name client-exit $? $(date -u +%FT%TZ)" >> "$D/progress.log"
  kill "$spid"; wait "$spid" 2>/dev/null
  sleep 10
}
run_model main7b Qwen/Qwen2.5-7B-Instruct a09a35458c702b33eeacc393d103063234e8bc28
run_model external3b Qwen/Qwen2.5-3B-Instruct aa8e72537993ba99e69dfaafa59ed015b17504d1
echo "DONE $(date -u +%FT%TZ)" >> "$D/progress.log"
