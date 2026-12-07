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
from paper1.nvidia_commands import campaign_main
from paper1.nvidia_spool import (
    SPOOL_ERRORS_NAME,
    SPOOL_INDEX_NAME,
    UNIT_INVENTORY_MEMBER,
    SpoolDirRefused,
    SpoolWriter,
    spool_status,
    validate_spool_dir,
    verify_spool,
)

CID = "nvidia-campaign-v4-main-synthetic"
CID_RUNNER = "p1-nv-20261015T120000Z-spool"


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


def _block_unit(spool: Path, name: str) -> None:
    """A directory where the unit's ``.tar.part`` file goes: opening it for writing fails for every
    user, root included (reviewer ruling 2026-12-07, t12 option (a): no root skip)."""
    (spool / f"{name}.tar.part").mkdir()


def test_an_alarm_prints_one_stderr_line_with_the_error_type_only(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A2 final review I5: the operator console sees the alarm; no message text and no path is printed."""
    t = Tree(tmp_path)
    t.add_run("r1", split="FINAL")
    _block_unit(t.spool, "0001-r1")
    w = t.writer(sealed=True)
    capsys.readouterr()
    assert w.spool_pending() == []
    out = capsys.readouterr()
    assert out.out == ""
    lines = out.err.splitlines()
    assert len(lines) == 1
    rec = json.loads((t.root / "logs" / SPOOL_ERRORS_NAME).read_text().splitlines()[0])
    assert rec["error_type"] in lines[0] and lines[0].startswith("SPOOL ALARM")
    assert rec["message"] not in lines[0]
    assert "/" not in lines[0] and "sealed-final" not in lines[0] and "r1" not in lines[0]


def test_a_write_failure_is_fail_open_with_an_alarm(tmp_path: Path) -> None:
    t = Tree(tmp_path)
    t.add_run("r1")
    ledger_before = (t.root / "manifest" / "campaign-ledger.json").read_bytes()
    _block_unit(t.spool, "0001-r1")
    w = t.writer()
    assert w.spool_pending() == []
    assert w.error_count() == 1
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
    for ancestor in (root.parent, tmp_path, root.parent.parent):
        with pytest.raises(SpoolDirRefused, match="SPOOL_DIR_INSIDE_CAMPAIGN"):
            validate_spool_dir(ancestor, root)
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
    assert set(status) == {"units", "newest_unit_age_s", "spool_errors", "stop_after_run_requested", "stop_after_run"}
    assert status["units"] == 1
    assert status["newest_unit_age_s"] == pytest.approx(30.0)
    assert status["spool_errors"] == 0
    assert status["stop_after_run_requested"] is False


# ---- Task 13: verify_spool, spool-status and verify-spool CLI ----


def _built(tmp_path: Path, runs: tuple[str, ...] = ("r1", "r2"), *, closing: bool = True) -> Tree:
    t = Tree(tmp_path)
    (t.root / "logs" / "vllm" / "v.log").write_bytes(b"a\nb\n")
    w = t.writer()
    for rid in runs:
        t.add_run(rid)
        w.spool_pending()
    if closing:
        w.spool_pending(closing=True)
    return t


def test_verify_spool_accepts_units_written_by_the_writer(tmp_path: Path) -> None:
    t = _built(tmp_path)
    receipt = verify_spool(t.spool)
    assert receipt["schema_version"] == "paper1-spool-verify-v1"
    assert receipt["status"] == "SPOOL_VERIFIED"
    assert (receipt["units"], receipt["sealed_units"], receipt["problems"]) == (3, 0, [])
    assert receipt["export_cross_check"] is None


def test_a_flipped_byte_in_a_unit_is_found(tmp_path: Path) -> None:
    t = _built(tmp_path)
    tar_path = t.spool / "0002-r2.tar"
    data = bytearray(tar_path.read_bytes())
    data[data.index(b'"run": "r2"') + 2] ^= 0x01
    tar_path.write_bytes(bytes(data))
    receipt = verify_spool(t.spool)
    assert receipt["status"] == "SPOOL_INVALID"
    assert receipt["problems"]
    assert {"TAR_SHA:2", "MEMBER_DIGEST:2"} <= set(receipt["problems"])
    assert all(str(p).rsplit(":", 1)[1] in {"2", "3"} for p in receipt["problems"])  # 3: the chain
    assert '"r2"' not in json.dumps(receipt)


def test_a_gap_in_seq_is_found(tmp_path: Path) -> None:
    t = _built(tmp_path)
    for p in t.spool.glob("0002-r2.*"):
        p.unlink()
    receipt = verify_spool(t.spool)
    assert receipt["status"] == "SPOOL_INVALID"
    assert "SEQ_GAP:2" in receipt["problems"]


def test_the_ledger_chain_catches_a_rewritten_bundle_digest(tmp_path: Path) -> None:
    t = Tree(tmp_path)
    t.add_run("r1")
    t.runs["r1"]["bundle_sha256"] = "0" * 64
    t.write_ledger()
    t.writer().spool_pending()
    receipt = verify_spool(t.spool)
    assert receipt["status"] == "SPOOL_INVALID"
    assert "LEDGER_CHAIN:1" in receipt["problems"]


def test_a_rerun_chains_on_the_latest_unit(tmp_path: Path) -> None:
    t = Tree(tmp_path)
    t.add_run("r1", status="FAILED", attempts=1)
    w = t.writer()
    w.spool_pending()
    t.add_run("r1", status="COMPLETE", attempts=2)
    w.spool_pending(closing=True)
    receipt = verify_spool(t.spool)
    assert receipt["problems"] == []
    assert receipt["status"] == "SPOOL_VERIFIED"


def test_export_cross_check_matches_run_files_and_session_prefixes(tmp_path: Path) -> None:
    from paper1.nvidia_campaign import export_campaign_archive
    from tests.test_nvidia_spool_collect import _runner, _spool

    runner = _runner(tmp_path, "cx")
    log = runner.root_dir / "logs" / "vllm" / "v.log"
    log.parent.mkdir(parents=True, exist_ok=True)
    log.write_bytes(b"one\ntwo\n")
    runner.spool = _spool(runner, tmp_path)
    runner.resume_collection()
    with log.open("ab") as handle:
        handle.write(b"three\npartial")
    runner.spool.spool_pending(closing=True)
    archive, sums = export_campaign_archive(runner.root_dir, tmp_path / "export")

    receipt = verify_spool(tmp_path / "spool" / CID_RUNNER, archive=archive, sums=sums)
    assert receipt["problems"] == []
    assert receipt["status"] == "SPOOL_VERIFIED"
    check = receipt["export_cross_check"]
    assert check["mismatches"] == []
    assert check["members_checked"] >= 5

    # A spooled run file that differs from the export is found (by unit seq only).
    evil = tmp_path / "evil-spool"
    import shutil
    shutil.copytree(tmp_path / "spool" / CID_RUNNER, evil)
    unit = min(evil.glob("0001-*.tar"))
    inv = json.loads(unit.with_name(unit.name[:-4] + ".inventory.json").read_text())
    bundle_name = next(n for n in inv["members"] if n.endswith("/bundle.json"))
    # Rebuild the unit with another bundle byte; the unit itself stays self-consistent.
    import hashlib
    import io
    with tarfile.open(unit) as src:
        members = {m.name: src.extractfile(m).read() for m in src.getmembers()}
    members[bundle_name] = members[bundle_name] + b" "
    inv["members"][bundle_name] = {"sha256": hashlib.sha256(members[bundle_name]).hexdigest(),
                                   "size_bytes": len(members[bundle_name])}
    inv_bytes = (json.dumps(inv, indent=2, sort_keys=True) + "\n").encode()
    members["spool-inventory.json"] = inv_bytes
    with tarfile.open(unit, "w") as out:
        for name, data in members.items():
            ti = tarfile.TarInfo(name)
            ti.size = len(data)
            out.addfile(ti, io.BytesIO(data))
    unit.with_name(unit.name[:-4] + ".inventory.json").write_bytes(inv_bytes)
    unit.with_name(unit.name[:-4] + ".sha256").write_text(
        f"{hashlib.sha256(unit.read_bytes()).hexdigest()}  {unit.name}\n")
    bad = verify_spool(evil, archive=archive, sums=sums)
    assert bad["status"] == "SPOOL_INVALID"
    assert any(str(p).endswith(":1") for p in bad["export_cross_check"]["mismatches"])


def test_export_cross_check_passes_after_a_successful_l5_rerun(tmp_path: Path) -> None:
    """A2 final review I3: attempt 1's unit carries raw/<run>/failure-artifact.json, which the rerun moves to
    attempt-1/; the later unit of the same run is authoritative, so a clean rerun verifies."""
    from paper1.nvidia_campaign import RunStatus, export_campaign_archive
    from tests.test_nvidia_spool_collect import _runner, _spool

    runner = _runner(tmp_path, "rr")
    runner.spool = _spool(runner, tmp_path)
    first = runner.runs[0]
    runner._ensure_failure_artifact(first, "WARMUP_TIMEOUT")
    runner.record_terminal_or_started_state(first.run_id, RunStatus.FAILED, reason="WARMUP_TIMEOUT")
    assert runner.spool.spool_pending() == [f"0001-{first.run_id}.tar"]
    with tarfile.open(tmp_path / "spool" / CID_RUNNER / f"0001-{first.run_id}.tar") as tf:
        assert f"raw/{first.run_id}/failure-artifact.json" in tf.getnames()
    runner._begin_rerun(first)
    runner.resume_collection()
    runner.spool.spool_pending(closing=True)
    ledger = json.loads((runner.root_dir / "manifest" / "campaign-ledger.json").read_text())
    assert ledger["runs"][first.run_id]["status"] == "COMPLETE"
    assert len(ledger["runs"][first.run_id]["attempts"]) == 2
    archive, sums = export_campaign_archive(runner.root_dir, tmp_path / "export")

    receipt = verify_spool(tmp_path / "spool" / CID_RUNNER, archive=archive, sums=sums)
    assert receipt["export_cross_check"]["mismatches"] == []
    assert receipt["status"] == "SPOOL_VERIFIED"


def test_verify_spool_output_has_no_sizes_or_member_names(tmp_path: Path) -> None:
    t = _built(tmp_path)
    text = json.dumps(verify_spool(t.spool))
    inv = json.loads((t.spool / "0001-r1.inventory.json").read_bytes())
    assert "size_bytes" not in text
    assert not any(name in text for name in inv["members"])
    assert '"r1"' not in text and "r1.tar" not in text
    assert "sha256" not in text


def test_spool_status_cli_prints_json_rc_0(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    t = _built(tmp_path)
    assert campaign_main(["spool-status", "--spool-dir", str(t.spool)]) == 0
    out = json.loads(capsys.readouterr().out)
    assert set(out) == {"units", "newest_unit_age_s", "spool_errors", "stop_after_run_requested", "stop_after_run"}
    assert out["units"] == 3


def test_verify_spool_cli_rc_0_1_2(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    t = _built(tmp_path)
    receipt = tmp_path / "receipts" / "r.json"
    assert campaign_main(["verify-spool", "--spool-dir", str(t.spool), "--receipt-out", str(receipt)]) == 0
    assert json.loads(receipt.read_text())["status"] == "SPOOL_VERIFIED"
    assert json.loads(capsys.readouterr().out)["status"] == "SPOOL_VERIFIED"

    tar_path = t.spool / "0001-r1.tar"
    data = bytearray(tar_path.read_bytes())
    data[data.index(b'"run": "r1"') + 2] ^= 0x01
    tar_path.write_bytes(bytes(data))
    rc = campaign_main(["verify-spool", "--spool-dir", str(t.spool), "--receipt-out", str(tmp_path / "r2.json")])
    assert rc == 1
    assert json.loads((tmp_path / "r2.json").read_text())["status"] == "SPOOL_INVALID"
    capsys.readouterr()

    rc = campaign_main(["verify-spool", "--spool-dir", str(t.spool), "--receipt-out", str(t.spool / "inside.json")])
    assert rc == 2
    assert "verify-spool refused" in capsys.readouterr().err
    assert not (t.spool / "inside.json").exists()

    rc = campaign_main(["verify-spool", "--spool-dir", str(tmp_path / "absent"), "--receipt-out", str(tmp_path / "r3.json")])
    assert rc == 2
    capsys.readouterr()
    rc = campaign_main(["verify-spool", "--spool-dir", str(t.spool), "--receipt-out", str(tmp_path / "r4.json"),
                        "--archive", str(tmp_path / "x.tar")])
    assert rc == 2  # --archive needs --sums


def _rewrite_unit(spool: Path, name: str, mutate) -> None:
    """Rebuild a unit with a mutated inventory so that it stays self-consistent otherwise."""
    import io

    unit = spool / f"{name}.tar"
    with tarfile.open(unit) as src:
        members = {m.name: src.extractfile(m).read() for m in src.getmembers()}
    inv = json.loads(members[UNIT_INVENTORY_MEMBER])
    mutate(inv)
    inv_bytes = (json.dumps(inv, indent=2, sort_keys=True) + "\n").encode()
    members[UNIT_INVENTORY_MEMBER] = inv_bytes
    with tarfile.open(unit, "w") as out:
        for member_name, data in members.items():
            ti = tarfile.TarInfo(member_name)
            ti.size = len(data)
            out.addfile(ti, io.BytesIO(data))
    (spool / f"{name}.inventory.json").write_bytes(inv_bytes)
    (spool / f"{name}.sha256").write_text(f"{_sha(unit.read_bytes())}  {unit.name}\n")


def test_verify_checks_run_state_whole_sources_and_segment_meta(tmp_path: Path) -> None:
    t = _built(tmp_path)
    (t.root / "logs" / "vllm" / "x.log.seal.json").write_text("{}")  # a whole source in a later unit
    t.add_run("r3")
    t.writer().spool_pending()
    assert verify_spool(t.spool)["status"] == "SPOOL_VERIFIED"
    _rewrite_unit(t.spool, "0001-r1", lambda inv: inv.update(run_state=["FAILED", inv["bundle_sha256"], 1]))
    assert "RUN_STATE:1" in verify_spool(t.spool)["problems"]

    t2 = _built(tmp_path / "b")
    seg = next(iter(json.loads((t2.spool / "0001-r1.inventory.json").read_bytes())["segments"]))
    _rewrite_unit(t2.spool, "0001-r1", lambda inv: inv["segments"][seg].update(length=1))
    assert "SEGMENT_META:1" in verify_spool(t2.spool)["problems"]

    t3 = Tree(tmp_path / "c")
    t3.add_run("r1")
    (t3.root / "logs" / "admission" / "s.seal.json").write_text("{}")
    t3.writer().spool_pending()
    _rewrite_unit(t3.spool, "0001-r1", lambda inv: inv["whole_sources"].update({"logs/admission/s.seal.json": "0" * 64}))
    assert "WHOLE_SOURCES:1" in verify_spool(t3.spool)["problems"]


def test_a_unit_of_another_campaign_is_found(tmp_path: Path) -> None:
    t = _built(tmp_path)
    _rewrite_unit(t.spool, "0002-r2", lambda inv: inv.update(campaign_id="other"))
    assert "CAMPAIGN_ID:2" in verify_spool(t.spool)["problems"]


def test_a_dangling_stop_file_symlink_still_counts_as_requested(tmp_path: Path) -> None:
    t = _built(tmp_path)
    (t.spool / "STOP_AFTER_RUN").symlink_to(tmp_path / "nowhere")
    assert spool_status(t.spool, now=0.0)["stop_after_run_requested"] is True
