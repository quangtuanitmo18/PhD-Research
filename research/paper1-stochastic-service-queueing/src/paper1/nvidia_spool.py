"""Safety-copy spool of a main campaign (sample-size record 2026-12-04 §6D.7, 6D.12 items 1 and 5).

The collect process writes one tar *unit* per terminal run (and one closing unit) into a spool
directory that lives outside the campaign root. An operator script pulls the spool off the pod
(rsync, nice, bandwidth-limited, pull start and end logged) while the campaign is still running, so
a lost pod still leaves the evidence written so far.

Unit inventory (``paper1-spool-unit-v1``, inside the tar as ``spool-inventory.json`` and as the sidecar
``<unit>.inventory.json``): ``schema_version, campaign_id, seq, run_id|None, split, status, bundle_sha256,
sealed, created_utc, members {name: {sha256, size_bytes}}, segments {member: {source, offset, length}}`` and
two keys that make the spool index a pure function of the inventories (crash recovery) and are part of the
schema: ``run_state`` ([status, bundle_sha256, attempts] of the unit's run, None for the closing unit) and
``whole_sources`` ({campaign-relative path: SHA-256} of the whole session files the unit carries).

Rules kept by this module:

* A spool write failure is fail-open: it raises an alarm (``spool-errors.jsonl`` in the spool
  directory and in the campaign's ``logs/``) and never changes a run status or aborts collection.
  ``KeyboardInterrupt`` and ``SignalTerminated`` still propagate.
* FINAL material (``sealed-final/``) is carried as bytes: it is hashed and copied, never parsed.
  Status and verification output of this module holds counts, ages and codes only, never a member
  name, size, digest or row of a unit.
* In-process ``tarfile`` only: no subprocess, no thread.
"""

from __future__ import annotations

import contextlib
import hashlib
import io
import json
import os
import stat
import sys
import tarfile
import time
from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

SPOOL_UNIT_SCHEMA = "paper1-spool-unit-v1"
SPOOL_INDEX_NAME = "spool-index.json"
SPOOL_ERRORS_NAME = "spool-errors.jsonl"
STOP_AFTER_RUN_NAME = "STOP_AFTER_RUN"
# A stop request is a file with this token on its first line and the operator's reason after it; a bare
# ``touch`` (empty file), a wrong token, a missing reason or a symlink is reported invalid and ignored.
STOP_AFTER_RUN_TOKEN = "P1-STOP-AFTER-RUN-V1"
STOP_AFTER_RUN_REASON_CODE = "OPERATOR_STOP_AFTER_RUN"
_STOP_REASON_MAX = 500
UNIT_INVENTORY_MEMBER = "spool-inventory.json"
DEFAULT_SESSION_DIRS = ("logs/admission", "logs/vllm")

_INDEX_SCHEMA = "paper1-spool-index-v1"
_TERMINAL_STATUSES = frozenset({"COMPLETE", "PARTIAL", "FAILED"})
_APPEND_SUFFIXES = (".jsonl", ".log")
_LEDGER_REL = "manifest/campaign-ledger.json"
_BUDGET_REL = "manifest/budget-usage.json"
_CLOSE_NAME = "_close"
_CHUNK = 1 << 20


class SpoolSkipped(Exception):
    """A spool call was skipped on purpose; recorded in the alarm log."""


class SpoolDirRefused(ValueError):
    """The spool directory is not acceptable; the message starts with the refusal code."""

    def __init__(self, code: str, detail: str = "") -> None:
        super().__init__(f"{code}: {detail}" if detail else code)
        self.code = code


