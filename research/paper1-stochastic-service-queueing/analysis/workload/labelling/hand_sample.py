"""Hand-label sample tool for the label-reliability gate (research plan Task 7, H2).

``draw`` writes a CSV the researcher fills in blind: the rows are the seeded stratified sample of
``draw_hand_sample`` (P1A and OPEN only, never a vault) in a *blind* order keyed by
``sha256(seed NUL "blind" NUL unit_id)``, so the order carries no information about the predicted
family. The predicted labels of the sampled units go to a separate sealed key file that the
researcher does not open before filling the CSV. ``score`` joins the filled CSV with the key and
writes the kappa report (H2: Cohen's kappa >= 0.70).

Both outputs are write-once and bound to the labels file, the pool manifest and the code state.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any, Final

from analysis.workload.labelling.labeller import (
    _TRAILING,
    FAMILIES,
    PARTITION_NAMES,
    read_labels,
)
from analysis.workload.labelling.reliability import (
    HAND_SAMPLE_N,
    KAPPA_SEED,
    cohen_kappa,
    draw_hand_sample,
    per_family_precision_recall,
)
from analysis.workload.partition import POOL_MANIFEST_NAME, _canonical, load_partition_ids
from analysis.workload.provenance import code_state, sha256_file
from paper1.nvidia_raw_evidence import write_once

HAND_SAMPLE_SCHEMA: Final = "p1a-hand-sample-v1"
KAPPA_REPORT_SCHEMA: Final = "p1a-kappa-report-v1"
KAPPA_THRESHOLD: Final = 0.70
CSV_COLUMNS: Final = ("sample_index", "unit_id", "text", "hand_label", "note")
CSV_NAME: Final = "hand-sample-300.csv"
GUIDANCE: Final = (
    "Fill only 'hand_label' (and optionally 'note'). Keep 'text' untouched: spreadsheet software "
    "may rewrite it (formulas, dates, trimmed whitespace) and 'score' then refuses the file. "
    "Prefer a plain-text/CSV editor; if a spreadsheet was used and 'score' reports changed rows, "
    "re-run 'score --allow-text-mismatch' (rows are then matched by sample_index and unit_id "
    "only, and the report records text_check='SKIPPED')."
)
KEY_NAME: Final = "hand-sample-300-key.json"


def blind_key(seed: str, unit_id: str) -> str:
    return hashlib.sha256(f"{seed}\x00blind\x00{unit_id}".encode()).hexdigest()


def build_hand_sample(
    labels: Mapping[str, str],
    unit_partition: Mapping[str, str],
    texts: Mapping[str, str],
    n: int = HAND_SAMPLE_N,
    seed: str = KAPPA_SEED,
) -> list[dict[str, Any]]:
    """Rows of the blind CSV: the stratified sample in blind-hash order, labels left empty.

    ``texts`` must contain every sampled unit (``ValueError`` otherwise; the sampled units are
    P1A / OPEN, so their ids may be named).
    """
    sampled = draw_hand_sample(labels, unit_partition, n=n, seed=seed)
    missing = [u for u in sampled if u not in texts]
    if missing:
        raise ValueError(
            f"{len(missing)} sampled unit{'s have' if len(missing) != 1 else ' has'} no text, "
            f"e.g. {missing[:5]}"
        )
    ordered = sorted(sampled, key=lambda u: (blind_key(seed, u), u))
    return [
        {"sample_index": i, "unit_id": u, "text": texts[u], "hand_label": "", "note": ""}
        for i, u in enumerate(ordered, start=1)
    ]


def _csv_bytes(rows: Sequence[Mapping[str, Any]]) -> bytes:
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=CSV_COLUMNS, lineterminator="\n")
    writer.writeheader()
    for row in rows:
        writer.writerow({c: row[c] for c in CSV_COLUMNS})
    return buf.getvalue().encode("utf-8")


def write_hand_sample(
    rows: Sequence[Mapping[str, Any]],
    labels: Mapping[str, str],
    out_dir: Path,
    *,
    seed: str,
    bindings: Mapping[str, str],
    extra: Mapping[str, Any] | None = None,
    requested_n: int | None = None,
) -> dict[str, str]:
    """Write the blind CSV and the sealed key (predicted labels of the sampled units) once.

    Returns ``{filename: sha256}``. The key records the blank CSV's SHA-256 and, per row,
    ``[sample_index, unit_id, sha256(text)]``; ``score`` checks the filled CSV against that list,
    so a reordered, dropped or text-edited row is detected (the hand labels are the researcher's
    input and are not covered).
    """
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    for name in (CSV_NAME, KEY_NAME):
        if (out_dir / name).exists():
            raise FileExistsError(f"{out_dir / name} exists; outputs are write-once")
    predicted = {row["unit_id"]: labels[row["unit_id"]] for row in rows}
    key: dict[str, Any] = {
        "schema_version": HAND_SAMPLE_SCHEMA,
        "seed": seed,
        "n": len(rows),
        "requested_n": requested_n if requested_n is not None else len(rows),
        "bindings": dict(bindings),
        "predicted": predicted,
        "predicted_counts": {f: sum(1 for v in predicted.values() if v == f) for f in FAMILIES},
        "rows": [[row["sample_index"], row["unit_id"], _sha_text(row["text"])] for row in rows],
    }
    if extra:
        clash = sorted(set(extra) & (set(key) | {"csv_sha256"}))
        if clash:
            raise ValueError(f"extra keys collide with the key file: {clash}")
        key.update(extra)
    csv_sha = write_once(out_dir / CSV_NAME, _csv_bytes(rows))
    key["csv_sha256"] = csv_sha
    key_sha = write_once(out_dir / KEY_NAME, _canonical(key))
    return {CSV_NAME: csv_sha, KEY_NAME: key_sha}


def _sha_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def read_filled_rows(csv_path: Path) -> list[dict[str, str]]:
    """Rows of the filled CSV (a UTF-8 BOM from spreadsheet software is tolerated)."""
    with Path(csv_path).open(newline="", encoding="utf-8-sig") as fh:
        reader = csv.DictReader(fh)
        if tuple(reader.fieldnames or ()) != CSV_COLUMNS:
            raise ValueError(
                f"unexpected columns {reader.fieldnames}; expected {list(CSV_COLUMNS)}"
            )
        return list(reader)


def check_rows_against_key(
    rows: Sequence[Mapping[str, str]], key: Mapping[str, Any], *, skip_text: bool = False
) -> None:
    """The filled CSV must carry the key's rows in order with unchanged unit ids and texts
    (``skip_text`` drops the text-digest comparison: recovery after a spreadsheet rewrite)."""
    expected = key.get("rows")
    if expected is None:
        raise ValueError("key has no 'rows' digest list")
    actual = [[int(r["sample_index"]), r["unit_id"], _sha_text(r["text"])] for r in rows]
    if len(actual) != len(expected):
        raise ValueError(f"filled CSV has {len(actual)} rows, key has {len(expected)}")
    width = 2 if skip_text else 3
    bad = [e[0] for e, a in zip(expected, actual, strict=True) if e[:width] != a[:width]]
    if bad:
        raise ValueError(f"rows changed (order, unit_id or text) at sample_index {bad[:10]}")


def read_filled_sample(csv_path: Path) -> dict[str, str]:
    """unit_id -> hand label from the filled CSV, in file order.

    Labels are stripped, upper-cased and tolerate trailing ``.``/``:``; an empty or non-family
    value raises ``ValueError`` naming the offending ``sample_index`` values.
    """
    rows = read_filled_rows(csv_path)
    hand: dict[str, str] = {}
    empty: list[str] = []
    bad: list[str] = []
    for row in rows:
        idx = (
            int(row["sample_index"]) if str(row["sample_index"]).isdigit() else row["sample_index"]
        )
        raw = (row["hand_label"] or "").strip().upper().rstrip(_TRAILING)
        if not raw:
            empty.append(idx)
        elif raw not in FAMILIES:
            bad.append(idx)
        hand[row["unit_id"]] = raw
    problems = []
    if empty:
        problems.append(f"empty hand_label at sample_index {empty}")
    if bad:
        problems.append(f"hand_label not a family at sample_index {bad}")
    if problems:
        raise ValueError("; ".join(problems))
    if len(hand) != len(rows):
        raise ValueError("duplicate unit_id in the filled CSV")
    return hand


def kappa_report(
    hand: Mapping[str, str], key: Mapping[str, Any], threshold: float = KAPPA_THRESHOLD
) -> dict[str, Any]:
    """Cohen's kappa, agreement, per-family precision/recall and the confusion matrix of hand
    (gold) labels against the key's predicted labels. Unit sets must be identical."""
    if key.get("schema_version") != HAND_SAMPLE_SCHEMA:
        raise ValueError(f"key schema_version is not {HAND_SAMPLE_SCHEMA!r}")
    predicted: Mapping[str, str] = key["predicted"]
    only_key = sorted(set(predicted) - set(hand))
    only_hand = sorted(set(hand) - set(predicted))
    if only_key or only_hand:
        parts = []
        if only_key:
            parts.append(
                f"{len(only_key)} unit(s) in the key but not in the hand labels, e.g. {only_key[:5]}"
            )
        if only_hand:
            parts.append(
                f"{len(only_hand)} unit(s) in the hand labels but not in the key, e.g. {only_hand[:5]}"
            )
        raise ValueError("; ".join(parts))
    units = sorted(predicted)
    gold = [hand[u] for u in units]
    pred = [predicted[u] for u in units]
    kappa = cohen_kappa(gold, pred)
    confusion = {g: dict.fromkeys(FAMILIES, 0) for g in FAMILIES}
    for g, p in zip(gold, pred, strict=True):
        confusion[g][p] += 1
    return {
        "schema_version": KAPPA_REPORT_SCHEMA,
        "seed": key.get("seed"),
        "n": len(units),
        "kappa": kappa,
        "threshold": threshold,
        "h2_supported": kappa >= threshold,
        "agreement": sum(1 for g, p in zip(gold, pred, strict=True) if g == p) / len(units),
        "per_family": per_family_precision_recall(gold, pred),
        "confusion": confusion,
        "hand_counts": {f: gold.count(f) for f in FAMILIES},
        "predicted_counts": {f: pred.count(f) for f in FAMILIES},
        "csv_sha256": key.get("csv_sha256"),
        "bindings": dict(key.get("bindings", {})),
    }


