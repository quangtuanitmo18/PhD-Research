"""D4 outcome O4 = (b) (signed note 2026-11-28, §2.2, §2.3 Q4 and X1; tests T-D4.8 (b) and T-D4.4).

O4: a request times out at the client while it is still on the server, and the engine is then confirmed
stopped within the cancel grace. Ruling (b): the run ends PARTIAL with reason
``CLIENT_TIMEOUT_CONFIRMED_STOP`` (failure class B). The stop is made durable before the cleanup (mark,
launcher-lock quarantine, ``persist_now()``), and the stop id minted at the mark is kept in the run's
failure artifact. Run-limits L4 applies (the campaign goes on when the post-failure checks pass); L5 never
reruns the run (measurement had started).

T-D4.4 repeats the S1-S2 late-``stop_owned`` reproduction of
``docs/evidence/f4-late-stop-owned-2026-11-27/README.md`` (the scratch scripts were not committed; this is
a rebuild from the README): a late stop never clears an open unconfirmed stop, a fresh process refuses to
resume without a resolution record, and ``resolve-unconfirmed-stop`` succeeds bound to the stop's id.

In production no ``engine_quiescence_probe`` is passed; the "confirmation" stops the run's own server.
The tests drive the confirmed branch through the in-process hook (a quiescence probe returning True).
"""

from __future__ import annotations

import concurrent.futures
import json
import os
import shutil
import subprocess
import sys
import threading
import time
from contextlib import suppress
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from paper1 import nvidia_runtime as nrt
from paper1.backends.base import BackendResult
from paper1.nvidia_campaign import CampaignRunner
from paper1.nvidia_contract import expand_runs, load_campaign
from paper1.nvidia_runtime import (
    BudgetWatchdog,
    NvidiaRuntime,
    SendAbortedError,
    default_converged_warmup_windows,
)
from paper1.records import RequestStatus
from tests.d4_tracer import BlockingCallTracer
from tests.test_continue_after_local_failure import DONE_OK, _Campaign
from tests.test_nvidia_evidence import _build_valid_upstream_and_main_manifest
from tests.v4_pilot_collect_fixtures import FakeEngine

REASON = "CLIENT_TIMEOUT_CONFIRMED_STOP"
O4_MARK = "CLIENT_TIMEOUT_WITH_IN_FLIGHT_SERVER_REQUEST"
# Plan positions of two open-loop runs of one macroblock (main7b seed 11, RHO040 and RHO075).
OPEN_LOOP_PAIR = (14, 16)
TIMEOUT_IDX = 3  # the request of the first executed run that times out with the request on the server
# Review M2: the probe (the cleanup) takes about one inter-arrival time, so that a request falls due during
# it; abort_event set after the cleanup instead of at detection would then let that hand-over in. The
# cleanup deadline is the cancel grace, set for these tests on the runtime (in-process hook, like the probe;
# the production value is not changed here: reviewer ruling on I1 pending).
PROBE_SLEEP_S = 0.3
TEST_CANCEL_GRACE_S = 2.0


