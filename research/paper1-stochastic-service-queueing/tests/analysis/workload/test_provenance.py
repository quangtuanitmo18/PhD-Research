from __future__ import annotations

import hashlib
import subprocess
from pathlib import Path

import pyarrow as pa
import pytest

from analysis.workload import provenance
from analysis.workload.provenance import (
    PINNED_PYARROW,
    WILDCHAT_REVISION,
    code_state,
    require_pinned_pyarrow,
    sha256_file,
)


def test_constants() -> None:
    assert PINNED_PYARROW == "26.0.1"
    assert WILDCHAT_REVISION == "7d6490e462285cf85d91eabea0f9a954fbddcd1f"


def test_require_pinned_pyarrow(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(pa, "__version__", "0.0.0")
    with pytest.raises(RuntimeError) as exc:
        require_pinned_pyarrow()
    assert "0.0.0" in str(exc.value) and PINNED_PYARROW in str(exc.value)
    monkeypatch.setattr(pa, "__version__", PINNED_PYARROW)
    require_pinned_pyarrow()
    assert provenance.PINNED_PYARROW == PINNED_PYARROW


def test_sha256_file_multi_chunk(tmp_path: Path) -> None:
    data = (b"abc" * 700_000) + b"tail"  # > 1 MiB
    p = tmp_path / "f.bin"
    p.write_bytes(data)
    assert sha256_file(p) == hashlib.sha256(data).hexdigest()
    empty = tmp_path / "e"
    empty.write_bytes(b"")
    assert sha256_file(empty) == hashlib.sha256(b"").hexdigest()


# ---------- code_state (final review I1: code provenance guard) ----------
# Always a temporary repository: the real checkout's git state must never influence a test.


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=repo, check=True, capture_output=True, text=True
    ).stdout.strip()


def _temp_repo(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    (repo / "analysis" / "workload").mkdir(parents=True)
    (repo / "analysis" / "workload" / "mod.py").write_text("x = 1\n", encoding="utf-8")
    (repo / "other.txt").write_text("outside\n", encoding="utf-8")
    _git(repo, "init", "-q")
    _git(repo, "config", "user.email", "test@example.invalid")
    _git(repo, "config", "user.name", "test")
    _git(repo, "config", "commit.gpgsign", "false")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "--no-verify", "-m", "init")
    return repo


def test_code_state_clean_repo(tmp_path: Path) -> None:
    repo = _temp_repo(tmp_path)
    state = code_state(repo)
    assert state == {"commit": _git(repo, "rev-parse", "HEAD"), "dirty": []}
    assert len(state["commit"]) == 40


def test_code_state_lists_untracked_and_modified(tmp_path: Path) -> None:
    repo = _temp_repo(tmp_path)
    (repo / "analysis" / "workload" / "mod.py").write_text("x = 2\n", encoding="utf-8")
    (repo / "analysis" / "workload" / "new.py").write_text("y = 1\n", encoding="utf-8")
    (repo / "other.txt").write_text("changed outside the scoped paths\n", encoding="utf-8")
    state = code_state(repo)
    assert state["commit"] == _git(repo, "rev-parse", "HEAD")
    assert state["dirty"] == sorted(state["dirty"])
    assert len(state["dirty"]) == 2
    assert any(line.endswith("analysis/workload/mod.py") and "M" in line[:2] for line in state["dirty"])
    assert any(line.endswith("analysis/workload/new.py") and line.startswith("??") for line in state["dirty"])
    assert not any("other.txt" in line for line in state["dirty"])
    assert len(code_state(repo, paths=("analysis/workload", "other.txt"))["dirty"]) == 3


