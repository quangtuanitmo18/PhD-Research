"""Fake vLLM engine process (test only): owns the real admission collector, as the pod's EngineCore does.

The API server (``vllm.entrypoints.openai.api_server``, the fake) spawns this as
``python -m vllm.v1.engine.fake_core`` in its own process group and sends one JSON line per Scheduler
hook on stdin (sample-size record 6D.5 F4). The engine replays each line on the collector through the
same public hooks the admission patch calls. On SIGTERM it raises ``SystemExit``, waits
``FAKE_VLLM_ENGINE_TEARDOWN_S`` (default 0.2 s) and then runs the copy of the patch's
``Scheduler.shutdown`` hook (``collector.close``), as ``g3_signal_experiment.py`` does. The API server
may SIGKILL it before that (vLLM 0.25.0 stop path with a 0 s engine timeout).

Output: one line ``ready`` on stdout once the collector writer runs (the server waits for it), then
one ``ack`` line per stdin line.
"""

from __future__ import annotations

import json
import os
import signal
import sys
import time
from contextlib import suppress
from pathlib import Path
from types import SimpleNamespace
from typing import Any

_FINISHED = {"FINISHED_STOPPED", "FINISHED_LENGTH_CAPPED"}


class _SnapReq:
    """Duck type of vllm.v1.request.Request rebuilt from a snapshot."""

    client_index = 0

    def __init__(self, snap: dict[str, Any]) -> None:
        self.request_id = snap["request_id"]
        self.external_req_id = snap["external_req_id"]
        self.update(snap)

    def update(self, snap: dict[str, Any]) -> None:
        self.status = SimpleNamespace(name=snap["status"])
        self.events = [
            SimpleNamespace(type=SimpleNamespace(name=name), timestamp=ts) for name, ts in snap["events"]
        ]
        self.finish = snap["finish"]

    def is_finished(self) -> bool:
        return self.status.name in _FINISHED

    def get_finished_reason(self) -> str:
        return self.finish


class _Replay:
    def __init__(self, collector: Any) -> None:
        self.collector = collector
        self.objs: dict[str, _SnapReq] = {}
        self.running: list[Any] = []
        self.waiting: list[Any] = []

    def _req(self, snap: dict[str, Any]) -> _SnapReq:
        obj = self.objs.get(snap["request_id"])
        if obj is None:
            obj = self.objs[snap["request_id"]] = _SnapReq(snap)
        else:
            obj.update(snap)
        return obj

    def _id_list(self, ids: list[str], name: str) -> list[Any]:
        return [self.objs.get(i) or SimpleNamespace(request_id=i, status=SimpleNamespace(name=name)) for i in ids]

    def apply(self, msg: dict[str, Any]) -> None:
        hook = msg["hook"]
        reqs = [self._req(s) for s in msg["reqs"]]
        running = self._id_list(msg["running"], "RUNNING")
        waiting = self._id_list(msg["waiting"], "WAITING")
        self.running, self.waiting = running, waiting
        if hook == "enqueue":
            self.collector.record_enqueued_request(
                request=reqs[0], running_reqs=running, waiting_reqs=waiting,
                skipped_waiting_reqs=(), log_stats_enabled=True,
            )
        elif hook == "schedule":
            self.collector.record_schedule_decision(
                scheduled_new_reqs=reqs, scheduled_resumed_reqs=(), running_reqs=running,
                waiting_reqs=waiting, skipped_waiting_reqs=(), preempted_req_ids=(),
                scheduled_timestamp=msg["ts"], log_stats_enabled=True,
            )
        elif hook == "complete":
            self.collector.record_natural_completions(
                stopped_running_reqs=reqs, stopped_preempted_reqs=(),
                engine_core_outputs={0: SimpleNamespace(timestamp=msg["ts"])},
                running_reqs=running, waiting_reqs=waiting, skipped_waiting_reqs=(),
                log_stats_enabled=True,
            )
            for r in reqs:
                self.objs.pop(r.request_id, None)
        else:
            raise ValueError(f"unknown hook {hook!r}")


def _record_engine() -> None:
    rd = os.environ.get("FAKE_VLLM_RECORD_DIR", "")
    if rd:
        out = Path(rd)
        out.mkdir(parents=True, exist_ok=True)
        (out / f"engine-{os.getpid()}.json").write_text(
            json.dumps({"pid": os.getpid(), "server_pid": os.getppid()}) + "\n", encoding="utf-8"
        )


def main() -> int:
    collector = None
    if os.environ.get("PAPER1_ADMISSION_ENABLED") == "1":
        from paper1.vllm_admission import maybe_collector_from_env

        collector = maybe_collector_from_env()
        if collector is not None and collector.enabled:
            collector.start_writer()
            collector.check_health()
        else:
            collector = None
    replay = _Replay(collector)
    _record_engine()
    shutdown_requested = False

    def _handler(_signum: int, _frame: Any) -> None:
        nonlocal shutdown_requested
        if not shutdown_requested:
            shutdown_requested = True
            raise SystemExit()

    signal.signal(signal.SIGTERM, _handler)
    signal.signal(signal.SIGINT, _handler)
    try:
        sys.stdout.write("ready\n")
        sys.stdout.flush()
        for line in sys.stdin:
            if collector is not None and line.strip():
                replay.apply(json.loads(line))
            # One ack per line: the server waits for it, so an event is in the trace before the
            # response it belongs to reaches a client (as on the pod, where the engine emits first).
            sys.stdout.write("ack\n")
            sys.stdout.flush()
        # stdin closed without a signal: the parent died; an engine whose parent is gone just dies.
        os._exit(1)
    finally:
        time.sleep(float(os.environ.get("FAKE_VLLM_ENGINE_TEARDOWN_S", "0.2")))
        if collector is not None:
            # ---- copy of the vllm-0.25.0-admission.patch Scheduler.shutdown hook (collector.close)
            exc_type, exc_val, _ = sys.exc_info()
            abnormal_shutdown = (
                exc_type is not None
                and (not issubclass(exc_type, SystemExit) or getattr(exc_val, "code", None) not in (None, 0))
            ) or bool(replay.running or replay.waiting)
            with suppress(Exception):
                collector.close(mark_incomplete=abnormal_shutdown)
            # ---- end of copy


if __name__ == "__main__":
    raise SystemExit(main())
