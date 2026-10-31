"""Recompute the non-authoritative V10 residence scope fingerprint.

Base paths are project-relative. Include every regular non-symlink file below
the V10 root plus exactly the three export artifacts and exporter listed below.
Each record is [relative_posix_path, sha256(raw_file_bytes)], sorted by path.
SHA-256 hashes UTF-8 compact JSON (ensure_ascii=False, separators=(',', ':'))
with no trailing newline. This is a scope-audit summary only: the diagnostic's
56 explicit source/export pins remain the authoritative provenance checks.
"""

import hashlib
import json
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[1]
V10_ROOT = PROJECT / "data/interim/mei-overhead-prepared-20261012-seed11-v10"
EXTRAS = (
    PROJECT / "results/derived/mei-v10-mlx-instrumented-v1/manifest.json",
    PROJECT / "results/derived/mei-v10-mlx-instrumented-v1/timing-rows.jsonl",
    PROJECT / "results/derived/mei-v10-mlx-instrumented-v1/README.md",
    PROJECT / "src/paper1/mlx_instrumented_timing_export.py",
)


def sha256(raw):
    return hashlib.sha256(raw).hexdigest()


def fingerprint(project=PROJECT):
    root = project / V10_ROOT.relative_to(PROJECT)
    root_files = [path for path in root.rglob("*") if path.is_file() and not path.is_symlink()]
    paths = root_files + [project / path.relative_to(PROJECT) for path in EXTRAS]
    if not all(path.is_file() and not path.is_symlink() for path in paths):
        raise ValueError("fingerprint scope has a missing or symlinked file")
    records = [[path.relative_to(project).as_posix(), sha256(path.read_bytes())] for path in paths]
    records.sort(key=lambda record: record[0])
    serialized = json.dumps(records, ensure_ascii=False, separators=(",", ":"),
                            allow_nan=False).encode("utf-8")
    return {"scope": {"v10_root_regular_files": len(root_files), "export_files": 3,
                      "exporter_files": 1}, "file_count": len(records),
            "sha256": sha256(serialized)}


if __name__ == "__main__":
    print(json.dumps(fingerprint(), sort_keys=True))