def test_code_state_untracked_files_listed_despite_config(tmp_path: Path) -> None:
    # A user config that hides untracked files must not make an untracked module look clean.
    repo = _temp_repo(tmp_path)
    _git(repo, "config", "status.showUntrackedFiles", "no")
    (repo / "analysis" / "workload" / "sub").mkdir()
    (repo / "analysis" / "workload" / "sub" / "a.py").write_text("a = 1\n", encoding="utf-8")
    (repo / "analysis" / "workload" / "sub" / "b.py").write_text("b = 1\n", encoding="utf-8")
    dirty = code_state(repo)["dirty"]
    assert len(dirty) == 2 and all(line.startswith("??") for line in dirty)


def test_code_state_outside_a_repo_raises(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    not_a_repo = tmp_path / "plain"
    not_a_repo.mkdir()
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path))  # never discover an outer repo
    with pytest.raises(subprocess.CalledProcessError):
        code_state(not_a_repo)


# ---------- round 2: pathspecs that match nothing, inherited GIT_* variables ----------


def test_code_state_rejects_path_missing_under_repo_root(tmp_path: Path) -> None:
    # repo_root = the git toplevel above a project subdirectory: "analysis/workload" does not
    # exist there, so an empty status must not read as "clean".
    top = tmp_path / "top"
    project = top / "project"
    (project / "analysis" / "workload").mkdir(parents=True)
    (project / "analysis" / "workload" / "mod.py").write_text("x = 1\n", encoding="utf-8")
    _git(top, "init", "-q")
    _git(top, "config", "user.email", "test@example.invalid")
    _git(top, "config", "user.name", "test")
    _git(top, "add", "-A")
    _git(top, "commit", "-q", "--no-verify", "-m", "init")
    assert code_state(project)["dirty"] == []  # the project root itself is fine
    with pytest.raises(ValueError, match="analysis/workload"):
        code_state(top)


def test_code_state_rejects_typo_path(tmp_path: Path) -> None:
    repo = _temp_repo(tmp_path)
    with pytest.raises(ValueError, match="analysis/wrokload"):
        code_state(repo, paths=("analysis/wrokload",))


def test_code_state_rejects_untracked_or_ignored_directory(tmp_path: Path) -> None:
    repo = _temp_repo(tmp_path)
    (repo / ".gitignore").write_text("ignored/\n", encoding="utf-8")
    _git(repo, "add", ".gitignore")
    _git(repo, "commit", "-q", "--no-verify", "-m", "ignore")
    (repo / "ignored").mkdir()
    (repo / "ignored" / "code.py").write_text("z = 1\n", encoding="utf-8")
    assert _git(repo, "status", "--porcelain", "--", "ignored") == ""  # git itself sees nothing
    with pytest.raises(ValueError, match="not committed"):
        code_state(repo, paths=("ignored",))
    (repo / "untracked").mkdir()
    (repo / "untracked" / "code.py").write_text("z = 1\n", encoding="utf-8")
    with pytest.raises(ValueError, match="not committed"):
        code_state(repo, paths=("untracked",))


def test_code_state_ignores_inherited_git_environment(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _temp_repo(tmp_path / "a")
    other = tmp_path / "b" / "repo"
    (other / "analysis" / "workload").mkdir(parents=True)
    (other / "analysis" / "workload" / "mod.py").write_text("other = 1\n", encoding="utf-8")
    (other / "analysis" / "workload" / "dirty.py").write_text("d = 1\n", encoding="utf-8")
    _git(other, "init", "-q")
    _git(other, "config", "user.email", "other@example.invalid")
    _git(other, "config", "user.name", "other")
    _git(other, "add", "analysis/workload/mod.py")
    _git(other, "commit", "-q", "--no-verify", "-m", "other")
    head = _git(repo, "rev-parse", "HEAD")
    assert head != _git(other, "rev-parse", "HEAD")
    monkeypatch.setenv("GIT_DIR", str(other / ".git"))
    monkeypatch.setenv("GIT_WORK_TREE", str(other))
    monkeypatch.setenv("GIT_INDEX_FILE", str(other / ".git" / "index"))
    monkeypatch.setenv("GIT_COMMON_DIR", str(other / ".git"))
    assert code_state(repo) == {"commit": head, "dirty": []}
