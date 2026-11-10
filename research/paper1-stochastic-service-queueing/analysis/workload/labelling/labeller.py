"""Prompt-only family labeller harness.

Labels are a function of the prompt text only: the backend callable receives exactly
``(instruction, prompt_text)`` and never a partition name, user key, assistant text, model name or
token count. In ``mode="sample"`` any unit in a vault partition is refused with ``PermissionError``
before the backend is called; in ``mode="full"`` vaults may be labelled (the labelling exception),
and ``vault_family_counts`` is the only vault statistic ever emitted (counts only, never ids or
text). The labeller model and its instruction text are not part of this module.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from typing import Final, Literal

from analysis.workload.records import PromptRecord

FAMILIES: Final = ("F1", "F2", "F3", "F4", "F5", "OTHER")
PARTITION_NAMES: Final = ("P1A", "VAULT-B", "VAULT-P2", "VAULT-P3", "OPEN")
VAULT_PREFIX: Final = "VAULT-"
_TRAILING: Final = ".:" + " \t\n\r\f\v"


def is_vault(partition: str) -> bool:
    return partition.startswith(VAULT_PREFIX)


def parse_label(raw: str) -> str:
    """Map a raw backend answer to a family; anything not exactly a family is ``"OTHER"``.

    The answer is stripped and upper-cased; trailing ``.``, ``:`` and whitespace are tolerated.
    """
    label = raw.strip().upper().rstrip(_TRAILING)
    return label if label in FAMILIES else "OTHER"


def _check_partition(unit_id: str, unit_partition: Mapping[str, str]) -> str:
    if unit_id not in unit_partition:
        raise ValueError(f"unit {unit_id!r} has no partition assignment")
    partition = unit_partition[unit_id]
    if partition not in PARTITION_NAMES:
        raise ValueError(f"unit {unit_id!r} has unknown partition {partition!r}")
    return partition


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
    in ``mode="sample"`` a vault unit raises ``PermissionError``.
    """
    if mode not in ("sample", "full"):
        raise ValueError(f"unknown mode {mode!r}; expected 'sample' or 'full'")
    batch = list(records)
    seen: set[str] = set()
    for record in batch:
        if record.unit_id in seen:
            raise ValueError(f"duplicate unit id {record.unit_id!r}")
        seen.add(record.unit_id)
        partition = _check_partition(record.unit_id, allowed_partitions)
        if mode == "sample" and is_vault(partition):
            raise PermissionError(
                f"unit {record.unit_id!r} is in vault partition {partition!r}; "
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
    for unit_id, family in labels.items():
        partition = _check_partition(unit_id, unit_partition)
        if family not in FAMILIES:
            raise ValueError(f"unit {unit_id!r} has unknown family {family!r}")
        if is_vault(partition):
            counts[partition][family] += 1
    return counts
