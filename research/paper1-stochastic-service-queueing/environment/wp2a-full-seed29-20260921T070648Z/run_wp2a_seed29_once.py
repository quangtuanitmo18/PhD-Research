"""One-off supervised invocation of the existing pilot CLI. No model/config changes."""
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import time
from datetime import datetime, timezone

PROJECT = Path("/Users/quangtuan/Workspace/University/PhD/.worktrees/paper1-wp0-wp1/research/paper1-stochastic-service-queueing")
CAPTURE = Path("/tmp/capture_wp2a_seed11_environment.py")
POST = Path("/tmp/capture_wp2a_seed11_post.py")

def save(path, value):
    with path.open("x") as stream:
        stream.write(json.dumps(value, sort_keys=True, separators=(",", ":")) + "\n")

def probe(args):
    try:
        r = subprocess.run(args, capture_output=True, text=True, timeout=10)
        return r.returncode, re.sub(r" \(id=\d+\)", "", r.stdout + r.stderr)
    except subprocess.TimeoutExpired:
        return 124, "capture command timed out"

def check_state(capture):
    ps, power = probe(["/usr/bin/pmset", "-g", "ps"])
    ts, thermal = probe(["/usr/bin/pmset", "-g", "therm"])
    reason = None
    if ps != 0 or "Now drawing from 'AC Power'" not in power:
        reason = "AC_POWER_NOT_CONFIRMED"
    if capture.positive_thermal_warning(thermal):
        reason = "POSITIVE_THERMAL_WARNING"
    return dict(at_utc=datetime.now(timezone.utc).isoformat(), power_status=ps,
                power=power, thermal_status=ts, thermal=thermal,
                thermal_warning=True if capture.positive_thermal_warning(thermal) else None,
                stop_reason=reason)

def interrupt_child(child):
    if child is not None and child.poll() is None:
        child.send_signal(signal.SIGINT)
        try:
            child.wait(timeout=45)
        except subprocess.TimeoutExpired:
            child.terminate()
            try:
                child.wait(timeout=10)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait(timeout=10)

