from __future__ import annotations

import hashlib
import itertools
import json
import math
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

import analysis.workload.slice_pack as sp
from analysis.workload.labelling.labeller import write_labels
from analysis.workload.partition import PARTITION_SCHEMA, PARTITION_SEED, POOL_MANIFEST_SCHEMA
from analysis.workload.slice_p1a import assign_split
from paper1.nvidia_workload import load_slice_assets

SPLITS = ("TRAIN", "SELECTION", "FINAL", "WARMUP")
PARTS = ("P1A", "VAULT-B", "VAULT-P2", "VAULT-P3", "OPEN")
MARK_LS = (64, 256, 1024, 4096)
PER_SPLIT = {"TRAIN": 66, "SELECTION": 66, "FINAL": 66, "WARMUP": 8}
# Fixed-length options for tests: one target, needed 1 per split (reserve 5 -> 6 entries).
FIXED_OPTIONS = {"targets": (32,), "needed": dict.fromkeys(SPLITS, 1)}
SIX = (
    "slice-manifest.json",
    "coverage-report.json",
    "fixed-length.json",
    "mix1-weights.json",
    "pool-texts.jsonl",
    "P1A.json",
)
_counter = itertools.count()


def fake_count(text: str) -> int:
    """Fake chat-template counter: 7 overhead tokens + whitespace-separated words."""
    return 7 + len(text.split())


def _units_for(split: str, n: int, prefix: str) -> list[str]:
    """n fresh partition-unit ids that the hash path sends to ``split``."""
    out: list[str] = []
    while len(out) < n:
        pu = f"{prefix}-{next(_counter)}"
        if assign_split(pu) == split:
            out.append(pu)
    return out


def _words(uid: str, n: int = 10) -> str:
    return " ".join(f"{uid.replace(':', '_')}w{i}" for i in range(n))


class Fixture:
    """Synthetic pool, clusters, partitions and labels (no real data, no model)."""

    def __init__(self, tmp_path: Path, *, big_unit: bool = False, multi_family: bool = False) -> None:
        self.root = tmp_path
        self.rows: list[dict] = []
        self.clusters: list[dict] = []
        self.partition: dict[str, str] = {}
        self.labels_slice: dict[str, str] = {}
        self.labels_vault: dict[str, str] = {}
        self.split_of_prompt: dict[str, str] = {}
        n = 0
        # F1 (and with multi_family F2, F3) at every MIX mark L, enough prompts per H1 split to
        # be non-EMPTY; every prompt is its own partition unit.
        families = ("F1", "F2", "F3") if multi_family else ("F1",)
        for family in families:
            for target in MARK_LS:
                for split, count in PER_SPLIT.items():
                    for pu in _units_for(split, count, f"pu-{family}-{target}-{split}"):
                        uid = f"wc:p1a-{n:05d}"
                        n += 1
                        self._add(uid, pu, "P1A", target, family)
                        self.split_of_prompt[uid] = split
        # A family that stays EMPTY, OTHER prompts, out-of-bin and unknown lengths.
        for i in range(10):
            self._add(f"wc:p1a-f2-{i}", f"pu-f2-{i}", "P1A", 64, "F2")
            self._add(f"wc:p1a-other-{i}", f"pu-other-{i}", "P1A", 128, "OTHER")
        self._add("wc:p1a-oob", "pu-oob", "P1A", 10, "F3")
        self._add("wc:p1a-none", "pu-none", "P1A", None, "F4")
        if big_unit:
            # One partition unit with 60 F1 prompts at L = 64 in an H1 split: largest-unit share
            # in its cell is 60 / (66 + 60) > 0.25.
            (pu,) = _units_for("TRAIN", 1, "pu-big")
            for i in range(60):
                self._add(f"wc:p1a-big-{i:02d}", pu, "P1A", 64, "F1")
        for i in range(4):
            self._add(f"wc:open-{i}", f"pu-open-{i}", "OPEN", 64, ["F2", "F3"][i % 2])
        for part in ("VAULT-B", "VAULT-P2", "VAULT-P3"):
            for i in range(3):
                uid = f"wc:zzsecret-{part.lower()}-{i}"
                self._add(uid, f"pu-{uid}", part, 64, ["F4", "F5", "OTHER"][i])
        self.vault_ids = sorted(u for u, p in self.partition.items() if p.startswith("VAULT-"))
        self._write()

    def _add(self, uid: str, pu: str, part: str, l_tokens: int | None, family: str) -> None:
        self.rows.append(
            {
                "unit_id": uid,
                "source": "wildchat",
                "user_key": f"user-{uid}",
                "text": _words(uid),
                "language": "en",
                "redacted": False,
                "model": "m",
                "timestamp": "2024-01-01T00:00:00Z",
                "l_tokens": l_tokens,
            }
        )
        self.clusters.append({"unit_id": uid, "cluster_id": uid, "partition_unit_id": pu})
        self.partition[uid] = part
        (self.labels_vault if part.startswith("VAULT-") else self.labels_slice)[uid] = family

    def _write(self) -> None:
        self.pool = self.root / "pool.parquet"
        self.clusters_path = self.root / "clusters.parquet"
        pq.write_table(pa.Table.from_pylist(self.rows), self.pool)
        pq.write_table(pa.Table.from_pylist(self.clusters), self.clusters_path)
        self.parts_dir = self.root / "partitions"
        self.parts_dir.mkdir()
        shas = {}
        for p in PARTS:
            path = self.parts_dir / f"{p}.json"
            path.write_text(
                json.dumps(
                    {
                        "schema_version": PARTITION_SCHEMA,
                        "partition": p,
                        "unit_ids": sorted(u for u, q in self.partition.items() if q == p),
                    }
                )
            )
            shas[f"{p}.json"] = hashlib.sha256(path.read_bytes()).hexdigest()
        (self.parts_dir / "pool-manifest.json").write_text(
            json.dumps(
                {"schema_version": POOL_MANIFEST_SCHEMA, "seed": PARTITION_SEED, "partition_sha256": shas}
            )
        )
        self.labels_slice_path = self.root / "labels-slice.json"
        self.labels_vault_path = self.root / "labels-vault.json"
        write_labels(self.labels_slice, self.labels_slice_path)
        write_labels(self.labels_vault, self.labels_vault_path)

    def argv(self, out_dir: Path, *extra: str) -> list[str]:
        return [
            "run",
            "--labels",
            str(self.labels_slice_path),
            "--labels-vault",
            str(self.labels_vault_path),
            "--pool",
            str(self.pool),
            "--partitions-dir",
            str(self.parts_dir),
            "--clusters",
            str(self.clusters_path),
            "--out-dir",
            str(out_dir),
            "--repo-root",
            str(self.root),
            *extra,
        ]


