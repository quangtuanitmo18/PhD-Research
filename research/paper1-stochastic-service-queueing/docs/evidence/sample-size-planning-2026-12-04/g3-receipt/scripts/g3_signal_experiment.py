"""G3 test S3: drive the REAL admission collector in subprocesses and stop them the way the harness does.

No real vLLM, no GPU, no network. The collector is ``paper1.vllm_admission`` from this worktree's
``src`` (built exactly as the vLLM patch builds it: ``maybe_collector_from_env()`` then
``start_writer()`` and ``check_health()``). Synthetic requests go through the public hooks the patch
calls (``record_enqueued_request``, ``record_schedule_decision``, ``record_natural_completions``),
3 events per request. The scheduler shutdown hook is a line-for-line copy of the patch hunk
``@@ -2339`` (experiments/patches/vllm-0.25.0-admission.patch:148-160).

The stop is done by the REAL harness method
``SingleGpuServerLifecycleManager._terminate_owned_process_and_release_port`` (src/paper1/nvidia_runtime.py
:3764-3861): ``proc.terminate()`` + ``killpg(SIGTERM)``, poll up to term_timeout_s (5 s default), then
``proc.kill()`` + ``killpg(SIGKILL)``, poll up to kill_timeout_s (5 s). The server is launched with
``start_new_session=True`` as at nvidia_runtime.py:4001-4004.

Roles (the driver launches the others):
  single     one process = API server and engine core together (the shape of the T3 fake server)
  apiserver  emulated vLLM API server: spawns an 'engine' child in ITS process group; on SIGTERM it
             runs a process-manager shutdown: terminate() the child, wait shutdown_timeout_s, then
             SIGKILL what is left ('force killing remaining processes'), as the pilot logs show.
  engine     emulated EngineCore: hosts the collector; on SIGTERM raises SystemExit (as the pilot log
             line 'EngineCore: trigger received signal=SIGTERM' followed by 'exiting busy loop'
             shows), then sleeps teardown_s (stand-in for executor/GPU teardown that precedes
             Scheduler.shutdown) and calls the copied Scheduler.shutdown hook -> collector.close().

Scenarios (driver --scenario):
  A_single_default   single process, Python default SIGTERM action (no handler)
  B_single_handler   single process, SIGTERM -> SystemExit -> finally -> Scheduler.shutdown -> close
  C_split_t0         apiserver + engine, process-manager shutdown timeout 0 s, engine teardown 0.2 s
  D_split_t0_fast    apiserver + engine, shutdown timeout 0 s, engine teardown 0 s (best case for close)
  E_split_t10        apiserver + engine, shutdown timeout 10 s, engine teardown 0.2 s
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path
from types import SimpleNamespace

WORKTREE = Path(__file__).resolve().parents[5]  # .../research/paper1-stochastic-service-queueing
SRC = WORKTREE / "src"
PY = "/Users/quangtuan/Workspace/University/PhD/research/paper1-stochastic-service-queueing/.venv/bin/python"

SCENARIOS = {
    "A_single_default": {"split": False, "handler": False, "shutdown_timeout_s": None, "teardown_s": 0.0},
    "B_single_handler": {"split": False, "handler": True, "shutdown_timeout_s": None, "teardown_s": 0.2},
    "C_split_t0": {"split": True, "handler": True, "shutdown_timeout_s": 0.0, "teardown_s": 0.2},
    "D_split_t0_fast": {"split": True, "handler": True, "shutdown_timeout_s": 0.0, "teardown_s": 0.0},
    "E_split_t10": {"split": True, "handler": True, "shutdown_timeout_s": 10.0, "teardown_s": 0.2},
}


def _log(tag: str, msg: str) -> None:
    sys.stdout.write(f"({tag} pid={os.getpid()}) {msg}\n")
    sys.stdout.flush()


# ---------------------------------------------------------------- engine side (hosts the collector)
class _Status:
    def __init__(self, name: str) -> None:
        self.name = name


class _Req:
    """Duck type of vllm.v1.request.Request, as in the T3 fake server."""

    client_index = 0

    def __init__(self, i: int) -> None:
        self.external_req_id = f"g3run-{i:04d}"
        self.request_id = f"{self.external_req_id}-eng"
        self.status = _Status("WAITING")
        self.events = []
        self._paper1_first_admitted = False

    def is_finished(self) -> bool:
        return self.status.name.startswith("FINISHED")

    def get_finished_reason(self) -> str:
        return "length"


class _Sched:
    """The scheduler state the patch's shutdown hook reads."""

    def __init__(self, collector) -> None:
        self._paper1_admission_collector = collector
        self.running: list = []
        self.waiting: list = []
        self.skipped_waiting: list = []
        self.ec_connector = None

    def shutdown(self) -> None:
        # ---- copy of experiments/patches/vllm-0.25.0-admission.patch hunk @@ -2339 (lines 148-160)
        if getattr(self, "_paper1_admission_collector", None) is not None:
            import sys as _sys

            exc_type, exc_val, _ = _sys.exc_info()
            abnormal_shutdown = (
                exc_type is not None
                and (
                    not issubclass(exc_type, SystemExit)
                    or getattr(exc_val, "code", None) not in (None, 0)
                )
            ) or bool(self.running or self.waiting or self.skipped_waiting)
            self._paper1_admission_collector.close(mark_incomplete=abnormal_shutdown)
        # ---- end of copy


