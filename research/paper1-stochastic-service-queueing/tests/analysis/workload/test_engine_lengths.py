"""Engine lengths for the label-free slice: the host-side export and the reader of the two files
written by ``recount-pool`` (decisions of 2026-11-16 on P1 and P2)."""

from __future__ import annotations

import hashlib
import json
import subprocess
from pathlib import Path

import pytest

from analysis.workload import engine_lengths as el
from tests.analysis.workload.test_slice_pack import Fixture

LENGTHS_NAME = "engine-lengths.jsonl"
MANIFEST_NAME = "recount-pool-manifest.json"


def write_fake_recount(out_dir: Path, lengths: dict[str, int], **overrides) -> tuple[Path, Path]:
    """The two files ``recount-pool`` writes, for tests that do not run the command."""
    out_dir.mkdir(parents=True, exist_ok=True)
    data = b"".join(
        (json.dumps({"l_tokens": n, "unit_id": u}, sort_keys=True, separators=(",", ":")) + "\n").encode()
        for u, n in sorted(lengths.items())
    )
    (out_dir / LENGTHS_NAME).write_bytes(data)
    manifest = {
        "schema_version": "paper1-recount-pool-v1",
        "input_sha256": "5" * 64,
        "input_rows": len(lengths),
        "engine_lengths_sha256": hashlib.sha256(data).hexdigest(),
        "image_id": "sha256:" + "e" * 64,
        "probe": {"passed": True},
        "verdict": "PASS",
        "exit_code": 0,
    } | overrides
    (out_dir / MANIFEST_NAME).write_text(json.dumps(manifest), encoding="utf-8")
    return out_dir / LENGTHS_NAME, out_dir / MANIFEST_NAME


def test_export_writes_exactly_the_p1a_prompts_and_prints_no_id(tmp_path: Path, capsys) -> None:
    (tmp_path / "world").mkdir()
    fx = Fixture(tmp_path / "world")
    out = tmp_path / "outside-repo" / "p1a-texts.jsonl"
    code = el.main(["export", "--pool", str(fx.pool), "--partitions-dir", str(fx.parts_dir),
                    "--out", str(out), "--repo-root", str(fx.root)])
    assert code == 0
    rows = [json.loads(line) for line in out.read_text().splitlines()]
    p1a = sorted(u for u, part in fx.partition.items() if part == "P1A")
    assert [r["unit_id"] for r in rows] == p1a
    assert all(set(r) == {"unit_id", "text"} and r["text"] for r in rows)
    assert not any(v in out.read_text() for v in fx.vault_ids)
    printed = capsys.readouterr()
    assert "wc:" not in printed.out + printed.err
    assert hashlib.sha256(out.read_bytes()).hexdigest() in printed.out
    # write-once
    assert el.main(["export", "--pool", str(fx.pool), "--partitions-dir", str(fx.parts_dir),
                    "--out", str(out), "--repo-root", str(fx.root)]) == 2


def test_export_refuses_a_tracked_location_inside_the_repository(tmp_path: Path, capsys) -> None:
    (tmp_path / "world").mkdir()
    fx = Fixture(tmp_path / "world")
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    (repo / ".gitignore").write_text("private/\n")
    argv = ["export", "--pool", str(fx.pool), "--partitions-dir", str(fx.parts_dir), "--repo-root", str(repo)]
    assert el.main([*argv, "--out", str(repo / "data.jsonl")]) == 2
    assert "outside the repository or under a git-ignored path" in capsys.readouterr().err
    assert not (repo / "data.jsonl").exists()
    assert el.main([*argv, "--out", str(repo / "private" / "data.jsonl")]) == 0


def test_load_engine_lengths_checks_manifest_binding_and_coverage(tmp_path: Path) -> None:
    ids = frozenset({"a", "b", "c"})
    lengths_path, manifest_path = write_fake_recount(tmp_path / "ok", {"a": 60, "b": 300, "c": 9})
    loaded = el.load_engine_lengths(lengths_path, manifest_path, ids)
    assert loaded.lengths == {"a": 60, "b": 300, "c": 9}
    assert set(loaded.bindings()) == set(el.ENGINE_LENGTH_BINDING_KEYS)
    assert loaded.bindings()["engine_lengths_sha256"] == hashlib.sha256(lengths_path.read_bytes()).hexdigest()
    cases = [
        ({"verdict": "STOP_R1"}, ids, "not a PASS"),
        ({"probe": {"passed": False}}, ids, "not a PASS"),
        ({"schema_version": "other"}, ids, "schema_version"),
        ({"engine_lengths_sha256": "0" * 64}, ids, "does not bind"),
        ({}, frozenset({"a", "b"}), "0 missing, 1 extra"),
        ({}, frozenset({"a", "b", "c", "d"}), "1 missing, 0 extra"),
    ]
    for index, (override, p1a, match) in enumerate(cases):
        lp, mp = write_fake_recount(tmp_path / f"bad{index}", {"a": 60, "b": 300, "c": 9}, **override)
        with pytest.raises(ValueError, match=match):
            el.load_engine_lengths(lp, mp, p1a)


def test_compare_lengths_counts_bin_moves_only() -> None:
    pool = {"a": 60, "b": 85, "c": 300, "d": None, "e": 47}
    engine = {"a": 60, "b": 86, "c": 301, "d": 64, "e": 48}
    assert el.compare_lengths(pool, engine) == {
        "prompts": 5, "equal": 1, "changed": 4, "pool_length_none": 1, "bin_changed": 3,
        "bin_moves": {"64->none": 1, "none->64": 2},
    }
