"""S9 attempt-2 reproduction: SIGTERM to the fake server's process group at a fixed delay after launch,
production-style wait (5 s, poll 0.05 s), then SIGKILL. Reports time to group death and whether finally_end ran."""
import json, os, signal, subprocess, sys, tempfile, time
from pathlib import Path

T3 = Path(sys.argv[1]); delays = [float(x) for x in sys.argv[2].split(",")]; n = int(sys.argv[3])
admission = sys.argv[4] == "1"
PY = sys.executable
def group_alive(pgid):
    try: os.killpg(pgid, 0); return True
    except ProcessLookupError: return False
rows = []
port = 18100
for delay in delays:
    for i in range(n):
        port += 1
        rec = Path(tempfile.mkdtemp(prefix="rec-"))
        env = {"PATH": os.environ["PATH"], "HOME": "/tmp",
               "PYTHONPATH": f"{T3}/tests/t3_fake_vllm/server_pkg:{os.environ.get('P1_SRC', str(T3)+'/src')}",
               "FAKE_VLLM_RECORD_DIR": str(rec), "FAKE_VLLM_BASE_MS": "200", "FAKE_VLLM_PER_TOKEN_MS": "10"}
        if admission:
            env.update({"PAPER1_ADMISSION_ENABLED": "1", "PAPER1_ADMISSION_LOG_PATH": str(rec / "adm.jsonl")})
        argv = [PY, "-m", "vllm.entrypoints.openai.api_server", "--model", "/nonexistent", "--served-model-name", "main7b",
                "--host", "127.0.0.1", "--port", str(port), "--dtype", "bfloat16", "--tensor-parallel-size", "1",
                "--pipeline-parallel-size", "1", "--max-model-len", "8192", "--max-num-seqs", "16",
                "--max-num-batched-tokens", "8192", "--scheduling-policy", "fcfs", "--no-async-scheduling",
                "--enable-chunked-prefill", "--no-enable-prefix-caching", "--gpu-memory-utilization", "0.90",
                "--kv-cache-dtype", "auto", "--enable-per-request-metrics"]
        t_launch = time.monotonic()
        p = subprocess.Popen(argv, env=env, start_new_session=True, stdout=subprocess.DEVNULL,
                             stderr=open(rec / "stderr.log", "w"))
        time.sleep(delay)
        pgid = p.pid
        os.killpg(pgid, signal.SIGTERM); t0 = time.monotonic()
        dead = False
        while time.monotonic() - t0 < 5.0:
            p.poll()
            if p.returncode is not None and not group_alive(pgid):
                dead = True; break
            time.sleep(0.05)
        t_dead = time.monotonic() - t0
        if not dead:
            with __import__("contextlib").suppress(ProcessLookupError): os.killpg(pgid, signal.SIGKILL)
            p.wait()
        ev = [json.loads(l) for l in (rec / "server-events.jsonl").read_text().splitlines()] if (rec / "server-events.jsonl").exists() else []
        launch = json.loads((rec / f"launch-{p.pid}.json").read_text()) if (rec / f"launch-{p.pid}.json").exists() else None
        rows.append({"delay_s": delay, "trial": i, "term_dead": dead, "t_to_dead_s": round(t_dead, 2),
                     "signal_event": any(e["event"].startswith("signal_") for e in ev),
                     "finally_end": any(e["event"] == "finally_end" for e in ev),
                     "stale_pid": any(rec.glob("server-*.pid")), "launch_recorded_after_s":
                     round(launch["started_monotonic"] - t_launch, 2) if launch else None,
                     "stderr_tail": (rec / "stderr.log").read_text()[-160:].replace("\n", " | ")})
        print(json.dumps(rows[-1]), flush=True)