def validate_spool_dir(spool_dir: Path, campaign_root: Path) -> Path:
    """Check the spool directory, create it and return it. It must be an absolute path with no symlink
    in it, outside the campaign root, and its text must not name the campaign root (a pull's argv
    would otherwise look like a campaign writer to the stop-confirmation scan)."""
    from paper1.nvidia_release import _has_symlink_in_path

    spool_dir = Path(spool_dir)
    campaign_root = Path(campaign_root)
    if not spool_dir.is_absolute():
        raise SpoolDirRefused("SPOOL_DIR_NOT_ABSOLUTE", str(spool_dir))
    if _has_symlink_in_path(spool_dir):
        raise SpoolDirRefused("SPOOL_DIR_SYMLINK", str(spool_dir))
    root_s = str(campaign_root)
    try:
        root_r = str(campaign_root.resolve())
        spool_r = str(spool_dir.resolve())
    except OSError as exc:
        raise SpoolDirRefused("SPOOL_DIR_UNRESOLVABLE", str(exc)) from exc
    inside = any(
        spool_r == root or spool_r.startswith(root.rstrip("/") + "/") for root in (root_s, root_r)
    )
    # The other direction: a spool dir that holds the campaign root would copy the live tree.
    encloses = root_r == spool_r or root_r.startswith(spool_r.rstrip("/") + "/")
    if encloses:
        raise SpoolDirRefused(
            "SPOOL_DIR_INSIDE_CAMPAIGN",
            f"{spool_dir} contains the campaign root {campaign_root}",
        )
    names_root = any(root in text for root in (root_s, root_r) for text in (str(spool_dir), spool_r))
    if inside or names_root:
        raise SpoolDirRefused(
            "SPOOL_DIR_INSIDE_CAMPAIGN",
            f"{spool_dir} is inside or names the campaign root {campaign_root}",
        )
    spool_dir.mkdir(parents=True, exist_ok=True)
    return spool_dir


def check_spool_index(spool_dir: Path, campaign_root: Path, campaign_id: str) -> None:
    """Load the spool index as the writer will (replaying unrecorded units); refuse when it does not load or
    belongs to another campaign (A2 final review m1). Collect runs this before any server starts, so one
    persistent index failure cannot silently cost every later unit. The refusal carries the error type only."""
    try:
        SpoolWriter(Path(spool_dir), Path(campaign_root), campaign_id, sealed=False)._load_index()
    except Exception as exc:  # noqa: BLE001 - any failure to load is a refusal
        raise SpoolDirRefused("SPOOL_INDEX_INVALID", type(exc).__name__) from None


def _validate_member_name(name: str) -> None:
    """The rules of ``nvidia_campaign._validate_relative_member_name`` without its top-directory list."""
    if (
        not name
        or name != name.strip()
        or name.startswith(("/", "./"))
        or name.endswith("/")
        or "//" in name
        or "\\" in name
        or ":" in name
        or "\x00" in name
    ):
        raise ValueError(f"unsafe spool member rejected: {name!r}")
    for part in name.split("/"):
        if not part or part in {".", ".."}:
            raise ValueError(f"unsafe spool member rejected: {name!r}")


