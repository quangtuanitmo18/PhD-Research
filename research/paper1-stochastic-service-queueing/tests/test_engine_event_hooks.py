"""Execute the actual patched AST with fakes below the MLX boundary, never import MLX."""

from __future__ import annotations

import ast
import copy
import io
import json
import logging
import os
import signal
import socket
import subprocess
import sys
import threading
import time
import traceback
import uuid
import warnings
from collections import deque
from dataclasses import dataclass, field, replace
from email.message import Message
from pathlib import Path
from queue import Queue
from types import SimpleNamespace

import pytest

from paper1.engine_event_runtime import EventRecorder, InvalidRequestIdentity
from tests.test_engine_event_source import source_module

ROOT = Path(__file__).resolve().parents[1]
INSTALLED = ROOT / ".venv-mlx/lib/python3.12/site-packages/mlx_lm"


def test_unavailable_pinned_source_is_a_failing_process_not_a_skipped_gate(tmp_path):
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            (
                "import sys, pytest; from pathlib import Path; "
                "import tests.test_engine_event_hooks as hooks; "
                "hooks.INSTALLED = Path(sys.argv[1]); "
                "code = pytest.main(['tests/test_engine_event_hooks.py::"
                "test_real_step_materializes_before_first_and_finish_and_before_outer_prompt_work[length]', "
                "'-q', '-p', 'no:cacheprovider', '--tb=short']); "
                "assert not any(n == 'mlx' or n.startswith('mlx.') for n in sys.modules); "
                "raise SystemExit(code)"
            ),
            str(tmp_path / "unavailable-mlx_lm"),
        ],
        cwd=ROOT,
        env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
        capture_output=True,
        text=True,
        timeout=20,
        check=False,
    )
    assert result.returncode == 1, result.stdout + result.stderr
    assert "pinned installed source is unavailable" in result.stdout
    assert "skipped" not in result.stdout


@pytest.fixture(scope="module")
def patched(tmp_path_factory):
    patch = ROOT / "experiments/patches/mlx-lm-0.31.3-engine-events.patch"
    assert patch.is_file(), "the audited unified hook patch is not implemented"
    if not INSTALLED.is_dir():
        pytest.fail("pinned installed source is unavailable; actual-function qualification gate cannot run")
    target = tmp_path_factory.mktemp("patched-ast") / "source"
    source_module().prepare_engine_copy(
        INSTALLED, target, patch, ROOT / "src/paper1/engine_event_runtime.py"
    )
    return {
        name: ast.parse((target / "mlx_lm" / name).read_text())
        for name in ("server.py", "generate.py")
    }


def extract(tree, names, namespace):
    nodes = [
        node
        for node in tree.body
        if isinstance(node, (ast.ClassDef, ast.FunctionDef)) and node.name in names
    ]
    assert {node.name for node in nodes} == set(names), "required actual hook definitions absent"
    module = ast.Module(
        body=[
            ast.ImportFrom(module="__future__", names=[ast.alias(name="annotations")], level=0),
            *nodes,
        ],
        type_ignores=[],
    )
    # Only the locally hash-verified upstream/checked-in patched AST is executed.
    exec(compile(ast.fix_missing_locations(module), "<actual-patched-mlx-ast>", "exec"), namespace)  # noqa: S102
    return namespace


@pytest.fixture
def hooks(patched):
    trace = []
    rec = EventRecorder("run", "instance", enabled=True, clock_ns=lambda: len(trace))
    original_record = rec.record

    def record(kind, **kwargs):
        trace.append(kind)
        return original_record(kind, **kwargs)

    rec.record = record
    ns = {
        "dataclass": dataclass,
        "field": field,
        "replace": replace,
        "deque": deque,
        "copy": copy,
        "time": time,
        "threading": threading,
        "Thread": threading.Thread,
        "signal": signal,
        "Lock": threading.Lock,
        "Queue": Queue,
        "Path": Path,
        "os": os,
        "socket": socket,
        "warnings": warnings,
        "logging": logging,
        "json": json,
        "uuid": uuid,
        "get_runtime": lambda: rec,
        "InvalidRequestIdentity": InvalidRequestIdentity,
        "DEFAULT_MAX_TOKENS": 100,
        "contextlib": __import__("contextlib"),
        "BaseHTTPRequestHandler": object,
        "ThreadingHTTPServer": object,
    }
    extract(
        patched["generate.py"],
        ["_Paper1EngineContext", "GenerationBatch", "PromptProcessingBatch", "BatchGenerator"],
        ns,
    )
    extract(
        patched["server.py"],
        [
            "_Paper1Request",
            "CompletionRequest",
            "GenerationContext",
            "Response",
            "ResponseGenerator",
            "APIHandler",
            "_process_control_tokens",
            "_paper1_configure",
            "_run_http_server",
            "ModelDescription",
            "SamplingArguments",
            "LogitsProcessorArguments",
            "GenerationArguments",
            "ToolCallFormatter",
        ],
        ns,
    )
    return SimpleNamespace(ns=ns, rec=rec, trace=trace)


