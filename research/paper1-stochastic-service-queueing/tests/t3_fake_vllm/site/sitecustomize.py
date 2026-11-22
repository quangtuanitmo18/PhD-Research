"""T3 on Linux (the CPU pod, in the image): load the fake vLLM server only for the lifecycle's launch.

The harness verifies a started server through /proc/<pid>/cmdline, and its canonical form allows one
executable token before `-m`. A wrapper script would show `/bin/bash <wrapper> -m ...` until it execs,
so the check failed on the first T9 run (2026-11-22). Here PAPER1_UPSTREAM_PYTHON is the image's real
upstream Python, exactly as in production. This directory is on PYTHONPATH, and Python imports this
module at start-up:

- `-m vllm.entrypoints.openai.api_server` (the lifecycle's launch): the fake server package goes
  first on sys.path (branch "fake_server");
- anything else, such as the `-c` probe that hashes the installed vLLM for D5: nothing changes, and
  the real patched vLLM is imported (branch "real_python").

Each call of interest is logged as JSON to FAKE_VLLM_WRAPPER_LOG, in the wrapper's format. This is
test code only, and it is never in the image.
"""

import json
import os
import sys

_argv = list(getattr(sys, "orig_argv", sys.argv))
_server = "-m" in _argv and _argv[_argv.index("-m") + 1: _argv.index("-m") + 2] == ["vllm.entrypoints.openai.api_server"]
if _server and os.environ.get("FAKE_VLLM_SERVER_PKG"):
    sys.path.insert(0, os.environ["FAKE_VLLM_SERVER_PKG"])
_log = os.environ.get("FAKE_VLLM_WRAPPER_LOG")
if _log and (_server or "-c" in _argv):
    _i = _argv.index("-m") if _server else _argv.index("-c")
    try:
        with open(_log, "a", encoding="utf-8") as _fh:
            _fh.write(json.dumps({"pid": os.getpid(), "branch": "fake_server" if _server else "real_python",
                                  "arg1": _argv[_i], "arg2": (_argv[_i + 1] if _i + 1 < len(_argv) else "")[:60]})
                      + "\n")
    except OSError:
        pass