def _utc(ts: float) -> str:
    return datetime.fromtimestamp(ts, tz=UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _json_bytes(value: object) -> bytes:
    return (json.dumps(value, indent=2, sort_keys=True) + "\n").encode("utf-8")


def _fsync_dir(path: Path) -> None:
    fd = os.open(path, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _atomic_replace_bytes(target: Path, data: bytes) -> None:
    part = target.with_name(target.name + ".part")
    with part.open("wb") as handle:
        handle.write(data)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(part, target)


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _unit_seq(name: str) -> int | None:
    head = name.split("-", 1)[0]
    return int(head) if head.isdigit() and len(head) >= 4 else None


class SpoolWriter:
    """Writes spool units for the terminal runs of one campaign (module docstring for the rules)."""

    def __init__(
        self,
        spool_dir: Path,
        campaign_root: Path,
        campaign_id: str,
        *,
        sealed: bool,
        session_dirs: Sequence[str] = DEFAULT_SESSION_DIRS,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.spool_dir = Path(spool_dir)
        self.campaign_root = Path(campaign_root)
        self.campaign_id = campaign_id
        self.sealed = bool(sealed)
        dirs = list(session_dirs)
        # FINAL session files live under the seal; they are carried as bytes like any other source.
        from paper1.nvidia_campaign import SEALED_FINAL_LOG_SUBDIRS

        for sub in SEALED_FINAL_LOG_SUBDIRS:
            if sub not in dirs:
                dirs.append(sub)
        self.session_dirs = tuple(dirs)
        self.clock = clock
        self._errors = 0

    # ---- public ----

    def error_count(self) -> int:
        return self._errors

    def spool_pending(self, *, closing: bool = False) -> list[str]:
        """Write one unit per due run (ledger order) and, when ``closing``, the closing unit. Returns the
        unit names written. Never raises ``Exception``: a failure is recorded as an alarm and the call
        stops (the next call retries)."""
        written: list[str] = []
        run_id: str | None = None
        try:
            index = self._load_index()
            ledger_bytes = (self.campaign_root / _LEDGER_REL).read_bytes()
            ledger = json.loads(ledger_bytes)
            due: list[tuple[str, dict[str, Any], list[Any]]] = []
            runs = ledger.get("runs")
            for rid, entry in (runs.items() if type(runs) is dict else []):
                if type(entry) is not dict or entry.get("status") not in _TERMINAL_STATUSES:
                    continue
                attempts = entry.get("attempts")
                state = [entry["status"], entry.get("bundle_sha256"), len(attempts or [])]
                if index["runs"].get(rid) != state:
                    due.append((rid, entry, state))
            for rid, entry, state in due:
                run_id = rid
                written.append(self._write_unit(index, rid, entry, state))
            if closing:
                run_id = None
                written.append(self._write_unit(index, None, None, None))
        except Exception as exc:  # noqa: BLE001 (fail-open by ruling; KeyboardInterrupt is not an Exception)
            self._alarm(run_id, exc)
        return written

    def note_skipped(self, reason: str) -> None:
        """Record that a spool call was skipped on purpose (fail-open: an alarm, never an exception)."""
        self._alarm(None, SpoolSkipped(reason))

    # ---- alarms ----

    def _alarm(self, run_id: str | None, exc: BaseException) -> None:
        self._errors += 1
        line = (
            json.dumps(
                {
                    "utc": _utc(self.clock()),
                    "run_id": run_id,
                    "error_type": type(exc).__name__,
                    "message": str(exc)[:300],
                },
                sort_keys=True,
            )
            + "\n"
        )
        for target in (
            self.spool_dir / SPOOL_ERRORS_NAME,
            self.campaign_root / "logs" / SPOOL_ERRORS_NAME,
        ):
            with contextlib.suppress(Exception):
                target.parent.mkdir(parents=True, exist_ok=True)
                with target.open("a", encoding="utf-8") as handle:
                    handle.write(line)
                    handle.flush()
        # A2 final review I5: one console line for the operator, with the error type only (no message text,
        # no run id, no path: a FINAL file name never reaches the console).
        with contextlib.suppress(Exception):
            print(
                f"SPOOL ALARM: {type(exc).__name__} (counted in {SPOOL_ERRORS_NAME}; collection continues)",
                file=sys.stderr,
                flush=True,
            )

    # ---- index ----

    def _load_index(self) -> dict[str, Any]:
        path = self.spool_dir / SPOOL_INDEX_NAME
        if os.path.lexists(path):
            index = json.loads(path.read_bytes())
            if index.get("schema_version") != _INDEX_SCHEMA or index.get("campaign_id") != self.campaign_id:
                raise ValueError("spool index does not belong to this campaign")
        else:
            index = {
                "schema_version": _INDEX_SCHEMA,
                "campaign_id": self.campaign_id,
                "next_seq": 1,
                "runs": {},
                "sources": {},
                "files": {},
            }
        # A crash between a unit's rename and the index write leaves a complete unit the index does not
        # know yet: replay its inventory instead of writing its segments twice.
        pending = sorted(
            (seq, p)
            for p in self.spool_dir.glob("*.tar")
            if (seq := _unit_seq(p.name)) is not None and seq >= index["next_seq"]
        )
        for _seq, tar_path in pending:
            sidecar = tar_path.with_name(tar_path.name[: -len(".tar")] + ".inventory.json")
            _apply_inventory(index, json.loads(sidecar.read_bytes()))
        return index

    # ---- unit ----

    def _run_files(self, run_id: str, split: str | None) -> list[str]:
        root = "sealed-final" if split == "FINAL" else "raw"
        rels: list[str] = []
        for top in (f"{root}/{run_id}", f"runs/{run_id}"):
            base = self.campaign_root / top
            if base.is_dir() and not base.is_symlink():
                for dirpath, dirnames, filenames in os.walk(base, followlinks=False):
                    dirnames.sort()
                    for fname in sorted(filenames):
                        rels.append((Path(dirpath) / fname).relative_to(self.campaign_root).as_posix())
        kv_dir = self.campaign_root / "logs" / "kv-sampler"
        if kv_dir.is_dir():
            for fpath in sorted(kv_dir.iterdir()):
                n = fpath.name
                if n == f"{run_id}.jsonl" or (n.startswith(f"{run_id}.attempt") and n.endswith(".jsonl")):
                    rels.append(fpath.relative_to(self.campaign_root).as_posix())
        return rels

    def _session_files(self) -> list[str]:
        rels: list[str] = []
        for sub in self.session_dirs:
            base = self.campaign_root / sub
            if base.is_dir() and not base.is_symlink():
                for dirpath, dirnames, filenames in os.walk(base, followlinks=False):
                    dirnames.sort()
                    for fname in sorted(filenames):
                        rels.append((Path(dirpath) / fname).relative_to(self.campaign_root).as_posix())
        return rels

    def _write_unit(
        self,
        index: dict[str, Any],
        run_id: str | None,
        entry: dict[str, Any] | None,
        state: list[Any] | None,
    ) -> str:
        from paper1.nvidia_campaign import _stream_file_sha256_and_stat
        from paper1.nvidia_release import _rename_no_replace

        seq = int(index["next_seq"])
        name = f"{seq:04d}-{run_id if run_id is not None else _CLOSE_NAME}"
        root = self.campaign_root
        # Every source is (member name, kind, payload): "file" (path, size), "bytes" or "segment".
        members: dict[str, dict[str, Any]] = {}
        sources: dict[str, tuple[str, Any]] = {}
        segments: dict[str, dict[str, Any]] = {}
        whole_sources: dict[str, str] = {}

        def add_file(rel: str) -> None:
            _validate_member_name(rel)
            sha, size, _ino, _mt = _stream_file_sha256_and_stat(root / rel)
            members[rel] = {"sha256": sha, "size_bytes": size}
            sources[rel] = ("file", root / rel)

        def add_bytes(rel: str, data: bytes) -> None:
            _validate_member_name(rel)
            members[rel] = {"sha256": _sha256_bytes(data), "size_bytes": len(data)}
            sources[rel] = ("bytes", data)

        if run_id is not None:
            for rel in self._run_files(run_id, entry.get("split") if entry else None):
                add_file(rel)
        for rel in (_LEDGER_REL, _BUDGET_REL):
            if os.path.lexists(root / rel):
                add_bytes(rel, (root / rel).read_bytes())
        for rel in self._session_files():
            path = root / rel
            if rel.endswith(_APPEND_SUFFIXES):
                offset = int(index["sources"].get(rel, 0))
                seg = self._segment(path, offset)
                if seg is None:
                    continue
                length, sha = seg
                seg_name = f"segments/{rel}@{offset}"
                _validate_member_name(seg_name)
                members[seg_name] = {"sha256": sha, "size_bytes": length}
                sources[seg_name] = ("segment", (path, offset, length))
                segments[seg_name] = {"source": rel, "offset": offset, "length": length}
            else:
                data = path.read_bytes()
                sha = _sha256_bytes(data)
                if index["files"].get(rel) == sha:
                    continue
                add_bytes(rel, data)
                whole_sources[rel] = sha

        inventory = {
            "schema_version": SPOOL_UNIT_SCHEMA,
            "campaign_id": self.campaign_id,
            "seq": seq,
            "run_id": run_id,
            "split": entry.get("split") if entry else None,
            "status": entry.get("status") if entry else None,
            "bundle_sha256": entry.get("bundle_sha256") if entry else None,
            "sealed": self.sealed,
            "created_utc": _utc(self.clock()),
            "members": dict(sorted(members.items())),
            "segments": dict(sorted(segments.items())),
            "run_state": state,
            "whole_sources": whole_sources,
        }
        inv_bytes = _json_bytes(inventory)

        self.spool_dir.mkdir(parents=True, exist_ok=True)
        tar_final = self.spool_dir / f"{name}.tar"
        tar_part = self.spool_dir / f"{name}.tar.part"
        sha_final = self.spool_dir / f"{name}.sha256"
        inv_final = self.spool_dir / f"{name}.inventory.json"
        try:
            with tarfile.open(tar_part, "w") as tf:
                for member_name in sorted(sources):
                    kind, payload = sources[member_name]
                    size = int(members[member_name]["size_bytes"])
                    info = tarfile.TarInfo(name=member_name)
                    info.size = size
                    info.mode = 0o644
                    info.mtime = int(self.clock())
                    if kind == "file":
                        with open(payload, "rb") as stream:
                            tf.addfile(info, stream)
                    elif kind == "bytes":
                        tf.addfile(info, io.BytesIO(payload))
                    else:
                        path, offset, length = payload
                        tf.addfile(info, _PreadReader(path, offset, length))
                info = tarfile.TarInfo(name=UNIT_INVENTORY_MEMBER)
                info.size = len(inv_bytes)
                info.mode = 0o644
                info.mtime = int(self.clock())
                tf.addfile(info, io.BytesIO(inv_bytes))
            tar_sha = _file_sha256(tar_part)
            _atomic_replace_bytes(sha_final, f"{tar_sha}  {name}.tar\n".encode())
            _atomic_replace_bytes(inv_final, inv_bytes)
            with tar_part.open("rb") as handle:
                os.fsync(handle.fileno())
            _rename_no_replace(tar_part, tar_final)
            _fsync_dir(self.spool_dir)
        finally:
            if os.path.lexists(tar_part):
                with contextlib.suppress(OSError):
                    tar_part.unlink()
        _apply_inventory(index, inventory)
        _atomic_replace_bytes(self.spool_dir / SPOOL_INDEX_NAME, _json_bytes(index))
        return f"{name}.tar"

    @staticmethod
    def _segment(path: Path, offset: int) -> tuple[int, str] | None:
        """(length, sha256) of the bytes from ``offset`` to the last newline present at fstat time, or
        None when there is no complete line yet. A file that grows during the read is never refused."""
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
        try:
            size = os.fstat(fd).st_size
            if size < offset:
                raise ValueError(f"append file shrank below its spool offset: {path.name}")
            last_nl = -1
            pos = offset
            while pos < size:
                chunk = os.pread(fd, min(_CHUNK, size - pos), pos)
                if not chunk:
                    raise ValueError(f"append file shrank during read: {path.name}")
                idx = chunk.rfind(b"\n")
                if idx >= 0:
                    last_nl = pos + idx
                pos += len(chunk)
            if last_nl < 0:
                return None
            length = last_nl + 1 - offset
            hasher = hashlib.sha256()
            pos = offset
            end = offset + length
            while pos < end:
                chunk = os.pread(fd, min(_CHUNK, end - pos), pos)
                if not chunk:
                    raise ValueError(f"append file shrank during read: {path.name}")
                hasher.update(chunk)
                pos += len(chunk)
            return length, hasher.hexdigest()
        finally:
            os.close(fd)


class _PreadReader:
    """File-like reader of ``length`` bytes at ``offset`` of a file, for ``TarFile.addfile``."""

    def __init__(self, path: Path, offset: int, length: int) -> None:
        self._fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
        self._pos = offset
        self._end = offset + length

    def read(self, n: int = -1) -> bytes:
        remaining = self._end - self._pos
        if remaining <= 0:
            self.close()
            return b""
        want = remaining if n is None or n < 0 else min(n, remaining)
        data = os.pread(self._fd, want, self._pos)
        if not data:
            self.close()
            raise OSError("append file shrank during read")
        self._pos += len(data)
        return data

    def close(self) -> None:
        if self._fd >= 0:
            os.close(self._fd)
            self._fd = -1

    def __del__(self) -> None:
        with contextlib.suppress(Exception):
            self.close()


def _file_sha256(path: Path) -> str:
    hasher = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(_CHUNK), b""):
            hasher.update(chunk)
    return hasher.hexdigest()


def _apply_inventory(index: dict[str, Any], inv: Mapping[str, Any]) -> None:
    """The index is a function of the unit inventories: apply one unit's effect."""
    index["next_seq"] = int(inv["seq"]) + 1
    if inv.get("run_id") is not None and inv.get("run_state") is not None:
        index["runs"][inv["run_id"]] = inv["run_state"]
    for seg in (inv.get("segments") or {}).values():
        index["sources"][seg["source"]] = int(seg["offset"]) + int(seg["length"])
    index["files"].update(inv.get("whole_sources") or {})


def read_stop_request(spool_dir: Path) -> dict[str, object]:
    """The stop-after-run request in ``spool_dir``: ``{"state": "absent"|"valid"|"invalid", ...}``.
    lstat only; a symlink or any non-regular file is invalid. A valid file has the fixed token on its first
    line and a non-empty printable reason after it (the reason is the operator's own text)."""
    path = Path(spool_dir) / STOP_AFTER_RUN_NAME
    try:
        st = os.lstat(path)
    except FileNotFoundError:
        return {"state": "absent"}
    except OSError:
        return {"state": "invalid", "problem": "UNREADABLE"}
    if not stat.S_ISREG(st.st_mode):
        return {"state": "invalid", "problem": "NOT_A_REGULAR_FILE"}
    if st.st_size > 4096:
        return {"state": "invalid", "problem": "TOO_LARGE"}
    try:
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
        try:
            raw = os.read(fd, 4097)
        finally:
            os.close(fd)
        text = raw.decode("utf-8")
    except (OSError, UnicodeDecodeError):
        return {"state": "invalid", "problem": "UNREADABLE"}
    first, _, rest = text.partition("\n")
    if first.strip() != STOP_AFTER_RUN_TOKEN:
        return {"state": "invalid", "problem": "WRONG_OR_MISSING_TOKEN"}
    reason = " ".join(rest.split())
    if not reason:
        return {"state": "invalid", "problem": "MISSING_REASON"}
    if not reason.isprintable():
        return {"state": "invalid", "problem": "REASON_NOT_PRINTABLE"}
    return {"state": "valid", "reason": reason[:_STOP_REASON_MAX]}


def consume_stop_request(spool_dir: Path, *, now: float | None = None) -> str | None:
    """Rename the stop file to ``STOP_AFTER_RUN.consumed-<UTC>`` in the same directory so that a resume does
    not stop at once. Returns the new name, or None when the rename failed."""
    spool_dir = Path(spool_dir)
    stamp = datetime.fromtimestamp(time.time() if now is None else now, UTC).strftime("%Y%m%dT%H%M%SZ")
    src = spool_dir / STOP_AFTER_RUN_NAME
    for n in range(100):
        name = f"{STOP_AFTER_RUN_NAME}.consumed-{stamp}" + ("" if n == 0 else f"-{n}")
        dst = spool_dir / name
        if os.path.lexists(dst):
            continue
        try:
            os.rename(src, dst)
        except OSError:
            return None
        return name
    return None


def spool_status(spool_dir: Path, *, now: float) -> dict[str, object]:
    """Counts and age only: the number of units, the age of the newest one, the alarm count, and whether a
    stop-after-run request is present. No name, size or digest of any unit is returned."""
    spool_dir = Path(spool_dir)
    tars = [p for p in spool_dir.glob("*.tar") if _unit_seq(p.name) is not None] if spool_dir.is_dir() else []
    newest = max((p.stat().st_mtime for p in tars), default=None)
    errors_path = spool_dir / SPOOL_ERRORS_NAME
    errors = 0
    if errors_path.is_file():
        errors = sum(1 for line in errors_path.read_bytes().splitlines() if line.strip())
    return {
        "units": len(tars),
        "newest_unit_age_s": None if newest is None else max(0.0, now - newest),
        "spool_errors": errors,
        "stop_after_run_requested": os.path.lexists(spool_dir / STOP_AFTER_RUN_NAME),
        # "absent", "valid", or "invalid" (a bare touch, wrong token, no reason or a symlink: collect ignores it)
        "stop_after_run": str(read_stop_request(spool_dir)["state"]),
    }


# ---- offline verification (plan A2 Task 13) ----

_VERIFY_SCHEMA = "paper1-spool-verify-v1"
_EXPORT_COMPARED_TOPS = ("raw/", "sealed-final/", "runs/", "logs/kv-sampler/")


def _stream_member(tf: tarfile.TarFile, member: tarfile.TarInfo, hasher: Any | None = None) -> tuple[str, int]:
    stream = tf.extractfile(member)
    if stream is None:
        raise ValueError("non-regular member")
    sha = hashlib.sha256()
    total = 0
    for chunk in iter(lambda: stream.read(_CHUNK), b""):
        sha.update(chunk)
        if hasher is not None:
            hasher.update(chunk)
        total += len(chunk)
    return sha.hexdigest(), total


def _bundle_run(member_name: str) -> str | None:
    parts = member_name.split("/")
    if len(parts) == 3 and parts[0] in ("raw", "sealed-final") and parts[2] == "bundle.json":
        return parts[1]
    return None


def verify_spool(
    spool_dir: Path, *, archive: Path | None = None, sums: Path | None = None
) -> dict[str, object]:
    """Verify every unit of a spool offline (streaming, nothing extracted to disk). The result holds counts
    and problem codes only; a code names its unit by seq (``CODE:<seq>``), never by member, file or run."""
    spool_dir = Path(spool_dir)
    problems: list[str] = []
    units = sorted(
        (seq, p)
        for p in spool_dir.glob("*.tar")
        if (seq := _unit_seq(p.name)) is not None
    )
    sealed_units = 0
    # Per source: expected next offset and running hash of the concatenated segments (seq order).
    seg_next: dict[str, int] = {}
    seg_hash: dict[str, Any] = {}
    seg_last_seq: dict[str, int] = {}
    latest_member: dict[str, tuple[int, str]] = {}  # compared member -> (seq, sha) of the latest unit
    run_owned: dict[str, set[str]] = {}  # run -> compared members of its latest unit
    latest_bundle: dict[str, tuple[int, str]] = {}  # run -> (seq, bundle sha) of the latest unit with one
    last_ledger: dict[str, Any] | None = None
    seen_campaign_ids: dict[str, object] = {}
    expected_seq = 1
    for seq, tar_path in units:
        while expected_seq < seq:
            problems.append(f"SEQ_GAP:{expected_seq}")
            expected_seq += 1
        expected_seq = seq + 1
        stem = tar_path.name[: -len(".tar")]
        if not tar_path.name.startswith(f"{seq:04d}-"):
            problems.append(f"SEQ_NAME:{seq}")
        sha_file = tar_path.with_name(stem + ".sha256")
        tar_sha = _file_sha256(tar_path)
        try:
            if sha_file.read_text(encoding="utf-8").split() != [tar_sha, tar_path.name]:
                problems.append(f"TAR_SHA:{seq}")
        except OSError:
            problems.append(f"SHA_FILE:{seq}")
        try:
            digests: dict[str, tuple[str, int]] = {}
            inv_bytes: bytes | None = None
            ledger_bytes: bytes | None = None
            with tarfile.open(tar_path, "r:") as tf:
                for member in tf:
                    if not member.isfile():
                        problems.append(f"MEMBER_TYPE:{seq}")
                        continue
                    if member.name == UNIT_INVENTORY_MEMBER:
                        inv_bytes = tf.extractfile(member).read()  # type: ignore[union-attr]
                        continue
                    hasher = None
                    if member.name.startswith("segments/") and "@" in member.name:
                        # The running hash of a source's segments, in seq order (export cross-check).
                        source = member.name[len("segments/"):].rsplit("@", 1)[0]
                        hasher = seg_hash.setdefault(source, hashlib.sha256())
                    digests[member.name] = _stream_member(tf, member, hasher)
                    if member.name == _LEDGER_REL:
                        ledger_bytes = tf.extractfile(member).read()  # type: ignore[union-attr]
            if inv_bytes is None:
                problems.append(f"INVENTORY_MISSING:{seq}")
                continue
            inv = json.loads(inv_bytes)
            try:
                if tar_path.with_name(stem + ".inventory.json").read_bytes() != inv_bytes:
                    problems.append(f"SIDECAR:{seq}")
            except OSError:
                problems.append(f"SIDECAR:{seq}")
            if int(inv.get("seq", -1)) != seq:
                problems.append(f"SEQ_NAME:{seq}")
            if inv.get("sealed") is True:
                sealed_units += 1
            declared = inv.get("members") or {}
            if set(declared) != set(digests):
                problems.append(f"MEMBER_SET:{seq}")
            if any(
                name in digests
                and (digests[name][0] != meta.get("sha256") or digests[name][1] != meta.get("size_bytes"))
                for name, meta in declared.items()
            ):
                problems.append(f"MEMBER_DIGEST:{seq}")
            run_state = inv.get("run_state")
            if run_state is not None and (
                type(run_state) is not list
                or run_state[:2] != [inv.get("status"), inv.get("bundle_sha256")]
            ):
                problems.append(f"RUN_STATE:{seq}")
            if any(
                (declared.get(rel) or {}).get("sha256") != sha
                for rel, sha in (inv.get("whole_sources") or {}).items()
            ):
                problems.append(f"WHOLE_SOURCES:{seq}")
            if inv.get("campaign_id") != seen_campaign_ids.setdefault("first", inv.get("campaign_id")):
                problems.append(f"CAMPAIGN_ID:{seq}")
            for seg_name, seg in (inv.get("segments") or {}).items():
                if (
                    seg_name not in digests
                    or digests[seg_name][1] != int(seg["length"])
                    or seg_name != f"segments/{seg['source']}@{int(seg['offset'])}"
                ):
                    problems.append(f"SEGMENT_META:{seq}")
            # Segments: contiguous per source from offset 0.
            for seg in sorted((inv.get("segments") or {}).values(), key=lambda v: v["offset"]):
                source, offset, length = seg["source"], int(seg["offset"]), int(seg["length"])
                if offset != seg_next.get(source, 0):
                    problems.append(f"SEGMENT_GAP:{seq}")
                seg_next[source] = offset + length
                seg_last_seq[source] = seq
            # Run-file digests for the export cross-check and the ledger chain. The latest unit of a run is
            # authoritative for that run (A2 final review I3): an L5 rerun moves attempt 1's
            # failure-artifact.json to attempt-1/, so the earlier unit's members of the same run are dropped.
            unit_run = inv.get("run_id")
            if unit_run is not None:
                for name in run_owned.pop(unit_run, set()):
                    latest_member.pop(name, None)
                run_owned[unit_run] = set()
            for name, (sha, _size) in digests.items():
                if name.startswith(_EXPORT_COMPARED_TOPS):
                    latest_member[name] = (seq, sha)
                    if unit_run is not None:
                        run_owned[unit_run].add(name)
            ledger_runs: dict[str, Any] = {}
            if ledger_bytes is not None:
                ledger_runs = (json.loads(ledger_bytes).get("runs") or {})
                last_ledger = {"seq": seq, "runs": ledger_runs}
            run_id = inv.get("run_id")
            if run_id is not None:
                for name, (sha, _size) in digests.items():
                    if _bundle_run(name) == run_id:
                        latest_bundle[run_id] = (seq, sha)
                        entry = ledger_runs.get(run_id)
                        if type(entry) is not dict or entry.get("bundle_sha256") != sha:
                            problems.append(f"LEDGER_CHAIN:{seq}")
        except (tarfile.TarError, OSError, ValueError, KeyError, TypeError) as exc:
            del exc
            problems.append(f"UNIT_UNREADABLE:{seq}")
    if last_ledger is not None:
        for run_id, entry in last_ledger["runs"].items():
            bundle = entry.get("bundle_sha256") if type(entry) is dict else None
            if bundle is not None and run_id in latest_bundle and latest_bundle[run_id][1] != bundle:
                problems.append(f"LEDGER_CHAIN:{last_ledger['seq']}")
    cross: dict[str, object] | None = None
    if archive is not None:
        cross = _export_cross_check(archive, sums, latest_member, seg_hash, seg_next, seg_last_seq)
    problems = sorted(set(problems), key=lambda c: (int(c.rsplit(":", 1)[1]) if ":" in c else 0, c))
    invalid = bool(problems) or (cross is not None and bool(cross["mismatches"]))
    return {
        "schema_version": _VERIFY_SCHEMA,
        "status": "SPOOL_INVALID" if invalid else "SPOOL_VERIFIED",
        "units": len(units),
        "sealed_units": sealed_units,
        "problems": problems,
        "export_cross_check": cross,
    }


def _export_cross_check(
    archive: Path,
    sums: Path | None,
    latest_member: Mapping[str, tuple[int, str]],
    seg_hash: Mapping[str, Any],
    seg_total: Mapping[str, int],
    seg_last_seq: Mapping[str, int],
) -> dict[str, object]:
    """Compare the spool with an export archive: every run file against the export's digest, and per session
    source the SHA-256 of the concatenated segments against that of the same-length prefix of the export's
    file. Mutable snapshots (ledger, budget, receipts, seals) are not compared. Codes carry seq only."""
    from paper1.nvidia_campaign import verify_archive_against_sums

    mismatches: list[str] = []
    checked = 0
    if sums is None:
        return {"members_checked": 0, "mismatches": ["EXPORT_SUMS_REQUIRED:0"]}
    try:
        verify_archive_against_sums(Path(archive), Path(sums))
        with tarfile.open(Path(archive), "r:") as tf:
            inv_member = tf.extractfile("manifest/export-inventory.json")
            if inv_member is None:
                raise ValueError("no export inventory")
            files = json.loads(inv_member.read()).get("files") or {}
            for name, (seq, sha) in sorted(latest_member.items()):
                checked += 1
                if (files.get(name) or {}).get("sha256") != sha:
                    mismatches.append(f"EXPORT_MEMBER:{seq}")
            for source in sorted(seg_hash):
                checked += 1
                total = int(seg_total.get(source, 0))
                seq = seg_last_seq.get(source, 0)
                try:
                    stream = tf.extractfile(source)
                except KeyError:
                    stream = None
                if stream is None:
                    mismatches.append(f"EXPORT_SESSION:{seq}")
                    continue
                prefix = hashlib.sha256()
                left = total
                while left > 0:
                    chunk = stream.read(min(_CHUNK, left))
                    if not chunk:
                        break
                    prefix.update(chunk)
                    left -= len(chunk)
                if left > 0 or prefix.hexdigest() != seg_hash[source].hexdigest():
                    mismatches.append(f"EXPORT_SESSION:{seq}")
    except (OSError, ValueError, KeyError, tarfile.TarError):
        mismatches.append("EXPORT_UNVERIFIED:0")
    return {"members_checked": checked, "mismatches": sorted(set(mismatches))}