class _O4Collect:
    """The production ``collect`` on the pilot fixture (two open-loop runs). In the first executed run,
    request ``TIMEOUT_IDX`` is served by the fake engine, then its response is replaced by the client
    timeout result with the request still on the server (``request_sent``, engine not confirmed): the
    stream backend cannot produce it, as in the O3 test of ``test_d4_send_path``. The runtime's
    quiescence probe (in-process hook) records the order and the disk state, and returns True."""

    def __init__(self, tmp_path: Path, monkeypatch, *, picks: tuple[int, ...] = OPEN_LOOP_PAIR,
                 timeout_positions: tuple[int, ...] = (0,), probe_answers: tuple[bool, ...] = (True,),
                 probe_sleep_s: float = PROBE_SLEEP_S, held_idx: int | None = None,
                 fault: str = "timeout", gate_occupied: bool = False, engine_cls: type | None = None,
                 tamper_first_result: dict[str, Any] | None = None, transient_idx: int | None = None) -> None:
        """``timeout_positions``: execution positions of the runs whose request ``TIMEOUT_IDX`` times out.
        ``probe_answers``: the probe's answer per call (the last one repeats). ``held_idx``: a request of
        the first run that the engine serves, then holds until the first cleanup ended, and that comes
        back as a second client timeout with the request on the server (review M5). ``fault``: what
        request ``TIMEOUT_IDX`` turns into ("timeout": O4; "disconnect": ConnectionError, the
        CLIENT_DISCONNECTED abort). ``gate_occupied``: that fault comes back only once at least one later
        request waits at its send gate, so the abort meets it there (SendAbortedError ruling).
        ``tamper_first_result``: keys overwritten in the first run's result before the campaign sees it."""
        self.c = _Campaign(tmp_path, picks, monkeypatch,
                           **({"engine_cls": engine_cls} if engine_cls is not None else {}))
        self.fault = fault
        self.gate_occupied = gate_occupied
        self.tamper_first_result = tamper_first_result
        # review round 3, item 2: request ``transient_idx`` of the first run has passed its admission (counted
        # attempted) and waits, before run_with_timeout, until the O4 cleanup has started; its stop check then
        # meets the O4's transient unconfirmed mark (UnconfirmedStopError). Request TIMEOUT_IDX times out only
        # once that request is waiting.
        self.transient_idx = transient_idx
        self.transient_ready = threading.Event()
        self.cleanup_started = threading.Event()
        self.usage_after_persist: list[tuple[Any, Any, Any]] = []  # budget-usage.json flags after each persist_now
        self.timeout_positions = timeout_positions
        self.probe_answers = probe_answers
        self.probe_sleep_s = probe_sleep_s
        self.held_idx = held_idx
        self.first_cleanup_done = threading.Event()
        self.probe_calls = 0
        self.at_gate = 0  # requests waiting in wait_until_send_time now
        self.gate_lock = threading.Lock()
        self.manifest = self.c.pilot / "manifest"
        self.events: list[tuple[str, int, int, Any]] = []  # (name, perf_counter_ns, thread id, detail)
        self.handovers: list[tuple[int, int, int]] = []  # (execution position, req_idx, perf_counter_ns)
        self.results: dict[str, dict[str, Any]] = {}
        self.result_ns: dict[str, int] = {}
        self.disk_at_cleanup: dict[str, Any] = {}
        self.stop_id_at_mark: str | None = None
        self.runtime: NvidiaRuntime | None = None
        self._patch(monkeypatch)

    def _event(self, name: str, detail: Any = None) -> None:
        self.events.append((name, time.perf_counter_ns(), threading.get_ident(), detail))

    def _patch(self, monkeypatch) -> None:
        spy = self
        c = self.c

        def probe() -> bool:
            spy._event("cleanup")
            spy.cleanup_started.set()
            answer = spy.probe_answers[min(spy.probe_calls, len(spy.probe_answers) - 1)]
            if spy.probe_calls == 0:
                spy.disk_at_cleanup = {
                    "usage": json.loads((spy.manifest / "budget-usage.json").read_text("utf-8")),
                    "lock": json.loads((spy.manifest / "launcher.lock.json").read_text("utf-8")),
                }
            spy.probe_calls += 1
            time.sleep(spy.probe_sleep_s)
            spy._event("cleanup_end")
            spy.first_cleanup_done.set()
            return answer

        real_build = NvidiaRuntime._build_stream_dispatcher

        def build(rt):
            spy.runtime = rt
            rt._engine_quiescence_probe = probe  # in-process hook (production passes none)
            rt._cancel_grace_s = TEST_CANCEL_GRACE_S  # the probe's deadline in these tests (see PROBE_SLEEP_S)
            dispatch = real_build(rt)
            timed_out = {"completed": False, "transport_completed": False, "timed_out": True,
                         "request_sent": True, "engine_stopped_confirmed": False}

            def dispatcher(run_plan, req_idx, timeout_s):
                resp = dict(dispatch(run_plan, req_idx, timeout_s))
                position = len(c.order) - 1
                if position in spy.timeout_positions and int(req_idx) == TIMEOUT_IDX:
                    if spy.transient_idx is not None and position == 0:
                        assert spy.transient_ready.wait(10.0), "the transient request never got ready"
                    if spy.gate_occupied:
                        deadline = time.monotonic() + 10.0
                        while not spy.at_gate and time.monotonic() < deadline:
                            time.sleep(0.0005)
                        assert spy.at_gate, "no request reached its send gate"
                    if spy.fault == "disconnect":
                        raise ConnectionError("test: client disconnected")
                    return {**resp, **timed_out}
                if position == 0 and spy.held_idx is not None and int(req_idx) == spy.held_idx:
                    assert spy.first_cleanup_done.wait(10.0)
                    return {**resp, **timed_out}
                return resp

            return dispatcher

        monkeypatch.setattr(NvidiaRuntime, "_build_stream_dispatcher", build)

        real_wait = nrt.wait_until_send_time

        def wait_until_send_time(clock, target, abort_event):
            with spy.gate_lock:
                spy.at_gate += 1
            try:
                return real_wait(clock, target, abort_event)
            finally:
                with spy.gate_lock:
                    spy.at_gate -= 1

        monkeypatch.setattr(nrt, "wait_until_send_time", wait_until_send_time)

        real_mark = BudgetWatchdog.mark_unconfirmed_stop
        real_quarantine = BudgetWatchdog._quarantine_lock_if_present
        real_clear = BudgetWatchdog._clear_lock_quarantine_if_present
        real_persist_now = BudgetWatchdog.persist_now

        def mark(wd, reason, **kw):
            spy._event("mark", reason)
            out = real_mark(wd, reason, **kw)
            if reason == O4_MARK and spy.stop_id_at_mark is None:
                spy.stop_id_at_mark = wd.unconfirmed_stop_id
            return out

        def quarantine(wd, *a, **kw):
            spy._event("quarantine")
            return real_quarantine(wd, *a, **kw)

        def clear(wd, *a, **kw):
            spy._event("clear_quarantine")
            return real_clear(wd, *a, **kw)

        def persist_now(wd):
            out = real_persist_now(wd)
            spy._event("persist_now_returned")
            with suppress(OSError, ValueError):
                u = json.loads((spy.manifest / "budget-usage.json").read_text("utf-8"))
                spy.usage_after_persist.append(
                    (u.get("stop_confirmed"), u.get("unsafe_unconfirmed_stop"), u.get("unconfirmed_stop_id")))
            return out

        monkeypatch.setattr(BudgetWatchdog, "mark_unconfirmed_stop", mark)
        monkeypatch.setattr(BudgetWatchdog, "_quarantine_lock_if_present", quarantine)
        monkeypatch.setattr(BudgetWatchdog, "_clear_lock_quarantine_if_present", clear)
        monkeypatch.setattr(BudgetWatchdog, "persist_now", persist_now)

        real_wrap = nrt._wrap_stage_callback

        def wrap_stage_callback(cb, *prefix_args, coerce_dict=False):
            # evaluated as run_with_timeout's argument, so this runs right before its stop check
            if (spy.transient_idx is not None and len(prefix_args) == 2 and len(c.order) == 1
                    and prefix_args[1] == spy.transient_idx):
                spy.transient_ready.set()
                assert spy.cleanup_started.wait(10.0), "the O4 cleanup never started"
            return real_wrap(cb, *prefix_args, coerce_dict=coerce_dict)

        monkeypatch.setattr(nrt, "_wrap_stage_callback", wrap_stage_callback)

        real_submit = concurrent.futures.ThreadPoolExecutor.submit

        def submit(pool, fn, /, *args, **kwargs):
            if getattr(fn, "__name__", "") == "_execute_single_request":
                # the dispatch loop's hand-over (its stamp is taken right before this call)
                spy.handovers.append((len(c.order) - 1, int(args[0]), time.perf_counter_ns()))
            return real_submit(pool, fn, *args, **kwargs)

        monkeypatch.setattr(concurrent.futures.ThreadPoolExecutor, "submit", submit)

        real_execute = NvidiaRuntime.execute_run

        def execute_run(rt, run_plan, adapter_kind):
            result = real_execute(rt, run_plan, adapter_kind)
            if spy.tamper_first_result is not None and len(c.order) == 1:
                result = {**result, **spy.tamper_first_result}
            spy.results[str(run_plan.run_id)] = dict(result)
            spy.result_ns[str(run_plan.run_id)] = time.perf_counter_ns()
            return result

        monkeypatch.setattr(NvidiaRuntime, "execute_run", execute_run)

    def locks(self):
        rt = self.runtime
        return [("watchdog", getattr(getattr(rt, "watchdog", None), "_lock", None))] if rt is not None else []

    def detected(self) -> tuple[int, int]:
        """(perf_counter_ns, thread id) of the O4 mark: the timeout seen with the request on the server."""
        hits = [(t, tid) for name, t, tid, detail in self.events if name == "mark" and detail == O4_MARK]
        assert hits, "the O4 branch was not reached"
        return hits[0]


