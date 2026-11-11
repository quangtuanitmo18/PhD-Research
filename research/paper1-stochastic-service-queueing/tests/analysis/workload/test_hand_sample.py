"""Hand-label sample tool (research plan Task 7): blind CSV for the researcher, sealed key,
kappa report. Synthetic data only."""

from __future__ import annotations

import csv
import hashlib
import json
from pathlib import Path

import pytest

from analysis.workload.labelling.hand_sample import (
    CSV_COLUMNS,
    HAND_SAMPLE_SCHEMA,
    KAPPA_REPORT_SCHEMA,
    KAPPA_THRESHOLD,
    blind_key,
    build_hand_sample,
    check_rows_against_key,
    kappa_report,
    load_texts,
    main,
    read_filled_rows,
    read_filled_sample,
    write_hand_sample,
    write_kappa_report,
)
from analysis.workload.labelling.labeller import FAMILIES, write_labels
from analysis.workload.labelling.reliability import KAPPA_SEED, draw_hand_sample
from analysis.workload.partition import PARTITION_SCHEMA, PARTITION_SEED, POOL_MANIFEST_SCHEMA


def _fixture(n_per_family: int = 20) -> tuple[dict[str, str], dict[str, str], dict[str, str]]:
    """labels, unit_partition, texts over P1A, OPEN and one vault."""
    labels: dict[str, str] = {}
    partition: dict[str, str] = {}
    texts: dict[str, str] = {}
    for fi, family in enumerate(FAMILIES):
        for i in range(n_per_family):
            for part in ("P1A", "OPEN", "VAULT-B"):
                uid = f"wc:{part.lower()}-{fi}-{i}"
                labels[uid] = family
                partition[uid] = part
                texts[uid] = f'text of {uid}\nwith a second line, "quotes" and a, comma'
    return labels, partition, texts


def test_rows_are_blind_and_in_blind_hash_order() -> None:
    labels, partition, texts = _fixture()
    rows = build_hand_sample(labels, partition, texts, n=30, seed=KAPPA_SEED)
    assert len(rows) == 30
    assert [r["sample_index"] for r in rows] == list(range(1, 31))
    assert all(set(r) == set(CSV_COLUMNS) for r in rows)
    assert all(r["hand_label"] == "" and r["note"] == "" for r in rows)
    ids = [r["unit_id"] for r in rows]
    assert ids == sorted(ids, key=lambda u: (blind_key(KAPPA_SEED, u), u))
    # the blind key is not the stratum key, so rows are not grouped by predicted family
    assert set(ids) == set(draw_hand_sample(labels, partition, n=30, seed=KAPPA_SEED))
    families_in_order = [labels[u] for u in ids]
    assert families_in_order != sorted(families_in_order, key=FAMILIES.index)
    assert all(r["text"] == texts[r["unit_id"]] for r in rows)
    assert all(partition[u] in ("P1A", "OPEN") for u in ids)


def test_blind_key_is_sha256_of_seed_blind_unit() -> None:
    expected = hashlib.sha256(b"seed\x00blind\x00wc:1").hexdigest()
    assert blind_key("seed", "wc:1") == expected


def test_build_requires_text_for_every_sampled_unit() -> None:
    labels, partition, texts = _fixture()
    sampled = draw_hand_sample(labels, partition, n=30, seed=KAPPA_SEED)
    del texts[sampled[0]]
    with pytest.raises(ValueError, match="1 sampled unit"):
        build_hand_sample(labels, partition, texts, n=30, seed=KAPPA_SEED)