def engine_main(ns) -> int:
    from paper1.vllm_admission import maybe_collector_from_env

    tag = "EngineCore" if ns.role == "engine" else "Server"
    collector = maybe_collector_from_env()  # patch hunk @@ -93
    collector.start_writer()
    collector.check_health()
    sched = _Sched(collector)
    shutdown_requested = False

    def _handler(signum, _frame):
        nonlocal shutdown_requested
        _log(tag, f"trigger received signal={signal.Signals(signum).name}")
        if not shutdown_requested:
            shutdown_requested = True
            raise SystemExit()

    if ns.handler:
        signal.signal(signal.SIGTERM, _handler)
        signal.signal(signal.SIGINT, _handler)
    try:
        for i in range(ns.n_requests):
            r = _Req(i)
            sched.waiting.append(r)
            collector.record_enqueued_request(
                request=r, running_reqs=list(sched.running), waiting_reqs=list(sched.waiting),
                skipped_waiting_reqs=(), log_stats_enabled=True,
            )
            sched.waiting.remove(r)
            r.status = _Status("RUNNING")
            sched.running.append(r)
            collector.record_schedule_decision(
                scheduled_new_reqs=[r], scheduled_resumed_reqs=(), running_reqs=list(sched.running),
                waiting_reqs=list(sched.waiting), skipped_waiting_reqs=(), preempted_req_ids=(),
                scheduled_timestamp=time.monotonic(), log_stats_enabled=True,
            )
            sched.running.remove(r)
            r.status = _Status("FINISHED_LENGTH_CAPPED")
            collector.record_natural_completions(
                stopped_running_reqs=[r], stopped_preempted_reqs=(),
                engine_core_outputs={0: SimpleNamespace(timestamp=time.monotonic())},
                running_reqs=list(sched.running), waiting_reqs=list(sched.waiting),
                skipped_waiting_reqs=(), log_stats_enabled=True,
            )
        drained = collector.wait_for_writer(timeout_s=5.0)
        Path(ns.ready_file).write_text(json.dumps({"pid": os.getpid(), "drained": drained}), encoding="utf-8")
        _log(tag, "ready; idle busy loop")
        while True:
            time.sleep(0.01)
    except SystemExit:
        _log(tag, "exiting busy loop")
        raise
    finally:
        if ns.handler:
            time.sleep(ns.teardown_s)
            _log(tag, "Scheduler.shutdown start")
            sched.shutdown()
            _log(tag, "Scheduler.shutdown complete (collector.close returned)")