def _schedule_offsets(rt: NvidiaRuntime | None, run_id: str) -> list[float]:
    """The run's frozen measurement offsets (the forms ``execute_run`` reads)."""
    assert rt is not None
    sched = rt._concrete_schedules.get(run_id)
    if hasattr(sched, "arrival_offsets_s"):
        return [float(x) for x in sched.arrival_offsets_s]
    if isinstance(sched, dict):
        return [float(x) for x in sched["arrival_offsets_s"]]
    return [float(x) for x in sched]


def test_confirmed_client_timeout_ends_run_partial(tmp_path: Path, monkeypatch, capsys) -> None:
    """T-D4.8 (b): a confirmed O4 ends the run PARTIAL with CLIENT_TIMEOUT_CONFIRMED_STOP; the stop is
    durable (budget-usage.json, with its id) before the cleanup runs; the id is kept; no request is
    handed over after the timeout is detected; no I/O runs under the watchdog lock on this abort path."""
    o4 = _O4Collect(tmp_path, monkeypatch)
    with BlockingCallTracer(o4.locks) as tracer:
        o4.c.collect()
    capsys.readouterr()
    first = o4.c.order[0]
    result = o4.results[first]

    # the run ends PARTIAL with the new reason; the flags stay as the cleanup confirmed them
    assert (result["status"], result["reason"]) == ("PARTIAL", REASON), (result.get("status"), result.get("reason"))
    assert result["stop_confirmed"] is True and result["unsafe_unconfirmed_stop"] is False
    assert result["timed_out_count"] == 1 and result["attempted_count"] < 12

    # the stop was durable before the cleanup step ran, in this order: mark, quarantine, persist_now
    t_detect, o4_thread = o4.detected()
    o4_names = [name for name, t, tid, _d in o4.events if t >= t_detect and (tid == o4_thread or name == "cleanup")]
    assert o4_names[:4] == ["mark", "quarantine", "persist_now_returned", "cleanup"], o4_names
    stop_id = o4.stop_id_at_mark
    assert type(stop_id) is str and stop_id
    usage = o4.disk_at_cleanup["usage"]
    assert (usage["stop_confirmed"], usage["unsafe_unconfirmed_stop"]) == (False, True)
    assert (usage["unconfirmed_stop_reason"], usage["unconfirmed_stop_id"]) == (O4_MARK, stop_id)
    assert o4.disk_at_cleanup["lock"]["unsafe_unconfirmed_stop"] is True

    # the stop id is preserved in the run's failure artifact and result
    assert result["confirmed_stop_id"] == stop_id
    artifact = json.loads(Path(result["failure_artifact_path"]).read_text("utf-8"))
    assert (artifact["status"], artifact["reason"], artifact["confirmed_stop_id"]) == ("PARTIAL", REASON, stop_id)
    assert artifact["run_id"] == first and artifact["stop_confirmed"] is True

    # no request of this run was handed over after the timeout was detected
    late = [(idx, t - t_detect) for pos, idx, t in o4.handovers if pos == 0 and t > t_detect]
    assert not late, late
    # Review M2, non-vacuity: a hand-over fell due during the cleanup (hand-over times follow the frozen
    # offsets, anchored at the timed-out request's own hand-over), so an abort set only after the cleanup
    # would have let it in.
    offsets = _schedule_offsets(o4.runtime, first)
    t_anchor = next(t for pos, idx, t in o4.handovers if pos == 0 and idx == TIMEOUT_IDX)
    t_cleanup_end = next(t for name, t, _tid, _d in o4.events if name == "cleanup_end")
    due = [j for j in range(TIMEOUT_IDX + 1, min(len(offsets), 12))
           if t_detect < t_anchor + (offsets[j] - offsets[TIMEOUT_IDX]) * 1e9 < t_cleanup_end]
    assert due, ("no hand-over fell due during the cleanup", offsets[:12], (t_cleanup_end - t_detect) / 1e9)

    # the abort path's I/O runs under state_lock at most, never under the watchdog lock
    under = [e for e in tracer.snapshot() if t_detect <= e.t_ns <= o4.result_ns[first] and "watchdog" in e.held_locks]
    assert not under, [f"{e.thread_name} {e.call} via {'<'.join(e.stack[:6])}" for e in under[:8]]


def test_campaign_continues_after_confirmed_timeout_per_l4(tmp_path: Path, monkeypatch, capsys) -> None:
    """X1: L4 applies (the checks pass, the server is restarted, the next run starts) and L5 never reruns
    the run: its ledger entry is PARTIAL with CLIENT_TIMEOUT_CONFIRMED_STOP and it has one attempt."""
    o4 = _O4Collect(tmp_path, monkeypatch)
    rc = o4.c.collect()
    err = capsys.readouterr().err
    c = o4.c
    assert rc == 2, err  # PARTIAL: one run ended PARTIAL
    assert len(c.order) == 2 and c.order[0] != c.order[1], c.order  # the next run started, no rerun
    assert c.status() == [("PARTIAL", REASON), DONE_OK]
    ledger = c.ledger()
    assert ledger["state"] == "PARTIAL" and ledger.get("stop_reason") is None
    entry = ledger["runs"][c.order[0]]
    attempts = entry.get("attempts")
    # the ledger's convention (run-limits L5): no ``attempts`` list until a rerun begins = one attempt
    assert attempts is None or len(attempts) == 1, attempts
    assert c.order[0] not in ledger.get("rerun_order", [])
    assert (c.pilot / "raw" / c.order[0] / "failure-artifact.json").is_file()
    artifact = c.artifact(0)
    assert artifact["reason"] == REASON
    checks = artifact["post_failure_checks"]
    assert checks["all_passed"] is True and checks["failure_reason"] == REASON
    for name in ("lock_released", "no_process_references_campaign", "no_gpu_compute_process", "vllm_port_closed",
                 "server_stop"):
        assert checks[name]["passed"] is True, name
    # the server is restarted for the next run although it is in the same (model, seed) macroblock
    assert c.starts == [("main7b", 11), ("main7b", 11)]
    assert ledger["stop_confirmed"] is True and ledger["unsafe_unconfirmed_stop"] is False


