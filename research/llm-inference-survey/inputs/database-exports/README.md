# Raw database exports

This directory stores immutable, date-stamped exports exactly as retrieved from each database. Do not edit an export after screening starts; create a new dated file for a rerun.

Current files:

- `cyberleninka-2026-09-08.json`: six complete result-page exports (SF1--SF6), 91 route-level records. The file also stores route queries and result counts.
- `acm-sf1-2026-09-10.json` through `acm-sf6-2026-09-10.json`: immutable route exports from ACM Digital Library abstract-field searches. The six routes contain 872 route-level records.
- `acm-2026-09-10.json`: derived combined ACM file used to prepare the screening sheet; 810 unique DOI/title records before human screening.
- `ieee-2026-09-10/`: immutable page-level IEEE CSV downloads for SF2--SF6. `ieee-sf1-2026-09-10.csv` through `ieee-sf6b-2026-09-10.csv` are route-level merged copies; `ieee-2026-09-10.json` is the derived common-format input with 1,623 route records and 1,467 unique DOI/title records.
- `arxiv-sf1-2026-09-10.json` through `arxiv-sf5-2026-09-10.json`: official arXiv API route exports. `arxiv-2026-09-10.json` combines 3,686 route records representing 3,420 unique arXiv IDs.
- `sciencedirect-sf1-page1-2026-09-10.json` and `sciencedirect-sf1-page2-2026-09-10.json`: accessible result-card captures through ITMO MyLOFT. `sciencedirect-sf1-2026-09-10.json` contains 183 of 185 reported unique cards and is explicitly marked `PLATFORM_CAP`.

Still unavailable:

- eLIBRARY export, because the site returned HTTP 403.

Scopus and Web of Science are deliberately outside the mandatory source set for this working version. SpringerLink remains a targeted publisher/metadata-verification source rather than a PRISMA database route.

For every export, preserve the original platform file and record query, date, filters, total results, exported results, any export cap, and authentication/access failure in the search log.
Routes awaiting screening integration are recorded in `data/pending-search-routes-2026-09-10.csv`; this keeps their audit metadata without changing the frozen PRISMA checkpoint prematurely.
