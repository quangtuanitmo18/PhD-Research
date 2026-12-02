"""Which disk a test's ``tmp_path`` must be on (reviewer ruling of 2026-12-02, K5).

Five D4 tests failed in T9 on image 2k (docs/evidence/t9-2k-2026-12-01) because their basetemp was the
pod's network volume (fuse, ``persist()`` 75-280 ms). The K1-K4 checks (docs/evidence/k1-k5-2026-12-02)
showed why: each assumes that a file write in ``tmp_path`` is fast.

- the two late-stop tests (S1-S2, the ceiling during await) give the run a 0.1-0.3 s budget, and the
  synchronous writes before the first request (the launcher lock with fsync, the budget record at the
  watchdog start and at ``stage_boundary``) take more than that on a slow disk;
- the closed-loop stop test's fake engine appends its admission trace to ``tmp_path`` under its own lock
  on every request, so a slow disk bounds the fake server, not the client.

``@pytest.mark.basetemp_disk("local")`` states the need. Before such a test runs, a probe writes three
small files in ``tmp_path`` the way ``persist()`` does (write, fsync, replace). If the median is above
``LOCAL_DISK_PERSIST_MS`` the test fails in setup with the measured value, so a wrong basetemp shows as
itself, not as a test failure with another signature. On a local disk the probe takes about 1 ms.
"""

from __future__ import annotations

import os
import statistics
import time
from collections.abc import Callable
from pathlib import Path

MARKER = "basetemp_disk"
LOCAL = "local"
LOCAL_DISK_PERSIST_MS = 20.0  # local disks: 0.2-1.5 ms (T9 container disk); the network volume: 75-280 ms
PROBE_FILES = 3


def persist_probe_ms(directory: Path) -> float:
    """Median time in ms of ``PROBE_FILES`` small persists (write, flush, fsync, replace) in ``directory``."""
    samples = []
    for i in range(PROBE_FILES):
        tmp = directory / f".basetemp-disk-probe-{i}.tmp"
        dst = directory / f".basetemp-disk-probe-{i}"
        t0 = time.perf_counter()
        with open(tmp, "wb") as handle:
            handle.write(b"x" * 512)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, dst)
        samples.append((time.perf_counter() - t0) * 1e3)
        dst.unlink()
    return statistics.median(samples)


def local_disk_problem(directory: Path, *, probe: Callable[[Path], float] = persist_probe_ms,
                       limit_ms: float | None = None) -> str | None:
    """None when ``directory`` behaves as a local disk; otherwise the reason, with the measured value."""
    limit_ms = LOCAL_DISK_PERSIST_MS if limit_ms is None else limit_ms
    measured = probe(directory)
    if measured <= limit_ms:
        return None
    return (f"this test needs its basetemp on a local disk (@pytest.mark.{MARKER}({LOCAL!r})): a persist in "
            f"{directory} took {measured:.1f} ms (median of {PROBE_FILES}), above {limit_ms:.0f} ms. Run it with "
            f"--basetemp on the container disk (e.g. /root/...), not on a network volume; see tests/basetemp_disk.py")
