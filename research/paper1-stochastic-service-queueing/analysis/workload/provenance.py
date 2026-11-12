"""Provenance and version guards shared by the workload-pool builders (offline)."""

from __future__ import annotations

import hashlib
import os
import subprocess
from collections.abc import Sequence
from pathlib import Path
from typing import Any, Final

import pyarrow as pa

PINNED_PYARROW: Final = "26.0.1"
WILDCHAT_REVISION: Final = "7d6490e462285cf85d91eabea0f9a954fbddcd1f"


def require_pinned_pyarrow() -> None:
    """Parquet bytes are only reproducible under the pinned pyarrow; refuse anything else."""
    if pa.__version__ != PINNED_PYARROW:
        raise RuntimeError(
            f"pyarrow {pa.__version__} is installed but {PINNED_PYARROW} is required "
            "for byte-reproducible pool artifacts"
        )


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


# Inherited variables that would point git at another repository, index or work tree.
_GIT_ENV_OVERRIDES: Final = ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR")


def _git(repo_root: Path, *args: str) -> str:
    env = {k: v for k, v in os.environ.items() if k not in _GIT_ENV_OVERRIDES}
    return subprocess.run(
        ["git", *args], cwd=repo_root, check=True, capture_output=True, text=True, env=env
    ).stdout


def code_state(repo_root: Path, paths: Sequence[str] = ("analysis/workload",)) -> dict[str, Any]:
    """Commit and dirty state of ``paths`` in the git repository at ``repo_root``.

    Returns ``{"commit": HEAD, "dirty": sorted porcelain lines for paths}``. Untracked files count
    as dirty and are listed one per file (``--untracked-files=all`` overrides a user config such
    as ``status.showUntrackedFiles=no`` that would hide them). Git errors propagate.

    A pathspec that matches nothing would give an empty status, i.e. a false "clean". So each path
    must exist under ``repo_root`` and contain tracked files (``git ls-files``), otherwise
    ``ValueError``: a wrong ``repo_root`` (e.g. the git toplevel above the project), a typo, or an
    untracked or gitignored directory all mean the code is not committed there. ``GIT_DIR``,
    ``GIT_WORK_TREE``, ``GIT_INDEX_FILE`` and ``GIT_COMMON_DIR`` are removed from git's
    environment, so ``repo_root`` alone decides the repository.
    """
    root = Path(repo_root)
    commit = _git(root, "rev-parse", "HEAD").strip()
    for path in paths:
        if not (root / path).exists():
            raise ValueError(f"code path {path!r} does not exist under repo_root {root}")
        if not _git(root, "ls-files", "--", path).strip():
            raise ValueError(
                f"code path {path!r} has no tracked files in the git repository at {root}: "
                "the code is not committed"
            )
    # --no-optional-locks: a read-only probe must not take index.lock in a shared checkout.
    status = _git(
        root, "--no-optional-locks", "status", "--porcelain", "--untracked-files=all", "--", *paths
    )
    return {"commit": commit, "dirty": sorted(line for line in status.splitlines() if line.strip())}