def _state(dirty=()):
    return lambda repo_root, paths=("analysis/workload",): {"commit": "c0ffee", "dirty": list(dirty)}


@pytest.fixture
def clean(monkeypatch):
    monkeypatch.setattr(sp, "code_state", _state())


def _run(fx: Fixture, out_dir: Path, *extra: str) -> int:
    return sp.main(fx.argv(out_dir, *extra), count_tokens=fake_count, fixed_length_options=FIXED_OPTIONS)


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_pack_roundtrip_through_load_slice_assets(tmp_path: Path, clean, capsys) -> None:
    fx = Fixture(tmp_path)
    out = tmp_path / "slices" / "p1a-v1"
    assert _run(fx, out) == 0
    assert sorted(p.name for p in out.iterdir()) == sorted(SIX)
    # no staging directory is left beside the slice directory
    assert sorted(p.name for p in out.parent.iterdir()) == ["p1a-v1"]
    assets = load_slice_assets(out)
    manifest = assets.manifest
    # bindings: the slice-side labels file, P1A.json, pool manifest, clusters
    assert manifest["bindings"] == {
        "p1a_sha256": _sha(fx.parts_dir / "P1A.json"),
        "pool_manifest_sha256": _sha(fx.parts_dir / "pool-manifest.json"),
        "labels_sha256": _sha(fx.labels_slice_path),
        "clusters_sha256": _sha(fx.clusters_path),
    }
    assert manifest["code_state"] == {"commit": "c0ffee", "dirty": []}
    assert manifest["effective_n_trigger_record"] is None
    assert manifest["mix1_labels_vault_sha256"] == _sha(fx.labels_vault_path)
    assert (out / "P1A.json").read_bytes() == (fx.parts_dir / "P1A.json").read_bytes()
    # every F1 mark cell is non-EMPTY; F2..F5 EMPTY
    cells = assets.cells()
    assert {(f, t) for f, t, _ in cells} == {("F1", t) for t in MARK_LS}
    cell_ids = sorted(u for ids in cells.values() for u in ids)
    # pool-texts: exactly the cell prompts (FINAL included), sorted, canonical lines
    raw = (out / "pool-texts.jsonl").read_bytes()
    lines = raw.decode().splitlines()
    rows = [json.loads(line) for line in lines]
    assert [r["unit_id"] for r in rows] == cell_ids
    for line, row in zip(lines, rows, strict=True):
        assert line == json.dumps(row, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
        assert row["family"] == "F1" and row["text"] == _words(row["unit_id"])
    final_ids = {u for (f, t, s), ids in cells.items() if s == "FINAL" for u in ids}
    assert final_ids and final_ids <= set(assets.texts)
    # MIX1 shares come from the union of both label files over the five partitions
    mix1 = assets.mix1_weights
    assert mix1["bindings"] == {
        "labels_sha256": _sha(fx.labels_slice_path),
        "slice_manifest_sha256": _sha(out / "slice-manifest.json"),
    }
    assert mix1["partitions"]["vault_count"] == 3
    counts = mix1["family_counts_pool"]
    assert counts["F4"] == 1 + 3  # one P1A (l_tokens None) + one per vault
    assert counts["F5"] == 3
    for mark in mix1["marks"].values():
        assert mark == {"F1": 1.0}
    # fixed-length v2 with the injected options and bound code state
    fixed = assets.fixed_length
    assert fixed["fixed_targets"] == [32]
    assert fixed["code_state"] == {"commit": "c0ffee", "dirty": []}
    for split in SPLITS:
        assert len(fixed["targets"]["32"][split]["entries"]) == 6
    # the six SHA-256s and the H1 verdict are printed
    stdout = capsys.readouterr().out
    for name in SIX:
        assert f"{_sha(out / name)}  {name}" in stdout
    # one non-EMPTY family per mark in this fixture: H1 (>= 3 families per mark) fails
    assert "H1 supported: False; failing marks: [64, 256, 1024, 4096]" in stdout
    # pack_slice on the packed files reproduces them byte for byte in a fresh directory
    again = tmp_path / "again"
    shas = sp.pack_slice(
        again,
        slice_manifest=out / "slice-manifest.json",
        coverage_report=out / "coverage-report.json",
        fixed_length=out / "fixed-length.json",
        mix1_weights=out / "mix1-weights.json",
        p1a_manifest_path=fx.parts_dir / "P1A.json",
        pool_path=fx.pool,
        labels=fx.labels_slice,
    )
    assert shas == {name: _sha(out / name) for name in SIX}


def test_pack_roundtrip_h1_supported(tmp_path: Path, clean, capsys) -> None:
    fx = Fixture(tmp_path, multi_family=True)
    out = tmp_path / "slices" / "p1a-v1"
    assert _run(fx, out) == 0
    stdout = capsys.readouterr().out
    assert "H1 supported: True; failing marks: []" in stdout
    assets = load_slice_assets(out)
    assert {(f, t) for f, t, _ in assets.cells()} == {
        (f, t) for f in ("F1", "F2", "F3") for t in MARK_LS
    }
    # expected weights: pool family shares over the union of both label files (five partitions,
    # OTHER excluded), renormalised over the non-EMPTY families F1, F2, F3 at every mark
    union = {**fx.labels_slice, **fx.labels_vault}
    counts = {f: sum(1 for v in union.values() if v == f) for f in ("F1", "F2", "F3", "F4", "F5")}
    total = sum(counts.values())
    shares = {f: c / total for f, c in counts.items()}
    kept = sum(shares[f] for f in ("F1", "F2", "F3"))
    expected = {f: shares[f] / kept for f in ("F1", "F2", "F3")}
    mix1 = assets.mix1_weights
    assert mix1["family_counts_pool"] == {**counts, "OTHER": 10 + 3}
    assert set(mix1["marks"]) == {f"{t}|{o}" for t, o in ((64, 32), (256, 128), (1024, 256), (4096, 512))}
    for weights in mix1["marks"].values():
        assert set(weights) == {"F1", "F2", "F3"}
        for f, w in weights.items():
            assert w == pytest.approx(expected[f], abs=1e-12)
        assert abs(math.fsum(weights.values()) - 1.0) <= 1e-9
    # the F2 and F3 weights differ from F1 (the weights are not degenerate)
    assert len({round(w, 9) for w in next(iter(mix1["marks"].values())).values()}) == 3


def test_write_pool_texts_exact_ids_sorted_write_once(tmp_path: Path) -> None:
    fx = Fixture(tmp_path)
    ids = ["wc:p1a-00003", "wc:p1a-00001", "wc:p1a-00002"]
    path = tmp_path / "pool-texts.jsonl"
    sha = sp.write_pool_texts(ids, fx.pool, fx.labels_slice, path)
    assert sha == _sha(path)
    rows = [json.loads(line) for line in path.read_text().splitlines()]
    assert [r["unit_id"] for r in rows] == sorted(ids)
    assert set(rows[0]) == {"unit_id", "text", "l_tokens", "family"}
    with pytest.raises(FileExistsError):
        sp.write_pool_texts(ids, fx.pool, fx.labels_slice, path)
    # duplicate ids, missing pool rows, unknown l_tokens and non-slice families are refused
    for bad, match in (
        (["wc:p1a-00001", "wc:p1a-00001"], "duplicate"),
        (["wc:nope"], "not in the pool"),
        (["wc:p1a-none"], "l_tokens"),
        (["wc:p1a-other-0"], "family"),
    ):
        with pytest.raises(ValueError, match=match) as err:
            sp.write_pool_texts(bad, fx.pool, fx.labels_slice, tmp_path / "x.jsonl")
        assert "wc:" not in str(err.value)
        assert not (tmp_path / "x.jsonl").exists()


def test_pack_is_write_once(tmp_path: Path, clean) -> None:
    fx = Fixture(tmp_path)
    out = tmp_path / "slices" / "p1a-v1"
    assert _run(fx, out) == 0
    before = {name: (out / name).read_bytes() for name in SIX}
    mtimes = {name: (out / name).stat().st_mtime_ns for name in SIX}
    with pytest.raises(FileExistsError):
        _run(fx, out)
    assert {name: (out / name).read_bytes() for name in SIX} == before
    assert {name: (out / name).stat().st_mtime_ns for name in SIX} == mtimes
    assert sorted(p.name for p in out.parent.iterdir()) == ["p1a-v1"]
    # pack_slice itself refuses an existing directory, even an empty one, and leaves it alone
    empty = tmp_path / "empty"
    empty.mkdir()
    with pytest.raises(FileExistsError):
        sp.pack_slice(
            empty,
            slice_manifest=out / "slice-manifest.json",
            coverage_report=out / "coverage-report.json",
            fixed_length=out / "fixed-length.json",
            mix1_weights=out / "mix1-weights.json",
            p1a_manifest_path=fx.parts_dir / "P1A.json",
            pool_path=fx.pool,
            labels=fx.labels_slice,
        )
    assert empty.is_dir() and not any(empty.iterdir())


def test_pack_removes_directory_when_load_fails(tmp_path: Path, clean) -> None:
    fx = Fixture(tmp_path)
    out = tmp_path / "slices" / "p1a-v1"
    assert _run(fx, out) == 0
    body = json.loads((out / "mix1-weights.json").read_text())
    body["bindings"]["slice_manifest_sha256"] = "0" * 64
    tampered = tmp_path / "mix1-tampered.json"
    tampered.write_text(json.dumps(body))
    target = tmp_path / "broken"
    with pytest.raises(ValueError, match="slice_manifest_sha256"):
        sp.pack_slice(
            target,
            slice_manifest=out / "slice-manifest.json",
            coverage_report=out / "coverage-report.json",
            fixed_length=out / "fixed-length.json",
            mix1_weights=tampered,
            p1a_manifest_path=fx.parts_dir / "P1A.json",
            pool_path=fx.pool,
            labels=fx.labels_slice,
        )
    assert not target.exists()


def test_pack_final_rows_present_but_not_printed(tmp_path: Path, clean, capsys) -> None:
    fx = Fixture(tmp_path)
    out = tmp_path / "slices" / "p1a-v1"
    assert _run(fx, out) == 0
    captured = capsys.readouterr()
    printed = captured.out + captured.err
    cells = load_slice_assets(out).cells()
    final_ids = sorted(u for (f, t, s), ids in cells.items() if s == "FINAL" for u in ids)
    texts = {json.loads(line)["unit_id"]: json.loads(line)["text"] for line in (out / "pool-texts.jsonl").read_text().splitlines()}
    assert final_ids and all(u in texts for u in final_ids)  # served
    for uid in final_ids:
        assert uid not in printed
        assert texts[uid] not in printed
    # no prompt id or text of any split is printed; FINAL appears as a count
    assert "wc:" not in printed
    assert f"FINAL {len(final_ids)}" in printed


def test_vault_ids_never_printed_or_written(tmp_path: Path, clean, capsys) -> None:
    fx = Fixture(tmp_path)
    out = tmp_path / "slices" / "p1a-v1"
    assert _run(fx, out) == 0
    captured = capsys.readouterr()
    blobs = [captured.out, captured.err] + [(out / n).read_text() for n in SIX]
    for uid in fx.vault_ids:
        assert all(uid not in blob for blob in blobs)
    assert all("zzsecret" not in blob for blob in blobs)
    # errors about vault rows carry counts only: a vault id in the slice-side labels file
    labels = dict(fx.labels_slice)
    labels[fx.vault_ids[0]] = "F4"
    bad = tmp_path / "labels-bad.json"
    write_labels(labels, bad)
    argv = fx.argv(tmp_path / "out2")
    argv[argv.index("--labels") + 1] = str(bad)
    with pytest.raises(ValueError, match="1 vault") as err:
        sp.main(argv, count_tokens=fake_count, fixed_length_options=FIXED_OPTIONS)
    assert "zzsecret" not in str(err.value)
    # ... and a slice-side id in the vault labels file
    vlabels = dict(fx.labels_vault)
    vlabels["wc:open-0"] = "F2"
    badv = tmp_path / "labels-badv.json"
    write_labels(vlabels, badv)
    argv = fx.argv(tmp_path / "out3")
    argv[argv.index("--labels-vault") + 1] = str(badv)
    with pytest.raises(ValueError, match="1 non-vault") as err:
        sp.main(argv, count_tokens=fake_count, fixed_length_options=FIXED_OPTIONS)
    assert "zzsecret" not in str(err.value) and "wc:" not in str(err.value)
    captured = capsys.readouterr()
    assert "zzsecret" not in captured.out + captured.err
    assert not (tmp_path / "out2").exists() and not (tmp_path / "out3").exists()


def test_cli_refuses_dirty_tree_and_trigger(tmp_path: Path, monkeypatch, capsys) -> None:
    fx = Fixture(tmp_path, big_unit=True)
    out = tmp_path / "slices" / "p1a-v1"
    monkeypatch.setattr(sp, "code_state", _state(dirty=[" M analysis/workload/x.py"]))
    with pytest.raises(RuntimeError, match="dirty"):
        _run(fx, out)
    assert not out.exists()
    # --allow-dirty passes the tree check; the effective-n trigger then aborts
    assert _run(fx, out, "--allow-dirty") == 2
    err = capsys.readouterr().err
    assert "F1|64|TRAIN" in err and "largest_unit_share" in err
    assert "wc:" not in err
    assert not out.exists()
    assert not out.parent.exists()  # nothing (not even a staging directory) was created
    # a trigger record that does not exist is refused
    missing = tmp_path / "missing-record.md"
    assert _run(fx, out, "--allow-dirty", "--trigger-record", str(missing)) == 2
    assert "is not an existing file" in capsys.readouterr().err
    assert not out.exists()
    # an existing record lets the run proceed and is bound in the manifest
    record = tmp_path / "2026-11-12-effective-n-record.md"
    record.write_text("signed Category B record (synthetic)\n")
    monkeypatch.setattr(sp, "code_state", _state())
    assert _run(fx, out, "--trigger-record", str(record)) == 0
    manifest = json.loads((out / "slice-manifest.json").read_text())
    assert manifest["effective_n_trigger_record"] == {"path": str(record), "sha256": _sha(record)}
    assert ["F1", 64, "TRAIN"] in json.loads((out / "coverage-report.json").read_text())[
        "effective_n_trigger"
    ]["cells_over"]


def test_cli_requires_a_counter(tmp_path: Path, clean) -> None:
    fx = Fixture(tmp_path)
    out = tmp_path / "out"
    with pytest.raises(ValueError, match="count-tokens-snapshot"):
        sp.main(fx.argv(out), fixed_length_options=FIXED_OPTIONS)
    assert not out.exists()
