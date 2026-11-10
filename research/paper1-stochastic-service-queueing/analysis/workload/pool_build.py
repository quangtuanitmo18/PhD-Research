"""Token-counted workload pool builder (offline; first user turns only)."""

from __future__ import annotations

import json
import os
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq

from analysis.workload.provenance import (
    WILDCHAT_REVISION,
    require_pinned_pyarrow,
    sha256_file,
)
from analysis.workload.records import PromptRecord
from analysis.workload.text_norm import normalize_text
from analysis.workload.wildchat_extract import dedupe_exact, extract_first_turn
from paper1.tokenization import count_chat_input_tokens

READ_COLUMNS = ["model", "timestamp", "toxic", "hashed_ip", "conversation"]
BATCH_SIZE = 2048
ROW_GROUP_SIZE = 65536
PARQUET_WRITE_SETTINGS: dict[str, Any] = {
    "compression": "zstd",
    "row_group_size": ROW_GROUP_SIZE,
    "version": "2.6",
    "data_page_version": "1.0",
    "write_statistics": True,
}
DROP_REASONS = ("toxic", "missing_hashed_ip", "no_user_turn", "empty_text", "non_english")

_SCHEMA = pa.schema(
    [
        ("unit_id", pa.string()),
        ("source", pa.string()),
        ("user_key", pa.string()),
        ("text", pa.string()),
        ("language", pa.string()),
        ("redacted", pa.bool_()),
        ("model", pa.string()),
        ("timestamp", pa.string()),
        ("l_tokens", pa.int64()),
    ]
)


@dataclass(frozen=True)
class PoolSummary:
    rows_read: int
    rows_kept: int
    exact_duplicates_removed: int
    drops: dict[str, int]
    pool_sha256: str
    pyarrow_version: str
    parquet_write_settings: dict[str, Any]
    inputs: list[dict[str, str]]
    source_revision: str


def classify_drop(row: Mapping[str, Any]) -> str | None:
    """Reason extract_first_turn returns None (mirrors its check order); None if kept."""
    if row.get("toxic"):
        return "toxic"
    if not row.get("hashed_ip"):
        return "missing_hashed_ip"
    first = next((t for t in row.get("conversation") or [] if t.get("role") == "user"), None)
    if first is None:
        return "no_user_turn"
    if not normalize_text(first.get("content") or ""):
        return "empty_text"
    if first.get("language") != "English":
        return "non_english"
    return None


def with_token_counts(
    records: Iterable[PromptRecord], count_tokens: Callable[[str], int]
) -> list[PromptRecord]:
    return [replace(r, l_tokens=int(count_tokens(r.text))) for r in records]


def qwen_count_tokens(snapshot_dir: Path) -> Callable[[str], int]:
    from transformers import AutoTokenizer  # lazy: optional dependency

    tokenizer = AutoTokenizer.from_pretrained(
        str(snapshot_dir), local_files_only=True, trust_remote_code=False
    )
    return lambda text: count_chat_input_tokens(tokenizer, text)


def _iter_rows(paths: Sequence[Path]) -> Iterator[dict[str, Any]]:
    for path in paths:
        pf = pq.ParquetFile(path)
        for batch in pf.iter_batches(batch_size=BATCH_SIZE, columns=READ_COLUMNS):
            yield from batch.to_pylist()


def build_pool(
    parquet_paths: Sequence[Path],
    count_tokens: Callable[[str], int],
    out_dir: Path,
    *,
    source_revision: str = WILDCHAT_REVISION,
) -> PoolSummary:
    require_pinned_pyarrow()
    out_dir = Path(out_dir)
    pool_path = out_dir / "pool.parquet"
    summary_path = out_dir / "pool-summary.json"
    for existing in (pool_path, summary_path):
        if existing.exists():
            raise FileExistsError(existing)
    inputs = sorted(
        ({"name": Path(p).name, "sha256": sha256_file(p)} for p in parquet_paths),
        key=lambda i: i["name"],
    )
    rows_read = 0
    drops = dict.fromkeys(DROP_REASONS, 0)
    extracted: list[PromptRecord] = []
    for row in _iter_rows(parquet_paths):
        rows_read += 1
        rec = extract_first_turn(row)
        if rec is None:
            drops[str(classify_drop(row))] += 1
        else:
            extracted.append(rec)
    kept, removed = dedupe_exact(extracted)
    counted = sorted(with_token_counts(kept, count_tokens), key=lambda r: r.unit_id)
    table = pa.Table.from_pylist([asdict(r) for r in counted], schema=_SCHEMA)
    out_dir.mkdir(parents=True, exist_ok=True)
    tmp_pool = out_dir / "pool.parquet.tmp"
    tmp_summary = out_dir / "pool-summary.json.tmp"
    pq.write_table(table, tmp_pool, **PARQUET_WRITE_SETTINGS)
    pool_sha256 = sha256_file(tmp_pool)
    os.replace(tmp_pool, pool_path)
    summary = PoolSummary(
        rows_read=rows_read,
        rows_kept=len(counted),
        exact_duplicates_removed=removed,
        drops=drops,
        pool_sha256=pool_sha256,
        pyarrow_version=pa.__version__,
        parquet_write_settings=dict(PARQUET_WRITE_SETTINGS),
        inputs=inputs,
        source_revision=source_revision,
    )
    tmp_summary.write_text(
        json.dumps(asdict(summary), sort_keys=True, indent=2) + "\n", encoding="utf-8"
    )
    os.replace(tmp_summary, summary_path)
    return summary
