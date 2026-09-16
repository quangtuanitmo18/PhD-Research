#!/usr/bin/env python3
"""Fetch CyberLeninka abstract metadata for the pending screening sheet."""

from __future__ import annotations

import argparse
import csv
import html
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from html.parser import HTMLParser
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


class _DescriptionParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.description = ""

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag.casefold() != "meta" or self.description:
            return
        values = {key.casefold(): value or "" for key, value in attrs}
        if values.get("name", "").casefold() == "description":
            self.description = html.unescape(values.get("content", "")).strip()


def extract_meta_description(document: str) -> str:
    parser = _DescriptionParser()
    parser.feed(document)
    return parser.description


def fetch_description(url: str, timeout: float) -> tuple[str, str]:
    request = urllib.request.Request(
        url,
        headers={"User-Agent": "Mozilla/5.0 (compatible; PhD-literature-review/1.0)"},
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            document = response.read().decode("utf-8", errors="replace")
        description = extract_meta_description(document)
        return description, "FETCHED" if description else "NO_DESCRIPTION"
    except Exception as error:  # preserve the row and record retrieval failure
        return "", f"FAILED:{type(error).__name__}"


def enrich(path: Path, workers: int, timeout: float) -> tuple[int, int]:
    with path.open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        if not reader.fieldnames:
            raise ValueError("screening CSV has no header")
        fields = list(reader.fieldnames)
        rows = list(reader)

    for field in ("abstract", "abstract_fetch_status"):
        if field not in fields:
            fields.append(field)

    targets = {
        index: row["url"]
        for index, row in enumerate(rows)
        if row.get("url") and not row.get("abstract", "").strip()
    }
    with ThreadPoolExecutor(max_workers=workers) as executor:
        futures = {
            executor.submit(fetch_description, url, timeout): index
            for index, url in targets.items()
        }
        for future in as_completed(futures):
            index = futures[future]
            abstract, status = future.result()
            rows[index]["abstract"] = abstract
            rows[index]["abstract_fetch_status"] = status

    temporary = path.with_suffix(path.suffix + ".tmp")
    with temporary.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    temporary.replace(path)

    fetched = sum(row.get("abstract_fetch_status") == "FETCHED" for row in rows)
    failed = sum(row.get("abstract_fetch_status", "").startswith("FAILED:") for row in rows)
    return fetched, failed


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--screening",
        type=Path,
        default=ROOT / "data" / "database-screening-cyberleninka-2026-09-08.csv",
    )
    parser.add_argument("--workers", type=int, default=6)
    parser.add_argument("--timeout", type=float, default=30.0)
    args = parser.parse_args()
    fetched, failed = enrich(args.screening, args.workers, args.timeout)
    print(f"abstracts_fetched={fetched}; fetch_failures={failed}")


if __name__ == "__main__":
    main()