def test_write_hand_sample_writes_csv_and_sealed_key_once(tmp_path: Path) -> None:
    labels, partition, texts = _fixture()
    rows = build_hand_sample(labels, partition, texts, n=30, seed=KAPPA_SEED)
    bindings = {"labels_sha256": "a" * 64, "pool_manifest_sha256": "b" * 64}
    shas = write_hand_sample(rows, labels, tmp_path, seed=KAPPA_SEED, bindings=bindings)
    assert set(shas) == {"hand-sample-300.csv", "hand-sample-300-key.json"}
    csv_path = tmp_path / "hand-sample-300.csv"
    assert shas["hand-sample-300.csv"] == hashlib.sha256(csv_path.read_bytes()).hexdigest()
    with csv_path.open(newline="", encoding="utf-8") as fh:
        read = list(csv.DictReader(fh))
    assert [tuple(read[0])] == [CSV_COLUMNS]
    assert [r["unit_id"] for r in read] == [r["unit_id"] for r in rows]
    assert read[0]["text"] == rows[0]["text"]  # newlines, quotes and commas survive
    assert "F" not in "".join(r["hand_label"] for r in read)
    key = json.loads((tmp_path / "hand-sample-300-key.json").read_text())
    assert key["schema_version"] == HAND_SAMPLE_SCHEMA
    assert key["seed"] == KAPPA_SEED
    assert key["n"] == 30
    assert key["predicted"] == {r["unit_id"]: labels[r["unit_id"]] for r in rows}
    assert key["csv_sha256"] == shas["hand-sample-300.csv"]
    assert key["bindings"] == bindings
    assert key["predicted_counts"] == {
        f: sum(1 for r in rows if labels[r["unit_id"]] == f) for f in FAMILIES
    }
    assert key["requested_n"] == 30
    assert key["rows"] == [
        [r["sample_index"], r["unit_id"], hashlib.sha256(r["text"].encode()).hexdigest()]
        for r in rows
    ]
    with pytest.raises(FileExistsError):
        write_hand_sample(rows, labels, tmp_path, seed=KAPPA_SEED, bindings=bindings)


def test_write_hand_sample_refuses_orphan_csv_and_extra_key_clash(tmp_path: Path) -> None:
    labels, partition, texts = _fixture()
    rows = build_hand_sample(labels, partition, texts, n=12, seed=KAPPA_SEED)
    (tmp_path / "hand-sample-300-key.json").write_text("{}")
    with pytest.raises(FileExistsError):
        write_hand_sample(rows, labels, tmp_path, seed=KAPPA_SEED, bindings={})
    assert not (tmp_path / "hand-sample-300.csv").exists()
    with pytest.raises(ValueError, match="collide"):
        write_hand_sample(
            rows, labels, tmp_path / "b", seed=KAPPA_SEED, bindings={}, extra={"predicted": {}}
        )
    assert not (tmp_path / "b" / "hand-sample-300.csv").exists()
    with pytest.raises(ValueError, match="collide"):
        write_hand_sample(
            rows, labels, tmp_path / "c", seed=KAPPA_SEED, bindings={}, extra={"csv_sha256": "x"}
        )


def test_read_filled_sample_tolerates_bom(tmp_path: Path) -> None:
    labels, partition, texts = _fixture()
    rows = build_hand_sample(labels, partition, texts, n=6, seed=KAPPA_SEED)
    path = _write_filled(tmp_path, rows, lambda r: "F2")
    path.write_bytes(b"\xef\xbb\xbf" + path.read_bytes())
    assert set(read_filled_sample(path).values()) == {"F2"}


def test_check_rows_against_key_detects_reorder_and_text_edit(tmp_path: Path) -> None:
    labels, partition, texts = _fixture()
    rows = build_hand_sample(labels, partition, texts, n=6, seed=KAPPA_SEED)
    shas = write_hand_sample(rows, labels, tmp_path, seed=KAPPA_SEED, bindings={})
    key = json.loads((tmp_path / "hand-sample-300-key.json").read_text())
    assert key["csv_sha256"] == shas["hand-sample-300.csv"]
    filled = read_filled_rows(_write_filled(tmp_path, rows, lambda r: "F1"))
    check_rows_against_key(filled, key)
    swapped = [filled[1], filled[0], *filled[2:]]
    with pytest.raises(ValueError, match=r"sample_index \[1, 2\]"):
        check_rows_against_key(swapped, key)
    edited = [dict(filled[0], text=filled[0]["text"] + "!"), *filled[1:]]
    with pytest.raises(ValueError, match=r"sample_index \[1\]"):
        check_rows_against_key(edited, key)
    with pytest.raises(ValueError, match="5 rows, key has 6"):
        check_rows_against_key(filled[:5], key)
    check_rows_against_key(edited, key, skip_text=True)
    with pytest.raises(ValueError, match=r"sample_index \[1, 2\]"):
        check_rows_against_key(swapped, key, skip_text=True)


