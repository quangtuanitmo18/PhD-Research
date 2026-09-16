#!/usr/bin/env python3
"""Create a verified metadata sidecar for ScienceDirect screening records."""

from __future__ import annotations

import argparse
import csv
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path


FIELDS = [
    "title", "url", "pii", "doi", "year", "verified_title", "authors",
    "abstract", "elsevier_status", "openalex_status",
]


def clean(value: object) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()


def extract_pii(url: str) -> str:
    match = re.search(r"/pii/([A-Za-z0-9]+)", url)
    return match.group(1) if match else ""


def parse_elsevier_payload(payload: dict[str, object]) -> dict[str, str]:
    response = payload.get("full-text-retrieval-response", {})
    core = response.get("coredata", {}) if isinstance(response, dict) else {}
    if not isinstance(core, dict):
        core = {}
    cover_date = clean(core.get("prism:coverDate", ""))
    year_match = re.search(r"\b(?:19|20)\d{2}\b", cover_date)
    return {
        "doi": clean(core.get("prism:doi", "")).casefold(),
        "year": year_match.group(0) if year_match else "",
        "verified_title": clean(core.get("dc:title", "")),
        "authors": "",
        "abstract": "",
    }


def invert_abstract(inverted: object) -> str:
    if not isinstance(inverted, dict):
        return ""
    positioned: list[tuple[int, str]] = []
    for word, positions in inverted.items():
        if not isinstance(positions, list):
            continue
        positioned.extend((position, str(word)) for position in positions if isinstance(position, int))
    return " ".join(word for _, word in sorted(positioned))


def parse_openalex_payload(payload: dict[str, object]) -> dict[str, str]:
    authorships = payload.get("authorships", [])
    authors: list[str] = []
    if isinstance(authorships, list):
        for item in authorships:
            if not isinstance(item, dict):
                continue
            author = item.get("author", {})
            if isinstance(author, dict) and clean(author.get("display_name", "")):
                authors.append(clean(author.get("display_name", "")))
    return {
        "doi": clean(payload.get("doi", "")).removeprefix("https://doi.org/").casefold(),
        "year": clean(payload.get("publication_year", "")),
        "verified_title": clean(payload.get("title", "")),
        "authors": "; ".join(authors),
        "abstract": invert_abstract(payload.get("abstract_inverted_index")),
    }


def merge_metadata(record: dict[str, str], enrichment: dict[str, str]) -> dict[str, str]:
    merged = dict(record)
    for target, source in (
        ("title", "verified_title"),
        ("authors", "authors"),
        ("year", "year"),
        ("doi", "doi"),
        ("abstract", "abstract"),
    ):
        if not clean(merged.get(target, "")) and clean(enrichment.get(source, "")):
            merged[target] = clean(enrichment[source])
    return merged


def fetch_json(url: str, attempts: int = 3) -> dict[str, object]:
    request = urllib.request.Request(
        url,
        headers={"Accept": "application/json", "User-Agent": "LLM-Inference-Survey-Metadata/1.0"},
    )
    for attempt in range(attempts):
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                return json.load(response)
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError):
            if attempt + 1 == attempts:
                raise
            time.sleep(1.5 * (attempt + 1))
    return {}


def enrich_record(record: dict[str, str]) -> dict[str, str]:
    title = clean(record.get("title", ""))
    url = clean(record.get("url", ""))
    pii = extract_pii(url)
    output = {field: "" for field in FIELDS}
    output.update({"title": title, "url": url, "pii": pii})
    if not pii:
        output["elsevier_status"] = "MISSING_PII"
        output["openalex_status"] = "NOT_ATTEMPTED"
        return output

    try:
        elsevier = parse_elsevier_payload(fetch_json(
            f"https://api.elsevier.com/content/article/pii/{urllib.parse.quote(pii)}"
        ))
        output.update(elsevier)
        output["elsevier_status"] = "VERIFIED"
    except Exception as error:  # Preserve the record and expose retrieval failure.
        output["elsevier_status"] = f"FAILED:{type(error).__name__}"
        output["openalex_status"] = "NOT_ATTEMPTED"
        return output

    doi = output["doi"]
    if not doi:
        output["openalex_status"] = "MISSING_DOI"
        return output
    try:
        openalex = parse_openalex_payload(fetch_json(
            "https://api.openalex.org/works/https://doi.org/" + urllib.parse.quote(doi, safe="")
        ))
        for key in ("doi", "year", "verified_title", "authors", "abstract"):
            if not output.get(key) and openalex.get(key):
                output[key] = openalex[key]
        output["openalex_status"] = "VERIFIED"
    except Exception as error:
        output["openalex_status"] = f"FAILED:{type(error).__name__}"
    return output


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--workers", type=int, default=4)
    args = parser.parse_args()

    with args.input.open(encoding="utf-8-sig", newline="") as handle:
        records = list(csv.DictReader(handle))
    with ThreadPoolExecutor(max_workers=max(1, args.workers)) as executor:
        enriched = list(executor.map(enrich_record, records))

    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=FIELDS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(enriched)
    print(json.dumps({
        "records": len(enriched),
        "elsevier_verified": sum(row["elsevier_status"] == "VERIFIED" for row in enriched),
        "openalex_verified": sum(row["openalex_status"] == "VERIFIED" for row in enriched),
        "abstracts": sum(bool(row["abstract"]) for row in enriched),
    }, sort_keys=True))


if __name__ == "__main__":
    main()
