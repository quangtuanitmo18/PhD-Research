"""Scratch pytest plugin: log where paper1.nvidia_commands._run_estimate_cmd returns, and with what.

No source change: wraps the function at session start and traces only its own frame's 'return'
event (line number and value). Output: one JSON line per call in $P1_RC2_LOG.
"""

from __future__ import annotations

import json
import os
import sys


def pytest_sessionstart(session):  # noqa: ARG001
    from paper1 import nvidia_commands as cmds

    original = cmds._run_estimate_cmd
    target_code = original.__code__
    log_path = os.environ["P1_RC2_LOG"]

    def wrapper(*args, **kwargs):
        seen = {}

        def local_tracer(frame, event, arg):
            if event == "return":
                seen["line"] = frame.f_lineno
                seen["value"] = arg
            return local_tracer

        def global_tracer(frame, event, arg):  # noqa: ARG001
            if frame.f_code is target_code:
                return local_tracer
            return None

        previous = sys.gettrace()
        sys.settrace(global_tracer)
        try:
            return original(*args, **kwargs)
        finally:
            sys.settrace(previous)
            with open(log_path, "a", encoding="utf-8") as fh:
                fh.write(json.dumps({"line": seen.get("line"), "value": seen.get("value")}) + "\n")

    cmds._run_estimate_cmd = wrapper