def _write_filled(tmp_path: Path, rows: list[dict[str, str]], fill) -> Path:
    path = tmp_path / "filled.csv"
    with path.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=CSV_COLUMNS)
        w.writeheader()
        for r in rows:
            w.writerow({**r, "hand_label": fill(r)})
    return path


def test_read_filled_sample_normalizes_and_validates(tmp_path: Path) -> None:
    labels, partition, texts = _fixture()
    rows = build_hand_sample(labels, partition, texts, n=12, seed=KAPPA_SEED)
    path = _write_filled(tmp_path, rows, lambda r: " f3 " if r["sample_index"] == 1 else "OTHER.")
    hand = read_filled_sample(path)
    assert hand[rows[0]["unit_id"]] == "F3"
    assert set(hand.values()) == {"F3", "OTHER"}
    assert list(hand) == [r["unit_id"] for r in rows]


def test_read_filled_sample_reports_missing_and_bad_rows_by_index(tmp_path: Path) -> None:
    labels, partition, texts = _fixture()
    rows = build_hand_sample(labels, partition, texts, n=12, seed=KAPPA_SEED)
    path = _write_filled(tmp_path, rows, lambda r: {2: "", 5: "F9"}.get(r["sample_index"], "F1"))
    with pytest.raises(
        ValueError, match=r"empty hand_label at sample_index \[2\].*not a family.*\[5\]"
    ):
        read_filled_sample(path)


def test_read_filled_sample_rejects_wrong_columns(tmp_path: Path) -> None:
    path = tmp_path / "x.csv"
    path.write_text("unit_id,hand_label\nwc:1,F1\n", encoding="utf-8")
    with pytest.raises(ValueError, match="columns"):
        read_filled_sample(path)


def _key(labels: dict[str, str], rows: list[dict[str, str]]) -> dict:
    return {
        "schema_version": HAND_SAMPLE_SCHEMA,
        "seed": KAPPA_SEED,
        "n": len(rows),
        "predicted": {r["unit_id"]: labels[r["unit_id"]] for r in rows},
        "csv_sha256": "c" * 64,
        "bindings": {"labels_sha256": "a" * 64},
    }


def test_kappa_report_contents() -> None:
    labels, partition, texts = _fixture()
    rows = build_hand_sample(labels, partition, texts, n=30, seed=KAPPA_SEED)
    key = _key(labels, rows)
    hand = dict(key["predicted"])
    flipped = rows[0]["unit_id"]
    hand[flipped] = "F1" if hand[flipped] != "F1" else "F2"
    report = kappa_report(hand, key)
    assert report["schema_version"] == KAPPA_REPORT_SCHEMA
    assert report["n"] == 30
    assert report["threshold"] == KAPPA_THRESHOLD == 0.70
    assert 0.9 < report["kappa"] < 1.0
    assert report["h2_supported"] is True
    assert report["agreement"] == 29 / 30
    assert set(report["per_family"]) == set(FAMILIES)
    assert report["confusion"][hand[flipped]][key["predicted"][flipped]] == 1
    assert sum(sum(row.values()) for row in report["confusion"].values()) == 30
    assert report["hand_counts"][hand[flipped]] == report["predicted_counts"][hand[flipped]] + 1
    assert report["csv_sha256"] == "c" * 64
    assert report["bindings"] == key["bindings"]
    assert report["seed"] == KAPPA_SEED