def identity(hooks, harness_id="request-1"):
    request = hooks.ns["_Paper1Request"](hooks.rec, hooks.rec.register_attempt([harness_id], None))
    request.bind_server("response-" + harness_id)
    return request


class Tensor:
    """Only model-level operations used by the audited GenerationBatch._step."""

    def __init__(self, trace, values=(42,)):
        self.trace, self.values = trace, values

    def __getitem__(self, item):
        return self

    def __sub__(self, other):
        return self

    def __iter__(self):
        return iter([self] * len(self.values))

    def tolist(self):
        self.trace.append("materialized")
        return list(self.values)


class PromptBatch:
    def __init__(self, trace):
        self.uids, self.trace = [], trace

    def __len__(self):
        return len(self.uids)

    def extend(self, other):
        self.uids.extend(other.uids)
        self.trace.append("full_group_extended")

    def prompt(self, tokens):
        self.trace.append("outer_prompt_work")

    def filter(self, keep):
        self.uids = [self.uids[i] for i in keep]


def token_batch(hooks, *, terminal="length"):
    ns, trace = hooks.ns, hooks.trace
    ns["mx"] = SimpleNamespace(
        async_eval=lambda *args: trace.append("next_token_async"),
        eval=lambda *args: trace.append("current_eval"),
        logsumexp=lambda *args, **kwargs: 0,
        clear_cache=lambda: trace.append("clear_cache"),
    )
    batch = ns["GenerationBatch"].__new__(ns["GenerationBatch"])
    batch.uids = [7]
    batch.tokens = [[101]]
    batch.prompt_cache = []
    batch.logits_processors = []
    batch.samplers = []
    batch._token_context = []
    batch._num_tokens = [0]
    batch.max_tokens = [1 if terminal == "length" else 4]
    batch._matcher_states = [None]
    batch.state_machines = [
        SimpleNamespace(
            match=lambda s, t: (
                None,
                (42,) if terminal == "stop" else None,
                None if terminal == "stop" else "normal",
            )
        )
    ]
    batch._next_tokens = Tensor(trace)
    batch._next_logprobs = [Tensor(trace)]
    batch.fallback_sampler = lambda p: Tensor(trace)
    batch.model = lambda *a, **k: Tensor(trace)
    batch.extract_cache = lambda i: trace.append("extract_cache") or []
    batch._paper1_context = ns["_Paper1EngineContext"](hooks.rec)
    batch._paper1_context.bind(7, identity(hooks))
    return batch


def outer_batch(hooks, generation):
    cls = hooks.ns["BatchGenerator"]
    outer = cls.__new__(cls)
    outer._paper1_context = generation._paper1_context
    outer._generation_batch = generation
    outer._prompt_batch = PromptBatch(hooks.trace)
    outer._unprocessed_sequences = deque()
    outer._currently_processing = []
    outer._steps_counter = outer._gen_tokens_counter = outer._prompt_tokens_counter = 0
    outer._prompt_time_counter = 0
    outer._old_wired_limit = None
    outer.completion_batch_size = 4
    outer.prefill_batch_size = 2
    outer.prefill_step_size = 512
    return outer


@pytest.mark.parametrize("terminal", ["length", "stop"])
def test_real_step_materializes_before_first_and_finish_and_before_outer_prompt_work(
    hooks, terminal
):
    generation = token_batch(hooks, terminal=terminal)
    outer = outer_batch(hooks, generation)
    _, responses = outer._next()
    assert responses[0].token == 42 and responses[0].finish_reason == terminal
    observed = [
        x
        for x in hooks.trace
        if x
        in {
            "next_token_async",
            "current_eval",
            "materialized",
            "FIRST_TOKEN_READY",
            "GENERATION_FINISHED",
            "extract_cache",
            "outer_prompt_work",
        }
    ]
    assert observed == [
        "next_token_async",
        "current_eval",
        "materialized",
        "FIRST_TOKEN_READY",
        "GENERATION_FINISHED",
        "extract_cache",
        "outer_prompt_work",
    ]
    events = hooks.rec.snapshot()
    assert [(e.kind, e.engine_step_id, dict(e.payload)) for e in events] == [
        ("FIRST_TOKEN_READY", 1, {"raw_generation_token_count": 1}),
        ("GENERATION_FINISHED", 1, {"finish_reason": terminal, "raw_generation_token_count": 1}),
    ]
    outer._next()  # Empty calls still consume a step, but do not emit a step event.
    assert outer._paper1_context.step_id == 2
    assert len(hooks.rec.snapshot()) == 2


def test_first_raw_token_is_logged_once_with_no_generated_text(hooks):
    generation = token_batch(hooks, terminal=None)
    outer = outer_batch(hooks, generation)
    outer._next()
    outer._next()
    assert [e.kind for e in hooks.rec.snapshot()] == ["FIRST_TOKEN_READY"]
    assert dict(hooks.rec.snapshot()[0].payload) == {"raw_generation_token_count": 1}


