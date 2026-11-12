from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path

import pytest

from analysis.workload.mix1_weights import (
    MIX1_WEIGHTS_SCHEMA,
    family_shares_from_labels,
    read_mix1_weights,
    write_mix1_weights,
)
from analysis.workload.slice_p1a import MIX_MARKS

SHA_LABELS = "a" * 64
SHA_MANIFEST = "b" * 64
BINDINGS = {"labels_sha256": SHA_LABELS, "slice_manifest_sha256": SHA_MANIFEST}
CODE_STATE = {"commit": "0" * 40, "dirty": False}
ALL_KEPT = ("P1A", "VAULT-B", "VAULT-P2", "VAULT-P3", "OPEN")


def _fixture() -> tuple[dict[str, str], dict[str, str]]:
    """Synthetic ids (no real data). Vault ids are recognisable so leaks are detectable."""
    labels: dict[str, str] = {}
    unit_partition: dict[str, str] = {}

    def add(prefix: str, partition: str, families: list[str]) -> None:
        for i, fam in enumerate(families):
            uid = f"{prefix}-{i:03d}"
            labels[uid] = fam
            unit_partition[uid] = partition

    add("slicep", "P1A", ["F1"] * 4 + ["F2"] * 2 + ["OTHER"] * 3)
    add("open", "OPEN", ["F3"] * 2)
    add("secretvb", "VAULT-B", ["F4"] * 1 + ["OTHER"])
    add("secretvp2", "VAULT-P2", ["F5"] * 1)
    add("secretvp3", "VAULT-P3", ["F1"] * 2)
    return labels, unit_partition


def test_shares_exclude_other_and_count_it() -> None:
    labels, unit_partition = _fixture()
    shares, counts = family_shares_from_labels(labels, unit_partition, partitions=ALL_KEPT)
    assert counts == {"F1": 6, "F2": 2, "F3": 2, "F4": 1, "F5": 1, "OTHER": 4}
    assert set(shares) == {"F1", "F2", "F3", "F4", "F5"}
    assert shares["F1"] == pytest.approx(6 / 12)
    assert shares["F4"] == pytest.approx(1 / 12)
    assert math.fsum(shares.values()) == pytest.approx(1.0, abs=1e-12)


def test_shares_refuse_missing_partitions() -> None:
    labels, unit_partition = _fixture()
    p1a_only = {u: f for u, f in labels.items() if unit_partition[u] == "P1A"}
    # A P1A-only labels file cannot stand in for the five kept partitions ...
    with pytest.raises(ValueError, match=r"VAULT-B.*0|no labelled prompt") as err:
        family_shares_from_labels(p1a_only, unit_partition, partitions=ALL_KEPT)
    assert "slicep-" not in str(err.value)
    # ... it is accepted only when the narrower partition set is passed explicitly (OPEN absent too).
    with pytest.raises(ValueError, match="OPEN"):
        family_shares_from_labels(p1a_only, unit_partition, partitions=("P1A", "OPEN"))
    shares, counts = family_shares_from_labels(p1a_only, unit_partition, partitions=("P1A",))
    assert counts == {"F1": 4, "F2": 2, "F3": 0, "F4": 0, "F5": 0, "OTHER": 3}
    assert shares["F1"] == pytest.approx(4 / 6)
    # partitions is keyword-only and required; unknown / duplicate / empty sets are refused.
    with pytest.raises(TypeError):
        family_shares_from_labels(labels, unit_partition)  # type: ignore[call-arg]
    for bad in ((), ("P1A", "P1A"), ("P1A", "NOPE")):
        with pytest.raises(ValueError):
            family_shares_from_labels(labels, unit_partition, partitions=bad)


def test_shares_ignore_labels_outside_requested_partitions() -> None:
    labels, unit_partition = _fixture()
    _, counts = family_shares_from_labels(labels, unit_partition, partitions=("P1A", "OPEN"))
    assert counts == {"F1": 4, "F2": 2, "F3": 2, "F4": 0, "F5": 0, "OTHER": 3}


def test_shares_refuse_zero_family_total() -> None:
    labels = {"p1a-000": "OTHER"}
    with pytest.raises(ValueError, match="F1..F5"):
        family_shares_from_labels(labels, {"p1a-000": "P1A"}, partitions=("P1A",))


def _write(tmp_path: Path, *, empty=(), name: str = "mix1-weights.json") -> tuple[Path, str]:
    labels, unit_partition = _fixture()
    shares, counts = family_shares_from_labels(labels, unit_partition, partitions=ALL_KEPT)
    out = tmp_path / name
    sha = write_mix1_weights(
        shares,
        counts,
        empty=empty,
        partitions=ALL_KEPT,
        bindings=BINDINGS,
        code_state=CODE_STATE,
        out_path=out,
    )
    return out, sha


