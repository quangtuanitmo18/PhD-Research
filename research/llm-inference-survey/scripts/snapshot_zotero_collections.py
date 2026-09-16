#!/usr/bin/env python3
"""Save a dated, read-only snapshot of the survey's Zotero collections."""

from __future__ import annotations

import argparse
import json
import urllib.parse
import urllib.request
from datetime import date
from pathlib import Path


COLLECTIONS = {
    "included_evidence": "5LP4WXCX",
    "manuscript_citations": "VALZZPIQ",
    "core_papers": "YVM275HG",
}


def fetch_collection(base_url: str, key: str) -> list[dict]:
    records: list[dict] = []
    start = 0
    while True:
        query = urllib.parse.urlencode({"limit": 100, "start": start, "include": "data"})
        url = f"{base_url}/api/users/0/collections/{key}/items?{query}"
        request = urllib.request.Request(url, headers={"Zotero-API-Version": "3"})
        with urllib.request.urlopen(request, timeout=10) as response:
            batch = json.load(response)
            total = int(response.headers.get("Total-Results", len(batch)))
        records.extend(batch)
        start += len(batch)
        if not batch or start >= total:
            return records


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://127.0.0.1:23119")
    parser.add_argument(
        "--output",
        type=Path,
        default=Path(__file__).resolve().parents[1] / "data"
        / f"zotero-collection-snapshot-{date.today().isoformat()}.json",
    )
    args = parser.parse_args()
    snapshot = {
        "snapshot_date": date.today().isoformat(),
        "collections": {},
    }
    for name, key in COLLECTIONS.items():
        items = fetch_collection(args.base_url, key)
        snapshot["collections"][name] = {
            "collection_key": key,
            "total_items": len(items),
            "bibliographic_items": sum(
                item.get("data", {}).get("itemType") not in {"attachment", "note"}
                for item in items
            ),
            "items": items,
        }
    args.output.write_text(
        json.dumps(snapshot, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    counts = ", ".join(
        f"{name}={data['bibliographic_items']}"
        for name, data in snapshot["collections"].items()
    )
    print(f"Zotero collection snapshot saved: {args.output}; {counts}")


if __name__ == "__main__":
    main()
