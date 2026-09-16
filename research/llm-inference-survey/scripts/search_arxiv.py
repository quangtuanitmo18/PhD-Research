#!/usr/bin/env python3
"""Run reproducible arXiv searches and save metadata plus abstracts as JSON."""

from __future__ import annotations

import argparse
import json
import re
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
API_URL = "https://export.arxiv.org/api/query"
USER_AGENT = "LLM-Inference-Survey/1.0 (PhD literature review)"
NS = {
    "atom": "http://www.w3.org/2005/Atom",
    "opensearch": "http://a9.com/-/spec/opensearch/1.1/",
    "arxiv": "http://arxiv.org/schemas/atom",
}

ROUTES = {
    "SF1": '(all:"large language model" OR all:"large language models" OR all:LLM) AND (all:inference OR all:serving) AND (all:"service time" OR all:"service-time distribution" OR all:stochastic OR all:"latency model") AND (all:token OR all:tokens OR all:prefill OR all:decode OR all:"output length")',
    "SF2": '(all:"large language model" OR all:"large language models" OR all:LLM) AND (all:inference OR all:serving) AND (all:queue OR all:queueing OR all:scheduling OR all:batching OR all:"continuous batching") AND (all:latency OR all:throughput OR all:contention OR all:"KV cache")',
    "SF3": '(all:"large language model" OR all:"large language models" OR all:LLM) AND (all:inference OR all:serving) AND (all:degradation OR all:degraded OR all:"fail-slow" OR all:throttling OR all:contention OR all:recovery OR all:brownout OR all:"memory pressure") AND (all:performance OR all:latency OR all:throughput OR all:reliability)',
    "SF4": '(all:"LLM inference" OR all:"LLM serving") AND (all:reliability OR all:availability OR all:performability) AND (all:Markov OR all:"semi-Markov" OR all:"random environment" OR all:repair OR all:recovery OR all:"state-dependent")',
    "SF5": '(all:"large language model" OR all:"large language models" OR all:LLM) AND (all:workflow OR all:pipeline OR all:agentic OR all:"multi-stage") AND (all:latency OR all:performance OR all:reliability OR all:"completion time" OR all:deadline) AND (all:composition OR all:serial OR all:"fork-join" OR all:retry OR all:queue OR all:queueing)',
}
ROUTE_RQ = {"SF1": "RQ1", "SF2": "RQ2", "SF3": "RQ3", "SF4": "RQ3", "SF5": "RQ4"}


def _text(element: ET.Element | None) -> str:
    return " ".join((element.text if element is not None else "").split())


def build_query(base_query: str, *, start_date: str, end_date: str) -> str:
    start = start_date.replace("-", "") + "0000"
    end = end_date.replace("-", "") + "2359"
    return f"({base_query}) AND submittedDate:[{start} TO {end}]"


def annotate_records(records: list[dict[str, object]], route: str) -> list[dict[str, object]]:
    return [
        {
            **record,
            "query_id": f"{route}-ARXIV-EN-001",
            "query_family": route,
            "mapped_rq": ROUTE_RQ[route],
        }
        for record in records
    ]


def parse_atom_feed(document: str) -> tuple[int, list[dict[str, object]]]:
    root = ET.fromstring(document)
    total_text = root.findtext("opensearch:totalResults", default="0", namespaces=NS)
    records: list[dict[str, object]] = []
    for entry in root.findall("atom:entry", NS):
        identifier = _text(entry.find("atom:id", NS)).rsplit("/", 1)[-1]
        arxiv_id = re.sub(r"v\d+$", "", identifier)
        links = {
            link.get("type", ""): link.get("href", "")
            for link in entry.findall("atom:link", NS)
            if link.get("href")
        }
        records.append(
            {
                "arxiv_id": arxiv_id,
                "versioned_id": identifier,
                "title": _text(entry.find("atom:title", NS)),
                "abstract": _text(entry.find("atom:summary", NS)),
                "authors": [
                    _text(author.find("atom:name", NS))
                    for author in entry.findall("atom:author", NS)
                ],
                "published": _text(entry.find("atom:published", NS)),
                "updated": _text(entry.find("atom:updated", NS)),
                "categories": [category.get("term", "") for category in entry.findall("atom:category", NS)],
                "primary_category": (entry.find("arxiv:primary_category", NS).get("term", "") if entry.find("arxiv:primary_category", NS) is not None else ""),
                "doi": _text(entry.find("arxiv:doi", NS)),
                "url": f"https://arxiv.org/abs/{arxiv_id}",
                "pdf_url": links.get("application/pdf", f"https://arxiv.org/pdf/{arxiv_id}"),
            }
        )
    return int(total_text), records


def fetch_page(query: str, *, start: int, page_size: int, timeout: float) -> tuple[int, list[dict[str, object]]]:
    parameters = urllib.parse.urlencode(
        {
            "search_query": query,
            "start": start,
            "max_results": page_size,
            "sortBy": "submittedDate",
            "sortOrder": "descending",
        }
    )
    request = urllib.request.Request(f"{API_URL}?{parameters}", headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return parse_atom_feed(response.read().decode("utf-8", errors="replace"))


def fetch_route(query: str, *, page_size: int, delay: float, timeout: float) -> tuple[int, list[dict[str, object]]]:
    total, first_page = fetch_page(query, start=0, page_size=page_size, timeout=timeout)
    records = list(first_page)
    for start in range(page_size, total, page_size):
        time.sleep(delay)
        _, page = fetch_page(query, start=start, page_size=page_size, timeout=timeout)
        if not page:
            break
        records.extend(page)
    unique = {str(record["arxiv_id"]): record for record in records}
    return total, list(unique.values())


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--route", choices=sorted(ROUTES), action="append")
    parser.add_argument("--start-date", default="2022-01-01")
    parser.add_argument("--end-date", default="2026-09-10")
    parser.add_argument("--page-size", type=int, default=100)
    parser.add_argument("--delay", type=float, default=3.1)
    parser.add_argument("--timeout", type=float, default=60.0)
    parser.add_argument("--output-dir", type=Path, default=ROOT / "inputs" / "database-exports")
    args = parser.parse_args()

    args.output_dir.mkdir(parents=True, exist_ok=True)
    for route in args.route or sorted(ROUTES):
        query = build_query(ROUTES[route], start_date=args.start_date, end_date=args.end_date)
        total, records = fetch_route(query, page_size=args.page_size, delay=args.delay, timeout=args.timeout)
        records = annotate_records(records, route)
        payload = {
            "database": "arXiv",
            "query_id": f"{route}-ARXIV-EN-001",
            "query_family": route,
            "mapped_rq": ROUTE_RQ[route],
            "retrieval_mode": "FULL_EXPORT",
            "search_date": datetime.now(timezone.utc).date().isoformat(),
            "start_date": args.start_date,
            "end_date": args.end_date,
            "query": query,
            "total_results": total,
            "exported_records": len(records),
            "records": records,
        }
        output = args.output_dir / f"arxiv-{route.lower()}-{args.end_date}.json"
        output.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"{route}: total={total}; exported={len(records)}; output={output}")


if __name__ == "__main__":
    main()