def test_write_mix1_weights_marks_sum_to_one_over_non_empty(tmp_path: Path) -> None:
    empty = [("F5", 4096), ("F4", 4096), ("F2", 64)]
    out, _ = _write(tmp_path, empty=empty)
    body = json.loads(out.read_text(encoding="utf-8"))
    assert set(body) == {
        "schema_version",
        "marks",
        "family_shares_pool",
        "family_counts_pool",
        "partitions",
        "bindings",
        "code_state",
    }
    assert body["schema_version"] == MIX1_WEIGHTS_SCHEMA == "p1a-mix1-weights-v1"
    assert set(body["marks"]) == {f"{t}|{m}" for t, m in MIX_MARKS}
    assert set(body["marks"]["64|32"]) == {"F1", "F3", "F4", "F5"}
    assert set(body["marks"]["4096|512"]) == {"F1", "F2", "F3"}
    assert set(body["marks"]["256|128"]) == {"F1", "F2", "F3", "F4", "F5"}
    for weights in body["marks"].values():
        assert abs(math.fsum(weights.values()) - 1.0) <= 1e-9
    # 4096 renormalised over F1, F2, F3: 6, 2, 2 of 10.
    assert body["marks"]["4096|512"]["F1"] == pytest.approx(0.6)
    assert body["family_counts_pool"]["OTHER"] == 4
    assert "OTHER" not in body["family_shares_pool"]
    assert read_mix1_weights(out) == body


def test_write_mix1_weights_write_once_and_bindings(tmp_path: Path) -> None:
    out, sha = _write(tmp_path)
    raw = out.read_bytes()
    assert sha == hashlib.sha256(raw).hexdigest()
    # canonical JSON: sorted keys, compact, trailing newline
    assert raw == (json.dumps(json.loads(raw), sort_keys=True, separators=(",", ":")) + "\n").encode()
    body = json.loads(raw)
    assert body["bindings"] == BINDINGS
    assert body["code_state"] == CODE_STATE
    with pytest.raises(FileExistsError):
        _write(tmp_path)
    assert out.read_bytes() == raw
    labels, unit_partition = _fixture()
    shares, counts = family_shares_from_labels(labels, unit_partition, partitions=ALL_KEPT)
    bad_bindings = (
        {"labels_sha256": SHA_LABELS},
        {**BINDINGS, "extra_sha256": "c" * 64},
        {**BINDINGS, "labels_sha256": "XYZ"},
    )
    for i, bad in enumerate(bad_bindings):
        target = tmp_path / f"bad-{i}.json"
        with pytest.raises(ValueError, match="bindings"):
            write_mix1_weights(
                shares, counts, empty=(), partitions=ALL_KEPT, bindings=bad,
                code_state=CODE_STATE, out_path=target,
            )
        assert not target.exists()


def test_read_mix1_weights_refuses_tampering(tmp_path: Path) -> None:
    out, _ = _write(tmp_path)
    body = json.loads(out.read_text(encoding="utf-8"))
    cases = []
    wrong_schema = dict(body, schema_version="p1a-mix1-weights-v0")
    cases.append(wrong_schema)
    missing_mark = json.loads(json.dumps(body))
    del missing_mark["marks"]["64|32"]
    cases.append(missing_mark)
    bad_sum = json.loads(json.dumps(body))
    bad_sum["marks"]["256|128"]["F1"] += 0.01
    cases.append(bad_sum)
    extra_key = dict(body, note="x")
    cases.append(extra_key)
    for i, case in enumerate(cases):
        path = tmp_path / f"tampered-{i}.json"
        path.write_text(json.dumps(case), encoding="utf-8")
        with pytest.raises(ValueError):
            read_mix1_weights(path)


def test_vault_counts_only_no_ids_in_errors(tmp_path: Path) -> None:
    labels, unit_partition = _fixture()
    out, _ = _write(tmp_path)
    raw = out.read_text(encoding="utf-8")
    # No unit id of any partition, and no "VAULT" string (the src reader refuses one), in the file.
    assert "secret" not in raw and "slicep-" not in raw and "open-" not in raw
    assert "VAULT" not in raw
    body = json.loads(raw)
    assert body["partitions"]["slice_side"] == ["OPEN", "P1A"]
    assert body["partitions"]["vault_count"] == 3
    expected = hashlib.sha256(
        json.dumps(sorted(ALL_KEPT), separators=(",", ":")).encode()
    ).hexdigest()
    assert body["partitions"]["names_sha256"] == expected
    # Errors never carry vault ids: unassigned vault unit, unknown family on a vault unit.
    unassigned = dict(unit_partition)
    del unassigned["secretvb-000"]
    with pytest.raises(ValueError) as err:
        family_shares_from_labels(labels, unassigned, partitions=ALL_KEPT)
    assert "secret" not in str(err.value)
    bad_family = dict(labels, **{"secretvp2-000": "F9"})
    with pytest.raises(ValueError) as err:
        family_shares_from_labels(bad_family, unit_partition, partitions=ALL_KEPT)
    assert "secret" not in str(err.value)
    # Missing-partition error: names and counts only.
    no_vb = {u: f for u, f in labels.items() if unit_partition[u] != "VAULT-B"}
    with pytest.raises(ValueError) as err:
        family_shares_from_labels(no_vb, unit_partition, partitions=ALL_KEPT)
    assert "secret" not in str(err.value) and "VAULT-B" in str(err.value)


def test_written_file_passes_src_reader_validation(tmp_path: Path) -> None:
    from paper1.nvidia_workload import _load_mix1_weights

    empty = [("F5", 4096), ("F2", 64)]
    out, _ = _write(tmp_path, empty=empty)
    manifest = {"bindings": {"labels_sha256": SHA_LABELS}}
    body = _load_mix1_weights(out, SHA_MANIFEST, manifest, set(empty))
    assert body == read_mix1_weights(out)
    # The reader's EMPTY set must match the writer's: a mismatch is refused.
    with pytest.raises(ValueError):
        _load_mix1_weights(out, SHA_MANIFEST, manifest, set())