def test_kappa_report_below_threshold_not_supported() -> None:
    labels, partition, texts = _fixture()
    rows = build_hand_sample(labels, partition, texts, n=30, seed=KAPPA_SEED)
    key = _key(labels, rows)
    hand = {u: "F1" for u in key["predicted"]}
    report = kappa_report(hand, key)
    assert report["kappa"] < KAPPA_THRESHOLD
    assert report["h2_supported"] is False


def test_kappa_report_requires_identical_unit_sets() -> None:
    labels, partition, texts = _fixture()
    rows = build_hand_sample(labels, partition, texts, n=12, seed=KAPPA_SEED)
    key = _key(labels, rows)
    hand = dict(key["predicted"])
    hand.pop(rows[0]["unit_id"])
    with pytest.raises(ValueError, match="1 unit.*key.*not.*hand"):
        kappa_report(hand, key)
    hand = {**key["predicted"], "wc:extra": "F1"}
    with pytest.raises(ValueError, match="1 unit.*hand.*not.*key"):
        kappa_report(hand, key)


def test_kappa_report_rejects_wrong_key_schema() -> None:
    with pytest.raises(ValueError, match="schema_version"):
        kappa_report({}, {"schema_version": "x", "predicted": {}})


def test_write_kappa_report_is_write_once_canonical(tmp_path: Path) -> None:
    report = {"schema_version": KAPPA_REPORT_SCHEMA, "kappa": 0.5, "n": 1}
    path = tmp_path / "kappa-report.json"
    sha = write_kappa_report(report, path)
    assert sha == hashlib.sha256(path.read_bytes()).hexdigest()
    assert json.loads(path.read_text()) == report
    with pytest.raises(FileExistsError):
        write_kappa_report(report, path)


def _write_pool(tmp_path: Path, texts: dict[str, str]) -> Path:
    pa = pytest.importorskip("pyarrow")
    pq = pytest.importorskip("pyarrow.parquet")
    table = pa.table(
        {"unit_id": list(texts), "text": list(texts.values()), "l_tokens": [1] * len(texts)}
    )
    path = tmp_path / "pool.parquet"
    pq.write_table(table, path)
    return path


def test_load_texts_reads_only_requested_units(tmp_path: Path) -> None:
    _, _, texts = _fixture(2)
    pool = _write_pool(tmp_path, texts)
    wanted = [u for u in texts if "vault" not in u][:5]
    got = load_texts(pool, wanted)
    assert got == {u: texts[u] for u in wanted}
    with pytest.raises(ValueError, match="2 requested unit"):
        load_texts(pool, [*wanted, "wc:missing-1", "wc:missing-2"])


def _partitions_dir(tmp_path: Path, partition: dict[str, str]) -> Path:
    d = tmp_path / "partitions"
    d.mkdir()
    for name in ("P1A", "OPEN", "VAULT-B", "VAULT-P2", "VAULT-P3"):
        ids = sorted(u for u, p in partition.items() if p == name)
        (d / f"{name}.json").write_text(
            json.dumps({"schema_version": PARTITION_SCHEMA, "partition": name, "unit_ids": ids})
        )
    shas = {
        f"{n}.json": hashlib.sha256((d / f"{n}.json").read_bytes()).hexdigest()
        for n in ("P1A", "OPEN", "VAULT-B", "VAULT-P2", "VAULT-P3")
    }
    (d / "pool-manifest.json").write_text(
        json.dumps(
            {
                "schema_version": POOL_MANIFEST_SCHEMA,
                "seed": PARTITION_SEED,
                "partition_sha256": shas,
            }
        )
    )
    return d