# ---------------------------------------------------------------- emulated API server (no collector)
def apiserver_main(ns) -> int:
    child = subprocess.Popen(
        [PY, "-P", "-B", __file__, "--role", "engine", "--ready-file", ns.ready_file,
         "--n-requests", str(ns.n_requests), "--teardown-s", str(ns.teardown_s), "--handler"],
        env=os.environ.copy(),  # same process group as this API server (no new session)
    )
    term = {"flag": False}

    def _h(signum, _frame):
        term["flag"] = True

    signal.signal(signal.SIGTERM, _h)
    signal.signal(signal.SIGINT, _h)
    while not term["flag"]:
        time.sleep(0.01)
    _log("APIServer", f"shutdown triggered; stopping engine client mode=abort timeout={ns.shutdown_timeout_s:g}s")
    if child.poll() is None:
        child.terminate()
    deadline = time.monotonic() + ns.shutdown_timeout_s
    while child.poll() is None and time.monotonic() < deadline:
        time.sleep(0.005)
    if child.poll() is None:
        _log("APIServer", "Process manager: force killing remaining processes count=1")
        child.kill()
    child.wait()
    _log("APIServer", f"engine exit code {child.returncode}; Application shutdown complete")
    return 0


# ---------------------------------------------------------------- driver
def _inspect(log_path: Path) -> dict:
    sys.path.insert(0, str(SRC))
    from paper1.nvidia_commands import _admission_receipt_is_final
    from paper1.vllm_admission import (
        collector_abort_marker_path,
        collector_confirm_marker_path,
        collector_receipt_path,
        verify_collector_trace,
    )

    rec_p = collector_receipt_path(log_path)
    conf_p = collector_confirm_marker_path(log_path)
    abort_p = collector_abort_marker_path(log_path)
    rec_bytes = rec_p.read_bytes() if rec_p.is_file() else None
    rec = json.loads(rec_bytes) if rec_bytes else {}
    raw = log_path.read_bytes() if log_path.is_file() else b""
    lines = [json.loads(x) for x in raw.splitlines() if x.strip()]
    seqs = [d["event_seq"] for d in lines]
    per_req: dict[str, int] = {}
    for d in lines:
        per_req[d["external_request_id"]] = per_req.get(d["external_request_id"], 0) + 1
    file_sha = hashlib.sha256(raw).hexdigest() if raw else None
    strict = verify_collector_trace(log_path)
    leftovers = sorted(p.name for p in log_path.parent.iterdir() if p.name.endswith(".tmp") or ".tmp" in p.name)
    return {
        "receipt_flush_status": rec.get("flush_status"),
        "receipt_complete": rec.get("complete"),
        "receipt_success": rec.get("success"),
        "receipt_captured_count": rec.get("captured_count"),
        "receipt_persisted_count": rec.get("persisted_count"),
        "receipt_trace_sha256_set": rec.get("trace_sha256") is not None,
        "receipt_sha_equals_file_sha": (rec.get("trace_sha256") == file_sha) if rec.get("trace_sha256") else None,
        "confirm_marker_exists": conf_p.exists(),
        "confirm_marker_bytes": conf_p.stat().st_size if conf_p.exists() else None,
        "abort_marker_exists": abort_p.exists(),
        "tmp_leftovers": leftovers,
        "trace_lines": len(lines),
        "trace_event_seq_contiguous": seqs == list(range(len(seqs))),
        "trace_events_per_request": sorted(set(per_req.values())),
        "trace_requests": len(per_req),
        "harness_receipt_is_final": _admission_receipt_is_final(rec_bytes),
        "verify_collector_trace_success": strict.success,
        "verify_collector_trace_status": strict.flush_status,
    }