def test_post_decision_snapshot_includes_full_group_excludes_finished_and_removed(hooks):
    generation = token_batch(hooks)
    outer = outer_batch(hooks, generation)
    outer._unprocessed_sequences = deque([(9,), (10,), (11,)])

    def make(n):
        uids = [outer._unprocessed_sequences.popleft()[0] for _ in range(n)]
        return SimpleNamespace(uids=uids)

    outer._make_batch = make
    outer._next()
    snapshots = [e for e in hooks.rec.snapshot() if e.kind == "ADMISSION_SNAPSHOT"]
    assert len(snapshots) == 1
    assert dict(snapshots[0].payload) == {
        "C_adm": 2,
        "Q_adm": 1,
        "active_uids": (9, 10),
        "waiting_uids": (11,),
        "newly_admitted_uids": (9, 10),
    }
    admitted = [e for e in hooks.rec.snapshot() if e.kind == "FIRST_ADMITTED"]
    assert [
        (e.engine_uid, e.engine_step_id, e.admission_decision_id, dict(e.payload)) for e in admitted
    ] == [(9, 1, 1, {"C_adm": 2, "Q_adm": 1}), (10, 1, 1, {"C_adm": 2, "Q_adm": 1})]
    assert hooks.trace.index("full_group_extended") < hooks.trace.index("FIRST_ADMITTED")
    outer.remove([9])
    assert 9 not in outer._prompt_batch.uids
    outer._next()
    latest = [e for e in hooks.rec.snapshot() if e.kind == "ADMISSION_SNAPSHOT"][-1]
    assert latest.payload["active_uids"] == (10, 11)


def test_enqueue_occurs_after_append_before_identity_join(hooks):
    generation = token_batch(hooks)
    outer = outer_batch(hooks, generation)
    outer._uid_count = 0
    outer.max_tokens, outer.logits_processors, outer._default_state_machine = 32, [], object()
    outer._make_new_cache = list
    original = hooks.rec.record

    def at_enqueue(kind, **kwargs):
        if kind == "ENGINE_ENQUEUED":
            assert [s[0] for s in outer._unprocessed_sequences] == [0]
        return original(kind, **kwargs)

    hooks.rec.record = at_enqueue
    assert outer.insert_segments([[[1, 2]]]) == [0]
    event = hooks.rec.snapshot()[0]
    assert (event.kind, event.engine_uid, event.engine_step_id, event.attempt_id) == (
        "ENGINE_ENQUEUED",
        0,
        None,
        None,
    )
    outer._paper1_context.bind(0, identity(hooks, "request-2"))
    assert hooks.rec.health()["join_count"] == 2


@pytest.mark.parametrize("disconnect", [False, True])
def test_actual_hook_envelopes_pass_production_validator(hooks, tmp_path, disconnect):
    from paper1.engine_event_validation import validate_engine_events
    from tests.engine_event_fixtures import complete_fixture

    fixture = complete_fixture()
    now = [0]
    rec = EventRecorder(fixture["manifest"]["run_id"], fixture["manifest"]["server_instance_id"],
                        enabled=True, clock_ns=lambda: now[0])
    context = hooks.ns["_Paper1EngineContext"](rec)
    requests = {}
    for e in fixture["events"]:
        now[0] = e.timestamp_ns
        uid = int(e.attempt_id.split("-")[-1]) if e.attempt_id else None
        if e.kind == "FRONTEND_SUBMITTED":
            request = hooks.ns["_Paper1Request"](rec, rec.register_attempt([f"request-{uid}"], None))
            request.bind_server(f"response-{uid}")
            request.frontend()
            requests[uid] = request
        elif e.kind == "ENGINE_ENQUEUED":
            context.record(e.kind, uid, step=False)
            context.bind(uid, requests[uid])
        elif e.kind == "HTTP_STREAM_FINISHED":
            if disconnect and uid == 27:
                requests[uid].terminate("disconnect", "http_disconnect")
            else:
                requests[uid].http_finished(7)
        else:
            context.step_id = e.engine_step_id
            payload = dict(e.payload)
            if e.kind == "GENERATION_FINISHED":
                payload["raw_generation_token_count"] = 7
            context.record(e.kind, uid, decision=e.admission_decision_id, payload=payload)
            if e.kind == "GENERATION_FINISHED":
                requests[uid].engine_finished(e.engine_step_id)
    raw = rec.snapshot()
    rec.flush(tmp_path / "flushed")
    fixture["events"] = raw
    fixture["joins"] = json.loads((tmp_path / "flushed/joins.json").read_text())
    fixture["execution"]["recorder_health"] = rec.health()
    for row in fixture["client_rows"]:
        row.update(filtered_control_tokens=0, input_tokens=64, expected_input_tokens=64,
                   output_tokens_max=32)
    if disconnect:
        fixture["client_rows"][-1]["status"] = "HTTP_ERROR"
    report = validate_engine_events(**fixture)
    assert report.status == ("FAILED_SMOKE" if disconnect else "ENGINE_EVENT_SMOKE_VERIFIED"), report.reasons
    assert report.capabilities["admission_state_consistency"] is True
    assert all(e.attempt_id is None for e in raw if e.kind == "ENGINE_ENQUEUED")


