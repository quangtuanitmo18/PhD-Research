"""O5 (T9 on image 2h): the post-check script finds paper1ctl next to the interpreter, not by PATH."""

from __future__ import annotations

import sys

import pytest

from tests.t3_fake_vllm import t9_post_checks as pc


def test_paper1ctl_next_to_the_interpreter_wins_over_path(tmp_path, monkeypatch) -> None:
    venv_bin = tmp_path / "venv" / "bin"
    venv_bin.mkdir(parents=True)
    (venv_bin / "paper1ctl").write_text("#!/bin/sh\n", encoding="utf-8")
    monkeypatch.setattr(sys, "executable", str(venv_bin / "python"))
    monkeypatch.setenv("PATH", "/nonexistent")
    assert pc._paper1ctl() == str(venv_bin / "paper1ctl")


def test_without_a_sibling_it_falls_back_to_path(tmp_path, monkeypatch) -> None:
    on_path = tmp_path / "onpath"
    on_path.mkdir()
    tool = on_path / "paper1ctl"
    tool.write_text("#!/bin/sh\n", encoding="utf-8")
    tool.chmod(0o755)
    monkeypatch.setattr(sys, "executable", str(tmp_path / "bare" / "python"))
    monkeypatch.setenv("PATH", str(on_path))
    assert pc._paper1ctl() == str(tool)


def test_missing_everywhere_stops_with_a_reason(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(sys, "executable", str(tmp_path / "bare" / "python"))
    monkeypatch.setenv("PATH", str(tmp_path / "empty"))
    with pytest.raises(SystemExit, match="paper1ctl not found"):
        pc._paper1ctl()