def drive(scenario: str, rep: int, out_root: Path, n_requests: int) -> dict:
    sys.path.insert(0, str(SRC))
    from paper1.nvidia_runtime import SingleGpuServerLifecycleManager, get_process_start_identity

    cfg = SCENARIOS[scenario]
    run_dir = out_root / f"{scenario}-rep{rep:02d}"
    adm_dir = run_dir / "logs" / "admission"
    adm_dir.mkdir(parents=True, exist_ok=True)
    log_path = adm_dir / "admission-g3test-c.jsonl"
    ready = run_dir / "ready.json"
    env = {
        "PATH": "/usr/bin:/bin",
        "PYTHONPATH": str(SRC),
        "PYTHONDONTWRITEBYTECODE": "1",
        "PAPER1_ADMISSION_ENABLED": "1",
        "PAPER1_ADMISSION_LOG_PATH": str(log_path),
        "PAPER1_CLOCK_DOMAIN_ID": "paper1-host-monotonic",
    }
    if cfg["split"]:
        argv = [PY, "-P", "-B", __file__, "--role", "apiserver", "--ready-file", str(ready),
                "--n-requests", str(n_requests), "--teardown-s", str(cfg["teardown_s"]),
                "--shutdown-timeout-s", str(cfg["shutdown_timeout_s"])]
    else:
        argv = [PY, "-P", "-B", __file__, "--role", "single", "--ready-file", str(ready),
                "--n-requests", str(n_requests), "--teardown-s", str(cfg["teardown_s"])]
        if cfg["handler"]:
            argv.append("--handler")
    server_log = run_dir / "server.log"
    with open(server_log, "w", encoding="utf-8") as out:
        proc = subprocess.Popen(argv, env=env, start_new_session=True, stdout=out, stderr=subprocess.STDOUT)
        t0 = time.monotonic()
        while not ready.exists():
            if time.monotonic() - t0 > 30 or proc.poll() is not None:
                raise RuntimeError(f"{scenario}: server never became ready (rc={proc.poll()})")
            time.sleep(0.01)
        time.sleep(0.1)
        mgr = SingleGpuServerLifecycleManager(run_dir, {"port_release_timeout_s": 2.0}, port=_free_port())
        mgr.active_proc = proc
        mgr.active_pid = proc.pid
        mgr.active_pgid = os.getpgid(proc.pid)
        mgr.active_start_identity = get_process_start_identity(proc.pid)
        mgr.running_processes = [f"g3test-{scenario}"]
        t_stop = time.monotonic()
        mgr._terminate_owned_process_and_release_port(f"g3test-{scenario}")  # real harness stop path
        stop_s = time.monotonic() - t_stop
    time.sleep(0.3)  # let any orphan of the group finish (none expected after the group SIGKILL)
    log_text = server_log.read_text(encoding="utf-8", errors="replace")
    row = {
        "scenario": scenario,
        "rep": rep,
        "n_requests": n_requests,
        "server_returncode": proc.returncode,  # -15 = died of SIGTERM, -9 = SIGKILL, 0 = clean exit
        "harness_stop_seconds": round(stop_s, 3),
        "harness_escalated_to_sigkill": stop_s >= 5.0,
        "log_force_kill": "force killing remaining processes" in log_text,
        "log_engine_busy_loop_exit": "exiting busy loop" in log_text,
        "log_scheduler_shutdown_start": "Scheduler.shutdown start" in log_text,
        "log_scheduler_shutdown_complete": "Scheduler.shutdown complete" in log_text,
        **_inspect(log_path),
    }
    return row


def _free_port() -> int:
    import socket

    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--role", default="driver", choices=["driver", "single", "apiserver", "engine"])
    ap.add_argument("--ready-file")
    ap.add_argument("--n-requests", type=int, default=20)
    ap.add_argument("--teardown-s", type=float, default=0.0)
    ap.add_argument("--shutdown-timeout-s", type=float, default=0.0)
    ap.add_argument("--handler", action="store_true")
    ap.add_argument("--scenario", action="append")
    ap.add_argument("--reps", type=int, default=1)
    ap.add_argument("--out-root")
    ns = ap.parse_args()
    if ns.role in ("single", "engine"):
        return engine_main(ns)
    if ns.role == "apiserver":
        return apiserver_main(ns)
    out_root = Path(ns.out_root)
    out_root.mkdir(parents=True, exist_ok=True)
    for sc in ns.scenario or list(SCENARIOS):
        for rep in range(ns.reps):
            print(json.dumps(drive(sc, rep, out_root, ns.n_requests), sort_keys=True), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
