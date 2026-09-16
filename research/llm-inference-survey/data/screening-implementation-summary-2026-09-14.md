# Cross-database screening implementation — 2026-09-14

User approval: `duyệt screening cuối`.

## Locked input

- Proposal: `cross-database-master-screening-proposals-2026-09-12.csv`
- SHA-256: `72152dc3c518dfa5bf1a2b4a00d0f387ef475ce12fc91015aa9addcc7de8760a`
- Clusters: 5,682

## Applied decisions

- Existing-corpus duplicates: 70
- Full-text included: 37
- Full-text excluded: 3
- Title/abstract included: 788
- Title/abstract excluded: 3,986
- Pending manual review: 798

`PENDING_REVIEW` records deliberately retain an empty `final_decision`. They are not treated as exclusions and are outside the full-text denominator until manually resolved.

## Updated artifacts

- All 5,965 source-sheet rows received either an approved decision, an existing-corpus duplicate link, or an explicit pending marker.
- `literature-matrix.csv` now contains 6,019 review-corpus records plus one PRISMA method reference.
- `search-log.csv` now contains 82 routes (74 completed and eight failed).
- `prisma-counts.json` reports 6,979 route exports, 960 duplicates removed and 6,019 unique records.
- 948 reports reached the full-text stage: 160 assessed (145 included, 15 excluded) and 788 awaiting retrieval or assessment.
- `fulltext-retrieval-requests.csv` contains the 12 previously resolved requests plus 200 new prioritized requests.

## Remaining gate work

1. Manually resolve the 798 uncertain title/abstract records.
2. Retrieve and assess all 788 eligible full texts; the first 200 are only a working priority order.
3. Import the 37 new full-text inclusions into Zotero and backfill Zotero/BibLaTeX keys.
4. Re-run claim and gap synthesis after the newly included evidence is linked to claims.

The application command was run twice and produced identical checksums for the matrix, search log, retrieval manifest and all five source sheets.
