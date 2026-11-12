"""Prompt-only family labeller harness.

Labels are a function of the prompt text only: the backend callable receives exactly
``(instruction, prompt_text)`` and never a partition name, user key, assistant text, model name or
token count. In ``mode="sample"`` any unit in a vault partition is refused with ``PermissionError``
before the backend is called; in ``mode="full"`` vaults may be labelled (the labelling exception),
and ``vault_family_counts`` is the only vault statistic ever emitted (counts only, never ids or
text). The labeller model and its instruction text are not part of this module.

Exception messages never contain a vault unit id: they carry counts and partition names, plus at
most ``MAX_ID_EXAMPLES`` example ids from the slice-side partitions (P1A / OPEN).
"""

from __future__ import annotations

import json
from collections import Counter
from collections.abc import Callable, Iterable, Mapping, Sequence
from pathlib import Path
from typing import Final, Literal

from analysis.workload.partition import _canonical
from analysis.workload.records import PromptRecord
from paper1.nvidia_raw_evidence import write_once

FAMILIES: Final = ("F1", "F2", "F3", "F4", "F5", "OTHER")
LABELS_SCHEMA: Final = "p1a-labels-v1"
PARTITION_NAMES: Final = ("P1A", "VAULT-B", "VAULT-P2", "VAULT-P3", "OPEN")
VAULT_PREFIX: Final = "VAULT-"
# Error messages may name at most this many unit ids, and only slice-side (P1A / OPEN) ones.
SLICE_SIDE_PARTITIONS: Final = ("P1A", "OPEN")
MAX_ID_EXAMPLES: Final = 5
_TRAILING: Final = ".:" + " \t\n\r\f\v"


def is_vault(partition: str) -> bool:
    return partition.startswith(VAULT_PREFIX)


def parse_label(raw: str) -> str:
    """Map a raw backend answer to a family; anything not exactly a family is ``"OTHER"``.

    The answer is stripped and upper-cased; trailing ``.``, ``:`` and whitespace are tolerated.
    """
    label = raw.strip().upper().rstrip(_TRAILING)
    return label if label in FAMILIES else "OTHER"


def _slice_side_examples(unit_ids: Iterable[str], unit_partition: Mapping[str, str]) -> list[str]:
    """Up to ``MAX_ID_EXAMPLES`` sorted ids whose partition is slice-side (P1A / OPEN), never vault."""
    return sorted({u for u in unit_ids if unit_partition.get(u) in SLICE_SIDE_PARTITIONS})[
        :MAX_ID_EXAMPLES
    ]


def _with_examples(message: str, examples: Sequence[str]) -> str:
    return f"{message}, e.g. {list(examples)}" if examples else message


def check_partition(unit_ids: Iterable[str], unit_partition: Mapping[str, str]) -> dict[str, str]:
    """Validate the partition of every unit; return unit_id -> partition.

    Units with no assignment or an unknown partition name raise ``ValueError``. The message carries
    counts and partition names only, never a unit id: an unassigned or mis-assigned unit may be a
    vault unit.
    """
    resolved: dict[str, str] = {}
    missing = 0
    unknown: dict[str, int] = {}
    for unit_id in unit_ids:
        if unit_id not in unit_partition:
            missing += 1
            continue
        partition = unit_partition[unit_id]
        if partition not in PARTITION_NAMES:
            unknown[partition] = unknown.get(partition, 0) + 1
            continue
        resolved[unit_id] = partition
    if missing:
        raise ValueError(f"{missing} unit{'s have' if missing != 1 else ' has'} no partition assignment")
    if unknown:
        raise ValueError(
            f"{sum(unknown.values())} unit(s) have an unknown partition: "
            f"{dict(sorted(unknown.items()))}; expected one of {list(PARTITION_NAMES)}"
        )
    return resolved


def check_families(labels: Mapping[str, str], unit_partition: Mapping[str, str]) -> None:
    """Every label is a family; otherwise ``ValueError`` with the count, the offending values and at
    most ``MAX_ID_EXAMPLES`` slice-side (never vault) example ids."""
    bad = {unit_id: family for unit_id, family in labels.items() if family not in FAMILIES}
    if bad:
        values = sorted({repr(f) for f in bad.values()})
        raise ValueError(
            _with_examples(
                f"{len(bad)} unit{'s have' if len(bad) != 1 else ' has'} an unknown family "
                f"{', '.join(values)}",
                _slice_side_examples(bad, unit_partition),
            )
        )


