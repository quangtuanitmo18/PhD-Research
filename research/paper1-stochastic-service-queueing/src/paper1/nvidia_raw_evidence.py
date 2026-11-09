"""Raw-evidence persistence primitives: write-once files and client clock descriptor."""

from __future__ import annotations

import hashlib
import os
import subprocess
import sys
import time
from pathlib import Path

RAW_EVIDENCE_SCHEMA = "paper1-nvidia-raw-evidence-v1"


def write_once(path: Path, data: bytes) -> str:
    """Atomically create ``path`` with ``data`` (never overwrite) and return its SHA-256 hex digest.

    Uses O_CREAT|O_EXCL|O_NOFOLLOW so an existing file, dangling symlink or live symlink raises
    ``FileExistsError`` and no symlink target is touched. The data is fully written and fsynced.
    """
    if type(data) is not bytes:
        raise TypeError(f"write_once data must be bytes, not {type(data).__name__}")
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW
    fd = os.open(path, flags, 0o644)
    try:
        view = memoryview(data)
        while view:
            written = os.write(fd, view)
            view = view[written:]
        os.fsync(fd)
    finally:
        os.close(fd)
    return hashlib.sha256(data).hexdigest()


def _read_boot_id_uncached(*, platform: str | None = None) -> str | None:
    """Best-effort host boot identifier; None on any failure or unsupported platform."""
    platform = sys.platform if platform is None else platform
    try:
        if platform == "darwin":
            proc = subprocess.run(
                ["sysctl", "-n", "kern.bootsessionuuid"],
                capture_output=True,
                text=True,
                timeout=2,
                check=False,
            )
            value = proc.stdout.strip() if proc.returncode == 0 else ""
        elif platform.startswith("linux"):
            value = Path("/proc/sys/kernel/random/boot_id").read_text(encoding="ascii").strip()
        else:
            return None
    except (OSError, subprocess.SubprocessError, UnicodeError):
        return None
    return value or None


_BOOT_ID_CACHE: list[str | None] = []


def _host_boot_id() -> str | None:
    if not _BOOT_ID_CACHE:
        _BOOT_ID_CACHE.append(_read_boot_id_uncached())
    return _BOOT_ID_CACHE[0]


def _clock_info(name: str) -> dict[str, object]:
    info = time.get_clock_info(name)
    return {
        "implementation": info.implementation,
        "monotonic": info.monotonic,
        "adjustable": info.adjustable,
        "resolution": info.resolution,
    }


def client_clock_descriptor() -> dict[str, object]:
    """Descriptive-only identity of the client perf_counter clock domain.

    Never wired into ``client_clock_domain_id`` (which gates cross-clock comparisons).
    """
    boot_id = _host_boot_id()
    pid = os.getpid()
    return {
        "source": "time.perf_counter_ns",
        "perf_counter_info": _clock_info("perf_counter"),
        "monotonic_info": _clock_info("monotonic"),
        "host_boot_id": boot_id,
        "pid": pid,
        "domain_id": f"perf_counter:{boot_id or 'unknown-boot'}:{pid}",
    }
