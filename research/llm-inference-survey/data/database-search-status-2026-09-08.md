# Direct database search status — 2026-09-08

## Completed but not yet integrated

- CyberLeninka: six SF1--SF6 Russian-language routes completed as full exports.
- Route-level results: 91.
- Unique titles across routes: 86.
- Already present in the literature matrix: 1.
- New records awaiting the researcher's title/abstract decision: 85.
- Raw export: `inputs/database-exports/cyberleninka-2026-09-08.json`.
- Decision sheet: `data/database-screening-cyberleninka-2026-09-08.csv`.
- CyberLeninka title/abstract review is complete as a recommendation set: 62 exclusions, 23 full-text reviews and one duplicate. Full text was retrieved for 22/23 candidates; the full-text recommendation set contains 14 inclusions, eight exclusions and one retrieval-pending record. Human `final_decision` values remain deliberately blank.
- ACM Digital Library: six SF1--SF6 abstract-field routes completed on 2026-09-10 as full exports, with 872 route-level records and 810 unique DOI/title records.
- ACM title/abstract recommendation set: 66 full-text reviews, 721 exclusions, 22 known-corpus duplicates and one same-title publication-version pair. Human `final_decision` values remain deliberately blank.
- ACM raw exports: `inputs/database-exports/acm-sf1-2026-09-10.json` through `acm-sf6-2026-09-10.json`; combined screening input: `inputs/database-exports/acm-2026-09-10.json`.
- ACM decision sheet: `data/database-screening-acm-2026-09-10.csv`; compact review list: `data/acm-screening-review-2026-09-10.md`.
- IEEE Xplore: seven SF1--SF6 routes completed on 2026-09-10 through ITMO institutional access. The export contains 1,623 route records and 1,467 unique DOI/title candidates; nine match the frozen corpus. Raw page CSVs, merged route CSVs, the common JSON file and `data/database-screening-ieee-2026-09-10.csv` are preserved.
- arXiv: five official-API full exports for SF1--SF5 completed on 2026-09-10. The routes contain 3,686 records and 3,420 unique arXiv IDs. `data/database-screening-arxiv-2026-09-10.csv` contains 3,419 normalized candidates, 59 of which match the frozen corpus.
- ScienceDirect: an ITMO MyLOFT title/abstract/keywords route for SF1 reported 185 results. The accessible result representation yielded 183 unique cards, so this route is recorded as `PLATFORM_CAP`, not `FULL_EXPORT`. It is supplementary and has its own screening sheet.
- SpringerLink: a targeted publisher check identified five recent LLM-systems candidates and two transferable queueing foundations. This was not a full database export and is documented in `data/springerlink-targeted-review-2026-09-10.md`; none is evidence until full-text verification and a final decision.

The export was deliberately kept outside the frozen PRISMA counts until the cross-database decision gate. The researcher approved that gate on 2026-09-14; the records and route counts are now incorporated into the active matrix and PRISMA checkpoint.
The 25 completed routes and their exact counts, filters and retrieval modes remain preserved in `data/pending-search-routes-2026-09-10.csv` as the pre-approval audit snapshot. Their approved copies are now in `data/search-log.csv` with `prisma_source_type=DATABASE`.

## Authentication or platform blockers

- Web of Science and Scopus are not part of the mandatory source set selected for this working version; no zero-result inference is made from the earlier authentication attempts.
- ACM Digital Library: recovered on 2026-09-10 by using reproducible `Abstract` field URLs; the earlier Cloudflare failure remains historical rather than current.
- ScienceDirect does not expose two of 185 SF1 result cards in the accessible DOM and is therefore retained as a platform-limited supplementary route.
- eLIBRARY: returned HTTP 403 after the VPN was enabled.

These states are access failures, not zero-result searches. No result count is inferred for a blocked database.