def test_frontend_event_precedes_queue_put_and_preserves_generation_arguments(hooks):
    ns = hooks.ns
    generator = ns["ResponseGenerator"].__new__(ns["ResponseGenerator"])
    generator._paper1_lock = threading.Lock()
    generator._paper1_owned = {}
    generator._stop = False
    req = ns["CompletionRequest"]("text", "private prompt", [], None, None, identity(hooks))
    args = object()
    ctx = ns["GenerationContext"](False, False, None, {(42,): "EOS"}, [1])

    class Dispatch:
        def put(self, entry):
            assert hooks.rec.snapshot()[-1].kind == "FRONTEND_SUBMITTED"
            response_queue, received_req, received_args = entry
            assert received_req is req and received_args is args
            response_queue.put(ctx)
            response_queue.put(None)

    generator.requests = Dispatch()
    got, response = generator.generate(req, args)
    assert got is ctx and list(response) == []


@pytest.mark.parametrize("values", [[], ["a", "b"], ["bad id"]])
def test_invalid_headers_are_distinct_rejected_attempts_before_dispatch(hooks, values):
    handler = hooks.ns["APIHandler"].__new__(hooks.ns["APIHandler"])
    handler.headers = Message()
    for value in values:
        handler.headers.add_header("X-Paper1-Request-ID", value)
    handler.wfile = io.BytesIO()
    statuses = []
    handler._set_completion_headers = statuses.append
    handler.end_headers = lambda: None
    handler._paper1_do_POST_body = lambda: pytest.fail("rejected identity was dispatched")
    handler.do_POST()
    handler.do_POST()
    events = hooks.rec.snapshot()
    assert statuses == [400, 400]
    assert [e.attempt_id for e in events] == ["attempt-1", "attempt-2"]
    assert all(e.kind == "REQUEST_TERMINATED" for e in events)


def test_late_disconnect_does_not_rewrite_engine_finish_or_duplicate_terminal(hooks):
    generation = token_batch(hooks)
    outer = outer_batch(hooks, generation)
    request = generation._paper1_context.requests[7]
    outer._next()
    request.terminate("disconnected", "http_disconnect")
    outer.remove([7])
    assert [e.kind for e in hooks.rec.snapshot()] == [
        "FIRST_TOKEN_READY",
        "GENERATION_FINISHED",
        "REQUEST_TERMINATED",
    ]


def test_disconnect_after_frontend_but_before_uid_binding_waits_for_engine_outcome(hooks):
    request = identity(hooks)
    request.frontend()
    request.terminate("disconnected", "http_disconnect")
    assert [e.kind for e in hooks.rec.snapshot()] == ["FRONTEND_SUBMITTED"]
    context = hooks.ns["_Paper1EngineContext"](hooks.rec)
    context.record("ENGINE_ENQUEUED", 0, step=False)
    context.bind(0, request)
    context.begin_step()
    context.removed([0])
    assert [e.kind for e in hooks.rec.snapshot()] == [
        "FRONTEND_SUBMITTED",
        "ENGINE_ENQUEUED",
        "REQUEST_TERMINATED",
    ]
    assert hooks.rec.snapshot()[-1].engine_step_id == 1


def test_waiting_cancellation_is_removed_before_any_later_admission(hooks):
    generation = token_batch(hooks)
    outer = outer_batch(hooks, generation)
    request = identity(hooks, "cancel-before-admission")
    outer._paper1_context.bind(9, request)
    outer._unprocessed_sequences = deque([(9,)])
    request.terminate("cancelled", "client_cancelled")
    outer._next()
    assert not outer._unprocessed_sequences
    assert not any(e.kind == "FIRST_ADMITTED" and e.engine_uid == 9 for e in hooks.rec.snapshot())
    assert next(e for e in hooks.rec.snapshot() if e.engine_uid == 9).kind == "REQUEST_TERMINATED"


def test_disconnect_pending_until_actual_removal_has_one_precise_terminal(hooks):
    generation = token_batch(hooks, terminal=None)
    outer = outer_batch(hooks, generation)
    request = generation._paper1_context.requests[7]
    outer._next()
    request.terminate("disconnected", "http_disconnect")
    assert [e.kind for e in hooks.rec.snapshot()] == ["FIRST_TOKEN_READY"]
    outer.remove([7])
    termination = hooks.rec.snapshot()[-1]
    assert termination.kind == "REQUEST_TERMINATED" and termination.engine_step_id == 1
    assert termination.payload["outcome"] == "disconnected"
    assert not outer._generation_batch.uids


