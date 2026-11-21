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


def build_fake_installed_tree(dest: Path) -> Path:
    """The installed vLLM as the pinned image has it (Mac only): the 24 shipped ``vllm/`` files of the
    pinned upstream subset, the two patched ones with the admission patch applied (pure Python,
    strict hunk positions). Their digests must equal ``pinned_installed_vllm_files()``; D5 hashes them
    through the wrapper's ``fake_installed`` branch. In the image the real installed vLLM is used."""
    import hashlib
    import json as _json

    from paper1.nvidia_release import PINNED_UPSTREAM_VLLM_RELPATH, pinned_installed_vllm_files
    from tests.test_nvidia_patch_evidence_gaps import _apply_patch

    root = HERE.parents[1]
    upstream = root / PINNED_UPSTREAM_VLLM_RELPATH
    files = [f["path"] for f in _json.loads((upstream / "manifest.json").read_text())["files"]
             if f["path"].startswith("vllm/")]
    expected = pinned_installed_vllm_files()
    patched = {"vllm/v1/core/sched/scheduler.py", "vllm/v1/request.py"}
    for rel in files:
        out = dest / rel
        out.parent.mkdir(parents=True, exist_ok=True)
        data = _apply_patch(rel) if rel in patched else (upstream / rel).read_bytes()
        out.write_bytes(data)
        if hashlib.sha256(data).hexdigest() != expected[rel]:
            raise AssertionError(f"fake installed tree: {rel} does not match the pinned digest")
    # A real install has vllm/__init__.py (not among the 24 hashed files); without it find_spec("vllm")
    # resolves a namespace package with no origin and the probe finds no vllm.
    init = dest / "vllm" / "__init__.py"
    if not init.exists():
        init.write_text("", encoding="utf-8")
    return dest