def test_local_run_partial_reasons_pinned() -> None:
    """Review M4: the class B reasons of a run that ended PARTIAL after measurement started (L4 applies,
    L5 never reruns them)."""
    from paper1.nvidia_campaign import RERUN_AUTOMATIC_REASONS
    from paper1.nvidia_runtime import (
        CLIENT_TIMEOUT_CONFIRMED_STOP,
        LOCAL_RUN_FAILURE_REASONS,
        LOCAL_RUN_PARTIAL_REASONS,
    )

    assert CLIENT_TIMEOUT_CONFIRMED_STOP == "CLIENT_TIMEOUT_CONFIRMED_STOP"
    assert LOCAL_RUN_PARTIAL_REASONS == {"CLIENT_TIMEOUT_CONFIRMED_STOP"}
    assert not LOCAL_RUN_PARTIAL_REASONS & RERUN_AUTOMATIC_REASONS
    assert not LOCAL_RUN_PARTIAL_REASONS & LOCAL_RUN_FAILURE_REASONS


def test_confirmed_timeouts_count_toward_the_consecutive_failure_breaker(tmp_path: Path, monkeypatch,
                                                                          capsys) -> None:
    """Review M4: a confirmed O4 counts as a local failure for the circuit breaker (run-limits L4): three
    runs in a row that end CLIENT_TIMEOUT_CONFIRMED_STOP stop the campaign PARTIAL with
    CONSECUTIVE_RUN_FAILURES, and the fourth run is not started."""
    from paper1.nvidia_campaign import CONSECUTIVE_FAILURE_LIMIT

    assert CONSECUTIVE_FAILURE_LIMIT == 3
    # four open-loop runs of one macroblock (main7b seed 11: RHO040, RHO075, RHO092, BURST075)
    o4 = _O4Collect(tmp_path, monkeypatch, picks=(14, 16, 18, 23), timeout_positions=(0, 1, 2), probe_sleep_s=0.0)
    rc = o4.c.collect()
    err = capsys.readouterr().err
    c = o4.c
    assert rc == 2, err
    assert len(c.order) == 3, c.order
    assert c.status() == [("PARTIAL", REASON)] * 3 + [("PLANNED_NOT_STARTED", None)]
    ledger = c.ledger()
    assert (ledger["state"], ledger["stop_reason"]) == ("PARTIAL", "CONSECUTIVE_RUN_FAILURES")
    for pos in range(3):
        assert c.artifact(pos)["post_failure_checks"]["all_passed"] is True, pos


def test_second_unconfirmed_timeout_overrides_the_confirmed_kind(tmp_path: Path, monkeypatch, capsys) -> None:
    """Review M5: after a confirmed O4 has set abort_event, a request that was already in flight comes back
    as a second client timeout with the request on the server, and that one is NOT confirmed. The run's
    result follows the unconfirmed stop (CLIENT_TIMEOUT_UNCONFIRMED: reason BUDGET_CEILING_EXCEEDED,
    flags unsafe), so the flags and the reason agree, and the campaign stops instead of continuing (L4)."""
    o4 = _O4Collect(tmp_path, monkeypatch, probe_answers=(True, False), probe_sleep_s=0.0,
                    held_idx=TIMEOUT_IDX - 1)
    rc = o4.c.collect()
    err = capsys.readouterr().err
    c = o4.c
    first = c.order[0]
    result = o4.results[first]
    # precondition: two O4 marks, the second after the first cleanup ended
    marks = [t for name, t, _tid, detail in o4.events if name == "mark" and detail == O4_MARK]
    t_first_end = next(t for name, t, _tid, _d in o4.events if name == "cleanup_end")
    assert len(marks) >= 2 and marks[-1] > t_first_end, marks
    assert o4.probe_calls == 2
    assert result["timed_out_count"] == 2
    # the unconfirmed timeout decides the result: reason and flags agree
    assert (result["status"], result["reason"]) == ("PARTIAL", "BUDGET_CEILING_EXCEEDED"), result.get("reason")
    assert (result["stop_confirmed"], result["unsafe_unconfirmed_stop"]) == (False, True)
    assert result["unconfirmed_stop_reason"] == O4_MARK
    assert "confirmed_stop_id" not in result
    partial = json.loads(Path(result["partial_artifact_path"]).read_text("utf-8"))
    assert (partial["reason"], partial["unsafe_unconfirmed_stop"]) == ("BUDGET_CEILING_EXCEEDED", True)
    assert not (c.pilot / "raw" / first / "failure-artifact.json").exists()
    # the campaign stops: no L4 continuation over an unconfirmed stop
    assert rc == 2, err
    assert len(c.order) == 1, c.order
    ledger = c.ledger()
    assert (ledger["runs"][first]["status"], ledger["runs"][first]["reason"]) == ("PARTIAL", "BUDGET_CEILING_EXCEEDED")
    assert (ledger["stop_confirmed"], ledger["unsafe_unconfirmed_stop"]) == (False, True)