def test_disabled_real_generation_and_outer_scheduler_equal_original(hooks, patched):
    hooks.rec.enabled = False
    generation = token_batch(hooks)
    outer = outer_batch(hooks, generation)
    _, actual = outer._next()
    original_ns = dict(hooks.ns)
    extract(
        ast.parse((INSTALLED / "generate.py").read_text()),
        ["GenerationBatch", "BatchGenerator"],
        original_ns,
    )
    old_generation_cls, old_outer_cls = (
        original_ns["GenerationBatch"],
        original_ns["BatchGenerator"],
    )
    generation = token_batch(hooks)
    generation.__class__ = old_generation_cls
    outer = outer_batch(hooks, generation)
    outer.__class__ = old_outer_cls
    _, expected = outer._next()
    assert [(r.uid, r.token, r.finish_reason, r.all_tokens) for r in actual] == [
        (r.uid, r.token, r.finish_reason, r.all_tokens) for r in expected
    ]
    assert hooks.rec.snapshot() == ()


def test_partial_runtime_controls_fail_before_worker_start(hooks, monkeypatch):
    for name in ("RUN_ID", "SERVER_INSTANCE_ID", "ENABLED", "STAGING_DIR"):
        monkeypatch.delenv("PAPER1_MEI_" + name, raising=False)
    assert hooks.ns["_paper1_configure"]() is None
    monkeypatch.setenv("PAPER1_MEI_RUN_ID", "run")
    with pytest.raises(ValueError, match="controls"):
        hooks.ns["_paper1_configure"]()


def make_handler(hooks, generate, body=None):
    cls = hooks.ns["APIHandler"]
    handler = cls.__new__(cls)
    handler.created, handler.system_fingerprint = 123, "fake"
    handler.path = "/v1/chat/completions"
    handler.headers = Message()
    handler.headers.add_header("X-Paper1-Request-ID", "handler-1")
    body = body or {
        "messages": [{"role": "user", "content": "private-prompt"}],
        "stream": True,
        "stream_options": {"include_usage": True},
    }
    raw = json.dumps(body).encode()
    handler.headers.add_header("Content-Length", str(len(raw)))
    handler.rfile = io.BytesIO(raw)
    handler.response_generator = SimpleNamespace(
        generate=generate,
        cli_args=SimpleNamespace(
            num_draft_tokens=3,
            max_tokens=32,
            temp=0,
            top_p=1,
            top_k=0,
            min_p=0,
        ),
    )
    handler.statuses = []
    handler._set_completion_headers = handler.statuses.append
    handler._set_stream_headers = handler.statuses.append
    handler.end_headers = lambda: None
    handler.send_header = lambda *a: None

    class Writer(io.BytesIO):
        def flush(self):
            hooks.trace.append("http_flush")

    handler.wfile = Writer()
    return handler


def test_real_http_handler_records_after_done_flush_and_keeps_control_token_usage(hooks):
    ns = hooks.ns
    captured = []

    def generate(request, args, progress_callback):
        captured.append((request, args))
        ctx = ns["GenerationContext"](False, False, None, {(42,): "EOS"}, [1, 2])
        raw = [ns["Response"]("control-token-private-text", 42, None, (42,), 0.0, "stop", ())]
        return ctx, ns["_process_control_tokens"](ctx, raw)

    handler = make_handler(hooks, generate)
    handler.do_POST()
    output = handler.wfile.getvalue().decode()
    assert output.endswith("data: [DONE]\n\n")
    assert "control-token-private-text" not in output
    assert '"completion_tokens": 1' in output
    assert hooks.trace[-2:] == ["http_flush", "HTTP_STREAM_FINISHED"]
    assert captured[0][1].seed is None
    assert captured[0][0].paper1.server_request_id == handler.request_id
    assert dict(hooks.rec.snapshot()[-1].payload) == {"emitted_completion_tokens": 1}


def test_final_done_write_failure_is_disconnect_not_http_or_generation_success(hooks):
    ns = hooks.ns
    ctx = ns["GenerationContext"](False, False, None, {(42,): "EOS"}, [1])
    handler = make_handler(
        hooks, lambda *a, **k: (ctx, iter([ns["Response"]("", 42, None, (42,), 0.0, "stop", ())]))
    )

    class BrokenWriter(io.BytesIO):
        def write(self, data):
            if data == b"data: [DONE]\n\n":
                raise BrokenPipeError()
            return super().write(data)

    handler.wfile = BrokenWriter()
    with pytest.raises(BrokenPipeError):
        handler.do_POST()
    assert ctx._should_stop is True
    assert [e.kind for e in hooks.rec.snapshot()] == ["REQUEST_TERMINATED"]
    assert hooks.rec.snapshot()[0].payload["outcome"] == "disconnected"


