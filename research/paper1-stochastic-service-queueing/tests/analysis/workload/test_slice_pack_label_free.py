"""Label-free slice packager (spec v4 S7 step 2), on a synthetic pool (no real data, no model)."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

import analysis.workload.slice_pack as sp
import analysis.workload.slice_pack_label_free as lf
from paper1.nvidia_workload import load_slice_assets_v4
from tests.analysis.workload.test_engine_lengths import write_fake_recount
from tests.analysis.workload.test_slice_pack import FIXED_OPTIONS, Fixture, _state, fake_count

MARKS = (64, 256, 1024, 4096)
FIVE = (
    "slice-manifest.json",
    "coverage-report.json",
    "fixed-length.json",
    "pool-texts.jsonl",
    "P1A.json",
)


class LabelFreeFixture(Fixture):
    """``per_mark`` P1A prompts at each MIX1 mark (one partition unit each), 10 at L = 128
    (EMPTY bin), out-of-bin and unknown lengths, and vault / OPEN prompts that must not appear.

    The family argument of ``_add`` only feeds the labelled fixture's label files, which the
    label-free packager never reads; "OTHER" prompts are P1A prompts like any other.
    """

    def __init__(self, tmp_path: Path, *, per_mark: int = 800) -> None:
        tmp_path.mkdir(parents=True, exist_ok=True)
        self.root = tmp_path
        self.rows, self.clusters = [], []
        self.partition, self.labels_slice, self.labels_vault = {}, {}, {}
        n = 0
        for target in MARKS:
            for i in range(per_mark):
                self._add(f"wc:p1a-{n:05d}", f"pu-{n}", "P1A", target, ("F1", "OTHER")[i % 2])
                n += 1
        for i in range(10):
            self._add(f"wc:p1a-small-{i}", f"pu-small-{i}", "P1A", 128, "F2")
        self._add("wc:p1a-oob", "pu-oob", "P1A", 10, "F3")
        self._add("wc:p1a-none", "pu-none", "P1A", None, "F4")
        for i in range(4):
            self._add(f"wc:open-{i}", f"pu-open-{i}", "OPEN", 64, "F2")
        for part in ("VAULT-B", "VAULT-P2", "VAULT-P3"):
            for i in range(3):
                uid = f"wc:zzsecret-{part.lower()}-{i}"
                self._add(uid, f"pu-{uid}", part, 64, "F4")
        self.vault_ids = sorted(u for u, p in self.partition.items() if p.startswith("VAULT-"))
        self._write()
        # Engine lengths of the P1A prompts: the pool length, except the prompt without one
        # (the engine counts every prompt; 10 tokens here, outside every bin).
        self.engine = {
            r["unit_id"]: (r["l_tokens"] if r["l_tokens"] is not None else 10)
            for r in self.rows
            if self.partition[r["unit_id"]] == "P1A"
        }
        self.lengths_path, self.recount_manifest = write_fake_recount(self.root / "recount", self.engine)

    def argv(self, out_dir: Path, *extra: str) -> list[str]:
        return [
            "run", "--pool", str(self.pool), "--partitions-dir", str(self.parts_dir),
            "--clusters", str(self.clusters_path), "--out-dir", str(out_dir),
            "--engine-lengths", str(self.lengths_path),
            "--recount-manifest", str(self.recount_manifest),
            "--repo-root", str(self.root), *extra,
        ]


@pytest.fixture
def clean(monkeypatch):
    monkeypatch.setattr(sp, "code_state", _state())


def _run(fx: LabelFreeFixture, out_dir: Path, *extra: str) -> int:
    return lf.main(fx.argv(out_dir, *extra), count_tokens=fake_count, fixed_length_options=FIXED_OPTIONS)


def test_pack_writes_five_files_that_the_v4_loader_accepts(tmp_path, clean, capsys):
    fx = LabelFreeFixture(tmp_path)
    out = tmp_path / "slice"
    assert _run(fx, out) == 0
    assert sorted(p.name for p in out.iterdir()) == sorted(FIVE)
    assets = load_slice_assets_v4(out)
    cells = assets.cells()
    assert {t for t, _s in cells} == set(MARKS)
    assert assets.coverage["empty_bins"] == [32, 128, 2048]
    manifest = json.loads((out / "slice-manifest.json").read_bytes())
    assert manifest["schema_version"] == "p1a-slice-v2" and manifest["mode"] == "LABEL_FREE"
    assert set(manifest["bindings"]) == {
        "p1a_sha256", "pool_manifest_sha256", "clusters_sha256", "engine_lengths_sha256",
        "recount_manifest_sha256",
    }
    assert manifest["bindings"]["engine_lengths_sha256"] == hashlib.sha256(
        fx.lengths_path.read_bytes()
    ).hexdigest()
    comparison = manifest["engine_lengths"]["comparison_with_pool_lengths"]
    # one prompt has no pool length and gets an engine length outside every bin: changed, no bin move
    assert (comparison["changed"], comparison["pool_length_none"], comparison["bin_changed"]) == (1, 1, 0)
    assert manifest["code_state"] == {"commit": "c0ffee", "dirty": []}
    rows = [json.loads(line) for line in (out / "pool-texts.jsonl").read_text().splitlines()]
    assert all(set(r) == {"unit_id", "text", "l_tokens"} for r in rows)
    ids = [r["unit_id"] for r in rows]
    assert ids == sorted(ids) == sorted(u for c in cells.values() for u in c)
    # Every P1A prompt of a MIX1 mark is in the slice whatever its label (OTHER included).
    assert len(ids) == 4 * 800
    assert not any(u in ids for u in fx.vault_ids) and not any(u.startswith("wc:open") for u in ids)
    coverage = json.loads((out / "coverage-report.json").read_bytes())
    # the prompt without a pool length is counted by the engine (10 tokens): out of bin
    assert coverage["excluded"] == {"l_tokens_none": 0, "out_of_bin": 2}
    assert coverage["gates"]["r3_12_train_prompts_per_mark"]["passed"] is True
    printed = capsys.readouterr()
    assert "R3.12" in printed.out and "passed=True" in printed.out


def test_final_and_vault_ids_are_written_for_serving_but_never_printed(tmp_path, clean, capsys):
    fx = LabelFreeFixture(tmp_path)
    out = tmp_path / "slice"
    assert _run(fx, out) == 0
    printed = capsys.readouterr()
    text = printed.out + printed.err
    cells = load_slice_assets_v4(out).cells()
    final_ids = [u for (_t, split), ids in cells.items() if split == "FINAL" for u in ids]
    assert final_ids
    assert "wc:" not in text
    for name in FIVE:
        body = (out / name).read_text()
        assert not any(v in body for v in fx.vault_ids), name


def test_floor_failure_writes_nothing_and_r312_failure_is_a_printed_limitation(
    tmp_path, clean, capsys
):
    # 150 prompts per mark: about 45 per H1 split, below the floor of 64.
    low = LabelFreeFixture(tmp_path / "low", per_mark=150)
    out = tmp_path / "low-slice"
    assert _run(low, out) == 2
    assert not out.exists()
    assert "R3.3 floor" in capsys.readouterr().err
    # 400 per mark: about 120 TRAIN prompts, above the floor and below the R3.12 threshold.
    mid = LabelFreeFixture(tmp_path / "mid", per_mark=400)
    out = tmp_path / "mid-slice"
    assert _run(mid, out) == 0
    printed = capsys.readouterr().out
    assert "passed=False" in printed and "stated limitation" in printed
    coverage = json.loads((out / "coverage-report.json").read_bytes())
    assert coverage["gates"]["r3_12_train_prompts_per_mark"]["failing"] == list(MARKS)


def test_write_once_dirty_tree_and_no_labels_argument(tmp_path, monkeypatch):
    fx = LabelFreeFixture(tmp_path)
    out = tmp_path / "slice"
    monkeypatch.setattr(sp, "code_state", _state(dirty=["analysis/workload/x.py"]))
    with pytest.raises(RuntimeError, match="dirty"):
        _run(fx, out)
    assert not out.exists()
    monkeypatch.setattr(sp, "code_state", _state())
    assert _run(fx, out) == 0
    with pytest.raises(FileExistsError):
        _run(fx, out)
    with pytest.raises(SystemExit):
        lf.main([*fx.argv(tmp_path / "other"), "--labels", "x.json"], count_tokens=fake_count)


def test_pack_removes_the_directory_when_the_loader_refuses(tmp_path, clean, monkeypatch):
    fx = LabelFreeFixture(tmp_path)
    out = tmp_path / "slice"

    def refuse(_path):
        raise ValueError("loader refused")

    monkeypatch.setattr("paper1.nvidia_workload.load_slice_assets_v4", refuse)
    with pytest.raises(ValueError, match="loader refused"):
        _run(fx, out)
    assert not out.exists()
    assert not [p for p in tmp_path.iterdir() if p.name.startswith(".slice.staging-")]
