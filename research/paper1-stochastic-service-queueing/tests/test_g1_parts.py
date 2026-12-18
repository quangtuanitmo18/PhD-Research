"""G1 coverage (reviewer round 37, item 1): every tracked ``tests/**/test_*.py`` file is in exactly one G1 part.

G1 of 2026-12-15/17 ran part lists that left out 11 tracked test files (found in Task 16). The part lists now live
in ``tests/g1_parts.txt``; this test compares them with ``git ls-files``.
"""

from __future__ import annotations

import subprocess
from collections import Counter
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[1]
PARTS_FILE = PROJECT / "tests" / "g1_parts.txt"
PARTS = ("part1", "part2", "part3", "part4", "part5", "serial")


def _parts() -> list[tuple[str, str]]:
    rows = []
    for line in PARTS_FILE.read_text(encoding="utf-8").splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        part, path = line.split()
        rows.append((part, path))
    return rows


def _tracked_test_files() -> set[str]:
    out = subprocess.run(
        ["git", "ls-files", "-z", "tests"], cwd=PROJECT, capture_output=True, check=True, text=True,
    ).stdout
    names = [n for n in out.split("\0") if n]
    return {n for n in names if n.endswith(".py") and Path(n).name.startswith("test_")}


def test_every_tracked_test_file_is_in_exactly_one_g1_part() -> None:
    rows = _parts()
    assert {part for part, _ in rows} <= set(PARTS), sorted({part for part, _ in rows} - set(PARTS))
    counts = Counter(path for _, path in rows)
    assert not [p for p, n in counts.items() if n > 1], sorted(p for p, n in counts.items() if n > 1)
    tracked = _tracked_test_files()
    listed = set(counts)
    assert not tracked - listed, f"tracked test files in no G1 part: {sorted(tracked - listed)}"
    assert not listed - tracked, f"G1 part entries that are not tracked test files: {sorted(listed - tracked)}"