@pytest.mark.parametrize(
    "failure", ["unknown_path", "missing_length", "invalid_length", "invalid_json"]
)
def test_early_http_rejections_preserve_status_and_do_not_log_private_body(hooks, failure, caplog):
    handler = make_handler(hooks, lambda *a, **k: pytest.fail("early reject dispatched"))
    expected = {
        "unknown_path": 404,
        "missing_length": 411,
        "invalid_length": 400,
        "invalid_json": 400,
    }
    if failure == "unknown_path":
        handler.path = "/unknown"
    elif failure == "missing_length":
        del handler.headers["Content-Length"]
    elif failure == "invalid_length":
        handler.headers.replace_header("Content-Length", "wrong")
    else:
        handler.rfile = io.BytesIO(b"private-invalid-json")
    with caplog.at_level(logging.DEBUG):
        handler.do_POST()
    assert handler.statuses == [expected[failure]]
    assert "private" not in caplog.text
    assert hooks.rec.snapshot()[0].payload["outcome"] == "rejected"


def test_two_http_threads_keep_response_id_and_attempt_on_their_own_request(hooks):
    ns = hooks.ns
    barrier = threading.Barrier(2)
    captured = []

    def generate(request, args, **kwargs):
        barrier.wait(timeout=2)
        captured.append(request.paper1)
        return ns["GenerationContext"](False, False, None, {(42,): "EOS"}, [1]), iter([])

    handlers = [make_handler(hooks, generate), make_handler(hooks, generate)]
    handlers[1].headers.replace_header("X-Paper1-Request-ID", "handler-2")
    threads = [threading.Thread(target=h.do_POST) for h in handlers]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=3)
        assert not thread.is_alive()
    assert {r.server_request_id for r in captured} == {h.request_id for h in handlers}
    assert len({r.attempt_id for r in captured}) == 2
    assert all(h._paper1_request.server_request_id == h.request_id for h in handlers)


def test_shutdown_cancels_owned_handlers_joins_worker_and_handlers_then_flushes(hooks, tmp_path):
    trace = hooks.trace
    hooks.ns["_paper1_control"] = (True, tmp_path / "flushed")
    hooks.ns["get_system_fingerprint"] = lambda: "fake"

    class Connection:
        def shutdown(self, how):
            trace.append("cancel_socket")

    class Server:
        def __init__(self, *args):
            self.socket = SimpleNamespace(close=lambda: trace.append("stop_accepting"))
            self._paper1_connections.add(Connection())

        def serve_forever(self):
            raise KeyboardInterrupt()

        def server_close(self):
            trace.append("join_handlers")

    original_flush = hooks.rec.flush

    def flush(path):
        trace.append("flush")
        original_flush(path)

    hooks.rec.flush = flush
    generator = SimpleNamespace(stop_and_join=lambda: trace.append("join_worker"))
    with pytest.warns(UserWarning):
        hooks.ns["_run_http_server"]("127.0.0.1", 0, generator, server_class=Server)
    assert trace == ["stop_accepting", "cancel_socket", "join_worker", "join_handlers", "flush"]
    assert json.loads((tmp_path / "flushed/recorder-health.json").read_text())["flushed"] is True


def test_worker_exception_cancels_engine_state_and_unblocks_owned_response_queue(hooks):
    batch = outer_batch(hooks, token_batch(hooks, terminal=None))
    batch._next()
    request = batch._paper1_context.requests[7]
    request.response_queue = Queue()
    request.ctx = SimpleNamespace(stop=lambda: hooks.trace.append("ctx_stop"))
    cls = hooks.ns["ResponseGenerator"]
    generator = cls.__new__(cls)
    generator._paper1_lock = threading.Lock()
    generator._paper1_owned = {request.attempt_id: request}
    generator._paper1_batch = batch

    def fail():
        raise RuntimeError("private error details")

    generator._generate_loop = fail
    generator._generate()
    assert generator._stop is True and not batch._generation_batch.uids
    assert isinstance(request.response_queue.get_nowait(), RuntimeError)
    assert [e.kind for e in hooks.rec.snapshot()] == ["FIRST_TOKEN_READY", "REQUEST_TERMINATED"]
    assert hooks.rec.snapshot()[-1].payload["reason_code"] == "engine_exception"


