"""Sample-size record 2026-12-04 §6D.7 and 6D.12 item 1: the spool unit writer (plan A2 Task 11).
Synthetic campaign trees only; no real sealed-final/ is read."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import tarfile
from pathlib import Path

import pytest

from paper1.nvidia_campaign import _process_references_campaign
from paper1.nvidia_spool import (
    SPOOL_ERRORS_NAME,
    SPOOL_INDEX_NAME,
    UNIT_INVENTORY_MEMBER,
    SpoolDirRefused,
    SpoolWriter,
    spool_status,
    validate_spool_dir,
)

CID = "nvidia-campaign-v4-main-synthetic"


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class Tree:
    def __init__(self, tmp_path: Path) -> None:
        self.root = tmp_path / "campaigns" / CID
        self.spool = tmp_path / "spool" / CID
        self.runs: dict[str, dict] = {}
        (self.root / "manifest").mkdir(parents=True)
        (self.root / "logs" / "admission").mkdir(parents=True)
        (self.root / "logs" / "vllm").mkdir(parents=True)
        self.spool.mkdir(parents=True)
        self.write_ledger()
        (self.root / "manifest" / "budget-usage.json").write_text('{"spent": 1}\n')

    def write_ledger(self) -> None:
        (self.root / "manifest" / "campaign-ledger.json").write_text(
            json.dumps({"campaign_id": CID, "runs": self.runs}, sort_keys=True)
        )

    def add_run(self, run_id: str, status: str = "COMPLETE", split: str = "TRAIN", attempts: int = 1) -> None:
        top = "sealed-final" if split == "FINAL" else "raw"
        d = self.root / top / run_id
        (d / "evidence").mkdir(parents=True, exist_ok=True)
        bundle = f'{{"run": "{run_id}", "status": "{status}"}}'.encode()
        (d / "bundle.json").write_bytes(bundle)
        (d / "evidence" / "admission-trace.jsonl").write_bytes(b"x\n")
        (self.root / "logs" / "kv-sampler").mkdir(exist_ok=True)
        (self.root / "logs" / "kv-sampler" / f"{run_id}.jsonl").write_bytes(b"kv\n")
        self.runs[run_id] = {
            "run_id": run_id,
            "split": split,
            "status": status,
            "bundle_sha256": _sha(bundle),
            "attempts": [{"n": i} for i in range(attempts)],
        }
        self.write_ledger()

    def writer(self, *, sealed: bool = False) -> SpoolWriter:
        return SpoolWriter(self.spool, self.root, CID, sealed=sealed, clock=lambda: 1_700_000_000.0)


def _unit_members(tar_path: Path) -> dict[str, bytes]:
    with tarfile.open(tar_path) as tf:
        return {m.name: tf.extractfile(m).read() for m in tf.getmembers()}


def test_a_terminal_run_gives_one_unit_with_its_members_and_inventory(tmp_path: Path) -> None:
    t = Tree(tmp_path)
    t.add_run("r1")
    (t.root / "logs" / "admission" / "s.jsonl").write_bytes(b"a\nb\n")
    (t.root / "logs" / "admission" / "s.jsonl.collector-receipt.json").write_text('{"flush": 1}')

    names = t.writer().spool_pending()

    assert names == ["0001-r1.tar"]
    members = _unit_members(t.spool / "0001-r1.tar")
    inv = json.loads(members[UNIT_INVENTORY_MEMBER])
    assert set(members) - {UNIT_INVENTORY_MEMBER} == set(inv["members"])
    assert {
        "raw/r1/bundle.json",
        "raw/r1/evidence/admission-trace.jsonl",
        "logs/kv-sampler/r1.jsonl",
        "manifest/campaign-ledger.json",
        "manifest/budget-usage.json",
        "logs/admission/s.jsonl.collector-receipt.json",
        "segments/logs/admission/s.jsonl@0",
    } <= set(inv["members"])
    for name, meta in inv["members"].items():
        assert meta["sha256"] == _sha(members[name])
        assert meta["size_bytes"] == len(members[name])
    assert inv["segments"]["segments/logs/admission/s.jsonl@0"] == {
        "source": "logs/admission/s.jsonl", "offset": 0, "length": 4}
    assert (inv["schema_version"], inv["seq"], inv["run_id"], inv["split"], inv["status"], inv["sealed"]) == (
        "paper1-spool-unit-v1", 1, "r1", "TRAIN", "COMPLETE", False)
    assert inv["bundle_sha256"] == t.runs["r1"]["bundle_sha256"]
    assert (t.spool / "0001-r1.inventory.json").read_bytes() == members[UNIT_INVENTORY_MEMBER]
    tar_bytes = (t.spool / "0001-r1.tar").read_bytes()
    assert (t.spool / "0001-r1.sha256").read_text() == f"{_sha(tar_bytes)}  0001-r1.tar\n"


def test_planned_and_started_runs_are_not_spooled(tmp_path: Path) -> None:
    t = Tree(tmp_path)
    t.runs["p"] = {"run_id": "p", "split": "TRAIN", "status": "PLANNED_NOT_STARTED"}
    t.runs["s"] = {"run_id": "s", "split": "TRAIN", "status": "STARTED"}
    t.write_ledger()

    assert t.writer().spool_pending() == []
    assert list(t.spool.glob("*.tar")) == []


def test_a_second_call_writes_nothing_new(tmp_path: Path) -> None:
    t = Tree(tmp_path)
    t.add_run("r1")
    w = t.writer()
    assert len(w.spool_pending()) == 1
    assert w.spool_pending() == []
    assert t.writer().spool_pending() == []  # a fresh writer reads the index


def test_a_rerun_of_the_same_run_id_gives_a_new_unit(tmp_path: Path) -> None:
    t = Tree(tmp_path)
    t.add_run("r1", status="FAILED", attempts=1)
    w = t.writer()
    assert w.spool_pending() == ["0001-r1.tar"]
    t.add_run("r1", status="COMPLETE", attempts=2)
    assert w.spool_pending() == ["0002-r1.tar"]


def test_session_segments_are_contiguous_and_end_at_a_newline(tmp_path: Path) -> None:
    t = Tree(tmp_path)
    t.add_run("r1")
    log = t.root / "logs" / "vllm" / "v.log"
    log.write_bytes(b"one\ntwo\npart")
    w = t.writer()
    w.spool_pending()
    inv1 = json.loads((t.spool / "0001-r1.inventory.json").read_bytes())
    assert inv1["segments"]["segments/logs/vllm/v.log@0"]["length"] == 8
    with log.open("ab") as handle:
        handle.write(b"ial\nthree\n")
    t.add_run("r2")
    w.spool_pending()
    inv2 = json.loads((t.spool / "0002-r2.inventory.json").read_bytes())
    seg = inv2["segments"]["segments/logs/vllm/v.log@8"]
    assert (seg["offset"], seg["length"]) == (8, len(b"partial\nthree\n"))
    members = _unit_members(t.spool / "0002-r2.tar")
    assert members["segments/logs/vllm/v.log@8"] == b"partial\nthree\n"


def test_a_changed_receipt_or_seal_is_spooled_whole_again(tmp_path: Path) -> None:
    t = Tree(tmp_path)
    t.add_run("r1")
    seal = t.root / "logs" / "admission" / "s.jsonl.seal.json"
    seal.write_text('{"v": 1}')
    w = t.writer()
    w.spool_pending()
    t.add_run("r2")
    w.spool_pending()
    assert "logs/admission/s.jsonl.seal.json" not in json.loads(
        (t.spool / "0002-r2.inventory.json").read_bytes())["members"]
    seal.write_text('{"v": 2}')
    t.add_run("r3")
    w.spool_pending()
    members = _unit_members(t.spool / "0003-r3.tar")
    assert members["logs/admission/s.jsonl.seal.json"] == b'{"v": 2}'


def test_a_final_campaign_marks_every_unit_sealed(tmp_path: Path) -> None:
    t = Tree(tmp_path)
    t.add_run("r1", split="TRAIN")
    t.add_run("r2", split="FINAL")
    (t.root / "sealed-final" / "logs" / "vllm").mkdir(parents=True)
    (t.root / "sealed-final" / "logs" / "vllm" / "v.log").write_bytes(b"f\n")
    (t.root / "sealed-final" / "r2" / "kv-sampler.attempt2.jsonl").write_bytes(b"k\n")
    w = t.writer(sealed=True)
    assert w.spool_pending(closing=True) == ["0001-r1.tar", "0002-r2.tar", "0003-_close.tar"]
    for inv_path in sorted(t.spool.glob("*.inventory.json")):
        assert json.loads(inv_path.read_bytes())["sealed"] is True
    inv2 = json.loads((t.spool / "0002-r2.inventory.json").read_bytes())
    assert "sealed-final/r2/kv-sampler.attempt2.jsonl" in inv2["members"]
    assert "segments/sealed-final/logs/vllm/v.log@0" in json.loads(
        (t.spool / "0001-r1.inventory.json").read_bytes())["members"]
    close = json.loads((t.spool / "0003-_close.inventory.json").read_bytes())
    assert close["run_id"] is None


def test_a_write_failure_is_fail_open_with_an_alarm(tmp_path: Path) -> None:
    t = Tree(tmp_path)
    t.add_run("r1")
    ledger_before = (t.root / "manifest" / "campaign-ledger.json").read_bytes()
    t.spool.chmod(0o500)
    try:
        w = t.writer()
        assert w.spool_pending() == []
        assert w.error_count() == 1
    finally:
        t.spool.chmod(0o700)
    lines = (t.root / "logs" / SPOOL_ERRORS_NAME).read_text().splitlines()
    assert len(lines) == 1
    rec = json.loads(lines[0])
    assert set(rec) == {"utc", "run_id", "error_type", "message"}
    assert rec["run_id"] == "r1"
    assert (t.root / "manifest" / "campaign-ledger.json").read_bytes() == ledger_before


def test_no_partial_unit_is_ever_visible(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    t = Tree(tmp_path)
    t.add_run("r1")

    def boom(_fd: int) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(os, "fsync", boom)
    w = t.writer()
    assert w.spool_pending() == []
    assert list(t.spool.glob("*.tar")) == []
    assert list(t.spool.glob("*.tar.part")) == []
    assert w.error_count() == 1
    monkeypatch.undo()
    assert w.spool_pending() == ["0001-r1.tar"]  # the retry succeeds with the same seq


def test_an_unrecorded_unit_is_replayed_into_the_index(tmp_path: Path) -> None:
    t = Tree(tmp_path)
    t.add_run("r1")
    (t.root / "logs" / "vllm" / "v.log").write_bytes(b"a\n")
    t.writer().spool_pending()
    (t.spool / SPOOL_INDEX_NAME).unlink()  # a crash before the index write
    t.add_run("r2")
    names = t.writer().spool_pending()
    assert names == ["0002-r2.tar"]
    inv = json.loads((t.spool / "0002-r2.inventory.json").read_bytes())
    assert inv["segments"] == {}


def test_no_subprocess_is_started(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    t = Tree(tmp_path)
    t.add_run("r1")

    def refuse(*_a: object, **_k: object) -> None:
        raise AssertionError("subprocess started")

    monkeypatch.setattr(subprocess, "Popen", refuse)
    w = t.writer()
    assert w.spool_pending(closing=True) == ["0001-r1.tar", "0002-_close.tar"]
    assert w.error_count() == 0


def test_spool_dir_inside_or_naming_the_campaign_root_is_refused(tmp_path: Path) -> None:
    root = tmp_path / "campaigns" / CID
    root.mkdir(parents=True)
    for bad in (root / "spool", Path(str(root) + "-spool")):
        with pytest.raises(SpoolDirRefused, match="SPOOL_DIR_INSIDE_CAMPAIGN"):
            validate_spool_dir(bad, root)
    real = tmp_path / "real"
    real.mkdir()
    link = tmp_path / "link"
    link.symlink_to(real)
    with pytest.raises(SpoolDirRefused):
        validate_spool_dir(link / "spool", root)
    with pytest.raises(SpoolDirRefused):
        validate_spool_dir(Path("relative/spool"), root)
    ok = validate_spool_dir(tmp_path / "spool" / CID, root)
    assert ok.is_dir()


def test_rsync_server_argv_on_the_spool_passes_the_l4_scan() -> None:
    argv = ["nice", "-n", "19", "rsync", "--server", "--sender", "-logDtpre.iLsfxCIvu", ".",
            f"/workspace/spool/{CID}/"]
    assert _process_references_campaign(argv, Path(f"/workspace/campaigns/{CID}"), CID) is False


def test_spool_status_prints_counts_and_age_only(tmp_path: Path) -> None:
    t = Tree(tmp_path)
    t.add_run("r1")
    t.writer().spool_pending()
    status = spool_status(t.spool, now=os.path.getmtime(t.spool / "0001-r1.tar") + 30.0)
    assert set(status) == {"units", "newest_unit_age_s", "spool_errors", "stop_after_run_requested"}
    assert status["units"] == 1
    assert status["newest_unit_age_s"] == pytest.approx(30.0)
    assert status["spool_errors"] == 0
    assert status["stop_after_run_requested"] is False