def test_confirmed_o4_after_an_unconfirmed_one_keeps_the_first_stop(tmp_path: Path, monkeypatch, capsys) -> None:
    """Review round 3, item 1 (the reverse order of M5; R18: one stop, one id). An unconfirmed O4 first
    (probe False), then a held request's O4 that the probe confirms: the second must not clear the open
    stop. Its flags, its id and the lock quarantine stay on disk throughout; the result, budget-usage.json
    and the ledger carry the first stop's id; the campaign stops."""
    o4 = _O4Collect(tmp_path, monkeypatch, probe_answers=(False, True), probe_sleep_s=0.0,
                    held_idx=TIMEOUT_IDX - 1)
    rc = o4.c.collect()
    err = capsys.readouterr().err
    c = o4.c
    first = c.order[0]
    result = o4.results[first]
    stop_id = o4.stop_id_at_mark
    assert type(stop_id) is str and stop_id
    assert o4.probe_calls == 2 and result["timed_out_count"] == 2
    # from the first mark on, every persisted record is the open stop with its first id
    t_mark = o4.detected()[0]
    first_persist = next(i for i, (name, t, _tid, _d) in enumerate(
        [e for e in o4.events if e[0] == "persist_now_returned"]) if t > t_mark)
    after = o4.usage_after_persist[first_persist:]
    assert after and all(flags == (False, True, stop_id) for flags in after), after
    assert not [e for e in o4.events if e[0] == "clear_quarantine"]
    # the result follows the unconfirmed stop; the first id everywhere
    assert (result["status"], result["reason"]) == ("PARTIAL", "BUDGET_CEILING_EXCEEDED"), result.get("reason")
    assert (result["stop_confirmed"], result["unsafe_unconfirmed_stop"]) == (False, True)
    assert result["budget_usage"]["unconfirmed_stop_id"] == stop_id
    usage = json.loads((o4.manifest / "budget-usage.json").read_text("utf-8"))
    assert _flags(usage) == (False, True, stop_id)
    ledger = c.ledger()
    assert _flags(ledger) == (False, True, stop_id)
    assert json.loads((o4.manifest / "launcher.lock.json").read_text("utf-8"))["unsafe_unconfirmed_stop"] is True
    assert rc == 2, err
    assert len(c.order) == 1, c.order


def test_transient_stop_check_during_a_confirmed_o4_is_not_a_budget_stop(tmp_path: Path, monkeypatch,
                                                                         capsys) -> None:
    """Review round 3, item 2. A request admitted before the O4 reaches its stop check (run_with_timeout's
    require_stop_confirmed) while the O4's cleanup holds the transient unconfirmed mark: UnconfirmedStopError.
    It is recorded as an aborted, never-sent request and does not relabel the run: the run stays
    CLIENT_TIMEOUT_CONFIRMED_STOP (not BUDGET_CEILING_EXCEEDED: the budget was not exceeded) and L4 goes on."""
    transient = TIMEOUT_IDX + 1
    o4 = _O4Collect(tmp_path, monkeypatch, transient_idx=transient)
    rc = o4.c.collect()
    err = capsys.readouterr().err
    c = o4.c
    first = c.order[0]
    result = o4.results[first]
    assert (result["status"], result["reason"]) == ("PARTIAL", REASON), (result.get("status"), result.get("reason"))
    assert (result["stop_confirmed"], result["unsafe_unconfirmed_stop"]) == (True, False)
    assert result["attempted_count"] == (result["completed_count"] + result["cancelled_count"]
                                         + result["timed_out_count"]), result
    obs = next(o for o in result["observations"] if o["request_index"] == transient)
    assert (obs["completed"], obs["cancelled"], obs["timed_out"], obs["http_error"]) == (False, True, False, False)
    assert obs["request_sent"] is False and obs["client_send_ns"] is None, obs
    assert obs["aborted_at_stop_check"] is True and obs["abort_reason"] == REASON, obs
    assert not obs.get("aborted_at_gate")
    assert rc == 2, err
    assert c.status() == [("PARTIAL", REASON), DONE_OK]


def test_l4_path_only_while_the_stop_is_confirmed(tmp_path: Path, monkeypatch, capsys) -> None:
    """Review M5, campaign guard: a run that reaches the campaign with reason CLIENT_TIMEOUT_CONFIRMED_STOP
    but unsafe stop flags (injected at the runtime/campaign boundary) does not go to the L4 checks: the
    stop is marked unconfirmed and the campaign stops; the next run is not started."""
    o4 = _O4Collect(tmp_path, monkeypatch, probe_sleep_s=0.0, tamper_first_result={
        "stop_confirmed": False, "engine_quiescence_confirmed": False, "unsafe_unconfirmed_stop": True,
        "unconfirmed_stop_reason": "TEST_INJECTED_UNSAFE"})
    rc = o4.c.collect()
    err = capsys.readouterr().err
    c = o4.c
    assert rc == 2, err
    assert len(c.order) == 1, c.order
    ledger = c.ledger()
    assert (ledger["runs"][c.order[0]]["status"], ledger["runs"][c.order[0]]["reason"]) == ("PARTIAL", REASON)
    assert (ledger["stop_confirmed"], ledger["unsafe_unconfirmed_stop"]) == (False, True)
    assert "post_failure_checks" not in c.artifact(0)  # the L4 checks never ran
    assert c.starts == [("main7b", 11)]


# --- SendAbortedError ruling (coordinator, 2026-11-30): an abort meets a request waiting at its gate ------

class _SwallowingEngine(FakeEngine):
    """The production stream backend's shape: its catch-all turns the gate's SendAbortedError into a
    FAILED result (error_type SendAbortedError, a fallback send stamp), instead of raising it."""

    async def generate(self, spec: Any) -> BackendResult:  # type: ignore[override]
        try:
            return await super().generate(spec)
        except SendAbortedError as exc:
            return BackendResult(request_id=str(spec.request_id), content="", input_tokens=None,
                                 output_tokens_actual=None, client_send_ns=time.perf_counter_ns(),
                                 request_status=RequestStatus.FAILED, error_type=type(exc).__name__)


