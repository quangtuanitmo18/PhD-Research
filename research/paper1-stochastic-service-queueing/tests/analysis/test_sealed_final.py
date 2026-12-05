import hashlib
import io
import json
import re
import tarfile
from pathlib import Path

import pytest

from analysis.preregistered import sealed_final as sf


def test_digest_covers_only_sealed_members_and_is_canonical():
    inv = {"schema_version": "paper1-nvidia-export-inventory-v1", "campaign_id": "nvidia-campaign-v4-final",
           "source_ledger_sha256": "a" * 64,
           "files": {"sealed-final/r1/bundle.json": {"sha256": "b" * 64, "size_bytes": 10},
                     "raw/r0/bundle.json": {"sha256": "c" * 64, "size_bytes": 5}}}
    d = sf.sealed_final_inventory_sha256(inv)
    body = {"schema": "p1-sealed-final-inventory-v1", "campaign_id": "nvidia-campaign-v4-final",
            "source_ledger_sha256": "a" * 64,
            "files": {"sealed-final/r1/bundle.json": {"sha256": "b" * 64, "size_bytes": 10}}}
    assert d == hashlib.sha256(json.dumps(body, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    inv["files"]["raw/r0/bundle.json"]["size_bytes"] = 6
    assert sf.sealed_final_inventory_sha256(inv) == d  # raw/ members do not bind
    inv["files"]["sealed-final/r1/bundle.json"]["size_bytes"] = 11
    assert sf.sealed_final_inventory_sha256(inv) != d


def test_digest_refuses_inventory_without_sealed_members():
    inv = {"campaign_id": "c", "source_ledger_sha256": "a" * 64,
           "files": {"raw/r0/bundle.json": {"sha256": "c" * 64, "size_bytes": 5}}}
    with pytest.raises(ValueError, match="sealed-final"):
        sf.sealed_final_inventory_sha256(inv)


def _make_archive(tmp_path: Path):
    inv = {"schema_version": "paper1-nvidia-export-inventory-v1", "campaign_id": "c1",
           "source_ledger_sha256": "a" * 64,
           "files": {"sealed-final/r1/bundle.json": {"sha256": hashlib.sha256(b"xyz").hexdigest(), "size_bytes": 3}}}
    inv_bytes = (json.dumps(inv, indent=2, sort_keys=True) + "\n").encode()
    arch = tmp_path / "c1.tar"
    with tarfile.open(arch, "w") as tf:
        info = tarfile.TarInfo("sealed-final/r1/bundle.json")
        info.size = 3
        tf.addfile(info, io.BytesIO(b"xyz"))
        info = tarfile.TarInfo(sf.INVENTORY_MEMBER)
        info.size = len(inv_bytes)
        tf.addfile(info, io.BytesIO(inv_bytes))
    return arch, inv, inv_bytes


def test_archive_reader_extracts_nothing_else(tmp_path, monkeypatch):
    arch, inv, inv_bytes = _make_archive(tmp_path)
    names = []
    orig = tarfile.TarFile.extractfile

    def spy(self, member):
        names.append(member if isinstance(member, str) else member.name)
        return orig(self, member)

    monkeypatch.setattr(tarfile.TarFile, "extractfile", spy)
    before = {p.name for p in tmp_path.iterdir()}
    got, sha = sf.inventory_from_archive(arch)
    assert names == ["manifest/export-inventory.json"]
    assert got == inv and sha == hashlib.sha256(inv_bytes).hexdigest()
    assert {p.name for p in tmp_path.iterdir()} == before


def test_extracted_tree_must_equal_inventory(tmp_path):
    inv = {"files": {"sealed-final/r1/bundle.json": {"sha256": hashlib.sha256(b"xyz").hexdigest(), "size_bytes": 3}}}
    camp = tmp_path / "camp"
    f = camp / "sealed-final" / "r1" / "bundle.json"
    f.parent.mkdir(parents=True)
    f.write_bytes(b"xyz")
    sf.verify_extracted_sealed_tree(camp, inv)
    f.write_bytes(b"xyzW")
    with pytest.raises(ValueError, match="sealed-final"):
        sf.verify_extracted_sealed_tree(camp, inv)
    f.write_bytes(b"xyz")
    (camp / "sealed-final" / "extra.txt").write_text("e")
    with pytest.raises(ValueError, match="sealed-final"):
        sf.verify_extracted_sealed_tree(camp, inv)


def test_digest_cli_prints_one_line(tmp_path, capsys):
    arch, inv, inv_bytes = _make_archive(tmp_path)
    receipt = tmp_path / "receipt.json"
    receipt.write_text(json.dumps({
        "archive_sha256": hashlib.sha256(arch.read_bytes()).hexdigest(),
        "export_inventory_sha256": hashlib.sha256(inv_bytes).hexdigest()}))
    assert sf.main(["digest", "--archive", str(arch), "--copy-receipt", str(receipt)]) == 0
    out = capsys.readouterr().out
    assert re.match(r"^[0-9a-f]{64}\n$", out)
    assert out.strip() == sf.sealed_final_inventory_sha256(inv)
    receipt.write_text(json.dumps({"archive_sha256": "0" * 64,
                                   "export_inventory_sha256": hashlib.sha256(inv_bytes).hexdigest()}))
    assert sf.main(["digest", "--archive", str(arch), "--copy-receipt", str(receipt)]) == 2


# ---------------------------------------------------------------- final-review hardening (I2, M2, I1)

UNSAFE_KEYS = ["sealed-final/../escape.json", "/sealed-final/r1/bundle.json", "sealed-final\\r1\\bundle.json",
               "raw/../../etc/passwd"]


@pytest.mark.parametrize("key", UNSAFE_KEYS)
def test_digest_refuses_unsafe_inventory_keys(key):
    inv = {"campaign_id": "c", "source_ledger_sha256": "a" * 64,
           "files": {"sealed-final/r1/bundle.json": {"sha256": "b" * 64, "size_bytes": 1},
                     key: {"sha256": "c" * 64, "size_bytes": 1}}}
    with pytest.raises(ValueError, match="unsafe member key") as err:
        sf.sealed_final_inventory_sha256(inv)
    assert key not in str(err.value)


@pytest.mark.parametrize("key", UNSAFE_KEYS)
def test_tree_check_refuses_unsafe_inventory_keys(tmp_path, key):
    camp = tmp_path / "camp"
    f = camp / "sealed-final" / "r1" / "bundle.json"
    f.parent.mkdir(parents=True)
    f.write_bytes(b"xyz")
    inv = {"files": {"sealed-final/r1/bundle.json": {"sha256": hashlib.sha256(b"xyz").hexdigest(), "size_bytes": 3},
                     key: {"sha256": "c" * 64, "size_bytes": 1}}}
    with pytest.raises(ValueError, match="unsafe member key") as err:
        sf.verify_extracted_sealed_tree(camp, inv)
    assert key not in str(err.value)


def test_archive_member_must_be_a_regular_file(tmp_path):
    arch = tmp_path / "link.tar"
    with tarfile.open(arch, "w") as tf:
        info = tarfile.TarInfo(sf.INVENTORY_MEMBER)
        info.type = tarfile.SYMTYPE
        info.linkname = "../outside.json"
        tf.addfile(info)
    with pytest.raises(ValueError, match="not a regular file"):
        sf.inventory_from_archive(arch)


def test_archive_member_hashed_before_parsing(tmp_path, monkeypatch):
    arch, inv, inv_bytes = _make_archive(tmp_path)
    parsed = []
    real = sf.json.loads
    monkeypatch.setattr(sf.json, "loads", lambda data, *a, **k: (parsed.append(1), real(data, *a, **k))[1])
    with pytest.raises(ValueError, match="sha256 differs"):
        sf.inventory_from_archive(arch, expected_sha256="0" * 64)
    assert parsed == []
    got, sha = sf.inventory_from_archive(arch, expected_sha256=hashlib.sha256(inv_bytes).hexdigest())
    assert got == inv and parsed == [1] and sha == hashlib.sha256(inv_bytes).hexdigest()


def test_digest_cli_prints_only_the_exception_type(tmp_path, capsys, monkeypatch):
    def boom(*_a):
        raise RuntimeError("sealed-final/r1/bundle.json secret detail")

    monkeypatch.setattr(sf, "_digest_command", boom)
    assert sf.main(["digest", "--archive", str(tmp_path / "a.tar"), "--copy-receipt", str(tmp_path / "r")]) == 2
    captured = capsys.readouterr()
    assert captured.err == "refused: RuntimeError\n" and captured.out == ""


def test_tree_check_errors_name_a_run_id_not_a_path(tmp_path):
    inv = {"files": {"sealed-final/r1/bundle.json": {"sha256": hashlib.sha256(b"xyz").hexdigest(), "size_bytes": 3}}}
    camp = tmp_path / "camp"
    f = camp / "sealed-final" / "r1" / "bundle.json"
    f.parent.mkdir(parents=True)
    f.write_bytes(b"xyzW")
    with pytest.raises(ValueError, match="run r1 differs from the inventory") as err:
        sf.verify_extracted_sealed_tree(camp, inv)
    assert "bundle.json" not in str(err.value)
    f.unlink()
    with pytest.raises(ValueError, match="run r1 missing") as err:
        sf.verify_extracted_sealed_tree(camp, inv)
    assert "bundle.json" not in str(err.value)
    f.write_bytes(b"xyz")
    (camp / "sealed-final" / "r1" / "x.json").write_text("{}")
    (camp / "sealed-final" / "r2.json").write_text("{}")
    with pytest.raises(ValueError, match="has 2 file") as err:
        sf.verify_extracted_sealed_tree(camp, inv)
    assert "x.json" not in str(err.value) and "r2.json" not in str(err.value)


def test_opening_log_path_is_fixed_next_to_the_campaign(tmp_path):
    camp = tmp_path / "x" / "campaign"
    assert sf.opening_log_path(camp, "nvidia-campaign-v4-final") == (
        tmp_path / "x" / "nvidia-campaign-v4-final.final-opening-log.jsonl").resolve()
    for bad in ("", "a/b", "a\\b", ".."):
        with pytest.raises(ValueError, match="campaign_id"):
            sf.opening_log_path(camp, bad)


def test_record_opening_line_returns_event_time_and_line_sha(tmp_path):
    log = tmp_path / "log.jsonl"
    rec = sf.record_opening_line(log, {"campaign_id": "c"}, reason=None, now=lambda: "T0")
    assert (rec.event, rec.time_utc) == ("OPENED", "T0")
    assert rec.line_sha256 == hashlib.sha256(log.read_bytes()).hexdigest()
    assert sf.record_opening(log, {"campaign_id": "c"}, reason="rerun", now=lambda: "T1") == "REOPENED"