def label_units(
    records: Iterable[PromptRecord],
    backend: Callable[[str, str], str],
    instruction: str,
    allowed_partitions: Mapping[str, str],
    mode: Literal["sample", "full"],
) -> dict[str, str]:
    """Label every record with a family from its prompt text alone: unit_id -> family.

    All records are validated before the first backend call: a unit missing from
    ``allowed_partitions``, an unknown partition name or a duplicate unit id raises ``ValueError``;
    in ``mode="sample"`` a vault unit raises ``PermissionError`` (counted per vault, never named).
    """
    if mode not in ("sample", "full"):
        raise ValueError(f"unknown mode {mode!r}; expected 'sample' or 'full'")
    batch = list(records)
    partition_of = check_partition((record.unit_id for record in batch), allowed_partitions)
    occurrences = Counter(record.unit_id for record in batch)
    duplicates = [unit_id for unit_id, n in occurrences.items() if n > 1]
    if duplicates:
        raise ValueError(
            _with_examples(
                f"{len(duplicates)} duplicate unit id{'s' if len(duplicates) != 1 else ''}",
                _slice_side_examples(duplicates, partition_of),
            )
        )
    if mode == "sample":
        in_vaults = Counter(p for p in partition_of.values() if is_vault(p))
        if in_vaults:
            raise PermissionError(
                f"{sum(in_vaults.values())} unit{'s are' if sum(in_vaults.values()) != 1 else ' is'} "
                f"in vault partitions {dict(sorted(in_vaults.items()))}; "
                "vault units may only be labelled in mode='full'"
            )
    return {record.unit_id: parse_label(backend(instruction, record.text)) for record in batch}


def vault_family_counts(
    labels: Mapping[str, str], unit_partition: Mapping[str, str]
) -> dict[str, dict[str, int]]:
    """Per-vault-partition per-family counts; the only vault statistic ever emitted.

    Every vault partition and every family appears (zeros included); non-vault units are ignored.
    """
    counts = {
        name: dict.fromkeys(FAMILIES, 0) for name in PARTITION_NAMES if is_vault(name)
    }
    partition_of = check_partition(labels, unit_partition)
    check_families(labels, partition_of)
    for unit_id, family in labels.items():
        partition = partition_of[unit_id]
        if is_vault(partition):
            counts[partition][family] += 1
    return counts


def _check_label_values(labels: Mapping[str, str]) -> None:
    """Every key a string and every value a family; the message names values, never unit ids."""
    if not all(isinstance(unit_id, str) for unit_id in labels):
        raise ValueError("label keys must be unit-id strings")
    bad = sorted({repr(f) for f in labels.values() if f not in FAMILIES})
    if bad:
        n = sum(1 for f in labels.values() if f not in FAMILIES)
        raise ValueError(f"{n} label(s) are not a family: {', '.join(bad)}")


def write_labels(labels: Mapping[str, str], out_path: Path) -> str:
    """Write ``{"schema_version": LABELS_SCHEMA, "labels": {unit_id: family}}`` once (canonical
    JSON, write-once); return its SHA-256. A non-family label raises ``ValueError`` before writing.
    """
    _check_label_values(labels)
    body = {"schema_version": LABELS_SCHEMA, "labels": dict(sorted(labels.items()))}
    return write_once(Path(out_path), _canonical(body))


def read_labels(path: Path) -> dict[str, str]:
    """Read a labels file written by ``write_labels``; a wrong schema or a non-family raises."""
    doc = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(doc, dict) or doc.get("schema_version") != LABELS_SCHEMA:
        raise ValueError(f"{Path(path).name}: schema_version is not {LABELS_SCHEMA!r}")
    labels = doc.get("labels")
    if not isinstance(labels, dict):
        raise ValueError(f"{Path(path).name}: 'labels' is not an object")  # noqa: TRY004 (malformed file)
    _check_label_values(labels)
    return dict(labels)
