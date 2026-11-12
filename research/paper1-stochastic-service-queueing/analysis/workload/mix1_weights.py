"""MIX1 family weights from labels (schema ``p1a-mix1-weights-v1``).

Decision D3 (2026-11-11-paper1-4096-mark-and-mix1-base): MIX1 weights are the family shares over
the kept pool partitions, OTHER excluded, renormalised per MIX mark over the non-EMPTY families
(``slice_p1a.mix1_weights``). Vault labels are read as counts only (vault rule 5): no unit id
leaves this module, in the file or in an error message.

The file is read by ``paper1.nvidia_workload.load_slice_assets``, which refuses any string
containing "VAULT"; the ``partitions`` record is therefore vault-free: the slice-side names, the
number of vault partitions and the SHA-256 of the sorted list of every requested name.
"""

from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from typing import Final

from analysis.workload.labelling.labeller import (
    PARTITION_NAMES,
    check_families,
    check_partition,
    is_vault,
)
from analysis.workload.partition import _canonical
from analysis.workload.slice_p1a import MIX_MARKS, SLICE_FAMILIES, mix1_weights
from paper1.nvidia_raw_evidence import write_once

MIX1_WEIGHTS_SCHEMA: Final = "p1a-mix1-weights-v1"
MIX1_BINDING_KEYS: Final = ("labels_sha256", "slice_manifest_sha256")
WEIGHT_TOLERANCE: Final = 1e-9
COUNT_KEYS: Final = (*SLICE_FAMILIES, "OTHER")
_TOP_KEYS: Final = frozenset(
    {
        "schema_version",
        "marks",
        "family_shares_pool",
        "family_counts_pool",
        "partitions",
        "bindings",
        "code_state",
    }
)
_HEX: Final = frozenset("0123456789abcdef")


def mark_key(mark: tuple[int, int]) -> str:
    return f"{mark[0]}|{mark[1]}"


def _check_partition_names(partitions: Sequence[str]) -> tuple[str, ...]:
    names = tuple(partitions)
    if not names:
        raise ValueError("partitions must name at least one partition")
    unknown = sorted({p for p in names if p not in PARTITION_NAMES})
    if unknown:
        raise ValueError(f"unknown partitions {unknown}; expected a subset of {list(PARTITION_NAMES)}")
    if len(set(names)) != len(names):
        raise ValueError(f"partitions contain duplicates: {sorted(names)}")
    return names


def partitions_record(partitions: Sequence[str]) -> dict[str, object]:
    """Vault-free record of the partitions the shares were computed over."""
    names = _check_partition_names(partitions)
    joined = json.dumps(sorted(names), separators=(",", ":"))
    return {
        "slice_side": sorted(p for p in names if not is_vault(p)),
        "vault_count": sum(1 for p in names if is_vault(p)),
        "names_sha256": hashlib.sha256(joined.encode("utf-8")).hexdigest(),
    }


def family_shares_from_labels(
    labels: Mapping[str, str],
    unit_partition: Mapping[str, str],
    *,
    partitions: Sequence[str],
) -> tuple[dict[str, float], dict[str, int]]:
    """Family shares over F1..F5 and counts (F1..F5 and OTHER) of labelled prompts in ``partitions``.

    ``partitions`` is required: a labels file that covers P1A only must be declared as such. Every
    label must have a known partition and family (``labeller.check_partition`` / ``check_families``,
    whose messages never carry vault ids); every requested partition needs at least one labelled
    prompt, else ``ValueError`` naming partitions and counts only. A zero F1..F5 total raises.
    """
    names = _check_partition_names(partitions)
    partition_of = check_partition(labels, unit_partition)
    check_families(labels, partition_of)
    per_partition = dict.fromkeys(names, 0)
    counts = dict.fromkeys(COUNT_KEYS, 0)
    for unit_id, family in labels.items():
        partition = partition_of[unit_id]
        if partition in per_partition:
            per_partition[partition] += 1
            counts[family] += 1
    unlabelled = sorted(p for p, n in per_partition.items() if n == 0)
    if unlabelled:
        raise ValueError(
            f"requested partitions {unlabelled} have no labelled prompt; labelled prompts per "
            f"requested partition: {dict(sorted(per_partition.items()))}"
        )
    total = sum(counts[f] for f in SLICE_FAMILIES)
    if total == 0:
        raise ValueError(
            f"no F1..F5 label in partitions {sorted(names)} (OTHER: {counts['OTHER']})"
        )
    shares = {f: counts[f] / total for f in SLICE_FAMILIES}
    return shares, counts


def _check_bindings(bindings: Mapping[str, str]) -> dict[str, str]:
    keys = set(bindings)
    if keys != set(MIX1_BINDING_KEYS):
        raise ValueError(
            f"bindings must have exactly the keys {list(MIX1_BINDING_KEYS)}; "
            f"missing {sorted(set(MIX1_BINDING_KEYS) - keys)}, extra {sorted(keys - set(MIX1_BINDING_KEYS))}"
        )
    for key in MIX1_BINDING_KEYS:
        value = bindings[key]
        if not (isinstance(value, str) and len(value) == 64 and set(value) <= _HEX):
            raise ValueError(f"bindings[{key!r}] must be a 64-character lower-case hex SHA-256")
    return {key: bindings[key] for key in MIX1_BINDING_KEYS}


