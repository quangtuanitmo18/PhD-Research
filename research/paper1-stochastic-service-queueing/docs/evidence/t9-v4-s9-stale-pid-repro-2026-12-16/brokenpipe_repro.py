"""Parent holds the server's stdout pipe (stderr=STDOUT), as nvidia_runtime.start_server does; the parent is
SIGKILLed (the chain's D-1 stage); then the server's group gets SIGTERM with a 5 s wait (stop-owned)."""
import json, os, signal, subprocess, sys, tempfile, time
from pathlib import Path
T3 = sys.argv[1]; mode = sys.argv[2]  # "kill_parent" or "keep_parent"
rec = Path(tempfile.mkdtemp(prefix="rec-"))
env = {"PATH": os.environ["PATH"], "HOME": "/tmp",
       "PYTHONPATH": f"{T3}/tests/t3_fake_vllm/server_pkg:{os.environ['P1_SRC']}",
       "FAKE_VLLM_RECORD_DIR": str(rec), "PAPER1_ADMISSION_ENABLED": "1", "PAPER1_ADMISSION_LOG_PATH": str(rec / "adm.jsonl")}
flags = ["--model", "/nonexistent", "--served-model-name", "main7b", "--host", "127.0.0.1", "--port", "18300",
         "--dtype", "bfloat16", "--tensor-parallel-size", "1", "--pipeline-parallel-size", "1", "--max-model-len", "8192",
         "--max-num-seqs", "16", "--max-num-batched-tokens", "8192", "--scheduling-policy", "fcfs", "--no-async-scheduling",
         "--enable-chunked-prefill", "--no-enable-prefix-caching", "--gpu-memory-utilization", "0.90",
         "--kv-cache-dtype", "auto", "--enable-per-request-metrics"]
parent_code = f"""
import subprocess, sys, threading, time, os
p = subprocess.Popen({[sys.executable, '-m', 'vllm.entrypoints.openai.api_server'] + flags!r}, env={env!r},
                     start_new_session=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
print(p.pid, flush=True)
threading.Thread(target=lambda: [None for _ in p.stdout], daemon=True).start()
time.sleep(3600)
"""
par = subprocess.Popen([sys.executable, "-c", parent_code], stdout=subprocess.PIPE, text=True)
spid = int(par.stdout.readline()); time.sleep(1.5)
if mode == "kill_parent":
    par.kill(); par.wait()
time.sleep(0.2)
os.killpg(spid, signal.SIGTERM); t0 = time.monotonic(); dead = False
while time.monotonic() - t0 < 5.0:
    try: os.killpg(spid, 0)
    except ProcessLookupError: dead = True; break
    time.sleep(0.05)
t = time.monotonic() - t0
if not dead:
    try: os.killpg(spid, signal.SIGKILL)
    except ProcessLookupError: pass
if mode == "keep_parent": par.kill(); par.wait()
ev = [json.loads(l)["event"] for l in (rec / "server-events.jsonl").read_text().splitlines()] if (rec / "server-events.jsonl").exists() else []
print(json.dumps({"mode": mode, "dead_within_5s": dead, "t_s": round(t, 2), "events": ev,
                  "stale_pid": [p.name for p in rec.glob("server-*.pid")]}))
