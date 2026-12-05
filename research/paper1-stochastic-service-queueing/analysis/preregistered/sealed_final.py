"""Sealed-final inventory digest, archive reader and extracted-tree check.

Sample-size record 2026-12-04 section 6A.3 step 1 and 6D.2 a. Only the digest is ever printed;
FINAL inventories are never listed or tabulated. The archive reader opens exactly one member,
``manifest/export-inventory.json``, and extracts nothing to disk.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import tarfile
from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

SEALED_PREFIX = "sealed-final/"
SEALED_DIGEST_SCHEMA = "p1-sealed-final-inventory-v1"
INVENTORY_MEMBER = "manifest/export-inventory.json"
_CHUNK = 1 << 20
_HEX64 = re.compile(r"^[0-9a-f]{64}$")


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(_CHUNK):
            h.update(chunk)
    return h.hexdigest()


def sealed_final_inventory_sha256(inventory: Mapping[str, Any]) -> str:
    files = inventory.get("files")
    if not isinstance(files, Mapping):
        raise ValueError("inventory has no files mapping")  # noqa: TRY004
    sealed = {
        rel: {"sha256": str(meta["sha256"]), "size_bytes": int(meta["size_bytes"])}
        for rel, meta in files.items()
        if str(rel).startswith(SEALED_PREFIX)
    }
    if not sealed:
        raise ValueError(f"inventory has no {SEALED_PREFIX} members")
    body = {
        "schema": SEALED_DIGEST_SCHEMA,
        "campaign_id": inventory["campaign_id"],
        "source_ledger_sha256": inventory["source_ledger_sha256"],
        "files": sealed,
    }
    return hashlib.sha256(json.dumps(body, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def inventory_from_archive(archive: Path) -> tuple[dict[str, Any], str]:
    with tarfile.open(archive, "r") as tf:
        handle = tf.extractfile(INVENTORY_MEMBER)
        if handle is None:
            raise ValueError(f"archive member {INVENTORY_MEMBER} is not a regular file")
        data = handle.read()
    inventory = json.loads(data)
    if not isinstance(inventory, dict):
        raise ValueError("inventory is not a JSON object")  # noqa: TRY004
    return inventory, hashlib.sha256(data).hexdigest()


def verify_extracted_sealed_tree(campaign_dir: Path, inventory: Mapping[str, Any]) -> None:
    expected = {
        rel: meta for rel, meta in inventory.get("files", {}).items() if str(rel).startswith(SEALED_PREFIX)
    }
    root = campaign_dir / SEALED_PREFIX.rstrip("/")
    present = {
        p.relative_to(campaign_dir).as_posix() for p in root.rglob("*") if p.is_file() or p.is_symlink()
    } if root.is_dir() else set()
    extra = present - set(expected)
    if extra:
        raise ValueError(f"sealed-final tree has {len(extra)} file(s) not in the inventory")
    for rel, meta in expected.items():
        path = campaign_dir / rel
        if path.is_symlink() or not path.is_file():
            raise ValueError(f"sealed-final member missing or not a regular file: {rel}")
        if path.stat().st_size != int(meta["size_bytes"]) or _sha256_file(path) != str(meta["sha256"]):
            raise ValueError(f"sealed-final member differs from the inventory: {rel}")


class FinalAlreadyOpenedError(ValueError):
    """The sealed FINAL tree was already opened and this opening is not an allowed reopening."""


def utc_now() -> str:
    return datetime.now(UTC).isoformat()


def _read_log(log: Path) -> list[dict[str, Any]]:
    if not log.exists():
        return []
    lines = []
    for text in log.read_text(encoding="utf-8").splitlines():
        if not text.strip():
            continue
        line = json.loads(text)
        if not isinstance(line, dict) or line.get("event") not in {"OPENED", "REOPENED"}:
            raise ValueError(f"{log}: malformed opening log line")
        lines.append(line)
    return lines


def record_opening(
    log: Path,
    binding: Mapping[str, str | None],
    *,
    reason: str | None,
    now: Callable[[], str] = utc_now,
) -> str:
    """Append one line to the append-only JSON-lines opening log (record §6A.3); returns the event.

    The first opening is ``OPENED``. A later opening needs the identical binding and a non-empty
    ``reason`` and is ``REOPENED``; otherwise :class:`FinalAlreadyOpenedError` is raised and
    nothing is written. Single operator; no concurrent openings.
    """
    log = Path(log)
    previous = _read_log(log)
    if previous:
        first = previous[0]
        if any(first.get(key) != value for key, value in binding.items()):
            raise FinalAlreadyOpenedError(
                f"{log}: sealed FINAL already opened with a different binding; refused"
            )
        if not (isinstance(reason, str) and reason.strip()):
            raise FinalAlreadyOpenedError(
                f"{log}: sealed FINAL already opened; a reopening needs a non-empty reason"
            )
        event = "REOPENED"
    else:
        event = "OPENED"
    line = {
        "event": event,
        "time_utc": now(),
        **dict(binding),
        "external3b_status": "BOUND" if binding.get("external3b_receipt_sha256") else "NOT_FROZEN",
        "reason": reason,
    }
    with log.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(line, sort_keys=True) + "\n")
        handle.flush()
        os.fsync(handle.fileno())
    return event


def _digest_command(archive: Path, receipt_path: Path) -> str:
    receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
    archive_sha = _sha256_file(archive)
    if archive_sha != receipt.get("archive_sha256"):
        raise ValueError("archive sha256 does not match the copy receipt")
    inventory, member_sha = inventory_from_archive(archive)
    if member_sha != receipt.get("export_inventory_sha256"):
        raise ValueError("inventory member sha256 does not match the copy receipt")
    digest = sealed_final_inventory_sha256(inventory)
    if not _HEX64.match(digest):
        raise ValueError("digest malformed")
    return digest


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="sealed_final")
    sub = parser.add_subparsers(dest="cmd", required=True)
    d = sub.add_parser("digest")
    d.add_argument("--archive", type=Path, required=True)
    d.add_argument("--copy-receipt", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        digest = _digest_command(args.archive, args.copy_receipt)
    except (ValueError, OSError, KeyError, tarfile.TarError) as exc:
        print(f"refused: {type(exc).__name__}", file=sys.stderr)
        return 2
    print(digest)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