@pytest.mark.parametrize("failure", ["remove", "close", "both"])
def test_cleanup_failures_unblock_all_owned_handlers_preserve_cause_and_allow_flush(
    hooks, tmp_path, caplog, failure
):
    batch = outer_batch(hooks, token_batch(hooks, terminal=None))
    batch._next()
    active = batch._paper1_context.requests[7]
    pending = identity(hooks, "pending-worker-request")
    pending.frontend()
    requests = [active, pending]
    for request in requests:
        request.response_queue = Queue()
    original_error = RuntimeError("private original worker error")
    original_remove, original_close = batch.remove, batch.close

    def remove(uids):
        hooks.trace.append("remove_attempted")
        if failure in {"remove", "both"}:
            raise OSError("private remove error")
        return original_remove(uids)

    def close():
        hooks.trace.append("close_attempted")
        if failure in {"close", "both"}:
            raise OSError("private close error")
        return original_close()

    batch.remove, batch.close = remove, close
    cls = hooks.ns["ResponseGenerator"]
    generator = cls.__new__(cls)
    generator._paper1_lock = threading.Lock()
    generator._paper1_owned = {r.attempt_id: r for r in requests}
    generator._paper1_batch = batch

    def fail():
        raise original_error

    generator._generate_loop = fail
    try:
        with caplog.at_level(logging.ERROR):
            generator._generate()
        terminal = [e for e in hooks.rec.snapshot() if e.kind == "REQUEST_TERMINATED"]
        assert {e.attempt_id for e in terminal} == {r.attempt_id for r in requests}
        assert all(e.payload["reason_code"] == "engine_exception" for e in terminal)
        if failure in {"remove", "both"}:
            assert next(e for e in terminal if e.engine_uid == 7).engine_step_id is None
        assert "remove_attempted" in hooks.trace and "close_attempted" in hooks.trace
        for phase in ("remove", "close") if failure == "both" else (failure,):
            assert f"Paper1 engine cleanup failed: {phase}" in caplog.text
        assert "private" not in caplog.text

        hooks.ns["_paper1_control"] = (True, tmp_path / "cleanup-failure-flush")

        class Server:
            def __init__(self, *args):
                self.socket = SimpleNamespace(close=lambda: None)

            def serve_forever(self):
                raise KeyboardInterrupt()

            def server_close(self):
                # A handler blocked on either the initial context or stream queue
                # can now consume the error before the server joins its handlers.
                for request in requests:
                    error = request.response_queue.get_nowait()
                    assert isinstance(error, RuntimeError)
                    assert generator._paper1_worker_error is original_error
                    assert "private" not in str(error)
                    assert "private" not in "".join(traceback.format_exception(error))

        generator._generation_thread = SimpleNamespace(join=lambda: None)
        with pytest.warns(UserWarning), pytest.raises(RuntimeError, match="cleanup"):
            hooks.ns["_run_http_server"]("127.0.0.1", 0, generator, server_class=Server)
        staging = tmp_path / "cleanup-failure-flush"
        assert json.loads((staging / "recorder-health.json").read_text())["flushed"] is True
        events = [json.loads(line) for line in (staging / "events.jsonl").read_text().splitlines()]
        assert sum(e["kind"] == "REQUEST_TERMINATED" for e in events) == 2
    finally:
        batch.remove, batch.close = original_remove, original_close


def test_http_startup_failure_joins_generation_worker_before_flushing(hooks, tmp_path):
    hooks.ns["_paper1_control"] = (True, tmp_path / "startup-failure")

    class FailingServer:
        def __init__(self, *args):
            raise OSError("port unavailable")

    generator = SimpleNamespace(stop_and_join=lambda: hooks.trace.append("join_worker"))
    with pytest.raises(OSError, match="port unavailable"):
        hooks.ns["_run_http_server"]("127.0.0.1", 0, generator, server_class=FailingServer)
    assert hooks.trace == ["join_worker"]
    assert (tmp_path / "startup-failure/recorder-health.json").is_file()


def test_server_sigterm_and_repeated_signal_flush_once_restore_handlers(hooks, tmp_path):
    hooks.ns["_paper1_control"] = (True, tmp_path / "signal-flush")
    originals = {s: signal.getsignal(s) for s in (signal.SIGINT, signal.SIGTERM)}
    trace = []

    class Server:
        def __init__(self, *_args):
            self.socket = SimpleNamespace(close=lambda: trace.append("closed"))

        def serve_forever(self):
            signal.getsignal(signal.SIGTERM)(signal.SIGTERM, None)

        def server_close(self):
            signal.getsignal(signal.SIGINT)(signal.SIGINT, None)
            trace.append("joined")

    generator = SimpleNamespace(stop_and_join=lambda: trace.append("worker"))
    with pytest.warns(UserWarning):
        hooks.ns["_run_http_server"]("127.0.0.1", 0, generator, server_class=Server)
    assert trace == ["closed", "worker", "joined"]
    assert json.loads((tmp_path / "signal-flush/recorder-health.json").read_text())["flushed"]
    assert {s: signal.getsignal(s) for s in originals} == originals


def test_server_cleanup_timeout_does_not_claim_flush_or_leak_handlers(hooks, tmp_path):
    hooks.ns["_paper1_control"] = (True, tmp_path / "not-flushed")
    originals = {s: signal.getsignal(s) for s in (signal.SIGINT, signal.SIGTERM)}
    waits = []

    class StuckThread:
        def __init__(self, **_kwargs):
            pass

        def start(self):
            pass

        def join(self, timeout):
            waits.append(timeout)

        def is_alive(self):
            return True

    class Server:
        def __init__(self, *_args):
            self.socket = SimpleNamespace(close=lambda: None)

        def serve_forever(self):
            raise KeyboardInterrupt

        def server_close(self):
            pytest.fail("unbounded handler join must not run on main thread")

    hooks.ns["Thread"] = StuckThread
    generator = SimpleNamespace(stop_and_join=lambda: pytest.fail("unbounded worker join"))
    try:
        with pytest.warns(UserWarning), pytest.raises(RuntimeError, match="cleanup"):
            hooks.ns["_run_http_server"]("127.0.0.1", 0, generator, server_class=Server)
        assert waits and 0 <= waits[0] <= 55
        assert not (tmp_path / "not-flushed/recorder-health.json").exists()
        assert {s: signal.getsignal(s) for s in originals} == originals
    finally:
        for signum, handler in originals.items():
            signal.signal(signum, handler)