def _assert_aborted_at_gate(o4: _O4Collect, reason: str, kind: str) -> None:
    c = o4.c
    first = c.order[0]
    result = o4.results[first]
    assert (result["status"], result["reason"]) == ("PARTIAL", reason), (result.get("status"), result.get("reason"))
    aborted = int(result["send_pacing"]["aborted_at_gate"])
    assert aborted >= 1, result["send_pacing"]
    # the invariant: attempted = completed + cancelled + timed out
    assert result["attempted_count"] == (result["completed_count"] + result["cancelled_count"]
                                         + result["timed_out_count"]), result
    gated = [o for o in result["observations"] if o.get("aborted_at_gate")]
    assert len(gated) == aborted, gated
    for obs in gated:
        assert (obs["completed"], obs["cancelled"], obs["timed_out"], obs["http_error"]) == (False, True, False, False)
        assert obs["request_sent"] is False and obs["client_send_ns"] is None, obs
        assert obs["abort_reason"] == kind, obs
    # the bundle carries the same block; collect returned and recorded the run
    bundle = json.loads((c.pilot / "raw" / first / "bundle.json").read_text("utf-8"))
    assert bundle["outcome"]["send_pacing"]["aborted_at_gate"] == aborted
    ledger = c.ledger()
    assert ledger["state"] != "COLLECTING", ledger["state"]
    assert (ledger["runs"][first]["status"], ledger["runs"][first]["reason"]) == ("PARTIAL", reason)


@pytest.mark.parametrize("engine_cls", [FakeEngine, _SwallowingEngine], ids=["raised", "swallowed"])
def test_confirmed_o4_abort_meets_a_request_at_its_gate(engine_cls: type, tmp_path: Path, monkeypatch,
                                                         capsys) -> None:
    """An O4 abort while a request waits at its send gate: collect returns, the run ends PARTIAL with
    CLIENT_TIMEOUT_CONFIRMED_STOP, the request is a cancelled, never-sent observation (no send stamp) counted
    in ``send_pacing.aborted_at_gate``, and L4 goes on with the next run. Both shapes of the gate's error:
    raised to the dispatcher (the rehearsal engine), or turned into a FAILED result (the production
    stream backend's catch-all)."""
    o4 = _O4Collect(tmp_path, monkeypatch, probe_sleep_s=0.0, gate_occupied=True, engine_cls=engine_cls)
    rc = o4.c.collect()
    err = capsys.readouterr().err
    assert "SendAbortedError" not in err, err
    _assert_aborted_at_gate(o4, REASON, REASON)
    assert rc == 2, err
    assert o4.c.status() == [("PARTIAL", REASON), DONE_OK]


def test_client_disconnect_abort_meets_a_request_at_its_gate(tmp_path: Path, monkeypatch, capsys) -> None:
    """Another abort path (CLIENT_DISCONNECTED) with a request waiting at its gate: collect returns, the run
    ends PARTIAL with its original reason, the request is counted aborted at the gate."""
    o4 = _O4Collect(tmp_path, monkeypatch, probe_sleep_s=0.0, gate_occupied=True, fault="disconnect")
    o4.c.collect()
    err = capsys.readouterr().err
    assert "SendAbortedError" not in err, err
    _assert_aborted_at_gate(o4, "CLIENT_DISCONNECTED", "CLIENT_DISCONNECTED")


# --- T-D4.4: the S1-S2 late stop_owned reproduction, repeated ----------------------------------------------

# Reviewer ruling 2026-12-03 (K2): the README timings x 3 (0.3 / 0.3 / 0.4 s), so that the synchronous writes
# before the first request (about 0.1-0.15 s on a slow disk) do not spend the budget before the late stop is set
# up. The ratios are the README's; on a slow disk (K1-K5 shim) all three variants pass with these values.
S1_BUDGET_S = 0.9  # README: authorization of 0.3 s, x 3
S1_GRACE_S = 0.9  # cancel_grace_s of 0.3 s, x 3
S1_DISPATCH_SLEEP_S = 1.2  # the request worker has ended before the decision (budget + grace); 0.4 s x 3


def _s1_runner(campaigns_root: Path, campaign_id: str, release_path: Path) -> tuple[NvidiaRuntime, CampaignRunner]:
    """The README's S1 setup: the real CampaignRunner with the real NvidiaRuntime on a v1 fixture campaign.
    Also built by the fresh process of S2 (the manifests are deterministic per campaign id)."""
    _q, _c, _f, main_manifest, approvals = _build_valid_upstream_and_main_manifest(campaign_id)
    config = load_campaign(Path("configs/nvidia-campaign-v1.toml"))
    run = replace(expand_runs(config)[0], attempt_budget=2, completion_target=2)
    authorization = {"manifest_sha256": main_manifest["manifest_sha256"], "run_scope": campaign_id,
                     "max_seconds": S1_BUDGET_S, "max_usd": 50.0}
    rt = NvidiaRuntime(
        campaign_id=campaign_id,
        root_dir=campaigns_root,
        release_manifest=release_path,
        verified_manifest=main_manifest,
        verified_approvals=approvals,
        authorization=authorization,
        request_dispatcher=lambda _r, _i, _t: (time.sleep(S1_DISPATCH_SLEEP_S), {"status": "ok", "completed": True})[1],
        warmup_runner=lambda _r, _p, _t: {"warmup_completed": 200, "converged": True,
                                          "windows": default_converged_warmup_windows()},
        drain_probe=lambda _r, _t: {"active_after_drain": 0, "waiting_after_drain": 0, "drained": True},
        cancel_grace_s=S1_GRACE_S,
    )
    runner = CampaignRunner(
        campaign_id=campaign_id,
        runs=[run],
        root_dir=campaigns_root,
        backend=rt,
        hardware_fingerprint={"gpu_uuid": "GPU-1", "image_digest": "sha256:" + "a" * 64, "source_sha256": "b" * 64},
        authorized_ceiling=authorization,
        verified_manifest=main_manifest,
        verified_approvals=approvals,
        lambda_cap_by_model={"main7b": 9.5, "external3b": 15.5},
    )
    return rt, runner