def write_kappa_report(report: Mapping[str, Any], path: Path) -> str:
    return write_once(Path(path), _canonical(dict(report)))


def load_texts(pool_path: Path, unit_ids: Iterable[str]) -> dict[str, str]:
    """Prompt texts of exactly ``unit_ids`` from the pool parquet.

    The parquet is read with a row filter on ``unit_id`` (``recall_check`` pattern), so the returned
    table holds only the requested rows; pyarrow may still scan row groups that contain other
    partitions' rows, so this is row-level, not byte-level, avoidance of vault text. A requested id
    absent from the pool raises ``ValueError``.
    """
    import pyarrow.parquet as pq

    wanted = sorted(set(unit_ids))
    table = pq.read_table(
        Path(pool_path), columns=["unit_id", "text"], filters=[("unit_id", "in", wanted)]
    )
    texts = dict(zip(table["unit_id"].to_pylist(), table["text"].to_pylist(), strict=True))
    missing = [u for u in wanted if u not in texts]
    if missing:
        raise ValueError(
            f"{len(missing)} requested unit{'s are' if len(missing) != 1 else ' is'} not in the "
            f"pool, e.g. {missing[:5]}"
        )
    return texts


def _unit_partition(partitions_dir: Path) -> dict[str, str]:
    mapping: dict[str, str] = {}
    for name in PARTITION_NAMES:
        for unit_id in load_partition_ids(partitions_dir, name):
            mapping[unit_id] = name
    return mapping


