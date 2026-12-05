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