_S2_SCRIPT = r"""
import json, sys
from pathlib import Path
from paper1 import nvidia_campaign as camp
from paper1.nvidia_runtime import UnconfirmedStopError, stop_owned_campaign
from tests.test_d4_o4_confirmed_timeout import _s1_runner

root, campaign_id, release, proc = Path(sys.argv[1]), sys.argv[2], Path(sys.argv[3]), Path(sys.argv[4])
cdir = root / campaign_id
out = {}

def resume(step):
    try:
        _rt, runner = _s1_runner(root, campaign_id, release)
        out[step] = {"state": str(getattr(runner.resume_collection(), "value", None))}
    except UnconfirmedStopError as exc:
        out[step] = {"refused": "UnconfirmedStopError", "detail": str(exc)[:400]}
    except Exception as exc:
        out[step] = {"error": type(exc).__name__, "detail": str(exc)[:400]}

def resolve(step):
    try:
        rec = camp.resolve_unconfirmed_stop(cdir, campaign_id, operator="T-D4.4 test operator",
                                            gpu_probe=lambda: "", ports_probe=lambda: "22", runtime_cfg=None,
                                            proc_root=proc, boot_id="boot-T")
        out[step] = {"rc": 0, "unconfirmed_stop_id": rec.get("unconfirmed_stop_id")}
    except camp.UnconfirmedStopResolutionRefused as exc:
        out[step] = {"refused": exc.code}

resume("1_resume")
resolve("2_resolve")
rep = stop_owned_campaign(cdir, campaign_id=campaign_id, term_timeout_s=0.5, kill_timeout_s=0.5)
out["3_stop_owned"] = {"lock_released": bool(rep.get("lock_released")), "lock_exists": (cdir / "manifest" / "launcher.lock.json").exists()}
resolve("4_resolve")
resume("5_resume")
ledger = json.loads((cdir / "manifest" / "campaign-ledger.json").read_text("utf-8"))
usage = json.loads((cdir / "manifest" / "budget-usage.json").read_text("utf-8"))
out["5_after"] = {"ledger_state": ledger.get("state"), "ledger_stop_reason": ledger.get("stop_reason"),
                  "usage_flags": [usage.get("stop_confirmed"), usage.get("unsafe_unconfirmed_stop"),
                                  usage.get("unconfirmed_stop_id")],
                  "ledger_flags": [ledger.get("stop_confirmed"), ledger.get("unsafe_unconfirmed_stop"),
                                   ledger.get("unconfirmed_stop_id")]}
print("S2-RESULT " + json.dumps(out, sort_keys=True))
"""


def _flags(payload: dict[str, Any]) -> tuple[Any, Any, Any]:
    return payload.get("stop_confirmed"), payload.get("unsafe_unconfirmed_stop"), payload.get("unconfirmed_stop_id")



def _s1_main(variant: str, campaigns_root: Path, campaign_id: str, release_path: Path) -> dict[str, Any]:
    """S1 (README), run in its own process: the stubs are set on the classes and the module (the process
    exits afterwards). The stop of owned processes waits on an event in the bounded helper, outlives the
    cleanup deadline, then releases the launcher lock as the real function does. The late thread finishes
    right after the final mark ("before"), or after ``resume_collection`` returned ("after"; then also
    ``NvidiaRuntime.stop_owned`` for "direct6072")."""
    release_stop, late_done = threading.Event(), threading.Event()
    fired = {"before": False}

    def late_stop_owned_campaign(campaign_dir, *, campaign_id, term_timeout_s=2.0, kill_timeout_s=2.0, **_kw):
        if not release_stop.wait(10.0):
            raise RuntimeError("the late stop was never released")
        (Path(campaign_dir) / "manifest" / "launcher.lock.json").unlink(missing_ok=True)
        return {"lock_released": True, "stopped_owned_pids": [4242], "terminated_via": "SIGTERM"}

    real_late = NvidiaRuntime._stop_owned_on_watchdog_timeout
    real_mark = BudgetWatchdog.mark_unconfirmed_stop

    def stop_owned_on_timeout(self):
        try:
            return real_late(self)
        finally:
            late_done.set()

    def mark(wd, reason, **kw):
        out = real_mark(wd, reason, **kw)
        if variant == "before" and not fired["before"] and str(reason).startswith("CLEANUP_DEADLINE_EXCEEDED"):
            fired["before"] = True  # the final mark: the late thread finishes now, before quarantine and persist
            release_stop.set()
            late_done.wait(10.0)
        return out

    nrt.stop_owned_campaign = late_stop_owned_campaign
    NvidiaRuntime._has_recorded_owned_processes = lambda self: True  # type: ignore[method-assign]
    NvidiaRuntime._stop_owned_on_watchdog_timeout = stop_owned_on_timeout  # type: ignore[method-assign]
    BudgetWatchdog.mark_unconfirmed_stop = mark  # type: ignore[method-assign]

    rt, runner = _s1_runner(campaigns_root, campaign_id, release_path)
    state = runner.resume_collection()
    if variant != "before":
        release_stop.set()
    late_finished = late_done.wait(10.0)
    if variant == "direct6072":
        rt.stop_owned()  # the :6072 writer, after the decision
    rt.watchdog.close()
    return {"state": getattr(state, "value", str(state)), "fired_before": fired["before"],
            "late_finished": late_finished}


_S1_SCRIPT = r"""
import json, sys
from pathlib import Path
from tests.test_d4_o4_confirmed_timeout import _s1_main

out = _s1_main(sys.argv[1], Path(sys.argv[2]), sys.argv[3], Path(sys.argv[4]))
print("S1-RESULT " + json.dumps(out, sort_keys=True))
"""


def _run_script(script: str, tag: str, *args: str) -> dict[str, Any]:
    project = Path(__file__).resolve().parents[1]
    env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1",
           "PYTHONPATH": os.pathsep.join([str(project / "src"), str(project / "tests"), str(project)])}
    done = subprocess.run([sys.executable, "-c", script, *args], cwd=project, env=env, capture_output=True,
                          text=True, timeout=180, check=False)
    lines = [ln for ln in done.stdout.splitlines() if ln.startswith(tag + " ")]
    assert done.returncode == 0 and lines, (tag, done.returncode, done.stdout[-2000:], done.stderr[-4000:])
    return json.loads(lines[-1][len(tag) + 1:])