def _draw(args: argparse.Namespace) -> int:
    state = code_state(Path(args.repo_root))
    if state["dirty"] and not args.allow_dirty:
        raise RuntimeError(
            f"analysis/workload is dirty ({len(state['dirty'])} path(s)); commit first or pass "
            "--allow-dirty"
        )
    labels = read_labels(Path(args.labels))
    unit_partition = _unit_partition(Path(args.partitions_dir))
    sampled = draw_hand_sample(labels, unit_partition, n=args.n, seed=args.seed)
    texts = load_texts(Path(args.pool), sampled)
    rows = build_hand_sample(labels, unit_partition, texts, n=args.n, seed=args.seed)
    bindings = {
        "labels_sha256": sha256_file(Path(args.labels)),
        "pool_manifest_sha256": sha256_file(Path(args.partitions_dir) / POOL_MANIFEST_NAME),
        "pool_sha256": sha256_file(Path(args.pool)),
    }
    shas = write_hand_sample(
        rows,
        labels,
        Path(args.out_dir),
        seed=args.seed,
        bindings=bindings,
        extra={"code_state": state},
        requested_n=args.n,
    )
    for name, sha in shas.items():
        print(f"{sha}  {name}")
    print(f"{len(rows)} rows; fill 'hand_label' without opening {KEY_NAME}")
    print(GUIDANCE)
    return 0