def _check_marks(marks: object) -> None:
    if not isinstance(marks, dict):
        raise ValueError("marks must be an object")  # noqa: TRY004 (malformed file)
    expected = {mark_key(m) for m in MIX_MARKS}
    if set(marks) != expected:
        raise ValueError(f"marks must be exactly {sorted(expected)}, got {sorted(marks)}")
    for key in sorted(expected):
        weights = marks[key]
        if not isinstance(weights, dict) or not weights:
            raise ValueError(f"mark {key}: weights must be a non-empty object")
        unknown = sorted(set(weights) - set(SLICE_FAMILIES))
        if unknown:
            raise ValueError(f"mark {key}: unknown families {unknown}")
        values = list(weights.values())
        if not all(
            type(w) in (int, float) and math.isfinite(w) and w >= 0 for w in values
        ):
            raise ValueError(f"mark {key}: weights must be finite and >= 0")
        total = math.fsum(values)
        if abs(total - 1.0) > WEIGHT_TOLERANCE:
            raise ValueError(f"mark {key}: weights sum to {total!r}, not 1")


def _check_body(body: object) -> dict:
    if not isinstance(body, dict):
        raise ValueError("mix1 weights must be a JSON object")  # noqa: TRY004 (malformed file)
    if body.get("schema_version") != MIX1_WEIGHTS_SCHEMA:
        raise ValueError(f"schema_version is not {MIX1_WEIGHTS_SCHEMA!r}")
    if set(body) != _TOP_KEYS:
        raise ValueError(
            f"keys must be exactly {sorted(_TOP_KEYS)}; missing {sorted(_TOP_KEYS - set(body))}, "
            f"extra {sorted(set(body) - _TOP_KEYS)}"
        )
    _check_marks(body["marks"])
    shares = body["family_shares_pool"]
    if not isinstance(shares, dict) or set(shares) != set(SLICE_FAMILIES):
        raise ValueError(f"family_shares_pool must have exactly the keys {list(SLICE_FAMILIES)}")
    if abs(math.fsum(shares.values()) - 1.0) > WEIGHT_TOLERANCE:
        raise ValueError("family_shares_pool does not sum to 1")
    counts = body["family_counts_pool"]
    if not isinstance(counts, dict) or set(counts) != set(COUNT_KEYS):
        raise ValueError(f"family_counts_pool must have exactly the keys {list(COUNT_KEYS)}")
    if not all(type(n) is int and n >= 0 for n in counts.values()):
        raise ValueError("family_counts_pool values must be non-negative integers")
    partitions = body["partitions"]
    if not isinstance(partitions, dict) or set(partitions) != {
        "slice_side",
        "vault_count",
        "names_sha256",
    }:
        raise ValueError("partitions must have exactly slice_side, vault_count, names_sha256")
    if not isinstance(body["bindings"], dict):
        raise ValueError("bindings must be an object")  # noqa: TRY004 (malformed file)
    _check_bindings(body["bindings"])
    if not isinstance(body["code_state"], dict):
        raise ValueError("code_state must be an object")  # noqa: TRY004 (malformed file)
    if "VAULT" in json.dumps(body):
        raise ValueError("mix1 weights carry a VAULT string (the slice reader refuses it)")
    return body


def write_mix1_weights(
    shares: Mapping[str, float],
    counts: Mapping[str, int],
    *,
    empty: Iterable[tuple[str, int]],
    partitions: Sequence[str],
    bindings: Mapping[str, str],
    code_state: Mapping,
    out_path: Path,
) -> str:
    """Write ``mix1-weights.json`` once (canonical JSON); return its SHA-256.

    Weights per mark come from ``slice_p1a.mix1_weights(shares, empty)``; the body is validated
    (as ``read_mix1_weights`` does) before anything is written.
    """
    per_mark = mix1_weights(shares, empty)
    body = {
        "schema_version": MIX1_WEIGHTS_SCHEMA,
        "marks": {mark_key(m): dict(sorted(w.items())) for m, w in per_mark.items()},
        "family_shares_pool": {f: float(shares[f]) for f in SLICE_FAMILIES},
        "family_counts_pool": {k: int(counts[k]) for k in COUNT_KEYS},
        "partitions": partitions_record(partitions),
        "bindings": _check_bindings(bindings),
        "code_state": dict(code_state),
    }
    _check_body(body)
    return write_once(Path(out_path), _canonical(body))


def read_mix1_weights(path: Path) -> dict:
    """Read and re-validate a file written by ``write_mix1_weights`` (schema, keys, four marks,
    sums to 1 within ``WEIGHT_TOLERANCE``, bindings); a violation raises ``ValueError``."""
    try:
        body = json.loads(Path(path).read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ValueError(f"{Path(path).name}: not JSON ({exc.msg})") from exc
    try:
        return _check_body(body)
    except ValueError as exc:
        raise ValueError(f"{Path(path).name}: {exc}") from exc
