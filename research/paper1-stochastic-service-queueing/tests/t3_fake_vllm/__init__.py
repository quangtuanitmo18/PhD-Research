"""Pass 2e T3 support: a fake vLLM server package and the PAPER1_UPSTREAM_PYTHON wrapper."""

from __future__ import annotations

import os
import socket
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
SERVER_PKG = HERE / "server_pkg"
WRAPPER = HERE / "fake-upstream-python"


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def fake_env(record_dir: Path, *, installed_tree: Path | None = None, extra: dict | None = None) -> dict[str, str]:
    """Environment for a harness process whose vLLM is the fake server (test only)."""
    root = HERE.parents[1]
    env = dict(os.environ)
    env.update({
        "PAPER1_UPSTREAM_PYTHON": str(WRAPPER),
        "FAKE_VLLM_REAL_PYTHON": sys.executable,
        "FAKE_VLLM_SERVER_PKG": str(SERVER_PKG),
        "FAKE_VLLM_RECORD_DIR": str(record_dir),
        "FAKE_VLLM_WRAPPER_LOG": str(record_dir / "wrapper-calls.jsonl"),
        "PYTHONPATH": os.pathsep.join([str(root / "src"), str(root / "tests"), str(root)]),
        "PYTHONDONTWRITEBYTECODE": "1",
    })
    if installed_tree is not None:
        env["FAKE_VLLM_INSTALLED_TREE"] = str(installed_tree)
    env.update(extra or {})
    return env