@pytest.mark.parametrize("path", ["seed", "tools", "template", "draft", "role_mapping"])
def test_unsupported_request_path_never_calls_sequential_fallback_or_model(hooks, path):
    ns = hooks.ns
    cls = ns["ResponseGenerator"]
    generator = cls.__new__(cls)
    generator._is_distributed, generator._stop = False, False
    generator.model_provider = SimpleNamespace(load_default=lambda: None)
    generator._serve_single = lambda *a: pytest.fail("unsupported fallback was run")
    ns["mx"] = SimpleNamespace(default_stream=lambda x: object(), default_device=lambda: object())
    request = ns["CompletionRequest"]("text", "private", [], None, None, identity(hooks))
    args = SimpleNamespace(seed=None, chat_template_kwargs=None, model=SimpleNamespace(draft=None))
    if path == "seed":
        args.seed = 11
    elif path == "tools":
        request.tools = [{"private": "tool"}]
    elif path == "template":
        args.chat_template_kwargs = {"override": True}
    elif path == "draft":
        args.model.draft = "draft-model"
    else:
        request.role_mapping = {"user": "other"}
    response = Queue()
    pending = [(response, request, args)]

    def next_request(timeout=None):
        if pending:
            return pending.pop()
        generator._stop = True

    generator._next_request = next_request
    generator._generate_loop()
    assert isinstance(response.get_nowait(), ValueError)
    assert hooks.rec.snapshot()[0].payload["outcome"] == "unsupported_path"


def test_valid_runtime_controls_are_retained_without_public_server_api_changes(
    hooks, monkeypatch, tmp_path
):
    captured = []
    hooks.ns["configure_runtime"] = lambda *args: captured.append(args)
    for key, value in {
        "RUN_ID": "run",
        "SERVER_INSTANCE_ID": "server",
        "ENABLED": "1",
        "STAGING_DIR": str(tmp_path / "new"),
    }.items():
        monkeypatch.setenv("PAPER1_MEI_" + key, value)
    assert hooks.ns["_paper1_configure"]() == (True, tmp_path / "new")
    assert captured == [("run", "server", True, tmp_path / "new")]


def test_actual_prompt_split_and_generation_retain_the_same_epoch_step_owner(hooks):
    ns, trace = hooks.ns, hooks.trace
    ns["_merge_caches"] = lambda caches: []
    ns["TokenBuffer"] = lambda tokens: object()
    ns["mx"] = SimpleNamespace(
        array=lambda values: Tensor(trace, values),
        async_eval=lambda *args: None,
        eval=lambda *args: None,
        logsumexp=lambda *args, **kwargs: 0,
    )
    cls = ns["PromptProcessingBatch"]
    context = ns["_Paper1EngineContext"](hooks.rec)
    batch = cls(
        model=lambda *a, **k: Tensor(trace),
        uids=[9, 10],
        caches=[[], []],
        tokens=[[1], [2]],
        samplers=[None, None],
        logits_processors=[[], []],
        fallback_sampler=lambda p: Tensor(trace),
        max_tokens=[2, 2],
        state_machines=[SimpleNamespace(make_state=lambda: None)] * 2,
    )
    batch._paper1_context = context
    split = batch.split([1])
    assert batch.uids == [9] and split.uids == [10]
    assert split._paper1_context is context
    generated = split.generate([[12]])
    assert generated.uids == [10] and generated._paper1_context is context


def test_actual_batch_recreation_allocates_new_epoch_while_uid_can_restart(hooks):
    ns = hooks.ns
    ns["mx"] = SimpleNamespace(
        array=lambda *a, **k: [], uint32=object(), metal=SimpleNamespace(is_available=lambda: False)
    )
    ns["_merge_caches"] = lambda c: []
    ns["SequenceStateMachine"] = lambda *a, **k: object()
    cls = ns["BatchGenerator"]
    one, two = cls(object(), stream=object()), cls(object(), stream=object())
    one._make_new_cache = two._make_new_cache = list
    assert one.insert_segments([[[1, 2]]]) == two.insert_segments([[[1, 2]]]) == [0]
    one._paper1_context.bind(0, identity(hooks, "one"))
    two._paper1_context.bind(0, identity(hooks, "two"))
    assert [e.epoch for e in hooks.rec.snapshot()] == [1, 2]


def test_patch_does_not_add_mlx_synchronization_calls(patched):
    def synchronize_calls(tree):
        return [
            ast.dump(node)
            for node in ast.walk(tree)
            if isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "synchronize"
        ]

    for filename, tree in patched.items():
        assert synchronize_calls(tree) == synchronize_calls(
            ast.parse((INSTALLED / filename).read_text())
        )