def _score(args: argparse.Namespace) -> int:
    state = code_state(Path(args.repo_root))
    if state["dirty"] and not args.allow_dirty:
        raise RuntimeError(
            f"analysis/workload is dirty ({len(state['dirty'])} path(s)); commit first or pass "
            "--allow-dirty"
        )
    key = json.loads(Path(args.key).read_text(encoding="utf-8"))
    check_rows_against_key(
        read_filled_rows(Path(args.csv)), key, skip_text=args.allow_text_mismatch
    )
    hand = read_filled_sample(Path(args.csv))
    report = kappa_report(hand, key, threshold=args.threshold)
    report["text_check"] = "SKIPPED" if args.allow_text_mismatch else "PASSED"
    report["filled_csv_sha256"] = sha256_file(Path(args.csv))
    report["key_sha256"] = sha256_file(Path(args.key))
    report["code_state"] = {"score": state, "draw": key.get("code_state")}
    sha = write_kappa_report(report, Path(args.out))
    print(f"{sha}  {Path(args.out).name}")
    print(f"kappa={report['kappa']:.4f} n={report['n']} h2_supported={report['h2_supported']}")
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="hand_sample", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    draw = sub.add_parser("draw", help="write the blind CSV and the sealed key")
    draw.add_argument("--labels", required=True, help="labels file written by write_labels")
    draw.add_argument("--pool", required=True, help="pool.parquet")
    draw.add_argument("--partitions-dir", required=True, help="directory with pool-manifest.json")
    draw.add_argument("--out-dir", required=True)
    draw.add_argument("--n", type=int, default=HAND_SAMPLE_N)
    draw.add_argument("--seed", default=KAPPA_SEED)
    draw.add_argument("--repo-root", default=".", help="project root (git) for code_state")
    draw.add_argument("--allow-dirty", action="store_true")
    draw.set_defaults(func=_draw)
    score = sub.add_parser("score", help="kappa report from the filled CSV and the key")
    score.add_argument("--csv", required=True)
    score.add_argument("--key", required=True)
    score.add_argument("--out", required=True)
    score.add_argument("--threshold", type=float, default=KAPPA_THRESHOLD)
    score.add_argument("--repo-root", default=".", help="project root (git) for code_state")
    score.add_argument("--allow-dirty", action="store_true")
    score.add_argument(
        "--allow-text-mismatch",
        action="store_true",
        help="match rows by sample_index and unit_id only (recovery after a spreadsheet rewrite)",
    )
    score.set_defaults(func=_score)
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
