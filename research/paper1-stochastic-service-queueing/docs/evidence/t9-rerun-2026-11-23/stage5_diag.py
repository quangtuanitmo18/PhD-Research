"""T9 rerun diagnostic (2026-11-23): stage 5 of test_full_rental_day_chain_on_linux, run by hand on the
frozen pilot of the failed full-chain run (the rehearsal stage failed on the carried-over budget).
The body is the test's stage-5 code, unchanged except that it prints instead of asserting.
Not a gate result."""
import json, signal, subprocess, sys, time
from pathlib import Path
sys.path.insert(0, "/workspace/t3")
from tests.t3_fake_vllm import chain

scratch = Path("/workspace/t3-tmp/test_full_rental_day_chain_on_0/t3")
root, logs, record = scratch / "campaigns", scratch / "logs", scratch / "record"
camp = root / chain.CAMPAIGN_ID
env = chain.chain_env(scratch)
def bundles():
    return {p.parent.name: p.read_text() for p in sorted((camp / "raw").glob("*/bundle.json"))}
out = {}
t = time.monotonic()
argv = chain.reduced_pilot_collect_argv(root); penv = chain.reduced_pilot_env(env); ids = chain.pilot_run_ids()
out["argv"] = argv; out["ids"] = ids
proc = subprocess.Popen(argv, cwd=chain.PROJECT, env=penv, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
deadline = time.monotonic() + 3600
while time.monotonic() < deadline and proc.poll() is None:
    try: runs = chain.ledger(root)["runs"]
    except (OSError, ValueError, KeyError): runs = {}
    if runs.get(ids[0], {}).get("status") == "COMPLETE" and runs.get(ids[1], {}).get("status") == "STARTED":
        break
    time.sleep(2)
out["alive_before_sigterm"] = proc.poll() is None
if proc.poll() is None:
    proc.send_signal(signal.SIGTERM)
o, e = proc.communicate(timeout=900)
out["first_rc"] = proc.returncode; out["first_stderr_tail"] = e[-1500:]
(logs / "pilot-collect-1.log").write_text(f"rc={proc.returncode}\n{o}\n{e}")
first = bundles().get(ids[0])
r = subprocess.run(argv, cwd=chain.PROJECT, env=penv, capture_output=True, text=True, timeout=7200, check=False)
(logs / "pilot-collect-2.log").write_text(f"rc={r.returncode}\n{r.stdout}\n{r.stderr}")
out["resume_rc"] = r.returncode; out["resume_stderr_tail"] = r.stderr[-1500:]
runs = chain.ledger(root)["runs"]
out["statuses"] = {k: (v.get("status"), v.get("reason")) for k, v in runs.items() if k in ids}
out["first_bundle_kept"] = first is not None and bundles().get(ids[0]) == first
out["boot_ids_equal"] = all(v.get("boot_id_start") == v.get("boot_id_end") for v in runs.values() if v.get("status") == "COMPLETE")
out["ttft_delays"] = [json.loads(p.read_text()) for p in record.glob("ttft-delay-*.json")]
out["any_timed_out"] = any('"TIMED_OUT"' in x for x in bundles().values())
fault_ids = [f"{chain.CAMPAIGN_ID}-main7b-CL-MIX1-K01-NATURAL_EOS-seed11"]
fargv = argv[:-3] + [",".join(fault_ids), argv[-2], argv[-1]]
f = subprocess.run(fargv, cwd=chain.PROJECT, env={**penv, "FAKE_VLLM_METRICS_ERROR": "1"}, capture_output=True, text=True, timeout=7200, check=False)
(logs / "pilot-fault.log").write_text(f"rc={f.returncode}\n{f.stdout}\n{f.stderr}")
out["fault_rc"] = f.returncode; out["fault_stderr_tail"] = f.stderr[-800:]
out["orphan_server_pids"] = [p.name for p in record.glob("server-*.pid")]
out["seconds"] = round(time.monotonic() - t, 1)
print(json.dumps(out, indent=2, default=str))
