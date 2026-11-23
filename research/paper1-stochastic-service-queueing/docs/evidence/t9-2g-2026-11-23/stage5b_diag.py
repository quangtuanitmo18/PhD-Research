"""T9 on image 2g (2026-11-23): diagnostic for the rest of stage 5 of test_full_rental_day_chain_on_linux,
run by hand on the same campaign after the test failed at line 192 (resume refused with PORT_IN_USE:
the server of the SIGTERMed collect survived). Not a gate result.
Order: stop-owned (as the guide does before a resume), then the test's own resume argv, then the test's
remaining stage-5 checks and its /metrics-fault run, all with the test's chain helpers; it prints instead
of asserting."""
import json, subprocess, sys, time
from pathlib import Path
sys.path.insert(0, "/workspace/t3")
from tests.t3_fake_vllm import chain

scratch = Path("/workspace/t3-tmp/test_full_rental_day_chain_on_0/t3")
root, logs, record = scratch / "campaigns", scratch / "logs", scratch / "record"
camp = root / chain.CAMPAIGN_ID
env = chain.chain_env(scratch)
out = {}

def run(argv, extra_env=None, name=None, timeout=7200):
    r = subprocess.run(argv, cwd=chain.PROJECT, env={**env, **(extra_env or {})}, capture_output=True, text=True,
                       timeout=timeout, check=False)
    if name:
        (logs / f"{name}.log").write_text(f"rc={r.returncode}\n{r.stdout}\n{r.stderr}", encoding="utf-8")
    return r

def vllm_procs():
    p = subprocess.run(["bash", "-c", "ps -eo pid,ppid,args | grep vllm.entrypoints | grep -v grep"], capture_output=True, text=True)
    return p.stdout.strip()

out["before_stop_owned_procs"] = vllm_procs()
s = chain.paper1ctl(["stop-owned", "--campaign", chain.CAMPAIGN_ID, "--root", str(root)], env, logs / "diag-stop-owned-1.log", 600)
out["stop_owned_1"] = {"rc": s.returncode, "stdout": s.stdout[-1500:], "stderr": s.stderr[-800:]}
out["after_stop_owned_procs"] = vllm_procs()
out["port_free_after_stop_owned"] = chain.lifecycle_port_free()

argv = chain.reduced_pilot_collect_argv(root)
penv = chain.reduced_pilot_env(env)
ids = chain.pilot_run_ids()
t = time.monotonic()
r = subprocess.run(argv, cwd=chain.PROJECT, env=penv, capture_output=True, text=True, timeout=7200, check=False)
(logs / "diag-pilot-collect-3.log").write_text(f"rc={r.returncode}\n{r.stdout}\n{r.stderr}", encoding="utf-8")
out["resume_rc"], out["resume_s"], out["resume_stderr_tail"] = r.returncode, round(time.monotonic() - t), r.stderr[-2000:]
runs = chain.ledger(root)["runs"]
out["statuses"] = {k: (v.get("status"), v.get("reason")) for k, v in runs.items()}
out["boot_ids_equal"] = all(v.get("boot_id_start") == v.get("boot_id_end") for v in runs.values() if v.get("status") == "COMPLETE")
out["ttft_delays"] = [json.loads(p.read_text()) for p in record.glob("ttft-delay-*.json")]
out["timed_out_in_bundles"] = [p.parent.name for p in (camp / "raw").glob("*/bundle.json") if '"TIMED_OUT"' in p.read_text()]
out["after_resume_procs"] = vllm_procs()

fault_ids = [f"{chain.CAMPAIGN_ID}-main7b-CL-MIX1-K01-NATURAL_EOS-seed11"]
fault_argv = argv[:-3] + [",".join(fault_ids), argv[-2], argv[-1]]
f = subprocess.run(fault_argv, cwd=chain.PROJECT, env={**penv, "FAKE_VLLM_METRICS_ERROR": "1"}, capture_output=True, text=True, timeout=7200, check=False)
(logs / "diag-pilot-fault.log").write_text(f"rc={f.returncode}\n{f.stdout}\n{f.stderr}", encoding="utf-8")
out["fault_rc"], out["fault_stderr_tail"] = f.returncode, f.stderr[-2000:]
out["after_fault_procs"] = vllm_procs()
out["port_free_after_fault"] = chain.lifecycle_port_free()
s2 = chain.paper1ctl(["stop-owned", "--campaign", chain.CAMPAIGN_ID, "--root", str(root)], env, logs / "diag-stop-owned-2.log", 600)
out["stop_owned_2"] = {"rc": s2.returncode, "stdout": s2.stdout[-1500:], "stderr": s2.stderr[-800:]}
out["after_stop_owned_2_procs"] = vllm_procs()
runs = chain.ledger(root)["runs"]
out["statuses_final"] = {k: (v.get("status"), v.get("reason")) for k, v in runs.items()}

we = {}
for p in sorted(camp.rglob("warmup-evidence.json")):
    d = json.loads(p.read_text()).get("warmup_evidence", {})
    we[str(p.relative_to(camp))] = {k: d.get(k) for k in ("warmup_rule", "converged", "engine_warmth_gate", "engine_warmth_ratio",
                                                          "drift_role", "relative_latency_drift", "relative_rps_drift",
                                                          "queue_depth_drift", "completed_requests", "warmup_min_requests")}
out["warmup_evidence"] = we
fails = {}
for p in sorted(camp.rglob("*failure*.json")):
    try:
        d = json.loads(p.read_text())
    except ValueError:
        continue
    fails[str(p.relative_to(camp))] = {k: d.get(k) for k in ("reason", "reason_code", "detail") if k in d}
out["failure_artifacts"] = fails
Path("/workspace/stage5b/result.json").write_text(json.dumps(out, indent=2, default=str) + "\n")
print(json.dumps({k: out[k] for k in ("stop_owned_1", "port_free_after_stop_owned", "resume_rc", "statuses", "fault_rc", "port_free_after_fault", "stop_owned_2")}, indent=1, default=str))