# K5 (2026-12-02): local disk. With the README's 0.3 s budget, a slow disk spent it in the synchronous writes
# before the first request, the stop was confirmed at stage_boundary and the late stop was never set up (K2).
# The timings are now x 3 (ruling of 2026-12-03); the marker stays, as ruled.
@pytest.mark.basetemp_disk("local")
@pytest.mark.parametrize("variant", ["before", "after", "direct6072"])
def test_late_stop_owned_s1_s2_repeated(variant: str, tmp_path: Path) -> None:
    """T-D4.4 (README S1, S2), each in its own process, as in the README (S2's real ``stop-owned`` step
    signals the lock's recorded owner, so S1's process must have exited). S1: a request preempted by the
    budget; the late stop of owned processes finishes before the main thread's quarantine and persist,
    after everything, or after everything followed by a direct ``NvidiaRuntime.stop_owned``. In each, the
    stop id and the unconfirmed flags survive in budget-usage.json and the ledger. S2 (fresh process, on a
    copy): resume refuses without a resolution record; resolve-unconfirmed-stop succeeds bound to the id."""
    import hashlib

    campaign_id = "p1-nv-d4-s1-" + variant.replace("6072", "")
    campaigns_root = tmp_path / "campaigns"
    sample = tmp_path / "sample_tracked.txt"
    sample.write_text("paper1-release-fixture\n", encoding="utf-8")
    release_path = tmp_path / "release.json"
    release_path.write_text(json.dumps({"schema_version": "paper1-nvidia-release-v1", "release_id": "rel-test-v1",
                                        "file_digests": {"sample_tracked.txt": hashlib.sha256(sample.read_bytes()).hexdigest()}},
                                       indent=2, sort_keys=True) + "\n", encoding="utf-8")

    s1 = _run_script(_S1_SCRIPT, "S1-RESULT", variant, str(campaigns_root), campaign_id, str(release_path))
    assert s1["state"] == "PARTIAL" and s1["late_finished"] is True, s1
    assert s1["fired_before"] is (variant == "before"), s1

    # S1: the final state on disk
    cdir = campaigns_root / campaign_id
    usage = json.loads((cdir / "manifest" / "budget-usage.json").read_text("utf-8"))
    ledger = json.loads((cdir / "manifest" / "campaign-ledger.json").read_text("utf-8"))
    stop_id = usage.get("unconfirmed_stop_id")
    assert type(stop_id) is str and stop_id
    for payload in (usage, ledger, ledger["budget_usage"]):
        assert _flags(payload) == (False, True, stop_id), (variant, _flags(payload))
        assert str(payload["unconfirmed_stop_reason"]).startswith("CLEANUP_DEADLINE_EXCEEDED"), payload["unconfirmed_stop_reason"]
    assert (ledger["state"], ledger.get("stop_reason")) == ("PARTIAL", "BUDGET_CEILING_EXCEEDED")
    lock_path = cdir / "manifest" / "launcher.lock.json"
    if variant == "direct6072":
        assert not lock_path.exists()  # the stub released it, as the real function does
    else:
        lock = json.loads(lock_path.read_text("utf-8"))
        assert (lock["stop_confirmed"], lock["unsafe_unconfirmed_stop"]) == (False, True), lock

    # S2: a fresh process on a copy of the final state
    copy_root = tmp_path / "s2" / "campaigns"
    shutil.copytree(campaigns_root, copy_root)
    proc = tmp_path / "proc-empty"
    proc.mkdir()
    s2 = _run_script(_S2_SCRIPT, "S2-RESULT", str(copy_root), campaign_id, str(release_path), str(proc))
    assert s2["1_resume"].get("refused") == "UnconfirmedStopError", s2["1_resume"]
    assert "CLEANUP_DEADLINE_EXCEEDED" in s2["1_resume"]["detail"]
    if variant == "direct6072":
        assert s2["2_resolve"] == {"rc": 0, "unconfirmed_stop_id": stop_id}, s2
        assert s2["4_resolve"] == {"refused": "ALREADY_RESOLVED"}, s2
    else:
        assert s2["2_resolve"] == {"refused": "LAUNCHER_LOCK_PRESENT"}, s2
        assert s2["3_stop_owned"]["lock_exists"] is False, s2
        assert s2["4_resolve"] == {"rc": 0, "unconfirmed_stop_id": stop_id}, s2
    # Step 5 (review M3, README S2 table): the resume passes the unconfirmed-stop gate, then stops at
    # stage_boundary on the fixture's 0.3 s budget (BudgetExceededError); budget-usage.json becomes confirmed
    # with no id (U7) and the ledger keeps the flags and the id (U4, append only).
    assert s2["5_resume"].get("refused") is None, s2["5_resume"]
    assert s2["5_resume"].get("error") == "BudgetExceededError", s2["5_resume"]
    assert "phase=stage_boundary" in s2["5_resume"]["detail"], s2["5_resume"]
    assert s2["5_after"]["usage_flags"] == [True, False, None], s2["5_after"]
    assert s2["5_after"]["ledger_flags"] == [False, True, stop_id], s2["5_after"]
    assert (s2["5_after"]["ledger_state"], s2["5_after"]["ledger_stop_reason"]) == ("PARTIAL", "BUDGET_CEILING_EXCEEDED")
    record = json.loads((copy_root / campaign_id / "manifest" / "unconfirmed-stop-resolutions" / "1.json").read_text("utf-8"))
    assert record["unconfirmed_stop_id"] == stop_id


def test_complete_bundles_keep_the_pre_d4_send_pacing_block(tmp_path: Path, monkeypatch, capsys) -> None:
    """Final review item 10 (ruling 2026-11-30): ``send_pacing.aborted_at_gate`` is emitted only in an
    aborted run's result; a COMPLETE run's send_pacing block has exactly the keys it had before D4, so
    COMPLETE bundles stay schema-identical."""
    o4 = _O4Collect(tmp_path, monkeypatch, probe_sleep_s=0.0, gate_occupied=True)
    o4.c.collect()
    capsys.readouterr()
    first, second = o4.c.order[0], o4.c.order[1]
    assert "aborted_at_gate" in o4.results[first]["send_pacing"]
    bundle = json.loads((o4.c.pilot / "raw" / second / "bundle.json").read_text("utf-8"))
    assert bundle["outcome"]["status"] == "COMPLETE"
    assert set(bundle["outcome"]["send_pacing"]) == {
        "mode", "lead_s", "coarse_margin_s", "step_s", "spin_s", "late_at_gate", "min_gate_slack_s"}