def main():
    os.chdir(PROJECT)
    def terminate_requested(signum, frame):
        raise KeyboardInterrupt("termination requested")
    signal.signal(signal.SIGTERM, terminate_requested)
    spec = importlib.util.spec_from_file_location("capture", CAPTURE)
    capture = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(capture)
    offline = os.environ | {"HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1",
                           "HF_HUB_DISABLE_TELEMETRY": "1", "PYTHONDONTWRITEBYTECODE": "1"}
    if probe(["lsof", "-nP", "-iTCP:8080", "-sTCP:LISTEN"])[0] != 1:
        raise RuntimeError("Port8080 not confirmed unused; no process stopped")
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    tag = "wp2a-full-seed29-" + stamp
    evidence = Path("environment") / tag
    output = Path("data/interim") / tag
    independent = Path("results/reports") / (tag + "-independent")
    if independent.exists() or independent.is_symlink():
        raise RuntimeError("Independent report destination already exists")
    subprocess.run([".venv/bin/python", str(CAPTURE), str(evidence)],
                   check=True, env=offline, timeout=180)
    state = check_state(capture)
    save(evidence / "launch-state.json", state)
    if state["stop_reason"]:
        raise RuntimeError("Safety gate: " + state["stop_reason"])
    output.mkdir(exist_ok=False)
    for path in (Path(__file__), CAPTURE, POST):
        with (evidence / path.name).open("xb") as stream:
            stream.write(path.read_bytes())
    prepared = Path("data/interim/wp2a-prepared-v1")
    bank = prepared / "seed-29"
    inventory = [".venv/bin/paper1", "pilot-inventory", "--pilot-config", str(prepared / "pilot-config.toml"),
                 "--prompt-bank", str(bank / "measurement-prompts.json"),
                 "--planned-workload", str(bank / "measurement-plan.json"), "--seed", "29"]
    with (evidence / "inventory.log").open("x") as log:
        subprocess.run(inventory, check=True, stdout=log, stderr=subprocess.STDOUT, env=offline, timeout=30)
    cmd = [".venv/bin/paper1", "pilot-run", "--base-url", "http://127.0.0.1:8080/v1",
           "--model", capture.MODEL, "--protocol", str(prepared / "protocol.toml"),
           "--pilot-config", str(prepared / "pilot-config.toml"),
           "--prompt-bank", str(bank / "measurement-prompts.json"),
           "--warmup-prompt", str(bank / "warmup-prompt.json"),
           "--planned-workload", str(bank / "measurement-plan.json"),
           "--environment-manifest", str(evidence / "environment.json"),
           "--seed", "29", "--output-root", str(output / "raw"), "--confirm-full-pilot"]
    save(evidence / "invocation.json", dict(server_argv=capture.SERVER_ARGV, pilot_argv=cmd,
         poll_seconds=30, outer_watchdog_seconds=2800, policy="interrupt on observed non-AC or positive thermal warning; no retry",
         note="Polling cannot prove absence of short unobserved power/thermal changes.",
         source_sha256={str(p): hashlib.sha256(p.read_bytes()).hexdigest() for p in (Path(__file__), CAPTURE, POST)}))
    print(json.dumps(dict(environment=str(evidence), output=str(output), independent=str(independent))), flush=True)
    server = pilot = None
    stop_reason = None
    try:
        with (output / "server.log").open("x") as serverlog, (output / "pilot.log").open("x") as pilotlog, (evidence / "runtime-state.jsonl").open("x") as states:
            server = subprocess.Popen(capture.SERVER_ARGV, env=offline, stdout=serverlog, stderr=subprocess.STDOUT)
            save(output / "owned-pids.json", dict(server_pid=server.pid))
            ready = False
            for _ in range(60):
                if server.poll() is not None:
                    raise RuntimeError("Owned server exited before readiness")
                if probe(["curl", "--silent", "--fail", "--max-time", "1", "http://127.0.0.1:8080/v1/models"])[0] == 0:
                    ready = True
                    break
                time.sleep(1)
            if not ready:
                raise RuntimeError("Server readiness limit")
            state = check_state(capture)
            states.write(json.dumps(state, sort_keys=True) + "\n"); states.flush()
            if state["stop_reason"]:
                raise RuntimeError("Safety gate before pilot dispatch")
            pilot = subprocess.Popen(cmd, env=offline, stdout=pilotlog, stderr=subprocess.STDOUT)
            save(output / "pilot-pid.json", dict(pilot_pid=pilot.pid))
            start = time.monotonic()
            while pilot.poll() is None:
                try:
                    pilot.wait(timeout=30)
                    break
                except subprocess.TimeoutExpired:
                    state = check_state(capture)
                    states.write(json.dumps(state, sort_keys=True) + "\n"); states.flush()
                    stop_reason = state["stop_reason"]
                    if time.monotonic() - start >= 2800:
                        stop_reason = "OUTER_WATCHDOG"
                    count = (output / "server.log").read_text().count('"POST /v1/chat/completions HTTP/1.1" 200')
                    print(json.dumps(dict(elapsed_s=round(time.monotonic()-start,1),
                         transport_post_200=count, stop_reason=stop_reason)), flush=True)
                    if stop_reason:
                        interrupt_child(pilot)
                        break
            save(output / "execution-exit.json", dict(pilot_exit=pilot.returncode, guard_stop_reason=stop_reason))
    except BaseException:
        interrupt_child(pilot)
        raise
    finally:
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
        signal.signal(signal.SIGINT, signal.SIG_IGN)
        if server is not None and server.poll() is None:
            server.terminate()
            try:
                server.wait(timeout=15)
            except subprocess.TimeoutExpired:
                server.kill()
                server.wait(timeout=10)
        post = subprocess.run([".venv/bin/python", str(POST), str(evidence / "post-run-power-thermal.json")],
                              env=offline, capture_output=True, text=True, timeout=100)
        post_stop_reason = "POST_CAPTURE_FAILED"
        if post.returncode == 0:
            post_state = json.loads((evidence / "post-run-power-thermal.json").read_text())
            post_stop_reason = None
            if "Now drawing from 'AC Power'" not in post_state.get("power_source", ""):
                post_stop_reason = "POST_AC_POWER_NOT_CONFIRMED"
            if post_state.get("thermal_warning") is True:
                post_stop_reason = "POST_POSITIVE_THERMAL_WARNING"
        save(output / "cleanup.json", dict(post_capture_exit=post.returncode,
             post_stop_reason=post_stop_reason,
             server_exit=None if server is None else server.returncode,
             port_check_exit=probe(["lsof","-nP","-iTCP:8080","-sTCP:LISTEN"])[0]))
        signal.signal(signal.SIGTERM, terminate_requested)
        signal.signal(signal.SIGINT, signal.default_int_handler)
    bundles = list((output / "raw").glob("wp2a-*"))
    if len(bundles) != 1:
        raise RuntimeError("No unique finalized bundle; no retry")
    with (output / "independent-validation.log").open("x") as log:
        validation = subprocess.run([".venv/bin/paper1","validate-pilot","--run-dir",str(bundles[0]),
                       "--report-root",str(independent)],env=offline,stdout=log,stderr=subprocess.STDOUT,timeout=60)
    cleanup = json.loads((output / "cleanup.json").read_text())
    print(json.dumps(dict(pilot_exit=pilot.returncode, independent_exit=validation.returncode,
        guard_stop_reason=stop_reason,bundle=str(bundles[0]),cleanup=cleanup)),flush=True)
    return 0 if pilot.returncode == validation.returncode == 0 and not stop_reason and not cleanup["post_stop_reason"] and cleanup["post_capture_exit"] == 0 and cleanup["port_check_exit"] == 1 else 2

if __name__ == "__main__":
    raise SystemExit(main())
