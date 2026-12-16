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


# ---- Task 15: post-checks for sealed sessions, KV t_mono_ns, vLLM log cap and spool units ----

import hashlib
import json
from pathlib import Path

from tests.test_nvidia_spool import Tree


def _session(camp: Path, name: str = "s.jsonl", *, sealed: bool) -> Path:
    d = camp / "logs" / "admission"
    d.mkdir(parents=True, exist_ok=True)
    trace = d / name
    data = b'{"event": "x"}\n'
    trace.write_bytes(data)
    (d / f"{name}.receipt.json").write_text("{}")
    if sealed:
        (d / f"{name}.seal.json").write_text(json.dumps({
            "schema_version": "paper1-admission-seal-v1", "status": "SEALED",
            "trace_sha256": hashlib.sha256(data).hexdigest(), "size_bytes": len(data)}))
    return trace


def test_g3_passes_when_every_session_is_sealed(tmp_path: Path) -> None:
    _session(tmp_path, sealed=True)
    ok, rec = pc.g3_sealed(tmp_path)
    assert ok is True and rec["seal_files"] == 1 and rec["not_sealed"] == []


def test_g3_fails_on_an_unsealed_session_or_no_seal_file(tmp_path: Path) -> None:
    _session(tmp_path, "a.jsonl", sealed=True)
    _session(tmp_path, "b.jsonl", sealed=False)
    ok, rec = pc.g3_sealed(tmp_path)
    assert ok is False and len(rec["not_sealed"]) == 1
    empty = tmp_path / "empty"
    empty.mkdir()
    assert pc.g3_sealed(empty)[0] is False


def _kv(camp: Path, rows: list[dict]) -> None:
    d = camp / "logs" / "kv-sampler"
    d.mkdir(parents=True, exist_ok=True)
    (d / "r1.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))


def test_g5_every_row_needs_an_integer_t_mono_ns(tmp_path: Path) -> None:
    _kv(tmp_path, [{"t_unix_ns": 1, "t_mono_ns": 5, "kv_cache_usage_perc": 0.1}, {"t_unix_ns": 2, "t_mono_ns": 6, "error": "x"}])
    ok, rec = pc.g5_mono(tmp_path)
    assert ok is True and rec["rows"] == 2 and rec["rows_without_t_mono_ns"] == 0
    _kv(tmp_path, [{"t_unix_ns": 1, "t_mono_ns": 5}, {"t_unix_ns": 2}])
    ok, rec = pc.g5_mono(tmp_path)
    assert ok is False and rec["rows_without_t_mono_ns"] == 1
    assert pc.g5_mono(tmp_path / "none")[0] is False


def test_g4_needs_the_cap_and_no_truncation_marker(tmp_path: Path) -> None:
    from paper1.nvidia_runtime import VLLM_LOG_TRUNCATION_MARKER

    d = tmp_path / "logs" / "vllm"
    d.mkdir(parents=True)
    (d / "v.log").write_bytes(b"fine\n")
    ok, rec = pc.g4_cap(tmp_path)
    assert ok is True and rec["truncated_logs"] == 0 and rec["cap_bytes"] >= 200 * 1024 * 1024
    (d / "w.log").write_bytes(b"x\n" + VLLM_LOG_TRUNCATION_MARKER + b"1 bytes]\n")
    ok, rec = pc.g4_cap(tmp_path)
    assert ok is False and rec["truncated_logs"] == 1


def test_m1_passes_for_a_complete_verified_spool(tmp_path: Path) -> None:
    t = Tree(tmp_path)
    t.add_run("r1")
    t.add_run("r2", status="FAILED")
    t.writer().spool_pending(closing=True)
    logs = tmp_path / "logs"
    logs.mkdir()
    (logs / "pilot-collect-1.log").write_text("rc=0\n", encoding="utf-8")  # written after the units
    ok, rec = pc.m1_spool(t.spool, json.loads((t.root / "manifest" / "campaign-ledger.json").read_text()),
                          logs, step_names=("pilot-collect-1",))
    assert ok is True, rec
    assert rec["close_units"] == 1 and rec["runs_without_unit"] == []


def test_m1_fails_on_a_missing_unit_a_missing_close_or_a_post_check_failure(tmp_path: Path) -> None:
    t = Tree(tmp_path)
    t.add_run("r1")
    t.writer().spool_pending()  # no closing unit
    ledger = json.loads((t.root / "manifest" / "campaign-ledger.json").read_text())
    ok, rec = pc.m1_spool(t.spool, ledger)
    assert ok is False and rec["close_units"] == 0
    t.writer().spool_pending(closing=True)
    ledger["runs"]["r9"] = {"run_id": "r9", "status": "PARTIAL", "reason": "POST_FAILURE_CHECKS_FAILED:r9"}
    ok, rec = pc.m1_spool(t.spool, ledger)
    assert ok is False and rec["runs_without_unit"] == ["r9"] and rec["post_failure_checks_failed"] == ["r9"]