def test_cli_draw_then_score(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    labels, partition, texts = _fixture()
    pool = _write_pool(tmp_path, texts)
    parts = _partitions_dir(tmp_path, partition)
    labels_path = tmp_path / "labels.json"
    labels_sha = write_labels(labels, labels_path)
    out = tmp_path / "labels-out"
    monkeypatch.setattr(
        "analysis.workload.labelling.hand_sample.code_state",
        lambda repo_root, paths=("analysis/workload",): {"commit": "deadbeef", "dirty": []},
    )
    rc = main(
        [
            "draw",
            "--labels",
            str(labels_path),
            "--pool",
            str(pool),
            "--partitions-dir",
            str(parts),
            "--out-dir",
            str(out),
            "--n",
            "30",
            "--repo-root",
            str(tmp_path),
        ]
    )
    assert rc == 0
    key = json.loads((out / "hand-sample-300-key.json").read_text())
    assert key["bindings"]["labels_sha256"] == labels_sha
    assert (
        key["bindings"]["pool_manifest_sha256"]
        == hashlib.sha256((parts / "pool-manifest.json").read_bytes()).hexdigest()
    )
    assert key["code_state"] == {"commit": "deadbeef", "dirty": []}
    assert all(partition[u] in ("P1A", "OPEN") for u in key["predicted"])
    # fill the CSV with the key's labels (perfect agreement) and score
    rows = []
    with (out / "hand-sample-300.csv").open(newline="", encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    filled = _write_filled(tmp_path, rows, lambda r: key["predicted"][r["unit_id"]])
    key_path = out / "hand-sample-300-key.json"
    rc = main(
        [
            "score",
            "--csv",
            str(filled),
            "--key",
            str(key_path),
            "--out",
            str(out / "kappa-report.json"),
            "--repo-root",
            str(tmp_path),
        ]
    )
    assert rc == 0
    report = json.loads((out / "kappa-report.json").read_text())
    assert report["kappa"] == 1.0 and report["h2_supported"] is True
    assert report["n"] == 30
    assert report["filled_csv_sha256"] == hashlib.sha256(filled.read_bytes()).hexdigest()
    assert report["key_sha256"] == hashlib.sha256(key_path.read_bytes()).hexdigest()
    clean = {"commit": "deadbeef", "dirty": []}
    assert report["code_state"] == {"score": clean, "draw": clean}
    reordered = _write_filled(
        tmp_path, [rows[1], rows[0], *rows[2:]], lambda r: key["predicted"][r["unit_id"]]
    )
    with pytest.raises(ValueError, match="rows changed"):
        main(
            [
                "score",
                "--csv",
                str(reordered),
                "--key",
                str(key_path),
                "--out",
                str(out / "kappa-report-2.json"),
                "--repo-root",
                str(tmp_path),
            ]
        )
    # spreadsheet rewrite of a text: refused, then recoverable with the explicit flag
    rewritten = _write_filled(
        tmp_path,
        [dict(rows[0], text=rows[0]["text"].strip() + " "), *rows[1:]],
        lambda r: key["predicted"][r["unit_id"]],
    )
    base = ["score", "--csv", str(rewritten), "--key", str(key_path), "--repo-root", str(tmp_path)]
    with pytest.raises(ValueError, match="rows changed"):
        main([*base, "--out", str(out / "kappa-report-3.json")])
    assert main([*base, "--allow-text-mismatch", "--out", str(out / "kappa-report-3.json")]) == 0
    assert json.loads((out / "kappa-report-3.json").read_text())["text_check"] == "SKIPPED"
    assert report["text_check"] == "PASSED"


def test_cli_draw_refuses_dirty_tree(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    labels, partition, texts = _fixture()
    pool = _write_pool(tmp_path, texts)
    parts = _partitions_dir(tmp_path, partition)
    labels_path = tmp_path / "labels.json"
    write_labels(labels, labels_path)
    monkeypatch.setattr(
        "analysis.workload.labelling.hand_sample.code_state",
        lambda repo_root, paths=("analysis/workload",): {
            "commit": "deadbeef",
            "dirty": [" M analysis/workload/x.py"],
        },
    )
    args = [
        "draw",
        "--labels",
        str(labels_path),
        "--pool",
        str(pool),
        "--partitions-dir",
        str(parts),
        "--out-dir",
        str(tmp_path / "o"),
        "--repo-root",
        str(tmp_path),
    ]
    with pytest.raises(RuntimeError, match="dirty"):
        main(args)
    assert not (tmp_path / "o").exists()
    assert main([*args, "--allow-dirty"]) == 0
